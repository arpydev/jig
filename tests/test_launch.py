"""Tests for `jig launch`: an unattended session on either host, its output as Jig events, and a lost reply."""
import json
import os
import subprocess
import unittest
from unittest import mock

from fake_host import BINARY, HOSTS, SESSION_VARS, Project, build, save_session, write

READ_ONLY = ["-c", 'sandbox_mode="read-only"', "-c", 'approval_policy="never"']
CLAUDE = ["-p", "--output-format", "stream-json", "--verbose", "--permission-prompts", "none"]
MODEL = {"claude": "There's an issue with the selected model (no-such-model). It may not exist or you may not have "
                   "access to it. Run --model to pick a different model.",
         "codex": "The 'no-such-model' model is not supported when using Codex with a ChatGPT account."}


def setUpModule():
    build()


def message(text):
    return {"event": "message", "text": text}


def action(kind, detail):
    return {"event": "action", "kind": kind, "detail": detail}


class Launch(Project):
    def setUp(self):
        super().setUp()
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "a")
        self.work = os.path.join(self.tmp, "work tree")
        self.git("worktree", "add", "-q", self.work, "-b", "ticket")
        write(os.path.join(self.data, "runs", "12-implement.json"), json.dumps({"phase": "build", "sessions": []}))
        self.brief = os.path.join(self.tmp, "brief.md")
        write(self.brief, "Say \"hi\"; it's $HOME\n\n-- last line\n")

    def git(self, *args):
        subprocess.run(["git", "-C", self.root, *args], check=True)

    def args(self, *more, run="12", **changed):
        options = {"role": "implementer", "brief": self.brief, "worktree": self.work, **changed}
        return ["launch", run, *(part for k, v in options.items() for part in (f"--{k}", v)), *more]

    def events(self, result):
        events = [json.loads(line) for line in result.stdout.splitlines()]
        for event in events:
            self.assertEqual((event.pop("version"), event.pop("launch")), (1, self.record()["id"]))
        return events


class Events(Launch):
    def expect(self, host, stream, expected, code=0, **env):
        r = self.piped(*self.args("--host", host), FAKE_STREAM=stream, **env)
        self.assertEqual(r.returncode, code, r.stderr)
        session = self.calls()[-1]["session"]
        self.assertEqual(self.events(r), [{"event": "launched", "host": host}, {"event": "session", "session": session},
                                          *expected])
        self.assertEqual(self.record()["session"], session)
        return r

    def test_claude_running_a_command(self):
        self.expect("claude", "command", [action("command", "echo jig-probe"), message("DONE"),
                                          {"event": "finished", "result": "DONE"}])

    def test_codex_running_a_command(self):
        self.expect("codex", "command", [message("I’ll run the shell command."),
                                         action("command", "/bin/bash -lc 'echo jig-probe'"), message("DONE"),
                                         {"event": "finished", "result": "DONE"}])

    def test_claude_editing_a_file(self):
        self.expect("claude", "denied", [action("edit", "/repo/denied.txt"), message("AGAIN"),
                                         {"event": "finished", "result": "AGAIN"}])

    def test_codex_refused_by_its_sandbox(self):
        self.expect("codex", "denied", [message("I’ll try the write once."),
                                        action("command", "/bin/bash -lc 'printf x > denied.txt'"), message("AGAIN"),
                                        {"event": "finished", "result": "AGAIN"}])

    def test_a_host_error_ends_as_failed(self):
        r = self.expect("claude", "failed", [message(MODEL["claude"]), {"event": "failed", "reason": MODEL["claude"]}],
                        code=1)
        self.assertIn(MODEL["claude"], r.stderr)

    def test_a_codex_error_ends_as_failed(self):
        self.expect("codex", "failed", [{"event": "failed", "reason": MODEL["codex"]}], code=1)

    def test_output_that_stops_before_a_result_is_a_failure_and_never_a_result(self):
        for host in HOSTS:
            r = self.piped(*self.args("--host", host, role=f"r-{host}"), FAKE_CUT="1", FAKE_EXIT="9")
            self.assertEqual(r.returncode, 1)
            last = json.loads(r.stdout.splitlines()[-1])
            self.assertEqual(last["event"], "failed")
            self.assertIn("exit status: 9", last["reason"])


