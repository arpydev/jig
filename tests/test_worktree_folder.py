"""Tests for where a run's worktrees go: one folder rule for `drive.py` and `jig claim`, and runs that predate it."""
import json
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_claim  # noqa: E402
import test_drive  # noqa: E402
import test_setup_workflow  # noqa: E402
import test_tidy  # noqa: E402

setUpModule, git = test_claim.setUpModule, test_drive.git
OLD = ".claude/worktrees"
TICKETS = [{"id": "docs/1", "title": "a", "touches": ["a"]}, {"id": "docs/2", "title": "b", "touches": ["b"]}]


class Folder(test_claim.ClaimRepo):
    def settings(self, **more):
        self.write(".claude/workflow.json", json.dumps(dict(test_drive.SETTINGS, **more)))

    def call(self, *command, cwd, home):
        r = subprocess.run(command, cwd=cwd, env=dict(test_drive.ENV, HOME=home), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def made_from(self, cwd, run, home):
        """The worktree folders `start`, `worktree` and `claim` make for a run, called from cwd."""
        tickets = self.write(f".claude/workflow-runs/{run}.json", json.dumps(TICKETS))
        self.call(sys.executable, test_drive.DRIVE, "start", run, "--tickets", tickets, "--base", "main",
                  *test_drive.jig_binary.FACTS, cwd=cwd, home=home)
        self.call(test_drive.BINARY, "claim", run, "docs/1", cwd=cwd, home=home)
        self.call(test_claim.BINARY, "claim", run, "docs/2", cwd=cwd, home=home)
        with open(os.path.join(self.runs, f"{run}-state.json")) as f:
            state = json.load(f)
        made = [state["worktree"], *(t["worktree"] for t in state["tickets"].values())]
        for path in made:
            self.assertTrue(os.path.isfile(os.path.join(path, ".git")), path)
        return made

    def test_every_command_uses_the_one_folder_from_a_main_and_a_linked_worktree(self):
        base = os.path.dirname(self.root)
        linked = os.path.join(base, "elsewhere", "linked")
        git("worktree", "add", "-q", "-b", "mine", linked, "main", cwd=self.root)
        cases = {"default": ({}, f"{base}/repo-worktrees"),
                 "empty": ({"worktreeFolder": ""}, f"{base}/repo-worktrees"),
                 "relative": ({"worktreeFolder": "trees/here"}, f"{base}/repo/trees/here"),
                 "absolute": ({"worktreeFolder": f"{base}/far"}, f"{base}/far"),
                 "home": ({"worktreeFolder": "~/trees"}, f"{base}/home/trees")}
        for name, (setting, folder) in cases.items():
            self.settings(**setting)
            for place, cwd in (("main", self.root), ("linked", linked)):
                with self.subTest(name, place=place):
                    run = f"{name}-{place}"
                    self.assertEqual(self.made_from(cwd, run, f"{base}/home"),
                                     [f"{folder}/{run}-{end}" for end in ("integration", "docs-1", "docs-2")])

    def test_settings_check_wants_a_folder_path(self):
        script = os.path.join(test_setup_workflow.SCRIPTS, "settings.py")
        for value, code in (("../trees", 0), ("~/trees", 0), ("~", 0), ("trees/~old", 0), (" ", 1), (5, 1),
                            ("~nobody/trees", 1), ("~nobody", 1)):
            with self.subTest(value):
                self.settings(worktreeFolder=value)
                r = subprocess.run([sys.executable, script, "check", "--repo", self.root], capture_output=True,
                                   text=True, env=test_drive.ENV)
                self.assertEqual((r.returncode, "worktreeFolder" in r.stdout), (code, bool(code)), r.stdout)
        self.settings(runData="~nobody/data")
        r = subprocess.run([sys.executable, script, "check", "--repo", self.root], capture_output=True, text=True,
                           env=test_drive.ENV)
        self.assertEqual((r.returncode, "runData" in r.stdout), (1, True), r.stdout)


class RetriedStart(test_claim.ClaimRepo):
    """A `start` that made the integration worktree, stopped on a failing base, and is run again."""

    def begin(self, **settings):
        self.write(".claude/workflow.json", json.dumps(dict(test_drive.SETTINGS, **settings)))
        return self.drive("start", "s1", "--tickets", self.tickets, "--base", "main")

    def stopped(self):
        self.write("broken", "x", commit=True)
        self.assertIn("the base fails its checks", self.begin(worktreeFolder=OLD).stderr)
        return os.path.join(self.root, OLD, "s1-integration")

    def test_it_goes_on_in_the_worktree_the_first_try_made_and_the_developer_fixed(self):
        old = self.stopped()
        git("rm", "-q", "broken", cwd=old)
        git("commit", "-qm", "fix the base", cwd=old)
        r = self.begin()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["worktree"], old)
        self.assertFalse(os.path.exists(self.worktrees))

    def test_when_that_worktrees_folder_was_deleted_git_says_how_to_clear_it(self):
        shutil.rmtree(self.stopped())
        self.assertIn("prune", self.begin().stderr)

    def test_a_worktree_the_run_did_not_make_is_never_taken_over(self):
        mine = os.path.join(os.path.dirname(self.root), "mine")
        git("worktree", "add", "-q", "-b", "claude/s1", mine, cwd=self.root)
        r = self.begin()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(mine, r.stderr)

    def test_another_branchs_worktree_is_not_reused(self):
        old = self.stopped()
        git("switch", "-q", "-c", "other", cwd=old)
        git("rm", "-q", "broken", cwd=self.root)
        git("commit", "-qm", "fix the base", cwd=self.root)
        git("branch", "-f", "claude/s1", "main", cwd=self.root)
        r = self.begin()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["worktree"], self.path("integration"))


