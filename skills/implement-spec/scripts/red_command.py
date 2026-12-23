"""What makes a red run count: a failure that comes from the tests, seen before any code changed.

is_code(path) tells code from tests and their config. problem(command) reads the script given to a shell (`bash -c "..."`, also behind `env` or `timeout`) and says why its
exit code proves nothing, or returns None. Two shapes are refused: a script that ends in `exit <number>`, and one
whose last command is a pipe without `pipefail`, where the last program in the pipe decides the exit code.
`tests || exit 1` is fine: it only runs when the tests fail.
"""
import os
import re

TEST_PATH = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*$|_test\.[^/]+$|\.(test|spec)\.[^/]+$")
SETUP_FILES = re.compile(r"(^|/)(package\.json|pnpm-workspace\.yaml|tsconfig(\.[^/]+)?\.json|"
                         r"(vitest|jest|playwright)\.(config|workspace)\.[cm]?[jt]s|"
                         r"pyproject\.toml|pytest\.ini|setup\.cfg|conftest\.py)$")
SHELLS = ("bash", "sh", "zsh", "dash", "ksh")
WORD = r"(?:\\.|'[^']*'|\"(?:\\.|[^\"\\])*\"|\$\{[^}]*\}|[^\s;&|()<>'\"\\])+"
TOKEN = re.compile(rf"{WORD}|[<>]+&?|\|\||\|&?|&&|[;&]|[()\n]", re.S)
ENDS = (";", "&", "&&", "||", "\n")
ADVICE = "so it can fail when the tests pass. Pass the test command itself: drive.py red <spec> <ticket> -- <test command>"


def is_code(path):
    """Whether a changed file is code: not a test, nor test-runner or package config."""
    return not TEST_PATH.search(path) and not SETUP_FILES.search(path)


def shell_script(command):
    """The script a shell in the command is given with -c, or None."""
    for at, word in enumerate(command):
        if os.path.basename(word) in SHELLS:
            flags = range(at + 1, len(command) - 1)
            return next((command[i + 1] for i in flags if re.fullmatch(r"-[a-z]*c", command[i])), None)
    return None


def commands(tokens):
    """The script's top-level commands, each as (what joins it to the one before, its tokens)."""
    found, depth = [("", [])], 0
    for token in tokens:
        depth += {"(": 1, ")": -1}.get(token, 0)
        if token in ENDS and not depth:
            found.append((token, []))
        else:
            found[-1][1].append(token)
    return [(joined, words) for joined, words in found if words and words != ["}"]]


def last_command(tokens):
    """The command that decides the script's exit code, looking inside a closing group."""
    found = commands(tokens)
    while len(found) > 1 and found[-1][1] in (["exit"], ["exit", "$?"]):
        found.pop()
    joined, words = found[-1] if found else ("", [])
    if words[:1] == ["("] and words[-1] == ")":
        return last_command(words[1:-1])
    return joined, words[1:] if words[:1] == ["{"] else words


def problem(command):
    script = shell_script(command)
    if script is None:
        return None
    tokens = TOKEN.findall(script)
    joined, words = last_command(tokens)
    if joined != "||" and words[:1] == ["exit"] and "".join(words[1:2]).isdigit():
        return f"the command ends in `exit {words[1]}`, {ADVICE}"
    if {"|", "|&"} & set(words) and "pipefail" not in [*tokens, *command]:
        return f"the command ends in a pipe without `pipefail`, {ADVICE}"
    return None
