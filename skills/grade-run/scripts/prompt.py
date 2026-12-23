#!/usr/bin/env python3
"""The grader's prompt for one ticket of a spec run, filled from the run's saved state.

  prompt.py <spec> <ticket> --transcript <file> --ticket-source <file> [--direction <file>] [--repo <path>]

Takes the prompt from grade-run's SKILL.md, keeps the spec-to-PR lines, and fills in the change, the
review, the end-to-end result, the project's standards and the reports the implementer's handback
points to. Saves it as <runData>/runs/<spec>-<ticket>-grade.md and prints the one line to send to the
grader, then the run name to give `ledger.py add`. Exits 1, saving nothing, when a source is missing,
the ticket isn't merged, or that grade file already exists.
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import ledger  # noqa: E402

SKILL = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "SKILL.md")
MARKER = re.compile(r"(C\d )?\[(interactive|spec to PR)\] (.*)")


def template():
    with open(SKILL, encoding="utf-8") as f:
        block = re.search(r"^## Grader prompt$.*?^```text\n(.*?)^```$", f.read(), re.M | re.S)
    lines = []
    for line in block[1].splitlines():
        marked = MARKER.match(line)
        if not marked:
            lines.append(line)
        elif marked[2] == "spec to PR":
            lines.append((marked[1] or "") + marked[3])
    return "\n".join(lines) + "\n"


def settings(repo, *args):
    r = subprocess.run([sys.executable, ledger.SETTINGS, *args, "--repo", repo], capture_output=True, text=True)
    if r.returncode:
        ledger.fail(r.stderr.strip())
    return r.stdout.strip()


def existing(path):
    if not os.path.isfile(path):
        ledger.fail(f"missing source: {path}")
    return os.path.abspath(path)


def merged_ticket(runs, spec, tid):
    with open(existing(os.path.join(runs, f"{spec}-state.json")), encoding="utf-8") as f:
        ticket = json.load(f)["tickets"].get(tid)
    if ticket is None:
        ledger.fail(f"no ticket {tid} in run {spec}")
    if not ticket.get("merged"):
        ledger.fail(f"ticket {tid} is not merged")
    return ticket


def report_files(runs, spec, tid):
    """The implementer's report, then the report of each fix round."""
    fixes = glob.glob(os.path.join(glob.escape(runs), f"{spec}-{tid}-fix*-report.md"))
    return [existing(os.path.join(runs, f"{spec}-{tid}-report.md")), *sorted(fixes)]


def values(args, runs):
    ticket = merged_ticket(runs, args.spec, args.ticket)
    reports = report_files(runs, args.spec, args.ticket)
    return {
        "<TICKET>": f"#{args.ticket}",
        "<TICKET SOURCE>": existing(args.ticket_source),
        "<BRANCH>": f"{ticket['branch']} (merged as {ticket['merged']}, which leaves out other tickets' work)",
        "<BASE>": ticket["baseCommit"],
        "<REPO PATH>": ticket["worktree"],
        " (or PR <URL>)": "",
        "<TRANSCRIPT PATH>": existing(args.transcript),
        "<REPORT PATHS>": ", ".join(reports),
        "<REVIEW PATH>": existing(os.path.join(runs, f"{args.spec}-review.md")),
        "<E2E RESULT>": existing(os.path.join(runs, f"{args.spec}-e2e.md")),
        "<GLOSSARY PATH>": settings(args.repo, "get", "docs.glossary"),
        "<PROJECT STANDARDS FROM THE RETRO STEP ADDITIONS, or none>":
            ", ".join(settings(args.repo, "steps", "retro", "--paths").splitlines()) or "none",
        "<DIRECTION PATH or none>": existing(args.direction) if args.direction else "none",
    }


def fill(text, found):
    for placeholder, value in found.items():
        if placeholder not in text:
            ledger.fail(f"SKILL.md's prompt no longer has {placeholder}")
        text = text.replace(placeholder, value)
    left = re.findall(r"<[A-Z]{2}[^>]*>", text)
    if left:
        ledger.fail(f"nothing fills {', '.join(left)}")
    return text


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("spec")
    p.add_argument("ticket")
    p.add_argument("--transcript", required=True)
    p.add_argument("--ticket-source", required=True)
    p.add_argument("--direction")
    p.add_argument("--repo", default=os.getcwd())
    args = p.parse_args(argv)
    runs = os.path.join(ledger.run_data(args.repo), "runs")
    name = f"{args.spec}-{args.ticket}"
    path = os.path.join(runs, f"{name}-grade.md")
    text = fill(template(), values(args, runs))
    try:
        with open(path, "x", encoding="utf-8") as f:
            f.write(f"# Grade {name}\n\n## Prompt as sent\n\n{text}")
    except FileExistsError:
        ledger.fail(f"{path} already exists; move it aside to grade again")
    print(f"{ledger.GRADER_PROMPT_START} on a software ticket. Read {path} and follow the prompt in it exactly.")
    print(f"Record it with: ledger.py add --run {name}")


if __name__ == "__main__":
    main(sys.argv[1:])
