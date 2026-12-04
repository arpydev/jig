"""Tests for the retro's lookups.py."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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


def table(*rows, last_check="none"):
    header = ["# Code index trial", "", f"Last check: {last_check}", "",
              "| Run | Date | Code index queries | Exploration calls | Characters returned | Tokens | Minutes |",
              "|---|---|---|---|---|---|---|"]
    return "\n".join(header + [f"| {run} | {day} | {queries} | 0 | 0 | 0 | 0 |" for run, day, queries in rows]) + "\n"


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
                 "aws dynamodb get-item --table t", "gh pr view 12", "FOO=1 cat f | wc -l"]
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

    def test_missing_transcript_fails_loudly(self):
        run = subprocess.run([sys.executable, "-I", os.path.join(HERE, "lookups.py"), "/no/such.jsonl"],
                             capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("No such transcript", run.stderr)



class CodeIndexTrialTest(unittest.TestCase):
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

    def test_run_names_are_stripped_and_a_pipe_is_refused(self):
        run_data = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, run_data)
        path = self.indexed_run()
        lookups.record(run_data, " ABC-1 ", [path], scripts=SCRIPTS)
        self.assertIn("already recorded", lookups.record(run_data, "ABC-1", [path], scripts=SCRIPTS))
        with self.assertRaises(SystemExit) as refused:
            lookups.record(run_data, "ABC|2", [path], scripts=SCRIPTS)
        self.assertIn("|", str(refused.exception.code))
        with open(os.path.join(run_data, "code-index.md"), encoding="utf-8") as f:
            self.assertEqual([line.split("|")[1] for line in f if line.startswith("| ABC")], [" ABC-1 "])

    def test_record_twice_keeps_one_row(self):
        run_data = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.unlink(os.path.join(run_data, f)) for f in os.listdir(run_data)] and os.rmdir(run_data))
        path = self.indexed_run()
        command = [sys.executable, "-I", os.path.join(HERE, "lookups.py"), "--record", run_data, "ABC-1", path]
        first = subprocess.run(command, capture_output=True, text=True)
        second = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual((first.returncode, second.returncode), (0, 0), first.stderr + second.stderr)
        self.assertIn("already recorded", second.stdout)
        with open(os.path.join(run_data, "code-index.md"), encoding="utf-8") as f:
            rows = [line for line in f if line.startswith("| ABC-1 ")]
        self.assertEqual(rows, ["| ABC-1 | 2026-12-10 | 2 | 0 | 0 | 1200 | 30 |\n"])

    def test_baseline_rows_are_marked(self):
        run_data = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.unlink(os.path.join(run_data, f)) for f in os.listdir(run_data)] and os.rmdir(run_data))
        lookups.record(run_data, "ABC-0", [self.indexed_run()], baseline=True, scripts=SCRIPTS)
        with open(os.path.join(run_data, "code-index.md"), encoding="utf-8") as f:
            self.assertIn("| ABC-0 (baseline) | 2026-12-10 |", f.read())

    def test_check_due_after_ten_index_runs_since_the_last_check(self):
        today = date(2026, 12, 20)
        nine = [(f"R{i}", "2026-12-15", 1) for i in range(9)]
        unused = [("U", "2026-12-15", 0)]
        old = [("O", "2026-12-04", 3)]
        self.assertEqual(lookups.trial_status(table(*nine, *unused, *old, last_check="2026-12-05"), today), "")
        self.assertEqual(lookups.trial_status(table(*nine, ("R9", "2026-12-16", 2), last_check="2026-12-05"), today),
                         "code index check due")

    def test_check_due_a_month_after_the_last_check(self):
        rows = table(("R", "2027-02-01", 1), last_check="2027-01-10")
        self.assertEqual(lookups.trial_status(rows, date(2027, 2, 9)), "")
        self.assertEqual(lookups.trial_status(rows, date(2027, 2, 10)), "code index check due")

    def test_first_check_due_by_the_first_check_date(self):
        self.assertEqual(lookups.trial_status(table(), date(2027, 1, 3)), "")
        self.assertEqual(lookups.trial_status(table(), date(2027, 1, 4)), "code index check due")

    def test_trial_ended(self):
        rows = table(last_check="2027-06-01")
        self.assertEqual(lookups.trial_status(rows, date(2027, 6, 3)), "")
        self.assertEqual(lookups.trial_status(rows, date(2027, 6, 4)),
                         "code index trial ended: decide keep, expand or remove")

    def test_checked_sets_the_last_check(self):
        run_data = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.unlink(os.path.join(run_data, f)) for f in os.listdir(run_data)] and os.rmdir(run_data))
        lookups.record(run_data, "R", [self.indexed_run()], scripts=SCRIPTS)
        lookups.checked(run_data, date(2027, 1, 4))
        with open(os.path.join(run_data, "code-index.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("Last check: 2027-01-04", text)
        self.assertEqual(lookups.trial_status(text, date(2027, 1, 5)), "")

    def test_a_check_counts_the_rows_recorded_after_it_whatever_their_dates(self):
        today = date(2026, 12, 20)
        before = [(f"B{i}", "2026-12-15", 1) for i in range(5)]
        after = [(f"A{i}", "2026-12-04", 1) for i in range(10)]
        self.assertEqual(lookups.trial_status(table(*before, *after[:9], last_check="2026-12-15 after 5 rows"), today), "")
        self.assertEqual(lookups.trial_status(table(*before, *after, last_check="2026-12-15 after 5 rows"), today),
                         "code index check due")

    def test_checked_records_the_row_count_and_later_rows_count(self):
        run_data = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, run_data)
        lookups.record(run_data, "R", [self.indexed_run()], scripts=SCRIPTS)
        self.assertEqual(lookups.checked(run_data, date(2026, 12, 10)).split(" in ")[0], "last check set to 2026-12-10 after 1 rows")
        for i in range(10):
            message = lookups.record(run_data, f"S{i}", [self.indexed_run()], scripts=SCRIPTS, today=date(2026, 12, 11))
        with open(os.path.join(run_data, "code-index.md"), encoding="utf-8") as f:
            self.assertIn("Last check: 2026-12-10 after 1 rows\n", f.read())
        self.assertIn("code index check due", message)

    def test_month_rule_clamps_to_the_end_of_a_shorter_month(self):
        self.assertEqual(lookups.trial_status(table(last_check="2027-01-31"), date(2027, 2, 27)), "")
        self.assertEqual(lookups.trial_status(table(last_check="2027-01-31"), date(2027, 2, 28)), "code index check due")
        self.assertEqual(lookups.month_after(date(2028, 1, 31)), date(2028, 2, 29))
        self.assertEqual(lookups.month_after(date(2026, 12, 31)), date(2027, 1, 31))

    def test_retro_step_points_at_the_table_and_logs_index_misses(self):
        with open(os.path.join(ROOT, "skills", "retro", "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("lookups.py --record", text)
        self.assertIn("code index check due", text)
        self.assertIn("<runData>/code-index.md", text)
        self.assertIn("the code index could have answered", text)

    def test_trial_dates_are_in_one_place(self):
        files = subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True, check=True).stdout.split()
        pattern = __import__("re").compile(r"2027-0[16]-04|4 (January|June) 2027|2027, [16], 4")
        hits = []
        for name in files:
            if name.startswith("tests/") or not os.path.isfile(os.path.join(ROOT, name)):
                continue
            with open(os.path.join(ROOT, name), encoding="utf-8", errors="ignore") as f:
                hits += [name for line in f if pattern.search(line)]
        self.assertEqual(hits, ["skills/retro/scripts/lookups.py", "skills/retro/scripts/lookups.py"])
        with open(os.path.join(HERE, "lookups.py"), encoding="utf-8") as f:
            self.assertIn("remove after the trial decision", f.read())


if __name__ == "__main__":
    unittest.main()
