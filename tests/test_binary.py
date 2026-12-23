"""Tests for the `jig` binary install.sh puts in ~/.jig/bin: checked before it is switched in, on a PATH with no
cargo, against a local release folder served by a fake gh."""
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_install  # noqa: E402

CORE = os.path.dirname(HERE)
TOOLS = ["bash", "sh", "env", "git", "dirname", "basename", "readlink", "grep", "mkdir", "ln", "rm", "mv", "cat", "cp",
         "touch", "tail", "head", "find", "sleep"]
PLATFORMS = {("Linux", "x86_64"): "linux-x86_64", ("Linux", "aarch64"): "linux-arm64",
             ("Darwin", "x86_64"): "macos-x86_64", ("Darwin", "arm64"): "macos-arm64"}
OFFICIAL = "https://github.com/arpydev/jig.git"
FAKE_GH = """#!/bin/sh
echo "$*" >> "$FAKE/gh.log"
case "$1 $2" in
  "release download")
    [ -d "$FAKE/release" ] || { echo "release not found" >&2; exit 1; }
    while [ "$1" != --dir ]; do shift; done
    cp "$FAKE/release/"* "$2" ;;
  "attestation verify")
    grep -qxF "$(python3 "$FAKE/digest.py" "$3")" "$FAKE/attested" && exit 0
    echo "Error: no attestations found" >&2; exit 1 ;;
esac
"""
DIGEST = "import hashlib, sys\nprint(hashlib.sha256(open(sys.argv[1], 'rb').read()).hexdigest())\n"


def executable(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)


def program(version):
    return f'#!/bin/sh\necho "jig {version}"\n'


