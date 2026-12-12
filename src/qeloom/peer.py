"""One request per SSH invocation. No listener, remote path arguments or shell payloads."""

import base64
import json
import re
import shlex
import socket
import subprocess
import sys
from pathlib import Path

from . import __version__, campaign
from .inputs import SAFE
from .machine import probe
from .store import Busy, clean, digest, find, history, home, now, read, save, tail

LIMIT = 128 * 1024**2
PROTOCOL = 1
PRODUCT = re.compile(
    r"001/stages/(?:(?:relax|final-scf|charge|bands|bands-x|nscf|dos|pdos)/(?:pw\.in|pw\.out|launch\.json|exit\.json|result\.xml)|properties\.json|stages\.json|bands\.dat(?:\.gnu)?|density\.cube|dos\.dat|projection\.pdos_[A-Za-z0-9_.#()+-]+)"
)


def alias(host):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}", host):
        raise ValueError("Use an SSH config Host alias, e.g. mac or lab-pc.")
    return host


def identifier(name):
    if not re.fullmatch("[0-9a-f]{32}", name):
        raise ValueError("Expected a full 32 character run ID.")
    return name


def pack(data):
    if len(data) > LIMIT:
        raise ValueError("File exceeds transfer budget.")
    return {"sha256": digest(data), "body": base64.b64encode(data).decode()}


def unpack(item):
    data = base64.b64decode(item["body"], validate=True)
    if len(data) > LIMIT or digest(data) != item["sha256"]:
        raise ValueError("File checksum or transfer size mismatch.")
    return data


def install_files(folder, files):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.resolve() != folder:
        raise ValueError("Transfer destinations cannot contain symlinks.")
    for name, item in files.items():
        if not re.fullmatch(SAFE, name) and not re.fullmatch(
            r"projection\.pdos_[A-Za-z0-9_.#()+-]+", name
        ):
            raise ValueError("Invalid file name.")
        path = folder / name
        data = unpack(item)
        if path.is_symlink():
            raise ValueError("Unexpected link.")
        if path.exists():
            if path.read_bytes() != data:
                raise ValueError("Conflicting transfer. Use a fresh submission.")
        else:
            with path.open("xb") as f:
                f.write(data)


def summary(root):
    plan = read(root / "plan.json")
    s = campaign.snapshot(root)
    n = s["current"]
    d = root / plan["points"][n]["dir"]
    return dict(
        id=root.name,
        state=s["state"],
        source=Path(plan["source"]).name,
        current=n + 1,
        count=len(s["rows"]),
        message=s.get("message", ""),
        metrics=read(d / "metrics.json") if (d / "metrics.json").is_file() else {},
        log=tail(d / "pw.out", 1300) or tail(d / "check.out", 1300),
    )


def scheduler(folder, req):
    job = folder / "scheduler.json"
    if job.exists():
        return read(job)
    if (folder / "submitting").exists():
        raise ValueError("Submission uncertain. Check squeue manually.")
    ranks = int(req["ranks"])
    threads = int(req["threads"])
    minutes = int(req.get("minutes", 60))
    if min(ranks, threads, minutes) < 1:
        raise ValueError("Invalid Slurm allocation.")
    command = [
        sys.executable,
        "-m",
        "qeloom",
        "run",
        str(folder / "task.in"),
        "--pseudos",
        str(folder / "pseudos"),
        "--key",
        folder.name,
        "--ranks",
        str(ranks),
        "--threads",
        str(threads),
        "--wait",
    ]
    script = "#!/bin/sh\nexec " + shlex.join(command) + "\n"
    (folder / "submitting").touch(exist_ok=False)
    out = (
        subprocess.check_output(
            [
                "sbatch",
                "--parsable",
                "--nodes=1",
                f"--ntasks={ranks}",
                f"--cpus-per-task={threads}",
                f"--time={minutes}",
                "--output=slurm-%j.log",
            ],
            cwd=folder,
            input=script,
            text=True,
            stderr=subprocess.STDOUT,
        )
        .strip()
        .split(";")[0]
    )
    if not out.isdigit():
        raise ValueError("Unknown sbatch response. Check squeue.")
    data = dict(state="scheduled", job=out, id=folder.name)
    save(job, data)
    return data


