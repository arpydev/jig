"""Words that lift a guard are held until the transcript shows the developer typed them."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_guard_command  # noqa: E402
import test_resolve  # noqa: E402
from typed_rows import add, queued_row, user_row  # noqa: E402

setUpModule = test_guard_command.setUpModule

WORDS = "override run-guard why"
REMINDER = f"<system-reminder>\n{WORDS}\n</system-reminder>"
PASTED = f'<pasted_content id="a1">\n{WORDS}\n</pasted_content id="a1">'

TYPED = {
    "terminal": user_row(WORDS),
    "desktop": user_row([{"type": "text", "text": "<system-reminder>\nnote\n</system-reminder>"},
                         {"type": "text", "text": WORDS}], source="sdk"),
    "mid-turn": queued_row(WORDS),
}
NOT_TYPED = {
    "session brief": user_row(WORDS, origin=None, source="sdk", hostSaysNotTyped=True),
    "brief marked human": user_row(WORDS, source="sdk", hostSaysNotTyped=True),
    "session message": user_row(WORDS, origin="peer", source="system", isMeta=True),
    "handed-off session": user_row(WORDS, origin=None, source="sdk"),
    "scheduled prompt": user_row(WORDS, origin=None, source="system", turnOrigin="scheduled"),
    "wake-up": user_row(WORDS, origin=None, source="system", isMeta=True, wakeupSource="loop"),
    "claude -p": user_row(WORDS, origin=None, source="sdk"),
    "report": user_row(WORDS, origin="task-notification", source="system"),
    "agent mid-turn": queued_row(WORDS, origin="peer", isMeta=True),
    "report mid-turn": queued_row(WORDS, origin="task-notification"),
    "accepted suggestion": user_row(WORDS, source="suggestion_accepted"),
    "unknown source": user_row(WORDS, source="something-new"),
}


class HeldWords(test_resolve.Project):
    guard, answer, tool, write, prompt, reason = (
        getattr(test_guard_command.Command, name)
        for name in ("guard", "answer", "tool", "write", "prompt", "reason"))

    def setUp(self):
        super().setUp()
        self.put(test_resolve.LEGACY)
        self.marker = os.path.join(self.home, "run-sessions", "s1.json")
        self.transcript = os.path.join(self.top, "t.jsonl")

    def fresh(self, *earlier):
        for path in (self.marker, self.transcript):
            if os.path.exists(path):
                os.remove(path)
        add(self.transcript, *earlier)

    def say(self, text=WORDS, **more):
        more.setdefault("transcript_path", self.transcript)
        return self.answer("run", dict(self.prompt(text), **more))

    def change(self):
        out = self.answer("call", self.write("a.py"))
        return not self.reason(out), out.get("systemMessage", "")

    def test_words_the_developer_typed_lift_the_deny_at_the_next_call(self):
        for name, row in TYPED.items():
            with self.subTest(name):
                self.fresh()
                self.say()
                add(self.transcript, row)
                self.assertEqual(self.change(), (True, ""))

    def test_words_after_a_blank_line_lift_only_once(self):
        self.say(f"\n\n{WORDS}")
        add(self.transcript, user_row(f"\n\n{WORDS}"))
        self.assertTrue(self.change()[0])
        self.assertFalse(self.change()[0])

    def test_words_from_any_other_author_lift_nothing(self):
        for name, row in NOT_TYPED.items():
            with self.subTest(name):
                self.fresh(user_row(WORDS))
                self.say()
                add(self.transcript, row)
                lifted, warned = self.change()
                self.assertFalse(lifted)
                self.assertIn("confirm", warned)
                self.assertEqual(self.change(), (False, ""))

    def test_words_in_a_reminder_or_a_pasted_block_are_never_held(self):
        for block in (REMINDER, PASTED):
            with self.subTest(block=block):
                self.fresh()
                self.say(block)
                add(self.transcript, user_row(block))
                self.assertEqual(self.change(), (False, ""))
        self.fresh()
        self.say(f"{REMINDER}\n{WORDS}")
        add(self.transcript, user_row([{"type": "text", "text": REMINDER}, {"type": "text", "text": WORDS}]))
        self.assertTrue(self.change()[0])

    def test_the_words_wait_for_their_row_and_warn_once(self):
        self.say()
        lifted, warned = self.change()
        self.assertFalse(lifted)
        self.assertIn("confirm", warned)
        self.assertEqual(self.change(), (False, ""))
        add(self.transcript, user_row(WORDS))
        self.assertEqual(self.change(), (True, ""))

    def test_the_next_prompt_drops_words_still_waiting(self):
        self.say()
        self.say("carry on")
        add(self.transcript, user_row(WORDS))
        self.assertFalse(self.change()[0])

    def test_words_the_next_prompt_finds_typed_still_lift(self):
        self.say()
        add(self.transcript, user_row(WORDS))
        self.say("carry on")
        self.assertTrue(self.change()[0])

    def test_an_author_that_cannot_be_read_lifts_nothing_and_warns(self):
        def broken():
            with open(self.transcript, "a") as f:
                f.write("{not json\n")

        for name, path, after in (("no path", None, lambda: None),
                                  ("no file", self.transcript, lambda: None),
                                  ("a folder", self.top, lambda: None),
                                  ("broken row", self.transcript, broken),
                                  ("unknown format", self.transcript,
                                   lambda: add(self.transcript, {"kind": "prompt", "text": WORDS}))):
            with self.subTest(name):
                self.fresh()
                self.say(transcript_path=path)
                after()
                lifted, warned = self.change()
                self.assertFalse(lifted)
                self.assertIn("confirm", warned)
                self.assertEqual(self.change(), (False, ""))

    def test_a_marker_that_holds_nonsense_blocks_no_call_and_lifts_nothing(self):
        os.makedirs(os.path.dirname(self.marker), exist_ok=True)
        with open(self.marker, "w") as f:
            f.write('{"unconfirmed": "nonsense"}')
        self.assertEqual(self.answer("call", self.tool("Bash", {"command": "ls"})), {})
        self.assertFalse(self.change()[0])


if __name__ == "__main__":
    unittest.main()
