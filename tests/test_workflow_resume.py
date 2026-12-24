"""Tests for carrying work on after an interruption: `jig resume` with a fake host, and a two-ticket spec that is
published, run, stopped and picked up from the other entry point."""
import json
import os
import re
import subprocess
import sys
import unittest

import fake_tracker
import test_claim
import test_hooks
import test_switch
from fake_host import CORE, Project, build
from workflow_project import SPEC_STEPS, Workflows

SPEC = "# 01: Gift orders\n\n## Problem Statement\n\nNobody can send a gift.\n"
TICKETS = ("# 01: Model\n\n## What to build\n\nThe model.\n\n## Blocked by\n\n- None\n\n"
           "# 02: Form\n\n## What to build\n\nThe form.\n\n## Blocked by\n\n- None\n")


def setUpModule():
    build()


class Resume(Workflows):
    def stopped(self, *args, **env):
        """Open a workflow in a terminal, then kill jig and the host part-way: returns its record."""
        known = {r["id"] for r in self.records()}
        log = len(self.calls())
        process, _ = self.open_terminal(*args, FAKE_HANG="1", **env)

        def running():
            mine = [r for r in self.records() if r["id"] not in known]
            return len(self.calls()) > log and mine and mine[0]["pid"]
        self.wait_for(running)
        process.kill()
        process.wait()
        self.kill_host()
        [record] = [r for r in self.records() if r["id"] not in known]
        return record

    def test_an_interrupted_session_is_reopened_where_it_stopped(self):
        self.spec_run()
        for host, flag in (("claude", "--resume"), ("codex", "resume")):
            with self.subTest(host=host):
                record = self.stopped("implement-spec", "--host", host, "s9")
                self.assertEqual(record["status"], "launched")
                session, before = self.calls()[-1]["session"], len(self.calls())
                code, shown = self.terminal("resume", "s9")
                self.assertEqual((code, len(self.calls())), (0, before + 1), shown)
                call = self.calls()[-1]
                self.assertEqual((call["host"], call["args"]), (host, [flag, session, "--", call["prompt"]]))
                self.assertIn("don't repeat anything already done", call["prompt"])
                self.assertIn("status s9", call["prompt"])
                self.assertEqual({r["status"] for r in self.records()}, {"ended"})

    def test_a_stage_that_ended_carries_on_in_a_fresh_session(self):
        self.spec_run()
        self.terminal("implement-spec", "--host", "claude", "s9")
        code, shown = self.terminal("resume", "--host", "claude", "s9")
        self.assertEqual(code, 0, shown)
        first, second = self.calls()
        self.assertNotEqual(first["session"], second["session"])
        self.assertIn(os.path.join(CORE, "skills", "implement-spec", "SKILL.md"), second["prompt"])

    def test_an_interrupted_session_whose_stage_is_over_is_not_reopened(self):
        self.ticket_run(phase="build", sessions=())
        first = self.stopped("resume", "--host", "claude", "7")["id"]
        self.ticket_run(phase="verify", sessions=(first,), ended_sessions=[first])
        self.assertEqual(self.terminal("resume", "--host", "claude", "7")[0], 0)
        self.assertNotEqual(self.calls()[-1]["session"], first)
        self.assertEqual(len(self.calls()), 2)
        self.nothing_started(calls=2)

    def test_a_ticket_run_opens_in_its_own_worktree_on_the_host_it_names(self):
        owner = {"host": "claude", "branch": "b", "worktree": self.bin}
        self.ticket_run(phase="build", owner=owner, next_host="codex")
        code, shown = self.terminal("resume", "7")
        self.assertEqual(code, 0, shown)
        [call] = self.calls()
        self.assertEqual((call["host"], call["cwd"]), ("codex", self.bin))
        self.assertIn(os.path.join(CORE, "skills", "implement", "SKILL.md"), call["prompt"])
        self.assertRegex(call["prompt"], r"stage\.py'? start 7")
        self.ticket_run("8", phase="build", owner=dict(owner, worktree=os.path.join(self.tmp, "gone")))
        self.assertEqual(self.terminal("resume", "8")[0], 0)
        self.assertEqual((self.calls()[-1]["host"], self.calls()[-1]["cwd"]), ("claude", self.root))

    def test_a_waiting_checkpoint_is_asked_about_and_a_resume_is_not_the_yes(self):
        self.ticket_run(phase="plan", checkpoint={"phase": "build", "status": "waiting"})
        shown = self.piped("resume", "7", CLAUDE_CODE_SESSION_ID="live").stdout
        self.assertRegex(shown, r"build phase waits for my yes")
        self.assertIn("isn't approval", shown)
        self.ticket_run(phase="plan", checkpoint={"phase": "build", "status": "approved"})
        self.assertNotIn("waits for my yes", self.piped("resume", "7", CLAUDE_CODE_SESSION_ID="live").stdout)

    def test_a_finished_or_unknown_run_opens_nothing(self):
        self.ticket_run(finished="2026-12-01")
        self.spec_run("s1", done=SPEC_STEPS, tickets={"1": {"title": "One", "status": "merged", "blockedBy": []}})
        for run in ("7", "s1"):
            for r in (self.piped("resume", run), self.piped("resume", run, CLAUDE_CODE_SESSION_ID="live")):
                self.assertEqual((r.returncode, r.stdout), (0, f"Run {run} is finished: nothing is left to carry on.\n"))
        code, shown = self.terminal("resume", "nope")
        self.assertEqual(code, 1)
        self.assertIn("no run nope", shown)
        self.assertEqual((self.calls(), self.records()), ([], []))

    def test_a_run_still_open_elsewhere_is_never_opened_twice(self):
        self.spec_run()
        process, _ = self.open_terminal("implement-spec", "--host", "claude", "s9", FAKE_HANG="1")
        self.kill_jig(process, also_host=False)
        for command in (["resume", "s9"], ["implement-spec", "s9"], ["resume", "--host", "codex", "s9"]):
            code, shown = self.terminal(*command)
            self.assertEqual((code, len(self.calls())), (1, 1), shown)
            self.assertIn("still running", shown)
        other = self.piped("resume", "s9", CLAUDE_CODE_SESSION_ID="live")
        self.assertEqual((other.returncode, other.stdout), (1, ""))
        inside = self.piped("resume", "s9", CLAUDE_CODE_SESSION_ID=self.calls()[0]["session"])
        self.assertEqual((inside.returncode, len(self.records())), (0, 1), inside.stderr)
        self.assertIn("status s9", inside.stdout)

    def test_resume_reopens_whatever_was_cut_off_and_another_command_opens_its_own(self):
        done = [step for step in SPEC_STEPS if step != "retro"]
        self.spec_run(done=done)
        old = self.stopped("retro", "--host", "claude", "s9")
        self.assertEqual(self.terminal("resume", "s9")[0], 0)
        call = self.calls()[-1]
        self.assertEqual(call["session"], old["id"])
        self.assertIn(os.path.join(CORE, "skills", "retro", "SKILL.md"), call["prompt"])
        old = self.stopped("implement-spec", "--host", "claude", "s9")
        self.assertEqual(self.terminal("retro", "--host", "claude", "s9")[0], 0)
        self.assertNotEqual(self.calls()[-1]["session"], old["id"])
        self.nothing_started(calls=4)

    def test_a_cut_off_launch_with_no_saved_session_is_reported_not_replaced(self):
        self.spec_run()
        old = self.stopped("implement-spec", "--host", "claude", "s9", FAKE_UNSAVED="1")
        code, shown = self.terminal("resume", "s9")
        self.assertEqual((code, len(self.calls())), (1, 1))
        self.assertIn("no session", shown)
        self.assertIn(old["id"] + ".json", shown)

    def test_a_damaged_launch_record_is_named_since_its_session_may_still_be_open(self):
        self.spec_run()
        old = self.stopped("implement-spec", "--host", "claude", "s9")
        with open(os.path.join(self.data, "launches", old["id"] + ".json"), "w") as f:
            f.write("{")
        r = self.piped("resume", "s9", CLAUDE_CODE_SESSION_ID="live")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(old["id"], r.stderr)
        self.assertIn("may still be running", r.stderr)

    def test_two_at_once_open_one_session(self):
        self.spec_run()
        both = [self.open_terminal("resume", "--host", "claude", "s9", FAKE_HANG="1")[0] for _ in range(2)]
        self.addCleanup(self.kill_host)
        self.wait_for(lambda: self.calls() and any(p.poll() is not None for p in both))
        self.assertEqual((len(self.calls()), len(self.records())), (1, 1))
        self.kill_host()
        self.assertEqual(sorted(p.wait(timeout=20) for p in both), [1, 130])

    def test_a_running_session_takes_over_a_stopped_one(self):
        self.spec_run()
        old = self.stopped("implement-spec", "--host", "claude", "s9")
        r = self.piped("resume", "s9", CODEX_THREAD_ID="live")
        self.assertEqual((r.returncode, len(self.calls())), (0, 1), r.stderr)
        self.assertEqual({r["id"]: r["status"] for r in self.records()}[old["id"]], "ended")
        self.terminal("resume", "--host", "claude", "s9")
        self.assertNotEqual(self.calls()[-1]["session"], old["session"])

    def test_naming_another_host_leaves_the_stopped_session_for_good(self):
        self.spec_run()
        old = self.stopped("implement-spec", "--host", "claude", "s9")
        self.assertEqual(self.terminal("resume", "--host", "codex", "s9")[0], 0)
        self.assertEqual((self.calls()[-1]["host"], len(self.calls())), ("codex", 2))
        self.assertEqual({r["id"]: r["status"] for r in self.records()}[old["id"]], "ended")

    def test_a_host_that_is_missing_leaves_the_stopped_session_to_reopen(self):
        self.spec_run()
        old = self.stopped("implement-spec", "--host", "claude", "s9")
        self.install("claude")
        self.assertIn("codex is not installed", self.terminal("resume", "--host", "codex", "s9")[1])
        self.assertEqual(self.piped("resume", "s9").returncode, 1)
        self.assertEqual(self.terminal("resume", "s9")[0], 0)
        self.assertEqual(self.calls()[-1]["session"], old["id"])


