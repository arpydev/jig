#!/usr/bin/env python3
"""Which guard rules has the developer overridden, and which are overridden often enough to change or cut?

report reads the overrides log the core's hooks/override.py writes (~/.jig/runs/overrides.jsonl, or
JIG_OVERRIDES_LOG) and prints one line per guard and rule: how many uses, the last date and the latest
reasons. A rule with 3 or more uses is marked "change or cut": a rule the developer keeps lifting is
evidence the rule or its script is wrong. --since YYYY-MM-DD counts only uses on or after that date.
--check answers as a pack check instead (scripts/pack_check.py): it reads a request on stdin, and needs
the developer when a rule is marked. A log it can't read is an error there, never a pass.

Usage: python3 -I overrides.py report [--check] [--since YYYY-MM-DD]
"""

import json
import os
import sys
from collections import defaultdict

CORE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
sys.path[:0] = [os.path.join(CORE, "hooks"), os.path.join(CORE, "scripts")]
import override  # noqa: E402
import pack_check  # noqa: E402

CHANGE_OR_CUT_AT = 3


def grouped(entries, since=None):
    groups = defaultdict(list)
    for e in entries:
        if since and (e.get("date") or "") < since:
            continue
        groups[(e.get("guard") or "?", e.get("rule") or "?")].append(e)
    return groups


def described(guard, rule, uses):
    last = max((u.get("date") or "")[:10] for u in uses)
    latest = list(dict.fromkeys(u.get("reason") or "(none)" for u in reversed(uses)))
    reasons = "; ".join(latest[:3])
    flag = "  CHANGE OR CUT" if len(uses) >= CHANGE_OR_CUT_AT else ""
    return f"{guard}: {rule}: {len(uses)} use(s), last {last}{flag}. Reasons: {reasons}"


def report(entries, since=None):
    groups = grouped(entries, since)
    if not groups:
        return "No overrides logged."
    most_used = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    return "\n".join(described(guard, rule, uses) for (guard, rule), uses in most_used)


def logged():
    path = override.log_path()
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def review(entries, since=None):
    marked = [described(guard, rule, uses) for (guard, rule), uses in sorted(grouped(entries, since).items())
              if len(uses) >= CHANGE_OR_CUT_AT]
    if not marked:
        return pack_check.passed("No guard rule to change or cut")
    rules = "rule" if len(marked) == 1 else "rules"
    return pack_check.needs_developer(f"{len(marked)} guard {rules} to change or cut", *marked)


def main(argv):
    if not argv or argv[0] != "report":
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    since = argv[argv.index("--since") + 1] if "--since" in argv[1:-1] else None
    if "--check" in argv:
        return pack_check.answer(lambda request: review(logged(), since))
    print(report(override.entries(), since))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
