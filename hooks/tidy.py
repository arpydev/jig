#!/usr/bin/env python3
"""Repos rest at their default branch: list, or remove, the branches and worktrees whose work is done.

Per repository it lists the main checkout if it is off the default branch, prunable worktrees, and
worktrees and branches that are clean and either merged into the default branch, have a gone upstream,
or have a merged or closed PR whose head is the branch's head. It never touches a dirty worktree, a
branch with an open PR, an unmerged branch with no PR, or a worktree that was just cut: "merged" needs
a commit of the branch's own in its reflog. The default branch is origin/HEAD, else the local main,
else master.
Where gh can't answer (no gh, a Bitbucket remote), the git signals alone decide.

  tidy.py [repo...] [--root DIR]    list; --root scans git repos up to two levels under DIR
                                    (default env JIG_CODE_ROOT, else the current repo)
  tidy.py ... --apply               fetch and prune, remove what is listed, and switch a main checkout
                                    with no local edits to the default branch (pull --ff-only)
  tidy.py remind                    SessionStart hook: offline (no fetch, no gh), the payload's cwd only

Never blocks: remind exits 0 whatever happens.
"""
import argparse
import json
import os
import re
import subprocess
import sys


def git(repo, *args, timeout=30):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=timeout)
    return r.stdout.strip() if r.returncode == 0 else None


def ok(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=120).returncode == 0


def main_checkout(path):
    """The main checkout of the repository at path (which may be a linked worktree), or None."""
    out = git(path, "worktree", "list", "--porcelain")
    if not out or git(path, "rev-parse", "--is-bare-repository") != "false":
        return None
    return os.path.realpath(out.split("\n")[0].split(" ", 1)[1])


def worktrees(repo):
    items, cur = [], None
    for line in (git(repo, "worktree", "list", "--porcelain") or "").split("\n"):
        if line.startswith("worktree "):
            cur = {"path": line[9:], "branch": None, "prunable": False}
            items.append(cur)
        elif line.startswith("branch refs/heads/"):
            cur["branch"] = line[18:]
        elif line.startswith("prunable"):
            cur["prunable"] = True
    return items


def default_branch(repo):
    ref = git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if ref:
        return ref.rsplit("/", 1)[-1]
    for name in ("main", "master"):
        if git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}"):
            return name
    return "main"


def mid_operation(path):
    """True while a rebase or bisect is stopped in this worktree: its detached HEAD is in use."""
    for name in ("rebase-merge", "rebase-apply", "BISECT_LOG"):
        where = git(path, "rev-parse", "--git-path", name)
        if where and os.path.exists(os.path.join(path, where)):
            return True
    return False


def base_ref(repo, default):
    return f"origin/{default}" if git(repo, "rev-parse", "--verify", "--quiet", f"origin/{default}") else default


def pr_states(repo):
    """{branch: [(state, head oid)]} from gh, or {} when gh can't answer."""
    try:
        r = subprocess.run(["gh", "pr", "list", "--state", "all", "--limit", "300", "--json",
                            "headRefName,state,headRefOid"], cwd=repo, capture_output=True, text=True, timeout=30)
        prs = json.loads(r.stdout) if r.returncode == 0 else []
    except Exception:
        prs = []
    out = {}
    for pr in prs:
        out.setdefault(pr.get("headRefName"), []).append((pr.get("state"), pr.get("headRefOid")))
    return out


def clean(path, untracked=True):
    out = git(path, "status", "--porcelain", *([] if untracked else ["--untracked-files=no"]))
    return out == ""


OWN_COMMIT = re.compile(r"commit\b|cherry-pick\b|revert\b|am\b|.*: Merge made by")


def has_own_commit(repo, branch):
    """Whether the branch's reflog shows a commit made on it, not only its creation and moves onto other commits."""
    log = git(repo, "reflog", "show", "--format=%gs", f"refs/heads/{branch}", "--") or ""
    return any(OWN_COMMIT.match(line) for line in log.split("\n"))


class Repo:
    def __init__(self, path, offline=False):
        self.path = path
        self.default = default_branch(path)
        self.base = base_ref(path, self.default)
        self.prs = {} if offline else pr_states(path)
        self.gone = set()
        for line in (git(path, "for-each-ref", "--format=%(refname:short) %(upstream:track)", "refs/heads") or "").split("\n"):
            name, _, track = line.partition(" ")
            if track == "[gone]":
                self.gone.add(name)

    def done(self, branch, in_worktree=False):
        """Why the branch's work is done, or None while it is live or, in a worktree, not started."""
        head = git(self.path, "rev-parse", branch)
        states = self.prs.get(branch, [])
        if any(s == "OPEN" for s, _ in states):
            return None
        if ok(self.path, "merge-base", "--is-ancestor", branch, self.base) and (
                not in_worktree or has_own_commit(self.path, branch)):
            return "merged"
        if branch in self.gone:
            return "upstream gone"
        for state, oid in states:
            if state in ("MERGED", "CLOSED") and oid == head:
                return f"PR {state.lower()}"
        return None

    def plan(self):
        """(main checkout's branch if off default, [stale worktrees], [stale branches], prunable count)."""
        trees = worktrees(self.path)
        main, linked = trees[0], trees[1:]
        off = main["branch"] or "a detached HEAD"
        off = None if main["branch"] == self.default else off
        stale_trees, prunable = [], 0
        for t in linked:
            if t["prunable"]:
                prunable += 1
                continue
            if not clean(t["path"]):
                continue
            if t["branch"] in (None, self.default):
                head = git(t["path"], "rev-parse", "HEAD")
                why = "merged" if head and ok(self.path, "merge-base", "--is-ancestor", head, self.base) else None
                if not why and not t["branch"] and head and not mid_operation(t["path"]):
                    out = git(self.path, "branch", "--contains", head, "--format=%(refname:short)") or ""
                    branches = [b for b in out.split("\n") if b and not b.startswith("(")]
                    why = f"on branch {branches[0]}" if branches else None
            else:
                why = self.done(t["branch"], in_worktree=True)
            if why:
                stale_trees.append((t, why))
        held = {t["branch"] for t in trees if t["branch"] and not t["prunable"]}
        stale = []
        for b in (git(self.path, "branch", "--format=%(refname:short)") or "").split("\n"):
            if b and b != self.default and b not in held:
                why = self.done(b)
                if why:
                    stale.append((b, why))
        return off, stale_trees, stale, prunable


