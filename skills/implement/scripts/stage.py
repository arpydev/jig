#!/usr/bin/env python3
"""One session per stage of an implement run: code decides when a session's stage is over.

Usage (run from the repository, or pass --repo):
  stage.py start   <ticket>          every session, first: create or resume the run, and print the
                                     brief its phase starts from (`jig brief`)
  stage.py knowledge <ticket> <path...>  in the grill: the knowledge map's status for the paths the work touches
  stage.py criteria <ticket> <file>  save the acceptance criteria as agreed, replacing the saved ones
  stage.py done    <ticket> "<text>"  add one line to what is done: the layer or criterion, and what passed
  stage.py advance <ticket> <phase>  at each approved checkpoint (<phase> is the phase starting)
  stage.py check   <ticket>          check the handoff and print the brief
  stage.py stay    <ticket>          only when the developer says to stay in this session
  stage.py reopen  <ticket> <phase>  a scope change after a later stage: back to <phase> in fresh sessions
  stage.py finish  <ticket>          at the end of the retro: close the run
Options: --session <id> (default JIG_SESSION_ID, then CLAUDE_CODE_SESSION_ID), --repo <path> (default the current folder).

The criteria and what is done live in the run's state, the plan in <ticket>-plan.md, and only decisions and open questions
in the handoff. Without the `jig` program, the commands that need it stop and say how to install it. A brief over the size
limit is refused; `--oversized` accepts it when the developer says so.

`advance`, `reopen` and `check` turn into `jig advance`, which owns every rule for leaving a stage, saves the move and prints
the brief. `advance` brings the developer's yes (`--approved`): run it only at a checkpoint they approved. What it asks for:
  - out of the grill: that `knowledge` has run;
  - deploy or later: a proof diagram that matches the plan diagram, if there is one (`--skip-diagram "<reason>"` gets past a
    check that can't run);
  - retro: an open or merged pull request for the work (`--no-pr "<reason>"`) and, when the project sets `signedOff` (a command
    given the run key), exit 0 from it (`--not-signed-off "<reason>"`). Each reason is logged to the overrides log;
  - a new stage: the handoff, written first for the new phase, and everything committed. It then ends this session, and the
    stage-guard hook blocks every tool except writing the friction log, running this script and offering a fresh session.
Stages: A = grill, plan; B = build; C = deploy, verify; D = review, retro. Going back to an earlier phase (a loop) never ends
a session. A scope change found after a later stage (new behaviour, not a review fix) uses `reopen`: it also needs the handoff
first and ends this session, so the change re-runs build, verify, review and retro in fresh sessions with their own checks.

`finish` is refused before the retro phase, and while a `claude/retro-*` branch (local or origin) that
this run created in the core or an installed pack (<claude home>/workflow-packs; CLAUDE_HOME and
WORKFLOW_CORE override) is not merged into that repository's origin/main (or main without a remote), or
while such a repository's local main has grown further ahead of origin/main during the run: a retro's
fixes only count once they ship. Without a remote, a commit on main is merged. The first `start`
snapshots the retro branches already open and each main's lead, so another run's open branch never
blocks this one; a run started before the snapshot existed checks only branches whose name holds the
ticket. `--accept-unmerged "<reason>"` finishes anyway and logs the reason. Once finished, it prints what
`tidy.py` (core hooks/tidy.py) would remove from the run's repository; that never blocks.

At the review phase `start` prints the PR state, and says when it already merged (fixes then need a follow-up PR).

`knowledge` runs knowledge.py status for the paths, prints it, and keeps the paths in the state. For paths no
area covers it prints how to propose and record an area.

`start` also writes the session's run marker (<claude home>/run-sessions/<session>.json), which the
run-guard hook reads: until a session has one, it can't change code or commit in a workflow repository.
It also prints `jobs.py check` (core hooks/jobs.py), the developer's unfinished jobs; that never blocks.

Files, all in <runData>/runs/: <ticket>-implement.json (the state), <ticket>.md (the friction
log, created by retro's log.py start) and <ticket>-handoff.md (the handoff, template in ../references/handoff.md).
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

HERE = os.path.dirname(os.path.realpath(__file__))
SKILL = os.path.dirname(HERE)
SKILLS = os.path.dirname(SKILL)
sys.path.insert(0, os.path.join(SKILLS, "retro", "scripts"))
import log as run_log  # noqa: E402
import policy  # noqa: E402
import resolve  # noqa: E402
import stage_stats  # noqa: E402
sys.path.insert(0, os.path.join(SKILLS, "implement-spec", "scripts"))
import jig  # noqa: E402
sys.path.insert(0, HERE)
from worktree import adopt, check_run_data, current_place, fail  # noqa: E402
from for_jig import Unread, drive, log_override, pull_request  # noqa: E402
from log import log_lock  # noqa: E402

SETTINGS = os.path.join(SKILLS, "setup-workflow", "scripts", "settings.py")
KNOWLEDGE = os.path.join(SKILLS, "knowledge-map", "scripts", "knowledge.py")
PHASES = ["grill", "plan", "build", "deploy", "verify", "review", "retro"]
HOSTS = ["claude", "codex"]
LATE = PHASES.index("review")
CODEX_LATE = ("Codex doesn't run the review phase or later (#68): a Codex-owned run hands over to Claude when it "
              "advances to review, and --take can't override that")


def setting(repo, *args):
    r = subprocess.run([sys.executable, SETTINGS, *args, "--repo", repo], capture_output=True, text=True)
    if r.returncode:
        fail(r.stderr.strip())
    return r.stdout.strip()


class Run:
    """The run's files in <runData>/runs/, found as drive.py finds them."""

    def __init__(self, repo, ticket, oversized=False):
        self.spec, self.repo = ticket, repo
        self.size = ["--oversized"] if oversized else []
        self.main = (os.path.isdir(repo) and resolve.main_checkout(repo)) or fail(f"not a git repository: {repo}")
        self.runs = os.path.join(resolve.run_data(self.main, {"runData": setting(repo, "get", "runData")}) or self.main, "runs")
        self.state_path = self.file("implement.json")
        self.log_path = os.path.join(self.runs, f"{ticket}.md")
        self.handoff = self.file("handoff.md")

    def file(self, name):
        return os.path.join(self.runs, f"{self.spec}-{name}")

    def load(self):
        if not os.path.exists(self.state_path):
            fail(f"no run for {self.spec}; run `stage.py start {self.spec}` first")
        with open(self.state_path) as f:
            return json.load(f)

    def save(self, state):
        os.makedirs(self.runs, exist_ok=True)
        stage_stats.keep_stats(self.state_path, state)


