"""When there is no `jig` binary to install, install.sh says why, what to do about it, and exits 0."""
import os
import re
import shutil
import subprocess
import unittest

import test_binary
from test_binary import executable, program


class Skipped(test_binary.Released):
    """No binary to install: the rest is installed as before, and the exit code is 0."""

    def assert_skipped(self, words):
        out = self.sh("install.sh")
        self.assertRegex(out, rf"binary    .*{words}")
        self.assertIn("The implement and implement-spec skills need it", out)
        self.assertFalse(os.path.lexists(self.jig))
        self.assert_rest_installed()
        return out

    def test_an_unsupported_platform_is_named_with_the_supported_ones(self):
        for system, machine in (("FreeBSD", "amd64"), ("Linux", "riscv64")):
            self.platform(system, machine)
            out = self.assert_skipped(f"{system} {machine}")
            self.assertIn("Linux on x86_64 and arm64", out)
            self.assertNotIn("macOS", out)
        self.assertEqual(self.calls(""), [])

    def test_macos_has_no_binary_yet_and_the_command_shown_builds_one(self):
        for machine in ("x86_64", "arm64"):
            self.platform("Darwin", machine)
            out = self.assert_skipped("no jig binary for macOS yet")
        self.git("commit", "-q", "--allow-empty", "-m", "work")
        self.assert_skipped("no jig binary for macOS yet")
        self.assertEqual(self.calls(""), [])
        command = re.search(r"To build it, .*run: (.+)", out).group(1)
        executable(os.path.join(self.fake, "built"), program("built from source"))
        executable(os.path.join(self.path, "cargo"),
                   '#!/bin/sh\nmkdir -p target/release\ncp "$FAKE/built" target/release/jig\n')
        executable(os.path.join(self.path, "npm"), '#!/bin/sh\necho "$*" >> "$FAKE/npm.log"\n')
        subprocess.run(["sh", "-c", command], env=self.env, cwd=self.tmp, check=True)
        with open(os.path.join(self.fake, "npm.log")) as f:
            self.assertEqual(f.read().splitlines(), ["ci --prefix ui", "run build --prefix ui"])
        self.assertEqual(self.version(), "jig built from source")
        self.assertNotIn("The implement and implement-spec skills need it", self.sh("install.sh"))
        self.assertEqual(self.version(), "jig built from source")
        check = subprocess.run(["python3", os.path.join(self.core, "scripts", "binary.py"), "check"], env=self.env,
                               capture_output=True, text=True)
        self.assertEqual((check.returncode, check.stdout.split()[0]), (0, "note"), check.stdout)

    def test_a_release_with_no_binaries_or_none_for_this_platform(self):
        self.names = [n for n in self.names if "linux-x86_64" not in n]
        os.remove(self.asset())
        self.checksums()
        self.assert_skipped("v9.1.0 has none for linux-x86_64")
        for said in ("release not found", "no assets to download", "no assets match the file pattern"):
            self.gh_fails(said)
            out = self.assert_skipped("v9.1.0 has none for linux-x86_64")
            self.assertNotIn("gh auth status", out)

    def gh_fails(self, said):
        executable(os.path.join(self.path, "gh"), f"#!/bin/sh\necho '{said}' >&2\nexit 1\n")

    def test_a_failed_download_gives_ghs_reason(self):
        self.gh_fails("HTTP 401: Bad credentials")
        self.assert_skipped("can't download.*HTTP 401: Bad credentials.*gh auth status")

    def test_no_gh(self):
        os.remove(os.path.join(self.path, "gh"))
        self.assertIn("https://cli.github.com", self.assert_skipped("gh"))

    def test_a_checkout_between_releases_points_at_a_source_build(self):
        self.git("commit", "-q", "--allow-empty", "-m", "work")
        self.assert_skipped("not a release.*cargo build --release")
        self.assertEqual(self.calls(""), [])

    def test_a_fork_downloads_nothing(self):
        self.git("remote", "set-url", "origin", "https://github.com/someone/jig.git")
        self.assert_skipped("not a clone of arpydev/jig")
        self.assertEqual(self.calls(""), [])

    def test_no_binary_flag(self):
        self.assertNotIn("binary", self.sh("install.sh", "--no-binary"))
        self.assertEqual(self.calls(""), [])

    def test_a_working_binary_stays_when_there_is_nothing_to_install(self):
        self.sh("install.sh")
        self.publish("v9.2.0")
        shutil.rmtree(self.release)
        self.assertIn("jig-v9.1.0-linux-x86_64 is still installed", self.sh("install.sh"))
        self.assertEqual(self.version(), "jig v9.1.0")


if __name__ == "__main__":
    unittest.main()
