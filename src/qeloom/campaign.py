"""Public API shared by CLI and TUI. Plans are inert until submit()."""

import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from . import __version__
from .inputs import read_input, variants
from .inventory import check_scratch
from .machine import probe, resources
from .project import output_root
from .store import Busy, atomic, digest, history, home, lock, now, read, save, sha

ACTIVE = {"queued", "running", "checking", "reporting"}


def prepare(
    path,
    meshes="",
    cutoffs="",
    tolerance=0,
    ranks=1,
    threads=1,
    memory=0,
    pseudo_dir=None,
    key=None,
    seconds=0,
    disk=0,
    workflow=None,
):
    if not 0 <= seconds <= 1e9 or not 0 <= disk <= 1e9:
        raise ValueError("Use non-negative wall seconds and scratch GiB.")
    inp = read_input(path, pseudo_dir)
    machine = probe()
    launch = resources(machine, ranks, threads, memory)
    points = []
    for n, (label, options) in enumerate(variants(inp, meshes, cutoffs, tolerance), 1):
        real = inp.render(**options)
        check = inp.render(**options, check=True)
        grid = options.get("mesh", inp.grid[:3]) + inp.grid[3:]
        points.append(
            {
                "dir": f"{n:03d}",
                "label": label,
                "grid": list(grid),
                "cutoff": options.get("cutoff", inp.cutoff),
                "input": real,
                "check": check,
                "diff": inp.diff(real),
                "input_sha256": digest(real.encode()),
            }
        )
    ident = uuid.UUID(key).hex if key else uuid.uuid4().hex
    if workflow:
        from .pipeline import check

        workflow = check(inp, workflow, machine, points)
    return {
        "id": ident,
        "created": now(),
        "qeloom": __version__,
        "source": str(inp.source),
        "source_sha256": digest(inp.original.encode()),
        "folder": str(output_root(inp.source) / ident),
        "pseudos": inp.pseudos,
        "prefix": inp.prefix,
        "nat": inp.nat,
        "points": points,
        "axis": "mesh" if meshes else "ecutwfc" if cutoffs else "single",
        "tolerance": tolerance,
        "machine": machine,
        "launch": launch,
        "limits": {"seconds": seconds, "disk": disk},
        "workflow": workflow,
    }


def ensure_inputs(folder, plan, point):
    for k, v in plan["launch"]["binaries"].items():
        if sha(Path(k)) != v:
            raise ValueError("The selected engine or launcher changed. Review a fresh plan.")
    for name, spec in plan["pseudos"].items():
        if sha(folder / "pseudos" / name) != spec["sha256"]:
            raise ValueError(f"{name} changed after review.")
    for name, key in (("pw.in", "input"), ("check.in", "check")):
        if (folder / name).read_bytes() != point[key].encode():
            raise ValueError(f"{name} changed after review.")


def stage(plan):
    root = Path(plan["folder"])
    if root.parent.is_symlink():
        raise ValueError("Use a real runs directory.")
    root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.exists():
        raise ValueError("Run folder already exists.")
    if shutil.disk_usage(root.parent).free < 100 * 1024**2:
        raise ValueError("Less than 100 MiB free at the project.")
    with tempfile.TemporaryDirectory(dir=root.parent, prefix=".preparing-") as tmp:
        tmp = Path(tmp)
        source = Path(plan["source"]).read_bytes()
        if digest(source) != plan["source_sha256"]:
            raise ValueError("Source changed since review. Review again.")
        atomic(tmp / "source.in", source)
        save(tmp / "plan.json", plan)
        rows = []
        for p in plan["points"]:
            d = tmp / p["dir"]
            (d / "scratch/check").mkdir(parents=True)
            (d / "pseudos").mkdir()
            for name, spec in plan["pseudos"].items():
                shutil.copyfile(spec["source"], d / "pseudos" / name)
            for key, file in (("input", "pw.in"), ("check", "check.in"), ("diff", "input.diff")):
                atomic(d / file, p[key].encode())
            ensure_inputs(d, plan, p)
            from .continuation import copy_records

            copy_records(p, d)
            rows.append({"label": p["label"], "state": "queued", "verdict": "unvalidated"})
        save(
            tmp / "state.json",
            {
                "state": "queued",
                "rows": rows,
                "current": 0,
                "updated": now(),
                "plan_sha256": sha(tmp / "plan.json"),
            },
        )
        tmp.rename(root)
    return root


def submit(plan):
    entry = home() / "index" / (plan["id"] + ".json")

    def existing():
        old = Path(read(entry)["path"])
        prev = read(old / "plan.json")
        keys = ("id", "source", "source_sha256", "points", "launch", "pseudos", "tolerance")
        if any(prev.get(k) != plan.get(k) for k in (*keys, "limits", "workflow")):
            raise ValueError("Submission ID already used for a different plan.")
        return old

    if entry.exists():
        return existing()
    with lock(grace=0.5) as lease:
        if entry.exists():
            return existing()
        for old in history():
            if read(old / "state.json")["state"] in ACTIVE:
                from .runner import reconcile

                reconcile(old)
        root = stage(plan)
        save(entry, {"path": str(root)})
        with (root / "worker.log").open("ab") as log:
            subprocess.Popen(
                [sys.executable, "-m", "qeloom.runner", str(root), str(lease)],
                pass_fds=(lease,),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                cwd=root,
                env=dict(os.environ, QELOOM_HOME=str(home())),
            )
        return root


def snapshot(root):
    state = read(root / "state.json")
    if state["state"] in ACTIVE:
        try:
            with lock():
                from .runner import reconcile

                if read(root / "state.json")["state"] in ACTIVE:
                    reconcile(root)
                state = read(root / "state.json")
        except Busy:
            pass
    return state


def stop(root, force=False):
    if snapshot(root)["state"] not in ACTIVE:
        raise ValueError("Run has already ended.")
    atomic(root / ("cancel" if force else "stop"), now().encode())


def scratch(root, remove=False):
    """Delete only exact, inactive attempt scratch paths in the local registry."""
    with lock(grace=0.5):
        if root not in history() or root.resolve() != root or root.name != uuid.UUID(root.name).hex:
            raise ValueError("Expected a registered run in its original location.")
        state = read(root / "state.json")
        if state["state"] in ACTIVE:
            raise Busy("Active runs must retain their scratch.")
        if sha(root / "plan.json") != state["plan_sha256"]:
            raise ValueError("The run plan changed.")
        paths = []
        for i in range(len(state["rows"])):
            d = root / f"{i + 1:03d}" / "scratch"
            if d.resolve() != d or d.is_symlink() or d.is_mount():
                raise ValueError("Unexpected scratch link or mount.")
            if d.is_dir():
                paths.append(d)
        size = sum(
            f.stat().st_size
            for d in paths
            for f in d.rglob("*")
            if not f.is_symlink() and f.is_file()
        )
        info = {"paths": [str(p) for p in paths], "logical_bytes": size}
        if remove and paths:
            receipt = root / "inventory.json"
            if not receipt.is_file() or sha(receipt) != state.get("inventory_sha256"):
                raise ValueError(
                    "Missing or altered completion inventory. Keep scratch for manual review."
                )
            manifest = read(receipt)["files"]
            for d in paths:
                check_scratch(root, d, manifest)
            for d in paths:
                shutil.rmtree(d)
            save(root / "cleanup.json", dict(info, removed=now()))
        return info