def place_text(state):
    owner = (state or {}).get("owner") or {}
    if owner.get("branch"):
        return f"branch {owner['branch']} in worktree {owner['worktree']}"
    return "no branch recorded yet (main checkout)"


def detect_host(env, flag=None):
    """The host running this command: --host, else CODEX_THREAD_ID (codex) xor CLAUDECODE=1 (claude)."""
    if flag:
        return flag
    codex, claude = bool(env.get("CODEX_THREAD_ID")), env.get("CLAUDECODE") == "1"
    if codex != claude:
        return "codex" if codex else "claude"
    fail(f"can't tell which host runs this ({'both' if codex else 'neither'} of CODEX_THREAD_ID and CLAUDECODE=1 "
         "are set); pass --host claude|codex")


def own(state, session, host, take, ticket, repo):
    """Record <host> as the run's owner, or check it may be: the host the last stage end named (the owner until
    one is named), or any host given --take; then record or check the worktree the start runs in."""
    if host == "codex" and PHASES.index(state["phase"]) >= LATE:
        fail(CODEX_LATE)
    state.setdefault("hosts", {})
    state.setdefault("handovers", [])
    owner = state.get("owner")
    took, named, was = False, host, None
    if not owner:
        state["owner"] = {"host": host, "branch": None, "worktree": None}
    else:
        was = owner["host"]
        named = state.get("next_host") or was
        if host != named and not take:
            fail(f"this run is owned by {owner['host']} and the named next host is {named}, not {host}. "
                 f"If the developer says {host} takes it over, rerun with --take \"<reason>\" (logged).")
        if host != named:
            state["next_host"] = host
        if host != owner["host"]:
            state["handovers"].append({"from": owner["host"], "to": host, "phase": state["phase"],
                                       "reason": take or "named next host"})
            owner["host"], took = host, True
    live = [s for s in state["hosts"] if s != session and not policy.stage_over(state, s)]
    new_session = session not in state["hosts"]
    state["hosts"][session] = host
    note_place(state, repo, took, adopt_ok=new_session, live=live)
    if take and host != named:
        log_override("take-run", take, session, f"start {ticket}: {was} -> {host}")


