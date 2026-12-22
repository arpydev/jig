"""Tests for `jig check`: the same suite against a Python and a Node pack, every way a check can fail to answer,
and which checks may run at all."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from test_resolve import SETTINGS_PY
from test_setup_workflow import GOOD as GOOD_SETTINGS

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
BINARY = os.path.join(CORE, "target", "debug", "jig")
PACKS = os.path.join(HERE, "fixtures", "pack-checks")
HELPER = os.path.join(CORE, "scripts", "pack_check.py")
PASS, FAIL, USAGE, NEEDS_DEVELOPER, NO_ANSWER = 0, 1, 2, 3, 4


def setUpModule():
    if not shutil.which("cargo"):
        raise unittest.SkipTest("cargo not installed")
    subprocess.run(["cargo", "build", "-q", "--manifest-path", os.path.join(CORE, "Cargo.toml")], check=True)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def running(pid):
    """False once the process is gone, or is only waiting to be reaped."""
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


class Project(unittest.TestCase):
    """A repository and a Claude home with a pack in it, all under paths with a space."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pack checks ")
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.repo = os.path.join(self.tmp, "the repo")
        self.home = os.path.join(self.tmp, "claude home")
        self.log = os.path.join(self.tmp, "overrides.jsonl")
        os.makedirs(self.home)
        subprocess.run(["git", "init", "-q", self.repo], check=True)

    def install(self, *packs):
        write(os.path.join(self.home, "workflow-packs"), "".join(p + "\n" for p in packs))

    def enable(self, *names):
        write(os.path.join(self.repo, ".claude", "workflow.json"), json.dumps({"packChecks": list(names)}))

    def copy_pack(self, name):
        pack = os.path.join(self.tmp, f"{name} pack")
        shutil.copytree(os.path.join(PACKS, name), pack)
        if name == "python":
            shutil.copy(HELPER, os.path.join(pack, "checks"))
        return pack

    def make_pack(self, checks, name="made pack"):
        pack = os.path.join(self.tmp, name)
        write(os.path.join(pack, "pack.json"), json.dumps({"checks": checks}))
        return pack

    def jig(self, *args, cwd=None, **env):
        env = dict(os.environ, CLAUDE_HOME=self.home, JIG_OVERRIDES_LOG=self.log, PYTHONDONTWRITEBYTECODE="1", **env)
        return subprocess.run([BINARY, "check", *args], cwd=cwd or self.repo, env=env, capture_output=True, text=True,
                              timeout=50)

    def assert_no_answer(self, done, *parts):
        self.assertEqual((done.returncode, done.stdout), (NO_ANSWER, ""), done.stderr)
        for part in parts:
            self.assertIn(part, done.stderr)


