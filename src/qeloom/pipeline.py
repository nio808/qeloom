"""One fresh SCF followed by explicit, serial property dependencies in the same point."""

import os
import re
import signal
import subprocess
from pathlib import Path

from defusedxml import ElementTree

from .inputs import TOKEN, mask, number, read_input
from .science import validate
from .store import atomic, now, read, save, sha, tail
from .supervisor import check_limits


def check(inp, options, machine, points):
    stages = options["steps"].replace(" ", "").split(",")
    if (
        not stages
        or stages != [s for s in ("relax", "charge", "bands", "dos", "pdos") if s in stages]
        or len(points) != 1
    ):
        raise ValueError("Select ordered steps from relax,charge,bands,dos,pdos with one SCF.")
    if "pdos" in stages and "dos" not in stages:
        raise ValueError("PDOS requires the DOS step.")
    if "dos" in stages and "degauss" in inp.fields:
        raise ValueError("The tetrahedra DOS preset requires a source without explicit degauss.")
    fields = inp.fields
    if (
        not inp.grid
        or fields.get("nspin", "1") != "1"
        or "noncolin" in fields
        or "lspinorb" in fields
        or "lelfield" in fields
        or "nbnd_cond" in fields
        or fields.get("disk_io", "").lower() in {"none", "nowf", "minimal"}
    ):
        raise ValueError(
            "Property pipelines require nonmagnetic bulk, automatic k-points and saved wavefunctions."
        )
    if "relax" in stages:
        position_lines = re.split(r"(?mi)^\s*ATOMIC_POSITIONS[^\n]*\n", inp.original)[
            1
        ].splitlines()[: inp.nat]
        if len(position_lines) != inp.nat or any(
            len(line.split("!")[0].split()) != 4 for line in position_lines
        ):
            raise ValueError("Relaxation requires contiguous, unconstrained coordinates.")
    count = int(options.get("grid", 6))
    extra = int(options.get("empty", 6))
    spacing = float(options.get("spacing", 0.08))
    if not 2 <= count <= 128 or not 1 <= extra <= 1024 or not 0.005 <= spacing <= 1:
        raise ValueError(
            "Use DOS grid 2–128, additional bands 1–1024 and spacing 0.005–1 inverse Å."
        )
    tools = {}
    for key, tool in (
        ("charge", "pp.x"),
        ("bands", "bands.x"),
        ("dos", "dos.x"),
        ("pdos", "projwfc.x"),
    ):
        if key in stages:
            file = Path(machine["pw"]).with_name(tool)
            if not file.is_file() or not os.access(file, os.X_OK):
                raise ValueError("Missing matching executable " + tool)
            tools[str(file)] = sha(file)
    return dict(steps=",".join(stages), grid=count, empty=extra, spacing=spacing, tools=tools)


def xml_data(file, kind, nat):
    root = ElementTree.parse(file).getroot()
    for e in root.iter():
        e.tag = e.tag.split("}")[-1]
    if (
        root.findtext("exit_status", "").strip() != "0"
        or root.findtext("input/control_variables/calculation", "").strip() != kind
    ):
        raise ValueError("Unexpected QE XML status or calculation for " + kind)
    output = root.find("output")
    structure = output.find("atomic_structure")
    if int(structure.attrib["nat"]) != nat or len(structure.find("atomic_positions")) != nat:
        raise ValueError("Structure size changed.")
    if kind == "relax":
        for mode in ("opt_conv", "scf_conv"):
            if output.findtext(
                "convergence_info/" + mode + "/convergence_achieved", ""
            ).strip().lower() not in ("1", "true"):
                raise ValueError("Relaxation lacks verified " + mode)
    return output


def structure(output):
    atom = output.find("atomic_structure")

    def vector(el):
        values = [number(x) for x in el.text.split()]
        if len(values) != 3:
            raise ValueError("Expected three coordinates.")
        return values

    return dict(
        cell=[vector(a) for a in atom.find("cell")],
        positions=[vector(a) for a in atom.find("atomic_positions")],
        names=[a.attrib["name"] for a in atom.find("atomic_positions")],
    )


