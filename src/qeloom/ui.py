"""Folder-first Textual client. Closing it never owns or cancels a campaign."""

import math
import os
import platform
import shlex
import shutil
import subprocess
import webbrowser
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, SystemCommand
from textual.theme import Theme
from textual.widgets import Button, DataTable, Input, Select

from . import campaign, flows, project, reports, setup, toolbox
from .inputs import read_input
from .machine import probe
from .panels import PAGES, Confirm, Library, SaveFlow, layout
from .science import trace
from .store import clean, history, read, tail


def open_file(path):
    if not path or not path.is_file():
        raise ValueError("Generate a report first.")
    if "microsoft" in platform.release().lower() and shutil.which("explorer.exe"):
        winpath = subprocess.check_output(["wslpath", "-w", str(path)], text=True).strip()
        subprocess.Popen(
            ["explorer.exe", winpath], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    elif not webbrowser.open(path.as_uri()):
        raise ValueError(f"Open in a browser: {path}")


def review(plan):
    job = plan["launch"]
    n = len(plan["points"])
    text = Text(
        f"{n} point(s)   /   {job['ranks']} MPI × {job['threads']} threads   /   {job['budget_gib']} GiB admission\n",
        style="bold #ffffff",
    )
    text.append(f"{shlex.join(job['command'])}\nSave to {plan['folder']}\n", style="#cfcfcf")
    if plan["tolerance"]:
        text.append(f"Stop after two successive energy changes ≤ {plan['tolerance']} meV/atom.\n")
    for name, p in plan["pseudos"].items():
        text.append(f"{name}   SHA-256 {p['sha256'][:16]}…\n")
    text.append("New points start with nstep=0. Stop on first failure.\n")
    if plan.get("workflow"):
        cfg = plan["workflow"]
        text.append(
            f"SCF → {cfg['steps'].replace(',', ' → ')}\nFixed-cell relaxation adds a final SCF. Bulk SeeK-path spacing {cfg['spacing']} Å⁻¹. DOS grid {cfg['grid']}³ with tetrahedra. Add {cfg['empty']} bands for electronic properties.\n"
        )
    if any(plan.get("limits", {}).values()):
        text.append(f"Soft stop limits (0 unlimited)   {plan['limits']}\n")
    for p in plan["points"]:
        for key in ("reuse", "checkpoint"):
            if key in p:
                text.append(f"{key.upper()}   {p[key]['from']}\n")
        text.append(
            f"\n{p['dir']}  /  {p['label']}   ·   {p['cutoff']} Ry   ·   {p['grid'] or 'gamma'}\n",
            style="bold #ffffff",
        )
        for line in p["diff"].splitlines():
            style = {"+": "bold #ffffff", "-": "italic #bdbdbd", "@": "underline #dedede"}.get(
                line[:1], "#aaaaaa"
            )
            text.append(clean(line) + "\n", style=style)
    return text


def spark(log):
    values = [(i, v) for k, i, v in trace(log.splitlines()) if k == "accuracy" and v > 0][-20:]
    if not values:
        return ""
    heights = [math.log10(v) for i, v in values]
    span = max(heights) - min(heights) or 1
    bars = "".join("▁▂▃▄▅▆▇█"[round((v - min(heights)) / span * 7)] for v in heights)
    return f"Cycle {values[-1][0]}   < {values[-1][1]:.2g} Ry   {bars}"


class Workbench(App):
    CSS_PATH = "style.tcss"
    TITLE = "QELoom"
    BINDINGS = [(f"f{i}", f"page('{name}')", PAGES[name]) for i, name in enumerate(PAGES, 1)] + [
        ("ctrl+q", "quit", "Detach"),
        ("ctrl+r", "refresh_page", "Refresh"),
    ]

    def __init__(self, folder):
        super().__init__()
        self.folder = folder.expanduser().resolve()
        self.files = []
        self.jobs = []
        self.options = []
        self.source = None
        self.graph = None
        self.root = None
        self.working = False
        self.last_log = None
        self.last_rows = None
        self.page = "workspace"

    def get_system_commands(self, screen):
        yield from super().get_system_commands(screen)
        yield from toolbox.palette(self)
        for key, title in PAGES.items():
            yield SystemCommand(title, "Open " + title, lambda k=key: self.action_page(k))
        if self.page == "prepare":
            yield SystemCommand(
                "Browse presets",
                "Start a study or reuse a project flow",
                lambda: self.dispatch("presets"),
            )
            yield SystemCommand(
                "Review changes", "Inspect the command and input diff", self.review_run
            )

    def compose(self):
        yield from layout()

    def widget(self, key):
        return self.screen_stack[0].query_one("#" + key)

    def show(self, key, text):
        self.widget(key).update(clean(str(text)))

    def value(self, key):
        return self.widget(key).value.strip()

    def status(self, text):
        self.show("status", text)

    def on_resize(self, event):
        if self.screen_stack:
            self.screen_stack[0].set_class(event.size.width < 90 or event.size.height < 37, "tight")
            self.screen_stack[0].set_class(event.size.height < 30, "short")
            self.screen_stack[0].set_class(event.size.height >= 34, "large")
            self.screen_stack[0].set_class(event.size.width < 74, "narrow")

    def on_mount(self):
        # Cover built-in widgets too, including the command palette, overlays and footer.
        self.register_theme(
            Theme(
                name="qeloom-mono",
                primary="#ffffff",
                secondary="#cccccc",
                accent="#e0e0e0",
                background="#000000",
                surface="#121212",
                panel="#202020",
                foreground="#eeeeee",
                success="#ffffff",
                warning="#dedede",
                error="#ffffff",
                dark=True,
            )
        )
        self.theme = "qeloom-mono"
        for key, headers in {
            "inputs": ["Input", "Location"],
            "jobs": ["Campaign", "Source", "Status", "Started · UTC"],
            "steps": ["Point", "Execution", "Science", "Energy / Ry", "Δ meV/atom"],
            "charts": ["Available plot", "Source"],
            "pool-grid": ["Task", "Machine", "Point", "Status", "Energy / Ry", "Run"],
        }.items():
            self.widget(key).add_columns(*headers)
        self.widget("folder").value = str(self.folder)
        self.widget("where").value = str(self.folder)
        self.check()
        self.action_page("workspace")
        self.set_interval(1, self.tick)

    def check(self):
        self.machine = m = probe()
        qe = "pw.x found" if m["pw"] else "QE missing · F5"
        self.show("health", f"{qe}   /   {m['cpus']} CPUs   /   {m['available_gib']:.1f} GiB free")
        self.show(
            "doctor",
            "\n".join(
                f"{k.replace('_', ' ').capitalize():<18} {v if v is not None else 'unavailable'}"
                for k, v in m.items()
                if v != ""
            ),
        )
        self.show(
            "capacity",
            f"Ranks × threads ≤ {m['cpus']} logical CPUs. RAM is an admission check only.",
        )
        self.show(
            "installation",
            setup.preview()
            + "\nUse QELOOM_PW for a specific executable. MPI needs a matching mpiexec.",
        )
        self.show("latest", "")
        self.status(
            "Ctrl+P command palette    ·    Ctrl+Q closes this window and leaves runs active"
        )

    def action_page(self, name):
        if len(self.screen_stack) > 1:
            return
        if name == "prepare" and self.source is None:
            if self.files:
                self.source = self.files[max(self.widget("inputs").cursor_row, 0)]
            else:
                self.status("Select an input in Project or create a starter folder first.")
                return
        self.page = name
        self.widget("pages").current = name
        for key in PAGES:
            self.widget("nav-" + key).set_class(name == key, "selected")
        if name == "workspace":
            self.scan()
        elif name == "prepare":
            self.show("source", "Prepare   /   " + self.source.name)
            self.status("Try Presets for guided studies. Save flow keeps settings in this project.")
            self.widget("mode").focus()
            self.mode_help()
        elif name == "runs":
            self.reload_jobs()
        elif name == "visuals":
            self.find_charts()
        elif name == "system":
            self.check()
            self.widget("install").focus()
        elif name in ("lab", "fleet"):
            toolbox.populate(self, name)
            self.widget(name + "-choice").focus()
            self.status("↑ ↓  Choose a tool    ·    Tab  Move through fields    ·    Enter  Review")

    def action_refresh_page(self):
        self.action_page(self.page)

    @work(thread=True, exit_on_error=False)
    def background(self, func, callback):
        try:
            result = func()
            self.call_from_thread(self.complete, callback, result, None)
        except Exception as exc:
            self.call_from_thread(self.complete, None, None, str(exc))

    def task(self, message, func, callback):
        if self.working:
            self.status("Please wait for the current operation.")
            return
        self.working = True
        self.status(message)
        self.background(func, callback)

    def complete(self, callback, result, error):
        self.working = False
        if not self.screen_stack or not self.screen_stack[0].query("#status"):
            return
        if error:
            self.status(error)
        else:
            self.status("Ready")
            callback(result)

    def scan(self):
        path = Path(self.value("folder")).expanduser().resolve()

        def done(files):
            self.folder = path if path.is_dir() else path.parent
            self.files = files
            self.source = None
            self.widget("where").value = str(self.folder)
            table = self.widget("inputs")
            table.clear()
            for f in files:
                table.add_row(Text(f.name), Text(str(f.parent.relative_to(self.folder))))
            message = (
                f"{len(files)} {'input' if len(files) == 1 else 'inputs'} found. Press Enter to prepare. Refresh after editing in your IDE."
                if files
                else "No QE inputs found. New project creates an editable silicon example here."
            )
            if not self.machine["pw"]:
                message += "  Open System to install QE."
            self.show("workspace-info", message)
            self.widget("choose").disabled = not files
            if not files:
                self.widget("peek").update(
                    Text(
                        "SILICON STARTER\n\npseudos/\n01-scf/inputs/\n01-scf/runs/\nvisuals/",
                        style="#dadada",
                    )
                )
            if self.page == "workspace":
                (table if files else self.widget("new")).focus()
            jobs = history()
            self.show("recent", "Last campaign" if jobs else "Quick start")
            if jobs:
                root = jobs[0]
                state = campaign.snapshot(root)
                self.show(
                    "latest",
                    f"{Path(read(root / 'plan.json')['source']).name}    /    {state['state']}    /    {root.name[:10]}    ·    F3 to inspect",
                )
            else:
                self.show(
                    "latest",
                    "1  Pick an SCF input     2  Review the diff and resources     3  Follow the run in Runs",
                )
            self.status("Ctrl+Q detaches    ·    Ctrl+P command palette    ·    F5 machine check")

        self.task("Looking for Quantum ESPRESSO inputs…", lambda: project.discover(path), done)

    def mode_help(self):
        mode = self.widget("mode").value
        if mode not in ("mesh", "cutoff", "single"):
            return
        box = self.widget("points")
        box.disabled = self.widget("tolerance").disabled = mode == "single"
        box.placeholder = {
            "single": "Uses the original sampling",
            "mesh": "2,4,6 or 2x2x1,4x4x1",
            "cutoff": "30,40,50 in Ry",
        }[mode]
        self.show(
            "rule",
            {
                "single": "Keep the science in your file. Only execution paths change.",
                "mesh": "Shifts stay fixed. Stop after two successive changes within target.",
                "cutoff": "Review ecutrho. Stop after two successive changes within target.",
            }[mode],
        )

        self.update_plan()

    def on_input_changed(self, event: Input.Changed):
        if event.input.id == "fleet-value-8" and self.screen_stack:
            toolbox.options(self)
            return
        if (
            event.input.id in ("ranks", "threads", "points", "tolerance", "memory")
            and self.page == "prepare"
        ):
            self.update_plan()

    def update_plan(self):
        mode = self.widget("mode").value
        if mode not in ("single", "mesh", "cutoff"):
            return
        points = self.value("points") if mode != "single" else "Source mesh and cutoff"
        count = len(points.split(",")) if points else 0
        try:
            cpus = int(self.value("ranks")) * int(self.value("threads"))
            capacity = f"{cpus} / {self.machine['cpus']} logical CPUs"
        except ValueError:
            capacity = "Enter integer ranks and threads"
        threshold = self.value("tolerance")
        rule = (
            f"Two changes ≤ {threshold} meV/atom"
            if threshold and mode != "single"
            else "Run all points"
        )
        self.show(
            "run-plan",
            f"{count} SCF calculation{'s' if count != 1 else ''}   /   {capacity}   /   {rule}\n"
            + (points[:88].replace(",", "  →  ") if points else "List sweep points above"),
        )

    def on_select_changed(self, event: Select.Changed):
        if self.screen_stack and event.select.id in ("lab-choice", "fleet-choice"):
            toolbox.populate(self, event.select.id.split("-")[0])
            return
        if event.select.id == "mode":
            self.widget("points").value = ""
            self.mode_help()

    def recipe(self, name):
        return flows.Flow(
            name,
            self.widget("mode").value,
            **{
                key: self.value(key)
                for key in ("points", "tolerance", "ranks", "threads", "memory")
            },
        )

    def apply_flow(self, item):
        if not item:
            return
        mode = self.widget("mode")
        with mode.prevent(Select.Changed):
            mode.value = item.mode
        self.mode_help()
        for k, v in item.values().items():
            self.widget(k).value = v
        self.widget("ranks" if item.mode == "single" else "points").focus()
        self.status(
            item.name
            + "   /   "
            + (item.description or "Loaded project settings. Review before submission.")
        )

    def save_flow(self, name):
        if name:
            flow = self.recipe(name)
            source = self.source
            self.task(
                "Saving…",
                lambda: flows.write(source, flow),
                lambda path: self.status(f"Saved {path}"),
            )

    def review_run(self):
        params = dict(
            path=self.source,
            pseudo_dir=self.value("pseudos") or None,
            **self.recipe("current").options(),
        )

        def done(plan):
            self.confirm(
                "Review execution",
                review(plan),
                "Start campaign",
                lambda: self.task("Staging…", lambda: campaign.submit(plan), self.started),
            )

        self.task(
            "Verifying engine, inputs and resources…", lambda: campaign.prepare(**params), done
        )

    def started(self, root):
        self.root = root
        self.action_page("runs")
        self.status("Submitted " + root.name[:10] + "   ·   Ctrl+Q detaches safely")

    def confirm(self, title, description, label, action):
        self.push_screen(Confirm(title, description, label), lambda ok: action() if ok else None)

    def reload_jobs(self):
        self.jobs = history()
        table = self.widget("jobs")
        table.clear()
        for root in self.jobs:
            plan = read(root / "plan.json")
            state = campaign.snapshot(root)
            table.add_row(
                root.name[:10],
                Text(Path(plan["source"]).name),
                state["state"],
                plan["created"][:16].replace("T", " "),
                key=root.name,
            )
        if self.root not in self.jobs:
            self.root = self.jobs[0] if self.jobs else None
        if self.root:
            table.move_cursor(row=self.jobs.index(self.root))
        else:
            self.show("phase", "No campaigns yet. Start in Project.")
        table.focus()
        self.last_rows = None
        self.tick()

    @work(thread=True, exclusive=True, group="preview", exit_on_error=False)
    def preview_input(self, path):
        try:
            inp = read_input(path)
            grid = " × ".join(map(str, inp.grid[:3])) or "Gamma"
            preview = Text("SCF    /    " + inp.prefix + "\n", style="bold #ffffff")
            for label, value in [
                ("Atoms", inp.nat),
                ("Mesh", grid),
                ("Cutoff", f"{inp.cutoff:g} Ry"),
                ("SCF target", inp.fields.get("conv_thr", "QE default")),
                ("UPFs", ", ".join(inp.pseudos)),
            ]:
                preview.append(f"\n{label:<13}", style="#b5b5b5")
                preview.append(clean(str(value)), style="#ffffff")
        except (OSError, ValueError) as exc:
            preview = Text("CHECK INPUT\n\n" + clean(str(exc)), style="#ffffff")

        def show_preview():
            i = self.widget("inputs").cursor_row
            if 0 <= i < len(self.files) and self.files[i] == path:
                self.widget("peek").update(preview)

        self.call_from_thread(show_preview)

    @work(thread=True, exclusive=True, group="graph-preview", exit_on_error=False)
    def preview_chart(self, option):
        title, path = option
        if title in ("Electronic properties", "Equation of state", "Performance"):
            message = {
                "Electronic properties": "Structure and calculated electronic properties",
                "Equation of state": "Energy versus volume and the fitted minimum",
                "Performance": "Wall time and sampled peak memory",
            }[title]

            def update():
                if self.screen_stack:
                    self.show("plot-values", message)
                    self.widget("trend").data = []

            self.call_from_thread(update)
            return
        if path.is_dir():
            rows = read(path / "state.json")["rows"]
            field = "energy_ry" if title == "Total energy" else "delta_mev_atom"
            values = [r[field] for r in rows if r.get(field) is not None]
        else:
            key = "accuracy" if title == "Estimated SCF accuracy" else "energy"
            with path.open(errors="replace") as lines:
                values = [v for kind, step, v in trace(lines) if kind == key and step]
        if not values:
            return
        unit = "meV/atom" if title == "Energy change" else "Ry"

        def show_plot():
            i = self.widget("charts").cursor_row
            if 0 <= i < len(self.options) and self.options[i] == option:
                self.show(
                    "plot-values",
                    f"{title}   /   {len(values)}\n\nFirst   {values[0]:.8g} {unit}\nLast    {values[-1]:.8g} {unit}",
                )
                self.widget("trend").data = values

        self.call_from_thread(show_plot)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted):
        # A queued highlight can arrive after Textual has removed the last screen.
        if not self.screen_stack or not event.data_table.is_mounted:
            return
        if event.data_table.id == "pool-grid":
            if self.page == "fleet" and self.widget("fleet-choice").value == "queue":
                toolbox.detail(self)
            return
        if event.data_table.id == "charts" and event.cursor_row < len(self.options):
            self.preview_chart(self.options[event.cursor_row])
        if event.data_table.id == "inputs" and event.cursor_row < len(self.files):
            self.preview_input(self.files[event.cursor_row])
        if event.data_table.id == "jobs" and event.cursor_row < len(self.jobs):
            self.root = self.jobs[event.cursor_row]
            self.last_rows = None
            self.tick()

    def on_data_table_row_selected(self, event: DataTable.RowSelected):
        key = event.data_table.id
        if key == "inputs":
            self.choose()
        elif key == "charts":
            self.generate()
        elif key == "jobs":
            self.widget("steps").focus()

    def choose(self):
        if self.files:
            self.source = self.files[self.widget("inputs").cursor_row]
            self.action_page("prepare")

    def tick(self):
        # Textual can drain a timer while the default screen still exists but
        # its child widgets have already begun unmounting.
        if not self.screen_stack or self.page not in ("fleet", "runs"):
            return
        required = (
            ("fleet-choice", "fleet-value-0", "pool-grid", "pool-caption", "fleet-output")
            if self.page == "fleet"
            else ("steps", "jobs", "log", "run-message", "view", "status")
        )
        screen = self.screen_stack[0]
        if any(not screen.query("#" + key) for key in required):
            return
        if self.page == "fleet":
            toolbox.refresh(self)
            return
        if self.root is None:
            return
        try:
            self.update_run()
        except (OSError, ValueError, KeyError) as exc:
            self.status(str(exc))

    def update_run(self):
        root = self.root
        s = campaign.snapshot(root)
        active = s["state"] in campaign.ACTIVE
        steps = self.widget("steps")
        if self.last_rows != s["rows"]:
            steps.clear()
            for row in s["rows"]:
                en = row.get("energy_ry")
                delta = row.get("delta_mev_atom")
                steps.add_row(
                    row["label"],
                    row["state"],
                    row["verdict"],
                    f"{en:.9f}" if en is not None else "—",
                    f"{delta:.5g}" if delta is not None else "—",
                )
            steps.move_cursor(row=s["current"])
            self.last_rows = s["rows"]
        jobs = self.widget("jobs")
        if root in self.jobs:
            jobs.update_cell_at((self.jobs.index(root), 2), s["state"])
        self.show("run-path", str(root))
        self.show(
            "phase",
            f"{s['state'].upper()}    /    {sum(r['verdict'] == 'converged' for r in s['rows'])} of {len(s['rows'])} validated    {s.get('message', '')}",
        )
        d = root / f"{steps.cursor_row + 1:03d}"
        log = tail(d / "pw.out") or tail(d / "check.out") or tail(root / "worker.log")
        if self.last_log != log:
            out = self.widget("log")
            out.clear()
            out.write_lines(log.splitlines()[-160:])
            self.last_log = log
        stats = read(d / "metrics.json") if (d / "metrics.json").exists() else None
        hint = (
            f"{stats['seconds']}s   CPU {stats['cpu_pct']}%   RSS ~{stats['rss_mib']} MiB   "
            if stats
            else ""
        )
        row = s["rows"][steps.cursor_row]
        if receipt := row.get("exit"):
            hint = f"{receipt['seconds']}s   Peak RSS ~{receipt['peak_rss_mib']} MiB   "
        self.show("metrics", hint + spark(log))
        self.widget("stop").disabled = self.widget("cancel").disabled = not active
        self.widget("scratch").disabled = active
        self.widget("view").disabled = not (root / "report.html").is_file()
        self.show(
            "run-message",
            s.get(
                "report_error",
                "Select a point for its logs. Stop requests a clean exit. Cancel ends the process group.",
            ),
        )

    def find_charts(self):
        path = Path(self.value("where")).expanduser().resolve()

        def done(options):
            self.options = options
            self.widget("chart-preview").display = bool(options) and self.size.height >= 30
            self.graph = None
            table = self.widget("charts")
            table.clear()
            for title, source in options:
                table.add_row(
                    title, Text(os.path.relpath(source, path if path.is_dir() else path.parent))
                )
            self.show(
                "availability",
                f"{len(options)} plots available. Energy comparisons use validated runs. Iteration traces are diagnostic."
                if options
                else "No data yet. Select a completed campaign or a pw.x log with two or more iterations.",
            )
            self.widget("generate").disabled = not options
            self.widget("open").disabled = True
            self.show("generated", "")
            if self.page == "visuals":
                table.focus()

        self.task("Checking recorded data…", lambda: reports.suggestions(path), done)

    def generate(self):
        if not self.options:
            return
        option = self.options[self.widget("charts").cursor_row]

        def done(path):
            self.graph = path
            self.show("generated", f"Saved interactive HTML to {path}")
            self.widget("open").disabled = False
            self.widget("open").focus()

        self.task("Building interactive graph…", lambda: reports.visualize(option), done)

    def on_input_submitted(self, event: Input.Submitted):
        if self.page in ("lab", "fleet"):
            return self.dispatch(self.page + "-go")
        self.dispatch({"folder": "scan", "where": "find"}.get(event.input.id, "review"))

    def on_button_pressed(self, event: Button.Pressed):
        self.dispatch(event.button.id)

    def dispatch(self, key):
        try:
            self.handle(key)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            self.status(str(exc))

    def handle(self, key):
        if key.startswith("nav-"):
            return self.action_page(key[4:])
        if key == "quick-import-project":
            return toolbox.select(self, "import")
        if toolbox.handle(self, key):
            return
        if key in ("scan", "rescan"):
            self.scan()
        elif key == "new":
            dest = Path(self.value("folder")).expanduser().resolve()
            self.confirm(
                "Create a silicon project",
                f"{dest}\n\nCreate pseudos, 01-scf, 02-relax, 03-bands, 04-dos and visuals. Select F6 for property workflows.\n\nDownload and verify the Si.pz-vbc.UPF example. Existing files stay untouched.",
                "Create project",
                lambda: self.task(
                    "Preparing template and verified UPF…",
                    lambda: project.create(dest),
                    lambda _: self.scan(),
                ),
            )
        elif key == "choose":
            self.choose()
        elif key == "back":
            self.action_page("workspace")
        elif key == "presets":
            source, pseudo = self.source, self.value("pseudos") or None
            self.task(
                "Reading the current mesh and cutoffs…",
                lambda: flows.library(source, pseudo),
                lambda entries: self.push_screen(Library(entries), self.apply_flow),
            )
        elif key == "save-flow":
            self.push_screen(SaveFlow(), self.save_flow)
        elif key == "review":
            self.review_run()
        elif key == "reload":
            self.reload_jobs()
        elif key == "probe":
            self.check()
        elif key == "install":

            def install():
                return setup.install(lambda line: self.call_from_thread(self.status, line))

            self.confirm(
                "Set up managed CPU engine",
                setup.preview()
                + "\n\nSelect this build for future runs. QELOOM_PW takes precedence.",
                "Install",
                lambda: self.task("Installing…", install, lambda _: self.check()),
            )
        elif key == "find":
            self.find_charts()
        elif key == "generate":
            self.generate()
        elif key == "open":
            open_file(self.graph)
        elif self.root:
            root = self.root
            if key == "view":
                props = root / "001/stages/properties.html"
                eos = root / "eos.html"
                open_file(
                    props if props.is_file() else eos if eos.is_file() else root / "report.html"
                )
            elif key == "plots":
                self.widget("where").value = str(root)
                self.action_page("visuals")
            elif key in ("stop", "cancel"):
                msg = (
                    "Ask QE to write a checkpoint and stop. Restart is not guaranteed."
                    if key == "stop"
                    else "Terminate the process group. Unwritten progress may be lost."
                )
                self.confirm(
                    key.title() + " campaign",
                    msg,
                    key.title(),
                    lambda: self.task(
                        "Requesting stop…",
                        lambda: campaign.stop(root, key == "cancel"),
                        lambda _: self.status("Stop requested."),
                    ),
                )
            elif key == "scratch":

                def preview(info):
                    if not info["paths"]:
                        self.status("No scratch remains.")
                        return
                    msg = (
                        f"Remove {info['logical_bytes'] / 2**20:.1f} MiB logical, including any restart data. Keep inputs, logs, XML and reports.\n\n"
                        + "\n".join(info["paths"])
                    )
                    self.confirm(
                        "Remove scratch?",
                        msg,
                        "Remove scratch",
                        lambda: self.task(
                            "Removing scratch…",
                            lambda: campaign.scratch(root, True),
                            lambda _: self.status("Scratch removed. Results retained."),
                        ),
                    )

                self.task("Checking scratch…", lambda: campaign.scratch(root), preview)
