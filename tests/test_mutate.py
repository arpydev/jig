"""Exercise the installed break harness against a disposable project."""
import contextlib
import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

TARGET = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"
TESTS = (
    "import unittest\n"
    "from target import add, sub\n\n\n"
    "class T(unittest.TestCase):\n"
    "    def test_add(self):\n"
    "        self.assertEqual(add(1, 2), 3)\n\n"
    "    def test_sub(self):\n"
    "        self.assertEqual(sub(3, 1), 2)\n\n\n"
    "if __name__ == '__main__':\n"
    "    unittest.main()\n"
)
UNITTEST = ["python3", "-m", "unittest", "-q"]
ADD = {"name": "add-minus", "file": "target.py", "find": "a + b", "replace": "a - b"}
SUB = {"name": "sub-plus", "file": "target.py", "find": "a - b\n", "replace": "a + b\n"}
UNCAUGHT = {"name": "comment-only", "file": "target.py", "find": "def add(a, b):",
            "replace": "def add(a, b):  # touched"}
PRELUDE = ("import pathlib, sys, time\n"
           "t = pathlib.Path('target.py').read_text()\n"
           "broken = 'a - b' in t.split('def sub')[0]\n")


CLEAN_ENV = {k: v for k, v in os.environ.items() if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}


def script(body):
    return ["python3", "-c", PRELUDE + body]


class MutateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        skills = root / "home/.claude/skills"
        skills.mkdir(parents=True)
        (skills / "implement-spec").symlink_to(Path(__file__).resolve().parents[1] / "skills/implement-spec")
        self.script = skills / "implement-spec/scripts/mutate.py"
        self.proj = root / "proj"
        self.proj.mkdir()
        self.target = self.proj / "target.py"
        self.target.write_text(TARGET)
        (self.proj / "test_target.py").write_text(TESTS)

    def run_mutate(self, breaks, *flags, command=UNITTEST):
        (self.proj / "breaks.json").write_text(json.dumps(breaks))
        return subprocess.run(["python3", "-I", self.script, "breaks.json", *flags, "--", *command],
                              cwd=self.proj, capture_output=True, text=True, env=CLEAN_ENV)

    def row(self, out, name):
        return next(line for line in out.splitlines() if f"| {name} |" in line)

    def test_caught_break_is_red_with_test_names(self):
        result = self.run_mutate([ADD])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("| Break | Result | Tests that went red |", result.stdout)
        row = self.row(result.stdout, "add-minus")
        self.assertIn("red", row)
        self.assertIn("test_add", row)
        self.assertNotIn("test_sub", row)

    def test_uncaught_break_is_green_and_exits_1(self):
        result = self.run_mutate([ADD, UNCAUGHT])
        self.assertEqual(result.returncode, 1)
        self.assertIn("green", self.row(result.stdout, "comment-only"))
        self.assertIn("red", self.row(result.stdout, "add-minus"))

    def test_no_red_at_all_is_harness_broken(self):
        result = self.run_mutate([UNCAUGHT])
        self.assertEqual(result.returncode, 1)
        self.assertIn("harness broken", result.stdout + result.stderr)

    def test_red_baseline_refused_and_no_break_run(self):
        self.target.write_text(TARGET.replace("a + b", "a * b"))
        before = self.target.read_text()
        result = self.run_mutate([SUB])
        self.assertEqual(result.returncode, 1)
        self.assertIn("baseline", result.stderr)
        self.assertNotIn("sub-plus", result.stdout)
        self.assertEqual(self.target.read_text(), before)

    def test_find_matching_zero_or_twice_is_refused_and_file_untouched(self):
        for find in ("no such text", "a, b"):
            with self.subTest(find=find):
                result = self.run_mutate([dict(ADD, find=find)])
                self.assertEqual(result.returncode, 1)
                self.assertIn("add-minus", result.stderr)
                self.assertEqual(self.target.read_text(), TARGET)

    def test_file_identical_after_every_break(self):
        result = self.run_mutate([ADD, SUB, UNCAUGHT])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.target.read_bytes(), TARGET.encode())

    def test_restored_file_is_newer_than_the_break_so_build_tools_rebuild(self):
        os.utime(self.target, (1_000_000, 1_000_000))
        self.run_mutate([ADD])
        self.assertEqual(self.target.read_bytes(), TARGET.encode())
        self.assertGreater(self.target.stat().st_mtime, time.time() - 60)

    def test_file_restored_when_test_command_crashes(self):
        body = ("if broken:\n"
                "    pathlib.Path('target.py').write_text(t + '# scribble')\n"
                "    raise SystemExit(3)\n")
        result = self.run_mutate([ADD], command=script(body))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.target.read_bytes(), TARGET.encode())

    def test_file_restored_on_interrupt(self):
        marker = self.proj / "started"
        body = ("if broken:\n"
                "    pathlib.Path('started').write_text('x')\n"
                "    time.sleep(30)\n")
        (self.proj / "breaks.json").write_text(json.dumps([ADD]))
        proc = subprocess.Popen(["python3", "-I", self.script, "breaks.json", "--", *script(body)],
                                cwd=self.proj, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(100):
            if marker.exists():
                break
            time.sleep(0.1)
        self.assertTrue(marker.exists(), "break never applied")
        proc.send_signal(signal.SIGINT)
        proc.communicate(timeout=20)
        self.assertEqual(self.target.read_bytes(), TARGET.encode())

    def test_sigterm_restores_the_file(self):
        marker = self.proj / "started"
        body = ("if broken:\n"
                "    pathlib.Path('started').write_text('x')\n"
                "    time.sleep(30)\n")
        (self.proj / "breaks.json").write_text(json.dumps([ADD]))
        proc = subprocess.Popen(["python3", "-I", self.script, "breaks.json", "--", *script(body)],
                                cwd=self.proj, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(100):
            if marker.exists():
                break
            time.sleep(0.1)
        self.assertTrue(marker.exists(), "break never applied")
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=20)
        self.assertEqual(self.target.read_bytes(), TARGET.encode())

    def test_crlf_file_keeps_its_line_endings_while_broken(self):
        crlf = TARGET.replace("\n", "\r\n").encode()
        self.target.write_bytes(crlf)
        body = "sys.exit(0 if b'\\r\\n' in pathlib.Path('target.py').read_bytes() else 1)\n"
        result = self.run_mutate([UNCAUGHT], command=script(body))
        self.assertIn("green", self.row(result.stdout, "comment-only"))
        self.assertEqual(self.target.read_bytes(), crlf)

    def test_malformed_breaks_file_is_refused_cleanly(self):
        for breaks in (["str"], {"name": "x"}, [[1]], "x"):
            with self.subTest(breaks=breaks):
                result = self.run_mutate(breaks)
                self.assertEqual(result.returncode, 1)
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn("breaks", result.stderr)
                self.assertEqual(self.target.read_text(), TARGET)

    def test_malformed_breaks_file_is_refused_cleanly_with_only(self):
        result = self.run_mutate(["str"], "--only", "x")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)

    def test_empty_find_is_refused(self):
        (self.proj / "empty.txt").write_text("")
        result = self.run_mutate([dict(ADD, file="empty.txt", find="", replace="x")])
        self.assertEqual(result.returncode, 1)
        self.assertIn("add-minus", result.stderr)
        self.assertEqual((self.proj / "empty.txt").read_text(), "")

    def test_non_string_fields_are_refused(self):
        for key in ("name", "file", "find", "replace"):
            with self.subTest(key=key):
                result = self.run_mutate([dict(ADD, **{key: 5})])
                self.assertEqual(result.returncode, 1)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(self.target.read_text(), TARGET)

    def test_python_bytecode_is_not_cached_so_a_same_size_break_is_seen(self):
        result = self.run_mutate([ADD])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(list(self.proj.rglob("__pycache__")), [])

    def test_find_equal_to_replace_is_refused(self):
        result = self.run_mutate([dict(ADD, replace="a + b")])
        self.assertEqual(result.returncode, 1)
        self.assertIn("add-minus", result.stderr)
        self.assertIn("same", result.stderr)

    def test_hanging_break_times_out_as_red_and_file_restored(self):
        body = "if broken:\n    time.sleep(30)\n"
        result = self.run_mutate([ADD], "--timeout", "1", command=script(body))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("red (timed out)", self.row(result.stdout, "add-minus"))
        self.assertEqual(self.target.read_bytes(), TARGET.encode())

    def grandchild(self, *flags, sent=None):
        """Run a break whose test command starts a sleeping grandchild; return the result and the grandchild's id."""
        body = ("import subprocess\n"
                "if broken:\n"
                "    child = subprocess.Popen(['sleep', '60'])\n"
                "    pathlib.Path('part').write_text(str(child.pid))\n"
                "    pathlib.Path('part').rename('grandchild')\n"
                "    child.wait()\n")
        started = self.proj / "grandchild"
        started.unlink(missing_ok=True)
        (self.proj / "breaks.json").write_text(json.dumps([ADD]))
        proc = subprocess.Popen(["python3", "-I", self.script, "breaks.json", *flags, "--", *script(body)],
                                cwd=self.proj, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 20
        while not started.exists():
            self.assertLess(time.monotonic(), deadline, "the grandchild never started")
            time.sleep(0.05)
        pid = int(started.read_text())
        self.addCleanup(self.stop, pid)
        if sent:
            proc.send_signal(sent)
        out, err = proc.communicate(timeout=20)
        return proc.returncode, out + err, pid

    def stop(self, pid):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)

    def assert_gone(self, pid):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
            if not state or state.startswith("Z"):
                return
            time.sleep(0.05)
        self.fail(f"process {pid} outlived the break harness")

    def test_a_timeout_stops_everything_the_test_command_started(self):
        code, output, pid = self.grandchild("--timeout", "3")
        self.assertEqual(code, 0, output)
        self.assertIn("red (timed out)", self.row(output, "add-minus"))
        self.assert_gone(pid)

    def test_an_interrupt_stops_everything_the_test_command_started(self):
        for sent in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(sent.name):
                _, _, pid = self.grandchild(sent=sent)
                self.assert_gone(pid)
                self.assertEqual(self.target.read_bytes(), TARGET.encode())

    def test_hanging_baseline_is_refused(self):
        result = self.run_mutate([ADD], "--timeout", "1", command=script("time.sleep(30)\n"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("timed out", result.stderr)

    def test_bad_timeout_is_refused(self):
        result = self.run_mutate([ADD], "--timeout", "0")
        self.assertEqual(result.returncode, 1)
        self.assertIn("more than 0", result.stderr)

    def test_other_runner_lines_parsed(self):
        lines = {
            "vitest": "  \\u00d7 renders thing 3ms",
            "pytest id with spaces": "FAILED t.py::test_a[a b] - assert 1 == 2",
            "pytest error": "ERROR t.py::test_fixture - RuntimeError",
            "pytest subtest": "SUBFAILED(x=1) t.py::test_sub - assert 0",
        }
        expect = {
            "vitest": "renders thing",
            "pytest id with spaces": "t.py::test_a[a b]",
            "pytest error": "t.py::test_fixture",
            "pytest subtest": "t.py::test_sub",
        }
        for kind, line in lines.items():
            with self.subTest(kind=kind):
                body = f"if broken:\n    print('{line}')\nsys.exit(1 if broken else 0)\n"
                result = self.run_mutate([ADD], command=script(body))
                row = self.row(result.stdout, "add-minus")
                self.assertIn(expect[kind], row)
                self.assertNotIn("names not parsed", row)

    def test_only_runs_one_break(self):
        result = self.run_mutate([ADD, SUB], "--only", "sub-plus")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("sub-plus", result.stdout)
        self.assertNotIn("add-minus", result.stdout)

    def test_failed_regex_overrides_default_parsing(self):
        body = "print('BOOM in checkout_total') if broken else None\nsys.exit(1 if broken else 0)\n"
        result = self.run_mutate([ADD], "--failed", r"BOOM in (\w+)", command=script(body))
        self.assertIn("checkout_total", self.row(result.stdout, "add-minus"))

    def test_unparsed_names_still_red(self):
        result = self.run_mutate([ADD], command=script("sys.exit(1 if broken else 0)\n"))
        self.assertEqual(result.returncode, 0)
        self.assertIn("red (names not parsed)", self.row(result.stdout, "add-minus"))

    def test_pytest_and_jest_lines_parsed(self):
        body = ("if broken:\n"
                "    print('FAILED tests/test_x.py::test_one - assert 1 == 2')\n"
                "    print('  \\u2715 renders the thing (3 ms)')\n"
                "sys.exit(1 if broken else 0)\n")
        result = self.run_mutate([ADD], command=script(body))
        row = self.row(result.stdout, "add-minus")
        self.assertIn("test_one", row)
        self.assertIn("renders the thing", row)

    def test_stderr_only_failure_is_caught(self):
        body = ("if broken:\n"
                "    print('FAIL: test_hidden (x.T)', file=sys.stderr)\n"
                "sys.exit(1 if broken else 0)\n")
        result = self.run_mutate([ADD], command=script(body))
        self.assertIn("test_hidden", self.row(result.stdout, "add-minus"))

    def test_unittest_summary_line_is_not_a_test_name(self):
        result = self.run_mutate([ADD])
        row = self.row(result.stdout, "add-minus")
        self.assertIn("red", row)
        self.assertNotIn("failures=", row)

    def test_unittest_error_lines_parsed(self):
        body = ("if broken:\n"
                "    print('ERROR: test_boom (x.T)', file=sys.stderr)\n"
                "sys.exit(1 if broken else 0)\n")
        result = self.run_mutate([ADD], command=script(body))
        self.assertIn("test_boom", self.row(result.stdout, "add-minus"))

    def test_out_writes_the_table(self):
        out = self.proj / "table.md"
        result = self.run_mutate([ADD], "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(out.read_text().strip(), result.stdout.strip())


if __name__ == "__main__":
    unittest.main()
