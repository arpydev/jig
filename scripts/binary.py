#!/usr/bin/env python3
"""Put `jig` in ~/.jig/bin: the core release's binary, or for the core's owner between releases, one built here.

A release's binary is switched in once it is proven to be the one GitHub built for that release.
When <claude home>/workflow-core.json says you own the core and the checkout is not a release, install runs
`cargo build --release` instead, after building the `jig ui` page with npm when npm is there. It replaces only a `jig` that was built from source or that Jig installed, and a
failed build keeps the old one.

Usage: binary.py install [--dry-run]   (install.sh runs this)
       binary.py remove [--dry-run]    (uninstall.sh runs this)
       binary.py check                 say what is installed; exit 1 when it is damaged or from another release
       binary.py verify <folder> <tag> <commit>
                                       prove a release's files before they are published (release.sh runs this)

The release is the vX.Y.Z tag the core is checked out at. The binary is switched in only when its checksum is the
one in the release's SHA256SUMS, `gh attestation verify` says this repository's binaries.yml built it on main from
the commit checked out here, and it runs and names that version. Anything else is REJECTED (exit 1) and the
installed binary stays. `verify` makes the first two checks on every platform's binary.
Nothing to install (no binary for this platform or release, no gh, not a release checkout, a fork) is said in one
line and exits 0, as the rest is still installed. The implement and implement-spec skills stop until there is one.

<folder>/jig.sha256 records what was installed, so a second run downloads nothing. With no record, a `jig` that
is already there is left alone. With one, a file that differs from it counts as damaged, and install replaces it.
JIG_BIN_DIR overrides ~/.jig/bin.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

CORE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
REPO = "arpydev/jig"
WORKFLOW = f"{REPO}/.github/workflows/binaries.yml"
PLATFORMS = {("Linux", "x86_64"): "linux-x86_64", ("Linux", "aarch64"): "linux-arm64", ("Linux", "arm64"): "linux-arm64"}
SUPPORTED = "Linux on x86_64 and arm64"
TAG = re.compile(r"v\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?")
OFFICIAL = re.compile(r"github\.com[:/]" + re.escape(REPO) + r"(\.git)?/?$", re.I)
NO_ASSET = ("release not found", "no assets to download", "no assets match the file pattern")
TIMEOUT = 300
SOURCE = "jig-source"
SOURCE_VERSION = "jig built from source"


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


def no_binary(folder):
    """Why no release carries a binary for this machine and how to build one, or None when they do."""
    system, machine = output("uname", "-s"), output("uname", "-m")
    if (system, machine) in PLATFORMS:
        return None
    name = "macOS" if system == "Darwin" else f"{system} {machine}"
    core, to = shlex.quote(CORE), shlex.quote(folder.path)
    return (f"there is no jig binary for {name} yet, only for {SUPPORTED}. To build it, install Rust "
            f"(https://rustup.rs) and Node (https://nodejs.org), then run: cd {core} && npm ci --prefix ui && "
            f"npm run build --prefix ui && cargo build --release && mkdir -p {to} && "
            f"cp target/release/jig {to}/jig")


def asset(tag, folder):
    """The name of this machine's binary in the release, or Skip."""
    reason = no_binary(folder)
    if reason:
        raise Skip(reason)
    if not OFFICIAL.search(output("git", "-C", CORE, "config", "--get", "remote.origin.url")):
        raise Skip(f"skipped: this is not a clone of {REPO}, whose releases carry the binary")
    if not tag:
        raise Skip("skipped: this checkout is not a release. To build it from source: npm ci --prefix ui && "
                   "npm run build --prefix ui && cargo build --release, "
                   f"then copy target/release/jig to {folder.jig}")
    return f"jig-{tag}-{PLATFORMS[output('uname', '-s'), output('uname', '-m')]}"


def prove(path, sums, commit):
    """Raise Reject unless the file has its checksum and GitHub attested building it on main from that commit."""
    name = os.path.basename(path)
    if name not in sums:
        raise Reject("the release has no checksum for it")
    if digest(path) != sums[name]:
        raise Reject("damaged: its checksum is not the release's")
    code, said = gh("attestation", "verify", path, "--repo", REPO, "--hostname", "github.com", "--signer-workflow",
                    WORKFLOW, "--source-ref", "refs/heads/main", "--source-digest", commit, "--deny-self-hosted-runners")
    if code:
        raise Reject(f"its attestation doesn't prove GitHub built it from {commit} on main: {said}")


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
    prove(path, sums, output("git", "-C", CORE, "rev-parse", "HEAD"))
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


