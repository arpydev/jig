"""Tests for `jig status`: the same answers as drive.py and stage.py on the same runs, and nothing written."""
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jig_binary  # noqa: E402
import test_bench  # noqa: E402

bench = test_bench.bench
import bench_fixtures  # noqa: E402  (test_bench put scripts/ on the path)
CORE = os.path.dirname(HERE)
BINARY, setUpModule = jig_binary.BINARY, jig_binary.setUpModule
LEDGER = os.path.join(CORE, "skills", "grade-run", "scripts", "ledger.py")
SESSION = "status-session"
ACTIONS = {"start": "start", "fix agent needed": "fix", "ready to merge": "merge",
           "merger needed": "resolve-conflict", "running": "wait"}


def everything(*tops):
    """Every file and folder under each top, with its size and its modification and change times."""
    found = {}
    for top in tops:
        for folder, _, names in os.walk(top):
            for path in [folder, *(os.path.join(folder, n) for n in names)]:
                info = os.lstat(path)
                found[path] = (info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return found


def write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(value, f)


class Repo(unittest.TestCase):
    """A disposable repository, in a folder whose name has a space, holding the bench fixtures."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.join(os.path.realpath(tmp.name), "with space")
        self.root = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        bench.setup_repo(self.root)
        self.data = os.path.join(self.root, ".claude", "workflow-runs")
        self.runs = os.path.join(self.data, "runs")
        self.env = dict(bench.base_env(self.home), JIG_SESSION_ID=SESSION, JIG_BIN_DIR=jig_binary.FOLDER)

    def call(self, argv, cwd=None):
        return subprocess.run(argv, cwd=cwd or self.root, env=self.env, capture_output=True, text=True)

    def ok(self, argv, cwd=None):
        r = self.call(argv, cwd)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def text(self, run, cwd=None):
        return self.ok([BINARY, "status", run], cwd)

    def json(self, run, cwd=None):
        return json.loads(self.ok([BINARY, "status", run, "--json"], cwd))

    def refused(self, *args, code=1):
        r = self.call([BINARY, "status", *args])
        self.assertEqual((r.returncode, r.stdout), (code, ""), r.stderr)
        return r.stderr

    def drive(self, *args):
        return self.ok([sys.executable, bench.DRIVE, *args])

    def set_level(self, level):
        with open(os.path.join(self.data, "grades.md"), "w") as f:
            f.write(f"**Current autonomy level: {level}.**\n")

    def save(self, name, state):
        write_json(os.path.join(self.runs, name), state)

    def fixture(self, spec):
        with open(os.path.join(bench.FIXTURES, f"state-{spec}.json")) as f:
            return json.load(f)


class SpecRuns(Repo):
    def test_the_text_is_what_drive_status_prints(self):
        for spec in bench.SPECS:
            with self.subTest(spec=spec):
                self.assertEqual(self.text(spec), self.drive("status", spec))

    def test_tickets_to_start_stop_at_the_implementer_limit(self):
        state = self.fixture("benchdone")
        state["tickets"] = {str(n): {"title": "T", "status": "pending" if n else "running", "blockedBy": [],
                                     "touches": [f"area{n}"]} for n in range(9)}
        self.save("wide-state.json", state)
        started = re.findall(r"^start (\w+):", self.drive("next", "wide"), re.M)
        self.assertEqual(started, ["1", "2", "3", "4", "5"])
        self.assertEqual(self.json("wide")["next"], [{"action": "start", "ticket": t} for t in started]
                         + [{"action": "wait", "ticket": "0"}])

    def test_the_next_steps_are_the_ones_drive_next_and_brief_give(self):
        for spec in bench.SPECS:
            with self.subTest(spec=spec):
                printed = self.drive("next", spec)
                expected = [{"action": ACTIONS[what], "ticket": tid} for what, tid in
                            re.findall(rf"^({'|'.join(ACTIONS)}):? (\w+)", printed, re.M)]
                if "stage A over" in printed:
                    step = re.search(r" at (\S+) \(step", self.drive("brief", spec)).group(1)
                    expected.append({"action": "step", "step": step})
                self.assertTrue(expected)
                self.assertEqual(self.json(spec)["next"], expected)

    def test_ticket_states_and_blockers_match_the_run(self):
        for spec in ("bench10", "bench1000"):
            with self.subTest(spec=spec):
                tickets = self.fixture(spec)["tickets"]
                behind = re.findall(r"^blocked by a blocked ticket: (\w+)", self.drive("next", spec), re.M)
                shown = self.json(spec)["tickets"]
                self.assertEqual([(t["id"], t["status"], t["blockedBy"], t["blockedWhy"]) for t in shown],
                                 [(i, t["status"], t["blockedBy"], t.get("blockedWhy")) for i, t in tickets.items()])
                self.assertTrue(behind or spec == "bench10")
                self.assertEqual(sorted(t["id"] for t in shown if t["behindBlocked"]), sorted(behind))
                for t in shown:
                    self.assertEqual(t["waitingFor"],
                                     [b for b in t["blockedBy"] if tickets[b]["status"] != "merged"], t["id"])

    def test_outstanding_approvals_match_the_gates_at_each_level(self):
        state = self.fixture("benchreviewed")
        state["steps"].update(e2e={"state": "done"}, grade={"state": "done"})
        self.save("ready-state.json", state)
        cases = [("bench10", "merge", {"checkpoint": "merge", "ticket": "4"}),
                 ("ready", "pr-ready", {"checkpoint": "pr-ready"})]
        for level in (0, 1, 2):
            self.set_level(level)
            for spec, checkpoint, approval in cases:
                with self.subTest(level=level, spec=spec):
                    answer = self.drive("gate", spec, checkpoint, "--what", "x").strip()
                    self.assertEqual(self.json(spec)["approvals"], [approval] if answer == "wait" else [])

    def test_nothing_is_left_once_every_step_is_settled(self):
        state = self.fixture("benchdone")
        state["steps"] = {k: {"state": "done"} for k in state["steps"]}
        self.save("over-state.json", state)
        shown = self.json("over")
        self.assertEqual((shown["next"], shown["approvals"]), ([], []))

    def test_the_json_for_one_run(self):
        self.save("small-state.json", {
            "branch": "int", "worktree": "/w", "steps": {"explore": {"state": "skipped", "reason": "small"}},
            "tickets": {"1": {"title": "A", "status": "blocked", "blockedWhy": "needs a decision", "blockedBy": [],
                              "touches": [], "branch": None, "worktree": None},
                        "2": {"title": "B", "status": "pass", "blockedBy": [], "touches": [], "branch": "b2",
                              "worktree": "/w2"}},
            "notes": [{"kind": "open", "text": "one"}]})
        self.set_level(0)
        shown = self.json("small")
        steps = shown.pop("steps")
        self.assertEqual(steps[0], {"id": "explore", "label": "2: exploration subagent (optional)",
                                    "state": "skipped", "reason": "small"})
        self.assertEqual([s["id"] for s in steps], bench_fixtures.STEPS)
        self.assertEqual({(s["state"], s["reason"]) for s in steps[1:]}, {("pending", None)})
        self.assertEqual(shown, {
            "schemaVersion": 1, "run": "small", "kind": "spec", "branch": "int", "worktree": "/w", "autonomyLevel": 0,
            "tickets": [
                {"id": "1", "title": "A", "status": "blocked", "blockedBy": [], "waitingFor": [],
                 "behindBlocked": False, "blockedWhy": "needs a decision", "branch": None, "worktree": None},
                {"id": "2", "title": "B", "status": "pass", "blockedBy": [], "waitingFor": [],
                 "behindBlocked": False, "blockedWhy": None, "branch": "b2", "worktree": "/w2"}],
            "notes": [{"kind": "open", "text": "one"}],
            "approvals": [{"checkpoint": "merge", "ticket": "2"}],
            "next": [{"action": "merge", "ticket": "2"}],
            "records": {"agents": os.path.join(self.runs, "small-agents.md"),
                        "decisions": os.path.join(self.runs, "small-decisions.md"),
                        "frictionLog": os.path.join(self.runs, "small.md")}})


class ReadOnly(Repo):
    def test_no_file_folder_or_timestamp_changes(self):
        before = everything(self.root, self.home)
        for run in ("bench10", "benchdone", bench_fixtures.TICKET):
            for extra in ([], ["--json"]):
                self.ok([BINARY, "status", run, *extra])
        self.assertEqual(everything(self.root, self.home), before)

    def test_it_answers_while_another_command_holds_the_run_lock(self):
        with open(os.path.join(self.runs, "bench10-state.lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            r = subprocess.run([BINARY, "status", "bench10"], cwd=self.root, env=self.env, capture_output=True,
                               text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)


class Places(Repo):
    def link(self):
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        self.ok(["git", *identity, "commit", "-q", "--allow-empty", "-m", "x"])
        linked = os.path.join(self.tmp, "linked tree")
        self.ok(["git", "worktree", "add", "-q", "-b", "linked", linked])
        return linked

    def test_the_main_checkout_a_subfolder_and_a_linked_worktree_show_the_same_run(self):
        linked, expected = self.link(), self.text("bench10")
        inner = os.path.join(self.root, "a", "b")
        os.makedirs(inner)
        write_json(os.path.join(linked, ".claude", "workflow.json"), {"runData": "elsewhere"})
        for cwd in (inner, linked):
            with self.subTest(cwd=cwd):
                self.assertEqual(self.text("bench10", cwd), expected)

    def test_custom_run_data_from_the_neutral_settings_file(self):
        data = os.path.join(self.tmp, "my runs")
        shutil.move(self.data, data)
        shutil.rmtree(os.path.join(self.root, ".claude"))
        write_json(os.path.join(self.root, ".jig", "workflow.json"), dict(bench_fixtures.SETTINGS, runData=data))
        self.assertEqual(self.text("bench10", self.link()), self.drive("status", "bench10"))

    def test_two_settings_files_that_differ_stop_it(self):
        write_json(os.path.join(self.root, ".jig", "workflow.json"), {"runData": "elsewhere"})
        self.assertIn("two settings files that differ", self.refused("bench10"))


class Refusals(Repo):
    def test_a_missing_run(self):
        self.assertIn(f"no run nosuch in {self.runs}", self.refused("nosuch"))

    def test_a_name_that_is_not_a_run_name(self):
        for name in ("../bench10", "a b", ""):
            with self.subTest(name=name):
                self.assertIn("is not a run name", self.refused(name))

    def test_wrong_arguments_are_a_usage_error(self):
        for args in ([], ["a", "b"], ["a", "--jsn"], ["--spec"]):
            with self.subTest(args=args):
                self.assertIn("usage: jig status <run> [--json]", self.refused(*args, code=2))

    def test_a_newer_format_of_either_kind(self):
        for name, state in (("new-state.json", self.fixture("benchdone")),
                            ("new-implement.json", {"phase": "build", "sessions": []})):
            with self.subTest(name=name):
                self.save(name, dict(state, version=2))
                message = self.refused("new", "--json")
                self.assertIn("format 2", message)
                self.assertIn("up to format 1", message)
                self.save(name, dict(state, version=1))
                self.assertIn("Run new", self.text("new"))
                os.remove(os.path.join(self.runs, name))

    def test_a_malformed_run_names_the_file_and_the_problem(self):
        good = {"title": "A", "status": "pending", "blockedBy": []}
        spec = {"branch": "b", "worktree": "w", "steps": {}, "tickets": {"1": good}}
        cases = [("bad-state.json", [], "not a JSON object"),
                 ("bad-state.json", dict(spec, version="two"), "version"),
                 ("bad-state.json", dict(spec, tickets=None), "tickets"),
                 ("bad-state.json", dict(spec, steps=None), "steps"),
                 ("bad-state.json", dict(spec, tickets={"1": dict(good, status="odd")}), "ticket 1"),
                 ("bad-state.json", dict(spec, tickets={"1": {"status": "pending"}}), "ticket 1"),
                 ("bad-state.json", dict(spec, tickets={"1": dict(good, blockedBy=["9"])}), "ticket 1"),
                 ("bad-implement.json", {"phase": "lunch", "sessions": []}, "phase"),
                 ("bad-implement.json", {"phase": "build"}, "sessions")]
        for name, state, problem in cases:
            with self.subTest(state=state):
                path = os.path.join(self.runs, name)
                self.save(name, state)
                message = self.refused("bad")
                self.assertIn(path, message)
                self.assertIn(problem, message.replace(path, ""))
                os.remove(path)

    def test_a_truncated_file(self):
        with open(os.path.join(self.runs, "cut-state.json"), "w") as f:
            f.write('{"tickets": {')
        self.assertIn("is not valid JSON", self.refused("cut"))

    def test_a_name_that_two_runs_share(self):
        self.save("bench10-implement.json", {"phase": "build", "sessions": []})
        message = self.refused("bench10")
        self.assertIn("bench10-state.json", message)
        self.assertIn("bench10-implement.json", message)
        self.assertEqual(json.loads(self.ok([BINARY, "status", "bench10", "--spec", "--json"]))["kind"], "spec")

    def test_asking_for_the_spec_run_never_shows_a_ticket_run(self):
        self.save("7-implement.json", {"phase": "build", "sessions": []})
        self.assertIn(f"no run 7 in {self.runs}", self.refused("7", "--spec"))


if __name__ == "__main__":
    unittest.main()
