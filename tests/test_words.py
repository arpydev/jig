"""Tests for words sent to a ticket's background stage, on the fake host and the real `jig`."""
import json
import os
import subprocess
import unittest

from fake_host import BINARY, build, write
from ticket_project import Tickets

MESSAGE = "aaaaaaaa-0000-4000-8000-000000000001"


def setUpModule():
    build()


class Waiting(Tickets):
    """A run whose background build stage ended at the review checkpoint."""

    def setUp(self):
        super().setUp()
        self.grill_and_plan()
        self.says("7")

    def launch(self):
        [record] = [r for r in self.records() if r["id"] == self.calls()[-1]["session"]]
        return record

    def turn(self):
        return self.launch().get("turn")

    def message_file(self, name=MESSAGE):
        return os.path.join(self.data, "launches", "words", f"{name}.json")

    def message(self, words, name=MESSAGE, **changes):
        launch = self.launch()
        message = {"version": 1, "id": name, "launch": launch["id"], "turn": launch["turn"], "words": words,
                   "state": "sent", **changes}
        write(self.message_file(name), json.dumps(message))
        return name

    def state_of(self, name=MESSAGE):
        with open(self.message_file(name)) as f:
            return json.load(f)["state"]

    def answer(self, name=MESSAGE, run="7", **env):
        return self.piped("resume", "--background", "--answer", name, run, **env)

    def refused(self, says, **env):
        calls, state = len(self.calls()), self.state()
        r = self.answer(**env)
        self.assertEqual((r.returncode, r.stdout, len(self.calls())), (1, "", calls), r.stderr)
        self.assertIn(says, r.stderr)
        self.assertEqual(self.state(), state)


class TurnNumbers(Waiting):
    def test_a_turn_is_numbered_when_its_result_is_saved_and_not_when_it_is_cut_off(self):
        self.assertEqual(self.turn(), 1)
        self.says("7", "--say", "why that way?")
        self.assertEqual(self.turn(), 2)
        self.says("7", "--say", "and now?", FAKE_CUT="1", FAKE_TICKET="", code=1)
        self.assertEqual(self.turn(), 2)


