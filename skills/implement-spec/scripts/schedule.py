"""Which tickets of a run can start: decided from the tickets and the implementer limit alone.

Every function takes the run state's `tickets` (id to ticket, in the order they were listed) and
changes nothing. drive.py holds the run lock around a decision and the work that follows it.

A ticket is eligible when it is pending, every blocker is merged, and its paths overlap no active
ticket and no eligible one listed before it. A PASS waiting for approval keeps its paths but holds
no implementer.
"""
import os

INDEX_FILES = ("README.md", "GLOSSARY.md")
ACTIVE = ("running", "issues", "pass", "conflict")
WORKING = ("running", "issues", "conflict")


def to_start(tickets, implementers):
    """The tickets to start now, as many as there are free implementers."""
    return _eligible(tickets)[:_free_slots(tickets, implementers)]


def refusal(tickets, tid, implementers):
    """Why ticket tid can't start now, or None. Any eligible ticket may take a free slot."""
    if tickets[tid]["status"] != "pending":
        return f"ticket {tid} is {tickets[tid]['status']}, not pending"
    if not _free_slots(tickets, implementers):
        return f"ticket {tid} can't start yet: implementer limit reached"
    if tid not in _eligible(tickets):
        return f"ticket {tid} can't start yet: a blocker isn't merged or its areas overlap a running ticket"
    return None


def stuck(tickets):
    """The pending tickets waiting, directly or not, behind a blocked one."""
    out, changed = set(), True
    while changed:
        changed = False
        for tid, t in tickets.items():
            if tid not in out and t["status"] == "pending" and any(
                    tickets[b]["status"] == "blocked" or b in out for b in t["blockedBy"]):
                out.add(tid)
                changed = True
    return out


def stage_a_over(tickets):
    """Every ticket is merged, blocked, or waiting behind a blocked ticket."""
    behind = stuck(tickets)
    return all(t["status"] in ("merged", "blocked") or tid in behind for tid, t in tickets.items())


def _overlaps(a, b):
    if not a["touches"] or not b["touches"]:
        return True
    return any(p == q or p.startswith(q + os.sep) or q.startswith(p + os.sep)
               for p in a["touches"] if p not in INDEX_FILES for q in b["touches"] if q not in INDEX_FILES)


def _free_slots(tickets, implementers):
    return max(0, implementers - sum(t["status"] in WORKING for t in tickets.values()))


def _eligible(tickets):
    taken = [t for t in tickets.values() if t["status"] in ACTIVE]
    chosen = []
    for tid, t in tickets.items():
        if t["status"] != "pending" or any(tickets[b]["status"] != "merged" for b in t["blockedBy"]):
            continue
        if any(_overlaps(t, other) for other in taken):
            continue
        taken.append(t)
        chosen.append(tid)
    return chosen
