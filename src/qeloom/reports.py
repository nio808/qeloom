"""Traceable analysis and offline HTML. No plotting dependencies in the worker hot path."""

import csv
import io
import json
import os
from pathlib import Path

from .science import MEV_PER_RY, trace, validate
from .store import atomic, read, save, sha


def verified(root, state):
    plan = read(root / "plan.json")
    if (
        sha(root / "plan.json") != state["plan_sha256"]
        or sha(root / "source.in") != plan["source_sha256"]
    ):
        raise ValueError("Plan or original input no longer matches its receipt.")
    rows = []
    for p, r in zip(plan["points"], state["rows"], strict=True):
        if r["verdict"] != "converged":
            continue
        d = root / p["dir"]
        if sha(d / "pw.in") != p["input_sha256"]:
            raise ValueError("Execution input changed.")
        for name, spec in plan["pseudos"].items():
            if sha(d / "pseudos" / name) != spec["sha256"]:
                raise ValueError(f"{name} changed.")
        result = validate(d, p, plan["nat"], read(d / "pw.exit.json")["code"])
        if any(
            r.get(k) != result.get(k) for k in ("verdict", "energy_ry", "xml_sha256", "log_sha256")
        ):
            raise ValueError(f"Evidence changed for point {p['dir']}. Regeneration blocked.")
        energy = result["energy_ry"]
        change = (
            None if not rows else abs(energy - rows[-1]["energy_ry"]) * MEV_PER_RY / plan["nat"]
        )
        rows.append(
            {
                "point": p["label"],
                "energy_ry": energy,
                "delta_mev_atom": change,
                "iterations": result["iterations"],
                "mesh": " ".join(map(str, p["grid"])) or "gamma",
                "ecutwfc_ry": p["cutoff"],
                "input_sha256": p["input_sha256"],
                "attempt": p["dir"],
                "qe": result["version"],
                "parser": result["parser"],
                "xml_sha256": result["xml_sha256"],
                "log_sha256": result["log_sha256"],
            }
        )
    if not rows:
        raise ValueError("No validated energies. Try a diagnostic SCF trace.")
    return plan, rows


def series(title, unit, pairs, log=False):
    return {"title": title, "unit": unit, "points": pairs, "log": log}


def diagnostic(file):
    sets = {"accuracy": [], "energy": []}
    with file.open(errors="replace") as lines:
        for key, step, value in trace(lines):
            if step:
                sets[key].append([str(step), value])
    charts = []
    if len(sets["accuracy"]) >= 2:
        charts.append(
            series(
                "Estimated SCF accuracy",
                "Ry",
                sets["accuracy"],
                all(y > 0 for _, y in sets["accuracy"]),
            )
        )
    if len(sets["energy"]) >= 2:
        charts.append(series("Iteration energy", "Ry", sets["energy"]))
    return charts


def suggestions(folder):
    """Offer only supported plots with sufficient recorded values."""
    folder = folder.expanduser().resolve()
    if folder.is_file():
        candidates = [folder]
    elif folder.is_dir():
        candidates = []
        for base, dirs, files in os.walk(folder):
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".")
                and d not in {"scratch", "node_modules", "pseudos", "visuals"}
                and not d.endswith(".save")
            )
            for name in sorted(files):
                if (
                    name == "state.json"
                    and "plan.json" in files
                    or name.lower().endswith((".out", ".pwo"))
                    and name != "check.out"
                ):
                    candidates.append(Path(base) / name)
    else:
        raise ValueError("Select a folder with completed runs or a pw.x log.")
    options = []
    for file in candidates:
        if file.name == "state.json":
            try:
                rows = read(file)["rows"]
                n = sum(r["verdict"] == "converged" for r in rows)
                if n and read(file)["state"] not in {"checking", "running", "queued", "reporting"}:
                    if rows[0].get("products"):
                        options.append(("Electronic properties", file.parent))
                    if (file.parent / "eos.html").is_file():
                        options.append(("Equation of state", file.parent))
                    options.append(("Total energy", file.parent))
                    options.append(("Performance", file.parent))
                    if n >= 2:
                        options.append(("Energy change", file.parent))
            except (KeyError, ValueError):
                continue
        else:
            for c in diagnostic(file):
                options.append((c["title"], file))
    return options


