"""Tests for the installed guards: install.sh, update.sh and uninstall.sh against a temporary Claude home,
checked by scripts/doctor.py, which replays hook events through the registered commands."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import jig_binary

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
USER_HOOK = {"type": "command", "command": "true # mine", "timeout": 3}
SKIP = shutil.ignore_patterns(".git", ".claude", ".scratch", "website", "node_modules", "__pycache__", "tests")


class Installed(unittest.TestCase):
    """A core cloned from a local upstream, a pack with one hook, and a Claude home with the user's own settings."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.home = os.path.join(self.tmp, "home")
        self.env = dict(os.environ, **GIT_ENV, CLAUDE_HOME=self.home, HOME=self.tmp, JIG_BIN_DIR="")
        upstream = os.path.join(self.tmp, "upstream")
        shutil.copytree(CORE, upstream, ignore=SKIP, symlinks=True)
        self.git(upstream, "init", "-q", "-b", "main")
        self.git(upstream, "add", "-A")
        self.git(upstream, "commit", "-q", "-m", "core")
        self.core = os.path.join(self.tmp, "core")
        self.git(self.tmp, "clone", "-q", upstream, self.core)
        self.pack = os.path.join(self.tmp, "pack")
        os.makedirs(os.path.join(self.pack, "hooks"))
        with open(os.path.join(self.pack, "hooks", "pack-guard.py"), "w") as f:
            f.write("import sys\nsys.stdin.read()\n")
        with open(os.path.join(self.pack, "hooks", "hooks.json"), "w") as f:
            json.dump({"files": ["pack-guard.py"], "entries": [
                {"event": "PreToolUse", "matcher": "Bash", "command": "python3 {hooks}/pack-guard.py", "timeout": 7}]}, f)
        os.makedirs(self.home)
        jig_binary.built()
        os.makedirs(os.path.join(self.tmp, ".jig", "bin"))
        shutil.copy2(jig_binary.BINARY, os.path.join(self.tmp, ".jig", "bin", "jig"))
        self.write_settings({"theme": "dark", "permissions": {"additionalDirectories": ["/mine"]},
                             "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [dict(USER_HOOK)]}]}})

    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True, check=True)

    def sh(self, script, *args):
        return subprocess.run([os.path.join(self.core, script), *args], env=self.env, capture_output=True, text=True)

    def install(self):
        r = self.sh("install.sh", "--pack", self.pack, "--owner", "no")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def doctor(self, *args):
        return subprocess.run(["python3", os.path.join(self.core, "scripts", "doctor.py"), *args], env=self.env,
                              capture_output=True, text=True, timeout=120)

    def settings(self):
        with open(os.path.join(self.home, "settings.json")) as f:
            return json.load(f)

    def write_settings(self, data):
        with open(os.path.join(self.home, "settings.json"), "w") as f:
            json.dump(data, f)

    def expected(self):
        """(event, matcher, command, timeout) of every core and pack entry, as hooks.json lists them."""
        out = []
        for folder in (os.path.join(self.core, "hooks"), os.path.join(self.pack, "hooks")):
            with open(os.path.join(folder, "hooks.json")) as f:
                for e in json.load(f)["entries"]:
                    out.append((e["event"], e.get("matcher"),
                                e["command"].replace("{hooks}", os.path.join(self.home, "hooks")), e.get("timeout", 10)))
        return out

    def found(self, event, matcher, command):
        return [h for g in self.settings().get("hooks", {}).get(event, []) if g.get("matcher") == matcher
                for h in g["hooks"] if h.get("command") == command]

    def assert_guarded(self):
        for event, matcher, command, timeout in self.expected():
            hooks = self.found(event, matcher, command)
            self.assertEqual(len(hooks), 1, (event, matcher, command))
            self.assertEqual(hooks[0]["timeout"], timeout, command)
        hooks = self.found("PreToolUse", "Bash", f"python3 {self.home}/hooks/pack-guard.py")
        self.assertEqual(hooks, [{"type": "command", "command": f"python3 {self.home}/hooks/pack-guard.py",
                                  "timeout": 7}], "one entry checked against a literal, not hooks.json")
        self.assert_user_settings_kept()
        r = self.doctor()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def assert_user_settings_kept(self):
        s = self.settings()
        self.assertEqual(s["theme"], "dark")
        self.assertIn("/mine", s["permissions"]["additionalDirectories"])
        self.assertEqual(self.found("PreToolUse", "Bash", USER_HOOK["command"]), [USER_HOOK])

    def remove_entry(self, name):
        s = self.settings()
        for groups in s["hooks"].values():
            for g in groups:
                g["hooks"] = [h for h in g["hooks"] if name not in h["command"]]
        self.write_settings(s)


class Lifecycle(Installed):
    def test_an_install_over_the_python_guard_entries_leaves_each_guard_once(self):
        hooks = os.path.join(self.core, "hooks")
        listed = os.path.join(hooks, "hooks.json")
        with open(listed) as f:
            now = f.read()
        before = json.loads(now)
        before["entries"] = [e for e in before["entries"] if "jig-guard.sh" not in e["command"]]
        for name, event in (("run-guard.py", "PreToolUse"), ("run-guard.py", "UserPromptSubmit"),
                            ("stage-guard.py", "PreToolUse")):
            before["entries"].append({"event": event, "command": "python3 -I {hooks}/" + name, "timeout": 10})
        for name in ("run-guard.py", "stage-guard.py"):
            before["files"].append(name)
            with open(os.path.join(hooks, name), "w") as f:
                f.write("import sys\nsys.stdin.read()\n")
        with open(listed, "w") as f:
            json.dump(before, f)
        self.sh("install.sh", "--pack", self.pack, "--owner", "no")
        self.assertIn("run-guard.py", json.dumps(self.settings()))
        with open(listed, "w") as f:
            f.write(now)
        for name in ("run-guard.py", "stage-guard.py"):
            os.remove(os.path.join(hooks, name))
        self.install()
        self.assert_guarded()
        for name in ("run-guard.py", "stage-guard.py"):
            self.assertNotIn(name, json.dumps(self.settings()))

    def test_install_twice_update_and_reinstall_keep_each_entry_once(self):
        self.install()
        self.assert_guarded()
        self.install()
        self.assert_guarded()
        r = self.sh("update.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assert_guarded()
        r = self.sh("uninstall.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.install()
        self.assert_guarded()

    def test_settings_keep_their_permissions_and_their_link(self):
        real, link = os.path.join(self.tmp, "dotfiles.json"), os.path.join(self.home, "settings.json")
        os.rename(link, real)
        os.symlink(real, link)
        os.chmod(real, 0o600)
        self.install()
        self.assertEqual(os.readlink(link), real)
        self.assertEqual(os.stat(real).st_mode & 0o777, 0o600)
        self.assert_guarded()

    def test_uninstall_keeps_unrelated_settings(self):
        self.install()
        r = self.sh("uninstall.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assert_user_settings_kept()
        self.assertEqual(self.settings()["permissions"]["additionalDirectories"], ["/mine"])
        commands = [h["command"] for gs in self.settings()["hooks"].values() for g in gs for h in g["hooks"]]
        self.assertEqual(commands, [USER_HOOK["command"]])

    def test_uninstall_removes_the_guards_error_log(self):
        self.install()
        log = os.path.join(self.home, "guard-errors.log")
        with open(log, "w") as f:
            f.write("a line\n")
        self.assertIn(f"would remove {log}", self.sh("uninstall.sh", "--dry-run").stdout)
        self.assertTrue(os.path.exists(log))
        self.sh("uninstall.sh")
        self.assertFalse(os.path.exists(log))

    def test_install_points_at_the_diagnostic(self):
        self.assertIn("scripts/doctor.py", self.install().stdout)


class Replay(Installed):
    """The doctor replays each guarded call, and its allowed counterpart, through the registered commands."""

    def setUp(self):
        super().setUp()
        self.install()

    def test_every_guarded_call_and_its_counterpart_pass_when_installed(self):
        r = self.doctor()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for line in ("edit outside a run: deny", "edit in a project without settings: allow",
                     "work after the stage handoff: deny", "handoff note after the stage handoff: allow",
                     "push before the checks pass: deny", "push after the checks pass: ask",
                     "gh pr create: ask", "gh pr view: allow",
                     "tracker write: ask", "tracker read: allow"):
            self.assertIn(line, r.stdout)

    def assert_replay_fails(self, guard, scenario):
        self.remove_entry(guard)
        r = self.doctor()
        self.assertEqual(r.returncode, 1, r.stdout)
        failed = [line for line in r.stdout.splitlines() if line.startswith("FAIL") and "replay" in line]
        self.assertTrue(any(scenario in line for line in failed), r.stdout)
        return failed

    def test_without_run_guard_the_direct_edit_goes_through(self):
        self.assert_replay_fails("jig-guard.sh run", "edit outside a run")

    def test_without_stage_guard_work_after_handoff_goes_through(self):
        self.assert_replay_fails("jig-guard.sh stage", "work after the stage handoff")

    def test_without_git_guard_an_unverified_push_only_asks(self):
        self.assert_replay_fails("git-guard.py", "push before the checks pass")

    def test_without_outbound_guard_outward_actions_go_through(self):
        failed = self.assert_replay_fails("outbound-guard.py", "gh pr create")
        self.assertTrue(any("tracker write" in line for line in failed), failed)

    def test_a_hook_that_denies_everything_fails_the_allowed_counterparts(self):
        s = self.settings()
        s["hooks"]["PreToolUse"].append({"matcher": "*", "hooks": [
            {"type": "command", "command": "cat >/dev/null; exit 2", "timeout": 5}]})
        self.write_settings(s)
        r = self.doctor()
        self.assertEqual(r.returncode, 1)
        for scenario in ("edit in a project without settings", "handoff note after the stage handoff",
                         "push after the checks pass", "gh pr view", "tracker read"):
            self.assertIn(f"FAIL      replay {scenario}", r.stdout)

    def test_disabled_hooks_fail(self):
        s = self.settings()
        s["disableAllHooks"] = True
        self.write_settings(s)
        r = self.doctor()
        self.assertEqual(r.returncode, 1)
        self.assertIn("disableAllHooks", r.stdout)

    def test_a_hook_that_hangs_is_reported_not_waited_on(self):
        s = self.settings()
        s["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [
            {"type": "command", "command": "sleep 30", "timeout": 1}]})
        self.write_settings(s)
        r = self.doctor()
        self.assertEqual(r.returncode, 1)
        self.assertIn("timed out", r.stdout)

    def test_a_hook_for_another_tool_does_not_change_the_replay(self):
        s = self.settings()
        s["hooks"]["PreToolUse"].append({"matcher": "WebFetch", "hooks": [
            {"type": "command", "command": "cat >/dev/null; exit 2", "timeout": 5}]})
        self.write_settings(s)
        r = self.doctor()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_a_hook_entry_without_a_command_is_skipped(self):
        s = self.settings()
        s["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [{"type": "command"}, "not an object"]})
        self.write_settings(s)
        r = self.doctor()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_replay_step_that_cannot_run_is_named(self):
        os.remove(os.path.join(self.core, "skills", "setup-workflow", "scripts", "checks.py"))
        r = self.doctor()
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL      replay push after the checks pass: setup failed", r.stdout)
        self.assertNotIn("Traceback", r.stderr)

    def test_session_state_in_the_real_home_does_not_change_the_replay(self):
        os.makedirs(os.path.join(self.home, "run-sessions"))
        with open(os.path.join(self.home, "run-sessions", "jig-doctor.json"), "w") as f:
            json.dump({"adhoc": True}, f)
        r = self.doctor()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("edit outside a run: deny", r.stdout)


class Repair(Installed):
    def setUp(self):
        super().setUp()
        self.install()

    def assert_named_then_repaired(self, words):
        r = self.doctor()
        self.assertEqual(r.returncode, 1, r.stdout)
        problems = [line for line in r.stdout.splitlines() if line.startswith("FAIL")]
        self.assertTrue(any(all(w in line for w in words) for line in problems), r.stdout)
        self.install()
        self.assert_guarded()

    def test_a_removed_entry_is_named_and_install_restores_it(self):
        self.remove_entry("git-guard.py")
        self.assert_named_then_repaired(["missing", "PreToolUse", "Bash", "git-guard.py"])

    def test_a_removed_pack_entry_is_named_and_install_restores_it(self):
        self.remove_entry("pack-guard.py")
        self.assert_named_then_repaired(["missing", "pack-guard.py"])

    def test_a_broken_link_is_named_and_install_relinks_it(self):
        link = os.path.join(self.home, "hooks", "jig-guard.sh")
        os.remove(link)
        os.symlink(os.path.join(self.tmp, "gone", "jig-guard.sh"), link)
        self.assert_named_then_repaired(["broken link", "jig-guard.sh"])

    def test_a_deleted_link_is_named_and_install_relinks_it(self):
        os.remove(os.path.join(self.home, "hooks", "outbound-checks", "public-push.py"))
        self.assert_named_then_repaired(["missing link", "public-push.py"])

    def test_a_duplicated_entry_is_named_and_install_drops_the_copy(self):
        s = self.settings()
        group = next(g for g in s["hooks"]["PreToolUse"] if g.get("matcher") == "Bash")
        group["hooks"].append(dict(next(h for h in group["hooks"] if "git-guard.py" in h["command"])))
        self.write_settings(s)
        self.assert_named_then_repaired(["2 times", "git-guard.py"])

    def test_a_copy_in_a_second_group_with_the_same_matcher_is_named_and_install_drops_it(self):
        s = self.settings()
        group = next(g for g in s["hooks"]["PreToolUse"] if g.get("matcher") == "Bash")
        copy = dict(next(h for h in group["hooks"] if "git-guard.py" in h["command"]))
        s["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [copy]})
        self.write_settings(s)
        self.assert_named_then_repaired(["2 times", "git-guard.py"])
        self.assertEqual(sum(g.get("matcher") == "Bash" for g in self.settings()["hooks"]["PreToolUse"]), 1,
                         "the group left empty is removed")

    def test_a_changed_timeout_is_named_and_install_restores_it(self):
        s = self.settings()
        for g in s["hooks"]["PreToolUse"]:
            for h in g["hooks"]:
                if "jig-guard.sh stage" in h["command"]:
                    h["timeout"] = 1
        self.write_settings(s)
        self.assert_named_then_repaired(["timeout 1", "jig-guard.sh stage"])

    def test_a_link_to_somewhere_else_is_named(self):
        link = os.path.join(self.home, "hooks", "git-guard.py")
        os.remove(link)
        other = os.path.join(self.tmp, "other.py")
        with open(other, "w") as f:
            f.write("")
        os.symlink(other, link)
        r = self.doctor()
        self.assertEqual(r.returncode, 1)
        self.assertIn("points elsewhere", r.stdout)

    def test_unreadable_settings_are_named_not_a_traceback(self):
        with open(os.path.join(self.home, "settings.json"), "w") as f:
            f.write("{not json")
        r = self.doctor()
        self.assertEqual(r.returncode, 1)
        self.assertIn("settings.json", r.stdout)
        self.assertNotIn("Traceback", r.stderr)

    def test_a_home_never_installed_is_named(self):
        r = self.doctor("--home", os.path.join(self.tmp, "empty"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing", r.stdout)


if __name__ == "__main__":
    unittest.main()
