"""Tests for legacy_install.py: a checkout can be released for the upgrade tests whatever else is in its folder."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import legacy_install  # noqa: E402
from legacy_install import run, write  # noqa: E402


class Release(unittest.TestCase):
    def test_a_worktree_inside_the_checkout_is_left_out(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        core = os.path.join(tmp.name, "core")
        write(os.path.join(core, "old.txt"), "old\n")
        run(["git", "init", "-q", "-b", "main"], cwd=core)
        run(["git", "add", "-A"], cwd=core)
        run(["git", "commit", "-qm", "old"], cwd=core)
        run(["git", "tag", legacy_install.OLD], cwd=core)
        run(["git", "worktree", "add", "-q", "-b", "side", ".claude/worktrees/side"], cwd=core)
        write(os.path.join(core, "new.txt"), "new\n")
        with mock.patch.multiple(legacy_install, CORE=core, upstream=None):
            legacy_install.release_this_checkout()
            files = run(["git", "ls-tree", "-r", "--name-only", legacy_install.NEW], cwd=legacy_install.upstream).stdout
        self.assertEqual(files.split(), ["new.txt", "old.txt"])


if __name__ == "__main__":
    unittest.main()
