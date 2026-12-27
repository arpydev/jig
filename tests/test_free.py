"""A session frees its ticket run mid-stage (`jig free`), so a new session adopts it with nothing typed."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import jig_binary
import test_stage_owner as owners
from test_stage import CORE, GOOD_HANDOFF, StageBase, setUpModule  # noqa: F401

sys.path.insert(0, os.path.join(CORE, "skills", "retro", "scripts"))
import stage_stats  # noqa: E402

HOOKS = os.path.join(CORE, "hooks")
WAITING = {"phase": "deploy", "status": "waiting"}


class Free(StageBase):
    """Session b builds in wt1; session c is in its own fresh worktree."""

    git, at, owner, to_build, end_stage, fresh_worktree, branches = (
        getattr(owners.OwnerTest, name)
        for name in ("git", "at", "owner", "to_build", "end_stage", "fresh_worktree", "branches"))

    def setUp(self):
        super().setUp()
        self.sess = "s1"
        self.env.update(owners.GIT_ENV)
        self.git("add", ".claude/workflow.json", cwd=self.root)
        self.git("commit", "-q", "-m", "init", cwd=self.root)
        self.wt1 = os.path.join(self.root, "wt1")
        self.git("worktree", "add", "-q", self.wt1, "-b", "7-run", cwd=self.root)
        self.to_build(self.wt1)
        self.wt2 = self.fresh_worktree(live=True)
        self.record("b")
        self.write_handoff(GOOD_HANDOFF)

    def free(self, session="b", expect=0, folder=None):
        r = subprocess.run(jig_binary.as_session(["free", "7"], session), cwd=folder or self.wt1, env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode == 0, expect == 0, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def guarded(self, session, tool, folder=None, **tool_input):
        argv, env = jig_binary.guard(HOOKS, "stage-guard", self.env)
        event = dict(hook_event_name="PreToolUse", tool_name=tool, tool_input=tool_input, session_id=session,
                     cwd=folder or self.wt1)
        r = subprocess.run(argv, input=json.dumps(event), capture_output=True, text=True, check=True, env=env)
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if r.stdout else None

    def set_state(self, **changes):
        state = {**self.state(), **changes}
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(state, f)

    def bare_folder(self):
        """A repository with no Jig settings."""
        path = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, path)
        subprocess.run(["git", "init", "-q", path], check=True)
        return path

    def launched(self, **record):
        folder = os.path.join(os.path.dirname(self.runs), "launches")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "one.json"), "w") as f:
            json.dump({"id": "one", "session": "b", "role": "build", "mode": "terminal", **record}, f)

    def test_a_worktree_the_run_never_recorded_is_still_checked(self):
        self.set_state(owner={**self.owner(), "worktree": None})
        with open(os.path.join(self.wt1, "new.txt"), "w") as f:
            f.write("x")
        self.assertIn("new.txt", self.free(expect=1))
        self.assertNotIn("freed", self.state())

    def test_a_freed_session_passes_no_answer_on(self):
        self.free()
        self.assertIsNone(self.guarded("b", "Bash", command="jig implement --host claude 7"))
        for command in ("jig implement 7 --approved deploy", "jig implement 7 --say yes"):
            self.assertIn("freed", self.guarded("b", "Bash", command=command) or "", command)
        self.assertIn("pull request", self.guarded("b", "Bash", command="git push"))

    def test_the_holder_is_not_named_from_a_folder_without_settings(self):
        command = f"cd {self.wt1} && JIG_SESSION_ID=b jig free 7"
        said = self.guarded("c", "Bash", folder=self.bare_folder(), command=command)
        self.assertIn("its own", said or "")

    def test_a_command_that_only_mentions_the_session_variable_runs(self):
        for command in ("grep -n JIG_SESSION_ID /x/jig/src/policy/free.rs",
                        "git -C /x/jig log --grep 'jig free' --grep JIG_SESSION_ID"):
            self.assertIsNone(self.guarded("b", "Bash", command=command), command)

    def test_only_a_launch_of_this_run_by_jig_stops_a_freed_session_starting_the_next(self):
        self.free()
        implement = {"command": "jig implement 7"}
        for record in ({"run": "8", "status": "launched"}, {"run": "7", "status": "joined"},
                       {"run": "7", "status": "ended"}, {"run": "7", "status": "failed"}):
            self.launched(**record)
            self.assertIsNone(self.guarded("b", "Bash", **implement), record)
        self.launched(run="7", status="launched")
        self.assertIn("freed", self.guarded("b", "Bash", **implement) or "")

    def test_a_freed_session_the_run_is_not_joined_to_is_still_held(self):
        self.set_state(freed=["never-joined"])
        self.assertIn("freed", self.guarded("never-joined", "Bash", command="git push") or "")

    def test_a_run_with_no_recorded_worktree_is_not_freed_from_a_dirty_main_checkout(self):
        self.set_state(owner={**self.owner(), "worktree": None})
        with open(os.path.join(self.root, "new.txt"), "w") as f:
            f.write("x")
        self.assertIn("new.txt", self.free(folder=self.root, expect=1))
        self.assertNotIn("freed", self.state())

    def test_the_retro_frees_from_the_main_checkout(self):
        self.set_state(phase="retro")
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is retro"))
        self.free(folder=self.root)
        self.assertEqual(self.state()["freed"], ["b"])

    def test_it_tries_to_save_the_stats_and_says_when_it_cannot(self):
        self.assertIn("saved no stats", self.free())

    def test_it_tells_a_session_jig_opened_to_end_its_turn(self):
        self.assertIn("If `jig` opened this session, end the turn", self.free())

    def test_a_freed_session_is_held_in_a_folder_without_settings(self):
        self.free()
        said = self.guarded("b", "Bash", folder=self.bare_folder(), command="git commit -m x")
        self.assertIn("freed", said or "")

    def test_it_records_the_handoff_it_was_written_with(self):
        self.free()
        written = os.path.getmtime(os.path.join(self.runs, "7-handoff.md"))
        self.assertAlmostEqual(self.state()["handoff_time"], written, places=3)

    def test_a_finished_run_or_an_ended_stage_has_no_hold_to_free(self):
        state = self.state()
        self.set_state(finished="2026-01-01")
        self.assertIn("is finished", self.free(expect=1))
        self.set_state(finished=None, ended_sessions=[*state["ended_sessions"], "b"])
        self.assertIn("doesn't hold", self.free(expect=1))

    def test_a_stage_py_save_that_overlaps_it_saves_nothing(self):
        read_before = self.state()
        self.free()
        after = self.state()
        with self.assertRaises(SystemExit):
            stage_stats.keep_stats(os.path.join(self.runs, "7-implement.json"), read_before, "b")
        self.assertEqual(self.state(), after)

    def test_it_moves_nothing_and_is_no_yes(self):
        self.set_state(checkpoint=WAITING)
        before = self.state()
        out = self.free()
        self.assertIn("stage.py start 7", out)
        state = self.state()
        for key in ("phase", "stage", "checkpoint"):
            self.assertEqual(state[key], before[key], key)
        self.assertIn("b", state["ended_sessions"])
        self.assertEqual(state["freed"], ["b"])

    def test_a_new_session_adopts_it_with_nothing_typed_and_sees_what_is_done(self):
        self.free()
        out = self.at(self.wt2, "start", "7", session="c")
        self.assertIn("Domain layer: `make test` passes", out)
        self.assertEqual(self.owner()["worktree"], os.path.realpath(self.wt2))
        self.assertNotIn("taken_over", self.state())

    def test_without_it_a_second_session_is_refused_and_told_to_free(self):
        out = self.at(self.wt2, "start", "7", session="c", expect=1)
        self.assertIn("hasn't ended", out)
        self.assertIn("jig free 7", out)

    def test_a_freed_session_only_hands_over_even_if_it_was_told_to_stay(self):
        self.at(self.wt1, "stay", "7", session="b")
        self.free()
        self.assertNotIn("b", self.state()["stay"])
        handoff = os.path.join(self.runs, "7-handoff.md")
        allowed = [("Read", {"file_path": handoff}), ("Write", {"file_path": handoff}),
                   ("Edit", {"file_path": os.path.join(self.runs, "7.md")}),
                   *(("Bash", {"command": c}) for c in ("~/.jig/bin/jig advance 7 --check", "jig implement 7"))]
        stage = "python3 ~/.claude/skills/implement/scripts/stage.py"
        refused = [("Edit", {"file_path": os.path.join(self.wt1, "a.py")}), ("Read", {"file_path": self.wt1}),
                   *(("Bash", {"command": c}) for c in (
                       f"{stage} stay 7", f"{stage} done 7 x", "jig advance 7 deploy --approved", "jig triage 7",
                       "jig implement 8", "git push", "gh pr create", "git commit -m x"))]
        for tool, given in allowed:
            self.assertIsNone(self.guarded("b", tool, **given), f"{tool} {given}")
        for tool, given in refused:
            self.assertIn("freed", self.guarded("b", tool, **given) or "", f"{tool} {given}")

    def test_no_stay_or_change_brings_a_freed_session_back_with_the_hooks_off(self):
        self.free()
        before = self.state()
        self.assertIn("freed", self.at(self.wt1, "stay", "7", session="b", expect=1))
        self.at(self.wt1, "done", "7", "x", session="b", expect=1)
        self.free(expect=1)
        self.assertEqual(self.state(), before)

    def test_only_the_holder_can_free_its_own_hold(self):
        before = self.state()
        self.assertIn("doesn't hold", self.free("stranger", expect=1))
        self.assertEqual(self.state(), before)
        for command in ("JIG_SESSION_ID=b jig free 7", "env CLAUDE_CODE_SESSION_ID=b ~/.jig/bin/jig free 7"):
            self.assertIn("its own", self.guarded("c", "Bash", command=command) or "", command)
        self.assertIsNone(self.guarded("b", "Bash", command="~/.jig/bin/jig free 7"))

    def test_uncommitted_changes_refuse(self):
        with open(os.path.join(self.wt1, "new.txt"), "w") as f:
            f.write("x")
        before = self.state()
        self.assertIn("new.txt", self.free(expect=1))
        self.assertEqual(self.state(), before)

    def test_a_handoff_not_updated_for_this_stage_refuses(self):
        self.set_state(handoff_time=os.path.getmtime(os.path.join(self.runs, "7-handoff.md")))
        before = self.state()
        self.assertIn("last stage's handoff", self.free(expect=1))
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is deploy"))
        os.utime(os.path.join(self.runs, "7-handoff.md"), (before["handoff_time"] + 5,) * 2)
        self.assertIn("next is build", self.free(expect=1))
        os.remove(os.path.join(self.runs, "7-handoff.md"))
        self.free(expect=1)
        self.assertEqual(self.state(), before)


if __name__ == "__main__":
    unittest.main()
