"""Tests for upgrade.py rollback and the hooks in settings.json: one the upgrade added never outlives its file, and
the user's own and v1.9.0's stay, whatever was edited since."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import legacy_install  # noqa: E402
from legacy_install import Legacy, read, run, write  # noqa: E402

setUpModule = legacy_install.release_this_checkout
ADDED = "brevity-guard.py"
LATER = {"type": "command", "command": "true # later", "timeout": 1}


class Hooks(Legacy):
    def registered(self):
        """[(event, matcher, hook)] for every hook in settings.json."""
        return [(event, group.get("matcher"), hook) for event, groups in self.settings()["hooks"].items()
                for group in groups or [] for hook in group["hooks"]]

    def added(self, settings):
        """(the group, the hook) the upgrade added."""
        return next((g, h) for g in settings["hooks"]["UserPromptSubmit"] for h in g["hooks"] if ADDED in h["command"])

    def assert_every_hook_has_its_file(self):
        for event, _, hook in self.registered():
            command = " ".join([hook["command"], *hook.get("args", [])])
            r = subprocess.run(["sh", "-c", command], env=self.env, cwd=self.user, input="{}", capture_output=True,
                               text=True, timeout=60)
            self.assertNotIn("No such file", r.stderr, event)

    def rolled_back_after(self, edit):
        self.upgraded("apply")
        self.change_settings(edit)
        self.upgraded("rollback")
        self.assertFalse(os.path.lexists(self.path("hooks", ADDED)))
        self.assert_every_hook_has_its_file()
        self.assertNotIn(ADDED, read(self.path("settings.json")))
        self.assert_guarded()


class Added(Hooks):
    def test_it_goes_whichever_field_was_edited(self):
        before = self.registered()
        script = self.path("hooks", ADDED)
        edits = ({"timeout": 30}, {"statusMessage": "x"}, {"async": True}, {"command": f"python3 {script} --quiet"},
                 {"command": f'python3 "$HOME"/.claude/hooks/{ADDED}'}, {"command": f"python3 '{script}'; true"},
                 {"command": "python3", "args": ["-I", script]})
        for edit in edits:
            with self.subTest(edit=edit):
                self.rolled_back_after(lambda s: self.added(s)[1].update(edit))
                self.assertEqual(self.registered(), before)

    def test_it_goes_from_wherever_it_was_moved_or_copied(self):
        def move(settings):
            group, hook = self.added(settings)
            group["hooks"].remove(hook)
            settings["hooks"]["Stop"] = [{"hooks": [hook]}]
            settings["hooks"]["PreToolUse"].append({"matcher": "WebFetch", "hooks": [hook, LATER]})
        self.rolled_back_after(move)
        self.assertNotIn("Stop", self.settings()["hooks"])
        self.assertEqual(self.settings()["hooks"]["PreToolUse"][-1], {"matcher": "WebFetch", "hooks": [LATER]})

    def test_it_goes_from_a_group_the_user_edited_around_it(self):
        def split(settings):
            group, hook = self.added(settings)
            group["hooks"].remove(hook)
            settings["hooks"]["UserPromptSubmit"].append({"matcher": "mine", "note": "x", "hooks": [LATER, hook]})
        self.rolled_back_after(split)
        self.assertEqual(self.settings()["hooks"]["UserPromptSubmit"][-1],
                         {"matcher": "mine", "note": "x", "hooks": [LATER]})

    def test_it_goes_when_its_link_was_made_again_through_another_path(self):
        self.upgraded("apply")
        link, other = self.path("hooks", ADDED), os.path.join(self.user, "other-jig")
        os.symlink(self.core, other)
        os.remove(link)
        os.symlink(os.path.join(other, "hooks", ADDED), link)
        self.change_settings(lambda s: self.added(s)[1].update(statusMessage="x"))
        self.upgraded("rollback")
        self.assertFalse(os.path.lexists(link))
        self.assert_every_hook_has_its_file()


    def test_it_goes_when_it_runs_the_file_in_the_core_itself(self):
        self.rolled_back_after(lambda s: self.added(s)[1].update(command=f"python3 {self.core}/hooks/{ADDED}"))

    def test_it_goes_when_the_users_own_link_in_its_place_leads_nowhere(self):
        self.upgraded("apply")
        os.remove(self.path("hooks", ADDED))
        os.symlink("/nowhere", self.path("hooks", ADDED))
        self.upgraded("rollback")
        self.assertEqual(os.readlink(self.path("hooks", ADDED)), "/nowhere")
        self.assert_every_hook_has_its_file()


class Kept(Hooks):
    def test_a_hook_whose_arguments_look_like_settings_stays(self):
        own = {"type": "command", "command": "true", "args": ["hooks", ADDED], "timeout": 1}
        self.upgraded("apply")
        self.change_settings(lambda s: self.added(s)[0]["hooks"].append(own))
        self.upgraded("rollback")
        self.assertIn(own, [h for _, _, h in self.registered()])

    def test_the_users_hooks_and_v19s_stay_with_their_edits(self):
        own = {"type": "command", "command": f"python3 {self.user}/tools/hooks/{ADDED}", "timeout": 2}
        write(os.path.join(self.user, "tools", "hooks", ADDED), "")

        def edit(settings):
            group, hook = self.added(settings)
            hook["statusMessage"] = "x"
            group["hooks"] += [LATER, own]
            for h in group["hooks"]:
                if "run-guard" in h["command"]:
                    h["statusMessage"] = "mine"
            settings["hooks"]["Notification"] = None
            settings["theme"] = "light"
        self.upgraded("apply")
        self.change_settings(edit)
        self.upgraded("rollback")
        hooks = [h for e, _, h in self.registered() if e == "UserPromptSubmit"]
        self.assertEqual([h for h in hooks if ADDED in h["command"]], [own])
        self.assertIn(LATER, hooks)
        self.assertEqual([h.get("statusMessage") for h in hooks if "run-guard" in h["command"]], ["mine"])
        self.assertEqual((self.settings()["theme"], self.settings()["hooks"]["Notification"]), ("light", None))
        self.assert_every_hook_has_its_file()
        self.assert_guarded()

    def test_one_whose_file_the_user_replaced_stays_with_it(self):
        path = self.path("hooks", ADDED)
        for edit in ({}, {"timeout": 30}):
            with self.subTest(edit=edit):
                self.upgraded("apply")
                os.remove(path)
                write(path, "mine\n")
                self.change_settings(lambda s: self.added(s)[1].update(edit))
                hook = self.added(self.settings())[1]
                self.upgraded("rollback")
                self.assertEqual(read(path), "mine\n")
                self.assertIn(hook, [h for _, _, h in self.registered()])
                self.assert_guarded()
                self.change_settings(lambda s: self.added(s)[0]["hooks"].remove(hook))
                os.remove(path)

    def test_one_whose_file_the_user_replaced_stays_in_settings_nobody_touched(self):
        self.upgraded("apply")
        os.remove(self.path("hooks", ADDED))
        write(self.path("hooks", ADDED), "mine\n")
        self.upgraded("rollback")
        self.assertIn(ADDED, read(self.path("settings.json")))

    def test_an_edit_that_v19s_check_refuses_stays_and_names_the_repair(self):
        self.upgraded("apply")

        def edit(settings):
            for group in settings["hooks"]["UserPromptSubmit"]:
                for hook in group["hooks"]:
                    if "run-guard" in hook["command"]:
                        hook["timeout"] = 99
        self.change_settings(edit)
        r = self.upgrade("rollback")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("has timeout 99", r.stdout)
        self.assertEqual([h["timeout"] for e, _, h in self.registered()
                          if e == "UserPromptSubmit" and "run-guard" in h["command"]], [99])
        self.assertIn(f"{self.core}/install.sh --pack {self.pack}", r.stdout)
        run([f"{self.core}/install.sh", "--pack", self.pack], self.env)
        self.assertIn("Rolled back", self.upgraded("rollback"))
        self.assertNotIn(ADDED, json.dumps(self.settings()))


class OtherHome(Hooks):
    claude = "claude-home"

    def test_it_goes_when_it_is_registered_by_its_full_path(self):
        self.rolled_back_after(lambda s: self.added(s)[1].update(statusMessage="x"))


if __name__ == "__main__":
    unittest.main()
