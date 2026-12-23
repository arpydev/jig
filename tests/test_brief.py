"""Tests for `jig brief`: each stage's brief from the run's saved state and files, its size limit, and nothing written."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import test_status
from test_status import BINARY, CORE, everything, setUpModule, write_json  # noqa: F401

FIXTURES = os.path.join(CORE, "tests", "fixtures", "brief")
LIMIT = 12000
HANDOFF = "# 7 handoff: next is build\n\n## Decisions\n- Trim names.\n\n## Open questions\nNone.\n"


class Repo(unittest.TestCase):
    """A disposable repository, in a folder whose name has a space, holding one stage's fixture run."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.join(os.path.realpath(tmp.name), "with space")
        self.root = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        self.runs = os.path.join(self.root, "data", "runs")
        self.skills = os.path.join(self.home, "skills")
        os.makedirs(os.path.join(self.root, ".git"))
        write_json(os.path.join(self.root, ".jig", "workflow.json"), {"runData": "data"})
        shutil.copytree(os.path.join(FIXTURES, "skills"), self.skills)
        self.env = dict(test_status.bench.base_env(self.home))

    def use(self, stage):
        shutil.rmtree(self.runs, ignore_errors=True)
        shutil.copytree(os.path.join(FIXTURES, stage), self.runs, ignore=shutil.ignore_patterns("expected.txt"))

    def write(self, name, text):
        with open(os.path.join(self.runs, name), "w", newline="") as f:
            f.write(text)

    def expected(self, stage):
        with open(os.path.join(FIXTURES, stage, "expected.txt")) as f:
            return f.read().replace("{runs}", self.runs).replace("{skills}", self.skills)

    def call(self, *args):
        return subprocess.run([BINARY, "brief", *args], cwd=self.root, env=self.env, capture_output=True, text=True)

    def ok(self, *args):
        r = self.call(*args)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout

    def json(self, *args):
        return json.loads(self.ok(*args, "--json"))

    def refused(self, *args, code=1):
        r = self.call(*args)
        self.assertEqual((r.returncode, r.stdout), (code, ""), r.stderr)
        return r.stderr


