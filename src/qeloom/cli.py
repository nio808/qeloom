"""Scriptable surface. CLI and Textual use the same preparation and execution API."""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, campaign, project, reports, setup
from .machine import probe
from .store import clean, find, history, read, tail


def parser():
    p = argparse.ArgumentParser(
        prog="qeloom", description="Open the Quantum ESPRESSO workbench in the current directory."
    )
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="action")
    sub.add_parser("peer", help="one JSON exchange over trusted SSH")
    from .commands import commands

    commands(sub)
    sub.add_parser("doctor", help="show resource limits and resolved tools")
    sub.add_parser("setup", help="install the locked CPU build")
    sub.add_parser("demo", help="fetch the verified silicon example")
    sub.add_parser("list", help="show local campaigns")
    for action in ["init", "scan", "visuals", "ui"]:
        s = sub.add_parser(action)
        s.add_argument("path", type=Path, nargs="?", default=Path.cwd())
        if action == "init":
            s.add_argument("--offline", action="store_true", help="leave UPF download to the user")
        if action == "visuals":
            s.add_argument("--plot", type=int, help="generate selected plot number, starting at 1")
    for action in ["plan", "run"]:
        s = sub.add_parser(action)
        s.add_argument("path", type=Path)
        s.add_argument("--pseudos", dest="pseudo_dir")
        group = s.add_mutually_exclusive_group()
        group.add_argument("--meshes", default="", help="2,4,6 or 2x2x1,4x4x1")
        group.add_argument("--cutoffs", default="", help="comma-separated ecutwfc in Ry")
        s.add_argument(
            "--tolerance",
            type=float,
            default=0,
            help="stop after two successive changes within this many meV/atom",
        )
        s.add_argument("--ranks", type=int, default=1)
        s.add_argument("--threads", type=int, default=1)
        s.add_argument("--seconds", type=int, default=0, help="wall time budget, 0 unlimited")
        s.add_argument("--disk", type=float, default=0, help="logical scratch GiB, 0 unlimited")
        s.add_argument(
            "--memory", type=float, default=0, help="minimum available GiB (admission only)"
        )
        s.add_argument("--key", help="idempotency UUID")
        if action == "run":
            s.add_argument("--wait", action="store_true")
    for action in ["status", "logs", "stop", "report", "clean"]:
        s = sub.add_parser(action)
        s.add_argument("id", nargs="?", default="latest")
        if action == "stop":
            s.add_argument(
                "--force",
                action="store_true",
                help="terminate the process group, no checkpoint guarantee",
            )
        if action == "clean":
            s.add_argument(
                "--yes", action="store_true", help="remove only the listed scratch trees"
            )
        if action == "status":
            s.add_argument("--json", action="store_true")
            s.add_argument("--wait", action="store_true")
    return p


def show(root, wait=False, as_json=False):
    s = campaign.snapshot(root)
    while wait and s["state"] in campaign.ACTIVE:
        time.sleep(0.5)
        s = campaign.snapshot(root)
    if as_json:
        print(json.dumps(dict(s, path=str(root)), indent=2))
    else:
        print(clean(f"{root}\n{s['state']}   " + s.get("message", "")))
        for r in s["rows"]:
            print(
                r["label"],
                r["state"],
                r["verdict"],
                str(r["energy_ry"]) + " Ry" if "energy_ry" in r else "",
            )
        if s.get("report"):
            print(root / s["report"])
        if s.get("report_error"):
            print("Report failed:", s["report_error"], file=sys.stderr)
    if wait and (s["state"] != "completed" or s.get("report_error")):
        raise SystemExit(1)


def execute(args):
    op = args.pop("action")
    if op == "peer":
        from .peer import serve

        return serve()
    if args.pop("_tool", False):
        from .commands import execute_tool

        return execute_tool(op, args)
    if op in (None, "ui"):
        from .ui import Workbench

        Workbench(args.get("path", Path.cwd())).run()
    elif op == "doctor":
        print(json.dumps(probe(), indent=2))
    elif op == "setup":
        print(setup.preview(), flush=True)
        print(setup.install(lambda text: print(text, flush=True)))
    elif op == "demo":
        print(setup.demo())
    elif op == "init":
        print(project.create(args["path"], not args["offline"]))
    elif op == "scan":
        for path in project.discover(args["path"]):
            print(clean(str(path)))
    elif op == "visuals":
        options = reports.suggestions(args["path"])
        if args["plot"] is not None:
            if not 1 <= args["plot"] <= len(options):
                raise ValueError("Choose a listed plot number.")
            print(reports.visualize(options[args["plot"] - 1]))
        else:
            for i, (name, path) in enumerate(options, 1):
                print(i, name, clean(str(path)))
            if not options:
                print("No validated results or multi-iteration PWSCF traces found.")
    elif op in ("plan", "run"):
        wait = args.pop("wait", False)
        plan = campaign.prepare(**args)
        if op == "plan":
            print(json.dumps(plan, indent=2))
        else:
            root = campaign.submit(plan)
            print(root.name, flush=True)
            if wait:
                show(root, True)
    elif op == "list":
        for root in history():
            print(
                root.name,
                campaign.snapshot(root)["state"],
                clean(read(root / "plan.json")["source"]),
            )
    else:
        root = find(args["id"])
        state = campaign.snapshot(root)
        if op == "status":
            show(root, args["wait"], args["json"])
        elif op == "logs":
            d = root / f"{state['current'] + 1:03d}"
            print(tail(d / "pw.out") or tail(d / "check.out") or tail(root / "worker.log"))
        elif op == "stop":
            campaign.stop(root, args["force"])
        elif op == "clean":
            print(json.dumps(campaign.scratch(root, args["yes"]), indent=2))
        elif op == "report":
            if state["state"] in campaign.ACTIVE:
                raise ValueError("Wait until the campaign finishes.")
            print(reports.generate(root, state))


def main():
    try:
        execute(vars(parser().parse_args()))
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(clean(f"qeloom: {exc}"), file=sys.stderr)
        raise SystemExit(2)
