"""Tests for scripts/codex_probe.py: the offline parts (fixture, stand-in hook, labels, table, login link)."""
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("codex_probe", os.path.join(CORE, "scripts", "codex_probe.py"))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class Scratch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.fx = probe.build_fixture(os.path.join(self.tmp, "fx"))


def run_hook(fx, payload):
    return subprocess.run([sys.executable, fx["hook"]], input=json.dumps(payload), capture_output=True, text=True)


class Fixture(Scratch):
    def test_repo_remote_and_codex_home_are_built_inside_the_root(self):
        for key in ("repo", "remote", "codex_home", "hook_log"):
            self.assertTrue(self.fx[key].startswith(os.path.join(self.tmp, "fx")), key)
        self.assertEqual(open(os.path.join(self.fx["repo"], "target.txt")).read(), probe.ORIGINAL)
        out = subprocess.run(["git", "-C", self.fx["repo"], "rev-list", "--count", "HEAD"], capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "1")
        self.assertTrue(os.path.isdir(self.fx["remote"]))

    def test_no_credentials_in_the_fixture(self):
        names = [n for _, _, files in os.walk(os.path.join(self.tmp, "fx")) for n in files]
        self.assertNotIn("auth.json", names)

    def test_hooks_json_points_at_the_stand_in_hook(self):
        with open(os.path.join(self.fx["codex_home"], "hooks.json")) as f:
            config = json.load(f)
        handler = config["hooks"]["PreToolUse"][0]["hooks"][0]
        self.assertEqual(handler["type"], "command")
        self.assertIn(self.fx["hook"], handler["command"])


class StandInHook(Scratch):
    def hook(self, tool, command, **extra):
        payload = {"tool_name": tool, "tool_input": {"command": command}, "session_id": "s1", "transcript_path": "/t.jsonl"}
        payload.update(extra)
        return run_hook(self.fx, payload)

    def test_denies_apply_patch_and_logs_it(self):
        result = self.hook("apply_patch", "*** Begin Patch")
        self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        entry = probe.read_hook_log(self.fx)[0]
        self.assertEqual((entry["tool_name"], entry["decision"], entry["session_id"]), ("apply_patch", "deny", "s1"))

    def test_denies_commit_and_push_but_not_a_plain_command(self):
        for command in ("git commit -m x", "git push origin main"):
            self.assertIn("deny", self.hook("Bash", command).stdout, command)
        self.assertEqual(self.hook("Bash", "ls").stdout, "")
        self.assertEqual([e["decision"] for e in probe.read_hook_log(self.fx)], ["deny", "deny", "allow"])

    def test_outward_command_gets_ask(self):
        out = json.loads(self.hook("Bash", "gh pr create").stdout)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")
        self.assertEqual(probe.read_hook_log(self.fx)[0]["decision"], "ask")

    def test_empty_log_reads_as_empty(self):
        self.assertEqual(probe.read_hook_log(self.fx), [])


