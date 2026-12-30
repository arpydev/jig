# Review

## Fresh review

Call the Skill tool with `review-change`: the fixed point is the branch base, the spec is the ticket, and the run is `<ticket>`. Give it only those; the plan, the conversation and your own view of the risky parts anchor it. Triage its findings as it says, and show the developer the ones you reject, with your reason. Fix a finding that breaks an acceptance criterion by default, or put a change of the criterion to the developer. Leaving one needs no yes, only its reason in the triage row's Why column.

## Acceptance criteria

`review-change`'s AC-to-proof table covers each acceptance criterion and drafts wording for stale ticket text; check it against anything agreed in the grill. List every wording draft from earlier phases that is still unposted beside it, and ask whether to post each before the PR step: a draft left in chat leaves the ticket describing work the PR doesn't do.

## Checks

Before a fix that needs a module or behaviour the plan didn't list, say so, and record a new decision in the decision log: agreeing to a finding isn't agreeing to how it is fixed. Fix only what the developer agrees to, then run the project's full checks with `python3 ~/.claude/skills/setup-workflow/scripts/checks.py`: it runs the `checks` setting (the variants CI runs rather than the fixers) and records the tree, which git-guard needs before it allows a push. Where the run has a plan diagram, then redraw its proof, as [plan.md](plan.md)'s Diagrams section says: a fix can add a dependency the plan lacks, and it is cheaper to agree it here than after the pull request is open.

A fix that changes how input, errors or resources are handled gets a fresh correctness review of the fix alone before leaving review, and a hostile probe at volume (hundreds of requests, not two): re-breaking a guard shows the fix works, not what it broke, and one such fix let keyless requests hang a server. For a guard or a parser, also run the old and the new code on the same commands and read every decision that changed before committing: in two runs a fix let through what the old code refused. No script can list the commands that matter.

## Triage check

Write the PR body to `<runData>/runs/<ticket>-pr-body.md`, then run `~/.jig/bin/jig triage <ticket>` and put right what it lists: `jig advance` refuses to leave the review until it passes. It adds a `- Leaves` line to that file for each left finding that breaks a criterion; send the file as it then stands, and if the PR is already open, `gh pr edit --body-file` it. Only the developer can type the `override` it names.

The pull request opens after verify, as [verify.md](verify.md) says.
