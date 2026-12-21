"""Tests for the retro's rollout.py: a Codex rollout read as Claude-shaped records."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "retro", "scripts"))
import rollout  # noqa: E402

SESSIONS = os.path.join(ROOT, "tests", "fixtures", "codex", "sessions", "2026", "12", "21")
MAIN_ID = "019b0000-0000-7000-8000-00000000a001"
CHILD_ID = "019b0000-0000-7000-8000-00000000a002"
MAIN = os.path.join(SESSIONS, f"rollout-2026-12-21T10-00-00-{MAIN_ID}.jsonl")
CHILD = os.path.join(SESSIONS, f"rollout-2026-12-21T10-00-12-{CHILD_ID}.jsonl")


def blocks(entries, kind):
    return [b for e in entries if isinstance(e["message"]["content"], list)
            for b in e["message"]["content"] if b.get("type") == kind]


def shape(entry):
    if blocks([entry], "tool_result"):
        return (entry["type"], "tool_result")
    if blocks([entry], "tool_use"):
        return (entry["type"], "tool_use")
    return (entry["type"], "text")


class RolloutTest(unittest.TestCase):
    def test_a_rollout_is_told_from_a_claude_transcript_by_its_first_record(self):
        self.assertTrue(rollout.is_rollout(MAIN))
        with tempfile.TemporaryDirectory() as temp:
            claude = os.path.join(temp, "rollout-x.jsonl")
            with open(claude, "w", encoding="utf-8") as f:
                f.write(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
            self.assertFalse(rollout.is_rollout(claude))
            self.assertFalse(rollout.is_rollout(os.path.join(temp, "missing.jsonl")))

    def test_the_thread_id_comes_from_the_session_meta_record(self):
        self.assertEqual(rollout.thread_id(MAIN), MAIN_ID)
        self.assertEqual(rollout.thread_id(CHILD), CHILD_ID)

    def test_the_thread_id_falls_back_to_the_file_name(self):
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, "rollout-2026-12-21T10-00-00-abc-123.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write("not json\n")
            self.assertEqual(rollout.thread_id(path), "abc-123")

    def test_messages_and_calls_become_claude_shaped_records_in_order(self):
        entries = list(rollout.entries(MAIN))
        self.assertTrue(all(e["sessionId"] == MAIN_ID and e["timestamp"] for e in entries))
        self.assertEqual([shape(e) for e in entries], [
            ("user", "text"),
            ("assistant", "text"),
            ("assistant", "tool_use"), ("user", "tool_result"),
            ("assistant", "tool_use"), ("user", "tool_result"),
            ("assistant", "tool_use"), ("user", "tool_result"),
            ("assistant", "text"),
            ("user", "text"),
            ("assistant", "text"),
        ])
        self.assertEqual(entries[0]["message"]["content"], "Build the thing")

    def test_the_agents_text_and_reasoning_are_not_records(self):
        text = json.dumps(list(rollout.entries(MAIN)))
        self.assertNotIn("AGENTS.md", text)
        self.assertNotIn("secret-reasoning", text)

    def test_exec_is_a_bash_call_whose_command_is_the_script_text_and_results_keep_the_call_id(self):
        entries = list(rollout.entries(MAIN))
        calls = blocks(entries, "tool_use")
        self.assertEqual([c["id"] for c in calls], ["call_a", "call_b", "call_c"])
        self.assertEqual([c["name"] for c in calls], ["Bash", "Bash", "wait"])
        self.assertEqual(calls[0]["input"]["command"], "cat README.md")
        self.assertEqual(calls[1]["input"]["command"], "python3 skills/retro/scripts/lookups.py abc")
        results = blocks(entries, "tool_result")
        self.assertEqual([r["tool_use_id"] for r in results], ["call_a", "call_b", "call_c"])
        self.assertIn("Hello from the README.", results[0]["content"])
        self.assertEqual(results[2]["content"], "waited")

    def test_the_commands_of_an_exec_leave_out_the_helper_the_script_defines(self):
        code = ('store("","async (cmd)=>{let r=await tools.exec_command({cmd});text(r.output)}");'
                'await eval(load(""))("git status; echo \\"hi\\"")\n')
        self.assertEqual(rollout.command_of(code), 'git status; echo "hi"')

    def test_a_single_quoted_command_keeps_its_inner_double_quotes(self):
        code = """await eval(load("g"))('python3 skills/retro/scripts/lookups.py abc | grep "Lookups"')\n"""
        self.assertIn('python3 skills/retro/scripts/lookups.py abc | grep "Lookups"', rollout.command_of(code).split("\n"))

    def test_a_single_quoted_command_unescapes_its_quotes(self):
        self.assertEqual(rollout.command_of("""x('echo \\'hi\\'')"""), "echo 'hi'")

    def test_a_backtick_command_keeps_its_inner_single_quotes(self):
        code = "text((await tools.exec_command({cmd:`cd skills/retro/scripts; sed -n '1,5p' timing.py`})).output)\n"
        self.assertEqual(rollout.command_of(code), "cd skills/retro/scripts; sed -n '1,5p' timing.py")

    def test_a_literal_json_cannot_read_is_kept_as_written(self):
        code = 'await eval(load(""))("printf \'a\nb\'; grep \\d x")\n'
        self.assertEqual(rollout.command_of(code), "printf 'a\nb'; grep \\d x")

    def test_tokens_per_response_split_cached_and_written_from_fresh_input(self):
        usage = {}
        for e in rollout.entries(MAIN):
            u = e["message"].get("usage")
            if u:
                usage[e["message"]["id"]] = u
        self.assertEqual(list(usage), ["resp_1", "resp_2", "resp_3", "resp_4", "resp_5"])
        self.assertEqual(usage["resp_2"], {"input_tokens": 400, "cache_read_input_tokens": 1000,
                                           "cache_creation_input_tokens": 100, "output_tokens": 80})

    def test_a_response_with_only_reasoning_still_counts_its_tokens(self):
        lines = [{"type": "session_meta", "payload": {"id": "t"}},
                 {"type": "response_item", "timestamp": "2026-12-21T10:00:00Z",
                  "payload": {"type": "reasoning", "summary": []}},
                 {"type": "token_usage_record", "timestamp": "2026-12-21T10:00:01Z",
                  "payload": {"response_id": "resp_r", "usage": {"input_tokens": 10, "output_tokens": 2}}}]
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, "rollout-2026-12-21T10-00-00-t.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write("".join(json.dumps(line) + "\n" for line in lines))
            entries = list(rollout.entries(path))
        self.assertEqual([(e["type"], e["message"]["id"], e["message"]["content"]) for e in entries],
                         [("assistant", "resp_r", [])])
        self.assertEqual(entries[0]["message"]["usage"]["input_tokens"], 10)
        self.assertEqual(entries[0]["timestamp"], "2026-12-21T10:00:01Z")

    def test_a_response_with_text_and_a_call_shares_one_message_id(self):
        entries = [e for e in rollout.entries(MAIN) if e["type"] == "assistant"]
        self.assertEqual(entries[0]["message"]["id"], entries[1]["message"]["id"])
        self.assertEqual(entries[1]["message"]["id"], "resp_1")

    def test_subagents_are_the_rollouts_naming_this_thread_as_parent(self):
        self.assertEqual(rollout.subagents(MAIN), [CHILD])
        self.assertEqual(rollout.subagents(CHILD), [])

    def test_records_reads_a_claude_transcript_as_plain_json_lines_skipping_bad_ones(self):
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, "s.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"type": "user"}\nnot json\n{"type": "assistant"}\n')
            self.assertEqual([r["type"] for r in rollout.records(path)], ["user", "assistant"])
        self.assertEqual(len(list(rollout.records(MAIN))), 11)


if __name__ == "__main__":
    unittest.main()
