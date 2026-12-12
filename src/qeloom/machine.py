"""Read-only capability probes and reproducible process plans."""

import os
import platform
import shutil
from pathlib import Path

import psutil

from .store import home, read, sha

GIB = 1024**3


def transport_env():
    """The managed Linux profile runs on one host, including hosts without usable NICs."""
    return {"UCX_TLS": "self,sm"} if platform.system() == "Linux" else {}


def engine():
    override = os.environ.get("QELOOM_PW")
    if override:
        path = Path(override).expanduser()
    elif (home() / "engine.json").is_file():
        path = Path(read(home() / "engine.json")["pw"])
    elif found := shutil.which("pw.x"):
        path = Path(found)
    else:
        return None
    if path.is_file() and os.access(path, os.X_OK):
        return path.resolve()


def probe():
    pw = engine()
    cpu = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    ram = psutil.virtual_memory().available
    cg = Path("/sys/fs/cgroup")
    try:
        quota, period = (cg / "cpu.max").read_text().split()
        cpu = min(cpu, max(1, int(quota) // int(period)))
    except (OSError, ValueError):
        pass
    try:
        ram = min(
            ram,
            max(0, int((cg / "memory.max").read_text()) - int((cg / "memory.current").read_text())),
        )
    except (OSError, ValueError):
        pass
    disk = home()
    while not disk.exists():
        disk = disk.parent
    wsl = "microsoft" in platform.release().lower()
    mpi = pw.parent / "mpiexec" if pw else None
    return {
        "system": ("WSL2 / Linux" if wsl else platform.system()) + " " + platform.machine(),
        "physical_cores": psutil.cpu_count(logical=False),
        "cpus": cpu,
        "available_gib": round(ram / GIB, 2),
        "free_gib": round(shutil.disk_usage(disk).free / GIB, 2),
        "storage": str(home()),
        "writable": os.access(disk, os.W_OK),
        "pw": str(pw) if pw else None,
        "mpi": str(mpi) if mpi and mpi.is_file() and os.access(mpi, os.X_OK) else None,
        "memory_limit": "admission only",
        "acceleration": "CPU profile",
        "warning": "Keep active runs on the Linux filesystem."
        if wsl and str(home()).startswith("/mnt/")
        else "",
    }


def resources(machine, ranks, threads, memory):
    if not machine["pw"]:
        raise ValueError("No executable pw.x. Install QE or set QELOOM_PW.")
    if ranks < 1 or threads < 1 or ranks * threads > machine["cpus"]:
        raise ValueError(f"Use positive ranks × threads up to {machine['cpus']} logical CPUs.")
    if ranks > 1 and not machine["mpi"]:
        raise ValueError("MPI needs an mpiexec next to pw.x. Try one rank.")
    if not 0 <= memory <= machine["available_gib"]:
        raise ValueError("RAM budget exceeds available GiB or is invalid.")
    if not machine["writable"] or machine["free_gib"] < 0.1:
        raise ValueError("Need writable run storage and at least 0.1 GiB free.")
    managed = Path(machine["pw"]).is_relative_to(home() / "engines")
    local_mac = managed and platform.system() == "Darwin" and ranks > 1
    host = ["-host", "localhost"] if local_mac else []
    if local_mac and platform.machine() == "x86_64":
        # Open MPI treats an explicit hostname without a slot count as one slot.
        host = ["--host", f"localhost:{ranks}", "--bind-to", "none"]
    cmd = [machine["mpi"], *host, "-n", str(ranks)] if ranks > 1 else []
    cmd += [machine["pw"], "-in", "pw.in"]
    env = {
        **(
            {"MPICH_INTERFACE_HOSTNAME": "localhost", "HYDRA_IFACE": "lo0"}
            if local_mac and platform.machine() == "arm64"
            else {}
        ),
        **(transport_env() if managed else {}),
        "OMP_NUM_THREADS": str(threads),
        "OMP_THREAD_LIMIT": str(threads),
        "OMP_WAIT_POLICY": "PASSIVE",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "VECLIB_MAXIMUM_THREADS": "1",
        "BLIS_NUM_THREADS": "1",
        "ESPRESSO_TMPDIR": "./scratch/",
    }
    return {
        "command": cmd,
        "env": env,
        "ranks": ranks,
        "threads": threads,
        "budget_gib": memory,
        "binaries": {p: sha(Path(p)) for p in {cmd[0], machine["pw"]}},
    }
