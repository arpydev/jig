#!/usr/bin/env python3
"""One session per stage of an implement run: code decides when a session's stage is over.

Usage (run from the repository, or pass --repo):
  stage.py start   <ticket>          every session, first: create or resume the run
  stage.py knowledge <ticket> <path...>  in the grill: the knowledge map's status for the paths the work touches
  stage.py advance <ticket> <phase>  at each approved checkpoint (<phase> is the phase starting)
  stage.py check   <ticket>          check the handoff and print the brief
  stage.py stay    <ticket>          only when the developer says to stay in this session
  stage.py reopen  <ticket> <phase>  a scope change after a later stage: back to <phase> in fresh sessions
  stage.py finish  <ticket>          at the end of the retro: close the run
Options: --session <id> (default CLAUDE_CODE_SESSION_ID), --repo <path> (default the current folder).

Stages: A = grill, plan; B = build; C = deploy, verify; D = review, retro. Moving forward into a
new stage needs the handoff written first (it must pass `check` for the new phase and be newer than
the last stage end), so a session that can't write it finds out while it can still act. Then it
marks this session as ended, and the stage-guard hook blocks every tool except writing the
friction log, running this script and offering a fresh session. Going back to an earlier
phase (a loop) never ends a session. A scope change found after a later stage (new behaviour, not a
review fix) uses `reopen`: it also needs the handoff first and ends this session, so the change re-runs build, verify, review and retro
in fresh sessions with their own checks, instead of being built from an old or side session.

`finish` is refused before the retro phase, and while a `claude/retro-*` branch (local or origin) that
this run created in the core or an installed pack (<claude home>/workflow-packs; CLAUDE_HOME and
WORKFLOW_CORE override) is not merged into that repository's origin/main (or main without a remote), or
while such a repository's local main has grown further ahead of origin/main during the run: a retro's
fixes only count once they ship. Without a remote, a commit on main is merged. The first `start`
snapshots the retro branches already open and each main's lead, so another run's open branch never
blocks this one; a run started before the snapshot existed checks only branches whose name holds the
ticket. `--accept-unmerged "<reason>"` finishes anyway and logs the reason. Once finished, it prints what
`tidy.py` (core hooks/tidy.py) would remove from the run's repository; that never blocks.

Advancing to retro is refused unless the branch, or failing that a PR holding its head commit or closing the run's GitHub issue, has
an open (or merged) pull request (`gh pr view`), so the retro runs after sign-off; `--no-pr "<reason>"` advances anyway. When the project sets `signedOff`
(a command given the run key), it must also exit 0; `--not-signed-off "<reason>"` advances anyway.
`--skip-diagram "<reason>"` gets
past a diagram check that can't run (no Node, say). Each reason flag is logged to the overrides log
(core hooks/override.py), which the retro's overrides.py reports.

At the review phase `start` prints the PR state, and says when it already merged (fixes then need a follow-up PR).

Leaving the grill is refused until `knowledge` has run: it runs knowledge.py status for the paths, prints it,
and keeps the paths in the state. For paths no area covers it prints how to propose and record an area.

Advancing to deploy or later is refused while <ticket>-plan.json exists without a matching
<ticket>-proof.json, checked the way implement-spec's drive.py checks it.

`start` also writes the session's run marker (<claude home>/run-sessions/<session>.json), which the
run-guard hook reads: until a session has one, it can't change code or commit in a workflow repository.
It also prints `jobs.py check` (core hooks/jobs.py), the developer's unfinished jobs; that never blocks.

Files, all in <runData>/runs/: <ticket>-implement.json (the state), <ticket>.md (the friction
log, created by retro's log.py start) and <ticket>-handoff.md (the handoff, template in ../references/handoff.md).
"""
import argparse
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import date
from pathlib import Path