class Stages(Repo):
    def test_each_stage_of_a_run_has_the_expected_brief(self):
        for stage in "ABCD":
            with self.subTest(stage=stage):
                self.use(stage)
                self.assertEqual(self.ok("7", stage), self.expected(stage))

    def test_the_stage_starts_at_the_phase_under_way_when_it_has_begun(self):
        self.use("B")
        for phase, stage, reference in (("plan", "A", "references/plan.md"), ("verify", "C", "references/verify.md"),
                                        ("retro", "D", "SKILL.md"), ("grill", "D", "references/review.md")):
            with self.subTest(phase=phase):
                self.write("7-implement.json", json.dumps({"phase": phase, "sessions": []}))
                sources = {s["part"]: s["path"] for s in self.json("7", stage)["sources"]}
                self.assertEqual(sources["reference"], os.path.join(self.skills, "implement", reference))

    def test_the_real_skills_have_a_reference_for_every_phase(self):
        self.use("B")
        shutil.rmtree(self.skills)
        os.symlink(os.path.join(CORE, "skills"), self.skills)
        for phase, stage in zip(("grill", "plan", "build", "deploy", "verify", "review", "retro"), "AABCCDD"):
            with self.subTest(phase=phase):
                self.write("7-implement.json", json.dumps({"phase": phase, "sessions": []}))
                shown = self.json("7", stage)
                self.assertEqual((shown["phase"], shown["missing"]), (phase, ["Not tested"] if stage == "D" else []))

    def test_the_reference_comes_from_the_users_own_claude_folder_by_default(self):
        self.use("B")
        user = os.path.join(self.tmp, "user")
        shutil.copytree(self.home, os.path.join(user, ".claude"))
        del self.env["CLAUDE_HOME"]
        self.env["HOME"] = user
        self.assertIn(os.path.join(user, ".claude", "skills", "implement", "references", "build.md"), self.ok("7", "B"))

    def test_the_plan_file_replaces_the_handoffs_plan(self):
        self.use("B")
        self.write("7-handoff.md", HANDOFF + "\n## Plan\n- the older plan\n")
        self.write("7-plan.md", "## Changes\n- the agreed plan\n")
        shown = self.json("7", "B")
        self.assertEqual(shown["brief"].count("the agreed plan"), 1)
        self.assertNotIn("the older plan", shown["brief"])
        self.assertIn("Trim names.", shown["brief"])
        self.assertEqual([s["path"] for s in shown["sources"] if s["part"] == "plan"], [os.path.join(self.runs, "7-plan.md")])

    def test_a_handoff_plan_left_out_is_named_unless_it_matches_the_plan_file(self):
        self.use("B")
        handoff = os.path.join(self.runs, "7-handoff.md")
        for plan, left_out in (("- the older plan", True), ("- step one  \r\n- step two", False), (None, False)):
            with self.subTest(plan=plan):
                self.write("7-plan.md", "## Changes\n- step one\n- step two\n")
                self.write("7-handoff.md", HANDOFF + (f"\n## Plan\n{plan}\n" if plan else ""))
                found = [{"part": "plan", "path": handoff, "section": "Plan", "bytes": len(plan)}] if left_out else []
                self.assertEqual(self.json("7", "B")["leftOut"], found)
                summary = self.ok("7", "B").split("\n---\n")[0]
                self.assertEqual(f'Left out, as it differs from the plan file: "Plan" in {handoff}' in summary, left_out)
                self.assertEqual("Left out" in summary, left_out)
        os.remove(os.path.join(self.runs, "7-plan.md"))
        self.write("7-handoff.md", HANDOFF + "\n## Plan\n- the only plan\n")
        self.assertEqual(self.json("7", "B")["leftOut"], [])

    def test_an_empty_section_counts_as_not_recorded(self):
        self.use("D")
        self.write("7-handoff.md", "# t\n\n## Plan\n\n## Done so far\r\nbuilt\r\n")
        shown = self.json("7", "D")
        self.assertEqual(shown["missing"], ["criteria", "plan", "handoff"])
        self.assertIn("# Done so far\n\nbuilt\n", shown["brief"])

    def test_each_section_a_stage_needs_is_named_when_it_is_not_recorded(self):
        for stage, lost, missing in (("B", "7-plan.md", ["Tests", "Must not change"]), ("C", "7-plan.md", ["Tests"]),
                                     ("D", "7-verify.md", ["Not tested"])):
            with self.subTest(stage=stage):
                self.use(stage)
                os.remove(os.path.join(self.runs, lost))
                self.assertEqual([m for m in self.json("7", stage)["missing"] if m != "plan"], missing)
                self.assertIn(", ".join(missing), self.ok("7", stage).split("\n---\n")[0])


