import json
import os
import shutil
import subprocess
import unittest

from test_stage import GOOD_HANDOFF, StageBase, setUpModule  # noqa: F401


GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


class OwnerTest(StageBase):
    """The run state records which host owns the run and on which branch and worktree it builds."""

    CODEX = {"CODEX_THREAD_ID": "t1", "CLAUDECODE": None}

    def setUp(self):
        super().setUp()
        self.sess = "s1"
        self.env.update(GIT_ENV, JIG_OVERRIDES_LOG=os.path.join(self.root, "overrides.jsonl"))
        self.git("add", ".claude/workflow.json", cwd=self.root)
        self.git("commit", "-q", "-m", "init", cwd=self.root)
        self.wt1 = os.path.join(self.root, "wt1")
        self.git("worktree", "add", "-q", self.wt1, "-b", "7-run", cwd=self.root)

    def git(self, *args, cwd):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=self.env).stdout

    def at(self, repo, *args, session=None, env=None, expect=0):
        """Run stage.py with --repo <repo>; <env> adds variables, or removes those set to None."""
        e = dict(self.env)
        for k, v in (env or {}).items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        r = subprocess.run(self.command(args, repo, session or self.sess), cwd=repo, capture_output=True, text=True, env=e)
        if expect == 0:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        else:
            self.assertNotEqual(r.returncode, 0, r.stdout)
        return r.stdout + r.stderr

    def owner(self):
        return self.state()["owner"]

    def own_work_worktree(self, name, branch):
        """A linked worktree on a new branch that holds a commit of its own."""
        path = os.path.join(self.root, name)
        self.git("worktree", "add", "-q", path, "-b", branch, cwd=self.root)
        self.git("commit", "-q", "--allow-empty", "-m", "own work", cwd=path)
        return path

    def end_stage(self):
        state = self.state()
        state["ended_sessions"] = list(state["hosts"])
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(state, f)

    def fresh_worktree(self, name="wt2", branch="fresh", live=False):
        """What the app makes for a new session once the previous stage has ended: a linked worktree on a new
        branch with no commits of its own."""
        if not live:
            self.end_stage()
        path = os.path.join(self.root, name)
        self.git("worktree", "add", "-q", path, "-b", branch, cwd=self.root)
        return path

    def branches(self):
        return self.git("branch", "--format=%(refname:short)", cwd=self.root).split()

    def set_run_data(self, value):
        path = os.path.join(self.root, ".claude", "workflow.json")
        with open(path) as f:
            data = json.load(f)
        data["runData"] = value
        with open(path, "w") as f:
            json.dump(data, f)

    def deploy_handoff(self):
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is deploy"))

    def to_build(self, repo, **kw):
        """Grill and plan in session s1, then session b starts the build phase in <repo>."""
        self.at(repo, "start", "7", **kw)
        self.at(repo, "knowledge", "7", "src/", **kw)
        self.at(repo, "about", "7", "feature", "Greet by name", **kw)
        self.at(repo, "advance", "7", "plan", **kw)
        self.record()
        self.write_handoff(GOOD_HANDOFF)
        self.at(repo, "advance", "7", "build", **kw)
        self.sess = "b"
        self.at(repo, "start", "7", **kw)

    def to_plan(self, repo):
        self.at(repo, "start", "7")
        self.at(repo, "knowledge", "7", "src/")
        self.at(repo, "about", "7", "feature", "Greet by name")
        self.at(repo, "advance", "7", "plan")
        self.record()
        self.write_handoff(GOOD_HANDOFF)

    def review_handoff(self):
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is review"))

    def test_host_comes_from_the_environment(self):
        self.at(self.root, "start", "7")
        self.assertEqual(self.owner()["host"], "claude")
        self.assertEqual(self.state()["hosts"], {"s1": "claude"})
        self.at(self.root, "start", "8", env=self.CODEX)
        self.assertEqual(self.state("8")["owner"]["host"], "codex")

    def test_ambiguous_or_unknown_host_refuses_and_names_the_flag(self):
        self.assertIn("--host", self.at(self.root, "start", "7", env={"CODEX_THREAD_ID": "t1"}, expect=1))
        self.assertIn("--host", self.at(self.root, "start", "7", env={"CLAUDECODE": None}, expect=1))
        self.at(self.root, "start", "7", "--host", "codex", env={"CLAUDECODE": None})
        self.assertEqual(self.owner()["host"], "codex")

    def test_a_run_with_no_owner_is_claimed_silently(self):
        self.at(self.root, "start", "7")
        state = self.state()
        del state["owner"], state["hosts"]
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(state, f)
        out = self.at(self.root, "start", "7", session="s2", env=self.CODEX)
        self.assertEqual(self.owner()["host"], "codex")
        self.assertNotIn("take", out.lower())
        self.assertEqual(self.state()["handovers"], [])

    def test_the_first_start_in_a_worktree_records_branch_and_worktree(self):
        self.at(self.root, "start", "7")
        self.assertEqual((self.owner()["branch"], self.owner()["worktree"]), (None, None))
        self.at(self.wt1, "start", "7")
        self.assertEqual((self.owner()["branch"], self.owner()["worktree"]), ("7-run", os.path.realpath(self.wt1)))

    def test_start_from_another_worktree_refuses_and_names_the_recorded_one(self):
        self.at(self.wt1, "start", "7")
        wt2 = self.own_work_worktree("wt2", "other")
        err = self.at(wt2, "start", "7", session="s2", expect=1)
        self.assertIn(os.path.realpath(self.wt1), err)
        self.assertIn("7-run", err)

    def test_the_named_next_host_may_record_its_own_worktree_on_the_same_branch(self):
        self.to_plan(self.wt1)
        out = self.at(self.wt1, "advance", "7", "build", "--to", "codex")
        self.assertIn("codex", out)
        self.assertIn("7-run", out)
        self.assertIn(os.path.realpath(self.wt1), out)
        self.git("worktree", "remove", "--force", self.wt1, cwd=self.root)
        wt2 = os.path.join(self.root, "wt2")
        self.git("worktree", "add", "-q", wt2, "7-run", cwd=self.root)
        self.at(wt2, "start", "7", session="s2", env=self.CODEX)
        self.assertEqual((self.owner()["host"], self.owner()["worktree"]), ("codex", os.path.realpath(wt2)))
        self.assertEqual(self.state()["hosts"]["s2"], "codex")
        self.assertEqual(self.state()["handovers"][-1]["to"], "codex")

    def test_a_host_that_is_not_owner_or_next_host_needs_take(self):
        self.at(self.root, "start", "7")
        err = self.at(self.root, "start", "7", session="s2", env=self.CODEX, expect=1)
        self.assertIn("--take", err)
        self.at(self.root, "start", "7", "--take", "claude hit its limit", session="s2", env=self.CODEX)
        self.assertEqual(self.owner()["host"], "codex")
        self.assertEqual(self.state()["handovers"][-1]["reason"], "claude hit its limit")
        with open(os.path.join(self.root, "overrides.jsonl")) as f:
            entry = json.loads(f.readline())
        self.assertEqual((entry["guard"], entry["rule"], entry["reason"]), ("stage.py", "take-run", "claude hit its limit"))

    def test_stage_end_refuses_while_the_recorded_worktree_is_dirty(self):
        self.to_build(self.wt1)
        self.deploy_handoff()
        with open(os.path.join(self.wt1, "new.txt"), "w") as f:
            f.write("x")
        err = self.at(self.wt1, "advance", "7", "deploy", "--skip-diagram", "n/a", expect=1)
        self.assertIn("new.txt", err)
        self.assertEqual(self.state()["phase"], "build")

    def test_reopen_refuses_while_the_recorded_worktree_is_dirty(self):
        self.to_build(self.wt1)
        with open(os.path.join(self.wt1, "new.txt"), "w") as f:
            f.write("x")
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is plan"))
        self.assertIn("new.txt", self.at(self.wt1, "reopen", "7", "plan", expect=1))

    def test_a_run_with_no_recorded_worktree_skips_the_uncommitted_check(self):
        self.to_build(self.root)
        self.deploy_handoff()
        self.at(self.root, "advance", "7", "deploy", "--skip-diagram", "n/a")

    def test_advance_to_names_the_next_host_and_defaults_to_the_owner(self):
        self.to_plan(self.wt1)
        self.at(self.wt1, "advance", "7", "build", "--to", "codex")
        self.assertEqual(self.state()["next_host"], "codex")
        self.assertEqual(self.state()["handovers"][-1]["to"], "codex")

    def test_a_codex_run_hands_over_to_claude_at_review(self):
        self.to_build(self.wt1, env=self.CODEX)
        self.review_handoff()
        out = self.at(self.wt1, "advance", "7", "review", "--skip-diagram", "n/a", env=self.CODEX)
        self.assertEqual(self.state()["next_host"], "claude")
        self.assertIn("#68", out)

    def test_codex_start_at_review_or_later_refuses_even_with_take(self):
        self.to_build(self.wt1)
        self.review_handoff()
        self.at(self.wt1, "advance", "7", "review", "--skip-diagram", "n/a")
        self.assertIn("#68", self.at(self.wt1, "start", "7", session="s2", env=self.CODEX, expect=1))
        self.assertIn("#68", self.at(self.wt1, "start", "7", "--take", "x", session="s2", env=self.CODEX, expect=1))

    def test_start_from_the_main_checkout_refuses_once_a_worktree_is_recorded(self):
        self.at(self.wt1, "start", "7")
        err = self.at(self.root, "start", "7", session="s2", expect=1)
        self.assertIn(os.path.realpath(self.wt1), err)

    def test_advance_from_the_main_checkout_refuses_once_a_worktree_is_recorded(self):
        self.to_build(self.wt1)
        self.deploy_handoff()
        self.assertIn(os.path.realpath(self.wt1), self.at(self.root, "advance", "7", "deploy", expect=1))
        self.assertEqual(self.state()["phase"], "build")

    def test_advance_from_another_worktree_refuses_and_names_the_recorded_one(self):
        self.to_build(self.wt1)
        self.deploy_handoff()
        wt2 = self.own_work_worktree("wt2", "other")
        self.assertIn(f"in {os.path.realpath(self.wt1)}, and this is {os.path.realpath(wt2)} (other)",
                      self.at(wt2, "advance", "7", "deploy", "--skip-diagram", "n/a", expect=1))
        self.assertEqual(self.state()["phase"], "build")

    def test_the_old_owner_cannot_start_after_the_run_names_another_next_host(self):
        self.to_plan(self.wt1)
        self.at(self.wt1, "advance", "7", "build", "--to", "codex")
        err = self.at(self.wt1, "start", "7", session="s2", expect=1)
        self.assertIn("--take", err)
        self.assertIn("codex", err)
        self.at(self.wt1, "start", "7", "--take", "x", session="s2")
        self.assertEqual(self.state()["next_host"], "claude")

    def test_a_codex_session_cannot_stay_on_past_verify(self):
        self.to_build(self.wt1, env=self.CODEX)
        self.at(self.wt1, "stay", "7", env=self.CODEX)
        self.review_handoff()
        err = self.at(self.wt1, "advance", "7", "review", "--skip-diagram", "n/a", env=self.CODEX, expect=1)
        self.assertIn("#68", err)
        self.assertEqual(self.state()["phase"], "build")

    def test_a_take_start_may_record_its_own_worktree_and_logs_only_when_it_succeeds(self):
        self.to_build(self.wt1)
        wt2 = os.path.join(self.root, "wt2")
        self.git("worktree", "remove", "--force", self.wt1, cwd=self.root)
        self.git("worktree", "add", "-q", wt2, "7-run", cwd=self.root)
        self.at(wt2, "start", "7", "--take", "x", session="s2", env=self.CODEX)
        self.assertEqual((self.owner()["host"], self.owner()["worktree"]), ("codex", os.path.realpath(wt2)))
        self.assertIn("take-run", open(self.env["JIG_OVERRIDES_LOG"]).read())

    def test_a_refused_take_start_is_not_logged(self):
        self.at(self.wt1, "start", "7")
        wt2 = self.own_work_worktree("wt2", "other")
        self.at(wt2, "start", "7", "--take", "x", session="s2", env=self.CODEX, expect=1)
        self.assertFalse(os.path.exists(self.env["JIG_OVERRIDES_LOG"]))

    def test_to_refuses_when_the_advance_stays_in_the_same_session(self):
        self.at(self.wt1, "start", "7")
        self.at(self.wt1, "knowledge", "7", "src/")
        self.at(self.wt1, "about", "7", "chore", "Name the host")
        err = self.at(self.wt1, "advance", "7", "plan", "--to", "codex", expect=1)
        self.assertIn("--to", err)
        self.assertEqual(self.state()["phase"], "grill")

    def test_the_brief_names_next_host_branch_and_worktree_and_still_starts_the_run(self):
        self.to_build(self.wt1)
        self.write_handoff(GOOD_HANDOFF)
        out = self.at(self.wt1, "check", "7")
        self.assertIn("stage.py start 7", out)
        self.assertIn("7-run", out)
        self.assertIn(os.path.realpath(self.wt1), out)
        self.assertIn("claude", out)

    def test_a_session_new_to_the_run_adopts_it_into_its_own_fresh_worktree(self):
        self.to_build(self.wt1)
        wt2 = self.fresh_worktree()
        out = self.at(wt2, "start", "7", session="s2")
        self.assertEqual((self.owner()["branch"], self.owner()["worktree"]), ("7-run", os.path.realpath(wt2)))
        self.assertEqual(self.git("branch", "--show-current", cwd=wt2).strip(), "7-run")
        self.assertEqual(self.git("branch", "--show-current", cwd=self.wt1).strip(), "")
        self.assertNotIn("fresh", self.branches())
        self.assertIn(os.path.realpath(wt2), out)

    def test_adopt_refuses_while_the_old_worktree_has_uncommitted_changes(self):
        self.to_build(self.wt1)
        with open(os.path.join(self.wt1, "new.txt"), "w") as f:
            f.write("x")
        wt2 = self.fresh_worktree()
        err = self.at(wt2, "start", "7", session="s2", expect=1)
        self.assertIn("new.txt", err)
        self.assertEqual(self.owner()["worktree"], os.path.realpath(self.wt1))
        self.assertIn("fresh", self.branches())

    def test_adopt_refuses_when_the_new_branch_has_its_own_commits_and_keeps_it(self):
        self.to_build(self.wt1)
        wt2 = self.own_work_worktree("wt2", "other")
        self.at(wt2, "start", "7", session="s2", expect=1)
        self.assertIn("other", self.branches())
        self.assertEqual(self.owner()["worktree"], os.path.realpath(self.wt1))

    def test_adopt_refuses_while_the_previous_session_has_not_ended(self):
        self.to_build(self.wt1)
        wt2 = self.fresh_worktree(live=True)
        err = self.at(wt2, "start", "7", session="s2", expect=1)
        self.assertIn("hasn't ended", err)
        self.assertEqual(self.git("branch", "--show-current", cwd=self.wt1).strip(), "7-run")
        self.assertEqual(self.owner()["worktree"], os.path.realpath(self.wt1))

    def test_adopt_works_when_the_default_branch_is_not_main_or_master(self):
        self.git("branch", "-m", "trunk", cwd=self.root)
        self.git("update-ref", "refs/remotes/origin/trunk", "trunk", cwd=self.root)
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk", cwd=self.root)
        self.to_build(self.wt1)
        self.git("commit", "-q", "--allow-empty", "-m", "newer", cwd=self.root)
        wt2 = self.fresh_worktree()
        self.at(wt2, "start", "7", session="s2")
        self.assertEqual(self.git("branch", "--show-current", cwd=wt2).strip(), "7-run")
        self.assertNotIn("fresh", self.branches())

    def test_adopt_refuses_when_the_new_worktree_is_dirty(self):
        self.to_build(self.wt1)
        wt2 = self.fresh_worktree()
        with open(os.path.join(wt2, "mine.txt"), "w") as f:
            f.write("x")
        self.assertIn("mine.txt", self.at(wt2, "start", "7", session="s2", expect=1))
        self.assertEqual(self.owner()["worktree"], os.path.realpath(self.wt1))

    def test_adopt_works_when_the_old_worktree_is_gone(self):
        self.to_build(self.wt1)
        shutil.rmtree(self.wt1)
        wt2 = self.fresh_worktree()
        self.at(wt2, "start", "7", session="s2")
        self.assertEqual(self.owner()["worktree"], os.path.realpath(wt2))
        self.assertEqual(self.git("branch", "--show-current", cwd=wt2).strip(), "7-run")

    def test_a_later_start_from_a_session_already_in_the_run_does_not_adopt(self):
        self.to_build(self.wt1)
        self.at(self.wt1, "start", "7", session="s2")
        wt2 = self.fresh_worktree()
        self.at(wt2, "start", "7", session="s2", expect=1)
        self.assertEqual(self.owner()["worktree"], os.path.realpath(self.wt1))
        self.assertIn("fresh", self.branches())

    def test_a_start_in_the_main_checkout_still_refuses_after_adopt(self):
        self.to_build(self.wt1)
        wt2 = self.fresh_worktree()
        self.at(wt2, "start", "7", session="s2")
        self.at(self.root, "start", "7", session="s3", expect=1)

    def test_the_brief_asks_for_a_new_app_worktree_and_not_the_old_one(self):
        self.to_build(self.wt1)
        self.write_handoff(GOOD_HANDOFF)
        out = self.at(self.wt1, "check", "7")
        self.assertIn("new app worktree", out)
        self.assertNotIn(f"from {os.path.realpath(self.wt1)}", out)

    def test_advance_names_the_stage_model_and_never_use_worktree_false(self):
        self.to_build(self.wt1)
        self.review_handoff()
        out = self.at(self.wt1, "advance", "7", "review", "--skip-diagram", "n/a")
        self.assertIn("context: fresh, model: opus", out)
        self.assertNotIn("use_worktree", out)
        self.assertNotIn("cwd", out)
        self.at(self.wt1, "start", "7", session="c")
        self.deploy_handoff()
        out = self.at(self.wt1, "advance", "7", "deploy", "--skip-diagram", "n/a", session="c")
        self.assertIn("context: fresh, model: opus", out)

    def test_a_codex_host_prints_no_session_args(self):
        self.to_build(self.wt1, env=self.CODEX)
        self.write_handoff(GOOD_HANDOFF)
        self.assertNotIn("context: fresh", self.at(self.wt1, "check", "7", env=self.CODEX))

    def test_start_refuses_run_data_inside_a_checkouts_dot_claude(self):
        for bad in (".claude/workflow-runs", ".claude"):
            self.set_run_data(bad)
            self.assertIn("~/.jig/runs/", self.at(self.root, "start", "7", expect=1))
        self.set_run_data("outside-runs")
        self.at(self.root, "start", "7")

    def test_loop_backs_are_not_checked(self):
        self.to_build(self.wt1)
        with open(os.path.join(self.wt1, "new.txt"), "w") as f:
            f.write("x")
        self.at(self.wt1, "advance", "7", "plan")


if __name__ == "__main__":
    unittest.main()
