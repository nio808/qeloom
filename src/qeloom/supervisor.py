"""One process group per launch. Own the child even if the controller dies."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import psutil

from .campaign import ensure_inputs
from .store import atomic, now, read, save, sha


def check_limits(root, plan, start):
    limits = plan.get("limits", {})
    if limits.get("seconds") and time.time() - start >= limits["seconds"]:
        atomic(root / "stop", b"Wall time reached")
    if limits.get("disk"):
        total = 0
        for folder in root.glob("*/scratch"):
            for f in folder.rglob("*"):
                try:
                    if f.is_file() and not f.is_symlink():
                        total += f.stat().st_size
                except FileNotFoundError:
                    continue
        if total >= limits["disk"] * 2**30:
            atomic(root / "stop", b"Scratch budget reached")


def identity(pid):
    boot = Path("/proc/sys/kernel/random/boot_id")
    return {
        "pid": pid,
        "start": psutil.Process(pid).create_time(),
        "group": os.getpgid(pid),
        "boot": boot.read_text().strip() if boot.exists() else str(psutil.boot_time()),
    }


def supervise(root, index, kind, lease):
    plan = read(root / "plan.json")
    point = plan["points"][index]
    d = root / point["dir"]
    ensure_inputs(d, plan, point)
    launch = plan["launch"]
    cmd = [*launch["command"][:-1], kind + ".in"]
    env = dict(os.environ, **launch["env"])
    env["PATH"] = str(Path(plan["machine"]["pw"]).parent) + os.pathsep + env.get("PATH", "")
    start = time.monotonic()
    started = read(root / "state.json").get("start_time", time.time())
    stopped, killed, peak = False, None, 0
    out = d / (kind + ".out")
    with out.open("xb") as log:
        proc = subprocess.Popen(
            cmd,
            env=env,
            cwd=d,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            pass_fds=(lease,),
        )
        try:
            info = identity(proc.pid)
            info.update(started=now(), cwd=str(d), command=cmd)
            save(d / (kind + ".process.json"), info)
            leader = psutil.Process(proc.pid)
            tracked = {}
            while proc.poll() is None:
                check_limits(root, plan, started)
                if (root / "cancel").exists():
                    stopped = True
                    if killed is None or time.monotonic() - killed > 3:
                        try:
                            os.killpg(
                                proc.pid, signal.SIGTERM if killed is None else signal.SIGKILL
                            )
                        except ProcessLookupError:
                            pass
                        killed = time.monotonic()
                elif (root / "stop").exists() and not stopped:
                    (d / (plan["prefix"] + ".EXIT")).touch()
                    stopped = True
                try:
                    active = [leader, *leader.children(recursive=True)]
                    rss, cpu = 0, 0
                    for p in active:
                        rss += p.memory_info().rss
                        cpu += tracked.setdefault(p.pid, p).cpu_percent()
                    peak = max(peak, rss)
                    save(
                        d / "metrics.json",
                        {
                            "at": now(),
                            "kind": kind,
                            "rss_mib": round(rss / 2**20, 1),
                            "peak_rss_mib": round(peak / 2**20, 1),
                            "cpu_pct": round(cpu, 1),
                            "seconds": round(time.monotonic() - start, 1),
                        },
                    )
                except psutil.Error:
                    pass
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
    save(
        d / (kind + ".exit.json"),
        {
            "code": proc.returncode,
            "finished": now(),
            "stop_requested": stopped,
            "peak_rss_mib": round(peak / 2**20, 1),
            "seconds": round(time.monotonic() - start, 2),
            "log_sha256": sha(out),
        },
    )


if __name__ == "__main__":
    supervise(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3], int(sys.argv[4]))
