"""Two keyboard-first tool pages backed by the same catalog as the CLI."""

from pathlib import Path

from rich.text import Text
from textual.app import SystemCommand
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Input, Label, Select

from . import campaign, commands, fleet, peer
from .store import clean, tail


def pages():
    from .panels import button, note, table

    for page, group in (("lab", commands.LAB), ("fleet", commands.FLEET)):
        with VerticalScroll(id=page, classes="page"):
            yield note("Research tools" if page == "lab" else "Machines & queue", style="title")
            yield Select(
                [(title, op) for op, (title, _, _) in group.items()],
                value="workflow" if page == "lab" else "connect",
                allow_blank=False,
                compact=True,
                id=page + "-choice",
                classes="tool-choice",
            )
            yield note("", page + "-help")
            for i in range(max(len(spec[2]) for spec in group.values())):
                with Horizontal(id=f"{page}-pair-{i}", classes="tool-pair"):
                    yield Label("", id=f"{page}-label-{i}")
                    yield Input(id=f"{page}-value-{i}", compact=True)
            with Horizontal(classes="row"):
                yield button("Review", page + "-go", True)
                if page == "fleet":
                    yield button("Queue", "quick-queue")
                    yield button("Delegate", "quick-dispatch")
                    yield button("Control", "quick-manage")
                    yield button("Report", "fleet-report")
                else:
                    yield button("Extend", "quick-extend")
                    yield button("Import", "quick-import")
                    yield button("Workflow", "quick-workflow")
            if page == "fleet":
                yield note("", "pool-caption", "sub")
                yield table("pool-grid")
                with Horizontal(classes="row", id="pool-controls"):
                    for op in ("pause", "resume", "first", "skip", "retry", "stop"):
                        yield button(op.title(), "batch-" + op)
                    yield button("Inspect", "inspect-task")
            yield note("", page + "-output", "details tool-output")


def palette(app):
    for op, (title, description, fields) in commands.CATALOG.items():
        yield SystemCommand(title, description, lambda chosen=op: select(app, chosen))


def select(app, op):
    page = "lab" if op in commands.LAB else "fleet"
    app.action_page(page)
    app.widget(page + "-choice").value = op
    populate(app, page)


def populate(app, page):
    op = app.widget(page + "-choice").value
    if op not in commands.CATALOG:
        return
    title, hint, fields = commands.CATALOG[op]
    app.show(page + "-help", hint)
    source = app.source
    if app.files:
        source = app.files[max(0, min(len(app.files) - 1, app.widget("inputs").cursor_row))]
    hosts = peer.addresses()
    hints = dict(
        source=str(source or ""),
        run=app.root.name[:12] if app.root else "latest",
        host=hosts[-1] if len(hosts) > 1 else "",
        folder=str(app.folder / "pseudos"),
    )
    for i, box in enumerate(app.widget(page).query(".tool-pair")):
        box.display = i < len(fields) and not (op == "dispatch" and i > 8)
        if i >= len(fields):
            continue
        name, caption, value = fields[i]
        app.widget(f"{page}-label-{i}").update(caption)
        field = app.widget(f"{page}-value-{i}")
        field.value = hints.get(name, value)
        field.cursor_position = len(field.value)
    app.widget(page + "-go").label = "Review" if op in commands.PLANNED else title
    app.show(
        page + "-output",
        "Connected aliases    " + "  ·  ".join(hosts)
        if page == "fleet"
        else "F1 selects the input. F3 selects the run. You can also enter a path or ID here.",
    )
    if page == "fleet":
        for key in ("pool-grid", "pool-controls", "pool-caption"):
            app.widget(key).display = op == "queue"
        app.widget("fleet-go").display = op != "queue"
    if op == "queue":
        refresh(app)


def options(app):
    if app.widget("fleet-choice").value == "dispatch":
        steps = app.value("fleet-value-8")
        for i, shown in [
            (9, "dos" in steps),
            (10, "bands" in steps or "dos" in steps),
            (11, "bands" in steps),
        ]:
            field = app.widget(f"fleet-value-{i}")
            if not field.value:
                field.value = commands.FLEET["dispatch"][2][i][2]
            app.widget(f"fleet-pair-{i}").display = shown


def refresh(app):
    if app.page == "fleet" and app.widget("fleet-choice").value == "queue":
        try:
            root = fleet.locate(app.value("fleet-value-0") or "latest")
            grid = app.widget("pool-grid")
            rows = fleet.rows(root)
            ended = sum(t["state"] in fleet.FINAL for d, t in rows)
            paused = "   PAUSED" if (root / "pause").exists() else ""
            app.show(
                "pool-caption",
                f"{ended}/{len(rows)} ended   ·   {len({t['host'] for d, t in rows})} machines   /   {root.name[:12]}{paused}",
            )
            if getattr(app, "batch_rows", None) != rows:
                idx = max(0, grid.cursor_row)
                app.batch_rows = rows
                grid.clear()
                for d, t in rows:
                    en = f"{t['energy']:.9f}" if "energy" in t else "—"
                    grid.add_row(
                        d.name, t["host"], Text(clean(t["label"])), t["state"], en, t["id"][:10]
                    )
                if rows:
                    grid.move_cursor(row=min(idx, len(rows) - 1))
            detail(app)
        except (OSError, ValueError, KeyError) as exc:
            app.batch_rows = []
            app.widget("pool-grid").clear()
            app.show("pool-caption", "Select a recorded batch")
            app.show("fleet-output", exc)


