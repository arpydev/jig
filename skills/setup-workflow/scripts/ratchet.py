#!/usr/bin/env python3
"""Lint rule ratchet: a rule's breaches can only go down.

A rule is any shell command that prints one breach per line, as `path` or `path:line...`
(a grep, or a linter's output). Each rule is `.ratchet/<rule>.json` at the repository root,
holding the command, the reason and the per-file baseline. Commit the folder.

Usage (from anywhere inside the repository):
  ratchet.py add <rule> --command <cmd> --reason <why>
                       record today's breaches as the baseline; refuses an existing rule
  ratchet.py check     run every rule; exit 1 if a file has more breaches than its baseline,
                       or fewer (then run `lower` and commit the baseline)
  ratchet.py lower     lower each baseline to today's counts; never raises one
  ratchet.py list      print each rule, its total and its reason
  ratchet.py install <repo> [--to scripts/ratchet.py]
                       copy this script into a repository, so its checks and CI can run it
  ratchet.py comments [path...]
                       print `path:line` for each comment line in Python, shell, Ruby,
                       TypeScript, JavaScript and C-family files that git tracks or would add
                       (a new file counts before `git add`; ignored files don't): the starter rule's command.
                       Counts every comment, `why:` ones too. Skips shebangs, a licence header, tool directives
                       (eslint-disable, noqa, @ts-expect-error...), docstrings, and generated
                       or minified files, and JSDoc type lines (@type, @param, @returns...)

Standard library only. The core's copy (setup-workflow/scripts/ratchet.py) is the master;
`settings.py check` fails when a project's copy (the `ratchet` setting) differs from it.
"""
import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tokenize

FOLDER = ".ratchet"
HASH = {".py", ".sh", ".bash", ".zsh", ".rb"}
SLASH = {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".go", ".java", ".kt", ".cs",
         ".swift", ".rs", ".c", ".h", ".cc", ".cpp", ".hpp"}
GENERATED = re.compile(r"@generated|do not edit|auto-?generated", re.I)
LICENCE = re.compile(r"copyright|licen[cs]e|spdx-license", re.I)
DIRECTIVE = re.compile(r"(eslint|prettier|biome|stylelint|jshint|istanbul|c8|nolint|pylint|pyright|mypy|isort|fmt|"
                       r"shellcheck|rubocop|swiftlint)\b|@ts-|noqa|type:\s*ignore|pragma|go:|nosec|nosonar|"
                       r"<reference|#?(end)?region\b|-\*-|frozen_string_literal|webpack|@vite-ignore", re.I)
JSDOC_TYPE_EXPR = r"(?:\s*\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\})?"
JSDOC_TYPE = re.compile(rf"@import\b|@(?:(?:type|returns?){JSDOC_TYPE_EXPR}|(?:typedef|param|template|property){JSDOC_TYPE_EXPR}"
                        r"\s*[\w$.\[\]=]*(?:\s*,\s*[\w$]+)*)\s*$")