HERE = os.path.dirname(os.path.realpath(__file__))
SKILL = os.path.dirname(HERE)
SKILLS = os.path.dirname(SKILL)
sys.path.insert(0, os.path.join(SKILLS, "retro", "scripts"))
import log as run_log  # noqa: E402
from log import log_lock  # noqa: E402

SETTINGS = os.path.join(SKILLS, "setup-workflow", "scripts", "settings.py")
DRIVE = os.path.join(SKILLS, "implement-spec", "scripts", "drive.py")
KNOWLEDGE = os.path.join(SKILLS, "knowledge-map", "scripts", "knowledge.py")
HANDOFF_TEMPLATE = os.path.join(SKILL, "references", "handoff.md")
SCRIPT = os.path.abspath(__file__)
PHASES = ["grill", "plan", "build", "deploy", "verify", "review", "retro"]
STAGE_OF = {"grill": "A", "plan": "A", "build": "B", "deploy": "C", "verify": "C", "review": "D", "retro": "D"}
READ = {
    "grill": "the grilling skill (call the Skill tool with `grilling`)",
    "plan": os.path.join(SKILL, "references", "plan.md"),
    "build": os.path.join(SKILL, "references", "build.md"),
    "deploy": "the deploy row of " + os.path.join(SKILL, "SKILL.md"),
    "verify": os.path.join(SKILL, "references", "verify.md"),
    "review": os.path.join(SKILL, "references", "review.md"),
    "retro": "the retro skill's steps",
}
STAGE_MODEL = {"A": "opus", "B": "sonnet", "C": "sonnet", "D": "opus"}
HANDOFF_MAX_BYTES = 6000
HOSTS = ["claude", "codex"]
LATE = PHASES.index("review")
CODEX_LATE = ("Codex doesn't run the review phase or later (#68): a Codex-owned run hands over to Claude when it "
              "advances to review, and --take can't override that")


def fail(msg):
    print(f"stage.py: {msg}", file=sys.stderr)
    sys.exit(1)


def log_override(rule, reason, session, command):
    """Append a reason flag's use to the overrides log; a missing module never blocks the run."""
    sys.path.insert(0, os.path.join(os.path.dirname(SKILLS), "hooks"))
    try:
        import override
        override.log("stage.py", rule, command, reason, session)
    except Exception as e:
        print(f"stage.py: couldn't log the override ({e}); tell the developer.", file=sys.stderr)


def setting(repo, *args):
    r = subprocess.run([sys.executable, SETTINGS, *args, "--repo", repo], capture_output=True, text=True)
    if r.returncode:
        fail(r.stderr.strip())
    return r.stdout.strip()


class Run:
    """The run's files in <runData>/runs/, found as drive.py finds them."""

    def __init__(self, repo, ticket):
        self.spec = ticket
        self.main = os.path.dirname(os.path.dirname(setting(repo, "path")))
        run_data = os.path.expanduser(setting(repo, "get", "runData"))
        self.runs = os.path.join(run_data if os.path.isabs(run_data) else os.path.join(self.main, run_data), "runs")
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
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(state, f, indent=2)
        os.replace(tmp, self.state_path)


def place_text(state):
    owner = (state or {}).get("owner") or {}
    if owner.get("branch"):
        return f"branch {owner['branch']} in worktree {owner['worktree']}"
    return "no branch recorded yet (main checkout)"


def brief(run, phase, state=None):
    owner = (state or {}).get("owner") or {}
    host = (state or {}).get("next_host") or owner.get("host") or "claude"
    where = ("a new app worktree (`start` moves the run there)" if host == "claude"
             else owner.get("worktree") or "the repository")
    return (f"Continue implement for {run.spec} at the {phase} phase. Run `python3 {SCRIPT} start {run.spec}` "
            f"in {where}, then read {run.handoff} and {run.log_path}. Next host: {host}; {place_text(state)}.")