def note_place(state, repo, may_move, adopt_ok=False, live=()):
    """Record the branch and worktree the first time a command runs in a linked worktree; after that refuse
    another worktree, except the next host's first start, which may move the run to its own worktree, and a
    session new to the run, which adopts it into its own fresh worktree."""
    here = current_place(repo)
    owner = state.get("owner")
    if not owner:
        return
    if here is None:
        if owner.get("worktree") and state["phase"] != "retro":
            fail(f"this run builds on branch {owner['branch']} in {owner['worktree']}; work there, not in the main "
                 "checkout. Only the retro, after the merge, runs from the main checkout.")
        return
    if not owner.get("worktree"):
        owner["branch"], owner["worktree"] = here["branch"], here["worktree"]
    elif here["worktree"] != owner["worktree"]:
        if may_move and here["branch"] == owner["branch"]:
            owner["worktree"] = here["worktree"]
            return
        if adopt_ok and live:
            fail(f"session {live[0]} hasn't ended and still works on {owner['branch']} in {owner['worktree']}. "
                 "Advance or finish it there first; adopting now would detach its worktree.")
        if adopt_ok:
            adopt(owner, here, repo)
            return
        fail(f"this run builds on branch {owner['branch']} in {owner['worktree']}, and this is {here['worktree']} "
             f"({here['branch']}). Work in the recorded worktree. After a handover the next host's first `start` on "
             "that branch re-records its own worktree (git won't check one branch out in two worktrees).")


def note_session(run, session):
    if run_log.start(Path(run.log_path), run.spec, os.path.basename(run.main), session, "implement"):
        return
    with open(run.log_path) as f:
        text = f.read()
    if re.search(rf"^Sessions:.*\b{re.escape(session)}\b", text, flags=re.M):
        return
    if re.search(r"^Sessions:.*$", text, flags=re.M):
        text = re.sub(r"^(Sessions:.*)$", lambda m: f"{m.group(1)}, {session}", text, count=1, flags=re.M)
    else:
        text = text.replace("\n", f"\nSessions: {session}\n", 1)
    with open(run.log_path, "w") as f:
        f.write(text)


def note_phase(state, session):
    """Keep which phases each session ran, for the retro's cost.py."""
    ran = state.setdefault("phases_of", {}).setdefault(session, [])
    if state["phase"] not in ran:
        ran.append(state["phase"])


def upstream_drift(repo):
    """One line when the branch differs from its upstream (an unpushed amend, say); None otherwise."""
    def git(*args):
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
    counts = git("rev-list", "--left-right", "--count", "@{u}...HEAD")
    if not counts:
        return None
    behind, ahead = (int(n) for n in counts.split())
    if not (ahead or behind):
        return None
    return (f"Branch {git('rev-parse', '--abbrev-ref', 'HEAD')} is {ahead} ahead and {behind} behind "
            f"{git('rev-parse', '--abbrev-ref', '@{u}')}: read both before trusting a brief about what the branch holds.")


