# Review

## Fresh review

Call the Skill tool with `review-change`: the fixed point is the branch base, the spec is the ticket, and the run is `<ticket>`. Give it only those; the plan, the conversation and your own view of the risky parts anchor it. Triage its findings as it says, and show the developer the ones you reject, with your reason.

## Acceptance criteria

Re-read the whole ticket, and anything agreed in the grill. For each acceptance criterion, name what implements it and what proves it (verify evidence or a test). Draft new wording for any ticket sentence the build no longer matches, and list every wording draft from earlier phases that is still unposted. Ask whether to post each before the PR step: a draft left in chat leaves the ticket describing work the PR doesn't do.

## Checks

Fix only what the developer agrees to, then run the project's full checks (`python3 ~/.claude/skills/setup-workflow/scripts/settings.py get checks`), the variants CI runs rather than the fixers.

## Before the PR

- **Local-only changes**: list any in the working tree (personal endpoints, local config) and keep them out of what is committed.
- **Stacked branch**: once the base PR's checks are green and it merges, rebase with `git rebase --onto <main> <base> <branch>`. State the command.
- **PR description**: the commit's verb bullets only, no headings, diagrams or "Generated with Claude" line. Add one bullet per known limit or test left out on purpose only when a reviewer would otherwise report it as missing. Leave `<runData>/runs/<ticket>-pr.md` out of the body.
