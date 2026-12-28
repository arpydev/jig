"""Tests for the commands that open a workflow (`jig spec`, `tickets`, `implement-spec`, `review`, `retro`) with a
fake host, from a terminal and from a running session, and for what stops them before anything starts."""
import os
import subprocess
import unittest

from fake_host import BINARY, CORE, SESSION_VARS, build, write
from workflow_project import Workflows

OPENED = {"tickets": (["42"], "to-tickets", ["tickets"]),
          "implement-spec": (["s9"], "implement-spec", ["build", "verify"]),
          "review": (["main", "42"], "review-change", ["review"]),
          "retro": (["7"], "retro", ["retro"])}
FRESH = "never review or grade in this conversation"
NO_YES = "Starting this isn't approval"


def setUpModule():
    build()


def after_the_marker(text):
    return text.rstrip("\n").split("\n", 1)[1]


class EitherEntryPoint(Workflows):
    def setUp(self):
        super().setUp()
        self.ticket_run()
        self.transcript()

    def test_each_command_gives_a_terminal_and_a_session_the_same_instructions(self):
        for command, (args, skill, steps) in OPENED.items():
            for host, variable in SESSION_VARS.items():
                if (command, host) == ("retro", "codex"):
                    continue
                with self.subTest(command=command, host=host):
                    before = len(self.calls())
                    code, shown = self.terminal(command, "--host", host, *args)
                    self.assertEqual((code, len(self.calls())), (0, before + 1), shown)
                    call = self.calls()[-1]
                    self.assertEqual((call["host"], call["cwd"]), (host, self.root))
                    joined = self.piped(command, *args, **{variable: "live"})
                    self.assertEqual((joined.returncode, len(self.calls())), (0, before + 1), joined.stderr)
                    self.assertEqual(after_the_marker(joined.stdout), after_the_marker(call["prompt"]))
                    self.follows(call["prompt"], skill, steps)
                    self.assertIn(args[-1], call["prompt"])

    def follows(self, prompt, skill, steps):
        self.assertIn(os.path.join(CORE, "skills", skill, "SKILL.md"), prompt)
        questions = os.path.join(self.home, "skills", "pack-questions", "SKILL.md")
        additions = [path for step in steps
                     for path in (questions, os.path.join(self.root, "docs", f"pack {step}.md"))]
        self.assertEqual([line[2:] for line in prompt.splitlines() if line.startswith("- ")], additions)
        self.assertIn(NO_YES, prompt)

    def test_work_that_reviews_or_grades_asks_for_fresh_agents(self):
        for command in ("implement-spec", "review", "retro"):
            shown = self.piped(command, *OPENED[command][0], CLAUDE_CODE_SESSION_ID="live").stdout
            self.assertIn(FRESH, shown, command)

    def test_a_run_command_opens_in_the_main_checkout_from_any_worktree(self):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
                       cwd=self.root, check=True)
        linked = os.path.join(self.tmp, "linked")
        subprocess.run(["git", "worktree", "add", "-q", linked], cwd=self.root, check=True, capture_output=True)
        for command, folder in (("implement-spec", self.root), ("retro", self.root), ("review", linked)):
            shown = self.piped(command, *OPENED[command][0], cwd=linked, CLAUDE_CODE_SESSION_ID="live").stdout
            self.assertIn(f"\nWorktree: {folder}\n", shown, command)

    def test_a_closed_session_says_how_to_reopen_it(self):
        for command, again in (("tickets", "jig tickets --resume {}"), ("review", "jig review --resume {}"),
                               ("implement-spec", "jig resume s9")):
            code, shown = self.terminal(command, "--host", "claude", *OPENED[command][0])
            record = next(r for r in self.records() if r["role"] == command)
            self.assertEqual((code, record["status"]), (0, "ended"))
            self.assertIn(again.format(record["id"]), shown)
        tickets = next(r for r in self.records() if r["role"] == "tickets")
        self.assertEqual(self.terminal("tickets", "--resume", tickets["id"])[0], 0)
        self.assertEqual(self.calls()[-1]["args"], ["--resume", tickets["session"]])

    def test_a_launch_is_reopened_only_by_its_own_command(self):
        launch = self.grill()["id"]
        code, shown = self.terminal("tickets", "--resume", launch)
        self.assertEqual((code, len(self.calls())), (1, 1))
        self.assertIn(f"jig grill --resume {launch}", shown)

    def test_wrong_usage_starts_nothing(self):
        for args in (["tickets"], ["tickets", " "], ["tickets", "1", "2"], ["tickets", "1", "--resume", "x"],
                     ["review"], ["review", "a", "b", "c"], ["review", "a", ""], ["retro"], ["retro", "7", "8"],
                     ["implement-spec"], ["implement-spec", "--resume", "x"], ["spec", "a", "b"], ["resume"],
                     ["resume", "a", "b"], ["gate"], ["gate", "a", "b"]):
            with self.subTest(args=args):
                code, shown = self.terminal(*args)
                self.assertEqual(code, 2, shown)
                self.assertIn(f"usage: jig {args[0]} ", shown)
        self.assertEqual((self.calls(), self.records()), ([], []))

    def test_help_lists_each_command_once(self):
        shown = subprocess.run([BINARY, "--help"], capture_output=True, text=True, check=True).stdout
        names = [line.split()[1] for line in shown.splitlines() if line.startswith("  jig ")]
        for name in ("next", "checks", "resume", "gate", "spec", "tickets", "implement", "implement-spec", "review", "retro"):
            self.assertEqual(names.count(name), 1, name)


