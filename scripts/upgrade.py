#!/usr/bin/env python3
"""Upgrade a v1.9.0 Claude installation of Jig to a newer release, with a preview, a backup and a rollback.

Usage: upgrade.py preview [--to vX.Y.Z]   list each file and registration the upgrade would change; write nothing
       upgrade.py apply [--to vX.Y.Z]     back them up, change them, then check the guards
       upgrade.py rollback                put v1.9.0 back, keeping what you changed since

The walkthrough is docs/guide.md#upgrade-from-v190. v1.9.0 has no copy of this script, so the new release's scripts
folder is taken out of git first. Only this machine is read: fetch the tags before, and --to defaults to the newest.

apply saves the list, the old content and these scripts in <claude home>/upgrade-backup/, moves the core, then makes
each file what upgrade_rehearsal.py found. Run it again after an interruption and it goes on only if every file is
as it was before or after its own change. rollback takes Jig's change out of a file you edited since, and keeps yours.
Packs stay at their commit; update.sh pulls them. An unfinished run, a version other than v1.9.0, an incomplete
install or an edited core stops it before any write, with exit code 1. CLAUDE_HOME overrides ~/.claude.
"""
import argparse
import json
import os
import re
import shlex
import shutil
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
from upgrade_files import Stop, added_hooks, alone, as_json, git, keep, look, put, read, run, text_of, undo, write  # noqa: E402
from upgrade_rehearsal import Site, bin_folder, pack_args, rehearse  # noqa: E402
from upgrade_runs import stop_for_runs  # noqa: E402

FROM = "v1.9.0"
TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]+)?")
SCRIPTS = ("upgrade.py", "upgrade_files.py", "upgrade_rehearsal.py", "upgrade_runs.py")
BINARY = ("jig", "jig.sha256")
PLAN = {"to", "status", "core", "packs", "bin", "branch", "old", "new", "entries", "binary"}


def claude_home():
    """The home whose backup holds this copy of the script, else CLAUDE_HOME or ~/.claude."""
    if os.path.exists(os.path.join(HERE, "plan.json")):
        return os.path.dirname(HERE)
    default = os.path.expanduser("~/.claude")
    home = os.path.abspath(os.environ.get("CLAUDE_HOME") or default)
    return default if os.path.realpath(home) == os.path.realpath(default) else home


def find_site(home):
    link = os.path.join(home, "skills", "implement")
    core = os.path.dirname(os.path.dirname(os.readlink(link))) if os.path.islink(link) else ""
    if not core or not os.path.exists(os.path.join(core, ".git")):
        raise Stop(f"no Jig install in {home}: {link} doesn't lead to a clone of Jig")
    if os.stat(home).st_uid != os.geteuid():
        raise Stop(f"{home} belongs to another user. Run this as that user, without sudo")
    listed = os.path.join(home, "workflow-packs")
    return Site(home, core, [p for p in text_of(read(listed)).splitlines() if p] if os.path.exists(listed) else [])


def order(tag):
    """What sorts release tags: a pre-release comes before its release."""
    m = TAG.fullmatch(tag)
    return m and (*map(int, m.groups()[:3]), not m[4], m[4] or "")


def choose_release(core, to):
    """The tag to upgrade to, once the core is known to be at v1.9.0."""
    at = run(["git", "-C", core, "describe", "--tags", "--exact-match", "--match", "v[0-9]*"]).stdout.strip()
    if at != FROM:
        raise Stop(f"{core} is {f'at {at}' if at else 'not at a release'}, and this starts only from {FROM}. To go "
                   f"through it, run git -C {core} checkout {FROM}, then its install.sh with a --pack <folder> for "
                   "each pack, then try again")
    tags = {tag: order(tag) for tag in git(core, "tag").split() if order(tag)}
    to = to or max((tag for tag in tags if tags[tag][3]), key=tags.get)
    if to not in tags:
        raise Stop(f"no release {to} in {core}. Run git -C {core} fetch --tags, or check the name")
    if tags[to] <= order(FROM):
        raise Stop(f"{to} is not newer than {FROM}. Run git -C {core} fetch --tags to find a newer release")
    return to


def stop_for_edits(core, *commits, moving=False):
    """Nothing of the user's in the core may be lost to a move between commits. Once moving, git may have been cut
    short, so a file that is missing or is any of theirs isn't an edit."""
    def names(*args):
        return {name for name in git(core, *args, "-z").split("\0") if name}

    edited = names("diff", "--name-only", "HEAD")
    if moving:
        edited = {n for n in edited.intersection(*(names("diff", "--name-only", c) for c in commits))
                  if os.path.lexists(os.path.join(core, n))}
    if edited:
        raise Stop(f"{core} has uncommitted changes. Stash or discard them, then try again:\n  "
                   + "\n  ".join(sorted(edited)))
    untracked = names("ls-files", "--others")
    clash = sorted({n for c in commits for n in untracked & names("ls-tree", "-r", "--name-only", c)
                    if git(core, "hash-object", "--", n) != git(core, "rev-parse", f"{c}:{n}")})
    if clash:
        raise Stop(f"the move would overwrite files in {core} that git doesn't track. Move them, then try again:\n  "
                   + "\n  ".join(clash))


