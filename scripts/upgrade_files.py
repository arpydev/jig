"""The files an upgrade touches: what is there, a write that can't be left half done, and a merge that keeps the user's
edits. Imported by upgrade.py and upgrade_rehearsal.py, not run directly."""
import fcntl
import hashlib
import json
import os
import stat
import subprocess
import tempfile
from contextlib import contextmanager

FILES = ("settings.json", "CLAUDE.md", "workflow-core.json", "workflow-packs", "workflow-hooks.json")
THEIRS = {"theirs": True}
PART = ".upgrade"
GONE = object()


class Stop(Exception):
    """The upgrade can't go on. The message says why and what to do."""


def run(args, **env):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", PYTHONDONTWRITEBYTECODE="1", **env)
    return subprocess.run(args, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="surrogateescape")


def git(core, *args):
    r = run(["git", "-C", core, *args])
    if r.returncode:
        raise Stop(f"git {args[0]} failed in {core}: {r.stderr.strip()}")
    return r.stdout


@contextmanager
def alone(home):
    """Hold the home, so two upgrades can't run at once."""
    folder = os.open(home, os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    except BlockingIOError:
        raise Stop(f"another upgrade is running in {home}") from None
    finally:
        os.close(folder)


def read(path):
    with open(path, "rb") as f:
        return f.read()


def write(path, data, mode):
    with open(path, "wb") as f:
        os.fchmod(f.fileno(), mode)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def text_of(data):
    return data.decode("utf-8", "surrogateescape")


def bytes_of(text):
    return text.encode("utf-8", "surrogateescape")


def as_json(data):
    return bytes_of(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def keep(data, blobs):
    """Put data in blobs, {digest: content}; returns its digest."""
    digest = hashlib.sha256(data).hexdigest()
    blobs[digest] = data
    return digest


def look(path, blobs):
    """What is at path: None, a link's target, or a file's permissions and digest, its content kept in blobs. The
    settings files are followed when they are links, since the user edits the file at the other end."""
    if os.path.islink(path) and os.path.basename(path) not in FILES:
        return {"link": os.readlink(path)}
    if os.path.isdir(path):
        return dict(THEIRS)
    if not os.path.exists(path):
        return None
    return {"file": keep(read(path), blobs), "mode": stat.S_IMODE(os.stat(path).st_mode)}


def managed(home, blobs):
    """{path in home: what is there} for the folders and files the installer writes to. Jig only ever adds links to
    the folders, so a file or folder there is the user's, and is named but not read."""
    paths = [os.path.join(home, folder, name) for folder in ("skills", "agents")
             if os.path.isdir(os.path.join(home, folder)) for name in os.listdir(os.path.join(home, folder))]
    for folder, folders, files in os.walk(os.path.join(home, "hooks")):
        paths += [os.path.join(folder, name) for name in files]
        paths += [os.path.join(folder, name) for name in folders if os.path.islink(os.path.join(folder, name))]
    found = {os.path.relpath(p, home): look(p, blobs) if os.path.islink(p) else dict(THEIRS) for p in sorted(paths)}
    return {**found, **{name: look(os.path.join(home, name), blobs) for name in FILES}}


def put(path, state, blobs):
    """Make path what state says, in one step: a kill leaves the old content or the new."""
    if os.path.basename(path) in FILES:
        path = os.path.realpath(path)
    if os.path.lexists(path + PART):
        os.remove(path + PART)
    if state == look(path, {}):
        return
    if state is None:
        os.remove(path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if "link" in state:
        os.symlink(state["link"], path + PART)
    else:
        write(path + PART, blobs[state["file"]], state["mode"])
    os.replace(path + PART, path)


def undo(path, entry, now, blobs):
    """What path should be once the upgrade's change is taken out of what is there now."""
    before, after = entry["before"], entry["after"]
    if now in (before, after):
        return before
    if not (now and after and "file" in now and "file" in after) or os.path.basename(path) not in FILES:
        return now
    base, mine, theirs = (blobs[state["file"]] if state else None for state in (after, now, before))
    try:
        merged = merge_json(base, mine, theirs) if path.endswith(".json") else merge_text(base, mine, theirs or b"")
    except ValueError as e:
        raise Stop(f"{path} is not valid JSON, so the upgrade's changes can't be taken out of it: {e}. Fix it, then "
                   "try again") from e
    mode = before["mode"] if before and now["mode"] == after["mode"] else now["mode"]
    return {"file": keep(merged, blobs), "mode": mode}


def merge_text(base, mine, theirs):
    with tempfile.TemporaryDirectory() as tmp:
        paths = [os.path.join(tmp, name) for name in ("mine", "base", "theirs")]
        for path, data in zip(paths, (mine, base, theirs)):
            write(path, data, 0o600)
        r = subprocess.run(["git", "merge-file", "-p", "--ours", *paths], capture_output=True)
    if r.returncode:
        raise Stop(f"git merge-file failed: {text_of(r.stderr).strip()}")
    return r.stdout


def merge_json(base, mine, theirs):
    old, new = json.loads(base), json.loads(mine)
    merged = merge(old, new, json.loads(theirs) if theirs is not None else type(old)())
    return mine if merged == new else as_json(merged)


def merge(base, mine, theirs):
    """theirs, with every change that mine made to base kept. Where both changed one value, mine wins."""
    if mine == base:
        return theirs
    parts = [parts_of(value) for value in (base, mine, theirs)]
    if theirs == base or mine is GONE or None in parts:
        return mine
    olds, mines, news = parts
    out = {}
    for key in [*mines, *(k for k in news if k not in mines)]:
        value = merge(olds.get(key, GONE), mines.get(key, GONE), news.get(key, GONE))
        if value is GONE and theirs is GONE and not isinstance(mines[key], (dict, list)):
            value = mines[key]
        if value is not GONE:
            out[key] = value
    return list(out.values()) if isinstance(mine, list) else out


def parts_of(value):
    """A dict or list as {key: item}, with a hook known by its command and a group by its matcher; else None."""
    if value is GONE:
        return {}
    if not isinstance(value, list):
        return value if isinstance(value, dict) else None
    out = {}
    for item in value:
        known = isinstance(item, dict) and ("command" in item or "hooks" in item)
        key = json.dumps([item.get(k) for k in ("event", "matcher", "command")] if known else item)
        out[key, sum(k == key for k, _ in out)] = item
    return out
