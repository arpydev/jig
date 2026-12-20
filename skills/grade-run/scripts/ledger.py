#!/usr/bin/env python3
"""The project's grade ledger: <runData>/grades.md.

Usage (from inside the repository, or with --repo):
  ledger.py add --agent <grader agent id> --run <run> --mode interactive|spec-to-pr --kind calibration|counted
                [--dev <A-F> | --no-dev <reason>] [--notes <text>] [--date YYYY-MM-DD]
      Read the grader's reply from its subagent transcript (its last SubagentHandback), save it
      under "## Grader report" in <runData>/runs/<run>-grade.md, and copy its gates, scores, mean
      and grade into a new row, word for word. Creates the ledger, with autonomy level 0 and the
      ladder, if there is none.
      An interactive run needs the developer's blind grade (--dev) or --no-dev with a reason,
      which is logged as an override. Dev stays blank under --no-dev.
      Exits 1, writing nothing, if there is not exactly one grader transcript for the agent id,
      it has no handback, the report lacks any of Gates, C1 to C7, Mean or Grade, a score isn't a
      whole number 0 to 4, the mean or grade contradicts the rubric, or the blind-grade flags are wrong.
  ledger.py level                 print the current autonomy level
  ledger.py gate <checkpoint>     print go if the current level passes the checkpoint without
                                  waiting for the developer, otherwise wait
  ledger.py path                  print the ledger's path

The ladder is CHECKPOINTS below. The ledger's "Autonomy ladder" section is written from it,
and `add` rewrites that section each time, so the text never drifts from the code.
"""
import argparse
import datetime
import glob
import json
import os
import re
import subprocess
import sys

SETTINGS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
                        "setup-workflow", "scripts", "settings.py")
COLUMNS = ["Date", "Run", "Mode", "Gates", "C1", "C2", "C3", "C4", "C5", "C6", "C7",
           "Mean", "Grader", "Dev", "Escaped", "Kind", "Notes"]
MODES = ["interactive", "spec-to-pr"]
KINDS = ["calibration", "counted"]
BOT_LOGINS = {"vercel"}
GRADER_PROMPT_START = "You are grading another AI agent's work"
LEVEL = re.compile(r"\*\*Current autonomy level: (\d+)\.\*\*")

# checkpoint: (lowest level that passes it without waiting, or None for never; what it is)
CHECKPOINTS = {
    "grill": (None, "the grill"),
    "plan": (None, "the plan (in spec to PR, the spec and its tickets)"),
    "merge": (1, "spec to PR: merge a ticket into the integration branch"),
    "layer": (1, "interactive: build a layer, run its checks and carry on to the next"),
    "pr-ready": (2, "mark the PR ready for review at the end of the run"),
    "outward": (None, "an irreversible or outward action: a push, merging into main, closing or editing an issue, "
                      "a deploy outside the developer's own stack"),
}
TO_REACH = {
    0: "Starting level",
    1: "Calibration done; 10 graded runs since; those 10 average B or better; no gate hit; no medium or high "
       "escaped defect; the developer's blind grade within one letter of the grader's on 8 of the 10 that had one "
       "(all of them, if fewer than 10 had one)",
    2: "Agreed with the developer at the time",
}


def ladder():
    """The ledger's "Autonomy ladder" section, written from CHECKPOINTS."""
    rows = []
    for lvl in sorted(TO_REACH):
        passes = [what for lowest, what in CHECKPOINTS.values() if lowest is not None and lowest <= lvl]
        rows.append(f"| {lvl} | {'; '.join(passes) or 'nothing'} | {TO_REACH[lvl]} |")
    never = "; ".join(what for lowest, what in CHECKPOINTS.values() if lowest is None)
    return ("## Autonomy ladder\n\n"
            "Written by `ledger.py` from its `CHECKPOINTS` table; `ledger.py gate <checkpoint>` answers from the same table.\n\n"
            "| Level | What may run without waiting | To reach it |\n|---|---|---|\n" + "\n".join(rows) + "\n\n"
            f"Always waits for the developer, at every level: {never}.\n\n"
            "Any gate hit, or an escaped high-severity defect, drops one level at once.\n\n")

