"""Manage a workflow run's friction log.

Usage:
  python3 -I log.py start RUN [--skill SKILL]
  python3 -I log.py add RUN STEP WHAT COST [--type TYPE]
  python3 -I log.py gaps RUN TRANSCRIPT...   list errored tool results (hook denials, shell errors) to check against the log
"""
import argparse
import fcntl
import json
import os
import sys
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "setup-workflow/scripts"))
import settings  # noqa: E402
from resolve import session_id  # noqa: E402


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


def friction_table(path, lines):
    """(first row, line after the last row) of the friction table, as indexes into the log's lines."""
    header = HEADER.splitlines()
    for offset, line in enumerate(lines):
        if line.strip() == header[0]:
            index = offset + len(header)
            if [part.strip() for part in lines[offset:index]] == header:
                break
    else:
        raise ValueError(f"missing or invalid friction table in {path}")
    end = index
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    return index, end


def add(path, args):
    if not path.exists():
        raise ValueError(f"missing log, run log.py start {args.run} first")
    with path.open(encoding="utf-8", newline="") as log:
        lines = log.readlines()
    first, index = friction_table(path, lines)
    newline = "\r\n" if lines[first - 2].endswith("\r\n") else "\n"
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


def stalls(transcript):
    """Tool results a transcript marks as errors (hook denials, shell errors), each cut to 160 characters."""
    found = []
    with open(transcript, encoding="utf-8") as lines:
        for line in lines:
            try:
                content = json.loads(line).get("message", {}).get("content")
            except (ValueError, AttributeError):
                continue
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error"):
                    body = block.get("content")
                    if isinstance(body, list):
                        body = " ".join(b.get("text", "") for b in body if isinstance(b, dict))
                    found.append(" ".join(str(body).split())[:160])
    return found


def gaps(path, transcripts):
    """Lines for each errored tool result in the transcripts, then how many rows the friction log holds."""
    rows = 0
    if Path(path).is_file():
        first, end = friction_table(path, Path(path).read_text(encoding="utf-8").splitlines())
        rows = end - first
    out = [f"{len(found)} errored tool result(s) in {name}" for name, found in
           ((Path(t).name, stalls(t)) for t in transcripts)]
    out += [f"  - {s}" for t in transcripts for s in stalls(t)]
    out.append(f"friction log rows: {rows}. Each stall above with no row is a gap: add it, or say why it isn't friction.")
    return out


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
    gap = commands.add_parser("gaps")
    gap.add_argument("run")
    gap.add_argument("transcripts", nargs="+")
    args = parser.parse_args()
    if not args.run.strip() or Path(args.run).name != args.run or "\n" in args.run or "\r" in args.run:
        parser.error("run must be a single non-empty filename")
    root = settings.main_checkout(".")
    run_data = settings.load(root).get("runData")
    if not isinstance(run_data, str) or not run_data.strip():
        parser.error("set runData in the project settings to a non-empty directory path")
    data = Path(settings.expand(root, run_data))
    path = data / "runs" / f"{args.run}.md"
    try:
        with log_lock(path):
            if args.command == "start":
                session = session_id() or os.environ.get("CODEX_THREAD_ID") or "<session id>"
                created = start(path, args.run, Path(root).name, session, args.skill)
                print(f"{'created' if created else 'exists, unchanged'} {path}")
            elif args.command == "gaps":
                print("\n".join(gaps(path, args.transcripts)))
            else:
                print(add(path, args))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
