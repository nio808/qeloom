"""Validated built-in analysis and opt-in Python entry points for additional tools."""

import math
import re
from importlib.metadata import entry_points

from . import campaign, reports
from .inputs import NUM, TOKEN, mask, number, read_input
from .store import read, save, sha


def volume_plan(path, percent, ranks=1, threads=1):
    values = [number(x) for x in percent.split(",")]
    if (
        not 5 <= len(values) <= 40
        or not all(50 <= x <= 150 for x in values)
        or sorted(set(values)) != values
    ):
        raise ValueError("Supply 5–40 increasing volume percentages between 50 and 150.")
    inp = read_input(path)
    plan = campaign.prepare(path, ranks=ranks, threads=threads)
    if plan["source_sha256"] != sha(inp.source):
        raise ValueError("Source changed.")

    def scale(text, ratio):
        masked = TOKEN.sub(mask, text)
        if not re.search(r"(?im)^[ \t]*ATOMIC_POSITIONS[ \t]+[({]?(?:alat|crystal)\b", masked):
            raise ValueError("Volume scaling needs explicit crystal or alat positions.")
        if inp.fields.get("ibrav", "0") == "0":
            cell = re.search(
                r"(?mi)^[ \t]*CELL_PARAMETERS[ \t]+[({]?(?:angstrom|bohr)\b[^\n]*\n([^\n]+\n[^\n]+\n[^\n]+)",
                masked,
            )
            if (
                not cell
                or "alat" in re.search(r"(?mi)^[ \t]*ATOMIC_POSITIONS.*", masked)[0].lower()
            ):
                raise ValueError(
                    "For ibrav=0 use crystal coordinates and an angstrom or bohr cell."
                )
            tokens = [
                (m.start() + cell.start(1), m.end() + cell.start(1))
                for m in re.finditer(NUM, cell[1])
            ]
            if len(tokens) != 9:
                raise ValueError("Expected three explicit cell vectors.")
        else:
            dims = list(re.finditer(r"(?i)\bcelldm\s*\(\s*1\s*\)\s*=\s*(" + NUM + r")", masked))
            if len(dims) != 1:
                raise ValueError("A Bravais cell needs one celldm(1) for isotropic scaling.")
            tokens = [dims[0].span(1)]
        for a, b in reversed(tokens):
            text = text[:a] + f"{number(text[a:b]) * ratio:.14g}" + text[b:]
        return text

    base = plan["points"][0]
    points = []
    from .store import digest

    for i, value in enumerate(values, 1):
        ratio = (value / 100) ** (1 / 3)
        actual = scale(base["input"], ratio)
        points.append(
            dict(
                base,
                dir=f"{i:03}",
                label=f"{value:g}%",
                input=actual,
                input_sha256=digest(actual.encode()),
                check=scale(base["check"], ratio),
                diff=inp.diff(actual),
                relative_volume=value / 100,
            )
        )
    plan.update(points=points, axis="volume")
    return plan


def fit(root, plan, rows):
    import numpy as np
    import plotly.graph_objects as go
    from ase.eos import EquationOfState

    from .pipeline import structure, xml_data
    from .spectra import theme

    if len(rows) != len(plan["points"]) or len(rows) < 5:
        raise ValueError("Fit requires a completed volume series.")
    volumes = []
    energies = []
    for r in rows:
        geom = structure(xml_data(root / r["attempt"] / "result.xml", "scf", plan["nat"]))
        volumes.append(abs(np.linalg.det(geom["cell"])) * 0.529177210903**3)
        energies.append(r["energy_ry"] * 13.605693122994)
    expected = np.array([p["relative_volume"] for p in plan["points"]])
    if not np.allclose(np.array(volumes) / volumes[0], expected / expected[0], rtol=1e-6):
        raise ValueError("Observed volumes differ from plan.")
    if np.argmin(energies) in (0, len(energies) - 1):
        raise ValueError("Sample both sides of the energy minimum before fitting.")
    eos = EquationOfState(volumes, energies, eos="birchmurnaghan")
    v, e, b = eos.fit()
    if not volumes[0] < v < volumes[-1] or not 0 < b or not all(map(math.isfinite, [v, e, b])):
        raise ValueError("No physical bracketed minimum.")
    x = np.linspace(volumes[0], volumes[-1], 160)
    y = eos.func(x, *eos.eos_parameters)
    residual = np.array(energies) - eos.func(np.array(volumes), *eos.eos_parameters)
    result = dict(
        volume_angstrom3=v,
        energy_ev=e,
        bulk_modulus_gpa=b * 160.21766208,
        rmse_ev=float(np.sqrt(np.mean(residual**2))),
        samples=list(zip(volumes, energies)),
        model="Birch–Murnaghan",
    )
    save(root / "eos.json", result)
    fig = go.Figure(
        [
            go.Scatter(x=x, y=y, name="Birch–Murnaghan fit", mode="lines"),
            go.Scatter(x=volumes, y=energies, mode="markers", name="SCF", marker_size=10),
        ]
    )
    fig.update_layout(xaxis_title="Volume / Å³", yaxis_title="Energy / eV per cell")
    theme(fig, f"V₀ {v:.3f} Å³ · B₀ {b * 160.21766208:.2f} GPa · RMSE {result['rmse_ev']:.3g} eV")
    from .store import atomic

    atomic(root / "eos.html", fig.to_html(config={"displaylogo": False}).encode())
    return root / "eos.html"


def analyze(root, name):
    s = campaign.snapshot(root)
    if s["state"] in campaign.ACTIVE:
        raise ValueError("Wait until the run ends.")
    plan, rows = reports.verified(root, s)
    choices = entry_points(group="qeloom.analysis")
    if name == "list":
        return "timing, eos" + "".join(", " + ep.name for ep in choices)
    if name == "eos":
        if plan["axis"] != "volume":
            raise ValueError("Select a volume series.")
        return str(fit(root, plan, rows))
    if name == "timing":
        charts = []
        for title, unit, key in (
            ("Wall time", "s", "seconds"),
            ("Sampled peak RSS", "MiB", "peak_rss_mib"),
        ):
            pairs = [[r["point"], read(root / r["attempt"] / "pw.exit.json")[key]] for r in rows]
            charts.append(reports.series(title, unit, pairs))
        return str(
            reports.write_html(
                root / "visuals/performance.html",
                dict(
                    name="Performance",
                    id=root.name[:12],
                    axis="Point",
                    summary="Production only. RSS can count shared pages more than once.",
                    charts=charts,
                    provenance=dict(launch=plan["launch"], machine=plan["machine"]),
                ),
            )
        )
    match = [ep for ep in choices if ep.name == name]
    if len(match) != 1 or not re.fullmatch("[A-Za-z0-9_-]+", name):
        raise ValueError("Use list to see installed analyses.")
    payload = match[0].load()(rows)
    target = root / "visuals" / (name + ".json")
    save(target, dict(plugin=name, plan_sha256=s["plan_sha256"], output=payload))
    return str(target)
