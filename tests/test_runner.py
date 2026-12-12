import os
import signal
import time

import pytest

from qeloom import campaign, reports
from qeloom.store import Busy, read


def until(root, condition):
    for _ in range(300):
        s = campaign.snapshot(root)
        if condition(s):
            return s
        time.sleep(0.05)
    raise TimeoutError(root)


def finished(root):
    return until(root, lambda s: s["state"] not in campaign.ACTIVE)


@pytest.mark.parametrize(
    "mode,verdict",
    [
        ("truncated", "invalid"),
        ("missing", "invalid"),
        ("wrong", "invalid"),
        ("nonzero", "invalid"),
        ("fail", "unconverged"),
        ("setup", "setup failed"),
    ],
)
def test_bad_output(sample, monkeypatch, mode, verdict):
    monkeypatch.setenv("STUB", mode)
    root = campaign.submit(campaign.prepare(sample))
    state = finished(root)
    assert state["state"] == "failed", state
    assert state["rows"][0]["verdict"] == verdict
    assert not (root / "results.csv").exists()


def test_receipts_cleanup_and_tamper(sample):
    plan = campaign.prepare(sample)
    root = campaign.submit(plan)
    assert campaign.submit(plan) == root
    state = finished(root)
    assert state["state"] == "completed"
    assert state["rows"][0]["energy_ry"] == -2
    assert (root / "report.html").is_file()
    assert {label for label, _ in reports.suggestions(root)} == {
        "Performance",
        "Total energy",
        "Iteration energy",
        "Estimated SCF accuracy",
    }
    assert reports.visualize(("Performance", root)).is_file()
    assert campaign.scratch(root)["paths"]
    foreign = root / "001/scratch/user-notes.txt"
    foreign.write_text("keep")
    with pytest.raises(ValueError, match="Unrecognized"):
        campaign.scratch(root, True)
    assert foreign.read_text() == "keep"
    foreign.unlink()
    campaign.scratch(root, True)
    assert (root / "001/result.xml").exists()
    assert not (root / "001/scratch").exists()
    assert reports.generate(root, state).is_file()
    (root / "001/pw.out").write_text("JOB DONE.")
    with pytest.raises(ValueError):
        reports.generate(root, state)


@pytest.mark.parametrize("force", [True, False])
def test_detached_stop_and_admission(sample, monkeypatch, force):
    monkeypatch.setenv("STUB", "slow")
    plan = campaign.prepare(sample)
    root = campaign.submit(plan)
    until(root, lambda s: (root / "001/pw.process.json").exists())
    with pytest.raises(Busy):
        campaign.submit(campaign.prepare(sample))
    with pytest.raises(Busy):
        campaign.scratch(root, True)
    campaign.stop(root, force)
    assert finished(root)["state"] == "stopped"


def test_lost_controller(sample, monkeypatch):
    monkeypatch.setenv("STUB", "slow")
    plan = campaign.prepare(sample)
    root = campaign.submit(plan)
    state = until(root, lambda s: (root / "001/pw.process.json").exists())
    pid = state["controller"]["pid"]
    os.kill(pid, signal.SIGKILL)
    assert campaign.submit(plan) == root
    assert campaign.snapshot(root)["state"] == "running"
    campaign.stop(root, True)
    assert finished(root)["state"] == "interrupted"
    assert read(root / "001/pw.exit.json")["stop_requested"]
