"""Versioned, fail-closed interpretation of PWSCF evidence."""

import math
import re
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .inputs import NUM, number
from .store import sha

PARSER = "pw-scf/1"
MEV_PER_RY = 13605.693122994
ENERGY = re.compile(r"^\s*(!?)\s*total energy\s*=\s*(" + NUM + r")\s+Ry", re.IGNORECASE)
ACCURACY = re.compile(r"estimated scf accuracy\s*[<=]+\s*(" + NUM + r")\s+Ry", re.IGNORECASE)
ITERATION = re.compile(r"iteration #\s*(\d+)", re.IGNORECASE)


def trace(lines):
    step = 0
    for line in lines:
        if m := ITERATION.search(line):
            step = int(m[1])
        elif m := ACCURACY.search(line):
            yield "accuracy", step, number(m[1])
        elif m := ENERGY.search(line):
            yield "energy", step, number(m[2])


def evidence(log):
    result = {
        "done": False,
        "failed": False,
        "converged": False,
        "final": None,
        "version": "unknown",
    }
    with log.open(errors="replace") as lines:
        for line in lines:
            if m := re.search(r"Program PWSCF\s+v\.(\S+)", line):
                result["version"] = m[1]
            if m := ENERGY.search(line):
                if m[1]:
                    result["final"] = number(m[2])
            result["done"] |= line.strip() == "JOB DONE."
            result["converged"] |= "convergence has been achieved" in line.lower()
            result["failed"] |= "convergence not achieved" in line.lower()
    return result


def validate(folder, point, nat, code):
    try:
        info = evidence(folder / "pw.out")
        if info["failed"]:
            return {
                "verdict": "unconverged",
                "reason": "Electronic SCF did not converge. Inspect pw.out.",
            }
        if code:
            raise ValueError(f"pw.x exited with code {code}. See pw.out.")
        if not info["done"] or not info["converged"] or info["final"] is None:
            raise ValueError("Missing completion, convergence or final energy in pw.out.")
        xml = folder / "result.xml"
        root = ElementTree.parse(xml).getroot()
        for el in root.iter():
            el.tag = el.tag.split("}")[-1]
        if root.findtext("exit_status", "0").strip() != "0":
            raise ValueError("Non-zero XML exit status.")
        if root.findtext("input/control_variables/calculation", "").strip() != "scf":
            raise ValueError("XML does not describe SCF.")
        scf = "output/convergence_info/scf_conv/"
        if root.findtext(scf + "convergence_achieved", "").strip().lower() not in ("true", "1"):
            raise ValueError("XML has no positive SCF convergence verdict.")
        if int(root.find("output/atomic_structure").attrib["nat"]) != nat:
            raise ValueError("Atom count differs from the plan.")
        if point["grid"]:
            grid = root.find("input/k_points_IBZ/monkhorst_pack")
            keys = ("nk1", "nk2", "nk3", "k1", "k2", "k3")
            if grid is None or [int(grid.attrib[k]) for k in keys] != list(point["grid"]):
                raise ValueError("XML k-point mesh or shifts differ from the plan.")
        ecut = 2 * number(root.findtext("input/basis/ecutwfc", ""))
        if not math.isclose(ecut, point["cutoff"], rel_tol=1e-7):
            raise ValueError("XML cutoff differs from the plan.")
        ry = 2 * number(root.findtext("output/total_energy/etot", ""))
        if not math.isclose(ry, info["final"], rel_tol=0, abs_tol=2e-6):
            raise ValueError("Log and XML total energies disagree.")
        return {
            "verdict": "converged",
            "energy_ry": ry,
            "iterations": int(root.findtext(scf + "n_scf_steps", "")),
            "version": info["version"],
            "parser": PARSER,
            "xml_sha256": sha(xml),
            "log_sha256": sha(folder / "pw.out"),
        }
    except (
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        OSError,
        ParseError,
        DefusedXmlException,
    ) as exc:
        return {"verdict": "invalid", "reason": f"Validation failed: {exc}"}


def satisfied(rows, tolerance):
    return bool(
        tolerance
        and len(rows) >= 3
        and all(
            r.get("delta_mev_atom") is not None and r["delta_mev_atom"] <= tolerance
            for r in rows[-2:]
        )
    )
