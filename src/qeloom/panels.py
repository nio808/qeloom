"""Declarative Textual views. No process or filesystem side effects."""

from rich.text import Text
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    ContentSwitcher,
    DataTable,
    Footer,
    Input,
    Label,
    Log,
    Select,
    Sparkline,
    Static,
)

PAGES = {
    "workspace": "Project",
    "prepare": "Prepare",
    "runs": "Runs",
    "visuals": "Visuals",
    "system": "System",
    "lab": "Lab",
    "fleet": "Fleet",
}


def table(key):
    return DataTable(id=key, cursor_type="row", zebra_stripes=True)


def button(text, key, primary=False):
    return Button(text, id=key, variant="primary" if primary else "default", compact=True)


def note(text="", key=None, style="hint"):
    return Static(text, id=key, classes=style, markup=False)


def field(key, caption, value="", placeholder=""):
    with Vertical(classes="field"):
        yield Label(caption)
        yield Input(value, placeholder=placeholder, id=key, compact=True)


def layout():
    with Horizontal(id="brand"):
        yield Static("◈  QELOOM", id="wordmark")
        yield note("", "health", "health")
    with Horizontal(id="nav"):
        for i, (page, name) in enumerate(PAGES.items(), 1):
            yield button(f"F{i}  {name}", "nav-" + page)
    with ContentSwitcher(initial="workspace", id="pages"):
        with VerticalScroll(id="workspace", classes="page"):
            yield note("Project folder", style="title")
            with Horizontal(classes="row"):
                yield Input(id="folder", compact=True)
                yield button("Scan", "scan")
                yield button("New project", "new", True)
            yield note("", "workspace-info")
            with Horizontal(id="browser"):
                yield table("inputs")
                yield Static(id="peek", markup=False)
            with Horizontal(classes="row"):
                yield button("Prepare run", "choose", True)
                yield button("Refresh", "rescan")
                yield button("Import", "quick-import-project")
            yield note("", "recent", "sub")
            yield note("", "latest")
        with VerticalScroll(id="prepare", classes="page"):
            yield note("", "source", "title")
            yield note("01    Scientific settings", style="sub")
            with Horizontal(classes="row"):
                yield Select(
                    [
                        ("Single SCF", "single"),
                        ("K-point sweep", "mesh"),
                        ("Cutoff sweep", "cutoff"),
                    ],
                    value="single",
                    allow_blank=False,
                    compact=True,
                    id="mode",
                )
                yield Input(
                    id="points", compact=True, placeholder="Uses input as supplied", disabled=True
                )
            yield note("", "rule")
            with Horizontal(classes="form"):
                yield from field(
                    "tolerance", "Stop target · meV/atom", "", "Blank runs every point"
                )
                yield from field("pseudos", "UPF directory", "", "From input")
            yield note("02    Compute budget", style="sub")
            with Horizontal(classes="form"):
                yield from field("ranks", "MPI ranks", "1")
                yield from field("threads", "Threads per rank", "1")
                yield from field("memory", "Free GiB required", "0")
            yield note("", "capacity")
            yield note("", "run-plan", "details")
            with Horizontal(classes="row"):
                yield button("Review changes", "review", True)
                yield button("Presets", "presets")
                yield button("Save flow", "save-flow")
                yield button("Back", "back")
        with VerticalScroll(id="runs", classes="page"):
            with Horizontal(classes="row"):
                yield note("Campaigns", style="title")
                yield button("Refresh", "reload")
            yield table("jobs")
            yield note("", "run-path")
            yield note("", "phase", "sub")
            yield table("steps")
            yield note("", "metrics")
            yield Log(id="log", max_lines=200)
            with Horizontal(classes="row"):
                yield button("Open HTML", "view", True)
                yield button("Visuals", "plots")
                yield button("Scratch", "scratch")
                yield button("Stop", "stop")
                yield button("Cancel", "cancel")
            yield note("", "run-message")
        with VerticalScroll(id="visuals", classes="page"):
            yield note("Explore results", style="title")
            with Horizontal(classes="row"):
                yield Input(id="where", compact=True)
                yield button("Find graphs", "find", True)
            yield note("", "availability")
            yield table("charts")
            with Horizontal(id="chart-preview"):
                yield note("", "plot-values")
                yield Sparkline([], id="trend")
            with Horizontal(classes="row"):
                yield button("Generate HTML", "generate", True)
                yield button("Open graph", "open")
            yield note("", "generated")
        with VerticalScroll(id="system", classes="page"):
            yield note("Local machine", style="title")
            yield note("", "doctor", "details")
            with Horizontal(classes="row"):
                yield button("Check again", "probe")
                yield button("Set up QE", "install", True)
            yield note("", "installation")
        from .toolbox import pages

        yield from pages()
    yield note("", "status", "status")
    yield Footer()


