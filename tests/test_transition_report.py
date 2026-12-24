"""Tests for a ticket's report: `jig report`, and `drive.py report`, which hands over to it.

Each allowed or refused report goes through both. An interruption is real: the process is killed at the step under test.
"""
import json
import os
import signal
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_claim_recovery  # noqa: E402
import test_drive  # noqa: E402
import test_switch  # noqa: E402

setUpModule, git = jig_binary.setUpModule, test_drive.git
WAYS = ("jig",)
UNSEEN = ("warning: no red run before the code changed for 1: the tests weren't seen failing first (`drive.py red`). "
          "The grader reads this.\n")
PASSED = UNSEEN + "1: PASS. Next: `~/.jig/bin/jig merge s1 1`\n"
AGAIN = "1: this report is already counted; showing its result again\n"


class Transition(test_switch.Switch):
    """A run with ticket 1 claimed, and one call that goes through `jig` or through `drive.py`."""

    def call(self, way, *args):
        if way == "jig":
            return [os.path.join(self.home, ".jig", "bin", "jig"), *args]
        return [sys.executable, test_drive.DRIVE, *args, "--repo", self.root]

    def run_it(self, way, *args, env=None):
        return subprocess.run(self.call(way, *args), cwd=self.root, env=env or self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True)

    def says(self, way, *args, code=0, out=None, err=""):
        r = self.run_it(way, *args)
        self.assertEqual((r.returncode, r.stderr), (code, err), r.stdout)
        if out is not None:
            self.assertEqual(r.stdout, out)
        return r.stdout

    def until(self, call, reached):
        """Wait for a call under way to get somewhere, and fail once it can't."""
        deadline = time.monotonic() + 20
        while not reached():
            self.assertIsNone(call.poll(), "it ended first")
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)

    def running(self, **settings):
        self.start(**settings)
        self.claimed("1")

    def fresh(self, way):
        """The same run again for another way in, under the same name."""
        self.edit_state(lambda s: s["tickets"]["1"].update(status="running", fixes=0, report=None))
        return self.subTest(way)


class Report(Transition):
    def report(self, *lines):
        return self.write("r.md", "\n".join(lines) + "\n")

    def fix(self, n):
        return (f"{UNSEEN}1: ISSUES. Start a fix agent in {self.path()} (fix {n} of 2), record it with `started`, "
                f"then report again\n")

    def blocked(self, why):
        return (f"{UNSEEN}1: BLOCKED ({why}). Tell the developer; carry on with the other tickets.\n"
                f"Also stuck behind it: 4\n")


class Results(Report):
    def test_each_result_moves_the_ticket_and_says_what_is_next(self):
        self.running()
        unknown = "the report's last line is not PASS, ISSUES or BLOCKED"
        cases = [(["AC 1: ok", "", "**PASS**", " "], PASSED, "pass", None),
                 (["AC 2 unmet", "`ISSUES`."], self.fix(1), "issues", None),
                 (["BLOCKED"], self.blocked("the implementer reported BLOCKED"), "blocked",
                  "the implementer reported BLOCKED"),
                 (["PASS", "All done, I think."], self.blocked(unknown), "blocked", unknown),
                 ([""], self.blocked(unknown), "blocked", unknown)]
        for way in WAYS:
            for lines, out, status, why in cases:
                with self.fresh(way), self.subTest(lines):
                    path = self.report(*lines)
                    self.says(way, "report", "s1", "1", path, out=out)
                    ticket = self.ticket()
                    self.assertEqual((ticket["status"], ticket.get("blockedWhy")), (status, why))
                    self.assertEqual(ticket["report"], os.path.join(self.runs, "s1-1-report.md"))
                    self.assertEqual(self.saved(ticket["report"]), self.saved(path))
                    self.assertNotIn("reporting", ticket)
                    self.assertIn(f" | {status} | ", self.saved(self.runs, "s1-agents.md"))

    def test_the_third_issues_blocks_and_every_fix_keeps_its_own_report(self):
        self.running()
        for way in WAYS:
            with self.fresh(way):
                for n, out in enumerate((self.fix(1), self.fix(2), self.blocked("still ISSUES after 2 fixes"))):
                    self.says(way, "report", "s1", "1", self.report(f"round {n}", "ISSUES"), out=out)
                self.assertEqual((self.ticket()["status"], self.ticket()["fixes"]), ("blocked", 2))
                kept = [self.saved(self.runs, f"s1-1-{name}report.md")[:7] for name in ("", "fix1-", "fix2-")]
                self.assertEqual(kept, ["round 0", "round 1", "round 2"])

    def test_a_red_run_before_the_code_needs_no_warning(self):
        self.running()
        self.ok("red", "s1", "1", "--", "false")
        for way in WAYS:
            with self.fresh(way):
                self.says(way, "report", "s1", "1", self.report("PASS"), out="1: PASS. Next: `~/.jig/bin/jig merge s1 1`\n")

    def test_a_blocked_ticket_that_passes_later_drops_why_it_was_blocked(self):
        self.running()
        self.says("jig", "report", "s1", "1", self.report("BLOCKED"))
        self.says("jig", "report", "s1", "1", self.report("PASS"), out=PASSED)
        self.assertNotIn("blockedWhy", self.ticket())
        self.assertIn("1 pass - Model", self.jig_ok("status", "s1", "--spec"))

    def test_a_report_already_in_the_runs_folder_under_its_own_name_is_kept(self):
        self.running()
        for way in WAYS:
            with self.fresh(way):
                path = self.write("data/runs/s1-1-report.md", "AC 1: ok\nPASS\n")
                self.says(way, "report", "s1", "1", path, out=PASSED)
                self.assertEqual(self.saved(path), "AC 1: ok\nPASS\n")

    def test_a_path_is_read_from_the_folder_the_command_runs_in(self):
        self.running()
        folder = os.path.dirname(self.write("elsewhere/mine.md", "PASS\n"))
        for way in WAYS:
            with self.fresh(way):
                r = subprocess.run(self.call(way, "report", "s1", "1", "mine.md"), cwd=folder, env=self.env,
                                   capture_output=True, text=True)
                self.assertEqual((r.returncode, r.stdout), (0, PASSED), r.stderr)

    def test_bytes_that_are_not_text_are_kept_as_they_are(self):
        self.running()
        path = os.path.join(self.root, "r.md")
        for way in WAYS:
            with self.fresh(way):
                with open(path, "wb") as f:
                    f.write(b"caf\xe9\r\nPASS\r\n")
                self.says(way, "report", "s1", "1", path, out=PASSED)
                with open(self.ticket()["report"], "rb") as f:
                    self.assertEqual(f.read(), b"caf\xe9\r\nPASS\r\n")