def fail(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


def root():
    try:
        return subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        fail("not inside a git repository")


def rule_path(top, name):
    return os.path.join(top, FOLDER, f"{name}.json")


def rules(top):
    folder = os.path.join(top, FOLDER)
    if not os.path.isdir(folder):
        return []
    out = []
    for f in sorted(os.listdir(folder)):
        if f.endswith(".json"):
            with open(os.path.join(folder, f)) as fh:
                out.append(json.load(fh))
    return out


def count(top, command):
    r = subprocess.run(command, shell=True, cwd=top, capture_output=True, text=True)
    if r.returncode and not r.stdout.strip() and r.stderr.strip():
        fail(f"rule command failed ({r.returncode}): {command}\n{r.stderr.strip()}")
    counts = {}
    for line in r.stdout.splitlines():
        if line.strip():
            path = os.path.normpath(line.split(":", 1)[0].strip())
            counts[path] = counts.get(path, 0) + 1
    return counts


def compare(counts, baseline):
    files = sorted(set(counts) | set(baseline))
    up = [(f, counts.get(f, 0), baseline.get(f, 0)) for f in files if counts.get(f, 0) > baseline.get(f, 0)]
    down = [(f, counts.get(f, 0), baseline.get(f, 0)) for f in files if counts.get(f, 0) < baseline.get(f, 0)]
    return up, down


def save(top, rule):
    path = rule_path(top, rule["rule"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rule["baseline"] = {f: n for f, n in sorted(rule["baseline"].items()) if n > 0}
    with open(path, "w") as fh:
        json.dump(rule, fh, indent=2)
        fh.write("\n")


def add(top, name, command, reason):
    if os.path.exists(rule_path(top, name)):
        fail(f"rule {name} already exists; change {FOLDER}/{name}.json by hand")
    if not reason.strip():
        fail("a rule needs its reason")
    baseline = count(top, command)
    save(top, {"rule": name, "command": command, "reason": reason, "baseline": baseline})
    print(f"added {name}: {sum(baseline.values())} existing breaches in {len(baseline)} files are the baseline")


def check(top):
    bad = False
    for rule in rules(top):
        up, down = compare(count(top, rule["command"]), rule["baseline"])
        if up:
            bad = True
            print(f"{rule['rule']}: more breaches than the baseline allows ({rule['reason']}):")
            print("\n".join(f"  {f}: {n} (allowed {a})" for f, n, a in up))
        if down:
            bad = True
            print(f"{rule['rule']}: breaches were fixed, so the baseline can come down. "
                  f"Run `ratchet.py lower` and commit {FOLDER}/:")
            print("\n".join(f"  {f}: {n} (baseline {a})" for f, n, a in down))
    if bad:
        sys.exit(1)
    print("ok")


def lower(top):
    for rule in rules(top):
        counts = count(top, rule["command"])
        up, down = compare(counts, rule["baseline"])
        if up:
            fail(f"{rule['rule']}: breaches went up; fix them before lowering (run `ratchet.py check`)")
        rule["baseline"] = {f: min(n, counts.get(f, 0)) for f, n in rule["baseline"].items()}
        save(top, rule)
        print(f"{rule['rule']}: {sum(rule['baseline'].values())}" + (" (lowered)" if down else ""))


def hash_comments(text, python):
    if python:
        try:
            out, code = [], set()
            for t in tokenize.generate_tokens(io.StringIO(text).readline):
                if t.type == tokenize.COMMENT:
                    out.append((t.start[0], t.string[1:]))
                elif t.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
                                    tokenize.ENDMARKER):
                    code.update(range(t.start[0], t.end[0] + 1))
            return out, code
        except (tokenize.TokenError, SyntaxError, IndentationError):
            pass
    out, code = [], set()
    for n, line in enumerate(text.splitlines(), 1):
        quote, i = None, 0
        while i < len(line):
            c = line[i]
            if quote:
                if c == "\\" and quote == '"':
                    i += 1
                elif c == quote:
                    quote = None
            elif c in "'\"":
                quote = c
            elif c == "#" and (i == 0 or line[i - 1].isspace()):
                out.append((n, line[i + 1:]))
                break
            i += 1
        if line[:i].strip():
            code.add(n)
    return out, code


def slash_comments(text):
    out, code, state = [], set(), None
    for n, line in enumerate(text.splitlines(), 1):
        if state in ("'", '"'):
            state = None
        note = line if state == "block" else None
        i = 0
        while i < len(line):
            c, two = line[i], line[i:i + 2]
            if state == "block":
                if two == "*/":
                    state, i = None, i + 2
                    continue
            elif state:
                code.add(n)
                if c == "\\":
                    i += 1
                elif c == state:
                    state = None
            elif two == "//":
                note = line[i + 2:] if note is None else note
                break
            elif two == "/*":
                note = line[i + 2:] if note is None else note
                state, i = "block", i + 2
                continue
            elif not c.isspace():
                code.add(n)
                if c in "'\"`":
                    state = c
            i += 1
        if note is not None:
            out.append((n, note.split("*/")[0]))
    return out, code


def file_comments(path):
    ext = os.path.splitext(path)[1]
    if ext not in HASH | SLASH or path.endswith(".min.js"):
        return []
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError):
        return []
    return text_comments(text, ext)


def text_comments(text, ext):
    """The numbers of the comment lines in the text of a file with this extension."""
    if GENERATED.search("\n".join(text.splitlines()[:5])):
        return []
    found, code = hash_comments(text, ext == ".py") if ext in HASH else slash_comments(text)
    first_code = min(code, default=float("inf"))
    header = [t for n, t in found if n < first_code]
    keep = []
    for n, t in found:
        body = t.strip().lstrip("/*! ").strip()
        if n == 1 and t.startswith("!"):
            continue
        if n < first_code and any(LICENCE.search(h) for h in header):
            continue
        if not body or DIRECTIVE.match(body) or JSDOC_TYPE.match(body):
            continue
        keep.append(n)
    return keep


def comment_lines():
    """For `jig guard comment`: each text on stdin as its comment lines, stripped."""
    asked = json.load(sys.stdin)
    out = []
    for text in asked["texts"]:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        lines = text.splitlines()
        out.append([lines[n - 1].strip() for n in text_comments(text, asked["ext"])])
    print(json.dumps(out))


def comments(paths):
    r = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *paths], capture_output=True, text=True)
    if r.returncode:
        fail(r.stderr.strip() or "git ls-files failed")
    for path in filter(None, r.stdout.split("\0")):
        for n in file_comments(path):
            print(f"{path}:{n}")


def install(repo, to):
    dest = os.path.join(repo, to)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copyfile(os.path.realpath(__file__), dest)
    os.chmod(dest, 0o755)
    print(f"copied to {dest}; set \"ratchet\": \"{to}\" in the settings and add `python3 {to} check` to the checks")


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("rule")
    a.add_argument("--command", required=True)
    a.add_argument("--reason", required=True)
    for name in ("check", "lower", "list"):
        sub.add_parser(name)
    i = sub.add_parser("install")
    i.add_argument("repo")
    i.add_argument("--to", default=os.path.join("scripts", "ratchet.py"))
    c = sub.add_parser("comments")
    c.add_argument("paths", nargs="*")
    sub.add_parser("comment-lines")
    args = p.parse_args(argv)
    if args.cmd == "install":
        install(args.repo, args.to)
        return
    if args.cmd == "comments":
        comments(args.paths)
        return
    if args.cmd == "comment-lines":
        comment_lines()
        return
    top = root()
    if args.cmd == "add":
        add(top, args.rule, args.command, args.reason)
    elif args.cmd == "check":
        check(top)
    elif args.cmd == "lower":
        lower(top)
    else:
        for rule in rules(top):
            print(f"{rule['rule']}: {sum(rule['baseline'].values())} ({rule['reason']})")


if __name__ == "__main__":
    main(sys.argv[1:])