def write_html(path, data):
    template = Path(__file__).with_name("report.html").read_text()
    safe = (
        json.dumps(data, allow_nan=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    atomic(path, template.replace("__RECORD__", safe).encode())
    return path


def visualize(option):
    title, source = option
    if source.is_dir():
        state = read(source / "state.json")
        if title == "Electronic properties":
            verified(source, state)
            folder = source / "001/stages"
            if sha(folder / "properties.json") != state["rows"][0]["products"]["sha256"]:
                raise ValueError("Properties data changed.")
            if sha(source / "inventory.json") != state["inventory_sha256"]:
                raise ValueError("Inventory changed.")
            manifest = read(source / "inventory.json")["files"]
            for key, spec in manifest.items():
                if (
                    key.startswith("001/stages/")
                    and "sha256" in spec
                    and not key.endswith(".html")
                    and sha(source / key) != spec["sha256"]
                ):
                    raise ValueError("Changed evidence · " + key)
            for file in folder.glob("projection.pdos_atm*"):
                if str(file.relative_to(source)) not in manifest:
                    raise ValueError("Unknown projected DOS file.")
            from .spectra import products

            products(folder, read(folder / "properties.json"))
            return folder / "properties.html"
        if title in ("Equation of state", "Performance"):
            from pathlib import Path

            from .analysis import analyze

            return Path(analyze(source, "eos" if title == "Equation of state" else "timing"))
        return generate(source, state, title)
    charts = [c for c in diagnostic(source) if c["title"] == title]
    if not charts:
        raise ValueError("No matching trace.")
    data = {
        "name": source.name,
        "id": sha(source)[:12],
        "axis": "Electronic iteration",
        "summary": "Diagnostic log trace. Scientific convergence has not been verified.",
        "charts": charts,
        "provenance": {"file": source.name, "sha256": sha(source)},
    }
    output = (
        source.parent
        / "visuals"
        / f"{source.stem}-{title.lower().replace(' ', '-')}-{data['id']}.html"
    )
    return write_html(output, data)


def generate(root, state, selected=None):
    plan, rows = verified(root, state)
    csvfile = io.StringIO()
    writer = csv.DictWriter(csvfile, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    atomic(root / "results.csv", csvfile.getvalue().encode())
    save(root / "results.json", rows)
    charts = [series("Total energy", "Ry", [[r["point"], r["energy_ry"]] for r in rows])]
    if len(rows) > 1:
        charts.append(
            series(
                "Energy change", "meV/atom", [[r["point"], r["delta_mev_atom"]] for r in rows[1:]]
            )
        )
    axis = {
        "mesh": "K-point mesh",
        "ecutwfc": "Wavefunction cutoff",
        "single": "Input",
        "volume": "Relative volume",
    }[plan["axis"]]
    manifest = {
        "id": plan["id"],
        "created_utc": plan["created"],
        "qeloom": plan["qeloom"],
        "source_sha256": plan["source_sha256"],
        "plan_sha256": state["plan_sha256"],
        "pseudopotentials": {k: v["sha256"] for k, v in plan["pseudos"].items()},
        "launch": plan["launch"],
        "nat": plan["nat"],
        "requested_mev_atom": plan["tolerance"],
        "rule": "Two consecutive |E[i] - E[i-1]| × 13605.693122994 / nat at or below the target",
        "energy": "XML output/total_energy/etot (Ha) × 2, verified against stdout (Ry)",
        "attempts": [[r["label"], r["state"], r["verdict"]] for r in state["rows"]],
        "csv_sha256": sha(root / "results.csv"),
        "values": rows,
    }
    data = {
        "name": Path(plan["source"]).name,
        "id": plan["id"][:12],
        "axis": axis,
        "summary": ("Initial SCF only. " if plan.get("workflow") else "")
        + f"{len(rows)} of {len(plan['points'])} points validated. "
        + state.get("message", "")
        + " Energy agreement alone does not establish convergence of other observables.",
        "charts": charts,
        "provenance": manifest,
    }
    if selected:
        data["charts"] = [c for c in charts if c["title"] == selected]
        if not data["charts"]:
            raise ValueError("Insufficient validated points for this plot.")
        return write_html(root / "visuals" / (selected.lower().replace(" ", "-") + ".html"), data)
    save(root / "provenance.json", manifest)
    html = write_html(root / "report.html", data)
    import matplotlib
    from matplotlib.figure import Figure

    fig = Figure(figsize=(7.6, 4.4), layout="constrained")
    ax = fig.subplots()
    ax.plot([r["point"] for r in rows], [r["energy_ry"] for r in rows], "o-", color="#111111")
    ax.grid(axis="y", color="#dfdfdf")
    ax.set(xlabel=axis, ylabel="Total energy (Ry)", title=Path(plan["source"]).name + "  /  SCF")
    ax.ticklabel_format(useOffset=False, axis="y")
    if len(rows) > 6:
        ax.tick_params(axis="x", labelrotation=55)
        for i, label in enumerate(ax.get_xticklabels()):
            label.set_visible(i % max(1, len(rows) // 10) == 0)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160)
    atomic(root / "energy.png", buf.getvalue())
    for ext in ("svg", "pdf"):
        buf = io.BytesIO()
        fig.savefig(buf, format=ext)
        atomic(root / ("energy." + ext), buf.getvalue())
    save(
        root / "plot.json",
        {
            "matplotlib": matplotlib.__version__,
            "x": "point",
            "y": "energy_ry",
            "csv_sha256": sha(root / "results.csv"),
            "png_sha256": sha(root / "energy.png"),
            "dpi": 160,
        },
    )
    return html
