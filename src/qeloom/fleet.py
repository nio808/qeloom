"""Persistent per-peer lanes. A disconnected controller never guesses whether submission worked."""

import csv
import io
import os
import re
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import peer, reports
from .inputs import read_input, variants
from .project import project
from .store import atomic, digest, home, lock, now, read, save, sha

FINAL = {"completed", "failed", "skipped", "stopped", "interrupted"}


def locate(key="latest"):
    entries = sorted(
        (home() / "batches").glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True
    )
    if key == "latest":
        entries = entries[:1]
    else:
        entries = [p for p in entries if p.stem.startswith(key)]
    if len(entries) != 1:
        raise ValueError("Select a unique batch ID from the queue.")
    return Path(read(entries[0])["root"])


def rows(root):
    return [(d, read(d / "task.json")) for d in sorted(root.glob("[0-9][0-9][0-9]")) if d.is_dir()]


def overview(root):
    return "\n".join(
        [
            f"Batch {root.name}   " + ("PAUSED" if (root / "pause").exists() else ""),
            *[
                f"{d.name}  {t['host']:<13} {t['label']:<15} {t['state']:<13} {t.get('energy', '')}  {t.get('detail', '')}"
                for d, t in rows(root)
            ],
            str(root),
        ]
    )


def build(
    source,
    targets="local",
    meshes="",
    cutoffs="",
    ranks=1,
    threads=1,
    minutes=60,
    pseudo_dir=None,
    steps="",
    grid=6,
    empty=6,
    spacing=0.08,
):
    hosts = [s.strip() for s in targets.split(",")]
    names = [peer.alias(s.removeprefix("slurm:")) for s in hosts]
    workflow = None
    if steps.strip():
        steps = steps.replace(" ", "")
        if (
            any(h.startswith("slurm:") for h in hosts)
            or steps.split(",")
            != [s for s in ("relax", "charge", "bands", "dos", "pdos") if s in steps.split(",")]
            or ("pdos" in steps and "dos" not in steps.split(","))
        ):
            raise ValueError(
                "Use ordered steps relax,charge,bands,dos,pdos on a direct host. PDOS requires DOS."
            )
        if not 2 <= grid <= 128 or not 1 <= empty <= 1024 or not 0.005 <= spacing <= 1:
            raise ValueError("Check grid, additional bands and band spacing.")
        workflow = dict(steps=steps, grid=grid, empty=empty, spacing=spacing)
    if len(names) != len(set(names)) or min(ranks, threads, minutes) < 1:
        raise ValueError("Choose distinct hosts and positive ranks, threads and minutes.")
    if any(h not in peer.addresses() for h in names) or "slurm:local" in hosts:
        raise ValueError("Connect each SSH alias first. Use local for this machine.")
    paths = [Path(s).expanduser() for s in str(source).split("|")]
    tasks = []
    files = {}
    for path in paths:
        inp = read_input(path, pseudo_dir)
        for label, options in variants(inp, meshes, cutoffs):
            index = len(tasks)
            run = inp.render(**options)
            host = hosts[index % len(hosts)]
            task = dict(
                host=host.removeprefix("slurm:"),
                slurm=host.startswith("slurm:"),
                label=(path.name + " " if len(paths) > 1 else "") + label,
                id=uuid.uuid4().hex,
                ranks=ranks,
                threads=threads,
                minutes=minutes,
                workflow=workflow,
                state="pending",
                priority=index,
                source=str(inp.source),
                input_sha256=digest(run.encode()),
                pseudos=inp.pseudos,
            )
            tasks.append(task)
            files[task["id"]] = run
    if len(tasks) > 100:
        raise ValueError("Use up to 100 tasks.")
    root = project(paths[0]) / "fleet" / uuid.uuid4().hex
    return root, tasks, files


