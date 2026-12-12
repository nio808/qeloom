import time
import zipfile

import pytest

from qeloom import campaign, continuation, insights, materials, pipeline, project
from qeloom.store import sha
from qeloom.ui import Workbench


def wait(root):
    for _ in range(150):
        if campaign.snapshot(root)["state"] not in campaign.ACTIVE:
            return
        time.sleep(0.2)
    pytest.fail(str(root))


def test_extend_guard_and_export(sample):
    plan = campaign.prepare(sample, meshes="2,4")
    root = campaign.submit(plan)
    wait(root)
    extended = continuation.extend(root, "4,6", 1)
    assert "reuse" in extended["points"][0]
    sample.write_text(sample.read_text().replace("16.0", "20.0"))
    with pytest.raises(ValueError, match="changed"):
        continuation.extend(root, "4,6", 1)
    with zipfile.ZipFile(insights.bundle(root)) as archive:
        assert "SHA256.json" in archive.namelist()
        assert not any("/scratch/" in n for n in archive.namelist())
    with pytest.raises(ValueError):
        continuation.checkpoint(root)
    (root / "001/pw.out").write_text("edited")
    with pytest.raises(ValueError):
        continuation.extend(root, "4,6", 1)


def test_pipeline_dependencies(sample):
    with pytest.raises(ValueError, match="PDOS"):
        campaign.prepare(sample, workflow={"steps": "pdos"})
    with pytest.raises(ValueError, match="ordered"):
        campaign.prepare(sample, workflow={"steps": "bands,relax"})
    with pytest.raises(ValueError, match="ordered"):
        campaign.prepare(sample, meshes="2,4", workflow={"steps": "relax"})
    with pytest.raises(ValueError):
        campaign.prepare(sample, disk=float("nan"))
    inp = pipeline.read_input(sample)
    rendered = pipeline.rewrite(
        inp, "nscf", kcard="K_POINTS automatic\n6 6 6 0 0 0", settings={"nbnd": 8}
    )
    assert "calculation = 'nscf'" in rendered and "6 6 6 0 0 0" in rendered
    assert "nbnd=8" in rendered and "&IONS" not in rendered


def test_materials_local(tmp_path, monkeypatch):
    from ase.build import bulk

    def install(folder, elements, family):
        folder.mkdir()
        (folder / "Si.upf").write_text('<PP_HEADER element="Si"/>')
        return dict(species={"Si": {"filename": "Si.upf"}}, ecutwfc=40, ecutrho=320)

    monkeypatch.setattr(materials, "install", install)
    for fmt in ("cif", "vasp"):
        source = tmp_path / ("Si." + fmt)
        bulk("Si", "diamond", a=5.43).write(source)
        before = sha(source)
        file = materials.convert(source, tmp_path / fmt)
        assert pipeline.read_input(file).nat == 2
        assert sha(source) == before
        with pytest.raises(ValueError):
            materials.convert(source, tmp_path / fmt)


async def test_lab_fleet_form(sample):
    app = Workbench(project.project(sample))
    async with app.run_test(size=(100, 34)) as p:
        await p.pause(0.4)
        await p.press("f6")
        assert app.value("lab-value-0") == str(sample)
        await p.press("f7")
        await p.click("#quick-dispatch")
        await p.pause(0.2)
        assert app.value("fleet-value-0") == str(sample)
        app.widget("fleet-value-7").value = "paused"
        await p.click("#fleet-go")
        await p.pause(0.4)
        assert len(app.screen_stack) > 1
        await p.click("#yes")
        await p.pause(0.6)
        assert app.widget("pool-grid").row_count == 1
        assert "PAUSED" in str(app.widget("pool-caption").content)


async def test_timer_while_fleet_is_unmounting(sample):
    app = Workbench(project.project(sample))
    async with app.run_test(size=(100, 34)) as pilot:
        await pilot.press("f7")
        await pilot.click("#quick-queue")
        await pilot.pause(0.25)
        await app.widget("pool-grid").remove()
        app.tick()
