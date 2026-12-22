"""Tests for `jig grill` with a fake host: from a terminal, from a running session, and after things go wrong."""
import glob
import os
import subprocess
import sys

from fake_host import CORE, SESSION_VARS, Project, build, save_session, write

SETTINGS = os.path.join(CORE, "skills", "setup-workflow", "scripts", "settings.py")
IDEA = """Add "gift" orders; don't break $HOME or `ls`
  -- second line, with a \\ and a tab\there

last line é"""


def setUpModule():
    build()


class Grill(Project):
    def one_call(self):
        [call] = self.calls()
        return call


class Start(Grill):
    def test_a_terminal_launch_starts_the_host_once_with_the_idea_intact(self):
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                if os.path.exists(self.log):
                    os.remove(self.log)
                code, shown = self.terminal("grill", "--host", host, IDEA)
                self.assertEqual(code, 0, shown)
                call = self.one_call()
                self.assertEqual((call["host"], call["cwd"]), (host, self.root))
                self.assertTrue(call["prompt"].endswith("\n\n" + IDEA), call["prompt"])
                record = next(r for r in self.records() if r["host"] == host)
                self.assertEqual((record["session"], record["status"]), (call["session"], "ended"))
                self.assertIn(f"jig grill --resume {record['id']}", shown)

    def test_claude_gets_the_launch_id_as_its_session_id_and_codex_gets_it_in_the_prompt(self):
        self.terminal("grill", "--host", "claude", "x")
        self.terminal("grill", "--host", "codex", "x")
        claude, codex = self.calls()
        ids = {r["host"]: r["id"] for r in self.records()}
        self.assertEqual(claude["args"], ["--session-id", ids["claude"], "--", claude["prompt"]])
        self.assertEqual(codex["args"], ["--", codex["prompt"]])
        self.assertEqual(codex["prompt"].splitlines()[0], f"Jig launch {ids['codex']}")

    def test_a_running_session_is_reused_and_gets_the_same_brief(self):
        for host, variable in SESSION_VARS.items():
            with self.subTest(host=host):
                self.terminal("grill", "--host", host, IDEA)
                launched, before = self.calls()[-1]["prompt"], len(self.calls())
                r = self.piped("grill", IDEA, **{variable: "live-session"})
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(len(self.calls()), before, "a running session must not start another")
                self.assertEqual(r.stdout.split("\n", 1)[1], launched.split("\n", 1)[1] + "\n")
                mine, joined = sorted((r for r in self.records() if r["host"] == host), key=lambda r: r["status"])
                self.assertEqual((joined["session"], joined["status"]), ("live-session", "joined"))
                for key in ("host", "mode", "role", "run", "worktree", "text"):
                    self.assertEqual(mine[key], joined[key], key)

    def test_a_running_session_still_gets_its_brief_when_the_launch_cannot_be_saved(self):
        write(self.data, "a file where the folder should be")
        r = self.piped("grill", "x", CODEX_THREAD_ID="live")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.endswith("\n\nx\n"))
        self.assertIn("not saved", r.stderr)

    def test_the_brief_names_the_grill_skill_and_the_projects_additions(self):
        prompt = self.piped("grill", "x", CODEX_THREAD_ID="live").stdout
        steps = subprocess.run([sys.executable, SETTINGS, "steps", "grill", "--paths"], cwd=self.root, env=self.env,
                               capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(len(steps), 2)
        self.assertEqual([line[2:] for line in prompt.splitlines() if line.startswith("- ")], steps)
        self.assertIn(os.path.join(self.home, "skills", "grilling", "SKILL.md"), prompt)
        self.assertIn("Don't create or publish a ticket", prompt)

    def test_the_projects_own_grilling_skill_wins(self):
        own = os.path.join(self.root, ".claude", "skills", "grilling", "SKILL.md")
        write(own, "ours\n")
        self.assertIn(own, self.piped("grill", "x", CODEX_THREAD_ID="live").stdout)

    def test_a_missing_skill_or_addition_stops_before_anything_starts(self):
        skills = os.path.join(self.home, "skills")
        for path, said in ((os.path.join(self.root, "docs", "pack grill.md"), "docs/pack grill.md"),
                           (os.path.join(skills, "pack-questions", "SKILL.md"), "pack-questions"),
                           (os.path.join(skills, "grilling", "SKILL.md"), "grilling")):
            os.remove(path)
            code, shown = self.terminal("grill", "--host", "claude", "x")
            self.assertEqual((code, self.records()), (1, []))
            self.assertIn(said, shown)

    def test_the_grill_skills_never_need_the_jig_command(self):
        for skill in ("grilling", "grill-me", "grill-with-docs"):
            with open(os.path.join(CORE, "skills", skill, "SKILL.md")) as f:
                self.assertNotRegex(f.read(), r"`?jig (grill|launch)\b")

    def test_wrong_usage_starts_nothing(self):
        for args in ([], ["  "], ["add", "gifts"], ["--hots", "claude", "x"], ["--host"], ["x", "--resume", "y"],
                     ["--host", "claude", "--resume", "y"]):
            with self.subTest(args=args):
                code, shown = self.terminal("grill", *args)
                self.assertEqual(code, 2, shown)
        self.assertEqual((self.calls(), self.records()), ([], []))

    def test_an_idea_that_looks_like_an_option_goes_after_two_dashes(self):
        self.terminal("grill", "--host", "codex", "--", "--dry-run for all")
        self.assertTrue(self.one_call()["prompt"].endswith("\n\n--dry-run for all"))

    def test_an_idea_too_long_for_a_command_line_is_refused(self):
        code, shown = self.terminal("grill", "--host", "codex", "x" * 100_001)
        self.assertEqual((code, self.calls(), self.records()), (1, [], []))
        self.assertIn("too long", shown)


class ChooseHost(Grill):
    def test_the_only_host_set_up_is_used(self):
        for host in ("claude", "codex"):
            self.install(host)
            self.assertEqual(self.terminal("grill", f"for {host}")[0], 0)
        self.assertEqual([c["host"] for c in self.calls()], ["claude", "codex"])

    def test_two_hosts_are_asked_about(self):
        for typed, host in (("2\n", "codex"), ("claude\n", "claude"), ("nope\n1\n", "claude")):
            code, shown = self.terminal("grill", f"idea {typed!r}", typed=typed)
            self.assertEqual((code, self.calls()[-1]["host"]), (0, host), shown)
        self.assertEqual(len(self.calls()), 3)

    def test_an_empty_answer_cancels(self):
        code, shown = self.terminal("grill", "x", typed="\n")
        self.assertEqual((code, self.calls(), self.records()), (130, [], []))
        self.assertIn("nothing was started", shown)

    def test_a_missing_host_is_reported_and_never_swapped(self):
        self.install("claude")
        code, shown = self.terminal("grill", "--host", "codex", "x")
        self.assertEqual((code, self.calls(), self.records()), (1, [], []))
        self.assertIn("codex is not installed", shown)

    def test_no_host_and_an_unknown_host(self):
        self.assertIn("not a host", self.terminal("grill", "--host", "other", "x")[1])
        self.install()
        self.assertIn("no host is installed", self.terminal("grill", "x")[1])
        self.assertEqual(self.records(), [])

    def test_without_a_terminal_or_a_session_nothing_starts(self):
        for args, env in ((["--host", "claude"], {}), (["--host", "codex"], {"CLAUDE_CODE_SESSION_ID": "live"})):
            r = self.piped("grill", *args, "x", **env)
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertIn("terminal", r.stderr)
        self.assertEqual((self.calls(), self.records()), ([], []))

    def test_a_session_inside_two_hosts_has_to_name_one(self):
        both = {v: "live" for v in SESSION_VARS.values()}
        self.assertIn("--host", self.piped("grill", "x", **both).stderr)
        self.assertEqual(self.piped("grill", "--host", "codex", "x", **both).returncode, 0)
        self.assertEqual(self.record()["host"], "codex")


class Interrupted(Grill):
    def test_a_host_that_stops_early_can_be_resumed_in_its_own_session(self):
        for host, resumed in (("claude", ["--resume"]), ("codex", ["resume"])):
            with self.subTest(host=host):
                code, shown = self.terminal("grill", "--host", host, f"x {host}", FAKE_EXIT="3")
                first = self.calls()[-1]
                record = next(r for r in self.records() if r["host"] == host)
                self.assertEqual(code, 3)
                self.assertIn(f"jig grill --resume {record['id']}", shown)
                self.assertEqual(self.terminal("grill", "--resume", record["id"])[0], 0)
                self.assertEqual(self.calls()[-1]["args"], [*resumed, first["session"]])

    def test_a_host_killed_by_a_signal_reads_as_cancelled(self):
        process, _ = self.open_terminal("grill", "--host", "codex", "x", FAKE_HANG="1")
        self.wait_for(self.calls)
        self.kill_host()
        self.assertEqual(process.wait(timeout=20), 130)
        self.assertEqual(self.record()["status"], "ended")

    def test_a_closed_grill_with_two_sessions_is_reported_instead_of_guessed(self):
        process, _ = self.open_terminal("grill", "--host", "codex", "x", FAKE_HANG="1")
        self.wait_for(self.calls)
        os.environ["CODEX_HOME"] = self.env["CODEX_HOME"]
        self.addCleanup(os.environ.pop, "CODEX_HOME")
        save_session("codex", "01a29e4c-0000-7000-8000-000000000009", self.calls()[0]["prompt"])
        self.kill_host()
        self.assertEqual(process.wait(timeout=20), 1)
        self.assertEqual((self.record()["status"], self.record()["session"]), ("launched", None))

    def test_a_lost_launch_is_found_and_reopened_instead_of_started_again(self):
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                for path in [self.log, *glob.glob(os.path.join(self.data, "launches", "*.json"))]:
                    if os.path.exists(path):
                        os.remove(path)
                self.kill_jig(self.open_terminal("grill", "--host", host, "x", FAKE_HANG="1")[0])
                self.assertEqual((self.record()["status"], self.record()["session"]), ("launched", None))
                code, shown = self.terminal("grill", "x")
                self.assertEqual(code, 0, shown)
                first, second = self.calls()
                self.assertEqual((second["host"], second["session"]), (host, first["session"]))
                self.assertIn("resume", " ".join(second["args"]))
                self.assertEqual(self.record()["status"], "ended")

    def test_a_lost_launch_still_running_is_left_alone(self):
        self.kill_jig(self.open_terminal("grill", "--host", "claude", "x", FAKE_HANG="1")[0], also_host=False)
        for args in (["x"], ["--resume", self.record()["id"]]):
            code, shown = self.terminal("grill", *args)
            self.assertEqual((code, len(self.calls())), (1, 1))
            self.assertIn("still running", shown)

    def test_a_lost_launch_does_not_block_another_idea(self):
        self.kill_jig(self.open_terminal("grill", "--host", "codex", "x", FAKE_HANG="1", FAKE_UNSAVED="1")[0])
        self.assertEqual(self.terminal("grill", "--host", "codex", "y")[0], 0)
        self.assertTrue(self.calls()[1]["prompt"].endswith("\n\ny"))

    def test_a_lost_claude_launch_with_no_session_is_reported_and_not_retried(self):
        self.kill_jig(self.open_terminal("grill", "--host", "claude", "x", FAKE_HANG="1", FAKE_UNSAVED="1")[0])
        code, shown = self.terminal("grill", "x")
        self.assertEqual((code, len(self.calls())), (1, 1))
        self.assertIn("no session", shown)

    def test_a_lost_launch_with_no_session_or_two_is_reported_and_not_retried(self):
        self.kill_jig(self.open_terminal("grill", "--host", "codex", "x", FAKE_HANG="1", FAKE_UNSAVED="1")[0])
        code, shown = self.terminal("grill", "x")
        self.assertEqual((code, len(self.calls())), (1, 1))
        self.assertIn("no session", shown)
        self.assertIn(self.record()["id"], shown)
        call = self.calls()[0]
        os.environ["CODEX_HOME"] = self.env["CODEX_HOME"]
        self.addCleanup(os.environ.pop, "CODEX_HOME")
        for n in (1, 2):
            save_session("codex", f"01a29e4c-0000-7000-8000-00000000000{n}", call["prompt"])
        code, shown = self.terminal("grill", "x")
        self.assertEqual((code, len(self.calls())), (1, 1))
        self.assertIn("2 sessions", shown)

    def test_a_session_that_only_quotes_the_launch_is_not_the_launch(self):
        self.kill_jig(self.open_terminal("grill", "--host", "codex", "x", FAKE_HANG="1")[0])
        os.environ["CODEX_HOME"] = self.env["CODEX_HOME"]
        self.addCleanup(os.environ.pop, "CODEX_HOME")
        first = self.calls()[0]
        save_session("codex", "01a29e4c-0000-7000-8000-000000000009", "I ran it and saw:\n" + first["prompt"])
        self.assertEqual(self.terminal("grill", "x")[0], 0)
        self.assertEqual(self.calls()[1]["session"], first["session"])

    def test_a_host_that_never_saved_a_session_can_be_started_again(self):
        code, shown = self.terminal("grill", "--host", "codex", "x", FAKE_UNSAVED="1", FAKE_EXIT="1")
        self.assertEqual((code, self.record()["status"]), (1, "failed"))
        self.assertNotIn("--resume", shown)
        self.assertEqual(self.terminal("grill", "--resume", self.record()["id"])[0], 1)
        self.assertEqual(self.terminal("grill", "--host", "codex", "x")[0], 0)
        self.assertEqual(len(self.calls()), 2)

    def test_a_finished_grill_does_not_block_a_new_one_with_the_same_idea(self):
        for _ in range(2):
            self.terminal("grill", "--host", "claude", "x")
        first, second = self.calls()
        self.assertNotEqual(first["session"], second["session"])

    def test_resume_never_moves_to_another_host_and_refuses_what_it_cannot_read(self):
        self.terminal("grill", "--host", "codex", "x")
        launch = self.record()["id"]
        self.install("claude")
        code, shown = self.terminal("grill", "--resume", launch)
        self.assertEqual((code, len(self.calls())), (1, 1))
        self.assertIn("codex is not installed", shown)
        for name in ("no-such-launch", "../launches/" + launch, ""):
            code, shown = self.terminal("grill", "--resume", name)
            self.assertEqual(code, 1)
            self.assertIn("no launch", shown)
        path = os.path.join(self.data, "launches", launch + ".json")
        for text, said in (("{", "not valid JSON"), ('{"version": 2}', "newer jig"), ('{"version": 1}', "can read")):
            write(path, text)
            code, shown = self.terminal("grill", "--resume", launch)
            self.assertEqual(code, 1)
            self.assertIn(path, shown)
            self.assertIn(said, shown)
