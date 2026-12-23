"""Tests for upgrade.py rollback: v1.9.0 comes back exactly, and what the user changed since stays."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import legacy_install  # noqa: E402
from legacy_install import NEW, OLD, Legacy, read, write  # noqa: E402

setUpModule = legacy_install.release_this_checkout
NEW_HOOK = "brevity-guard.py"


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
