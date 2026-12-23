"""Tests for scripts/upgrade.py killed part-way: a retry finishes, a rollback goes back, and an edit is never lost.

`die.py` runs the real script and ends the process, as a kill would, straight after its next file change."""
import json
import os
import re
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import legacy_install  # noqa: E402
from legacy_install import NEW, OLD, Legacy, read, run, write  # noqa: E402

setUpModule = legacy_install.release_this_checkout
DIE = """import os, runpy, sys
def last(change):
    def wrapped(*args, **kwargs):
        change(*args, **kwargs)
        os._exit(137)
    return wrapped
os.replace, os.rename, os.remove = last(os.replace), last(os.rename), last(os.remove)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class Interrupted(Legacy):
    def setUp(self):
        super().setUp()
        self.die = os.path.join(self.user, "tools", "die.py")
        write(self.die, DIE)

    def killed(self, command):
        """Run command and kill it after its first change; False when it had none to make and finished."""
        r = run([sys.executable, self.die, self.script, command], self.env, self.user, check=False)
        self.assertIn(r.returncode, (0, 137), r.stdout + r.stderr)
        return r.returncode == 137

    def plan(self):
        return json.loads(read(os.path.join(self.backup, "plan.json")))

    def finished(self):
        """What an apply that isn't interrupted leaves; the machine is then back at v1.9.0."""
        self.upgraded("apply")
        done = self.installed()
        self.upgraded("rollback")
        return done

    def killed_after_each_change(self, command):
        """Run command again and again, each time killed after one change, until a run has none left to make."""
        times = 0
        while self.killed(command):
            times += 1
            self.assertLess(times, 50, "it makes no progress")
            yield times
        self.assertGreater(times, 6)

    def test_apply_killed_after_every_change_still_finishes(self):
        done = self.finished()
        for _ in self.killed_after_each_change("apply"):
            self.assertTrue(self.plan())
        self.assert_same(self.installed(), done)
        self.assertEqual((self.version(), self.plan()["status"]), (NEW, "applied"))

    def test_apply_killed_after_any_change_can_be_rolled_back(self):
        before = self.installed()
        half, whole = os.path.join(os.path.dirname(self.user), "half"), self.user
        for times in self.killed_after_each_change("apply"):
            with self.subTest(changes=times):
                shutil.copytree(whole, half, symlinks=True)
                self.upgraded("rollback")
                self.assert_same(self.installed(), before)
                self.assertEqual(self.version(), OLD)
                shutil.rmtree(whole)
                os.rename(half, whole)

    def test_rollback_killed_after_every_change_still_finishes(self):
        before = self.installed()
        self.upgraded("apply")
        self.script = os.path.join(self.backup, "upgrade.py")
        for _ in self.killed_after_each_change("rollback"):
            self.assertTrue(self.plan())
        self.assert_same(self.installed(), before)
        self.assertEqual((self.version(), self.plan()["status"]), (OLD, "rolled back"))

    def interrupted_after_settings(self):
        """An apply that has written settings.json and hasn't finished."""
        for _ in self.killed_after_each_change("apply"):
            if "brevity-guard" in read(self.path("settings.json")):
                return

    def test_a_retry_refuses_a_file_changed_since_and_rollback_keeps_the_change(self):
        self.interrupted_after_settings()
        self.change_settings(lambda s: s.update(theme="light"))
        out = self.refused("changed since", "apply")
        self.assertIn(self.path("settings.json"), out)
        self.upgraded("rollback")
        self.assertEqual(self.settings()["theme"], "light")
        self.assertNotIn("brevity-guard", read(self.path("settings.json")))
        self.assertEqual(self.version(), OLD)

    def test_a_retry_refuses_a_run_started_since_and_going_back_does_not(self):
        self.interrupted_after_settings()
        path = os.path.join(self.runs, "8-implement.json")
        write(path, json.dumps({"run": "8", "phase": "build"}))
        out = self.refused("1 run is not finished", "apply")
        self.assertIn(path, out)
        self.assertIn(f"{self.backup}/upgrade.py rollback", out)
        self.assertTrue(self.killed("rollback"))
        self.upgraded("rollback")
        self.assertEqual(self.version(), OLD)

    def test_a_rollback_killed_after_any_change_still_takes_out_an_edited_hook(self):
        self.upgraded("apply")
        self.change_settings(lambda s: [h.update(timeout=30) for g in s["hooks"]["UserPromptSubmit"]
                                        for h in g["hooks"] if "brevity-guard" in h["command"]])
        for _ in self.killed_after_each_change("rollback"):
            self.assertTrue(self.plan())
        self.assertNotIn("brevity-guard", read(self.path("settings.json")))
        self.assert_guarded()

    def test_a_retry_refuses_an_edit_in_the_core(self):
        self.interrupted_after_settings()
        write(os.path.join(self.core, "preferences.md"), "mine\n")
        self.assertIn("preferences.md", self.refused("uncommitted changes", "apply"))

    def half_moved(self):
        """An apply killed while git was moving the core: some files new, one gone, the commit still v1.9.0's."""
        self.assertTrue(self.killed("apply"))
        self.assertEqual(self.version(), OLD)
        for name in ("install.sh", "update.sh", "hooks/resolve.py"):
            write(os.path.join(self.core, name), self.git(self.core, "show", f"{NEW}:{name}"))
        os.remove(os.path.join(self.core, "scripts", "doctor.py"))

    def test_a_core_half_moved_by_git_is_finished_by_a_retry(self):
        done = self.finished()
        self.half_moved()
        self.upgraded("apply")
        self.assert_same(self.installed(), done)
        self.assertEqual(self.git(self.core, "status", "--porcelain"), "")

    def test_a_core_half_moved_by_git_can_be_rolled_back(self):
        before = self.installed()
        self.half_moved()
        self.upgraded("rollback")
        self.assert_same(self.installed(), before)

    def test_a_half_moved_core_never_loses_an_edit(self):
        self.half_moved()
        write(os.path.join(self.core, "hooks", "policy.py"), "mine\n")
        for command in ("apply", "rollback"):
            self.assertIn("hooks/policy.py", self.refused("doesn't track|would overwrite", command))
        os.remove(os.path.join(self.core, "hooks", "policy.py"))
        write(os.path.join(self.core, "README.md"), "mine\n")
        for command in ("apply", "rollback"):
            self.assertIn("README.md", self.refused("uncommitted changes", command))

    def test_a_file_a_kill_left_half_written_is_cleared(self):
        before = self.installed()
        self.interrupted_after_settings()
        os.symlink("nowhere", self.path("hooks", "policy.py.upgrade"))
        write(self.path("settings.json.upgrade"), "{")
        self.upgraded("rollback")
        self.assert_same(self.installed(), before)

    def test_an_unfinished_upgrade_is_named_by_preview_and_by_another_target(self):
        self.interrupted_after_settings()
        self.refused(f"upgrade to {NEW} is not finished", "preview")
        self.git(self.core, "tag", "v9.1.0", NEW)
        self.refused(f"upgrade to {NEW} is not finished", "apply", "--to", "v9.1.0")

    def test_an_unfinished_rollback_is_finished_before_another_upgrade(self):
        self.upgraded("apply")
        self.assertTrue(self.killed("rollback"))
        self.assertEqual(self.plan()["status"], "rolling back")
        self.refused("rollback is not finished", "apply")

    def test_the_old_update_finishes_an_interrupted_apply(self):
        self.interrupted_after_settings()
        run([os.path.join(self.core, "update.sh")], self.env)
        self.assert_guarded()
        self.assertRegex(self.upgraded("apply"), re.escape(f"Upgraded to {NEW}"))


if __name__ == "__main__":
    unittest.main()
