"""Single sequential controller. An ambiguous attempt is never relaunched."""

import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

from .inventory import record
from .machine import probe
from .science import MEV_PER_RY, satisfied, validate
from .store import now, read, save, sha, tail
from .supervisor import identity


def update(root, state, phase):
    state.update(state=phase, updated=now())
    save(root / "state.json", state)
    with (root / "events.log").open("a") as log:
        print(now(), phase, state["current"] + 1, state.get("message", ""), file=log)


def launch(root, n, kind, lease):
    subprocess.run(
        [sys.executable, "-m", "qeloom.supervisor", str(root), str(n), kind, str(lease)],
        check=True,
        pass_fds=(lease,),
    )


def collect(root, plan, state):
    n = state["current"]
    p = plan["points"][n]
    d = root / p["dir"]
    row = state["rows"][n]
    receipt = read(d / "pw.exit.json")
    if receipt["stop_requested"]:
        row.update(state="stopped", reason="Stop requested.")
        return
    xml = d / "scratch" / (plan["prefix"] + ".save") / "data-file-schema.xml"
    if xml.is_file():
        shutil.copyfile(xml, d / "result.xml")
    row.update(state="exited", exit=receipt)
    if receipt["log_sha256"] != sha(d / "pw.out"):
        row.update(verdict="invalid", reason="Log changed after exit.")
        return
    row.update(validate(d, p, plan["nat"], receipt["code"]))
    if row["verdict"] == "converged" and n:
        prev = state["rows"][n - 1]["energy_ry"]
        row["delta_mev_atom"] = abs(row["energy_ry"] - prev) * MEV_PER_RY / plan["nat"]


def finish(root, state, phase, message):
    for row in state["rows"]:
        if row["state"] == "queued":
            row["state"] = "skipped"
    state["message"] = message
    if any(r["verdict"] == "converged" for r in state["rows"]):
        update(root, state, "reporting")
        try:
            from .reports import generate

            generate(root, state)
            state["report"] = "report.html"
            plan = read(root / "plan.json")
            if plan["axis"] == "volume" and phase == "completed":
                from .analysis import fit

                try:
                    fit(root, plan, read(root / "results.json"))
                    state["message"] = "Volume series complete · fitted eos.html"
                except Exception as exc:
                    state["message"] = "Volume series complete · fit unavailable · " + str(exc)
        except Exception as exc:
            traceback.print_exc()
            state["report_error"] = str(exc)
    try:
        record(root)
        state["inventory_sha256"] = sha(root / "inventory.json")
    except OSError as exc:
        state["inventory_error"] = str(exc)
    state["finished"] = now()
    update(root, state, phase)


def reconcile(root):
    """Requires the admission lease. Missing lease plus missing exit is ambiguous."""
    state = read(root / "state.json")
    row = state["rows"][state["current"]]
    plan = read(root / "plan.json")
    d = root / plan["points"][state["current"]]["dir"]
    if row["state"] == "running" and (d / "pw.exit.json").exists():
        collect(root, plan, state)
    if row["state"] in ("checking", "running", "queued"):
        row["state"] = "interrupted"
    if all(r["verdict"] == "converged" for r in state["rows"]) and (
        not plan.get("workflow") or "products" in row
    ):
        finish(root, state, "completed", "Recovered from exit receipts.")
    else:
        finish(
            root,
            state,
            "interrupted",
            "Lost controller. Check receipts and logs before a fresh run.",
        )


def run(root, lease):
    state = read(root / "state.json")
    plan = read(root / "plan.json")
    state["controller"] = identity(os.getpid())
    state["start_time"] = time.time()
    try:
        for n, p in enumerate(plan["points"]):
            state["current"] = n
            row = state["rows"][n]
            d = root / p["dir"]
            for kind, phase in [] if "reuse" in p else [("check", "checking"), ("pw", "running")]:
                if (root / "stop").exists() or (root / "cancel").exists():
                    row.update(state="stopped")
                    return finish(root, state, "stopped", "Stop requested.")
                if sha(root / "plan.json") != state["plan_sha256"]:
                    raise ValueError("Plan was modified.")
                machine = probe()
                job = plan["launch"]
                if (
                    machine["available_gib"] < job["budget_gib"]
                    or machine["cpus"] < job["ranks"] * job["threads"]
                ):
                    raise ValueError("CPU or RAM admission budget is no longer available.")
                if shutil.disk_usage(root).free < 100 * 1024**2:
                    raise ValueError("Insufficient disk space in project.")
                row["state"] = phase
                update(root, state, phase)
                launch(root, n, kind, lease)
                if kind == "check":
                    receipt = read(d / "check.exit.json")
                    if receipt["stop_requested"]:
                        row.update(state="stopped")
                        return finish(root, state, "stopped", "Stopped during setup.")
                    if receipt["code"] or "JOB DONE." not in tail(d / "check.out"):
                        row.update(state="exited", verdict="setup failed", exit=receipt)
                        return finish(
                            root, state, "failed", "Initialization failed. Inspect check.out."
                        )
                    with (d / "check.out").open(errors="replace") as lines:
                        header = lines.read(16384)
                    for field, pattern in (
                        ("ranks", r"Number of MPI processes:\s+(\d+)"),
                        ("threads", r"Threads/MPI process:\s+(\d+)"),
                    ):
                        observed = re.search(pattern, header)
                        if observed:
                            row["observed_" + field] = int(observed[1])
                        if (observed and int(observed[1]) != job[field]) or (
                            not observed and job[field] > 1
                        ):
                            row.update(state="exited", verdict="setup failed", exit=receipt)
                            return finish(
                                root,
                                state,
                                "failed",
                                f"Could not verify requested {field}. Inspect check.out.",
                            )
            collect(root, plan, state)
            if "reuse" in p:
                row["state"] = "reused"
            if row["state"] == "stopped":
                return finish(
                    root, state, "stopped", "Stop requested. Checkpoint usability is unverified."
                )
            if row["verdict"] != "converged":
                return finish(root, state, "failed", row["reason"])
            if plan.get("workflow"):
                from .pipeline import execute

                def stage_update(stage):
                    state["message"] = "Workflow · " + stage
                    update(root, state, "running")

                try:
                    row["products"] = execute(root, plan, d, lease, stage_update)
                except Exception as exc:
                    traceback.print_exc()
                    return finish(
                        root,
                        state,
                        "stopped"
                        if any((root / x).exists() for x in ["stop", "cancel"])
                        else "failed",
                        str(exc),
                    )
            if satisfied(state["rows"][: n + 1], plan["tolerance"]) and not any(
                "reuse" in r for r in plan["points"][n + 1 :]
            ):
                return finish(
                    root, state, "completed", "Energy target met for two successive changes."
                )
        finish(
            root,
            state,
            "completed",
            "Grid exhausted. Energy target not met."
            if plan["tolerance"]
            else "Workflow completed. Open Properties for the final structure and electronic results."
            if plan.get("workflow")
            else "All SCF points validated.",
        )
    except Exception as exc:
        traceback.print_exc()
        state["rows"][state["current"]]["state"] = "interrupted"
        finish(root, state, "interrupted", str(exc) + " See worker.log.")


if __name__ == "__main__":
    descriptor = int(sys.argv[2])
    try:
        run(Path(sys.argv[1]), descriptor)
    finally:
        os.close(descriptor)
