#!/usr/bin/env python3
"""What happened on one ticket of a spec run, in under 12 lines, to show the developer before they grade it blind.

  summary.py <spec> <ticket> [--repo <path>]

Facts only, read from the run's saved state, the merged commit, the implementers' transcripts and reports, and the raw
review. It never opens the grade file or the ledger. A review covers the whole run, so a finding counts for the ticket
when it names a file the ticket changed. A pause is a gap in a transcript while no tool was running. Exits 1, printing
nothing, when the state, the report or the review is missing, or the ticket isn't merged.
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import textwrap
from datetime import datetime

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "implement-spec", "scripts")]
import ledger  # noqa: E402
import prompt  # noqa: E402
import red_command  # noqa: E402

PAUSE_MINUTES = 10
SEVERITIES = ("critical", "high", "medium", "low")
UNRATED = "unrated"
RATED = "|".join(SEVERITIES)
NUMBER = r"(?:(?:#+ )?\**\d+\.\s|(?:[-*] )?\**[SC]\d+\**\s*\[[^\]]*\]\**)"
FINDING = re.compile(NUMBER)
LEADS = re.compile(rf"{NUMBER}\s*\**(?:(?:ours|existing|ran|reasoned)[,:]?\s+)*({RATED})\b|.*\(({RATED})\)", re.I)
GROUP = re.compile(rf"#+ ({RATED})\b", re.I)
OPEN = re.compile(r"(?:#+ |\*\*).*\b(?:open|unmet|unverified|skipped)\b", re.I)
CRITERIA = re.compile(r"#+ .*\bcriteria\b", re.I)
ITEM = re.compile(r"(?:[-*]|\d+\.) +(.*)")


def read(path):
    with open(prompt.existing(path), encoding="utf-8") as f:
        return f.read()


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if r.returncode:
        ledger.fail(r.stderr.strip())
    return r.stdout.strip()


def many(count, noun):
    return f"{count} {noun}" + ("" if count == 1 else "s")


def short(text, width):
    return textwrap.shorten(re.sub(r"[*`]", "", text), width, placeholder="...")


def section(text, heading):
    """The lines under each heading that matches, up to the next heading."""
    found, inside = [], False
    for line in text.splitlines():
        if heading.match(line):
            inside = True
        elif line.startswith("#"):
            inside = False
        elif inside:
            found.append(line)
    return found


def listed(items, width):
    return f"{len(items)}: " + "; ".join(short(i, width) for i in items) if items else "none listed"


def criteria(report):
    lines = section(report, CRITERIA)
    rows = [line.split("|")[1].strip() for line in lines if line.startswith("|")][2:]
    items = [m[1] for m in map(ITEM.match, lines) if m]
    headed = re.findall(r"^#+ Criterion (.*)", report, re.M)
    return listed(rows or items or headed, 60)


def open_items(report):
    return listed([m[1] for m in map(ITEM.match, section(report, OPEN)) if m], 60)


def changes(repo, commit):
    """Each file the commit changed, with its lines added and removed."""
    rows = [line.split("\t") for line in git(repo, "diff", "--numstat", "--no-renames", f"{commit}^", commit).splitlines()]
    return {path: (int(added.replace("-", "0")), int(gone.replace("-", "0"))) for added, gone, path in rows}


def size(changed):
    parts = []
    for name, wanted in (("code", True), ("tests and config", False)):
        lines = [n for path, n in changed.items() if red_command.is_code(path) == wanted]
        if lines:
            parts.append(f"{name} {many(len(lines), 'file')}, +{sum(a for a, _ in lines)} -{sum(g for _, g in lines)}")
    return "; ".join(parts) or "nothing changed"


def as_run(saved):
    """A saved command, whose words were joined by spaces, with its shell script as one word again."""
    before, flag, script = saved.partition("c ")
    return [*f"{before}{flag}".split(), script]


def red_runs(ticket):
    runs = ticket.get("red") or []
    if not runs:
        return "none recorded"
    text = f"{len(runs)}, {sum(r['beforeCode'] for r in runs)} before the code changed"
    unproven = sum(red_command.problem(as_run(r["command"])) is not None for r in runs)
    return text + (f"; {unproven} could fail with the tests passing" if unproven else "")


def reruns(ticket):
    agents, fixes = len(ticket["agents"]), ticket["fixes"]
    if agents == 1 and not fixes:
        return "none: one agent, no fix rounds"
    return f"{many(agents, 'agent')}, {many(fixes, 'fix round')}"


def pauses_in(path):
    """The minutes of each gap that ended with something other than a tool's result."""
    found, last = [], None
    with open(path, encoding="utf-8") as f:
        for line in f:
            entry = json.loads(line)
            if entry.get("type") not in ("user", "assistant") or "timestamp" not in entry:
                continue
            at = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00"))
            content = entry["message"]["content"]
            waited = isinstance(content, list) and any(b.get("type") == "tool_result" for b in content)
            if last and not waited:
                found.append((at - last).total_seconds() / 60)
            last = at
    return [minutes for minutes in found if minutes >= PAUSE_MINUTES]


