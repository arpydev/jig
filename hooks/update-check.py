#!/usr/bin/env python3
"""SessionStart hook: keep this machine's Jig install in sync, and tell the user when a newer release is out.

Sync: runs install.sh --dry-run with every pack in <claude home>/workflow-packs; if it would link or
register anything (a skill, agent or hook added to the core or a pack since the last install), it
runs install.sh for real and names what it installed in one line. Then, when the session's folder
is a repository with workflow settings, it runs setup-workflow's `settings.py link` (and `exclude`
when that linked something), so each skill in projectSkills is linked there. Neither step
overwrites anything: a conflict is counted in the line and left for the user. Owners get the sync
too, so a skill or hook added on the core's main branch reaches ~/.claude without a manual install.

Release check: compares the core's current release tag with the newest vX.Y.Z tag on its origin
remote, and if the remote is ahead, shows the user one line naming update.sh. The remote is asked at
most once a day (git ls-remote, 3s timeout); the answer is cached in
<claude home>/workflow-update-check.json, which update.sh deletes. Owners of the core
(workflow-core.json "owner": true) are never prompted, because they work on main. Any failure
(offline, no remote, no tags) is silent.
CLAUDE_HOME overrides ~/.claude; JIG_CORE overrides the core folder (both used by the tests).
"""
import json
import os
import re
import subprocess
import sys
import time

DAY = 24 * 60 * 60
TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


def version(tag):
    m = TAG.match(tag or "")
    return tuple(int(n) for n in m.groups()) if m else None


def git(core, *args, timeout=3):
    return subprocess.run(["git", "-C", core, *args], capture_output=True, text=True,
                          timeout=timeout, check=True).stdout.strip()


def run(args, timeout=8):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout.splitlines()


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def newest_remote_tag(core):
    out = git(core, "ls-remote", "--tags", "--refs", "origin", "v*")
    tags = [line.rsplit("refs/tags/", 1)[-1] for line in out.splitlines()]
    tags = [t for t in tags if version(t)]
    return max(tags, key=version) if tags else None


def releases_url(core):
    url = git(core, "remote", "get-url", "origin")
    m = re.match(r"^(?:https://github\.com/|git@github\.com:)(.+?)(?:\.git)?$", url)
    return f"https://github.com/{m.group(1)}/releases" if m else None


def linked_names(lines):
    return [os.path.basename(line.split()[1]) for line in lines if line.split()[:1] in (["linked"], ["relinked"])]


def conflicts(lines):
    return sum(line.startswith("CONFLICT") for line in lines)


def sync_install(home, core):
    try:
        with open(os.path.join(home, "workflow-packs")) as f:
            packs = [p for p in f.read().splitlines() if p and os.path.isdir(p)]
    except OSError:
        packs = []
    args = ["bash", os.path.join(core, "install.sh"), "--no-binary"] + [a for p in packs for a in ("--pack", p)]
    if not any(line.startswith("would ") for line in run(args + ["--dry-run"])):
        return None
    lines = run(args)
    names = linked_names(lines)
    entries = sum(line.startswith("added") and "/hooks/" in line for line in lines)
    parts = []
    if names:
        parts.append("linked " + ", ".join(names))
    if entries:
        parts.append(f"registered {entries} hook entr{'y' if entries == 1 else 'ies'} (active from the next session)")
    if conflicts(lines):
        parts.append(f"{conflicts(lines)} conflict(s) left alone (run {os.path.join(core, 'install.sh')} to see them)")
    return "Jig install synced: " + "; ".join(parts) + "." if parts else None


def sync_project(core, cwd):
    if not cwd or not os.path.isdir(cwd):
        return None
    settings = os.path.join(core, "skills", "setup-workflow", "scripts", "settings.py")
    lines = run([sys.executable, settings, "--repo", cwd, "link"])
    names = linked_names(lines)
    if names:
        run([sys.executable, settings, "--repo", cwd, "exclude"])
    parts = []
    if names:
        parts.append("linked project skills " + ", ".join(names))
    if conflicts(lines):
        parts.append(f"{conflicts(lines)} project skill conflict(s) left alone")
    return "Jig: " + "; ".join(parts) + "." if parts else None


def release_message(home, core):
    if read_json(os.path.join(home, "workflow-core.json")).get("owner"):
        return None
    cache_path = os.path.join(home, "workflow-update-check.json")
    cache = read_json(cache_path)
    latest = cache.get("latest")
    if time.time() - cache.get("checked", 0) >= DAY:
        try:
            latest = newest_remote_tag(core)
        except (OSError, subprocess.SubprocessError):
            pass  # offline or no remote: keep the last answer and try again tomorrow
        try:
            with open(cache_path, "w") as f:
                json.dump({"checked": int(time.time()), "latest": latest}, f)
        except OSError:
            pass
    if not version(latest):
        return None
    try:
        current = git(core, "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*")
    except subprocess.SubprocessError:
        current = None
    if version(current) and version(current) >= version(latest):
        return None
    have = f"you have {current}" if version(current) else "you are not on a release"
    msg = f"Jig {latest} is out ({have}). To update, run: {os.path.join(core, 'update.sh')}"
    try:
        url = releases_url(core)
        if url:
            msg += f" (what changed: {url})"
    except (OSError, subprocess.SubprocessError):
        pass
    return msg


def attempt(step, *args):
    try:
        return step(*args)
    except Exception:
        return None


def main(payload):
    home = os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")
    core = os.environ.get("JIG_CORE") or os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    msgs = [attempt(sync_install, home, core), attempt(sync_project, core, cwd), attempt(release_message, home, core)]
    msgs = [m for m in msgs if m]
    if msgs:
        print(json.dumps({"systemMessage": " ".join(msgs)}))


if __name__ == "__main__":
    try:
        raw = sys.stdin.read()
        main(json.loads(raw) if raw.strip() else {})
    except Exception:
        pass
    sys.exit(0)