def dispatch(spec, paused=False):
    root, tasks, files = spec
    if root.parent.is_symlink():
        raise ValueError("Unsafe fleet folder.")
    root.mkdir(parents=True, mode=0o700)
    save(root / "batch.json", dict(created=now(), ids=[t["id"] for t in tasks]))
    for i, t in enumerate(tasks, 1):
        d = root / f"{i:03}"
        save(d / "task.json", t)
        atomic(d / "task.in", files[t["id"]].encode())
        for name, spec in t["pseudos"].items():
            data = Path(spec["source"]).read_bytes()
            if digest(data) != spec["sha256"]:
                raise ValueError("Pseudopotential changed. Review again.")
            atomic(d / "pseudos" / name, data)
    save(home() / "batches" / (root.name + ".json"), dict(root=str(root)))
    if paused:
        (root / "pause").touch()
    else:
        launch(root)
    return root


def launch(root):
    with (root / "worker.log").open("ab") as out:
        subprocess.Popen(
            [sys.executable, "-m", "qeloom.fleet", str(root)],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            cwd=root,
            env=dict(os.environ, QELOOM_HOME=str(home())),
        )


def control(root, action, index=0):
    with lock("edit-" + root.name, grace=3):
        if action == "pause":
            (root / "pause").touch()
        elif action == "resume":
            (root / "pause").unlink(missing_ok=True)
        else:
            d = root / f"{int(index):03}"
            t = read(d / "task.json")
            if action == "stop":
                if t["state"] in FINAL or t["state"] == "pending":
                    raise ValueError("Use skip for pending tasks or select an active job.")
                peer.call(t["host"], "stop", id=t["id"])
            elif action == "retry" and t["state"] in {"failed", "interrupted", "stopped"}:
                save(d / (t["id"] + ".json"), t)
                t.update(id=uuid.uuid4().hex, state="pending", detail="fresh retry")
                save(d / "task.json", t)
            elif t["state"] == "pending" and action in {"skip", "first"}:
                if action == "skip":
                    t["state"] = "skipped"
                else:
                    t["priority"] = min(x["priority"] for _, x in rows(root)) - 1
                save(d / "task.json", t)
            else:
                raise ValueError("Choose a pending task for skip/first, or a failed one for retry.")
    if action in ("resume", "retry"):
        (root / "wake").touch()
        launch(root)
    return overview(root)


def receive(d, t):
    """Allowlist data, recompute evidence locally, render locally. Never unpack remote HTML."""
    files = peer.call(t["host"], "fetch", id=t["id"])
    dest = d / peer.identifier(t["id"])
    for name, item in files.items():
        if (
            not peer.PRODUCT.fullmatch(name)
            and name != "inventory.json"
            and not re.fullmatch(
                r"(?:plan\.json|state\.json|source\.in|events\.log|001/(?:pw\.in|pw\.out|pw\.exit\.json|check\.in|check\.out|input\.diff|result\.xml))",
                name,
            )
        ):
            continue
        p = dest / name
        peer.install_files(p.parent, {p.name: item})
    plan = read(dest / "plan.json")
    s = read(dest / "state.json")
    if (
        plan["id"] != t["id"]
        or plan["source_sha256"] != t["input_sha256"]
        or len(plan["points"]) != 1
        or plan["points"][0]["dir"] != "001"
        or plan["points"][0]["input_sha256"] != t["input_sha256"]
        or plan["launch"]["ranks"] != t["ranks"]
        or plan["launch"]["threads"] != t["threads"]
        or bool(plan.get("workflow")) != bool(t.get("workflow"))
        or any(plan["workflow"][k] != v for k, v in (t.get("workflow") or {}).items())
        or {k: v["sha256"] for k, v in plan["pseudos"].items()}
        != {k: v["sha256"] for k, v in t["pseudos"].items()}
    ):
        raise ValueError("Received plan does not match submitted task.")
    for name, val in t["pseudos"].items():
        data = (d / "pseudos" / name).read_bytes()
        peer.install_files(dest / "001/pseudos", {name: peer.pack(data)})
    if s["state"] == "completed":
        reports.generate(dest, s)
        if t.get("workflow"):
            reports.visualize(("Electronic properties", dest))
        point = read(dest / "results.json")[0]
        t.update(energy=point["energy_ry"], qe=point["qe"])
    return s["state"]


