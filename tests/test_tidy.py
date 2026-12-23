"""Tests for hooks/tidy.py: repositories rest on their default branch, and stale branches and worktrees go."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIDY = os.path.join(CORE, "hooks", "tidy.py")
GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
GH_STUB = """#!/bin/sh
touch "$GH_MARK"
[ -n "$GH_FAIL" ] && exit 1
cat "$GH_PRS" 2>/dev/null || echo '[]'
"""


class TidyBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        stubs = os.path.join(self.root, "bin")
        os.makedirs(stubs)
        with open(os.path.join(stubs, "gh"), "w") as f:
            f.write(GH_STUB)
        os.chmod(os.path.join(stubs, "gh"), 0o755)
        self.mark = os.path.join(self.root, "gh-called")
        self.prs = os.path.join(self.root, "prs.json")
        env = {k: v for k, v in os.environ.items() if k != "JIG_CODE_ROOT"}
        self.env = dict(env, PATH=stubs + os.pathsep + env.get("PATH", ""), GH_MARK=self.mark, GH_PRS=self.prs,
                        **GIT_ENV)
        self.repo = self.new_repo("code/repo")

    def tearDown(self):
        self.tmp.cleanup()

    def new_repo(self, rel):
        origin = os.path.join(self.root, "origins", rel + ".git")
        repo = os.path.join(self.root, rel)
        self.git("init", "-q", "--bare", "-b", "main", origin, cwd=self.root)
        self.git("clone", "-q", origin, repo, cwd=self.root)
        self.git("commit", "-q", "--allow-empty", "-m", "init", cwd=repo)
        self.git("push", "-q", "-u", "origin", "main", cwd=repo)
        self.git("remote", "set-head", "origin", "main", cwd=repo)
        return repo

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, capture_output=True, text=True,
                              env=self.env).stdout.strip()

    def tidy(self, *args, stdin=None, cwd=None):
        r = subprocess.run([sys.executable, "-I", TIDY, *args], cwd=cwd or self.repo, capture_output=True,
                           text=True, env=self.env, input=stdin)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def branch(self, name, merged=False, push=False):
        """A branch with one commit; merged fast-forwards main (and origin/main) onto it."""
        self.git("branch", name, "main")
        wt = os.path.join(self.root, "scratch-" + name.replace("/", "-"))
        self.git("worktree", "add", "-q", wt, name)
        self.git("commit", "-q", "--allow-empty", "-m", f"work on {name}", cwd=wt)
        if push:
            self.git("push", "-q", "-u", "origin", name, cwd=wt)
        self.git("worktree", "remove", wt)
        if merged:
            self.git("merge", "-q", "--ff-only", name)
            self.git("push", "-q", "origin", "main")
        return self.git("rev-parse", name)

    def delete_on_origin(self, branch):
        """As when a PR merges on the host: the local remote-tracking ref stays until a fetch prunes it."""
        self.git("branch", "-D", branch, cwd=os.path.join(self.root, "origins", "code", "repo.git"))

    def worktree(self, name, branch):
        path = os.path.join(self.root, "worktrees", name)
        self.git("worktree", "add", "-q", path, branch)
        return path

    def branches(self):
        return self.git("branch", "--format=%(refname:short)").split("\n")

    def set_prs(self, *prs):
        with open(self.prs, "w") as f:
            json.dump([{"headRefName": b, "state": s, "headRefOid": oid} for b, s, oid in prs], f)


class ListAndApply(TidyBase):
    def test_a_clean_merged_branch_and_worktree_are_listed_then_removed(self):
        self.branch("claude/a", merged=True)
        self.branch("claude/b", merged=True)
        wt = self.worktree("b", "claude/b")
        out = self.tidy()
        self.assertIn("branch claude/a: merged", out)
        self.assertIn(f"worktree {wt} (claude/b): merged", out)
        self.tidy("--apply")
        self.assertEqual(self.branches(), ["main"])
        self.assertFalse(os.path.exists(wt))

    def fresh_worktree(self, name):
        path = os.path.join(self.root, "worktrees", name)
        self.git("worktree", "add", "-q", "-b", name, path, "main")
        return path

    def assert_kept(self, path, branch):
        self.assertIn("Nothing to tidy", self.tidy())
        self.tidy("--apply")
        self.assertTrue(os.path.isdir(path))
        self.assertIn(branch, self.branches())

    def test_a_just_cut_worktree_and_its_branch_are_kept(self):
        self.assert_kept(self.fresh_worktree("fresh"), "fresh")

    def test_a_just_cut_worktree_brought_up_to_date_with_main_is_kept(self):
        merged, rebased = self.fresh_worktree("merged"), self.fresh_worktree("rebased")
        self.git("commit", "-q", "--allow-empty", "-m", "main moves on")
        self.git("push", "-q", "origin", "main")
        self.git("merge", "-q", "--ff-only", "main", cwd=merged)
        self.git("rebase", "-q", "main", cwd=rebased)
        self.assert_kept(merged, "merged")
        self.assertIn("rebased", self.branches())

    def test_a_just_cut_worktree_is_kept_when_git_keeps_no_reflog(self):
        self.git("config", "core.logAllRefUpdates", "false")
        self.assert_kept(self.fresh_worktree("fresh"), "fresh")

    def test_a_worktree_whose_commits_are_merged_is_removed_however_they_were_merged(self):
        for how in ("fast-forward", "merge commit", "squash"):
            with self.subTest(how=how):
                name = how.replace(" ", "-")
                wt = self.fresh_worktree(name)
                with open(os.path.join(wt, name), "w") as f:
                    f.write(how)
                self.git("add", name, cwd=wt)
                self.git("commit", "-q", "-m", how, cwd=wt)
                if how == "squash":
                    self.git("merge", "-q", "--squash", name)
                    self.git("commit", "-q", "-m", "squashed")
                    self.set_prs((name, "MERGED", self.git("rev-parse", name)))
                else:
                    self.git("merge", "-q", "--ff-only" if how == "fast-forward" else "--no-ff", name)
                self.git("push", "-q", "origin", "main")
                self.assertIn(f"worktree {wt} ({name})", self.tidy())
                self.tidy("--apply")
                self.assertFalse(os.path.exists(wt))
                self.assertNotIn(name, self.branches())

    def test_a_merged_branch_worked_on_elsewhere_is_removed_once_its_pr_says_so(self):
        head = self.branch("claude/a", merged=True, push=True)
        self.git("branch", "-D", "claude/a")
        wt = os.path.join(self.root, "worktrees", "a")
        self.git("worktree", "add", "-q", "-b", "claude/a", wt, "origin/claude/a")
        self.set_prs(("claude/a", "MERGED", head))
        self.assertIn(f"worktree {wt} (claude/a): PR merged", self.tidy())

    def test_a_dirty_worktree_and_its_branch_are_kept(self):
        self.branch("claude/b", merged=True)
        wt = self.worktree("b", "claude/b")
        with open(os.path.join(wt, "notes.txt"), "w") as f:
            f.write("unsaved")
        self.assertNotIn("claude/b", self.tidy())
        self.tidy("--apply")
        self.assertTrue(os.path.exists(os.path.join(wt, "notes.txt")))
        self.assertIn("claude/b", self.branches())

    def test_an_open_pr_branch_is_kept_even_when_git_says_merged(self):
        head = self.branch("claude/a", merged=True)
        self.set_prs(("claude/a", "OPEN", head))
        self.assertIn("Nothing to tidy", self.tidy())
        self.tidy("--apply")
        self.assertIn("claude/a", self.branches())

    def test_an_unmerged_branch_with_no_pr_is_kept(self):
        self.branch("claude/a", push=True)
        self.assertIn("Nothing to tidy", self.tidy())
        self.tidy("--apply")
        self.assertIn("claude/a", self.branches())

    def test_a_gone_upstream_is_listed_and_apply_fetches_to_find_it(self):
        self.branch("claude/a", push=True)
        self.delete_on_origin("claude/a")
        self.assertIn("Nothing to tidy", self.tidy())
        self.assertIn("deleted branch claude/a", self.tidy("--apply"))
        self.assertEqual(self.branches(), ["main"])

    def test_a_squash_merged_pr_is_listed_only_while_the_branch_head_matches(self):
        head = self.branch("claude/a", push=True)
        self.set_prs(("claude/a", "MERGED", head))
        self.assertIn("branch claude/a: PR merged", self.tidy())
        self.set_prs(("claude/a", "MERGED", "0" * 40))
        self.assertIn("Nothing to tidy", self.tidy())

    def test_without_gh_the_git_signals_still_decide(self):
        self.env["GH_FAIL"] = "1"
        self.branch("claude/a", merged=True)
        self.branch("claude/b", push=True)
        out = self.tidy()
        self.assertIn("branch claude/a: merged", out)
        self.assertNotIn("claude/b", out)

    def test_a_main_checkout_off_the_default_branch_is_switched_back(self):
        self.git("switch", "-q", "-c", "claude/x")
        with open(os.path.join(self.repo, "untracked.txt"), "w") as f:
            f.write("kept")
        self.assertIn("main checkout on claude/x", self.tidy())
        self.tidy("--apply")
        self.assertEqual(self.git("branch", "--show-current"), "main")
        self.assertTrue(os.path.exists(os.path.join(self.repo, "untracked.txt")))

    def test_a_main_checkout_with_local_edits_is_not_switched(self):
        with open(os.path.join(self.repo, "a.txt"), "w") as f:
            f.write("one")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "a")
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-q", "-c", "claude/x")
        with open(os.path.join(self.repo, "a.txt"), "w") as f:
            f.write("edited")
        self.assertIn("kept main checkout on claude/x", self.tidy("--apply"))
        self.assertEqual(self.git("branch", "--show-current"), "claude/x")
        with open(os.path.join(self.repo, "a.txt")) as f:
            self.assertEqual(f.read(), "edited")

    def test_a_worktree_on_main_gives_main_back_to_the_main_checkout(self):
        self.git("switch", "-q", "-c", "claude/x")
        wt = self.worktree("m", "main")
        self.assertIn(f"worktree {wt} (main)", self.tidy())
        self.tidy("--apply")
        self.assertFalse(os.path.exists(wt))
        self.assertEqual(self.git("branch", "--show-current"), "main")

    def test_a_clean_detached_worktree_whose_head_is_on_a_branch_is_listed_then_removed(self):
        self.branch("claude/b")
        wt = self.worktree("old", "claude/b")
        self.git("checkout", "-q", "--detach", cwd=wt)
        self.assertIn(f"worktree {wt} (detached): on branch claude/b", self.tidy())
        self.tidy("--apply")
        self.assertFalse(os.path.exists(wt))
        self.assertIn("claude/b", self.branches())

    def test_a_detached_worktree_whose_head_is_on_no_branch_is_kept(self):
        self.branch("claude/b")
        wt = self.worktree("old", "claude/b")
        self.git("checkout", "-q", "--detach", cwd=wt)
        self.git("commit", "-q", "--allow-empty", "-m", "only here", cwd=wt)
        self.assertNotIn(wt, self.tidy())

    def test_a_detached_worktree_in_the_middle_of_a_bisect_is_kept(self):
        self.branch("claude/b")
        wt = self.worktree("old", "claude/b")
        self.git("checkout", "-q", "--detach", cwd=wt)
        self.git("bisect", "start", cwd=wt)
        self.assertNotIn(wt, self.tidy())

    def test_a_dirty_detached_worktree_on_a_branch_is_kept(self):
        self.branch("claude/b")
        wt = self.worktree("old", "claude/b")
        self.git("checkout", "-q", "--detach", cwd=wt)
        with open(os.path.join(wt, "a.txt"), "w") as f:
            f.write("x")
        self.assertNotIn(wt, self.tidy())

    def test_a_prunable_worktree_is_pruned(self):
        self.branch("claude/a")
        wt = self.worktree("gone", "claude/a")
        subprocess.run(["rm", "-rf", wt], check=True)
        self.assertIn("prunable worktree", self.tidy())
        self.tidy("--apply")
        self.assertNotIn("gone", self.git("worktree", "list"))
        self.assertIn("claude/a", self.branches())

    def test_root_sweeps_repos_two_levels_deep_and_the_env_sets_the_default_root(self):
        other = self.new_repo("code/team/other")
        self.git("switch", "-q", "-c", "claude/x", cwd=other)
        self.branch("claude/a", merged=True)
        code = os.path.join(self.root, "code")
        out = self.tidy("--root", code, cwd=self.root)
        self.assertIn(self.repo, out)
        self.assertIn(other, out)
        self.env["JIG_CODE_ROOT"] = code
        self.assertIn(other, self.tidy(cwd=self.root))

    def test_a_master_repo_without_a_remote_uses_master(self):
        local = os.path.join(self.root, "local")
        self.git("init", "-q", "-b", "master", local, cwd=self.root)
        self.git("commit", "-q", "--allow-empty", "-m", "init", cwd=local)
        self.git("branch", "claude/done", cwd=local)
        out = self.tidy(local, cwd=self.root)
        self.assertIn("branch claude/done: merged", out)
        self.assertNotIn("main checkout", out)

    def test_a_repo_given_by_its_worktree_is_tidied_from_its_main_checkout(self):
        self.branch("claude/a", merged=True)
        self.branch("claude/b")
        wt = self.worktree("b", "claude/b")
        out = self.tidy(wt, cwd=self.root)
        self.assertIn(self.repo, out)
        self.assertIn("branch claude/a: merged", out)


class Remind(TidyBase):
    def remind(self, payload):
        return self.tidy("remind", stdin=payload, cwd=self.root)

    def test_silent_when_tidy(self):
        self.assertEqual(self.remind(json.dumps({"cwd": self.repo})), "")

    def test_names_what_is_stale_without_network(self):
        self.branch("claude/a", merged=True)
        self.branch("claude/b", push=True)
        self.delete_on_origin("claude/b")
        self.git("switch", "-q", "-c", "claude/x")
        context = json.loads(self.remind(json.dumps({"cwd": self.repo})))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("on claude/x, not main", context)
        self.assertIn("1 stale worktree(s)/branch(es)", context)
        self.assertIn("tidy.py --apply", context)
        self.assertFalse(os.path.exists(self.mark))
        self.assertIn("origin/claude/b", self.git("branch", "-r"))

    def test_never_fails(self):
        for payload in ("", "not json", json.dumps({"cwd": "/nowhere"}), json.dumps({"cwd": self.root})):
            self.assertEqual(self.remind(payload), "", payload)


if __name__ == "__main__":
    unittest.main()
