"""The stats a stage end saves in its run's state: stage.py and drive.py, both hosts, and what may go wrong."""
import fcntl
import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jig_binary import CORE, setUpModule  # noqa: F401
import test_drive
from test_rollout import MAIN, MAIN_ID
from test_stage import GOOD_HANDOFF, StageBase
from test_timing import SECRET, bash, call, developer, reply, result, spent, with_usage

sys.path.insert(0, os.path.join(CORE, "skills", "retro", "scripts"))
import stage_stats  # noqa: E402
import timing  # noqa: E402

CODEX_HOME = os.path.join(CORE, "tests", "fixtures", "codex")
WARNING = "warning: this stage end saved no stats for session"


def lines(entries):
    return "".join(json.dumps(e) + "\n" for e in entries)


def work(name, hour="10"):
    """A session that takes a developer's message, runs a tool, starts a subagent and replies."""
    return [developer(f"{hour}:00:00", f"Build it with {SECRET}"),
            with_usage(bash(f"{hour}:00:05", f"{name}-a", f"cat {SECRET}.txt"), f"{name}-1", 100, 20, 7),
            result(f"{hour}:00:08", f"{name}-a", SECRET),
            with_usage(call(f"{hour}:00:10", f"{name}-b", "Agent", {"prompt": SECRET}), f"{name}-2", 200, 30, 9),
            result(f"{hour}:01:10", f"{name}-b", SECRET),
            with_usage(reply(f"{hour}:01:15", SECRET), f"{name}-3", 300, 40, 11)]


def write_session(home, name, entries, subagent=True):
    folder = Path(home) / "projects" / "project"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.jsonl"
    path.write_text(lines(entries))
    if subagent:
        beside = folder / name / "subagents"
        beside.mkdir(parents=True, exist_ok=True)
        (beside / "agent-0123456789.jsonl").write_text(lines([spent("10:00:30", f"{name}-sub", 50, 5, 3)]))
        (beside / "agent-0123456789.meta.json").write_text(json.dumps({"toolUseId": f"{name}-b"}))
    return path


def tokens(entry):
    return {a["name"]: (a["tokens"]["cache_read"], a["tokens"]["cache_write"], a["tokens"]["output"])
            for a in entry["agents"]}


class SingleTicket(StageBase):
    def setUp(self):
        super().setUp()
        self.env["CODEX_HOME"] = CODEX_HOME

    def stats(self):
        return self.state().get("stats", {})

    def test_a_claude_sessions_tokens_and_timing_are_saved_with_its_subagents(self):
        path = write_session(self.home, "s1", work("s1"))
        self.begin()
        self.assertEqual(self.stats(), {}, "nothing is saved before a stage ends")
        self.assertNotIn("warning", self.stage("advance", "7", "plan").stderr)
        entry = self.stats()["s1"]
        self.assertEqual(tokens(entry), {"s1": (600, 90, 27), "agent-01234567": (50, 5, 3)})
        found = timing.totals(stage_stats.decoded("s1", entry))
        self.assertEqual(found["lanes"], timing.analyse([str(path)])["lanes"])
        self.assertEqual(found["lanes"]["tool"], 3)

    def test_a_codex_sessions_tokens_and_timing_are_saved_with_its_subagents(self):
        self.ok("start", "7", "--host", "codex", session=MAIN_ID)
        self.ok("knowledge", "7", "src/", session=MAIN_ID)
        self.ok("about", "7", "feature", "Greet by name", session=MAIN_ID)
        self.ok("advance", "7", "plan", session=MAIN_ID)
        entry = self.stats()[MAIN_ID]
        self.assertEqual(tokens(entry), {"0000a001": (7600, 2400, 190), "0000a002": (100, 400, 40)})
        found = timing.totals(stage_stats.decoded(MAIN_ID, entry))
        self.assertEqual(found["lanes"], timing.analyse([MAIN])["lanes"])

    def test_every_kind_of_stage_end_replaces_the_sessions_entry(self):
        entries = work("s1")
        write_session(self.home, "s1", entries)
        self.begin()
        self.ok("stay", "7")
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is plan"))
        ends = [("advance", "7", "build"), ("advance", "7", "review"), ("advance", "7", "verify"),
                ("advance", "7", "retro", "--no-pr", "a test"),
                ("finish", "7"), ("finish", "7"), ("reopen", "7", "plan")]
        for n, end in enumerate(ends, 1):
            with self.subTest(end=end[0], n=n):
                entries.append(spent(f"11:{n:02d}:00", f"more-{n}", 1000, 0, 1))
                write_session(self.home, "s1", entries)
                self.ok(*end)
                self.assertEqual(list(self.stats()), ["s1"])
                self.assertEqual(tokens(self.stats()["s1"]),
                                 {"s1": (600 + 1000 * n, 90, 27 + n), "agent-01234567": (50, 5, 3)})

    def test_a_refused_stage_end_saves_nothing(self):
        write_session(self.home, "s1", work("s1"))
        self.begin()
        self.assertNotIn(WARNING, self.refused("advance", "7", "build"))
        self.assertEqual(self.stats(), {})

    def test_no_prompt_command_or_result_is_saved(self):
        write_session(self.home, "s1", work("s1"))
        self.begin()
        self.ok("advance", "7", "plan")
        text = json.dumps(self.stats())
        self.assertNotIn(SECRET, text)
        self.assertNotIn("Build it", text)

    def test_the_next_session_keeps_the_stats_and_jig_still_reads_the_run(self):
        write_session(self.home, "s1", work("s1"))
        self.begin()
        self.handover("build")
        saved = self.stats()
        self.assertEqual(list(saved), ["s1"])
        self.ok("start", "7", session="s2")
        self.record(session="s2")
        self.assertEqual(self.stats(), saved)

    def test_a_state_read_before_the_stats_were_saved_does_not_drop_them(self):
        write_session(self.home, "s1", work("s1"))
        self.begin()
        old = self.state()
        self.ok("advance", "7", "plan")
        saved = self.stats()
        path = os.path.join(self.runs, "7-implement.json")
        stage_stats.keep_stats(path, dict(old, note="later"))
        self.assertEqual((self.stats(), self.state()["note"]), (saved, "later"))


