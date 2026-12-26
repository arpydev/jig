"""Tests for `jig --version`, `jig init` and `jig doctor`, run through the built binary in temporary homes."""
import json
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_binary  # noqa: E402

CORE = os.path.dirname(HERE)
BINARY = os.path.join(CORE, "target", "debug", "jig")


def setUpModule():
    if not shutil.which("cargo"):
        raise unittest.SkipTest("cargo not installed")
    subprocess.run(["cargo", "build", "-q", "--manifest-path", os.path.join(CORE, "Cargo.toml")], check=True)


class Project(test_binary.Released):
    """An installed core, and a repository on GitHub with no Jig settings."""

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "my app")
        os.makedirs(self.repo)
        self.run_in(self.repo, "git", "init", "-q", "-b", "main")
        self.run_in(self.repo, "git", "remote", "add", "origin", "git@github.com:acme/app.git")

    def run_in(self, cwd, *argv, code=0):
        r = subprocess.run(argv, cwd=cwd, env=self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def jig_(self, *args, cwd=None, code=0):
        return self.run_in(cwd or self.repo, BINARY, *args, code=code)

    def write(self, name, text="x\n"):
        path = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def track(self, *names):
        for name in names:
            self.write(name)
        self.run_in(self.repo, "git", "add", "-A")

    def settings(self):
        with open(os.path.join(self.repo, ".claude", "workflow.json")) as f:
            return json.load(f)

    def assert_settings_check_passes(self):
        script = os.path.join(CORE, "skills", "setup-workflow", "scripts", "settings.py")
        self.assertEqual(self.run_in(self.repo, "python3", script, "check").strip(), "ok")


class Version(Project):
    def test_a_local_build_says_it_was_built_from_source(self):
        self.assertEqual(self.jig_("--version"), "jig built from source\n")


class Init(Project):
    def test_a_bare_repository_gets_settings_that_pass_the_check(self):
        out = self.jig_("init", "--checks", "make test")
        self.assertIn(os.path.join(self.repo, ".claude", "workflow.json"), out)
        self.assertEqual(self.settings(), {
            "version": 1, "committed": True, "tracker": {"kind": "github"}, "checks": "make test",
            "docs": {"glossary": "GLOSSARY.md", "adr": "docs/adr"}, "runData": "~/.jig/runs/my app",
            "verifySkill": "verify-my-app"})
        self.assert_settings_check_passes()

    def test_what_the_repository_already_has_is_found(self):
        self.write("package.json", '{"scripts": {"check": "x", "test": "y"}}')
        self.track("pnpm-lock.yaml", "docs/CONTEXT.md", "design/adr/0001-first.md", ".claude/skills/verify-shop/SKILL.md")
        self.jig_("init")
        found = self.settings()
        self.assertEqual((found["checks"], found["docs"], found["verifySkill"]),
                         ("pnpm check", {"glossary": "docs/CONTEXT.md", "adr": "design/adr"}, "verify-shop"))
        self.assert_settings_check_passes()

    def test_the_package_manager_comes_from_the_lockfile(self):
        self.write("package.json", '{"scripts": {"check": "x"}}')
        for lock, command in (("yarn.lock", "yarn run check"), ("package-lock.json", "npm run check"),
                              ("bun.lockb", "bun run check")):
            self.track(lock)
            self.assertIn(f'"checks": "{command}"', self.jig_("init", "--dry-run"))
            self.run_in(self.repo, "git", "rm", "-qf", lock)

    def test_a_linked_worktree_or_subfolder_sets_up_the_main_checkout(self):
        self.track("src/a")
        self.run_in(self.repo, "git", "commit", "-q", "-m", "x")
        work = os.path.join(self.tmp, "work tree")
        self.run_in(self.repo, "git", "worktree", "add", "-q", "-b", "work", work)
        self.jig_("init", "--checks", "true", cwd=os.path.join(work, "src"))
        self.assertEqual(self.settings()["runData"], "~/.jig/runs/my app")
        self.assertFalse(os.path.exists(os.path.join(work, ".claude")))

    def test_custom_choices(self):
        out = self.jig_("init", "--checks", "true", "--tracker", "gitlab", "--run-data", "/data/my runs", "--private")
        found = self.settings()
        self.assertEqual((found["tracker"], found["runData"], found["committed"]),
                         ({"kind": "gitlab"}, "/data/my runs", False))
        self.assertIn("settings.py' exclude", out)
        self.assert_settings_check_passes()

    def test_a_dry_run_shows_the_settings_and_writes_nothing(self):
        out = self.jig_("init", "--checks", "true", "--dry-run")
        self.assertIn("would write", out)
        self.assertIn('"kind": "github"', out)
        self.assertEqual(os.listdir(self.repo), [".git"])

    def test_a_second_run_changes_nothing(self):
        self.write(".jig/workflow.json", '{"mine": true}')
        self.assertIn("already set up", self.jig_("init", "--checks", "true"))
        self.assertEqual(os.listdir(os.path.join(self.repo, ".jig")), ["workflow.json"])
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".claude")))

    def test_broken_settings_are_named_and_kept(self):
        self.write(".claude/workflow.json", "{")
        self.assertIn("not valid JSON", self.jig_("init", "--checks", "true", code=1))
        with open(os.path.join(self.repo, ".claude", "workflow.json")) as f:
            self.assertEqual(f.read(), "{")

    def test_what_it_cannot_find_is_asked_for_by_flag(self):
        self.assertIn("--checks <command>", self.jig_("init", code=1))
        self.run_in(self.repo, "git", "remote", "remove", "origin")
        self.assertIn("--tracker", self.jig_("init", "--checks", "true", code=1))
        self.assertEqual(os.listdir(self.repo), [".git"])

    def test_wrong_usage(self):
        for args in (["--checks"], ["--checks", " "], ["--tracker", "jira"], ["--bogus"], ["--run-data", ""]):
            self.assertIn("usage: jig init", self.jig_("init", *args, code=2))
        self.assertIn("not a git repository", self.jig_("init", cwd=self.tmp, code=1))