def session_args(state, phase):
    """The session-start arguments the next stage needs, for the Claude host only. Never `use_worktree: false`
    or `cwd`: under WSL the desktop app gives a session started in an existing worktree no trust attestation."""
    owner = (state or {}).get("owner") or {}
    if ((state or {}).get("next_host") or owner.get("host") or "claude") != "claude":
        return ""
    return f"\ncontext: fresh, model: {STAGE_MODEL[STAGE_OF[phase]]}"


def check_run_data(run, repo):
    """Refuse runData inside the .claude/ of any checkout: the app blocks a session started by another session
    from editing there, so the handoff can't be written."""
    listing = git_out(repo, "worktree", "list", "--porcelain") or ""
    runs = os.path.realpath(run.runs)
    for line in listing.splitlines():
        if line.startswith("worktree "):
            claude = os.path.realpath(os.path.join(line.removeprefix("worktree "), ".claude"))
            if runs == claude or runs.startswith(claude + os.sep):
                fail(f"runData resolves to {run.runs}, inside {claude}, where the desktop app blocks a session "
                     f"started by another session from writing. Set runData to ~/.jig/runs/{os.path.basename(run.main)} "
                     "in .claude/workflow.json and move the run files there.")


def detect_host(env, flag=None):
    """The host running this command: --host, else CODEX_THREAD_ID (codex) xor CLAUDECODE=1 (claude)."""
    if flag:
        return flag
    codex, claude = bool(env.get("CODEX_THREAD_ID")), env.get("CLAUDECODE") == "1"
    if codex != claude:
        return "codex" if codex else "claude"
    fail(f"can't tell which host runs this ({'both' if codex else 'neither'} of CODEX_THREAD_ID and CLAUDECODE=1 "
         "are set); pass --host claude|codex")


def git_out(path, *args):
    r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    return r.stdout.rstrip() if r.returncode == 0 else None


def current_place(repo):
    """{branch, worktree} when <repo> is a linked worktree; None in the main checkout or outside git."""
    top = git_out(repo, "rev-parse", "--show-toplevel")
    listing = git_out(repo, "worktree", "list", "--porcelain")
    if not top or not listing:
        return None
    main = listing.splitlines()[0].removeprefix("worktree ")
    if os.path.realpath(top) == os.path.realpath(main):
        return None
    return {"branch": git_out(repo, "rev-parse", "--abbrev-ref", "HEAD"), "worktree": os.path.realpath(top)}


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
    live = [s for s in state["hosts"] if s != session and not ended(state, s)]
    new_session = session not in state["hosts"]
    state["hosts"][session] = host
    note_place(state, repo, took, adopt_ok=new_session, live=live)
    if take and host != named:
        log_override("take-run", take, session, f"start {ticket}: {was} -> {host}")