class Failures(StageBase):
    """Each stage still ends, with exit 0 and one warning."""

    def setUp(self):
        super().setUp()
        self.env["CODEX_HOME"] = os.path.join(self.root, "no-codex")
        self.begin()

    def ends_with_one_warning(self, *says):
        r = self.stage("advance", "7", "plan")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["phase"], "plan")
        self.assertIn("plan phase", r.stdout)
        self.assertEqual(r.stderr.count("\n"), 1, r.stderr)
        self.assertTrue(r.stderr.startswith(f"{WARNING} s1: "), r.stderr)
        for text in says:
            self.assertIn(text, r.stderr)
        self.assertNotIn("stats", self.state())

    def test_no_transcript(self):
        self.ends_with_one_warning("No such transcript: s1")

    @unittest.skipIf(os.geteuid() == 0, "root reads every file")
    def test_a_transcript_that_cannot_be_read(self):
        path = write_session(self.home, "s1", work("s1"))
        path.chmod(0)
        self.ends_with_one_warning("Permission denied")

    def test_a_format_the_readers_do_not_know(self):
        for entries in ([], [{"kind": "turn", "text": "hello"}], [developer("10:00:00", "Hello")]):
            with self.subTest(entries=entries):
                write_session(self.home, "s1", entries, subagent=False)
                self.ends_with_one_warning("holds nothing the stats readers know")
                self.ok("advance", "7", "grill")

    def test_a_reader_that_crashes(self):
        write_session(self.home, "s1", [dict(developer("10:00:00", "Hello"), timestamp="yesterday")])
        self.ends_with_one_warning("yesterday")

    def test_another_session_that_cannot_be_read_does_not_matter(self):
        write_session(self.home, "s1", work("s1"))
        write_session(self.home, "s2", [dict(developer("10:00:00", "Hello"), timestamp="yesterday")])
        self.ok("start", "7", session="s2")
        self.assertEqual(self.stage("advance", "7", "plan").stderr, "")
        self.assertEqual(list(self.state()["stats"]), ["s1"])


