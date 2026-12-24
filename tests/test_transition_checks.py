"""Tests for a run's checks: `jig checks`, and `drive.py checks`, which hands over to it.

A check that has to be caught part-way waits for a file named `release`, and says it has begun with one named `ready`.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_drive  # noqa: E402
import test_transition_report  # noqa: E402

setUpModule, git, WAYS = jig_binary.setUpModule, test_drive.git, test_transition_report.WAYS
SKIPPED = "checks skipped: tree {} already passed them in this run\n\nchecks passed in {}\n"
WAITS = ('M="{main}"; case "$PWD" in *{where}) echo ran >> "$M/ran"; touch "$M/ready"; n=0; '
         'until [ -e "$M/release" ] || [ $((n += 1)) -gt 600 ]; do sleep 0.05; done;; esac; test ! -e broken')
GRAPHS = test_drive.FIXTURES


class Checks(test_transition_report.Transition):
    def tree(self, cwd=None):
        return git("rev-parse", "HEAD^{tree}", cwd=cwd or self.path())

    def passed(self):
        return self.state()["passedTrees"]

    def forget(self, way):
        self.edit_state(lambda s: s.update(passedTrees=[]))
        return self.subTest(way)

    def log(self, where="1"):
        return os.path.join(self.runs, f"s1-checks-{where}.log")

    def result(self, word, where="1", cwd=None):
        return f"\nchecks {word} in {cwd or self.path()}; full output in {self.log(where)}\n"

    def use(self, command, worktreeSetup=""):
        """Change the checks command of a run under way; None takes the setting out."""
        settings = dict(test_drive.SETTINGS, runData="data", worktreeSetup=worktreeSetup, checks=command)
        if command is None:
            del settings["checks"]
        self.write(".claude/workflow.json", json.dumps(settings))


class ExactTree(Checks):
    def test_a_tree_that_passed_is_skipped_until_anything_changes(self):
        self.running(checks="echo seen; test ! -e broken")
        self.write("src/a.py", "a = 1\n", base=self.path(), commit=True)
        for way in WAYS:
            with self.forget(way):
                out = f"$ echo seen; test ! -e broken\n(in {self.path()})\n\nseen\n"
                self.says(way, "checks", "s1", "1", out=out + self.result("passed"))
                self.assertEqual(self.saved(self.log()), out)
                self.assertEqual(self.passed(), [self.tree()])
                self.says(way, "checks", "s1", "1", out=SKIPPED.format(self.tree()[:7], self.path()))
                self.write("src/a.py", "a = 2\n", base=self.path())
                self.says(way, "checks", "s1", "1", out=out + self.result("passed"))
                self.assertEqual(self.passed(), [self.tree()], "an edit that isn't committed has no tree to save")
                git("checkout", "-q", "src/a.py", cwd=self.path())
                self.write("broken", "", base=self.path())
                self.says(way, "checks", "s1", "1", code=1, out=out + self.result("FAILED"))
                os.remove(os.path.join(self.path(), "broken"))

    def test_a_committed_tree_that_fails_is_never_saved_and_runs_again(self):
        self.running(checks="test ! -e broken")
        self.write("broken", "", base=self.path(), commit=True)
        for way in WAYS:
            with self.forget(way):
                for _ in range(2):
                    out = f"$ test ! -e broken\n(in {self.path()})\n"
                    self.says(way, "checks", "s1", "1", code=1, out=out + self.result("FAILED"))
                    self.assertEqual(self.passed(), [])

    def test_without_a_ticket_the_integration_worktree_is_checked(self):
        self.running(checks="test -e .gitignore")
        integration = self.state()["worktree"]
        for way in WAYS:
            with self.forget(way):
                out = f"$ test -e .gitignore\n(in {integration})\n"
                self.says(way, "checks", "s1", out=out + self.result("passed", "integration", integration))
                self.assertEqual(self.passed(), [self.tree(integration)])

    def test_a_tree_the_checks_changed_as_they_ran_is_not_saved_as_passed(self):
        self.running()
        for name, command in (("an edit", "echo more >> .gitignore"),
                              ("a commit", "echo more >> .gitignore; git commit -qam more")):
            self.use(command)
            with self.forget(name):
                out = self.says("jig", "checks", "s1", "1")
                self.assertIn("The worktree changed while they ran, so no tree is saved as passed.", out)
                self.assertEqual(self.passed(), [])
                git("checkout", "-q", ".", cwd=self.path())

    def test_a_file_the_checks_leave_behind_does_not_lose_the_pass(self):
        self.running(checks="touch left-behind")
        tree = self.tree()
        self.edit_state(lambda s: s.update(passedTrees=[]))
        self.says("jig", "checks", "s1", "1")
        self.assertEqual(self.passed(), [tree])

    def test_a_tree_that_failed_on_its_own_loses_an_earlier_pass(self):
        self.running()
        self.write("notes.md", "local\n", base=self.path())
        tree = self.tree()
        self.assertEqual(self.passed(), [tree])
        self.use("test -e notes.md")
        out = self.says("jig", "checks", "s1", "1", code=1)
        self.assertIn("checks FAILED on the tracked tree without untracked files", out)
        self.assertEqual(self.passed(), [])

    def test_only_the_last_forty_lines_are_shown_and_all_are_saved(self):
        self.running(checks="seq 1 100; printf 'caf\\351\\n'")
        self.write("a", "a", base=self.path(), commit=True)
        for way in WAYS:
            with self.forget(way):
                shown = self.says(way, "checks", "s1", "1").split("\n\nchecks passed")[0].splitlines()
                self.assertEqual((len(shown), shown[0], shown[-2], shown[-1]), (40, "62", "100", "caf\ufffd"))
                self.assertIn("\n1\n2\n", self.saved(self.log()))

    def test_a_run_from_before_passes_were_saved_gets_its_list(self):
        self.running()
        self.edit_state(lambda s: s.pop("passedTrees"))
        self.says("jig", "checks", "s1", "1")
        self.assertEqual(self.passed(), [self.tree()])


class Surroundings(Checks):
    def test_the_checks_are_not_told_about_the_session_or_the_skills_that_ran_them(self):
        self.as_session("asker")
        self.running(checks="env | grep ^JIG_ || true")
        self.write("a", "a", base=self.path(), commit=True)
        for way in WAYS:
            with self.forget(way):
                shown = self.says(way, "checks", "s1", "1").split(")\n\n")[-1]
                self.assertEqual(shown.strip(), self.result("passed").strip())


class Refused(Checks):
    def test_checks_with_nowhere_to_run_stop_and_save_no_pass(self):
        self.running()
        before = self.state()
        for way in WAYS:
            with self.subTest(way):
                self.says(way, "checks", "s1", "9", code=1, out="", err="no ticket 9 in run s1\n")
                self.says(way, "checks", "s1", "2", code=1, out="", err="ticket 2 has no worktree yet\n")
        shutil.rmtree(self.path())
        for way in WAYS:
            with self.subTest(way):
                self.says(way, "checks", "s1", "1", code=1, out="", err=f"no worktree at {self.path()}\n")
        self.assertEqual(self.state(), before)

    def test_checks_that_cannot_be_run_are_not_a_pass(self):
        self.running()
        self.write("a", "a", base=self.path(), commit=True)
        before = self.passed()
        self.use(None)
        self.says("jig", "checks", "s1", "1", code=1, out="",
                  err="the checks couldn't run: checks.py: no `checks` in this repository's settings\n")
        self.assertEqual(self.passed(), before)


class Diagram(Checks):
    def setUp(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed: the diagram scripts need Node")
        super().setUp()
        self.running()

    def draw(self, which, after, *kind):
        return self.drive("diagram", "s1", which, os.path.join(GRAPHS, "current.json"), os.path.join(GRAPHS, after),
                          "--ticket", "1", *kind)

    def test_a_plan_diagram_needs_a_proof_that_matches_it(self):
        self.draw("plan", "expected.json")
        fix = "fix the code, or agree a new plan diagram with the developer (`drive.py diagram s1 plan`)"
        for way in WAYS:
            with self.subTest(way):
                self.says(way, "checks", "s1", "1", code=1, err="the proof diagram doesn't match the plan diagram: there "
                          f"is none yet (`drive.py diagram s1 proof`). If it then differs, {fix}.\n")
        self.draw("proof", "after-mismatch.json", "--kind", "call-tree")
        for way in WAYS:
            with self.subTest(way):
                r = self.run_it(way, "checks", "s1", "1")
                self.assertEqual(r.returncode, 1)
                self.assertIn("\nchecks passed in ", r.stdout)
                self.assertTrue(r.stderr.startswith("the proof diagram doesn't match the plan diagram:\n  "), r.stderr)
                self.assertIn("\n  changed edge Start -> Finish: mark removed, now unchanged\n", r.stderr)
                self.assertTrue(r.stderr.endswith(f"\nThen {fix}.\n"), r.stderr)
                self.says(way, "checks", "s1")
        self.draw("proof", "after-match.json", "--kind", "call-tree")
        for way in WAYS:
            self.says(way, "checks", "s1", "1")

    def test_a_comparison_that_cannot_run_is_not_a_match(self):
        self.draw("plan", "expected.json")
        self.draw("proof", "after-match.json", "--kind", "call-tree")
        tools = os.path.join(self.home, "tools")
        self.write("node", "#!/bin/sh\necho 'cannot find module' >&2\nexit 1\n", base=tools)
        os.chmod(os.path.join(tools, "node"), 0o755)
        r = self.run_it("jig", "checks", "s1", "1", env=dict(self.env, PATH=tools + os.pathsep + self.env["PATH"]))
        self.assertEqual((r.returncode, r.stderr), (2, "can't compare the diagrams: cannot find module\n"))


class Waiting(Checks):
    """A run whose checks can be caught while they run."""

    def waiting(self, where="s1-1", **settings):
        self.write("release", "")
        self.running(checks=WAITS.format(main=self.root, where=where), **settings)
        self.hold_again()
        self.write("ran", "")

    def hold_again(self):
        """Make the next checks wait, as nothing has been checked or released yet."""
        for name in ("release", "ready"):
            if os.path.exists(os.path.join(self.root, name)):
                os.remove(os.path.join(self.root, name))

    def begin(self, way, *where, command="checks"):
        call = subprocess.Popen(self.call(way, command, "s1", *where), cwd=self.root, env=self.env, text=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True)
        self.addCleanup(call.kill)
        self.addCleanup(call.stdout.close)
        self.addCleanup(call.stderr.close)
        self.until(call, lambda: os.path.exists(os.path.join(self.root, "ready")))
        return call

    def ends(self, call, code=0):
        out, err = call.communicate(timeout=30)
        self.assertEqual(call.returncode, code, out + err)
        return out

    def ran(self):
        return self.saved(self.root, "ran").count("ran")

    def kill(self, call, group):
        call.kill()
        if group:
            os.killpg(call.pid, signal.SIGKILL)
        self.assertEqual(call.wait(timeout=20), -signal.SIGKILL)
        os.remove(os.path.join(self.root, "ready"))


class PartWay(Waiting):
    def test_killed_part_way_no_tree_passes_and_the_next_try_runs_them_all(self):
        self.waiting()
        self.write("a", "a", base=self.path(), commit=True)
        for way in WAYS:
            with self.forget(way):
                runs = self.ran()
                self.kill(self.begin(way, "1"), group=True)
                self.assertEqual(self.passed(), [])
                again = self.begin(way, "1")
                self.assertEqual(self.passed(), [])
                self.write("release", "")
                self.assertIn("checks passed in", self.ends(again))
                self.assertEqual((self.ran(), self.passed()), (runs + 2, [self.tree()]))
                self.hold_again()

    def test_a_next_try_waits_for_checks_that_outlived_the_first(self):
        self.waiting()
        self.write("a", "a", base=self.path(), commit=True)
        self.edit_state(lambda s: s.update(passedTrees=[]))
        self.kill(self.begin("jig", "1"), group=False)
        again = self.popen(*self.call("jig", "checks", "s1", "1"))
        self.still_waiting(again)
        self.assertEqual(self.ran(), 1)
        self.write("release", "")
        self.ends(again)
        self.assertEqual((self.ran(), self.passed()), (2, [self.tree()]))

    def test_a_tree_being_checked_again_is_not_a_pass_until_it_finishes(self):
        self.waiting()
        tree = self.tree()
        self.assertEqual(self.passed(), [tree])
        failed = git("rev-parse", "--path-format=absolute", "--git-path", "workflow-checks-failed", cwd=self.path())
        with open(failed, "w") as f:
            f.write(tree + "\n")
        self.kill(self.begin("jig", "1"), group=True)
        self.assertEqual(self.passed(), [])

    def test_other_commands_carry_on_and_nothing_they_save_is_lost(self):
        self.waiting()
        self.write("a", "a", base=self.path(), commit=True)
        for way in WAYS:
            with self.forget(way):
                call = self.begin(way, "1")
                before = len(self.ticket().get("red", []))
                self.ok("started", "s1", "1", "--agent", way)
                self.ok("red", "s1", "1", "--", "false")
                self.ok("report", "s1", "1", self.write("r.md", "ISSUES\n"))
                fixes = self.ticket()["fixes"]
                self.assertIsNone(call.poll())
                self.write("release", "")
                self.ends(call)
                ticket = self.ticket()
                self.assertEqual((ticket["agents"][-1], len(ticket["red"]), ticket["status"], ticket["fixes"]),
                                 (way, before + 1, "issues", fixes))
                self.assertEqual(self.passed(), [self.tree()])
                self.hold_again()

    def test_two_at_once_on_one_worktree_run_them_once(self):
        self.waiting()
        self.write("a", "a", base=self.path(), commit=True)
        first = self.begin("jig", "1")
        second = self.popen(*self.call("drive.py", "checks", "s1", "1"))
        self.still_waiting(second)
        self.write("release", "")
        self.ends(first)
        self.assertEqual(self.ends(second), SKIPPED.format(self.tree()[:7], self.path()))
        self.assertEqual(self.ran(), 1)

    def test_a_merge_waits_for_checks_of_the_integration_worktree(self):
        self.waiting(where="integration")
        self.write("src/model/a.py", "a = 1\n", base=self.path(), commit=True)
        self.ok("report", "s1", "1", self.write("r.md", "PASS\n"))
        integration = self.state()["worktree"]
        before, tree = self.tip(), self.tree(integration)
        self.edit_state(lambda s: s.update(passedTrees=[]))
        call = self.begin("jig")
        merge = self.popen(*self.call("drive.py", "merge", "s1", "1", "--approved"))
        self.still_waiting(merge)
        self.assertEqual((self.tip(), git("status", "--porcelain", cwd=integration)), (before, ""))
        self.write("release", "")
        self.ends(call)
        self.ends(merge)
        self.assertEqual(self.ticket()["status"], "merged")
        self.assertEqual(self.passed(), [tree, self.tree(integration)])

    def test_a_cleanup_waits_for_checks_of_a_ticket(self):
        self.waiting()
        self.write("a", "a", base=self.path(), commit=True)
        self.ok("done", "s1", "grade")
        call = self.begin("jig", "1")
        cleanup = self.popen(*self.call("drive.py", "cleanup", "s1"))
        self.still_waiting(cleanup)
        self.assertTrue(os.path.isdir(self.path()))
        self.write("release", "")
        self.assertIn("checks passed", self.ends(call))
        self.ends(cleanup)
        self.assertFalse(os.path.isdir(self.path()))

    def test_a_process_the_checks_leave_running_does_not_hold_up_the_next_try(self):
        self.running(checks="exec 3<&0; sleep 30 <&3 >/dev/null 2>&1 &")
        self.write("a", "a", base=self.path(), commit=True)
        started = time.monotonic()
        self.says("jig", "checks", "s1", "1")
        self.write("b", "b", base=self.path(), commit=True)
        self.says("jig", "checks", "s1", "1")
        self.assertLess(time.monotonic() - started, 20)


if __name__ == "__main__":
    unittest.main()
