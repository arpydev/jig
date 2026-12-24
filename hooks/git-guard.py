#!/usr/bin/env python3
"""Git guard (PreToolUse on Bash): the team's git rules, enforced.

Deny:
- `git push --force` / `-f` / `+refspec` without --force-with-lease (rebase is the default; preferences.md).
- `git push` in a workflow repository (one with `checks` in its settings) when HEAD's tree
  isn't the last tree setup-workflow's checks.py (or implement-spec's checks step) recorded as passing,
  or was recorded as failing since.
  The checks take minutes, longer than a hook may run, so this compares the record rather than
  running them. Deleting a remote branch is exempt.

A pack can add its own git rules in a hook of its own.

Ask:
- `git merge main` / `origin/main` and `git pull` without --rebase/--ff-only: rebase is the
  default; a merge is the fallback the developer agrees to, with a reason.
- `git switch -c` / `git checkout -b` / `git switch <branch>` in a repository's main checkout (not a
  linked worktree): repos rest at their default branch, and a branch is cut in a new worktree.
- `gh pr update-branch`: it pushes to the author's branch and dismisses approvals, so only when
  the developer asked for it (say, to make a PR's CI test it against the current main).

Never breaks a session: any error allows the call and leaves a line in <claude home>/guard-errors.log.
"""
import importlib.util
import os
import re
import subprocess
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.realpath(__file__))]
import claude_events  # noqa: E402
import resolve  # noqa: E402
try:
    import override
except Exception:
    override = None

CHECKS = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                      "skills", "setup-workflow", "scripts", "checks.py")
RUN_CHECKS = f"python3 {resolve.script('setup-workflow', 'checks.py')}"

GIT = r"^git(?:\s+(?:-C|-c)\s+\S+|\s+--[\w-]+(?:=\S+)?)*\s+"
PUSH = re.compile(GIT + r"push\b(.*)$")
MERGE_MAIN = re.compile(GIT + r"merge\b(?!.*--(abort|continue|quit)).*\s(origin/)?(main|master)\b")
PULL = re.compile(GIT + r"pull\b(.*)$")
NEW_BRANCH = re.compile(GIT + r"(?:switch\s+(?:.*\s)?-[cC]\b|checkout\s+(?:.*\s)?-[bB]\b)")
SWITCH = re.compile(GIT + r"switch\s+([^-\s]\S*)\s*$")


