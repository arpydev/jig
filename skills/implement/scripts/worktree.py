"""Where an implement run builds: git helpers, the runData check and adopting a run into a new worktree.

Imported by stage.py, which puts hooks/ on the path first; not run on its own.
"""
import os
import subprocess
import sys

import override

TAKEOVER = "take-over"


def fail(msg):
    print(f"stage.py: {msg}", file=sys.stderr)
    sys.exit(1)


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


def check_run_data(run, repo):
    listing = git_out(repo, "worktree", "list", "--porcelain") or ""
    runs = os.path.realpath(run.runs)
    for line in listing.splitlines():
        if line.startswith("worktree "):
            claude = os.path.realpath(os.path.join(line.removeprefix("worktree "), ".claude"))
            if runs == claude or runs.startswith(claude + os.sep):
                fail(f"runData resolves to {run.runs}, inside {claude}, where the desktop app blocks a session "
                     f"started by another session from writing. Set runData to ~/.jig/runs/{os.path.basename(run.main)} "
                     "in the project settings and move the run files there.")


def default_names(repo):
    ref = git_out(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    return list(dict.fromkeys(([ref.rsplit("/", 1)[-1]] if ref else []) + ["main", "master"]))


def adopt(owner, here, repo):
    """Move the run into this session's fresh worktree."""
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



def join_place(state, repo, took, session, new, live):
    """note_place for a `start`, also noting a helper: a new session beside one that still holds the run."""
    taken = note_place(state, repo, took, session, adopt_ok=new, live=live)
    if new and live and not took and not taken:
        state.setdefault("helpers", []).append(session)
    return taken


def _take_over(state, sessions):
    """End each session that stopped without ending, and remember it as taken over."""
    for key in ("ended_sessions", "taken_over") if sessions else ():
        state[key] = list(dict.fromkeys([*state.get(key, []), *sessions]))
    state["stay"] = [s for s in state["stay"] if s not in sessions]


def check_may_stay(state, session, ticket):
    """Refuse `stay` to a session that no longer holds the run for good: taken over, or freed by itself."""
    if session in state.get("taken_over", []):
        fail(f"another session took over {ticket} from this one, so it can't stay on")
    if session in state.get("freed", []):
        fail(f"this session freed {ticket}, so it can't stay on; a new session carries the run on")


def spend_takeover(session, ticket):
    """Spend the developer's words and log their reason, once the takeover is saved."""
    data = {"session_id": session, "tool_input": {"command": f"start {ticket}"}}
    override.lifted(data, TAKEOVER, "unended-session")


def note_place(state, repo, may_move, session, adopt_ok=False, live=()):
    """Record the branch and worktree the first time a command runs in a linked worktree; after that refuse
    another worktree, except the next host's first start, which may move the run to its own worktree, and a
    session new to the run, which adopts it into its own fresh worktree. While another session hasn't ended,
    that needs the developer's `override take-over`; returns True when those words took the run over."""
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
        if adopt_ok:
            if live and not override.pending(session, TAKEOVER):
                fail(f"session {live[0]} hasn't ended and still works on {owner['branch']} in {owner['worktree']}. "
                     "Adopting now would detach its worktree. If that session is still open, run "
                     f"`~/.jig/bin/jig free {state.get('run')}` there first, then rerun `start`. If it stopped without "
                     f"ending, ask the developer to type `override {TAKEOVER} <reason>` in this session, then rerun "
                     "`start`. Never write it yourself.")
            adopt(owner, here, repo)
            _take_over(state, live)
            return bool(live)
        fail(f"this run builds on branch {owner['branch']} in {owner['worktree']}, and this is {here['worktree']} "
             f"({here['branch']}). Work in the recorded worktree. After a handover the next host's first `start` on "
             "that branch re-records its own worktree (git won't check one branch out in two worktrees).")
