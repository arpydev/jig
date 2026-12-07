# 35: decisions made without asking

- 2026-12-07 09:02: Ran #35 as a one-ticket loose run (no parent spec); touches mapped to skills/retro and tests. Why: #35 has no child tickets; its Likely to touch lists files in those folders
- 2026-12-07 09:03: No diagram for #35. Why: No diagram kind covers Python; developer chose to go without one
- 2026-12-07 09:03: Implementer runs as the work pack's lean worker and reads tdd's SKILL.md directly instead of calling the Skill tool. Why: agent-guard hook blocks general-purpose because the orchestrating session's cwd is a work-pack repository worktree
- 2026-12-07 09:37: Triage: fix C1-C5, the always-passing assertion, stale tokens_of docstring, duplicated token copy, SKILL.md sprawl; reject cache_write rename, flags/token_flags merge, dataclass, chart constants, brittle step test, test split, lookups.py change. Why: Fixed items are confirmed bugs or documented-standard breaches (codebase-design one place per fact, writing-for-agents); rejected ones are judgement calls the repo's style doesn't ask for or outside the ticket
