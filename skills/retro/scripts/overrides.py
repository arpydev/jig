#!/usr/bin/env python3
"""Which guard rules has the developer overridden, and which are overridden often enough to change or cut?

report reads the overrides log the core's hooks/override.py writes (~/.jig/runs/overrides.jsonl, or
JIG_OVERRIDES_LOG) and prints one line per guard and rule: how many uses, the last date and the latest
reasons. A rule with 3 or more uses is marked "change or cut": a rule the developer keeps lifting is
evidence the rule or its script is wrong. --since YYYY-MM-DD counts only uses on or after that date.

Usage: python3 -I overrides.py report [--since YYYY-MM-DD]
"""

import os
import sys
from collections import defaultdict

CORE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
sys.path.insert(0, os.path.join(CORE, "hooks"))
import override  # noqa: E402

CHANGE_OR_CUT_AT = 3


def grouped(entries, since=None):
    groups = defaultdict(list)
    for e in entries:
        if since and (e.get("date") or "") < since:
            continue
        groups[(e.get("guard") or "?", e.get("rule") or "?")].append(e)
    return groups


def report(entries, since=None):
    groups = grouped(entries, since)
    if not groups:
        return "No overrides logged."
    lines = []
    for (guard, rule), uses in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        last = max((u.get("date") or "")[:10] for u in uses)
        latest = list(dict.fromkeys(u.get("reason") or "(none)" for u in reversed(uses)))
        reasons = "; ".join(latest[:3])
        flag = "  CHANGE OR CUT" if len(uses) >= CHANGE_OR_CUT_AT else ""
        lines.append(f"{guard}: {rule}: {len(uses)} use(s), last {last}{flag}. Reasons: {reasons}")
    return "\n".join(lines)


def main(argv):
    if not argv or argv[0] != "report":
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    since = argv[argv.index("--since") + 1] if "--since" in argv[1:-1] else None
    print(report(override.entries(), since))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
