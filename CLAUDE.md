# CLAUDE.md

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues on arpydev/jig, with blockers as native issue dependencies. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/decisions.md`. See `docs/agents/domain.md`.

## Upgrading an installation

To upgrade an installed Jig from v1.9.0, follow the walkthrough in `docs/guide.md#upgrade-from-v190`.

## Coding standards

Before writing or reviewing code, read `CODING_STANDARDS.md`.

## Public repository

Jig is public. Never name the developer's workplace, its projects, systems or ticket keys in files, run records, commits, branch names, issues or PRs here; say "the work project". The outbound guard's public-push check denies pushes and GitHub writes that add a word from a pack's denylist.
