"""Tests for `jig resume --background`: the next stage runs with no terminal, on the fake host, and each case it
refuses starts no host."""
import unittest

from fake_host import build
from ticket_project import Tickets


def setUpModule():
    build()


class Refused(Tickets):
    def refused(self, *says, run="7", calls=0, **env):
        r = self.piped("resume", "--background", "--", run, **env)
        self.assertEqual((r.returncode, r.stdout, len(self.calls())), (1, "", calls), r.stderr)
        for words in says:
            self.assertIn(words, r.stderr)

    def test_the_grill_and_plan_phases_need_a_conversation(self):
        for phase in ("grill", "plan"):
            with self.subTest(phase=phase):
                self.ticket_run(phase=phase, sessions=())
                self.refused(f"the {phase} phase", "`jig implement 7` in a terminal")

    def test_a_spec_run_is_resumed_in_a_terminal(self):
        self.spec_run()
        self.refused("s9 is a spec run", "`jig resume s9` in a terminal", run="s9")

    def test_a_host_with_no_background_mode(self):
        self.ticket_run(phase="build", sessions=(), next_host="codex")
        self.refused("codex can't run a stage in the background", "in a terminal")

    def test_a_host_that_stops_at_review(self):
        self.ticket_run(phase="review", sessions=(), owner={"host": "codex"})
        self.refused("Codex doesn't run the review phase", "jig implement --host claude 7")

    def test_a_run_held_by_a_session_jig_cannot_reopen(self):
        self.ticket_run(phase="build", sessions=("theirs",))
        self.refused("theirs", "hasn't ended its stage", "`jig implement 7` in a terminal")

    def test_a_stage_still_open_in_a_terminal(self):
        self.ticket_run(phase="build", sessions=())
        self.open_terminal("implement", "--host", "claude", "7", FAKE_HANG="1")
        self.addCleanup(self.kill_host)
        self.wait_for(lambda: self.calls() and self.records() and self.records()[0].get("pid"))
        self.refused("still running", calls=1)

    def test_a_background_stage_starts_no_other(self):
        self.grill_and_plan()
        self.says("7")
        self.refused("runs a stage in the background", calls=1,
                     CLAUDE_CODE_SESSION_ID=self.calls()[-1]["session"])


class Resumed(Tickets):
    def resumed(self):
        r = self.piped("resume", "--background", "--", "7")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_the_next_stage_runs_and_its_report_is_worded_for_the_developer(self):
        self.grill_and_plan()
        told = self.resumed()
        [call] = self.calls()
        self.assertIn("-p", call["args"])
        checkpoint = self.state()["checkpoint"]
        self.assertEqual((checkpoint["phase"], checkpoint["status"]), ("review", "waiting"))
        self.assertIn("The review phase waits for your yes", told)
        self.assertIn("implement 7` in a terminal", told)
        for for_an_agent in ("never answer for them", "Show the developer", "--approved", "--say"):
            self.assertNotIn(for_an_agent, told)

    def test_a_waiting_checkpoint_stays_waiting(self):
        self.grill_and_plan()
        first = self.resumed()
        before = (self.state(), len(self.calls()))
        self.assertEqual(self.resumed(), first)
        self.assertEqual((self.state(), len(self.calls())), before)

    def test_a_stage_that_was_cut_off_carries_on_in_its_own_session(self):
        self.grill_and_plan()
        self.says("7", FAKE_CUT="1", FAKE_TICKET="", code=1)
        [first] = self.calls()
        self.set_state(sessions=[*self.state()["sessions"], first["session"]])
        self.resumed()
        self.assertEqual([call["session"] for call in self.calls()], [first["session"]] * 2)


if __name__ == "__main__":
    unittest.main()