def path_for(model, spacing):
    import numpy as np
    import seekpath

    cell = np.array(model["cell"]) * 0.529177210903
    frac = np.array(model["positions"]) @ np.linalg.inv(model["cell"])
    labels = [model["names"].index(n) + 1 for n in model["names"]]
    k = seekpath.get_explicit_k_path_orig_cell((cell, frac, labels), reference_distance=spacing)
    if k.get("is_supercell"):
        raise ValueError("Select a primitive bulk cell for automatic band paths.")
    coords = k["explicit_kpoints_rel"]
    if len(coords) > 3000:
        raise ValueError("The requested band path is too large.")
    lines = ["K_POINTS crystal", str(len(coords))]
    lines.extend(" ".join(f"{v:.14g}" for v in p) + " 1.0" for p in coords)
    return "\n".join(lines), dict(
        labels=k["explicit_kpoints_labels"],
        x=k["explicit_kpoints_linearcoord"].tolist(),
        coords=coords.tolist(),
        segments=k["explicit_segments"],
    )


def rewrite(inp, kind, positions=None, kcard=None, settings=None):
    """Only replace selected scalar spans and whole supported cards."""
    text = inp.original
    masked = TOKEN.sub(mask, text)
    ops = []
    for group, values in {
        "control": {"calculation": "'" + kind + "'"},
        "system": settings or {},
    }.items():
        start = re.search(r"(?im)^[ \t]*&" + group + r"\b", masked).end()
        add = ""
        for key, value in values.items():
            if key in inp.spans:
                ops.append((*inp.spans[key], str(value)))
            else:
                add += f"\n {key}={value},"
        if add:
            ops.append((start, start, add))
    if kind == "relax":
        end = re.search(r"(?im)^[ \t]*&electrons\b[^/]*/", masked).end()
        ops.append((end, end, "\n&IONS\n ion_dynamics='bfgs',\n/\n"))
    if positions:
        body = ["ATOMIC_POSITIONS bohr"]
        for name, xyz in zip(positions["names"], positions["positions"], strict=True):
            body.append(name + " " + " ".join(f"{x:.15g}" for x in xyz))
        match = re.search(
            r"(?mi)^[ \t]*ATOMIC_POSITIONS[^\n]*(?:\n[^\n]+){" + str(inp.nat) + "}", masked
        )
        ops.append((*match.span(), "\n".join(body)))
    if kcard:
        match = re.search(r"(?mi)^[ \t]*K_POINTS[^\n]*\n[ \t]*\d+[^\n]*", masked)
        if not match or not match.start() <= inp.spans["grid"][0] < match.end():
            raise ValueError("Place the automatic grid immediately after K_POINTS.")
        ops.append((*match.span(), kcard))
    for a, b, value in sorted(ops, reverse=True):
        text = text[:a] + value + text[b:]
    return text


