#!/usr/bin/env python3
"""Run a workflow repository's checks and record the tree that passed them.

Usage: checks.py [folder]

Runs the `checks` command from the repository's settings (.claude/workflow.json in its main checkout)
at the top of the worktree holding folder (default: the current folder), streaming its output. When
it passes, two trees are written to the worktree's git folder as workflow-checks-passed: the tree it
ran on (committed and uncommitted changes, ignored files left out), and the same tree without untracked
files, so local files left out of the commit don't block its push. git-guard denies a push whose HEAD
tree matches neither, so nothing reaches a remote untested. Exits with the checks' exit code.
"""
import json
import os
import subprocess
import sys
import tempfile

STAMP = "workflow-checks-passed"


def git(cwd, *args, env=None):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, env=env)


def toplevel(cwd):
    return git(cwd, "rev-parse", "--show-toplevel").stdout.strip()


def settings(cwd):
    common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    if not common:
        return None
    path = os.path.join(os.path.dirname(os.path.realpath(common)), ".claude", "workflow.json")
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


def stamp_path(cwd):
    return git(cwd, "rev-parse", "--path-format=absolute", "--git-path", STAMP).stdout.strip()


def record(cwd, *trees):
    trees = [tree for tree in trees if tree]
    if trees:
        with open(stamp_path(cwd), "w") as f:
            f.write("\n".join(dict.fromkeys(trees)) + "\n")


def passed_tree(cwd):
    try:
        with open(stamp_path(cwd)) as f:
            trees = f.read().split()
    except OSError:
        return None
    head = head_tree(cwd)
    if head in trees:
        return head
    return trees[0] if trees else None


def main(argv):
    root = toplevel(argv[0] if argv else os.getcwd())
    if not root:
        sys.exit("checks.py: not inside a git repository")
    s = settings(root)
    if not s or not s.get("checks"):
        sys.exit("checks.py: no `checks` in this repository's .claude/workflow.json")
    tree = working_tree(root)
    tracked_tree = working_tree(root, include_untracked=False)
    code = subprocess.run(s["checks"], shell=True, cwd=root).returncode
    if code == 0:
        record(root, tree, tracked_tree)
        print(f"checks passed; recorded tree {tree[:7] if tree else '?'} for git-guard")
    else:
        print(f"checks FAILED (exit {code}); nothing recorded, so git-guard will deny a push")
    sys.exit(code)


if __name__ == "__main__":
    main(sys.argv[1:])