class Released(unittest.TestCase):
    """A core checked out at v9.1.0 in a folder with a space, whose release holds every platform's binary."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.join(os.path.realpath(tmp.name), "with space")
        self.fake = os.path.join(self.tmp, "fake")
        self.release = os.path.join(self.fake, "release")
        self.path = os.path.join(self.tmp, "path")
        os.makedirs(self.fake)
        os.makedirs(self.path)
        for tool in TOOLS:
            os.symlink(shutil.which(tool), os.path.join(self.path, tool))
        os.symlink(sys.executable, os.path.join(self.path, "python3"))
        executable(os.path.join(self.path, "gh"), FAKE_GH)
        with open(os.path.join(self.fake, "digest.py"), "w") as f:
            f.write(DIGEST)
        self.platform("Linux", "x86_64")
        self.bin = os.path.join(self.tmp, ".jig", "bin")
        self.jig = os.path.join(self.bin, "jig")
        self.home = os.path.join(self.tmp, "home")
        self.env = {**test_install.GIT_ENV, "HOME": self.tmp, "CLAUDE_HOME": self.home, "PATH": self.path,
                    "FAKE": self.fake}
        self.core = os.path.join(self.tmp, "core")
        for name in ("scripts", "hooks", "agents", os.path.join("skills", "setup-workflow")):
            shutil.copytree(os.path.join(CORE, name), os.path.join(self.core, name),
                            ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("install.sh", "uninstall.sh", "update.sh", "preferences.md"):
            shutil.copy2(os.path.join(CORE, name), self.core)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", OFFICIAL)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "core")
        self.publish("v9.1.0")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.core, env=self.env, capture_output=True, text=True, check=True)

    def head(self):
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.core, text=True).strip()

    def platform(self, system, machine):
        executable(os.path.join(self.path, "uname"),
                   f'#!/bin/sh\n[ "$1" = -s ] && echo {system} || echo {machine}\n')

    def publish(self, version):
        """Move the core to a new tag and replace the release folder with that version's files."""
        self.git("commit", "-q", "--allow-empty", "-m", version)
        self.git("tag", version)
        shutil.rmtree(self.release, ignore_errors=True)
        os.makedirs(self.release)
        self.names = [f"jig-{version}-{p}" for p in PLATFORMS.values()]
        for name in self.names:
            with open(os.path.join(self.release, name), "w") as f:
                f.write(program(version))
        self.sign()

    def digest(self, path):
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def checksums(self):
        with open(os.path.join(self.release, "SHA256SUMS"), "w") as f:
            f.writelines(f"{self.digest(os.path.join(self.release, n))}  {n}\n" for n in self.names)

    def sign(self):
        self.checksums()
        with open(os.path.join(self.fake, "attested"), "w") as f:
            f.writelines(self.digest(os.path.join(self.release, n)) + "\n" for n in self.names)

    def sh(self, script, *args, code=0):
        r = subprocess.run([os.path.join(self.core, script), *args], env=self.env, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def version(self):
        return subprocess.run([self.jig, "--version"], capture_output=True, text=True, check=True).stdout.strip()

    def calls(self, what):
        try:
            with open(os.path.join(self.fake, "gh.log")) as f:
                return [line for line in f.read().splitlines() if line.startswith(what)]
        except FileNotFoundError:
            return []

    def asset(self, version="v9.1.0"):
        return os.path.join(self.release, f"jig-{version}-linux-x86_64")

    def assert_rest_installed(self):
        self.assertTrue(os.path.exists(os.path.join(self.home, "skills", "setup-workflow", "SKILL.md")))


class Install(Released):
    def test_every_platform_gets_its_own_binary_without_cargo(self):
        self.assertIsNone(shutil.which("cargo", path=self.path))
        for (system, machine), name in PLATFORMS.items():
            with self.subTest(name):
                shutil.rmtree(self.bin, ignore_errors=True)
                self.platform(system, machine)
                with open(os.path.join(self.release, f"jig-v9.1.0-{name}"), "a") as f:
                    f.write(f"# {name}\n")
                self.sign()
                self.assertIn(f"installed {self.jig} (jig-v9.1.0-{name})", self.sh("install.sh"))
                self.assertEqual(self.version(), "jig v9.1.0")
                with open(self.jig) as f:
                    self.assertIn(f"# {name}\n", f.read())

    def test_the_attestation_must_come_from_this_repositorys_workflow_at_the_release_tag(self):
        self.sh("install.sh")
        call = self.calls("attestation verify")[0]
        for flag in ("--repo arpydev/jig", "--signer-workflow arpydev/jig/.github/workflows/binaries.yml",
                     "--source-ref refs/tags/v9.1.0", f"--source-digest {self.head()} ", "--deny-self-hosted-runners"):
            self.assertIn(flag, call)
        self.assertRegex(self.calls("release download")[0], r"^release download v9\.1\.0 --repo github\.com/arpydev/jig ")

    def test_a_second_install_downloads_nothing(self):
        self.sh("install.sh")
        self.assertIn(f"ok        {self.jig} (jig-v9.1.0-linux-x86_64)", self.sh("install.sh"))
        self.assertEqual(len(self.calls("release download")), 1)

    def test_a_damaged_or_deleted_install_is_replaced(self):
        self.sh("install.sh")
        for damage in (lambda: executable(self.jig, "#!/bin/sh\necho 'jig v9.1.0'\n# changed\n"),
                       lambda: os.remove(self.jig)):
            damage()
            self.assertIn("installed", self.sh("install.sh"))
            self.assertEqual(self.digest(self.jig), self.digest(self.asset()))

    def test_a_newer_release_replaces_the_binary(self):
        self.sh("install.sh")
        self.publish("v9.2.0")
        self.sh("install.sh")
        self.assertEqual(self.version(), "jig v9.2.0")
        self.assertEqual(sorted(os.listdir(self.bin)), ["jig", "jig.sha256"])

    def test_a_dry_run_downloads_and_writes_nothing(self):
        self.assertIn(f"would install {self.jig} (jig-v9.1.0-linux-x86_64)", self.sh("install.sh", "--dry-run"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, ".jig")))
        self.assertEqual(self.calls(""), [])

    def test_a_custom_folder_is_used_by_install_and_uninstall(self):
        self.env["JIG_BIN_DIR"] = os.path.join(self.tmp, "my tools")
        jig = os.path.join(self.tmp, "my tools", "jig")
        self.assertIn(f"installed {jig}", self.sh("install.sh"))
        self.assertFalse(os.path.exists(self.bin))
        self.sh("uninstall.sh")
        self.assertFalse(os.path.exists(jig))

    def test_the_path_hint_shows_only_when_the_folder_is_not_on_the_path(self):
        self.assertIn(f"Add {self.bin} to your PATH", self.sh("install.sh"))
        self.env["PATH"] += os.pathsep + self.bin
        self.assertNotIn("to your PATH", self.sh("install.sh"))

    def test_a_binary_the_developer_put_there_is_a_conflict_and_kept(self):
        os.makedirs(self.bin)
        executable(self.jig, program("mine"))
        self.assertIn(f"CONFLICT  {self.jig}", self.sh("install.sh", code=1))
        self.assertEqual(self.version(), "jig mine")
        self.assert_rest_installed()


