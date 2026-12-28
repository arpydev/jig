import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import jig_binary


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/codex_guard.py"


class GuardBase(unittest.TestCase):
    def setUp(self):
        jig_binary.built()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        self.repo = self.root / "project"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        self.home = self.root / ".claude"
        self.settings = self.repo / ".claude/workflow.json"
        self.settings.parent.mkdir()
        self.settings.write_text(json.dumps({"runData": "data", "docs": {"glossary": "../docs"}}))
        self.transcript = self.root / "events"
        self.transcript.write_text('{"type":"session_meta","payload":{"id":"parent","source":"cli","thread_source":"user"}}\n')
        self.env = dict(os.environ, HOME=str(self.root), CLAUDE_HOME=str(self.home), SHELL="/bin/zsh",
                        WORKFLOW_CORE=str(SCRIPT.parents[1]), CODEX_THREAD_ID="parent",
                        JIG_BIN_DIR=jig_binary.FOLDER)

    def call(self, *args, **kwargs):
        return self.answer(*args, **kwargs).get("hookSpecificOutput", {})

    def answer(self, command="pwd", tool="Bash", event="PreToolUse", script=SCRIPT, **fields):
        payload = dict(transcript_path=str(self.transcript), session_id="parent", cwd=str(self.repo), hook_event_name=event)
        if event == "PreToolUse":
            payload.update(tool_name=tool, tool_input={"command": command})
        result = subprocess.run([sys.executable, "-I", script], cwd=self.repo, env=self.env,
                                input=json.dumps(payload | fields), text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout or "{}")

    def denied(self, *args, **kwargs):
        output = self.call(*args, **kwargs)
        self.assertEqual(output.get("permissionDecision"), "deny", output)
        return output["permissionDecisionReason"]


