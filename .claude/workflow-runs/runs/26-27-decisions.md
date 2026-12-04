# 26-27: decisions made without asking

- 2026-12-04 16:35: Added GLOSSARY.md to #26's touches and ship the uncommitted Code index glossary entry from the main checkout on #26's branch. Why: The orchestrating session asked for the entry to ship with the feature
- 2026-12-04 16:35: Ran the two loose issues as run 26-27 with no parent spec. Why: Both issues came from one grill with no spec issue
- 2026-12-04 16:35: Based the run on origin/main (31d106b), not local main, which has three unpushed commits including one to skills/retro/SKILL.md. Why: The PR should carry only this run's work; #27 may need a rebase once local main is pushed
- 2026-12-04 16:58: Developer chose to clear the pre-existing ratchet failure on origin/main with a separate commit on the integration branch: skip JSDoc type lines in the comment counter and tidy test_stage.py's comments. Why: The checks fail on origin/main since e7e1439 and cd4e0f0, so no ticket could merge; #26 adds no breaches
- 2026-12-04 16:58: Keep this run's reports in the session worktree's .claude/workflow-runs/runs/, passed to the driver by absolute path. Why: A worktree hook blocks the Write tool on the main checkout's .claude/
- 2026-12-04 16:58: Developer approved merging #26 once the checks pass. Why: Autonomy level 0
- 2026-12-04 16:58: Fix 1 for #26 commits the ratchet fix on the integration branch, then merges it into #26's branch and reruns the checks. Why: The developer wanted the ratchet fix as its own commit, not folded into #26's squash
- 2026-12-04 17:09: Merged #26 including the @import tag and a deleted prose line in graph.mjs, beyond the developer's listed JSDoc tags. Why: @import lines carry types like the other tags; the prose line was a breach the rule rightly counts
- 2026-12-04 17:10: No draft PR during stage A; open it in stage B. Why: Developer chose to keep everything local until review and grading
- 2026-12-04 17:20: Developer approved merging #27. Why: Autonomy level 0
- 2026-12-04 17:20: Baseline is the last five Connect ticket-delivery runs (CNT-4191, 4187, 4186, 4184, 4287); minutes are active time, leaving out gaps over 30 minutes. Why: Developer accepted: Connect has no full /implement runs, and sessions span days
- 2026-12-04 17:33: Saved the raw review in this session's worktree (.claude/worktrees/wizardly-rubin-5061c1/.claude/workflow-runs/runs/26-27-review.md). Why: A worktree hook blocks the Write tool on the main checkout's .claude/; it is copied in with the run records at step 8
- 2026-12-04 17:34: Review triage: fix C1-C9, C11, C12, C14 and the standards tidy-ups; reject C10, C15, C16, the test_stage split, EXTRACTORS, scope items and naming. Why: Developer approved the triage list; C2 documented as a limit, C11 re-records the baseline with subagent tokens
