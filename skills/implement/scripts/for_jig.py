"""What `jig advance` asks Python for when a ticket run moves between stages: evidence, and entries in logs Python owns.
`jig` decides what each answer means. stage.py imports the helpers it shares; a session never runs this itself.

  for_jig.py pr <ticket> [<branch>]                      the state and last commit of the pull request for the run's work,
                                                         or nothing; exits 1 when it couldn't be read
  for_jig.py pr-details <ticket> [<branch>]              the same lookup, with the PR number and description as JSON
  for_jig.py gate <ticket> <checkpoint> <what>           drive.py's gate: go or wait, and a decision-log line on go
  for_jig.py bend <rule> <reason> <what> <session> [--once]  log a reason flag's use; --once skips an entry already there
  for_jig.py stats <state file> <session>                save the session's stats in the run's state
Each takes --repo <path> last.
"""
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
DRIVE = os.path.join(SKILLS, "implement-spec", "scripts", "drive.py")
sys.path.insert(0, os.path.join(SKILLS, "retro", "scripts"))
import log  # noqa: E402, F401
import stage_stats  # noqa: E402

NOTHING = ("no pull requests found", "no git remotes found", "Could not resolve to an issue", "has disabled issues")
STATE = ("--json", "state,headRefOid", "-q", r'"\(.state) \(.headRefOid)"')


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


class Unread(Exception):
    """GitHub didn't say whether there is a pull request."""


def gh(repo, *args):
    """What gh prints, or "" when it says there is nothing. Any other failure is Unread."""
    try:
        r = subprocess.run(["gh", *args], cwd=repo, capture_output=True, text=True)
    except OSError as e:
        raise Unread(f"can't run gh: {e}") from None
    if r.returncode and not any(nothing in r.stderr for nothing in NOTHING):
        raise Unread(r.stderr.strip() or f"gh exited {r.returncode}")
    return "" if r.returncode else r.stdout.strip()


def pr_record(line, details):
    if details:
        record = json.loads(line)
        return record["state"], record
    state, *rest = line.split()
    return state, (state, rest[0] if rest else "")


def pull_request(repo, ticket, branch=None, *, details=False):
    """(state, last commit) of the pull request for a branch, by default the current one, or None. When that isn't
    open or merged, an open or merged one that holds the branch's last commit (the work moved to another branch), or
    that closes the run's GitHub issue (the checkout is back on main after the merge). Unread when gh couldn't answer
    and nothing open or merged was found. With details, return the GitHub record as a dictionary instead."""
    unread = []
    fields = ("--json", "state,headRefOid,number,body", "-q", "@json") if details else STATE

    def read(*args):
        try:
            found = gh(repo, *args).splitlines()
        except Unread as e:
            unread.append(e)
            return []
        return found

    def closing():
        numbers = read("issue", "view", ticket, "--json", "closedByPullRequestsReferences",
                       "-q", ".closedByPullRequestsReferences[].number") if ticket.isdigit() else []
        return [pr for number in numbers for pr in read("pr", "view", number, *fields)]

    def holding():
        name = ["--verify", "-q", f"refs/heads/{branch}"] if branch else ["HEAD"]
        head = subprocess.run(["git", "rev-parse", *name], cwd=repo, capture_output=True, text=True).stdout.strip()
        each = ["--json", fields[1], "-q", f".[] | {fields[3]}"]
        return read("pr", "list", "--state", "all", "--search", head, *each) if head else []

    own = read("pr", "view", *([branch] if branch else []), *fields)
    for look in (lambda: own, holding, closing):
        for line in look():
            state, pr = pr_record(line, details)
            if state in ("OPEN", "MERGED"):
                return pr
    if unread:
        raise unread[0]
    return pr_record(own[0], details)[1] if own else None


def main(argv):
    command, *args, _, repo = argv
    if command in ("pr", "pr-details"):
        try:
            details = command == "pr-details"
            found = pull_request(repo, *args, details=details)
            if details:
                print(json.dumps(found))
            else:
                print(*(found or ()))
        except (Unread, ValueError, KeyError) as e:
            sys.exit(f"the pull request couldn't be read: {e}")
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