HEADER = """# Run grades

**Current autonomy level: 0.** The developer decides every change of level; each one is noted under "Level changes".

Written by `grade-run`'s `scripts/ledger.py`. Scores come from the grader word for word; Claude never edits them. "Mode" is interactive (the developer approves each checkpoint) or spec-to-pr (implementer subagents). "Dev" is the developer's blind grade (blank when none was due). "Escaped" is filled in later, from defects found after the work was called ready.

{ladder}## Grades

| {cols} |
|{seps}|

## Level changes

| Date | From | To | Why |
|---|---|---|---|
""".replace("{cols}", " | ".join(COLUMNS)).replace("{seps}", "|".join(["---"] * len(COLUMNS)))


def header():
    return HEADER.replace("{ladder}", ladder())


def fail(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


def run_data(repo):
    r = subprocess.run([sys.executable, SETTINGS, "get", "runData", "--repo", repo], capture_output=True, text=True)
    if r.returncode:
        fail(r.stderr.strip() or "no runData in the project settings")
    run_data = os.path.expanduser(r.stdout.strip())
    if not os.path.isabs(run_data):
        root = os.path.dirname(os.path.dirname(subprocess.run(
            [sys.executable, SETTINGS, "path", "--repo", repo], capture_output=True, text=True, check=True).stdout.strip()))
        run_data = os.path.join(root, run_data)
    return run_data


def ledger_path(repo):
    return os.path.join(run_data(repo), "grades.md")


def find_reply(agent):
    """The grader's reply, read from its subagent transcript, never from a file Claude wrote."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", agent or ""):
        fail(f"--agent {agent!r} is not an agent id")
    home = os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")
    pattern = os.path.join(glob.escape(home), "projects", "*", "*", "subagents", f"agent-{agent}.jsonl")
    found = glob.glob(pattern)
    if len(found) != 1:
        fail(f"expected one transcript for agent {agent} under {home}/projects, found {len(found)}")
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import transcript
    try:
        prompt, reply = transcript.grader_reply(found[0])
    except OSError as error:
        fail(f"cannot read {found[0]}: {error}")
    if not (prompt or "").lstrip().startswith(GRADER_PROMPT_START):
        fail(f"{found[0]} is not a grader's transcript: its prompt doesn't start \"{GRADER_PROMPT_START}\"")
    if not reply:
        fail(f"{found[0]} has no SubagentHandback; the grader hasn't replied")
    return reply


def blind_grade(args):
    """Check --dev and --no-dev; return the no-dev reason to log, or None."""
    if args.dev is not None and args.no_dev is not None:
        fail("give --dev or --no-dev, not both")
    if args.dev is not None and not re.fullmatch(r"[A-F]", args.dev):
        fail(f"--dev {args.dev!r} must be one letter A to F")
    if args.no_dev is not None and not args.no_dev.strip():
        fail("--no-dev needs a reason")
    if args.mode == "interactive" and args.dev is None and args.no_dev is None:
        fail("an interactive run needs the developer's blind grade: --dev <A-F>, "
             "or --no-dev \"<reason>\" (logged as an override)")
    return args.no_dev.strip() if args.no_dev is not None else None


def log_no_dev(args, reason):
    """Log the override once the row is written; a missing module never blocks the run."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.realpath(__file__))))), "hooks"))
    command = f"ledger.py add --agent {args.agent} --run {args.run} --mode {args.mode} --no-dev"
    try:
        import override
        override.log("ledger.py", "blind-grade", command, reason, os.environ.get("CLAUDE_CODE_SESSION_ID"))
    except Exception as error:
        print(f"ledger.py: couldn't log the override ({error}); tell the developer.", file=sys.stderr)


def save_report(repo, run, reply):
    """Append the reply, word for word, under "## Grader report" in <runData>/runs/<run>-grade.md."""
    path = os.path.join(run_data(repo), "runs", f"{run}-grade.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    separator = "\n" if os.path.exists(path) else ""
    with open(path, "a", encoding="utf-8") as f:
        f.write(separator + "## Grader report\n\n" + reply)
        if not reply.endswith("\n"):
            f.write("\n")


def parse(report):
    """The grader's values as written. Missing lines are reported, not guessed.

    The grade file also holds the prompt as sent, whose placeholder lines would match first,
    so only the text after "## Grader report" is read when that heading is there."""
    report = report.split("\n## Grader report", 1)[-1]
    found, missing = {}, []
    patterns = {"Gates": r"^Gates:\s*(.+)$"}
    patterns.update({f"C{i}": rf"^C{i}\s+([0-9.]+)\s*:" for i in range(1, 8)})
    patterns.update({"Mean": r"^Mean:\s*(\S+)", "Grade": r"^Grade:\s*([A-F])\b"})
    for key, pattern in patterns.items():
        m = re.search(pattern, report, re.MULTILINE)
        if m:
            found[key] = m.group(1).strip()
        else:
            missing.append(key)
    if missing:
        fail(f"grade report lacks: {', '.join(missing)}")
    for i in range(1, 8):
        if found[f"C{i}"] not in {"0", "1", "2", "3", "4"}:
            fail(f"C{i} is {found[f'C{i}']}; the rubric needs a whole number 0 to 4, so ask the grader again")
    gates = found["Gates"]
    found["Gates"] = "none" if gates.lower().startswith("none") else ", ".join(dict.fromkeys(re.findall(r"\bG[1-9]\b", gates))) or gates
    mean = sum(int(found[f"C{i}"]) for i in range(1, 8)) / 7
    if found["Mean"] != f"{mean:.2f}":
        fail(f"Mean is {found['Mean']}; the scores give {mean:.2f}, so ask the grader again")
    grade = letter(mean, found["Gates"])
    if found["Grade"] != grade:
        fail(f"Grade is {found['Grade']}; the scores and gates give {grade}, so ask the grader again")
    return found


def letter(mean, gates):
    """The rubric's grade for a mean and a gates cell ("none" or "G4, G1")."""
    hits = set(gates.split(", "))
    if hits & {"G1", "G2", "G3"} or mean < 2:
        return "F"
    if hits & {"G4", "G5"} or mean < 2.5:
        return "D"
    if mean < 3:
        return "C"
    return "B" if mean < 3.5 else "A"


def cell(text):
    return (text or "").replace("|", "\\|").replace("\n", " ")


def add(args):
    if re.search(r"[/\\]", args.run) or args.run.startswith("."):
        fail(f"--run {args.run!r} must be a run name, not a path")
    no_dev_reason = blind_grade(args)
    reply = find_reply(args.agent)
    g = parse(reply)
    add_row(args, g, ledger_path(args.repo))
    save_report(args.repo, args.run, reply)
    if no_dev_reason:
        log_no_dev(args, no_dev_reason)


def add_row(args, g, path):
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(header())
    with open(path) as f:
        text = f.read()
    text = re.sub(r"## Autonomy ladder\n.*?(?=## Grades\n)", lambda _: ladder(), text, count=1, flags=re.S)
    marker = "\n## Level changes"
    if marker not in text:
        fail(f"{path} has no '## Level changes' section; fix the ledger by hand")
    values = [args.date or datetime.date.today().isoformat(), args.run, args.mode, g["Gates"]]
    values += [g[f"C{i}"] for i in range(1, 8)]
    values += [g["Mean"], g["Grade"], args.dev or "", "", args.kind, args.notes or ""]
    row = "| " + " | ".join(cell(v) for v in values) + " |\n"
    head, tail = text.split(marker, 1)
    with open(path, "w") as f:
        f.write(head.rstrip("\n") + "\n" + row + marker + tail)
    print(f"added {args.run} to {path}: {g['Grade']} (mean {g['Mean']}, gates {g['Gates']})")


def current_level(repo):
    path = ledger_path(repo)
    if not os.path.exists(path):
        return 0
    with open(path) as f:
        m = LEVEL.search(f.read())
    if not m:
        fail(f"{path} has no '**Current autonomy level: N.**' line")
    return int(m.group(1))


def gate(repo, checkpoint):
    lowest = CHECKPOINTS[checkpoint][0]
    return "go" if lowest is not None and current_level(repo) >= lowest else "wait"


def rows(text):
    """The Grades table's rows as lists of cells, in order, with the line each came from."""
    out = []
    for i, line in enumerate(text.split("\n")):
        if line.startswith("| 20"):
            cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip()[1:-1])]
            if len(cells) == len(COLUMNS):
                out.append((i, cells))
    return out


