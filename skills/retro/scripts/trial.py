#!/usr/bin/env python3
"""The code index trial's table, which lookups.py --record and --checked keep.

record appends the run's row to <runData>/code-index.md, the code index trial's table, unless
the run already has one (baseline marks a run from before the code index), then reports
"code index check due" once 10 runs have used the index since the last check or a month has
passed, and "code index trial ended: decide keep, expand or remove" once the trial is over.
checked sets the table's last check to today and the number of rows it had, after the developer
has seen the table; the 10 runs are counted from the rows added after it.

When the trial ends, delete this file and its call sites in lookups.py's main.
"""

import os
import re
import sys
from calendar import monthrange
from datetime import date

# why: the code index trial's dates; remove after the trial decision
FIRST_CHECK_DUE = date(2027, 1, 4)
TRIAL_ENDS = date(2027, 6, 4)
CHECK_EVERY_RUNS = 10
TABLE = "code-index.md"
COLUMNS = ("code index queries", "exploration calls", "characters returned", "tokens", "minutes")
TABLE_HEAD = ("# Code index trial\n\nLast check: none\n\n"
              "| Run | Date | Code index queries | Exploration calls | Characters returned | Tokens | Minutes |\n"
              "|---|---|---|---|---|---|---|\n")


def table_rows(text):
    rows = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == len(COLUMNS) + 2 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[1]):
            rows.append({"run": cells[0], "queries": int(cells[2] or 0)})
    return rows


def last_check(text):
    """The last check's date and the number of rows the table had then, or (None, 0) before any check."""
    match = re.search(r"^Last check: (\d{4}-\d{2}-\d{2}) after (\d+) rows$", text, re.MULTILINE)
    if not match:
        return None, 0
    return date.fromisoformat(match.group(1)), int(match.group(2))


def month_after(day):
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def trial_status(text, today):
    if today >= TRIAL_ENDS:
        return "code index trial ended: decide keep, expand or remove"
    checked_on, rows_then = last_check(text)
    since = [r for r in table_rows(text)[rows_then:] if r["queries"] > 0]
    due_by = FIRST_CHECK_DUE if checked_on is None else month_after(checked_on)
    return "code index check due" if len(since) >= CHECK_EVERY_RUNS or today >= due_by else ""


def read_table(run_data):
    path = os.path.join(run_data, TABLE)
    if not os.path.isfile(path):
        return path, TABLE_HEAD
    with open(path, encoding="utf-8") as handle:
        return path, handle.read()


def record(run_data, run, cost, baseline=False, today=None):
    """Add the run's row; cost() returns the run's cost and is called only when a new row is needed."""
    run = run.strip()
    if "|" in run:
        sys.exit(f"A run name can't contain '|': {run}")
    name = f"{run} (baseline)" if baseline else run
    path, text = read_table(run_data)
    if any(r["run"] == name for r in table_rows(text)):
        message = f"{name}: already recorded in {path}"
    else:
        spent = cost()
        row = f"| {name} | {spent['date']} | " + " | ".join(str(spent[c]) for c in COLUMNS) + " |\n"
        text = text if text.endswith("\n") else text + "\n"
        text += row
        os.makedirs(run_data, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        message = f"recorded in {path}: {row.strip()}"
    status = trial_status(text, today or date.today())
    return message + (f"\n{status}: see {path}" if status else "")


def checked(run_data, today=None):
    path, text = read_table(run_data)
    day = f"{(today or date.today()).isoformat()} after {len(table_rows(text))} rows"
    if re.search(r"^Last check: ", text, re.MULTILINE):
        text = re.sub(r"^Last check: .*$", f"Last check: {day}", text, count=1, flags=re.MULTILINE)
    else:
        text = f"Last check: {day}\n\n" + text
    os.makedirs(run_data, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return f"last check set to {day} in {path}"
