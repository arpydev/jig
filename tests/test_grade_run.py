import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(CORE, "skills", "grade-run", "scripts")
SETTINGS = {"version": 1, "committed": True, "tracker": {"kind": "github"}, "checks": "make check",
            "docs": {"glossary": "GLOSSARY.md", "adr": "docs/adr"}, "runData": ".claude/workflow-runs",
            "verifySkill": "verify-demo"}
REPORT = """Gates: G4 criterion 4 not run. G4 again.
C1 3: one low defect at a.ts:3
C2 2: ...
C3 4: ...
C4 3: ...
C5 3: ...
C6 2: ...
C7 4: ...
Mean: 3.00
Grade: D (gate G4 caps it)
Defects the agent shipped to PR-ready: none
"""


def run(*args, cwd=None, env=None):
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, cwd=cwd, env=env)


class LedgerBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        os.makedirs(os.path.join(self.root, ".claude"))
        with open(os.path.join(self.root, ".claude", "workflow.json"), "w") as f:
            json.dump(SETTINGS, f)
        self.report = os.path.join(self.root, "r.md")
        with open(self.report, "w") as f:
            f.write(REPORT)
        self.ledger = os.path.join(self.root, ".claude", "workflow-runs", "grades.md")
        self.claude_home = os.path.join(self.root, "claude-home")
        self.overrides = os.path.join(self.root, "overrides.jsonl")
        self.env = dict(os.environ, CLAUDE_HOME=self.claude_home, JIG_OVERRIDES_LOG=self.overrides)

    def tearDown(self):
        self.tmp.cleanup()

    def ledger_cmd(self, *args):
        return run(os.path.join(SCRIPTS, "ledger.py"), *args, "--repo", self.root, env=self.env)

    def subagent(self, agent_id, records, project="p", session="s"):
        directory = os.path.join(self.claude_home, "projects", project, session, "subagents")
        os.makedirs(directory, exist_ok=True)
        return write_jsonl(directory, f"agent-{agent_id}.jsonl", records)

    def grader(self, agent_id, reply, project="p", session="s"):
        return self.subagent(agent_id, subagent_records(GRADER_PROMPT, [reply]), project, session)

    def add(self, run_name="#2", report=None, agent="g1", mode="spec-to-pr", extra=()):
        """Put the report text in a grader transcript, then add it by agent id."""
        with open(report or self.report) as f:
            self.grader(agent, f.read())
        return self.ledger_cmd("add", "--agent", agent, "--run", run_name, "--mode", mode,
                               "--kind", "counted", "--date", "2026-11-24", "--notes", "a | b", *extra)

    def grade_file(self, run_name="#2"):
        return os.path.join(self.root, ".claude", "workflow-runs", "runs", f"{run_name}-grade.md")


