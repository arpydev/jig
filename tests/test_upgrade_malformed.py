"""Tests for upgrade.py given a file it can't make sense of: it stops, names the file and writes nothing."""
import fcntl
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import legacy_install  # noqa: E402
from legacy_install import NEW, OLD, Legacy, read, write  # noqa: E402

setUpModule = legacy_install.release_this_checkout


class Malformed(Legacy):
    def stops(self, path, *args):
        self.assertIn(path, self.refused("", *args).split("STOPPED")[1])
        self.assertEqual(self.upgrade(*args).stderr, "")


class Settings(Malformed):
    def test_hooks_in_another_shape_stop_it(self):
        path = self.path("settings.json")
        for groups in (None, 5, "x", [None], [{"hooks": None}], [{"hooks": [None]}]):
            with self.subTest(groups=groups):
                self.change_settings(lambda s: s["hooks"].update(Notification=groups))
                self.stops(path, "preview")
                self.stops(path, "apply")

    def test_a_group_with_no_hooks_and_a_file_that_only_looks_like_json_are_fine(self):
        self.change_settings(lambda s: s["hooks"].update(Notification=[{"matcher": "x"}]))
        write(self.path("CLAUDE.md"), "[mine](notes.md)\n" + read(self.path("CLAUDE.md")))
        write(self.path("workflow-core.json"), "{")
        self.upgraded("preview")
        self.upgraded("apply")
        self.upgraded("rollback")
        self.assertTrue(read(self.path("CLAUDE.md")).startswith("[mine](notes.md)\n"))


    def test_a_release_that_changes_text_in_claude_md_is_applied_and_taken_back(self):
        before, install = read(self.path("CLAUDE.md")), self.git(self.core, "show", f"{NEW}:install.sh")
        self.release_again("install.sh", install.replace("\nset -euo pipefail\n", "\nset -euo pipefail\n"
                                                         "echo New. >> \"$CLAUDE_HOME/CLAUDE.md\"\n", 1))
        self.upgraded("apply")
        self.assertEqual(read(self.path("CLAUDE.md")), before + "New.\n")
        self.upgraded("rollback")
        self.assertEqual(read(self.path("CLAUDE.md")), before)


class Marker(Malformed):
    def test_one_that_cannot_be_read_stops_it(self):
        path = self.path("run-sessions", "x.json")
        for text in ('{"run": 5}', '{"run": ["x"]}', "[]", "{", ""):
            with self.subTest(text=text):
                write(path, text)
                self.stops(path, "preview")
                self.stops(path, "apply")

    def test_one_with_no_run_is_fine(self):
        for n, marker in enumerate(({}, {"run": None}, {"run": ""}, {"overrides": []})):
            write(self.path("run-sessions", f"{n}.json"), json.dumps(marker))
        self.upgraded("preview")


class Plan(Malformed):
    def test_a_damaged_one_stops_every_command(self):
        self.upgraded("apply")
        path = os.path.join(self.backup, "plan.json")
        whole = read(path)
        plan = json.loads(whole)
        damaged = ["", "{}", "[]", "null", whole[:len(whole) // 2], "\0" * 40]
        damaged += [json.dumps({k: v for k, v in plan.items() if k != name}) for name in plan]
        damaged += [json.dumps({**plan, "entries": bad}) for bad in (None, [None], [{}])]
        damaged += [json.dumps({**plan, "binary": bad}) for bad in (None, {})]
        for text in damaged:
            for command in ("preview", "apply", "rollback"):
                with self.subTest(command=command, text=text[:60]):
                    write(path, text)
                    self.stops(path, command)
        write(path, whole)
        self.upgraded("rollback")
        self.assertEqual(self.version(), OLD)

    def test_a_damaged_one_does_not_hide_another_stop(self):
        self.upgraded("apply")
        write(os.path.join(self.backup, "plan.json"), "{}")
        folder = os.open(self.home, os.O_RDONLY)
        self.addCleanup(os.close, folder)
        fcntl.flock(folder, fcntl.LOCK_EX)
        self.stops("another upgrade is running", "rollback")

    def test_the_way_on_from_a_damaged_one_works(self):
        self.upgraded("apply")
        write(os.path.join(self.backup, "plan.json"), "{}")
        self.assertIn(f"move {self.backup} away", self.refused("damaged", "rollback"))
        os.rename(self.backup, os.path.join(self.user, "moved"))
        self.assertEqual(self.version(), NEW)
        self.assert_guarded()
        self.git(self.core, "checkout", "-q", OLD)
        legacy_install.run([f"{self.core}/install.sh", "--pack", self.pack], self.env)
        self.assert_guarded()
        self.upgraded("preview")


if __name__ == "__main__":
    unittest.main()