def cmd_start(run, session, repo, host, take):
    jig.require(repo)
    check_run_data(run, repo)
    os.makedirs(run.runs, exist_ok=True)
    if os.path.exists(run.state_path):
        state = run.load()
        if policy.stage_over(state, session):
            fail("this session's stage is over; carry on in a fresh session")
    else:
        state = {"run": run.spec, "phase": "grill", "stage": "A", "sessions": [], "ended_sessions": [], "stay": [],
                 "retro_baseline": retro_snapshot()}
    if state.get("finished"):
        print(f"{run.spec}: finished on {state['finished']}; nothing left to run.")
        return
    own(state, session, host, take, run.spec, repo)
    if session not in state["sessions"]:
        state["sessions"].append(session)
    state.pop("advancing", None)
    note_phase(state, session)
    run.save(state)
    drive().mark_session(session, run.state_path)
    with log_lock(run.log_path):
        note_session(run, session)
    phase = state["phase"]
    resumed = phase != "grill" or "criteria" in state or os.path.exists(run.handoff)
    print(f"{run.spec}: {phase} phase (stage {state['stage']}). "
          + (f"Its brief is below; the friction log is {run.log_path}." if resumed
             else "Read now: the grilling skill (call the Skill tool with `grilling`)"))
    print(f"Owner: {state['owner']['host']}; {place_text(state)}.")
    drift = upstream_drift(repo)
    if drift:
        print(drift)
    if phase == "review":
        try:
            pr = (pull_request(repo, run.spec) or ["none found"])[0]
        except Unread as e:
            pr = f"couldn't be read ({e})"
        print(f"PR: {pr}." + (" It merged before review: fixes need a follow-up PR; tell the developer." if pr == "MERGED" else ""))
    jobs =os.path.join(os.path.dirname(SKILLS), "hooks", "jobs.py")
    try:
        r = subprocess.run([sys.executable, "-I", jobs, "check", "--repo", repo],
                           capture_output=True, text=True, timeout=20)
        if r.stdout.strip() and r.stdout.strip() != "No unfinished jobs.":
            print(r.stdout.strip())
    except Exception:
        pass
    if resumed:
        print()
        jig.hand_over(repo, None, "brief", run.spec, phase, *run.size)


def record(run, session, key, value, says):
    state = run.load()
    if policy.stage_over(state, session):
        fail("this session's stage is over; carry on in a fresh session")
    state[key] = value(state.get(key))
    run.save(state)
    print(f"{run.spec}: {says}")


def cmd_criteria(run, session, path):
    try:
        with open(path) as f:
            text = f.read().strip()
    except (OSError, UnicodeDecodeError) as e:
        fail(f"can't read {path}: {e}")
    if not text:
        fail(f"{path} is empty")
    record(run, session, "criteria", lambda _: text, f"saved the agreed criteria from {path}")


def cmd_done(run, session, text):
    record(run, session, "done", lambda old: [*(old or []), text], f"added to what is done: {text}")


def cmd_knowledge(run, session, repo, paths):
    state = run.load()
    if policy.stage_over(state, session):
        fail("this session's stage is over; carry on in a fresh session")
    r = subprocess.run([sys.executable, KNOWLEDGE, "--repo", repo, "status", *paths], capture_output=True, text=True)
    if r.returncode:
        fail(r.stderr.strip() or "knowledge.py status failed")
    new = [line.split(" | ")[1] for line in r.stdout.splitlines() if line.startswith("no area | ")]
    state["knowledge"] = {"paths": paths, "new": new}
    run.save(state)
    print(r.stdout.rstrip())
    if new:
        print(f"\nNo area covers {', '.join(new)}. End the grill by proposing an area (a name and these paths) "
              f"for the developer to approve, then `python3 {KNOWLEDGE} record <area> --level new "
              f"--paths {','.join(new)} --evidence \"<what the grill showed>\"`.")


def retro_repos():
    core = os.environ.get("WORKFLOW_CORE") or os.path.dirname(SKILLS)
    record = os.path.join(resolve.claude_home(), "workflow-packs")
    packs = []
    if os.path.exists(record):
        with open(record) as f:
            packs = [line.strip() for line in f if line.strip()]
    return [core, *packs]