class Replies(Waiting):
    def test_a_yes_is_passed_on_as_words_and_approves_nothing(self):
        self.message("yes")
        before = self.state()
        r = self.answer(FAKE_TICKET="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("\nyes", self.calls()[-1]["prompt"])
        self.assertEqual((self.state()["phase"], self.state()["checkpoint"]), (before["phase"], before["checkpoint"]))
        self.assertEqual((self.state_of(), self.turn()), ("answered", 2))

    def test_a_message_is_sent_once(self):
        self.message("why that way?")
        self.answer(FAKE_TICKET="")
        self.refused("already")
        self.assertEqual(self.state_of(), "answered")

    def test_a_replaced_question_is_refused(self):
        self.message("why that way?", turn=0)
        self.refused("has moved on")
        self.assertEqual(self.state_of(), "missed")

    def test_an_answer_goes_to_its_own_run_only(self):
        self.message("why that way?")
        other = {**self.launch(), "id": "bbbbbbbb-0000-4000-8000-000000000002", "run": "8",
                 "session": "bbbbbbbb-0000-4000-8000-000000000002"}
        write(os.path.join(self.data, "launches", f"{other['id']}.json"), json.dumps(other))
        write(self.run_file("8-implement.json"), json.dumps({**self.state(), "run": "8", "sessions": [other["id"]]}))
        calls = len(self.calls())
        r = self.answer(run="8", FAKE_TICKET="")
        self.assertEqual((r.returncode, len(self.calls())), (1, calls), r.stdout + r.stderr)
        self.assertIn("has moved on", r.stderr)

    def test_no_agent_session_can_send_one(self):
        self.message("yes")
        self.refused("page", CLAUDE_CODE_SESSION_ID="some-session", CLAUDECODE="1")
        self.assertEqual(self.state_of(), "sent")

    def test_words_of_a_cut_off_turn_are_kept_and_never_sent_again_by_themselves(self):
        self.message("why that way?")
        r = self.answer(FAKE_CUT="1", FAKE_TICKET="")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual((self.state_of(), self.turn()), ("missed", 1))
        self.says("7", FAKE_TICKET="")
        self.assertNotIn("why that way?", self.calls()[-1]["prompt"])
        self.assertEqual(self.state_of(), "missed")

    def test_words_are_sent_again_to_a_cut_off_stage(self):
        self.says("7", "--say", "go on", FAKE_CUT="1", FAKE_TICKET="", code=1)
        self.message("why that way?")
        r = self.answer(FAKE_TICKET="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("\nwhy that way?", self.calls()[-1]["prompt"])
        self.assertEqual(self.state_of(), "answered")


class NoWords(Waiting):
    """Each session that can't take words refuses them, with the reason and what to run instead."""

    def change_launch(self, **changes):
        launch = {**self.launch(), **changes}
        write(os.path.join(self.data, "launches", f"{launch['id']}.json"), json.dumps(launch))

    def change_state(self, **changes):
        write(self.run_file("7-implement.json"), json.dumps({**self.state(), **changes}))

    def no_words(self, says):
        self.refused(says)
        self.assertIn("`jig implement 7`", self.refusal)
        self.assertEqual(self.state_of(), "missed")

    def refused(self, says, **env):
        calls, state = len(self.calls()), self.state()
        r = self.answer(**env)
        self.assertEqual((r.returncode, r.stdout, len(self.calls())), (1, "", calls), r.stderr)
        self.assertIn(says, r.stderr)
        self.assertEqual(self.state(), state)
        self.refusal = r.stderr

    def test_a_finished_run(self):
        self.message("why that way?")
        self.change_state(finished="2026-12-31")
        self.no_words("is finished")

    def test_a_stage_in_a_terminal(self):
        self.message("why that way?")
        self.change_launch(mode="interactive")
        self.no_words("runs in a terminal")

    def test_a_session_jig_did_not_start(self):
        self.message("why that way?")
        self.change_launch(status="joined")
        self.no_words("didn't start in the background")

    def test_a_stage_on_codex(self):
        self.message("why that way?")
        self.change_launch(host="codex")
        self.no_words("codex can't take words")

    def test_a_phase_that_needs_a_conversation(self):
        self.message("why that way?")
        self.change_state(phase="plan")
        self.no_words("needs a conversation")

    def test_a_run_with_no_session_yet(self):
        self.message("why that way?")
        os.remove(os.path.join(self.data, "launches", f"{self.launch()['id']}.json"))
        self.change_state(sessions=[])
        self.no_words("no session")

    def test_a_missing_worktree(self):
        self.message("why that way?")
        self.change_launch(worktree=os.path.join(self.tmp, "gone"))
        self.no_words("is gone")

    def test_a_working_stage_an_older_jig_started(self):
        self.message("why that way?")
        self.change_launch(turn=None, result=None, pid=os.getpid(), pidStarted=None, pidBoot=None,
                           pidNamespace=None)
        self.no_words("older `jig`")

    def test_a_waiting_stage_an_older_jig_started_takes_a_reply(self):
        self.message("why that way?", turn=0)
        self.change_launch(turn=None)
        r = self.answer(FAKE_TICKET="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.state_of(), self.turn()), ("answered", 1))


LATER = "aaaaaaaa-0000-4000-8000-000000000002"


class Interjections(Waiting):
    """Words sent while a reply's turn is running."""

    def working(self, **env):
        """A reply's turn, held open: returns the running jig and the function that lets the host carry on."""
        self.message("why that way?")
        calls, hold = len(self.calls()), os.path.join(self.tmp, "go on")
        process = subprocess.Popen([BINARY, "resume", "--background", "--answer", MESSAGE, "7"], cwd=self.root,
                                   env={**self.env, "FAKE_TICKET": "", "FAKE_HOLD": hold, **env}, text=True,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(process.kill)
        self.wait_for(lambda: len(self.calls()) > calls)
        return process, lambda: write(hold, "")

    def interject(self, process, go_on):
        self.message("use the other name", LATER)
        self.wait_for(lambda: self.state_of(LATER) != "sent")
        go_on()
        out, err = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 0, out + err)
        return out

    def test_words_are_read_in_the_running_turn(self):
        out = self.interject(*self.working())
        self.assertNotIn("LATE ANSWER", out)
        self.assertEqual((self.state_of(), self.state_of(LATER), self.turn()), ("answered", "answered", 2))

    def test_a_reply_is_refused_while_the_stage_is_running(self):
        process, go_on = self.working()
        third = "aaaaaaaa-0000-4000-8000-000000000003"
        launch = self.launch()
        r = self.answer(self.message("and this?", third, turn=launch["turn"], state="sent"))
        go_on()
        process.communicate(timeout=30)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("is running", r.stderr)

    def test_words_that_start_one_more_turn_keep_both_answers(self):
        out = self.interject(*self.working(FAKE_LATE="1"))
        report = self.launch()["result"]
        self.assertRegex(report, r"(?s).+\n\nLATE ANSWER$")
        self.assertIn(report, out)
        self.assertEqual(self.state_of(LATER), "answered")

    def test_words_read_before_a_turn_is_cut_off_are_not_missed(self):
        process, go_on = self.working(FAKE_DROP="1")
        self.message("use the other name", LATER)
        self.wait_for(lambda: self.state_of(LATER) != "sent")
        go_on()
        process.communicate(timeout=30)
        self.assertEqual((process.returncode, self.state_of(), self.state_of(LATER)), (1, "missed", "answered"))

    def test_a_late_turn_that_fails_keeps_the_answer_already_given(self):
        out = self.interject(*self.working(FAKE_DROP="1", FAKE_LATE="1"))
        report = self.launch()["result"]
        self.assertIn("later words ended with no result", report)
        self.assertIn(report, out)
        self.assertEqual((self.state_of(), self.turn()), ("answered", 2))

    def test_a_late_turn_that_reports_a_failure_keeps_the_answer_already_given(self):
        out = self.interject(*self.working(FAKE_FAIL="1", FAKE_LATE="1"))
        report = self.launch()["result"]
        self.assertIn("later words ended with no result: ", report)
        self.assertIn(report, out)
        self.assertEqual((self.state_of(), self.turn()), ("answered", 2))

    def test_a_failure_after_words_nothing_read_is_still_a_failure(self):
        process, go_on = self.working(FAKE_DEAF="1", FAKE_FAIL="1")
        self.message("use the other name", LATER)
        self.wait_for(lambda: self.state_of(LATER) != "sent")
        go_on()
        out, err = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 1, out + err)
        self.assertNotIn("later words", out + err)

    def test_words_the_session_never_read_are_missed(self):
        self.interject(*self.working(FAKE_DEAF="1"))
        self.assertEqual((self.state_of(), self.state_of(LATER)), ("answered", "missed"))

    def test_words_left_behind_are_not_picked_up_by_a_later_turn(self):
        self.message("use the other name", LATER)
        self.says("7", "--say", "go on", FAKE_TICKET="")
        self.assertEqual(self.state_of(LATER), "missed")
        self.assertNotIn("use the other name", self.calls()[-1]["prompt"])


if __name__ == "__main__":
    unittest.main()
