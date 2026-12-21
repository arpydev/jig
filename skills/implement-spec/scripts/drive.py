#!/usr/bin/env python3
"""Implementation driver for spec to PR: owns the order of a run's mechanical steps.

The implement-spec skill starts the agents; this script does everything else and says when an
agent is needed. Run from anywhere inside the repository (or pass --repo). <spec> names the run.

  drive.py tickets --check <file>            validate a tickets file (see below)
  drive.py start <spec> --tickets <file> --base <branch> [--branch <name>] [--bootstrap <ticket>]
                 [--accept-base-failure "<reason>"]
                                             create the integration branch and its worktree; the
                                             base must pass its checks. On a new repository whose
                                             first ticket creates the check command, --bootstrap
                                             skips that check once (logged), blocks every other
                                             ticket on it, and holds worktreeSetup until it merges.
                                             Refused when the base already passes.
                                             --accept-base-failure starts on a failing base when the
                                             developer agrees (logged to decisions.md and the
                                             overrides log); no tree counts as passed until checks pass
  drive.py next <spec>                       the tickets to start now, or what the run waits on
  drive.py worktree <spec> <ticket>          cut the ticket's branch and worktree from the
                                             integration tip and run the worktreeSetup command
  drive.py started <spec> <ticket> --agent <id>
  drive.py started <spec> --work <label> --agent <id>
                                             record an agent (the grader finds its transcript)
  drive.py red <spec> <ticket> -- <command>  run the ticket's new tests in its worktree; they must
                                             fail. `report` warns when no red run came before the
                                             ticket changed non-test code (test-runner and package
                                             config, SETUP_FILES, don't count)
  drive.py report <spec> <ticket> <file>     read the report's last line: PASS, ISSUES or BLOCKED;
                                             a report outside the runs folder is copied in
  drive.py keep <spec> <file>...             copy records (review, grades) into the runs folder as
                                             <spec>-<name>, for when the Write tool can't reach it
  drive.py checks <spec> [<ticket>]          run the project's checks in the ticket's worktree
                                             (or the integration worktree); full output saved.
                                             `checks` and `merge` skip a clean tree (HEAD^{tree})
                                             that already passed in this run, and say so
  drive.py merge <spec> <ticket> [--approved] [--replanned]
                                             squash-merge a PASS ticket into the integration
                                             branch and run the checks there. --replanned merges an
                                             ISSUES ticket whose only issue was the diagram, once a
                                             re-recorded plan matches its proof (no fresh report)
  drive.py gate <spec> <checkpoint> --what <text>
                                             go or wait, from the ledger's level; a go at level 1
                                             or above is written to the decision log
  drive.py decide <spec> <what> --why <why>  add a line to the decision log
  drive.py done <spec> <step>                mark a step done; `tickets` and `review` warn while
                                             the friction log has no rows
  drive.py skip <spec> <step> --reason <why> mark a step skipped; the reason is required
  drive.py note <spec> <kind> <text>         keep what the next session needs (kind: pr, agreed,
                                             open or ships); `status` prints it
  drive.py status <spec>                     where the run stands: the handoff for a new session
  drive.py brief <spec>                      the brief that starts a fresh session at the next
                                             pending step (a hand-over, never a fork)
  drive.py cleanup <spec> [--branches]       remove the run's worktrees once grading is done; with
                                             --branches, also delete merged ticket branches, and the
                                             integration branch once it is merged into the base
  drive.py diagram <spec> plan <current.json> <expected.json> [--ticket <t>]
                                             write the plan diagram's graph (current and expected
                                             merged); a proof already there is checked against it
  drive.py diagram <spec> proof <before.json> <after.json> --kind <kind> [--ticket <t>]
                                             write the proof diagram's graph and check it against
                                             the plan; on a match, write the PR's diagram section.
                                             Both draw an HTML page beside the graph; "Show the
                                             developer: <page>" means it is due to them

A tickets file is a JSON list of {"id", "title", "blockedBy": [ids], "touches": [paths]}.
"touches" is the ticket's "Likely to touch" list; tickets whose paths overlap run one after the
other, and a ticket with no paths runs alone. README.md and GLOSSARY.md don't count as an overlap:
a conflict there goes to a merger. `tickets --check` warns about empty touches, a bare `tests` or
`docs` folder, and the index files.

Files, all in <runData>/runs/: <spec>-state.json (the state), <spec>-agents.md (written from the
state), <spec>-decisions.md (the decision log), <spec>-checks-<where>.log (full check output),
<spec>.md (the friction log the retro reads, started by `start`), and <spec>[-<ticket>]-plan.json,
-proof.json, their -plan.html and -proof.html pages, and -pr.md (the diagrams). While a ticket has a plan diagram, `checks` and `merge` fail until
its proof diagram matches, at every autonomy level.
"""
import argparse
import datetime
import fcntl
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(SKILLS, "retro", "scripts"))
import log as run_log  # noqa: E402
from log import log_lock  # noqa: E402

SETTINGS = os.path.join(SKILLS, "setup-workflow", "scripts", "settings.py")
LEDGER = os.path.join(SKILLS, "grade-run", "scripts", "ledger.py")
DIAGRAM = os.path.join(SKILLS, "diagram", "scripts")
CODE_KINDS = ("python-cli", "call-tree")
PR_BODY = os.path.join(os.path.dirname(HERE), "references", "pr-body.md")
STEPS = {
    "explore": "2: exploration subagent (optional)",
    "tickets": "4-6: implement and merge every ticket",
    "review": "7: review-change, triage and fixes",
    "e2e": "7: the full end-to-end suite on the integration branch",
    "grade": "7b: grade every ticket",
    "pr": "8: PR ready for review, or tickets resolved",
    "cleanup": "9: remove the worktrees",
    "retro": "10: the retro",
}
RESULTS = ("PASS", "ISSUES", "BLOCKED")
MAX_FIXES = 2
TAIL = 40
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*$|_test\.[^/]+$|\.(test|spec)\.[^/]+$")
SETUP_FILES = re.compile(r"(^|/)(package\.json|pnpm-workspace\.yaml|tsconfig(\.[^/]+)?\.json|"
                         r"(vitest|jest|playwright)\.(config|workspace)\.[cm]?[jt]s|"
                         r"pyproject\.toml|pytest\.ini|setup\.cfg|conftest\.py)$")
FRICTION_STEPS = ("tickets", "review")