class Rejected(Released):
    """Each bad download, on a first install and over a working one."""

    def assert_rejected(self, reason, spoil):
        spoil("v9.1.0")
        self.assertRegex(self.sh("install.sh", code=1), f"REJECTED  jig-v9.1.0-linux-x86_64: .*{reason}")
        self.assertFalse(os.path.lexists(self.jig))
        self.assert_rest_installed()
        self.publish("v9.2.0")
        self.sh("install.sh")
        before = self.digest(self.jig)
        self.publish("v9.3.0")
        spoil("v9.3.0")
        out = self.sh("install.sh", code=1)
        self.assertRegex(out, f"REJECTED  jig-v9.3.0-linux-x86_64: .*{reason}")
        self.assertIn("jig-v9.2.0-linux-x86_64 is still installed", out)
        self.assertEqual((self.digest(self.jig), self.version()), (before, "jig v9.2.0"))
        self.assertEqual(sorted(os.listdir(self.bin)), ["jig", "jig.sha256"])

    def test_a_binary_missing_from_the_release_that_lists_it(self):
        self.assert_rejected("missing from the release", lambda v: os.remove(self.asset(v)))

    def test_a_release_without_checksums(self):
        self.assert_rejected("no checksum", lambda v: os.remove(os.path.join(self.release, "SHA256SUMS")))

    def test_a_damaged_download(self):
        def cut(version):
            with open(self.asset(version), "r+") as f:
                f.truncate(12)
        self.assert_rejected("damaged", cut)

    def test_a_swapped_binary_whose_checksum_was_swapped_too(self):
        def swap(version):
            with open(self.asset(version), "a") as f:
                f.write("touch \"$FAKE/ran\"\n")
            self.checksums()
        self.assert_rejected("attestation.*no attestations found", swap)
        self.assertFalse(os.path.exists(os.path.join(self.fake, "ran")), "a rejected binary was run")

    def test_a_binary_of_another_version(self):
        def mismatch(version):
            with open(self.asset(version), "w") as f:
                f.write(program("v1.0.0"))
            self.sign()
        self.assert_rejected("says 'jig v1.0.0', not 'jig v9", mismatch)

    def test_a_binary_that_cannot_run_here(self):
        def other(version):
            with open(self.asset(version), "wb") as f:
                f.write(b"\x7fELF\x02\x01\x01" + bytes(64))
            self.sign()
        self.assert_rejected("doesn't run", other)


class Skipped(Released):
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
            self.assertIn("Linux and macOS on x86_64 and arm64", out)
        self.assertEqual(self.calls(""), [])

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


class Lifecycle(Released):
    def test_a_session_start_never_downloads(self):
        hook = os.path.join(self.core, "hooks", "update-check.py")
        subprocess.run(["python3", hook], input="{}", env=self.env, capture_output=True, text=True, check=True)
        self.assert_rest_installed()
        self.assertEqual(self.calls(""), [])
        self.assertFalse(os.path.exists(self.bin))

    def test_uninstall_removes_the_binary_and_keeps_run_data(self):
        self.sh("install.sh")
        runs = os.path.join(self.tmp, ".jig", "runs", "app")
        os.makedirs(runs)
        self.assertIn(f"would remove {self.jig}", self.sh("uninstall.sh", "--dry-run"))
        self.assertTrue(os.path.exists(self.jig))
        self.sh("uninstall.sh")
        self.assertFalse(os.path.exists(self.bin))
        self.assertTrue(os.path.isdir(runs))

    def test_uninstall_keeps_a_binary_jig_did_not_install(self):
        self.sh("install.sh")
        executable(self.jig, program("mine"))
        self.assertIn(f"kept      {self.jig}", self.sh("uninstall.sh"))
        self.assertEqual(self.version(), "jig mine")

    def test_packs_and_the_developers_settings_survive_install_repair_and_uninstall(self):
        pack = os.path.join(self.tmp, "pack")
        os.makedirs(os.path.join(pack, "skills", "acme"))
        os.makedirs(self.home)
        settings = os.path.join(self.home, "settings.json")
        with open(settings, "w") as f:
            f.write('{"theme": "dark"}')
        linked = os.path.join(self.home, "skills", "acme")
        for _ in range(2):
            self.sh("install.sh", "--pack", pack)
            self.assertTrue(os.path.islink(linked))
            os.remove(self.jig)
        self.sh("uninstall.sh")
        self.assertFalse(os.path.lexists(linked))
        with open(settings) as f:
            self.assertRegex(f.read(), r'"theme": "dark"')

    def test_an_interrupted_switch_is_finished_by_the_next_install(self):
        self.sh("install.sh")
        with open(self.jig + ".sha256", "w") as f:
            f.write(f"{'0' * 64}  jig-v9.1.0-linux-x86_64\n")
        self.sh("install.sh")
        self.assertIn("ok        " + self.jig, self.sh("install.sh"))


class Workflow(unittest.TestCase):
    """What the installer asks for is what the workflow builds; only a run on GitHub proves the builds."""

    def setUp(self):
        with open(os.path.join(CORE, ".github", "workflows", "binaries.yml")) as f:
            self.text = f.read()

    def test_it_builds_the_four_names_the_installer_asks_for(self):
        self.assertEqual(sorted(re.findall(r"- platform: (\S+)", self.text)), sorted(PLATFORMS.values()))

    def test_every_action_is_pinned_to_a_commit_with_its_version_in_the_step_name(self):
        pinned = r"- name: .+ \(\S+ (?:v[\d.]+|stable .+)\)\n +uses: [\w/-]+@[0-9a-f]{40}\n"
        self.assertEqual(len(re.findall(pinned, self.text)), len(re.findall(r"uses:", self.text)))

    def test_it_publishes_nothing(self):
        self.assertNotRegex(self.text, r"contents: write|gh release|release:|git push")


class Mode(Released):
    def test_the_installed_file_is_executable_by_its_owner(self):
        self.sh("install.sh")
        self.assertTrue(os.stat(self.jig).st_mode & stat.S_IXUSR)


if __name__ == "__main__":
    unittest.main()
