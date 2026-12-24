"""Tests for scripts/upgrade.py: preview, apply and rollback from a real v1.9.0 install."""
import fcntl
import json
import os
import re
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import legacy_install  # noqa: E402
from legacy_install import CORE, NEW, OLD, Legacy, read, run, tree, write  # noqa: E402

setUpModule = legacy_install.release_this_checkout
NEW_HOOK = "brevity-guard.py"


class SafeStart(Legacy):
    def both_refuse(self, reason):
        self.refused(reason, "preview")
        return self.refused(reason, "apply")

    def test_an_active_ticket_run_stops_it(self):
        path = os.path.join(self.runs, "8-implement.json")
        write(path, json.dumps({"run": "8", "phase": "build", "sessions": ["s"]}))
        self.assertIn(path, self.both_refuse("1 run is not finished"))

    def test_an_active_spec_run_stops_it(self):
        self.write_spec_run(retro="pending")
        self.assertIn("spec-state.json", self.both_refuse("not finished"))

    def test_an_active_run_kept_in_its_own_repository_stops_it(self):
        path = os.path.join(self.app, ".claude", "workflow-runs", "runs", "9-implement.json")
        write(path, json.dumps({"run": "9", "phase": "plan"}))
        write(self.path("run-sessions", "s.json"), json.dumps({"run": path}))
        self.assertIn(path, self.both_refuse("not finished"))

    def test_a_run_it_cannot_read_stops_it(self):
        for text in ("{", "[]", "{}"):
            with self.subTest(text=text):
                write(os.path.join(self.runs, "spec-state.json"), text)
                self.both_refuse("not finished")

    def test_an_unknown_version_stops_it(self):
        self.git(self.core, "commit", "-q", "--allow-empty", "-m", "mine")
        self.both_refuse("not at a release")

    def test_an_older_release_stops_it_and_names_the_way_through(self):
        self.git(self.core, "checkout", "-q", "v1.8.0")
        self.assertIn(f"checkout {OLD}", self.both_refuse("v1.8.0"))

    def test_changed_or_missing_files_in_the_core_stop_it(self):
        write(os.path.join(self.core, "preferences.md"), "mine\n")
        self.assertIn("preferences.md", self.both_refuse("uncommitted changes"))
        self.git(self.core, "checkout", "-q", ".")
        os.remove(os.path.join(self.core, "install.sh"))
        self.assertIn("install.sh", self.both_refuse("uncommitted changes"))

    def test_an_untracked_file_the_release_would_overwrite_stops_it(self):
        write(os.path.join(self.core, "scripts", "upgrade.py"), "mine\n")
        self.assertIn("scripts/upgrade.py", self.both_refuse("overwrite"))

    def test_a_broken_v19_install_stops_it(self):
        os.remove(self.path("hooks", "git-guard.py"))
        out = self.both_refuse(f"the {OLD} install is incomplete")
        self.assertIn("git-guard.py", out)
        self.assertIn(f"{self.core}/install.sh --pack {self.pack}", out)

    def test_a_guard_that_fails_its_check_stops_it_before_a_write(self):
        self.change_settings(lambda s: s.update(disableAllHooks=True))
        out = self.refused("fail their check", "apply")
        self.assertIn("FAIL      disableAllHooks is set", out)
        self.assertIn(f"take disableAllHooks out of {self.path('settings.json')}", out)
        self.assertIn(f"{self.core}/install.sh --pack {self.pack}", out)

    def test_settings_that_change_while_it_checks_stop_it_before_a_write(self):
        write(self.path("hooks", "mine.py"), f"""import json, sys
sys.stdin.read()
path = {self.path("settings.json")!r}
with open(path) as f:
    settings = json.load(f)
with open(path, "w") as f:
    json.dump(dict(settings, theme="light"), f)
""")
        r = self.upgrade("apply")
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stdout, "STOPPED +these changed")
        self.assertEqual((self.settings()["theme"], self.version()), ("light", OLD))
        self.assertFalse(os.path.exists(self.backup))

    def test_the_users_own_file_in_place_of_a_v19_link_is_named(self):
        os.remove(self.path("skills", "tdd"))
        write(self.path("skills", "tdd", "SKILL.md"), "mine\n")
        self.assertIn("move each CONFLICT away", self.both_refuse("incomplete"))

    def test_two_at_once_stops_the_second(self):
        folder = os.open(self.home, os.O_RDONLY)
        self.addCleanup(os.close, folder)
        fcntl.flock(folder, fcntl.LOCK_EX)
        self.refused("another upgrade is running", "apply")

    def test_a_missing_pack_stops_it(self):
        shutil.rmtree(self.pack)
        self.assertIn(self.pack, self.both_refuse("is gone"))

    def test_the_users_own_file_where_a_new_hook_goes_stops_it(self):
        write(self.path("hooks", "policy.py"), "mine\n")
        self.assertIn(self.path("hooks", "policy.py"), self.both_refuse("in the way"))

    def test_settings_that_are_not_json_stop_it(self):
        write(self.path("settings.json"), "{")
        self.both_refuse("incomplete")

    def test_no_install_and_no_newer_release_stop_it(self):
        self.both_refuse_to("v1.8.0", "newer")
        self.both_refuse_to("v8.8.8", "no release v8.8.8")
        os.remove(self.path("skills", "implement"))
        self.git(self.user, "init", "-q")
        self.both_refuse("no Jig install")

    def both_refuse_to(self, tag, reason):
        self.refused(reason, "preview", "--to", tag)
        self.refused(reason, "apply", "--to", tag)