def log_override(rule, reason, command):
    """Append a reason flag's use to the overrides log; a missing module never blocks the run."""
    sys.path.insert(0, os.path.join(os.path.dirname(SKILLS), "hooks"))
    try:
        import override
        override.log("drive.py", rule, command, reason, os.environ.get("CLAUDE_CODE_SESSION_ID"))
    except Exception as e:
        print(f"drive.py: couldn't log the override ({e}); tell the developer.", file=sys.stderr)


def fail(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def mark_session(session, state_path):
    """Write the session's run marker, which the run-guard hook reads: this session has joined a run."""
    if not session:
        return
    folder = os.path.join(os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude"), "run-sessions")
    path = os.path.join(folder, f"{session}.json")
    try:
        with open(path) as f:
            marker = json.load(f)
    except (OSError, ValueError):
        marker = {}
    marker["run"] = os.path.realpath(state_path)
    os.makedirs(folder, exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump(marker, f)
    os.replace(path + ".tmp", path)


def git(*args, cwd, check=True):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and r.returncode:
        fail(f"git {' '.join(args)} failed:\n{r.stderr.strip()}")
    return r


class Run:
    def __init__(self, repo, spec):
        if not re.fullmatch(r"[A-Za-z0-9._-]+", spec):
            fail(f"'{spec}' is not a run name: use letters, digits, dot, dash or underscore")
        self.spec = spec
        self.repo = repo
        self.main = os.path.dirname(os.path.dirname(self.setting_cmd("path")))
        run_data = os.path.expanduser(self.setting("runData"))
        self.runs = os.path.join(run_data if os.path.isabs(run_data) else os.path.join(self.main, run_data), "runs")
        self.state_path = self.file("state.json")
        self.state = None

    def setting_cmd(self, *args, required=True):
        r = subprocess.run([sys.executable, SETTINGS, *args, "--repo", self.repo], capture_output=True, text=True)
        if r.returncode:
            if required:
                fail(r.stderr.strip())
            return None
        return r.stdout.strip()

    def setting(self, key, default=None):
        v = self.setting_cmd("get", key, required=default is None)
        return default if v is None else v

    def file(self, name):
        return os.path.join(self.runs, f"{self.spec}-{name}")

    def load(self):
        if not os.path.exists(self.state_path):
            fail(f"no run {self.spec}: run `drive.py start {self.spec}` first")
        with open(self.state_path) as f:
            self.state = json.load(f)
        session = os.environ.get("CLAUDE_CODE_SESSION_ID")
        if session and session not in self.state["sessions"]:
            self.state["sessions"].append(session)
        mark_session(session, self.state_path)
        return self.state

    def save(self):
        os.makedirs(self.runs, exist_ok=True)
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.state, f, indent=2)
        os.replace(tmp, self.state_path)
        self.write_agents()

    def ticket(self, tid):
        t = self.state["tickets"].get(str(tid))
        if not t:
            fail(f"no ticket {tid} in run {self.spec}")
        return t

    def level(self):
        r = subprocess.run([sys.executable, LEDGER, "level", "--repo", self.repo], capture_output=True, text=True)
        if r.returncode:
            fail(r.stderr.strip())
        return int(r.stdout.strip())

    def log(self, what, why):
        os.makedirs(self.runs, exist_ok=True)
        path = self.file("decisions.md")
        new = not os.path.exists(path)
        with open(path, "a") as f:
            if new:
                f.write(f"# {self.spec}: decisions made without asking\n\n")
            f.write(f"- {datetime.datetime.now():%Y-%m-%d %H:%M}: {what}. Why: {why}\n")

    def write_agents(self):
        s = self.state
        lines = [f"# {self.spec}: implementer agents", "",
                 f"Written by `drive.py` from `{self.spec}-state.json`. Integration branch `{s['branch']}`, "
                 f"cut from `{s['base']}` at {s['baseCommit'][:7]}.", "",
                 f"Orchestrating sessions: {', '.join(s['sessions']) or 'not recorded'}. Transcripts are in "
                 "`~/.claude/projects/<project>/<session-id>/subagents/agent-<agent-id>.jsonl`.", "",
                 "| Ticket | Branch | Agent IDs | Base | Status | Merged |", "|---|---|---|---|---|---|"]
        for tid, t in s["tickets"].items():
            lines.append(f"| {tid} {t['title']} | {t.get('branch') or ''} | {', '.join(t['agents'])} | "
                         f"{(t.get('baseCommit') or '')[:7]} | {t['status']} | {(t.get('merged') or '')[:7]} |")
        if s["work"]:
            lines += ["", "Other work (not a ticket):", "", "| Work | Agent ID |", "|---|---|"]
            lines += [f"| {w['label']} | {w['agent']} |" for w in s["work"]]
        with open(self.file("agents.md"), "w") as f:
            f.write("\n".join(lines) + "\n")


# ---------- tickets ----------

def read_tickets(path):
    with open(path) as f:
        try:
            raw = json.load(f)
        except json.JSONDecodeError as e:
            fail(f"{path} is not valid JSON: {e}")
    if not isinstance(raw, list) or not raw:
        fail("a tickets file is a non-empty JSON list")
    problems, tickets = [], {}
    for t in raw:
        tid = str(t.get("id", "")).strip()
        if not tid or not str(t.get("title", "")).strip():
            problems.append(f"every ticket needs an id and a title: {t}")
            continue
        if tid in tickets:
            problems.append(f"ticket {tid} is listed twice")
            continue
        tickets[tid] = {"title": t["title"], "blockedBy": [str(b) for b in t.get("blockedBy", [])],
                        "touches": [os.path.normpath(p) for p in t.get("touches", [])]}
    for tid, t in tickets.items():
        problems += [f"ticket {tid} is blocked by unknown ticket {b}" for b in t["blockedBy"] if b not in tickets]
    if not problems:
        seen, done = set(), set()

        def visit(tid, path):
            if tid in done:
                return
            if tid in seen:
                problems.append(f"blocking cycle: {' -> '.join(path + [tid])}")
                return
            seen.add(tid)
            for b in tickets[tid]["blockedBy"]:
                visit(b, path + [tid])
            done.add(tid)
        for tid in tickets:
            visit(tid, [])
    if problems:
        fail("tickets file not ready:\n- " + "\n- ".join(dict.fromkeys(problems)))
    return tickets


SHARED_FOLDERS = ("tests", "docs")
INDEX_FILES = ("README.md", "GLOSSARY.md")


def overlaps(a, b):
    if not a["touches"] or not b["touches"]:
        return True
    return any(p == q or p.startswith(q + os.sep) or q.startswith(p + os.sep)
               for p in a["touches"] if p not in INDEX_FILES for q in b["touches"] if q not in INDEX_FILES)


ACTIVE = ("running", "issues", "pass", "conflict")
WORKING = ("running", "issues", "conflict")  # a PASS waiting for approval holds no implementer
NOTE_KINDS = {"pr": "Draft PR", "agreed": "Agreed with the developer", "open": "Open items",
              "ships": "Ships with"}


def blocked_by_dependency(tickets):
    out, changed = set(), True
    while changed:
        changed = False
        for tid, t in tickets.items():
            if tid not in out and t["status"] == "pending" and any(
                    tickets[b]["status"] == "blocked" or b in out for b in t["blockedBy"]):
                out.add(tid)
                changed = True
    return out


def free_slots(run):
    working = sum(t["status"] in WORKING for t in run.state["tickets"].values())
    return max(0, int(run.setting("implementers", "1")) - working)


def frontier(state, limit=None):
    tickets = state["tickets"]
    stuck = blocked_by_dependency(tickets)
    active = [t for t in tickets.values() if t["status"] in ACTIVE]
    chosen = []
    for tid, t in tickets.items():
        if limit is not None and len(chosen) >= limit:
            break
        if t["status"] != "pending" or tid in stuck:
            continue
        if any(tickets[b]["status"] != "merged" for b in t["blockedBy"]):
            continue
        if any(overlaps(t, o) for o in active + [tickets[c] for c in chosen]):
            continue
        chosen.append(tid)
    return chosen, stuck


def stage_a_over(state):
    """Every ticket is merged, blocked, or waiting behind a blocked ticket."""
    stuck = blocked_by_dependency(state["tickets"])
    return all(t["status"] in ("merged", "blocked") or tid in stuck for tid, t in state["tickets"].items())


def brief(spec, step="review"):
    return (f"Continue implement-spec for run {spec} at {step} (step {STEPS[step]}). Run "
            f"`python3 ~/.claude/skills/implement-spec/scripts/drive.py status {spec}` and follow it.")


def next_step(state):
    """The first pending step; the optional explore step never holds a hand-over back."""
    return next((k for k in STEPS if k != "explore" and state["steps"].get(k, {}).get("state", "pending") == "pending"),
                "retro")


# ---------- commands ----------

def setup_problem(run, wt):
    """Run the worktreeSetup command in wt; its failure as a message, or None."""
    setup = run.setting("worktreeSetup", "")
    if setup:
        r = subprocess.run(setup, shell=True, cwd=wt, capture_output=True, text=True,
                           env=dict(os.environ, MAIN=run.main))
        if r.returncode:
            return f"worktreeSetup failed in {wt}:\n{(r.stdout + r.stderr)[-2000:]}"
    return None


def setup_worktree(run, wt):
    problem = setup_problem(run, wt)
    if problem:
        fail(problem)


def awaiting_bootstrap(state, tid):
    """True while tid is the run's bootstrap ticket and hasn't merged: worktreeSetup waits for it."""
    return state.get("bootstrap") == tid and state["tickets"][tid]["status"] != "merged"


def base_looks_new(run, base, code):
    """No commits beyond the first, or the check command isn't there (the shell's 127)."""
    return code == 127 or git("rev-list", "--count", base, cwd=run.main).stdout.strip() == "1"


def bootstrap_hint(base, tickets):
    free = [tid for tid, t in tickets.items() if not t["blockedBy"]]
    which = (f"`--bootstrap {free[0]}` (ticket {free[0]} is the only one with no blockers)" if len(free) == 1
             else f"`--bootstrap <ticket>` (tickets with no blockers: {', '.join(free)})")
    return (f"\nThe base looks new (the check command isn't there yet, or {base} has only its first commit). "
            f"If a ticket creates the check command, start again with {which}; confirm the ticket with the "
            f"developer first.")


def bootstrap_edges(tickets, boot):
    """Block every other ticket on the bootstrap ticket; return the tickets that gained the edge."""
    added = []
    for tid, t in tickets.items():
        if tid != boot and boot not in t["blockedBy"]:
            t["blockedBy"].append(boot)
            added.append(tid)
    return added


def start_friction_log(run, sessions):
    path = friction_path(run)
    with log_lock(path):
        run_log.start(path, run.spec, os.path.basename(run.main), ", ".join(sessions), "implement-spec")


def ticket_warnings(tickets, root):
    out = []
    for tid, t in tickets.items():
        if not t["touches"]:
            out.append(f"ticket {tid} has no touches, so it runs alone: map its areas to folders")
        out += [f"ticket {tid} touches {p}, which isn't a path in the repository: map the area to a folder"
                for p in t["touches"] if not os.path.exists(os.path.join(root, p))]
        out += [f"ticket {tid} touches the whole {p} folder, so it runs after every other ticket that does: "
                f"list the specific files instead" for p in t["touches"] if p in SHARED_FOLDERS]
        out += [f"ticket {tid} touches {p}, a shared index file: it doesn't hold tickets apart, and a conflict "
                f"there goes to a merger" for p in t["touches"] if p in INDEX_FILES]
    return out


def cmd_start(run, tickets_file, base, branch, boot=None, accept=None):
    if boot and accept:
        fail("--bootstrap and --accept-base-failure don't go together: bootstrap already skips the base check")
    if os.path.exists(run.state_path):
        fail(f"run {run.spec} already started; `drive.py status {run.spec}` shows where it stands")
    tickets = read_tickets(tickets_file)
    if boot and boot not in tickets:
        fail(f"--bootstrap {boot}: no such ticket in {tickets_file}")
    if boot and tickets[boot]["blockedBy"]:
        fail(f"--bootstrap {boot}: the bootstrap ticket runs first, so it can't be blocked "
             f"(it is blocked by {', '.join(tickets[boot]['blockedBy'])})")
    branch = branch or f"claude/{run.spec}"
    base_commit = git("rev-parse", base, cwd=run.main).stdout.strip()
    if git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", cwd=run.main, check=False).returncode:
        git("branch", branch, base_commit, cwd=run.main)
    wt = os.path.join(run.main, ".claude", "worktrees", f"{run.spec}-integration")
    created = not os.path.isdir(wt)
    if created:
        git("worktree", "add", wt, branch, cwd=run.main)
        if not boot:
            setup_worktree(run, wt)
    ok, log, tail, code = run_checks(run, wt, "base")
    if ok and boot:
        if created:
            git("worktree", "remove", "--force", wt, cwd=run.main)
        fail(f"--bootstrap {boot} refused: the base already passes its checks, so no ticket needs to create "
             f"them. Run `start` without --bootstrap.")
    if not ok and accept:
        run.log("started on a base that fails its checks: --accept-base-failure", f"{accept} (base output in {log})")
        log_override("base-must-pass", accept, f"start {run.spec} --base {base}")
    elif not ok and not boot:
        fail("\n".join(tail) + f"\n\nthe base fails its checks before any ticket starts; full output in {log}.\n"
             f"No ticket could merge on it. With the developer's agreement, fix it as its own commit in {wt} "
             f"(on {branch}), then run `start` again; or, if the developer agrees to start on it, add "
             f"--accept-base-failure \"<reason>\"."
             + (bootstrap_hint(base, tickets) if base_looks_new(run, base, code) else ""))
    if boot:
        run.log(f"skipped the base checks once: --bootstrap {boot}",
                f"ticket {boot} creates the check command; every later check runs as normal (base output in {log})")
        added = bootstrap_edges(tickets, boot)
        if added:
            run.log(f"tickets {', '.join(added)} now blocked by bootstrap ticket {boot}",
                    "no other ticket can pass its checks before the bootstrap ticket merges")
    for t in tickets.values():
        t.update(status="pending", agents=[], fixes=0, branch=None, worktree=None, baseCommit=None, merged=None,
                 report=None)
    run.state = {"spec": run.spec, "base": base, "baseCommit": base_commit, "branch": branch, "worktree": wt,
                 "tickets": tickets, "work": [], "steps": {k: {"state": "pending"} for k in STEPS},
                 "sessions": [s for s in [os.environ.get("CLAUDE_CODE_SESSION_ID")] if s], "firstMerge": None,
                 "notes": [], "passedTrees": [t for t in [clean_tree(wt)] if t and ok], "bootstrap": boot}
    run.save()
    mark_session(os.environ.get("CLAUDE_CODE_SESSION_ID"), run.state_path)
    start_friction_log(run, run.state["sessions"])
    print(f"run {run.spec}: integration branch {branch} from {base} at {base_commit[:7]}, worktree {wt}")
    if boot:
        print(f"bootstrap: base checks skipped once; ticket {boot} runs first, and worktreeSetup in the "
              f"integration worktree waits until it merges")
    print(f"{len(tickets)} tickets. Next: `drive.py next {run.spec}`")


def cmd_next(run):
    s = run.load()
    chosen, stuck = frontier(s, free_slots(run))
    for tid in chosen:
        print(f"start {tid}: {s['tickets'][tid]['title']}  (`drive.py worktree {run.spec} {tid}`)")
    for tid in sorted(stuck):
        print(f"blocked by a blocked ticket: {tid}")
    for tid, t in s["tickets"].items():
        if t["status"] == "issues":
            print(f"fix agent needed: {tid} ({t['fixes']} of {MAX_FIXES} fixes used), worktree {t['worktree']}")
        elif t["status"] == "pass":
            print(f"ready to merge: {tid}  (`drive.py merge {run.spec} {tid}`)")
        elif t["status"] == "conflict":
            print(f"merger needed: {tid} conflicts with the integration branch; resolve it in {t['worktree']} "
                  f"by merging {s['branch']} into {t['branch']}, then merge again")
        elif t["status"] == "running":
            print(f"running: {tid}")
    if not chosen and stage_a_over(s):
        blocked = [tid for tid, t in s["tickets"].items() if t["status"] == "blocked"] + sorted(stuck)
        print(f"stage A over: every ticket is merged{' or blocked (' + ', '.join(blocked) + ')' if blocked else ''}.")
        print(f"Start a fresh session for stage B with this brief:\n  {brief(run.spec)}")


def cmd_worktree(run, tid):
    s = run.load()
    t = run.ticket(tid)
    if t["status"] != "pending":
        fail(f"ticket {tid} is {t['status']}, not pending")
    if not free_slots(run):
        fail(f"ticket {tid} can't start yet: implementer limit reached")
    chosen, _ = frontier(s)
    if tid not in chosen:
        fail(f"ticket {tid} can't start yet: a blocker isn't merged or its areas overlap a running ticket")
    tip = git("rev-parse", s["branch"], cwd=run.main).stdout.strip()
    branch = f"{s['branch']}-{re.sub(r'[^A-Za-z0-9._-]', '-', tid)}"
    wt = os.path.join(run.main, ".claude", "worktrees", f"{run.spec}-{tid}")
    git("worktree", "add", "-b", branch, wt, tip, cwd=run.main)
    if not awaiting_bootstrap(s, tid):
        setup_worktree(run, wt)
    t.update(status="running", branch=branch, worktree=wt, baseCommit=tip)
    run.save()
    print(f"{tid}: worktree {wt} on {branch} at {tip[:7]}. Start its implementer there, then "
          f"`drive.py started {run.spec} {tid} --agent <id>`")


def cmd_started(run, tid, work, agent):
    s = run.load()
    if work:
        s["work"].append({"label": work, "agent": agent})
    else:
        t = run.ticket(tid)
        if agent not in t["agents"]:
            t["agents"].append(agent)
    run.save()
    print(f"recorded agent {agent} in {run.file('agents.md')}")


def last_line(path):
    with open(path, encoding="utf-8") as f:
        lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
    word = re.sub(r"[`*_.\s]", "", lines[-1]) if lines else ""
    return word if word in RESULTS else None


def keep_file(run, path, name=None):
    """Copy a record into the runs folder, prefixed with the run name; return the copy's path."""
    if not os.path.isfile(path):
        fail(f"no such file: {path}")
    name = name or os.path.basename(path)
    dest = os.path.join(run.runs, name if name.startswith(f"{run.spec}-") else f"{run.spec}-{name}")
    if os.path.realpath(path) != os.path.realpath(dest):
        os.makedirs(run.runs, exist_ok=True)
        shutil.copyfile(path, dest)
    return dest


def code_changed(wt, base):
    """True when the worktree differs from base in a file that isn't a test or test setup."""
    changed = git("diff", "--name-only", base, cwd=wt).stdout.split()
    changed += git("ls-files", "--others", "--exclude-standard", cwd=wt).stdout.split()
    return any(not TEST_PATH.search(f) and not SETUP_FILES.search(f) for f in changed)


def cmd_red(run, tid, command):
    run.load()
    t = run.ticket(tid)
    if not t["worktree"]:
        fail(f"ticket {tid} has no worktree yet")
    if not command:
        fail("give the test command after --")
    r = subprocess.run(command, cwd=t["worktree"], capture_output=True, text=True)
    tail = (r.stdout + r.stderr).rstrip().splitlines()[-TAIL:]
    if r.returncode == 0:
        fail("\n".join(tail) + "\n\nthe tests pass: a red run must fail before the code that makes it pass exists")
    before = not code_changed(t["worktree"], t["baseCommit"])
    t.setdefault("red", []).append({"at": datetime.datetime.now().isoformat(timespec="seconds"),
                                    "command": " ".join(command), "beforeCode": before})
    run.save()
    print("\n".join(tail))
    print(f"\n{tid}: red run recorded" + ("" if before else
          " (non-test code had already changed, so it doesn't count as test-first)"))


def cmd_report(run, tid, path):
    s = run.load()
    t = run.ticket(tid)
    result = last_line(path)
    n = t["fixes"]
    t["report"] = keep_file(run, path, f"{tid}-report.md" if not n else f"{tid}-fix{n}-report.md")
    if not any(x.get("beforeCode") for x in t.get("red", [])):
        print(f"warning: no red run before the code changed for {tid}: the tests weren't seen failing first "
              f"(`drive.py red`). The grader reads this.")
    if result == "PASS":
        t["status"] = "pass"
        print(f"{tid}: PASS. Next: `drive.py merge {run.spec} {tid}`")
    elif result == "ISSUES" and t["fixes"] < MAX_FIXES:
        t["fixes"] += 1
        t["status"] = "issues"
        print(f"{tid}: ISSUES. Start a fix agent in {t['worktree']} (fix {t['fixes']} of {MAX_FIXES}), "
              f"record it with `started`, then report again")
    else:
        why = {None: "the report's last line is not PASS, ISSUES or BLOCKED", "ISSUES": f"still ISSUES after {MAX_FIXES} fixes",
               "BLOCKED": "the implementer reported BLOCKED"}[result]
        t["status"] = "blocked"
        t["blockedWhy"] = why
        stuck = blocked_by_dependency(s["tickets"])
        print(f"{tid}: BLOCKED ({why}). Tell the developer; carry on with the other tickets."
              + (f" Also stuck behind it: {', '.join(sorted(stuck))}" if stuck else ""))
    run.save()


def clean_tree(cwd):
    """The commit's tree hash when the worktree has no uncommitted change, else None."""
    if git("status", "--porcelain", cwd=cwd).stdout.strip():
        return None
    return git("rev-parse", "HEAD^{tree}", cwd=cwd).stdout.strip()


def checks_module():
    spec = importlib.util.spec_from_file_location("checks", os.path.join(os.path.dirname(SETTINGS), "checks.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_checks(run, cwd, where, setup=True):
    """Run the checks; a clean tree that already passed in this run, and hasn't failed since, is skipped
    (log is then None). With untracked files they also run on the tracked tree alone (checks.certify),
    in a checkout prepared by worktreeSetup unless setup is False. Returns (ok, log, tail, exit code)."""
    checks = checks_module()
    tree = clean_tree(cwd)
    passed = run.state.setdefault("passedTrees", []) if run.state else []
    if tree and tree in passed and not checks.failed(cwd, tree):
        checks.record(cwd, tree)
        return True, None, [f"checks skipped: tree {tree[:7]} already passed them in this run"], 0
    cmd = run.setting("checks")
    outputs = []

    def run_in(folder):
        r = subprocess.run(cmd, shell=True, cwd=folder, capture_output=True, text=True)
        outputs.append(f"$ {cmd}\n(in {folder})\n\n{r.stdout}{r.stderr}")
        return r.returncode

    results, problem = checks.certify(cwd, run_in, setup=setup)
    code = next((c for _, c in results if c), 0)
    if problem:
        outputs.append(f"checks couldn't run on the tracked tree: {problem}\nIt isn't certified.")
        code = code or 1
    os.makedirs(run.runs, exist_ok=True)
    log = run.file(f"checks-{where}.log")
    with open(log, "w") as f:
        f.write("\n".join(outputs))
    tail = outputs[-1].rstrip().splitlines()[-TAIL:]
    if len(results) > 1 and code:
        tail.append("checks FAILED on the tracked tree without untracked files: they depend on a file left "
                    "out of the commit, or a fresh checkout needs a step worktreeSetup doesn't do")
    for t in [t for t, c in results if c and t in passed]:
        passed.remove(t)
    if code == 0 and tree and run.state and tree not in passed:
        passed.append(tree)
    return code == 0, log, tail, code


def cmd_checks(run, tid):
    s = run.load()
    cwd, where = (run.ticket(tid)["worktree"], tid) if tid else (s["worktree"], "integration")
    ok, log, tail, _ = run_checks(run, cwd, where, setup=not (tid and awaiting_bootstrap(s, tid)))
    run.save()
    print("\n".join(tail))
    print(f"\nchecks {'passed' if ok else 'FAILED'} in {cwd}" + (f"; full output in {log}" if log else ""))
    problem = diagram_problem(run, tid) if tid else None
    if problem:
        print(problem, file=sys.stderr)
    sys.exit(0 if ok and not problem else 1)


def node(script, *args):
    spec = importlib.util.spec_from_file_location("settings", SETTINGS)
    settings = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(settings)
    return subprocess.run([settings.node_command(), os.path.join(DIAGRAM, script), *args],
                          capture_output=True, text=True)


def diagram_files(run, tid):
    prefix = f"{tid}-" if tid else ""
    return tuple(run.file(f"{prefix}{name}") for name in ("plan.json", "proof.json", "pr.md"))


def merge_graphs(before, after, out):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    r = node("merge.mjs", before, after, out)
    if r.returncode:
        fail(r.stderr.strip(), 2)


def compare_graphs(plan, proof):
    r = node("compare.mjs", plan, proof)
    if r.returncode not in (0, 1):
        fail(r.stderr.strip(), 2)
    return r.stdout.strip().splitlines()


def diagram_problem(run, tid):
    plan, proof, _ = diagram_files(run, tid)
    if not os.path.exists(plan):
        return None
    fix = f"fix the code, or agree a new plan diagram with the developer (`drive.py diagram {run.spec} plan`)"
    if not os.path.exists(proof):
        return (f"the proof diagram doesn't match the plan diagram: there is none yet "
                f"(`drive.py diagram {run.spec} proof`). If it then differs, {fix}.")
    lines = compare_graphs(plan, proof)
    if lines:
        return "the proof diagram doesn't match the plan diagram:\n  " + "\n  ".join(lines) + f"\nThen {fix}."
    return None


def draw_page(graph, due):
    """Draw the graph as an HTML page beside it; return the line naming it. `due`: the developer must see it."""
    page = re.sub(r"\.json$", ".html", graph)
    r = node("render.mjs", graph, page)
    if r.returncode:
        return (f"can't draw the diagram page: {r.stderr.strip()}\nShow the developer its Mermaid instead: "
                f"`node {os.path.join(DIAGRAM, 'mermaid.mjs')} {graph}`")
    return f"Show the developer: {page}" if due else f"diagram page: {page}"


def read_graph(path):
    with open(path) as f:
        return json.load(f)


def write_pr_section(run, tid, kind, proof, pr):
    label = (f"#{tid}" if tid.isdigit() else tid) if tid else run.spec
    result = f"{label}: proof matches plan ({kind})"
    r = node("mermaid.mjs", proof)
    if r.returncode:
        fail(r.stderr.strip(), 2)
    with open(PR_BODY) as f:
        section = f.read().replace("{result}", result).replace("{mermaid}", r.stdout.strip())
    with open(pr, "w") as f:
        f.write(section)
    return f"{result}\nPR body section: {pr}"


def adopt_plan_labels(plan, proof):
    labels = {n["id"]: n["label"] for n in read_graph(plan)["nodes"] if "label" in n}
    graph = read_graph(proof)
    for n in graph["nodes"]:
        if n["id"] in labels:
            n["label"] = labels[n["id"]]
    return graph


def write_adopted_labels(plan, proof):
    if read_graph(proof).get("kind") in CODE_KINDS:
        graph = adopt_plan_labels(plan, proof)
        with open(proof, "w") as f:
            json.dump(graph, f, indent=2)


def cmd_diagram(run, which, first, second, tid, kind):
    t = None
    if tid:
        run.load()
        t = run.ticket(tid)
    plan, proof, pr = diagram_files(run, tid)
    if which == "plan":
        merge_graphs(first, second, plan)
        if os.path.exists(pr):
            os.remove(pr)
        print(f"plan diagram graph: {plan}\n{draw_page(plan, True)}")
        if os.path.exists(proof):
            write_adopted_labels(plan, proof)
            lines = compare_graphs(plan, proof)
            if lines:
                print("The existing proof diagram doesn't match this plan:\n  " + "\n  ".join(lines))
            else:
                print("The existing proof diagram matches this plan.\n"
                      + write_pr_section(run, tid, read_graph(proof).get("kind", "diagram"), proof, pr))
                if t and t["status"] == "issues":
                    t["replannedAfter"] = t["report"]
                    run.save()
                    print(f"If the diagram was the ISSUES report's only issue, merge on this plan with "
                          f"`drive.py merge {run.spec} {tid} --replanned`; otherwise start a fix agent.")
        return
    if not kind:
        fail("a proof needs --kind <kind>, for the PR's result line")
    if not os.path.exists(plan):
        fail(f"no plan diagram for this {'ticket' if tid else 'run'}: write one with `drive.py diagram {run.spec} plan`")
    merge_graphs(first, second, proof)
    graph = {**(adopt_plan_labels(plan, proof) if kind in CODE_KINDS else read_graph(proof)), "kind": kind}
    with open(proof, "w") as f:
        json.dump(graph, f, indent=2)
    lines = compare_graphs(plan, proof)
    if lines:
        if os.path.exists(pr):
            os.remove(pr)
        print("Proof diagram does NOT match the plan diagram:\n  " + "\n  ".join(lines))
        print(draw_page(proof, True))
        print("This stops the ticket like a failing test, at every autonomy level: fix the code, or agree a new "
              f"plan diagram with the developer and run `drive.py diagram {run.spec} plan` again.")
        sys.exit(1)
    print(write_pr_section(run, tid, kind, proof, pr))
    print(draw_page(proof, False))


def gate(run, checkpoint, what):
    r = subprocess.run([sys.executable, LEDGER, "gate", checkpoint, "--repo", run.repo], capture_output=True, text=True)
    if r.returncode:
        fail(r.stderr.strip())
    answer = r.stdout.strip()
    if answer == "go":
        run.log(f"passed the {checkpoint} checkpoint without asking: {what}", f"autonomy level {run.level()} allows it")
    return answer


def diagram_to_show(run, tid):
    """The proof diagram's page, else the PR section's Mermaid, for the developer at a merge stop."""
    _, proof, pr = diagram_files(run, tid)
    page = re.sub(r"\.json$", ".html", proof)
    return next((p for p in (page, pr) if os.path.exists(p)), None)


def cmd_merge(run, tid, approved, replanned=False):
    s = run.load()
    t = run.ticket(tid)
    replanned = replanned and t["status"] == "issues"
    if replanned and t.get("replannedAfter") != t["report"]:
        fail(f"ticket {tid} has no plan diagram re-recorded since its report, so --replanned doesn't apply: "
             f"start a fix agent")
    if t["status"] not in ("pass", "conflict") and not replanned:
        fail(f"ticket {tid} is {t['status']}; only a PASS ticket merges"
             + (" (or an ISSUES ticket on a re-recorded plan diagram, with --replanned)" if t["status"] == "issues" else ""))
    problem = diagram_problem(run, tid)
    if problem:
        fail(f"{tid} can't merge, at any autonomy level: {problem}")
    if not approved and gate(run, "merge", f"merge {tid}") != "go":
        shown = diagram_to_show(run, tid)
        fail(f"autonomy level {run.level()}: show the developer ticket {tid}, its report ({t['report']}), "
             + (f"its proof diagram ({shown}) " if shown else "")
             + f"and `git diff --stat {t['baseCommit'][:7]}...{t['branch']}`, then run "
             f"`drive.py merge {run.spec} {tid} --approved{' --replanned' if replanned else ''}` on their yes", 3)
    wt = s["worktree"]
    if git("status", "--porcelain", cwd=wt).stdout.strip():
        fail(f"the integration worktree {wt} has uncommitted changes; clean it before merging")
    r = git("merge", "--squash", t["branch"], cwd=wt, check=False)
    if r.returncode:
        files = git("diff", "--name-only", "--diff-filter=U", cwd=wt, check=False).stdout.split()
        git("reset", "--hard", "HEAD", cwd=wt)
        t["status"] = "conflict"
        run.save()
        fail(f"conflict: merger needed for {tid} in {', '.join(files) or 'unknown files'}. In {t['worktree']}, merge "
             f"{s['branch']} into {t['branch']} and resolve, then run `drive.py merge {run.spec} {tid}` again", 2)
    if not git("diff", "--cached", "--quiet", cwd=wt, check=False).returncode:
        fail(f"{t['branch']} has nothing to merge into {s['branch']}")
    ref = f"#{tid}" if tid.isdigit() else tid
    git("commit", "-q", "-m", f"{t['title']} ({ref})", cwd=wt)
    if awaiting_bootstrap(s, tid):
        problem = setup_problem(run, wt)
        if problem:
            git("reset", "--hard", "HEAD~1", cwd=wt)
            fail(f"{problem}\n\nworktreeSetup runs in the integration worktree once bootstrap ticket {tid} merges, "
                 f"so the merge was undone. Fix the ticket or the setting, then merge again.")
    ok, log, tail, _ = run_checks(run, wt, "integration")
    if not ok:
        git("reset", "--hard", "HEAD~1", cwd=wt)
        t.pop("replannedAfter", None)
        t["status"] = "issues" if t["fixes"] < MAX_FIXES else "blocked"
        if t["status"] == "issues":
            t["fixes"] += 1
        run.save()
        fail("\n".join(tail) + f"\n\nchecks failed after merging {tid}, so the merge was undone (full output in {log}). "
             + (f"Start a fix agent in {t['worktree']}." if t["status"] == "issues" else f"{tid} is now BLOCKED."))
    t["merged"] = git("rev-parse", "HEAD", cwd=wt).stdout.strip()
    t["status"] = "merged"
    t["approvedBy"] = "developer" if approved else "autonomy level"
    if t.pop("replannedAfter", None) == t["report"]:
        run.log(f"merged ticket {tid} on its re-recorded plan diagram, without a fresh report",
                "the ISSUES report's only issue was the diagram, and the developer agreed the new plan")
    first = s["firstMerge"] is None
    s["firstMerge"] = s["firstMerge"] or t["merged"]
    run.save()
    print(f"{tid}: merged into {s['branch']} as {t['merged'][:7]}; "
          + ("checks pass." if log else tail[0].replace("checks skipped", "checks skipped,") + "."))
    if first:
        print("First merge: if the tracker closes work through PRs, open the draft PR now (skill step 3).")
    print(f"Next: `drive.py next {run.spec}`")


def cmd_step(run, step, state, reason):
    s = run.load()
    if step not in STEPS:
        fail(f"unknown step {step}: use one of {', '.join(STEPS)}")
    if state == "skipped" and not (reason or "").strip():
        fail("a skipped step needs its reason")
    s["steps"][step] = {"state": state, **({"reason": reason} if reason else {})}
    run.save()
    print(f"{step}: {state}" + (f" ({reason})" if reason else ""))
    if state == "done" and step in FRICTION_STEPS and not friction_rows(run):
        print(f"warning: the friction log {friction_path(run)} has no rows. Add the run's friction now, "
              f"while it's fresh, or a row saying there was none.")


def friction_path(run):
    return os.path.join(run.runs, f"{run.spec}.md")


def friction_rows(run):
    path = friction_path(run)
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as f:
        section = f.read().split("## Friction log", 1)[-1].split("\n## ", 1)[0]
    return sum(1 for ln in section.splitlines()[3:] if ln.startswith("|"))


def cmd_status(run):
    s = run.load()
    run.save()
    level = run.level()
    print(f"Run {run.spec}: integration branch {s['branch']} (worktree {s['worktree']}), autonomy level {level}")
    print("\nTickets:")
    stuck = blocked_by_dependency(s["tickets"])
    for tid, t in s["tickets"].items():
        extra = t.get("blockedWhy") or ("behind a blocked ticket" if tid in stuck else "")
        print(f"  {tid} {t['status']}{': ' + extra if extra else ''} - {t['title']}")
    print("\nSteps (a skipped step keeps its reason for the grader):")
    for k, label in STEPS.items():
        st = s["steps"].get(k, {"state": "pending"})
        print(f"  [{st['state']}] {k}, step {label}" + (f": {st['reason']}" if st.get("reason") else ""))
    notes = s.get("notes", [])
    for kind, label in NOTE_KINDS.items():
        texts = [n["text"] for n in notes if n["kind"] == kind]
        if texts:
            print(f"\n{label}:")
            print("\n".join(f"  - {x}" for x in texts))
    print(f"\nRecords: {run.file('agents.md')}, {run.file('decisions.md')}, friction log {run.spec}.md")
    if stage_a_over(s) and s["steps"]["review"]["state"] == "pending":
        print(f"\nStage A is over. If this session built the tickets, start a fresh one:\n  {brief(run.spec)}")


def cmd_note(run, kind, text):
    s = run.load()
    if kind not in NOTE_KINDS:
        fail(f"unknown note kind {kind}: use one of {', '.join(NOTE_KINDS)}")
    if not text.strip():
        fail("a note needs its text")
    s.setdefault("notes", []).append({"kind": kind, "text": text})
    run.save()
    print(f"noted under {NOTE_KINDS[kind]}; `drive.py status {run.spec}` prints it")


def delete_branch(run, branch):
    r = git("branch", "-D", branch, cwd=run.main, check=False)
    print(f"deleted branch {branch}" if not r.returncode else f"KEPT branch {branch} ({r.stderr.strip()})")


def cmd_cleanup(run, branches):
    s = run.load()
    if s["steps"]["grade"]["state"] == "pending":
        fail("grade every ticket first (or skip the grade step with a reason); branches and worktrees stay until then")
    for path in [t["worktree"] for t in s["tickets"].values() if t["worktree"]] + [s["worktree"]]:
        if os.path.isdir(path):
            r = git("worktree", "remove", path, cwd=run.main, check=False)
            print(f"{'removed' if not r.returncode else 'KEPT (' + r.stderr.strip() + ')'} {path}")
    s["steps"]["cleanup"] = {"state": "done"}
    run.save()
    if not branches:
        print("Branches are kept; the state lists each one. `--branches` deletes the merged ones.")
        return
    def exists(b):
        return not git("rev-parse", "--verify", "--quiet", f"refs/heads/{b}", cwd=run.main, check=False).returncode
    for tid, t in s["tickets"].items():
        if t["branch"] and exists(t["branch"]):
            if t["status"] == "merged":
                delete_branch(run, t["branch"])
            else:
                print(f"KEPT branch {t['branch']}: ticket {tid} is {t['status']}, not merged")
    base, branch = s["base"], s["branch"]
    remote = base.split("/", 1)[0]
    if "/" in base and remote in git("remote", cwd=run.main).stdout.split():
        git("fetch", "-q", remote, cwd=run.main, check=False)
    if not exists(branch):
        return
    if merged_into(run, branch, base):
        delete_branch(run, branch)
    else:
        print(f"KEPT branch {branch}: {branch} isn't merged into {base}. Run cleanup --branches again once the PR "
              f"is merged")


def merged_into(run, branch, base):
    """Whether base holds branch's work: an ancestor (merge commit), or one squash of it (git cherry)."""
    if not git("merge-base", "--is-ancestor", branch, base, cwd=run.main, check=False).returncode:
        return True
    fork = git("merge-base", base, branch, cwd=run.main, check=False).stdout.strip()
    if not fork:
        return False
    squash = git("commit-tree", f"{branch}^{{tree}}", "-p", fork, "-m", "squash", cwd=run.main,
                 check=False).stdout.strip()
    cherry = git("cherry", base, squash, cwd=run.main, check=False)
    return not cherry.returncode and cherry.stdout.startswith("-")


def main(argv):
    repo = "."
    if "--repo" in argv:
        i = argv.index("--repo")
        repo = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("tickets")
    c.add_argument("--check", required=True)
    c = sub.add_parser("start")
    c.add_argument("spec")
    c.add_argument("--tickets", required=True)
    c.add_argument("--base", required=True)
    c.add_argument("--branch")
    c.add_argument("--bootstrap")
    c.add_argument("--accept-base-failure")
    for name in ("next", "status", "brief"):
        sub.add_parser(name).add_argument("spec")
    c = sub.add_parser("cleanup")
    c.add_argument("spec")
    c.add_argument("--branches", action="store_true")
    c = sub.add_parser("worktree")
    c.add_argument("spec")
    c.add_argument("ticket")
    c = sub.add_parser("started")
    c.add_argument("spec")
    c.add_argument("ticket", nargs="?")
    c.add_argument("--work")
    c.add_argument("--agent", required=True)
    c = sub.add_parser("red")
    c.add_argument("spec")
    c.add_argument("ticket")
    c.add_argument("command", nargs=argparse.REMAINDER)
    c = sub.add_parser("keep")
    c.add_argument("spec")
    c.add_argument("files", nargs="+")
    c = sub.add_parser("report")
    c.add_argument("spec")
    c.add_argument("ticket")
    c.add_argument("file")
    c = sub.add_parser("checks")
    c.add_argument("spec")
    c.add_argument("ticket", nargs="?")
    c = sub.add_parser("merge")
    c.add_argument("spec")
    c.add_argument("ticket")
    c.add_argument("--approved", action="store_true")
    c.add_argument("--replanned", action="store_true")
    c = sub.add_parser("gate")
    c.add_argument("spec")
    c.add_argument("checkpoint")
    c.add_argument("--what", required=True)
    c = sub.add_parser("decide")
    c.add_argument("spec")
    c.add_argument("what")
    c.add_argument("--why", required=True)
    c = sub.add_parser("done")
    c.add_argument("spec")
    c.add_argument("step")
    c = sub.add_parser("note")
    c.add_argument("spec")
    c.add_argument("kind")
    c.add_argument("text")
    c = sub.add_parser("diagram")
    c.add_argument("spec")
    c.add_argument("which", choices=["plan", "proof"])
    c.add_argument("first")
    c.add_argument("second")
    c.add_argument("--ticket")
    c.add_argument("--kind")
    c = sub.add_parser("skip")
    c.add_argument("spec")
    c.add_argument("step")
    c.add_argument("--reason", required=True)
    args = p.parse_args(argv)
    if args.cmd == "tickets":
        tickets = read_tickets(args.check)
        root = git("rev-parse", "--show-toplevel", cwd=repo, check=False).stdout.strip() or repo
        for w in ticket_warnings(tickets, root):
            print(f"warning: {w}")
        print(f"ok: {len(tickets)} tickets")
        return
    run = Run(repo, args.spec)
    if args.cmd in ("next", "brief", "keep", "gate", "decide"):
        return dispatch(run, args)
    os.makedirs(run.runs, exist_ok=True)
    with open(run.file("state.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        dispatch(run, args)


def dispatch(run, args):
    if args.cmd == "start":
        cmd_start(run, args.tickets, args.base, args.branch, args.bootstrap, args.accept_base_failure)
    elif args.cmd == "next":
        cmd_next(run)
    elif args.cmd == "brief":
        print(brief(run.spec, next_step(run.load())))
    elif args.cmd == "worktree":
        cmd_worktree(run, args.ticket)
    elif args.cmd == "started":
        if bool(args.ticket) == bool(args.work):
            fail("give a ticket or --work <label>, not both")
        cmd_started(run, args.ticket, args.work, args.agent)
    elif args.cmd == "red":
        cmd_red(run, args.ticket, args.command[1:] if args.command[:1] == ["--"] else args.command)
    elif args.cmd == "keep":
        run.load()
        for f in args.files:
            print(f"kept {keep_file(run, f)}")
    elif args.cmd == "report":
        cmd_report(run, args.ticket, args.file)
    elif args.cmd == "checks":
        cmd_checks(run, args.ticket)
    elif args.cmd == "merge":
        cmd_merge(run, args.ticket, args.approved, args.replanned)
    elif args.cmd == "gate":
        run.load()
        print(gate(run, args.checkpoint, args.what))
    elif args.cmd == "decide":
        run.load()
        if not args.why.strip():
            fail("a decision needs its reason")
        run.log(args.what, args.why)
        print(f"logged in {run.file('decisions.md')}")
    elif args.cmd == "done":
        cmd_step(run, args.step, "done", None)
    elif args.cmd == "skip":
        cmd_step(run, args.step, "skipped", args.reason)
    elif args.cmd == "note":
        cmd_note(run, args.kind, args.text)
    elif args.cmd == "status":
        cmd_status(run)
    elif args.cmd == "cleanup":
        cmd_cleanup(run, args.branches)
    elif args.cmd == "diagram":
        cmd_diagram(run, args.which, args.first, args.second, args.ticket, args.kind)


if __name__ == "__main__":
    main(sys.argv[1:])
