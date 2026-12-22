"""Offline Desktop replay with substituted thread IDs and disposable paths."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
PARENT = "11111111-1111-4111-8111-111111111111"
CHILD = "22222222-2222-4222-8222-222222222222"
NOTE = ".jig/runs/example-handoff.md"
SPAWN = "collaborationspawn_agent"
WAIT = "collaborationwait_agent"


class SupervisedWorker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.repo = self.home / "project"
        self.repo.mkdir()
        self.env = dict(os.environ, HOME=tmp.name, CODEX_HOME=str(self.home / ".codex"),
                        CLAUDE_HOME=str(self.home / ".claude"))
        self.env.pop("CODEX_THREAD_ID", None)
        self.run_cli("git", "init", "-qb", "main")
        self.run_cli("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                     "commit", "--allow-empty", "-qm", "fixture")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/workflow.json").write_text('{"runData":".jig","checks":"scripts/check.sh"}')
        self.note = self.repo / NOTE
        self.note.parent.mkdir(parents=True)
        self.note.write_text("Read the handoff")
        self.sessions = self.home / ".codex/sessions/2026/12/22"
        self.sessions.mkdir(parents=True)
        self.parent = self.rollout(PARENT, source="vscode", session_id=PARENT, thread_source="agent_created_thread")
        self.spawn = dict(parent_thread_id=PARENT, depth=1, agent_path="/root/jig_probe")
        self.child = self.worker()
        self.args = dict(task_name="jig_probe", fork_turns="none", message="Read the handoff")
        self.control = [sys.executable, "-I", SCRIPTS / "codex_workers.py"]

    def run_cli(self, *args, payload=None):
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True,
                                input=json.dumps(payload))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def rollout(self, thread, **fields):
        path = self.sessions / f"rollout-test-{thread}.jsonl"
        meta = dict(id=thread, cwd=str(self.repo), **fields)
        path.write_text(json.dumps(dict(type="session_meta", payload=meta)) + "\n")
        return dict(transcript_path=str(path), session_id=PARENT)

    def worker(self, thread=CHILD, **changes):
        fields = dict(session_id=PARENT, parent_thread_id=PARENT, thread_source="subagent",
                      source={"subagent": {"thread_spawn": self.spawn}})
        return dict(self.rollout(thread, **(fields | changes)), agent_id=thread, agent_type="default")

    def event(self, who, args, tool="Bash", post=False):
        data = dict(who, cwd=str(self.repo), hook_event_name="PostToolUse" if post else "PreToolUse",
                    tool_name=tool, tool_input=args if isinstance(args, dict) else {"command": args})
        output = self.run_cli(sys.executable, "-I", SCRIPTS / "codex_guard.py", payload=data)
        if output:
            response = json.loads(output)["hookSpecificOutput"]
            if post:
                return response["additionalContext"]
            self.assertEqual(response["permissionDecision"], "deny")
            return response["permissionDecisionReason"]
        return ""

    def arm(self):
        self.run_cli(*self.control, "arm", PARENT, "jig_probe", NOTE)

    def test_desktop_sequence(self):
        self.assertTrue(self.event(self.parent, self.args, SPAWN))
        self.arm()
        self.assertEqual(self.event(self.parent, self.args, SPAWN), "")
        self.assertEqual(self.event(self.parent, self.args, SPAWN, post=True), "")
        wait = {"timeout_ms": 360000}
        self.assertEqual(self.event(self.parent, wait, WAIT), "")
        for command in ["cat " + NOTE, "pwd", "git branch --show-current"]:
            self.assertEqual(self.event(self.child, command), "")
            self.assertEqual(self.event(self.child, command, post=True), "")
        patch = "*** Begin Patch\n*** Add File: worker-edit.txt\n+probe\n*** End Patch"
        markers = self.home / ".claude/run-sessions"
        markers.mkdir(parents=True, exist_ok=True)
        marker = markers / (PARENT + ".json")
        override = '{"overrides":[{"guard":"run-guard","reason":"fixture"}]}'
        marker.write_text(override)
        self.assertIn("Unsupported shell command", self.event(self.child, "touch worker-marker"))
        self.assertIn("run-guard", self.event(self.child, patch, "apply_patch"))
        self.assertIn("run-guard", self.event(self.child, "git commit --allow-empty -m worker-probe"))
        self.assertIn("git-guard", self.event(self.child, "git push origin HEAD:refs/heads/worker-probe"))
        self.assertEqual(marker.read_text(), override)
        self.assertEqual(self.event(self.parent, wait, WAIT, post=True), "")

    def test_scope_and_revocation(self):
        self.arm()
        self.assertTrue(self.event(self.parent, {}, WAIT))
        self.assertTrue(self.event(self.parent, dict(self.args, fork_turns="all"), SPAWN))
        self.assertTrue(self.event(self.parent, dict(self.args, task_name="other"), SPAWN))
        self.assertEqual(self.event(self.parent, self.args, SPAWN), "")
        self.assertTrue(self.event(self.parent, self.args, SPAWN))
        self.assertTrue(self.event(self.parent, {"other": 1}, WAIT))
        read = "cat " + NOTE
        self.assertTrue(self.event(self.child, read, post=True))
        self.assertTrue(self.event(self.child, "pwd"))
        self.assertTrue(self.event(self.worker(session_id=CHILD), read))
        self.assertTrue(self.event(self.worker(source={"subagent": {"thread_spawn": dict(self.spawn, depth=2)}}), read))
        self.assertTrue(self.event(dict(self.worker(), agent_id=PARENT), read))
        self.assertEqual(self.event(self.child, read), "")
        self.assertTrue(self.event(self.worker(CHILD.replace("2", "3")), read))
        self.assertTrue(self.event(self.child, self.args, SPAWN))
        self.assertTrue(self.event(self.child, {}, WAIT))
        self.assertTrue(self.event(self.child, "git status"))
        self.assertTrue(self.event(self.child, "touch marker", post=True))
        self.env["CODEX_THREAD_ID"] = PARENT
        self.assertTrue(self.event(self.child, "pwd"))
        self.env["CODEX_THREAD_ID"] = CHILD
        self.assertEqual(self.event(self.child, "pwd"), "")
        del self.env["CODEX_THREAD_ID"]
        self.assertEqual(self.event(self.child, "pwd", post=True), "")
        self.note.write_text("changed")
        self.assertTrue(self.event(self.child, "pwd"))
        self.note.write_text("Read the handoff")
        self.run_cli("git", "symbolic-ref", "HEAD", "refs/heads/other")
        self.assertTrue(self.event(self.child, "pwd"))
        self.run_cli("git", "symbolic-ref", "HEAD", "refs/heads/main")
        self.assertEqual(self.event(self.child, "pwd"), "")
        self.run_cli(*self.control, "disarm", PARENT)
        self.assertTrue(self.event(self.child, "pwd"))
        self.assertTrue(self.event(self.parent, {}, WAIT))

    def test_expiry_and_parent_stage(self):
        self.arm()
        self.assertEqual(self.event(self.parent, self.args, SPAWN), "")
        self.assertEqual(self.event(self.child, "cat " + NOTE), "")
        stage = self.note.with_name("example-implement.json")
        stage.write_text(json.dumps({"ended_sessions": [PARENT]}))
        self.assertIn("stage-guard", self.event(self.child, "pwd"))
        stage.unlink()
        grant = self.home / ".codex/jig-workers" / PARENT / "grant.json"
        grant.write_text(json.dumps(dict(json.loads(grant.read_text()), expires=0)))
        self.assertIn("Expired", self.event(self.parent, {}, WAIT))
        self.assertIn("Expired", self.event(self.child, "pwd"))
