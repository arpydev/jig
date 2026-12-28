"""Tests for `jig implement`: one ticket from grill to retro with a fake host, a local remote and made-up reviews, from
a terminal and from a running session; what waits for the developer; and what stops it.

test_implement_recovery.py covers interruptions."""
import json
import os
import subprocess
import unittest
from pathlib import Path

from fake_host import BINARY, CORE, build, write
from ticket_project import LIVE, Tickets, hook

FRESH = "never review or grade in this conversation"
STAGES = ("opus", "sonnet", "sonnet", "opus", "sonnet", "opus")


def setUpModule():
    build()


class WholeTicket(Tickets):
    def finished_once(self):
        state = self.state()
        self.assertEqual((state["phase"], bool(state.get("finished"))), ("retro", True))
        self.assertEqual(self.git("rev-parse", "claude/7"), self.git("--git-dir", self.remote, "rev-parse", "claude/7"))
        self.assertEqual([(pr["head"], pr["title"]) for pr in self.pull_requests()], [("claude/7", "Greet by name")])
        with open(self.run_file("7-grade.md")) as f:
            graded = f.read()
        for session in state["sessions"]:
            self.assertIn(session, graded)
        self.assertEqual({r["status"] for r in self.records() if r["mode"] != "interactive" or r["session"] != LIVE}
                         - {"joined"}, {"ended"})

    def test_from_a_terminal_each_stage_is_a_conversation_jig_opens_and_closes(self):
        code, shown = self.terminal("implement", "--host", "claude", "7")
        self.assertEqual(code, 0, shown)
        self.assertIn("Run 7 is finished", shown)
        self.finished_once()
        calls = self.calls()
        sessions = [call["session"] for call in calls]
        self.assertEqual(len(set(sessions)), len(STAGES), "each stage, the second review included, is a fresh session")
        self.assertEqual(self.state()["sessions"], sessions)
        self.assertEqual([self.flag(call, "--model") for call in calls], list(STAGES))
        self.assertEqual({call["host"] for call in calls}, {"claude"})
        self.assertEqual(self.closed(), sessions)
        self.assertEqual([call["cwd"] for call in calls], [self.root, self.root, *[self.tree] * 4])
        for call in calls:
            self.assertEqual([word for word in call["args"] if word in ("-p", "--permission-mode")], [])
            self.assertIn(FRESH, call["prompt"])
            self.assertIn(os.path.join(CORE, "skills", "implement", "SKILL.md"), call["prompt"])

    def test_a_stage_jig_opened_that_frees_gets_exactly_one_successor(self):
        code, shown = self.terminal("implement", "--host", "claude", "7", FAKE_FREE="verify")
        self.assertEqual(code, 0, shown)
        self.finished_once()
        [freed] = self.state()["freed"]
        sessions = [call["session"] for call in self.calls()]
        self.assertEqual((len(set(sessions)), self.closed()), (len(STAGES) + 1, sessions))
        self.assertEqual(sessions.index(freed), 2, "the deploy and verify stage is the third")
        with open(self.env["FAKE_LOG"] + ".guard") as f:
            answered = [json.loads(line)[1] for line in f]
        self.assertEqual(answered, ["deny", "deny"], "while `jig` had it open, the freed session opens nothing")

    def test_from_a_session_the_later_stages_run_in_the_background(self):
        told = self.ready_to_go_out()
        self.assertEqual(self.run_as_told(told), ["git", "gh"])
        told = self.says("7", "--approved", "retro")
        self.assertIn("I propose no changes", told)
        self.assertIn("Run 7 is finished", self.says("7", "--say", "finish the run"))
        self.finished_once()
        self.assertEqual(self.state()["sessions"][0], LIVE)
        sessions = list(dict.fromkeys(call["session"] for call in self.calls()))
        self.assertEqual(self.state()["sessions"][1:], sessions)
        self.assertEqual(len(sessions), len(STAGES) - 1)

    def test_an_open_pr_needs_its_description_updated_before_retro(self):
        self.run_as_told(self.ready_to_go_out())
        Path(self.run_file("7-review.md")).write_text(
            "## Spec\n\n### Findings\n\nS1 [criterion 1] Old names are skipped.\n"
            "\n## Correctness\n\n### Findings\n\nNo findings\n"
        )
        Path(self.run_file("7-triage.md")).write_text("| S1 | left | Old names are tracked in a follow-up. |\n")
        result = self.piped("triage", "7", cwd=self.tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        told = self.says("7")
        self.assertIn("gh pr edit 1 --body-file", told)
        self.assertIn("update its description", self.says("7", "--approved", "retro", code=1))
        self.assertEqual(self.state()["phase"], "review")
        self.assertEqual(self.run_as_told(told), ["gh"])
        self.assertIn("Old names are tracked in a follow-up.", self.pull_requests()[0]["body"])
        self.assertNotIn("gh pr edit", self.says("7"))
        Path(self.run_file("7-triage.md")).write_text("| S1 | fixed | Fixed before merging. |\n")
        result = self.piped("triage", "7", cwd=self.tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        told = self.says("7")
        self.assertIn("gh pr edit 1 --body-file", told)
        self.assertIn("update its description", self.says("7", "--approved", "retro", code=1))
        self.assertEqual(self.run_as_told(told), ["gh"])
        self.assertNotIn("Old names are tracked", self.pull_requests()[0]["body"])
        self.says("7", "--approved", "retro")
        self.assertEqual(self.state()["phase"], "retro")

    def test_each_stage_looks_up_the_projects_additions_to_its_phases(self):
        self.at_review()
        with open(self.log + ".steps") as f:
            read = [json.loads(line) for line in f]
        self.assertEqual([phase for _, phase, _ in read], ["grill", "plan", "build", "verify", "review"])
        self.assertEqual([session for session, _, _ in read[2:]], [call["session"] for call in self.calls()])
        for _, phase, found in read[2:]:
            self.assertIn(f"docs/pack {phase}.md", found)
            self.assertIn("pack-questions", found)

    def test_a_second_session_sees_where_the_run_stands(self):
        self.at_review()
        self.says("7", "--say", "please fix finding 1")
        shown = self.piped("status", "7", CLAUDE_CODE_SESSION_ID="other", CLAUDECODE="1").stdout
        self.assertIn("build phase", shown)
        self.assertIn(self.tree, shown)
        self.assertEqual(self.piped("gate", "7", CLAUDE_CODE_SESSION_ID="other").returncode, 3)

    def test_help_and_resume_reach_the_same_workflow(self):
        self.ticket_run(phase="build")
        ways = (self.piped(command, "7", CLAUDE_CODE_SESSION_ID="s1") for command in ("implement", "resume"))
        told = [r.stdout.split("\n", 1)[1] for r in ways]
        self.assertEqual(told[0], told[1])
        self.assertIn("7 --approved", told[0].replace("`jig`", ""))
        shown = subprocess.run([BINARY, "--help"], capture_output=True, text=True, check=True).stdout
        self.assertIn("  jig implement [--host <host>] <ticket>", shown)


class Codex(Tickets):
    def test_it_stops_before_review_and_says_how_to_carry_on(self):
        code, shown = self.terminal("implement", "--host", "codex", "7")
        self.assertEqual(code, 1, shown)
        self.assertIn("Codex doesn't run the review phase", shown)
        self.assertIn("jig implement --host claude 7", shown)
        self.assertEqual([call["host"] for call in self.calls()], ["codex"] * 3)
        self.assertEqual(self.state()["phase"], "review")
        for again in (("implement", "7"), ("implement", "--host", "codex", "7"), ("resume", "7")):
            code, shown = self.terminal(*again)
            self.assertEqual((code, len(self.calls())), (1, 3), shown)
            self.assertIn("jig implement --host claude 7", shown)
        code, shown = self.terminal("implement", "--host", "claude", "7", FAKE_NO="retro")
        self.assertEqual([call["host"] for call in self.calls()][3:], ["claude"] * 3, shown)

    def test_it_runs_no_stage_in_the_background(self):
        self.ticket_run(phase="build", sessions=("c1",), ended_sessions=["c1"], owner={"host": "codex"},
                        next_host="codex")
        for env in ({"CODEX_THREAD_ID": "c1"}, {"CLAUDE_CODE_SESSION_ID": LIVE}):
            r = self.piped("implement", "7", **env)
            self.assertEqual((r.returncode, r.stdout, self.calls()), (1, "", []))
            self.assertIn("codex can't run a stage in the background", r.stderr)
            self.assertIn("in a terminal", r.stderr)


class DevelopersYes(Tickets):
    """Nothing but the developer's yes, given where the ticket was started, moves the run on."""

    def test_a_no_in_the_terminal_stops_it_there_and_it_asks_again_later(self):
        before = 0
        for refused, waits_at in (("plan", "grill"), ("build", "plan"), ("verify", "build"), ("review", "verify"),
                                  ("retro", "review")):
            with self.subTest(refused=refused):
                shown = self.terminal("implement", "--host", "claude", "7", FAKE_NO=refused)[1]
                self.assertEqual(self.state()["phase"], waits_at, shown)
                self.assertEqual(self.state()["checkpoint"]["status"], "waiting")
                self.assertNotIn(self.calls()[-1]["session"], self.closed(), "the developer closed that one")
                self.assertGreater(len(self.calls()), before)
                before = len(self.calls())
                if refused != "plan":
                    self.assertIn("is a yes only when I say so", self.calls()[-1]["prompt"])
        code, shown = self.terminal("implement", "7")
        self.assertIn(f"{'retro'} phase waits for my yes", self.calls()[before]["prompt"])
        self.assertEqual((code, bool(self.state().get("finished"))), (0, True), shown)

    def test_asking_again_in_a_session_moves_nothing(self):
        self.grill_and_plan()
        told = self.says("7")
        for phase in ("verify", "review"):
            with self.subTest(phase=phase):
                self.assertIn(f"May I start the {phase} phase?", told)
                self.assertIn(f"7 --approved {phase}", told)
                before = (self.state(), len(self.calls()))
                again = self.in_session("7").stdout
                self.assertEqual((again, told.startswith(again)), (again, True), "only a warning may differ")
                self.says("7", "--approved", "retro", code=1)
                self.says("7", "--approved", "build", code=1)
                self.assertEqual((self.state(), len(self.calls())), before)
                told = self.says("7", "--approved", phase)

    def test_the_review_waits_for_which_findings_to_fix(self):
        told = self.at_review()
        self.assertIn("Finding 1: an empty name is greeted.", told)
        self.assertIn("7 --say", told)
        self.assertIn("no open pull request", self.says("7", "--approved", "retro", code=1))
        self.assertEqual((self.state()["phase"], self.pull_requests()), ("review", []))
        self.assertIn(told.splitlines()[0], self.says("7"))

    def test_a_background_stage_cannot_give_the_yes_itself(self):
        self.grill_and_plan()
        self.says("7")
        stage = self.calls()[-1]["session"]
        before = self.state()
        tries = (("advance", "7", "verify", "--approved"), ("implement", "7", "--approved", "verify"), ("implement", "7"))
        for args in tries:
            r = self.piped(*args, cwd=self.tree, CLAUDE_CODE_SESSION_ID=stage)
            self.assertEqual((r.returncode, r.stdout), (1, ""), args)
            self.assertIn("in the background", r.stderr)
        self.assertEqual(self.state(), before)

    def test_an_answer_nobody_waits_for_is_refused(self):
        self.assertIn("nothing waits", self.says("7", "--say", "yes", code=1).lower())
        self.grill_and_plan()
        for args in (("--say", "yes"), ("--approved", "build"), ("--approved", "verify")):
            self.assertIn("nothing waits", self.says("7", *args, code=1).lower())
        self.assertEqual(self.calls(), [])
        code, shown = self.terminal("implement", "7", "--approved", "build")
        self.assertEqual((code, self.calls()), (1, []))
        self.assertIn("conversation", shown)

    def test_an_answer_goes_back_to_the_same_stage(self):
        self.at_review()
        stage = self.calls()[-1]
        self.says("7", "--say", "please fix finding 1; it's urgent")
        answered, carried_on = self.calls()[-2:]
        self.assertIn("please fix finding 1; it's urgent", answered["prompt"])
        for call in (answered, carried_on):
            self.assertEqual((call["session"], call["cwd"]), (stage["session"], stage["cwd"]))
            self.assertEqual(self.flag(call, "--resume"), stage["session"])
        self.assertEqual(self.state()["checkpoint"],
                         {"phase": "verify", "status": "waiting", "commit": self.git("rev-parse", "claude/7")})

    def test_a_reason_given_when_the_stage_asked_is_kept_for_the_yes(self):
        self.ready_to_go_out()
        stage = self.calls()[-1]["session"]
        r = self.piped("advance", "7", "retro", "--no-pr", "docs only", cwd=self.tree, CLAUDE_CODE_SESSION_ID=stage)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(self.state()["checkpoint"]["with"], ["--no-pr", "docs only"])
        self.says("7", "--approved", "retro")
        self.assertEqual((self.state()["phase"], self.pull_requests()), ("retro", []))


class Permissions(Tickets):
    def test_build_verify_review_and_retro_run_in_auto_mode_in_the_background(self):
        self.run_as_told(self.ready_to_go_out())
        told = self.says("7", "--approved", "retro")
        self.assertNotIn("auto mode", told)
        ran = [(self.flag(call, "--permission-mode"), self.flag(call, "--permission-prompts")) for call in self.calls()]
        self.assertEqual(ran, [("auto", "none")] * 8)
        self.assertEqual({(self.flag(call, "--output-format"), "-p" in call["args"]) for call in self.calls()},
                         {("stream-json", True)})

    def test_a_background_deploy_keeps_the_developers_own_permissions(self):
        self.ticket_run(phase="deploy", sessions=("s1",), ended_sessions=["s1"], owner={"host": "claude"})
        del self.env["FAKE_TICKET"]
        told = self.says("7")
        [call] = self.calls()
        self.assertEqual((self.flag(call, "--permission-mode"), self.flag(call, "--permission-prompts")), (None, "none"))
        self.assertIn("deploy phase doesn't run in auto mode", told)
        self.assertIn("`jig implement 7` in a terminal carries it on", told)

    def test_auto_mode_lets_no_review_or_retro_send_work_out_or_give_the_yes(self):
        self.at_review()
        review = self.calls()[-1]["session"]
        for args in (("advance", "7", "build", "--approved"), ("implement", "7", "--approved", "retro")):
            r = self.piped(*args, cwd=self.tree, CLAUDE_CODE_SESSION_ID=review)
            self.assertEqual((r.returncode, "in the background" in r.stderr), (1, True), args)
        self.says("7", "--say", "please fix finding 1")
        self.says("7", "--approved", "verify")
        self.run_as_told(self.says("7", "--approved", "review"))
        self.says("7", "--approved", "retro")
        retro = self.calls()[-1]["session"]
        self.assertNotEqual(retro, review)
        for session in (review, retro):
            for command in (f"git -C '{self.tree}' push", "gh pr create --fill", "gh pr comment 7 -b done"):
                self.assertEqual(hook("outbound-guard.py", session, command, cwd=self.tree, env=self.env), "ask")
            for command in ("bash -c 'git push'", "gh pr create --fill"):
                self.assertEqual(hook("stage-guard", session, command, cwd=self.tree, env=self.env), "deny")
        r =self.piped("advance", "7", "review", "--approved", cwd=self.tree, CLAUDE_CODE_SESSION_ID=retro)
        self.assertEqual((r.returncode, "in the background" in r.stderr), (1, True), r.stderr)

    def test_the_open_session_may_send_work_out_but_not_edit(self):
        self.grill_and_plan()
        self.says("7")
        stage = self.calls()[-1]["session"]
        edit = {"tool": "Edit", "file_path": os.path.join(self.tree, "greet.py"), "cwd": self.tree, "env": self.env}
        push = f"git -C '{self.tree}' push -u origin claude/7"
        self.assertEqual(hook("stage-guard", LIVE, **edit), "deny")
        self.assertIsNone(hook("stage-guard", stage, **edit))
        for session, answer in ((LIVE, None), (stage, "deny")):
            self.assertEqual(hook("stage-guard", session, push, cwd=self.root, env=self.env), answer)
            self.assertEqual(hook("outbound-guard.py", session, push, cwd=self.root, env=self.env), "ask")
        self.assertEqual(hook("git-guard.py", LIVE, push, cwd=self.root, env=self.env), "deny", "no checks ran yet")
        self.assertEqual(self.flag(self.calls()[-1], "--permission-prompts"), "none", "so an ask is refused there")

    def work_in(self, folder):
        self.tree = os.path.join(self.tmp, folder, "7")
        self.save_settings(worktreeFolder=os.path.dirname(self.tree))
        return self.ready_to_go_out()

    def test_a_push_from_a_path_with_a_space_asks_like_any_other(self):
        told = self.work_in("my trees")
        push = f"git -C '{self.tree}' push -u origin claude/7"
        self.assertIn(f"`{push}`", told)
        stage = self.calls()[-1]["session"]
        self.assertEqual(hook("outbound-guard.py", stage, push, cwd=self.tree, env=self.env), "ask")
        self.assertEqual(self.run_as_told(told), ["git", "gh"])
        self.assertEqual(self.git("rev-parse", "claude/7"), self.git("--git-dir", self.remote, "rev-parse", "claude/7"))

    def test_a_push_the_guard_would_not_ask_about_is_not_offered(self):
        told = self.work_in("a;b")
        self.assertIn("The developer pushes claude/7 from a terminal", told)
        self.assertNotIn(" push -u ", told)
        push = f"git -C '{self.tree}' push origin claude/7"
        self.assertEqual(hook("stage-guard", LIVE, push, cwd=self.root, env=self.env), "deny")

    def test_a_background_stage_is_told_what_it_may_not_do(self):
        self.at_review()
        first = [call["prompt"] for call in self.calls() if "--resume" not in call["args"]]
        self.assertEqual(len(first), 3)
        for prompt in first:
            self.assertRegex(prompt, r"Never push")
            self.assertIn("never with --approved", prompt)
            self.assertIn(self.tree, prompt)
            self.assertIn(FRESH, prompt)
        review = first[-1]
        self.assertLess(review.index("7-pr-body.md"), review.index("jig triage 7"))


class Stops(Tickets):
    def test_a_transcript_that_is_gone_stops_the_grading(self):
        told = self.ready_to_go_out()
        self.run_as_told(told)
        gone = os.path.join(self.home, "projects", "-some-project", f"{self.state()['sessions'][1]}.jsonl")
        os.rename(gone, gone + ".away")
        before = len(self.calls())
        for args in (("7", "--approved", "retro"), ("7",)):
            self.assertIn("can't be graded", self.says(*args, code=1))
        code, shown = self.terminal("implement", "7")
        self.assertEqual((code, len(self.calls())), (1, before), shown)
        os.rename(gone + ".away", gone)
        self.assertIn("Graded", self.says("7"))

    def test_without_the_agent_that_reviews_no_review_starts(self):
        self.grill_and_plan()
        self.says("7")
        self.says("7", "--approved", "verify")
        os.remove(self.agent)
        before = len(self.calls())
        self.assertIn("agent not installed: worker", self.says("7", "--approved", "review", code=1))
        self.assertEqual(len(self.calls()), before)
        write(self.agent, "worker\n")
        self.assertIn("Finding 1", self.says("7"))

    def test_the_grill_of_a_reopened_run_needs_a_conversation(self):
        self.ticket_run(phase="grill", sessions=(LIVE,), ended_sessions=[LIVE])
        self.assertIn("in a terminal", self.says("7", code=1))
        self.assertEqual(self.calls(), [])

    def test_wrong_words_and_other_runs_start_nothing(self):
        self.spec_run()
        self.ticket_run("5", finished="2026-12-01")
        for args in ((), ("7", "8"), ("7", "--approved"), ("7", "--approved", "lunch"), ("7", "--say", " "),
                     ("7", "--say", "x", "--approved", "build")):
            r = self.in_session(*args)
            self.assertEqual((r.returncode, "usage: jig implement" in r.stderr), (2, True), args)
        self.assertIn("jig implement-spec s9", self.says("s9", code=1))
        self.assertIn("not a run name", self.says("a b", code=1))
        self.assertIn("Run 5 is finished", self.says("5"))
        self.assertIn("'other' is not a host", self.terminal("implement", "--host", "other", "7")[1])
        self.assertEqual(self.calls(), [])

    def test_a_ticket_can_be_named_by_its_number_or_its_link(self):
        link = "https://example.test/a/b/issues/7"
        for ticket in ("#7", link, "https://example.test/browse/7/", f"{link}#issuecomment-1", f"{link}?x=1",
                       f"{link}/?next=/a/b#c", "#7?x"):
            self.assertIn("\nRun: 7\n", self.says(ticket))


if __name__ == "__main__":
    unittest.main()
