#!/usr/bin/env python3
"""Outbound guard (PreToolUse): writes to Jira, Confluence and GitHub need the developer's yes.

Backs the "confirm before external writes" rule. Every Atlassian write tool, and every Bash
command that posts to GitHub or pushes, returns "ask", so the developer sees a permission prompt
showing the text about to go out. A pack script that writes is matched only when a check module
declares it: WRITES = [(regex, label), ...] in any outbound-checks/*.py adds Bash commands to ask
about, matched per command segment like the built-in ones.

Packs add text checks without changing this file: every outbound-checks/*.py next to this hook
(OUTBOUND_CHECKS_DIR overrides the folder) may define check(text) or check(text, cwd), returning a
reason to deny the write or None, such as a pack's check that denies anything that looks like a real
customer identifier, or the core's public-push check, and warn(text, cwd), returning lines to add to the prompt without blocking, such as the core's
knowledge-map check.

Never breaks a session: on any error the normal permission flow applies, and a line goes in
<claude home>/guard-errors.log. A check that crashes gets such a line and is named in the prompt; the other
checks still run.
"""
import glob
import importlib.util
import inspect
import json
import os
import re
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.realpath(__file__))]
import claude_events  # noqa: E402
try:
    import override
except Exception:
    override = None

ATLASSIAN_WRITES = re.compile(
    r"^mcp__.*atlassian.*__("
    r"createJiraIssue|editJiraIssue|addCommentToJiraIssue|addOrEditJiraIssueComment|"
    r"transitionJiraIssue|createIssueLink|executeWrite|executeDestructive|"
    r"createConfluenceContent|updateConfluenceContent|createConfluencePage|updateConfluencePage|"
    r"createConfluenceFooterComment|createConfluenceInlineComment"
    r")$"
)

# Bash commands that publish something. Matched per command segment (split on ; && || |).
BASH_WRITES = [
    (re.compile(r"^git(\s+(-C|-c)\s+\S+|\s+--[\w-]+(=\S+)?)*\s+push\b"), "git push"),
    (re.compile(r"^gh\s+pr\s+(create|comment|review|edit|close|reopen|ready|merge)\b"), "gh pr write"),
    (re.compile(r"^gh\s+issue\s+(create|comment|edit|close|reopen|transfer|delete)\b"), "gh issue write"),
    (re.compile(r"^gh\s+release\s+(create|edit|delete|upload)\b"), "gh release write"),
    (re.compile(r"^gh\s+api\b.*(\s-X\s*|\s--method\s+)(POST|PATCH|PUT|DELETE)\b", re.I), "gh api write"),
    (re.compile(r"^gh\s+api\b.*\s(-f|-F|--field|--raw-field|--input)\s"), "gh api write"),
]

