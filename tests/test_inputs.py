import pytest

from qeloom import campaign, project
from qeloom.inputs import read_input
from qeloom.science import satisfied
from qeloom.store import clean


def test_preserve(sample):
    raw = (
        sample.read_text()
        .replace("2 2 2 0 0 0", "2 2 2 1 0 1 ! shift")
        .replace("calculation =", "title='a!b/c', ! outdir='ignore'\n calculation =")
        .replace("\n", "\r\n")
    )
    sample.write_bytes(raw.encode())
    plan = campaign.prepare(sample, meshes="4x4x2,6x6x2")
    p = plan["points"][0]
    assert "4 4 2 1 0 1 ! shift\r\n" in p["input"]
    assert "title='a!b/c', ! outdir='ignore'" in p["input"]
    assert "nstep = 0" in p["check"] and "nstep" not in p["input"]
    assert sample.read_bytes() == raw.encode()
    assert project.discover(project.project(sample)) == [sample]
    with pytest.raises(ValueError):
        project.create(project.project(sample), fetch=False)


@pytest.mark.parametrize(
    "before,after",
    [
        ("scf'", "relax'"),
        ("prefix = 'silicon'", "prefix='../a'"),
        ("nat = 2", "nat = 1"),
        ("ntyp = 1", "ntyp = 2"),
        ("Si.pz-vbc.UPF", "../bad.UPF"),
        ("outdir =", "outdir='oops', outdir="),
        ("2 2 2 0 0 0", "0 2 2 0 0 0"),
    ],
)
def test_invalid(sample, before, after):
    sample.write_text(sample.read_text().replace(before, after))
    with pytest.raises(ValueError):
        read_input(sample)


def test_cutoffs_and_tolerance(sample):
    points = campaign.prepare(sample, cutoffs="20,30,40", tolerance=0.1)["points"]
    assert points[1]["cutoff"] == 30 and "ecutwfc = 30" in points[1]["input"]
    assert not satisfied([{}, {"delta_mev_atom": 0.05}], 0.1)
    assert satisfied([{}, {"delta_mev_atom": 0.05}, {"delta_mev_atom": 0.02}], 0.1)
    for args in (
        dict(meshes="4,2,6", tolerance=1),
        dict(cutoffs="nan"),
        dict(ranks=0),
        dict(threads=999999),
        dict(memory=-1),
    ):
        with pytest.raises(ValueError):
            campaign.prepare(sample, **args)


def test_changed_source_rejected(sample):
    plan = campaign.prepare(sample)
    sample.write_text("edited")
    with pytest.raises(ValueError, match="changed"):
        campaign.submit(plan)
    assert "\x1b" not in clean("\x1b[31m")