def stop_for_broken_install(site):
    """v1.9.0's own installer, asked what it would do, must have nothing left to do."""
    gone = [pack for pack in site.packs if not os.path.isdir(pack)]
    if gone:
        raise Stop(f"the pack {gone[0]} is gone. Put it back, or take it out of {site.home}/workflow-packs and its "
                   "hooks out of settings.json")
    installer = [f"{site.core}/install.sh", *pack_args(site.packs)]
    r = run(["bash", *installer, "--dry-run"], CLAUDE_HOME=site.home)
    left = [line for line in r.stdout.splitlines() if line.startswith(("would ", "CONFLICT"))]
    if r.returncode or left:
        clash = "move each CONFLICT away, then " if any(line.startswith("CONFLICT") for line in left) else ""
        raise Stop(f"the {FROM} install is incomplete. To repair it, {clash}run {shlex.join(installer)}, and try again:\n  "
                   + "\n  ".join(left or (r.stdout + r.stderr).splitlines()[-3:]))


def plan_upgrade(site, to):
    """Check it is safe to start, then rehearse. Returns (the plan, the contents it names, lines about the binary)."""
    to = choose_release(site.core, to)
    stop_for_runs(site.home)
    stop_for_edits(site.core, to)
    stop_for_broken_install(site)
    blobs = {}
    entries, binary = rehearse(site, to, blobs)
    plan = {"to": to, "status": "applying", "core": site.core, "packs": site.packs, "bin": bin_folder(),
            "branch": git(site.core, "branch", "--show-current").strip(),
            "old": git(site.core, "rev-parse", "HEAD").strip(),
            "new": git(site.core, "rev-parse", f"{to}^{{commit}}").strip(), "entries": entries}
    plan["binary"] = {name: look(os.path.join(plan["bin"], name), blobs) for name in BINARY}
    return plan, {digest: blobs[digest] for digest in digests(plan)}, binary


def digests(plan):
    states = [state for e in plan["entries"] for state in (e["before"], e["after"])]
    states += [plan["binary"][name] for name in BINARY]
    return {state["file"] for state in states if state and "file" in state}


def registrations(state, blobs):
    """Each hook and extra folder in a settings.json, as a line to show. No other setting is ever printed."""
    settings = json.loads(blobs[state["file"]]) if state else {}
    hooks = [f"{event} {group.get('matcher') or '(all)'}: {hook.get('command')} (timeout {hook.get('timeout')})"
             for event, groups in settings.get("hooks", {}).items() for group in groups for hook in group.get("hooks", [])]
    return Counter(hooks + [f"folder {d}" for d in settings.get("permissions", {}).get("additionalDirectories", [])])


def show(home, plan, blobs, binary):
    print(f"Upgrade {plan['core']} from {FROM} to {plan['to']}. Skills, agents and hooks already linked move with it.")
    for e in plan["entries"]:
        kind = "add" if not e["before"] else "change" if e["after"] else "remove"
        leads = f" -> {e['after']['link']}" if e["after"] and "link" in e["after"] else ""
        print(f"  {kind:<8} {os.path.join(home, e['path'])}{leads}")
        if e["path"] == "settings.json":
            try:
                old, new = registrations(e["before"], blobs), registrations(e["after"], blobs)
            except (AttributeError, TypeError):
                raise Stop(f"{os.path.join(home, e['path'])} has hooks in a shape that can't be read. Each event is a "
                           "list of groups, and each group's hooks is a list. Fix it, then try again") from None
            for sign, lines in (("-", old - new), ("+", new - old)):
                for line in lines.elements():
                    print(f"             {sign} {line}")
    for line in binary:
        print(f"  {line}")
    for pack in plan["packs"]:
        print(f"  keep     {pack} at its commit (update.sh pulls it later)")
    if plan["branch"]:
        core, branch = shlex.quote(plan["core"]), shlex.quote(plan["branch"])
        print(f"  leave    {plan['branch']}: the core stays on {plan['to']}, not on a branch. If you own the core, to go "
              f"back to the branch after the upgrade, run git -C {core} checkout {branch} && {core}/update.sh")
    print(f"  back up  to {backup(home)}")


def backup(home):
    return os.path.join(home, "upgrade-backup")


