"""A grader's report: its gates, scores, mean and grade as written, checked against the rubric.

parse(report) returns them by ledger column, or raises ValueError naming what is missing or contradicts the
rubric. letter(mean, gates) is the rubric's grade.
"""
import re

GATE_RUN = r"G[1-9]\b(?:\s*(?:,|/|&|-|–|and|to|or)\s*G[1-9]\b)*"
CLEARED = re.compile(GATE_RUN + r"[\s*_:.–—-]*(?:none\b(?!\s+of\b)|not hit\b|no hits?\b|clear\b|n/a\b)", re.IGNORECASE)
LEADING = re.compile(rf"^[\s>*_-]*({GATE_RUN})", re.MULTILINE)
PATTERNS = {"Gates": r"^Gates:\s*(.+?)\s*(?=^C1\b|\Z)",
            **{f"C{i}": rf"^C{i}\s+([0-9.]+)\s*:" for i in range(1, 8)},
            "Mean": r"^Mean:\s*(\S+)", "Grade": r"^Grade:\s*([A-F])\b"}


def gates_hit(text):
    """The Gates cell: "none", the gates hit ("G4, G5"), or the grader's own words when they name no gate.

    The first line counts every gate it names; a line below it counts only the gates it starts with, since the
    evidence under a hit can mention others. A gate said to be clear ("G1 to G3: none found") is no hit."""
    if re.match(r"[\s>*_-]*none\b", text, re.IGNORECASE):
        return "none"
    left, cleared = CLEARED.subn("", text)
    first, _, rest = left.partition("\n")
    hits = re.findall(r"\bG[1-9]\b", " ".join([first, *LEADING.findall(rest)]))
    return ", ".join(dict.fromkeys(hits)) or ("none" if cleared else text)


def parse(report):
    """The grader's values as written. Missing lines are reported, not guessed.

    The grade file also holds the prompt as sent, whose placeholder lines would match first,
    so only the text after "## Grader report" is read when that heading is there."""
    report = report.split("\n## Grader report", 1)[-1]
    matches = {key: re.search(pattern, report, re.MULTILINE | (re.DOTALL if key == "Gates" else 0))
               for key, pattern in PATTERNS.items()}
    missing = [key for key, m in matches.items() if not m or m.group(1).startswith("C1 ")]
    if missing:
        raise ValueError(f"grade report lacks: {', '.join(missing)}")
    found = {key: m.group(1).strip() for key, m in matches.items()}
    for i in range(1, 8):
        if found[f"C{i}"] not in {"0", "1", "2", "3", "4"}:
            raise ValueError(f"C{i} is {found[f'C{i}']}; the rubric needs a whole number 0 to 4, "
                             "so ask the grader again")
    found["Gates"] = gates_hit(found["Gates"])
    mean = sum(int(found[f"C{i}"]) for i in range(1, 8)) / 7
    if found["Mean"] != f"{mean:.2f}":
        raise ValueError(f"Mean is {found['Mean']}; the scores give {mean:.2f}, so ask the grader again")
    grade = letter(mean, found["Gates"])
    if found["Grade"] != grade:
        raise ValueError(f"Grade is {found['Grade']}; the scores and gates give {grade}, so ask the grader again")
    return found


def letter(mean, gates):
    """The rubric's grade for a mean and a gates cell ("none" or "G4, G1")."""
    hits = set(gates.split(", "))
    if hits & {"G1", "G2", "G3"} or mean < 2:
        return "F"
    if hits & {"G4", "G5"} or mean < 2.5:
        return "D"
    if mean < 3:
        return "C"
    return "B" if mean < 3.5 else "A"