class Confirm(ModalScreen[bool]):
    BINDINGS = [("escape", "back", "Back"), ("ctrl+enter", "accept", "Confirm")]

    def __init__(self, title, description, action):
        super().__init__()
        self.heading = title
        self.description = description
        self.label = action

    def compose(self):
        with Vertical(id="card"):
            yield note(self.heading, style="title")
            with VerticalScroll(id="body"):
                yield Static(
                    self.description
                    if isinstance(self.description, Text)
                    else Text(self.description)
                )
            with Horizontal(classes="row"):
                yield button("Back", "no")
                yield button(self.label, "yes", True)

    def on_mount(self):
        self.query_one("#no").focus()

    def on_button_pressed(self, event):
        event.stop()
        self.dismiss(event.button.id == "yes")

    def action_back(self):
        self.dismiss(False)

    def action_accept(self):
        self.dismiss(True)


class Library(ModalScreen):
    BINDINGS = [("escape", "back", "Back")]

    def __init__(self, recipes):
        super().__init__()
        self.recipes = recipes

    def compose(self):
        with Vertical(id="card"):
            yield note("Choose a starting point", style="title")
            yield note(
                "Edit every setting before launch. These are exploration ranges, not accuracy guarantees."
            )
            yield table("recipes")
            yield note("", "intent", "sub")
            with Horizontal(classes="row"):
                yield button("Back", "no")
                yield button("Use settings", "yes", True)

    def on_mount(self):
        box = self.query_one(DataTable)
        box.add_columns("Flow", "Points", "MPI × threads")
        for item in self.recipes:
            box.add_row(
                Text(item.name),
                Text(item.points or "Original input"),
                f"{item.ranks} × {item.threads}",
            )
        box.focus()

    def on_data_table_row_highlighted(self, event):
        event.stop()
        item = self.recipes[event.cursor_row]
        self.query_one("#intent").update(
            item.description or "Project flow. Review values against the current file."
        )

    def on_data_table_row_selected(self, event):
        event.stop()
        self.dismiss(self.recipes[event.cursor_row])

    def on_button_pressed(self, event):
        event.stop()
        self.dismiss(
            self.recipes[self.query_one(DataTable).cursor_row] if event.button.id == "yes" else None
        )

    def action_back(self):
        self.dismiss(None)


class SaveFlow(ModalScreen):
    BINDINGS = [("escape", "back", "Back")]

    def compose(self):
        with Vertical(id="card"):
            yield note("Save a project flow", style="title")
            yield note(
                "Keep the sweep, stop target and compute budget in flows/. The next input supplies the structure and UPFs."
            )
            yield Input(placeholder="Example  ·  Slab refinement", id="recipe-name")
            with Horizontal(classes="row"):
                yield button("Back", "no")
                yield button("Save flow", "yes", True)

    def on_input_submitted(self, event):
        event.stop()
        self.dismiss(event.value.strip())

    def on_button_pressed(self, event):
        event.stop()
        self.dismiss(self.query_one(Input).value.strip() if event.button.id == "yes" else None)

    def action_back(self):
        self.dismiss(None)
