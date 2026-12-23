#!/usr/bin/env python3
"""Break harness: apply each deliberate break, run the tests, show which went red, restore the file.

  mutate.py <breaks.json> [--only <name>] [--failed <regex>] [--out <file>] [--timeout <s>] -- <test command>

<breaks.json> is a JSON list of {"name", "file", "find", "replace"}. `find` must occur exactly once
in `file` (paths are relative to the current directory) and differ from `replace`; one edit per break.
The command runs unbroken first and a red or hanging baseline is refused. Each break is then applied,
the command run (stdout and stderr both read; a run past --timeout, 600s by default, counts as red),
and the file restored from a backup copy, never git, and checked byte-identical, also on a crash,
Ctrl-C or SIGTERM. A timeout, Ctrl-C or SIGTERM also stops every process the command started. The restored file gets a fresh mtime, so build tools that compare timestamps
(cargo, make) rebuild it instead of keeping the broken build. The command runs with PYTHONDONTWRITEBYTECODE=1: a same-size break made in the
same second as the file's last write would otherwise be hidden by a stale .pyc and read green.
Failed test names come from pytest (`FAILED`/`ERROR`/`SUBFAILED x::y`), unittest (`FAIL:`/`ERROR:`)
and jest/vitest (`✕ name` or `× name`) lines; --failed <regex> replaces that (group 1, or the whole match, is the name).
Prints a markdown break table, and writes it to --out too. Exit 1 when a break stays green, or
when no break went red at all (the harness is broken until one break is shown red by hand).
"""
import argparse
import contextlib
import filecmp
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_FAILED = (
    r"^\s*(?:SUB)?(?:FAILED|ERROR)(?:\(.*?\))? (\S+::.+?)(?: - .*)?$",
    r"^(?:FAIL|ERROR): (\S+)",
    r"^\s*[\u2715\u00d7] (.+?)(?: \(?\d+ ?ms\)?)?$",
)
DEFAULT_TIMEOUT = 600
SIGNALS = {signal.SIGINT, signal.SIGTERM}
HEADER = "| Break | Result | Tests that went red |\n|---|---|---|"


def fail(message):
    print(f"mutate.py: {message}", file=sys.stderr)
    sys.exit(1)


def run(command, timeout):
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
                          start_new_session=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}) as started:
        try:
            out, err = started.communicate(timeout=timeout)
        except BaseException as stopped:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(started.pid, signal.SIGKILL)
            if isinstance(stopped, subprocess.TimeoutExpired):
                return None, ""
            raise
    return started.returncode, out + err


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
        if item["find"] == item["replace"]:
            fail(f"break {name}: find and replace are the same, so nothing would break")
    return breaks


def run_break(item, command, patterns, backup_dir, timeout):
    target = Path(item["file"])
    backup = Path(backup_dir) / "backup"
    shutil.copy2(target, backup)
    try:
        target.write_bytes(target.read_bytes().replace(item["find"].encode(), item["replace"].encode(), 1))
        code, output = run(command, timeout)
    finally:
        pending = signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
        shutil.copy(backup, target)
        signal.pthread_sigmask(signal.SIG_SETMASK, pending)
        if not filecmp.cmp(backup, target, shallow=False):
            fail(f"{target} differs from its backup after break {item['name']}")
    if code is None:
        return "red (timed out)", ""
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
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    args = parser.parse_args(argv[:split])
    command = argv[split + 1:]
    if not command:
        fail("no test command after --")
    if args.timeout <= 0:
        fail("--timeout must be more than 0 seconds")
    patterns = (args.failed,) if args.failed else DEFAULT_FAILED

    breaks = load_breaks(args.breaks, args.only)
    code, output = run(command, args.timeout)
    if code is None:
        fail(f"baseline timed out after {args.timeout:g}s; raise --timeout or fix the hang")
    if code != 0:
        tail = "\n".join(output.splitlines()[-20:])
        fail(f"baseline is red; the tests must pass before any break.\n{tail}")

    rows = []
    with tempfile.TemporaryDirectory() as backup_dir:
        for item in breaks:
            result, names = run_break(item, command, patterns, backup_dir, args.timeout)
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
