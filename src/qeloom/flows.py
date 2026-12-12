"""Non-executable project recipes. All changes pass through the usual dry plan."""

import json
import re
from dataclasses import asdict, dataclass
from math import ceil

from .inputs import read_input, variants
from .project import project


@dataclass(frozen=True)
class Flow:
    name: str
    mode: str
    points: str = ""
    tolerance: str = ""
    ranks: str = "1"
    threads: str = "1"
    memory: str = "0"
    description: str = ""

    def values(self):
        return {
            k: v
            for k, v in asdict(self).items()
            if k in ("points", "tolerance", "ranks", "threads", "memory")
        }

    def options(self):
        if self.mode not in ("single", "mesh", "cutoff"):
            raise ValueError("Choose Single SCF, K-point sweep or Cutoff sweep.")
        if self.mode != "single" and not self.points:
            raise ValueError("Enter comma-separated sweep values.")
        return dict(
            meshes=self.points if self.mode == "mesh" else "",
            cutoffs=self.points if self.mode == "cutoff" else "",
            tolerance=float(self.tolerance or 0) if self.mode != "single" else 0,
            ranks=int(self.ranks),
            threads=int(self.threads),
            memory=float(self.memory or 0),
        )


def directory(path):
    folder = project(path) / "flows"
    if folder.is_symlink():
        raise ValueError("Use a local project flows directory.")
    return folder


def write(path, flow):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,47}", flow.name):
        raise ValueError(
            "Use a short flow name with letters, numbers, spaces, underscores or dashes."
        )
    args = flow.options()
    variants(None, args["meshes"], args["cutoffs"], args["tolerance"])
    if min(args["ranks"], args["threads"]) < 1 or not 0 <= args["memory"] < float("inf"):
        raise ValueError("Check ranks, threads and memory.")
    folder = directory(path)
    folder.mkdir(exist_ok=True)
    target = folder / (flow.name + ".json")
    with target.open("x") as f:
        json.dump(asdict(flow), f, indent=2)
    return target


def library(source, pseudo_dir=None):
    inp = read_input(source, pseudo_dir)
    result = [
        Flow(
            "Original SCF",
            "single",
            description="One calculation with your input settings and isolated paths.",
        )
    ]
    if inp.grid:
        a, b, c = inp.grid[:3]

        def grow(xy):
            return ",".join(f"{a + i}x{b + i}x{c if xy else c + i}" for i in [0, 2, 4, 6])

        result += [
            Flow(
                "Bulk mesh",
                "mesh",
                grow(False),
                description="Add 2 along each axis per point. Review anisotropy, cost and offsets before use.",
            ),
            Flow(
                "XY mesh",
                "mesh",
                grow(True),
                description="Keep the third mesh size fixed. Use only if that direction should stay fixed.",
            ),
        ]
    cutoffs = [inp.cutoff]
    for scale in [1.25, 1.5, 2]:
        cutoffs.append(max(cutoffs[-1] + 1, ceil(scale * inp.cutoff)))
    rho = inp.fields.get("ecutrho")
    reason = (
        f"Explicit ecutrho stays at {rho} Ry." if rho else "QE's default ecutrho follows ecutwfc."
    )
    result.append(
        Flow(
            "Cutoff ladder",
            "cutoff",
            ",".join(f"{n:g}" for n in cutoffs),
            description=reason + " Verify the density cutoff for each UPF.",
        )
    )
    for file in sorted(directory(source).glob("*.json")):
        try:
            recipe = Flow(**json.loads(file.read_bytes()))
            if not all(isinstance(v, str) for v in asdict(recipe).values()):
                raise TypeError
            recipe.options()
            result.append(recipe)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Check recipe {file.name}. {exc}") from exc
    return result
