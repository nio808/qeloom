"""Small, private POSIX store. All readers see complete snapshots."""

import hashlib
import json
import os
import re
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


def home():
    return Path(os.getenv("QELOOM_HOME", "~/.local/share/qeloom")).expanduser().resolve()


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def save(path, obj):
    atomic(path, (json.dumps(obj, indent=2, allow_nan=False) + "\n").encode())


def read(path):
    return json.loads(path.read_bytes())


@contextmanager
def lock(name="run", grace=0):
    import fcntl

    home().mkdir(mode=0o700, parents=True, exist_ok=True)
    with (home() / f"{name}.lock").open("a") as f:
        deadline = time.monotonic() + grace
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as exc:
                if time.monotonic() >= deadline:
                    raise Busy(f"Another {name} is active in {home()}.") from exc
                time.sleep(0.02)
        # Duplicated by the detached worker. Last close releases the lease.
        yield f.fileno()


class Busy(RuntimeError):
    pass


def history():
    entries = (home() / "index").glob("*.json")
    runs = []
    for entry in entries:
        folder = Path(read(entry)["path"])
        if (folder / "state.json").is_file():
            runs.append(folder)
    return sorted(runs, key=lambda p: read(p / "plan.json")["created"], reverse=True)


def find(key="latest"):
    items = history()
    if key == "latest" and items:
        return items[0]
    matches = [d for d in items if d.name.startswith(key)]
    if len(matches) != 1:
        raise ValueError("Use a unique run ID from 'qeloom list'.")
    return matches[0]


def clean(text):
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "", text)


def tail(path, limit=16384):
    if not path.exists():
        return ""
    with path.open("rb") as f:
        f.seek(max(0, os.fstat(f.fileno()).st_size - limit))
        return clean(f.read(limit).decode(errors="replace"))