def on_github(repo):
    r = subprocess.run([sys.executable, SETTINGS, "get", "tracker", "--repo", repo], capture_output=True, text=True)
    try:
        return json.loads(r.stdout).get("kind") == "github"
    except ValueError:
        return False


class GhError(Exception):
    pass


def github(repo, *args):
    """The one place that talks to GitHub: `gh <args>` run in the repo, as parsed JSON."""
    r = subprocess.run(["gh", *args], capture_output=True, text=True, cwd=repo)
    if r.returncode != 0:
        raise GhError(f"gh {args[0]} failed: {r.stderr.strip() or 'no error text'}")
    return json.loads(r.stdout) if r.stdout.strip() else None


def github_pages(repo, path):
    return [item for page in github(repo, "api", "--paginate", "--slurp", path) or [] for item in page]


def ticket_of(run):
    if re.fullmatch(r"#?\d+(-\d+)*", run):
        return int(re.findall(r"\d+", run)[-1])
    return None


def pr_of(repo, ticket):
    """The PR that closed the ticket, the merged one when there are several, with its state, or None."""
    found = github(repo, "issue", "view", str(ticket), "--json", "closedByPullRequestsReferences")
    prs = [github(repo, "pr", "view", str(ref["number"]), "--json", "number,url,state,mergedAt,comments,reviews")
           for ref in (found or {}).get("closedByPullRequestsReferences") or []]
    return next((pr for pr in prs if pr["state"] == "MERGED"), prs[0] if prs else None)