def handle(req):
    op = req["op"]
    if op == "hello":
        return dict(
            version=__version__,
            hostname=socket.gethostname(),
            machine=probe(),
            active=[p.name for p in history() if campaign.snapshot(p)["state"] in campaign.ACTIVE],
        )
    if op == "list":
        return [summary(p) for p in history()[:30]]
    key = identifier(req["id"])
    folder = home() / "inbox" / key
    if op == "submit":
        install_files(folder, {"task.in": req["input"]})
        install_files(folder / "pseudos", req["pseudos"])
        if req.get("slurm"):
            if req.get("workflow"):
                raise ValueError("Slurm accepts independent SCF tasks.")
            return scheduler(folder, req)
        plan = campaign.prepare(
            folder / "task.in",
            key=key,
            pseudo_dir=folder / "pseudos",
            ranks=int(req["ranks"]),
            threads=int(req["threads"]),
            workflow=req.get("workflow"),
        )
        try:
            return summary(campaign.submit(plan))
        except Busy:
            return {"state": "busy", "id": key}
    try:
        root = find(key)
    except ValueError:
        if not (folder / "scheduler.json").is_file():
            raise
        info = read(folder / "scheduler.json")
        job = info["job"]
        if not job.isdigit():
            raise ValueError("Invalid scheduler receipt.")
        out = subprocess.check_output(
            ["squeue", "-h", "--me", "-j", job, "-o", "%T"], text=True
        ).strip()
        if not out:
            raise ValueError("No active allocation or receipt. Inspect the Slurm job log.")
        if op == "stop":
            subprocess.run(["scancel", job], check=True)
            return dict(info, state="stopped")
        return dict(info, message=out)
    if op == "status":
        return summary(root)
    if op == "stop":
        campaign.stop(root)
        return summary(root)
    if op == "fetch":
        s = campaign.snapshot(root)
        if s["state"] in campaign.ACTIVE:
            raise ValueError("Wait until the run finishes.")
        names = [
            "plan.json",
            "inventory.json",
            "state.json",
            "source.in",
            "events.log",
            "results.csv",
            "results.json",
            "provenance.json",
        ]
        if s["rows"][0].get("products"):
            names.extend(
                name for name in read(root / "inventory.json")["files"] if PRODUCT.fullmatch(name)
            )
        for i in range(len(s["rows"])):
            names.extend(
                f"{i + 1:03}/{name}"
                for name in [
                    "pw.in",
                    "pw.out",
                    "pw.exit.json",
                    "check.in",
                    "check.out",
                    "input.diff",
                    "result.xml",
                ]
            )
        files = {}
        size = 0
        for name in names:
            f = root / name
            if f.is_file() and f.resolve() == f:
                size += f.stat().st_size
                if size > LIMIT:
                    raise ValueError("Evidence exceeds 128 MiB. Copy manually.")
                files[name] = pack(f.read_bytes())
        return files
    raise ValueError("Unknown peer operation.")


def serve():
    try:
        data = sys.stdin.buffer.read(2 * LIMIT + 1)
        if len(data) > 2 * LIMIT:
            raise ValueError("Request too large.")
        msg = json.loads(data)
        if msg["protocol"] != PROTOCOL:
            raise ValueError("Update the QELoom peer.")
        result = {"result": handle(msg)}
    except Exception as exc:
        result = {"error": clean(str(exc))[:2000]}
    print(json.dumps(result, allow_nan=False))


def call(host, op, *, transport=None, **args):
    msg = dict(args, op=op, protocol=PROTOCOL)
    if alias(host) == "local":
        return handle(msg)
    profile = home() / "peers" / (host + ".json")
    if transport is None:
        transport = read(profile).get("transport", "ssh") if profile.exists() else "ssh"
    if transport not in ("ssh", "windows"):
        raise ValueError("Choose ssh for Linux or Mac, windows for the Windows OpenSSH service.")
    remote = (
        'exec "$HOME/.local/bin/qeloom" peer'
        if transport == "ssh"
        else "wsl.exe -d Ubuntu-24.04 --cd ~ --exec ./.local/bin/qeloom peer"
    )
    cmd = [
        "ssh",
        "-T",
        "-oBatchMode=yes",
        "-oStrictHostKeyChecking=yes",
        "-oForwardAgent=no",
        "-oClearAllForwardings=yes",
        "-oConnectTimeout=8",
        "-oServerAliveInterval=10",
        "-oServerAliveCountMax=2",
        "--",
        host,
        remote,
    ]
    run = subprocess.run(cmd, input=json.dumps(msg).encode(), capture_output=True, timeout=180)
    if run.returncode:
        raise ValueError(f"{host} SSH failed. " + clean(run.stderr.decode(errors="replace")[-500:]))
    result = json.loads(run.stdout)
    if "error" in result:
        raise ValueError(f"{host} · " + result["error"])
    return result["result"]


def register(host, transport="ssh"):
    info = call(host, "hello", transport=transport)
    save(home() / "peers" / (alias(host) + ".json"), dict(info, checked=now(), transport=transport))
    return info


def addresses():
    return ["local"] + sorted(
        p.stem for p in (home() / "peers").glob("*.json") if p.stem != "local"
    )
