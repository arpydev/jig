"""Serialize run log updates with 'with log_lock(path):' around the full read and write."""
import fcntl
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def log_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".log.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