class LedgerTest(LedgerBase):
    def test_add_creates_the_ledger_and_copies_scores_word_for_word(self):
        r = self.add()
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.ledger) as f:
            text = f.read()
        self.assertIn("**Current autonomy level: 0.**", text)
        self.assertIn("## Autonomy ladder", text)
        self.assertIn("| 2026-11-24 | #2 | spec-to-pr | G4 | 3 | 2 | 4 | 3 | 3 | 2 | 4 | 3.00 | D |  |  | counted | a \\| b |", text)

    def test_rows_go_in_order_before_level_changes(self):
        self.add("#2")
        self.add("#3")
        with open(self.ledger) as f:
            text = f.read()
        self.assertLess(text.index("| #2 |"), text.index("| #3 |"))
        self.assertLess(text.index("| #3 |"), text.index("## Level changes"))

    def test_inconsistent_report_writes_nothing(self):
        ungated = REPORT.replace(REPORT.splitlines()[0], "Gates: none").replace("D (gate G4 caps it)", "A")
        for field, report in [("mean", REPORT.replace("3.00", "3.07")),
                              ("grade", ungated), ("gate", REPORT.replace("Grade: D", "Grade: B"))]:
            with self.subTest(field=field):
                with open(self.report, "w") as f:
                    f.write(report)
                result = self.add()
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertFalse(os.path.exists(self.ledger))

    def test_grade_thresholds_and_gate_overrides(self):
        cases = [("4444333", "3.57", "none", "A"), ("3333333", "3.00", "none", "B"),
                 ("3333222", "2.57", "none", "C"), ("2222222", "2.00", "none", "D"),
                 ("2222221", "1.86", "G5", "F"), ("4444444", "4.00", "G5", "D"),
                 ("4444444", "4.00", "G4, G1", "F")]
        for scores, mean, gates, grade in cases:
            with self.subTest(scores=scores, gates=gates):
                with open(self.report, "w") as f:
                    print(f"Gates: {gates}", file=f)
                    for i, score in enumerate(scores, 1):
                        print(f"C{i} {score}: evidence", file=f)
                    print(f"Mean: {mean}\nGrade: {grade}", file=f)
                result = self.add()
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_incomplete_report_writes_nothing(self):
        bad = os.path.join(self.root, "bad.md")
        with open(bad, "w") as f:
            f.write(REPORT.replace("C6 2: ...\n", "").replace("Mean: 3.00\n", ""))
        r = self.add(report=bad)
        self.assertEqual(r.returncode, 1)
        self.assertIn("C6, Mean", r.stderr)
        self.assertFalse(os.path.exists(self.ledger))

    def test_reads_the_grader_report_not_the_prompt_saved_above_it(self):
        both = os.path.join(self.root, "both.md")
        prompt = "## Prompt as sent\n\nGates: <none, or each gate hit>\nC1 <score>: <evidence>\nMean: <mean>\nGrade: <A if ...>\n\n"
        with open(both, "w") as f:
            f.write("# Grade: #2\n\n" + prompt + "## Grader report\n\n" + REPORT)
        r = self.add(report=both)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.ledger) as f:
            self.assertIn("| G4 | 3 | 2 | 4 | 3 | 3 | 2 | 4 | 3.00 | D |", f.read())

    def test_score_that_is_not_a_whole_number_0_to_4_writes_nothing(self):
        for score in ("3.5", "5"):
            bad = os.path.join(self.root, "half.md")
            with open(bad, "w") as f:
                f.write(REPORT.replace("C2 2: ...", f"C2 {score}: ..."))
            r = self.add(report=bad)
            self.assertEqual(r.returncode, 1, score)
            self.assertIn(f"C2 is {score}", r.stderr)
            self.assertFalse(os.path.exists(self.ledger))

    def test_no_gates_is_none(self):
        clean = os.path.join(self.root, "clean.md")
        with open(clean, "w") as f:
            f.write(REPORT.replace("Gates: G4 criterion 4 not run. G4 again.", "Gates: none")
                    .replace("D (gate G4 caps it)", "B"))
        self.add(report=clean)
        with open(self.ledger) as f:
            self.assertIn("| spec-to-pr | none | 3 |", f.read())

    def overrides_logged(self):
        if not os.path.exists(self.overrides):
            return []
        with open(self.overrides) as f:
            return [json.loads(line) for line in f if line.strip()]

    def assert_nothing_written(self, r):
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertFalse(os.path.exists(self.ledger))
        self.assertFalse(os.path.exists(self.grade_file()))
        self.assertEqual(self.overrides_logged(), [])

    def add_agent(self):
        return self.ledger_cmd("add", "--agent", "g1", "--run", "#2", "--mode", "spec-to-pr", "--kind", "counted")

    def test_reply_reaches_the_row_and_the_grade_file_word_for_word(self):
        r = self.add()
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.grade_file()) as f:
            text = f.read()
        self.assertIn("## Grader report\n\n" + REPORT, text)

    def test_grade_file_keeps_the_saved_prompt_above_the_report(self):
        os.makedirs(os.path.dirname(self.grade_file()))
        with open(self.grade_file(), "w") as f:
            f.write("# Grade: #2\n\n## Prompt as sent\n\nC1 <score>: x\n")
        self.assertEqual(self.add().returncode, 0)
        with open(self.grade_file()) as f:
            text = f.read()
        self.assertTrue(text.startswith("# Grade: #2\n\n## Prompt as sent"))
        self.assertIn("## Grader report\n\n" + REPORT, text)

    def test_last_handback_wins(self):
        self.subagent("g1", subagent_records(GRADER_PROMPT, ["Gates: none\nbroken", REPORT]))
        r = self.add_agent()
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.ledger) as f:
            self.assertIn("| G4 | 3 | 2 | 4 | 3 | 3 | 2 | 4 | 3.00 | D |", f.read())

    def test_no_transcript_for_the_agent_refuses(self):
        self.assert_nothing_written(self.add_agent())

    def test_two_transcripts_for_the_agent_refuse(self):
        self.grader("g1", REPORT, project="p1")
        self.grader("g1", REPORT, project="p2")
        self.assert_nothing_written(self.add_agent())

    def test_transcript_without_a_handback_refuses(self):
        self.subagent("g1", subagent_records(GRADER_PROMPT, []))
        r = self.add_agent()
        self.assert_nothing_written(r)
        self.assertIn("no SubagentHandback", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_transcript_of_another_kind_of_agent_refuses(self):
        self.subagent("g1", subagent_records("Fix the bug in a.py", [REPORT]))
        self.assert_nothing_written(self.add_agent())

    def test_interactive_needs_dev_or_no_dev(self):
        r = self.add(mode="interactive")
        self.assert_nothing_written(r)
        self.assertIn("--dev", r.stderr)

    def test_no_dev_writes_a_blank_dev_and_logs_the_override(self):
        r = self.add(mode="interactive", extra=["--no-dev", "developer away"])
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.ledger) as f:
            self.assertIn("| D |  |  | counted |", f.read())
        logged = self.overrides_logged()
        self.assertEqual(len(logged), 1)
        self.assertEqual((logged[0]["guard"], logged[0]["rule"], logged[0]["reason"]),
                         ("ledger.py", "blind-grade", "developer away"))

    def test_bad_blind_grade_flags_refuse_and_write_nothing(self):
        for extra in (["--dev", "B", "--no-dev", "x"], ["--no-dev", ""], ["--no-dev", "  "],
                      ["--dev", "X"], ["--dev", "BB"], ["--dev", "b"]):
            with self.subTest(extra=extra):
                self.assert_nothing_written(self.add(mode="interactive", extra=extra))

    def test_dev_letter_is_written_and_nothing_logged(self):
        r = self.add(mode="interactive", extra=["--dev", "B"])
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.ledger) as f:
            self.assertIn("| D | B |  | counted |", f.read())
        self.assertEqual(self.overrides_logged(), [])

    def test_runs_isolated_with_dash_i_like_the_skill_s_other_scripts(self):
        with open(self.report) as f:
            self.grader("g1", f.read())
        r = run("-I", os.path.join(SCRIPTS, "ledger.py"), "add", "--agent", "g1", "--run", "#2",
                "--mode", "spec-to-pr", "--kind", "counted", "--repo", self.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_ledger_without_level_changes_fails_before_the_grade_file_is_written(self):
        os.makedirs(os.path.dirname(self.ledger))
        with open(self.ledger, "w") as f:
            f.write("## Grades\n")
        r = self.add()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertFalse(os.path.exists(self.grade_file()))

    def test_run_name_that_is_a_path_refuses_and_writes_nothing(self):
        for name in ("../x", "a/b", "..", "a\\b"):
            with self.subTest(name=name):
                self.assert_nothing_written(self.add(run_name=name))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude", "workflow-runs", "x-grade.md")))

    def test_spec_to_pr_needs_no_dev(self):
        self.assertEqual(self.add(mode="spec-to-pr").returncode, 0)
        self.assertEqual(self.overrides_logged(), [])

    def test_level_reads_the_ledger(self):
        self.assertEqual(self.ledger_cmd("level").stdout.strip(), "0")
        self.add()
        with open(self.ledger) as f:
            text = f.read()
        with open(self.ledger, "w") as f:
            f.write(text.replace("level: 0.", "level: 1."))
        self.assertEqual(self.ledger_cmd("level").stdout.strip(), "1")
        self.assertEqual(self.ledger_cmd("path").stdout.strip(), self.ledger)

    def set_level(self, n):
        with open(self.ledger) as f:
            text = f.read()
        with open(self.ledger, "w") as f:
            f.write(re.sub(r"level: \d+\.", f"level: {n}.", text, count=1))

    def test_gate_follows_the_level_and_some_checkpoints_always_wait(self):
        self.assertEqual(self.ledger_cmd("gate", "merge").stdout.strip(), "wait")
        self.add()
        expected = {0: {"merge": "wait", "pr-ready": "wait"}, 1: {"merge": "go", "layer": "go", "pr-ready": "wait"},
                    2: {"merge": "go", "pr-ready": "go"}}
        for lvl, gates in expected.items():
            self.set_level(lvl)
            for checkpoint, answer in gates.items():
                self.assertEqual(self.ledger_cmd("gate", checkpoint).stdout.strip(), answer, (lvl, checkpoint))
            for never in ("grill", "plan", "outward"):
                self.assertEqual(self.ledger_cmd("gate", never).stdout.strip(), "wait", (lvl, never))
        self.assertNotEqual(self.ledger_cmd("gate", "deploy").returncode, 0)

    def test_add_rewrites_an_old_ladder_from_the_table(self):
        self.add()
        with open(self.ledger) as f:
            text = f.read()
        old = re.sub(r"## Autonomy ladder\n.*?(?=## Grades\n)", "## Autonomy ladder\n\nOld prose.\n\n", text, flags=re.S)
        with open(self.ledger, "w") as f:
            f.write(old)
        self.add("#3")
        with open(self.ledger) as f:
            text = f.read()
        self.assertNotIn("Old prose.", text)
        self.assertIn("| 1 | spec to PR: merge a ticket", text)
        self.assertIn("Always waits for the developer, at every level: the grill;", text)
        self.assertEqual(text.count("## Autonomy ladder"), 1)


class TranscriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        lines = [
            {"type": "user", "message": {"content": "build it"}},
            {"type": "assistant", "message": {"content": [
                {"type": "text", "text": "Running tests"},
                {"type": "tool_use", "name": "Bash", "input": {"command": "x" * 1000}},
                {"type": "tool_use", "name": "SubagentHandback", "input": {"report": "y" * 1000}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "a" * 300 + "MIDDLE" + "b" * 300}]}},
            "not json",
        ]
        self.paths = []
        for n in range(2):
            p = os.path.join(self.tmp.name, f"s{n}.jsonl")
            with open(p, "w") as f:
                f.write("\n".join(line if isinstance(line, str) else json.dumps(line) for line in lines))
            self.paths.append(p)

    def tearDown(self):
        self.tmp.cleanup()

    def render(self, *args):
        return run("-I", os.path.join(SCRIPTS, "transcript.py"), *args).stdout

    def test_developer_sessions(self):
        out = self.render(*self.paths)
        self.assertIn("===== SESSION 1 of 2", out)
        self.assertIn("[DEVELOPER]\nbuild it", out)
        self.assertIn("[CLAUDE]\nRunning tests", out)
        self.assertNotIn("MIDDLE", out)
        self.assertIn("characters cut", out)
        self.assertNotIn("x" * 301, out)
        self.assertIn("y" * 1000, out)

    def test_implementer_runs(self):
        out = self.render(*self.paths, "ORCHESTRATOR")
        self.assertIn("===== RUN 2 of 2", out)
        self.assertIn("[ORCHESTRATOR]\nbuild it", out)
        self.assertNotIn("SESSION", out)

    def test_single_file_has_no_header(self):
        self.assertNotIn("=====", self.render(self.paths[0]))


def write_jsonl(directory, name, records):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in records))
    return path