class RunsAlreadyUnderWay(test_claim.ClaimRepo):
    """A run whose saved worktrees are in the old folder, continued under today's default."""

    def setUp(self):
        super().setUp()
        self.write(".gitignore", f"{OLD}/\n.claude/workflow-runs/\nsetup-ran\n", commit=True)
        self.start(worktreeFolder=OLD)
        self.old = [os.path.join(self.root, OLD, f"s1-{end}") for end in ("integration", "1")]

    def use_the_default(self):
        self.write(".claude/workflow.json", json.dumps(test_drive.SETTINGS), commit=True)

    def test_status_checks_merge_and_cleanup_keep_the_saved_paths(self):
        self.started_ticket("1")
        self.use_the_default()
        self.assertIn(f"(worktree {self.old[0]})", self.jig_ok("status", "s1", "--spec"))
        r = subprocess.run([test_claim.BINARY, "status", "s1"], cwd=self.root, capture_output=True, text=True)
        self.assertIn(f"(worktree {self.old[0]})", r.stdout, r.stderr)
        self.write("broken", "x", base=self.old[1])
        self.assertNotEqual(self.jig("checks", "s1", "1").returncode, 0)
        os.remove(os.path.join(self.old[1], "broken"))
        self.jig_ok("checks", "s1", "1")
        self.jig_ok("merge", "s1", "1", "--approved")
        self.assertTrue(os.path.exists(os.path.join(self.old[0], "src", "t1.py")))
        self.assertEqual([self.state()["worktree"], self.ticket()["worktree"]], self.old)
        self.ok("done", "s1", "grade")
        for path in self.old:
            os.remove(os.path.join(path, "setup-ran"))
        self.ok("cleanup", "s1")
        self.assertEqual([os.path.exists(path) for path in self.old], [False, False])
        self.assertFalse(os.path.exists(self.worktrees))

    def test_a_ticket_started_now_goes_to_the_new_folder(self):
        self.started_ticket("1")
        self.use_the_default()
        self.claimed("2")
        self.assertEqual([self.ticket("1")["worktree"], self.ticket("2")["worktree"]], [self.old[1], self.path("2")])

    def test_an_interrupted_claim_finishes_in_the_folder_it_recorded(self):
        self.edit_state(lambda s: s["tickets"]["1"].update(claim={
            "branch": "claude/s1-1", "worktree": self.old[1], "baseCommit": self.tip()}))
        git("worktree", "add", "-q", "-b", "claude/s1-1", self.old[1], "claude/s1", cwd=self.root)
        self.use_the_default()
        self.assertIn("reused the worktree", self.claimed("1"))
        self.assertEqual(self.ticket()["worktree"], self.old[1])


class Tidy(test_tidy.TidyBase):
    def test_a_stale_worktree_beside_the_repository_is_removed_and_an_active_one_kept(self):
        self.branch("claude/s1-1", merged=True)
        self.branch("claude/s1-2")
        folder = self.repo + "-worktrees"
        stale, active = (os.path.join(folder, name) for name in ("s1-1", "s1-2"))
        self.git("worktree", "add", "-q", stale, "claude/s1-1")
        self.git("worktree", "add", "-q", active, "claude/s1-2")
        for args in ([], ["--root", os.path.dirname(self.repo)]):
            out = self.tidy(*args)
            self.assertEqual(out.count(f"worktree {stale} (claude/s1-1): merged"), 1, out)
            self.assertNotIn(active, out)
        self.tidy("--apply")
        self.assertEqual((os.path.exists(stale), os.path.exists(active)), (False, True))


if __name__ == "__main__":
    unittest.main()
