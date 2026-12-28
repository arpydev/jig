# Build

## Branch

Cut the branch from the plan's base in a new worktree: `git worktree add <path> -b <branch> --no-track <base>`, then work there. Never switch the main checkout; it rests at the default branch. If the session already runs in its own worktree, `git switch -c <branch> --no-track <base>` there is fine. Without `--no-track` the base becomes the upstream, so tools show the branch out of sync and a stray push can land on the base. If a branch already tracks its base, run `git branch --unset-upstream`.
## Layers

Build one layer at a time, in the order the plan lists (for example domain, then infrastructure, then interface). Call the Skill tool with `tdd` where possible, at the seams the plan agreed.

Run typechecking regularly, single test files regularly, and the full test suite once at the end. The project's checks are `python3 ~/.claude/skills/setup-workflow/scripts/settings.py get checks`. Report a check as passing from its own exit status: filtered output can hide a failure (runs 81, 189). No hook can tell what a chat report claims.

After each layer, run its checks, fix what breaks and report what changed as a checkpoint report (implement's "Checkpoint report"). If an existing test breaks because of the change (a module-load mock, say), fix it minimally and say so. Then run `python3 ~/.claude/skills/grade-run/scripts/ledger.py gate layer`: `wait` stops for the developer, `go` carries on to the next layer and reports after it. Save each finished layer with `python3 ~/.claude/skills/implement/scripts/stage.py done <ticket> "<layer, and the commands that passed>"`: the next stage's brief lists them.

After each layer, extract the real graph and run the plan/proof compare, so a drift from the plan diagram is one layer old. Once the last layer's tests pass, draw the proof diagram as [plan.md](plan.md)'s Diagrams section says.

## Tests

Every new test catches something real, and a break table covers at most 10 breaks a ticket: follow [implement-spec's tests.md](../../implement-spec/references/tests.md). For a UI change that includes the plan's accessibility tests.
