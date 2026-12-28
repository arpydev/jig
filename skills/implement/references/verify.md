# Verify

The goal is evidence per acceptance criterion from the running system, plus an honest list of what wasn't tested. Read the project's verify skill (`python3 ~/.claude/skills/setup-workflow/scripts/settings.py get verifySkill`) first: it says where each feature is reached and its quirks.

Verify in the developer's own environment. A deploy anywhere else belongs to the deploy phase and its `gate outward`.

If a check needs a browser and the session has no browser pane, say so before verifying: the developer can start a session that has one, and no script can tell which tools a session holds.

Put steps the developer must follow in chat, not only in a run file: the app opens only files in the session's folders, so a sheet under the run data can be unreadable to them (runs 172 and 83). No script can tell what their app can open.

Run every check you can yourself before asking the developer for one: replay real transcript or event rows with the text swapped, and start real headless sessions. Ask them only for what needs their own keystroke or eyes, once, at the end: in run 178 they typed checks over three rounds that a replay would mostly have done. No script can tell which checks a machine can stand in for.

## Scenarios

- Cover each acceptance criterion, its negative path (flag off, opt-out, missing data) and multiples (several items, several matches).
- Probe each refusal from every place and caller that can reach it, not only the one the criterion names (main checkout, another worktree, the previous owner, a session that stays on, an override flag). Review found refusals open from an unprobed place in runs 54 and 86.
- Build each input the way real ones arrive.
- For code that reads another tool's files, run it over real ones and check each row type against what it produced: hand-written rows pass their own tests (runs 91, 189). No script can tell which files a change reads.
- When a change replaces a rule's implementation (a guard, a parser), run old and new on the same hostile input (unusual or broken JSON, bad bytes, odd paths, empty environment variables) before deleting the old: friendly cases pass while the new one allows what the old refused (141).
- A path the developer's environment can't reach (an event from another system, say) is invoked directly and reported as not tested by its real route.

## Proving results

- Prove results from stored data, not the UI: query the store and show the rows. A success message shows only that the request returned.
- Before trusting zero results from a log search, prove the filter matches a known event. A filter that matches nothing proves nothing.
- Check dates by arithmetic (created + N days), not by eye.

## Accessibility

For a UI change, check [plan.md](plan.md)'s accessibility checks on the running page, since jsdom misses layout and real focus:

- Tab through the changed view: the order makes sense, focus is visible, focus lands right on open and returns on close.
- Run axe-core on the changed region in the page: add `https://cdn.jsdelivr.net/npm/axe-core@4.14.1/axe.min.js` as a script, then `await axe.run(<region selector>)`. Report each violation with its rule, impact and element; fix serious and critical ones before review. If the page's CSP blocks the script, say so under Not tested.

## Report

Write the evidence to `<runData>/runs/<ticket>-verify.md` from this template, and report it in chat as a checkpoint report (implement's "Checkpoint report") with the file attached. The review's brief is built from "Not tested", so keep that heading. Ask before removing data from a shared store.

```markdown
# <ticket> verify

## Scenarios

| Submitted | ID | Expected | Happened |
|---|---|---|---|
| <what> | <id> | <result> | <result> |

## Not tested

- <each criterion or path you couldn't exercise>: <how it is covered instead (a unit test, or not at all)>

## Data left behind

- <what you added, and where>
```
