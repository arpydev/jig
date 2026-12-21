"""Where an implement run builds: git helpers, the runData check and adopting a run into a new worktree.

Imported by stage.py; not run on its own.
"""
import os
import subprocess
import sys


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
                     "in .claude/workflow.json and move the run files there.")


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

