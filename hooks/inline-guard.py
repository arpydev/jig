#!/usr/bin/env python3
"""PreToolUse guard for Bash: deny a program written inline instead of a file change or a script.

An inline program (a heredoc fed to `python3 -`, `node -` and the like, or a long `-c`/`-e`
argument) does its work out of sight: a file edit skips the Edit tool's exact match and diff, and
an API read rebuilds what a committed script already does, so it drifts and nothing tests it.
A heredoc written to a file with `cat` or `tee` is a Write, so it is denied the same way, except
under /tmp or $TMPDIR. A short one-line `-c` stays allowed, and so does a heredoc fed as data to a
script file (`python3 tool.py <<EOF`).
"""
import json
import os
import re
import shlex
import sys

INTERPRETERS = {"python", "python3", "node", "ruby", "perl", "bun", "deno", "php"}
INLINE_FLAGS = {"-c", "-e", "-p", "--eval", "--print"}
WRAPPERS = {"env", "command", "exec", "time", "nice"}
SEPARATORS = {";", "&&", "||", "|", "&", "\n", "(", ")"}
MAX_ONE_LINER = 200
TMP = tuple(p for p in ("/tmp/", "/private/tmp/", "$TMPDIR", os.environ.get("TMPDIR", "")) if p)


def strip_heredoc_bodies(command):
    out, terminator = [], None
    for line in command.split("\n"):
        if terminator is not None:
            if line.strip() == terminator:
                terminator = None
            continue
        out.append(line)
        match = re.search(r"<<-?\s*['\"]?(\w+)['\"]?", line)
        if match:
            terminator = match.group(1)
    return "\n".join(out)


def tokens(command):
    lexer = shlex.shlex(strip_heredoc_bodies(command), posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace = " \t\r"
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return command.split()


def commands(command):
    """Each simple command as (argv, has_heredoc, redirect_targets)."""
    out, argv, heredoc, targets = [], [], False, []
    toks = iter(tokens(command))
    for tok in toks:
        if tok in SEPARATORS:
            out.append((argv, heredoc, targets))
            argv, heredoc, targets = [], heredoc and tok == "|", []
        elif tok in {"<<", "<<-"}:
            heredoc = True
            next(toks, None)
        elif tok in {">", ">>", ">|"}:
            targets.append(next(toks, ""))
        elif tok == "<":
            next(toks, None)
        else:
            argv.append(tok)
    out.append((argv, heredoc, targets))
    return out


def unwrap(argv):
    while argv and (argv[0] in WRAPPERS or re.match(r"^[A-Za-z_]\w*=", argv[0])):
        argv = argv[1:]
    return argv


def inline_program(argv, heredoc):
    name = os.path.basename(argv[0]) if argv else ""
    if re.sub(r"[\d.]+$", "", name) not in INTERPRETERS:
        return None
    args = argv[1:]
    for i, arg in enumerate(args):
        if arg in INLINE_FLAGS and i + 1 < len(args):
            program = args[i + 1]
            if "\n" in program or len(program) > MAX_ONE_LINER:
                return f"a long `{name} {arg}` program"
            return None
    if heredoc:
        positional = [a for a in args if not a.startswith("-") or a == "-"]
        if not positional or positional[0] == "-":
            return f"a heredoc program fed to `{name}`"
    return None


def file_write(argv, heredoc, targets):
    if not heredoc or not argv or os.path.basename(argv[0]) not in {"cat", "tee"}:
        return None
    paths = list(targets)
    if os.path.basename(argv[0]) == "tee":
        paths += [a for a in argv[1:] if not a.startswith("-")]
    paths = [p for p in paths if p and p != "/dev/null" and not p.startswith(TMP)]
    return f"a heredoc written to {paths[0]} with `{argv[0]}`" if paths else None


def main():
    command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    for argv, heredoc, targets in commands(command):
        argv = unwrap(argv)
        problem = inline_program(argv, heredoc) or file_write(argv, heredoc, targets)
        if problem:
            print(
                f"Inline code denied ({problem}). Change files with the Edit or Write tool. For a read, a "
                "transform or an API call, run a committed script (a skill's or pack's scripts/; their "
                "Scripts index lists them), or write one as a file first, with a test, and run that. "
                f"A one-line -c under {MAX_ONE_LINER} characters is fine.",
                file=sys.stderr,
            )
            sys.exit(2)


if __name__ == "__main__":
    main()
