"""Tests for which sessions `stage.py start` notes as helpers, which the page shows beneath their starter."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_stage  # noqa: E402
from test_stage import setUpModule  # noqa: E402, F401


class Helpers(test_stage.StageBase):
    def test_a_session_that_joins_while_another_holds_the_run_is_a_helper(self):
        self.ok("start", "7")
        self.ok("start", "7", session="s2")
        self.ok("start", "7")
        self.assertEqual(self.state()["helpers"], ["s2"])

    def test_a_session_that_carries_a_run_on_is_not_a_helper(self):
        self.begin()
        self.handover("build")
        self.ok("start", "7", session="s2")
        self.assertNotIn("helpers", self.state())


if __name__ == "__main__":
    unittest.main()
