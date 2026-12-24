"""The guide's "From a terminal or a session" part, run as written: each `jig` command in its tables and its recovery
example opens the skill beside it, with a fake host."""
import os
import re
import shlex
import unittest

from fake_host import CORE, build
from test_guide import guide_text, headings, skill_folders
from workflow_project import Workflows

HEADING = "### From a terminal or a session\n"


def setUpModule():
    build()


def part():
    return re.split(r"^#{2,3} ", guide_text().split(HEADING)[1], flags=re.M)[0]


def rows():
    """(jig command, skill typed in a session) for each row that opens a workflow."""
    cells = [re.findall(r"`([^`]+)`", line) for line in part().splitlines() if line.startswith("| `jig ")]
    return [(cell[0], cell[1]) for cell in cells if len(cell) > 1 and cell[1].startswith("/")]


class GuideWorkflows(Workflows):
    def setUp(self):
        super().setUp()
        self.install("claude")
        self.ticket_run("12")
        self.spec_run("82")
        self.transcript()

    def jig(self, command):
        return self.terminal(*shlex.split(command)[1:])

    def test_each_command_opens_the_skill_beside_it(self):
        self.assertEqual({command.split()[1] for command, _ in rows()},
                         {"grill", "spec", "tickets", "implement-spec", "review", "retro"})
        for command, typed in rows():
            with self.subTest(command=command):
                skill = typed[1:].split()[0]
                self.assertIn(skill, skill_folders())
                code, shown = self.jig(command)
                self.assertEqual(code, 0, shown)
                skill = {"grill-me": "grilling"}.get(skill, skill)
                self.assertIn(os.path.join("skills", skill, "SKILL.md"), self.calls()[-1]["prompt"])

    def test_the_recovery_example_runs_as_written(self):
        [block] = re.findall(r"```bash\n(.*?)```", part(), re.S)
        commands = [line for line in block.splitlines() if line.startswith("jig ")]
        self.assertEqual([c.split()[1] for c in commands], ["status", "gate", "next", "resume"])
        for command in commands:
            code, shown = self.jig(command)
            self.assertEqual(code, 0, f"{command}: {shown}")
        self.assertIn(os.path.join(CORE, "skills", "implement-spec", "SKILL.md"), self.calls()[-1]["prompt"])

    def test_it_is_part_of_what_is_not_released_yet(self):
        titles = [title for title, _ in headings(guide_text())]
        after = titles.index("From a terminal or a session")
        self.assertLess(titles.index("Jig 2.0 (unreleased)"), after)
        self.assertLess(after, titles.index("Commands"))
        self.assertNotRegex(guide_text(), r"`jig implement[ `]")


if __name__ == "__main__":
    unittest.main()
