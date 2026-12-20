#!/usr/bin/env python3
"""Break harness: apply each deliberate break, run the tests, show which went red, restore the file.

  mutate.py <breaks.json> [--only <name>] [--failed <regex>] [--out <file>] -- <test command>

<breaks.json> is a JSON list of {"name", "file", "find", "replace"}. `find` must occur exactly once
in `file` (paths are relative to the current directory); one edit per break.
The command runs unbroken first and a red baseline is refused. Each break is then applied, the
command run (stdout and stderr both read), and the file restored from a backup copy, never git,
and checked byte-identical, also on a crash or Ctrl-C.
Failed test names come from pytest (`FAILED x::y`), unittest (`FAIL:`/`ERROR:`) and jest/vitest
(`✕ name`) lines; --failed <regex> replaces that (group 1, or the whole match, is the name).
Prints a markdown break table, and writes it to --out too. Exit 1 when a break stays green, or
when no break went red at all (the harness is broken until one break is shown red by hand).
"""
import argparse
import filecmp
import json
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_FAILED = (r"^\s*FAILED (\S+::\S+)", r"^(?:FAIL|ERROR): (\S+)", r"^\s*\u2715 (.+?)(?: \(\d+ ?ms\))?$")
HEADER = "| Break | Result | Tests that went red |\n|---|---|---|"


def fail(message):
    print(f"mutate.py: {message}", file=sys.stderr)
    sys.exit(1)


def run(command):
    done = subprocess.run(command, capture_output=True, text=True, errors="replace")
    return done.returncode, done.stdout + done.stderr


def failed_names(output, patterns):
    names = []
    for pattern in patterns:
        for match in re.finditer(pattern, output, re.MULTILINE):
            name = match.group(1) if match.groups() else match.group(0)
            if name not in names:
                names.append(name)
    return names


def load_breaks(path, only):
    try:
        breaks = json.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        fail(f"cannot read {path}: {error}")
    if not isinstance(breaks, list) or not all(isinstance(item, dict) for item in breaks):
        fail(f"{path}: breaks must be a JSON list of objects")
    if only:
        breaks = [b for b in breaks if b.get("name") == only]
        if not breaks:
            fail(f"no break named {only}")
    for item in breaks:
        name = item.get("name", "?")
        if not all(isinstance(item.get(key), str) for key in ("name", "file", "find", "replace")):
            fail(f"break {name}: needs string name, file, find and replace")
        try:
            data = Path(item["file"]).read_bytes()
        except OSError as error:
            fail(f"break {name}: cannot read {item['file']}: {error}")
        count = data.count(item["find"].encode())
        if item["find"] == "" or count != 1:
            fail(f"break {name}: find matches {count} times in {item['file']}, need exactly 1")
    return breaks


def run_break(item, command, patterns, backup_dir):
    target = Path(item["file"])
    backup = Path(backup_dir) / "backup"
    shutil.copy2(target, backup)
    try:
        target.write_bytes(target.read_bytes().replace(item["find"].encode(), item["replace"].encode(), 1))
        code, output = run(command)
    finally:
        shutil.copy2(backup, target)
        if not filecmp.cmp(backup, target, shallow=False):
            fail(f"{target} differs from its backup after break {item['name']}")
    if code == 0:
        return "green", ""
    names = failed_names(output, patterns)
    if not names:
        return "red (names not parsed)", ""
    return "red", ", ".join(names)


def table(rows):
    lines = [HEADER]
    for name, result, names in rows:
        cells = [cell.replace("|", "\\|") for cell in (name, result, names)]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    if "--" not in argv:
        fail("usage: mutate.py <breaks.json> [--only <name>] [--failed <regex>] [--out <file>] -- <test command>")
    split = argv.index("--")
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("breaks")
    parser.add_argument("--only")
    parser.add_argument("--failed")
    parser.add_argument("--out")
    args = parser.parse_args(argv[:split])
    command = argv[split + 1:]
    if not command:
        fail("no test command after --")
    patterns = (args.failed,) if args.failed else DEFAULT_FAILED

    breaks = load_breaks(args.breaks, args.only)
    code, output = run(command)
    if code != 0:
        tail = "\n".join(output.splitlines()[-20:])
        fail(f"baseline is red; the tests must pass before any break.\n{tail}")

    rows = []
    with tempfile.TemporaryDirectory() as backup_dir:
        for item in breaks:
            result, names = run_break(item, command, patterns, backup_dir)
            rows.append((item["name"], result, names))
    text = table(rows)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n")
    if not any(result.startswith("red") for _, result, _ in rows):
        print("harness broken: no break went red; show one red by hand before trusting this")
        return 1
    return 1 if any(result == "green" for _, result, _ in rows) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
