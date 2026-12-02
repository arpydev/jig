# Review

## Fresh review

Call the Skill tool with `review-change`: the fixed point is the branch base, the spec is the ticket, and the run is `<ticket>`. Give it only those; the plan, the conversation and your own view of the risky parts anchor it. Triage its findings as it says, and show the developer the ones you reject, with your reason.

## Acceptance criteria

Re-read the whole ticket, and anything agreed in the grill. For each acceptance criterion, name what implements it and what proves it (verify evidence or a test). Draft new wording for any ticket sentence the build no longer matches.

## Checks

Fix only what the developer agrees to, then run the project's full checks (`settings.py get checks`), the variants CI runs rather than the fixers.

## Before the PR

- **Local-only changes**: list any in the working tree (personal endpoints, local config) and keep them out of what is committed.
- **Stacked branch**: once the base PR's checks are green and it merges, rebase with `git rebase --onto <main> <base> <branch>`. State the command.
- **PR description**: known limits (time zones, size caps) and tests left out on purpose, each with its reason, or reviewers report them as missing. When `<runData>/runs/<ticket>-pr.md` exists, put it in the body.
