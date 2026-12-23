#!/usr/bin/env python3
"""Put the core release's `jig` binary in ~/.jig/bin, once it is proven to be the one GitHub built for that release.

Usage: binary.py install [--dry-run]   (install.sh runs this)
       binary.py remove [--dry-run]    (uninstall.sh runs this)
       binary.py check                 say what is installed; exit 1 when it is damaged or from another release

The release is the vX.Y.Z tag the core is checked out at. The binary is switched in only when its checksum is the
one in the release's SHA256SUMS, `gh attestation verify` says this repository's binaries.yml built it from that
tag at the commit checked out here, and it runs and names that version. Anything else is REJECTED (exit 1) and
the installed binary stays.
Nothing to install (no binary for this platform or release, no gh, not a release checkout, a fork) is said in one
line and exits 0, as the rest is still installed. The implement and implement-spec skills stop until there is one.

<folder>/jig.sha256 records what was installed, so a second run downloads nothing. With no record, a `jig` that
is already there is left alone. With one, a file that differs from it counts as damaged, and install replaces it.
JIG_BIN_DIR overrides ~/.jig/bin.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile

CORE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
REPO = "arpydev/jig"
WORKFLOW = f"{REPO}/.github/workflows/binaries.yml"
PLATFORMS = {("Linux", "x86_64"): "linux-x86_64", ("Linux", "aarch64"): "linux-arm64", ("Linux", "arm64"): "linux-arm64",
             ("Darwin", "x86_64"): "macos-x86_64", ("Darwin", "arm64"): "macos-arm64"}
SUPPORTED = "Linux and macOS on x86_64 and arm64"
TAG = re.compile(r"v\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?")
OFFICIAL = re.compile(r"github\.com[:/]" + re.escape(REPO) + r"(\.git)?/?$", re.I)
NO_ASSET = ("release not found", "no assets to download", "no assets match the file pattern")
TIMEOUT = 300


class Skip(Exception):
    """There is no binary to install, and that is not a fault."""


class Reject(Exception):
    """The download can't be trusted."""


