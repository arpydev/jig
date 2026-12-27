"""Tests for `jig triage`: no finding of a saved review is dropped, and one that breaks an acceptance criterion is
left only on the developer's typed words. Drives the built `jig` and the real prompt hook."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
from test_stage import StageBase  # noqa: E402
from ticket_project import Tickets  # noqa: E402

CORE, setUpModule = jig_binary.CORE, jig_binary.setUpModule
HOOKS = os.path.join(CORE, "hooks")

SPEC = "S1 [criterion 2] A dropped finding passes."
CORRECT = "C1 [none] The log isn't rotated."


def review(spec=SPEC, correct=CORRECT):
    return (f"## Standards\n\n- A long name.\n\n## Spec\n\n{spec}\n\n"
            f"## Correctness\n\n## What I ran\n\n{correct}\n")


def triage(*rows):
    lines = "".join(f"| {finding} | {outcome} | why |\n" for finding, outcome in rows)
    return "| Finding | Outcome | Why |\n|---|---|---|\n" + lines


FIXED = triage(("S1", "fixed"), ("C1", "fixed"))


class Briefs(unittest.TestCase):
    """Criterion 1."""

    def test_the_spec_and_correctness_briefs_ask_for_a_number_and_a_criterion(self):
        with open(os.path.join(CORE, "skills", "review-change", "SKILL.md")) as f:
            text = f.read()
        briefs = {"S1": text.split("**Spec sub-agent prompt**")[1].split("**Correctness sub-agent prompt**")[0],
                  "C1": text.split("**Correctness sub-agent prompt**")[1].split("### 5.")[0]}
        for first, brief in briefs.items():
            with self.subTest(first):
                for asked in (f"`{first} [criterion 2]`", f"`{first} [none]`", "numbered from 1", '"No findings"'):
                    self.assertIn(asked, brief)


class Triaged(StageBase):
    def setUp(self):
        super().setUp()
        self.begin()
        os.remove(os.path.join(self.runs, "7-review.md"))
        self.ok("stay", "7")
        self.ok("advance", "7", "review")

    def put(self, name, text):
        with open(os.path.join(self.runs, f"7-{name}.md"), "w") as f:
            f.write(text)

    def saved(self, rows=FIXED, **reports):
        self.put("review", review(**reports))
        self.put("triage", rows)

    def run_triage(self, session="s1"):
        command = jig_binary.as_session(["triage", "7"], session)
        return subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True)

    def passes(self, **options):
        r = self.run_triage(**options)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def fails(self, *says, **options):
        r = self.run_triage(**options)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        for said in says:
            self.assertIn(said, r.stderr)
        return r.stderr

    def types(self, prompt, session="s1"):
        argv, env = jig_binary.guard(HOOKS, "run-guard", self.env)
        event = {"hook_event_name": "UserPromptSubmit", "session_id": session, "cwd": self.root, "prompt": prompt}
        subprocess.run(argv, input=json.dumps(event), env=env, capture_output=True, text=True, check=True)

    def logged(self):
        path = self.env["JIG_OVERRIDES_LOG"]
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [(entry["guard"], entry["reason"]) for entry in map(json.loads, f)]


class Findings(Triaged):
    """Criterion 2."""

    def test_every_finding_with_a_row_passes(self):
        self.saved()
        self.assertIn("2 findings", self.passes())

    def test_a_dropped_finding_is_named(self):
        self.saved(rows=triage(("S1", "fixed")))
        self.assertNotIn("S1", self.fails("C1 has no row"))

    def test_a_repeated_row_and_a_gap_in_the_numbers_fail(self):
        self.saved(rows=triage(("S1", "fixed"), ("C1", "fixed"), ("C1", "fixed"), ("C3", "fixed")),
                   correct=CORRECT + "\nC3 [none] Another.")
        self.fails("C1 has 2 rows", "no C2")

    def test_two_findings_with_one_number_fail(self):
        self.saved(correct=CORRECT + "\n**C1 [criterion 3]** Another.")
        self.fails("two findings are numbered C1")

    def test_a_finding_that_names_no_criterion_fails(self):
        self.saved(correct="- C1: The log isn't rotated.")
        self.fails("C1 names neither a criterion nor [none]")

    def test_a_missing_review_fails(self):
        self.fails("no saved review")

    def test_an_unnumbered_report_fails(self):
        self.saved(spec="The dropped finding passes.")
        self.fails('the Spec report has neither numbered findings nor "No findings"', "override no-review <reason>")

    def test_a_finding_written_another_way_is_not_dropped(self):
        for line in ("C2 (criterion 2) drops.", "C2 ours: criterion 2", "C2, C3 [criterion 1] both.",
                     "| C2 | [criterion 2] | drops |", "- [ ] C2 [criterion 2] drops.", "1) C2 [criterion 2] drops.",
                     "[C2] [criterion 2] drops."):
            with self.subTest(line):
                self.saved(correct=f"{CORRECT}\n{line}")
                self.fails(f"can't be read: {line}", "override no-review <reason>")

    def test_a_line_that_names_a_criterion_is_not_dropped(self):
        for line in ("c2 [criterion 2] drops.", "Finding C2 [criterion 2] drops.", "**Finding C2** [criterion 2] drops.",
                     "C-2 [criterion 2] drops.", "- [criterion 2] C2 drops.", "~~C2~~ [criterion 2] drops.",
                     "S2 [criterion 2] under the wrong report.", "It drops one [Criteria 1, 2]."):
            with self.subTest(line):
                self.saved(correct=f"{CORRECT}\n{line}")
                self.fails(f"can't be read: {line}", "override no-review <reason>")

    def test_a_line_that_only_mentions_the_format_is_not_a_finding(self):
        self.saved(correct=f"{CORRECT}\nThe brief asks for [criterion N] or [none].")
        self.passes()

    def test_no_findings_does_not_cover_an_unreadable_finding(self):
        self.saved(rows="", spec="No findings", correct="No findings on docs.\nC1 (criterion 2) drops.")
        self.fails("can't be read: C1 (criterion 2) drops.")

    def test_a_review_without_either_heading_fails(self):
        for heading in ("Spec", "Correctness"):
            with self.subTest(heading):
                text = review(spec="No findings", correct="No findings")
                self.put("review", text.replace(f"## {heading}\n", f"## {heading} review\n"))
                self.fails(f"no `## {heading}` heading")

    def test_no_findings_is_an_answer(self):
        self.put("review", review(spec="No findings", correct="No findings."))
        self.assertIn("0 findings", self.passes())


class DevelopersWords(Triaged):
    """Criterion 3."""

    LEFT = triage(("S1", "left"), ("C1", "left"))

    def test_a_left_finding_with_a_criterion_needs_the_words_and_one_with_none_does_not(self):
        self.saved(rows=self.LEFT)
        self.assertNotIn("C1", self.fails("override leave-s1 <reason>"))
        self.types("override leave-s1 it is a follow-up")
        self.assertIn("it is a follow-up", self.passes())
        self.passes()
        self.assertEqual(self.logged(), [("leave-s1", "it is a follow-up")])
        self.assertEqual(self.state()["left"]["S1"], {"line": SPEC, "reason": "it is a follow-up"})

    def test_rejected_as_wrong_is_left_too(self):
        self.saved(rows=triage(("S1", "wrong"), ("C1", "fixed")))
        self.fails("override leave-s1")

    def test_words_for_another_finding_or_typed_elsewhere_do_not_count(self):
        self.saved(rows=self.LEFT)
        self.types("override leave-c1 not this one")
        self.types("override leave-s1 another session", session="s2")
        self.fails("override leave-s1")
        self.assertEqual(self.logged(), [])

    def test_a_second_review_that_reuses_the_number_asks_again(self):
        self.saved(rows=self.LEFT)
        self.types("override leave-s1 later")
        self.passes()
        self.saved(rows=self.LEFT, spec="S1 [criterion 3] Something else.")
        self.fails("override leave-s1")

    def test_a_missing_review_passes_on_the_developers_words_alone(self):
        self.types("override no-review the reviewers were down")
        self.passes()
        self.passes()
        self.assertEqual(self.logged(), [("no-review", "the reviewers were down")])

    def test_words_for_a_missing_review_do_not_cover_a_later_one(self):
        self.types("override no-review the reviewers were down")
        self.passes()
        later = "## Spec\n\nNo findings\n\n## Correctness review\n\nC1 [criterion 2] serious.\n"
        for text in (later, ""):
            with self.subTest(text):
                self.put("review", text)
                self.fails("override no-review <reason>")

    def test_words_for_one_unnumbered_review_do_not_cover_another(self):
        self.saved(spec="The drop passes.")
        self.types("override no-review fine")
        self.passes()
        self.saved(spec="The drop passes.", correct="C1 [criterion 2] A new one.")
        self.fails("override no-review <reason>")

    def test_a_background_answer_cannot_carry_the_words(self):
        for words in ("override leave-c1 fine", "ok, override no-review it failed"):
            r = self.stage_free("implement", "7", "--say", words)
            self.assertNotEqual(r.returncode, 0, r.stdout)
            self.assertIn("type it in this conversation", r.stderr)

    def stage_free(self, *args):
        return subprocess.run(jig_binary.as_session(args, "s1"), cwd=self.root, env=self.env, capture_output=True, text=True)


class OtherAnswers(Tickets):
    def test_an_override_of_a_guard_still_reaches_the_background_stage(self):
        self.at_review()
        self.says("7", "--say", "override git-guard fine; please fix finding 1")
        self.assertIn("override git-guard fine", self.calls()[-2]["prompt"])


class Retro(Triaged):
    """Criterion 4."""

    def advance(self):
        command = jig_binary.as_session(["advance", "7", "retro", "--approved", "--no-pr", "a test"], "s1")
        return subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True)

    def test_a_failing_triage_keeps_the_run_at_review_until_it_passes(self):
        self.saved(rows=triage(("S1", "left"), ("C1", "fixed")))
        r = self.advance()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("override leave-s1", r.stderr)
        self.assertEqual(self.state()["phase"], "review")
        self.types("override leave-s1 later")
        self.assertEqual(self.advance().returncode, 1, "advance spends no words")
        self.passes()
        r = self.advance()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["phase"], "retro")


if __name__ == "__main__":
    unittest.main()
