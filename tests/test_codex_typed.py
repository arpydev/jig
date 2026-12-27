"""In Codex, lifting words count only in a thread the developer started."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_codex_guard  # noqa: E402

CHANGE = "*** Begin Patch\n*** Add File: a.py\n+x = 1\n*** End Patch"


class CodexTyped(test_codex_guard.GuardBase):
    def lifts(self, thread_source, source="cli"):
        meta = {"id": "parent", "source": source, "thread_source": thread_source}
        self.transcript.write_text(json.dumps({"type": "session_meta", "payload": meta}) + "\n")
        self.said = self.answer(event="UserPromptSubmit", prompt="adhoc").get("systemMessage", "")
        return self.call(CHANGE, "apply_patch") == {}

    def test_an_agent_created_thread_lifts_nothing(self):
        self.assertFalse(self.lifts("agent_created_thread"))
        self.assertIn("weren't taken", self.said)
        self.assertTrue(self.lifts("user"))

    def test_a_codex_exec_thread_lifts_nothing(self):
        self.assertFalse(self.lifts("user", source="exec"))


if __name__ == "__main__":
    unittest.main()
