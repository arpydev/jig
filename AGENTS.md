# Using Jig in Codex

Read and follow `CLAUDE.md` before starting work, including its public repository rules.

Use Jig for work in this checkout. When a Jig skill is available in Codex, invoke it directly. Otherwise read and follow `skills/<name>/SKILL.md` for core skills and `.claude/skills/<name>/SKILL.md` for project skills. Resolve nested skill calls the same way.

- For one ticket or a standalone implementation request, use `implement`. For a multi-ticket spec, use `implement-spec`.
- For other tasks, match the request against the skill descriptions with `rg '^description:' skills/*/SKILL.md .claude/skills/*/SKILL.md` and follow the matching skill.
- Before exploring code or planning tests, read the relevant feature row in `.claude/skills/verify-jig/SKILL.md`.

Run Jig scripts from the checkout, mapping `~/.claude/skills/` to `skills/` for core skills. Use `python3 skills/setup-workflow/scripts/settings.py` from the repo root to resolve workflow settings and phase steps. Run the command returned by `get checks` before marking a change verified.

Honor Jig checkpoints. Do not assume Claude Code hooks ran in Codex. If a required check depends on unavailable tooling, report the gap and leave that check unverified.