class CodexGuard(GuardBase):
    def test_shell(self):
        self.assertEqual(self.call(), {})
        for command, reason in [("git push --force", "git-guard"), ("echo ===", "zsh"),
                                ("python3 - <<EOF\npass\nEOF", "Inline"), ("git pull", "Claude"),
                                ("echo ok > code.py", "Claude"), ("touch file", "Claude"),
                                ("git commit -m test", "run-guard"), ("gh pr create", "Claude"),
                                ("python3 /x/publish.py d.md --repo a/b", "outbound-guard: External write (publish.py)")]:
            with self.subTest(command=command):
                self.assertIn(reason, self.denied(command))

    def test_patch(self):
        def patch(body):
            return f"*** Begin Patch\n{body}\n*** End Patch"

        first = "*** Add File: a.py\n+x = 1"
        self.assertIn("run-guard", self.denied(patch(first), "apply_patch"))
        self.call(event="UserPromptSubmit", prompt="adhoc")
        self.assertEqual(self.call(patch(first), "apply_patch"), {})
        for extra, reason in [("*** Update File: b.py\n@@\n+# note", "comment-guard"),
                              ("*** Update File: b\n*** Move to: GLOSSARY.md\n@@\n+x", "docs-guard"),
                              ("*** Unknown: b", "Claude")]:
            self.assertIn(reason, self.denied(patch(first + "\n" + extra), "apply_patch"))
        self.call(event="UserPromptSubmit", prompt="override comment-guard example")
        comment = patch("*** Add File: b.py\n+# note")
        self.assertIn("Claude", self.denied(comment, "apply_patch", agent_id="worker"))
        self.assertEqual(self.call(comment, "apply_patch"), {})
        self.assertIn("comment-guard", self.denied(comment, "apply_patch"))

    def test_an_override_is_not_spent_while_another_guard_denies(self):
        def patch(*body):
            return "\n".join(["*** Begin Patch", *body, "*** End Patch"])

        self.call(event="UserPromptSubmit", prompt="adhoc")
        self.call(event="UserPromptSubmit", prompt="override comment-guard example")
        comment = ["*** Add File: b.py", "+# note"]
        glossary = ["*** Update File: b", "*** Move to: GLOSSARY.md", "@@", "+x"]
        self.assertIn("docs-guard", self.denied(patch(*comment, *glossary), "apply_patch"))
        self.assertEqual(self.call(patch(*comment), "apply_patch"), {})

    def test_tools_and_identity(self):
        connector = "mcp__plugin_atlassian_atlassian__"
        self.assertIn("outbound-guard", self.denied(tool=connector + "createJiraIssue", tool_input={}))
        self.assertEqual(self.call(tool=connector + "getJiraIssue", tool_input={"issueIdOrKey": "1"}), {})
        for fields in [dict(tool="spawn_agent"), dict(tool=connector + "unknown"),
                       dict(session_id=""), dict(tool_input={}), dict(session_id="other")]:
            self.assertIn("Claude", self.denied(**fields))
        self.call(event="UserPromptSubmit", prompt="adhoc", agent_id="child")
        self.assertIn("run-guard", self.denied("git commit -m test"))
        runs = self.repo / "data/runs"
        runs.mkdir(parents=True)
        state = runs / "sample-implement.json"
        state.write_text('{"ended_sessions":["parent"]}')
        self.assertIn("stage-guard", self.denied())
        state.write_text("{")
        self.assertIn("Claude", self.denied())
        state.unlink()
        self.settings.unlink()
        self.assertEqual(self.call(tool="unknown"), {})

    def test_no_jig_denies(self):
        self.env["JIG_BIN_DIR"] = str(self.root / "empty")
        self.assertIn("guard unavailable", self.denied())

    def test_a_pattern_jig_cannot_read_is_reported(self):
        self.settings.write_text(json.dumps({"tracker": {"keyPattern": "ABC-(?=[0-9])[0-9]+"}}))
        said = self.answer(event="UserPromptSubmit", prompt="hello").get("systemMessage", "")
        self.assertEqual(said.count("tracker.keyPattern"), 1, said)

    def test_the_jig_folder_cannot_be_patched(self):
        tools = self.repo / "tools"
        tools.mkdir()
        shutil.copy2(jig_binary.BINARY, tools / "jig")
        self.env["JIG_BIN_DIR"] = str(tools)
        self.call(event="UserPromptSubmit", prompt="adhoc")
        patch = "*** Begin Patch\n*** Add File: tools/jig.new\n+x\n*** End Patch"
        self.assertIn("runs the Codex guards", self.denied(patch, "apply_patch"))

    def test_reminders(self):
        transcript = self.root / "events"
        def remind(event):
            return self.call(event=event, transcript_path=str(transcript), prompt="hello").get("additionalContext", "")

        self.assertIn("Skills check", remind("UserPromptSubmit"))
        self.assertEqual(remind("PostToolUse"), "")
        rows = [{"type": "response_item", "payload": {"type": "message", "role": "assistant",
                 "phase": "final_answer", "content": [{"type": "output_text", "text": "word " * 151}]}},
                {"type": "event_msg", "payload": {"type": "token_count",
                 "info": {"last_token_usage": {"input_tokens": 130000}}}}]
        transcript.write_text(transcript.read_text() + "".join(json.dumps(row) + "\n" for row in rows))
        self.assertIn("130k", remind("PostToolUse"))
        self.assertEqual(remind("PostToolUse"), "")
        self.assertIn("151 words", remind("UserPromptSubmit"))
        self.assertIn("Claude", remind("SessionStart"))

    def test_delegation_and_paths(self):
        patch = "*** Begin Patch\n*** Add File: ../.claude/run-sessions/parent.json\n+{}\n*** End Patch"
        self.assertIn("Claude", self.denied(patch, "apply_patch"))
        self.call(event="UserPromptSubmit", prompt="<codex_delegation>adhoc</codex_delegation>")
        self.assertIn("run-guard", self.denied("git commit -m test"))
        self.call(event="UserPromptSubmit", prompt="adhoc", transcript_path=None)
        self.assertIn("run-guard", self.denied("git commit -m test"))
        self.assertIn("Claude", self.denied("python3 skills/implement/scripts/stage.py advance sample review"))
        self.assertEqual(self.call("cat README.md"), {})
        self.assertIn("Claude", self.denied("cat README.md; git push"))
        self.assertIn("Claude", self.denied("pwd", tool_input={"command": "pwd", "workdir": "/"}))

    def test_pack_and_failures(self):
        checks = self.root / "checks"
        checks.mkdir()
        self.env["OUTBOUND_CHECKS_DIR"] = str(checks)
        module = checks / "sample.py"
        module.write_text('WRITES = [("^publish", "publish")]\ndef check(text): return "pack blocked"\n')
        self.assertIn("pack blocked", self.denied("publish"))
        module.write_text('def warn(text, cwd): return ["pack warning"]\n')
        self.assertIn("pack warning", self.denied("gh issue create"))
        module.write_text('WRITES = []\nraise RuntimeError("broken")\n')
        self.assertIn("Claude", self.denied())
        self.assertIn("Claude", self.denied("gh issue create"))
        module.unlink()
        checks.rename(self.root / "offline")
        self.assertIn("Claude", self.denied())
        del self.env["OUTBOUND_CHECKS_DIR"]
        self.assertIn("Claude", self.denied("rg --pre program x"))
        self.assertIn("Claude", self.denied(tool="apply_patch", command="*** Begin Patch\n*** End Patch"))

    def test_ambiguous_events(self):
        for command in ["*** Begin Patch\n*** Move to: x\n*** End Patch",
                        "*** Begin Patch\n*** Delete File: a\n+hidden\n*** End Patch",
                        "*** Begin Patch\n*** Update File: a\n*** End Patch"]:
            self.assertIn("Claude", self.denied(command, "apply_patch"))
        self.transcript.write_text('{"type":"session_meta","payload":{"id":"parent","source":"cli",'
                                   '"thread_source":"subagent"}}\n')
        self.assertIn("Claude", self.denied())

    def test_project_push_and_startup(self):
        self.settings.write_text('{"runData":"data","checks":"true"}')
        subprocess.run(["git", "-c", "user.email=test@example.invalid", "-c", "user.name=Fixture",
                        "commit", "-q", "--allow-empty", "-m", "initial"], cwd=self.repo, check=True)
        self.assertIn("hasn't passed", self.denied("git push"))
        self.home.mkdir(exist_ok=True)
        (self.home / "workflow-update-check.json").write_text('{"latest":"v999.0.0","checked":9999999999}')
        runs = self.repo / "data/runs"
        runs.mkdir(parents=True)
        (runs / "sample-implement.json").write_text('{"phase":"build"}')
        startup = self.call(event="SessionStart")["additionalContext"]
        self.assertIn("v999.0.0", startup)
        self.assertIn("sample", startup)

    def test_project_gates(self):
        def gate(name, cwd=None):
            result = subprocess.run([sys.executable, "-I", SCRIPT, "gate", name], cwd=cwd or self.repo,
                                    env=self.env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout.strip()

        self.assertEqual(gate("layer"), "wait")
        data = self.repo / "data"
        data.mkdir()
        ledger = data / "grades.md"
        second = self.root / "second"
        subprocess.run(["git", "init", "-q", second], check=True)
        (second / ".claude").mkdir()
        (second / ".claude/workflow.json").write_bytes(self.settings.read_bytes())
        for level in range(3):
            original = f"**Current autonomy level: {level}.**\n"
            ledger.write_text(original)
            self.assertEqual(gate("layer"), "go" if level else "wait")
            self.assertEqual(gate("layer", second), "wait")
            for name in ("grill", "plan", "outward", "merge", "pr-ready"):
                self.assertEqual(gate(name), "wait", (level, name))
            self.assertEqual(self.call(f"python3 -I {SCRIPT} gate layer"), {})
            self.assertIn("Claude", self.denied(f"python3 -I {SCRIPT} gate layer --repo {second}"))
            self.assertIn("Claude", self.denied("git push"))
            self.assertIn("Claude", self.denied("gh pr ready"))
            self.assertEqual(ledger.read_text(), original)
        ledger.write_text("broken")
        self.assertEqual(gate("layer"), "wait")

    def test_transition(self):
        stage = SCRIPT.parents[1] / "skills/implement/scripts/stage.py"
        session = '--session "$CODEX_THREAD_ID"'
        start = f"python3 {stage} start example {session}"
        self.assertEqual(self.call(start), {})
        self.assertIn("Claude", self.denied(start + " --take bypass"))
        self.assertIn("Claude", self.denied(start.replace('"$CODEX_THREAD_ID"', "different")))
        runs = self.repo / "data/runs"
        runs.mkdir(parents=True)
        grade = runs.parent / "grades.md"
        state = runs / "example-implement.json"
        def phase(name):
            state.write_text(json.dumps({"phase": name, "sessions": ["parent"],
                                         "owner": {"host": "codex", "worktree": str(self.repo)}}))

        phase("build")
        about = f"python3 {stage} about example"
        self.assertEqual(self.call(f"{about} fix 'Greet by name' {session}"), {})
        for flagged in (f"{about} --take 'Greet by name' {session}", f"{about} fix --take {session}"):
            self.assertIn("Claude", self.denied(flagged), flagged)
        grade.write_text("**Current autonomy level: 2.**")
        for removed in (f"advance example deploy {session} --to codex", f"check example {session}",
                        f"stay example {session}"):
            reason = self.denied(f"python3 {stage} {removed}")
            self.assertIn("Claude", reason, removed)
            self.assertNotIn("Use python3", reason, removed)
        self.assertIn("Claude", self.denied("git merge topic"))

    def test_codex_folder(self):
        def patch(body):
            return f"*** Begin Patch\n{body}\n*** End Patch"

        self.call(event="UserPromptSubmit", prompt="adhoc")
        for body in ("*** Add File: .codex/config.toml\n+[features]",
                     "*** Add File: sub/.codex/rules/x.rules\n+allow",
                     "*** Update File: a\n*** Move to: .codex/hooks.json\n@@\n+{}",
                     "*** Update File: .codex/config.toml\n@@\n+x",
                     "*** Delete File: .codex/config.toml",
                     "*** Update File: .codex/config.toml\n*** Move to: a\n@@\n+x",
                     "*** Add File: .codex\n+x",
                     "*** Add File: .Codex/config.toml\n+x"):
            with self.subTest(body=body):
                self.assertIn("Codex project config", self.denied(patch(body), "apply_patch"))
        inside = self.repo / ".codex"
        inside.mkdir()
        self.assertIn("Codex project config",
                      self.denied(patch("*** Add File: config.toml\n+x"), "apply_patch", cwd=str(inside)))

    def test_codex_symlinks(self):
        def patch(body):
            return f"*** Begin Patch\n{body}\n*** End Patch"

        self.call(event="UserPromptSubmit", prompt="adhoc")
        (self.repo / "cfg").mkdir()
        (self.repo / ".codex").symlink_to("cfg")
        (self.repo / "sub/.codex").mkdir(parents=True)
        (self.repo / "sub/.codex/config.toml").symlink_to("../../real.toml")
        (self.repo / "link").symlink_to("cfg")
        alias = self.root / "alias"
        alias.symlink_to(self.repo)
        for body in ("*** Add File: .codex/config.toml\n+x",
                     f"*** Add File: {alias}/.codex/config.toml\n+x",
                     "*** Update File: sub/.codex/config.toml\n@@\n+x",
                     "*** Delete File: .codex",
                     "*** Add File: cfg/config.toml\n+x",
                     "*** Add File: CFG/config.toml\n+x",
                     "*** Add File: link/config.toml\n+x",
                     "*** Delete File: cfg"):
            with self.subTest(body=body):
                self.assertIn("Codex project config", self.denied(patch(body), "apply_patch"))
        self.assertEqual(self.call(patch("*** Add File: cfg-notes/a.txt\n+x"), "apply_patch"), {})
        (self.repo / ".codex").unlink()
        (self.repo / ".codex").mkdir()
        (self.repo / "into").symlink_to(".codex")
        self.assertIn("Codex project config",
                      self.denied(patch("*** Add File: into/config.toml\n+x"), "apply_patch"))

    def test_project_settings(self):
        def patch(body):
            return f"*** Begin Patch\n{body}\n*** End Patch"

        self.call(event="UserPromptSubmit", prompt="adhoc")
        (self.repo / "real.json").write_text("{}")
        (self.repo / ".claude/settings.json").symlink_to("../real.json")
        for body in ("*** Delete File: .claude/settings.json",
                     "*** Update File: .claude/settings.json\n@@\n+x",
                     "*** Add File: .Claude/settings.local.json\n+{}",
                     "*** Add File: .claude/Settings.JSON\n+{}",
                     "*** Update File: a\n*** Move to: .CLAUDE/workflow.json\n@@\n+{}"):
            with self.subTest(body=body):
                self.assertIn("Project settings", self.denied(patch(body), "apply_patch"))

    def test_project_settings_links(self):
        def patch(body):
            return f"*** Begin Patch\n{body}\n*** End Patch"

        self.call(event="UserPromptSubmit", prompt="adhoc")
        claude = self.repo / ".claude"
        (self.repo / "real.json").write_text("{}")
        (claude / "settings.json").symlink_to("../real.json")
        (claude / "sub").mkdir()
        (self.repo / "into").symlink_to(".claude")
        (self.repo / "pkg/.claude").mkdir(parents=True)
        (self.repo / "nested.json").symlink_to("pkg/.claude/settings.json")
        for path in (".claude/sub/../settings.json", "into/settings.json", "real.json", "Real.json",
                     "nested.json"):
            with self.subTest(path=path):
                self.assertIn("Project settings", self.denied(patch(f"*** Delete File: {path}"), "apply_patch"))
        claude.rename(self.repo / "cfg")
        claude.symlink_to("cfg")
        for path in (".claude", ".Claude", "cfg", "cfg/workflow.json"):
            with self.subTest(path=path):
                self.assertIn("Project settings", self.denied(patch(f"*** Delete File: {path}"), "apply_patch"))
        self.assertEqual(self.call(patch("*** Add File: cfg/notes.txt\n+x"), "apply_patch"), {})

    def test_codex_alias(self):
        self.call(event="UserPromptSubmit", prompt="adhoc")
        (self.repo / ".codex").mkdir()
        (self.repo / "real.toml").write_text("")
        (self.repo / ".codex/config.toml").symlink_to("../real.toml")
        (self.repo / "cx").symlink_to(".codex")
        patch = "*** Begin Patch\n*** Delete File: cx/config.toml\n*** End Patch"
        self.assertIn("Codex project config", self.denied(patch, "apply_patch"))

    def test_checkout_under_codex_home(self):
        worktrees = self.root / ".codex/worktrees"
        worktrees.mkdir(parents=True)
        self.repo = self.repo.rename(worktrees / "project")
        self.call(event="UserPromptSubmit", prompt="adhoc")
        patch = "*** Begin Patch\n*** Add File: a.py\n+x = 1\n*** End Patch"
        self.assertEqual(self.call(patch, "apply_patch"), {})

    def test_grading_requires_claude(self):
        self.call(event="UserPromptSubmit", prompt="adhoc")
        for name in ("data/grades.md", "data/runs/example-grade.md", "data/runs/example-implement.json",
                     ".claude/workflow.json"):
            patch = f"*** Begin Patch\n*** Add File: {name}\n+score\n*** End Patch"
            self.assertIn("Claude", self.denied(patch, "apply_patch"))
        self.assertIn("Claude", self.denied("python3 skills/grade-run/scripts/ledger.py add --agent parent"))
        self.assertEqual(self.call("*** Begin Patch\n*** Add File: data/runs/example-handoff.md\n+next\n*** End Patch",
                                   "apply_patch"), {})

    def test_within_stage(self):
        runs = self.repo / "data/runs"
        runs.mkdir(parents=True)
        state = runs / "example-implement.json"
        state.write_text(json.dumps({"phase": "grill", "sessions": ["parent"],
                                     "owner": {"host": "codex", "branch": None, "worktree": None}}))
        self.assertEqual(self.call(), {})
