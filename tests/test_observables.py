from types import SimpleNamespace
from xml.etree.ElementTree import fromstring

import pytest

from qeloom import analysis, peer
from qeloom.observables import path_gap
from qeloom.store import home, read


def test_volume_sweep_preserves_original(sample):
    source = sample.read_text()
    plan = analysis.volume_plan(sample, "90,95,100,105,110")
    assert len(plan["points"]) == 5
    assert plan["axis"] == "volume"
    assert "celldm(1) = 10.26" in plan["points"][2]["input"]
    assert "celldm(1) = 10.26" not in plan["points"][0]["input"]
    assert sample.read_text() == source
    with pytest.raises(ValueError):
        analysis.volume_plan(sample, "90,100,110")
    sample.write_text(source.replace("ATOMIC_POSITIONS alat", "ATOMIC_POSITIONS angstrom"))
    with pytest.raises(ValueError):
        analysis.volume_plan(sample, "90,95,100,105,110")


def test_path_classification():
    root = fromstring(
        "<o><band_structure><nelec>2</nelec><occupations_kind>fixed</occupations_kind></band_structure></o>"
    )
    path = dict(ev=[[-1, 4], [0.5, 2]], coords=[[0, 0, 0], [0, 0.5, 0]], labels=["GAMMA", "X"])
    states = [fromstring("<k><occupations>1 0</occupations></k>") for i in range(2)]
    gap = path_gap(root, path, states)
    assert gap["ev"] == 1.5 and gap["vbm"]["label"] == "X"
    states[0].find("occupations").text = ".5 .5"
    assert "ev" not in path_gap(root, path, states)
    root.find("band_structure/occupations_kind").text = "smearing"
    assert "ev" not in path_gap(root, path, states)


def test_remote_launcher(sample, monkeypatch):
    def invoke(cmd, **kwargs):
        assert cmd[-1] == "wsl.exe -d Ubuntu-24.04 --cd ~ --exec ./.local/bin/qeloom peer"
        return SimpleNamespace(returncode=0, stdout=b'{"result":{"version":"1.0.0"}}')

    monkeypatch.setattr(peer.subprocess, "run", invoke)
    peer.register("pc", "windows")
    assert read(home() / "peers/pc.json")["transport"] == "windows"
    peer.call("pc", "hello")
    with pytest.raises(ValueError):
        peer.register("pc", "other")


def test_workflow_fanout(sample):
    from qeloom import fleet

    _, tasks, _ = fleet.build(sample, meshes="2,4", steps="charge,bands,dos,pdos", grid=4)
    assert all(t["workflow"]["grid"] == 4 for t in tasks)
    with pytest.raises(ValueError):
        fleet.build(sample, steps="pdos")


def test_local_explanation_never_runs_commands(sample, monkeypatch):
    import io
    import json

    from qeloom import insights

    monkeypatch.setattr(insights, "diagnosis", lambda root: "Missing input")

    def query(req, timeout):
        assert req.full_url == "http://127.0.0.1:11434/api/generate"
        assert json.loads(req.data)["prompt"] == "Missing input"
        return io.BytesIO(b'{"response":"Check your input."}')

    monkeypatch.setattr(insights, "build_opener", lambda *a: SimpleNamespace(open=query))
    assert insights.explain(sample, "local-test").endswith("Check your input.")