class Assignment(Launch):
    def test_the_session_gets_its_brief_run_role_and_worktree(self):
        for host, args in (("claude", CLAUDE), ("codex", ["exec", "--json", *READ_ONLY])):
            with self.subTest(host=host):
                parent = {v: "parent" for v in (*SESSION_VARS.values(), "JIG_SESSION_ID")}
                r = self.piped(*self.args("--host", host), **parent)
                self.assertEqual(r.returncode, 0, r.stderr)
                call = self.calls()[-1]
                launch = next(x["id"] for x in self.records() if x["host"] == host)
                self.assertEqual(call["args"], [*args, *(["--session-id", launch] if host == "claude" else ["-"])])
                self.assertEqual((call["cwd"], call["inherited"]), (self.work, []))
                head = f"Jig launch {launch}\nRole: implementer\nRun: 12\nWorktree: {self.work}\n\n"
                self.assertTrue(call["prompt"].startswith(head), call["prompt"])
                self.assertTrue(call["prompt"].endswith("\n\nSay \"hi\"; it's $HOME\n\n-- last line\n"))

    def test_the_current_sessions_host_is_the_default(self):
        for host, variable in SESSION_VARS.items():
            r = self.piped(*self.args(), **{variable: "parent"})
            self.assertEqual((r.returncode, self.calls()[-1]["host"]), (0, host), r.stderr)

    def test_two_hosts_and_no_session_need_a_choice(self):
        r = self.piped(*self.args())
        self.assertEqual((r.returncode, r.stdout, self.records()), (1, "", []))
        self.assertIn("--host claude", r.stderr)
        self.assertIn("--host codex", r.stderr)

    def test_a_missing_host_is_not_swapped_even_from_its_own_session(self):
        self.install("claude")
        for args, env in ((["--host", "codex"], {}), ([], {"CODEX_THREAD_ID": "parent"})):
            r = self.piped(*self.args(*args), **env)
            self.assertEqual((r.returncode, self.calls()), (1, []))
            self.assertIn("codex is not installed", r.stderr)

    def test_a_wrong_assignment_starts_nothing(self):
        other = os.path.join(self.tmp, "other")
        subprocess.run(["git", "init", "-q", other], check=True)
        write(os.path.join(self.tmp, "empty.md"), " \n")
        for changed, said in (({"run": "13"}, "no run 13"), ({"worktree": other}, "not a worktree of"),
                              ({"worktree": self.work + "x"}, "not a worktree of"), ({"brief": "/none"}, "/none"),
                              ({"brief": os.path.join(self.tmp, "empty.md")}, "empty")):
            with self.subTest(changed=changed):
                r = self.piped(*self.args("--host", "claude", **changed))
                self.assertEqual((r.returncode, r.stdout), (1, ""))
                self.assertIn(said, r.stderr)
        for args in (["launch"], ["launch", "12"], self.args("--role", "again"), self.args(role=" "),
                     ["launch", "12", "--resume", "x"]):
            self.assertEqual(self.piped(*args).returncode, 2, args)
        self.assertEqual((self.calls(), self.records()), ([], []))