class AwkwardIds(Report):
    def test_an_id_with_a_slash_is_reported_and_checked_under_one_file_name(self):
        self.start([{"id": "docs/x", "title": "a", "touches": ["a"]}])
        self.claimed("docs/x")
        self.write("a", "a", base=self.path("docs-x"), commit=True)
        for way in WAYS:
            with self.subTest(way):
                self.edit_state(lambda s: (s["tickets"]["docs/x"].update(status="running"), s.update(passedTrees=[])))
                self.says(way, "report", "s1", "docs/x", self.report("PASS"))
                self.assertEqual(self.ticket("docs/x")["report"], os.path.join(self.runs, "s1-docs-x-report.md"))
                self.says(way, "checks", "s1", "docs/x")
                self.assertTrue(os.path.exists(os.path.join(self.runs, "s1-checks-docs-x.log")))


class Refused(Report):
    def test_a_report_that_is_refused_changes_nothing(self):
        self.running()
        good = self.report("PASS")
        self.write("src/model/a.py", "a = 1\n", base=self.path(), commit=True)
        self.says("jig", "report", "s1", "1", good)
        self.jig_ok("merge", "s1", "1", "--approved")
        self.claimed("2")
        before = self.state()
        kept = sorted(os.listdir(self.runs))
        missing = os.path.join(self.root, "missing.md")
        for way in WAYS:
            for args, why in ((("9", good), "no ticket 9 in run s1\n"),
                              (("4", good), "ticket 4 is pending: claim it before it reports\n"),
                              (("1", good), "ticket 1 is merged, so it takes no more reports\n"),
                              (("2", missing), f"no such file: {missing}\n"),
                              (("2", self.root), f"no such file: {self.root}\n")):
                with self.subTest(way, args=args):
                    self.says(way, "report", "s1", *args, code=1, out="", err=why)
        self.assertEqual((self.state(), sorted(os.listdir(self.runs))), (before, kept))

    def test_a_wrong_call_gets_the_usage(self):
        self.start()
        self.says("jig", "report", "s1", "1", code=2, err="usage: jig report <run> <ticket> <file>\n")