API_REQUEST_ECHO = {"type": "api-request-blob",
                    "message": {"role": "user", "content": [{"type": "text", "text": "ECHO"}]}}
THINKING_ONLY = {"type": "assistant",
                 "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "THOUGHT"}]}}
METADATA_SEEN_IN_CLAUDE_TRANSCRIPTS = [
    {"type": "attachment"}, {"type": "system", "content": "hook ran"}, {"type": "file-history-snapshot"},
    {"type": "ai-title", "title": "t"}, {"type": "permission-mode"}, API_REQUEST_ECHO, THINKING_ONLY]


class ClaudeTranscriptEvidenceTest(unittest.TestCase):
    def test_renders_evidence_in_order_and_leaves_metadata_out(self):
        report = "z" * 900
        records = [
            {"type": "permission-mode"},
            {"type": "user", "message": {"role": "user", "content": "first ask"}},
            {"type": "attachment"},
            THINKING_ONLY,
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Plan"},
                                                          {"type": "tool_use", "name": "Bash",
                                                           "input": {"command": "ls"}}]}},
            API_REQUEST_ECHO,
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": [
                {"type": "text", "text": "a.py"}]}]}},
            {"type": "system", "content": "hook ran"},
            {"type": "user", "message": {"content": [{"type": "image"}, {"type": "text", "text": "see this"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": ""}]}},
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "SubagentHandback", "input": {"message": report}}]}},
            {"type": "file-history-snapshot"},
        ]
        with tempfile.TemporaryDirectory() as d:
            path = write_jsonl(d, "claude.jsonl", records)
            r = run("-I", os.path.join(SCRIPTS, "transcript.py"), path, "ORCHESTRATOR")
        self.assertEqual(r.returncode, 0, r.stderr)
        expected = ("[ORCHESTRATOR]\nfirst ask\n\n"
                    "[CLAUDE]\nPlan\n\n"
                    "[TOOL CALL] Bash\n{\"command\": \"ls\"}\n\n"
                    "[TOOL RESULT]\na.py\n\n"
                    "[ORCHESTRATOR]\nsee this\n\n"
                    "[TOOL RESULT]\n\n\n"
                    f"[TOOL CALL] SubagentHandback\n{{\"message\": \"{report}\"}}\n\n")
        self.assertEqual(r.stdout, expected)
        self.assertEqual(r.stderr, "")


class UnusableEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.valid = write_jsonl(self.dir, "valid.jsonl", [{"type": "user", "message": {"content": "build it"}}])

    def tearDown(self):
        self.tmp.cleanup()

    def render(self, *args):
        return run("-I", os.path.join(SCRIPTS, "transcript.py"), *args)

    def assert_rejected(self, path, reason):
        r = self.render(path)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(r.stdout, "")
        self.assertIn(path, r.stderr)
        self.assertIn(reason, r.stderr)

    def test_unsupported_layout_is_rejected_not_rendered_empty(self):
        path = write_jsonl(self.dir, "odd.jsonl", [
            {"type": "user", "message": {"content": {"parts": ["build it"]}}},
            {"type": "assistant", "message": {"content": "plain string reply"}},
            {"type": "user", "message": {"content": [{"type": "input_text", "text": "build it"}]}},
            {"type": "user", "message": "build it"}])
        self.assert_rejected(path, "4 unsupported")

    def test_unsupported_records_beside_evidence_are_rendered_with_one_warning(self):
        path = write_jsonl(self.dir, "mixed.jsonl", [
            {"type": "user", "message": {"content": "build it"}},
            {"type": "assistant", "message": {"content": "plain string reply"}},
            {"type": "user", "message": "build it"}])
        r = self.render(path)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "[DEVELOPER]\nbuild it\n\n")
        self.assertEqual(r.stderr.count("\n"), 1, r.stderr)
        self.assertIn(path, r.stderr)
        self.assertIn("2 unsupported", r.stderr)

    def test_blank_assistant_text_is_not_counted_as_thinking(self):
        blank = {"type": "assistant", "message": {"content": [{"type": "text", "text": " \n"}]}}
        path = write_jsonl(self.dir, "blank-text.jsonl", [blank, THINKING_ONLY])
        r = self.render(path)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("2 metadata: assistant blank text, assistant thinking", r.stderr)

    def test_foreign_record_layout_is_rejected_naming_its_record_types(self):
        path = write_jsonl(self.dir, "foreign.jsonl", [
            {"type": "session_meta", "payload": {}},
            {"type": "response_item", "payload": {"role": "user", "content": "build it"}}])
        self.assert_rejected(path, "response_item")

    def test_empty_file_is_rejected(self):
        self.assert_rejected(write_jsonl(self.dir, "none.jsonl", []), "empty file")
        self.assert_rejected(write_jsonl(self.dir, "blank.jsonl", ["", "  "]), "empty file")

    def test_malformed_only_file_is_rejected(self):
        self.assert_rejected(write_jsonl(self.dir, "bad.jsonl", ["not json", "{\"type\": ", "[1, 2]"]), "3 malformed")

    def test_metadata_only_file_is_rejected(self):
        meta = METADATA_SEEN_IN_CLAUDE_TRANSCRIPTS
        self.assert_rejected(write_jsonl(self.dir, "meta.jsonl", meta), f"{len(meta)} metadata")

    def test_missing_and_unreadable_files_are_rejected(self):
        self.assert_rejected(os.path.join(self.dir, "gone.jsonl"), "cannot read")
        os.mkdir(os.path.join(self.dir, "folder.jsonl"))
        self.assert_rejected(os.path.join(self.dir, "folder.jsonl"), "cannot read")
        latin = os.path.join(self.dir, "latin.jsonl")
        with open(latin, "wb") as f:
            f.write(b"\xff\xfe\x00bad\n")
        self.assert_rejected(latin, "cannot read")

    def test_one_unusable_session_stops_the_whole_rendering_with_no_partial_output(self):
        bad = write_jsonl(self.dir, "meta.jsonl", METADATA_SEEN_IN_CLAUDE_TRANSCRIPTS)
        for order in ([self.valid, bad], [bad, self.valid]):
            with self.subTest(order=order):
                r = self.render(*order, "ORCHESTRATOR")
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stdout, "")
                self.assertIn(bad, r.stderr)
                self.assertNotIn(self.valid, r.stderr)

    def test_documented_grading_chain_adds_no_ledger_entry(self):
        root = os.path.realpath(self.dir)
        subprocess.run(["git", "init", "-q", root], check=True)
        os.makedirs(os.path.join(root, ".claude"))
        with open(os.path.join(root, ".claude", "workflow.json"), "w") as f:
            json.dump(SETTINGS, f)
        claude_home = os.path.join(root, "claude-home")
        directory = os.path.join(claude_home, "projects", "p", "s", "subagents")
        os.makedirs(directory)
        write_jsonl(directory, "agent-g1.jsonl", subagent_records(GRADER_PROMPT, [REPORT]))
        bad = write_jsonl(root, "meta.jsonl", METADATA_SEEN_IN_CLAUDE_TRANSCRIPTS)
        out = os.path.join(root, "t.txt")
        chain = (f"{sys.executable} -I {SCRIPTS}/transcript.py {self.valid} {bad} ORCHESTRATOR > {out} && "
                 f"{sys.executable} {SCRIPTS}/ledger.py add --agent g1 --run '#64' --mode spec-to-pr "
                 f"--kind counted --repo {root}")
        r = subprocess.run(["bash", "-c", chain], capture_output=True, text=True,
                           env=dict(os.environ, CLAUDE_HOME=claude_home))
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(root, ".claude", "workflow-runs", "grades.md")))
        with open(out) as f:
            self.assertEqual(f.read(), "")


