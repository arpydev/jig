"""Tests for how many sessions of each run `jig runs` says are working and waiting."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_runs import STEPS, spec, ticket  # noqa: E402
from test_status import BINARY, Repo, setUpModule  # noqa: E402, F401


class Sessions(Repo):
    def setUp(self):
        super().setUp()
        for name in os.listdir(self.runs):
            os.remove(os.path.join(self.runs, name))

    def events(self, run, session, parent, *names):
        folder = os.path.join(self.runs, f"{run}-events")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"{session}.jsonl"), "w") as f:
            for name in names:
                f.write(json.dumps({"session": session, "parentSession": parent, "event": name}) + "\n")

    def deep(self, run, child, grandchild):
        """A run whose session started an agent, which started another."""
        self.events(run, "s1", None, "message", "finished")
        self.events(run, "agent-a", "s1", "message", *child)
        self.events(run, "agent-b", "agent-a", "message", *grandchild)

    def counted(self):
        runs = json.loads(self.ok([BINARY, "runs"]))["runs"]
        return {run["run"]: run["sessions"] and tuple(run["sessions"][k] for k in ("working", "waiting")) for run in runs}

    def test_five_runs_each_three_sessions_deep(self):
        waits = {"phase": "plan", "status": "waiting"}
        self.save("1-implement.json", ticket())
        self.deep("1", [], [])
        self.save("2-implement.json", ticket())
        self.deep("2", ["finished"], [])
        self.save("3-implement.json", ticket(checkpoint=waits))
        self.deep("3", ["finished"], ["failed"])
        self.save("4-implement.json", ticket(ended_sessions=["s1"]))
        self.deep("4", [], [])
        self.save("5-state.json", spec("running"))
        self.deep("5", [], ["finished"])
        self.assertEqual(self.counted(), {"1": (2, 1), "2": (1, 1), "3": (0, 1), "4": (0, 0), "5": (1, 1)})

    def test_only_what_the_live_session_started_counts(self):
        self.save("1-implement.json", ticket(sessions=["s0", "s1"], ended_sessions=["s0"]))
        self.events("1", "old", "s0", "message")
        self.events("1", "new", "s1", "finished", "message")
        self.assertEqual(self.counted(), {"1": (2, 0)})
        self.save("1-state.json", dict(spec("running"), sessions=["s0", "s1"]))
        os.remove(os.path.join(self.runs, "1-implement.json"))
        self.assertEqual(self.counted(), {"1": (2, 0)})

    def test_a_spec_run_with_every_step_over_counts_nothing(self):
        self.save("1-state.json", spec("merged", done=STEPS))
        self.deep("1", [], [])
        self.assertEqual(self.counted(), {"1": (0, 0)})

    def test_a_session_at_a_checkpoint_waits_before_any_event_says_so(self):
        self.save("1-implement.json", ticket(checkpoint={"phase": "plan", "status": "waiting"}))
        self.assertEqual(self.counted(), {"1": (0, 1)})

    def test_a_spec_run_waiting_for_a_yes_counts_its_session_as_waiting(self):
        self.set_level(0)
        self.save("1-state.json", spec("merged", done=STEPS[1:5]))
        listed = json.loads(self.ok([BINARY, "runs"]))["runs"][0]
        self.assertEqual((listed["state"], listed["sessions"]), ("waiting", {"working": 0, "waiting": 1}))

    def test_an_event_still_being_written_does_not_hide_the_one_before(self):
        self.save("1-implement.json", ticket())
        self.deep("1", ["finished"], ["finished"])
        with open(os.path.join(self.runs, "1-events", "agent-b.jsonl"), "a") as f:
            f.write('{"event": "mess')
        self.assertEqual(self.counted(), {"1": (0, 1)})

    def test_a_run_in_an_unknown_state_or_unreadable_has_no_count(self):
        self.save("1-implement.json", ticket(owner=None))
        self.save("2-implement.json", {"phase": "build"})
        self.save("3-implement.json", ticket(finished="2026-12-02"))
        self.assertEqual(self.counted(), {"1": None, "2": None, "3": (0, 0)})


if __name__ == "__main__":
    unittest.main()