class LostReply(Launch):
    def start(self, *args, **env):
        return subprocess.Popen([BINARY, *args], cwd=self.root, env={**self.env, **env}, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def edit_record(self, **changed):
        record = self.record()
        write(os.path.join(self.data, "launches", record["id"] + ".json"), json.dumps({**record, **changed}))

    def test_asking_again_continues_the_same_session(self):
        for host, args in (("claude", [*CLAUDE, "--resume", "@"]), ("codex", ["exec", "resume", "--json", *READ_ONLY,
                                                                             "@", "-"])):
            with self.subTest(host=host):
                command = self.args("--host", host)
                for path in (self.log, os.path.join(self.data, "launches")):
                    subprocess.run(["rm", "-rf", path], check=True)
                process = self.start(*command, FAKE_HANG="1")
                self.addCleanup(process.stdout.close)
                self.kill_jig(process)
                r = self.piped(*command)
                self.assertEqual(r.returncode, 0, r.stderr)
                first, second = self.calls()
                self.assertEqual(second["args"], [first["session"] if a == "@" else a for a in args])
                self.assertIn("don't repeat anything already done", second["prompt"])
                self.assertNotIn("$HOME", second["prompt"])
                self.assertEqual(self.events(r)[-1], {"event": "finished", "result": "DONE"})
                self.assertEqual(self.record()["status"], "ended")

    def test_a_saved_process_id_that_now_belongs_to_another_program_is_not_the_host(self):
        process = self.start(*self.args("--host", "codex"), FAKE_HANG="1")
        self.addCleanup(process.stdout.close)
        self.kill_jig(process)
        self.edit_record(pid=os.getpid())
        r = self.piped(*self.args("--host", "codex"))
        self.assertEqual(r.returncode, 0, r.stderr)
        first, second = self.calls()
        self.assertEqual(second["session"], first["session"])

    def test_a_live_host_saved_without_its_start_time_still_counts_as_running(self):
        process = self.start(*self.args("--host", "codex"), FAKE_HANG="1")
        self.addCleanup(process.stdout.close)
        self.kill_jig(process, also_host=False)
        self.edit_record(pidStarted=None)
        r = self.piped(*self.args("--host", "codex"))
        self.assertEqual((r.returncode, len(self.calls())), (1, 1))
        self.assertIn("still running", r.stderr)

    @unittest.skipUnless(os.path.exists("/proc/self/ns/pid"), "only Linux has process ID namespaces")
    def test_a_host_started_in_another_sandbox_is_never_taken_for_stopped(self):
        process = self.start(*self.args("--host", "codex"), FAKE_HANG="1")
        self.addCleanup(process.stdout.close)
        self.kill_jig(process)
        self.edit_record(pidNamespace="pid:[1]")
        path = os.path.join(self.data, "launches", self.record()["id"] + ".json")
        for brief in ("the same", "a second round\n"):
            with self.subTest(brief=brief):
                if brief != "the same":
                    write(self.brief, brief)
                r = self.piped(*self.args("--host", "codex"))
                self.assertEqual((r.returncode, r.stdout, len(self.calls())), (1, "", 1))
                self.assertIn("another sandbox", r.stderr)
                self.assertIn(path, r.stderr)
                self.assertEqual("different brief" in r.stderr, brief != "the same")

    @unittest.skipUnless(os.path.exists("/proc/sys/kernel/random/boot_id"), "only Linux names each boot")
    def test_a_host_from_before_a_restart_has_stopped_whatever_its_sandbox(self):
        process = self.start(*self.args("--host", "codex"), FAKE_HANG="1")
        self.addCleanup(process.stdout.close)
        self.kill_jig(process)
        self.edit_record(pidNamespace="pid:[1]", pidBoot="an earlier start")
        r = self.piped(*self.args("--host", "codex"))
        self.assertEqual((r.returncode, len(self.calls())), (0, 2), r.stderr)

    def test_a_result_waiting_from_another_sandbox_is_offered_to_a_new_brief(self):
        process = self.start(*self.args("--host", "codex"))
        process.stdout.close()
        process.wait(timeout=20)
        self.edit_record(pidNamespace="pid:[1]")
        write(self.brief, "a second round\n")
        r = self.piped(*self.args("--host", "codex"))
        self.assertIn(f"jig launch --resume {self.record()['id']}", r.stderr)

    def test_a_new_brief_while_the_first_still_runs_is_told_the_briefs_differ(self):
        process = self.start(*self.args("--host", "codex"), FAKE_HANG="1")
        self.addCleanup(process.stdout.close)
        self.kill_jig(process, also_host=False)
        write(self.brief, "a second round\n")
        r = self.piped(*self.args("--host", "codex"))
        self.assertEqual((r.returncode, r.stdout, len(self.calls())), (1, "", 1))
        for said in (self.record()["id"], "different brief", "still running", str(self.calls()[0]["pid"])):
            self.assertIn(said, r.stderr)
        self.assertNotIn("never arrived", r.stderr)
        self.assertNotIn("already covers", r.stderr)

    def test_a_new_brief_waits_for_the_reply_that_never_arrived(self):
        process = self.start(*self.args("--host", "codex"))
        process.stdout.close()
        process.wait(timeout=20)
        write(self.brief, "a second round\n")
        r = self.piped(*self.args("--host", "codex"))
        self.assertEqual((r.returncode, r.stdout, len(self.calls())), (1, "", 1))
        self.assertIn(f"jig launch --resume {self.record()['id']}", r.stderr)
        self.piped("launch", "--resume", self.record()["id"])
        self.assertEqual(self.piped(*self.args("--host", "codex")).returncode, 0)
        self.assertTrue(self.calls()[1]["prompt"].endswith("a second round\n"))

    def test_a_result_nobody_read_is_given_again_without_running_anything(self):
        process = self.start(*self.args("--host", "codex"))
        process.stdout.close()
        process.wait(timeout=20)
        r = self.piped(*self.args("--host", "codex"))
        self.assertEqual(self.events(r), [{"event": "finished", "result": "DONE"}])
        r = self.piped("launch", "--resume", self.record()["id"])
        self.assertEqual(self.events(r), [{"event": "finished", "result": "DONE"}])
        self.assertEqual(len(self.calls()), 1)

    def test_a_saved_session_the_host_never_reported_is_continued_not_repeated(self):
        for host in HOSTS:
            with self.subTest(host=host):
                command = self.args("--host", host)
                for path in (self.log, os.path.join(self.data, "launches")):
                    subprocess.run(["rm", "-rf", path], check=True)
                r = self.piped(*command, FAKE_SILENT="1", FAKE_EXIT="1")
                self.assertEqual((r.returncode, self.events(r)[-1]["event"]), (1, "failed"))
                self.assertIn(f"jig launch --resume {self.record()['id']}", r.stderr)
                self.assertEqual(self.piped(*command).returncode, 0)
                first, second = self.calls()
                self.assertEqual(second["session"], first["session"])
                self.assertEqual(self.record()["status"], "ended")

    def test_two_saved_sessions_and_none_reported_fail_with_what_to_check(self):
        process = self.start(*self.args("--host", "codex"), FAKE_HANG="1")
        self.addCleanup(process.stdout.close)
        self.wait_for(self.calls)
        with mock.patch.dict(os.environ, CODEX_HOME=self.env["CODEX_HOME"]):
            save_session("codex", "01a29e4c-0000-7000-8000-000000000009", self.calls()[0]["prompt"])
        self.kill_host()
        self.assertEqual(json.loads(process.stdout.read().splitlines()[-1])["event"], "failed")
        self.assertEqual((process.wait(timeout=20), self.record()["status"]), (1, "launched"))
        self.assertIn("2 sessions", self.piped(*self.args("--host", "codex")).stderr)

    def test_a_host_that_cannot_start_ends_the_events_with_failed(self):
        with open(os.path.join(self.bin, "codex"), "w") as f:
            f.write("#!/no/such/program\n")
        r = self.piped(*self.args("--host", "codex"))
        self.assertEqual((r.returncode, [e["event"] for e in self.events(r)]), (1, ["launched", "failed"]))
        self.assertIn("could not be started", r.stderr)

    def test_the_host_is_stopped_when_its_launch_can_no_longer_be_saved(self):
        folder = os.path.join(self.data, "launches")
        self.addCleanup(self.kill_host)
        self.addCleanup(os.chmod, folder, 0o700)
        r = self.piped(*self.args("--host", "codex"), FAKE_LOCKS=folder)
        self.assertEqual((r.returncode, self.events(r)[-1]["event"]), (1, "failed"), r.stderr)
        self.assertIn("can't save", r.stderr)
        with self.assertRaises(ProcessLookupError):
            os.kill(self.calls()[0]["pid"], 0)

    def test_a_host_that_never_saved_a_session_offers_no_resume_and_can_be_started_again(self):
        r = self.piped(*self.args("--host", "codex"), FAKE_SILENT="1", FAKE_EXIT="1", FAKE_UNSAVED="1")
        self.assertEqual((r.returncode, self.record()["status"]), (1, "failed"))
        self.assertNotIn("--resume", r.stderr)
        self.assertEqual(self.piped(*self.args("--host", "codex")).returncode, 0)
        self.assertEqual(len(self.calls()), 2)

    def test_an_unreadable_record_is_named_and_does_not_block_a_launch(self):
        process = self.start(*self.args("--host", "codex"))
        process.stdout.close()
        process.wait(timeout=20)
        good, folder = self.record(), os.path.join(self.data, "launches")
        whole = json.dumps(good)
        broken = {"0-cut.json": whole[:len(whole) // 2], "1-empty.json": "", "2-newer.json": '{"version": 2}'}
        for name, text in broken.items():
            write(os.path.join(folder, name), text)
        for role, session in (("implementer", good["session"]), ("reviewer", None)):
            with self.subTest(role=role):
                r = self.piped(*self.args("--host", "codex", role=role))
                self.assertEqual((r.returncode, json.loads(r.stdout.splitlines()[-1])["event"]), (0, "finished"))
                for name in broken:
                    self.assertEqual(r.stderr.count(os.path.join(folder, name)), 1, r.stderr)
                self.assertNotIn(good["id"] + ".json", r.stderr)
                self.assertEqual(self.calls()[-1]["session"] == good["session"], session is not None)
        for name, text in broken.items():
            with open(os.path.join(folder, name)) as f:
                self.assertEqual(f.read(), text)

    def test_a_failed_session_continues_on_resume(self):
        self.piped(*self.args("--host", "codex"), FAKE_STREAM="failed")
        r = self.piped("launch", "--resume", self.record()["id"])
        self.assertEqual((r.returncode, self.events(r)[-1]["event"]), (0, "finished"), r.stderr)
        self.assertEqual(self.calls()[0]["session"], self.calls()[1]["session"])

    def test_each_command_resumes_only_its_own_launches(self):
        self.piped(*self.args("--host", "codex"))
        code, shown = self.terminal("grill", "--resume", self.record()["id"])
        self.assertEqual((code, len(self.calls())), (1, 1))
        self.assertIn("jig launch --resume", shown)
