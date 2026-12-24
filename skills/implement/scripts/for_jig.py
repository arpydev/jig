"""What `jig advance` asks Python for when a ticket run moves between stages: evidence, and entries in logs Python owns.
`jig` decides what each answer means. stage.py imports the helpers it shares; a session never runs this itself.

  for_jig.py pr <ticket>                                 the state of the pull request for the run's work, or nothing
  for_jig.py gate <ticket> <checkpoint> <what>           drive.py's gate: go or wait, and a decision-log line on go
  for_jig.py bend <rule> <reason> <what> <session> [--once]  log a reason flag's use; --once skips an entry already there
  for_jig.py stats <state file> <session>                save the session's stats in the run's state
Each takes --repo <path> last.
"""
import importlib.util
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
DRIVE = os.path.join(SKILLS, "implement-spec", "scripts", "drive.py")
sys.path.insert(0, os.path.join(SKILLS, "retro", "scripts"))
import log  # noqa: E402, F401
import stage_stats  # noqa: E402


def drive():
    """implement-spec's drive.py as a module, for the helpers the two kinds of run share."""
    spec = importlib.util.spec_from_file_location("implement_spec_drive", DRIVE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def log_override(rule, reason, session, command, once=False):
    """Append a reason flag's use to the overrides log; a missing module never blocks the run."""
    try:
        import override
        wanted = {"guard": "stage.py", "rule": rule, "reason": reason, "session": session, "command": command[:300]}
        if once and any(wanted.items() <= entry.items() for entry in override.entries()):
            return
        override.log("stage.py", rule, command, reason, session)
    except Exception as e:
        print(f"stage.py: couldn't log the override ({e}); tell the developer.", file=sys.stderr)


def pr_state(repo, ticket):
    """The current branch's PR state, or, when that isn't open or merged, the state of an open or merged
    PR that holds the checkout's head commit (the work moved to another branch), or that closes the
    run's GitHub issue (the checkout is back on main after the merge)."""
    def gh(*args):
        r = subprocess.run(["gh", *args], cwd=repo, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
    state = gh("pr", "view", "--json", "state", "-q", ".state")
    if state in ("OPEN", "MERGED"):
        return state
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    holding = gh("pr", "list", "--state", "all", "--search", head, "--json", "state", "-q", ".[].state") if head else None
    for found in (holding or "").split():
        if found in ("OPEN", "MERGED"):
            return found
    if not ticket.isdigit():
        return state
    closing = gh("issue", "view", ticket, "--json", "closedByPullRequestsReferences",
                 "-q", ".closedByPullRequestsReferences[].number") or ""
    for number in closing.split():
        found = gh("pr", "view", number, "--json", "state", "-q", ".state")
        if found in ("OPEN", "MERGED"):
            return found
    return state


def main(argv):
    command, *args, _, repo = argv
    if command == "pr":
        try:
            print(pr_state(repo, *args) or "")
        except OSError as e:
            sys.exit(f"can't run gh: {e}")
    elif command == "gate":
        ticket, checkpoint, what = args
        module = drive()
        print(module.gate(module.Run(repo, ticket), checkpoint, what))
    elif command == "bend":
        rule, reason, what, session, *once = args
        log_override(rule, reason, session, what, bool(once))
    else:
        stage_stats.save(*args)


if __name__ == "__main__":
    main(sys.argv[1:])