class Published(unittest.TestCase):
    def test_the_spec_skill_publishes_through_the_script_and_only_after_a_yes(self):
        with open(os.path.join(CORE, "skills", "to-spec", "SKILL.md")) as f:
            text = f.read()
        self.assertIn("skills/to-tickets/scripts/publish.py", text)
        self.assertRegex(text, r"(?i)publish it only (once|after) (the user|they) say")

    def test_a_real_publish_asks_the_developer_and_a_dry_run_does_not(self):
        test_hooks.isolate_pack_denylist(self)
        script, rest = "~/.claude/skills/to-tickets/scripts/publish.py", "d.md --repo a/b"
        real = f"python3 {script} {rest}"
        asks = [real, f"{script} {rest}", f"./publish.py {rest}", f'python3 "/x/my skills/publish.py" {rest}',
                f"'/x/my skills/publish.py' {rest}", f'python3 "$HOME"/scripts/publish.py {rest}',
                f"cd /x && {real}", f"A=1 B='c d' python3 -u {script} {rest}", f"/usr/bin/python3.12 -W ignore {script} {rest}",
                f"timeout 60 {real}", f"for f in 1 2; do {real}; done", f'out="$({real})"', f"out=$({real})",
                f"out=`{real}`", f"bash -c '{real}'", f"python3 {script} \\\n  {rest}", f"# it's time\n{real}",
                f"{real} --dry-run; {real}", f"{real} && {real} --dry-run", f"{real} & {real} --dry-run",
                f"{real}\n{real} --dry-run", f"{real} | tee --dry-run", f"echo --dry-run && {real}",
                f"{real} # --dry-run", f'{real} --label "not --dry-run"', f"bash -c '{real}' --dry-run"]
        quiet = [f"{real} --dry-run", f"python3 {script} --dry-run {rest}", f"{script} {rest} --dry-run",
                 f'python3 "/x/my skills/publish.py" {rest} "--dry-run"', f"{real} --dry-run 2>&1 | tail -5",
                 f"python3 {script} \\\n  {rest} \\\n  --dry-run", f"{real} --label 'a;b' --dry-run && ls",
                 f"bash -c '{real} --dry-run'", f"cat {script}", f"time cat {script}", f"head -5 '{script}' | grep gh",
                 f"grep -n 'main|publish.py' {script}", f'grep "{real}" README.md', f"ls  # then {real}",
                 "python3 -m unittest tests.test_publish_tickets", "python3 tests/test_publish_tickets.py",
                 f"python3 scripts/code_size.py {script}", "python3 my-publish.py d.md"]
        for command, decision in [(c, "ask") for c in asks] + [(c, None) for c in quiet]:
            with self.subTest(command=command):
                self.assertEqual(test_hooks.bash("outbound-guard.py", command), decision)

    def test_the_command_each_skill_gives_asks(self):
        test_hooks.isolate_pack_denylist(self)
        for skill in ("to-spec", "to-tickets"):
            with self.subTest(skill=skill), open(os.path.join(CORE, "skills", skill, "SKILL.md")) as f:
                [command] = re.findall(r"`([^`]*publish\.py <[^`]*)`", f.read())
                command = re.sub(r"<([^>]*)>", r"\1", command)
                self.assertEqual(test_hooks.bash("outbound-guard.py", command), "ask")
                self.assertIsNone(test_hooks.bash("outbound-guard.py", command + " --dry-run"))