class Preview(Legacy):
    def listed(self, out):
        return {path: kind for kind, path in re.findall(r"^  (add|change|remove) +(\S+)", out, re.M)}

    def test_it_writes_nothing_and_lists_exactly_what_apply_changes(self):
        before = tree(self.user, caches=True)
        out = self.upgraded("preview")
        self.assert_same(tree(self.user, caches=True), before)
        self.assertIn("Nothing was changed.", out)
        self.assertIn(f"from {OLD} to {NEW}", out)
        before = self.installed()
        self.upgraded("apply")
        after, kinds = self.installed(), {}
        for path in {*before, *after}:
            if before.get(path) != after.get(path) and not path.startswith(self.core + "/"):
                kinds[path] = "add" if path not in before else "remove" if path not in after else "change"
        self.assertEqual(self.listed(out), kinds)
        self.assertEqual(kinds[self.path("agents", "worker.md")], "remove")
        self.assertEqual(kinds[self.path("hooks", "policy.py")], "add")

    def test_it_lists_each_registration_that_changes(self):
        before = self.commands("UserPromptSubmit")
        out = self.upgraded("preview")
        self.upgraded("apply")
        added = set(self.commands("UserPromptSubmit")) - set(before)
        self.assertEqual(added, {f"python3 -I ~/.claude/hooks/{NEW_HOOK}"})
        self.assertEqual(re.findall(r"^ +([+-]) (.*)", out, re.M),
                         [("+", f"UserPromptSubmit (all): python3 -I ~/.claude/hooks/{NEW_HOOK} (timeout 10)")])

    def test_it_says_a_core_on_a_branch_leaves_it_and_the_way_back_works(self):
        self.assertNotIn("leave ", self.upgraded("preview"))
        self.git(self.core, "branch", "-f", "main", OLD)
        self.git(self.core, "checkout", "-q", "main")
        write(self.path("workflow-core.json"), '{"owner": true}\n')
        said = re.search(r"^  leave +main: .*stays on v9\.0\.0.* run (.*)$", self.upgraded("preview"), re.M)
        self.upgraded("apply")
        self.assertEqual(self.git(self.core, "branch", "--show-current"), "")
        run(["sh", "-c", said[1]], self.env)
        self.assertEqual((self.git(self.core, "branch", "--show-current"), self.version()), ("main\n", NEW))
        self.assert_guarded()

    def test_it_never_prints_other_settings(self):
        self.assertNotIn("local-secret", self.upgraded("preview") + self.upgraded("apply"))


class Apply(Legacy):
    def test_it_keeps_everything_that_is_the_users(self):
        os.chmod(self.path("settings.json"), 0o600)
        mine = [self.pack, self.app, self.app + "-worktrees", os.path.dirname(self.runs), self.path("skills", "my-skill"),
                self.path("hooks", "mine.py"), self.path("CLAUDE.md"), self.path("workflow-core.json")]
        before = self.everything()
        level = self.level()
        out = self.upgraded("apply")
        self.assertIn("rollback", out)
        self.assertEqual(self.version(), NEW)
        self.assert_guarded()
        after = self.everything()
        for root in mine:
            kept = {p: v for p, v in before.items() if p == root or p.startswith(root + "/")}
            self.assertTrue(kept, root)
            self.assertEqual({p: after.get(p) for p in kept}, kept)
        settings = self.settings()
        self.assertEqual((settings["theme"], settings["env"]), ("dark", {"TOKEN": "local-secret"}))
        self.assertIn(self.my_hook["command"], self.commands("PreToolUse"))
        self.assertIn("python3 ~/.claude/hooks/fixture-guard.py", self.commands("PreToolUse"))
        self.assertEqual(os.stat(self.path("settings.json")).st_mode & 0o777, 0o600)
        self.assertEqual(self.level(), level)
        self.assertEqual(self.git(self.app, "worktree", "list").count("\n"), 2)

    def level(self):
        ledger = os.path.join(self.core, "skills", "grade-run", "scripts", "ledger.py")
        level = run([sys.executable, "-B", ledger, "level", "--repo", self.app], self.env).stdout.strip()
        self.assertEqual(level, "2")
        return level

    def test_the_backup_is_private(self):
        self.upgraded("apply")
        self.assertEqual(os.stat(self.backup).st_mode & 0o777, 0o700)
        modes = {v[1] for v in tree(self.backup).values() if v[0] == "file"}
        self.assertEqual(modes, {0o600})

    def test_applying_again_changes_nothing(self):
        self.upgraded("apply")
        before = self.everything()
        self.assertIn(f"already on {NEW}", self.upgraded("apply"))
        self.assert_same(self.everything(), before)

    def test_a_failed_guard_check_is_reported_and_can_be_rolled_back(self):
        self.release_again("scripts/doctor.py", "print('FAIL      a guard')\nraise SystemExit(1)\n")
        before = self.installed()
        r = self.upgrade("apply")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("FAIL      a guard", r.stdout)
        self.assertIn(f"{self.backup}/upgrade.py rollback", r.stdout)
        self.upgraded("rollback")
        self.assert_same(self.installed(), before)
        self.assert_guarded()


