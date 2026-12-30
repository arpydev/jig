"""`page-guard`: no agent tool call starts `jig ui` or reaches its page."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_resolve  # noqa: E402

setUpModule = test_resolve.setUpModule
HOOK = os.path.join(test_resolve.HOOKS, "jig-guard.sh")
ADDRESS = "http://127.0.0.1:40123/p/my%20shop/"
CODE = "code=" + "0123456789abcdef" * 2
SESSIONS = ("a-stage-session", "a-background-one")


class Page(test_resolve.Project):
    def setUp(self):
        super().setUp()
        jig_binary.built()

    def ask(self, tool, tool_input, session):
        event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                 "cwd": self.root, "session_id": session}
        done = subprocess.run([jig_binary.BINARY, "guard", "call", "--hook", HOOK], input=json.dumps(event),
                              capture_output=True, text=True, env=self.env, check=True)
        said = json.loads(done.stdout or "{}").get("hookSpecificOutput", {})
        reason = said.get("permissionDecisionReason", "")
        return reason if "page-guard: " in reason else ""

    def judged(self, refused, calls):
        for session in SESSIONS:
            for tool, tool_input in calls:
                with self.subTest(session=session, tool=tool, input=tool_input):
                    reason = self.ask(tool, tool_input, session)
                    self.assertEqual(bool(reason), refused, reason)
                    self.assertNotIn("override", reason)

    def commands(self, *commands):
        return [("Bash", {"command": command}) for command in commands]

    def test_a_shell_command_that_runs_jig_ui_is_refused(self):
        self.judged(True, self.commands(
            "jig ui", "~/.jig/bin/jig ui", '"$HOME/.jig/bin/jig" ui', "env -i jig ui", "cd /tmp && jig ui",
            "jig ui > ui.log 2>&1 &", "BROWSER=true nohup ./target/debug/jig ui", "bash -c 'jig ui'",
            'env -i sh -lc "cd x && jig ui"'))

    def test_a_command_that_only_mentions_it_is_let_through(self):
        self.judged(False, self.commands(
            'git commit -m "Refuse jig ui to agents"', "grep -rn 'jig ui' docs", "jig resume --background -- 7",
            "cat > notes.md <<'EOF'\njig ui\nEOF", "bash -c 'echo ok'", "ls ui"))

    def test_a_call_holding_the_pages_address_key_or_code_is_refused(self):
        self.judged(True, [
            ("Bash", {"command": f"curl -s {ADDRESS}"}),
            ("Bash", {"command": "curl -b jig_key_40123=abc http://localhost:40123/"}),
            ("Bash", {"command": f"python3 open.py '?{CODE}'"}),
            ("mcp__Claude_in_Chrome__navigate", {"url": ADDRESS}),
            ("mcp__computer-use__computer_batch", {"actions": [{"action": "type", "text": ADDRESS}]}),
            ("WebFetch", {"url": ADDRESS, "prompt": "read it"}),
        ])

    def test_files_messages_and_other_addresses_are_let_through(self):
        self.judged(False, [
            ("Write", {"file_path": os.path.join(self.root, "a.md"), "content": ADDRESS}),
            ("Edit", {"file_path": os.path.join(self.root, "a.md"), "old_string": "a", "new_string": ADDRESS}),
            ("Read", {"file_path": os.path.join(self.root, ADDRESS)}),
            ("Grep", {"pattern": "jig_key_40123"}),
            ("SendMessage", {"to": "local_1", "message": ADDRESS}),
            ("mcp__ccd_session_mgmt__send_message", {"session_id": "local_1", "message": ADDRESS}),
            ("AskUserQuestion", {"questions": [{"question": ADDRESS}]}),
            ("Agent", {"prompt": f"the page is at {ADDRESS}"}),
            ("mcp__ccd_turn__wrap_up", {"recap": ADDRESS}),
            ("mcp__Claude_in_Chrome__navigate", {"url": "http://127.0.0.1:3000/p"}),
            ("Bash", {"command": "curl http://127.0.0.1:3000/health && grep -n jig_key_ src/ui/checks.rs"}),
            ("Bash", {"command": "curl 'https://example.com/?code=abc123'"}),
        ])


if __name__ == "__main__":
    unittest.main()