def default_names(repo):
    ref = git_out(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    return list(dict.fromkeys(([ref.rsplit("/", 1)[-1]] if ref else []) + ["main", "master"]))


def adopt(owner, here, repo):
    """Move the run into this session's fresh worktree: detach the old worktree (when it still exists), switch
    this one to the run's branch and delete the empty branch the app made. Refuses unless both worktrees are
    clean and this branch holds no commit of its own."""
    clean_here = git_out(here["worktree"], "status", "--porcelain")
    if clean_here:
        fail(f"can't adopt run into {here['worktree']}: it has uncommitted changes:\n{clean_here}")
    old = owner["worktree"]
    gone = not os.path.isdir(old)
    changes = None if gone else git_out(old, "status", "--porcelain")
    if changes:
        fail(f"can't adopt the run: {old} has uncommitted changes, and the branch moves here:\n{changes}\n"
             "Commit them there, then rerun.")
    defaults = default_names(repo)
    bases = [owner["branch"], *(b for d in defaults for b in (f"origin/{d}", d) if git_out(repo, "rev-parse", "--verify", "-q", b))]
    if not any(subprocess.run(["git", "-C", here["worktree"], "merge-base", "--is-ancestor", "HEAD", b],
                              capture_output=True).returncode == 0 for b in bases):
        fail(f"this run builds on branch {owner['branch']} in {old}, and this is {here['worktree']} "
             f"({here['branch']}), which has commits of its own (not reachable from {owner['branch']} or the "
             "default branch), so the run can't move here. Work in the recorded worktree.")
    if gone:
        git_out(repo, "worktree", "prune")
    elif git_out(old, "rev-parse", "--abbrev-ref", "HEAD") == owner["branch"]:
        if git_out(old, "checkout", "--detach") is None:
            fail(f"can't adopt the run: git couldn't detach {old}")
    switched = subprocess.run(["git", "-C", here["worktree"], "switch", "-q", owner["branch"]],
                              capture_output=True, text=True)
    if switched.returncode:
        fail(f"can't adopt the run: git couldn't switch {here['worktree']} to {owner['branch']}: "
             f"{switched.stderr.strip()}")
    if here["branch"] and here["branch"] not in (owner["branch"], "HEAD", *defaults):
        git_out(repo, "branch", "-D", here["branch"])
    owner["worktree"] = here["worktree"]


def note_place(state, repo, may_move, phase=None, adopt_ok=False, live=()):
    """Record the branch and worktree the first time a command runs in a linked worktree; after that refuse
    another worktree, except the next host's first start, which may move the run to its own worktree, and a
    session new to the run, which adopts it into its own fresh worktree."""
    here = current_place(repo)
    owner = state.get("owner")
    if not owner:
        return
    if here is None:
        if owner.get("worktree") and "retro" not in (state["phase"], phase):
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


def uncommitted(state):
    """Refuse while the recorded worktree has changes git status shows (untracked included)."""
    worktree = (state.get("owner") or {}).get("worktree")
    changes = git_out(worktree, "status", "--porcelain") if worktree else None
    if changes:
        fail(f"{worktree} has uncommitted changes, and the next session builds from the branch:\n{changes}\n"
             "Commit them, then rerun.")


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


def ended(state, session):
    return session in state["ended_sessions"] and session not in state["stay"]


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
    check_run_data(run, repo)
    os.makedirs(run.runs, exist_ok=True)
    if os.path.exists(run.state_path):
        state = run.load()
        if ended(state, session):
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
    note_phase(state, session)
    run.save(state)
    drive().mark_session(session, run.state_path)
    with log_lock(run.log_path):
        note_session(run, session)
    phase = state["phase"]
    print(f"{run.spec}: {phase} phase (stage {state['stage']}). Read now: {READ[phase]}")
    if phase != "grill":
        print(f"Also read {run.handoff} and {run.log_path}; they replace the earlier sessions.")
    print(f"Owner: {state['owner']['host']}; {place_text(state)}.")
    drift = upstream_drift(repo)
    if drift:
        print(drift)
    if phase == "review":
        try:
            pr = pr_state(repo, run.spec)
        except OSError:
            pr = None
        print(f"PR: {pr or 'none found'}." + (" It merged before review: fixes need a follow-up PR; tell the developer." if pr == "MERGED" else ""))
    jobs =os.path.join(os.path.dirname(SKILLS), "hooks", "jobs.py")
    try:
        r = subprocess.run([sys.executable, "-I", jobs, "check", "--repo", repo],
                           capture_output=True, text=True, timeout=20)
        if r.stdout.strip() and r.stdout.strip() != "No unfinished jobs.":
            print(r.stdout.strip())
    except Exception:
        pass


def drive():
    """implement-spec's drive.py as a module, for the checks and helpers the two runs share."""
    spec = importlib.util.spec_from_file_location("implement_spec_drive", DRIVE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def diagram_problem(run):
    """drive.py's check that the proof diagram matches the plan diagram; None when fine."""
    try:
        return drive().diagram_problem(run, None)
    except OSError as e:
        return f"the diagram scripts need Node: {e}"


def cmd_knowledge(run, session, repo, paths):
    state = run.load()
    if ended(state, session):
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


def pr_state(repo, ticket):
    """The current branch's PR state, or, when that isn't open or merged, the state of an open or merged
    PR that holds the checkout's head commit (the work moved to another branch), or that closes the
    run's GitHub issue (the checkout is back on main after the merge)."""
    def gh(*args):
        r = subprocess.run(["gh", *args], cwd=repo, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
    state = gh("pr", "view", "--json", "state", "-q", ".state")
    if state in ("OPEN", "MERGED"):
        return state
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    holding = gh("pr", "list", "--state", "all", "--search", head, "--json", "state", "-q", ".[].state") if head else None
    for found in (holding or "").split():
        if found in ("OPEN", "MERGED"):
            return found
    if not ticket.isdigit():
        return state
    closing = gh("issue", "view", ticket, "--json", "closedByPullRequestsReferences",
                 "-q", ".closedByPullRequestsReferences[].number") or ""
    for number in closing.split():
        found = gh("pr", "view", number, "--json", "state", "-q", ".state")
        if found in ("OPEN", "MERGED"):
            return found
    return state


def not_signed_off(run, repo):
    """Why the run's ticket isn't signed off, by the project's optional signedOff command; None when it
    is or no command is set."""
    r = subprocess.run([sys.executable, SETTINGS, "get", "signedOff", "--repo", repo], capture_output=True, text=True)
    if r.returncode:
        return None
    check = subprocess.run(f"{r.stdout.strip()} {shlex.quote(run.spec)}", shell=True, cwd=repo,
                           capture_output=True, text=True)
    if check.returncode == 0:
        return None
    return (check.stderr or check.stdout).strip() or f"exit {check.returncode}"


def cmd_advance(run, session, phase, repo, reasons, to=None):
    state = run.load()
    if ended(state, session):
        fail("this session's stage is over; write the handoff, run `stage.py check`, and offer a fresh session")
    note_place(state, repo, False, phase)
    if state["phase"] == "grill" and phase != "grill" and "knowledge" not in state:
        fail(f"can't leave the grill before the knowledge check: run `stage.py knowledge {run.spec} <paths the work touches>`")
    if PHASES.index(phase) >= PHASES.index("deploy"):
        problem = diagram_problem(run)
        if problem and reasons.get("skip_diagram"):
            log_override("skip-diagram", reasons["skip_diagram"], session, f"advance {run.spec} {phase}: {problem}")
        elif problem:
            fail(f"can't advance to {phase}: {problem}\nIf the check itself can't run here, rerun with "
                 "--skip-diagram \"<reason>\" (logged).")
    if phase == "retro" and state["phase"] != "retro":
        pr = pr_state(repo, run.spec)
        if pr in ("OPEN", "MERGED"):
            pass
        elif reasons.get("no_pr"):
            log_override("retro-needs-pr", reasons["no_pr"], session, f"advance {run.spec} retro")
        else:
            fail(f"the retro runs after sign-off, and this branch has no open pull request ({pr or 'none found'}). "
                 "Open the PR first (`gate outward`), or, when the run has no PR (the developer said so), rerun "
                 "with --no-pr \"<reason>\" (logged).")
        problem = not_signed_off(run, repo)
        if problem and reasons.get("not_signed_off"):
            log_override("retro-needs-sign-off", reasons["not_signed_off"], session, f"advance {run.spec} retro: {problem}")
        elif problem:
            fail(f"the retro runs after sign-off, and the project's signedOff check says no:\n{problem}\n"
                 "Finish the ticket's outward steps first, or, when the developer said sign-off comes later, "
                 "rerun with --not-signed-off \"<reason>\" (logged).")
    old, new = state["stage"], STAGE_OF[phase]
    ends = new > old and session not in state["stay"]
    owner = state.get("owner") or {}
    current = owner.get("host") or "claude"
    next_host, why = to or current, ""
    if current == "codex" and not to and PHASES.index(phase) >= LATE:
        next_host, why = "claude", f" ({CODEX_LATE})"
    if next_host == "codex" and PHASES.index(phase) >= LATE:
        fail(CODEX_LATE)
    if not ends and to:
        fail("--to names the host for the next stage, and this advance stays in the same session")
    if not ends and state.get("hosts", {}).get(session) == "codex" and PHASES.index(phase) >= LATE:
        fail(CODEX_LATE)
    if ends:
        uncommitted(state)
        require_handoff(run, state, phase, f"stage {old} ends here and the {phase} phase runs in a fresh session")
        state["ended_sessions"].append(session)
    state["phase"], state["stage"] = phase, new
    if ends:
        state["next_host"] = next_host
        if next_host != current:
            state.setdefault("handovers", []).append(
                {"from": current, "to": next_host, "phase": phase,
                 "reason": why.strip(" ()") or f"advance --to {next_host}"})
    if not ends:
        note_phase(state, session)
    run.save(state)
    if not ends:
        print(f"{run.spec}: {phase} phase (stage {new}), same session. Read now: {READ[phase]}")
        return
    print(f"{run.spec}: stage {old} is over; the {phase} phase runs in a fresh session on {next_host}{why}.\n"
          f"{handover(run, phase, state)}")


def cmd_reopen(run, session, phase):
    state = run.load()
    if ended(state, session):
        fail("this session's stage is over; carry on in a fresh session")
    if PHASES.index(phase) >= PHASES.index(state["phase"]):
        fail(f"reopen goes back: {phase} is not before the current {state['phase']} phase; use advance")
    uncommitted(state)
    require_handoff(run, state, phase, f"reopening at {phase} runs it in a fresh session; the handoff holds the "
                    f"agreed scope change and any acceptance criterion it changes, with the new wording drafted")
    state["phase"], state["stage"] = phase, STAGE_OF[phase]
    if session not in state["ended_sessions"]:
        state["ended_sessions"].append(session)
    state["stay"] = [s for s in state["stay"] if s != session]
    run.save(state)
    print(f"{run.spec}: reopened at the {phase} phase (stage {state['stage']}); it runs in a fresh session, "
          f"then every later phase runs again, review and retro included.\n{handover(run, phase, state)}")


def retro_repos():
    core = os.environ.get("WORKFLOW_CORE") or os.path.dirname(SKILLS)
    record = os.path.join(os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude"), "workflow-packs")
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
    if ended(state, session):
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


def template_headings():
    with open(HANDOFF_TEMPLATE) as f:
        return re.findall(r"^## .+$", f.read(), flags=re.M)


def handoff_problems(run, phase, since=None):
    """What stops the handoff from handing over to <phase>; empty when it is ready.
    <since> is the handoff's time at the last stage end: a handoff no newer is the old one."""
    if not os.path.exists(run.handoff):
        return [f"{run.handoff} is missing"]
    with open(run.handoff, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-8", errors="ignore")
    problems = [f"missing heading '{h}'" for h in template_headings() if not re.search(rf"^{re.escape(h)}\s*$", text, re.M)]
    if f"next is {phase}" not in text.split("\n", 1)[0]:
        problems.append(f"the first line must say 'next is {phase}'")
    if len(raw) > HANDOFF_MAX_BYTES:
        problems.append(f"{len(raw)} bytes; keep it under 6 KB ({HANDOFF_MAX_BYTES} bytes): "
                        "what the next stage needs, not how you got there")
    if since is not None and os.path.getmtime(run.handoff) <= since:
        problems.append("it is the last stage's handoff; overwrite it for this one")
    return problems


def require_handoff(run, state, phase, why):
    """Refuse to end the session until the handoff for <phase> is written, then note its time.
    The write happens before the session locks, so a session that can't write it isn't stuck."""
    problems = handoff_problems(run, phase, state.get("handoff_time"))
    if problems:
        fail(f"{why}, so write the handoff before this session ends:\n"
             f"1. Overwrite {run.handoff} from the template in {HANDOFF_TEMPLATE}; the first line says "
             f"'next is {phase}' and 'Read first' names {READ[phase]}.\n"
             f"2. Rerun this command.\n"
             f"If writing it is blocked, this session can't write the run data: tell the developer, and see "
             f"runData in setup-workflow's references/settings.md.\nNot ready yet:\n- " + "\n- ".join(problems))
    state["handoff_time"] = os.path.getmtime(run.handoff)


def handover(run, phase, state):
    return (f"Handoff OK. Offer the fresh session with this brief (a fresh context, never a fork or an old "
            f"session):\n{brief(run, phase, state)}{session_args(state, phase)}\nThe stage-guard hook now blocks every other tool in this session.")


def cmd_check(run):
    state = run.load()
    problems = handoff_problems(run, state["phase"])
    if problems:
        fail("handoff not ready:\n- " + "\n- ".join(problems))
    print(f"Handoff OK ({os.path.getsize(run.handoff)} bytes). Brief for the fresh session:\n{brief(run, state['phase'], state)}{session_args(state, state['phase'])}")


def cmd_stay(run, session):
    state = run.load()
    if session not in state["stay"]:
        state["stay"].append(session)
    state["ended_sessions"] = [s for s in state["ended_sessions"] if s != session]
    run.save(state)
    print(f"{run.spec}: this session stays open for the rest of the run (the developer's choice).")


def main(argv):
    p = argparse.ArgumentParser(prog="stage.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["start", "knowledge", "advance", "check", "stay", "reopen", "finish"])
    p.add_argument("ticket")
    p.add_argument("rest", nargs="*", metavar="phase|path")
    p.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID"))
    p.add_argument("--repo", default=os.getcwd())
    p.add_argument("--no-pr", metavar="REASON", help="advance to retro without a pull request (logged)")
    p.add_argument("--skip-diagram", metavar="REASON", help="advance past a diagram check that can't run (logged)")
    p.add_argument("--not-signed-off", metavar="REASON", help="advance to retro before the signedOff check passes (logged)")
    p.add_argument("--host", choices=HOSTS, help="start: the host running this, when the environment can't say")
    p.add_argument("--take", metavar="REASON", help="start: take over a run owned by another host (logged)")
    p.add_argument("--to", choices=HOSTS, help="advance: the host that runs the next stage (default: the owner)")
    p.add_argument("--accept-unmerged", metavar="REASON", help="finish with this run's retro fixes unmerged (logged)")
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
    if a.take is not None and not a.take.strip():
        fail("--take needs the reason itself")
    if a.command in ("advance", "reopen"):
        if len(a.rest) != 1 or a.rest[0] not in PHASES:
            fail(f"{a.command} takes one phase: {', '.join(PHASES)}")
        a.phase = a.rest[0]
    elif a.command == "knowledge":
        if not a.rest:
            fail("knowledge takes the paths the work touches")
    elif a.rest:
        fail("advance and reopen take a phase, knowledge takes paths, and only they do")
    if a.command != "check" and not a.session:
        fail("no session id: CLAUDE_CODE_SESSION_ID is unset; pass --session <id>")
    run = Run(a.repo, a.ticket)
    if a.command == "start":
        cmd_start(run, a.session, a.repo, detect_host(os.environ, a.host), a.take)
    elif a.command == "knowledge":
        cmd_knowledge(run, a.session, a.repo, a.rest)
    elif a.command == "advance":
        cmd_advance(run, a.session, a.phase, a.repo, reasons, a.to)
    elif a.command == "reopen":
        cmd_reopen(run, a.session, a.phase)
    elif a.command == "finish":
        cmd_finish(run, a.session, reasons, a.repo)
    elif a.command == "check":
        cmd_check(run)
    else:
        cmd_stay(run, a.session)


if __name__ == "__main__":
    main(sys.argv[1:])
