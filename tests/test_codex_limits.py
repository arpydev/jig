"""What Codex may touch, and when the developer's one-use override is spent."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import re
import shutil
import subprocess
import threading
import time
import unittest

import jig_binary
import test_codex_guard
from test_codex_guard import SCRIPT


STAGE = SCRIPT.parents[1] / "skills/implement/scripts/stage.py"
SESSION = '--session "$CODEX_THREAD_ID"'


def patch(*body):
    return "\n".join(["*** Begin Patch", *body, "*** End Patch"])


def add(path, line="+x = 1"):
    return patch(f"*** Add File: {path}", line)


class CodexLimits(test_codex_guard.GuardBase):
    def setUp(self):
        super().setUp()
        self.log = self.root / "overrides.jsonl"
        self.env["JIG_OVERRIDES_LOG"] = str(self.log)
        self.runs = self.repo / "data/runs"
        self.runs.mkdir(parents=True)

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
                       cwd=self.repo, check=True, capture_output=True)

    def edit(self, text, **fields):
        return self.call(text, "apply_patch", **fields)

    def refused(self, text, **fields):
        return self.denied(text, "apply_patch", **fields)

    def say(self, prompt):
        self.call(event="UserPromptSubmit", prompt=prompt)

    def uses(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def state(self, **fields):
        owner = {"host": "codex", "worktree": str(self.repo)} | fields.pop("owner", {})
        (self.runs / "ex-implement.json").write_text(json.dumps({"sessions": ["parent"], "owner": owner} | fields))

    def test_patches_from_outside_the_project(self):
        self.say("adhoc")
        outside = dict(cwd=str(self.root))
        moved = patch("*** Update File: a.py", "*** Move to: project/a.py", "@@", "+x = 1")
        for text in (add("project/a.py"), add(self.repo / "a.py"), moved):
            self.assertIn("own folder", self.refused(text, **outside))
        self.assertEqual(self.edit(add("elsewhere/a.py"), **outside), {})
        self.assertEqual(self.edit("not a patch", **outside), {})
        self.assertEqual(self.call(tool="apply_patch", tool_input={}, **outside), {})

    def test_the_stage_end_can_be_written_from_a_linked_worktree(self):
        self.git("commit", "-q", "--allow-empty", "-m", "initial")
        self.git("worktree", "add", "-q", "../linked", "-b", "topic")
        linked = self.root / "linked"
        env = {key: value for key, value in self.env.items() if key != "CLAUDECODE"}
        env["JIG_BIN_DIR"] = jig_binary.FOLDER

        def stage(*args):
            return subprocess.run(["python3", STAGE, *args, "--session", "parent"], cwd=linked, env=env,
                                  capture_output=True, text=True)

        jig_binary.setUpModule()
        started = stage("start", "ex")
        self.assertEqual(started.returncode, 0, started.stderr)
        state = self.runs / "ex-implement.json"
        state.write_text(json.dumps(json.loads(state.read_text()) | {"phase": "build", "stage": "B"}))
        advance = f"python3 {STAGE} advance ex deploy {SESSION} --to codex"
        (self.runs.parent / "grades.md").write_text("**Current autonomy level: 1.**")
        self.assertEqual(self.call(advance, cwd=str(linked)), {})
        (self.root / "shortcut").symlink_to(linked)
        self.assertEqual(self.call(advance, cwd=str(self.root / "shortcut")), {})
        result = subprocess.run([jig_binary.BINARY, "advance", "ex", "deploy", "--approved", "--to", "codex"], cwd=linked,
                                env=dict(env, JIG_SESSION_ID="parent"), capture_output=True, text=True)
        named = re.search(r"Overwrite (\S+-handoff\.md)", result.stderr)
        self.assertTrue(named, result.stdout + result.stderr)
        self.assertEqual(self.edit(add(named.group(1), "+next"), cwd=str(linked)), {})
        self.assertEqual(self.edit(add(self.runs / "ex.md", "+note"), cwd=str(linked)), {})
        for name in ("other-handoff.md", "other.md", "ex-implement.json", "ex-review.md"):
            self.assertIn("Outside working directory", self.refused(add(self.runs / name), cwd=str(linked)))
        (self.runs / "ex.md").unlink()
        (self.runs / "ex.md").symlink_to(self.root / "elsewhere.md")
        self.assertIn("Outside working directory", self.refused(add(self.runs / "ex.md"), cwd=str(linked)))

    def test_run_state_files_are_protected(self):
        self.say("adhoc")
        for name in ("s-state.json", "s-plan.json", "s-proof.json"):
            self.assertIn("Protected run state", self.refused(add(f"data/runs/{name}", "+{}")))
        self.state(phase="plan")
        self.assertEqual(self.edit(add("data/runs/ex-plan.json", "+{}")), {})
        self.assertEqual(self.edit(add("data/runs/ex-proof.json", "+{}")), {})
        self.assertIn("Protected run state", self.refused(add("data/runs/ex-state.json", "+{}")))

    def test_a_run_named_like_a_grade_cannot_write_that_grade(self):
        self.say("adhoc")
        self.state(phase="build")
        (self.runs / "ex-implement.json").rename(self.runs / "ex-grade-implement.json")
        self.assertIn("Protected run state", self.refused(add("data/runs/ex-grade.md", "+A")))
        self.assertEqual(self.edit(add("data/runs/ex-grade-handoff.md", "+next")), {})

    def test_padded_paths_are_refused(self):
        self.say("adhoc")
        self.assertIn("guard unavailable", self.refused(add(" a.py")))

    def test_git_folder_is_protected(self):
        self.say("adhoc")
        self.assertIn("Outside working directory", self.refused(add(".git/hooks/pre-push", "+exit 0")))

    def test_one_override_covers_one_whole_patch(self):
        both = patch("*** Add File: a.py", "+x = 1", "*** Add File: b.py", "+y = 1")
        self.say("override run-guard example")
        self.assertEqual(self.edit(both), {})
        self.assertEqual(len(self.uses()), 1)
        self.assertIn("run-guard", self.refused(both))

    def test_calls_sent_together_share_one_override(self):
        self.say("override run-guard example")
        allowed = []

        def send(name):
            allowed.append(self.edit(add(name)) == {})

        calls = [threading.Thread(target=send, args=(f"{index}.py",)) for index in range(8)]
        for call in calls:
            call.start()
        for call in calls:
            call.join()
        self.assertEqual((len(allowed), sum(allowed), len(self.uses())), (8, 1, 1))

    def test_an_override_taken_while_a_call_waits_denies_it(self):
        self.say("override run-guard example")
        marker = self.home / "run-sessions/parent.json"
        lock = marker.with_name("parent.json.lock")
        with ThreadPoolExecutor() as pool, lock.open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            held.write("held")
            held.flush()
            waiting = pool.submit(self.refused, add("a.py"))
            deadline = time.time() + 20
            while lock.stat().st_size and not waiting.done() and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(lock.stat().st_size, 0, "the call never reached the lock")
            marker.write_text("{}")
            fcntl.flock(held, fcntl.LOCK_UN)
            self.assertIn("already used", waiting.result())
        self.assertEqual(self.uses(), [])

    def test_a_denied_call_keeps_the_override(self):
        self.say("override run-guard example")
        self.assertIn("Unsupported shell command", self.denied("git commit -m test"))
        self.assertIn("comment-guard", self.refused(add("a.py", "+# note")))
        self.assertEqual(self.uses(), [])
        self.assertEqual(self.edit(add("a.py")), {})
        self.assertEqual(len(self.uses()), 1)
        self.assertIn("run-guard", self.refused(add("a.py")))

    def test_the_start_command_names_its_session_flag(self):
        self.assertIn('start ex --session "$CODEX_THREAD_ID"', self.denied(f"python3 {STAGE} start ex"))
        self.assertNotIn("--session", self.denied("touch file"))

    def test_only_the_owner_advances_from_its_worktree(self):
        (self.runs.parent / "grades.md").write_text("**Current autonomy level: 1.**")
        advance = f"python3 {STAGE} advance ex deploy {SESSION} --to codex"
        self.state(phase="build")
        self.assertEqual(self.call(advance), {})
        for owner in ({"worktree": str(self.root / "linked")}, {"host": "claude"}):
            self.state(phase="build", owner=owner)
            self.assertIn("Unsupported workflow transition", self.denied(advance))
        self.state(phase="build")
        for skip in ("review --session parent --to claude", "review --session parent --to codex"):
            self.assertIn("Unsupported workflow transition", self.denied(f"python3 {STAGE} advance ex {skip}"))

    def test_only_the_owner_saves_what_is_done_from_its_worktree(self):
        done = f"python3 {STAGE} done ex 'Domain layer - make test passes' {SESSION}"
        self.state(phase="build")
        self.assertEqual(self.call(done), {})
        for refused in (f"python3 {STAGE} done ex {SESSION}", f"python3 {STAGE} done ex a b {SESSION}",
                        f"python3 {STAGE} done ex a --session other"):
            self.assertIn("Unsupported workflow transition", self.denied(refused))
        for owner in ({"worktree": str(self.root / "linked")}, {"host": "claude"}):
            self.state(phase="build", owner=owner)
            self.assertIn("Unsupported workflow transition", self.denied(done))

    def test_only_the_owner_saves_the_criteria_from_its_worktree(self):
        command = f"python3 {STAGE} criteria ex"
        criteria = f"{command} notes/criteria.md {SESSION}"
        for phase in ("grill", "build"):
            self.state(phase=phase)
            self.assertEqual(self.call(criteria), {})
        for refused in (f"{command} {SESSION}", f"{command} a.md b.md {SESSION}", f"{command} a.md --session other",
                        f"{command} a.md {SESSION} --oversized", f"{command} --oversized {SESSION}",
                        f"{command} --oversized a.md {SESSION}", f"python3 {STAGE} start ex {SESSION} --oversized"):
            with self.subTest(refused=refused):
                self.assertIn("Unsupported workflow transition", self.denied(refused))
        self.denied(f"{command} a.md")
        for extra in ("; touch x", " && touch x", " > x", " | cat", "\ntouch x", ";x", "&&x", ">x", "|x", "$(x)", "*"):
            with self.subTest(extra=extra):
                self.denied(criteria + extra)
                self.denied(f"{command} a.md{extra} {SESSION}")
        for owner in ({"worktree": str(self.root / "linked")}, {"host": "claude"}):
            self.state(phase="build", owner=owner)
            self.assertIn("Unsupported workflow transition", self.denied(criteria))
        self.state(phase="build", sessions=["other"])
        self.assertIn("Unsupported workflow transition", self.denied(criteria))

    def test_a_worker_transcript_is_not_the_developer_session(self):
        for marker in ("agent_id", "agent_nickname"):
            meta = {"id": "parent", "source": "cli", marker: "worker"}
            self.transcript.write_text(json.dumps({"type": "session_meta", "payload": meta}) + "\n")
            self.assertIn("Unconfirmed session transcript", self.denied())

    def test_a_missing_core_outbound_check_blocks(self):
        checks = self.home / "hooks/outbound-checks"
        checks.mkdir(parents=True)
        for name in ("public-push", "knowledge", "brevity"):
            (checks / f"{name}.py").write_text("")
        self.assertEqual(self.call(), {})
        (checks / "brevity.py").unlink()
        self.assertIn("guard unavailable", self.denied())

    def test_startup_reports_a_repository_off_its_default_branch(self):
        self.git("checkout", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "initial")
        self.git("checkout", "-q", "-b", "topic")
        self.assertIn("is on topic, not main", self.call(event="SessionStart")["additionalContext"])

    def test_a_path_holding_a_line_separator_is_refused(self):
        self.say("adhoc")
        for separator in "\x0c\x0b\r\x85\u2028\x1c":
            with self.subTest(separator=separator):
                self.refused(add(f"a{separator}+/../.claude/workflow.json"))
        self.assertEqual(self.edit(add("a.py").replace("\n", "\r\n")), {})

    def test_project_settings_need_the_developer(self):
        self.say("adhoc")
        for name in ("workflow.json", "settings.json", "settings.local.json"):
            with self.subTest(name=name):
                self.assertIn("developer review", self.refused(add(f".claude/{name}")))

    def test_the_checkout_running_the_guard_cannot_patch_it(self):
        core = SCRIPT.parents[1]
        for folder in ("scripts", "hooks", "skills"):
            shutil.copytree(core / folder, self.repo / folder, ignore=shutil.ignore_patterns("__pycache__"))
        own = dict(script=self.repo / "scripts/codex_guard.py")
        self.call(event="UserPromptSubmit", prompt="adhoc", **own)
        for name in ("scripts/codex_guard.py", "scripts/tempfile.py", "hooks/git-guard.py",
                     "skills/implement/scripts/stage.py"):
            with self.subTest(name=name):
                self.assertIn("linked worktree", self.refused(add(name), **own))
        self.assertEqual(self.edit(add("docs/a.py"), **own), {})

    def test_only_a_developer_thread_is_accepted(self):
        for source in ("automation", "memory_consolidation", None):
            meta = {"id": "parent", "source": "cli", "thread_source": source}
            self.transcript.write_text(json.dumps({"type": "session_meta", "payload": meta}) + "\n")
            self.assertIn("Unconfirmed session transcript", self.denied())

    def test_a_comment_that_only_moves_is_kept(self):
        self.say("adhoc")
        moved = patch("*** Update File: a.py", "@@", "-# keep", "-x = 1", "+if y:", "+    # keep", "+    x = 1")
        self.assertEqual(self.edit(moved), {})

    def test_an_unmapped_tool_says_so(self):
        self.assertIn("Unsupported tool", self.denied(tool="update_plan", tool_input={}))


if __name__ == "__main__":
    unittest.main()
