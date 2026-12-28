# Review

## Fresh review

Call the Skill tool with `review-change`: the fixed point is the branch base, the spec is the ticket, and the run is `<ticket>`. Give it only those; the plan, the conversation and your own view of the risky parts anchor it. Triage its findings as it says, and show the developer the ones you reject, with your reason. Fix a finding that breaks an acceptance criterion by default, or put a change of the criterion to the developer. Leaving one needs no yes, only its reason in the triage row's Why column.

## Acceptance criteria

`review-change`'s AC-to-proof table covers each acceptance criterion and drafts wording for stale ticket text; check it against anything agreed in the grill. List every wording draft from earlier phases that is still unposted beside it, and ask whether to post each before the PR step: a draft left in chat leaves the ticket describing work the PR doesn't do.

## Checks

Before a fix that needs a module or behaviour the plan didn't list, say so, and record a new decision in the decision log: agreeing to a finding isn't agreeing to how it is fixed. Fix only what the developer agrees to, then run the project's full checks with `python3 ~/.claude/skills/setup-workflow/scripts/checks.py`: it runs the `checks` setting (the variants CI runs rather than the fixers) and records the tree, which git-guard needs before it allows a push.

After the fixes, prove again, as [verify.md](verify.md) says, each criterion they touch: passing checks miss what only a real run shows, and no command records which commit verify proved.

A fix that changes how input, errors or resources are handled gets a fresh correctness review of the fix alone before the PR, and a hostile probe at volume (hundreds of requests, not two): re-breaking a guard shows the fix works, not what it broke, and one such fix let keyless requests hang a server.

## Before the PR

- **Triage check**: write the PR body to `<runData>/runs/<ticket>-pr-body.md`, then run `~/.jig/bin/jig triage <ticket>` and put right what it lists. It adds a `- Leaves` line to that file for each left finding that breaks a criterion; send the file as it then stands, and if the PR is already open, `gh pr edit --body-file` it. Only the developer can type the `override` it names.
- **PR that won't bind**: when `bind_pr` refuses, read CI once with `gh pr view` and tell the developer nothing is watching it; a retry has not helped yet.
- **Local-only changes**: list any in the working tree (personal endpoints, local config) and keep them out of what is committed.
- **Stacked branch**: once the base PR's checks are green and it merges, rebase with `git rebase --onto <main> <base> <branch>`. State the command.
- **PR description**: the commit's verb bullets only, no headings, diagrams or "Generated with Claude" line. Add one bullet per known limit or test left out on purpose only when a reviewer would otherwise report it as missing. Leave `<runData>/runs/<ticket>-pr.md` out of the body.