def owned():
    home = os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")
    try:
        with open(os.path.join(home, "workflow-core.json"), encoding="utf-8") as f:
            return bool(json.load(f).get("owner"))
    except (OSError, ValueError, AttributeError):
        return False


def from_source(path):
    try:
        r = subprocess.run([path, "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and r.stdout.strip() == SOURCE_VERSION


def build_page():
    """Build the page `jig ui` serves, which cargo puts into the binary. Without it jig still builds."""
    npm = shutil.which("npm")
    if not npm:
        print("page      jig ui has no new page: npm is not on your PATH (https://nodejs.org)", flush=True)
        return
    ui = os.path.join(CORE, "ui")
    for args in (["ci", "--loglevel=error"], ["run", "build", "--silent"]):
        if subprocess.run([npm, "--prefix", ui, *args], cwd=CORE).returncode:
            print("page      jig ui has no new page: npm could not build it; its own output says why", flush=True)
            return


def compile_jig():
    """Build this checkout and return the binary's path, or None when cargo fails; its own output says why."""
    build_page()
    target = os.path.join(CORE, "target")
    env = {name: value for name, value in os.environ.items() if name != "JIG_VERSION"}
    r = subprocess.run(["cargo", "build", "--release", "--quiet", "--manifest-path",
                        os.path.join(CORE, "Cargo.toml"), "--target-dir", target], cwd=CORE, env=env)
    return None if r.returncode else os.path.join(target, "release", "jig")


def place(folder, built):
    if folder.intact and folder.name == SOURCE and digest(built) == folder.recorded:
        print(f"ok        {folder.jig} (built from source)")
        return
    os.makedirs(folder.path, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".build-", dir=folder.path) as into:
        folder.switch(shutil.copy2(built, os.path.join(into, "jig")), SOURCE)
    print(f"built     {folder.jig} from source")


def build(folder, dry):
    if folder.foreign() and not from_source(folder.jig):
        return conflict(folder)
    kept = "; the jig from before is still installed" if os.path.lexists(folder.jig) else ""
    if not shutil.which("cargo"):
        print(f"binary    skipped: cargo is not on your PATH, so jig was not built (https://rustup.rs){kept}")
        need(folder)
        return 0
    if dry:
        print(f"would build {folder.jig} from source")
        return 0
    built = compile_jig()
    if not built:
        print(f"FAIL      cargo could not build jig{kept}")
        return 1
    place(folder, built)
    return hint(folder)


def conflict(folder):
    print(f"CONFLICT  {folder.jig} was not installed by Jig. Move it away, then rerun")
    return 1


def need(folder):
    if not os.path.lexists(folder.jig):
        print("          The implement and implement-spec skills need it: they stop and say so until it is there.")


def hint(folder):
    if folder.path not in os.environ.get("PATH", "").split(os.pathsep):
        print(f"Add {folder.path} to your PATH to run jig from any folder.")
    return 0


def install(folder, dry):
    tag = release()
    if not tag and owned():
        return build(folder, dry)
    try:
        name = asset(tag, folder)
        if folder.foreign():
            return conflict(folder)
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
        need(folder)
        return 0
    except Reject as e:
        print(f"REJECTED  {name}: {e}{folder.still()}")
        return 1
    return hint(folder)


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


def verify(folder, tag, commit):
    sums = checksums(os.path.join(folder, "SHA256SUMS"))
    names = {f"jig-{tag}-{platform}" for platform in PLATFORMS.values()}
    faults = {name: "not a file a release has" for name in set(os.listdir(folder)) - names - {"SHA256SUMS"}}
    for name in names:
        try:
            if not os.path.exists(os.path.join(folder, name)):
                raise Reject("missing from the build")
            prove(os.path.join(folder, name), sums, commit)
        except Reject as e:
            faults[name] = str(e)
    for name in sorted(names | set(faults)):
        print(f"REJECTED  {name}: {faults[name]}" if name in faults else f"ok        {name}")
    return 1 if faults else 0


def check(folder):
    tag = release()
    if folder.foreign() and no_binary(folder):
        print(f"note      {folder.jig} was built here: releases carry it only for {SUPPORTED}")
        return 0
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
        if argv[:1] == ["verify"] and len(argv) == 4:
            return verify(*argv[1:])
    except OSError as e:
        print(f"FAIL      the jig binary: {e}")
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