class Spec(Workflows):
    def reopened(self, record, host="claude"):
        call = self.calls()[-1]
        flag = {"claude": "--resume", "codex": "resume"}[host]
        self.assertEqual(call["args"], [flag, record["session"], "--", call["prompt"]])
        return call["prompt"]

    def test_it_reopens_the_latest_grill_and_says_which_first(self):
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                self.grill("older idea", host, started=2000)
                latest = self.grill("newer idea\nwith more", host, started=3000)
                self.grill("oldest idea", host, started=1000)
                code, shown = self.terminal("spec", "--host", host)
                self.assertEqual(code, 0, shown)
                prompt = self.reopened(latest, host)
                self.assertIn(os.path.join(CORE, "skills", "to-spec", "SKILL.md"), prompt)
                self.assertIn(os.path.join(self.root, "docs", "pack spec.md"), prompt)
                self.assertIn(NO_YES, prompt)
                self.assertLess(shown.index(f"{latest['id']} on {host}"), shown.index("Reopening session"))
                self.assertIn("newer idea", shown)
                self.assertNotIn("with more", shown)

    def test_another_grill_can_be_named(self):
        named = self.grill("older", started=1000)
        self.grill("newer", started=2000)
        self.assertEqual(self.terminal("spec", named["id"])[0], 0)
        self.reopened(named)

    def test_a_grill_in_a_running_session_is_written_up_there(self):
        self.grill("elsewhere", started=99999999999)
        for host, variable in SESSION_VARS.items():
            with self.subTest(host=host):
                before = len(self.calls())
                self.assertEqual(self.piped("grill", "here", **{variable: f"live-{host}"}).returncode, 0)
                r = self.piped("spec", **{variable: f"live-{host}"})
                self.assertEqual((r.returncode, len(self.calls())), (0, before), r.stderr)
                self.assertIn(os.path.join(CORE, "skills", "to-spec", "SKILL.md"), r.stdout)
                self.assertIn("this conversation", r.stderr)

    def test_a_running_session_is_told_about_a_later_grill_it_does_not_hold(self):
        other = self.grill("elsewhere")
        r = self.piped("spec", CLAUDE_CODE_SESSION_ID="live")
        self.assertEqual(r.returncode, 0)
        self.assertIn(f"jig spec {other['id']}", r.stderr)
        named = self.piped("spec", other["id"], CLAUDE_CODE_SESSION_ID="live")
        self.assertEqual((named.returncode, named.stdout), (1, ""))
        self.assertIn("terminal", named.stderr)
        self.assertEqual(self.piped("spec", other["id"], CLAUDE_CODE_SESSION_ID=other["session"]).returncode, 0)

    def test_a_spec_begun_in_a_session_carries_on_from_a_terminal(self):
        self.piped("spec", CLAUDE_CODE_SESSION_ID="01a29e4c-0000-7000-8000-000000000009")
        [record] = self.records()
        self.assertEqual(self.terminal("spec")[0], 0)
        self.reopened(record)

    def test_with_no_grill_a_missing_one_or_one_still_running_it_stops(self):
        code, shown = self.terminal("spec")
        self.assertEqual((code, self.calls()), (1, []))
        self.assertIn("jig grill", shown)
        self.assertIn("no launch", self.terminal("spec", "0000")[1])
        self.terminal("tickets", "--host", "claude", "42")
        [tickets] = self.records()
        self.assertIn("jig tickets --resume", self.terminal("spec", tickets["id"])[1])
        self.assertEqual(self.terminal("spec")[0], 1)
        self.assertEqual(len(self.calls()), 1)
        os.remove(os.path.join(self.data, "launches", tickets["id"] + ".json"))
        os.remove(self.log)
        self.kill_jig(self.open_terminal("grill", "--host", "claude", "x", FAKE_HANG="1")[0], also_host=False)
        code, shown = self.terminal("spec")
        self.assertEqual((code, len(self.calls())), (1, 1))
        self.assertIn("still running", shown)

    def test_a_grill_that_failed_to_save_a_session_is_not_the_latest(self):
        good = self.grill("good", "codex", started=1000)
        self.terminal("grill", "--host", "codex", "bad", FAKE_UNSAVED="1", FAKE_EXIT="1")
        self.assertEqual(self.terminal("spec")[0], 0)
        self.reopened(good, "codex")


