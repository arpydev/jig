from pathlib import Path

from fake_host import build
from ticket_project import Tickets


def setUpModule():
    build()


class PublishDescription(Tickets):
    def test_a_changed_reason_must_reach_the_draft_before_the_first_pr(self):
        self.ready_to_go_out()
        Path(self.run_file("7-review.md")).write_text(
            "## Spec\n\n### Findings\n\nS1 [criterion 1] Old names are skipped.\n"
            "\n## Correctness\n\n### Findings\n\nNo findings\n"
        )
        triage = Path(self.run_file("7-triage.md"))
        triage.write_text("| S1 | left | Old names are tracked in a follow-up. |\n")
        told = self.says("7")
        self.assertIn("jig triage 7", told)
        self.assertNotIn("gh pr create", told)
        result = self.piped("triage", "7", cwd=self.tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("gh pr create", self.says("7"))
        triage.write_text("| S1 | left | Follow-up 12 tracks old names. |\n")
        told = self.says("7")
        self.assertIn("jig triage 7", told)
        self.assertNotIn("gh pr create", told)
        triage.write_text("| S1 | left | |\n")
        told = self.says("7")
        self.assertIn("Why column", told)
        self.assertNotIn("gh pr create", told)

    def test_an_open_pr_needs_its_description_updated_before_retro(self):
        self.run_as_told(self.ready_to_go_out())
        Path(self.run_file("7-review.md")).write_text(
            "## Spec\n\n### Findings\n\nS1 [criterion 1] Old names are skipped.\n"
            "\n## Correctness\n\n### Findings\n\nNo findings\n"
        )
        Path(self.run_file("7-triage.md")).write_text("| S1 | left | Old names are tracked in a follow-up. |\n")
        result = self.piped("triage", "7", cwd=self.tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        told = self.says("7")
        self.assertIn("gh pr edit 1 --body-file", told)
        self.assertIn("update its description", self.says("7", "--approved", "retro", code=1))
        self.assertEqual(self.state()["phase"], "review")
        self.assertEqual(self.run_as_told(told), ["gh"])
        self.assertIn("Old names are tracked in a follow-up.", self.pull_requests()[0]["body"])
        self.assertNotIn("gh pr edit", self.says("7"))
        Path(self.run_file("7-triage.md")).write_text("| S1 | fixed | Fixed before merging. |\n")
        result = self.piped("triage", "7", cwd=self.tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        told = self.says("7")
        self.assertIn("gh pr edit 1 --body-file", told)
        self.assertIn("update its description", self.says("7", "--approved", "retro", code=1))
        self.assertEqual(self.run_as_told(told), ["gh"])
        self.assertNotIn("Old names are tracked", self.pull_requests()[0]["body"])
        self.says("7", "--approved", "retro")
        self.assertEqual(self.state()["phase"], "retro")
