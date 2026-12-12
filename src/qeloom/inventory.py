"""Point-in-time directory inventories. Never follow links during cleanup."""

from .store import now, save, sha


def catalog(root):
    files = {}
    for path in sorted(root.rglob("*")):
        key = path.relative_to(root).as_posix()
        if key == "inventory.json":
            continue
        item = path.lstat()
        if path.is_symlink():
            files[key] = {"kind": "link", "target": str(path.readlink())}
        elif path.is_dir():
            files[key] = {"kind": "directory"}
        elif path.is_file():
            info = {"kind": "file", "bytes": item.st_size, "mtime_ns": item.st_mtime_ns}
            if "scratch" not in path.relative_to(root).parts and key not in (
                "events.log",
                "worker.log",
                "state.json",
            ):
                info["sha256"] = sha(path)
            files[key] = info
        else:
            files[key] = {"kind": "other"}
    return {"captured": now(), "files": files}


def record(root):
    receipt = catalog(root)
    if (root / "stop").exists() and not (root / "cancel").exists():
        for key, item in receipt["files"].items():
            if "/scratch/" in key and item["kind"] == "file":
                item["sha256"] = sha(root / key)
    save(root / "inventory.json", receipt)
    return receipt


def check_scratch(root, folder, manifest):
    prefix = folder.relative_to(root).as_posix() + "/"
    for path in folder.rglob("*"):
        key = path.relative_to(root).as_posix()
        receipt = manifest.get(key)
        if (
            not key.startswith(prefix)
            or not receipt
            or path.is_symlink()
            or path.is_mount()
            or receipt["kind"] not in ("directory", "file")
        ):
            raise ValueError(f"Unrecognized scratch entry {key}. Inspect it before cleanup.")
        if (receipt["kind"] == "directory") != path.is_dir():
            raise ValueError(f"Changed scratch entry {key}.")
        if receipt["kind"] == "file":
            item = path.stat()
            if item.st_size != receipt["bytes"] or item.st_mtime_ns != receipt["mtime_ns"]:
                raise ValueError(f"Changed scratch file {key}. Move it aside before cleanup.")
            if "sha256" in receipt and sha(path) != receipt["sha256"]:
                raise ValueError(f"Checkpoint hash changed for {key}.")