def lane(root, host):
    while True:
        with lock("edit-" + root.name, grace=5):
            items = [(d, t) for d, t in rows(root) if t["host"] == host and t["state"] not in FINAL]
            if not items:
                return
            d, t = min(items, key=lambda p: (p[1]["state"] == "pending", p[1]["priority"]))
            fresh = t["state"] == "pending"
            if fresh:
                if (root / "pause").exists():
                    return
                t.update(state="sending", detail="")
                save(d / "task.json", t)
        try:
            if fresh:
                if host != "local":
                    try:
                        hello = peer.call(host, "hello")
                        m = hello["machine"]
                        if not t["slurm"] and (
                            not m["pw"]
                            or m["cpus"] < t["ranks"] * t["threads"]
                            or (t["ranks"] > 1 and not m["mpi"])
                        ):
                            raise ValueError("Check remote QE, MPI and CPU availability.")
                    except Exception as exc:
                        t.update(
                            state="pending",
                            detail="Preflight failed. Resume after checking the peer. "
                            + str(exc)[:160],
                        )
                        save(d / "task.json", t)
                        return
                if sha(d / "task.in") != t["input_sha256"] or any(
                    sha(d / "pseudos" / n) != v["sha256"] for n, v in t["pseudos"].items()
                ):
                    raise ValueError("Staged input changed.")
                reply = peer.call(
                    host,
                    "submit",
                    id=t["id"],
                    input=peer.pack((d / "task.in").read_bytes()),
                    pseudos={n: peer.pack((d / "pseudos" / n).read_bytes()) for n in t["pseudos"]},
                    ranks=t["ranks"],
                    threads=t["threads"],
                    minutes=t["minutes"],
                    slurm=t["slurm"],
                    workflow=t.get("workflow"),
                )
            else:
                reply = peer.call(host, "status", id=t["id"])
            phase = reply["state"]
            if phase == "busy":
                phase = "pending"
            elif phase in FINAL:
                phase = receive(d, t)
            t.update(
                state=phase,
                metrics=reply.get("metrics", {}),
                log=reply.get("log", ""),
                updated=now(),
                detail=reply.get("message", ""),
                job=reply.get("job", t.get("job")),
            )
            save(d / "task.json", t)
            if phase not in FINAL:
                time.sleep(3)
        except Exception as exc:
            t.update(state="unknown", detail=str(exc)[:280], updated=now())
            save(d / "task.json", t)
            return


def collect(root):
    done = [(d, t) for d, t in rows(root) if "energy" in t]
    if not done:
        return
    buffer = io.StringIO()
    output = csv.writer(buffer)
    output.writerow(["point", "host", "qe", "energy_ry", "task"])
    for d, t in done:
        output.writerow([t["label"], t["host"], t["qe"], t["energy"], t["id"]])
    atomic(root / "comparison.csv", buffer.getvalue().encode())
    reports.write_html(
        root / "comparison.html",
        dict(
            name="Distributed SCF",
            id=root.name[:12],
            axis="Task",
            summary="Independent results. Compare only compatible systems and engine versions.",
            charts=[
                reports.series(
                    "Total energy",
                    "Ry",
                    [
                        [d.name + " · " + t["label"] + " @ " + t["host"], t["energy"]]
                        for d, t in done
                    ],
                )
            ],
            provenance={"tasks": [t for d, t in done]},
        ),
    )


def work(root):
    with lock("batch-" + root.name, grace=1):
        hosts = set(t["host"] for _, t in rows(root))
        while True:
            (root / "wake").unlink(missing_ok=True)
            with ThreadPoolExecutor(max_workers=min(8, len(hosts))) as pool:
                tasks = [pool.submit(lane, root, h) for h in hosts]
                for task in tasks:
                    task.result()
            collect(root)
            if not (root / "wake").exists():
                return


if __name__ == "__main__":
    work(Path(sys.argv[1]))