class EndToEnd(test_switch.Switch):
    """The installed skills, `jig`, a fake host and a fake tracker, on one spec with two independent tickets."""

    install, calls, open_terminal, terminal = Project.install, Project.calls, Project.open_terminal, Project.terminal
    build, finish = test_switch.SpecRun.build, test_switch.SpecRun.finish
    records, wait_for, kill_host = Project.records, Project.wait_for, Project.kill_host

    def setUp(self):
        super().setUp()
        tmp = os.path.dirname(self.root)
        self.bin, self.log, self.data = (os.path.join(tmp, "bin"), os.path.join(tmp, "calls.jsonl"),
                                         os.path.join(self.root, "data"))
        self.install("claude", "codex")
        fake_tracker.install(self.bin)
        self.tracker = os.path.join(tmp, "tracker.json")
        os.makedirs(os.path.join(self.home, ".claude", "agents"))
        os.symlink(os.path.join(CORE, "agents", "worker.md"), os.path.join(self.home, ".claude", "agents", "worker.md"))
        self.env.update(PATH=f"{self.bin}:{self.env['PATH']}", FAKE_LOG=self.log, FAKE_TRACKER=self.tracker,
                        CLAUDE_CONFIG_DIR=os.path.join(tmp, "claude"), CODEX_HOME=os.path.join(tmp, "codex"))

    def publish(self, text, **env):
        drafts = self.write("data/drafts.md", text)
        return subprocess.run([sys.executable, os.path.join(self.skills, "to-tickets", "scripts", "publish.py"), drafts,
                               "--repo", "a/b"], env={**self.env, **env}, capture_output=True, text=True)

    def titles(self):
        return [issue["title"] for issue in fake_tracker.read(self.tracker)["issues"]]

    def test_publishing_that_was_cut_off_never_makes_a_second_issue(self):
        self.assertNotEqual(self.publish(SPEC, FAKE_GH_STOPS_AT="1").returncode, 0)
        self.assertEqual(self.titles(), ["Gift orders"])
        self.assertIn("#1 exists", self.publish(SPEC).stdout)
        self.assertNotEqual(self.publish(TICKETS, FAKE_GH_STOPS_AT="2").returncode, 0)
        again = self.publish(TICKETS)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.titles(), ["Gift orders", "Model", "Form"])

    def asked(self, prompt):
        """What the driver command a brief names prints, run as the session that got the brief."""
        [join] = re.findall(r"`(python3 \S+drive\.py join s1)`", prompt)
        [status] = re.findall(r"`(~/\.jig/bin/jig status s1 --spec)`", prompt)
        r = subprocess.run(["bash", "-c", f"{join} >/dev/null && {status}"], cwd=self.root,
                           env=dict(self.env, CLAUDE_CODE_SESSION_ID="resumed"), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def piped(self, *args, **env):
        return Project.piped(self, *args, **env)

    def finishes_what_is_left(self):
        before = self.state()["tickets"]["1"]
        again = self.drive("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.assertIn("already started", again.stderr)
        self.assertNotEqual(self.drive("worktree", "s1", "1").returncode, 0)
        self.finish(["2"])
        self.assertEqual(self.state()["tickets"]["1"], before)

    def begin(self, session):
        self.as_session(session)
        self.start(tickets=[dict(t, touches=[t["touches"][0]]) for t in test_claim.TWO])
        self.ok("worktree", "s1", "1")
        self.build("1", "a1")

    def test_a_run_begun_in_a_session_carries_on_from_a_terminal(self):
        self.begin("skill-session")
        del self.env["JIG_SESSION_ID"]
        code, shown = self.terminal("resume", "--host", "claude", "s1")
        self.assertEqual(code, 0, shown)
        [call] = self.calls()
        self.as_session(call["session"])
        self.assertRegex(self.asked(call["prompt"]), r"1 merged - a\n +2 pending - b")
        self.finishes_what_is_left()

    def test_a_run_begun_from_a_terminal_and_cut_off_carries_on_in_a_session(self):
        self.write(".claude/workflow.json", json.dumps({"version": 1, "runData": "data", "checks": "true"}))
        process, _ = self.open_terminal("implement-spec", "--host", "claude", "s1", FAKE_HANG="1")
        self.wait_for(lambda: self.calls() and self.records()[0]["pid"])
        self.begin(self.calls()[0]["session"])
        process.kill()
        process.wait()
        self.kill_host()
        del self.env["JIG_SESSION_ID"]
        r = self.piped("resume", "s1", CLAUDE_CODE_SESSION_ID="skill-session")
        self.assertEqual((r.returncode, len(self.calls())), (0, 1), r.stderr)
        self.as_session("skill-session")
        self.assertIn("1 merged", self.asked(r.stdout))
        self.finishes_what_is_left()


if __name__ == "__main__":
    unittest.main()