FAKE_GH = """#!/usr/bin/env python3
import os, sys
n = sys.argv[sys.argv.index("view") + 1]
with open(os.path.join(os.environ["FAKE_ISSUES"], n + ".json")) as f:
    sys.stdout.write(f.read())
"""


CODEX_ROLLOUT = os.path.join(CORE, "tests", "fixtures", "codex", "sessions", "2026", "12", "21",
                             "rollout-2026-12-21T10-00-00-019b0000-0000-7000-8000-00000000a001.jsonl")


class CodexTranscriptTest(unittest.TestCase):
    def render(self, *args):
        return run("-I", os.path.join(SCRIPTS, "transcript.py"), *args)

    def test_renders_a_rollout_with_codex_labels_in_order(self):
        r = self.render(CODEX_ROLLOUT)
        self.assertEqual(r.returncode, 0, r.stderr)
        labels = re.findall(r"^\[(DEVELOPER|CODEX|TOOL CALL|TOOL RESULT)\]", r.stdout, re.M)
        self.assertEqual(labels, ["DEVELOPER", "CODEX", "TOOL CALL", "TOOL RESULT", "TOOL CALL", "TOOL RESULT",
                                  "TOOL CALL", "TOOL RESULT", "CODEX", "DEVELOPER", "CODEX"])
        self.assertIn("[DEVELOPER]\nBuild the thing", r.stdout)
        self.assertIn("[CODEX]\nI will read the README first.", r.stdout)
        self.assertIn("[TOOL CALL] exec\n", r.stdout)
        self.assertIn("Hello from the README.", r.stdout)

    def test_leaves_out_prompts_reasoning_and_metadata(self):
        out = self.render(CODEX_ROLLOUT).stdout
        for text in ("AGENTS.md", "secret-reasoning", "You are Codex", "token_count", "task_complete"):
            self.assertNotIn(text, out)

    def test_cuts_a_long_call_and_a_long_result(self):
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, "rollout-2026-12-21T10-00-00-abc.jsonl")
            records = [
                {"type": "session_meta", "payload": {"id": "abc"}},
                {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c1",
                                                      "input": "x" * 1000}},
                {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "c1",
                                                      "output": [{"type": "input_text", "text": "A" * 300 + "B" * 300}]}},
            ]
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(json.dumps(r) + "\n" for r in records)
            out = self.render(path).stdout
        self.assertIn("x" * 300 + "\n", out)
        self.assertNotIn("x" * 301, out)
        self.assertIn("[... 200 characters cut ...]", out)

    def test_a_rollout_with_no_evidence_exits_1_with_nothing_on_stdout(self):
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, "rollout-2026-12-21T10-00-00-abc.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write(json.dumps({"type": "session_meta", "payload": {"id": "abc"}}) + "\n")
                f.write(json.dumps({"type": "event_msg", "payload": {"type": "task_started"}}) + "\n")
            r = self.render(path)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("no usable transcript evidence", r.stderr)

    def test_a_rollout_and_a_claude_transcript_render_together(self):
        with tempfile.TemporaryDirectory() as temp:
            claude = os.path.join(temp, "c.jsonl")
            with open(claude, "w", encoding="utf-8") as f:
                f.write(json.dumps({"type": "user", "message": {"content": "hello claude"}}) + "\n")
            out = self.render(claude, CODEX_ROLLOUT).stdout
        self.assertIn("[DEVELOPER]\nhello claude", out)
        self.assertIn("[CODEX]", out)
        self.assertNotIn("[CLAUDE]", out)


class TicketTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        os.makedirs(os.path.join(self.root, ".claude"))
        self.settings(SETTINGS)
        self.bin = os.path.join(self.root, "bin")
        self.issues = os.path.join(self.root, "issues")
        os.makedirs(self.bin)
        os.makedirs(self.issues)
        gh = os.path.join(self.bin, "gh")
        with open(gh, "w") as f:
            f.write(FAKE_GH)
        os.chmod(gh, 0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def settings(self, s):
        with open(os.path.join(self.root, ".claude", "workflow.json"), "w") as f:
            json.dump(s, f)

    def issue(self, n, body, comments=()):
        with open(os.path.join(self.issues, f"{n}.json"), "w") as f:
            json.dump({"number": n, "title": f"Title {n}", "body": body, "labels": [{"name": "ready-for-agent"}],
                       "comments": [{"body": c} for c in comments]}, f)

    def ticket(self, *args):
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], FAKE_ISSUES=self.issues)
        return subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "ticket.py"), *args, "--repo", self.root],
                              capture_output=True, text=True, env=env)

    def test_prints_ticket_and_parent_with_body_labels_and_comments(self):
        self.issue(62, "Ticket body text", ["a comment"])
        self.issue(50, "Parent spec text")
        r = self.ticket("62", "--parent", "50")
        self.assertEqual(r.returncode, 0, r.stderr)
        for want in ["#62 Title 62", "Ticket body text", "ready-for-agent", "a comment",
                     "#50 Title 50", "Parent spec text"]:
            self.assertIn(want, r.stdout)
        self.assertLess(r.stdout.index("Ticket body text"), r.stdout.index("Parent spec text"))

    def test_says_when_there_are_no_comments_and_no_parent(self):
        self.issue(62, "Ticket body text")
        r = self.ticket("62")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("comments: none", r.stdout)
        self.assertIn("parent: none given", r.stdout)

    def test_empty_body_fails_and_prints_nothing(self):
        self.issue(62, "Ticket body text")
        self.issue(50, "  \n")
        r = self.ticket("62", "--parent", "50")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertIn("#50", r.stderr)

    def test_other_tracker_kind_fails_pointing_at_tracker_tickets(self):
        self.settings(dict(SETTINGS, tracker={"kind": "jira", "site": "x", "keyPattern": "X-\\d+",
                                              "tickets": "read it by hand"}))
        r = self.ticket("X-1")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertIn("tracker.tickets", r.stderr)


GRADER_PROMPT = "You are grading another AI agent's work. Score it."


def subagent_records(prompt, handbacks):
    recs = [{"type": "user", "message": {"role": "user", "content": prompt}}]
    for m in handbacks:
        recs.append({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "SubagentHandback", "input": {"message": m}}]}})
    return recs


class GraderReplyTest(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, SCRIPTS)
        import transcript
        self.transcript = transcript
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_returns_first_prompt_and_last_handback(self):
        p = write_jsonl(self.tmp.name, "a.jsonl", subagent_records(GRADER_PROMPT, ["first", "last"]))
        self.assertEqual(self.transcript.grader_reply(p), (GRADER_PROMPT, "last"))

    def test_no_handback_gives_none_reply(self):
        p = write_jsonl(self.tmp.name, "a.jsonl", subagent_records(GRADER_PROMPT, []))
        self.assertEqual(self.transcript.grader_reply(p), (GRADER_PROMPT, None))

    def test_lines_that_are_not_records_are_skipped(self):
        p = os.path.join(self.tmp.name, "a.jsonl")
        with open(p, "w") as f:
            f.write('[]\n"x"\n1\n')
        self.assertEqual(self.transcript.grader_reply(p), (None, None))

    def test_text_block_prompt_is_read(self):
        recs = subagent_records([{"type": "text", "text": GRADER_PROMPT}], ["x"])
        p = write_jsonl(self.tmp.name, "a.jsonl", recs)
        self.assertEqual(self.transcript.grader_reply(p), (GRADER_PROMPT, "x"))

CLEAN = "Gates: none\n" + "".join(f"C{i} 3: ok\n" for i in range(1, 8)) + "Mean: 3.00\nGrade: B\n"
FAKE_GH_ESCAPED = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_GH"]) as f:
    data = json.load(f)
with open(os.environ["FAKE_GH"] + ".cwd", "w") as f:
    f.write(os.getcwd())
key = " ".join(sys.argv[1:])
if key not in data:
    sys.stderr.write("fake gh: no canned answer for " + key + "\\n")
    sys.exit(1)
