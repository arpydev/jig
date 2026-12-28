"""Tests for reading a run's saved events: `jig events <run> --print`, one session of it, and following one."""
import json
import os
import shutil
import subprocess
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_events  # noqa: E402

setUpModule = jig_binary.setUpModule


def said(uuid, second, fraction=".000"):
    row = test_events.row(uuid, [{"type": "text", "text": f"said in {uuid}"}])
    return {**row, "timestamp": f"2026-12-27T10:00:{second:02}{fraction}Z"}


class Printing(test_events.Copying):
    def setUp(self):
        super().setUp()
        self.ok("start", "7")

    def printed(self, *args):
        r = self.events("7", "--print", *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [json.loads(line) for line in r.stdout.splitlines()], r.stderr

    def ids(self, *args):
        return [event["id"] for event in self.printed(*args)[0]]


class Print(Printing):
    def setUp(self):
        super().setUp()
        self.ok("start", "7", session="s2")
        self.transcript("s2", said("b1", 2), said("b2", 5))
        self.transcript("s1", said("a1", 1), said("a2", 4, ""), said("a3", 4, ".500"))
        self.transcript("s1/subagents/agent-x", said("x1", 3))

    def test_a_whole_run_is_printed_in_time_order(self):
        events, notes = self.printed()
        self.assertEqual([(e["session"], e["id"]) for e in events],
                         [("s1", "a1:0"), ("s2", "b1:0"), ("agent-x", "x1:0"), ("s1", "a2:0"), ("s1", "a3:0"),
                          ("s2", "b2:0")])
        self.assertEqual((events[2]["parentSession"], events[2]["text"], notes), ("s1", "said in x1", ""))

    def test_one_session_or_one_subagent_is_printed_on_its_own(self):
        self.assertEqual(self.ids("--session", "s1"), ["a1:0", "a2:0", "a3:0"])
        self.assertEqual(self.ids("--session", "agent-x"), ["x1:0"])

    def test_events_are_printed_after_the_transcripts_and_the_worktree_are_deleted(self):
        worktree = os.path.join(self.root, "wt")
        ident = ("-c", "user.email=t@example.invalid", "-c", "user.name=t")
        for args in (["commit", "-q", "--allow-empty", "-m", "init"], ["worktree", "add", "-q", worktree]):
            subprocess.run(["git", "-C", self.root, *ident, *args], check=True)
        before = self.ids()
        shutil.rmtree(os.path.join(self.home, "projects"))
        shutil.rmtree(worktree)
        self.assertEqual(self.ids(), before)
        self.assertEqual(self.ids("--session", "s1"), ["a1:0", "a2:0", "a3:0"])

    def test_events_already_saved_are_printed_when_new_ones_cannot_be_copied(self):
        before = self.ids()
        lock = os.path.join(self.runs, "7-events", ".lock")
        os.remove(lock)
        os.mkdir(lock)
        self.transcript("s1", said("a4", 9))
        events, notes = self.printed()
        self.assertEqual([e["id"] for e in events], before)
        self.assertIn("can't copy the run's events", notes)


class Missing(Printing):
    def test_a_gap_is_printed_with_its_reason(self):
        self.transcript("s1", said("a1", 1), "{broken", said("a2", 2))
        for args in ((), ("--session", "s1")):
            events, _ = self.printed(*args)
            self.assertEqual([(e["event"], e.get("reason")) for e in events],
                             [("message", None), ("gap", "a row can't be read"), ("message", None)])

    def test_a_session_with_no_saved_events_says_so(self):
        self.ok("start", "7", session="s2")
        self.transcript("s1", said("a1", 1))
        self.transcript("s2")
        events, notes = self.printed()
        self.assertEqual(([e["id"] for e in events], notes), (["a1:0"], "session s2 has no saved events\n"))
        self.assertEqual(self.printed("--session", "s2"), ([], "session s2 has no saved events\n"))
        self.transcript("s1/subagents/agent-x")
        self.assertEqual(self.printed("--session", "agent-x"), ([], "session agent-x has no saved events\n"))

    def test_a_session_an_event_or_a_run_it_does_not_know_is_refused(self):
        self.transcript("s1", said("a1", 1))
        for args, problem in ((("7", "--print", "--session", "s9"), "no session s9 in run 7"),
                              (("7", "--print", "--session", "../7-events/s1"), "no session"),
                              (("7", "--print", "--session", "s1", "--after", "z"), "no saved event z in session s1"),
                              (("8", "--print"), "no run 8")):
            r = self.events(*args)
            self.assertEqual((r.returncode, r.stdout), (1, ""), args)
            self.assertIn(problem, r.stderr)

    def test_following_and_carrying_on_need_a_session(self):
        for args in (["--follow"], ["--after", "a1:0"], ["--session"], ["--session", "s1", "--session", "s1"]):
            r = self.events("7", "--print", *args)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn("usage: jig events", r.stderr)


class Follow(Printing):
    def following(self, session, *args):
        command = [jig_binary.BINARY, "events", "7", "--print", "--session", session, "--follow", *args]
        reader = subprocess.Popen(command, cwd=self.root, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True)
        self.addCleanup(reader.communicate)
        self.addCleanup(reader.kill)
        return reader

    def next(self, reader):
        """The next event's ID. A reader that prints nothing is killed, so its test fails instead of hanging."""
        late = threading.Timer(20, reader.kill)
        late.start()
        line = reader.stdout.readline()
        late.cancel()
        self.assertTrue(line, "the follower printed nothing more")
        return json.loads(line)["id"]

    def test_each_event_is_printed_as_it_is_written(self):
        self.transcript("s1", said("a1", 1))
        reader = self.following("s1")
        self.assertEqual(self.next(reader), "a1:0")
        self.transcript("s2", said("b1", 2))
        for uuid in ("a2", "a3"):
            self.transcript("s1", said(uuid, 3))
            self.assertEqual(self.next(reader), f"{uuid}:0")

    def test_a_working_subagent_is_followed(self):
        self.transcript("s1", said("a1", 1))
        self.transcript("s1/subagents/agent-x", said("x1", 2))
        reader = self.following("agent-x")
        self.assertEqual(self.next(reader), "x1:0")
        self.transcript("s1/subagents/agent-x", said("x2", 3))
        self.assertEqual(self.next(reader), "x2:0")

    def test_carrying_on_from_an_event_repeats_nothing_and_misses_nothing(self):
        self.transcript("s1", said("a1", 1), said("a2", 2))
        reader = self.following("s1")
        self.assertEqual([self.next(reader), self.next(reader)], ["a1:0", "a2:0"])
        reader.kill()
        self.transcript("s1", said("a3", 3), said("a4", 1))
        reader = self.following("s1", "--after", "a2:0")
        self.assertEqual([self.next(reader), self.next(reader)], ["a3:0", "a4:0"])
        self.transcript("s1", said("a5", 5))
        self.assertEqual(self.next(reader), "a5:0")
        self.assertEqual(self.ids("--session", "s1", "--after", "a3:0"), ["a4:0", "a5:0"])

    def test_a_session_with_nothing_saved_yet_says_so_and_is_followed(self):
        self.transcript("s1")
        reader = self.following("s1")
        self.assertEqual(reader.stderr.readline(), "session s1 has no saved events\n")
        self.transcript("s1", said("a1", 1))
        self.assertEqual(self.next(reader), "a1:0")

    def test_it_stops_when_its_reader_has_gone(self):
        self.transcript("s1", said("a1", 1))
        reader = self.following("s1")
        self.next(reader)
        reader.stdout.close()
        reader.stdout = None
        self.transcript("s1", said("a2", 2))
        self.assertEqual(reader.wait(timeout=20), 1)


if __name__ == "__main__":
    unittest.main()
