# Using Jig in Codex

Read and follow `CLAUDE.md` before starting work, including its public repository rules.

Use Jig for work in this checkout. When a Jig skill is available in Codex, invoke it directly. Otherwise read and follow `skills/<name>/SKILL.md` for core skills and `.claude/skills/<name>/SKILL.md` for project skills. Resolve nested skill calls the same way.

- For one ticket or a standalone implementation request, use `implement`. For a multi-ticket spec, use `implement-spec`.
- For other tasks, match the request against the skill descriptions with `rg '^description:' skills/*/SKILL.md .claude/skills/*/SKILL.md` and follow the matching skill.
- Before exploring code or planning tests, read the relevant feature row in `.claude/skills/verify-jig/SKILL.md`.
- Before writing or reviewing code, read `CODING_STANDARDS.md`.

Run Jig scripts from the checkout, mapping `~/.claude/skills/` to `skills/` for core skills. Use `python3 skills/setup-workflow/scripts/settings.py` from the repo root to resolve workflow settings and phase steps. Run the command returned by `get checks` before marking a change verified.

In Codex, run `stage.py` with `--session "$CODEX_THREAD_ID"` until #66 settles session ids, and `jig` (`~/.jig/bin/jig`) with `JIG_SESSION_ID="$CODEX_THREAD_ID"` and `JIG_SKILLS=<Jig checkout>/skills`, so it runs that checkout's helper scripts. A run records its owner host, branch and worktree. At each stage end, commit the work, then name the next host with `jig advance ... --to claude|codex`. Review, the PR and the merge go to Claude: a Codex-owned run builds, then hands over at review (#68).

Honor Jig checkpoints. Do not assume Claude Code hooks ran in Codex. If a required check depends on unavailable tooling, report the gap and leave that check unverified.
