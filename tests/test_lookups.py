"""Tests for the retro's lookups.py."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "retro", "scripts")
sys.path.insert(0, HERE)
import lookups  # noqa: E402

SCRIPTS = {"review-gather", "transcript.py"}


def developer(text):
    return {"type": "user", "message": {"content": text}}


def call(call_id, name, tool_input):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": call_id, "name": name, "input": tool_input}]}}


def used(message_id, at, tokens_in, tokens_out, *blocks):
    return {"type": "assistant", "timestamp": at, "message": {
        "id": message_id, "content": list(blocks),
        "usage": {"input_tokens": tokens_in, "cache_creation_input_tokens": 0,
                  "cache_read_input_tokens": 0, "output_tokens": tokens_out}}}


def bash(call_id, command):
    return {"type": "tool_use", "id": call_id, "name": "Bash", "input": {"command": command}}


def result(call_id, text):
    return {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": call_id, "content": text}]}}


class LookupsTest(unittest.TestCase):
    def transcript(self, *entries):
        handle = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        for entry in entries:
            handle.write(json.dumps(entry) + "\n")
        handle.write("not json\n")
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_counts_exploration_with_result_sizes_and_developer_markers(self):
        path = self.transcript(
            developer("Which PRs belong to ABC-1?"),
            call("a", "Grep", {"pattern": "ABC-1", "path": "cdk"}), result("a", "x" * 1500),
            call("b", "Bash", {"command": "cd repo && gh pr list --search ABC-1"}), result("b", "y" * 10),
            call("c", "Edit", {"file_path": "f.ts"}), result("c", "ok"),
        )
        out = lookups.report([path], scripts=SCRIPTS)
        self.assertIn("Exploration calls: 2 (results 1.5k chars)", out)
        self.assertIn("--- developer: Which PRs belong to ABC-1?", out)
        self.assertIn("'ABC-1' cdk", out)
        self.assertIn("gh pr list", out)
        self.assertNotIn("f.ts", out)
        self.assertNotIn("xxx", out)  # result contents are never printed

    def test_script_runs_are_counted_not_explored(self):
        path = self.transcript(
            call("a", "Bash", {"command": "~/.claude/skills/my-skill/scripts/review-gather ABC-1"}),
            call("b", "Bash", {"command": "python3 -I /x/transcript.py s.jsonl > t.txt"}),
            call("c", "Bash", {"command": "sed -n 1,15p scripts/review-gather"}),
        )
        out = lookups.report([path], scripts=SCRIPTS)
        self.assertIn("Script runs: review-gather x1, transcript.py x1", out)
        self.assertIn("Exploration calls: 1", out)  # reading a script's source is exploration

    def test_classifies_bash_commands(self):
        reads = ["git -C /repo log --oneline -5", "grep -rn foo .", "sed -n 1,5p f",
                 "aws dynamodb get-item --table t", "gh pr view 12", "FOO=1 cat f | wc -l",
                 "cd repo && for f in a b; do echo \"$f\"; sed -n 1,5p $f; done", "if true; then cat f; fi"]
        writes = ["cat > retros/x.md <<'EOF'\nhello\nEOF", "git commit -m x", "gh pr merge 12", "gh api -X POST repos/x", "sed -i '' s/a/b/ f",
                  "pnpm run test", "aws s3 cp a b", "mv a b"]
        for command in reads:
            self.assertTrue(lookups.is_read_bash(command), command)
        for command in writes:
            self.assertFalse(lookups.is_read_bash(command), command)

    def test_read_type_mcp_calls_only(self):
        self.assertTrue(lookups.is_exploration("mcp__plugin_atlassian_atlassian__getJiraIssue", {}))
        self.assertTrue(lookups.is_exploration("mcp__plugin_atlassian_atlassian__searchJiraIssuesUsingJql", {}))
        self.assertFalse(lookups.is_exploration("mcp__plugin_atlassian_atlassian__createJiraIssue", {}))

    def test_skill_file_reads_are_left_out_and_mcp_names_shortened(self):
        path = self.transcript(
            call("a", "Bash", {"command": "cat ~/.claude/skills/my-skill/references/plan.md"}),
            call("b", "mcp__plugin_atlassian_atlassian__getJiraIssue", {"issueIdOrKey": "ABC-1"}),
        )
        out = lookups.report([path], scripts=SCRIPTS)
        self.assertIn("Exploration calls: 1", out)
        self.assertIn("1 skill-file reads left out", out)
        self.assertIn("mcp:getJiraIssue", out)
        self.assertNotIn("plan.md", out)

    def test_scripts_only(self):
        path = self.transcript(call("a", "Grep", {"pattern": "x"}))
        self.assertEqual(lookups.report([path], scripts_only=True, scripts=SCRIPTS), "Script runs: none")

    def test_finds_workflow_scripts_next_to_itself(self):
        found = lookups.workflow_scripts(lookups.skills_root())
        self.assertIn("lookups.py", found)
        self.assertNotIn("test_lookups.py", found)

    def test_actions_are_listed_apart_from_exploration(self):
        path = self.transcript(
            developer("Hand the ticket back to the author"),
            call("a", "Grep", {"pattern": "needle"}), result("a", "x" * 50),
            call("b", "mcp__plugin_atlassian_atlassian__editJiraIssue", {"issueIdOrKey": "ABC-1"}), result("b", "y" * 2500),
            call("c", "Bash", {"command": "gh pr comment 12 --body done"}), result("c", "ok"),
            call("d", "Bash", {"command": "pnpm run deploy:personal"}), result("d", "ok"),
            call("e", "Edit", {"file_path": "edited.ts"}),
            call("f", "Write", {"file_path": "written.md"}),
            call("g", "Bash", {"command": "~/.claude/skills/my-skill/scripts/review-gather ABC-1"}),
            call("h", "mcp__ccd_turn__update_plan", {"advance": True}),
            call("i", "TodoWrite", {"todos": []}),
        )
        out = lookups.report([path], scripts=SCRIPTS)
        self.assertIn("Action calls: 3 (results 2.5k chars)", out)
        exploration, actions = out.split("\nActions\n")
        self.assertIn("'needle'", exploration)
        self.assertNotIn("needle", actions)
        self.assertIn("--- developer: Hand the ticket back to the author", actions)
        self.assertIn("mcp:editJiraIssue", actions)
        self.assertIn("2.5k", actions)
        self.assertIn("gh pr comment 12", actions)
        self.assertIn("pnpm run deploy:personal", actions)
        for left_out in ("edited.ts", "written.md", "review-gather ABC-1", "update_plan", "TodoWrite", "yyy"):
            self.assertNotIn(left_out, actions)

    def test_a_packs_own_scripts_folder_counts_as_workflow_scripts(self):
        home = tempfile.mkdtemp()
        pack = tempfile.mkdtemp()
        os.makedirs(os.path.join(pack, "scripts"))
        with open(os.path.join(pack, "scripts", "issue-tool"), "w") as fh:
            fh.write("p.add_parser('assign')\n")
        with open(os.path.join(home, "workflow-packs"), "w") as fh:
            fh.write(pack + "\n")
        os.environ["CLAUDE_HOME"] = home
        self.addCleanup(os.environ.pop, "CLAUDE_HOME")
        path = self.transcript(call("a", "Bash", {"command": f"{pack}/scripts/issue-tool assign X-1 someone"}))
        self.assertIn("Script runs: issue-tool x1", lookups.report([path], scripts_only=True))

    def projects(self, *layout):
        root = tempfile.mkdtemp()
        for folder, sid in layout:
            os.makedirs(os.path.join(root, folder), exist_ok=True)
            open(os.path.join(root, folder, sid + ".jsonl"), "w").close()
        os.environ["CLAUDE_PROJECTS_DIR"] = root
        self.addCleanup(os.environ.pop, "CLAUDE_PROJECTS_DIR")
        return root

    def test_resolve_passes_an_existing_path_through(self):
        path = self.transcript(developer("hi"))
        self.projects()
        self.assertEqual(lookups.resolve_transcripts([path]), [path])

    def test_resolve_turns_a_session_id_into_its_transcript(self):
        root = self.projects(("proj-a", "abc-123"), ("proj-b", "other"))
        self.assertEqual(lookups.resolve_transcripts(["abc-123"]), [os.path.join(root, "proj-a", "abc-123.jsonl")])

    def test_resolve_unknown_id_fails_loudly(self):
        self.projects(("proj-a", "abc-123"))
        with self.assertRaises(SystemExit) as raised:
            lookups.resolve_transcripts(["nope-999"])
        self.assertIn("No such transcript: nope-999", str(raised.exception))

    def test_resolve_ambiguous_id_fails_loudly(self):
        self.projects(("proj-a", "abc-123"), ("proj-b", "abc-123"))
        with self.assertRaises(SystemExit) as raised:
            lookups.resolve_transcripts(["abc-123"])
        self.assertIn("abc-123 matches 2 transcripts", str(raised.exception))

    def codex_home(self, *rollouts):
        root = tempfile.mkdtemp()
        for day, thread in rollouts:
            folder = os.path.join(root, "sessions", "2026", "12", day)
            os.makedirs(folder, exist_ok=True)
            open(os.path.join(folder, f"rollout-2026-12-{day}T10-00-00-{thread}.jsonl"), "w").close()
        os.environ["CODEX_HOME"] = root
        self.addCleanup(os.environ.pop, "CODEX_HOME")
        return root

    def test_resolve_turns_a_codex_thread_id_into_its_rollout(self):
        self.projects()
        root = self.codex_home(("20", "019b-aaaa"), ("21", "019b-bbbb"))
        self.assertEqual(lookups.resolve_transcripts(["019b-bbbb"]),
                         [os.path.join(root, "sessions", "2026", "12", "21", "rollout-2026-12-21T10-00-00-019b-bbbb.jsonl")])

    def test_resolve_ambiguous_codex_thread_id_fails_loudly(self):
        self.projects()
        self.codex_home(("20", "019b-aaaa"), ("21", "019b-aaaa"))
        with self.assertRaises(SystemExit) as raised:
            lookups.resolve_transcripts(["019b-aaaa"])
        self.assertIn("019b-aaaa matches 2 transcripts", str(raised.exception))

    def test_resolve_unknown_id_still_fails_when_codex_has_other_threads(self):
        self.projects()
        self.codex_home(("20", "019b-aaaa"))
        with self.assertRaises(SystemExit) as raised:
            lookups.resolve_transcripts(["nope-999"])
        self.assertIn("No such transcript: nope-999", str(raised.exception))

    def test_missing_transcript_fails_loudly(self):
        run = subprocess.run([sys.executable, "-I", os.path.join(HERE, "lookups.py"), "/no/such.jsonl"],
                             capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("No such transcript", run.stderr)



class RunCostTest(unittest.TestCase):
    def transcript(self, *entries):
        return LookupsTest.transcript(self, *entries)

    def indexed_run(self):
        return self.transcript(
            developer("Where is the order total worked out?"),
            used("m1", "2026-12-10T09:00:00Z", 100, 20,
                 bash("a", "python3 -I ~/.claude/skills/ast/scripts/code_index.py definition orderTotal")),
            result("a", "z" * 300),
            used("m1", "2026-12-10T09:00:01Z", 100, 20,
                 bash("b", "cd repo && python3 ~/.claude/skills/ast/scripts/code_index.py callers orderTotal")),
            result("b", "z" * 200),
            used("m2", "2026-12-10T09:30:00Z", 1000, 80, {"type": "text", "text": "done"}),
        )

    def test_totals_add_tokens_time_and_code_index_queries(self):
        cost = lookups.explore([self.indexed_run()], scripts=SCRIPTS)["cost"]
        self.assertEqual(cost["code index queries"], 2)
        self.assertEqual(cost["tokens"], 1200)
        self.assertEqual(cost["minutes"], 30)
        self.assertEqual(cost["date"], "2026-12-10")
        out = lookups.report([self.indexed_run()], scripts=SCRIPTS)
        self.assertIn("Run cost: 1200 tokens, 30 minutes, 2 code index queries", out)

    def test_time_leaves_out_idle_gaps_over_half_an_hour(self):
        path = self.transcript(
            used("m1", "2026-12-10T09:00:00Z", 1, 1, {"type": "text", "text": "a"}),
            used("m2", "2026-12-10T09:20:00Z", 1, 1, {"type": "text", "text": "b"}),
            used("m3", "2026-12-11T14:00:00Z", 1, 1, {"type": "text", "text": "c"}),
            used("m4", "2026-12-11T14:10:00Z", 1, 1, {"type": "text", "text": "d"}),
        )
        self.assertEqual(lookups.explore([path], scripts=SCRIPTS)["cost"]["minutes"], 30)

    def test_tokens_include_the_runs_subagents_once_per_message(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder)
        main = os.path.join(folder, "s1.jsonl")
        with open(main, "w") as f:
            f.write(json.dumps(used("m1", "2026-12-10T09:00:00Z", 100, 20, {"type": "text", "text": "a"})) + "\n")
        os.makedirs(os.path.join(folder, "s1", "subagents"))
        for name, entries in (("agent-a.jsonl", [used("s1", "2026-12-10T09:01:00Z", 1000, 5, {"type": "text", "text": "b"}),
                                                  used("s1", "2026-12-10T09:01:01Z", 1000, 5, {"type": "text", "text": "c"})]),
                              ("agent-b.jsonl", [used("s2", "2026-12-10T09:02:00Z", 30000, 0, {"type": "text", "text": "d"})])):
            with open(os.path.join(folder, "s1", "subagents", name), "w") as f:
                f.writelines(json.dumps(e) + "\n" for e in entries)
        with open(os.path.join(folder, "s2.jsonl"), "w") as f:
            f.write(json.dumps(used("m9", "2026-12-10T09:00:00Z", 7, 0, {"type": "text", "text": "e"})) + "\n")
        self.assertEqual(lookups.explore([main], scripts=SCRIPTS)["cost"]["tokens"], 120 + 1005 + 30000)

    def test_a_timestamp_with_no_offset_is_read_as_utc(self):
        path = self.transcript(
            used("m1", "2026-12-10T09:00:00Z", 1, 1, {"type": "text", "text": "a"}),
            used("m2", "2026-12-10T09:10:00", 1, 1, {"type": "text", "text": "b"}),
            used("m3", "2026-12-10T09:25:00+00:00", 1, 1, {"type": "text", "text": "c"}),
        )
        self.assertEqual(lookups.explore([path], scripts=SCRIPTS)["cost"]["minutes"], 25)


if __name__ == "__main__":
    unittest.main()