def next_step(home, command):
    return f"python3 -I {shlex.quote(os.path.join(backup(home), 'upgrade.py'))} {command}"


def save_plan(home, plan, blobs):
    """Save the plan, the contents and these scripts, all of it or nothing."""
    new = backup(home) + ".new"
    shutil.rmtree(new, ignore_errors=True)
    for folder in (new, os.path.join(new, "files")):
        os.mkdir(folder, 0o700)
    for digest, data in blobs.items():
        write(os.path.join(new, "files", digest), data, 0o600)
    for name in SCRIPTS:
        write(os.path.join(new, name), read(os.path.join(HERE, name)), 0o600)
    write(os.path.join(new, "plan.json"), as_json(plan), 0o600)
    shutil.rmtree(backup(home), ignore_errors=True)
    os.rename(new, backup(home))


def saved_plan(home):
    path = os.path.join(backup(home), "plan.json")
    if not os.path.exists(path):
        return {"status": None}
    try:
        plan = json.loads(read(path))
        if plan.keys() >= PLAN and digests(plan) is not None:
            return plan
    except (ValueError, KeyError, AttributeError, TypeError):
        pass
    raise Stop(f"{path} is damaged, so there is no telling what the upgrade changed, and nothing was changed now. To go "
               f"on without it, move {backup(home)} away")


def saved_blobs(home, plan):
    blobs = {digest: read(os.path.join(backup(home), "files", digest)) for digest in digests(plan)}
    if any(keep(data, {}) != digest for digest, data in blobs.items()):
        raise Stop(f"the backup in {backup(home)} is damaged, so nothing was changed")
    return blobs


def set_status(home, plan, status):
    plan["status"] = status
    blobs = {}
    put(os.path.join(backup(home), "plan.json"), {"file": keep(as_json(plan), blobs), "mode": 0o600}, blobs)


def head(plan):
    return git(plan["core"], "rev-parse", "HEAD").strip()


def move_core(core, commit, branch=""):
    """Check commit out, on branch if it is still there. stop_for_edits has shown that nothing is lost. rollback
    moves to the new commit first, so that git takes out what a move cut short had already added."""
    if tip_of(core, branch) != commit or run(["git", "-C", core, "checkout", "--quiet", "--force", branch]).returncode:
        git(core, "checkout", "--quiet", "--force", "--detach", commit)


