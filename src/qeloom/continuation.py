"""Create a new immutable campaign from verified records or an interrupted QE checkpoint."""

import shutil
from pathlib import Path

from . import campaign, reports
from .inputs import read_input
from .store import digest, read, sha, tail


def same(plan, old):
    for key in ("source_sha256", "pseudos", "launch", "nat", "prefix"):
        if plan[key] != old[key]:
            raise ValueError(f"{key} changed. Start a new study.")


def original(old):
    job = old["launch"]
    pseudo = next(iter(old["pseudos"].values()))
    return dict(
        path=old["source"],
        pseudo_dir=Path(pseudo["source"]).parent,
        ranks=job["ranks"],
        threads=job["threads"],
        memory=job["budget_gib"],
    )


def extend(root, extra="", target=None, count=4, seconds=0, disk=0):
    s = campaign.snapshot(root)
    if s["state"] in campaign.ACTIVE:
        raise ValueError("Wait for the previous study.")
    old, rows = reports.verified(root, s)
    axis = old["axis"]
    if axis not in ("mesh", "ecutwfc") or old.get("workflow"):
        raise ValueError("Choose a mesh or cutoff study.")
    previous = old["points"][: len(rows)]
    if any(r["verdict"] != "converged" for r in s["rows"][: len(rows)]):
        raise ValueError("Cannot reuse a discontinuous series.")
    grid = axis == "mesh"
    samples = [p["grid"][:3] if grid else [p["cutoff"]] for p in previous]

    def format_point(row):
        return "x".join(map(str, row))

    if not extra:
        if len(samples) < 2 or not 1 <= count <= 40:
            raise ValueError("Enter additional values or select 1–40 steps after two samples.")
        a, b = samples[-2:]
        steps = [y - x for x, y in zip(a, b)]
        if min(steps) < 0 or not max(steps):
            raise ValueError("Need an increasing progression.")
        extra = ",".join(
            format_point([x + i * y for x, y in zip(b, steps)]) for i in range(1, count + 1)
        )
    points = ",".join([*map(format_point, samples), extra])
    plan = campaign.prepare(
        **original(old),
        meshes=points if grid else "",
        cutoffs="" if grid else points,
        tolerance=old["tolerance"] if target is None else target,
        seconds=seconds,
        disk=disk,
    )
    same(plan, old)
    for p, q, row in zip(plan["points"], previous, rows):
        if p["input_sha256"] != q["input_sha256"]:
            raise ValueError("Original execution differs.")
        p["reuse"] = {
            "from": str(root / q["dir"]),
            "hashes": {
                name: sha(root / q["dir"] / name)
                for name in ("pw.out", "pw.exit.json", "result.xml")
            },
        }
    return plan


def checkpoint(root):
    s = campaign.snapshot(root)
    old = read(root / "plan.json")
    if (
        s["state"] != "stopped"
        or (root / "cancel").exists()
        or sha(root / "plan.json") != s["plan_sha256"]
        or old.get("workflow")
        or old.get("axis") == "volume"
    ):
        raise ValueError(
            "Select a cleanly stopped SCF, never a killed job or a downstream workflow."
        )
    p = old["points"][s["current"]]
    d = root / p["dir"]
    receipt = read(d / "pw.exit.json")
    if (
        not receipt.get("stop_requested")
        or receipt["log_sha256"] != sha(d / "pw.out")
        or "JOB DONE." not in tail(d / "pw.out")
        or not (d / "scratch" / (old["prefix"] + ".restart_scf")).is_file()
        or not (d / "scratch" / (old["prefix"] + ".save/data-file-schema.xml")).is_file()
    ):
        raise ValueError("No clean QE stop receipt and saved XML. Retry from scratch.")
    if sha(root / "inventory.json") != s["inventory_sha256"]:
        raise ValueError("Inventory mismatch.")
    from .inventory import check_scratch

    manifest = read(root / "inventory.json")["files"]
    check_scratch(root, d / "scratch", manifest)
    for key, meta in manifest.items():
        if (
            key.startswith(p["dir"] + "/scratch/")
            and meta["kind"] == "file"
            and not (root / key).is_file()
        ):
            raise ValueError("Checkpoint file is missing.")
    plan = campaign.prepare(**original(old))
    same(plan, old)
    inp = read_input(old["source"], original(old)["pseudo_dir"])
    kw = dict(mesh=p["grid"][:3] or None, cutoff=p["cutoff"] if old["axis"] == "ecutwfc" else None)
    run = inp.render(**kw, restart=True)
    point = plan["points"][0]
    point.update(
        input=run,
        input_sha256=digest(run.encode()),
        check=inp.render(**kw, check=True),
        diff=inp.diff(run),
        label="restart · " + p["label"],
        grid=p["grid"],
        cutoff=p["cutoff"],
        checkpoint={
            "from": str(d / "scratch"),
            "files": {
                str(f.relative_to(d / "scratch")): sha(f)
                for f in (d / "scratch").rglob("*")
                if f.is_file() and "check" not in f.relative_to(d / "scratch").parts
            },
        },
    )
    return plan


def copy_records(p, d):
    if "reuse" in p:
        ref = p["reuse"]
        for name, expected in ref["hashes"].items():
            shutil.copyfile(Path(ref["from"]) / name, d / name)
            if sha(d / name) != expected:
                raise ValueError("Prior result changed.")
    if "checkpoint" in p:
        ref = p["checkpoint"]
        for name, expected in ref["files"].items():
            path = d / "scratch" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(ref["from"]) / name, path)
            if sha(path) != expected:
                raise ValueError("Checkpoint changed during copy.")