def output(*args):
    """A command's output, or an empty string when it fails."""
    r = subprocess.run(args, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def release():
    tag = output("git", "-C", CORE, "describe", "--tags", "--exact-match", "--match", "v[0-9]*")
    return tag if TAG.fullmatch(tag) else None


def digest(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def checksums(path):
    """{file name: sha256} from a SHA256SUMS file; empty when there is none."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            pairs = [line.split() for line in f]
    except OSError:
        return {}
    return {name.lstrip("*"): value.lower() for value, name in (p for p in pairs if len(p) == 2)}


class Folder:
    """The folder the binary lives in, and the record of what Jig put there."""

    def __init__(self):
        self.path = os.path.abspath(os.path.expanduser(os.environ.get("JIG_BIN_DIR") or "~/.jig/bin"))
        self.jig = os.path.join(self.path, "jig")
        self.record = self.jig + ".sha256"
        self.name, self.recorded = next(iter(checksums(self.record).items()), (None, None))
        self.intact = self.name is not None and digest(self.jig) == self.recorded

    def foreign(self):
        return self.name is None and os.path.lexists(self.jig)

    def still(self):
        return f"; {self.name} is still installed" if self.intact else ""

    def switch(self, staged, name):
        """Replace the binary in one step. The record goes first: cut short here, the next install repairs it."""
        record = staged + ".sha256"
        with open(record, "w") as f:
            f.write(f"{digest(staged)}  {name}\n")
        os.replace(record, self.record)
        os.replace(staged, self.jig)


def gh(*args):
    """(exit code, last line of what it said) from the GitHub CLI, which must never stop to ask."""
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT,
                           env=dict(os.environ, GH_PROMPT_DISABLED="1"))
    except subprocess.TimeoutExpired:
        return 1, f"gh gave no answer in {TIMEOUT} seconds"
    said = [line.strip() for line in (r.stderr or r.stdout).splitlines() if line.strip()]
    return r.returncode, said[-1] if said else f"gh exited {r.returncode}"


def asset(tag):
    """The name of this machine's binary in the release, or Skip."""
    if not OFFICIAL.search(output("git", "-C", CORE, "config", "--get", "remote.origin.url")):
        raise Skip(f"skipped: this is not a clone of {REPO}, whose releases carry the binary")
    if not tag:
        raise Skip("skipped: this checkout is not a release. To build it from source: cargo build --release")
    system, machine = output("uname", "-s"), output("uname", "-m")
    platform = PLATFORMS.get((system, machine))
    if not platform:
        raise Skip(f"none for {system} {machine}: Jig builds it for {SUPPORTED}")
    return f"jig-{tag}-{platform}"


def fetch(tag, name, into):
    """Download the binary and prove it. Returns its path, or raises Skip or Reject."""
    code, said = gh("release", "download", tag, "--repo", f"github.com/{REPO}", "--pattern", name,
                    "--pattern", "SHA256SUMS", "--dir", into)
    none = Skip(f"skipped: {tag} has none for {name.removeprefix(f'jig-{tag}-')}")
    if code and said in NO_ASSET:
        raise none
    if code:
        raise Skip(f"skipped: can't download {name}: {said}. To check your GitHub login: gh auth status")
    path, sums = os.path.join(into, name), checksums(os.path.join(into, "SHA256SUMS"))
    if not os.path.exists(path):
        if name in sums:
            raise Reject("missing from the release that lists it")
        raise none
    if name not in sums:
        raise Reject("the release has no checksum for it")
    if digest(path) != sums[name]:
        raise Reject("damaged: its checksum is not the release's")
    code, said = gh("attestation", "verify", path, "--repo", REPO, "--hostname", "github.com", "--signer-workflow",
                    WORKFLOW, "--source-ref", f"refs/tags/{tag}", "--source-digest",
                    output("git", "-C", CORE, "rev-parse", "HEAD"), "--deny-self-hosted-runners")
    if code:
        raise Reject(f"its attestation doesn't prove GitHub built it for {tag}: {said}")
    os.chmod(path, 0o755)
    prove_version(path, tag)
    return path


def prove_version(path, tag):
    try:
        r = subprocess.run([path, "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Reject(f"it doesn't run here: {e}") from e
    if r.returncode or r.stdout.strip() != f"jig {tag}":
        raise Reject(f"it says '{r.stdout.strip()}', not 'jig {tag}'")


def install(folder, dry):
    tag = release()
    try:
        name = asset(tag)
        if folder.foreign():
            print(f"CONFLICT  {folder.jig} was not installed by Jig. Move it away, then rerun")
            return 1
        if folder.intact and folder.name == name:
            print(f"ok        {folder.jig} ({name})")
        elif not shutil.which("gh"):
            raise Skip("skipped: gh is needed to check who built it. Install it (https://cli.github.com), "
                       "run gh auth login, then rerun")
        elif dry:
            print(f"would install {folder.jig} ({name}) once its checksum and attestation pass")
            return 0
        else:
            os.makedirs(folder.path, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".download-", dir=folder.path) as into:
                folder.switch(fetch(tag, name, into), name)
            print(f"installed {folder.jig} ({name})")
    except Skip as e:
        print(f"binary    {e}{folder.still()}")
        if not os.path.lexists(folder.jig):
            print("          The implement and implement-spec skills need it: they stop and say so until it is there.")
        return 0
    except Reject as e:
        print(f"REJECTED  {name}: {e}{folder.still()}")
        return 1
    if folder.path not in os.environ.get("PATH", "").split(os.pathsep):
        print(f"Add {folder.path} to your PATH to run jig from any folder.")
    return 0


def remove(folder, dry):
    if folder.name is None:
        return 0
    if os.path.lexists(folder.jig) and not folder.intact:
        print(f"kept      {folder.jig} (changed since Jig installed it; delete it by hand if you don't want it)")
        return 0
    for path in (folder.jig, folder.record):
        if dry:
            print(f"would remove {path}")
        elif os.path.lexists(path):
            os.remove(path)
            print(f"removed   {path}")
    if not dry and not os.listdir(folder.path):
        os.rmdir(folder.path)
    return 0


def check(folder):
    tag = release()
    if folder.foreign():
        print(f"FAIL      {folder.jig} was not installed by Jig")
        return 1
    if folder.name is None:
        print(f"note      Jig has installed no binary in {folder.path}")
        return 0
    if not folder.intact:
        print(f"FAIL      {folder.jig} is missing or not the file Jig installed")
        return 1
    if tag and not folder.name.startswith(f"jig-{tag}-"):
        print(f"FAIL      {folder.jig} is {folder.name}, but the core is at {tag}")
        return 1
    print(f"ok        {folder.jig} ({folder.name})")
    return 0


def main(argv):
    actions = {"install": install, "remove": remove}
    try:
        if argv == ["check"]:
            return check(Folder())
        if argv[:1] and argv[0] in actions and argv[1:] in ([], ["--dry-run"]):
            return actions[argv[0]](Folder(), len(argv) == 2)
    except OSError as e:
        print(f"FAIL      the jig binary: {e}")
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
