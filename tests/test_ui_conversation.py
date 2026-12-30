"""Tests for the sessions `jig ui` serves: a run's tree of sessions, and each session's conversation."""
import json
import os
import sys
import unittest
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_runs import STEPS, spec, ticket  # noqa: E402
import test_ui_runs  # noqa: E402
from test_status import Repo, setUpModule  # noqa: E402, F401

ASKED = {"event": "action", "call": "c1", "kind": "question", "detail": "Which one?"}
ANSWERED = {"event": "result", "call": "c1", "failed": False, "text": "that one"}
SAID = {"event": "message", "author": "agent", "text": "hello"}
OVER = {"event": "finished"}


class Sessions(Repo):
    record_programs = test_ui_runs.Served.record_programs
    start = test_ui_runs.Served.start
    stop = staticmethod(test_ui_runs.Served.stop)
    get = test_ui_runs.Served.get
    read = test_ui_runs.Served.read

    def setUp(self):
        super().setUp()
        self.env["CLAUDE_CONFIG_DIR"] = self.home
        self.record_programs()
        self.start()

    def events(self, session, *rows, parent=None):
        folder = os.path.join(self.runs, "7-events")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"{session}.jsonl"), "a") as f:
            for at, row in enumerate(rows):
                row = {"id": f"{session}:{at}", "time": "2026-12-01T10:00:00Z", "session": session,
                       "parentSession": parent, **row}
                f.write(json.dumps(row) + "\n")

    def run_of(self, *sessions, **more):
        self.save("7-implement.json", ticket(sessions=list(sessions), **more))

    def tree(self):
        return {node.pop("session"): node for node in self.read("runs/7/sessions.json")["sessions"]}

    def states(self):
        return {session: node["state"] for session, node in self.tree().items()}

    def test_each_session_says_where_and_how_it_ran_and_what_is_not_recorded(self):
        self.run_of("s1", "s2", "s3", "s4", phase="verify", ended_sessions=["s1", "s2", "s3"],
                    phases_of={"s1": ["grill", "plan"], "s2": ["build"], "s3": ["verify"], "s4": ["verify"]},
                    hosts={"s1": "claude", "s2": "claude", "s3": "codex"},
                    stats={"s1": {"agents": [{"id": "s1", "tokens": {"peak": 900}},
                                             {"id": "agent-a", "tokens": {"peak": 40}}]}})
        self.events("s1", dict(SAID, model="old-model", folder="/w/one"), dict(SAID, model="new-model"))
        self.events("agent-a", SAID, OVER, parent="s1")
        self.events("agent-b", SAID, parent="s1")
        for session in ("s2", "s3", "s4"):
            self.events(session, SAID)
        shown = self.tree()
        self.assertEqual(list(shown), ["s1", "s2", "s3", "s4", "agent-a", "agent-b"])
        self.assertEqual(shown["s1"], {"parent": None, "state": "finished", "phases": ["grill", "plan"],
                                       "host": "claude", "model": "new-model", "folder": "/w/one", "context": 900})
        self.assertEqual(shown["agent-a"], {"parent": "s1", "state": "finished", "phases": [], "host": "claude",
                                            "model": None, "folder": None, "context": 40})
        self.assertEqual(shown["s4"], {"parent": None, "state": "in-session", "phases": ["verify"], "host": None,
                                       "model": None, "folder": None, "context": None})

    def test_a_helper_sits_beneath_its_starter_and_a_take_over_beside(self):
        self.run_of("s1", "s2", "s3", "s4", helpers=["s2", "s4"])
        self.events("s1", SAID)
        self.events("s2", {"event": "started", "by": "s1"}, SAID)
        self.events("s3", {"event": "started", "by": "s2"}, SAID)
        self.events("s4", {"event": "started", "by": "elsewhere"}, SAID)
        self.events("agent-a", SAID, parent="s2")
        self.events("agent-b", SAID, parent="agent-a")
        parents = {session: node["parent"] for session, node in self.tree().items()}
        self.assertEqual(parents, {"s1": None, "s2": "s1", "s3": None, "s4": None,
                                   "agent-a": "s2", "agent-b": "agent-a"})

    def test_a_session_is_finished_waiting_or_working(self):
        live = ["over", "asked", "answered", "failed", "resumed", "ended", "quiet"]
        self.run_of(*live, ended_sessions=["ended"], stay=live[:-2] + ["quiet"],
                    phases_of={session: ["build"] for session in live})
        self.events("over", SAID, OVER)
        self.events("asked", ASKED, {"event": "action", "call": "c2", "kind": "other", "detail": "x"},
                    dict(ANSWERED, call="c2"))
        self.events("answered", ASKED, ANSWERED)
        self.events("failed", {"event": "failed", "reason": "no"})
        self.events("resumed", OVER, {"event": "message", "author": "developer", "text": "go on"})
        self.events("ended", SAID, OVER)
        self.events("quiet", OVER, {"event": "started", "by": "over"})
        self.events("agent-a", SAID, OVER, parent="answered")
        self.events("agent-b", SAID, parent="answered")
        self.events("agent-c", SAID, parent="ended")
        self.assertEqual(self.states(), {
            "over": "waiting", "asked": "waiting", "answered": "in-session", "failed": "waiting",
            "resumed": "in-session", "ended": "finished", "quiet": "waiting",
            "agent-a": "finished", "agent-b": "in-session", "agent-c": "finished"})

    def test_the_run_page_counts_the_sessions_its_tree_shows(self):
        self.run_of("s1")
        self.events("s1", SAID, OVER)
        self.events("agent-a", SAID, parent="s1")
        counted = {run["run"]: run["sessions"] for run in self.read("runs.json")["runs"]}
        self.assertEqual(counted["7"], {"working": 1, "waiting": 1})
        self.assertEqual(sorted(self.states().values()), ["in-session", "waiting"])

    def test_a_spec_run_waiting_for_a_yes_shows_its_session_as_waiting(self):
        self.set_level(0)
        self.save("7-state.json", dict(spec("merged", done=STEPS[1:5]), sessions=["s1"]))
        self.events("s1", SAID)
        self.assertEqual(self.states(), {"s1": "waiting"})

    def test_a_row_added_to_a_transcript_shows_on_the_next_read(self):
        folder = os.path.join(self.home, "projects", "shop")
        os.makedirs(folder)
        self.run_of("s1")

        def write(uuid, kind, content, **more):
            row = {"type": kind, "uuid": uuid, "timestamp": "2026-12-01T10:00:00Z",
                   "message": {"id": uuid, "content": content, **more}}
            with open(os.path.join(folder, "s1.jsonl"), "a") as f:
                f.write(json.dumps(row) + "\n")

        write("u1", "user", "go")
        self.assertEqual(self.states(), {"s1": "in-session"})
        write("u2", "assistant", [{"type": "text", "text": "done"}], stop_reason="end_turn")
        self.assertEqual(self.states(), {"s1": "waiting"})
        shown = self.read("runs/7/sessions/s1.json")
        self.assertEqual([event["event"] for event in shown["events"]], ["message", "message", "finished"])

    def test_a_conversation_is_only_read_for_a_session_of_the_run(self):
        self.run_of("s1", "bare")
        self.events("s1", SAID)
        self.assertEqual(self.read("runs/7/sessions/s1.json")["events"][0]["text"], "hello")
        self.assertEqual(self.read("runs/7/sessions/bare.json")["session"], "bare")
        for path in ("runs/7/sessions/none.json", "runs/7/sessions/..%2f..%2f7-implement.json",
                     "runs/7/sessions/%2e%2e.json", "runs/7/sessions/s1/x", "runs/none/sessions.json",
                     "runs/none/sessions/s1.json"):
            with self.subTest(path):
                self.assertEqual(self.get(self.home_page + path)[0], 404)

    def after(self, session, event):
        return self.read(f"runs/7/sessions/{session}/after/{quote(event, safe='')}.json")

    def test_two_sessions_streaming_together_each_carry_on_with_only_their_own_new_events(self):
        self.run_of("s1", "s2")
        seen = {"s1": [], "s2": []}
        for turn in range(3):
            for session in seen:
                self.events(session, dict(SAID, id=f"{session}-{turn}:0", text=f"{session} says {turn}"),
                            {"event": "action", "id": f"{session}-c{turn}", "call": f"{session}-c{turn}",
                             "kind": "command", "detail": "ls"})
            for session, had in seen.items():
                last = had[-1] if had else None
                shown = self.after(session, last) if last else self.read(f"runs/7/sessions/{session}.json")
                self.assertEqual(shown["after"], last)
                had += [event["id"] for event in shown["events"]]
        for session, had in seen.items():
            self.assertEqual(had, [f"{session}-{kind}" for turn in range(3) for kind in (f"{turn}:0", f"c{turn}")])
            self.assertEqual(self.after(session, had[-1])["events"], [])

    def test_carrying_on_from_an_event_it_does_not_have_gives_the_whole_conversation(self):
        self.run_of("s1", "s2")
        self.events("s1", SAID)
        self.events("s2", SAID)
        shown = self.after("s1", "s2:0")
        self.assertEqual((shown["after"], [event["id"] for event in shown["events"]]), (None, ["s1:0"]))
        for path in ("runs/7/sessions/none/after/s1:0.json", "runs/7/sessions/s1/after/s1:0",
                     "runs/7/sessions/s1/after/.json", "runs/7/sessions/s1/after/a/b.json"):
            with self.subTest(path):
                self.assertEqual(self.get(self.home_page + path)[0], 404)

    def test_a_finished_run_shows_nothing_its_sessions_did_after_it_finished(self):
        times = ["2026-12-01T10:00:00.000Z", "2026-12-01T10:00:05.900Z", "2026-12-01T10:00:06.000Z",
                 "2026-12-02T09:00:00Z"]
        rows = [dict(SAID, id=str(at), time=time) for at, time in enumerate(times)]
        self.events("s1", *rows[:2])
        for finish, kept in (({"finishedAt": "2026-12-01T10:00:05+00:00", "finished": "2026-12-01"}, 2),
                             ({"finished": "2026-12-01"}, 3), ({}, 4)):
            with self.subTest(finish):
                self.run_of("s1", **finish)
                if len(rows) > 2:
                    self.events("s1", *rows[2:])
                    del rows[2:]
                shown = [event["id"] for event in self.read("runs/7/sessions/s1.json")["events"]]
                self.assertEqual(shown, ["0", "1", "2", "3"][:kept])
                carried_on = [event["id"] for event in self.after("s1", "0")["events"]]
                self.assertEqual(carried_on, shown[1:])

    def test_a_finished_run_still_says_why_a_session_could_not_be_read(self):
        self.run_of("s1", "s2", finishedAt="2026-12-01T10:00:05+00:00")
        late = {"event": "gap", "reason": "no transcript", "time": "2026-12-03T10:00:00Z"}
        self.events("s1", late)
        self.events("s2", SAID, late)
        shown = [[event["event"] for event in self.read(f"runs/7/sessions/{session}.json")["events"]]
                 for session in ("s1", "s2")]
        self.assertEqual(shown, [["gap"], ["message"]])

    def test_a_session_has_a_page(self):
        self.run_of("s1")
        home = self.get(self.home_page)
        shown = self.get(f"{self.home_page}runs/7/sessions/s1")
        self.assertEqual((shown[0], shown[2]), (home[0], home[2]))


if __name__ == "__main__":
    unittest.main()
