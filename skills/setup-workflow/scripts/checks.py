#!/usr/bin/env python3
"""Run a workflow repository's checks and record the trees that passed or failed them.

Usage: checks.py [folder]

Runs the `checks` command from the repository's settings (.claude/workflow.json in its main checkout)
at the top of the worktree holding folder (default: the current folder), streaming its output. It runs
on the working tree (committed and uncommitted changes, ignored files left out). When untracked files
make that differ from the tracked tree, and the checks passed, they run again on a disposable checkout
of the tracked tree (prepared by the worktreeSetup setting, as drive.py prepares a new worktree), so a
check that needs an untracked file can't certify the commit that leaves it out. worktreeSetup must
make a fresh checkout ready (ignored dependencies such as node_modules aren't in it); if it or the
checkout fails, the tracked tree is reported as not checked, not as failed. User files and the
index are left untouched. Each tree that passed is written to the worktree's
git folder as workflow-checks-passed; each that failed is struck from it and written to
workflow-checks-failed, so a later failure withdraws an earlier pass. git-guard denies a push whose
HEAD tree failed or didn't pass, so nothing reaches a remote untested. Exits 0 only when every run
passed.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

STAMP = "workflow-checks-passed"
FAILED = "workflow-checks-failed"
KEEP_FAILED = 20


def ci_env(**extra):
    """The environment checks run in: the shell's, minus variables that make a local pass differ from CI
    (PYTHONDONTWRITEBYTECODE let a stale .pyc hide a failure that CI, which writes bytecode, then showed)."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
    env.update(extra)
    return env


def git(cwd, *args, env=None):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, env=env)


def toplevel(cwd):
    return git(cwd, "rev-parse", "--show-toplevel").stdout.strip()


def main_checkout(cwd):
    common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    return os.path.dirname(os.path.realpath(common)) if common else None


def settings(cwd):
    main = main_checkout(cwd)
    if not main:
        return None
    path = os.path.join(main, ".claude", "workflow.json")
    if not os.path.isfile(path):
        return None
    with open(path) as f:
        return json.load(f)


def working_tree(cwd, include_untracked=True):
    with tempfile.TemporaryDirectory() as folder:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(folder, "index"))
        git(cwd, "read-tree", "HEAD", env=env)
        git(cwd, "add", "-A" if include_untracked else "-u", env=env)
        return git(cwd, "write-tree", env=env).stdout.strip() or None


def head_tree(cwd):
    return git(cwd, "rev-parse", "HEAD^{tree}").stdout.strip() or None


def stamp_path(cwd, name=STAMP):
    return git(cwd, "rev-parse", "--path-format=absolute", "--git-path", name).stdout.strip()


def read_trees(cwd, name):
    try:
        with open(stamp_path(cwd, name)) as f:
            return f.read().split()
    except OSError:
        return []


def write_trees(cwd, name, trees):
    with open(stamp_path(cwd, name), "w") as f:
        f.write("".join(f"{tree}\n" for tree in dict.fromkeys(trees)))


def record(cwd, *trees):
    """Record trees as the ones that passed, and strike them from the failed list."""
    trees = [tree for tree in trees if tree]
    if trees:
        write_trees(cwd, STAMP, trees)
        write_trees(cwd, FAILED, [t for t in read_trees(cwd, FAILED) if t not in trees])


def record_failure(cwd, *trees):
    """Strike trees from the passed list, so an earlier pass no longer counts, and list them as failed."""
    trees = [tree for tree in trees if tree]
    if trees:
        write_trees(cwd, STAMP, [t for t in read_trees(cwd, STAMP) if t not in trees])
        write_trees(cwd, FAILED, ([t for t in read_trees(cwd, FAILED) if t not in trees] + trees)[-KEEP_FAILED:])


def failed(cwd, tree):
    return bool(tree) and tree in read_trees(cwd, FAILED)


def passed_tree(cwd):
    trees = read_trees(cwd, STAMP)
    head = head_tree(cwd)
    if head in trees:
        return head
    return trees[0] if trees else None


