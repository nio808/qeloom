"""Shared task catalog for the keyboard forms and argparse. Only named operations run."""

import json
from pathlib import Path

from . import campaign, continuation, fleet, insights, materials, peer
from .store import clean, find, history, home, read

# key, caption, default. Paths and IDs are filled from the active selection in Textual.
SOURCE = ("source", "SCF input", "")
RUN = ("run", "Campaign ID", "latest")
HOST = ("host", "SSH config alias", "")
ID = ("id", "Full peer run ID", "")
FAMILY = ("family", "SSSP PBE · efficiency or precision", "efficiency")
RANKS = ("ranks", "MPI ranks", "1")
THREADS = ("threads", "Threads per rank", "1")
TIME = ("seconds", "Wall time in seconds · 0 unlimited", "0")
DISK = ("disk", "Scratch GiB · 0 unlimited", "0")
MESHES = ("meshes", "K-point grids · optional", "")
CUTOFFS = ("cutoffs", "Cutoffs in Ry · optional", "")
INDEX = ("batch", "Batch ID", "latest")
ITEM = ("index", "Task number", "1")

LAB = {
    "eos": (
        "Equation of state",
        "Scale the cell at fixed fractional positions. Fit a bracketed energy minimum with Birch–Murnaghan.",
        [SOURCE, ("percent", "Cell volume · percent", "94,96,98,100,102,104,106"), RANKS, THREADS],
    ),
    "analyze": (
        "Analyze a run",
        "Built-ins or a trusted installed qeloom.analysis extension. Enter list for installed names.",
        [RUN, ("name", "timing / eos / list / plugin name", "timing")],
    ),
    "workflow": (
        "Property workflow",
        "Choose steps in order · relax, charge, bands, dos, pdos. Relax adds a final SCF. F3 shows progress.",
        [
            SOURCE,
            ("steps", "Ordered steps", "relax,bands,dos,pdos"),
            ("grid", "DOS grid per axis", "6"),
            ("empty", "Additional bands", "6"),
            ("spacing", "Path spacing · 1/Å", "0.08"),
            RANKS,
            THREADS,
            TIME,
            DISK,
        ],
    ),
    "extend": (
        "Extend a study",
        "Reuse verified records. Blank points repeat the last increment. Keep the same source, UPFs and engine.",
        [
            RUN,
            ("extra", "More grids or Ry · comma separated", ""),
            ("count", "Automatic steps", "4"),
            ("target", "Target meV/atom · blank keeps previous", ""),
            TIME,
            DISK,
        ],
    ),
    "import": (
        "Import CIF or POSCAR",
        "Create a fresh editable bulk project. Download the selected SSSP family. Check spin, mesh and occupations.",
        [
            ("file", "Structure file", ""),
            ("dest", "New project folder", ""),
            FAMILY,
            ("grid", "Starting cubic mesh", "4"),
            ("occupations", "fixed or metal", "fixed"),
        ],
    ),
    "pseudos": (
        "Get pseudopotentials",
        "Verify the SSSP archive and extract only selected UPFs. Cutoffs are starting values.",
        [
            ("elements", "Elements · comma separated", "Si"),
            FAMILY,
            ("folder", "Destination", "pseudos"),
        ],
    ),
    "recommend": (
        "Look up cutoffs",
        "SSSP 1.3.0 PBE. Inspect both cutoffs before downloading the archive.",
        [("elements", "Elements", "Si"), FAMILY],
    ),
    "diagnose": (
        "Diagnose a run",
        "Inspect evidence and get suggestions. No automatic edits.",
        [RUN],
    ),
    "compare": (
        "Compare runs",
        "See input, resource and UPF changes side by side with validated energies.",
        [RUN, ("other", "Second run ID", "")],
    ),
    "export": (
        "Export evidence",
        "Create and verify a ZIP beside the run. Includes local paths and UPFs. Check licenses before sharing.",
        [RUN],
    ),
    "restart": (
        "Resume checkpoint",
        "Only for an intact, cleanly stopped QE SCF. Copy into a new run with the same engine and parallel layout.",
        [RUN],
    ),
    "benchmark": (
        "Measure CPU layouts",
        "Runs one full SCF per layout sequentially. Keep this screen open for the comparison.",
        [SOURCE, ("layouts", "Ranks × threads", "1x1,2x1")],
    ),
    "storage": (
        "Storage by campaign",
        "Logical scratch usage. F3 → Scratch previews cleanup and preserves scientific records.",
        [],
    ),
    "explain": (
        "Ask local Ollama",
        "Opt in to send the diagnosis, local paths and log tail to Ollama on localhost. Text advice only.",
        [RUN, ("model", "Installed local model name", "")],
    ),
}
FLEET = {
    "connect": (
        "Connect a machine",
        "Use a verified SSH Host alias with key login. Requires QELoom on that account. No password is stored.",
        [HOST, ("transport", "ssh or windows (OpenSSH → WSL)", "ssh")],
    ),
    "nodes": (
        "Machine overview",
        "Probe this computer and connected peers for CPU, RAM and active runs.",
        [],
    ),
    "dispatch": (
        "Delegate tasks",
        "Assign independent SCF tasks in order. Use | between inputs. Prefix a remote alias with slurm: for a single-node allocation.",
        [
            SOURCE,
            ("targets", "Machines · comma separated", "local"),
            MESHES,
            CUTOFFS,
            RANKS,
            THREADS,
            ("minutes", "Slurm minutes", "60"),
            ("start", "now or paused", "now"),
            ("steps", "Optional · relax,charge,bands,dos,pdos", ""),
            ("grid", "DOS grid per axis", "6"),
            ("empty", "Additional bands", "6"),
            ("spacing", "Path spacing · 1/Å", "0.08"),
        ],
    ),
    "queue": (
        "Batch status",
        "Read the local queue. Completed batches get comparison.html inside their folder.",
        [INDEX],
    ),
    "batches": ("All batches", "Show recorded batch IDs and progress.", []),
    "manage": (
        "Control queue",
        "Pause after current, resume and reconcile, prioritize, skip, stop or retry. Task number applies to first, skip, stop and retry.",
        [INDEX, ("operation", "pause / resume / first / skip / stop / retry", "pause"), ITEM],
    ),
    "remote": (
        "Peer runs",
        "Inspect the latest 30 runs of a trusted account, including work started on the other computer.",
        [HOST],
    ),
    "monitor": (
        "Remote run detail",
        "Inspect live log and sampled resources for one peer run.",
        [HOST, ID],
    ),
    "halt": ("Stop remote run", "Request a clean stop on this trusted peer.", [HOST, ID]),
}
CATALOG = {**LAB, **FLEET}
PLANNED = {"workflow", "extend", "restart", "dispatch", "eos"}


