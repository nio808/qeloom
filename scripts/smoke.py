"""Acceptance test against a real QE installation. Needs network for the example."""

import csv
import math
import os
import subprocess
import tempfile
import time
from pathlib import Path

from qeloom import campaign, project, reports
from qeloom.machine import probe, transport_env
from qeloom.science import evidence
from qeloom.store import read


def wait(root):
    for _ in range(1200):
        state = campaign.snapshot(root)
        if state["state"] not in campaign.ACTIVE:
            if state["state"] != "completed" or state.get("report_error"):
                for name in ["worker.log", "001/check.out", "001/pw.out"]:
                    f = root / name
                    if f.exists():
                        print(f.read_text(errors="replace")[-3000:])
                raise AssertionError(state)
            return state
        time.sleep(0.5)
    for name in ["state.json", "worker.log", "001/check.out", "001/pw.out", "001/metrics.json"]:
        if (root / name).exists():
            print(name, (root / name).read_text(errors="replace")[-2000:], flush=True)
    campaign.stop(root, True)
    raise TimeoutError(root)


def run(tmp):
    m = probe()
    print(m, flush=True)
    path = project.create(tmp / "test project")
    original = path.read_bytes()
    plan = campaign.prepare(path, meshes="2,4")
    root = campaign.submit(plan)
    assert campaign.submit(plan) == root
    state = wait(root)
    assert path.read_bytes() == original == (root / "source.in").read_bytes()
    with (root / "results.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2
    for size, row, attempt in zip([2, 4], rows, state["rows"], strict=True):
        # Independent reference in an unrelated working directory.
        d = tmp / str(size)
        d.mkdir()
        source = original.decode().replace("../../pseudos/", str(path.parents[2] / "pseudos") + "/")
        source = source.replace("2 2 2 0 0 0", f"{size} {size} {size} 0 0 0")
        (d / "ref.in").write_text(source)
        with (d / "ref.out").open("wb") as f:
            subprocess.run(
                [m["pw"], "-in", "ref.in"],
                cwd=d,
                env=dict(
                    os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", **transport_env()
                ),
                check=True,
                stdout=f,
                stderr=subprocess.STDOUT,
            )
        result = evidence(d / "ref.out")
        print("Reference", size, result, flush=True)
        assert result["converged"] and result["done"]
        assert math.isclose(float(row["energy_ry"]), result["final"], abs_tol=2e-6, rel_tol=0)
        assert attempt["verdict"] == "converged"
    assert (root / "energy.png").stat().st_size > 2000
    assert reports.suggestions(root)
    if m["cpus"] >= 2:
        other = campaign.submit(campaign.prepare(path, ranks=2))
        mpi = wait(other)["rows"][0]
        assert math.isclose(mpi["energy_ry"], float(rows[0]["energy_ry"]), abs_tol=2e-6, rel_tol=0)
        print("Two-rank result", mpi["energy_ry"])
    from qeloom import continuation

    new = campaign.submit(continuation.extend(root, "6", target=1.0))
    more = wait(new)
    assert [r["state"] for r in more["rows"]] == ["reused", "reused", "exited"]
    props = campaign.submit(
        campaign.prepare(
            path, workflow=dict(steps="relax,charge,bands,dos,pdos", grid=4, empty=4, spacing=0.16)
        )
    )
    wait(props)
    data = read(props / "001/stages/properties.json")
    assert len(data["bands"]["ev"]) > 3 and len(data["density"]) > 1
    assert (props / "001/stages/properties.html").stat().st_size > 50000
    print("Property pipeline and verified continuation passed", flush=True)
    campaign.scratch(root, remove=True)
    assert not (root / "001/scratch").exists()
    assert reports.generate(root, read(root / "state.json")).is_file()
    print("Real QE checks passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder))