def run_on_tree(cwd, tree, run, setup=True):
    """Run run(folder) in a disposable checkout of tree, prepared by the worktreeSetup setting (unless setup
    is False) as drive.py prepares a new worktree. Return (exit code, None), or (1, problem) when the
    checkout couldn't be prepared, so run never ran. The checkout is removed."""
    commit = git(cwd, "-c", "user.name=workflow checks", "-c", "user.email=checks@localhost",
                 "commit-tree", tree, "-m", "workflow checks").stdout.strip()
    if not commit:
        return 1, f"couldn't commit tree {tree[:7]} to check it"
    folder = tempfile.mkdtemp(prefix="workflow-checks-")
    checkout = os.path.join(folder, "tree")
    try:
        added = git(cwd, "-c", "core.hooksPath=/dev/null", "worktree", "add", "-q", "--detach", checkout, commit)
        if added.returncode:
            return 1, f"couldn't check out tree {tree[:7]}: {added.stderr.strip()}"
        command = (settings(cwd) or {}).get("worktreeSetup") if setup else None
        if command:
            r = subprocess.run(command, shell=True, cwd=checkout, capture_output=True, text=True,
                               env=ci_env(MAIN=main_checkout(cwd)))
            if r.returncode:
                return 1, (f"worktreeSetup failed in the checkout of tree {tree[:7]}:\n"
                           f"{(r.stdout + r.stderr)[-2000:]}")
        return run(checkout), None
    finally:
        git(cwd, "worktree", "remove", "--force", checkout)
        shutil.rmtree(folder, ignore_errors=True)
        git(cwd, "worktree", "prune")


def certify(cwd, run, before_tracked=None, setup=True):
    """Run run(folder) on cwd's working tree and, when untracked files make it differ from the tracked
    tree and it passed, again on a disposable checkout of the tracked tree (setup as in run_on_tree).
    Records each tree as passed or failed. Returns ([(tree, exit code)] in the order run, problem):
    problem names why the tracked tree's checkout couldn't be prepared; that tree is then neither
    recorded nor in the list, so it simply isn't certified."""
    tree = working_tree(cwd)
    tracked = working_tree(cwd, include_untracked=False)
    results = [(tree, run(cwd))]
    problem = None
    if results[0][1] == 0 and tracked and tracked != tree:
        if before_tracked:
            before_tracked(tracked)
        code, problem = run_on_tree(cwd, tracked, run, setup)
        if not problem:
            results.append((tracked, code))
    record_failure(cwd, *[t for t, code in results if code])
    record(cwd, *[t for t, code in results if code == 0])
    return results, problem


def main(argv):
    root = toplevel(argv[0] if argv else os.getcwd())
    if not root:
        sys.exit("checks.py: not inside a git repository")
    s = settings(root)
    if not s or not s.get("checks"):
        sys.exit("checks.py: no `checks` in this repository's .claude/workflow.json")

    def again(tracked):
        print(f"checks passed; running them again on the tracked tree {tracked[:7]} without untracked files",
              flush=True)

    results, problem = certify(root, lambda folder: subprocess.run(s["checks"], shell=True, cwd=folder, env=ci_env()).returncode,
                               again)
    code = next((c for _, c in results if c), 0)
    if problem:
        print(f"checks couldn't run on the tracked tree: {problem}\nIt isn't certified, so git-guard will deny "
              "pushing it")
        code = 1
    elif code == 0:
        print(f"checks passed; recorded tree {results[-1][0][:7] if results[-1][0] else '?'} for git-guard")
    elif len(results) > 1:
        print(f"checks FAILED (exit {code}) without untracked files: they depend on a file left out of the "
              "commit, or a fresh checkout needs a step worktreeSetup doesn't do; git-guard will deny pushing it")
    else:
        print(f"checks FAILED (exit {code}); git-guard will deny a push of this tree")
    sys.exit(code)


if __name__ == "__main__":
    main(sys.argv[1:])
