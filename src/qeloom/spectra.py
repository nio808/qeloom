"""Offline linked band and DOS axes, optional orbital traces and crystal coordinates."""

from .store import atomic, save, sha


def theme(fig, title):
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#080808",
        plot_bgcolor="#101010",
        title=dict(text=title, font_size=14, automargin=True),
        font=dict(family="Menlo, Consolas, monospace", color="#eeeeee"),
        colorway=["#ffffff", "#bbb", "#888", "#ddd", "#aaa"],
        margin=dict(l=60, r=25, t=90, b=70),
        legend=dict(orientation="h", y=-0.15),
    )
    fig.update_xaxes(gridcolor="#303030", zerolinecolor="#636363")
    fig.update_yaxes(gridcolor="#303030", zerolinecolor="#636363")
    fig.update_scenes(
        **{
            k: dict(backgroundcolor="#151515", gridcolor="#444444", zerolinecolor="#888888")
            for k in ("xaxis", "yaxis", "zaxis")
        }
    )
    return fig


def frame(model):
    from itertools import product

    import numpy as np
    import plotly.graph_objects as go

    cell = np.array(model["cell"]) * 0.529177210903
    coords = np.array(model["positions"]) * 0.529177210903
    lines = []
    for a in product(range(2), repeat=3):
        for j in range(3):
            if not a[j]:
                v = np.array(a) @ cell
                lines.extend([v, v + cell[j], [None] * 3])
    scatter = go.Scatter3d
    x, y, z = zip(*lines)
    traces = [
        scatter(
            x=x,
            y=y,
            z=z,
            mode="lines",
            line=dict(color="#999", width=3),
            hoverinfo="skip",
            showlegend=False,
        )
    ]
    for i, name in enumerate(sorted(set(model["names"]))):
        points = coords[[n == name for n in model["names"]]]
        x, y, z = points.T
        traces.append(
            scatter(
                x=x,
                y=y,
                z=z,
                name=name,
                mode="markers",
                marker=dict(
                    size=8,
                    color=["#fff", "#777", "#bbb", "#444"][i % 4],
                    symbol=["circle", "diamond", "square", "cross"][i % 4],
                ),
                hovertemplate=name + " · %{x:.4f}, %{y:.4f}, %{z:.4f} Å",
            )
        )
    return traces


def crystal(models):
    import plotly.graph_objects as go

    fig = go.Figure(frame(models[0]))
    if len(models) > 1:
        fig.frames = [go.Frame(data=frame(m), name=str(i)) for i, m in enumerate(models)]
        fig.update_layout(
            sliders=[
                dict(
                    active=0,
                    currentvalue={"prefix": "Structure "},
                    steps=[
                        dict(
                            method="animate",
                            label=str(i),
                            args=[
                                [str(i)],
                                dict(mode="immediate", frame=dict(duration=0, redraw=True)),
                            ],
                        )
                        for i in range(len(models))
                    ],
                )
            ]
        )
    fig.update_layout(scene=dict(aspectmode="data", uirevision="cell"))
    return theme(fig, "Unit cell / Å")


def products(out, data):
    import numpy as np
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    figs = []
    if "bands" in data or "dos" in data["steps"]:
        both = "bands" in data and "dos" in data["steps"]
        fig = make_subplots(
            rows=1,
            cols=2 if both else 1,
            shared_yaxes=True,
            column_widths=[0.69, 0.31] if both else [1],
            horizontal_spacing=0.035,
        )
        if "bands" in data:
            b = data["bands"]
            for idx, line in enumerate(np.array(b["ev"]).T, 1):
                x = []
                y = []
                for start, end in b["segments"]:
                    x.extend(b["x"][start:end] + [None])
                    y.extend([*line[start:end], None])
                fig.add_trace(
                    go.Scatter(
                        x=x,
                        y=y,
                        mode="lines",
                        name=f"Band {idx}",
                        showlegend=False,
                        line=dict(color="#eee", width=1.5),
                        hovertemplate="%{y:.4f} eV",
                    )
                )
            ticks = {}
            for x, label in zip(b["x"], b["labels"]):
                if label:
                    ticks[x] = (ticks.get(x, "") + " | " + label.replace("GAMMA", "Γ")).lstrip(" |")
            fig.update_xaxes(
                tickvals=list(ticks),
                ticktext=list(ticks.values()),
                title="Reciprocal path",
                row=1,
                col=1,
            )
        if "dos" in data["steps"]:
            tables = [("Total", out / "dos.dat")]
            if "pdos" in data["steps"]:
                orbitals = sorted(out.glob("projection.pdos_atm*"))
                if not orbitals:
                    raise ValueError("No orbital projections found.")
                tables.extend((p.name.split("pdos_")[-1], p) for p in orbitals)
            data["density"] = {}
            for i, (label, p) in enumerate(tables):
                a = np.loadtxt(p, ndmin=2)
                if (
                    a.shape[0] < 2
                    or a.shape[1] < 2
                    or not np.isfinite(a).all()
                    or np.any(np.diff(a[:, 0]) <= 0)
                ):
                    raise ValueError("Invalid DOS data in " + p.name)
                data["density"][label] = a[:, :2].tolist()
                fig.add_trace(
                    go.Scatter(
                        x=a[:, 1],
                        y=a[:, 0],
                        mode="lines",
                        name=label,
                        line=dict(dash=["solid", "dash", "dot", "dashdot"][i % 4]),
                        visible=True if i < 4 else "legendonly",
                        hovertemplate="%{y:.4f} eV · %{x:.4f} states/eV",
                    ),
                    row=1,
                    col=2 if both else 1,
                )
            fig.update_xaxes(title="States / eV", row=1, col=2 if both else 1)
        fig.update_yaxes(title="Energy / eV", row=1, col=1)
        figs.append(
            theme(
                fig,
                data.get("path_gap", {}).get(
                    "verdict", "Electronic structure · QE energy reference"
                ),
            )
        )
    figs.append(crystal([data["initial"], *data.get("trajectory", [])]))
    if "charge" in data["steps"]:
        from .observables import density_plot

        fig, data["charge"] = density_plot(out / "density.cube")
        figs.append(theme(fig, "Pseudocharge density · sampled grid indices"))
    save(out / "properties.json", data)
    source = sha(out / "properties.json")
    html = '<!doctype html><html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>QELoom · Properties</title><body style="background:#080808;color:#ddd;font:14px monospace;margin:3%"><h2>QELOOM / Properties</h2><p>Bulk workflow · eigenvalues use the QE potential reference. A sampled path does not establish a fundamental gap.</p>'
    html += "<style>body{overflow-wrap:anywhere}.plotly-graph-div{max-width:100%} @media(max-width:600px){body>div{overflow:auto}}</style>"
    if "final_energy_ry" in data:
        html += f"<p>Final SCF after relaxation · {data['final_energy_ry']:.9f} Ry per cell</p>"
    for i, fig in enumerate(figs):
        html += fig.to_html(
            full_html=False,
            include_plotlyjs=(i == 0),
            default_height="78vh",
            config=dict(
                responsive=True,
                displaylogo=False,
                scrollZoom=True,
                toImageButtonOptions=dict(format="svg"),
            ),
        )
    html += "<p>properties.json · SHA-256 " + source + "</p></body></html>"
    atomic(out / "properties.html", html.encode())
    return dict(html="001/stages/properties.html", sha256=source, steps=data["steps"])
