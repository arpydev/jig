"""Tokens, cost, timing and lookups for a Codex session, through the retro's own scripts."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "retro" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import cost  # noqa: E402
import timing  # noqa: E402
from test_rollout import CHILD, MAIN, MAIN_ID  # noqa: E402
from test_timing import bash, result, with_usage  # noqa: E402

CODEX_HOME = ROOT / "tests" / "fixtures" / "codex"


class CodexTimingTest(unittest.TestCase):
    def setUp(self):
        self.found = timing.analyse([MAIN], scripts={"lookups.py"})
        self.main, self.child = self.found["agents"]

    def test_the_session_and_its_subagent_are_named_by_thread_id(self):
        self.assertEqual((self.main["name"], self.main["main"]), ("0000a001", True))
        self.assertEqual((self.child["name"], self.child["main"]), ("0000a002", False))
        self.assertIsNone(self.child["parent"])

    def test_an_exec_running_a_workflow_script_is_in_the_script_lane(self):
        lanes = {c["label"]: c["lane"] for c in self.main["calls"] if c["lane"] in ("script", "tool")}
        self.assertEqual(lanes, {"Bash": "tool", "lookups.py": "script", "wait": "tool"})
        self.assertEqual(self.found["lanes"]["script"], 10)

    def test_the_developer_lane_runs_from_the_last_reply_to_the_next_user_message(self):
        self.assertEqual(self.found["lanes"]["developer"], 270)

    def test_tokens_count_per_response_with_the_subagent_apart(self):
        tokens = self.main["tokens"]
        self.assertEqual((tokens["calls"], tokens["cache_read"], tokens["cache_write"], tokens["output"]),
                         (5, 7600, 2400, 190))
        self.assertEqual((tokens["first"], tokens["peak"]), (1000, 3000))
        self.assertEqual((self.child["tokens"]["calls"], self.child["tokens"]["cache_read"],
                          self.child["tokens"]["cache_write"], self.child["tokens"]["output"]), (1, 100, 400, 40))


class CodexCostTest(unittest.TestCase):
    def test_cost_rows_give_the_session_then_its_subagent(self):
        with tempfile.TemporaryDirectory() as data:
            found = cost.rows(data, "r", [MAIN], given={MAIN_ID: "build"})
        self.assertEqual([(r["name"], r["phase"], r["main"], r["calls"]) for r in found],
                         [("0000a001", "build", True, 5), ("0000a002", "build", False, 1)])
        self.assertEqual((found[0]["average"], found[0]["total"]), (2000, 10190))

    def test_a_subagent_is_not_counted_twice_when_both_rollouts_are_given(self):
        with tempfile.TemporaryDirectory() as data:
            found = cost.rows(data, "r", [MAIN, CHILD], given={})
        self.assertEqual(sum(r["calls"] for r in found), 6)
        self.assertEqual(sum(r["total"] for r in found), 10190 + 540)

    def test_a_subagent_is_not_counted_twice_when_both_rollouts_are_given_as_relative_paths(self):
        given = [os.path.relpath(MAIN), os.path.relpath(CHILD)]
        with tempfile.TemporaryDirectory() as data:
            found = cost.rows(data, "r", given, given={})
        self.assertEqual(len(found), 2)
        self.assertEqual(sum(r["calls"] for r in found), 6)
        self.assertEqual(len(timing.analyse(given, scripts={"lookups.py"})["agents"]), 2)


class CodexRunStatsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        skill = self.home / ".claude/skills/retro"
        skill.parent.mkdir(parents=True)
        skill.symlink_to(ROOT / "skills/retro")
        self.projects = self.home / ".claude/projects/project"
        self.projects.mkdir(parents=True)
        self.data = self.home / "data"
        (self.data / "runs").mkdir(parents=True)
        (self.data / "runs/example.md").write_text("Skill: implement\n\n## Friction log\nKeep me\n")
        (self.data / "code-index.md").write_text("Last check: 2000-01-01 after 0 rows\n")

    def run_stats(self, *sessions):
        return subprocess.run(
            [sys.executable, "-I", str(self.home / ".claude/skills/retro/scripts/run-stats.py"),
             str(self.data), "example", *sessions],
            env=dict(os.environ, HOME=str(self.home), CLAUDE_PROJECTS_DIR=str(self.home / ".claude/projects"),
                     CODEX_HOME=str(CODEX_HOME)),
            capture_output=True, text=True, check=True)

    def claude_session(self):
        entries = [with_usage(bash("10:00:00", "c1", "cat x.txt"), "c1", output=12), result("10:00:03", "c1")]
        path = self.projects / "claude1.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in entries))
        return str(path)

    def code_index_rows(self):
        return [line for line in (self.data / "code-index.md").read_text().splitlines() if line.startswith("| ")
                and "---" not in line and "Run" not in line.split("|")[1]]

    def test_a_codex_thread_id_gets_cost_and_timing_and_lookups_say_not_available(self):
        out = self.run_stats(MAIN_ID).stdout
        self.assertEqual(out.count(f"Lookups: not available for Codex ({MAIN_ID})"), 1)
        self.assertIn("Code index trial: nothing recorded, the run is Codex only", out)
        self.assertIn("| 0000a001 | unlabelled | 5 | 2,400 | 7,600 | 190 | 1,000 / 2,000 / 3,000 |", out)
        self.assertIn("| ↳ 0000a002 | unlabelled | 1 | 400 | 100 | 40 |", out)
        self.assertNotIn("Exploration calls", out)
        self.assertEqual(self.code_index_rows(), [])

    def test_a_mixed_run_counts_only_the_claude_session_in_lookups(self):
        out = self.run_stats(self.claude_session(), MAIN_ID).stdout
        self.assertEqual(out.count(f"Lookups: not available for Codex ({MAIN_ID})"), 1)
        self.assertIn("Exploration calls: 1", out)
        self.assertEqual(len(self.code_index_rows()), 1)
        self.assertIn("| 0000a001 |", out)

    def test_a_rollout_path_works_as_well_as_its_thread_id(self):
        self.assertIn("| 0000a001 |", self.run_stats(MAIN).stdout)


if __name__ == "__main__":
    unittest.main()