class Saved(Repo):
    """The criteria and what is done come from the run's state, so the handoff holds only decisions and questions."""
    STATE = {"phase": "build", "stage": "B", "sessions": ["s1"], "criteria": "- AC1: `greet` says the name.",
             "done": ["Domain layer: `make test` passes", "Interface layer"]}

    def save(self, **changes):
        self.use("B")
        self.write("7-implement.json", json.dumps(dict(self.STATE, **changes)))
        self.write("7-verify.md", "## Not tested\n- Names over 1 KB.\n")
        self.write("7-handoff.md", HANDOFF)

    def test_no_stage_loses_anything_when_the_handoff_holds_only_decisions_and_questions(self):
        self.save()
        for stage in "ABCD":
            with self.subTest(stage=stage):
                shown = self.json("7", stage)
                self.assertEqual(shown["missing"], [])
                for text in ("- AC1: `greet` says the name.", "- Domain layer: `make test` passes\n- Interface layer\n",
                             "| `greet()` takes a name | AC1 |", "Trim names."):
                    self.assertIn(text, shown["brief"])
        self.assertIn("Names over 1 KB.", self.ok("7", "D"))
        state = os.path.join(self.runs, "7-implement.json")
        self.assertIn(f'- criteria: 29 bytes, "criteria" in {state}\n', self.ok("7", "B"))
        self.assertIn(f'- done: 52 bytes, "done" in {state}\n', self.ok("7", "B"))

    def test_an_older_handoffs_own_sections_stay_beside_the_saved_ones(self):
        self.save()
        self.write("7-handoff.md", "# t\n\n## Agreed understanding\nolder criteria\n\n## Done so far\nolder work\n")
        shown = self.json("7", "B")["brief"]
        for text in ("- AC1: `greet` says", "- Domain layer", "older criteria", "older work"):
            self.assertEqual(shown.count(text), 1, text)

    def test_nothing_saved_is_named_as_not_recorded(self):
        for empty in ({"criteria": " \n", "done": []}, {"criteria": None, "done": None}):
            with self.subTest(empty):
                self.save(**empty)
                self.assertEqual(self.json("7", "B")["missing"], ["criteria", "done"])

    def test_a_damaged_record_is_refused_and_named(self):
        for damage, problem in (({"criteria": ["a"]}, "criteria that aren't text"), ({"done": "a"}, "done that isn't a list of text"),
                                ({"done": [1]}, "done that isn't a list of text")):
            with self.subTest(damage):
                self.save(**damage)
                self.assertIn(problem, self.refused("7", "B"))

    def test_a_phase_names_its_stage_and_its_own_reference(self):
        self.save()
        for phase, stage, reference in (("verify", "C", "references/verify.md"), ("deploy", "C", "SKILL.md"),
                                        ("build", "B", "references/build.md")):
            with self.subTest(phase):
                shown = self.json("7", phase)
                self.assertEqual((shown["stage"], shown["phase"]), (stage, phase))
                self.assertIn(os.path.join(self.skills, "implement", reference), [s["path"] for s in shown["sources"]])


class Size(Repo):
    def pad(self, size):
        """A stage B run whose brief is exactly <size> bytes; the fixture's own is 633."""
        self.use("B")
        with open(os.path.join(self.runs, "7-handoff.md")) as f:
            text = f.read()
        self.write("7-handoff.md", text + "x" * (size - 633 - 1) + "\n")

    def test_a_brief_at_the_limit_passes_and_one_byte_more_is_refused_with_its_own_code(self):
        self.pad(LIMIT)
        self.assertIn(f"{LIMIT} of {LIMIT} bytes", self.ok("7", "B"))
        self.pad(LIMIT + 1)
        for extra in ([], ["--json"]):
            message = self.refused("7", "B", *extra, code=3)
            self.assertIn(f"{LIMIT + 1} of {LIMIT} bytes", message)
            self.assertIn(f"the rest of {self.runs}/7-handoff.md", message)
            self.assertIn("--oversized", message)
            self.assertNotIn("xxx", message)

    def test_the_override_prints_an_oversized_brief(self):
        self.pad(LIMIT + 1)
        self.assertIn("xxx", self.ok("7", "B", "--oversized"))
        self.assertEqual(self.json("7", "B", "--oversized")["bytes"], LIMIT + 1)


class HandoffCheck(Repo):
    def problems(self, text):
        self.use("B")
        self.write("7-handoff.md", text)
        return self.refused("7", "--check-handoff")

    def test_decisions_and_open_questions_pass(self):
        self.use("B")
        self.write("7-handoff.md", HANDOFF)
        self.assertIn("Handoff OK", self.ok("7", "--check-handoff"))

    def test_the_cap_is_2_kb(self):
        self.use("B")
        self.write("7-handoff.md", HANDOFF + "x" * (2000 - len(HANDOFF)))
        self.assertIn("2000 bytes", self.ok("7", "--check-handoff"))
        self.assertIn("2100 bytes", self.problems(HANDOFF + "x" * (2100 - len(HANDOFF))))
        self.assertIn("2001 bytes", self.problems(HANDOFF + "x" * (2001 - len(HANDOFF))))

    def test_anything_but_the_two_sections_fails(self):
        self.assertIn("'Plan'", self.problems(HANDOFF + "\n## Plan\n- step\n"))
        self.assertIn("'Plan'", self.problems(HANDOFF + "\n# Plan\n- step\n"))
        self.assertIn("before the first section", self.problems(HANDOFF.replace("\n\n", "\nBranch: b\n\n", 1)))

    def test_a_plan_under_a_deeper_heading_fails_and_one_in_a_code_block_does_not(self):
        for hashes in ("###", "####", "######"):
            self.assertIn("'Plan'", self.problems(HANDOFF + f"\n{hashes} Plan\n- step\n"))
        self.write("7-handoff.md", HANDOFF + "\n```\n### Plan\n```\n")
        self.assertIn("Handoff OK", self.ok("7", "--check-handoff"))

    def test_a_section_left_out_fails(self):
        self.assertIn("'Open questions'", self.problems(HANDOFF.split("## Open")[0]))
        self.assertIn("'Decisions'", self.problems("## Open questions\nNone.\n"))

    def test_a_missing_handoff_fails(self):
        self.use("A")
        self.assertIn("7-handoff.md is missing", self.refused("7", "--check-handoff"))


