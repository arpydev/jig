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

`finish` is refused before the retro phase, and while a `claude/retro-*` branch (local or origin) in
the core or an installed pack (<claude home>/workflow-packs; CLAUDE_HOME and WORKFLOW_CORE override)
is not merged into that repository's origin/main (or main without a remote), or while such a
repository's local main is ahead of origin/main: a retro's fixes only count once they ship. Without a
remote, a commit on main is merged.

Leaving the grill is refused until `knowledge` has run: it runs knowledge.py status for the paths, prints it,
and keeps the paths in the state. For paths no area covers it prints how to propose and record an area.

Advancing to deploy or later is refused while <ticket>-plan.json exists without a matching
<ticket>-proof.json, checked the way implement-spec's drive.py checks it.

`start` also writes the session's run marker (<claude home>/run-sessions/<session>.json), which the
run-guard hook reads: until a session has one, it can't change code or commit in a workflow repository.

Files, all in <runData>/runs/: <ticket>-implement.json (the state), <ticket>.md (the friction
log, retro's template) and <ticket>-handoff.md (the handoff, template in ../references/handoff.md).
"""
import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import date

HERE = os.path.dirname(os.path.realpath(__file__))
SKILL = os.path.dirname(HERE)
SKILLS = os.path.dirname(SKILL)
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
HANDOFF_MAX_BYTES = 6000


def fail(msg):
    print(f"stage.py: {msg}", file=sys.stderr)
    sys.exit(1)


def setting(repo, *args):
    r = subprocess.run([sys.executable, SETTINGS, *args, "--repo", repo], capture_output=True, text=True)
    if r.returncode:
        fail(r.stderr.strip())
    return r.stdout.strip()


class Run:
    """The run's files in <runData>/runs/, found as drive.py finds them."""

    def __init__(self, repo, ticket):
        self.spec = ticket
        main = os.path.dirname(os.path.dirname(setting(repo, "path")))
        run_data = os.path.expanduser(setting(repo, "get", "runData"))
        self.runs = os.path.join(run_data if os.path.isabs(run_data) else os.path.join(main, run_data), "runs")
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


def brief(run, phase):
    return (f"Continue implement for {run.spec} at the {phase} phase. Run `python3 {SCRIPT} start {run.spec}` "
            f"from the repository, then read {run.handoff} and {run.log_path}.")


def note_session(run, session):
    if not os.path.exists(run.log_path):
        with open(run.log_path, "w") as f:
            f.write(f"# {run.spec}: <summary>\n\nStarted: {date.today().isoformat()}\nSessions: {session}\n"
                    "Skill: implement\n\n## Friction log\n| Step | Type | What happened | Cost |\n|---|---|---|---|\n")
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


def cmd_start(run, session, repo):
    os.makedirs(run.runs, exist_ok=True)
    if os.path.exists(run.state_path):
        state = run.load()
        if ended(state, session):
            fail("this session's stage is over; carry on in a fresh session")
    else:
        state = {"run": run.spec, "phase": "grill", "stage": "A", "sessions": [], "ended_sessions": [], "stay": []}
    if state.get("finished"):
        print(f"{run.spec}: finished on {state['finished']}; nothing left to run.")
        return
    if session not in state["sessions"]:
        state["sessions"].append(session)
    note_phase(state, session)
    run.save(state)
    drive().mark_session(session, run.state_path)
    note_session(run, session)
    phase = state["phase"]
    print(f"{run.spec}: {phase} phase (stage {state['stage']}). Read now: {READ[phase]}")
    if phase != "grill":
        print(f"Also read {run.handoff} and {run.log_path}; they replace the earlier sessions.")
    drift = upstream_drift(repo)
    if drift:
        print(drift)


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


def cmd_advance(run, session, phase):
    state = run.load()
    if ended(state, session):
        fail("this session's stage is over; write the handoff, run `stage.py check`, and offer a fresh session")
    if state["phase"] == "grill" and phase != "grill" and "knowledge" not in state:
        fail(f"can't leave the grill before the knowledge check: run `stage.py knowledge {run.spec} <paths the work touches>`")
    if PHASES.index(phase) >= PHASES.index("deploy"):
        problem = diagram_problem(run)
        if problem:
            fail(f"can't advance to {phase}: {problem}")
    old, new = state["stage"], STAGE_OF[phase]
    ends = new > old and session not in state["stay"]
    if ends:
        require_handoff(run, state, phase, f"stage {old} ends here and the {phase} phase runs in a fresh session")
        state["ended_sessions"].append(session)
    state["phase"], state["stage"] = phase, new
    if not ends:
        note_phase(state, session)
    run.save(state)
    if not ends:
        print(f"{run.spec}: {phase} phase (stage {new}), same session. Read now: {READ[phase]}")
        return
    print(f"{run.spec}: stage {old} is over; the {phase} phase runs in a fresh session.\n{handover(run, phase)}")


def cmd_reopen(run, session, phase):
    state = run.load()
    if ended(state, session):
        fail("this session's stage is over; carry on in a fresh session")
    if PHASES.index(phase) >= PHASES.index(state["phase"]):
        fail(f"reopen goes back: {phase} is not before the current {state['phase']} phase; use advance")
    require_handoff(run, state, phase, f"reopening at {phase} runs it in a fresh session; the handoff holds the "
                    f"agreed scope change and any acceptance criterion it changes, with the new wording drafted")
    state["phase"], state["stage"] = phase, STAGE_OF[phase]
    if session not in state["ended_sessions"]:
        state["ended_sessions"].append(session)
    state["stay"] = [s for s in state["stay"] if s != session]
    run.save(state)
    print(f"{run.spec}: reopened at the {phase} phase (stage {state['stage']}); it runs in a fresh session, "
          f"then every later phase runs again, review and retro included.\n{handover(run, phase)}")


def retro_repos():
    core = os.environ.get("WORKFLOW_CORE") or os.path.dirname(SKILLS)
    record = os.path.join(os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude"), "workflow-packs")
    packs = []
    if os.path.exists(record):
        with open(record) as f:
            packs = [line.strip() for line in f if line.strip()]
    return [core, *packs]


def unmerged_retro_branches():
    out = []
    for repo in retro_repos():
        git = ["git", "-C", repo]
        if subprocess.run([*git, "rev-parse", "--git-dir"], capture_output=True).returncode:
            continue
        has_origin = not subprocess.run([*git, "rev-parse", "--verify", "-q", "origin/main"], capture_output=True).returncode
        main = "origin/main" if has_origin else "main"
        r = subprocess.run([*git, "for-each-ref", "--format=%(refname:short)", "--no-merged", main,
                            "refs/heads/claude/retro-*", "refs/remotes/origin/claude/retro-*"],
                           capture_output=True, text=True)
        out += [f"{repo}: {b} (not in {main})" for b in r.stdout.split()]
        if has_origin:
            ahead = subprocess.run([*git, "rev-list", "--count", "origin/main..main"],
                                   capture_output=True, text=True).stdout.strip()
            if ahead and ahead != "0":
                out.append(f"{repo}: main is {ahead} commit(s) ahead of origin/main")
    return out


def cmd_finish(run, session):
    state = run.load()
    if ended(state, session):
        fail("this session's stage is over; carry on in a fresh session")
    if state["phase"] != "retro":
        fail(f"finish closes the retro; the run is at {state['phase']}")
    branches = unmerged_retro_branches()
    if branches:
        fail("a retro's fixes are not merged, so the run can't close. Fetch, then merge each branch "
             "(or delete it if its work landed another way), get local main's commits merged into origin/main "
             "through a pull request, and move a lesson to applied/ only once merged:\n- "
             + "\n- ".join(branches))
    state["finished"] = date.today().isoformat()
    run.save(state)
    print(f"{run.spec}: finished; the retro's fixes are merged.")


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


def handover(run, phase):
    return (f"Handoff OK. Offer the fresh session with this brief (a fresh context, never a fork or an old "
            f"session):\n{brief(run, phase)}\nThe stage-guard hook now blocks every other tool in this session.")


def cmd_check(run):
    state = run.load()
    problems = handoff_problems(run, state["phase"])
    if problems:
        fail("handoff not ready:\n- " + "\n- ".join(problems))
    print(f"Handoff OK ({os.path.getsize(run.handoff)} bytes). Brief for the fresh session:\n{brief(run, state['phase'])}")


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
    a = p.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9._-]+", a.ticket) or a.ticket.startswith("."):
        fail(f"'{a.ticket}' is not a run name: use letters, digits, dot, dash or underscore")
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
        cmd_start(run, a.session, a.repo)
    elif a.command == "knowledge":
        cmd_knowledge(run, a.session, a.repo, a.rest)
    elif a.command == "advance":
        cmd_advance(run, a.session, a.phase)
    elif a.command == "reopen":
        cmd_reopen(run, a.session, a.phase)
    elif a.command == "finish":
        cmd_finish(run, a.session)
    elif a.command == "check":
        cmd_check(run)
    else:
        cmd_stay(run, a.session)


if __name__ == "__main__":
    main(sys.argv[1:])
