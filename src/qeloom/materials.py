"""Pinned SSSP data and explicit bulk structure conversion. No writes to source files."""

import hashlib
import io
import re
import tarfile
import tempfile
from pathlib import Path

from .inputs import SAFE, read_input
from .setup import download
from .store import atomic, digest, home, lock, read, save, sha

RECORD = "https://archive.materialscloud.org/api/records/rcyfm-68h65/files/SSSP_1.3.0_PBE_"
SHA = {
    "efficiency": (
        "2c8642a70308ecd072a209a30c160bf51423560bb202116cb31fd5275eff814a",
        "7a85b71fa3d68df1b5ed33c55c7057681fbf10377ae3b3eac9392924d9189f12",
    ),
    "precision": (
        "7b7b648915e54c8397cd8143a7385c17eeed3104ad1236cecd905126d338a4e3",
        "d91db6b4b3788501d535a5b84ebabf3859ea3e3ac6ea154c4be3718da50f0c85",
    ),
}


def fetch(family, index):
    if family not in SHA:
        raise ValueError("Choose efficiency or precision.")
    name = family + (".tar.gz" if index else ".json")
    folder = home() / "sssp-1.3.0"
    path = folder / name
    with lock("sssp"):
        folder.mkdir(exist_ok=True)
        if not path.exists():
            download(RECORD + name + "/content", path, SHA[family][index])
        if sha(path) != SHA[family][index]:
            raise ValueError("SSSP checksum mismatch. Inspect " + str(path))
    return path


def recommendations(elements, family):
    records = read(fetch(family, 0))
    missing = set(elements) - records.keys()
    if missing or not elements:
        raise ValueError("Check SSSP element symbols " + ", ".join(sorted(missing)))
    selected = {e: records[e] for e in sorted(set(elements))}
    return dict(
        family=family,
        library="SSSP 1.3.0 PBE",
        source=RECORD + family + ".tar.gz/content",
        archive_sha256=SHA[family][1],
        species=selected,
        ecutwfc=max(v["cutoff_wfc"] for v in selected.values()),
        ecutrho=max(v["cutoff_rho"] for v in selected.values()),
    )


def install(folder, elements, family="efficiency"):
    folder = Path(folder).expanduser()
    info = recommendations(elements, family)
    names = {v["filename"]: v for v in info["species"].values()}
    if folder.is_symlink() or not all(re.fullmatch(SAFE, n) for n in names):
        raise ValueError("Unsafe pseudopotential location.")
    data = {}
    with tarfile.open(fetch(family, 1), "r:gz") as tar:
        for item in tar:
            name = item.name.removeprefix("./")
            if name in names and item.isfile() and item.size < 32 * 2**20:
                buf = tar.extractfile(item).read()
                if (
                    hashlib.md5(buf, usedforsecurity=False).hexdigest() != names[name]["md5"]
                    or b"<PP_HEADER" not in buf
                ):
                    raise ValueError("Unexpected UPF " + name)
                names[name]["sha256"] = digest(buf)
                data[name] = buf
    if names.keys() != data.keys():
        raise ValueError("Incomplete UPF archive.")
    folder.mkdir(parents=True, exist_ok=True)
    for name, buf in data.items():
        path = folder / name
        if path.is_symlink() or path.exists() and path.read_bytes() != buf:
            raise ValueError("Will not overwrite " + str(path))
        if not path.exists():
            with path.open("xb") as f:
                f.write(buf)
    label = "sssp-" + family + "-" + "-".join(info["species"]) + ".json"
    target = folder / label
    if target.is_symlink() or target.exists() and read(target) != info:
        raise ValueError("Existing metadata differs.")
    if not target.exists():
        save(target, info)
    return info


def load(path):
    from ase.io import read as parse

    path = Path(path).expanduser().resolve()
    if path.suffix.lower() not in {".cif", ".vasp", ".poscar"} and path.name.upper() not in (
        "POSCAR",
        "CONTCAR",
    ):
        raise ValueError("Choose a CIF or POSCAR file.")
    structures = parse(path, format="cif" if path.suffix.lower() == ".cif" else "vasp", index=":")
    if len(structures) != 1:
        raise ValueError("Select a file with one structure.")
    atoms = structures[0]
    if atoms.cell.rank != 3 or len(atoms) == 0:
        raise ValueError("A periodic 3D unit cell is required.")
    for site in atoms.info.get("occupancy", {}).values():
        if len(site) != 1 or abs(next(iter(site.values())) - 1) > 1e-6:
            raise ValueError("Resolve mixed/partial site occupancies before import.")
    return atoms


def convert(path, dest, family="efficiency", mesh=4, metal=False):
    from ase.io.espresso import write_espresso_in

    atoms = load(path)
    dest = Path(dest).expanduser().resolve()
    if dest.exists() or not 1 <= mesh <= 300:
        raise ValueError("Choose a new project directory and a valid starting mesh.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp)
        info = install(root / "pseudos", atoms.get_chemical_symbols(), family)
        system = dict(ecutwfc=info["ecutwfc"], ecutrho=info["ecutrho"])
        if metal:
            system.update(occupations="smearing", smearing="mv", degauss=0.02)
        buf = io.StringIO()
        write_espresso_in(
            buf,
            atoms,
            input_data={
                "control": dict(
                    calculation="scf", prefix="material", pseudo_dir="../../pseudos", outdir="./tmp"
                ),
                "system": system,
                "electrons": dict(conv_thr=1e-8),
            },
            pseudopotentials={e: v["filename"] for e, v in info["species"].items()},
            kpts=(mesh,) * 3,
            crystal_coordinates=True,
        )
        file = root / "01-scf/inputs/material.in"
        text = re.sub(r"(?mi)^&(?:IONS|CELL|FCP|RISM)\s*/\s*", "", buf.getvalue())
        atomic(
            file,
            (
                "! Review starting mesh, periodicity, occupations, spin and cutoffs before use.\n"
                + text
            ).encode(),
        )
        read_input(file)
        source = Path(path).expanduser()
        atomic(root / "structure" / source.name, source.read_bytes())
        for stage in ("01-scf", "02-relax", "03-bands", "04-dos"):
            for sub in ("inputs", "runs"):
                (root / stage / sub).mkdir(exist_ok=True, parents=True)
        save(
            root / "qeloom-project.json",
            dict(
                template="import",
                family=family,
                formula=atoms.get_chemical_formula(),
                initial_sha256={
                    str(f.relative_to(root)): sha(f) for f in root.rglob("*") if f.is_file()
                },
            ),
        )
        root.rename(dest)
    return dest / "01-scf/inputs/material.in"
