"""Tests for the GitHub workflows' text: what they build, check and install. Only a run on GitHub proves the jobs."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_binary  # noqa: E402

PLATFORMS = test_binary.PLATFORMS


def workflow(name):
    with open(os.path.join(test_binary.CORE, ".github", "workflows", name)) as f:
        return f.read()


class Checks(unittest.TestCase):
    def setUp(self):
        self.text = workflow("checks.yml")

    def test_ci_installs_rust_with_clippy_and_rustfmt_before_the_checks(self):
        self.assertIn("dtolnay/rust-toolchain@stable", self.text)
        self.assertRegex(self.text, r"components:\s*clippy,\s*rustfmt")
        self.assertLess(self.text.index("dtolnay/rust-toolchain"), self.text.index("scripts/check.sh"))

    def test_every_claim_test_runs_on_macos_after_rust_is_installed(self):
        job = self.text.split("  rust-macos:\n")[1]
        self.assertRegex(job, r"\A    runs-on: macos-latest\n")
        self.assertRegex(job, r'(?s)rust-toolchain@stable\n.*- run: python3 -m unittest discover -s tests '
                              r'-p "test_claim\*\.py"\n')


class Binaries(unittest.TestCase):
    """What the installer asks for is what the workflow builds."""

    def setUp(self):
        self.text = workflow("binaries.yml")

    def test_it_builds_the_four_names_the_installer_asks_for(self):
        self.assertEqual(sorted(re.findall(r"^ +- platform: (\S+)", self.text, re.M)), sorted(PLATFORMS.values()))

    def test_every_platform_is_attested_and_installed_on_the_runner_that_built_it(self):
        self.assertRegex(self.text, rf'test "\$\(wc -l < SHA256SUMS\)" = {len(PLATFORMS)}\n')
        built = re.findall(r"^ +runner: ([\w.-]+)$", self.text, re.M)
        self.assertEqual(re.findall(r"^ +runner: \[(.+)\]$", self.text, re.M), [", ".join(built)])

    def test_every_action_is_pinned_to_a_commit_with_its_version_in_the_step_name(self):
        pinned = r"- name: .+ \(\S+ (?:v[\d.]+|stable .+)\)\n +uses: [\w/-]+@[0-9a-f]{40}\n"
        self.assertEqual(len(re.findall(pinned, self.text)), len(re.findall(r"uses:", self.text)))

    def test_it_publishes_nothing(self):
        self.assertNotRegex(self.text, r"contents: write|gh release|release:|git push")


if __name__ == "__main__":
    unittest.main()
