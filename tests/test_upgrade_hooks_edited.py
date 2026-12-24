"""Tests for upgrade.py rollback and the hook the upgrade added, whichever of its fields was edited since. One upgrade
and rollback for each edit makes this the longest test, so it has its own module, which runs beside the others."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import legacy_install  # noqa: E402
from test_upgrade_hooks import ADDED, Hooks  # noqa: E402

setUpModule = legacy_install.release_this_checkout


class Edited(Hooks):
    def test_it_goes_whichever_field_was_edited(self):
        before = self.registered()
        script = self.path("hooks", ADDED)
        edits = ({"timeout": 30}, {"statusMessage": "x"}, {"async": True}, {"command": f"python3 {script} --quiet"},
                 {"command": f'python3 "$HOME"/.claude/hooks/{ADDED}'}, {"command": f"python3 '{script}'; true"},
                 {"command": "python3", "args": ["-I", script]})
        for edit in edits:
            with self.subTest(edit=edit):
                self.rolled_back_after(lambda s: self.added(s)[1].update(edit))
                self.assertEqual(self.registered(), before)


if __name__ == "__main__":
    unittest.main()
