"""Conservative SCF import. Work with spans, never reserialize namelists."""

import difflib
import math
import re
from dataclasses import dataclass
from pathlib import Path

from .project import project
from .store import sha

NUM = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eEdD][+-]?\d+)?"
TOKEN = re.compile(r"""'[^'\r\n]*'|"[^"\r\n]*"|![^\r\n]*|['"]""")
SAFE = r"[A-Za-z0-9_][A-Za-z0-9_.+-]*"


def number(value):
    x = float(value.lower().replace("d", "e"))
    if not math.isfinite(x):
        raise ValueError("Expected a finite number.")
    return x


def mask(m):
    val = m.group()
    if len(val) == 1 and val != "!":
        raise ValueError("Unterminated or multiline string in input.")
    return (" " if val.startswith("!") else "~") * len(val)


def records(text):
    for line in re.finditer(r"(?m)^[^\n]+", text):
        if line.group().strip():
            yield line


@dataclass
class Imported:
    source: Path
    original: str
    spans: dict
    fields: dict
    pseudos: dict
    nat: int
    prefix: str
    grid: tuple
    cutoff: float

    def render(self, mesh=None, cutoff=None, check=False, restart=False):
        outdir = "'./scratch/check/'" if check else "'./scratch/'"
        edits = {"pseudo_dir": "'./pseudos/'", "outdir": outdir}
        if restart:
            edits["restart_mode"] = "'restart'"
        if "wfcdir" in self.spans:
            edits["wfcdir"] = outdir
        if mesh:
            if not self.grid:
                raise ValueError("Mesh sweeps require K_POINTS automatic.")
            edits["grid"] = " ".join(map(str, mesh))
        if cutoff is not None:
            edits["ecutwfc"] = str(cutoff)
        if check:
            edits["nstep"] = "0"
        insert = "".join(f"\n  {k} = {v}," for k, v in edits.items() if k not in self.spans)
        patches = [(*self.spans[k], v) for k, v in edits.items() if k in self.spans]
        if insert:
            patches.append((*self.spans["control_start"], insert))
        result = self.original
        for a, b, val in sorted(patches, reverse=True):
            result = result[:a] + val + result[b:]
        return result

    def diff(self, execution):
        return "".join(
            difflib.unified_diff(
                self.original.splitlines(True),
                execution.splitlines(True),
                fromfile="source.in",
                tofile="pw.in",
            )
        )


