"""Tests for upgrade.py rollback: v1.9.0 comes back exactly, and what the user changed since stays."""
import json
import os
import sys
import unittest
from contextlib import contextmanager

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import legacy_install  # noqa: E402
from legacy_install import NEW, OLD, Legacy, read, run, write  # noqa: E402

setUpModule = legacy_install.release_this_checkout
NEW_HOOK = "brevity-guard.py"
OUTSIDER = """import os, runpy, sys
fchown = os.fchown
def own_group_only(file, user, group):
    if group != os.getgid():
        raise PermissionError(1, "Operation not permitted")
    fchown(file, user, group)
os.fchown = own_group_only
if "--unaware" in sys.argv:
    sys.argv.remove("--unaware")
else:
    os.getgroups = lambda: [os.getgid()]
if "--die" in sys.argv:
    sys.argv.remove("--die")
    replace = os.replace
    def last(source, target):
        replace(source, target)
        if target.endswith("settings.json"):
            os._exit(137)
    os.replace = last
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class Rollback(Legacy):
    def test_it_restores_the_install_exactly(self):
        before = self.installed()
        self.upgraded("apply")
        self.assertNotEqual(self.installed(), before)
        self.upgraded("rollback")
        self.assert_same(self.installed(), before)
        self.assertEqual(self.version(), OLD)
        self.assert_guarded()
        self.assertIn("already rolled back", self.upgraded("rollback"))
        self.upgraded("apply")
        self.assertEqual(self.version(), NEW)

    def test_it_returns_to_the_branch_the_core_was_on(self):
        self.git(self.core, "checkout", "-q", "-b", "mine")
        self.upgraded("apply")
        self.assertNotEqual(self.git(self.core, "branch", "--show-current"), "mine\n")
        self.upgraded("rollback")
        self.assertEqual(self.git(self.core, "branch", "--show-current"), "mine\n")

    @contextmanager
    def main_in_another_worktree(self):
        self.git(self.core, "branch", "-f", "main", "HEAD")
        self.git(self.core, "checkout", "-q", "main")
        self.upgraded("apply")
        other = os.path.join(self.user, "other")
        self.git(self.core, "worktree", "add", "-q", other, "main")
        yield
        self.git(self.core, "worktree", "remove", other)

    def test_a_branch_checked_out_elsewhere_does_not_stop_it(self):
        back = f"git -C {self.core} checkout main"
        with self.main_in_another_worktree():
            out = self.upgraded("rollback")
            self.assertIn(back, out)
            self.assertEqual((self.version(), self.git(self.core, "branch", "--show-current")), (OLD, ""))
            self.assert_guarded()
        run(["sh", "-c", back], self.env)
        self.assertEqual(self.git(self.core, "branch", "--show-current"), "main\n")

    def test_a_branch_that_has_moved_since_is_left_and_named(self):
        self.git(self.core, "checkout", "-q", "-b", "mine")
        self.upgraded("apply")
        self.git(self.core, "branch", "-f", "mine", NEW)
        self.assertIn(f"git -C {self.core} checkout mine", self.upgraded("rollback"))
        self.assertEqual(self.version(), OLD)

    def test_it_names_no_branch_when_there_is_none_to_return_to(self):
        self.upgraded("apply")
        self.assertNotIn("checkout", self.upgraded("rollback"))
        self.git(self.core, "checkout", "-q", "-b", "mine")
        self.upgraded("apply")
        self.git(self.core, "branch", "-q", "-D", "mine")
        self.assertNotIn("checkout", self.upgraded("rollback"))

    def groups(self):
        others = [g for g in os.getgroups() if g != os.getgid()]
        if not others:
            self.skipTest("this user is in one group only")
        return others[0]

    def test_a_settings_file_keeps_its_group(self):
        group, path = self.groups(), self.path("settings.json")
        os.chown(path, -1, group)
        os.chmod(path, 0o640)
        for command in ("apply", "rollback"):
            self.upgraded(command)
            info = os.stat(path)
            self.assertEqual((info.st_gid, info.st_mode & 0o777), (group, 0o640), command)

    def as_outsider(self, *args):
        """Run a command as someone who isn't in the settings file's group, so can't give it to a new file."""
        script = os.path.join(self.user, "tools", "outsider.py")
        write(script, OUTSIDER)
        return run([sys.executable, script, self.script, *args], self.env, self.user, check=False)

    def test_a_group_it_cannot_set_never_lets_more_people_in(self):
        group, path = self.groups(), self.path("settings.json")
        before = self.settings()
        for old, new in ((0o640, 0o600), (0o604, 0o600), (0o664, 0o644), (0o600, 0o600)):
            with self.subTest(mode=oct(old)):
                os.chown(path, -1, group)
                os.chmod(path, old)
                r = self.as_outsider("--die", "apply")
                self.assertEqual(r.returncode, 137, r.stdout + r.stderr)
                self.assertEqual(os.stat(path).st_mode & 0o777, new)
                for command in ("apply", "rollback"):
                    r = self.as_outsider(command)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertEqual(os.stat(path).st_mode & 0o777, new, command)
                    self.assertNotIn("kept ", r.stdout)
                self.assertEqual(self.settings(), before)

    def test_a_group_refused_only_on_writing_never_lets_more_people_in(self):
        path = self.path("settings.json")
        os.chown(path, -1, self.groups())
        os.chmod(path, 0o640)
        for command in ("apply", "rollback"):
            r = self.as_outsider("--unaware", command)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600, command)

    def test_it_keeps_what_the_user_changed_since(self):
        self.upgraded("apply")
        extra = {"type": "command", "command": "true # later", "timeout": 1}

        def edit(settings):
            settings["theme"] = "light"
            settings["model"] = "new"
            settings["permissions"]["additionalDirectories"].append("/later")
            for groups in (settings["hooks"]["UserPromptSubmit"], settings["hooks"]["PreToolUse"]):
                groups[0]["hooks"].append(extra)
            settings["hooks"]["Stop"] = [{"hooks": [extra]}]
        self.change_settings(edit)
        os.chmod(self.path("settings.json"), 0o640)
        write(self.path("CLAUDE.md"), read(self.path("CLAUDE.md")) + "Later.\n")
        write(self.path("skills", "later", "SKILL.md"), "later\n")
        os.remove(self.path("hooks", "policy.py"))
        write(self.path("hooks", "policy.py"), "mine now\n")
        out = self.upgraded("rollback")
        self.assertIn(f"kept      {self.path('hooks', 'policy.py')}", out)
        settings = self.settings()
        self.assertEqual((settings["theme"], settings["model"]), ("light", "new"))
        self.assertEqual(settings["permissions"]["additionalDirectories"][0], "/mine")
        self.assertEqual(settings["permissions"]["additionalDirectories"][-1], "/later")
        for event in ("UserPromptSubmit", "PreToolUse", "Stop"):
            self.assertEqual(self.commands(event).count("true # later"), 1, event)
        self.assertNotIn(NEW_HOOK, read(self.path("settings.json")))
        self.assertEqual(os.stat(self.path("settings.json")).st_mode & 0o777, 0o640)
        self.assertTrue(read(self.path("CLAUDE.md")).endswith("Later.\n"))
        self.assertEqual(read(self.path("skills", "later", "SKILL.md")), "later\n")
        self.assertEqual(read(self.path("hooks", "policy.py")), "mine now\n")
        self.assertEqual(self.version(), OLD)
        self.assert_guarded()

    def test_it_keeps_a_hook_added_to_a_group_the_upgrade_made(self):
        hooks = json.loads(self.git(self.core, "show", f"{NEW}:hooks/hooks.json"))
        hooks["entries"].append({"event": "PreToolUse", "matcher": "WebFetch", "command": "true # jig's", "timeout": 5})
        self.release_again("hooks/hooks.json", json.dumps(hooks))
        self.upgraded("apply")
        extra = {"type": "command", "command": "true # later", "timeout": 1}
        self.change_settings(lambda s: [g["hooks"].append(extra) for g in s["hooks"]["PreToolUse"]
                                        if g.get("matcher") == "WebFetch"])
        self.upgraded("rollback")
        group = self.settings()["hooks"]["PreToolUse"][-1]
        self.assertEqual(group, {"matcher": "WebFetch", "hooks": [extra]})

    def test_an_edit_in_the_core_that_it_would_lose_stops_it(self):
        self.upgraded("apply")
        write(os.path.join(self.core, "hooks", "run-guard.py"), "mine\n")
        self.assertIn("hooks/run-guard.py", self.refused("uncommitted changes", "rollback"))

    def test_settings_it_cannot_read_stop_it(self):
        self.upgraded("apply")
        write(self.path("settings.json"), "{")
        self.refused("not valid JSON", "rollback")

    def test_a_run_started_since_stops_it(self):
        self.upgraded("apply")
        write(os.path.join(self.runs, "8-implement.json"), json.dumps({"run": "8", "phase": "build"}))
        self.refused("not finished", "rollback")

    def test_a_core_that_has_moved_on_stops_it(self):
        self.upgraded("apply")
        self.git(self.core, "commit", "-q", "--allow-empty", "-m", "later")
        self.refused(f"moved since.*checkout {NEW}", "rollback")

    def test_with_nothing_to_roll_back_it_says_so(self):
        self.refused("nothing to roll back", "rollback")


if __name__ == "__main__":
    unittest.main()