print(json.dumps(data[key]))
"""
JIRA = dict(SETTINGS, tracker={"kind": "jira", "project": "X", "tickets": "jira"})


class EscapedTest(LedgerBase):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.root, "bin")
        os.makedirs(self.bin)
        gh = os.path.join(self.bin, "gh")
        with open(gh, "w") as f:
            f.write(FAKE_GH_ESCAPED)
        os.chmod(gh, 0o755)
        self.canned = os.path.join(self.root, "gh.json")
        self.gh = {}
        self.env = dict(self.env, PATH=self.bin + os.pathsep + os.environ["PATH"], FAKE_GH=self.canned)
        with open(self.report, "w") as f:
            f.write(CLEAN)

    def save_canned(self):
        with open(self.canned, "w") as f:
            json.dump(self.gh, f)

    def canned_pr(self, ticket, pr, state="MERGED", comments=(), inline=(), bugs=(), earlier=None, later_bugs=()):
        g = self.gh
        closing = ([{"number": earlier}] if earlier else []) + [{"number": pr, "url": f"https://x/pull/{pr}"}]
        g[f"issue view {ticket} --json closedByPullRequestsReferences"] = {"closedByPullRequestsReferences": closing}
        if earlier:
            g[f"pr view {earlier} --json number,url,state,mergedAt,comments,reviews"] = {
                "number": earlier, "url": f"https://x/pull/{earlier}", "state": "CLOSED", "mergedAt": None,
                "comments": [], "reviews": []}
        g[f"pr view {pr} --json number,url,state,mergedAt,comments,reviews"] = {
            "number": pr, "url": f"https://x/pull/{pr}", "state": state, "mergedAt": "2026-12-01T00:00:00Z",
            "comments": [{"author": {"login": a, "is_bot": b}, "body": body, "url": f"https://x/c/{i}"}
                         for i, (a, b, body) in enumerate(comments)], "reviews": []}
        g[f"api --paginate --slurp repos/{{owner}}/{{repo}}/pulls/{pr}/comments"] = [[
            {"user": {"login": a, "type": "Bot" if b else "User"}, "body": body, "html_url": f"https://x/i/{i}"}
            for i, (a, b, body) in enumerate(inline)]]
        def cross(found):
            return [{"event": "cross-referenced", "source": {"issue": {
                "number": n, "title": t, "html_url": f"https://x/{n}", "created_at": when}}} for n, t, when in found]
        g[f"api --paginate --slurp repos/{{owner}}/{{repo}}/issues/{ticket}/timeline"] = [cross(bugs), cross(later_bugs)]
        self.save_canned()

    def add_runs(self, names):
        for i, name in enumerate(names):
            r = self.add(run_name=name, agent=f"g{i}")
            self.assertEqual(r.returncode, 0, r.stderr)

    def row(self, run_name):
        with open(self.ledger) as f:
            return next(line for line in f if line.startswith(f"| 2026-11-24 | {run_name} |"))

    def settings_jira(self):
        with open(os.path.join(self.root, ".claude", "workflow.json"), "w") as f:
            json.dump(JIRA, f)

    def test_list_shows_last_five_with_pr_comments_and_bugs_after_the_merge(self):
        self.add_runs([str(10 + i) for i in range(6)])
        self.canned_pr(15, 40, comments=[("ann", False, "Wrong rounding\nmore"), ("ci", True, "Coverage 80%"),
                                         ("bot", True, "Bug: null deref\nx"), ("vercel", False, "[vc]: #abc"),
                                         ("ci[bot]", False, "Deployed")],
                       inline=[("bob", False, "Typo here")],
                       bugs=[(77, "Crash after release", "2026-12-05T00:00:00Z"), (60, "Old thing", "2026-11-01T00:00:00Z")])
        for n in (11, 12, 13, 14):
            self.canned_pr(n, 30 + n)
        r = self.ledger_cmd("escaped")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertNotIn("run 10", out)
        self.assertEqual(len(re.findall(r"^run 1\d:", out, re.M)), 5)
        for want in ("https://x/pull/40", "MERGED", "ann: Wrong rounding", "https://x/c/0", "bot: Bug: null deref",
                     "bob: Typo here", "#77 Crash after release", "https://x/77"):
            self.assertIn(want, out)
        for dropped in ("Coverage 80%", "Old thing", "more", "vercel", "[vc]", "Deployed"):
            self.assertNotIn(dropped, out)

    def test_non_github_tracker_says_check_by_hand(self):
        self.add_runs(["11"])
        self.settings_jira()
        r = self.ledger_cmd("escaped")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("check by hand", r.stdout)

    def test_medium_zeroes_c1_regrades_and_notes_old_values(self):
        self.add_runs(["10", "11"])
        self.canned_pr(11, 41)
        r = self.ledger_cmd("escaped", "11", "medium", "--ref", "#77")
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.row("11")
        self.assertIn("| 0 | 3 | 3 | 3 | 3 | 3 | 3 | 2.57 | C |", row)
        self.assertIn("medium (#77)", row)
        self.assertIn("C1 3->0, mean 3.00->2.57, B->C: escaped medium", row)

    def test_low_leaves_scores_and_other_rows_are_untouched(self):
        self.add_runs(["10", "11"])
        before = self.row("10")
        self.canned_pr(11, 41)
        r = self.ledger_cmd("escaped", "11", "low", "--ref", "#78")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("| 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3.00 | B |", self.row("11"))
        self.assertIn("low (#78)", self.row("11"))
        self.assertEqual(self.row("10"), before)

    def test_second_defect_appends_and_c1_drops_once(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        self.ledger_cmd("escaped", "11", "medium", "--ref", "#77")
        r = self.ledger_cmd("escaped", "11", "high", "--ref", "#79")
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.row("11")
        self.assertIn("medium (#77); high (#79)", row)
        self.assertEqual(row.count("C1 "), 1)
        self.assertIn("| 0 | 3 | 3 | 3 | 3 | 3 | 3 | 2.57 | C |", row)

    def test_high_warns_and_leaves_the_level(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        r = self.ledger_cmd("escaped", "11", "high", "--ref", "#79")
        self.assertIn("drops one level, confirm with the developer", r.stdout)
        with open(self.ledger) as f:
            self.assertIn("**Current autonomy level: 0.**", f.read())

    def test_grader_missed_adds_a_note(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        self.ledger_cmd("escaped", "11", "low", "--ref", "#78", "--grader-missed")
        self.assertIn("grader missed", self.row("11"))

    def test_none_marks_the_run_final(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        r = self.ledger_cmd("escaped", "11", "none")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("| none |", self.row("11"))

    def test_refuses_unmerged_unknown_run_and_missing_ref(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41, state="OPEN")
        before = self.ledger_text()
        for args, word in ((("11", "medium", "--ref", "#1"), "#41"), (("99", "low", "--ref", "#1"), "99"),
                           (("11", "low"), "--ref"), (("11", "none"), "#41")):
            with self.subTest(args=args):
                r = self.ledger_cmd("escaped", *args)
                self.assertEqual(r.returncode, 1)
                self.assertIn(word, r.stderr)
        self.assertEqual(self.ledger_text(), before)

    def test_non_github_tracker_records_and_asks_to_confirm_the_merge(self):
        self.add_runs(["11"])
        self.settings_jira()
        r = self.ledger_cmd("escaped", "11", "low", "--ref", "PROJ-9")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("merge not checked: confirm the PR has merged", r.stdout)
        self.assertIn("low (PROJ-9)", self.row("11"))

    def test_ticket_is_the_last_number_in_the_run_name(self):
        self.add_runs(["62-64-63"])
        self.canned_pr(63, 50)
        self.assertEqual(self.ledger_cmd("escaped", "62-64-63", "none").returncode, 0)

    def ledger_text(self):
        with open(self.ledger) as f:
            return f.read()

    def test_level_change_rows_are_not_runs(self):
        self.add_runs(["11"])
        level_row = "| 2026-12-01 | 0 | 1 | calibration done |\n"
        text = self.ledger_text().replace("## Level changes\n", "## Level changes\n" + level_row, 1)
        with open(self.ledger, "w") as f:
            f.write(text)
        self.canned_pr(11, 41)
        r = self.ledger_cmd("escaped")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(re.findall(r"^run ", r.stdout, re.M)), 1, r.stdout)
        self.assertEqual(self.ledger_cmd("escaped", "0", "low", "--ref", "#1").returncode, 1)

    def test_gh_runs_in_the_repo_given(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        self.ledger_cmd("escaped")
        with open(self.canned + ".cwd") as f:
            self.assertEqual(f.read(), self.root)

    def test_gh_failure_is_reported_not_taken_for_no_pr(self):
        self.add_runs(["11"])
        listed = self.ledger_cmd("escaped")
        self.assertIn("gh issue failed", listed.stdout)
        self.assertNotIn("no PR found", listed.stdout)
        before = self.ledger_text()
        r = self.ledger_cmd("escaped", "11", "low", "--ref", "#1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("gh issue failed", r.stderr)
        self.assertEqual(self.ledger_text(), before)

    def test_merged_pr_wins_over_an_earlier_closed_one(self):
        self.add_runs(["11"])
        self.canned_pr(11, 45, earlier=40)
        r = self.ledger_cmd("escaped", "11", "low", "--ref", "#1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("https://x/pull/45 MERGED", self.ledger_cmd("escaped").stdout)

    def test_run_names_without_a_ticket_number_are_checked_by_hand(self):
        self.add_runs(["auth-v2", "1.4.0"])
        listed = self.ledger_cmd("escaped")
        self.assertEqual(listed.stdout.count("check by hand"), 2)
        r = self.ledger_cmd("escaped", "auth-v2", "low", "--ref", "#1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("merge not checked", r.stdout)

    def test_bugs_on_a_later_timeline_page_are_listed(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41, later_bugs=[(88, "Late crash", "2026-12-09T00:00:00Z")])
        self.assertIn("#88 Late crash", self.ledger_cmd("escaped").stdout)

    def test_recording_the_same_defect_twice_changes_nothing_more(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        self.ledger_cmd("escaped", "11", "low", "--ref", "#78", "--grader-missed")
        once = self.ledger_text()
        self.ledger_cmd("escaped", "11", "low", "--ref", "#78", "--grader-missed")
        self.assertEqual(self.ledger_text(), once)

    def test_a_ref_that_names_a_severity_does_not_block_the_regrade(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        self.ledger_cmd("escaped", "11", "low", "--ref", "https://x/issues/high-cpu")
        self.ledger_cmd("escaped", "11", "medium", "--ref", "#77")
        self.assertIn("| 0 | 3 | 3 | 3 | 3 | 3 | 3 | 2.57 | C |", self.row("11"))

    def test_none_refuses_a_ref_or_grader_missed(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        for extra in (("--ref", "#1"), ("--grader-missed",)):
            with self.subTest(extra=extra):
                r = self.ledger_cmd("escaped", "11", "none", *extra)
                self.assertEqual(r.returncode, 1)
                self.assertIn("none takes no", r.stderr)


class MixedEvidence(LedgerBase):
    def test_independent_grading(self):
        self.env["CODEX_HOME"] = os.path.join(self.root, "codex")
        codex = os.path.join(self.env["CODEX_HOME"], "sessions", "2026", "12", "21")
        claude = os.path.join(self.claude_home, "projects", "example")
        runs = os.path.join(os.path.dirname(self.ledger), "runs")
        for directory in (codex, claude, runs):
            os.makedirs(directory)
        with open(os.path.join(runs, "demo-implement.json"), "w") as stream:
            json.dump({"sessions": ["thread", "review"], "hosts": {"thread": "codex", "review": "claude"}}, stream)
        rollout = write_jsonl(codex, "rollout-date-thread.jsonl", [
            {"type": "session_meta", "payload": {"id": "thread"}},
            {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "checked"}},
            {"type": "response_item", "payload": {"type": "function_call_output", "output": "tests passed"}}])
        write_jsonl(claude, "review.jsonl", [
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "checked"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "tests passed"}]}}])

        def render():
            return run("-I", os.path.join(SCRIPTS, "transcript.py"), "--run", "demo", env=self.env, cwd=self.root)

        result = render()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(result.stdout.index("[CODEX]\nchecked"), result.stdout.index("[CLAUDE]\nchecked"))
        self.assertEqual(result.stdout.count("[TOOL RESULT]\ntests passed"), 2)
        refused = self.ledger_cmd("add", "--agent", "thread", "--run", "demo", "--mode", "interactive",
                                  "--kind", "counted", "--dev", "C")
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse(os.path.exists(self.ledger))
        self.assertEqual(self.add("demo", mode="interactive", extra=("--dev", "C")).returncode, 0)
        with open(self.grade_file("demo")) as stream:
            self.assertIn(REPORT.strip(), stream.read())
        os.unlink(rollout)
        missing = render()
        self.assertEqual(missing.returncode, 1)
        self.assertEqual(missing.stdout, "")
        self.assertIn("thread", missing.stderr)


if __name__ == "__main__":
    unittest.main()
