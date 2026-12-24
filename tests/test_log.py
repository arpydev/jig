"""Exercise the installed retro CLI against a disposable workflow repository."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock


class RunLogTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "demo"
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        config = self.repo / ".claude/workflow.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"runData": "custom data"}))
        skills = Path(tmp.name) / "home/.claude/skills"
        skills.mkdir(parents=True)
        (skills / "retro").symlink_to(Path(__file__).resolve().parents[1] / "skills/retro")
        self.script = skills / "retro/scripts/log.py"
        self.cwd = self.repo / "subdir"
        self.cwd.mkdir()
        self.log = self.repo / "custom data/runs/52.md"

    def start(self, run="52"):
        return self.cli("start", run)

    def cli(self, *args):
        return subprocess.run(["python3", "-I", self.script, *args], cwd=self.cwd,
                              env=dict(os.environ, CLAUDE_CODE_SESSION_ID="session-1"),
                              capture_output=True, text=True)

    def test_creates_standard_log_in_configured_directory(self):
        result = self.start()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text(), f"""# 52: <summary>

Started: {date.today()}  Repo: demo
Sessions: session-1
Skill: <the workflow skill running>

## Friction log
| Step | Type | What happened | Cost |
|---|---|---|---|

## Retro outcome
| Lesson | Fix went to | Change |
|---|---|---|
""")

    def test_invalid_run_data_rejected_before_creating_runs_directory(self):
        for settings in ({}, {"runData": None}, {"runData": ""}, {"runData": " "}, {"runData": 1}):
            for args in (("start", "52"), ("add", "52", "Build", "Delay", "Retry")):
                with self.subTest(settings=settings, command=args[0]), tempfile.TemporaryDirectory() as tmp:
                    self.cwd = Path(tmp)
                    subprocess.run(["git", "init", "-q"], cwd=self.cwd, check=True)
                    config = self.cwd / ".claude/workflow.json"
                    config.parent.mkdir()
                    config.write_text(json.dumps(settings))
                    result = self.cli(*args)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("runData", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertFalse(list(self.cwd.rglob("runs")))

    def test_start_preserves_existing_log(self):
        self.log.parent.mkdir(parents=True)
        original = b"# Existing run\r\nSessions: previous\r\n## Retro outcome\r\nDone"
        self.log.write_bytes(original)
        result = self.start()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_bytes(), original)

    def test_run_cannot_escape_runs_directory(self):
        result = self.start("../outside")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("run", result.stderr)
        self.assertFalse((self.log.parent.parent / "outside.md").exists())

    def test_directory_at_log_path_is_an_error(self):
        self.log.mkdir(parents=True)
        result = self.start()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("52.md", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_add_inserts_before_retro_and_keeps_prior_rows(self):
        self.assertEqual(self.start().returncode, 0)
        before, after = self.log.read_text().split("\n## Retro outcome")
        for step in ("Plan", "Build"):
            result = self.cli("add", "52", step, "Tool failed", "One retry")
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text(), before +
                         "| Plan |  | Tool failed | One retry |\n"
                         "| Build |  | Tool failed | One retry |\n\n## Retro outcome" + after)

    def test_typed_row_at_end_of_implement_log(self):
        self.log.parent.mkdir(parents=True)
        original = (b"Sessions: a, b\r\nSkill: implement\r\n\r\n## Friction log\r\n"
                    b"| Step | Type | What happened | Cost |\r\n|---|---|---|---|\r\n"
                    b"| Plan | Stall | Missing tool | Retry |")
        self.log.write_bytes(original)
        result = self.cli("add", "52", "Build", "Tool failed", "One retry", "--type", "Stall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_bytes(), original + b"\r\n| Build | Stall | Tool failed | One retry |\r\n")

    def test_markdown_stays_one_row_with_four_cells(self):
        self.assertEqual(self.start().returncode, 0)
        result = self.cli("add", "52", "A|B", "first\r\nsecond | third", "1\nretry", "--type", "X|Y")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(r"| A\|B | X\|Y | first<br>second \| third | 1<br>retry |", self.log.read_text().splitlines())

    def test_start_names_the_skill_it_was_given(self):
        result = self.cli("start", "52", "--skill", "implement")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("\nSkill: implement\n", self.log.read_text())

    def test_start_works_where_hard_links_are_refused(self):
        sys.path.insert(0, str(self.script.parent))
        import log
        self.log.parent.mkdir(parents=True)
        with mock.patch("os.link", side_effect=PermissionError("no hard links")):
            self.assertTrue(log.start(self.log, "52", "demo", "session-1", "implement"))
        self.assertIn("\nSkill: implement\n", self.log.read_text())

    def test_start_says_whether_it_created_the_log(self):
        first, second = self.start(), self.start()
        self.assertEqual(first.stdout, f"created {self.log}\n")
        self.assertEqual(second.stdout, f"exists, unchanged {self.log}\n")

    def test_add_prints_the_row_it_wrote(self):
        self.assertEqual(self.start().returncode, 0)
        result = self.cli("add", "52", "Build", "a|b", "Retry", "--type", "Stall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "| Build | Stall | a\\|b | Retry |\n")

    def test_backslash_before_pipe_cannot_split_the_row(self):
        self.assertEqual(self.start().returncode, 0)
        result = self.cli("add", "52", "Build", r"a\|b", "Retry")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(r"| Build |  | a\\\|b | Retry |", self.log.read_text().splitlines())

    def test_failed_start_can_be_retried(self):
        result = subprocess.run(
            ["sh", "-c", 'ulimit -f 0 && exec "$@"', "sh", "python3", "-I", self.script, "start", "52"],
            cwd=self.cwd, capture_output=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.start().returncode, 0)
        self.assertEqual(self.cli("add", "52", "Build", "Delay", "Retry").returncode, 0)

    def test_failed_append_preserves_log(self):
        self.assertEqual(self.start().returncode, 0)
        original = self.log.read_bytes()
        result = subprocess.run(
            ["sh", "-c", 'ulimit -f 1 && exec "$@"', "sh", "python3", "-I", self.script,
             "add", "52", "Build", "x" * 4096, "Retry"],
            cwd=self.cwd, capture_output=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.log.read_bytes(), original)

    def test_concurrent_appends_keep_every_row(self):
        self.assertEqual(self.start().returncode, 0)
        before, after = self.log.read_text().split("\n## Retro outcome")
        before += "| Plan | Stall | Delay | Retry |\n" * 50000
        self.log.write_text(before + "\n## Retro outcome" + after)
        steps = [f"Build {i}" for i in range(6)]
        writers = [subprocess.Popen(["python3", "-I", self.script, "add", "52", step, "Delay", "Retry"],
                                    cwd=self.cwd) for step in steps]
        self.assertEqual([writer.wait(timeout=15) for writer in writers], [0] * len(steps))
        rows = self.log.read_text().removeprefix(before).removesuffix("\n## Retro outcome" + after)
        self.assertCountEqual(rows.splitlines(), [f"| {step} |  | Delay | Retry |" for step in steps])

    def test_missing_log_directs_user_to_start(self):
        result = self.cli("add", "52", "Plan", "Tool failed", "Retry")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("log.py start 52", result.stderr)
        self.assertFalse(self.log.exists())

    def test_gaps_lists_errored_tool_results_and_counts_log_rows(self):
        self.start()
        self.cli("add", "52", "Plan", "Tool failed", "Retry")
        transcript = self.repo / "session.jsonl"
        results = [{"type": "tool_result", "is_error": True, "content": "PreToolUse:Bash hook error: denied"},
                   {"type": "tool_result", "content": "fine"}]
        transcript.write_text("not json\n" + json.dumps({"message": {"content": results}}) + "\n")
        result = self.cli("gaps", "52", str(transcript))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1 errored tool result(s) in session.jsonl", result.stdout)
        self.assertIn("  - PreToolUse:Bash hook error: denied", result.stdout)
        self.assertIn("friction log rows: 1.", result.stdout)

    def test_gaps_counts_only_the_friction_table(self):
        self.start()
        self.cli("add", "52", "Plan", "Tool failed", "Retry")
        with self.log.open("a") as log:
            log.write("| A lesson | A skill | A change |\n\n## Cost\n\n"
                      "| Session | Turns |\n|---|---|\n| s1 | 4 |\n| s2 | 5 |\n")
        transcript = self.repo / "session.jsonl"
        transcript.write_text("")
        self.assertIn("friction log rows: 1.", self.cli("gaps", "52", str(transcript)).stdout)

    def test_invalid_table_is_left_untouched(self):
        self.log.parent.mkdir(parents=True)
        for original in ("# No log", "## Friction log\n", "## Friction log\nNotes\n## Cost\n"):
            self.log.write_text(original)
            result = self.cli("add", "52", "Plan", "Tool failed", "Retry")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("friction table", result.stderr)
            self.assertEqual(self.log.read_text(), original)