def retro_snapshot():
    """Per core or pack repository: its unmerged retro branches, the main they're measured against, and
    how far local main is ahead of origin/main."""
    snap = {}
    for repo in retro_repos():
        git = ["git", "-C", repo]
        if subprocess.run([*git, "rev-parse", "--git-dir"], capture_output=True).returncode:
            continue
        has_origin = not subprocess.run([*git, "rev-parse", "--verify", "-q", "origin/main"], capture_output=True).returncode
        main = "origin/main" if has_origin else "main"
        r = subprocess.run([*git, "for-each-ref", "--format=%(refname:short)", "--no-merged", main,
                            "refs/heads/claude/retro-*", "refs/remotes/origin/claude/retro-*"],
                           capture_output=True, text=True)
        ahead = 0
        if has_origin:
            count = subprocess.run([*git, "rev-list", "--count", "origin/main..main"],
                                   capture_output=True, text=True).stdout.strip()
            ahead = int(count) if count.isdigit() else 0
        snap[repo] = {"main": main, "branches": r.stdout.split(), "ahead": ahead}
    return snap


def unmerged_retro_branches(state):
    """What this run's retro left unmerged: branches it created and main's growth, measured against the
    snapshot from its first start. A run with no snapshot checks only branches named after its ticket."""
    baseline = state.get("retro_baseline")
    ticket = state["run"].lower()
    out = []
    for repo, now in retro_snapshot().items():
        before = (baseline or {}).get(repo, {"branches": [], "ahead": 0})
        for b in now["branches"]:
            new = b not in before["branches"] if baseline is not None else ticket in b.lower()
            if new:
                out.append(f"{repo}: {b} (not in {now['main']})")
        if baseline is not None and now["ahead"] > before["ahead"]:
            out.append(f"{repo}: main is {now['ahead']} commit(s) ahead of origin/main "
                       f"({before['ahead']} when the run started)")
    return out


def cmd_finish(run, session, reasons, repo):
    state = run.load()
    if policy.stage_over(state, session):
        fail("this session's stage is over; carry on in a fresh session")
    if state["phase"] != "retro":
        fail(f"finish closes the retro; the run is at {state['phase']}")
    branches = unmerged_retro_branches(state)
    if branches and reasons.get("accept_unmerged"):
        log_override("retro-fixes-merged", reasons["accept_unmerged"], session,
                     f"finish {run.spec}: " + "; ".join(branches))
    elif branches:
        fail("a retro's fixes are not merged, so the run can't close. Fetch, then merge each branch "
             "(or delete it if its work landed another way), get local main's commits merged into origin/main "
             "through a pull request, and move a lesson to applied/ only once merged. If the developer says to "
             "close the run anyway, rerun with --accept-unmerged \"<reason>\" (logged):\n- "
             + "\n- ".join(branches))
    state["finished"] = date.today().isoformat()
    run.save(state)
    print(f"{run.spec}: finished; the retro's fixes are merged.")
    tidy = os.path.join(os.path.dirname(SKILLS), "hooks", "tidy.py")
    try:
        r = subprocess.run([sys.executable, "-I", tidy, repo], capture_output=True, text=True, timeout=60)
        if r.stdout.strip() and r.stdout.strip() != "Nothing to tidy.":
            print("Repos rest at their default branch; once the PR merges, run tidy.py --apply to remove:\n"
                  + r.stdout.strip())
    except Exception:
        pass


def cmd_stay(run, session):
    state = run.load()
    if session not in state["stay"]:
        state["stay"].append(session)
    state["ended_sessions"] = [s for s in state["ended_sessions"] if s != session]
    run.save(state)
    print(f"{run.spec}: this session stays open for the rest of the run (the developer's choice).")