class Saving(StageBase):
    """save() itself, on a run with an entry from an earlier stage end."""

    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.runs, "7-implement.json")
        os.makedirs(self.runs)
        self.before = {"phase": "plan", "sessions": ["s1"], "stats": {"s1": {"until": 1, "agents": []}}}
        with open(self.path, "w") as f:
            json.dump(self.before, f)
        patched = mock.patch.dict(os.environ, {"CLAUDE_HOME": self.home, "CODEX_HOME": self.root})
        patched.start()
        self.addCleanup(patched.stop)

    def test_a_slow_read_is_given_up_without_ever_holding_the_lock_and_keeps_the_earlier_entry(self):
        folder = Path(self.home) / "projects" / "project"
        folder.mkdir(parents=True)
        os.mkfifo(folder / "s1.jsonl")
        with mock.patch("sys.stderr") as err:
            saving = threading.Thread(target=stage_stats.save, args=(self.path, "s1", 1.5))
            began = time.monotonic()
            saving.start()
            time.sleep(0.7)
            with open(os.path.join(self.runs, "7-state.lock"), "a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertTrue(saving.is_alive())
            saving.join(10)
        self.assertLess(time.monotonic() - began, 8)
        self.assertIn("took over 1.5 seconds", "".join(c.args[0] for c in err.write.call_args_list))
        self.assertEqual(self.state(), self.before)

    def test_what_others_saved_while_it_read_is_kept(self):
        def meanwhile(*_):
            with open(self.path, "w") as f:
                json.dump({**self.before, "phase": "build", "stats": {"s2": 2}}, f)
            return {"until": 3, "agents": []}

        with mock.patch.object(stage_stats, "read_apart", meanwhile):
            stage_stats.save(self.path, "s1")
        self.assertEqual(self.state(), {**self.before, "phase": "build",
                                        "stats": {"s2": 2, "s1": {"until": 3, "agents": []}}})

    def test_it_waits_for_whoever_holds_the_runs_lock(self):
        write_session(self.home, "s1", work("s1"))
        with open(os.path.join(self.runs, "7-state.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            saving = threading.Thread(target=stage_stats.save, args=(self.path, "s1"))
            saving.start()
            saving.join(2)
            self.assertTrue(saving.is_alive())
            self.assertEqual(self.state(), self.before)
            fcntl.flock(lock, fcntl.LOCK_UN)
            saving.join(10)
        self.assertEqual(self.state()["stats"]["s1"]["agents"][0]["name"], "s1")


class SpecRun(test_drive.RunRepo):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp.name, "home")
        self.env.update(CLAUDE_HOME=self.home, CODEX_HOME=CODEX_HOME)

    def begin(self, session):
        self.env["JIG_SESSION_ID"] = session
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")

    def test_done_saves_each_hosts_session_once(self):
        for session, name, expected in (("lead", "lead", (600, 90, 27)), (MAIN_ID, "0000a001", (7600, 2400, 190))):
            with self.subTest(session=session):
                write_session(self.home, "lead", work("lead"))
                if os.path.isdir(self.runs):
                    self.env["JIG_SESSION_ID"] = session
                else:
                    self.begin(session)
                for _ in range(2):
                    self.assertEqual(self.drive("done", "s1", "tickets").stderr, "")
                self.assertEqual(tokens(self.state()["stats"][session])[name], expected)
        self.assertEqual(list(self.state()["stats"]), ["lead", MAIN_ID])

    def test_only_done_saves_stats_and_every_later_command_keeps_them(self):
        write_session(self.home, "lead", work("lead"))
        self.begin("lead")
        self.ok("skip", "s1", "explore", "--reason", "known code")
        self.assertNotIn("stats", self.state())
        self.ok("done", "s1", "tickets")
        saved = self.state()["stats"]
        self.started_ticket("1")
        self.jig_ok("checks", "s1", "1")
        self.jig_ok("merge", "s1", "1", "--approved")
        self.ok("note", "s1", "open", "nothing")
        self.jig_ok("status", "s1", "--spec")
        self.assertEqual(self.state()["tickets"]["1"]["status"], "merged")
        self.assertEqual(self.state()["stats"], saved)

    def test_the_step_a_done_call_ends_is_marked_though_it_has_no_result_yet(self):
        soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        ending = dict(bash("10:02:00", "end", "python3 -I skills/implement-spec/scripts/drive.py done s1 tickets"),
                      timestamp=soon)
        write_session(self.home, "lead", [*work("lead"), ending])
        self.begin("lead")
        self.ok("done", "s1", "tickets")
        found = timing.totals(stage_stats.decoded("lead", self.state()["stats"]["lead"]))
        self.assertEqual([name for name, _ in found["phases"]][:1], ["tickets"])

    def test_a_step_is_done_whatever_happens_to_its_stats(self):
        self.begin("nobody")
        for session, says in (("nobody", "No such transcript: nobody"), (None, "no session id")):
            with self.subTest(session=session):
                self.env["JIG_SESSION_ID"] = session or ""
                r = self.drive("done", "s1", "grade")
                self.assertEqual((r.returncode, self.state()["steps"]["grade"]), (0, {"state": "done"}))
                self.assertEqual(r.stderr.count(WARNING), 1)
                self.assertIn(says, r.stderr)


if __name__ == "__main__":
    unittest.main()
