"""Manage a workflow run's friction log.

Usage:
  python3 -I log.py start RUN [--skill SKILL]
  python3 -I log.py add RUN STEP WHAT COST [--type TYPE]
"""
import argparse
import fcntl
import os
import sys
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "setup-workflow/scripts"))
import settings  # noqa: E402


@contextmanager
def log_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".log.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


HEADER = """## Friction log
| Step | Type | What happened | Cost |
|---|---|---|---|"""


def start(path, run, repo, session, skill="<the workflow skill running>"):
    path = Path(path)
    if path.is_file():
        return False
    try:
        log = path.open("x", encoding="utf-8")
    except FileExistsError:
        if not path.is_file():
            raise
        return False
    try:
        with log:
            log.write(f"""# {run}: <summary>

Started: {date.today()}  Repo: {repo}
Sessions: {session}
Skill: {skill}

{HEADER}

## Retro outcome
| Lesson | Fix went to | Change |
|---|---|---|
""")
    except BaseException:
        path.unlink()
        raise
    return True


def add(path, args):
    if not path.exists():
        raise ValueError(f"missing log, run log.py start {args.run} first")
    with path.open(encoding="utf-8", newline="") as log:
        lines = log.readlines()
    header = HEADER.splitlines()
    for offset, line in enumerate(lines):
        if line.strip() == header[0]:
            index = offset + len(header)
            if [part.strip() for part in lines[offset:index]] == header:
                break
    else:
        raise ValueError(f"missing or invalid friction table in {path}")
    newline = "\r\n" if line.endswith("\r\n") else "\n"
    while index < len(lines) and lines[index].startswith("|"):
        index += 1
    if not lines[index - 1].endswith("\n"):
        lines[index - 1] += newline
    fields = (args.step, args.type, args.what, args.cost)
    cells = ["<br>".join(value.splitlines()).replace("\\", "\\\\").replace("|", r"\|") for value in fields]
    lines.insert(index, "| " + " | ".join(cells) + " |" + newline)
    with TemporaryDirectory(dir=path.parent) as folder:
        updated = Path(folder) / path.name
        with updated.open("w", encoding="utf-8", newline="") as log:
            log.writelines(lines)
        updated.chmod(path.stat().st_mode & 0o777)
        updated.replace(path)
    row = lines[index].rstrip("\r\n")
    with path.open(encoding="utf-8", newline="") as log:
        written = log.readlines()
    if index >= len(written) or written[index].rstrip("\r\n") != row:
        raise ValueError(f"read-back of {path} doesn't hold the row just added")
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start")
    begin.add_argument("run")
    begin.add_argument("--skill", default="<the workflow skill running>")
    entry = commands.add_parser("add")
    for name in ("run", "step", "what", "cost"):
        entry.add_argument(name)
    entry.add_argument("--type", default="")
    args = parser.parse_args()
    if not args.run.strip() or Path(args.run).name != args.run or "\n" in args.run or "\r" in args.run:
        parser.error("run must be a single non-empty filename")
    root = settings.main_checkout(".")
    run_data = settings.load(root).get("runData")
    if not isinstance(run_data, str) or not run_data.strip():
        parser.error("set runData in .claude/workflow.json to a non-empty directory path")
    data = Path(settings.expand(root, run_data))
    path = data / "runs" / f"{args.run}.md"
    try:
        with log_lock(path):
            if args.command == "start":
                session = os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CODEX_THREAD_ID") or "<session id>"
                created = start(path, args.run, Path(root).name, session, args.skill)
                print(f"{'created' if created else 'exists, unchanged'} {path}")
            else:
                print(add(path, args))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
