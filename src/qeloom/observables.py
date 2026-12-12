"""Quantities with narrow applicability. Unknown values stay unknown."""

from .inputs import number


def path_gap(output, path, states):
    """Restricted to nonmagnetic, integer fixed occupations including empty bands."""
    bs = output.find("band_structure")
    n = number(bs.findtext("nelec"))
    missing = {"verdict": "Undetermined · require integer fixed occupations and empty states"}
    if n % 2 or n <= 0 or bs.findtext("occupations_kind", "").strip() != "fixed":
        return missing
    occupied = int(n // 2)
    for k, values in zip(states, path["ev"], strict=True):
        occ = [number(x) for x in k.findtext("occupations", "").split()]
        if (
            len(occ) != len(values)
            or occupied >= len(occ)
            or any(abs(v - float(i < occupied)) > 1e-7 for i, v in enumerate(occ))
            or any(b < a - 1e-7 for a, b in zip(values, values[1:]))
        ):
            return missing
    valence = max(range(len(states)), key=lambda i: path["ev"][i][occupied - 1])
    conduction = min(range(len(states)), key=lambda i: path["ev"][i][occupied])
    v = path["ev"][valence][occupied - 1]
    c = path["ev"][conduction][occupied]
    if c <= v:
        return {"verdict": "No positive separation on this sampled path"}

    def edge(i, energy):
        return dict(index=i, coordinate=path["coords"][i], label=path["labels"][i], ev=energy)

    return {
        "verdict": f"Sampled path separation · {c - v:.5f} eV",
        "ev": c - v,
        "vbm": edge(valence, v),
        "cbm": edge(conduction, c),
    }


def density_plot(file):
    """Sample a bounded view in grid coordinates. Full source stays in the CUBE file."""
    import numpy as np
    import plotly.graph_objects as go
    from ase.io.cube import read_cube

    if file.stat().st_size > 160 * 2**20:
        raise ValueError("CUBE exceeds the 160 MiB visualization limit. Inspect the original file.")
    with file.open() as handle:
        data = read_cube(handle)["data"]
    if data.ndim != 3 or not np.isfinite(data).all():
        raise ValueError("Invalid charge density.")
    steps = np.maximum(1, np.ceil(np.array(data.shape) / 36).astype(int))
    grid = data[:: steps[0], :: steps[1], :: steps[2]]
    coords = np.mgrid[tuple(slice(0, n, step) for n, step in zip(data.shape, steps))]
    hi = float(grid.max())
    if hi <= 0:
        raise ValueError("No positive electron density.")
    fig = go.Figure(
        go.Isosurface(
            x=coords[0].flatten(),
            y=coords[1].flatten(),
            z=coords[2].flatten(),
            value=grid.flatten(),
            isomin=0.15 * hi,
            isomax=0.85 * hi,
            surface_count=3,
            opacity=0.45,
            caps=dict(x_show=False, y_show=False, z_show=False),
            colorscale="Greys",
            colorbar=dict(title="e / bohr³"),
        )
    )
    fig.update_layout(
        scene=dict(xaxis_title="Grid i", yaxis_title="Grid j", zaxis_title="Grid k"),
        sliders=[
            dict(
                currentvalue=dict(prefix="Minimum (% of sampled max) "),
                steps=[
                    dict(method="restyle", label=str(i), args=[{"isomin": i * hi / 100}])
                    for i in [5, 15, 25, 40, 55, 70]
                ],
                active=1,
            )
        ],
    )
    return fig, dict(
        shape=list(data.shape),
        strides=steps.tolist(),
        unit="electrons/bohr³",
        source="density.cube",
    )
