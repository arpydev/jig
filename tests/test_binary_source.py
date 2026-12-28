"""When you own the core and its checkout isn't a release, install.sh builds `jig` from source."""
import json
import os
import subprocess
import unittest

import test_binary
from test_binary import executable, program

CARGO = """#!/bin/sh
echo "$*" >> "$FAKE/cargo.log"
[ ! -e "$FAKE/broken" ] || { echo "error: could not compile jig" >&2; exit 101; }
while [ "$1" != --target-dir ]; do shift; done
mkdir -p "$2/release" && cp "$FAKE/built" "$2/release/jig"
"""


class Owned(test_binary.Released):
    """A core its owner has moved past the release, with a cargo that builds whatever `$FAKE/built` holds."""

    def setUp(self):
        super().setUp()
        executable(os.path.join(self.path, "cargo"), CARGO)
        self.next_build("built from source")
        os.makedirs(self.home)
        with open(os.path.join(self.home, "workflow-core.json"), "w") as f:
            json.dump({"owner": True}, f)
        self.git("commit", "-q", "--allow-empty", "-m", "work")

    def next_build(self, version, marker=""):
        executable(os.path.join(self.fake, "built"), program(version) + marker)

    def builds(self):
        try:
            with open(os.path.join(self.fake, "cargo.log")) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def put(self, text):
        os.makedirs(self.bin, exist_ok=True)
        executable(self.jig, text)

    def installed(self):
        with open(self.jig) as f:
            return f.read()


class SourceBuild(Owned):
    def test_the_owner_gets_a_built_jig_and_each_install_brings_it_up_to_date(self):
        self.assertIn(f"built     {self.jig}", self.sh("install.sh"))
        self.assertIn(f"ok        {self.jig}", self.sh("install.sh"))
        self.next_build("built from source", "# newer\n")
        self.assertIn(f"built     {self.jig}", self.sh("install.sh"))
        self.assertIn("# newer", self.installed())
        self.assertEqual(sorted(os.listdir(self.bin)), ["jig", "jig.sha256"])

    def npm(self, code=0):
        executable(os.path.join(self.path, "npm"), f'#!/bin/sh\necho "npm $*" >> "$FAKE/cargo.log"\nexit {code}\n')

    def test_the_page_is_built_first_so_the_installed_jig_holds_it(self):
        self.npm()
        self.sh("install.sh")
        ci, page, cargo = self.builds()
        self.assertRegex(ci, r"^npm --prefix \S+/ui ci ")
        self.assertRegex(page, r"^npm --prefix \S+/ui run build ")
        self.assertRegex(cargo, r"^build --release ")

    def test_a_page_that_fails_to_build_is_named_and_jig_is_still_built(self):
        self.npm(code=1)
        self.assertIn("jig ui has no new page: npm could not build it", self.sh("install.sh"))
        self.assertEqual(self.version(), "jig built from source")

    def test_without_npm_it_says_jig_ui_has_no_page_and_still_builds_jig(self):
        self.assertIn("jig ui has no new page: npm is not on your PATH", self.sh("install.sh"))
        self.assertEqual(self.version(), "jig built from source")

    def test_a_jig_built_by_hand_is_replaced(self):
        self.put(program("built from source") + "# by hand\n")
        self.sh("install.sh")
        self.assertNotIn("# by hand", self.installed())

    def test_a_release_binary_jig_installed_is_replaced(self):
        self.git("tag", "-f", "v9.1.0")
        self.sign()
        self.sh("install.sh")
        self.assertEqual((self.version(), self.builds()), ("jig v9.1.0", []))
        self.git("commit", "-q", "--allow-empty", "-m", "past the release")
        self.sh("install.sh")
        self.assertEqual(self.version(), "jig built from source")

    def test_a_jig_of_the_developers_own_is_kept_and_nothing_is_built(self):
        self.put(program("mine"))
        self.assertIn(f"CONFLICT  {self.jig}", self.sh("install.sh", code=1))
        self.assertEqual((self.version(), self.builds()), ("jig mine", []))

    def test_a_failed_build_keeps_the_old_one_and_says_so(self):
        self.sh("install.sh")
        before = self.digest(self.jig)
        with open(os.path.join(self.fake, "broken"), "w"):
            pass
        out = self.sh("install.sh", code=1)
        self.assertIn("could not compile jig", out)
        self.assertIn("the jig from before is still installed", out)
        self.assertEqual(self.digest(self.jig), before)

    def test_without_cargo_it_says_so_and_changes_nothing(self):
        os.remove(os.path.join(self.path, "cargo"))
        self.put(program("built from source"))
        self.assertIn("cargo is not on your PATH", self.sh("install.sh"))
        self.assertEqual(self.version(), "jig built from source")

    def test_a_dry_run_builds_nothing(self):
        self.assertIn(f"would build {self.jig}", self.sh("install.sh", "--dry-run"))
        self.assertEqual(self.builds(), [])

    def test_a_version_set_in_the_environment_does_not_name_a_source_build(self):
        executable(os.path.join(self.path, "cargo"), CARGO + '[ -z "${JIG_VERSION:-}" ] || rm "$2/release/jig"\n')
        self.env["JIG_VERSION"] = "v1.0.0"
        self.sh("install.sh")

    def test_the_session_start_sync_never_builds(self):
        hook = os.path.join(self.core, "hooks", "update-check.py")
        subprocess.run(["python3", hook], input="{}", env=self.env, capture_output=True, text=True, check=True)
        self.assert_rest_installed()
        self.assertEqual(self.builds(), [])

    def test_the_update_that_pulls_the_core_ends_with_the_new_jig(self):
        upstream = os.path.join(self.tmp, "upstream")
        self.git("clone", "-q", "--bare", self.core, upstream)
        self.git("remote", "set-url", "origin", upstream)
        self.git("fetch", "-q", "origin")
        self.git("branch", "-q", "--set-upstream-to=origin/main")
        self.put(program("built from source") + "# old\n")
        self.sh("update.sh")
        self.assertNotIn("# old", self.installed())


if __name__ == "__main__":
    unittest.main()