class Doctor(Project):
    def setUp(self):
        super().setUp()
        self.sh("install.sh", "--owner", "no")
        self.jig_("init", "--checks", "true")

    def section(self, out, title):
        self.assertIn(f"{title}\n", out)
        return out.split(f"{title}\n", 1)[1].split("\n\n", 1)[0]

    def test_a_good_install_passes_and_enforcement_stays_unproven(self):
        out = self.jig_("doctor")
        self.assertRegex(self.section(out, "Programs"), r"ok +git\n +ok +python3\n")
        self.assertIn(f"ok    {self.jig} (jig-v9.1.0-linux-x86_64)", self.section(out, "Binary"))
        self.assertIn("settings pass", self.section(out, "Project"))
        self.assertRegex(self.section(out, "Guards registered"), r"ok +\d+ hook entries and links")
        self.assertRegex(self.section(out, "Guards answering (replayed offline)"), r"ok +10 calls")
        live = self.section(out, "Guards enforcing in a live session")
        self.assertRegex(live, r"^ +note +not proven")
        self.assertIn("/hooks", live)

    def test_it_changes_no_settings(self):
        with open(os.path.join(self.home, "settings.json")) as f:
            before = json.load(f)
        before["theme"] = "dark"
        with open(os.path.join(self.home, "settings.json"), "w") as f:
            json.dump(before, f)
        self.jig_("doctor")
        with open(os.path.join(self.home, "settings.json")) as f:
            self.assertEqual(json.load(f), before)

    def test_a_missing_entry_fails_registration_and_replay_each_with_its_fix(self):
        path = os.path.join(self.home, "settings.json")
        with open(path) as f:
            settings = json.load(f)
        for group in settings["hooks"]["PreToolUse"]:
            group["hooks"] = [h for h in group["hooks"] if "jig-guard.sh call" not in h["command"]]
        with open(path, "w") as f:
            json.dump(settings, f)
        out = self.jig_("doctor", code=1)
        for title, words in (("Guards registered", "missing entry"),
                             ("Guards answering (replayed offline)", "edit outside a run")):
            body = self.section(out, title)
            self.assertRegex(body, rf"FAIL +.*{words}")
            self.assertIn(f"fix: run {self.core}/install.sh", body.replace("'", ""))
        self.sh("install.sh")
        self.jig_("doctor")

    def test_unreadable_claude_settings_fail_registration(self):
        with open(os.path.join(self.home, "settings.json"), "w") as f:
            f.write("{")
        self.assertRegex(self.section(self.jig_("doctor", code=1), "Guards registered"), r"FAIL +.*can't be read")

    def test_a_damaged_binary_has_its_fix(self):
        with open(self.jig, "a") as f:
            f.write("# damage\n")
        body = self.section(self.jig_("doctor", code=1), "Binary")
        self.assertRegex(body, r"FAIL +.*not the file Jig installed")
        self.assertIn("fix: ", body)

    def test_a_check_that_dies_silently_is_a_problem(self):
        for script, title in ((os.path.join("scripts", "binary.py"), "Binary"),
                              (os.path.join("skills", "setup-workflow", "scripts", "settings.py"), "Project")):
            with self.subTest(script=script):
                path = os.path.join(self.core, script)
                with open(path) as f:
                    good = f.read()
                with open(path, "w") as f:
                    f.write("raise SystemExit(9)\n")
                self.assertRegex(self.section(self.jig_("doctor", code=1), title), r"FAIL +.*said nothing")
                with open(path, "w") as f:
                    f.write(good)

    def test_a_jig_that_jig_did_not_install_is_a_problem(self):
        os.remove(self.jig + ".sha256")
        body = self.section(self.jig_("doctor", code=1), "Binary")
        self.assertRegex(body, r"FAIL +.*not installed by Jig")
        self.assertIn("move it away first", body)

    def test_a_program_that_cannot_be_executed_is_not_found(self):
        with open(os.path.join(self.path, "claude"), "w") as f:
            f.write("x")
        self.assertRegex(self.section(self.jig_("doctor"), "Programs"), r"note +claude not found")
        os.chmod(os.path.join(self.path, "claude"), 0o755)
        self.assertRegex(self.section(self.jig_("doctor"), "Programs"), r"ok +claude")

    def test_a_binary_from_another_release_has_its_fix(self):
        self.publish("v9.2.0")
        self.assertIn("but the core is at v9.2.0", self.section(self.jig_("doctor", code=1), "Binary"))

    def test_no_binary_is_a_note(self):
        shutil.rmtree(self.bin)
        out = self.jig_("doctor", code=1)
        self.assertRegex(self.section(out, "Binary"), r"note +Jig has installed no binary")
        self.assertRegex(self.section(out, "Guards registered"), r"FAIL +no jig program runs")

    def test_optional_programs_are_notes_and_python_is_required(self):
        os.remove(os.path.join(self.path, "gh"))
        body = self.section(self.jig_("doctor"), "Programs")
        self.assertRegex(body, r"note +gh not found: .*GitHub")
        self.assertRegex(body, r"note +claude not found")
        os.remove(os.path.join(self.path, "python3"))
        out = self.jig_("doctor", code=1)
        self.assertRegex(self.section(out, "Programs"), r"FAIL +python3 not found")
        self.assertRegex(self.section(out, "Guards registered"), r"note +not checked: python3")

    def test_problems_in_the_project_settings_are_listed(self):
        self.write(".claude/workflow.json", '{"version": 1}')
        body = self.section(self.jig_("doctor", code=1), "Project")
        self.assertRegex(body, r"FAIL +missing key: checks")
        self.assertIn(".claude/workflow.json", body)

    def test_two_settings_files_that_differ_are_a_problem(self):
        self.write(".jig/workflow.json", "{}")
        self.assertRegex(self.section(self.jig_("doctor", code=1), "Project"), r"FAIL +.*two settings files that differ")

    def test_a_folder_without_settings_is_a_note_naming_init(self):
        shutil.rmtree(os.path.join(self.repo, ".claude"))
        self.assertRegex(self.section(self.jig_("doctor"), "Project"), r"note +no settings.*jig init")
        self.assertRegex(self.section(self.jig_("doctor", cwd=self.tmp), "Project"), r"note +not a git repository")

    def test_a_home_with_no_core_says_how_to_install(self):
        self.env["CLAUDE_HOME"] = os.path.join(self.tmp, "empty")
        out = self.jig_("doctor", code=1)
        self.assertRegex(self.section(out, "Guards registered"), r"FAIL +Jig isn't installed in .*empty")
        self.assertIn("./install.sh", out)

    def test_it_takes_no_arguments(self):
        self.assertIn("usage: jig doctor", self.jig_("doctor", "--fix", code=2))


if __name__ == "__main__":
    unittest.main()
