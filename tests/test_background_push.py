"""Tests for the block on sending work out of a stage `jig implement` runs in the background: no command that mentions a
push or a new pull request runs there, however it is written, and every other session is judged as it was."""
import json
import os
import unittest

from fake_host import build, write
from ticket_project import LIVE, Tickets, judged

BLOCKED = "in the background"
SENDS_OUT = (
    "git push", "bash -c 'git push'", "env X=1 git push", "command git push", "/usr/bin/git push", "git -p push",
    "git -P push", "git --git-dir /x/.git push", "GIT_SSH='a b' git push",
    "git -C $(git rev-parse --show-toplevel) push", "git -C '/a;b/7' push", "git \\\n  push", "make && git push -u origin x",
    "python3 -c 'import subprocess; subprocess.run([\"git\", \"push\"])'",
    "gh pr create", "gh pr create --fill", "bash -c 'gh pr create'", "/usr/bin/gh pr create", "gh -R a/b pr create",
    "gh pr new --fill", "gh pr edit 1 --body-file body.md",
)
OPEN_SESSION_RUNS = {"git push", "gh pr create", "gh pr create --fill"}


def setUpModule():
    build()


class BackgroundPush(Tickets):
    def stage_guard(self, session, command, cwd=None):
        return judged("stage-guard", session, command, cwd=cwd or self.tree, env=self.env)

    def build_stage(self):
        """The session of a build stage that ran in the background and waits for the developer's yes to review."""
        self.grill_and_plan()
        self.says("7")
        return self.calls()[-1]["session"]

    def test_no_way_of_writing_a_push_or_a_pull_request_runs_there(self):
        stage = self.build_stage()
        for command in SENDS_OUT:
            with self.subTest(command=command):
                decision, reason = self.stage_guard(stage, command)
                self.assertEqual(decision, "deny")
                self.assertIn(BLOCKED, reason)
                self.assertIn("the session the ticket was started in", reason)
                self.assertIn("the developer's yes", reason)

    def test_moving_to_a_folder_outside_the_project_does_not_lift_it(self):
        stage = self.build_stage()
        for folder in (self.tmp, os.path.join(self.data, "runs")):
            with self.subTest(folder=folder):
                self.assertIn(BLOCKED, self.stage_guard(stage, f"git -C {self.tree} push", cwd=folder)[1] or "")

    def test_it_holds_once_the_stage_is_over_and_when_a_launch_record_is_broken(self):
        stage = self.build_stage()
        self.says("7", "--approved", "review")
        self.assertIn(stage, self.state()["ended_sessions"])
        for name, text in (("0.json", "{"), ("1.json", "[]")):
            write(os.path.join(self.data, "launches", name), text)
        for command in ("git push", "gh pr create", "git push -u origin claude/7"):
            with self.subTest(command=command):
                self.assertIn(BLOCKED, self.stage_guard(stage, command)[1] or "")

    def test_it_holds_before_the_stage_has_joined_the_run(self):
        stage = self.build_stage()
        os.remove(os.path.join(self.home, "run-sessions", f"{stage}.json"))
        path = os.path.join(self.data, "launches", f"{stage}.json")
        with open(path) as f:
            launch = json.load(f)
        write(path, json.dumps({**launch, "session": None}))
        self.assertIn(BLOCKED, self.stage_guard(stage, "git push")[1] or "")

    def test_the_developer_typing_an_override_does_not_lift_it(self):
        stage = self.build_stage()
        write(os.path.join(self.home, "run-sessions", f"{stage}.json"),
              json.dumps({"run": self.run_file("7-implement.json"), "overrides": [{"guard": "stage-guard", "reason": "x"}]}))
        for _ in range(2):
            self.assertEqual(self.stage_guard(stage, "git push")[0], "deny")

    def test_ordinary_build_commands_still_run_there(self):
        stage = self.build_stage()
        for command in ("git status", "git add -A && git commit -m 'Greet by name'", "git commit -F /tmp/message.txt",
                        "git diff main", "git log --oneline -5", "python3 -m unittest", "cargo test", "pnpm test",
                        "gh pr view 7", "gh issue view 7", "gh pr checks 7", "echo push", "scripts/check.sh"):
            with self.subTest(command=command):
                self.assertEqual(self.stage_guard(stage, command), (None, None))

    def assert_not_blocked(self, session):
        head = self.git("rev-parse", "claude/7")
        self.set_state(proof={"commit": head, "base": head})
        for command in SENDS_OUT:
            with self.subTest(session=session, command=command):
                self.assertEqual(self.stage_guard(session, command), (None, None))

    def test_other_sessions_are_judged_as_before(self):
        self.build_stage()
        self.assert_not_blocked("the-developers-own")
        for command in SENDS_OUT:
            with self.subTest(command=command):
                decision, reason = self.stage_guard(LIVE, command)
                self.assertEqual(decision, None if command in OPEN_SESSION_RUNS else "deny")
                self.assertNotIn(BLOCKED, reason or "")

    def test_a_stage_in_a_terminal_is_judged_as_before(self):
        self.terminal("implement", "--host", "claude", "7", FAKE_NO="review")
        self.assertEqual({record["mode"] for record in self.records()}, {"interactive"})
        self.assert_not_blocked(self.calls()[-1]["session"])

    def test_a_background_stage_carried_on_in_a_terminal_is_judged_as_before(self):
        stage = self.build_stage()
        self.terminal("implement", "7", FAKE_NO="review")
        self.assertEqual(self.flag(self.calls()[-1], "--resume"), stage)
        self.assert_not_blocked(stage)


if __name__ == "__main__":
    unittest.main()
