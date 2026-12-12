"""User-owned project layout, input discovery and non-destructive scaffolding."""

import os
from pathlib import Path

from .setup import PACKAGE, PSEUDO, URL, demo
from .store import now, sha

MARKER = "qeloom-project.json"
IGNORE = {
    "node_modules",
    "runs",
    "scratch",
    "pseudos",
    "build",
    "dist",
    "__pycache__",
    "fleet",
    "stages",
}


def project(path):
    path = path.resolve()
    folder = path if path.is_dir() else path.parent
    return next((d for d in [folder, *folder.parents] if (d / MARKER).is_file()), folder)


def output_root(path):
    root = project(path)
    if (root / MARKER).is_file():
        return root / "01-scf/runs"
    return path.parent / "runs"


def discover(folder):
    folder = folder.expanduser().resolve()
    if folder.is_file():
        return [folder]
    if not folder.is_dir():
        raise ValueError("Enter a readable folder or input path.")
    matches = []
    for parent, dirs, files in os.walk(folder):
        base = Path(parent)
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and d not in IGNORE
            and not d.endswith(".save")
            and len(base.relative_to(folder).parts) < 5
        )
        for name in sorted(files):
            if name.lower().endswith((".in", ".pwi", ".pw", ".inp")):
                matches.append(base / name)
    return matches


def create(folder, fetch=True):
    """Create a template without replacing any file or merging managed subtrees."""
    import json

    folder = folder.expanduser().resolve()
    roots = ["pseudos", "01-scf", "02-relax", "03-bands", "04-dos", "visuals"]
    for name in [*roots, MARKER]:
        if os.path.lexists(folder / name):
            raise ValueError(f"{name} already exists. Select a fresh folder or import its inputs.")
    sample = demo().parent / PSEUDO if fetch else None
    text = (
        (PACKAGE / "silicon.in")
        .read_text()
        .replace("pseudo_dir = './'", "pseudo_dir = '../../pseudos/'")
    )
    contents = {
        "01-scf/inputs/silicon.in": text.encode(),
        "pseudos/README.md": f"Place UPF files here. The silicon smoke test uses {URL}\n".encode(),
        "01-scf/README.md": b"Edit inputs/silicon.in in your IDE. Review the execution diff in QELoom. Runs use fresh scratch per point.\n",
    }
    for stage, mode in [("02-relax", "relax"), ("03-bands", "bands"), ("04-dos", "nscf")]:
        contents[f"{stage}/inputs/{mode}.in.example"] = (
            "! PLACEHOLDER ONLY. Requires scientific setup and a compatible parent where applicable.\n"
            "! Use F6 Workflows with the source SCF. Generated inputs are retained by stage.\n&CONTROL\n  calculation = '"
            + mode
            + "',\n/\n"
        ).encode()
    if sample:
        contents["pseudos/" + PSEUDO] = sample.read_bytes()
    dirs = [f"{s}/{d}" for s in roots[1:-1] for d in ["inputs", "runs"]]
    folder.mkdir(parents=True, exist_ok=True)
    for name in roots + dirs:
        (folder / name).mkdir()
    for name, data in contents.items():
        with (folder / name).open("xb") as f:
            f.write(data)
    inventory = {
        "created": now(),
        "template": "silicon-scf",
        "directories": roots + dirs,
        "initial_sha256": {k: sha(folder / k) for k in contents},
        "example_upf": URL if fetch else None,
        "run_records": "01-scf/runs/*/plan.json",
    }
    with (folder / MARKER).open("x") as f:
        json.dump(inventory, f, indent=2)
    return folder / "01-scf/inputs/silicon.in"