def commands(sub):
    for key, (title, hint, fields) in CATALOG.items():
        cmd = sub.add_parser(key, help=title, description=hint)
        cmd.set_defaults(_tool=True)
        for name, caption, value in fields:
            cmd.add_argument(
                "--" + name,
                default=value,
                help=caption,
                required=value == ""
                and name not in {"extra", "target", "meshes", "cutoffs", "steps"},
            )
        if key in PLANNED:
            cmd.add_argument("--preview", action="store_true")
            if key != "dispatch":
                cmd.add_argument("--wait", action="store_true")


def plan(op, a):
    if op == "eos":
        from .analysis import volume_plan

        return volume_plan(a["source"], a["percent"], int(a["ranks"]), int(a["threads"]))
    if op == "restart":
        return continuation.checkpoint(find(a["run"]))
    if op == "extend":
        return continuation.extend(
            find(a["run"]),
            a["extra"],
            float(a["target"]) if a["target"] else None,
            int(a["count"]),
            int(a["seconds"]),
            float(a["disk"]),
        )
    if op == "workflow":
        return campaign.prepare(
            a["source"],
            workflow={k: a[k] for k in ["steps", "grid", "empty", "spacing"]},
            ranks=int(a["ranks"]),
            threads=int(a["threads"]),
            seconds=int(a["seconds"]),
            disk=float(a["disk"]),
        )
    if op == "dispatch":
        if a["start"] not in {"now", "paused"}:
            raise ValueError("Start now or paused.")
        return fleet.build(
            a["source"],
            a["targets"],
            a["meshes"],
            a["cutoffs"],
            int(a["ranks"]),
            int(a["threads"]),
            int(a["minutes"]),
            steps=a["steps"],
            grid=int(a["grid"]),
            empty=int(a["empty"]),
            spacing=float(a["spacing"]),
        )


