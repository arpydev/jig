"""Offline Desktop replay with substituted thread IDs and disposable paths."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

import jig_binary


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
PARENT = "11111111-1111-4111-8111-111111111111"
CHILD = "22222222-2222-4222-8222-222222222222"
NOTE = ".jig/runs/example-handoff.md"
SPAWN = "collaborationspawn_agent"
WAIT = "collaborationwait_agent"


class SupervisedWorker(unittest.TestCase):
    def setUp(self):
        jig_binary.built()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.repo = self.home / "project"
        self.repo.mkdir()
        self.env = dict(os.environ, HOME=tmp.name, CODEX_HOME=str(self.home / ".codex"),
                        CLAUDE_HOME=str(self.home / ".claude"), JIG_BIN_DIR=jig_binary.FOLDER)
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
        meta = dict(id=thread, cwd=str(self.repo)) | fields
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
        self.assertIn("authorization or identity unavailable", self.event(self.parent, self.args, SPAWN))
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
        self.assertIn("No supervised launch", self.event(self.parent, {}, WAIT))
        self.assertIn("Expected one fresh supervised worker", self.event(self.parent, dict(self.args, fork_turns="all"), SPAWN))
        self.assertIn("Expected one fresh supervised worker", self.event(self.parent, dict(self.args, task_name="other"), SPAWN))
        self.assertEqual(self.event(self.parent, self.args, SPAWN), "")
        self.assertIn("authorization or identity unavailable", self.event(self.parent, self.args, SPAWN))
        self.assertIn("Invalid wait arguments", self.event(self.parent, {"other": 1}, WAIT))
        read = "cat " + NOTE
        self.assertIn("Read the assigned handoff first", self.event(self.child, read, post=True))
        self.assertIn("Read the assigned handoff first", self.event(self.child, "pwd"))
        self.assertIn("Unconfirmed supervised worker", self.event(self.worker(session_id=CHILD), read))
        self.assertIn("Unconfirmed supervised worker", self.event(self.worker(source={"subagent": {"thread_spawn": dict(self.spawn, depth=2)}}), read))
        self.assertIn("authorization or identity unavailable", self.event(dict(self.worker(), agent_id=PARENT), read))
        self.assertEqual(self.event(self.child, read), "")
        self.assertIn("Different worker", self.event(self.worker(CHILD.replace("2", "3")), read))
        self.assertIn("Supervised workers are read-only", self.event(self.child, self.args, SPAWN))
        self.assertIn("Supervised workers are read-only", self.event(self.child, {}, WAIT))
        self.assertIn("Unsupported shell command", self.event(self.child, "git status"))
        self.assertIn("Unexpected worker action", self.event(self.child, "touch marker", post=True))
        self.env["CODEX_THREAD_ID"] = PARENT
        self.assertIn("authorization or identity unavailable", self.event(self.child, "pwd"))
        self.env["CODEX_THREAD_ID"] = CHILD
        self.assertEqual(self.event(self.child, "pwd"), "")
        del self.env["CODEX_THREAD_ID"]
        self.assertEqual(self.event(self.child, "pwd", post=True), "")
        self.note.write_text("changed")
        self.assertIn("Expired or changed", self.event(self.child, "pwd"))
        self.note.write_text("Read the handoff")
        self.run_cli("git", "symbolic-ref", "HEAD", "refs/heads/other")
        self.assertIn("Expired or changed", self.event(self.child, "pwd"))
        self.run_cli("git", "symbolic-ref", "HEAD", "refs/heads/main")
        self.assertEqual(self.event(self.child, "pwd"), "")
        self.run_cli(*self.control, "disarm", PARENT)
        self.assertIn("authorization or identity unavailable", self.event(self.child, "pwd"))
        self.assertIn("authorization or identity unavailable", self.event(self.parent, {}, WAIT))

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
        self.assertEqual(self.event(self.parent, {}, WAIT, post=True), "")

    def launched(self):
        self.arm()
        self.assertEqual(self.event(self.parent, self.args, SPAWN), "")
        self.assertEqual(self.event(self.child, "cat " + NOTE), "")

    def test_the_grant_lasts_five_minutes(self):
        before = time.time()
        self.arm()
        grant = json.loads((self.home / ".codex/jig-workers" / PARENT / "grant.json").read_text())
        self.assertGreaterEqual(grant["expires"], before + 300)
        self.assertLessEqual(grant["expires"], time.time() + 300)

    def test_arming_needs_a_real_handoff_at_the_root_and_a_fresh_parent(self):
        def arm(note, cwd=self.repo):
            return subprocess.run([*self.control, "arm", PARENT, "jig_probe", note], cwd=cwd, env=self.env,
                                  capture_output=True, text=True)

        link = self.note.with_name("linked-handoff.md")
        link.symlink_to(self.note)
        self.assertIn("relative handoff", arm(".jig/runs/linked-handoff.md").stderr)
        self.assertIn("worktree root", arm("runs/example-handoff.md", self.repo / ".jig").stderr)
        self.arm()
        self.run_cli(*self.control, "disarm", PARENT)
        self.assertIn("FileExistsError", arm(NOTE).stderr)

    def test_only_a_live_desktop_parent_launches(self):
        self.arm()
        started = self.rollout(PARENT, source="vscode", session_id=PARENT, thread_source="user")
        self.assertIn("Unconfirmed Desktop parent", self.event(started, self.args, SPAWN))
        self.rollout(PARENT, source="vscode", session_id=PARENT, thread_source="agent_created_thread")
        stage = self.note.with_name("example-implement.json")
        stage.write_text(json.dumps({"ended_sessions": [PARENT]}))
        self.assertIn("stage-guard", self.event(self.parent, self.args, SPAWN))
        stage.unlink()
        self.assertEqual(self.event(self.parent, self.args, SPAWN), "")
        for timeout in (9999, 3600001, True):
            self.assertIn("Invalid wait arguments", self.event(self.parent, {"timeout_ms": timeout}, WAIT))

    def test_the_worker_matches_its_task_and_folder(self):
        self.arm()
        self.assertEqual(self.event(self.parent, self.args, SPAWN), "")
        read = "cat " + NOTE
        other = {"subagent": {"thread_spawn": dict(self.spawn, agent_path="/root/other")}}
        self.assertIn("Unconfirmed supervised worker", self.event(self.worker(source=other), read))
        self.assertIn("identity unavailable", self.event(self.worker(cwd=str(self.home)), read))
        self.assertEqual(self.event(self.worker(), read), "")

    def test_a_denied_worker_is_told_to_carry_on(self):
        self.launched()
        reason = self.event(self.child, "touch marker")
        self.assertIn("carry on with the rest of your task", reason)
        self.assertNotIn("Stop and hand off", reason)

    def test_a_wait_needs_a_whole_number_of_milliseconds(self):
        self.launched()
        self.assertIn("Invalid wait arguments", self.event(self.parent, {"timeout_ms": 10000.5}, WAIT))

    def test_a_worker_leaves_the_parent_session_alone(self):
        self.launched()
        marker = self.home / ".claude/run-sessions" / (PARENT + ".json")
        marker.parent.mkdir(parents=True, exist_ok=True)
        override = '{"overrides":[{"guard":"stage-guard","reason":"fixture"}]}'
        marker.write_text(override)
        stage = self.note.with_name("example-implement.json")
        stage.write_text(json.dumps({"ended_sessions": [PARENT]}))
        self.assertIn("stage-guard", self.event(self.child, "pwd"))
        self.assertEqual(marker.read_text(), override)
        stage.unlink()
        band = self.home / ".claude/hooks/state" / f"context-guard-{PARENT}.json"
        band.parent.mkdir(parents=True, exist_ok=True)
        band.write_text('{"band": 120000}')
        usage = {"type": "token_count", "info": {"last_token_usage": {"input_tokens": 5}}}
        with open(self.child["transcript_path"], "a") as stream:
            stream.write(json.dumps({"type": "event_msg", "payload": usage}) + "\n")
        self.assertEqual(self.event(self.child, "pwd", post=True), "")
        self.assertEqual(json.loads(band.read_text()), {"band": 120000})
