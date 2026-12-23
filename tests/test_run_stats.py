"""Exercise the installed retro command in isolated projects."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_timing import bash, result, with_usage


class RunStatsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        skill = home / ".claude/skills/retro"
        skill.parent.mkdir(parents=True)
        skill.symlink_to(Path(__file__).resolve().parents[1] / "skills/retro")
        self.scripts = skill / "scripts"
        self.projects = home / ".claude/projects"
        transcripts = self.projects / "project"
        transcripts.mkdir(parents=True)
        for hour, name in (("10", "first"), ("11", "second")):
            call = bash(f"{hour}:00:00", name, f"cat {name}.txt")
            entries = [with_usage(call, name, output=12), result(f"{hour}:00:03", name)]
            (transcripts / f"{name}.jsonl").write_text(
                "".join(json.dumps(e) + "\n" for e in entries)
            )
        self.sessions = ["first", str(transcripts / "second.jsonl")]
        self.args = ["data", "example", *self.sessions]
        self.project = home / "combined"
        self.reference = home / "standalone"
        for project in (self.project, self.reference):
            (project / "data/runs").mkdir(parents=True)
            (project / "data/runs/example.md").write_text(
                "Skill: implement\n\n## Friction log\nKeep me\n"
            )
            (project / "data/code-index.md").write_text(
                "Last check: 2000-01-01 after 0 rows\n"
            )

    def cli(self, script, *args, check=True):
        return subprocess.run(
            [sys.executable, "-I", self.scripts / script, *args],
            cwd=self.project if script == "run-stats.py" else self.reference,
            env=dict(
                os.environ,
                HOME=str(self.projects.parents[1]),
                CLAUDE_PROJECTS_DIR=str(self.projects),
            ),
            capture_output=True,
            text=True,
            check=check,
        )

    def test_matches_standalone_commands_and_safe_reruns(self):
        for attempt in range(2):
            expected = (
                self.cli("lookups.py", *self.sessions).stdout
                + self.cli("lookups.py", "--record", *self.args).stdout
                + self.cli("timing.py", *self.args).stdout
                + self.cli("cost.py", *self.args).stdout
            )
            combined = self.cli("run-stats.py", *self.args)
            self.assertEqual(combined.stdout, expected)
            self.assertEqual(combined.stderr, "")
            self.assertIn("code index", combined.stdout)
            if attempt:
                self.assertIn("already recorded", combined.stdout)
            for path in (
                "code-index.md",
                "timing.jsonl",
                "runs/example-timing.html",
                "runs/example.md",
            ):
                self.assertEqual(
                    (self.project / "data" / path).read_bytes(),
                    (self.reference / "data" / path).read_bytes(),
                    path,
                )

    def test_transcript_filename_with_equals_is_preserved(self):
        transcript = Path(self.sessions[1]).rename(self.project / "a=b.jsonl")
        result = self.cli("run-stats.py", "data", "example", str(transcript))
        self.assertIn("| a=b | unlabelled |", result.stdout)

    def test_session_phase_labels_reach_cost_and_not_the_other_reports(self):
        args = ["data", "example", "first=grill", f"{self.sessions[1]}=build"]
        labelled = self.cli("run-stats.py", *args)
        self.assertIn("| first | grill |", labelled.stdout)
        self.assertIn("| second | build |", labelled.stdout)
        unlabelled = self.cli("timing.py", *self.args).stdout
        self.assertIn(unlabelled, labelled.stdout)

    def test_review_quoting_a_log_does_not_trigger_pruning(self):
        runs = self.project / "data/runs"
        log = "Skill: implement\n\n## Friction log\n\n## Cost\n"
        for name in ("a", "b", "c"):
            (runs / f"{name}.md").write_text(log)
        (runs / "example-review.md").write_text(
            f"# example-review: Review\n\n```md\n{log}```\n"
        )
        result = self.cli("run-stats.py", *self.args)
        self.assertNotIn("pruning due", result.stdout.splitlines())

    def test_run_artifacts_do_not_change_the_pruning_count(self):
        runs = self.project / "data/runs"
        for name in ("a", "b", "c", "release-plan"):
            (runs / f"{name}.md").write_text(
                f"# {name}: Example\n\nStarted: 2026-12-10\nSessions: first\n"
                "Skill: implement\n\n## Friction log\n\n## Cost\n"
            )
        for suffix in (
            "plan.md",
            "handoff.md",
            "agents.md",
            "decisions.md",
            "report.md",
            "pr.md",
            "grade.md",
            "review.md",
            "e2e.md",
            "timing.html",
            "implement.json",
        ):
            with self.subTest(suffix=suffix):
                artifact = runs / f"example-{suffix}"
                artifact.write_text("Skill: implement\n\n## Cost\n")
                result = self.cli("run-stats.py", *self.args)
                artifact.unlink()
                self.assertIn("pruning due", result.stdout.splitlines())

    def test_unknown_skill_warns_without_losing_stats_or_counting_placeholders(self):
        runs = self.project / "data/runs"
        for metadata in ("", "Skill:   ", "Skill: <the workflow skill running>"):
            with self.subTest(metadata=metadata):
                for name in ("example", "a", "b", "c", "d"):
                    (runs / f"{name}.md").write_text(metadata + "\n")
                result = self.cli("run-stats.py", *self.args)
                self.assertIn("Skill:", result.stderr)
                self.assertIn("pruning", result.stderr)
                self.assertNotIn("pruning due", result.stdout)
                self.assertIn("## Cost", (runs / "example.md").read_text())
                self.assertIn("Exploration calls:", result.stdout)
                self.assertTrue((runs / "example-timing.html").is_file())

    def test_lookup_options_cannot_write_through_session_arguments(self):
        table = self.project / "data/code-index.md"
        original = table.read_bytes()
        for args in (
            ["--checked", "data"],
            ["--record", "other", "unexpected", *self.sessions],
            [*self.sessions, "--scripts-only"],
            ["--baseline", *self.sessions],
        ):
            with self.subTest(option=args):
                failed = self.cli("run-stats.py", "data", "example", *args, check=False)
                self.assertNotEqual(failed.returncode, 0)
                self.assertEqual(table.read_bytes(), original)
                self.assertFalse((self.project / "other").exists())
                self.assertIn("Unexpected option", failed.stderr)

    def test_without_sessions_they_come_from_the_run_state(self):
        (self.project / "data/runs/example-state.json").write_text(
            json.dumps({"sessions": ["first", "second"]})
        )
        found = self.cli("run-stats.py", "data", "example").stdout
        self.assertIn("| first | unlabelled |", found)
        self.assertIn("| second | unlabelled |", found)

    def test_without_sessions_or_a_usable_state_it_stops(self):
        state = self.project / "data/runs/example-state.json"
        for content in (None, "{}", '{"sessions": []}', "[]", "not json"):
            with self.subTest(content=content):
                if content is not None:
                    state.write_text(content)
                failed = self.cli("run-stats.py", "data", "example", check=False)
                self.assertEqual(failed.returncode, 1)
                self.assertIn("example-state.json", failed.stderr)
                self.assertIn("pass the session ids", failed.stderr)
                self.assertNotIn("Traceback", failed.stderr)
                self.assertEqual(failed.stdout, "")

    def test_requires_a_run(self):
        failed = self.cli("run-stats.py", "data", check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("Usage: run-stats.py", failed.stderr)

    def test_missing_transcript_stops_before_recording(self):
        failed = self.cli("run-stats.py", *self.args, "missing.jsonl", check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(failed.stderr, "No such transcript: missing.jsonl\n")
        self.assertEqual(failed.stdout, "")
        self.assertEqual(
            (self.project / "data/code-index.md").read_bytes(),
            (self.reference / "data/code-index.md").read_bytes(),
        )

    def test_record_error_stops_before_timing(self):
        failed = self.cli(
            "run-stats.py", "data", "bad|name", *self.sessions, check=False
        )
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("A run name can't contain '|'", failed.stderr)
        self.assertEqual(failed.stdout, self.cli("lookups.py", *self.sessions).stdout)
        self.assertFalse((self.project / "data/timing.jsonl").exists())

    def test_timing_error_stops_before_cost(self):
        data = self.project / "data"
        (data / "timing.jsonl").mkdir()
        failed = self.cli("run-stats.py", *self.args, check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("timing.jsonl", failed.stderr)
        self.assertIn("recorded in", failed.stdout)
        self.assertNotIn("## Cost", (data / "runs/example.md").read_text())

    def test_cost_failure_then_retry_preserves_friction_and_single_records(self):
        data = self.project / "data"
        lock = data / "runs/example.log.lock"
        for name in ("a", "b", "c", "d"):
            (data / f"runs/{name}.md").write_text("Skill: implement\n\n## Cost\n")
        lock.mkdir()
        failed = self.cli("run-stats.py", *self.args, check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("example.log.lock", failed.stderr)
        self.assertTrue((data / "runs/example-timing.html").is_file())
        self.assertNotIn("pruning due", failed.stdout)
        lock.rmdir()
        retry = self.cli("run-stats.py", *self.args)
        self.assertIn("already recorded", retry.stdout)
        self.assertIn("pruning due", retry.stdout.splitlines())
        self.assertEqual((data / "code-index.md").read_text().count("| example |"), 1)
        self.assertEqual(len((data / "timing.jsonl").read_text().splitlines()), 1)
        log = (data / "runs/example.md").read_text()
        self.assertIn("Keep me", log)
        self.assertEqual(log.count("## Cost"), 1)

    def test_pruning_fires_on_every_fifth_retro_whatever_logs_exist(self):
        runs = self.project / "data/runs"
        (runs / "example.md").unlink()
        for name in ("o1", "o2", "o3", "o4"):
            (runs / f"{name}.md").write_text("Skill: implement-spec\n\n## Cost\n")
        for logs in (5, 6):
            for path in runs.glob("r*"):
                path.unlink()
            for n in range(1, logs + 1):
                (runs / f"r{n}.md").write_text("Skill: implement\n\n## Friction log\n")
            for n in range(1, 6):
                for attempt in range(2):
                    with self.subTest(logs=logs, retro=n, attempt=attempt):
                        args = ["data", f"r{n}", *self.sessions]
                        lines = self.cli("run-stats.py", *args).stdout.splitlines()
                        self.assertEqual(lines.count("pruning due"), int(n == 5))
