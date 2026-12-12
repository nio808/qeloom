import sys

import pytest

from qeloom import project
from qeloom.setup import PSEUDO

FAKE = '''import os, time, sys
from pathlib import Path
name=sys.argv[-1]
mode=os.getenv("STUB","ok")
print("Program PWSCF v.7.6",flush=True)
if name=="check.in":
    if mode=="setup":
        sys.exit(1)
    print("JOB DONE.")
    sys.exit()
if mode=="delay":
    time.sleep(1)
if mode=="slow":
    for _ in range(200):
        if Path("silicon.EXIT").exists():
            sys.exit()
        time.sleep(.05)
print("iteration #  1")
print("total energy = -1.2 Ry")
print("estimated scf accuracy < 0.1 Ry")
print("iteration #  2")
print("! total energy = -2.0 Ry")
print("estimated scf accuracy < 0.005 Ry")
print("convergence not achieved" if mode=="fail" else "convergence has been achieved in 2 iterations")
print("JOB DONE.")
if mode=="missing":
    sys.exit()
d=Path("scratch/silicon.save")
d.mkdir()
xml="""<espresso><input><control_variables><calculation>scf</calculation></control_variables>
<k_points_IBZ><monkhorst_pack nk1="2" nk2="2" nk3="2" k1="0" k2="0" k3="0"/></k_points_IBZ>
<basis><ecutwfc>8</ecutwfc></basis></input><output>
<atomic_structure nat="2"/><convergence_info><scf_conv><convergence_achieved>true</convergence_achieved>
<n_scf_steps>2</n_scf_steps></scf_conv></convergence_info><total_energy><etot>-1</etot></total_energy>
</output><exit_status>0</exit_status></espresso>"""
if mode=="wrong":
    xml=xml.replace(">-1<",">-3<")
(d/"data-file-schema.xml").write_text(xml[:80] if mode=="truncated" else xml)
if mode=="nonzero":
    sys.exit(3)
'''


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setenv("QELOOM_HOME", str(tmp_path / "registry"))
    fake = tmp_path / "pw.x"
    fake.write_text("#!" + sys.executable + "\n" + FAKE)
    fake.chmod(0o700)
    monkeypatch.setenv("QELOOM_PW", str(fake))
    path = project.create(tmp_path / "project", fetch=False)
    (tmp_path / "project/pseudos" / PSEUDO).write_text('<PP_HEADER element="Si"/>')
    return path
