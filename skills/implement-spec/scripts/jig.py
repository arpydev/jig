"""Hands a command over to the installed `jig` program, which decides claims, scheduling,
reports, checks, merges, a ticket run's stage moves, status and briefs.

Nothing here stands in for it: with no program, or one too old for these skills, the command stops and says how
to install it. Imported by drive.py and implement's stage.py; not run on its own.

NEEDS goes up, with the number in src/cli/mod.rs, when the skills start to rely on something a released `jig`
doesn't do. The program is looked for where install.sh puts it: JIG_BIN_DIR, or ~/.jig/bin.
"""
import os
import subprocess
import sys

NEEDS = "4"
CORE = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", ".."))


def program():
    return os.path.join(os.path.abspath(os.path.expanduser(os.environ.get("JIG_BIN_DIR") or "~/.jig/bin")), "jig")


def stop(problem):
    sys.exit(f"Jig's skills need the `jig` program, and {problem}.\n"
             f"Install the release's: {CORE}/install.sh\n"
             f"Or, on a checkout between releases, build it: run `cargo build --release` in {CORE}, "
             f"then copy target/release/jig to {program()}")


def call(repo, session, *args):
    """Run `jig` on the repository as this session; stops here when there is no program to run."""
    env = dict(os.environ, **({"JIG_SESSION_ID": session} if session else {}))
    try:
        r = subprocess.run([program(), "--needs", NEEDS, *args], cwd=repo, env=env, capture_output=True, text=True)
    except OSError as e:
        stop(f"none runs at {program()} ({e.strerror})")
    if r.returncode == 2 and r.stderr.startswith("usage: jig <command>"):
        stop(f"the one at {program()} is too old for them")
    return r


def require(repo):
    call(repo, None, "--version")


def become(repo, session, *args):
    """Turn this process into `jig`, with the helper scripts of the skills beside this file: whatever stops the
    command stops `jig` with it, and what `jig` says goes straight to the reader."""
    require(repo)
    env = dict(os.environ, JIG_SKILLS=os.path.join(CORE, "skills"), **({"JIG_SESSION_ID": session} if session else {}))
    os.chdir(repo)
    sys.stdout.flush()
    os.execve(program(), [program(), "--needs", NEEDS, *args], env)


def hand_over(repo, session, *args):
    """Let `jig` answer: its output is this command's, and so is its exit code when it stops."""
    r = call(repo, session, *args)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    if r.returncode:
        sys.exit(max(r.returncode, 1))