class MissingPieces(Workflows):
    def every_command(self):
        self.ticket_run()
        self.transcript()
        return {name: args for name, (args, _, _) in OPENED.items()} | {"resume": ["7"], "spec": []}

    def test_a_host_jig_does_not_support_starts_nothing(self):
        for command, args in self.every_command().items():
            with self.subTest(command=command):
                code, shown = self.terminal(command, "--host", "other", *args)
                self.assertEqual(code, 1, shown)
                self.assertIn("'other' is not a host", shown)
        self.nothing_started()

    def test_a_missing_skill_starts_nothing(self):
        for command, args in self.every_command().items():
            if command == "spec":
                args = [self.grill()["id"]]
            skill = {"spec": "to-spec", "resume": "implement"}.get(command) or OPENED[command][1]
            path = os.path.join(self.home, "skills", skill)
            os.rename(path, path + ".away")
            with self.subTest(command=command):
                before = len(self.calls())
                code, shown = self.terminal(command, *args)
                self.assertEqual((code, len(self.calls())), (1, before), shown)
                self.assertIn(f"skill not installed: {skill}", shown)
            os.rename(path + ".away", path)

    def test_without_the_agent_that_reviews_and_grades_neither_starts(self):
        self.every_command()
        os.remove(self.agent)
        for command in ("review", "retro", "implement-spec"):
            code, shown = self.terminal(command, "--host", "claude", *OPENED[command][0])
            self.assertEqual(code, 1, shown)
            self.assertIn("agent not installed: worker", shown)
        self.save_settings(workerAgent="ours")
        self.assertIn("agent not installed: ours", self.terminal("review", "--host", "claude", "main")[1])
        self.nothing_started()
        write(os.path.join(self.root, ".claude", "agents", "ours.md"), "ours\n")
        self.assertEqual(self.terminal("review", "--host", "claude", "main")[0], 0)

    def test_a_retro_without_its_transcripts_starts_no_grading(self):
        self.ticket_run(sessions=("s1", "s2"))
        self.transcript("s1")
        for text, said in ((None, "s2, found 0"), ("", "s2.jsonl: empty file")):
            if text is not None:
                self.transcript("s2", text)
            for shown in (self.terminal("retro", "--host", "claude", "7")[1],
                          self.piped("retro", "7", CLAUDE_CODE_SESSION_ID="live").stderr):
                self.assertIn("can't be graded", shown)
                self.assertIn(said, shown)
        self.nothing_started()
        self.assertEqual(self.records(), [])
        self.transcript("s2")
        self.assertEqual(self.terminal("retro", "--host", "claude", "7")[0], 0)

    def test_codex_never_opens_the_retro_of_a_ticket(self):
        self.ticket_run(owner={"host": "claude"})
        self.transcript()
        answers = [self.terminal(command, "--host", "codex", "7") for command in ("retro", "implement")]
        joined = self.piped("retro", "7", CODEX_THREAD_ID="live")
        answers.append((joined.returncode, joined.stdout + joined.stderr))
        self.assertEqual(answers, [answers[0]] * 3)
        self.assertEqual(answers[0][0], 1)
        self.assertIn("Codex doesn't run the review phase or later", answers[0][1])
        self.assertIn("jig implement --host claude 7", answers[0][1])
        self.nothing_started()
        self.assertEqual(self.records(), [])
        code, shown = self.terminal("retro", "7")
        self.assertEqual((code, [call["host"] for call in self.calls()]), (0, ["claude"]), shown)
        self.spec_run(done=("grade",))
        self.assertEqual(self.terminal("retro", "--host", "codex", "s9")[0], 0)

    def test_a_retro_out_of_turn_names_what_comes_first(self):
        self.ticket_run("5", phase="review")
        self.ticket_run("6", finished="2026-12-01")
        self.spec_run("s1", done=("explore", "tickets", "review", "e2e"))
        self.spec_run("s2", done=("grade", "retro"))
        for run, said in (("5", "jig resume 5"), ("6", "finished"), ("s1", "jig resume s1"), ("s2", "already done"),
                          ("nope", "no run nope")):
            code, shown = self.terminal("retro", "--host", "claude", run)
            self.assertEqual(code, 1, shown)
            self.assertIn(said, shown)
        self.nothing_started()
        self.spec_run("s3", done=("grade",))
        self.assertEqual(self.terminal("retro", "--host", "claude", "s3")[0], 0)

    def test_implement_spec_refuses_a_single_ticket_run_and_a_bad_name(self):
        self.ticket_run()
        for run, said in (("7", "single-ticket run"), ("../7", "not a run name")):
            code, shown = self.terminal("implement-spec", "--host", "claude", run)
            self.assertEqual(code, 1)
            self.assertIn(said, shown)
        self.nothing_started()


