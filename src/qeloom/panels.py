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
    Static,
)

PAGES = {
    "workspace": "Project",
    "prepare": "Prepare",
    "runs": "Runs",
    "visuals": "Visuals",
    "system": "System",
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
        yield Static(" Q E / LOOM", id="wordmark")
        yield note("", "health", "health")
    with Horizontal(id="nav"):
        for i, (page, name) in enumerate(PAGES.items(), 1):
            yield button(f"{i}  {name}", "nav-" + page)
    with ContentSwitcher(initial="workspace", id="pages"):
        with VerticalScroll(id="workspace", classes="page"):
            yield note("Project folder", style="title")
            with Horizontal(classes="row"):
                yield Input(id="folder", compact=True)
                yield button("Scan", "scan")
                yield button("New project", "new", True)
            yield note("", "workspace-info")
            yield table("inputs")
            with Horizontal(classes="row"):
                yield button("Prepare run", "choose", True)
                yield button("Refresh", "rescan")
            yield note("", "recent", "sub")
            yield note("", "latest")
        with VerticalScroll(id="prepare", classes="page"):
            yield note("", "source", "title")
            yield note("Science", style="sub")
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
            yield note("Compute", style="sub")
            with Horizontal(classes="form"):
                yield from field("ranks", "MPI ranks", "1")
                yield from field("threads", "Threads per rank", "1")
                yield from field("memory", "Free GiB required", "0")
            yield note("", "capacity")
            with Horizontal(classes="row"):
                yield button("Review changes", "review", True)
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
