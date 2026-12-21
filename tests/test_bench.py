"""Tests for scripts/bench.py: the seeded fixtures, what today's Python paths write, and the three-way comparison."""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("bench", os.path.join(CORE, "scripts", "bench.py"))
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class Scratch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.root = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)


class Fixtures(Scratch):
    def test_checked_in_fixtures_are_what_the_seed_generates(self):
        bench.write_fixtures(os.path.join(self.tmp, "fresh"))
        self.assertEqual(sorted(os.listdir(bench.FIXTURES)), sorted(os.listdir(os.path.join(self.tmp, "fresh"))))
        for name in sorted(os.listdir(bench.FIXTURES)):
            with open(os.path.join(bench.FIXTURES, name), "rb") as a, open(os.path.join(self.tmp, "fresh", name), "rb") as b:
                self.assertEqual(a.read(), b.read(), name)

    def test_specs_have_the_agreed_sizes(self):
        for name, size in (("bench10", 10), ("bench1000", 1000)):
            with open(os.path.join(bench.FIXTURES, f"state-{name}.json")) as f:
                self.assertEqual(len(json.load(f)["tickets"]), size)

    def test_the_ten_ticket_spec_has_every_status_the_scheduler_prints(self):
        with open(os.path.join(bench.FIXTURES, "state-bench10.json")) as f:
            statuses = {t["status"] for t in json.load(f)["tickets"].values()}
        self.assertTrue({"merged", "pending", "running", "pass", "issues", "conflict", "blocked"} <= statuses, statuses)


