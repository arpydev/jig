"""Outbound check (loaded by outbound-guard): deny a pull request body that is long or carries a tool footer.

A reviewer reads a short body; a long one gets skimmed and the developer has to cut it by hand.
Applies to `gh pr create` and `gh pr edit`, reading the body from --body/-b (a heredoc included)
or --body-file/-F (relative to cwd). Words inside fenced code blocks don't count, so a Mermaid
diagram or a sample payload is always allowed. Nor do the `- Leaves` lines `jig triage` writes for
left findings, which the body has to keep.
"""
import os
import re
import shlex

MAX_WORDS = 150
PR_WRITE = re.compile(r"(?:^|[\s;&|(])gh\s+pr\s+(?:create|edit)\b")
HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n(.*?)\n\s*\1\b", re.S)
FENCE = re.compile(r"^\s*(```|~~~).*?^\s*\1\s*$", re.S | re.M)
LEFT = re.compile(r"- Leaves \**[SC]\d+\**\s*\[(?i:criteri(?:on|a)) \d+"
                  r"(?:(?:\s*,\s*|\s+(?i:and)\s+)\d+)*\]\**"
                  r"(?:[ \t]+[^\n]*?)?[ \t]+Reason:[ \t]+[^\s].*")
FINDINGS = re.compile(r"\A<!-- jig: left review findings -->\r?\n(.*?)"
                      r"^<!-- /jig: left review findings -->[ \t]*\r?$", re.M | re.S)


def pr_tokens(text):
    """The arguments of the gh pr create/edit call, stopping at the next command."""
    try:
        tokens = shlex.split(text)
    except ValueError:
        return []
    for i in range(len(tokens) - 2):
        if tokens[i:i + 2] == ["gh", "pr"] and tokens[i + 2] in ("create", "edit"):
            rest = tokens[i + 3:]
            stop = next((j for j, t in enumerate(rest) if t in ("&&", "||", ";", "|")), len(rest))
            return rest[:stop]
    return []


def body(text, cwd):
    """The PR body the command sends, or None if it sends none we can read."""
    tokens = pr_tokens(text.split("\n", 1)[0] if HEREDOC.search(text) else text)
    for i, tok in enumerate(tokens[:-1]):
        if tok in ("--body-file", "-F"):
            path = os.path.join(cwd or "", os.path.expanduser(tokens[i + 1]))
            try:
                with open(path) as f:
                    return f.read()
            except OSError:
                return None
    for tok in tokens:
        if tok.startswith("--body-file="):
            try:
                with open(os.path.join(cwd or "", os.path.expanduser(tok.split("=", 1)[1]))) as f:
                    return f.read()
            except OSError:
                return None
    heredoc = HEREDOC.search(text)
    if heredoc and re.search(r"(--body|-b)[\s=]+\"?\$\(", text):
        return heredoc.group(2)
    for i, tok in enumerate(tokens[:-1]):
        if tok in ("--body", "-b"):
            return tokens[i + 1]
    for tok in tokens:
        if tok.startswith("--body="):
            return tok.split("=", 1)[1]
    return None


def prose(content):
    findings = FINDINGS.match(content)
    if findings and all(LEFT.fullmatch(line.removesuffix("\r")) for line in findings[1].strip("\r\n").split("\n")):
        return content[findings.end():]
    return content


def check(text, cwd):
    if not PR_WRITE.search(text):
        return None
    content = body(text, cwd)
    if not content:
        return None
    content = prose(content)
    if re.search(r"generated with", content, re.I) and "claude" in content.lower():
        return "The PR body carries a 'Generated with Claude' footer. Drop it and send the body again."
    words = len(FENCE.sub(" ", content).split())
    if words > MAX_WORDS:
        return (f"The PR body runs {words} words outside code blocks (cap {MAX_WORDS}). Keep what a reviewer needs: "
                "what changed, how to test, risks. Diagrams in fenced blocks don't count.")
    return None