def pauses(agents):
    home = glob.escape(os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude"))
    files = [glob.glob(os.path.join(home, "projects", "*", "*", "subagents", f"agent-{a}.jsonl")) for a in agents]
    found = [minutes for matches in files for path in matches[:1] for minutes in pauses_in(path)]
    missing = sum(not matches for matches in files)
    text = f"{len(found)}, the longest {round(max(found))} minutes" if found else "none"
    return text + (f" ({many(missing, 'transcript')} missing)" if missing else "")


def findings(review):
    """The review's numbered findings, as (severity, text)."""
    found, group, inside = [], None, False
    for line in review.splitlines():
        if FINDING.match(line):
            rated = LEADS.match(line)
            found.append([(rated[1] or rated[2]).lower() if rated else group or UNRATED, line])
            inside = True
        elif line.startswith("#"):
            heading = GROUP.match(line)
            group, inside = heading[1].lower() if heading else None, False
        elif inside:
            found[-1][1] += "\n" + line
    return found


def names_any(text, paths):
    named = set(re.findall(r"[\w./-]*\w\.\w+", text))
    return any(path == name or path.endswith("/" + name) for path in paths for name in named)


def tally(severities):
    return ", ".join(f"{severities.count(s)} {s}" for s in (*SEVERITIES, UNRATED) if s in severities) or "none"


def reviewed(review, paths):
    found = findings(review)
    return f"{tally([s for s, text in found if names_any(text, paths)])} (whole run: {tally([s for s, _ in found])})"


def summary(repo, spec, tid):
    runs = os.path.join(ledger.run_data(repo), "runs")
    ticket = prompt.merged_ticket(runs, spec, tid)
    passed = json.loads(read(os.path.join(runs, f"{spec}-state.json"))).get("passedTrees", [])
    reports = [read(path) for path in prompt.report_files(runs, spec, tid)]
    review = read(os.path.join(runs, f"{spec}-review.md"))
    changed = changes(repo, ticket["merged"])
    checked = git(repo, "rev-parse", f"{ticket['merged']}^{{tree}}") in passed
    return [
        (f"{spec} {tid}", ticket["title"]),
        ("Criteria its report answers", criteria(reports[0])),
        ("Size", size(changed)),
        ("Red runs", red_runs(ticket)),
        ("Reruns", reruns(ticket)),
        (f"Pauses over {PAUSE_MINUTES} minutes", pauses(ticket["agents"])),
        ("Checks", "passed on the merged tree" if checked else "no pass saved for the merged tree"),
        ("Open items in its report", open_items(reports[-1])),
        ("Review findings naming its files", reviewed(review, changed)),
    ]


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("spec")
    p.add_argument("ticket")
    p.add_argument("--repo", default=os.getcwd())
    args = p.parse_args(argv)
    print("\n".join(f"{name}: {fact}" for name, fact in summary(args.repo, args.spec, args.ticket)))


if __name__ == "__main__":
    main(sys.argv[1:])
