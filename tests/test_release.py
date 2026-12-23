"""Tests for release.sh, against a throwaway bare origin and a fake gh."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


class Released(unittest.TestCase):
    """A core on main at v1.0.0, with a bare origin."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        path = os.path.join(self.tmp, "path")
        os.makedirs(path)
        shutil.copy2(os.path.join(HERE, "fake_release_gh.py"), os.path.join(path, "gh"))
        os.chmod(os.path.join(path, "gh"), 0o755)
        self.downloads = os.path.join(self.tmp, "downloads")
        os.makedirs(self.downloads)
        self.env = dict(os.environ, **GIT_ENV, FAKE_GH=self.tmp, TMPDIR=self.downloads,
                        PATH=path + os.pathsep + os.environ["PATH"])
        self.save({"runs": [], "drafts": [], "releases": [], "attested": {}, "calls": [], "say": {}})
        self.origin = os.path.join(self.tmp, "origin.git")
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", self.origin)
        self.core = os.path.join(self.tmp, "core")
        self.git(self.tmp, "clone", "-q", self.origin, self.core)
        self.git(self.core, "checkout", "-q", "-b", "main")
        os.makedirs(os.path.join(self.core, "scripts"))
        shutil.copy2(os.path.join(CORE, "release.sh"), self.core)
        shutil.copy2(os.path.join(CORE, "scripts", "binary.py"), os.path.join(self.core, "scripts"))
        self.git(self.core, "add", "release.sh", "scripts/binary.py")
        self.commit("Add release.sh")
        self.git(self.core, "tag", "-a", "v1.0.0", "-m", "v1.0.0")
        self.git(self.core, "push", "-q", "origin", "main", "v1.0.0", "v1.0.0^{commit}:refs/heads/release")

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True,
                              check=True).stdout.strip()

    def commit(self, title):
        self.git(self.core, "commit", "-q", "--allow-empty", "-m", title)

    def commit_elsewhere(self, branch, title):
        other = os.path.join(self.tmp, "other")
        self.git(self.tmp, "clone", "-q", "-b", branch, self.origin, other)
        self.git(other, "commit", "-q", "--allow-empty", "-m", title)
        self.git(other, "push", "-q", "origin", branch)
        return self.git(other, "rev-parse", "HEAD")

    def state(self):
        with open(os.path.join(self.tmp, "state.json")) as f:
            return json.load(f)

    def save(self, state):
        with open(os.path.join(self.tmp, "state.json"), "w") as f:
            json.dump(state, f)

    def say(self, **say):
        self.save({**self.state(), "say": say, "calls": []})

    def release(self, *args, code=0):
        r = subprocess.run([os.path.join(self.core, "release.sh"), *args], env=self.env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        self.assertEqual(os.listdir(self.downloads), [])
        return r

    def head(self):
        return self.git(self.core, "rev-parse", "HEAD")

    def on_origin(self, name):
        return self.git(self.origin, "rev-parse", name + "^{commit}")

    def origin_tags(self):
        return self.git(self.origin, "tag").split()

    def assert_not_released(self):
        self.assertEqual(self.origin_tags(), ["v1.0.0"])
        self.assertEqual(self.git(self.core, "tag").split(), ["v1.0.0"])
        self.assertEqual(self.on_origin("release"), self.on_origin("v1.0.0"))
        self.assertEqual(self.state()["releases"], [])

    def assert_released(self, version, commit):
        self.assertEqual(self.on_origin(version), commit)
        self.assertEqual(self.on_origin("release"), commit)
        state = self.state()
        self.assertEqual(state["drafts"], [])
        files = ["SHA256SUMS", f"jig-{version}-linux-arm64", f"jig-{version}-linux-x86_64"]
        self.assertEqual([r["files"] for r in state["releases"] if r["tagName"] == version], [files])


class Release(Released):
    def test_a_new_skill_is_a_minor_release(self):
        self.commit("Add the status-flow skill")
        self.commit("Fix a typo in grilling")
        self.release("--yes")
        self.assert_released("v1.1.0", self.head())
        release = self.state()["releases"][0]
        self.assertEqual(release["title"], "v1.1.0")
        self.assertEqual(release["notes"], "- Add the status-flow skill\n- Fix a typo in grilling")

    def test_a_second_release_follows_the_first(self):
        self.commit("Add a skill")
        self.release("--yes")
        self.commit("Add another skill")
        self.release("--yes")
        self.assert_released("v1.2.0", self.head())

    def test_never_overwrites_a_release_branch_that_moved_elsewhere(self):
        moved = self.commit_elsewhere("release", "Commit to release by hand")
        self.commit("Add a skill")
        self.assertIn("release branch", self.release("--yes", code=1).stderr)
        self.assertEqual(self.on_origin("release"), moved)
        self.assertEqual(self.origin_tags(), ["v1.0.0"])
        self.assertEqual(self.state()["calls"], [])

    def test_only_fixes_is_a_patch_release(self):
        self.commit("Fix update.sh on a detached HEAD")
        self.commit("Fixes the hook timeout")
        self.release("--yes")
        self.assertIn("v1.0.1", self.origin_tags())

    def test_major_only_by_flag(self):
        self.git(self.core, "tag", "-a", "v1.4.2", "-m", "v1.4.2")
        self.commit("Add a big change")
        self.release("--major", "--yes")
        self.assertIn("v2.0.0", self.origin_tags())

    def test_pushes_unpushed_commits_before_the_build(self):
        self.commit("Add a skill")
        self.release("--yes")
        self.assertEqual(self.on_origin("main"), self.head())

    def test_dry_run_changes_nothing(self):
        self.commit("Add a skill")
        r = self.release("--dry-run")
        self.assertIn("Release v1.1.0 (last: v1.0.0)", r.stdout)
        self.assertIn("- Add a skill", r.stdout)
        self.assertEqual(self.state()["calls"], [])
        self.assertNotEqual(self.on_origin("main"), self.head())
        self.assert_not_released()

    def test_nothing_to_release(self):
        self.assertIn("nothing to release", self.release("--yes").stdout)
        self.assert_not_released()

    def test_asks_without_yes_and_refuses_with_no_terminal(self):
        self.commit("Add a skill")
        self.assertIn("rerun with --yes", self.release(code=1).stderr)
        self.assertEqual(self.state()["runs"], [])
        self.assert_not_released()

    def test_refuses_when_behind_origin(self):
        self.commit_elsewhere("main", "Add elsewhere")
        self.commit("Add a skill")
        self.assertIn("behind origin/main", self.release("--yes", code=1).stderr)

    def test_refuses_off_main(self):
        self.git(self.core, "checkout", "-q", "-b", "feature")
        self.commit("Add a skill")
        self.assertIn("cut from main", self.release("--yes", code=1).stderr)

    def test_ignores_tags_that_are_not_releases(self):
        self.git(self.core, "tag", "v9.0.0-rc1")
        self.commit("Add a skill")
        self.assertIn("Release v1.1.0", self.release("--dry-run").stdout)


class BinariesFirst(Released):
    """The tag never exists before the binaries are proven, attached and from the release commit."""

    def setUp(self):
        super().setUp()
        self.commit("Add a skill")

    def test_a_failed_build_tags_nothing_and_a_rerun_builds_again(self):
        self.say(build="failure")
        r = self.release("--yes", code=1)
        self.assertIn("https://github.com/arpydev/jig/actions/runs/100", r.stderr)
        self.assert_not_released()
        self.assertEqual(self.state()["drafts"], [])
        self.say()
        self.release("--yes")
        self.assertEqual(len(self.state()["runs"]), 2)
        self.assert_released("v1.1.0", self.head())

    def test_main_moving_before_the_build_starts_tags_nothing(self):
        self.say(push="workflow run")
        self.assertIn(f"not {self.head()}", self.release("--yes", code=1).stderr)
        self.assertNotIn("run watch", self.state()["calls"])
        self.assertEqual(self.state()["drafts"], [])
        self.assert_not_released()

    def test_main_moving_during_the_build_still_releases_the_commit_that_was_built(self):
        self.say(push="run watch")
        self.release("--yes")
        self.assertNotEqual(self.on_origin("main"), self.head())
        self.assert_released("v1.1.0", self.head())

    def test_a_file_missing_damaged_unexpected_or_attested_elsewhere_tags_nothing(self):
        for say, words in (({"lose": "jig-v1.1.0-linux-arm64"}, "jig-v1.1.0-linux-arm64: missing"),
                           ({"lose": "SHA256SUMS"}, "no checksum"),
                           ({"damage": "jig-v1.1.0-linux-x86_64"}, "jig-v1.1.0-linux-x86_64: damaged"),
                           ({"foreign": "jig-v1.1.0-linux-arm64"}, "jig-v1.1.0-linux-arm64: its attestation"),
                           ({"add": "jig-v1.1.0-plan9"}, "jig-v1.1.0-plan9: not a file")):
            with self.subTest(**say):
                self.say(**say)
                self.assertIn(words, self.release("--yes", code=1).stdout)
                self.assertEqual(self.state()["drafts"], [])
                self.assert_not_released()

    def test_a_step_that_fails_tags_nothing_and_a_rerun_finishes_with_the_same_build(self):
        for command in ("run view", "run download", "release create", "release edit"):
            with self.subTest(command):
                self.say(fail=[command])
                self.release("--yes", code=1)
                self.assert_not_released()
        self.say()
        self.release("--yes")
        self.assertEqual(len(self.state()["runs"]), 1)
        self.assert_released("v1.1.0", self.head())

    def test_a_failed_check_for_drafts_stops_before_anything_is_pushed(self):
        self.say(fail=["release list"])
        self.release("--yes", code=1)
        self.assertNotEqual(self.on_origin("main"), self.head())
        self.assert_not_released()

    def test_a_lost_connection_while_waiting_is_not_a_failed_build(self):
        self.say(fail=["run watch"])
        self.assertIn("rerun", self.release("--yes", code=1).stderr)
        self.assert_not_released()
        self.say()
        self.release("--yes")
        self.assertEqual(len(self.state()["runs"]), 1)

    def test_a_dispatch_that_names_no_run_is_picked_up_by_the_rerun(self):
        self.say(silent=True)
        self.assertIn("didn't say which run it is; rerun", self.release("--yes", code=1).stderr)
        self.say()
        self.release("--yes")
        self.assertEqual(len(self.state()["runs"]), 1)
        self.assert_released("v1.1.0", self.head())

    def test_leftover_drafts_of_this_version_are_replaced_and_others_kept(self):
        self.say(late=["release create"])
        self.release("--yes", code=1)
        self.say()
        leftover = self.state()["drafts"][0]
        other = {**leftover, "tagName": "v3.0.0"}
        self.save({**self.state(), "drafts": [other, leftover, leftover]})
        self.assertIn("Replaces 2 draft(s) of v1.1.0", self.release("--yes").stdout)
        self.assertEqual(self.state()["drafts"], [other])
        self.assertEqual(self.on_origin("v1.1.0"), self.head())

    def test_a_build_of_an_older_commit_or_another_version_is_not_reused(self):
        self.say(fail=["run download"])
        self.release("--yes", code=1)
        self.commit("Add another skill")
        self.release("--yes", code=1)
        self.say()
        self.release("--major", "--yes")
        self.assertEqual([r["displayTitle"] for r in self.state()["runs"]],
                         ["Binaries v1.1.0", "Binaries v1.1.0", "Binaries v2.0.0"])
        self.assert_released("v2.0.0", self.head())

    def test_a_publish_that_worked_but_reported_failure_leaves_nothing_to_do(self):
        self.say(late=["release edit"])
        self.assertIn("Rerun", self.release("--yes", code=1).stderr)
        self.say()
        self.assertIn("nothing to release", self.release("--yes").stdout)
        self.assertEqual(self.on_origin("v1.1.0"), self.head())
        self.assertEqual(len(self.state()["releases"]), 1)

    def test_a_tag_that_appeared_elsewhere_meanwhile_is_reported(self):
        self.say(tagged=True)
        r = self.release("--yes", code=1)
        self.assertIn(f"v1.1.0 is not at {self.head()}", r.stderr)
        self.assertEqual(self.on_origin("release"), self.on_origin("v1.0.0"))

    def test_a_release_branch_that_cannot_move_is_reported_with_the_command_that_moves_it(self):
        hook = os.path.join(self.origin, "hooks", "update")
        os.makedirs(os.path.dirname(hook), exist_ok=True)
        with open(hook, "w") as f:
            f.write('#!/bin/sh\n[ "$1" != refs/heads/release ]\n')
        os.chmod(hook, 0o755)
        r = self.release("--yes", code=1)
        self.assertIn("v1.1.0 is published", r.stderr)
        self.assertIn("push origin v1.1.0^{commit}:refs/heads/release", r.stderr)


class WebsiteDeploys(unittest.TestCase):
    def test_vercel_does_not_deploy_from_main(self):
        with open(os.path.join(CORE, "website", "vercel.json")) as f:
            config = json.load(f)
        self.assertIs(config["git"]["deploymentEnabled"]["main"], False)


if __name__ == "__main__":
    unittest.main()