class Gate(Workflows):
    def gate(self, run):
        r = self.piped("gate", run)
        self.assertEqual(r.stderr, "")
        return r.returncode, r.stdout

    def files(self):
        out = {}
        for folder, _, names in os.walk(self.data):
            for name in names:
                with open(os.path.join(folder, name)) as f:
                    out[name] = f.read()
        return out

    def test_a_ticket_run_waits_only_while_its_checkpoint_does(self):
        waiting = {"phase": "build", "status": "waiting", "extra": 1}
        self.ticket_run("1", phase="plan", checkpoint=waiting)
        self.ticket_run("2", phase="plan", checkpoint=dict(waiting, status="approved"))
        self.ticket_run("3", phase="plan")
        before = self.files()
        code, shown = self.gate("1")
        self.assertEqual(code, 3)
        self.assertRegex(shown, r"^Waiting: .*build phase.*developer's yes")
        for run in ("2", "3"):
            self.assertEqual(self.gate(run), (0, f"Nothing waits for the developer in run {run}.\n"))
        self.assertEqual(self.files(), before)

    def test_a_spec_run_waits_for_the_merges_and_the_pr_its_level_does_not_allow(self):
        done = ("explore", "tickets", "review", "e2e", "grade")
        merged = {"title": "One", "status": "merged", "blockedBy": []}
        passed = dict(merged, title="Two", status="pass", branch="two")
        for args in (["commit", "-q", "--allow-empty", "-m", "x"], ["branch", "two"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.root, check=True)
        tip = subprocess.check_output(["git", "rev-parse", "two"], cwd=self.root, text=True).strip()
        self.spec_run("s1", tickets={"1": merged, "2": passed})
        self.spec_run("s2", tickets={"1": merged, "2": dict(passed, approval={"commit": tip, "given": True})})
        self.spec_run("s3", tickets={"1": merged}, done=done)
        self.spec_run("s4")
        self.assertEqual(self.gate("s1"), (3, "Waiting: the developer's yes to merge ticket 2.\n"))
        self.assertEqual(self.gate("s2")[0], 0)
        self.assertEqual(self.gate("s3"), (3, "Waiting: the developer's yes to mark the PR ready.\n"))
        self.assertEqual(self.gate("s4")[0], 0)
        write(os.path.join(self.data, "grades.md"), "**Current autonomy level: 1.**\n")
        self.assertEqual((self.gate("s1")[0], self.gate("s3")[0]), (0, 3))

    def test_a_checkpoint_it_cannot_read_is_never_reported_as_clear(self):
        for n, checkpoint in enumerate(({"phase": "build", "status": "maybe"}, {"phase": "lunch", "status": "waiting"},
                                        {"status": "waiting"}, "waiting")):
            self.ticket_run(str(n), checkpoint=checkpoint)
            r = self.piped("gate", str(n))
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertIn("checkpoint", r.stderr)
        self.assertEqual(self.piped("gate", "nope").returncode, 1)


if __name__ == "__main__":
    unittest.main()
