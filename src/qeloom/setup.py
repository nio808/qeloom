"""Install into a fresh, versioned prefix, then select it atomically."""

import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

from .machine import transport_env
from .store import atomic, home, lock, now, save, sha, tail

PACKAGE = Path(__file__).parent
MAMBA = "https://github.com/mamba-org/micromamba-releases/releases/download/2.10.0-0/micromamba-"
CHECKSUMS = {
    "linux-64": "701f39c06f8e6a670a0e186c8479b9e5c0502a2f0cda6cef65d83bdd2875e8bd",
    "linux-aarch64": "3bb56786e21b9b24024f599fe9185b4a59dc3f9f59937a42311ee583adbbb23c",
    "osx-64": "8421462a1ef1df9f7acd114f9e2a24c1332ce4f4e29f44465b4acb44e2755172",
    "osx-arm64": "c547639f5caf742236641c362746abb4a3505774753ecd08fe341643670c4c01",
}
PSEUDO = "Si.pz-vbc.UPF"
URL = "https://pseudopotentials.quantum-espresso.org/upf_files/" + PSEUDO
EXPECTED = "e8d933754cd51c6bb4b2a809151f89e0647e53d878bab88d26e1b5a5d68d5217"


def download(url, path, checksum):
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / "download"
        subprocess.run(
            [
                "curl",
                "-q",
                "-fsSL",
                "--retry",
                "3",
                "--proto",
                "=https",
                "--connect-timeout",
                "20",
                "--max-time",
                "300",
                url,
                "-o",
                str(tmp),
            ],
            check=True,
        )
        if sha(tmp) != checksum:
            raise ValueError("Checksum mismatch for " + url)
        os.replace(tmp, path)


def demo():
    folder = home() / "examples/silicon"
    with lock("example"):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / PSEUDO
        if not path.exists():
            download(URL, path, EXPECTED)
        if sha(path) != EXPECTED:
            raise ValueError(f"Edited example UPF. Move {path} aside to fetch it again.")
        inp = folder / "silicon.in"
        if not inp.exists():
            atomic(inp, (PACKAGE / "silicon.in").read_bytes())
        save(folder / "upf.json", {"url": URL, "sha256": EXPECTED})
    return inp


def profile():
    system = {"Linux": "linux", "Darwin": "osx"}.get(platform.system())
    arch = platform.machine().lower()
    if not system or arch not in ("x86_64", "arm64", "aarch64"):
        raise ValueError("Use Linux/WSL2 or macOS on x86-64 or ARM64.")
    suffix = "64" if arch == "x86_64" else ("aarch64" if system == "linux" else "arm64")
    target = system + "-" + suffix
    spec = PACKAGE / "profiles" / (target + ".txt")
    size = int(spec.read_text().splitlines()[0].split("=")[1])
    return target, spec, size


def preview():
    target, _, size = profile()
    return (
        f"QE 7.6 + {'Open MPI' if target == 'osx-64' else 'MPICH'}  /  {target}\n{home()}/engines\n"
        f"About {size // 10**6 + 20} MB download. Allow 2 GiB free. No sudo."
    )


def install(status=print):
    target, spec, size = profile()
    with lock("setup"):
        base = home() / "engines"
        base.mkdir(exist_ok=True)
        name = "qe-7.6-" + sha(spec)[:12]
        receipt = base / (name + ".json")
        if not receipt.exists():
            if shutil.disk_usage(base).free < size * 5:
                raise ValueError("Free at least 2 GiB for the managed installation.")
            binary = base / "micromamba-2.10.0"
            if not binary.exists() or sha(binary) != CHECKSUMS[target]:
                status("Fetching and verifying micromamba 2.10.0")
                download(MAMBA + target, binary, CHECKSUMS[target])
                binary.chmod(0o700)
            folder = Path(tempfile.mkdtemp(prefix=name + "-", dir=base))
            log = folder / "install.log"
            prefix = folder / "qe"
            status(f"Installing locked QE packages. Log at {log}")
            cmd = [
                str(binary),
                "--no-rc",
                "create",
                "-y",
                "-r",
                str(base / "cache"),
                "-p",
                str(prefix),
                "-f",
                str(spec),
            ]
            with log.open("wb") as out:
                run = subprocess.run(
                    cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT
                )
            if run.returncode:
                raise ValueError(f"QE install failed. See {log}\n{tail(log, 500)}")
            pw = prefix / "bin/pw.x"
            status("Checking the PWSCF banner and recording the package inventory")
            check = subprocess.run(
                [pw, "-in", "/dev/null"],
                cwd=folder,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=35,
                env=dict(os.environ, OMP_NUM_THREADS="1", **transport_env()),
            )
            if b"Program PWSCF" not in check.stdout:
                raise ValueError(
                    "pw.x did not start. " + check.stderr.decode(errors="replace")[-500:]
                )
            atomic(folder / "profile.txt", spec.read_bytes())
            files = {}
            for f in prefix.rglob("*"):
                key = str(f.relative_to(prefix))
                if f.is_symlink():
                    files[key] = {"symlink": os.readlink(f)}
                elif f.is_file():
                    files[key] = {"bytes": f.stat().st_size, "sha256": sha(f)}
            save(folder / "files.json", files)
            save(
                receipt,
                {
                    "created": now(),
                    "pw": str(pw),
                    "sha256": sha(pw),
                    "profile_sha256": sha(spec),
                    "target": target,
                    "folder": str(folder),
                    "probe": "PWSCF banner only",
                    "command": cmd,
                },
            )
        from .store import read

        data = read(receipt)
        if sha(Path(data["pw"])) != data["sha256"]:
            raise ValueError(f"Managed executable changed. Inspect {receipt}.")
        save(home() / "engine.json", data)
        return data["pw"]
