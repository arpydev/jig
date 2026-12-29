# Verify

The goal is evidence per acceptance criterion from the running system, plus an honest list of what wasn't tested. Read the project's verify skill (`python3 ~/.claude/skills/setup-workflow/scripts/settings.py get verifySkill`) first: it says where each feature is reached and its quirks.

Verify in the developer's own environment. A deploy anywhere else belongs to the deploy phase and its `gate outward`.

If a check needs a browser and the session has no browser pane, say so before verifying: the developer can start a session that has one, and no script can tell which tools a session holds.

Put steps the developer must follow in chat, not only in a run file: the app opens only files in the session's folders, so a sheet under the run data can be unreadable to them. No script can tell what their app can open.

Run every check you can yourself before asking the developer for one: replay real transcript or event rows with the text swapped, and start real headless sessions. Ask them only for what needs their own keystroke or eyes, once, at the end. No script can tell which checks a machine can stand in for.

## Scenarios

- Cover each acceptance criterion, its negative path (flag off, opt-out, missing data) and multiples (several items, several matches).
- Probe each refusal from every place and caller that can reach it, not only the one the criterion names (main checkout, another worktree, the previous owner, a session that stays on, an override flag).
- Probe each moment a behaviour should happen at too, not only the one the test names (a phase change within one session, a finish after a merge or a rebase). A criterion proven at one moment can break at another, and no script can tell which moments a criterion covers.
- A change that gates or refuses is also attacked for a false pass (a new item, another kind's file, a subfolder, a moved base, work on the base branch), each as a run: confirming the planned cases misses them.
- Build each input the way real ones arrive.
- For code that reads another tool's files, run it over real ones and check each row type against what it produced: hand-written rows pass their own tests. No script can tell which files a change reads.
- When a change replaces a rule's implementation (a guard, a parser), run old and new on the same hostile input (unusual or broken JSON, bad bytes, odd paths, empty environment variables) before deleting the old: friendly cases pass while the new one allows what the old refused.
- A path the developer's environment can't reach (an event from another system, say) is invoked directly and reported as not tested by its real route.

## A bug found here

Fix it in this session: the review has already run, so a fresh agent reviews the fix alone. Run the full checks again (`python3 ~/.claude/skills/setup-workflow/scripts/checks.py`), then prove again each criterion the fix touches.

## Proving results

- Prove results from stored data, not the UI: query the store and show the rows. A success message shows only that the request returned.
- Before trusting zero results from a log search, prove the filter matches a known event. A filter that matches nothing proves nothing.
- Check dates by arithmetic (created + N days), not by eye.

## Accessibility

For a UI change, check [plan.md](plan.md)'s accessibility checks on the running page, since jsdom misses layout and real focus:

- Tab through the changed view: the order makes sense, focus is visible, focus lands right on open and returns on close.
- Run axe-core on the changed region in the page: add `https://cdn.jsdelivr.net/npm/axe-core@4.14.1/axe.min.js` as a script, then `await axe.run(<region selector>)`. Report each violation with its rule, impact and element; fix serious and critical ones before the PR. If the page's CSP blocks the script, say so under Not tested.

## Report

Write the evidence to `<runData>/runs/<ticket>-verify.md` from this template, and report it in chat as a checkpoint report (implement's "Checkpoint report") with the file attached. The retro's brief is built from "Not tested", so keep that heading. Ask before removing data from a shared store.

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

## The pull request

Once the developer accepts the report, with the work committed:

1. Run `~/.jig/bin/jig advance <ticket> retro`. It saves the commit verify proved, then is refused for want of a pull request, which is expected. The guard refuses `gh pr create` until that commit is saved.
2. Ask to push and open the pull request (`gate outward`), sending `<runData>/runs/<ticket>-pr-body.md` as the body.
3. When it is open and the developer says to start the retro, run `~/.jig/bin/jig advance <ticket> retro --approved`.

Code changed since that commit is refused by file name, at both the pull request and the retro (`docs/` and READMEs pass): run `~/.jig/bin/jig advance <ticket> verify` and prove it again.

- **PR that won't bind**: when `bind_pr` refuses, read CI once with `gh pr view` and tell the developer nothing is watching it; a retry has not helped yet.
- **Local-only changes**: list any in the working tree (personal endpoints, local config) and keep them out of what is committed.
- **Stacked branch**: once the base PR's checks are green and it merges, rebase with `git rebase --onto <main> <base> <branch>`. State the command.
- **PR description**: the commit's verb bullets only, no headings, diagrams or "Generated with Claude" line. Add one bullet per known limit or test left out on purpose only when a reviewer would otherwise report it as missing. Leave `<runData>/runs/<ticket>-pr.md` out of the body.