class Conformance:
    """What every example must do, whatever its language."""

    def setUp(self):
        super().setUp()
        self.pack = self.copy_pack(self.example)
        self.install(self.pack)
        self.enable("migrations")

    def migration(self, name, text="CREATE TABLE a (id int);\n", root=None):
        write(os.path.join(root or self.repo, "migrations", name), text)

    def ask(self, request):
        with open(os.path.join(self.pack, "pack.json"), encoding="utf-8") as f:
            command = json.load(f)["checks"]["migrations"]["command"]
        return subprocess.run([a.replace("{pack}", self.pack) for a in command], input=request, cwd=self.repo,
                              capture_output=True, text=True)

    def test_pass(self):
        self.migration("001_first.sql")
        done = self.jig("migrations")
        self.assertEqual((done.returncode, done.stdout, done.stderr),
                         (PASS, "migrations: pass: 1 migration, none drops anything\n", ""))

    def test_fail_lists_each_problem(self):
        self.migration("001_first.sql")
        self.migration("second.sql")
        self.migration("third.sql")
        done = self.jig("migrations")
        self.assertEqual((done.returncode, done.stdout, done.stderr),
                         (FAIL, "", "migrations: fail: 2 migrations have no number\n- second.sql\n- third.sql\n"))

    def test_needs_developer(self):
        self.migration("001_é.sql", "drop table a;\n")
        done = self.jig("migrations")
        self.assertEqual((done.returncode, done.stdout, done.stderr),
                         (NEEDS_DEVELOPER, "", "migrations: needs developer: 1 migration drops something\n- 001_é.sql\n"))

    def test_it_runs_at_the_top_of_the_worktree_it_was_asked_from(self):
        write(os.path.join(self.repo, "a"), "")
        git = ["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run([*git, "add", "a"], check=True)
        subprocess.run([*git, "commit", "-qm", "a"], check=True)
        linked = os.path.join(self.tmp, "a worktree")
        subprocess.run([*git, "worktree", "add", "-q", "-b", "linked", linked], check=True)
        self.migration("unnumbered.sql", root=linked)
        inside = os.path.join(linked, "deep", "er")
        os.makedirs(inside)
        self.assertEqual(self.jig("migrations", cwd=inside).returncode, FAIL)
        self.assertEqual(self.jig("migrations").returncode, PASS)

    def test_the_example_refuses_a_request_it_cannot_read(self):
        for request in ('{"version": 2, "check": "migrations"}', '{"check": "migrations"}', "[]", "not json"):
            with self.subTest(request=request):
                done = self.ask(request)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")
                self.assertTrue(done.stderr.strip())


class PythonExample(Conformance, Project):
    example = "python"


@unittest.skipUnless(shutil.which("node"), "node not installed")
class NodeExample(Conformance, Project):
    example = "node"


class Broken(Project):
    """A check that doesn't answer properly is never a pass, and says what went wrong."""

    def setUp(self):
        super().setUp()
        self.pack = self.copy_pack("broken")
        self.install(self.pack)

    def run_mode(self, mode):
        self.enable(mode)
        return self.jig(mode)

    def test_answers_outside_the_contract(self):
        expected = {
            "empty": "not valid JSON",
            "malformed": "not valid JSON",
            "two-answers": "not valid JSON",
            "not-an-object": "not a JSON object",
            "newer-version": "version 2",
            "no-version": "no version",
            "unknown-result": '"approved"',
            "no-result": "`result`",
            "no-summary": "`summary`",
            "blank-summary": "`summary`",
            "two-line-summary": "`summary`",
            "details-not-a-list": "`details`",
            "detail-with-escape": "`details`",
            "unknown-field": "`detail`",
        }
        for mode, part in expected.items():
            with self.subTest(mode=mode):
                self.assert_no_answer(self.run_mode(mode), f"{mode}: not passed: ", part)

    def say(self, text):
        self.install(self.make_pack({"says": {"command": ["printf", "%s", text]}}))
        return self.run_mode("says")

    def test_a_field_given_twice_is_refused_however_it_is_written(self):
        for again in ('"result": "pass"', '"res\\u0075lt": "pass"'):
            with self.subTest(again=again):
                self.assert_no_answer(self.say('{"version": 1, "result": "fail", "summary": "a", %s}' % again), "field twice")

    def test_punctuation_inside_the_text_is_not_a_second_field(self):
        summary = 'a "b: c" {d: [1]} \\'
        done = self.say(json.dumps({"version": 1, "result": "pass", "summary": summary, "details": ["d: e", '"f":']}))
        self.assertEqual((done.returncode, done.stdout), (PASS, f'says: pass: {summary}\n- d: e\n- "f":\n'))

    def test_a_pass_from_a_check_that_then_failed_does_not_count(self):
        self.assert_no_answer(self.run_mode("exit-3-after-pass"), "exited with code 3")
        self.assert_no_answer(self.run_mode("killed-after-pass"), "stopped by signal 9")

    def test_output_up_to_64_kb_is_read_and_more_is_refused_at_once(self):
        self.assertEqual(self.run_mode("exactly-64-kb").returncode, PASS)
        self.assert_no_answer(self.run_mode("one-byte-over"), "more than 64 KB")
        started = time.monotonic()
        self.assert_no_answer(self.run_mode("endless-output"), "more than 64 KB")
        self.assertLess(time.monotonic() - started, 15)

    def test_a_timeout_stops_the_check_and_its_children(self):
        for mode in ("hangs-with-child", "leaves-child-holding-output"):
            with self.subTest(mode=mode):
                started = time.monotonic()
                self.assert_no_answer(self.run_mode(mode), "timed out after 2 seconds")
                self.assertLess(time.monotonic() - started, 15)
                with open(os.path.join(self.repo, "child.pid")) as f:
                    child = int(f.read())
                deadline = time.monotonic() + 5
                while running(child) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(running(child), "the check's child process outlived it")

    def test_a_child_that_escapes_the_check_cannot_hang_the_command(self):
        started = time.monotonic()
        self.assert_no_answer(self.run_mode("child-escapes"), "timed out", "may still be running")
        self.assertLess(time.monotonic() - started, 15)
        with open(os.path.join(self.repo, "child.pid")) as f:
            os.kill(int(f.read()), signal.SIGKILL)

    def test_a_check_that_closed_its_output_still_has_to_exit_in_time(self):
        self.assert_no_answer(self.run_mode("closes-output-then-hangs"), "timed out")

    def test_a_missing_interpreter_is_named(self):
        self.assert_no_answer(self.run_mode("missing-interpreter"), "no-such-interpreter", "not found")

    def test_a_program_that_cannot_run_is_named(self):
        self.install(self.make_pack({"data": {"command": ["{pack}/pack.json"]}}))
        self.assert_no_answer(self.run_mode("data"), "can't start", "pack.json")

    def test_diagnostics_are_shown_whatever_the_result_and_cut_to_the_end(self):
        done = self.run_mode("noisy-pass")
        self.assertEqual(done.returncode, PASS)
        self.assertIn("noisy-pass: pass: fine\n", done.stdout)
        self.assertTrue(done.stdout.endswith("the last line\n"))
        self.assertLess(len(done.stdout), 5000)
        self.assert_no_answer(self.run_mode("crashes"), "Diagnostics:", "ValueError: boom")

    def test_diagnostics_cannot_send_terminal_codes(self):
        done = self.run_mode("coloured-diagnostics")
        self.assertIn("red\n", done.stdout)
        self.assertNotIn("\x1b", done.stdout)

    def test_the_request_is_the_version_and_the_check_name(self):
        self.enable("shows-request")
        done = self.jig("shows-request")
        self.assertEqual(json.loads(done.stdout.split("pass: ", 1)[1]), {"version": 1, "check": "shows-request"})


class WhichChecksRun(Project):
    """Only a check that an installed pack supplies and the project lists."""

    def marker(self, *extra):
        """A command that leaves a file behind, so a test can prove it never ran."""
        return [sys.executable, "{pack}/ran.py", *extra]

    def marked_pack(self, name="made pack", **fields):
        pack = self.make_pack({"mark": {"command": self.marker(), **fields}}, name)
        answer = json.dumps({"version": 1, "result": "pass", "summary": "ran"})
        write(os.path.join(pack, "ran.py"), f"import sys\nopen('ran', 'w').close()\nprint({answer!r}, *sys.argv[1:])\n")
        return pack

    def assert_refused(self, *parts, name="mark"):
        self.assert_no_answer(self.jig(name), *parts)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "ran")), "the check ran")

    def test_it_runs_when_installed_and_listed(self):
        self.install(self.marked_pack())
        self.enable("mark")
        self.assertEqual(self.jig("mark").stdout, "mark: pass: ran\n")
        self.assertTrue(os.path.exists(os.path.join(self.repo, "ran")))

    def test_a_check_the_project_does_not_list_is_refused(self):
        self.install(self.marked_pack())
        for listed in ([], ["other"]):
            self.enable(*listed)
            self.assert_refused("packChecks")
        write(os.path.join(self.repo, ".claude", "workflow.json"), "{}")
        self.assert_refused("packChecks")
        write(os.path.join(self.repo, ".claude", "workflow.json"), '{"packChecks": "mark"}')
        self.assert_refused("packChecks")

    def test_a_pack_that_is_not_installed_is_refused(self):
        self.marked_pack()
        self.enable("mark")
        self.assert_refused("no installed pack")
        self.install(os.path.join(self.tmp, "moved away"))
        self.assert_refused("no installed pack")
        self.install("../made pack")
        self.assert_refused("no installed pack")

    def test_two_packs_with_the_same_check_are_refused(self):
        self.install(self.marked_pack("one"), self.marked_pack("two"))
        self.enable("mark")
        self.assert_refused("one", "two")

    def test_a_definition_that_is_not_right_is_refused(self):
        self.enable("mark")
        for fields, part in [({"command": []}, "command"), ({"command": "echo hi"}, "command"),
                             ({"command": ["python3", 3]}, "command"), ({"command": ["./ran.py"]}, "{pack}"),
                             ({"command": ["checks/ran.py"]}, "{pack}"), ({"timeout": 5}, "`timeout`"),
                             ({"timeoutSeconds": 0}, "timeoutSeconds"), ({"timeoutSeconds": "5"}, "timeoutSeconds"),
                             ({"timeoutSeconds": 3601}, "timeoutSeconds"), ({"timeoutSeconds": 1.5}, "timeoutSeconds")]:
            with self.subTest(fields=fields):
                self.install(self.marked_pack(**fields))
                self.assert_refused("pack.json", part)

    def test_an_unreadable_pack_json_is_refused_and_named(self):
        pack = self.marked_pack()
        self.install(pack)
        self.enable("mark")
        for text in ("{", "[]", '{"checks": []}'):
            with self.subTest(text=text):
                write(os.path.join(pack, "pack.json"), text)
                self.assert_refused(os.path.join(pack, "pack.json"))

    def test_arguments_reach_the_check_as_they_are(self):
        pack = self.copy_pack("broken")
        arguments = ["$HOME", "a b", "; touch ran", "*", ""]
        write(os.path.join(pack, "pack.json"), json.dumps({"checks": {"mark": {
            "command": ["python3", "{pack}/broken.py", "shows-arguments", *arguments]}}}))
        self.install(pack)
        self.enable("mark")
        done = self.jig("mark")
        self.assertEqual(json.loads(done.stdout.split("pass: ", 1)[1]), arguments)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "ran")))

    def test_a_pack_without_checks_keeps_working_beside_one_with(self):
        ordinary = os.path.join(HERE, "fixtures", "pack")
        bare = os.path.join(self.tmp, "bare pack")
        os.makedirs(bare)
        self.install(ordinary, bare, self.marked_pack())
        self.enable("mark", "other")
        self.assertEqual(self.jig("mark").returncode, PASS)
        self.assert_no_answer(self.jig("other"), "no installed pack")

    def test_install_sh_makes_a_packs_checks_available(self):
        user = os.path.join(self.tmp, "user")
        home = os.path.join(user, ".claude")
        os.makedirs(user)
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_HOME"}
        env["HOME"] = user
        subprocess.run([os.path.join(CORE, "install.sh"), "--owner", "no", "--pack", self.copy_pack("python")],
                       env=env, check=True, capture_output=True)
        self.assertTrue(os.path.exists(os.path.join(home, "workflow-packs")))
        self.enable("migrations")
        done = subprocess.run([BINARY, "check", "migrations"], cwd=self.repo, env=env, capture_output=True, text=True)
        self.assertEqual(done.stdout, "migrations: pass: 0 migrations, none drops anything\n", done.stderr)

    def test_wrong_usage(self):
        for args in ([], ["a", "b"], ["--all"], [""]):
            with self.subTest(args=args):
                done = self.jig(*args)
                self.assertEqual((done.returncode, done.stderr), (USAGE, "usage: jig check <name>\n"))


class Setting(unittest.TestCase):
    def test_the_settings_check_wants_a_list_of_check_names(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q", root], check=True)
            path = os.path.join(root, ".jig", "workflow.json")
            os.makedirs(os.path.dirname(path))
            for value, good in (("changelog", False), ([1], False), ([" "], False), (None, False), ({"changelog": 1}, False),
                                (["changelog"], True), ([], True)):
                with self.subTest(value=value):
                    with open(path, "w") as f:
                        json.dump(dict(GOOD_SETTINGS, packChecks=value), f)
                    r = subprocess.run([sys.executable, SETTINGS_PY, "check", "--repo", root], capture_output=True, text=True)
                    self.assertEqual((r.returncode, "packChecks must be" in r.stdout), (0, False) if good else (1, True))


if __name__ == "__main__":
    unittest.main()
