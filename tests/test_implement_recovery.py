"""Tests for a `jig implement` run that was cut off: started again, it asks once, opens no second session for a stage,
repeats nothing that went out and loses no result."""
import os
import signal
import subprocess
import unittest

from fake_host import BINARY, build
from jig_binary import unread
from ticket_project import LIVE, Tickets


def setUpModule():
    build()


class CutOff(Tickets):
    def killed(self, *args, **env):
        """Kill jig and the background stage it started, part-way through its turn; returns that call."""
        before = len(self.calls())
        process = subprocess.Popen([BINARY, "implement", *args], cwd=self.root, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env={**self.env, "CLAUDE_CODE_SESSION_ID": LIVE, "FAKE_HANG": "1", **env})
        self.wait_for(lambda: len(self.calls()) > before
                      and self.calls()[-1]["pid"] in [r["pid"] for r in self.records()])
        process.kill()
        process.wait()
        self.kill_host()
        return self.calls()[-1]

    def stages(self):
        return [r for r in self.records() if r["mode"] == "background"]


class InATerminal(CutOff):
    def test_a_stage_killed_while_its_yes_was_awaited_is_reopened_and_asks_once(self):
        process, _ = self.open_terminal("implement", "--host", "claude", "7", FAKE_HANG_AT="build")
        self.wait_for(lambda: os.path.exists(self.run_file("7-implement.json"))
                      and self.state().get("checkpoint", {}).get("phase") == "build")
        process.kill()
        process.wait()
        self.kill_host()
        first = self.calls()[-1]["session"]
        self.assertEqual((self.state()["phase"], self.state()["checkpoint"]["status"]), ("plan", "waiting"))
        code, shown = self.terminal("implement", "7", FAKE_NO="review")
        again = self.calls()[1]
        self.assertEqual((again["session"], self.flag(again, "--resume")), (first, first), shown)
        self.assertEqual(again["prompt"].count("build phase waits for my yes"), 1)
        self.assertEqual(self.state()["phase"], "build")
        self.assertEqual(len(self.state()["sessions"]), 2)

    def test_a_stage_whose_session_was_taken_over_opens_no_second_one(self):
        code, shown = self.terminal("implement", "--host", "claude", "7", FAKE_TAKEN="build")
        self.assertNotEqual(code, 0, shown)
        self.assertIn("took over", shown)
        self.assertEqual(len(self.calls()), 2, shown)

    def test_another_runs_later_stage_does_not_hide_a_takeover(self):
        code, shown = self.terminal("implement", "--host", "claude", "7", FAKE_TAKEN="build", FAKE_LATER="1")
        self.assertIn("took over", shown)
        self.assertNotEqual(code, 0, shown)
        self.assertEqual(len(self.calls()), 2, shown)

    def test_a_stage_that_took_over_a_stopped_session_still_opens_the_next(self):
        code, shown = self.terminal("implement", "--host", "claude", "7", FAKE_TOOK="build")
        self.assertEqual(code, 0, shown)
        self.assertIn("Run 7 is finished", shown)

    def test_a_push_that_went_out_is_not_made_again(self):
        self.run_as_told(self.ready_to_go_out())
        code, shown = self.terminal("implement", "7")
        self.assertEqual(code, 0, shown)
        [call] = [call for call in self.calls() if "-p" not in call["args"]]
        self.assertNotIn(" push -u ", call["prompt"])
        self.assertNotIn("gh pr create", call["prompt"])
        self.assertEqual(len(self.pull_requests()), 1)

    def test_a_background_stage_that_waits_carries_on_in_the_terminal(self):
        self.grill_and_plan()
        self.says("7")
        stage = self.calls()[-1]["session"]
        self.terminal("implement", "7", FAKE_NO="verify")
        taken, after = self.calls()[1:3]
        self.assertEqual(self.flag(taken, "--resume"), stage)
        self.assertNotIn("-p", taken["args"])
        self.assertIn("review phase waits for my yes", taken["prompt"])
        self.assertNotEqual(after["session"], stage)

    def test_an_answer_a_background_stage_may_not_have_read_goes_with_it_to_the_terminal(self):
        self.at_review()
        self.killed("7", "--say", "please fix finding 1")
        self.terminal("implement", "7", FAKE_NO="review")
        [taken] = [call for call in self.calls() if "-p" not in call["args"]]
        self.assertIn("My last answer, which you may not have read: please fix finding 1", taken["prompt"])

    def test_a_stage_open_in_a_terminal_is_not_run_in_the_background_too(self):
        self.grill_and_plan()
        process, _ = self.open_terminal("implement", "7", FAKE_HANG="1")
        self.addCleanup(self.kill_host)
        self.wait_for(lambda: self.calls() and [r for r in self.records() if r["pid"]])
        self.assertIn("still running", self.says("7", code=1))
        self.assertEqual(len(self.calls()), 1)
        process.kill()
        process.wait()


