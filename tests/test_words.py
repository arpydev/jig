"""Tests for words sent to a ticket's background stage, on the fake host and the real `jig`."""
import unittest

from fake_host import build
from ticket_project import Tickets


def setUpModule():
    build()


class TurnNumbers(Tickets):
    def turn(self):
        [turn] = [r.get("turn") for r in self.records() if r["id"] == self.calls()[-1]["session"]]
        return turn

    def test_a_turn_is_numbered_when_its_result_is_saved_and_not_when_it_is_cut_off(self):
        self.grill_and_plan()
        self.says("7")
        self.assertEqual(self.turn(), 1)
        self.says("7", "--say", "why that way?")
        self.assertEqual(self.turn(), 2)
        self.says("7", "--say", "and now?", FAKE_CUT="1", FAKE_TICKET="", code=1)
        self.assertEqual(self.turn(), 2)


if __name__ == "__main__":
    unittest.main()
