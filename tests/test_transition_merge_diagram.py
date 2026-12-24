"""Tests for how a ticket's diagrams stop or allow its merge, through `jig merge` and `drive.py merge`."""
import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_drive  # noqa: E402
import test_transition_merge  # noqa: E402
import test_transition_merge_recovery  # noqa: E402

setUpModule, GRAPHS, both = jig_binary.setUpModule, test_drive.FIXTURES, test_transition_merge.both


class Drawing(test_transition_merge.Merging):
    def setUp(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed: the diagram scripts need Node")
        super().setUp()

    def draw(self, which, after, *kind):
        return self.drive("diagram", "s1", which, os.path.join(GRAPHS, "current.json"), os.path.join(GRAPHS, after),
                          "--ticket", "1", *kind)

    def prove(self, after):
        return self.draw("proof", after, "--kind", "call-tree")


class Diagram(Drawing):
    @both
    def test_a_proof_that_is_missing_or_differs_stops_it_at_every_level(self, way):
        self.passing()
        self.draw("plan", "expected.json")
        for proof in (None, "after-mismatch.json"):
            if proof:
                self.prove(proof)
            for level in (0, 1):
                self.level(level)
                r = self.run_it(way, "merge", "s1", "1", "--approved")
                self.assertEqual((r.returncode, r.stdout), (1, ""))
                self.assertTrue(r.stderr.startswith("1 can't merge, at any autonomy level: the proof diagram doesn't "
                                                    "match the plan diagram:"), r.stderr)
                self.not_merged("pass")
        self.prove("after-match.json")
        self.says(way, "merge", "s1", "1")
        self.is_merged(by="autonomy level")

    @both
    def test_a_comparison_that_crashes_stops_it(self, way):
        self.passing()
        self.draw("plan", "expected.json")
        self.prove("after-match.json")
        self.break_the_comparison()
        r = self.run_it(way, "merge", "s1", "1", "--approved")
        self.assertEqual((r.returncode, r.stdout, r.stderr),
                         (1, "", "1 can't merge: can't compare the diagrams: cannot find module\n"))
        self.not_merged("pass")

    def break_the_comparison(self):
        tools = os.path.join(self.home, "tools")
        self.write("node", "#!/bin/sh\ncase \"$1\" in *compare.mjs) echo 'cannot find module' >&2; exit 1;; esac\n"
                           f"exec '{shutil.which('node')}' \"$@\"\n", base=tools)
        os.chmod(os.path.join(tools, "node"), 0o755)
        self.env["PATH"] = tools + os.pathsep + self.env["PATH"]

    def test_a_proof_whose_comparison_crashes_is_not_called_a_match(self):
        self.passing()
        self.draw("plan", "expected.json")
        self.break_the_comparison()
        r = self.prove("after-mismatch.json")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "", "can't compare the diagrams: cannot find module\n"))
        self.assertFalse(os.path.exists(os.path.join(self.runs, "s1-1-pr.md")))

    @both
    def test_the_developer_is_shown_the_proof(self, way):
        self.passing()
        self.draw("plan", "expected.json")
        self.prove("after-match.json")
        shown = [os.path.join(self.runs, name) for name in ("s1-1-proof.html", "s1-1-pr.md")]
        page = next(path for path in shown if os.path.exists(path))
        r = self.run_it(way, "merge", "s1", "1")
        self.assertEqual(r.returncode, 3)
        self.assertIn(f"s1-1-report.md), its proof diagram ({page}) and `git diff", r.stderr)

    @both
    def test_an_issues_ticket_merges_on_a_plan_re_recorded_since_its_report(self, way):
        self.start(checks="test ! -e broken")
        self.draw("plan", "expected.json")
        self.prove("after-mismatch.json")
        self.passing(result="ISSUES")
        self.draw("plan", "after-mismatch.json")
        self.assertEqual(self.run_it(way, "merge", "s1", "1", "--approved").returncode, 1)
        r = self.run_it(way, "merge", "s1", "1", "--replanned")
        self.assertEqual(r.returncode, 3)
        self.assertIn("`~/.jig/bin/jig merge s1 1 --approved --replanned`", r.stderr)
        self.says(way, "merge", "s1", "1", "--approved", "--replanned")
        self.is_merged()
        self.assertNotIn("replannedAfter", self.ticket())
        self.assertIn("merged ticket 1 on its re-recorded plan diagram, without a fresh report. Why: the ISSUES report's "
                      "only issue was the diagram, and the developer agreed the new plan\n", self.decisions())

    def test_failed_checks_take_back_the_leave_to_merge_on_the_new_plan(self):
        self.start(checks="test ! -e broken")
        self.draw("plan", "expected.json")
        self.prove("after-mismatch.json")
        self.passing(rel="broken", result="ISSUES")
        self.draw("plan", "after-mismatch.json")
        self.assertEqual(self.run_it("jig", "merge", "s1", "1", "--approved", "--replanned").returncode, 1)
        self.assertNotIn("replannedAfter", self.ticket())
        self.assertIn("no plan diagram re-recorded since its report",
                      self.run_it("jig", "merge", "s1", "1", "--approved", "--replanned").stderr)


class DuringTheChecks(Drawing, test_transition_merge_recovery.Interrupted):
    @both
    def test_one_that_stops_matching_undoes_the_merge(self, way):
        call = self.checking(way)
        self.draw("plan", "expected.json")
        self.prove("after-mismatch.json")
        said = self.released(call, code=1)
        self.assertIn("1 can't merge, at any autonomy level: the proof diagram doesn't match the plan diagram:", said)
        self.assertTrue(said.endswith("This came up while the merge was checked, so the merge was undone.\n"), said)
        self.not_merged("pass")
        self.assertEqual(self.ticket()["fixes"], 0)
        self.prove("after-match.json")
        self.says(way, "merge", "s1", "1")
        self.is_merged()

    def test_one_that_cannot_be_compared_undoes_it_and_one_that_matches_does_not(self):
        for proof, code in (("not a diagram", 1), (None, 0)):
            with self.subTest(proof):
                self.tearDown()
                self.setUp()
                call = self.checking()
                self.draw("plan", "expected.json")
                self.prove("after-match.json")
                if proof:
                    self.write("data/runs/s1-1-proof.json", proof)
                said = self.released(call, code=code)
                self.assertEqual("1 can't merge: can't compare the diagrams: " in said, bool(proof), said)
                self.not_merged("pass") if proof else self.is_merged()


if __name__ == "__main__":
    unittest.main()