def lines(repo):
    off, trees, branches, prunable = repo.plan()
    out = []
    if off:
        out.append(f"main checkout on {off}: switch to {repo.default}")
    if prunable:
        out.append(f"{prunable} prunable worktree(s): git worktree prune")
    out += [f"worktree {t['path']} ({t['branch'] or 'detached'}): {why}" for t, why in trees]
    out += [f"branch {b}: {why}" for b, why in branches]
    return out


def apply(repo_path):
    out = []
    if git(repo_path, "remote"):
        ok(repo_path, "fetch", "--prune", "--quiet")
    ok(repo_path, "worktree", "prune")
    repo = Repo(repo_path)
    off, trees, _, _ = repo.plan()
    for t, why in trees:
        if ok(repo_path, "worktree", "remove", t["path"]):
            out.append(f"removed worktree {t['path']} ({why})")
        else:
            out.append(f"kept worktree {t['path']} (git worktree remove failed)")
    if off:
        if not clean(repo_path, untracked=False):
            out.append(f"kept main checkout on {off} (local edits; commit or move them, then rerun)")
        elif ok(repo_path, "switch", "--quiet", repo.default):
            out.append(f"switched main checkout to {repo.default}")
        else:
            out.append(f"kept main checkout on {off} (git switch {repo.default} failed)")
    if git(repo_path, "branch", "--show-current") == repo.default and git(repo_path, "remote"):
        ok(repo_path, "pull", "--ff-only", "--quiet")
    repo = Repo(repo_path)
    for b, why in repo.plan()[2]:
        if ok(repo_path, "branch", "-D", b):
            out.append(f"deleted branch {b} ({why})")
    return out


def find_repos(root):
    found = []
    for level1 in sorted(os.listdir(root)):
        p1 = os.path.join(root, level1)
        if os.path.isdir(os.path.join(p1, ".git")):
            found.append(p1)
        elif os.path.isdir(p1) and not level1.startswith("."):
            for level2 in sorted(os.listdir(p1)):
                p2 = os.path.join(p1, level2)
                if os.path.isdir(os.path.join(p2, ".git")):
                    found.append(p2)
    return found


def targets(paths, root):
    if not paths:
        root = root or os.environ.get("JIG_CODE_ROOT")
        paths = find_repos(os.path.expanduser(root)) if root else [os.getcwd()]
    out = []
    for p in paths:
        m = main_checkout(p)
        if m and m not in out:
            out.append(m)
    return out


def main(argv):
    p = argparse.ArgumentParser(prog="tidy.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("repos", nargs="*")
    p.add_argument("--root")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args(argv)
    printed = False
    for repo in targets(a.repos, a.root):
        try:
            found = apply(repo) if a.apply else lines(Repo(repo))
        except Exception as e:
            found = [f"skipped ({e})"]
        if found:
            print(f"{repo}\n" + "\n".join(f"  {x}" for x in found))
            printed = True
    if not printed:
        print("Nothing to tidy.")
    return 0


def remind(cwd):
    repo = main_checkout(cwd) if cwd and os.path.isdir(cwd) else None
    if not repo:
        return ""
    r = Repo(repo, offline=True)
    off, trees, branches, prunable = r.plan()
    parts = []
    if off:
        parts.append(f"{repo} is on {off}, not {r.default}")
    stale = len(trees) + len(branches) + prunable
    if stale:
        parts.append(f"{stale} stale worktree(s)/branch(es)")
    if not parts:
        return ""
    return ("Repos rest at their default branch: " + "; ".join(parts) +
            f". Run `python3 {os.path.abspath(__file__)} {repo}` to see them, then `--apply` (tidy.py --apply) "
            "once the developer agrees.")


def hook():
    """SessionStart: offline, for the payload's cwd only; never fails the session."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        text = remind(payload.get("cwd") if isinstance(payload, dict) else None)
        if text:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
    except BaseException:
        pass
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["remind"]:
        sys.exit(hook())
    sys.exit(main(sys.argv[1:]))
