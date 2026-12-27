#!/usr/bin/env python3
"""Save each reviewer's handed-back report, word for word, to a run's review file.

  save_reports.py <out file> <Heading>=<agent id>...

Each report is the last SubagentHandback in the reviewer's own transcript, under `## <Heading>` in the order given.
Writes nothing and exits 1 when any report is missing. CLAUDE_HOME overrides ~/.claude.
"""
import glob
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "grade-run" / "scripts"))
import transcript  # noqa: E402


def report(agent):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", agent):
        sys.exit(f"{agent!r} is not an agent id")
    home = os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")
    found = glob.glob(os.path.join(glob.escape(home), "projects", "*", "*", "subagents", f"agent-{agent}.jsonl"))
    if len(found) != 1:
        sys.exit(f"expected one transcript for agent {agent} under {home}/projects, found {len(found)}")
    reply = transcript.grader_reply(found[0])[1]
    if not reply:
        sys.exit(f"{found[0]} has no SubagentHandback; the reviewer hasn't replied")
    return reply


def main(out, reports):
    sections = []
    for given in reports:
        heading, _, agent = given.partition("=")
        sections.append(f"## {heading}\n\n{report(agent).rstrip()}\n")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text("\n".join(sections), encoding="utf-8")
    print(f"saved {len(sections)} report(s) to {out}")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2:])
