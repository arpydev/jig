"""Words sent from the page lift a guard by receipt: only when the session is given that very message."""
import json
import os
import subprocess
import unittest

from fake_host import BINARY, write
from test_words import MESSAGE, Waiting, setUpModule  # noqa: F401

OTHER = "aaaaaaaa-0000-4000-8000-000000000002"


class PageGuardWords(Waiting):
    def marker_file(self):
        return os.path.join(self.home, "run-sessions", f"{self.launch()['id']}.json")

    def marker(self):
        with open(self.marker_file()) as f:
            return json.load(f)

    def receipt(self, words, name=MESSAGE):
        """What `jig ui` leaves when the developer presses Send."""
        marker = self.marker() if os.path.exists(self.marker_file()) else {}
        marker.setdefault("receipts", []).append({"id": name, "words": words})
        write(self.marker_file(), json.dumps(marker))

    def submit(self, prompt):
        event = {"session_id": self.launch()["id"], "cwd": self.root, "hook_event_name": "UserPromptSubmit",
                 "prompt": prompt}
        r = subprocess.run([BINARY, "guard", "run"], input=json.dumps(event), cwd=self.root, env=self.env,
                           capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)

    def lifted(self):
        marker = self.marker() if os.path.exists(self.marker_file()) else {}
        return marker.get("adhoc", False), [o["guard"] for o in marker.get("overrides", [])]

    def given(self, words, name=MESSAGE, receipt=True, then=None):
        """Send words and, while the turn runs, give the session the prompt jig gave the host."""
        self.message(words, name)
        if receipt:
            self.receipt(words, name)
        calls, hold = len(self.calls()), os.path.join(self.tmp, f"go on {name}")
        process = subprocess.Popen([BINARY, "resume", "--background", "--answer", name, "7"], cwd=self.root,
                                   env={**self.env, "FAKE_TICKET": "", "FAKE_HOLD": hold}, text=True,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(process.kill)
        self.wait_for(lambda: len(self.calls()) > calls)
        prompt = self.calls()[-1]["prompt"]
        self.submit((then or (lambda p: p))(prompt))
        lifted = self.lifted()
        write(hold, "")
        out, err = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 0, out + err)
        return lifted

    def test_adhoc_from_the_page_lifts_once(self):
        self.assertEqual(self.given("adhoc"), (True, []))
        self.assertEqual(self.marker()["receipts"], [])
        marker = self.marker()
        del marker["adhoc"]
        write(self.marker_file(), json.dumps(marker))
        self.submit(self.calls()[-1]["prompt"])
        self.assertEqual(self.lifted(), (False, []))

    def test_overrides_from_the_page_lift(self):
        for name, guard in ((MESSAGE, "run-guard"), (OTHER, "no-review")):
            with self.subTest(guard=guard):
                _, lifted = self.given(f"override {guard} why", name)
                self.assertEqual(lifted[-1:], [guard])

    def test_words_the_command_passed_on_lift_nothing(self):
        self.assertEqual(self.given("adhoc", receipt=False), (False, []))

    def test_a_receipt_lifts_nothing_for_other_words(self):
        self.assertEqual(self.given("adhoc", then=lambda p: p + " and more"), (False, []))

    def test_words_of_a_cut_off_turn_lift_nothing_afterwards(self):
        self.message("adhoc", state="read")
        self.receipt("adhoc")
        launch = self.launch()["id"]
        self.says("7", "--say", "go on", FAKE_CUT="1", FAKE_TICKET="", code=1)
        self.submit(f"Jig launch {launch}\n\nMy answer:\nadhoc")
        self.assertEqual(self.lifted(), (False, []))

    def test_unsent_or_missed_words_lift_nothing(self):
        prompt = f"Jig launch {self.launch()['id']}\n\nMy answer:\nadhoc"
        for state in ("sent", "missed", "answered"):
            with self.subTest(state=state):
                self.message("adhoc", state=state)
                self.receipt("adhoc")
                self.submit(prompt)
                self.assertEqual(self.lifted(), (False, []))


if __name__ == "__main__":
    unittest.main()