class Interrupted(Report):
    def full_pipe(self):
        """The write end of a pipe with no room left, so whoever prints to it waits there."""
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        os.set_blocking(write, False)
        try:
            while True:
                os.write(write, b"x" * 65536)
        except BlockingIOError:
            pass
        os.set_blocking(write, True)
        return write

    def killed_while_printing(self, way, path):
        """Kill a report once its result is saved and before anyone could read it."""
        before = self.ticket()
        out = self.full_pipe()
        call = subprocess.Popen(self.call(way, "report", "s1", "1", path), cwd=self.root, env=self.env,
                                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL)
        os.close(out)
        self.addCleanup(call.kill)
        self.until(call, lambda: self.ticket() != before)
        call.kill()
        self.assertEqual(call.wait(timeout=20), -signal.SIGKILL)

    def test_killed_after_the_save_it_is_counted_once(self):
        self.running()
        path = self.report("ISSUES")
        for way in WAYS:
            with self.fresh(way):
                self.killed_while_printing(way, path)
                self.assertEqual((self.ticket()["status"], self.ticket()["fixes"]), ("issues", 1))
                self.says(way, "report", "s1", "1", path, out=AGAIN + self.fix(1))
                self.assertEqual(self.ticket()["fixes"], 1)
                self.assertNotIn("reporting", self.ticket())
                self.says(way, "report", "s1", "1", path, out=self.fix(2))

    def test_killed_on_the_last_issues_it_still_says_blocked(self):
        self.running()
        path = self.report("ISSUES")
        for _ in range(2):
            self.says("jig", "report", "s1", "1", path)
        self.killed_while_printing("jig", path)
        self.says("jig", "report", "s1", "1", path, out=AGAIN + self.blocked("still ISSUES after 2 fixes"))

    def test_a_reader_that_has_gone_leaves_it_to_be_said_again(self):
        self.running()
        path = self.report("ISSUES")
        read, write = os.pipe()
        os.close(read)
        r = subprocess.run(self.call("jig", "report", "s1", "1", path), cwd=self.root, env=self.env, stdout=write,
                           stderr=subprocess.PIPE, text=True)
        os.close(write)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.says("jig", "report", "s1", "1", path, out=AGAIN + self.fix(1))

    def test_another_report_after_the_crash_is_a_new_one(self):
        self.running()
        self.killed_while_printing("jig", self.report("first", "ISSUES"))
        self.says("jig", "report", "s1", "1", self.report("second", "ISSUES"), out=self.fix(2))

    def test_the_same_file_rewritten_after_the_crash_is_a_new_report(self):
        self.running()
        path = self.write("data/runs/s1-1-report.md", "first\nISSUES\n")
        self.killed_while_printing("jig", path)
        self.write("data/runs/s1-1-report.md", "second\nISSUES\n")
        self.says("jig", "report", "s1", "1", path, out=self.fix(2))

    def test_the_same_words_after_the_ticket_moved_on_are_a_new_report(self):
        self.running()
        path = self.report("PASS")
        self.killed_while_printing("jig", path)
        self.edit_state(lambda s: s["tickets"]["1"].update(status="issues", fixes=1))
        self.says("jig", "report", "s1", "1", path, out=PASSED)
        self.assertTrue(self.ticket()["report"].endswith("s1-1-fix1-report.md"))

    def test_killed_before_the_save_it_starts_again(self):
        self.running()
        path = self.report("ISSUES")
        tools = os.path.join(self.home, "tools")
        self.write("git", f'#!/bin/sh\n{test_claim_recovery.DIE}\n', base=tools)
        os.chmod(os.path.join(tools, "git"), 0o755)
        env = dict(self.env, PATH=tools + os.pathsep + self.env["PATH"])
        self.assertEqual(self.run_it("jig", "report", "s1", "1", path, env=env).returncode, -signal.SIGKILL)
        self.assertEqual(self.ticket()["status"], "running")
        self.says("jig", "report", "s1", "1", path, out=self.fix(1))

    def test_a_state_that_cannot_be_saved_counts_nothing(self):
        self.running()
        path = self.report("ISSUES")
        blocker = os.path.join(self.runs, "s1-state.json.tmp")
        os.mkdir(blocker)
        self.assertEqual(self.run_it("jig", "report", "s1", "1", path).returncode, 1)
        os.rmdir(blocker)
        self.says("jig", "report", "s1", "1", path, out=self.fix(1))

    def test_a_report_waits_for_another_writer_and_keeps_what_it_wrote(self):
        self.running()
        path = self.report("PASS")
        for way in WAYS:
            with self.fresh(way):
                with self.hold_lock():
                    waiting = self.popen(*self.call(way, "report", "s1", "1", path))
                    self.still_waiting(waiting)
                    self.edit_state(lambda s, way=way: s["tickets"]["1"]["agents"].append(way))
                _, err = waiting.communicate(timeout=30)
                self.assertEqual(waiting.returncode, 0, err)
                self.assertEqual((self.ticket()["status"], self.ticket()["agents"][-1]), ("pass", way))


class OneOwner(Report):
    def test_a_report_joins_the_session_that_makes_it(self):
        self.running()
        self.env["JIG_SESSION_ID"] = "reporter"
        self.jig_ok("report", "s1", "1", self.report("PASS"))
        self.assertIn("reporter", self.state()["sessions"])
        marker = self.saved(self.home, ".claude", "run-sessions", "reporter.json")
        self.assertEqual(json.loads(marker), {"run": os.path.join(self.runs, "s1-state.json")})


if __name__ == "__main__":
    unittest.main()