def main(argv):
    p = argparse.ArgumentParser(prog="stage.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["start", "knowledge", "criteria", "done", "advance", "check", "stay", "reopen", "finish"])
    p.add_argument("ticket")
    p.add_argument("rest", nargs="*", metavar="phase|path|text")
    p.add_argument("--session")
    p.add_argument("--repo", default=os.getcwd())
    p.add_argument("--no-pr", metavar="REASON", help="advance to retro without a pull request (logged)")
    p.add_argument("--skip-diagram", metavar="REASON", help="advance past a diagram check that can't run (logged)")
    p.add_argument("--not-signed-off", metavar="REASON", help="advance to retro before the signedOff check passes (logged)")
    p.add_argument("--host", choices=HOSTS, help="start: the host running this, when the environment can't say")
    p.add_argument("--take", metavar="REASON", help="start: take over a run owned by another host (logged)")
    p.add_argument("--to", choices=HOSTS, help="advance: the host that runs the next stage (default: the owner)")
    p.add_argument("--accept-unmerged", metavar="REASON", help="finish with this run's retro fixes unmerged (logged)")
    p.add_argument("--oversized", action="store_true",
                   help="start, advance, check, reopen: accept a brief over the size limit (only when the developer says so)")
    a = p.parse_args(argv)
    reasons = {k: v for k, v in (("no_pr", a.no_pr), ("skip_diagram", a.skip_diagram),
                                 ("accept_unmerged", a.accept_unmerged),
                                 ("not_signed_off", a.not_signed_off)) if v is not None}
    if any(not v.strip() for v in reasons.values()):
        fail("a reason flag needs the reason itself")
    allowed = {"advance": {"no_pr", "skip_diagram", "not_signed_off"}, "finish": {"accept_unmerged"}}.get(a.command, set())
    if set(reasons) - allowed:
        fail("--no-pr, --skip-diagram and --not-signed-off go with advance, --accept-unmerged with finish")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", a.ticket) or a.ticket.startswith("."):
        fail(f"'{a.ticket}' is not a run name: use letters, digits, dot, dash or underscore")
    if (a.host or a.take) and a.command != "start" or a.to and a.command != "advance":
        fail("--host and --take go with start, --to with advance")
    if a.oversized and a.command not in ("start", "advance", "check", "reopen"):
        fail("--oversized goes with start, advance, check and reopen")
    if a.take is not None and not a.take.strip():
        fail("--take needs the reason itself")
    check_rest(a.command, a.rest)
    a.session = resolve.command_session(a.session, required=a.command != "check")
    dispatch(a, reasons)


def check_rest(command, rest):
    """Refuse the words after the ticket unless they are what <command> takes."""
    one = rest[0] if len(rest) == 1 else ""
    if command in ("advance", "reopen") and one not in PHASES:
        fail(f"{command} takes one phase: {', '.join(PHASES)}")
    if command == "knowledge" and not rest:
        fail("knowledge takes the paths the work touches")
    if command == "criteria" and not one:
        fail("criteria takes one file, holding the criteria as agreed")
    if command == "done" and (not one.strip() or "\n" in one.strip()):
        fail("done takes one line of text, in quotes")
    if rest and command not in ("advance", "reopen", "knowledge", "criteria", "done"):
        fail("advance and reopen take a phase, knowledge takes paths, criteria a file, done its text, and only they do")


def hand_over(a, reasons):
    """Turn into `jig advance`, which decides and saves the move, or checks the handoff. An advance is made at a
    checkpoint the developer approved, so it brings their yes."""
    args = {"advance": [*a.rest, "--approved"], "reopen": [*a.rest, "--reopen"], "check": ["--check"]}[a.command]
    for name in ("no_pr", "skip_diagram", "not_signed_off"):
        args += [f"--{name.replace('_', '-')}", reasons[name]] if name in reasons else []
    args += (["--to", a.to] if a.to else []) + (["--oversized"] if a.oversized else [])
    jig.become(a.repo, a.session, "advance", a.ticket, *args)


def dispatch(a, reasons):
    if a.command in ("advance", "reopen", "check"):
        hand_over(a, reasons)
    run = Run(a.repo, a.ticket, a.oversized)
    if a.command == "start":
        cmd_start(run, a.session, a.repo, detect_host(os.environ, a.host), a.take)
    elif a.command == "knowledge":
        cmd_knowledge(run, a.session, a.repo, a.rest)
    elif a.command == "criteria":
        cmd_criteria(run, a.session, a.rest[0])
    elif a.command == "done":
        cmd_done(run, a.session, a.rest[0].strip())
    elif a.command == "finish":
        cmd_finish(run, a.session, reasons, a.repo)
        stage_stats.save(run.state_path, a.session)
    else:
        cmd_stay(run, a.session)


if __name__ == "__main__":
    main(sys.argv[1:])