def first_line(text):
    return ((text or "").strip().splitlines() or [""])[0]


def is_bot(author):
    """gh gives no bot flag on PR comments and reviews, so also match the "[bot]" suffix and known app logins."""
    login = author["login"]
    return bool(author.get("is_bot")) or login.endswith("[bot]") or login in BOT_LOGINS


def findings(repo, pr):
    """Review comments worth a look: people's, plus bot comments that start "Bug:"."""
    out = []
    items = [(c["author"], c["body"], c["url"]) for c in pr["comments"] + pr["reviews"]]
    inline = github_pages(repo, f"repos/{{owner}}/{{repo}}/pulls/{pr['number']}/comments")
    items += [({"login": c["user"]["login"], "is_bot": c["user"]["type"] == "Bot"}, c["body"], c["html_url"])
              for c in inline]
    for author, body, url in items:
        if first_line(body) and (not is_bot(author) or first_line(body).startswith("Bug:")):
            out.append(f"{author['login']}: {first_line(body)} ({url})")
    return out


def bugs_after(repo, ticket, pr):
    events = github_pages(repo, f"repos/{{owner}}/{{repo}}/issues/{ticket}/timeline")
    return [f"#{i['number']} {i['title']} ({i['html_url']})" for e in events
            if e.get("event") == "cross-referenced" for i in [e["source"]["issue"]]
            if i["created_at"] > (pr.get("mergedAt") or "") and i["number"] != pr["number"]]


def list_escaped(repo):
    path = ledger_path(repo)
    if not os.path.exists(path):
        fail(f"no ledger at {path}")
    with open(path) as f:
        last = [cells for _, cells in rows(f.read())][-5:]
    hand = not on_github(repo)
    for cells in last:
        run = cells[COLUMNS.index("Run")]
        print(f"run {run}: grade {cells[COLUMNS.index('Grader')]}, escaped: {cells[COLUMNS.index('Escaped')] or 'not checked'}")
        ticket = ticket_of(run)
        if hand or ticket is None:
            print("  check by hand: PR, review comments and linked bugs need a GitHub ticket number in the run name")
            continue
        try:
            pr = pr_of(repo, ticket)
            if not pr:
                print("  no PR found for the ticket")
                continue
            print(f"  PR {pr['url']} {pr['state']}")
            for line in findings(repo, pr):
                print(f"  comment: {line}")
            for line in bugs_after(repo, ticket, pr):
                print(f"  bug: {line}")
        except GhError as e:
            print(f"  {e}")