def tip_of(core, branch):
    return run(["git", "-C", core, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"]).stdout.strip()


def doctor(home, plan):
    """The core's own check that the guards are installed and stop what they should."""
    r = run([sys.executable, os.path.join(plan["core"], "scripts", "doctor.py")], CLAUDE_HOME=home)
    if r.returncode:
        wrong = [line for line in r.stdout.splitlines() if line.startswith("FAIL")] or [r.stderr.strip()[-500:]]
        installer = shlex.join([f"{plan['core']}/install.sh", *pack_args(plan["packs"])])
        raise Stop(f"the guards fail their check. If it names disableAllHooks, take disableAllHooks out of "
                   f"{home}/settings.json. For an entry or a link, run {installer}. Then try again:\n  "
                   + "\n  ".join(wrong))
    print(r.stdout.splitlines()[-1])


def preview(home, to):
    plan = saved_plan(home)
    if plan["status"] in ("applying", "rolling back"):
        raise Stop(unfinished(plan))
    show(home, *plan_upgrade(find_site(home), to))
    print("Nothing was changed.")


def unfinished(plan):
    return ("a rollback is not finished" if plan["status"] == "rolling back"
            else f"an upgrade to {plan['to']} is not finished")


def apply(home, to):
    plan = saved_plan(home)
    same = to in (None, plan.get("to"))
    if plan["status"] == "applied" and same and head(plan) == plan["new"]:
        doctor(home, plan)
        print(f"{plan['core']} is already on {plan['to']}.")
        return
    if plan["status"] == "rolling back" or plan["status"] == "applying" and not same:
        raise Stop(unfinished(plan))
    if plan["status"] == "applying":
        stop_for_runs(home)
        stop_unless_exact(home, plan, "Roll back, which keeps your changes, then apply again")
        print(f"Going on with the upgrade to {plan['to']}.")
        blobs = saved_blobs(home, plan)
    else:
        plan, blobs, binary = plan_upgrade(find_site(home), to)
        show(home, plan, blobs, binary)
        doctor(home, plan)
        stop_unless_exact(home, plan, "Nothing was changed: apply again")
        save_plan(home, plan, blobs)
    carry_out(home, plan, blobs)


def stop_unless_exact(home, plan, way_on):
    """Only what the plan says was there, or what this upgrade itself left, may be written over."""
    if head(plan) not in (plan["old"], plan["new"]):
        raise Stop(f"{plan['core']} has moved since the upgrade was planned. {way_on}")
    stop_for_edits(plan["core"], plan["new"], moving=True)
    changed = [os.path.join(home, e["path"]) for e in plan["entries"]
               if look(os.path.join(home, e["path"]), {}) not in (e["before"], e["after"])]
    if changed:
        raise Stop(f"these changed since the upgrade was planned. {way_on}:\n  " + "\n  ".join(changed))


def carry_out(home, plan, blobs):
    move_core(plan["core"], plan["new"])
    for e in plan["entries"]:
        put(os.path.join(home, e["path"]), e["after"], blobs)
    r = run([sys.executable, os.path.join(plan["core"], "scripts", "binary.py"), "install"], JIG_BIN_DIR=plan["bin"])
    print((r.stdout + r.stderr).strip())
    if r.returncode:
        raise Stop("the jig program was not installed (see above)")
    doctor(home, plan)
    set_status(home, plan, "applied")
    print(f"Upgraded to {plan['to']}. Start a new Claude Code session to use it.\nTo go back: {next_step(home, 'rollback')}")


def rollback(home):
    plan = saved_plan(home)
    if plan["status"] is None:
        raise Stop(f"there is nothing to roll back: {backup(home)} has no saved upgrade")
    if plan["status"] == "rolled back":
        print(f"The upgrade to {plan['to']} is already rolled back.")
        return
    if plan["status"] == "applied":
        stop_for_runs(home)
    if head(plan) not in (plan["old"], plan["new"]):
        raise Stop(f"{plan['core']} has moved since the upgrade. Run git -C {plan['core']} checkout {plan['to']} and its "
                   "install.sh, then try again")
    stop_for_edits(plan["core"], plan["old"], plan["new"], moving=True)
    blobs = saved_blobs(home, plan)
    targets = wanted_back(home, plan, blobs)
    set_status(home, plan, "rolling back")
    move_core(plan["core"], plan["new"])
    move_core(plan["core"], plan["old"], plan["branch"])
    for path, state in targets.items():
        put(path, state, blobs)
    doctor(home, plan)
    set_status(home, plan, "rolled back")
    print(f"Rolled back to {FROM}. Start a new Claude Code session to use it.")
    core, branch = plan["core"], plan["branch"]
    if tip_of(core, branch) and git(core, "branch", "--show-current").strip() != branch:
        print(f"The core is on {FROM}'s commit but not on {branch}, which has moved or is checked out in another worktree. "
              f"To get back on it: git -C {shlex.quote(core)} checkout {shlex.quote(branch)}")


def wanted_back(home, plan, blobs):
    """{path: what rollback should leave there}, worked out before anything is written."""
    targets, hooks = {}, added_hooks(home, plan["entries"])
    for e in plan["entries"]:
        path = os.path.join(home, e["path"])
        now = look(path, blobs)
        targets[path] = undo(path, e, now, blobs, hooks) if e["path"] == "settings.json" else undo(path, e, now, blobs)
        if now not in (e["before"], e["after"]) and targets[path] != e["before"]:
            print(f"kept      {path} ({'as you left it' if targets[path] == now else 'your changes to it'})")
    jig, record = (os.path.join(plan["bin"], name) for name in BINARY)
    now, old = look(jig, blobs), plan["binary"]["jig"]
    installed = now and "file" in now and os.path.exists(record) and text_of(read(record)).split()[:1] == [now["file"]]
    if now is None or now == old or installed:
        return {**targets, **{path: plan["binary"][name] for path, name in ((jig, "jig"), (record, "jig.sha256"))}}
    print(f"kept      {jig} (not the one Jig installed)")
    return targets


def advise(home):
    """After a stop, name the ways on: the guide's, and this machine's when an upgrade has been left part-way."""
    print("More on each message: docs/guide.md#upgrade-from-v190")
    try:
        status = saved_plan(home)["status"]
    except (Stop, OSError):
        return
    if status == "applying":
        print(f"To finish the upgrade: {next_step(home, 'apply')}")
    if status in ("applying", "rolling back"):
        print(f"To go back to {FROM}: {next_step(home, 'rollback')}")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog="See docs/guide.md#upgrade-from-v190")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("preview", "apply"):
        commands.add_parser(name).add_argument("--to", metavar="vX.Y.Z")
    commands.add_parser("rollback")
    args = parser.parse_args(argv)
    home = claude_home()
    try:
        if args.command == "preview":
            preview(home, args.to)
            return 0
        with alone(home):
            if args.command == "apply":
                apply(home, args.to)
            else:
                rollback(home)
        return 0
    except (Stop, OSError, KeyboardInterrupt) as e:
        print(f"STOPPED   {e if str(e) else 'interrupted'}")
        advise(home)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
