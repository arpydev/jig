import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

import jig_binary


CORE = Path(__file__).resolve().parents[1]
SETUP = CORE / "scripts/codex_setup.py"


class CodexSetup(unittest.TestCase):
    def setUp(self):
        jig_binary.built()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "codex home"
        self.home.mkdir()
        self.config = self.home / "hooks.json"
        self.original = {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "true"}]}]}}
        self.config.write_text(json.dumps(self.original))
        self.env = dict(os.environ, CODEX_HOME=str(self.home), HOME=str(self.root),
                        CLAUDE_HOME=str(self.root / ".claude"), CODEX_THREAD_ID="sample",
                        JIG_BIN_DIR=jig_binary.FOLDER)
        self.repo = self.root / "other project"
        self.git(self.root, "init", "-q", str(self.repo))
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/workflow.json").write_text('{"runData":"runs"}')

    def git(self, cwd, *args):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
                       cwd=cwd, check=True, capture_output=True, env=self.env)

    def setup_cli(self, action, repo=None, script=SETUP, status=0):
        result = subprocess.run([sys.executable, "-I", script, action], cwd=repo or self.repo,
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def commands(self):
        return [item["command"] for group in json.loads(self.config.read_text())["hooks"]["PreToolUse"]
                for item in group["hooks"] if item["command"] != "true"]

    def test_opt_in(self):
        saved = [self.home / "config.toml", self.root / ".claude/settings.json",
                 self.root / ".claude/workflow-packs", self.root / ".claude/preferences.md",
                 self.repo / "runs/runs/sample-implement.json"]
        for path in saved:
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text("preserve")
        pack = self.root / "installed pack"
        pack.mkdir()
        (self.root / ".claude/workflow-packs").write_text(str(pack))
        before = {path: path.read_bytes() for path in saved}
        report = self.setup_cli("install")
        self.assertIn("/hooks", report)
        for limit in ("approval before an outward action", "commits and pushes", "commands run from outside",
                      "unattended"):
            self.assertIn(limit, report)
        first = self.config.read_bytes()
        self.setup_cli("install")
        self.assertEqual(first, self.config.read_bytes())
        self.assertEqual(len(self.commands()), 1)
        self.assertIn(str(self.repo), shlex.split(self.commands()[0]))
        self.assertEqual(set(json.loads(first)["hooks"]),
                         {"SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse"})
        self.setup_cli("remove")
        self.setup_cli("remove")
        self.assertEqual(json.loads(self.config.read_text()), self.original)
        for path in saved:
            self.assertEqual(path.read_bytes(), before[path])

    def replay(self, command, repo, tool="pwd", source="cli", **fields):
        transcript = self.root / "events"
        transcript.write_text(json.dumps({"type": "session_meta", "payload": {"id": "sample", "source": source, "thread_source": "user"}}))
        payload = dict(hook_event_name="PreToolUse", cwd=str(repo), session_id="sample",
                       transcript_path=str(transcript), tool_name="Bash", tool_input={"command": tool})
        result = subprocess.run(shlex.split(command), input=json.dumps(payload | fields), text=True,
                                cwd=repo, env=self.env, capture_output=True, check=True)
        return json.loads(result.stdout or "{}").get("hookSpecificOutput", {})

    def test_desktop_hook_identity(self):
        self.setup_cli("install")
        command, = self.commands()
        self.env.pop("CODEX_THREAD_ID")
        self.env.pop("CODEX_SESSION_ID", None)
        path = self.home / "sessions/2026/12/21/rollout-date-sample.jsonl"
        path.parent.mkdir(parents=True)
        meta = dict(id="sample", session_id="sample", source="vscode", thread_source="agent_created_thread")

        def replay(**fields):
            path.write_text(json.dumps(dict(type="session_meta", payload=meta)) + "\n")
            return self.replay(command, self.repo, transcript_path=str(path), **fields)

        self.assertEqual(replay(), {})
        self.assertIn("Unsupported shell", replay(tool="touch jig-smoke")["permissionDecisionReason"])
        self.assertIn("Worker", replay(agent_id="worker")["permissionDecisionReason"])
        self.assertIn("transcript", self.replay(command, self.repo)["permissionDecisionReason"])
        for change in (dict(thread_source="subagent"), dict(id="other"), dict(source="exec")):
            original = meta.copy()
            meta.update(change)
            self.assertEqual(replay()["permissionDecision"], "deny")
            meta = original
        self.env["CODEX_THREAD_ID"] = "different"
        self.assertIn("mismatch", replay()["permissionDecisionReason"])

    def test_scoped_delivery(self):
        self.setup_cli("install")
        other, = self.commands()
        self.assertEqual(self.replay(other, CORE, "touch denied"), {})
        self.setup_cli("install", CORE)
        other, jig = self.commands()
        self.assertEqual(self.replay(jig, self.repo, "touch denied"), {})
        self.assertEqual(self.replay(jig, CORE, "touch denied")["permissionDecision"], "deny")
        linked = self.root / "linked"
        linked.mkdir()
        gitdir = self.repo / ".git/worktrees/linked"
        gitdir.mkdir(parents=True)
        (gitdir / "commondir").write_text("../..")
        (linked / ".git").write_text(f"gitdir: {gitdir}\n")
        self.assertEqual(self.replay(other, linked), {})
        for fields in [dict(source="exec"), dict(agent_id="worker"), dict(transcript_path=None)]:
            self.assertEqual(self.replay(other, linked, **fields)["permissionDecision"], "deny")
        self.setup_cli("remove", CORE)
        self.assertEqual(self.commands(), [other])

    def test_patches_reach_the_project_from_outside_it(self):
        self.setup_cli("install")
        command, = self.commands()

        def edit(path):
            text = f"*** Begin Patch\n*** Add File: {path}\n+x = 1\n*** End Patch"
            return self.replay(command, self.root, tool_name="apply_patch", tool_input={"command": text})

        self.assertIn("own folder", edit("other project/a.py").get("permissionDecisionReason", ""))
        self.assertIn("own folder", edit(self.repo / "a.py").get("permissionDecisionReason", ""))
        self.assertEqual(edit("elsewhere/a.py"), {})
        settings = self.repo / ".claude/workflow.json"
        settings.write_text(json.dumps({"runData": str(self.root / "shared/runs")}))
        self.assertIn("own folder", edit("shared/runs/grades.md").get("permissionDecisionReason", ""))
        self.assertEqual(edit("shared/other.md"), {})
        settings.write_text("{")
        self.assertEqual(edit("elsewhere/a.py"), {})

    def test_changed_workflow_scripts_need_a_fresh_registration(self):
        copy = self.root / "jig"
        for folder in ("scripts", "hooks", "skills"):
            shutil.copytree(CORE / folder, copy / folder, ignore=shutil.ignore_patterns("__pycache__"))
        self.setup_cli("install", script=copy / "scripts/codex_setup.py")
        command, = self.commands()
        self.assertEqual(self.replay(command, self.repo), {})
        for name in ("grade-run/scripts/ledger.py", "implement/scripts/stage.py", "implement/scripts/worktree.py",
                     "implement-spec/scripts/drive.py", "diagram/scripts/compare.mjs", "knowledge-map/scripts/knowledge.py", "retro/scripts/log.py",
                     "setup-workflow/scripts/ratchet.py", "setup-workflow/scripts/settings.py",
                     "../hooks/outbound-runner.py", "../hooks/override.py", "../scripts/codex_guard.py",
                     "../scripts/codex_setup.py"):
            with self.subTest(name=name):
                script = copy / "skills" / name
                original = script.read_bytes()
                script.write_bytes(original + b"\n")
                self.assertIn("Stale Jig registration",
                              self.replay(command, self.repo).get("permissionDecisionReason", ""))
                script.write_bytes(original)
        self.assertEqual(self.replay(command, self.repo), {})
        for name in ("codex_events.py", "codex_workers.py"):
            with self.subTest(name=name):
                script = copy / "scripts" / name
                original = script.read_bytes()
                script.write_text("broken(")
                self.assertEqual(self.replay(command, self.repo).get("permissionDecision"), "deny")
                self.assertEqual(self.replay(command, self.root), {})
                script.write_bytes(original)

    def test_pack_hooks_that_codex_skips_are_listed(self):
        pack = self.root / "extra-pack"
        (pack / "hooks").mkdir(parents=True)
        (pack / "hooks/hooks.json").write_text(json.dumps({"files": ["deploy-guard.py"]}))
        home = Path(self.env["CLAUDE_HOME"])
        home.mkdir(parents=True, exist_ok=True)
        (home / "workflow-packs").write_text(f"{pack}\n")
        self.assertIn("extra-pack/deploy-guard.py", self.setup_cli("install"))
        self.assertIn("extra-pack/deploy-guard.py", self.setup_cli("doctor", status=1))

    def test_a_symlinked_hook_file_is_left_alone(self):
        target = self.root / "dotfiles.json"
        self.config.rename(target)
        self.config.symlink_to(target)
        self.assertIn("symlinked", self.setup_cli("install", status=1))
        self.assertTrue(self.config.is_symlink())
        self.assertEqual(json.loads(target.read_text()), self.original)

    def test_local_update(self):
        upstream = self.root / "upstream"
        for folder in ("scripts", "hooks", "skills/implement-spec/scripts"):
            shutil.copytree(CORE / folder, upstream / folder, ignore=shutil.ignore_patterns("__pycache__"))
        self.git(upstream, "init", "-q")
        self.git(upstream, "add", ".")
        self.git(upstream, "commit", "-qm", "initial")
        clone = self.root / "clone"
        self.git(self.root, "clone", "-q", str(upstream), str(clone))
        cli = clone / "scripts/codex_setup.py"
        self.setup_cli("install", script=cli)
        old, = self.commands()
        self.assertEqual(self.replay(old, self.repo), {})
        first = self.config.read_bytes()
        self.env["CODEX_HOME"] = str(self.root / "second")
        self.setup_cli("update", script=cli, status=1)
        self.assertFalse((self.root / "second/hooks.json").exists())
        self.setup_cli("install", script=cli)
        self.env["CODEX_HOME"] = str(self.home)
        with (upstream / "scripts/codex_events.py").open("a") as stream:
            stream.write("\n")
        self.git(upstream, "commit", "-qam", "update")
        self.git(clone, "pull", "--ff-only")
        self.assertEqual(self.replay(old, self.repo)["permissionDecision"], "deny")
        self.setup_cli("update", script=cli)
        new, = self.commands()
        self.assertNotEqual(old, new)
        self.assertNotEqual(self.config.read_bytes(), first)
        self.assertEqual(self.replay(new, self.repo), {})
        self.assertIn(old, (self.root / "second/hooks.json").read_text())

    def installed_jig(self, *folder):
        program = self.root.joinpath(*folder, "jig")
        program.parent.mkdir(parents=True)
        shutil.copy2(jig_binary.BINARY, program)
        return program

    def test_a_different_or_missing_jig_is_denied(self):
        program = self.installed_jig("tools")
        self.env["JIG_BIN_DIR"] = str(program.parent)
        self.setup_cli("install")
        command, = self.commands()
        self.assertEqual(self.replay(command, self.repo), {})
        with program.open("ab") as stream:
            stream.write(b"\0")
        self.assertIn("Stale Jig registration", self.replay(command, self.repo)["permissionDecisionReason"])
        self.setup_cli("update")
        command, = self.commands()
        self.assertEqual(self.replay(command, self.repo), {})
        program.unlink()
        self.assertEqual(self.replay(command, self.repo)["permissionDecision"], "deny")
        self.assertIn("jig", self.setup_cli("update", status=1))

    def test_doctor_replays_with_the_jig_in_the_real_home(self):
        self.installed_jig(".jig", "bin")
        self.env["JIG_BIN_DIR"] = ""
        self.setup_cli("install")
        self.assertIn("offline replay passed", self.setup_cli("doctor", status=1))

    def test_doctor(self):
        self.assertIn("missing", self.setup_cli("doctor", status=1))
        self.setup_cli("install")
        report = self.setup_cli("doctor", status=1)
        self.assertIn("offline replay passed", report)
        self.assertIn("Live delivery in this session is unchecked", report)
        self.assertIn("Unattended automation blocked", report)
        self.assertNotIn("verified in a disposable", report)
        self.assertIn("/hooks", report)
        config = json.loads(self.config.read_text())
        config["hooks"]["SessionStart"] *= 2
        self.config.write_text(json.dumps(config))
        self.assertIn("SessionStart", self.setup_cli("doctor", status=1))
        self.setup_cli("update")
        self.assertIn("offline replay passed", self.setup_cli("doctor", status=1))
        self.config.write_text("{")
        self.setup_cli("install", status=1)
        self.assertEqual(self.config.read_text(), "{")

    def test_doctor_replays_supervision_in_isolation(self):
        (self.root / "real tmp").mkdir()
        (self.root / "tmp").symlink_to("real tmp")
        self.env["TMPDIR"] = str(self.root / "tmp")
        self.setup_cli("install")
        before = self.config.read_bytes()
        report = self.setup_cli("doctor", status=1)
        self.assertIn("Supervised worker offline replay passed", report)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertFalse((self.home / "jig-workers").exists())
        self.assertFalse((self.repo / ".jig").exists())
        self.assertFalse((self.repo / "blocked").exists())
        config = json.loads(before)
        config["hooks"]["PostToolUse"] = []
        self.config.write_text(json.dumps(config))
        failure = self.setup_cli("doctor", status=1)
        self.assertIn("PostToolUse registration", failure)
        self.assertNotIn("verified", failure)
        self.assertNotIn("replay passed", failure)

    def test_doctor_detects_broken_worker_delivery(self):
        copy = self.root / "jig"
        for folder in ("scripts", "hooks", "skills/implement-spec/scripts"):
            shutil.copytree(CORE / folder, copy / folder, ignore=shutil.ignore_patterns("__pycache__"))
        workers = copy / "scripts/codex_workers.py"
        with workers.open("a") as stream:
            stream.write("\ndef supervise(*args):\n    return 'Worker unavailable'\n")
        cli = copy / "scripts/codex_setup.py"
        self.setup_cli("install", script=cli)
        report = self.setup_cli("doctor", script=cli, status=1)
        self.assertIn("Unexpected decision for collaborationspawn_agent", report)
        self.assertNotIn("replay passed", report)
        self.assertNotIn("worker verified", report)

    def test_resume_without_approval(self):
        self.setup_cli("install")
        command, = self.commands()
        runs = self.repo / "runs/runs"
        runs.mkdir(parents=True)
        state = {"sessions": ["sample"], "run": "fixture", "phase": "build",
                 "owner": {"worktree": str(self.repo), "branch": "topic", "host": "codex"}}
        (runs / "fixture-implement.json").write_text(json.dumps(state))
        before = (runs / "fixture-implement.json").read_bytes()
        result = self.replay(command, self.repo, "gh pr create --body private-draft")
        reason = result["permissionDecisionReason"]
        self.assertIn("stage.py start fixture", reason)
        self.assertIn("fixture-handoff.md", reason)
        self.assertIn("build", reason)
        self.assertIn("topic", reason)
        self.assertNotIn("private-draft", reason)
        self.assertNotIn("Approve only", reason)
        self.assertNotIn("--take", reason)
        self.assertEqual(before, (runs / "fixture-implement.json").read_bytes())
        notice = self.replay(command, self.repo, hook_event_name="SessionStart", tool_name=None)
        self.assertIn("automation blocked", notice["additionalContext"])
        notice = self.replay(command, self.repo, hook_event_name="SessionStart", transcript_path=None)
        self.assertIn("Claude", notice["additionalContext"])

    def test_missing_controls(self):
        self.setup_cli("install")
        cmd, = self.commands()
        settings = self.repo / ".claude/workflow.json"
        settings.write_text("null")
        self.assertEqual(self.replay(cmd, self.repo)["permissionDecision"], "deny")
        self.setup_cli("update", status=1)
        settings.write_text("{}")
        pack = self.root / "pack/hooks"
        pack.mkdir(parents=True)
        (pack / "hooks.json").write_text(json.dumps({"files": ["outbound-checks/sample.py"]}))
        home = Path(self.env["CLAUDE_HOME"])
        home.mkdir()
        (home / "workflow-packs").write_text(str(pack.parent))
        self.assertIn("sample.py", self.setup_cli("doctor", status=1))
        self.assertEqual(self.replay(cmd, self.repo)["permissionDecision"], "deny")
        self.setup_cli("remove")
        self.assertEqual(json.loads(self.config.read_text()), self.original)
