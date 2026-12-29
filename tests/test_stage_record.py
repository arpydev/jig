"""Tests for what a stage leaves for the next: the saved criteria and work done, and the brief built from them."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
from test_stage import CRITERIA, GOOD_HANDOFF, PLAN, StageBase, setUpModule  # noqa: E402, F401


class RecordTest(StageBase):
    """What was agreed and what is done live in the run's state, and a stage can't end without them."""

    def begun(self):
        self.ok("start", "7")
        self.ok("knowledge", "7", "src/")
        self.ok("about", "7", "feature", "Greet by name")

    def write(self, name, text):
        path = os.path.join(self.runs, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def test_criteria_are_replaced_and_done_grows(self):
        self.begun()
        path = self.write("c.md", CRITERIA)
        self.assertIn("saved the agreed criteria", self.ok("criteria", "7", path))
        self.write("c.md", "- AC1: new wording.\n")
        self.ok("criteria", "7", path)
        self.ok("done", "7", "Domain layer")
        self.ok("done", "7", "Interface layer")
        self.assertEqual((self.state()["criteria"], self.state()["done"]),
                         ("- AC1: new wording.", ["Domain layer", "Interface layer"]))

    def test_nothing_empty_unreadable_or_from_an_ended_session_is_recorded(self):
        self.begun()
        self.assertIn("is empty", self.refused("criteria", "7", self.write("c.md", " \n")))
        self.assertIn("can't read", self.refused("criteria", "7", os.path.join(self.runs, "none.md")))
        self.assertIn("one line of text", self.refused("done", "7", " "))
        self.assertIn("one line of text", self.refused("done", "7"))
        self.assertIn("one file", self.refused("criteria", "7"))
        self.assertNotIn("criteria", self.state())
        self.assertNotIn("done", self.state())
        self.record()
        self.handover("build")
        self.assertIn("fresh session", self.refused("done", "7", "Late"))
        self.assertIn("fresh session", self.refused("criteria", "7", self.write("c.md", "late")))

    def test_a_stage_does_not_end_before_the_criteria_and_plan_are_saved(self):
        self.begun()
        self.write_handoff(GOOD_HANDOFF)
        err = self.refused("advance", "7", "build")
        self.assertIn("stage.py criteria 7 <file>", err)
        self.assertIn("7-plan.md", err)
        self.assertNotIn("stage.py done", err)
        self.assertEqual(self.state()["ended_sessions"], [])
        self.ok("criteria", "7", self.write("c.md", CRITERIA))
        self.write("7-plan.md", PLAN)
        self.ok("advance", "7", "build")

    def test_the_build_does_not_end_before_what_is_done_is_saved(self):
        self.begun()
        self.ok("criteria", "7", self.write("c.md", CRITERIA))
        self.write("7-plan.md", PLAN)
        self.handover("build")
        self.ok("start", "7", session="s2")
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is review"))
        self.assertIn('stage.py done 7 "', self.refused("advance", "7", "review", session="s2"))
        self.ok("done", "7", "Domain layer", session="s2")
        self.ok("advance", "7", "review", session="s2")

    def test_going_back_to_the_grill_needs_neither(self):
        self.begun()
        self.ok("advance", "7", "plan")
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is grill"))
        self.ok("reopen", "7", "grill")

    def test_reopening_from_the_build_needs_no_work_done(self):
        self.begun()
        self.ok("criteria", "7", self.write("c.md", CRITERIA))
        self.write("7-plan.md", PLAN)
        self.handover("build")
        self.ok("start", "7", session="s2")
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is plan"))
        self.ok("reopen", "7", "plan", session="s2")
        self.assertEqual((self.state()["phase"], self.state()["criteria"]), ("plan", CRITERIA.strip()))

    def test_a_second_session_in_the_grill_is_shown_the_saved_criteria(self):
        self.begun()
        self.assertIn("Read now: the grilling skill", self.ok("start", "7", session="s2"))
        self.ok("criteria", "7", self.write("c.md", CRITERIA))
        out = self.ok("start", "7", session="s3")
        self.assertIn(CRITERIA.strip(), out)
        self.assertIn("Its brief is below", out)

    def test_start_prints_all_the_next_stage_needs(self):
        self.begin()
        self.handover("build")
        out = self.ok("start", "7", session="s2")
        for text in (CRITERIA.strip(), "| `greet()` takes a name | AC1 |", "- Domain layer: `make test` passes",
                     "Greet by first name.", "Build one layer at a time"):
            self.assertIn(text, out)

    def test_a_brief_too_big_for_a_fresh_session_needs_the_developers_say(self):
        self.begin()
        self.write("7-plan.md", PLAN + "| more | why |\n" * 1000)
        self.write_handoff(GOOD_HANDOFF)
        self.assertIn("--oversized", self.refused("advance", "7", "build"))
        self.assertEqual(self.state()["ended_sessions"], [])
        self.assertIn("start 7 --oversized", self.ok("advance", "7", "build", "--oversized"))
        self.assertEqual(self.stage("start", "7", session="s2").returncode, 3)
        self.assertIn("| more | why |", self.ok("start", "7", "--oversized", session="s2"))
        self.assertIn("goes with", self.refused("stay", "7", "--oversized", session="s2"))


class RunGuardTest(StageBase):
    """The run-guard hook and `start` agree on the marker that says a session has joined a run."""

    def edit(self):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Edit", "session_id": "s1", "cwd": self.root,
                   "tool_input": {"file_path": os.path.join(self.root, "a.ts")}}
        argv, env = jig_binary.guard(os.path.join(jig_binary.CORE, "hooks"), "run-guard",
                                     dict(self.env, WORKFLOW_CORE=jig_binary.CORE))
        out = subprocess.run(argv, input=json.dumps(payload), capture_output=True, text=True, check=True, env=env).stdout
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out.strip() else None

    def test_an_edit_goes_through_once_start_joined_the_session(self):
        self.assertEqual(self.edit(), "deny")
        self.ok("start", "7")
        self.assertIsNone(self.edit())


class TemplateTest(StageBase):
    """The handoff check, and the templates that own the headings `jig brief` reads."""

    def test_check_refuses_a_missing_section_and_one_that_has_its_own_home(self):
        self.begin()
        self.at_build()
        self.write_handoff(GOOD_HANDOFF.replace("## Open questions\n", ""))
        self.assertIn("no section 'Open questions'", self.refused("check", "7"))
        self.write_handoff(GOOD_HANDOFF + "\n## Plan\n\n| # | What |\n")
        self.assertIn("a section 'Plan'", self.refused("check", "7"))

    def test_check_refuses_a_handoff_over_2_kb(self):
        self.begin()
        self.at_build()
        self.write_handoff(GOOD_HANDOFF + "x" * (2000 - len(GOOD_HANDOFF)))
        self.ok("check", "7")
        self.write_handoff(GOOD_HANDOFF + "x" * (2100 - len(GOOD_HANDOFF)))
        self.assertIn("2100 bytes; keep it to 2000 bytes", self.refused("check", "7"))

    def test_a_handoff_written_from_the_template_passes(self):
        self.begin()
        self.at_build()
        self.write_handoff(jig_binary.template("handoff.md").replace("<ticket>", "7").replace("<phase>", "build"))
        self.ok("check", "7")

    def test_a_plan_written_from_the_plan_template_gives_a_brief_with_nothing_missing(self):
        self.begin()
        with open(os.path.join(self.runs, "7-plan.md"), "w") as f:
            f.write(jig_binary.template("plan.md"))
        self.write_handoff(GOOD_HANDOFF)
        with open(os.path.join(self.runs, "7-verify.md"), "w") as f:
            f.write(jig_binary.template("verify.md"))
        for stage in "ABCD":
            r = subprocess.run([jig_binary.BINARY, "brief", "7", stage, "--json"], cwd=self.root, env=self.env,
                               capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(r.stdout)["missing"], [], stage)


if __name__ == "__main__":
    unittest.main()
