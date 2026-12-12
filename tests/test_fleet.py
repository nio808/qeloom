import json
import time

import pytest

from qeloom import fleet, peer
from qeloom.store import read


@pytest.mark.parametrize("name", ["-oOther", "localhost;echo", "bad/host", "x y", "$(test)", ""])
def test_host_is_alias_only(name):
    with pytest.raises(ValueError):
        peer.call(name, "hello")


def test_transport_integrity(tmp_path):
    record = peer.pack(b"safe")
    with pytest.raises(ValueError):
        peer.install_files(tmp_path, {"../escape": record})
    with pytest.raises(ValueError):
        peer.install_files(tmp_path, {"a": dict(record, body="AAAA")})
    peer.install_files(tmp_path, {"a": record})
    with pytest.raises(ValueError):
        peer.install_files(tmp_path, {"a": peer.pack(b"different")})


def test_alias_registration(sample, monkeypatch):
    def ssh(cmd, **kw):
        assert cmd[-2] == "workstation" and "-oStrictHostKeyChecking=yes" in cmd
        assert json.loads(kw["input"])["op"] == "hello"
        from subprocess import CompletedProcess

        return CompletedProcess(cmd, 0, b'{"result": {"hostname":"mac"}}')

    monkeypatch.setattr(peer.subprocess, "run", ssh)
    assert peer.register("workstation")["hostname"] == "mac"
    root, tasks, files = fleet.build(sample, "local,workstation", meshes="2,4,6")
    assert [t["host"] for t in tasks] == ["local", "workstation", "local"]
    assert "4 4 4 0 0 0" in files[tasks[1]["id"]]


def test_fresh_submission_only_once_after_loss(sample, monkeypatch):
    root = fleet.dispatch(fleet.build(sample), True)
    (root / "pause").unlink()
    calls = []

    def offline(host, op, **kwargs):
        calls.append(op)
        raise TimeoutError("connection lost")

    monkeypatch.setattr(peer, "call", offline)
    fleet.work(root)
    fleet.work(root)
    assert calls == ["submit", "status"]
    assert fleet.rows(root)[0][1]["state"] == "unknown"


def test_real_queue_with_stub_engine(sample):
    root = fleet.dispatch(fleet.build(sample, meshes="2,4"), paused=True)
    fleet.control(root, "first", 2)
    assert fleet.rows(root)[1][1]["priority"] < 0
    fleet.control(root, "skip", 2)
    fleet.control(root, "resume")
    for _ in range(180):
        if (root / "comparison.html").exists():
            break
        time.sleep(0.2)
    tasks = fleet.rows(root)
    assert tasks[0][1]["state"] == "completed", fleet.overview(root)
    assert tasks[1][1]["state"] == "skipped"
    assert (root / "comparison.html").exists()
    assert read(tasks[0][0] / tasks[0][1]["id"] / "results.json")[0]["energy_ry"] == -2


def test_slurm_receipt(sample, monkeypatch):
    def sbatch(cmd, **kw):
        assert cmd[:2] == ["sbatch", "--parsable"]
        assert "--nodes=1" in cmd and "--ntasks=2" in cmd
        assert "--wait" in kw["input"]
        return "4242;local\n"

    monkeypatch.setattr(peer.subprocess, "check_output", sbatch)
    args = dict(
        slurm=True,
        id="a" * 32,
        input=peer.pack(sample.read_bytes()),
        pseudos={},
        ranks=2,
        threads=1,
    )
    assert peer.call("local", "submit", **args)["job"] == "4242"
    monkeypatch.setattr(
        peer.subprocess, "check_output", lambda *args, **kwargs: pytest.fail("duplicate")
    )
    assert peer.call("local", "submit", **args)["job"] == "4242"