def read_input(path, pseudo_dir=None):
    path = Path(path).expanduser().resolve()
    original = path.read_bytes().decode("utf-8")
    text = TOKEN.sub(mask, original)
    blocks = list(re.finditer(r"(?im)^[ \t]*&(\w+)\b([^/]*)/", text))
    if [m[1].lower() for m in blocks] != ["control", "system", "electrons"]:
        raise ValueError("Expected &CONTROL, &SYSTEM, &ELECTRONS in order, each ending with /.")
    fields, spans = {}, {}
    spans["control_start"] = (blocks[0].start(2),) * 2
    for block in blocks:
        for item in re.finditer(r"(?i)\b(\w+)\s*=\s*([^\s,]+)", block[2]):
            key = item[1].lower()
            if key in fields:
                raise ValueError("Duplicate assignment for " + key)
            a, b = (x + block.start(2) for x in item.span(2))
            raw = original[a:b]
            if "~" in item[2] and not re.fullmatch(r"""'[^']*'|"[^"]*""" + '"', raw):
                raise ValueError("Unsupported quoted value for " + key)
            fields[key] = raw.strip("'\"").strip()
            spans[key] = (a, b)
    if fields.get("calculation", "scf").lower() != "scf":
        raise ValueError("Only self-consistent calculations (scf) are supported.")
    if fields.get("restart_mode", "from_scratch").lower() != "from_scratch" or any(
        fields.get(k, "").lower().startswith("file") for k in ["startingpot", "startingwfc"]
    ):
        raise ValueError("Restart or parent files are unsupported. Use a fresh SCF input.")
    if "nstep" in fields and int(fields["nstep"]) <= 0:
        raise ValueError("Remove nstep=0 from the production input. Setup is checked separately.")
    if any(
        key in fields
        for key in ("input_xml_schema_file", "pseudo_dirname", "vdw_table_name", "esm_bc", "fcp_mu")
    ):
        raise ValueError("Unsupported external file or boundary settings.")
    prefix = fields.get("prefix", "pwscf")
    if not re.fullmatch(SAFE, prefix):
        raise ValueError("Use a simple prefix without path components.")
    try:
        nat, ntyp = int(fields["nat"]), int(fields["ntyp"])
        cutoff = number(fields["ecutwfc"])
        if min(nat, ntyp, cutoff) <= 0:
            raise ValueError
    except (ValueError, KeyError) as exc:
        raise ValueError("Set positive nat, ntyp and ecutwfc in &SYSTEM.") from exc

    start = blocks[-1].end()
    cards = list(records(text[start:]))

    def card(key):
        ids = [i for i, r in enumerate(cards) if r.group().strip().split()[0].upper() == key]
        if len(ids) != 1:
            raise ValueError("Expected exactly one " + key + " card.")
        return ids[0]

    i = card("ATOMIC_SPECIES")
    root = (
        Path(pseudo_dir).expanduser().resolve()
        if pseudo_dir
        else path.parent / Path(fields.get("pseudo_dir", ".")).expanduser()
    )
    if "pseudo_dir" not in fields and not pseudo_dir and (project(path) / "pseudos").is_dir():
        root = project(path) / "pseudos"
    pseudos, labels = {}, set()
    for row in cards[i + 1 : i + 1 + ntyp]:
        parts = row.group().split()
        if len(parts) != 3 or not re.fullmatch(SAFE, parts[2]) or number(parts[1]) <= 0:
            raise ValueError("Expected species label, mass and plain UPF filename for each type.")
        label, _, name = parts
        labels.add(label)
        file = (root / name).resolve()
        if not file.is_file():
            raise ValueError(f"Missing {name}. Set the UPF folder or check {file}.")
        with file.open("rb") as f:
            head = f.read(65536).decode(errors="replace")
        if "<PP_HEADER" not in head:
            raise ValueError(f"No UPF header in {name}.")
        element = re.search(r"""(?i)\belement\s*=\s*['"]\s*([a-z]+)""", head)
        if element and not re.match(re.escape(element[1]) + r"(?![a-z])", label, re.IGNORECASE):
            raise ValueError(f"{label} does not match {element[1]} in {name}.")
        pseudos[name] = {"source": str(file), "sha256": sha(file)}
    if len(labels) != ntyp:
        raise ValueError("Species count does not match ntyp.")
    j = card("ATOMIC_POSITIONS")
    positions = cards[j + 1 : j + 1 + nat]
    if len(positions) != nat or any(r.group().split()[0] not in labels for r in positions):
        raise ValueError("Check nat and the labels in ATOMIC_POSITIONS.")
    for end in [i + 1 + ntyp, j + 1 + nat]:
        if end < len(cards) and (
            cards[end].group().split()[0] in labels
            or re.search(r"(?i)\.upf\s*$", cards[end].group())
        ):
            raise ValueError("Extra atom or species. Check nat and ntyp.")
    k = card("K_POINTS")
    mode = re.sub(r"[\s(){}]", "", cards[k].group()).lower()
    grid = ()
    if mode == "k_pointsautomatic" and k + 1 < len(cards):
        row = cards[k + 1]
        match = re.fullmatch(r"\s*(\d+\s+\d+\s+\d+)\s+[01]\s+[01]\s+[01]\s*", row.group())
        if not match:
            raise ValueError("K_POINTS automatic needs three sizes and three 0/1 shifts.")
        grid = tuple(map(int, row.group().split()))
        if min(grid[:3]) < 1:
            raise ValueError("Mesh sizes must be positive.")
        spans["grid"] = tuple(start + row.start() + p for p in match.span(1))
    elif mode != "k_pointsgamma":
        raise ValueError("Use K_POINTS automatic or gamma for local SCF.")
    return Imported(path, original, spans, fields, pseudos, nat, prefix, grid, cutoff)


def variants(inp, meshes="", cutoffs="", tolerance=0):
    if meshes and cutoffs:
        raise ValueError("Sweep one variable at a time.")
    points = []
    if meshes:
        for token in meshes.lower().replace("×", "x").split(","):
            grid = tuple(int(x) for x in token.split("x"))
            if len(grid) == 1:
                grid *= 3
            if len(grid) != 3 or min(grid) < 1:
                raise ValueError("Use positive grids like 2,4,6 or 2x2x1,4x4x1.")
            points.append(("x".join(map(str, grid)), {"mesh": grid}))
    elif cutoffs:
        for token in cutoffs.split(","):
            value = number(token)
            if value <= 0:
                raise ValueError("Use positive cutoffs in Ry.")
            points.append((f"{value} Ry", {"cutoff": value}))
    else:
        points.append(("as supplied", {}))
    if len(set(p[0] for p in points)) != len(points) or len(points) > 100:
        raise ValueError("Use up to 100 unique points.")
    if tolerance:
        if not math.isfinite(tolerance) or tolerance < 0 or len(points) < 3:
            raise ValueError("A positive meV/atom threshold needs at least three points.")
        values = [p.get("mesh", (p.get("cutoff"),)) for _, p in points]
        if any(any(x > y for x, y in zip(a, b)) for a, b in zip(values, values[1:])):
            raise ValueError("Use increasingly dense points with a stopping threshold.")
    return points
