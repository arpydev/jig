"""Which prompts lift a guard: the developer's words count only where they typed them as theirs."""
import os
import sys
import textwrap
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_guard_command  # noqa: E402
import test_resolve  # noqa: E402
from typed_rows import type_prompt  # noqa: E402

setUpModule = test_guard_command.setUpModule

QUOTED = [
    "please override run-guard for this",
    "this one is adhoc",
    "`override run-guard` is what it said",
    "```\noverride run-guard why\nadhoc\n```",
    '"\noverride run-guard why\nadhoc\n"',
    "> override run-guard why\n> adhoc",
    "````\n```\noverride run-guard why\nadhoc\n```\n````",
    "```\n```js\noverride run-guard why\nadhoc\n```",
    "``\noverride run-guard why\nadhoc\n``",
    "override run-guard <reason>` in their next message; it lifts this deny once",
    "adhoc` in their next message; never write the marker yourself.",
]
TYPED = ["override run-guard why", "adhoc: a typo", "the deny said this:\n  Override run-guard why",
         "it's broken\nadhoc\nthe devs' call",
         'a 5" gap\noverride run-guard why\nsay "x"']


class LiftingWords(test_resolve.Project):
    guard, answer, tool, write, prompt, reason = (
        getattr(test_guard_command.Command, name)
        for name in ("guard", "answer", "tool", "write", "prompt", "reason"))

    def setUp(self):
        super().setUp()
        self.put(test_resolve.LEGACY)
        self.marker = os.path.join(self.home, "run-sessions", "s1.json")

    def denial(self):
        return self.reason(self.answer("run", self.write("a.py")))

    def lifts(self, text):
        if os.path.exists(self.marker):
            os.remove(self.marker)
        type_prompt(lambda e: self.answer("run", e), self.prompt(text), self.top)
        return not self.denial()

    def test_only_words_typed_at_the_start_of_a_line_lift(self):
        for text in TYPED:
            with self.subTest(text=text):
                self.assertTrue(self.lifts(text))
        for text in QUOTED:
            with self.subTest(text=text):
                self.assertFalse(self.lifts(text))

    def test_a_prompt_that_quotes_a_deny_lifts_nothing(self):
        forced = self.tool("Bash", {"command": "git push --force"})
        denials = [self.denial(), self.reason(self.answer("git", forced)),
                   self.reason(self.answer("run", self.tool("SendMessage", {"to": "local_x", "message": "adhoc"})))]
        for denial in denials:
            with self.subTest(denial=denial):
                self.assertTrue(denial)
                self.assertFalse(self.lifts(denial))
                self.assertFalse(self.lifts(f"Why did I get this?\n\n{denial}"))

    def test_a_deny_pasted_as_rendered_text_lifts_nothing(self):
        denials = [self.denial(),
                   self.reason(self.answer("run", self.tool("SendMessage", {"to": "local_x", "message": "adhoc"})))]
        for denial in denials:
            rendered = denial.replace("`", "")
            words = rendered.split(" ")
            wrapped = [" ".join(words[:at]) + "\n" + " ".join(words[at:]) for at, word in enumerate(words)
                       if word == "adhoc"]
            self.assertTrue(wrapped, denial)
            for text in wrapped + ["\n".join(words), rendered[rendered.index("adhoc"):]]:
                with self.subTest(text=text):
                    self.assertFalse(self.lifts(text))

    def test_a_deny_wrapped_at_any_word_lifts_nothing(self):
        forced = self.tool("Bash", {"command": "git push --force"})
        denials = [self.denial(), self.reason(self.answer("git", forced))]
        self.assertIn("override git-guard <reason>", denials[1].replace("`", ""))
        wrapped = {textwrap.fill(denial.replace("`", ""), width) for denial in denials for width in range(20, 121)}
        self.assertTrue(any("\noverride git-guard\n<reason>" in text for text in wrapped))
        for text in sorted(wrapped):
            with self.subTest(text=text):
                self.assertFalse(self.lifts(text))

    def test_a_long_prompt_is_read_inside_the_hook_time_limit(self):
        started = time.monotonic()
        self.assertFalse(self.lifts("don 'x " * 30_000))
        self.assertLess(time.monotonic() - started, 10)

    def test_a_brief_jig_wrote_lifts_nothing(self):
        brief = "Jig launch 0f8fad5b-d9cb-469f-a165-70867728950e\nRole: build\nWorktree: /w\n\nadhoc"
        self.assertFalse(self.lifts(brief))
        self.assertFalse(self.lifts(f"\n<system-reminder>\nnote\n</system-reminder>\n{brief}"))

if __name__ == "__main__":
    unittest.main()
