"""The retro on saved stats: the same figures as from the transcripts, with the transcripts gone, cut short or mixed."""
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
import stage_stats  # noqa: E402
from test_rollout import CHILD, CHILD_ID, MAIN, MAIN_ID  # noqa: E402
from test_stage_stats import lines, work, write_session  # noqa: E402
from test_timing import bash, developer, notification, result, spent  # noqa: E402

STEP = "python3 -I skills/implement-spec/scripts/drive.py done example review"


class SavedStats(unittest.TestCase):
    """Three sessions, two on Claude and one on Codex, read through the installed retro scripts."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.claude = self.home / ".claude"
        self.claude.mkdir()
        (self.claude / "skills").symlink_to(ROOT / "skills")
        self.codex = self.home / ".codex"
        sessions = self.codex / "sessions/2026/12/21"
        sessions.mkdir(parents=True)
        for path in (MAIN, CHILD):
            (sessions / os.path.basename(path)).write_bytes(Path(path).read_bytes())
        self.first = write_session(self.claude, "first", work("first"))
        marked = [bash("12:01:20", "wait", "make all", background=True), result("12:01:21", "wait", "ID: job1"),
                  notification("12:01:50", "job1"), bash("12:02:00", "end", STEP), result("12:02:02", "end")]
        self.second = write_session(self.claude, "second", [*work("second", "12"), *marked])
        self.sessions = ["first", "second", MAIN_ID]
        self.data = self.home / "data"
        (self.data / "runs").mkdir(parents=True)
        (self.data / "code-index.md").write_text("Last check: 2000-01-01 after 0 rows\n")
        self.write_state({})

    def write_state(self, stats, kind="implement"):
        state = {"sessions": self.sessions, "hosts": {MAIN_ID: "codex", "first": "claude", "second": "claude"},
                 "phases_of": {"first": ["grill"], "second": ["build"], MAIN_ID: ["review"]}, "stats": stats}
        (self.data / f"runs/example-{kind}.json").write_text(json.dumps(state))

    def script(self, name, *args, skill="retro", check=True):
        return subprocess.run([sys.executable, "-I", self.claude / "skills" / skill / "scripts" / name, *args],
                              env=dict(os.environ, HOME=str(self.home), CLAUDE_HOME=str(self.claude),
                                       CLAUDE_PROJECTS_DIR=str(self.claude / "projects"), CODEX_HOME=str(self.codex)),
                              cwd=self.home, capture_output=True, text=True, check=check)

    def stats_of(self, *sessions):
        """What a stage end saves for each."""
        return {s: json.loads(self.script("stage_stats.py", s, *(o for o in self.sessions if o != s)).stdout)
                for s in sessions}

    def reports(self, *sessions):
        """What the timing and cost reports print, and the timing page."""
        args = [str(self.data), "example", *(sessions or self.sessions)]
        printed = [self.script(name, *args).stdout for name in ("timing.py", "cost.py")]
        return [*printed, (self.data / "runs/example-timing.html").read_text()]

    def remove_transcripts(self):
        for path in [*self.claude.glob("projects/**/*.jsonl"), *self.codex.glob("sessions/**/*.jsonl")]:
            path.unlink()

    def test_saved_stats_give_the_same_reports_as_the_transcripts(self):
        expected = self.reports()
        self.assertIn("after review", expected[2])
        stats = self.stats_of(*self.sessions)
        for kind in ("implement", "state"):
            with self.subTest(kind=kind):
                self.write_state({})
                self.write_state(stats, kind)
                self.assertEqual(self.reports(), expected)

    def test_they_are_read_first(self):
        stats = self.stats_of(*self.sessions)
        for kind, output in (("implement", 987654), ("state", 876543)):
            with self.subTest(kind=kind):
                stats["first"]["agents"][0]["tokens"]["output"] = output
                self.write_state({})
                self.write_state(stats, kind)
                self.assertIn(f"{output:,}", self.reports()[1])

    def test_with_the_transcripts_gone_the_stats_are_still_shown_and_lookups_say_they_are_not(self):
        rows = [line for line in self.reports()[1].splitlines() if line.startswith("|")]
        self.write_state(self.stats_of(*self.sessions))
        self.remove_transcripts()
        out = self.script("run-stats.py", str(self.data), "example", *self.sessions).stdout
        for row in rows:
            self.assertIn(row, out)
        self.assertIn(f"Lookups: not available for {', '.join(self.sessions)} (no transcript)", out)
        self.assertIn("Code index trial: nothing recorded", out)
        self.assertNotIn("| example |", (self.data / "code-index.md").read_text())
        self.assertIn("- first: saved up to 2026-12-10 10:01 UTC, with no transcript to say whether it went on", out)

    def test_a_session_with_nothing_saved_is_read_from_its_transcript_beside_the_saved_ones(self):
        expected = self.reports()
        self.write_state(self.stats_of("second"))
        self.assertEqual(self.reports(), expected)
        self.second.unlink()
        out = self.script("run-stats.py", str(self.data), "example", *self.sessions).stdout
        for row in expected[1].splitlines():
            if row.startswith("|"):
                self.assertIn(row, out)
        self.assertIn("Exploration calls: 2 ", out)
        self.assertIn("Lookups: not available for second (no transcript)", out)

    def test_with_neither_it_stops_before_recording_anything(self):
        self.write_state(self.stats_of("second"))
        self.first.unlink()
        r = self.script("run-stats.py", str(self.data), "example", *self.sessions, check=False)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", "No such transcript: first\n"))
        self.assertFalse((self.data / "timing.jsonl").exists())

    def test_stats_that_stop_before_the_sessions_end_say_so_in_every_report(self):
        self.write_state(self.stats_of(*self.sessions))
        with self.first.open("a") as f:
            f.write(lines([spent("10:04:15", "later", 5, 5, 5)]))
        said = "- first: saved up to 2026-12-10 10:01 UTC, 3.0 minutes short of the session's end"
        timed, spending, _ = self.reports()
        for out in (timed, spending, (self.data / "runs/example.md").read_text()):
            self.assertIn(said, out)
            self.assertEqual(out.count("saved up to"), 1)

    def test_an_entry_that_cannot_be_read_falls_back_to_the_transcript_and_says_so(self):
        rows = [line for line in self.reports()[1].splitlines() if line.startswith("|")]
        good = self.stats_of("first")["first"]
        bad_label = json.loads(json.dumps(good))
        bad_label["agents"][0]["calls"] = "9:0:1"
        no_tokens = json.loads(json.dumps(good))
        del no_tokens["agents"][0]["tokens"]["output"]
        for entry in (None, 5, {}, {"until": 1, "agents": []}, {"until": "x", "agents": good["agents"]}, bad_label,
                      no_tokens):
            with self.subTest(entry=str(entry)[:60]):
                self.write_state({"first": entry})
                out = self.reports()[1]
                self.assertEqual([line for line in out.splitlines() if line.startswith("|")], rows)
                self.assertIn("- first: what was saved can't be read, so this is from its transcript", out)
        self.write_state(["first"])
        self.assertNotIn("Stats saved", self.reports()[1])

    def test_a_forks_repeated_history_counts_once_whichever_of_the_two_is_saved(self):
        history = [developer("10:00:00", "Go"), spent("10:00:10", "p1", 1000, 100, 10)]
        write_session(self.claude, "parent", history, subagent=False)
        write_session(self.claude, "fork", [dict(developer("10:30:00", "Fork")), *history,
                                            spent("10:30:10", "f1", 1300, 400, 10)], subagent=False)
        self.sessions = ["parent", "fork"]
        for saved in ([], ["parent"], ["fork"], ["parent", "fork"]):
            with self.subTest(saved=saved):
                self.write_state(self.stats_of(*saved))
                out = self.reports()[1]
                self.assertIn("| parent | unlabelled | 1 | 100 | 1,000 |", out)
                self.assertIn("| fork | unlabelled | 1 | 400 | 1,300 |", out)

    def test_a_subagent_listed_as_a_session_too_counts_once(self):
        self.sessions = [MAIN_ID]
        stats = self.stats_of(MAIN_ID)
        self.assertEqual(len(stats[MAIN_ID]["agents"]), 2)
        self.sessions = [MAIN_ID, CHILD_ID]
        self.write_state({})
        expected = self.reports()
        self.write_state(stats)
        self.assertEqual(self.reports(), expected)

    def test_a_phase_given_for_a_saved_session_still_labels_it(self):
        self.write_state(self.stats_of("first"))
        out = self.script("cost.py", str(self.data), "example", "first=deploy").stdout
        self.assertIn("| first | deploy |", out)

    def test_grading_still_needs_the_transcript(self):
        self.write_state(self.stats_of(*self.sessions))
        settings = {"version": 1, "committed": True, "tracker": {"kind": "github", "tickets": "gh issue view"},
                    "checks": "true", "docs": {"glossary": "GLOSSARY.md", "adr": "docs/adr"},
                    "runData": str(self.data), "verifySkill": "verify-demo"}
        subprocess.run(["git", "init", "-q", self.home], check=True)
        (self.claude / "workflow.json").write_text(json.dumps(settings))

        def render():
            return self.script("transcript.py", "--run", "example", skill="grade-run", check=False)

        self.assertEqual(render().returncode, 0, render().stderr)
        self.first.unlink()
        r = render()
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("Expected one claude transcript for first", r.stderr)


class Notes(unittest.TestCase):
    def test_nothing_is_said_when_every_figure_is_whole(self):
        self.assertEqual(stage_stats.notes([{"note": None}, {}]), [])
        self.assertNotIn("Stats saved", cost.table([], None))


if __name__ == "__main__":
    unittest.main()