class Output(Repo):
    def test_no_file_folder_or_timestamp_changes(self):
        self.use("B")
        self.write("7-handoff.md", HANDOFF)
        before = everything(self.root, self.home)
        for args in (["7", "B"], ["7", "B", "--json"], ["7", "--check-handoff"]):
            self.ok(*args)
        self.assertEqual(everything(self.root, self.home), before)

    def test_the_json_carries_a_schema_version_the_sources_and_the_brief(self):
        self.use("D")
        handoff = os.path.join(self.runs, "7-handoff.md")
        review = os.path.join(self.skills, "implement", "references", "review.md")
        self.assertEqual(self.json("7", "D"), {
            "schemaVersion": 1, "run": "7", "stage": "D", "phase": "review", "bytes": 526, "limit": LIMIT,
            "missing": [], "leftOut": [], "brief": self.expected("D").split("\n---\n\n", 1)[1],
            "sources": [
                {"part": "run", "path": os.path.join(self.runs, "7-implement.json"), "section": None, "bytes": None},
                {"part": "criteria", "path": handoff, "section": "Agreed understanding", "bytes": 29},
                {"part": "plan", "path": handoff, "section": "Plan", "bytes": 59},
                {"part": "done", "path": handoff, "section": "Done so far", "bytes": 24},
                {"part": "sections", "path": handoff, "section": "Read first", "bytes": 21},
                {"part": "sections", "path": os.path.join(self.runs, "7-verify.md"), "section": "Not tested",
                 "bytes": 18},
                {"part": "reference", "path": review, "section": None, "bytes": 36},
                {"part": "handoff", "path": handoff, "section": None, "bytes": 29}]})


class Refusals(Repo):
    def test_wrong_arguments_are_a_usage_error(self):
        self.use("B")
        for args in ([], ["7"], ["7", "E"], ["7", "ship"], ["7", "B", "C"], ["7", "B", "--jsn"],
                     ["7", "B", "--check-handoff"], ["7", "--check-handoff", "--json"]):
            with self.subTest(args=args):
                self.assertIn("usage: jig brief <ticket>", self.refused(*args, code=2))

    def test_a_missing_run_and_a_spec_run_are_not_ticket_runs(self):
        self.use("B")
        write_json(os.path.join(self.runs, "s-state.json"), {"tickets": {}, "steps": {}})
        for name in ("nosuch", "s"):
            for rest in ("B", "--check-handoff"):
                with self.subTest(name=name, rest=rest):
                    self.assertIn(f"no single-ticket run {name} in {self.runs}", self.refused(name, rest))

    def test_a_file_that_cannot_be_read_is_not_called_missing(self):
        self.use("B")
        path = os.path.join(self.runs, "7-plan.md")
        with open(path, "wb") as f:
            f.write(b"\xff")
        self.assertIn(f"can't read {path}", self.refused("7", "B"))

    def test_a_reference_that_is_not_installed_stops_the_brief(self):
        self.use("B")
        os.remove(os.path.join(self.skills, "implement", "references", "build.md"))
        self.assertIn("build.md is missing", self.refused("7", "B"))
        with open(os.path.join(self.skills, "implement", "SKILL.md"), "w") as f:
            f.write("deploy\n")
        self.assertIn("no row for the deploy phase", self.refused("7", "C"))


if __name__ == "__main__":
    unittest.main()
