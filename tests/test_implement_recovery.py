"""Tests for a `jig implement` run that was cut off: started again, it asks once, opens no second session for a stage,
repeats nothing that went out and loses no result."""
import os
import signal
import subprocess
import unittest

from fake_host import BINARY, build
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
        code, shown = self.terminal("implement", "7", FAKE_NO="verify")
        again = self.calls()[1]
        self.assertEqual((again["session"], self.flag(again, "--resume")), (first, first), shown)
        self.assertEqual(again["prompt"].count("build phase waits for my yes"), 1)
        self.assertEqual(self.state()["phase"], "build")
        self.assertEqual(len(self.state()["sessions"]), 2)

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
        self.terminal("implement", "7", FAKE_NO="review")
        taken, after = self.calls()[1:]
        self.assertEqual(self.flag(taken, "--resume"), stage)
        self.assertNotIn("-p", taken["args"])
        self.assertIn("verify phase waits for my yes", taken["prompt"])
        self.assertNotEqual(after["session"], stage)

    def test_an_answer_a_background_stage_may_not_have_read_goes_with_it_to_the_terminal(self):
        self.at_review()
        self.killed("7", "--say", "please fix finding 1")
        self.terminal("implement", "7", FAKE_NO="verify")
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


class InASession(CutOff):
    def test_a_stage_that_was_cut_off_carries_on_in_its_own_session(self):
        self.grill_and_plan()
        first = self.killed("7")
        told = self.says("7")
        self.assertIn("May I start the verify phase?", told)
        again = self.calls()[-1]
        self.assertEqual((again["session"], len(self.calls())), (first["session"], 2))
        self.assertIn("don't repeat anything already done", again["prompt"])
        self.assertEqual(len(self.stages()), 1)

    def test_an_answer_the_stage_may_not_have_read_is_sent_again(self):
        self.at_review()
        before = len(self.calls())
        self.killed("7", "--say", "please fix finding 1")
        self.assertIn("jig implement 7", self.says("7", "--say", "no, leave it", code=1))
        self.says("7")
        self.assertIn("please fix finding 1", self.calls()[before + 1]["prompt"])
        self.assertEqual(len({call["session"] for call in self.calls()[before - 1:]}), 1)
        self.assertEqual(self.state()["checkpoint"]["phase"], "verify")

    def test_a_yes_that_was_saved_is_not_asked_for_again(self):
        self.grill_and_plan()
        self.says("7")
        commit = self.git("rev-parse", "claude/7")
        self.set_state(checkpoint={"phase": "verify", "status": "approved", "commit": commit})
        self.assertIn("run `jig implement 7` first", self.says("7", "--say", "wait, one more thing", code=1))
        self.assertEqual((self.state()["phase"], len(self.calls())), ("build", 1))
        self.assertIn("May I start the review phase?", self.says("7"))
        self.assertEqual(len(self.stages()), 2)

    def test_a_yes_saved_for_an_older_commit_is_asked_for_again(self):
        self.grill_and_plan()
        self.says("7")
        self.set_state(checkpoint={"phase": "verify", "status": "approved", "commit": "0" * 40})
        self.assertIn("7 --approved verify", self.says("7"))
        self.assertEqual((self.state()["phase"], self.state()["checkpoint"]["status"]), ("build", "waiting"))
        self.assertEqual(len(self.calls()), 1)

    def test_a_yes_sent_twice_approves_nothing_else(self):
        self.grill_and_plan()
        self.says("7")
        self.killed("7", "--approved", "verify")
        self.assertEqual(self.state()["phase"], "verify")
        self.assertIn("nothing waits", self.says("7", "--approved", "verify", code=1).lower())
        self.says("7")
        self.assertIn("review", self.says("7", "--approved", "verify", code=1))
        self.assertEqual((self.state()["phase"], len(self.stages())), ("verify", 2))

    def test_a_report_nobody_read_is_given_again_without_a_new_turn(self):
        self.grill_and_plan()
        with open("/dev/full", "w") as full:
            r = subprocess.run([BINARY, "implement", "7"], cwd=self.root, stdout=full, stderr=subprocess.PIPE,
                               env={**self.env, "CLAUDE_CODE_SESSION_ID": LIVE}, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("May I start the verify phase?", self.says("7"))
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