def execute(root, plan, d, lease, notify):
    import numpy as np

    from .spectra import products

    config = plan["workflow"]
    steps = config["steps"].split(",")
    job = plan["launch"]
    started = read(root / "state.json")["start_time"]
    env = dict(os.environ, **job["env"])
    pw = Path(plan["machine"]["pw"])
    env["PATH"] = str(pw.parent) + os.pathsep + env.get("PATH", "")
    prefix = plan["prefix"]
    nat = plan["nat"]
    inp = read_input(d / "pw.in")
    out = d / "stages"
    out.mkdir()
    records = []

    def run(name, body, tool="pw.x", kind=None):
        check_limits(root, plan, started)
        if any((root / s).exists() for s in ("stop", "cancel")):
            raise ValueError("Stopped before " + name)
        for binary, key in {**job["binaries"], **config["tools"]}.items():
            if sha(Path(binary)) != key:
                raise ValueError("A workflow executable changed.")
        for file, spec in plan["pseudos"].items():
            if sha(d / "pseudos" / file) != spec["sha256"]:
                raise ValueError("Pseudopotential changed during workflow.")
        notify(name)
        folder = out / name
        folder.mkdir()
        src = folder / "pw.in"
        log = folder / "pw.out"
        atomic(src, body.encode())
        cmd = [
            *(job["command"][:-3] if tool == "pw.x" else []),
            str(pw.with_name(tool)),
            "-in",
            str(src.relative_to(d)),
        ]
        xml = d / "scratch" / (prefix + ".save/data-file-schema.xml")
        prior = sha(xml) if xml.exists() else None
        meta = dict(name=name, started=now(), command=cmd, input_sha256=sha(src), parent_xml=prior)
        save(folder / "launch.json", meta)
        with log.open("xb") as handle:
            proc = subprocess.Popen(
                cmd,
                cwd=d,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env=env,
                pass_fds=(lease,),
            )
            try:
                while proc.poll() is None:
                    check_limits(root, plan, started)
                    if (root / "cancel").exists():
                        os.killpg(proc.pid, signal.SIGKILL)
                    elif (root / "stop").exists() and tool == "pw.x":
                        (d / (prefix + ".EXIT")).touch()
                    try:
                        proc.wait(timeout=0.5)
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
        meta.update(code=proc.returncode, finished=now(), log_sha256=sha(log))
        save(folder / "exit.json", meta)
        if (
            proc.returncode
            or "JOB DONE." not in tail(log)
            or (root / "stop").exists()
            or (root / "cancel").exists()
        ):
            raise ValueError("Workflow stopped at " + name + ". Inspect " + str(log))
        result = None
        if kind:
            if sha(xml) == prior:
                raise ValueError("No new XML for " + name)
            atomic(folder / "result.xml", xml.read_bytes())
            result = xml_data(folder / "result.xml", kind, nat)
            meta.update(xml_sha256=sha(folder / "result.xml"))
        records.append(meta)
        save(out / "stages.json", records)
        return result

    model = xml_data(d / "result.xml", "scf", nat)
    coords = None
    data = dict(initial=structure(model), steps=steps)
    if "relax" in steps:
        relaxed = run("relax", rewrite(inp, "relax"), kind="relax")
        coords = structure(relaxed)
        model = run("final-scf", rewrite(inp, "scf", coords), kind="scf")
        proof = validate(out / "final-scf", plan["points"][0], nat, 0)
        if proof["verdict"] != "converged":
            raise ValueError("Final SCF failed validation.")
        data["final_energy_ry"] = proof["energy_ry"]
        data["relaxed"] = coords
        rootxml = ElementTree.parse(out / "relax/result.xml").getroot()
        data["trajectory"] = [
            structure(el)
            for el in rootxml.findall("step")
            if el.find("atomic_structure") is not None
        ] + [coords]
    if "charge" in steps:
        run(
            "charge",
            f"&INPUTPP\n prefix='{prefix}', outdir='./scratch/', filplot='scratch/rho', plot_num=0\n/\n&PLOT\n nfile=1, filepp(1)='scratch/rho', iflag=3, output_format=6, fileout='stages/density.cube'\n/\n",
            "pp.x",
        )
    bs = model.find("band_structure")
    nbnd = int(bs.findtext("nbnd")) + config["empty"]
    if "bands" in steps:
        kcard, path = path_for(structure(model), config["spacing"])
        result = run("bands", rewrite(inp, "bands", coords, kcard, {"nbnd": nbnd}), kind="bands")
        states = result.findall("band_structure/ks_energies")
        values = [
            [number(x) * 27.211386245988 for x in s.findtext("eigenvalues").split()] for s in states
        ]
        if len(values) != len(path["x"]) or any(len(v) != nbnd for v in values):
            raise ValueError("Incomplete eigenvalues for requested band path.")
        run(
            "bands-x",
            f"&BANDS\n prefix='{prefix}', outdir='./scratch/', filband='stages/bands.dat', lsym=.false., no_overlap=.true.\n/\n",
            "bands.x",
        )
        gnu = np.loadtxt(out / "bands.dat.gnu", ndmin=2)
        if gnu.shape != (nbnd * len(values), 2) or not np.allclose(
            gnu[:, 1].reshape(nbnd, -1).T, values, atol=0.002, rtol=0
        ):
            raise ValueError("bands.x and XML eigenvalues disagree.")
        data["bands"] = dict(path, ev=values)
        from .observables import path_gap

        data["path_gap"] = path_gap(result, data["bands"], states)
    if "dos" in steps:
        n = config["grid"]
        grid = "K_POINTS automatic\n" + f"{n} {n} {n} 0 0 0"
        if "degauss" in inp.fields:
            raise ValueError(
                "The tetrahedra DOS preset requires an input without explicit degauss."
            )
        result = run(
            "nscf",
            rewrite(inp, "nscf", coords, grid, {"nbnd": nbnd, "occupations": "'tetrahedra'"}),
            kind="nscf",
        )
        if int(result.findtext("band_structure/nbnd")) != nbnd:
            raise ValueError("NSCF band count differs from plan.")
        run(
            "dos",
            f"&DOS\n prefix='{prefix}', outdir='./scratch/', fildos='stages/dos.dat', DeltaE=0.05\n/\n",
            "dos.x",
        )
        if "pdos" in steps:
            run(
                "pdos",
                f"&PROJWFC\n prefix='{prefix}', outdir='./scratch/', filpdos='stages/projection', DeltaE=0.05\n/\n",
                "projwfc.x",
            )
    notify("Building property plots")
    return products(out, data)