def main_checkout(folder):
    """True when folder is a repository's main checkout, not a linked worktree."""
    out = git_lines(folder, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    return bool(out and len(out) > 1 and out[0] and out[0] == out[1])


def default_branch(folder):
    out = git_lines(folder, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if out and out[0]:
        return out[0].rsplit("/", 1)[-1]
    for name in ("main", "master"):
        if git_lines(folder, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}"):
            return name
    return "main"


def branch_in_main_checkout(seg, folder):
    for flag in re.finditer(r"-C\s+(\S+)", re.split(r"\s(?:switch|checkout)\s", seg, maxsplit=1)[0]):
        folder = os.path.join(folder, os.path.expanduser(flag.group(1).strip("'\"")))
    switch = SWITCH.match(seg)
    if not NEW_BRANCH.match(seg) and not (switch and switch.group(1) != default_branch(folder)):
        return None
    if not main_checkout(folder):
        return None
    return ("Repos rest at their default branch: cut a branch in a new worktree (`git worktree add <path> -b "
            "<branch> --no-track <base>`), not in the main checkout. Approve only if the developer asked "
            "for it here.")


def segments(command):
    for part in re.split(r"&&|\|\||;|\||\n", command):
        part = part.strip().lstrip("(").strip()
        part = re.sub(r"^(\w+=\S*\s+)+", "", part)
        if part:
            yield part


def load_checks():
    spec = importlib.util.spec_from_file_location("checks", CHECKS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def untested_push(seg, folder, warnings):
    for flag in re.finditer(r"-C\s+(\S+)", seg.split(" push", 1)[0]):
        folder = os.path.join(folder, os.path.expanduser(flag.group(1).strip("'\"")))
    if re.search(r"\s(--delete|-d|--dry-run|-n)\b|\s:\S", seg):
        return None
    project = resolve.for_guard(folder)
    if project.warning:
        warnings.append(project.warning)
    if not (project.settings or {}).get("checks"):
        return None
    checks = load_checks()
    head = checks.head_tree(folder)
    passed = checks.passed_tree(folder)
    if not head or head == passed:
        return None
    if checks.failed(folder, head):
        return ("deny", f"HEAD's tree {head[:7]} failed this repository's checks when they last ran on it (perhaps "
                f"without an untracked file it needs). Fix it, run `{RUN_CHECKS}` again, then push.")
    differing = tree_diff(folder, passed, head) if passed else None
    changed = branch_paths(folder)
    if differing and changed and not set(differing) & set(changed):
        return ("ask", f"HEAD's tree {head[:7]} differs from the tree that passed the checks only in files this "
                f"branch doesn't change ({', '.join(differing[:8])}), such as local files left out of the commit. "
                "Approve if those don't affect what is pushed.")
    return ("deny", f"HEAD's tree {head[:7]} hasn't passed this repository's checks. Run `{RUN_CHECKS}` in "
            "the repository (it runs the `checks` setting and records the tree), commit anything it "
            "makes you change, then push.")


def git_lines(folder, *args):
    r = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True)
    return r.stdout.split("\n") if r.returncode == 0 else None


def tree_diff(folder, a, b):
    out = git_lines(folder, "diff", "--name-only", a, b)
    return [p for p in out if p] if out is not None else None


def branch_paths(folder):
    """Files the branch changes against the main branch it came from."""
    for base in ("origin/main", "main", "origin/master", "master"):
        out = git_lines(folder, "diff", "--name-only", f"{base}...HEAD")
        if out is not None:
            return [p for p in out if p]
    return []


def judge(seg, folder, committed, warnings):
    """What decide answers for one command run in folder; committed when an earlier one in the call commits."""
    push = PUSH.match(seg)
    if push:
        args = push.group(1)
        forced = re.search(r"(^|\s)(--force(?![-\w])|-f\b|-\w*f\w*\b)", args) or re.search(r"\s\+\S", args)
        if forced and "--force-with-lease" not in args:
            return "deny", "Use --force-with-lease, never a plain force push.", "force-push"
        untested = untested_push(seg, folder, warnings)
        if untested:
            if committed:
                untested = (untested[0], untested[1] + " This check reads HEAD before the command runs: "
                            "commit in one call, then push in the next.")
            return (*untested, "untested-push")
    if re.match(r"^gh\s+pr\s+update-branch\b", seg):
        return "ask", "gh pr update-branch pushes to the author's branch and dismisses approvals. Approve only if the developer asked for it; otherwise flag it to the author."
    if MERGE_MAIN.match(seg):
        return "ask", "Rebase onto origin/main is the default. Approve a merge only if a rebase isn't practical."
    branch = branch_in_main_checkout(seg, folder)
    if branch:
        return "ask", branch
    pull = PULL.match(seg)
    if pull and not re.search(r"--rebase\b|-r\b|--ff-only\b", pull.group(1)):
        return "ask", "git pull without --rebase or --ff-only can create a merge commit. Approve, or use --rebase."
    return None


def decide(command, cwd, warnings):
    """(decision, reason, rule for a deny) or None; adds any settings warning to warnings."""
    folder, committed = cwd, False
    for seg in segments(command):
        cd = re.match(r"^cd\s+(\S+)$", seg)
        if cd:
            folder = os.path.join(folder, os.path.expanduser(cd.group(1).strip("'\"")))
        readings = list(claude_events.git_readings(seg, folder))
        answers = [judge(text, where, committed, warnings) for text, where in readings]
        strictest = min(filter(None, answers), key=lambda answer: answer[0] != "deny", default=None)
        if strictest:
            return strictest
        committed = committed or any(re.match(r"^git\s+(-C\s+\S+\s+)?commit\b", text) for text, _ in readings)
    return None


def main():
    data = claude_events.read()
    command = (data.get("tool_input") or {}).get("command", "")
    warnings = []
    result = decide(command, data.get("cwd") or os.getcwd(), warnings)
    decision, reason = result[:2] if result else (None, None)
    if decision == "deny" and override:
        if override.lifted(data, "git-guard", result[2]):
            decision = None
        else:
            reason += override.note("git-guard", result[2])
    claude_events.answer("PreToolUse", decision, f"git-guard: {reason}", "\n".join(dict.fromkeys(warnings)))


if __name__ == "__main__":
    claude_events.guarded("git-guard", main)
