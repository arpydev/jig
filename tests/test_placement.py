"""Where a change belongs in Jig: a contributor, a retro and the vision each reach the one placement rule by
following real pointers from where they start, and another project's retro never sees it."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_guide import CORE, headings, read

SETTINGS = os.path.join(CORE, "skills", "setup-workflow", "scripts", "settings.py")
DECISIONS = os.path.join("docs", "decisions.md")
RULE = "Where a change belongs: Rust, Python or a pack (#71)"
LINK = re.compile(r"\]\((?:docs/)?decisions\.md#([\w-]+)\)")
NAMED_FILE = re.compile(r"`([A-Z_]+\.md)`")
RETRO_SKILLS = ["retro", "grade-run", "codebase-design"]


def entries_linked_from(root, path):
    """The decisions-log headings a file links to; a link to no heading comes back as None."""
    by_anchor = {anchor: title for title, anchor in headings(read(os.path.join(root, DECISIONS)))}
    return [by_anchor.get(a) for a in LINK.findall(read(os.path.join(root, path)))]


class Project(unittest.TestCase):
    """A throwaway repository, because settings.py always reads the main checkout's settings."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="placement test ")
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)

    def copy(self, *paths):
        for p in paths:
            os.makedirs(os.path.dirname(os.path.join(self.root, p)), exist_ok=True)
            shutil.copy(os.path.join(CORE, p), os.path.join(self.root, p))

    def retro_files(self):
        r = subprocess.run([sys.executable, SETTINGS, "steps", "retro", "--repo", self.root],
                           capture_output=True, text=True, check=True)
        return r.stdout.splitlines()


class JigReachesTheRule(Project):
    def test_a_contributor_reaches_the_rule_from_each_instructions_file(self):
        for start in ("CLAUDE.md", "AGENTS.md"):
            with self.subTest(start=start):
                self.assertIn("CODING_STANDARDS.md", NAMED_FILE.findall(read(os.path.join(CORE, start))))
                self.assertEqual(entries_linked_from(CORE, "CODING_STANDARDS.md"), [RULE])

    def test_a_retro_reaches_the_same_rule_from_its_step_additions(self):
        self.copy(".claude/workflow.json", "CODING_STANDARDS.md", "docs/agents/release-page.md", DECISIONS)
        reached = [e for f in self.retro_files() for e in entries_linked_from(self.root, f)]
        self.assertEqual(reached, [RULE])

    def test_the_vision_links_to_the_rule(self):
        self.assertEqual(entries_linked_from(CORE, "VISION.md"), [RULE])


class OtherProjectsDoNotInheritIt(Project):
    def test_an_unrelated_projects_retro_loads_only_its_own_additions(self):
        for steps, expected in (({}, []), ({"retro": ["standards.md"]}, ["standards.md"])):
            with self.subTest(steps=steps):
                os.makedirs(os.path.join(self.root, ".claude"), exist_ok=True)
                with open(os.path.join(self.root, ".claude", "workflow.json"), "w", encoding="utf-8") as f:
                    json.dump({"version": 1, "steps": steps}, f)
                self.assertEqual(self.retro_files(), [os.path.join(self.root, p) for p in expected])

    def test_the_skills_every_retro_loads_name_no_jig_language_rule(self):
        found = []
        for skill in RETRO_SKILLS:
            for folder, _, names in os.walk(os.path.join(CORE, "skills", skill)):
                for name in names:
                    path = os.path.join(folder, name)
                    if name.endswith(".md") and re.search(r"\bRust\b|" + re.escape(RULE), read(path)):
                        found.append(os.path.relpath(path, CORE))
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
