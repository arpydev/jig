"""The runs an upgrade mustn't start under. Imported by upgrade.py, not run directly."""
import glob
import json
import os

from upgrade_files import Stop, read

RUN_FILES = ("-implement.json", "-state.json")


def is_over(path):
    """Whether the run in this state file has nothing left to do. One that can't be read may be active."""
    try:
        state = json.loads(read(path))
        if path.endswith("-implement.json"):
            return bool(state.get("finished"))
        return all(step["state"] != "pending" for name, step in state["steps"].items() if name != "explore")
    except (ValueError, KeyError, AttributeError, TypeError):
        return False


def active_runs(home):
    """The state files of unfinished runs, in ~/.jig/runs and wherever a session's marker points, and each marker
    that can't be read."""
    found = {path for kind in RUN_FILES for path in glob.glob(os.path.expanduser(f"~/.jig/runs/*/runs/*{kind}"))}
    for marker in glob.glob(os.path.join(glob.escape(home), "run-sessions", "*.json")):
        try:
            path = json.loads(read(marker)).get("run") or ""
            if path.endswith(RUN_FILES) and os.path.exists(path):
                found.add(path)
        except (ValueError, AttributeError):
            found.add(marker)
    return sorted(path for path in {os.path.realpath(path) for path in found} if not is_over(path))


def stop_for_runs(home):
    active = active_runs(home)
    if active:
        raise Stop(f"{len(active)} run{' is' if len(active) == 1 else 's are'} not finished, or can't be read. Finish "
                   "each one first; if you have given up on one, move its file out of its folder:\n  "
                   + "\n  ".join(active))