class Inventory(Scratch):
    """What today's Python paths write when they only read: pinned, so the contradiction stays visible."""

    def run_current(self, *args):
        bench.setup_repo(self.root)
        before = bench.snapshot(self.root, self.home)
        env = dict(bench.base_env(self.home), CLAUDE_CODE_SESSION_ID="bench-session")
        r = subprocess.run([sys.executable, bench.DRIVE, *args], cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return bench.changed(before, bench.snapshot(self.root, self.home))

    def test_status_writes_state_agents_lock_and_the_session_marker(self):
        self.assertEqual(self.run_current("status", "bench10"), [
            "home:run-sessions/bench-session.json",
            "repo:.claude/workflow-runs/runs/bench10-agents.md",
            "repo:.claude/workflow-runs/runs/bench10-state.json",
            "repo:.claude/workflow-runs/runs/bench10-state.lock",
        ])

    def test_next_writes_only_the_session_marker(self):
        self.assertEqual(self.run_current("next", "bench10"), ["home:run-sessions/bench-session.json"])


class Streamlined(Scratch):
    """scripts/bench_py.py prints what today's paths print, from one process, and writes nothing."""

    def run_path(self, argv, implement="active", stdin=None):
        bench.setup_repo(self.root, implement)
        shutil.rmtree(self.home)
        os.makedirs(self.home)
        before = bench.snapshot(self.root, self.home)
        env = dict(bench.base_env(self.home), CLAUDE_CODE_SESSION_ID="bench-session")
        r = subprocess.run([sys.executable, *argv], cwd=self.root, env=env, input=stdin, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout, bench.changed(before, bench.snapshot(self.root, self.home))

    def test_status_and_next_print_what_drive_prints_for_every_spec(self):
        for spec in bench.SPECS:
            for command in ("status", "next"):
                with self.subTest(spec=spec, command=command):
                    current, _ = self.run_path([bench.DRIVE, command, spec])
                    streamlined, wrote = self.run_path([bench.BENCH_PY, command, spec])
                    self.assertEqual(streamlined, current)
                    self.assertEqual(wrote, [])

    def test_status_reads_the_level_from_the_ledger_in_process(self):
        out, _ = self.run_path([bench.BENCH_PY, "status", "bench10"])
        self.assertIn("autonomy level 2", out.splitlines()[0])

    def test_pre_tool_prints_what_stage_guard_prints_for_each_case(self):
        for implement, name in (("active", "ls"), ("over", "ls"), ("over", "stage")):
            with self.subTest(implement=implement, event=name):
                event = bench.event_text(name, self.root)
                current, _ = self.run_path([bench.STAGE_GUARD], implement, event)
                streamlined, wrote = self.run_path([bench.BENCH_PY, "pre-tool"], implement, event)
                self.assertEqual(streamlined, current)
                self.assertEqual(wrote, [])

    def test_stage_over_ls_is_a_deny_so_the_deny_case_is_really_exercised(self):
        out, _ = self.run_path([bench.BENCH_PY, "pre-tool"], "over", bench.event_text("ls", self.root))
        decision = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "deny")
        self.assertTrue(decision["permissionDecisionReason"].startswith("stage-guard: this session's stage is over"))

    def test_unknown_spec_fails_like_drive(self):
        bench.setup_repo(self.root)
        r = subprocess.run([sys.executable, bench.BENCH_PY, "status", "nosuch"], cwd=self.root,
                           env=bench.base_env(self.home), capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no run nosuch", r.stderr)


STATUS_CASE = {"name": "status bench10", "kind": "status", "spec": "bench10", "implement": "active"}
CURRENT = {"python-current": bench.PATHS["python-current"]}
COLUMNS = ["Case", "Path", "Result", "Warm median ms", "Warm p95 ms", "Cold median ms", "Peak RSS MB",
           "Processes", "Writes"]


def fake_path(code):
    return lambda case: [[sys.executable, "-c", code]]


class Harness(Scratch):
    def run_main(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as exit_:
            bench.main(argv)
        return exit_.exception.code, out.getvalue()

    def test_a_path_whose_output_differs_is_refused_and_never_timed(self):
        paths = dict(CURRENT, fake=fake_path("print('x')"))
        with mock.patch.object(bench, "PATHS", paths), mock.patch.object(bench, "CASES", [STATUS_CASE]):
            code, out = self.run_main(["--check"])
            self.assertEqual(code, 1)
            self.assertRegex(out, r"status bench10 \| fake: refused: output differs")
            self.assertRegex(out, r"status bench10 \| python-current: ok")
            code, out = self.run_main(["--samples", "1", "--cold", "0", "--out", self.tmp])
        self.assertEqual(code, 1)
        with open(os.path.join(self.tmp, "bench.json")) as f:
            rows = {r["path"]: r for r in json.load(f)["rows"]}
        self.assertTrue(rows["fake"]["result"].startswith("refused"))
        self.assertEqual(rows["fake"]["warm"], [])
        self.assertEqual(len(rows["python-current"]["warm"]), 1)

    def test_a_path_that_writes_is_refused_even_when_its_output_matches(self):
        paths = dict(CURRENT, writer=bench.PATHS["python-current"])
        with mock.patch.object(bench, "PATHS", paths), mock.patch.object(bench, "CASES", [STATUS_CASE]):
            code, out = self.run_main(["--check"])
        self.assertEqual(code, 1)
        self.assertRegex(out, r"writer: refused: writes .*bench10-state.json")

    def test_a_path_with_the_same_output_but_another_exit_code_is_refused(self):
        case = {"name": "pre-tool ls (run active)", "kind": "pre-tool", "event": "ls", "implement": "active"}
        paths = dict(CURRENT, failing=fake_path("import sys; sys.exit(2)"))
        with mock.patch.object(bench, "PATHS", paths), mock.patch.object(bench, "CASES", [case]):
            code, out = self.run_main(["--check"])
        self.assertEqual(code, 1)
        self.assertIn("failing: refused: exit 2, python-current exits 0", out)

    def test_a_deny_matches_on_decision_and_the_whole_reason_but_not_the_override_note(self):
        def deny(reason, decision="deny"):
            return json.dumps({"hookSpecificOutput": {"permissionDecision": decision,
                                                      "permissionDecisionReason": reason}})
        reason = "stage-guard: this session's stage is over (72 moves to the verify phase). Write 72-handoff.md."
        ref = deny(reason + " If this rule is wrong here, ask the developer to type `override stage-guard`.")
        self.assertTrue(bench.same_decision(ref, deny(reason)))
        self.assertTrue(bench.same_decision(deny(reason), deny(reason)))
        self.assertFalse(bench.same_decision(ref, deny(reason.replace("72", "73"))))
        self.assertFalse(bench.same_decision(ref, deny(reason.replace("verify", "review"))))
        self.assertFalse(bench.same_decision(ref, deny("stage-guard: this session's stage is over")))
        self.assertFalse(bench.same_decision(ref, deny(reason, "allow")))
        self.assertFalse(bench.same_decision(ref, ""))

    def test_a_path_that_differs_only_by_fixing_a_flagged_defect_is_flagged_and_timed(self):
        rewrite = ("import subprocess, sys; out = subprocess.run([sys.executable, %r, 'status', 'bench10'], "
                   "capture_output=True, text=True).stdout; print(out.replace('bench10', %r), end='')")
        paths = dict(CURRENT, fixer=fake_path(rewrite % (bench.BENCH_PY, "BENCH10")),
                     other=fake_path(rewrite % (bench.BENCH_PY, "elsewhere")))
        defects = {"status bench10": ("drive.py names the spec in lower case", "bench10", "BENCH10")}
        with mock.patch.object(bench, "PATHS", paths), mock.patch.object(bench, "CASES", [STATUS_CASE]), \
                mock.patch.object(bench, "DEFECTS", defects):
            code, out = self.run_main(["--check"])
            self.assertEqual(code, 1)
            self.assertIn("fixer: flagged: fixes a known defect in python-current: drive.py names the spec in "
                          "lower case", out)
            self.assertIn("other: refused: output differs", out)
            del paths["other"]
            code, out = self.run_main(["--samples", "1", "--cold", "0", "--out", self.tmp])
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.tmp, "bench.json")) as f:
            rows = {r["path"]: r for r in json.load(f)["rows"]}
        self.assertTrue(rows["fixer"]["result"].startswith("timed; flagged"), rows["fixer"]["result"])
        self.assertEqual(len(rows["fixer"]["warm"]), 1)

    def test_every_path_is_checked_on_fresh_inputs_not_on_what_the_reference_left(self):
        paths = {"python-current": fake_path("open('left-behind', 'w').write('1'); print('x')"),
                 "reader": fake_path("import os; print('dirty' if os.path.exists('left-behind') else 'x')")}
        with mock.patch.object(bench, "PATHS", paths), mock.patch.object(bench, "CASES", [STATUS_CASE]):
            code, out = self.run_main(["--check"])
        self.assertEqual(code, 0, out)
        self.assertIn("reader: ok", out)

    def test_a_path_that_hangs_is_stopped_and_named(self):
        with mock.patch.object(bench, "LAUNCH_TIMEOUT", 0.2):
            with self.assertRaisesRegex(RuntimeError, "ran over 0.2 s"):
                bench.launch([[sys.executable, "-c", "import time; time.sleep(30)"]], self.tmp, dict(os.environ))

    def test_a_matching_read_only_path_passes_the_check(self):
        paths = dict(CURRENT, streamlined=bench.PATHS["python-streamlined"])
        with mock.patch.object(bench, "PATHS", paths), mock.patch.object(bench, "CASES", [STATUS_CASE]):
            code, out = self.run_main(["--check"])
        self.assertEqual(code, 0, out)
        self.assertIn("streamlined: ok", out)

    def test_launch_reports_output_exit_code_and_time(self):
        r = bench.launch([[sys.executable, "-c", "import sys; sys.stdout.write('hi'); sys.exit(3)"]], self.tmp,
                         dict(os.environ))
        self.assertEqual((r["stdout"], r["code"]), ("hi", 3))
        self.assertGreater(r["ns"], 0)
        self.assertIsNone(r["rss_kb"])

    @unittest.skipUnless(bench.gnu_time(), "GNU time not installed")
    def test_peak_memory_is_the_paths_own_even_when_the_harness_is_large(self):
        large_harness = bytearray(100 << 20)
        small = bench.launch([["true"]], self.tmp, dict(os.environ), rss_dir=self.tmp)
        big = bench.launch([["true"], [sys.executable, "-c", "x = bytearray(60 << 20)"]], self.tmp,
                           dict(os.environ), rss_dir=self.tmp)
        del large_harness
        self.assertLess(small["rss_kb"], 20_000)
        self.assertGreater(big["rss_kb"], 60_000)

    def test_without_gnu_time_peak_memory_is_left_blank(self):
        with mock.patch.object(bench, "gnu_time", return_value=None):
            r = bench.launch([["true"]], self.tmp, dict(os.environ), rss_dir=self.tmp)
        self.assertIsNone(r["rss_kb"])

    def test_launch_passes_stdin(self):
        r = bench.launch([[sys.executable, "-c", "import sys; print(sys.stdin.read().upper())"]], self.tmp,
                         dict(os.environ), stdin="abc")
        self.assertEqual(r["stdout"], "ABC\n")

    @unittest.skipUnless(shutil.which("strace"), "strace not installed")
    def test_process_count_includes_the_entry_and_every_exec_but_not_failed_path_lookups(self):
        code = ("import subprocess; env = {'PATH': '/nonexistent:/usr/bin:/bin'}; "
                "subprocess.run(['true'], env=env); subprocess.run(['true'], env=env)")
        r = bench.launch([[sys.executable, "-c", code]], self.tmp, dict(os.environ), trace_dir=self.tmp)
        self.assertEqual(r["processes"], 3)

    def test_cold_python_runs_lose_their_bytecode_cache_but_leave_other_worktrees_alone(self):
        core = os.path.join(self.tmp, "core")
        ours = os.path.join(core, "skills", "implement-spec", "scripts", "__pycache__")
        theirs = os.path.join(core, ".claude", "worktrees", "other", "hooks", "__pycache__")
        for folder in (ours, theirs):
            os.makedirs(folder)
        argvs = [[sys.executable, bench.DRIVE, "status", "bench10"]]
        with mock.patch.object(bench, "CORE", core):
            self.assertEqual(bench.clear_cold(argvs, self.tmp), argvs)
        self.assertFalse(os.path.exists(ours))
        self.assertTrue(os.path.exists(theirs))

    def test_cold_binary_runs_use_a_fresh_copy(self):
        binary = os.path.join(self.tmp, "jig")
        with open(binary, "wb") as f:
            f.write(b"bin")
        with mock.patch.object(bench, "BINARY", binary):
            argvs = bench.clear_cold([[binary, "bench-status", "bench10"]], os.path.join(self.tmp, "cold"))
        copy = argvs[0][0]
        self.assertNotEqual(os.stat(copy).st_ino, os.stat(binary).st_ino)
        self.assertEqual(argvs[0][1:], ["bench-status", "bench10"])
        with open(copy, "rb") as f:
            self.assertEqual(f.read(), b"bin")

    def test_the_chain_baseline_is_every_pre_tool_hook_that_runs_on_bash(self):
        chain = bench.BASELINES["python-chain"]({"kind": "pre-tool"})
        self.assertEqual([os.path.basename(a[-1]) for a in chain],
                         ["zsh-guard.py", "inline-guard.py", "git-guard.py", "outbound-guard.py", "stage-guard.py",
                          "run-guard.py"])
        self.assertIsNone(bench.BASELINES["python-chain"]({"kind": "status"}))

    def test_report_has_the_agreed_columns(self):
        row = {"case": "c", "path": "p", "result": "timed", "warm": [2_000_000, 1_000_000], "cold": [3_000_000],
               "rss_kb": 2048, "processes": 1, "wrote": []}
        text = bench.report([row], 2, 1)
        header = text.splitlines()[0]
        self.assertEqual([c.strip() for c in header.strip("|").split("|")], COLUMNS)
        self.assertIn("| c | p | timed | 1.50 | 2.00 | 3.00 | 2.0 | 1 | none |", text)

    def test_the_report_names_the_machine_and_the_rust_build_profile(self):
        with mock.patch.object(bench, "rustc_version", return_value="rustc 1.99.0"):
            bench.report([], 2, 1, out=self.tmp)
        with open(os.path.join(self.tmp, "bench.json")) as f:
            meta = json.load(f)
        self.assertTrue(meta["cpu"])
        self.assertEqual(meta["cores"], os.cpu_count())
        self.assertEqual(meta["rust"], "release profile, rustc 1.99.0")
        with open(os.path.join(self.tmp, "bench.md")) as f:
            head = f.read().split("|", 1)[0]
        self.assertIn(meta["cpu"], head)
        self.assertIn("release profile, rustc 1.99.0", head)


CHECK_SH = os.path.join(CORE, "scripts", "check.sh")
STUB = """#!/bin/bash
echo "@name@ $*" >> "$STUB_LOG"
if [ -n "$STUB_FAIL" ]; then case "@name@ $*" in "$STUB_FAIL"*) exit 1;; esac; fi
exit 0
"""


class CheckScript(Scratch):
    """scripts/check.sh against stub tools on a PATH of its own: which steps run, and which failures fail it."""

    def check(self, cargo=True, fail=None):
        bin_ = os.path.join(self.tmp, "bin")
        os.makedirs(bin_)
        tools = ["python3", "ruff", "shellcheck", "git"] + (["cargo"] if cargo else [])
        for name in tools:
            with open(os.path.join(bin_, name), "w") as f:
                f.write(STUB.replace("@name@", name))
            os.chmod(os.path.join(bin_, name), 0o755)
        for name in ("dirname", "xargs"):
            os.symlink(shutil.which(name), os.path.join(bin_, name))
        log = os.path.join(self.tmp, "log")
        open(log, "w").close()
        env = {"PATH": bin_, "HOME": self.home, "STUB_LOG": log, "STUB_FAIL": fail or ""}
        r = subprocess.run([shutil.which("bash"), CHECK_SH], env=env, capture_output=True, text=True)
        with open(log) as f:
            return r.returncode, r.stdout, f.read().splitlines()

    def test_with_cargo_it_runs_fmt_clippy_tests_and_the_bench_check(self):
        code, out, calls = self.check()
        self.assertEqual(code, 0, out)
        for call in ("cargo fmt --check", "cargo clippy --all-targets -- -D warnings", "cargo test -q",
                     "python3 scripts/bench.py --check"):
            self.assertIn(call, calls)

    def test_without_cargo_it_says_the_rust_checks_were_skipped_and_still_passes(self):
        code, out, calls = self.check(cargo=False)
        self.assertEqual(code, 0, out)
        self.assertIn("cargo is not installed: skipping", out)
        self.assertNotIn("python3 scripts/bench.py --check", calls)

    def test_each_failing_step_fails_the_build_by_name(self):
        for fail, name in (("cargo fmt", "rustfmt"), ("cargo clippy", "clippy"), ("cargo test", "cargo-test"),
                           ("python3 scripts/bench.py", "bench"), ("python3 skills/setup-workflow/scripts/parallel_tests.py", "tests"),
                           ("ruff check", "ruff")):
            with self.subTest(fail=fail):
                shutil.rmtree(self.tmp)
                os.makedirs(self.home)
                code, out, _ = self.check(fail=fail)
                self.assertEqual(code, 1, out)
                self.assertRegex(out, rf"FAILED: .*\b{name}\b")


class OffTheProductionPath(unittest.TestCase):
    def test_install_and_hooks_never_mention_the_rust_binary(self):
        pattern = re.compile(r"target/|cargo|release/jig|bin/jig|bench-(status|next|pre-tool)|bench_py")
        for name in ("install.sh", os.path.join("hooks", "hooks.json")):
            with open(os.path.join(CORE, name)) as f:
                self.assertIsNone(pattern.search(f.read()), name)

    def test_ci_installs_rust_with_clippy_and_rustfmt_before_the_checks(self):
        with open(os.path.join(CORE, ".github", "workflows", "checks.yml")) as f:
            text = f.read()
        self.assertIn("dtolnay/rust-toolchain@stable", text)
        self.assertRegex(text, r"components:\s*clippy,\s*rustfmt")
        self.assertLess(text.index("dtolnay/rust-toolchain"), text.index("scripts/check.sh"))


@unittest.skipUnless(shutil.which("cargo"), "cargo not installed")
class ThreeWay(Scratch):
    """The real three paths, end to end: what the ticket's acceptance criteria ask for."""

    def test_check_finds_all_three_paths_agree_on_every_case(self):
        r = subprocess.run([sys.executable, bench.__file__, "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for case in bench.CASES:
            for path in bench.PATHS:
                flagged = case["name"] in bench.DEFECTS and path == "rust"
                self.assertIn(f"{case['name']} | {path}: {'flagged' if flagged else 'ok'}", r.stdout)

    def test_rust_names_the_step_that_is_really_next_where_drive_next_always_says_review(self):
        r = subprocess.run([sys.executable, bench.__file__, "--check"], capture_output=True, text=True)
        self.assertIn("next benchreviewed | python-current: ok", r.stdout)
        self.assertIn("next benchreviewed | rust: flagged: fixes a known defect in python-current", r.stdout)

    def test_one_sample_times_every_path_and_writes_the_report(self):
        r = subprocess.run([sys.executable, bench.__file__, "--samples", "1", "--cold", "1", "--out", self.tmp],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.tmp, "bench.json")) as f:
            report = json.load(f)
        self.assertTrue(report["limits"])
        timed = {(row["case"], row["path"]) for row in report["rows"]
                 if row["result"] in ("timed", "baseline") or row["result"].startswith("timed; flagged")}
        for case in bench.CASES:
            for path in bench.PATHS:
                self.assertIn((case["name"], path), timed)
            if case["kind"] == "pre-tool":
                self.assertIn((case["name"], "python-chain"), timed)
        with open(os.path.join(self.tmp, "bench.md")) as f:
            self.assertIn("| " + " | ".join(COLUMNS) + " |", f.read())


if __name__ == "__main__":
    unittest.main()