class WorktreeRemoved(CutOff):
    """The work merged and its worktree was removed before the retro, or it went by mistake earlier."""

    def setUp(self):
        super().setUp()
        self.run_as_told(self.ready_to_go_out())
        self.merge()

    def remove(self):
        self.git("worktree", "remove", "--force", self.tree)

    def one_fresh_session(self, shown, old, call):
        self.assertIn(f"{self.tree} is gone", shown)
        self.assertEqual((call["cwd"], self.flag(call, "--resume")), (self.root, None))
        self.assertNotEqual(call["session"], old["session"])
        self.assertRegex(call["prompt"], r"First run `python3 [^`]+stage\.py'? start 7`")
        self.assertIn(f"worktree, {self.tree}, is gone", call["prompt"])
        self.assertNotIn("Work only in the run's worktree", call["prompt"])
        records = {r["session"] or r["id"]: r["status"] for r in self.records()}
        self.assertEqual(records[old["session"]], "ended")

    def test_the_retro_opens_in_the_main_checkout(self):
        old = self.calls()[-1]
        self.remove()
        self.assertIn("No findings are left", self.says("7"), "a report needs no worktree")
        self.assertEqual(self.calls()[-1], old)
        shown = self.says("7", "--approved", "retro")
        self.assertIn("Graded", shown)
        self.one_fresh_session(shown, old, self.calls()[-1])
        self.assertEqual([r["status"] for r in self.stages()].count("launched"), 1)
        self.assertIn("Run 7 is finished", self.says("7", "--say", "finish the run"))
        self.assertEqual({r["status"] for r in self.stages()}, {"ended"})

    def test_an_answer_goes_with_the_report_it_answers(self):
        self.says("7", "--approved", "retro")
        old = self.calls()[-1]
        self.remove()
        shown = self.says("7", "--say", "finish the run")
        self.assertIn("Run 7 is finished", shown)
        self.one_fresh_session(shown, old, self.calls()[-1])
        self.assertIn("I propose no changes", self.calls()[-1]["prompt"])

    def test_an_answer_that_was_cut_off_is_not_lost(self):
        self.says("7", "--approved", "retro")
        self.killed("7", "--say", "finish the run")
        old = self.calls()[-1]
        self.remove()
        shown = self.says("7")
        self.assertIn("Run 7 is finished", shown)
        self.one_fresh_session(shown, old, self.calls()[-1])

    def carries_on_in_a_terminal(self, command):
        old, before = self.calls()[-1], len(self.calls())
        self.remove()
        code, shown = self.terminal(command, "7")
        self.assertEqual((code, len(self.calls())), (0, before + 1), shown)
        self.assertIn("Run 7 is finished", shown)
        self.one_fresh_session(shown, old, self.calls()[-1])

    def test_a_terminal_carries_on_in_the_main_checkout(self):
        self.killed("7", "--approved", "retro")
        self.carries_on_in_a_terminal("implement")

    def test_a_resume_carries_on_in_the_main_checkout(self):
        self.says("7", "--approved", "retro")
        self.carries_on_in_a_terminal("resume")
        self.assertIn("I propose no changes", self.calls()[-1]["prompt"])

    def retro_waits(self):
        stage = self.calls()[-1]["session"]
        r = self.piped("advance", "7", "retro", cwd=self.tree, CLAUDE_CODE_SESSION_ID=stage)
        self.assertEqual((r.returncode, self.state()["checkpoint"]["phase"]), (3, "retro"), r.stderr)

    def test_the_yes_still_counts_once_the_branch_is_gone_too(self):
        self.retro_waits()
        self.remove()
        self.git("commit", "-q", "--allow-empty", "-m", "someone else's work")
        self.git("branch", "-q", "-D", "claude/7")
        self.says("7", "--approved", "retro")
        self.assertEqual(self.state()["phase"], "retro")

    def test_a_branch_that_moved_before_its_worktree_went_is_asked_about_again(self):
        self.retro_waits()
        self.commit()
        self.remove()
        self.assertIn("has changed since", self.says("7", "--approved", "retro", code=3))
        self.assertEqual(self.state()["phase"], "verify")

    def test_a_stage_that_changes_code_is_told_to_cut_the_worktree_again(self):
        self.remove()
        self.ticket_run(phase="build", owner={"host": "claude", "branch": "claude/7", "worktree": self.tree})
        del self.env["FAKE_TICKET"]
        self.says("7")
        call = self.calls()[-1]
        self.assertEqual(call["cwd"], self.root)
        self.assertIn(f"worktree, {self.tree}, is gone", call["prompt"])
        self.assertIn(f"check claude/7 out in a worktree at `{self.tree}` again", call["prompt"])