def describe(spec):
    root, tasks, files = spec
    lines = [
        f"{len(tasks)} independent SCF calculations · {root}",
        "Input and listed UPFs go only to each assigned machine. SSH uses its configured account.",
    ]
    for i, t in enumerate(tasks, 1):
        dest = ("slurm:" if t["slurm"] else "") + t["host"]
        lines.append(
            f"\n{i:03d}  {dest}  ·  {t['label']}  ·  {t['ranks']} × {t['threads']}\n{t['source']}\n"
            + ", ".join(t["pseudos"])
            + "\n"
            + str(t.get("workflow") or "SCF only")
            + "\n"
            + files[t["id"]]
        )
    return "\n".join(lines)


def show_peer(info):
    m = info["machine"]
    return f"{info['hostname']} · v{info['version']} · {m['system']} · {m['cpus']} CPUs · {m['available_gib']} GiB free · {'QE ready' if m['pw'] else 'QE missing'} · {len(info['active'])} active"


def run_tool(op, a):
    if op == "connect":
        return show_peer(peer.register(a["host"], a["transport"]))
    if op == "nodes":
        lines = []
        for host in peer.addresses():
            try:
                line = show_peer(peer.call(host, "hello"))
            except Exception as exc:
                line = f"unavailable · {exc}"
            lines.append(f"{host}   {line}")
        return "\n".join(lines)
    if op == "remote":
        jobs = peer.call(a["host"], "list")
        return (
            "\n".join(
                f"{j['id']}  {j['state']}  {j['current']}/{j['count']}  {j['source']}" for j in jobs
            )
            or "No work recorded."
        )
    if op in {"monitor", "halt"}:
        info = peer.call(
            a["host"], "status" if op == "monitor" else "stop", id=peer.identifier(a["id"])
        )
        return f"{info['state']}  {info.get('message', '')}\n{info.get('metrics', '')}\n{info.get('log', '')}"
    if op == "batches":
        lines = []
        for entry in sorted(
            (home() / "batches").glob("*.json"), key=lambda f: f.stat().st_mtime_ns, reverse=True
        ):
            root = Path(read(entry)["root"])
            rows = fleet.rows(root)
            lines.append(
                f"{entry.stem} · {sum(t['state'] in fleet.FINAL for d, t in rows)}/{len(rows)} ended · {root}"
            )
        return "\n".join(lines) or "No batches yet. Choose Delegate tasks."
    if op == "queue":
        return fleet.overview(fleet.locate(a["batch"]))
    if op == "manage":
        return fleet.control(fleet.locate(a["batch"]), a["operation"], int(a["index"]))
    if op == "storage":
        lines = []
        for root in history():
            size = sum(
                f.stat().st_size
                for folder in root.glob("*/scratch")
                for f in folder.rglob("*")
                if not f.is_symlink() and f.is_file()
            )
            lines.append(
                f"{root.name[:12]}  {size / 2**20:9.1f} MiB  {read(root / 'state.json')['state']}   {root}"
            )
        return "\n".join(lines) or "No local scratch."
    if op == "import":
        if a["occupations"] not in {"fixed", "metal"}:
            raise ValueError("Choose fixed or metal.")
        return str(
            materials.convert(
                a["file"], a["dest"], a["family"], int(a["grid"]), a["occupations"] == "metal"
            )
        )
    if op in ("recommend", "pseudos"):
        elems = [e.strip() for e in a["elements"].split(",")]
        info = (
            materials.recommendations(elems, a["family"])
            if op == "recommend"
            else materials.install(a["folder"], elems, a["family"])
        )
        return (
            f"SSSP {info['family']} · ecutwfc {info['ecutwfc']} Ry · ecutrho {info['ecutrho']} Ry\n"
            + json.dumps(info, indent=2)
        )
    if op == "benchmark":
        return insights.benchmark(a["source"], a["layouts"])
    root = find(a["run"])
    if op == "analyze":
        from .analysis import analyze

        return analyze(root, a["name"])
    if op == "compare":
        return insights.compare(root, find(a["other"]))
    if op == "diagnose":
        return insights.diagnosis(root)
    if op == "explain":
        return insights.explain(root, a["model"])
    if op == "export":
        return str(insights.bundle(root))
    raise ValueError("Unknown task.")


def execute_tool(op, a):
    if op not in PLANNED:
        print(clean(run_tool(op, a)))
        return
    spec = plan(op, a)
    if a["preview"]:
        print(clean(describe(spec) if op == "dispatch" else json.dumps(spec, indent=2)))
    elif op == "dispatch":
        print(fleet.dispatch(spec, a["start"] == "paused"))
    else:
        root = campaign.submit(spec)
        print(root, flush=True)
        if a["wait"]:
            from .cli import show

            show(root, True)
