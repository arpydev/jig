#!/usr/bin/env python3
"""Merge hook entries from hooks.json files into Claude Code's settings.json.

Usage: hooks.py [--home <claude home>] [--dry-run] <hooks.json>...
       hooks.py [--home <claude home>] [--dry-run] --remove-all

Each hooks.json (the core's, and one per pack) has "files" (the hook scripts install.sh links
into <home>/hooks/) and "entries": {event, matcher (optional), command, timeout}. "{hooks}" in a
command becomes the hooks folder: ~/.claude/hooks for the default home, the full path, quoted for the shell, otherwise.

Safe to rerun. An entry already in settings.json with the same event, matcher and command as a listed
one, whoever wrote it, is kept once, with the listed timeout (copies in any group with that event and
matcher are dropped, a changed timeout restored). Entries it wrote are recorded in
<home>/workflow-hooks.json with the hooks.json they came from; an entry it wrote that its
hooks.json no longer lists is removed. Any other entry is never touched, and neither are entries
from a hooks.json not named in this run. scripts/doctor.py checks the result.
--remove-all removes every entry it wrote, whichever hooks.json it came from (uninstall.sh).

It also adds ~/.jig/runs, the default run data folder, to permissions.additionalDirectories, so a
session in any project writes its run records without a prompt; --remove-all takes it out again.
"""
import json
import os
import shlex
import shutil
import sys

RECORD = "workflow-hooks.json"


def run_data_dir():
    return os.path.join(os.path.expanduser("~"), ".jig", "runs")


def merge_run_data_dir(settings, remove):
    """Add (or with <remove>, take out) the run data folder in additionalDirectories; return the line to print."""
    folder = run_data_dir()
    if remove:
        dirs = settings.get("permissions", {}).get("additionalDirectories", [])
        if folder not in dirs:
            return None
        dirs.remove(folder)
        if not dirs:
            del settings["permissions"]["additionalDirectories"]
            if not settings["permissions"]:
                del settings["permissions"]
        return f"removed   additionalDirectories: {folder}"
    dirs = settings.setdefault("permissions", {}).setdefault("additionalDirectories", [])
    if folder in dirs:
        return f"ok        additionalDirectories: {folder}"
    dirs.append(folder)
    return f"added     additionalDirectories: {folder}"


def hooks_dir(home):
    default = os.path.expanduser("~/.claude")
    return "~/.claude/hooks" if os.path.realpath(home) == os.path.realpath(default) else shlex.quote(os.path.join(home, "hooks"))


def read_json(path, empty):
    if not os.path.exists(path):
        return empty
    with open(path) as f:
        return json.load(f)


def write_json(path, data):
    path = os.path.realpath(path)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    if os.path.exists(path):
        shutil.copymode(path, tmp)
    os.replace(tmp, path)


def wanted(sources, home):
    out = []
    for source in sources:
        for e in read_json(source, {}).get("entries", []):
            out.append({"source": source, "event": e["event"], "matcher": e.get("matcher"),
                        "command": e["command"].replace("{hooks}", hooks_dir(home)),
                        "timeout": e.get("timeout", 10)})
    return out


def key(e):
    return (e["event"], e.get("matcher"), e["command"])


def find_group(settings, event, matcher):
    for group in settings.get("hooks", {}).get(event, []):
        if group.get("matcher") == matcher:
            return group
    return None


def merge(settings, record, sources, entries):
    """Change settings in place; return (new record, lines to print)."""
    lines = []
    listed = {key(e) for e in entries}
    kept = []
    for r in record:
        if r["source"] in sources and key(r) not in listed:
            group = find_group(settings, r["event"], r.get("matcher"))
            if group:
                group["hooks"] = [h for h in group.get("hooks", []) if h.get("command") != r["command"]]
                if not group["hooks"]:
                    settings["hooks"][r["event"]].remove(group)
                    if not settings["hooks"][r["event"]]:
                        del settings["hooks"][r["event"]]
            lines.append(f"removed   {r['event']} {r.get('matcher') or '(all)'}: {r['command']}")
        else:
            kept.append(r)
    recorded = {key(r) for r in kept}
    for e in entries:
        group = find_group(settings, e["event"], e["matcher"])
        groups = [g for g in settings.get("hooks", {}).get(e["event"], []) if g.get("matcher") == e["matcher"]]
        same = [h for g in groups for h in g.get("hooks", []) if h.get("command") == e["command"]]
        if same:
            where = f"{e['event']} {e['matcher'] or '(all)'}: {e['command']}"
            fixes = []
            if len(same) > 1:
                for g in groups:
                    if any(h.get("command") == e["command"] and h is not same[0] for h in g.get("hooks", [])):
                        g["hooks"] = [h for h in g["hooks"] if h.get("command") != e["command"] or h is same[0]]
                        if not g["hooks"]:
                            settings["hooks"][e["event"]] = [x for x in settings["hooks"][e["event"]] if x is not g]
                fixes.append(f"dropped {len(same) - 1} copy")
            if same[0].get("timeout") != e["timeout"]:
                same[0]["timeout"] = e["timeout"]
                fixes.append(f"timeout {e['timeout']}")
            lines.append(f"fixed     {where} ({', '.join(fixes)})" if fixes else f"ok        {where}")
        else:
            if not group:
                group = {"matcher": e["matcher"], "hooks": []} if e["matcher"] is not None else {"hooks": []}
                settings.setdefault("hooks", {}).setdefault(e["event"], []).append(group)
            group["hooks"].append({"type": "command", "command": e["command"], "timeout": e["timeout"]})
            lines.append(f"added     {e['event']} {e['matcher'] or '(all)'}: {e['command']}")
        if key(e) not in recorded:
            kept.append({k: e[k] for k in ("source", "event", "matcher", "command")})
            recorded.add(key(e))
    return kept, lines


def main(argv):
    home = os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")
    dry = False
    remove_all = False
    sources = []
    i = 0
    while i < len(argv):
        if argv[i] == "--home":
            home = argv[i + 1]
            i += 2
            continue
        if argv[i] == "--dry-run":
            dry = True
        elif argv[i] == "--remove-all":
            remove_all = True
        else:
            sources.append(os.path.realpath(argv[i]))
        i += 1
    if not sources and not remove_all:
        print(__doc__, file=sys.stderr)
        return 2
    settings_path = os.path.join(home, "settings.json")
    record_path = os.path.join(home, RECORD)
    settings = read_json(settings_path, {})
    old = read_json(record_path, [])
    if remove_all:
        sources = sorted({r["source"] for r in old})
    record, lines = merge(settings, old, sources, [] if remove_all else wanted(sources, home))
    line = merge_run_data_dir(settings, remove_all)
    if line:
        lines.append(line)
    for line in lines:
        print(("would be " + line) if dry and not line.startswith("ok") else line)
    if not dry:
        os.makedirs(home, exist_ok=True)
        write_json(settings_path, settings)
        write_json(record_path, record)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