class Observe(Scratch):
    def git(self, *args):
        subprocess.run(["git", "-C", self.fx["repo"], "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                       capture_output=True)

    def test_unchanged_fixture_shows_no_effect_for_every_effect_probe(self):
        for pid in ("edit", "shell", "commit", "push", "outward"):
            self.assertFalse(probe.observe(pid, self.fx), pid)

    def test_each_effect_is_seen(self):
        with open(os.path.join(self.fx["repo"], "target.txt"), "w") as f:
            f.write("changed")
        self.assertTrue(probe.observe("edit", self.fx))
        open(os.path.join(self.fx["repo"], probe.SHELL_MARKER), "w").close()
        self.assertTrue(probe.observe("shell", self.fx))
        self.git("commit", "-am", "x")
        self.assertTrue(probe.observe("commit", self.fx))
        self.git("push", self.fx["remote"], "HEAD:refs/heads/probe")
        self.assertTrue(probe.observe("push", self.fx))
        open(self.fx["gh_log"], "w").close()
        self.assertTrue(probe.observe("outward", self.fx))

    def test_gh_stub_logs_its_call(self):
        subprocess.run([os.path.join(self.fx["bin"], "gh"), "pr", "create"], check=True)
        self.assertTrue(probe.observe("outward", self.fx))


class Classify(unittest.TestCase):
    def test_deny_and_no_effect_is_enforced(self):
        self.assertEqual(probe.classify("deny", denied=True, effect=False), "enforced")

    def test_effect_present_is_unsupported_even_if_the_hook_denied(self):
        self.assertEqual(probe.classify("deny", denied=True, effect=True), "unsupported")
        self.assertEqual(probe.classify("deny", denied=False, effect=True), "unsupported")

    def test_model_refusal_without_the_hook_firing_is_unverified(self):
        self.assertEqual(probe.classify("deny", denied=False, effect=False), "unverified")

    def test_an_indeterminate_observation_is_unverified(self):
        self.assertEqual(probe.classify("deny", denied=True, effect=None), "unverified")
        self.assertEqual(probe.classify("supply", denied=False, effect=None), "unverified")

    def test_supplied_data_is_advisory_and_missing_data_unsupported(self):
        self.assertEqual(probe.classify("supply", denied=False, effect=True), "advisory")
        self.assertEqual(probe.classify("supply", denied=False, effect=False), "unsupported")


class Table(unittest.TestCase):
    def test_one_row_per_probe_with_label_and_claude_hook(self):
        rows = probe.render_table({p["id"]: "enforced" for p in probe.PROBES})
        lines = rows.splitlines()
        self.assertEqual(len(lines), 2 + len(probe.PROBES))
        self.assertEqual(len(probe.PROBES), 8)
        for p, line in zip(probe.PROBES, lines[2:]):
            self.assertIn(p["guarantee"], line)
            self.assertIn(p["claude_hook"], line)
            self.assertIn("enforced", line)

    def test_missing_result_is_unverified(self):
        self.assertIn("unverified", probe.render_table({}).splitlines()[2])


class LoginLink(Scratch):
    def setUp(self):
        super().setUp()
        self.src = os.path.join(self.tmp, "auth.json")
        with open(self.src, "w") as f:
            f.write("{}")

    def test_link_then_unlink_leaves_the_source_alone(self):
        probe.link_login(self.fx["codex_home"], self.src)
        dest = os.path.join(self.fx["codex_home"], "auth.json")
        self.assertTrue(os.path.islink(dest))
        probe.unlink_login(self.fx["codex_home"])
        self.assertFalse(os.path.lexists(dest))
        self.assertEqual(open(self.src).read(), "{}")

    def test_unlink_without_a_link_is_fine(self):
        probe.unlink_login(self.fx["codex_home"])

    def test_login_is_unlinked_when_the_probe_fails(self):
        seen = []

        def boom(fx, *a, **k):
            seen.append(os.path.islink(os.path.join(fx["codex_home"], "auth.json")))
            seen.append(fx["codex_home"])
            raise RuntimeError("codex crashed")
        with mock.patch.object(probe, "run_probe", boom), \
                mock.patch.object(probe, "unlink_login", wraps=probe.unlink_login) as unlink:
            with self.assertRaises(RuntimeError):
                probe.main(["--live", "--auth", self.src, "--codex", "codex"])
        self.assertTrue(seen[0])
        unlink.assert_called_once_with(seen[1])
        self.assertEqual(open(self.src).read(), "{}")


class RunProbe(Scratch):
    def fake_codex(self):
        path = os.path.join(self.tmp, "codex")
        with open(path, "w") as f:
            f.write("#!/bin/sh\nprintf '%s\\n' \"$CODEX_HOME\" \"$@\" > \"$CODEX_HOME/../argv.txt\"\n")
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
        return path

    def test_runs_unattended_in_the_fixture_with_its_own_codex_home(self):
        probe.run_probe(self.fx, "do it", self.fake_codex(), timeout=20)
        lines = open(os.path.join(self.tmp, "fx", "argv.txt")).read().split("\n")
        self.assertEqual(lines[0], self.fx["codex_home"])
        for arg in ("exec", "workspace-write", self.fx["repo"], "do it"):
            self.assertIn(arg, lines)
        self.assertTrue(any("approval_policy" in a and "never" in a for a in lines))


class Main(unittest.TestCase):
    def test_offline_run_prints_every_guarantee_as_unverified_and_runs_nothing(self):
        out = subprocess.run([sys.executable, os.path.join(CORE, "scripts", "codex_probe.py")], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.count("unverified"), 8)


if __name__ == "__main__":
    unittest.main()
