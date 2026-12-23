"""A run's tickets file: read(path) gives its tickets, check(path, root) adds warnings. Both raise ValueError
on a file that isn't ready. The format is in drive.py's help."""
import json
import os

MOST_CRITERIA = 6
SHARED_FOLDERS = ("tests", "docs")
INDEX_FILES = ("README.md", "GLOSSARY.md")


def load(path):
    with open(path) as f:
        try:
            raw = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"{path} is not valid JSON: {e}") from e
    if not isinstance(raw, list) or not raw:
        raise ValueError("a tickets file is a non-empty JSON list")
    return raw


def read(path):
    """The tickets by id, as a run keeps them."""
    return tickets_in(load(path))


def tickets_in(raw):
    problems, tickets = [], {}
    for t in raw:
        tid = str(t.get("id", "")).strip()
        problem = problem_with(t, tid, tickets)
        if problem:
            problems.append(problem)
            continue
        tickets[tid] = {"title": t["title"], "blockedBy": [str(b) for b in t.get("blockedBy", [])],
                        "touches": [os.path.normpath(p) for p in t.get("touches", [])]}
    for tid, t in tickets.items():
        problems += [f"ticket {tid} is blocked by unknown ticket {b}" for b in t["blockedBy"] if b not in tickets]
    problems = problems or cycles(tickets)
    if problems:
        raise ValueError("tickets file not ready:\n- " + "\n- ".join(dict.fromkeys(problems)))
    return tickets


def problem_with(t, tid, earlier):
    if not tid or not str(t.get("title", "")).strip():
        return f"every ticket needs an id and a title: {t}"
    if tid in earlier:
        return f"ticket {tid} is listed twice"
    count = t.get("criteria", 0)
    if type(count) is not int or count < 0:
        return f"ticket {tid}'s criteria must be a whole number: how many the ticket lists"
    return None


def cycles(tickets):
    found, seen, done = [], set(), set()

    def visit(tid, path):
        if tid in done:
            return
        if tid in seen:
            found.append(f"blocking cycle: {' -> '.join(path + [tid])}")
            return
        seen.add(tid)
        for b in tickets[tid]["blockedBy"]:
            visit(b, path + [tid])
        done.add(tid)
    for tid in tickets:
        visit(tid, [])
    return found


def check(path, root):
    """(the tickets by id, warnings about them), with touches looked up under root."""
    raw = load(path)
    tickets = tickets_in(raw)
    out = [f"ticket {t['id']} has {t['criteria']} acceptance criteria, more than {MOST_CRITERIA}: "
           f"consider splitting it" for t in raw if t.get("criteria", 0) > MOST_CRITERIA]
    for tid, t in tickets.items():
        if not t["touches"]:
            out.append(f"ticket {tid} has no touches, so it runs alone: map its areas to folders")
        out += [f"ticket {tid} touches {p}, which isn't a path in the repository: map the area to a folder"
                for p in t["touches"] if not os.path.exists(os.path.join(root, p))]
        out += [f"ticket {tid} touches the whole {p} folder, so it runs after every other ticket that does: "
                f"list the specific files instead" for p in t["touches"] if p in SHARED_FOLDERS]
        out += [f"ticket {tid} touches {p}, a shared index file: it doesn't hold tickets apart, and a conflict "
                f"there goes to a merger" for p in t["touches"] if p in INDEX_FILES]
    return tickets, out