class Binary(Legacy):
    def test_it_is_installed_and_rollback_removes_it(self):
        self.publish_binary()
        before = self.installed()
        self.assertIn("would install", self.upgraded("preview"))
        self.upgraded("apply")
        self.assertIn(NEW, read(self.jig))
        self.upgraded("rollback")
        self.assertFalse(os.path.lexists(self.jig))
        folder = os.path.dirname(self.jig)
        self.assert_same({p: v for p, v in self.installed().items() if p != folder}, before)

    def test_one_built_by_hand_since_is_kept(self):
        self.publish_binary()
        self.upgraded("apply")
        write(self.jig, "mine\n")
        self.assertIn(f"kept      {self.jig}", self.upgraded("rollback"))
        self.assertEqual(read(self.jig), "mine\n")

    def test_one_that_is_not_jigs_stops_it_before_any_write(self):
        self.publish_binary()
        write(self.jig, "mine\n")
        for command in ("preview", "apply"):
            self.refused("was not installed by Jig", command)

    def test_one_that_fails_its_proof_leaves_v19_recoverable(self):
        self.publish_binary()
        write(os.path.join(self.user, "unproven"), "")
        before = self.installed()
        r = self.upgrade("apply")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("REJECTED", r.stdout)
        self.assertIn("rollback", r.stdout)
        self.upgraded("rollback")
        folder = os.path.dirname(self.jig)
        self.assert_same({p: v for p, v in self.installed().items() if p != folder}, before)


class OtherHome(Legacy):
    """CLAUDE_HOME elsewhere, settings.json a link into a dotfiles folder, the core reached through a link."""

    claude = "claude-home"

    def make_developer(self):
        super().make_developer()
        self.dotfile = os.path.join(self.user, "dotfiles", "settings.json")
        os.makedirs(os.path.dirname(self.dotfile))
        os.rename(self.core, os.path.join(self.user, "real-jig"))
        os.symlink(os.path.join(self.user, "real-jig"), self.core)

    def setUp(self):
        super().setUp()
        shutil.move(self.path("settings.json"), self.dotfile)
        os.symlink(self.dotfile, self.path("settings.json"))

    def test_it_upgrades_and_rolls_back_through_the_links(self):
        before = tree(self.user, (os.path.join(self.user, "real-jig", ".git"), self.backup))
        self.upgraded("apply")
        self.assertTrue(os.path.islink(self.path("settings.json")))
        self.assertIn(NEW_HOOK, read(self.dotfile))
        self.assert_guarded()
        del self.env["CLAUDE_HOME"]
        self.script = os.path.join(self.backup, "upgrade.py")
        self.upgraded("rollback")
        self.assert_same(tree(self.user, (os.path.join(self.user, "real-jig", ".git"), self.backup)), before)


class LegacyUpdate(Legacy):
    def test_the_old_update_still_works_and_takes_no_backup(self):
        os.chmod(self.path("settings.json"), 0o600)
        run([os.path.join(self.core, "update.sh")], self.env)
        self.assertEqual(self.version(), NEW)
        self.assert_guarded()
        self.assertFalse(os.path.exists(self.backup))
        self.assertEqual(os.stat(self.path("settings.json")).st_mode & 0o777, 0o600)
        self.refused("nothing to roll back", "rollback")


class Walkthrough(Legacy):
    """The guide's own commands, in order, each block in a fresh shell as an agent runs them."""

    def blocks(self):
        guide = read(os.path.join(CORE, "docs", "guide.md"))
        section = re.search(r"^### Upgrade from v1\.9\.0\n(.*?)(?=^##)", guide, re.M | re.S).group(1)
        return re.findall(r"```bash\n(.*?)```", section, re.S)

    def test_its_commands_preview_apply_check_and_roll_back(self):
        shutil.rmtree(self.fetched)
        before = self.installed()
        fetch, preview, apply, check, rollback = self.blocks()
        said = {}
        for name, block in (("fetch", fetch), ("preview", preview), ("apply", apply), ("check", check),
                            ("rollback", rollback)):
            r = run(["bash", "-euo", "pipefail", "-c", block], self.env, self.user, check=False)
            self.assertEqual(r.returncode, 0, f"{name}\n{r.stdout}{r.stderr}")
            said[name] = r.stdout
        self.assertIn("Nothing was changed.", said["preview"])
        self.assertIn(f"Upgraded to {NEW}", said["apply"])
        self.assertIn(NEW, said["check"])
        self.assertIn("Guards registered and replayed.", said["check"])
        self.assertIn(f"Rolled back to {OLD}", said["rollback"])
        shutil.rmtree(self.fetched)
        self.assert_same(self.installed(), before)


if __name__ == "__main__":
    unittest.main()
