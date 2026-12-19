#!/usr/bin/env python3
"""The grader's ticket source: a ticket and its parent, as plain text.

  ticket.py <ticket> [--parent <id>] [--repo <path>] > <scratchpad>/<ticket>-ticket.md

Reads each issue with `gh issue view <n> --json number,title,body,labels,comments` and prints its
title, labels, body and comments, the ticket first. Says `comments: none` and `parent: none given`
rather than leaving them out. Exits 1, printing nothing, when gh fails or an issue's body is empty
(a grader given an empty ticket grades against the wrong source). Exits 2 when the project's
tracker is not GitHub: fetch the ticket the way `settings.py get tracker.tickets` says instead.
"""
import argparse
import json
import os
import subprocess
import sys

SETTINGS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
                        "setup-workflow", "scripts", "settings.py")
FIELDS = "number,title,body,labels,comments"


def fail(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def tracker_kind(repo):
    r = subprocess.run([sys.executable, SETTINGS, "get", "tracker.kind", "--repo", repo],
                       capture_output=True, text=True)
    if r.returncode:
        fail(r.stderr.strip() or "no tracker in the project settings")
    return r.stdout.strip()


def fetch(n, repo):
    r = subprocess.run(["gh", "issue", "view", n, "--json", FIELDS], capture_output=True, text=True, cwd=repo)
    if r.returncode:
        fail(f"#{n}: gh issue view failed: {r.stderr.strip()}")
    try:
        issue = json.loads(r.stdout)
    except json.JSONDecodeError:
        fail(f"#{n}: gh printed no JSON")
    if not (issue.get("body") or "").strip():
        fail(f"#{n}: the issue body is empty; give the grader another source or stop")
    return issue


def render(role, issue):
    labels = ", ".join(label["name"] for label in issue.get("labels") or []) or "none"
    out = [f"# {role}: #{issue['number']} {issue['title']}", f"labels: {labels}", "", issue["body"].strip(), ""]
    comments = [c["body"].strip() for c in issue.get("comments") or [] if (c.get("body") or "").strip()]
    out.append("## Comments" if comments else "comments: none")
    for c in comments:
        out += ["", c, "", "---"]
    return "\n".join(out) + "\n"


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ticket")
    p.add_argument("--parent")
    p.add_argument("--repo", default=os.getcwd())
    a = p.parse_args(argv)
    kind = tracker_kind(a.repo)
    if kind != "github":
        fail(f"tracker kind {kind}: fetch the ticket the way `settings.py get tracker.tickets` says", 2)
    ticket = fetch(a.ticket, a.repo)
    parent = fetch(a.parent, a.repo) if a.parent else None
    text = render("Ticket", ticket)
    text += "\n" + (render("Parent", parent) if parent else "parent: none given\n")
    sys.stdout.write(text)


if __name__ == "__main__":
    main(sys.argv[1:])
