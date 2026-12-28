# Effort

How much of the workflow a ticket gets. Read `<runData>/effort.md` first, if it exists: what similar work needed before beats the table, except that work marked "Always" stays full. Between two levels, take the higher.

| Effort | Fits | Example |
|---|---|---|
| low | A small change with one obvious way to do it, such as skill wording, docs, styling or a test fix | One new rule in a skill |
| medium | A feature or fix with its design settled, in one area, easy to undo | A new page that only reads data |
| full | An open design decision, several areas, saved data, or a deploy or release step. Always: a guard, approval, security or merge rule, a skill's wording included | Changing when a merge needs a yes |

File count is only a hint.

## Low and medium

One session, with no run: no stages, handoffs, diagrams, grade or retro, and no run stats. The project's own rules still apply: at each step below, run `python3 ~/.claude/skills/setup-workflow/scripts/settings.py steps <phase>` for the matching phase (plan, build, deploy, verify, review) and follow what it prints.

1. **Plan.** Show the effort and its reason. Low: one or two lines. Medium: one row per change, the test for each acceptance criterion, and what must not change. Ask the developer to type `adhoc` as their go-ahead: it approves the effort and the plan, and lets this session edit without a run. Wait for it. If they typed it before seeing this plan, wait for a plain yes instead. Only they can type it, so never put it in a brief.
2. **Build** in a new worktree, test-first where there is behaviour to test, running only the narrow tests.
3. **Prove** each acceptance criterion by a test or by using the feature. For a UI change, open it at narrow and wide sizes in both themes. With no browser, give the developer the command to open it and wait for their answer. Do this before the pull request.
4. **Review.** Low: read your own diff against the plan. Medium: one fresh subagent reviews the diff for correctness and against the acceptance criteria. Fix the real problems, and tell the developer which you left and why.
5. **Check.** After the last fix, commit on the branch (the go-ahead covers local commits, and the checks fail on a new file left out of the commit). Then run the project's full checks once, with `python3 ~/.claude/skills/setup-workflow/scripts/checks.py`.
6. **Report** what passed and what wasn't tested, then ask before pushing and opening the pull request.

When the work outgrows its level, stop, say why, and ask to move up. On a yes to full, commit, then start the full workflow at its grill with the plan as input.

## Tuning

Once a ticket's pull request is open, or the ticket is dropped, add a row (a full run adds it in its retro) to `<runData>/effort.md`: `| Date | Ticket | Sort of work | Effort | Minutes | Missed or wasted |`. Minutes run from the yes to the plan until the pull request opened. Write "nothing" when the level missed and wasted nothing.

- A miss the next level up would have caught: propose moving that sort of work up.
- Three rows in a row of the same sort with nothing missed: propose moving it down.

The developer approves each change to the table above.
