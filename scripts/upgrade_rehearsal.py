"""What an upgrade would change: the new release's own install.sh, run on a copy of the installation in a temporary
folder. Imported by upgrade.py, not run directly."""
import json
import os
import shlex
import sys
import tempfile
from collections import namedtuple

from upgrade_files import FILES, Stop, bytes_of, git, keep, managed, mode_in_place_of, run, text_of

Site = namedtuple("Site", "home core packs")
Site.__doc__ = "One installation: the Claude home, the core as its links spell it, and the packs it lists."


def pack_args(packs):
    return [arg for pack in packs for arg in ("--pack", pack)]


def bin_folder():
    """Where scripts/binary.py puts the jig program."""
    return os.path.abspath(os.path.expanduser(os.environ.get("JIG_BIN_DIR") or "~/.jig/bin"))


class Stage:
    """The copy: each path on it is root plus the real path. Packs are only read, so they stay where they are."""

    def __init__(self, site, root):
        user = os.path.expanduser("~")
        self.site, self.root = site, root
        self.home, self.core = root + site.home, root + site.core
        self.sources = tuple(f"{source}/" for source in (self.core, *site.packs))
        self.env = {"HOME": root + user, "CLAUDE_HOME": self.home, "JIG_BIN_DIR": bin_folder()}
        self.pairs = [(f"@{site.core}/", f"@{self.core}/"),
                      (f'"{os.path.realpath(site.core)}/hooks/hooks.json"', f'"{self.core}/hooks/hooks.json"'),
                      (f"{site.home}/hooks", f"{self.home}/hooks"), (f"{user}/.jig/runs", f"{root}{user}/.jig/runs")]
        os.makedirs(root + user, exist_ok=True)

    def check_out(self, to):
        origin = run(["git", "-C", self.site.core, "remote", "get-url", "origin"]).stdout.strip()
        git(self.site.core, "clone", "--quiet", "--shared", "--no-checkout", "--template=", ".", self.core)
        git(self.core, "remote", "set-url", "origin", origin or self.site.core)
        git(self.core, "checkout", "--quiet", "--detach", to)

    def fill(self, before, blobs):
        """Copy the home, less the links to what the new release dropped, which update.sh takes out too."""
        for path, state in before.items():
            if state is None:
                continue
            dest = os.path.join(self.home, path)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if "link" in state:
                target = self.staged_link(state["link"])
                if os.path.exists(target) or not target.startswith(self.sources):
                    os.symlink(target, dest)
            else:
                with open(dest, "wb") as f:
                    f.write(bytes_of(self.staged(text_of(blobs[state["file"]]))) if path in FILES else b"")

    def staged_link(self, target):
        in_pack = any(target.startswith(pack + "/") for pack in self.site.packs)
        return self.root + target if target.startswith(self.site.core + "/") and not in_pack else target

    def staged(self, text):
        for real, staged in self.pairs:
            text = text.replace(real, staged)
        return text

    def real(self, text):
        for real, staged in self.pairs:
            text = text.replace(staged, real)
        return text.replace(self.root, "")

    def install(self, to):
        r = run(["bash", f"{self.core}/install.sh", "--no-binary", *pack_args(self.site.packs)], **self.env)
        clash = [self.real(line) for line in r.stdout.splitlines() if line.startswith("CONFLICT")]
        if clash:
            raise Stop(f"your own files are in the way of {to}. Move each one, then try again:\n  " + "\n  ".join(clash))
        if r.returncode:
            raise Stop(f"{to}'s installer failed on a copy, so nothing was changed:\n  {self.real(r.stderr.strip())}")

    def binary(self):
        """What the new release says it would do about the jig program."""
        r = run([sys.executable, f"{self.core}/scripts/binary.py", "install", "--dry-run"], **self.env)
        said = self.real(r.stdout + r.stderr).strip()
        if r.returncode:
            raise Stop(f"the jig program can't be installed: {said}")
        return said.splitlines()

    def changes(self, before, blobs):
        """[{path, before, after}] for each path the install left different."""
        contents, entries = {}, []
        after = managed(self.home, contents)
        for path in sorted({*before, *after}):
            old, new = before.get(path), after.get(path)
            if new and "link" in new:
                new = {"link": self.real(new["link"])}
            elif new and path in FILES:
                mode = mode_in_place_of(os.path.join(self.site.home, path), old["mode"]) if old else new["mode"]
                new = settled(old, bytes_of(self.real(text_of(contents[new["file"]]))), mode, blobs)
            elif new:
                new = old
            if new != old:
                entries.append({"path": path, "before": old, "after": new})
        return entries


def settled(old, data, mode, blobs):
    """A settings file's new state, which is no change at all when only the JSON layout differs."""
    if old and same(blobs[old["file"]], data):
        return old
    return {"file": keep(data, blobs), "mode": mode}


def same(old, new):
    try:
        return old == new or json.loads(old) == json.loads(new)
    except ValueError:
        return False


def rehearse(site, to, blobs):
    """Returns (the entries the upgrade changes, what it says about the jig program). blobs gets their contents."""
    with tempfile.TemporaryDirectory(prefix="jig-upgrade-") as tmp:
        root = os.path.realpath(tmp)
        if shlex.quote(root) != root:
            raise Stop(f"the temporary folder {root} needs quoting in a shell. Set TMPDIR to a plainer path")
        stage = Stage(site, root)
        stage.check_out(to)
        before = managed(site.home, blobs)
        stage.fill(before, blobs)
        stage.install(to)
        return stage.changes(before, blobs), stage.binary()