CHECKS_DIR = os.environ.get("OUTBOUND_CHECKS_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "outbound-checks")


def segments(command: str):
    for part in re.split(r"&&|\|\||;|\||\n", command):
        part = part.strip().lstrip("(").strip()
        part = re.sub(r"^(\w+=\S*\s+)+", "", part)  # leading VAR=value assignments
        if part:
            yield part


TOKENS = re.compile(
    r"""(?P<gap>\\\n|[ \t\r]+|\#[^\n]*)|"""
    r"""(?P<word>(?:\\[^\n]|"(?:\\.|[^"\\])*"|'[^']*'|[<>]&|[^\s;&|()`"'\\])+)|.""", re.S)
SHELL_TEXT = re.compile(r"(^|[ /])(ba|z)?sh( -\S+)* -\w*c$")
RUNNERS = re.compile(
    r"(.*/)?(python[\d.]*|(ba|z)?sh|env|exec|command|time|timeout|nohup|nice|sudo|xargs|uv|run)|"
    r"\w+=.*|-.*|\d+[smh]?|[!{]|do|then|else|elif|if|while|until", re.S)


def commands(text: str):
    """Yield each command's words without their quotes, and the commands inside $(...), backticks and sh -c."""
    words = []
    for token in TOKENS.finditer(text + "\n"):
        raw = token["word"]
        if raw:
            nested = re.split(r"\$\(|`", raw, maxsplit=1)[1:]
            if SHELL_TEXT.search(" ".join(words)):
                nested.append(re.sub(r"^[\"']", "", raw))
            for inner in nested:
                yield from commands(inner)
            words.append(re.sub(r"\\(.)|[\"']", r"\1", raw))
        elif not token["gap"] and words:
            yield words
            words = []


def publishes(words):
    """Whether the command runs to-tickets' publish.py for real, rather than reading it or doing a dry run."""
    while words and RUNNERS.fullmatch(words[0]):
        words = words[2 if words[0] in ("-W", "-X") else 1:]
    return bool(words) and os.path.basename(words[0]) == "publish.py" and "--dry-run" not in words


def decide(tool: str, tool_input: dict, cwd: str = "", data=None):
    """Return (decision, reason) or None."""
    if ATLASSIAN_WRITES.match(tool):
        text = json.dumps(tool_input, ensure_ascii=False)
        return outbound_text_check(text, cwd, f"External write ({tool.split('__')[-1]}). Approve only if this is the wording you agreed.", data)
    if tool == "Bash":
        command = tool_input.get("command", "")
        writes = BASH_WRITES + pack_writes()
        for seg in segments(command):
            readings = [text for text, _ in claude_events.git_readings(seg, cwd)]
            for pattern, label in writes:
                if any(pattern.search(text) for text in readings):
                    return outbound_text_check(command, cwd, f"External write ({label}). Approve only if you asked for this.", data)
        if any(publishes(words) for words in commands(command)):
            return outbound_text_check(command, cwd, "External write (publish.py). Approve only if you asked for this.", data)
    return None


def checks():
    for path in sorted(glob.glob(os.path.join(CHECKS_DIR, "*.py"))):
        spec = importlib.util.spec_from_file_location(os.path.basename(path)[:-3].replace("-", "_"), path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module


def pack_writes():
    out = []
    for module in checks():
        try:
            out += [(re.compile(p) if isinstance(p, str) else p, label) for p, label in getattr(module, "WRITES", [])]
        except (TypeError, ValueError, re.error):
            continue
    return out


def check_name(module):
    return module.__name__.replace("_", "-")


def run_check(module, failed, call):
    """What a check answers, or None when it crashes: its name goes in failed and the error in the log."""
    try:
        return call()
    except Exception as error:
        failed.append(check_name(module))
        claude_events.note("outbound-guard", error, f"{check_name(module)} check: ")
        return None


def outbound_text_check(text: str, cwd: str, ask_reason: str, data=None):
    """Deny on the first check's reason, unless the developer typed `override outbound-guard`; otherwise ask,
    with every check's warnings added. A lifted deny still asks, since the write still goes out."""
    modules = list(checks())
    lifted, failed = [], []
    for module in modules:
        check = getattr(module, "check", None)
        if not check:
            continue
        reason = run_check(module, failed, lambda: check(text, cwd) if len(inspect.signature(check).parameters) > 1 else check(text))
        if reason:
            name = check_name(module)
            if override and data is not None and override.lifted(data, "outbound-guard", name):
                lifted.append(f"Overridden once by the developer: {name} ({reason}).")
                continue
            return ("deny", reason + (override.note("outbound-guard", name) if override else ""))
    warnings = []
    for module in modules:
        warnings += run_check(module, failed, lambda: list(getattr(module, "warn", lambda *_: [])(text, cwd) or [])) or []
    if failed:
        warnings.append(f"These checks didn't run because they failed: {', '.join(dict.fromkeys(failed))}.")
    return ("ask", " ".join([ask_reason, *lifted, *warnings]))


def main():
    data = claude_events.read()
    result = decide(data.get("tool_name", ""), data.get("tool_input") or {}, data.get("cwd") or os.getcwd(), data)
    if not result:
        return
    decision, reason = result
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": f"outbound-guard: {reason}",
    }}))


if __name__ == "__main__":
    claude_events.guarded("outbound-guard", main)