def detail(app):
    rows = getattr(app, "batch_rows", [])
    idx = app.widget("pool-grid").cursor_row
    if not 0 <= idx < len(rows):
        return
    d, t = rows[idx]
    log = t.get("log", "") or tail(d / t["id"] / "001/pw.out", 900)
    metrics = t.get("metrics", {})
    text = f"{d.name}    {t['host']} / {t['id']}   ·   {t['ranks']} MPI × {t['threads']} threads\n"
    if metrics:
        text += f"{metrics.get('seconds', '—')} s   ·   {metrics.get('peak_rss_mib', '—')} MiB sampled peak\n"
    text += t.get("detail", "") + "\n" + "\n".join(log.strip().splitlines()[-5:])
    app.show("fleet-output", text)


def submit(app, page):
    from .ui import review

    op = app.widget(page + "-choice").value
    title, hint, fields = commands.CATALOG[op]
    args = {name: app.value(f"{page}-value-{i}") for i, (name, _, _) in enumerate(fields)}
    if op == "dispatch":
        for name, caption, default in fields[9:]:
            args[name] = args[name] or default

    def done(result):
        if op == "import":
            folder = Path(result).parents[2]
            app.widget("folder").value = str(folder)
            app.action_page("workspace")
        elif op == "dispatch":
            select(app, "queue")
            app.widget("fleet-value-0").value = result.name[:12]
            refresh(app)
        elif op in commands.PLANNED:
            app.started(result)
        else:
            app.show(page + "-output", result)
            app.widget(page + "-output").scroll_visible()
            app.status(title + "   /   Finished")

    def planned(spec):
        if op == "dispatch":
            detail = clean(commands.describe(spec))

            def start():
                return fleet.dispatch(spec, args["start"] == "paused")
        else:
            detail = review(spec)

            def start():
                return campaign.submit(spec)

        app.confirm(title, detail, "Submit", lambda: app.task("Staging…", start, done))

    def execute():
        app.task(title + "…", lambda: commands.run_tool(op, args), done)

    if op in commands.PLANNED:
        app.task("Checking inputs and capabilities…", lambda: commands.plan(op, args), planned)
    elif op == "analyze" and args["name"] not in ("list", "timing", "eos"):
        app.confirm(
            "Run installed Python extension?",
            "Use trusted plugins only. This will execute local code from " + args["name"],
            "Continue",
            execute,
        )
    elif op in {"manage", "halt", "explain", "benchmark", "export", "pseudos", "import", "connect"}:
        app.confirm(
            title,
            hint + "\n\n" + "\n".join(f"{caption}   {args[k]}" for k, caption, v in fields),
            "Continue",
            execute,
        )
    else:
        execute()


def handle(app, key):
    from .ui import open_file

    if key.startswith("quick-"):
        select(app, key[6:])
    elif key in ("lab-go", "fleet-go"):
        submit(app, key.split("-")[0])
    elif key == "inspect-task":
        idx = app.widget("pool-grid").cursor_row
        rows = getattr(app, "batch_rows", [])
        if not 0 <= idx < len(rows):
            raise ValueError("Select a completed task.")
        d, t = rows[idx]
        folder = d / t["id"]
        open_file(folder / ("001/stages/properties.html" if t.get("workflow") else "report.html"))
    elif key.startswith("batch-"):
        op = key[6:]
        idx = app.widget("pool-grid").cursor_row
        root = fleet.locate(app.value("fleet-value-0") or "latest")
        rows = getattr(app, "batch_rows", [])
        if not 0 <= idx < len(rows) or rows[idx][0].parent != root:
            raise ValueError("Choose a task in the current batch.")
        d, t = rows[idx]

        def act():
            app.task(
                "Applying queue change…",
                lambda: fleet.control(root, op, idx + 1),
                lambda _: refresh(app),
            )

        title = op.title() + (
            " batch" if op in ("pause", "resume") else f" {d.name} · {t['label']} on {t['host']}"
        )
        app.confirm(title, commands.FLEET["manage"][1], op.title(), act)
    elif key == "fleet-report":
        op = app.widget("fleet-choice").value
        batch = app.value("fleet-value-0") if op in {"manage", "queue"} else "latest"
        open_file(fleet.locate(batch) / "comparison.html")
    else:
        return False
    return True