def record_escaped(args):
    path = ledger_path(args.repo)
    if not os.path.exists(path):
        fail(f"no ledger at {path}")
    if args.severity != "none" and not args.ref:
        fail("--ref <#n|URL> is needed: the issue or comment that shows the defect")
    if args.severity == "none" and (args.ref or args.grader_missed):
        fail("none takes no --ref or --grader-missed")
    with open(path) as f:
        text = f.read()
    found = [(i, c) for i, c in rows(text) if c[COLUMNS.index("Run")] == args.run]
    if not found:
        fail(f"no run {args.run} in {path}")
    index, cells = found[-1]
    note = ""
    ticket = ticket_of(args.run)
    if on_github(args.repo) and ticket is not None:
        try:
            pr = pr_of(args.repo, ticket)
        except GhError as e:
            fail(str(e))
        if not pr:
            fail(f"no PR found for run {args.run}'s ticket: it hasn't merged, or check by hand")
        if pr["state"] != "MERGED":
            fail(f"PR #{pr['number']} is {pr['state']}, not merged; record escaped defects after the merge")
    else:
        note = "merge not checked: confirm the PR has merged"
    col = {name: COLUMNS.index(name) for name in COLUMNS}
    messages = []
    if args.severity == "none":
        if not cells[col["Escaped"]]:
            cells[col["Escaped"]] = "none"
    else:
        old = cells[col["Escaped"]]
        regrade = args.severity in ("medium", "high") and not re.search(r"(^|; )(medium|high) \(", old) \
            and cells[col["C1"]] != "0"
        defects = [x for x in old.split("; ") if x and x != "none"]
        if f"{args.severity} ({args.ref})" not in defects:
            defects.append(f"{args.severity} ({args.ref})")
        cells[col["Escaped"]] = "; ".join(defects)
        notes = [cells[col["Notes"]]] if cells[col["Notes"]] else []
        if regrade:
            scores = [int(cells[col[f"C{i}"]]) for i in range(1, 8)]
            before, c1, old_mean = cells[col["Grader"]], scores[0], cells[col["Mean"]]
            scores[0] = 0
            mean = sum(scores) / 7
            cells[col["C1"]], cells[col["Mean"]] = "0", f"{mean:.2f}"
            cells[col["Grader"]] = letter(mean, cells[col["Gates"]])
            notes.append(f"C1 {c1}->0, mean {old_mean}->{mean:.2f}, {before}->{cells[col['Grader']]}: escaped {args.severity}")
        if args.grader_missed and "grader missed" not in cells[col["Notes"]]:
            notes.append("grader missed")
        cells[col["Notes"]] = "; ".join(notes)
        if args.severity == "high":
            messages.append("high: drops one level, confirm with the developer (the level is unchanged)")
    lines = text.split("\n")
    lines[index] = "| " + " | ".join(cell(c) for c in cells) + " |"
    with open(path, "w") as f:
        f.write("\n".join(lines))
    print(f"recorded {args.severity} for {args.run}: {cells[col['Escaped']]}")
    for m in ([note] if note else []) + messages:
        print(m)


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", default=".")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--agent", required=True)
    a.add_argument("--run", required=True)
    a.add_argument("--mode", required=True, choices=MODES)
    a.add_argument("--kind", required=True, choices=KINDS)
    a.add_argument("--dev")
    a.add_argument("--no-dev", dest="no_dev")
    a.add_argument("--notes")
    a.add_argument("--date")
    a.add_argument("--repo", default=argparse.SUPPRESS)
    for name in ("level", "path"):
        sub.add_parser(name).add_argument("--repo", default=argparse.SUPPRESS)
    e = sub.add_parser("escaped")
    e.add_argument("run", nargs="?")
    e.add_argument("severity", nargs="?", choices=["low", "medium", "high", "none"])
    e.add_argument("--ref")
    e.add_argument("--grader-missed", action="store_true")
    e.add_argument("--repo", default=argparse.SUPPRESS)
    g = sub.add_parser("gate")
    g.add_argument("checkpoint", choices=list(CHECKPOINTS))
    g.add_argument("--repo", default=argparse.SUPPRESS)
    args = p.parse_args(argv)
    if args.cmd == "add":
        add(args)
    elif args.cmd == "escaped":
        if bool(args.run) != bool(args.severity):
            fail("escaped takes no arguments (list) or <run> <low|medium|high|none> [--ref <#n|URL>] [--grader-missed]")
        if args.run:
            record_escaped(args)
        else:
            list_escaped(args.repo)
    elif args.cmd == "level":
        print(current_level(args.repo))
    elif args.cmd == "gate":
        print(gate(args.repo, args.checkpoint))
    else:
        print(ledger_path(args.repo))


if __name__ == "__main__":
    main(sys.argv[1:])
