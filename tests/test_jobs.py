import json
import os
import subprocess
import sys
import tempfile
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOBS = os.path.join(CORE, "hooks", "jobs.py")
GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


class Jobs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.env = dict(os.environ, JIG_RUNS_ROOT=os.path.join(self.root, "runs"), **GIT_ENV)

    def tearDown(self):
        self.tmp.cleanup()

    def jobs(self, *args, stdin=None):
        return subprocess.run([sys.executable, "-I", JOBS, *args, *([] if stdin is not None else ["--repo", self.root])],
                              capture_output=True, text=True, env=self.env, input=stdin, cwd=self.root)

    def ok(self, *args):
        r = self.jobs(*args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def git(self, *args, cwd):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env=self.env)

    def repo_with_branch(self, merged):
        repo = os.path.join(self.root, "repo")
        os.makedirs(repo)
        self.git("init", "-q", "-b", "main", cwd=repo)
        self.git("commit", "-q", "--allow-empty", "-m", "init", cwd=repo)
        self.git("checkout", "-q", "-b", "claude/x", cwd=repo)
        self.git("commit", "-q", "--allow-empty", "-m", "work", cwd=repo)
        self.git("checkout", "-q", "main", cwd=repo)
        if merged:
            self.git("merge", "-q", "--ff-only", "claude/x", cwd=repo)
        return repo

    def test_add_update_list_and_done_keep_one_table(self):
        self.ok("add", "Land the audit", "--next", "merge the PR", "--where", "/r:claude/a", "--cut", "the old note")
        self.assertIn("already a job", self.jobs("add", "Land the audit", "--next", "x").stderr)
        self.assertIn("needs --next", self.jobs("add", "Other").stderr)
        self.ok("update", "Land the audit", "--state", "PR open | waiting")
        out = self.ok("list")
        self.assertIn("1 unfinished job(s)", out)
        self.assertIn("Land the audit: PR open / waiting at /r:claude/a; next: merge the PR", out)
        self.assertIn("Cut this prose now: the old note", self.ok("done", "Land the audit"))
        self.assertIn("No unfinished jobs.", self.ok("list"))
        self.assertIn("no job named", self.jobs("done", "Land the audit").stderr)

    def test_check_flags_a_merged_branch_and_a_stale_row(self):
        repo = self.repo_with_branch(merged=True)
        self.ok("add", "Merged one", "--next", "close", "--where", f"{repo}:claude/x", "--cut", "a paragraph")
        with open(os.path.join(self.root, "runs", "jobs.md"), "a") as f:
            f.write("| Old one | | chase | | 2020-01-01 | 2020-01-01 | |\n")
        out = self.ok("check")
        self.assertIn("'Merged one': its branch has merged", out)
        self.assertIn("cut this prose now: a paragraph", out)
        self.assertRegex(out, r"'Old one': untouched for \d+ days")

    def test_an_open_branch_is_not_flagged(self):
        repo = self.repo_with_branch(merged=False)
        self.ok("add", "Open one", "--next", "review", "--where", f"{repo}:claude/x")
        self.assertNotIn("To close or chase", self.ok("check"))

    def test_unfinished_implement_runs_show_without_being_copied(self):
        runs = os.path.join(self.root, "runs", "proj", "runs")
        os.makedirs(runs)
        for name, state in (("T-1", {"run": "T-1", "phase": "review"}), ("T-2", {"run": "T-2", "finished": "2026-01-01"})):
            with open(os.path.join(runs, f"{name}-implement.json"), "w") as f:
                json.dump(state, f)
        out = self.ok("list")
        self.assertIn("run T-1 at its review phase", out)
        self.assertNotIn("T-2", out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "runs", "jobs.md")))

    def test_runs_show_their_owner_and_branch(self):
        runs = os.path.join(self.root, "runs", "proj", "runs")
        os.makedirs(runs)
        states = {"T-1": {"run": "T-1", "phase": "build",
                          "owner": {"host": "codex", "branch": "t1-x", "worktree": "/w/t1"}},
                  "T-2": {"run": "T-2", "phase": "plan", "owner": {"host": "claude", "branch": None, "worktree": None}}}
        for name, state in states.items():
            with open(os.path.join(runs, f"{name}-implement.json"), "w") as f:
                json.dump(state, f)
        out = self.ok("list")
        self.assertIn("run T-1 at its build phase, owner codex on t1-x (/w/t1)", out)
        self.assertIn("run T-2 at its plan phase, owner claude on main checkout", out)
        self.assertEqual(self.jobs("remind", stdin="").returncode, 0)

    def test_remind_prints_session_context_and_never_fails(self):
        self.assertEqual(self.jobs("remind", stdin="").stdout, "", "nothing to remind, nothing printed")
        self.ok("add", "Land the audit", "--next", "merge the PR")
        r = self.jobs("remind", stdin=json.dumps({"cwd": self.root}))
        ctx = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual(ctx["hookEventName"], "SessionStart")
        self.assertIn("Land the audit", ctx["additionalContext"])
        self.assertEqual(self.jobs("remind", stdin="not json").returncode, 0)

    def test_the_hook_is_registered(self):
        with open(os.path.join(CORE, "hooks", "hooks.json")) as f:
            hooks = json.load(f)
        self.assertIn("jobs.py", hooks["files"])
        self.assertIn({"event": "SessionStart", "command": "python3 -I {hooks}/jobs.py remind", "timeout": 15},
                      hooks["entries"])


if __name__ == "__main__":
    unittest.main()
