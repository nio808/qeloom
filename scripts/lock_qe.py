# /// script
# requires-python = ">=3.11"
# dependencies = ["py-rattler==0.30.0"]
# ///
"""Regenerate managed QE profiles with uv run scripts/lock_qe.py."""

import asyncio
import os
from pathlib import Path

import rattler as r

OUT = Path(__file__).resolve().parents[1] / "src/qeloom/profiles"


def virtual(name, version):
    return r.GenericVirtualPackage(
        r.PackageName("__" + name), r.Version(version), r.BuildString("0")
    )


async def profile(target, gateway):
    host = [virtual("unix", "0")]
    if target.startswith("linux"):
        host += [virtual("glibc", "2.28"), virtual("linux", "5.15")]
    else:
        host.append(virtual("osx", "13"))
    mpi = "openmpi" if target == "osx-64" else "mpich"
    records = await r.solve(
        ["conda-forge"],
        [f"qe ==7.6 mpi_{mpi}*", "libblas * *openblas"],
        gateway=gateway,
        platforms=[target, "noarch"],
        virtual_packages=host,
    )
    packages = sorted(f"{p.url}#{p.sha256.hex()}" for p in records)
    size = sum(p.size for p in records)
    print(target, len(packages), size, flush=True)
    (OUT / f"{target}.txt").write_text(
        f"# download_bytes={size}\n@EXPLICIT\n" + "\n".join(packages) + "\n", newline="\n"
    )


async def main():
    OUT.mkdir(exist_ok=True, parents=True)
    gateway = r.Gateway(cache_dir=os.getenv("RATTLER_CACHE_DIR"), max_concurrent_requests=16)
    await asyncio.gather(
        *(profile(t, gateway) for t in ("linux-64", "osx-arm64", "osx-64", "linux-aarch64"))
    )


if __name__ == "__main__":
    asyncio.run(main())
