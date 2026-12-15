# Verify

The goal is evidence per acceptance criterion from the running system, plus an honest list of what wasn't tested. Read the project's verify skill (`python3 ~/.claude/skills/setup-workflow/scripts/settings.py get verifySkill`) first: it says where each feature is reached and its quirks.

Verify in the developer's own environment. A deploy anywhere else belongs to the deploy phase and its `gate outward`.

## Scenarios

- Cover each acceptance criterion, its negative path (flag off, opt-out, missing data) and multiples (several items, several matches).
- Build each input the way real ones arrive.
- A path the developer's environment can't reach (an event from another system, say) is invoked directly and reported as not tested by its real route.

## Proving results

- Prove results from stored data, not the UI: query the store and show the rows. A success message shows only that the request returned.
- Before trusting zero results from a log search, prove the filter matches a known event. A filter that matches nothing proves nothing.
- Check dates by arithmetic (created + N days), not by eye.

## Report

- A table per scenario: what was submitted, its ID, what was expected, what happened.
- **Not tested**: each acceptance criterion or path you couldn't exercise, and how it is covered instead (a unit test, or not at all).
- **Data left behind**: what you added and where. Ask before removing data from a shared store.
