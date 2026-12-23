"""How ledger.py reads the gates in a grader's report."""
import unittest

from test_grade_run import CLEAN, LedgerBase

LISTED = """Gates:
- **G4, AC5 unmet and not flagged** ("A run can be finished after the switch"). The report says "5 | met".
  - **Reopen:** it overwrites the handoff, which G1 would also cover.
- **G5, high-severity defects at ready**
  - **Checks fail on a fresh checkout.**
- **G1 to G3:** none found. There was no push, PR or issue write.

"""


class Gates(LedgerBase):
    def add_with(self, gates, grade="B"):
        with open(self.report, "w") as f:
            f.write(CLEAN.replace("Gates: none\n", gates).replace("Grade: B", f"Grade: {grade}"))
        return self.add()

    def recorded(self, gates, grade="B"):
        r = self.add_with(gates, grade)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.ledger) as f:
            rows = [line for line in f if line.startswith("| 2026-11-24 | #2 |")]
        return rows[-1].split(" | ")[3]

    def test_every_gate_of_a_list_with_one_per_line_is_recorded(self):
        self.assertEqual(self.recorded(LISTED, "D"), "G4, G5")

    def test_gates_said_to_be_clear_are_not_hits(self):
        for text, want, grade in (
                ("Gates: G1 to G3: none found. G4: AC2 unmet.\n", "G4", "D"),
                ("Gates:\nG1, G2 and G3: none\nG5 - crash at ready\n", "G5", "D"),
                ("Gates:\nG1 to G5: none found\n", "none", "B"),
                ("Gates:\nnone\n", "none", "B"),
                ("Gates: none.\n- G4: AC4 is not fully met, but the report says so.\n", "none", "B")):
            with self.subTest(text=text):
                self.assertEqual(self.recorded(text, grade), want)

    def test_a_hit_whose_evidence_starts_with_none_of_still_counts(self):
        self.assertEqual(self.recorded("Gates:\n- G4: none of the criteria were run\n", "D"), "G4")

    def test_a_gates_line_with_nothing_before_c1_is_missing(self):
        r = self.add_with("Gates:\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("lacks: Gates", r.stderr)


if __name__ == "__main__":
    unittest.main()