class InASession(CutOff):
    def test_a_stage_that_was_cut_off_carries_on_in_its_own_session(self):
        self.grill_and_plan()
        first = self.killed("7")
        told = self.says("7")
        self.assertIn("May I start the review phase?", told)
        again = self.calls()[-1]
        self.assertEqual((again["session"], len(self.calls())), (first["session"], 2))
        self.assertIn("don't repeat anything already done", again["prompt"])
        self.assertEqual(len(self.stages()), 1)

    def test_a_background_stage_that_was_taken_over_opens_no_second_one(self):
        self.grill_and_plan()
        shown = self.says("7", code=1, FAKE_TAKEN="build")
        self.assertIn("took over", shown)
        self.assertEqual(len(self.calls()), 1, shown)

    def test_a_stage_taken_over_while_it_is_told_something_opens_no_second_one(self):
        self.grill_and_plan()
        self.says("7")
        shown = self.says("7", "--say", "please wait", code=1, FAKE_TAKEN="build")
        self.assertIn("took over", shown)
        self.assertEqual(len(self.calls()), 2, shown)

    def test_an_answer_the_stage_may_not_have_read_is_sent_again(self):
        self.at_review()
        before = len(self.calls())
        self.killed("7", "--say", "please fix finding 1")
        self.assertIn("jig implement 7", self.says("7", "--say", "no, leave it", code=1))
        self.says("7")
        self.assertIn("please fix finding 1", self.calls()[before + 1]["prompt"])
        self.assertEqual(len({call["session"] for call in self.calls()[before - 1:]}), 1)
        self.assertEqual(self.state()["checkpoint"]["phase"], "review")

    def test_a_yes_that_was_saved_is_not_asked_for_again(self):
        self.grill_and_plan()
        self.says("7")
        commit = self.git("rev-parse", "claude/7")
        self.set_state(checkpoint={"phase": "review", "status": "approved", "commit": commit})
        self.assertIn("run `jig implement 7` first", self.says("7", "--say", "wait, one more thing", code=1))
        self.assertEqual((self.state()["phase"], len(self.calls())), ("build", 1))
        self.assertIn("That was the review phase", self.says("7"))
        self.assertEqual(len(self.stages()), 2)

    def test_a_yes_saved_for_an_older_commit_is_asked_for_again(self):
        self.grill_and_plan()
        self.says("7")
        self.set_state(checkpoint={"phase": "review", "status": "approved", "commit": "0" * 40})
        self.assertIn("7 --approved review", self.says("7"))
        self.assertEqual((self.state()["phase"], self.state()["checkpoint"]["status"]), ("build", "waiting"))
        self.assertEqual(len(self.calls()), 1)

    def test_a_yes_sent_twice_approves_nothing_else(self):
        self.grill_and_plan()
        self.says("7")
        self.killed("7", "--approved", "review")
        self.assertEqual(self.state()["phase"], "review")
        self.assertIn("nothing waits", self.says("7", "--approved", "review", code=1).lower())
        self.says("7")
        self.says("7", "--say", "please fix finding 1")
        self.assertIn("review", self.says("7", "--approved", "verify", code=1))
        self.assertEqual((self.state()["phase"], len(self.stages())), ("build", 2))

    def test_a_report_nobody_read_is_given_again_without_a_new_turn(self):
        self.grill_and_plan()
        with unread() as gone:
            r = subprocess.run([BINARY, "implement", "7"], cwd=self.root, stdout=gone, stderr=subprocess.PIPE,
                               env={**self.env, "CLAUDE_CODE_SESSION_ID": LIVE}, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("May I start the review phase?", self.says("7"))
        self.assertEqual(len(self.calls()), 1)

    def test_only_what_has_not_gone_out_is_left_to_send(self):
        told = self.ready_to_go_out()
        self.assertIn("gh pr create", told)
        self.git("push", "-q", "origin", "claude/7", cwd=self.tree)
        self.assertEqual(self.run_as_told(self.says("7")), ["gh"])
        self.assertEqual(self.run_as_told(self.says("7")), [])
        self.assertEqual(len(self.pull_requests()), 1)

    def test_a_remote_that_cannot_be_read_or_moved_on_gets_no_push(self):
        self.ready_to_go_out()
        os.rename(self.remote, self.remote + ".away")
        told = self.says("7")
        self.assertIn("couldn't be read", told)
        self.assertNotIn(" push -u ", told)
        os.rename(self.remote + ".away", self.remote)
        other = os.path.join(self.tmp, "other")
        self.git("clone", "-q", self.root, other)
        self.git("commit", "-q", "--allow-empty", "-m", "theirs", cwd=other)
        self.git("push", "-q", self.remote, "HEAD:claude/7", cwd=other)
        told = self.says("7")
        self.assertIn("commits this one doesn't", told)
        self.assertNotIn(" push -u ", told)

    def test_a_merged_pull_request_leaves_nothing_to_send(self):
        self.run_as_told(self.ready_to_go_out())
        self.merge()
        told = self.says("7")
        self.assertIn("is merged", told)
        self.assertNotIn("commits it lacks", told)
        self.assertEqual(self.run_as_told(told), [])
        self.commit()
        told = self.says("7")
        self.assertIn("is merged, and the branch has commits it lacks", told)
        self.assertEqual(self.run_as_told(told), [])

    def test_a_pull_request_that_cannot_be_read_gets_nothing_sent(self):
        self.ready_to_go_out()
        told = self.says("7", FAKE_GH_DOWN="1")
        self.assertIn("pull request couldn't be read", told)
        self.assertIn("error connecting to api.github.com", told)
        self.assertEqual(self.run_as_told(told), [])
        self.assertEqual(self.run_as_told(self.says("7")), ["git", "gh"])

    def test_the_last_report_is_printed_again_once_the_run_is_finished(self):
        self.run_as_told(self.ready_to_go_out())
        self.says("7", "--approved", "retro")
        first = self.in_session("7", "--say", "finish the run").stdout
        before = (len(self.calls()), self.records())
        self.assertIn("The run is finished.", first)
        self.assertEqual(self.in_session("7").stdout, first)
        self.assertEqual(self.piped("resume", "7", CLAUDE_CODE_SESSION_ID=LIVE).stdout, first)
        for command in ("implement", "resume"):
            self.assertEqual(self.terminal(command, "7"), (0, first))
        self.assertEqual((len(self.calls()), self.records()), before)

    def test_a_yes_does_not_cover_a_commit_the_developer_was_not_asked_about(self):
        self.grill_and_plan()
        self.says("7")
        later = self.commit()
        told = self.says("7", "--approved", "review", code=3)
        self.assertIn("has changed since the developer was asked", told)
        self.assertEqual((self.state()["phase"], len(self.calls())), ("build", 1))
        self.assertEqual(self.state()["checkpoint"], {"phase": "review", "status": "waiting", "commit": later})
        self.assertIn("That was the review phase", self.says("7", "--approved", "review"))

    def test_a_move_an_uncommitted_file_stops_is_finished_in_a_terminal(self):
        self.grill_and_plan()
        self.says("7")
        commit = self.git("rev-parse", "claude/7")
        self.set_state(checkpoint={"phase": "review", "status": "approved", "commit": commit})
        with open(os.path.join(self.tree, "left.py"), "w") as f:
            f.write("left\n")
        self.git("add", "left.py", cwd=self.tree)
        self.assertIn("Commit them", self.says("7", code=1))
        self.assertIn("`jig implement 7` in a terminal", self.says("7", "--say", "commit it", code=1))
        shown = self.terminal("implement", "7", FAKE_NO="verify")[1]
        self.assertEqual(self.state()["phase"], "review", shown)
        self.assertIn("left.py", self.git("log", "--format=", "--name-only", "claude/7").split())

    def test_a_stage_still_running_is_never_joined_by_another(self):
        self.grill_and_plan()
        env = {**self.env, "CLAUDE_CODE_SESSION_ID": LIVE, "FAKE_HANG": "1"}
        process = subprocess.Popen([BINARY, "implement", "7"], cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.kill_host)
        self.wait_for(lambda: self.calls() and self.stages()[0]["pid"])
        for shown in (self.says("7", code=1), self.terminal("implement", "7")[1],
                      self.piped("implement", "7", CLAUDE_CODE_SESSION_ID="other").stderr):
            self.assertIn("still running", shown)
        process.kill()
        process.wait()
        self.assertIn("still running", self.says("7", code=1))
        self.assertEqual((len(self.calls()), len(self.stages())), (1, 1))

    def test_two_at_once_open_one_stage(self):
        self.grill_and_plan()
        env = {**self.env, "CLAUDE_CODE_SESSION_ID": LIVE, "FAKE_HANG": "1"}
        both = [subprocess.Popen([BINARY, "implement", "7"], cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(2)]
        self.addCleanup(self.kill_host)
        self.wait_for(lambda: self.calls() and any(p.poll() is not None for p in both))
        self.assertEqual((len(self.calls()), len(self.stages())), (1, 1))
        for process in both:
            process.send_signal(signal.SIGKILL)
            process.wait()

    def test_a_stage_the_host_ended_early_says_how_to_carry_on(self):
        self.grill_and_plan()
        shown = self.says("7", code=1, FAKE_STREAM="failed")
        self.assertIn("jig implement 7", shown)
        session = self.calls()[-1]["session"]
        self.says("7")
        self.assertEqual(self.calls()[-1]["session"], session)


if __name__ == "__main__":
    unittest.main()
