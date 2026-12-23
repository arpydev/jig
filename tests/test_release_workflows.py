"""What the release workflows would do, by running their own shell steps here. Only a run on GitHub proves the builds."""
import os
import re
import subprocess
import textwrap
import unittest

import test_binary
import test_release

WORKFLOWS = os.path.join(test_release.CORE, ".github", "workflows")


def text(workflow):
    with open(os.path.join(WORKFLOWS, workflow)) as f:
        return f.read()


def step(workflow, name):
    """The shell of a workflow's `run: |` step. An expression in it would be pasted in as code, so none is allowed."""
    script = re.search(rf"- name: {re.escape(name)}\n(?:.+\n)*? +run: \|\n((?: {{10}}.*\n)+)", text(workflow)).group(1)
    assert "${{" not in script, script
    return textwrap.dedent(script)


class Binaries(unittest.TestCase):
    def setUp(self):
        self.text = text("binaries.yml")

    def test_it_builds_the_platforms_the_installer_asks_for(self):
        self.assertEqual(sorted(re.findall(r"^ +- platform: (\S+)", self.text, re.M)),
                         sorted(test_binary.PLATFORMS.values()))

    def test_every_action_is_pinned_to_a_commit_with_its_version_in_the_step_name(self):
        pinned = r"- name: .+ \(\S+ (?:v[\d.]+|stable .+)\)\n +uses: [\w/-]+@[0-9a-f]{40}\n"
        self.assertEqual(len(re.findall(pinned, self.text)), len(re.findall(r"uses:", self.text)))

    def test_it_publishes_nothing(self):
        self.assertNotRegex(self.text, r"contents: write|gh release|release:|git push")

    def test_the_run_is_named_as_release_sh_looks_it_up(self):
        self.assertIn("run-name: ${{ inputs.version && format('Binaries {0}', inputs.version) || '' }}\n", self.text)
        with open(os.path.join(test_release.CORE, "release.sh")) as f:
            self.assertIn('title="Binaries $next"', f.read())

    def test_the_version_is_a_release_from_main_or_a_pull_requests_own(self):
        sha = "0123456789abcdef0123456789abcdef01234567"
        main, branch = "refs/heads/main", "refs/heads/feature"
        for event, ref, version, allowed in (
                ("workflow_dispatch", main, "v2.0.0", True), ("workflow_dispatch", main, "v10.12.3", True),
                ("pull_request", "refs/pull/7/merge", f"v0.0.0-{sha}", True),
                ("workflow_dispatch", branch, "v2.0.0", False), ("workflow_dispatch", "refs/tags/v2.0.0", "v2.0.0", False),
                ("workflow_dispatch", main, f"v0.0.0-{sha}", False), ("workflow_dispatch", main, "2.0.0", False),
                ("workflow_dispatch", main, "v2.0.0-rc1", False), ("workflow_dispatch", main, "v2.0.0/../x", False),
                ("workflow_dispatch", main, "v2.0.0\nv2.0.1", False), ("workflow_dispatch", main, "v2.0.0;id", False),
                ("workflow_dispatch", main, "", False)):
            with self.subTest(event=event, ref=ref, version=version):
                r = subprocess.run(["bash", "-e", "-c", step("binaries.yml", "Check the version and the branch")],
                                   env={**os.environ, "GITHUB_EVENT_NAME": event, "GITHUB_REF": ref, "GITHUB_SHA": sha,
                                        "JIG_VERSION": version}, capture_output=True, text=True)
                self.assertEqual(r.returncode == 0, allowed, r.stdout + r.stderr)

    def test_no_step_pastes_the_version_into_its_shell(self):
        for run in re.findall(r"run: (?:\|\n(?: {10}.*\n)+|.+\n)", self.text):
            self.assertNotRegex(run, r"\$\{\{(?! *matrix\.)")


class MoveReleaseBranch(test_release.Released):
    """The workflow GitHub starts when a release is published, against the same origin as release.sh."""

    def move(self, tag, code=0):
        clone = os.path.join(self.tmp, "runner-" + tag.replace("/", "-"))
        self.git(self.tmp, "clone", "-q", self.origin, clone)
        self.git(clone, "checkout", "-q", "--detach", tag)
        r = subprocess.run(["bash", "-e", "-c", step("move-release-branch.yml", "Fast-forward release to the tag")],
                           cwd=clone, env={**self.env, "TAG": tag}, capture_output=True, text=True)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout

    def test_it_changes_nothing_after_release_sh(self):
        self.commit("Add a skill")
        self.release("--yes")
        self.assertIn("already at or past v1.1.0", self.move("v1.1.0"))
        self.assert_released("v1.1.0", self.head())

    def test_it_finishes_a_release_whose_publish_reported_a_failure(self):
        self.commit("Add a skill")
        self.say(late=["release edit"])
        self.release("--yes", code=1)
        self.move("v1.1.0")
        self.say()
        self.release("--yes")
        self.assert_released("v1.1.0", self.head())

    def test_a_late_run_never_moves_the_branch_back(self):
        self.commit("Add a skill")
        self.release("--yes")
        self.commit("Add another skill")
        self.release("--yes")
        self.move("v1.1.0")
        self.assertEqual(self.on_origin("release"), self.head())

    def test_a_release_made_on_the_website_moves_the_branch(self):
        self.commit("Add a skill")
        self.git(self.core, "push", "-q", "origin", "main", "HEAD:refs/tags/v1.1.0")
        self.move("v1.1.0")
        self.assertEqual(self.on_origin("release"), self.head())


if __name__ == "__main__":
    unittest.main()
