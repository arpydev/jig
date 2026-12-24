---
name: verify-jig
description: How to check that each feature of this project works, with a feature map of where its code and tests are. Read it before exploring the code, when testing a change, or when planning which tests cover an area.
---

# verify-jig

Read the feature's row before exploring. If a run had to explore or found a row wrong, the retro fixes the row.

## Feature map

| Feature | Code | Tests | How to check |
|---|---|---|---|
| implement-spec driver | `skills/implement-spec/scripts/drive.py`, `ticket_file.py` and `red_command.py` (which red runs count) beside it | `tests/test_drive.py`, `tests/test_ticket_file.py`, `tests/test_red_command.py` | `(cd tests && python3 -m unittest test_drive test_ticket_file test_red_command)` |
| Break harness | `skills/implement-spec/scripts/mutate.py` | `tests/test_mutate.py` | `(cd tests && python3 -m unittest test_mutate)` |
| Ticket scheduling | `src/schedule/mod.rs` | `cargo test schedule`, `tests/test_claim.py` and `tests/test_handover.py`, all on `tests/fixtures/schedule/cases.json`; `tests/test_schedule.py` | `cargo test schedule`, `(cd tests && python3 -m unittest test_schedule test_handover)` |
| Handing `drive.py` and `stage.py` commands over to `jig`, and stopping without it | `skills/implement-spec/scripts/jig.py` (`NEEDS`), `src/cli/mod.rs` (`--needs`) | `tests/test_handover.py`; runs that cross the switch in `tests/test_switch.py`, on `tests/fixtures/switch/` | `(cd tests && python3 -m unittest test_handover test_switch)` (needs cargo) |
| `jig` commands and `jig status` | `src/main.rs` (`COMMANDS`), `src/cli/`, `src/runs/`, `src/status/` | `tests/test_status.py`, `tests/test_status_ticket.py` | `(cd tests && python3 -m unittest test_status test_status_ticket)`, `cargo test`, `python3 scripts/bench.py --check` |
| `jig grill`, `jig launch` and the host adapters | `src/grill/`, `src/launch/`, `src/hosts/`, `src/repo/steps.rs` | `tests/test_grill.py`, `tests/test_launch.py`, both on `tests/fake_host.py` and the recorded output in `tests/fixtures/hosts/` | `(cd tests && python3 -m unittest test_grill test_launch)` |
| `jig spec`, `tickets`, `implement-spec`, `review`, `retro` and `resume` (a workflow opened in a terminal or the running session, and carried on) | `src/workflow/`, `src/launch/again.rs` | `tests/test_workflows.py`, `tests/test_workflow_resume.py` and `tests/test_guide_workflows.py`, on `tests/workflow_project.py`, `tests/fake_host.py` and `tests/fake_tracker.py` | `(cd tests && python3 -m unittest test_workflows test_workflow_resume test_guide_workflows)` (needs cargo) |
| `jig gate` | `src/gate/` | `tests/test_workflows.py` (`Gate`) | `(cd tests && python3 -m unittest test_workflows.Gate)` (needs cargo) |
| Pack checks and `jig check` | `src/pack/`, `scripts/pack_check.py`, `docs/pack-checks.md` | `tests/test_pack_checks.py`, `tests/test_pack_check_helper.py`, examples in `tests/fixtures/pack-checks/` | `(cd tests && python3 -m unittest test_pack_checks test_pack_check_helper)`, `cargo test pack` |
| Where run worktrees go (`worktreeFolder`) | `hooks/resolve.py` (`run_worktree`), `src/repo/mod.rs` (`worktrees`) | `tests/test_worktree_folder.py` | `(cd tests && python3 -m unittest test_worktree_folder)` (needs cargo) |
| `jig claim` (ticket claims and crash recovery) | `src/claim/`, `src/schedule/mod.rs` (`refusal`) | `tests/test_claim.py`, `tests/test_claim_recovery.py` | `python3 -m unittest discover -s tests -p "test_claim*.py"` (needs cargo); CI also runs it on macOS |
| `jig report` and `jig checks` (a ticket's report and checks, and carrying on after an interruption) | `src/transition/`, `src/runs/store.rs` (the locks), `skills/setup-workflow/scripts/checks.py` (`for_run`), `skills/implement-spec/scripts/jig.py` (`become`) | `tests/test_transition_report.py`, `tests/test_transition_checks.py`; the old commands in `tests/test_drive.py` | `(cd tests && python3 -m unittest test_transition_report test_transition_checks test_drive)` (needs cargo; Node for the diagram tests) |
| `jig merge` (approval, the squash merge, and carrying on after an interruption) | `src/transition/merge.rs`, `rules.rs`, `approval.rs`, `integration.rs` (the integration worktree), `proof.rs` (set-up and checks); `src/claim/` (`last_checked`) | `tests/test_transition_merge.py` (allowed and refused), `tests/test_transition_merge_diagram.py`, `tests/test_transition_merge_recovery.py` (kills, and work found in the worktree), `tests/test_transition_merge_changes.py` (files the checks rewrite, commits after the report) | `(cd tests && python3 -m unittest test_transition_merge test_transition_merge_diagram test_transition_merge_recovery test_transition_merge_changes)` (needs cargo and Git 2.38; Node for the diagram tests) |
| `jig brief` and the handoff check | `src/brief/` | `tests/test_brief.py`, briefs in `tests/fixtures/brief/` | `(cd tests && python3 -m unittest test_brief)` |
| implement stages and stage guard | `skills/implement/scripts/stage.py`, `skills/implement/scripts/handoff.py`, `hooks/stage-guard.py` | `tests/test_stage.py`, `tests/test_stage_record.py`, `tests/test_hooks.py` (`StageGuard`) | `python3 -m unittest tests.test_stage tests.test_stage_record tests.test_hooks` |
| Grade ledger and transcripts | `skills/grade-run/scripts/` | `tests/test_grade_run.py`, `tests/test_grade_report.py`, `tests/test_escaped.py`, `tests/test_run_summary.py` | `(cd tests && python3 -m unittest test_grade_run test_grade_report test_escaped test_run_summary)` |
| Retro lookups and timing | `skills/retro/scripts/lookups.py`, `skills/retro/scripts/trial.py`, `skills/retro/scripts/timing.py` (shares `lookups.scan()` and `scripts_in()`), `skills/retro/scripts/cost.py` (uses `timing.read_agents()`) | `tests/test_lookups.py`, `tests/test_trial.py`, `tests/test_timing.py`, `tests/test_cost.py` | `(cd tests && python3 -m unittest test_lookups test_trial test_timing test_cost)` (`test_trial` imports `test_lookups`) |
| Stats saved at a stage end, and the retro reading them | `skills/retro/scripts/stage_stats.py` (`save`, `agents_of`), called by `stage.py` (`dispatch`) and `drive.py` (`main`); `timing.py` (`read_agents`, `totals`) | `tests/test_stage_stats.py` (saving, on both hosts and both kinds of run), `tests/test_saved_stats.py` (the reports, with and without transcripts) | `(cd tests && python3 -m unittest test_stage_stats test_saved_stats test_run_stats)` (needs cargo) |
| Settings file, session ID and Claude home | `hooks/resolve.py`, `src/repo/` | `tests/test_resolve.py`, `tests/test_codex_settings.py`, `tests/test_clean_account.py` | `(cd tests && python3 -m unittest test_resolve test_codex_settings test_clean_account)` and `cargo test` |
| Workflow settings, detect, ratchet, parallel tests | `skills/setup-workflow/scripts/` | `tests/test_setup_workflow.py`, `tests/test_ratchet.py`, `tests/test_parallel_tests.py` | `python3 -m unittest tests.test_setup_workflow tests.test_ratchet tests.test_parallel_tests` |
| AST lookup and code index | `skills/ast/scripts/` (`code_index.py` `refresh`, `extract_typescript.mjs` `extractFile`, `extract_rust.py` `extract`, `rust_graph.py` `build`) | `tests/test_ast.py`, `tests/test_code_index.py`, `tests/test_code_index_rust.py`, `tests/test_code_index_rust_names.py`, `tests/test_code_index_rust_store.py`, `tests/test_rust_graph.py` | `(cd tests && python3 -m unittest test_ast test_code_index test_code_index_rust test_code_index_rust_names test_code_index_rust_store test_rust_graph)` (needs Node and pnpm for TypeScript 5, rust-analyzer and rust-src for Rust; `tests/` is not a package) |
| Ticket publishing, and the yes it needs | `skills/to-tickets/scripts/publish.py`, `hooks/outbound-guard.py` (`publishes`) | `tests/test_publish_tickets.py`, `tests/test_workflow_resume.py` (`Published`) | `(cd tests && python3 -m unittest test_publish_tickets test_workflow_resume.Published)` (needs cargo) |
| Knowledge map | `skills/knowledge-map/scripts/knowledge.py` | `tests/test_knowledge.py` | `python3 -m unittest tests.test_knowledge` |
| Hooks | `hooks/`, `scripts/hooks.py` | `tests/test_hooks.py` | `python3 -m unittest tests.test_hooks` |
| Run and stage rules, Claude events, guard failures | `hooks/policy.py`, `hooks/claude_events.py`, `hooks/run-guard.py`, `hooks/stage-guard.py` | `tests/test_policy.py`, `tests/test_guard_failures.py`, `tests/test_hooks.py` | `(cd tests && python3 -m unittest test_policy test_guard_failures test_hooks)` |
| Repo tidy | `hooks/tidy.py` | `tests/test_tidy.py` | `python3 -m unittest tests.test_tidy` |
| Install, update, release | `install.sh`, `update.sh`, `uninstall.sh`, `release.sh`, `scripts/doctor.py` (guard check) | `tests/test_update.py`, `tests/test_release.py` (on `tests/fake_release_gh.py`), `tests/test_release_workflows.py` (runs the workflows' own shell steps), `tests/test_install.py`, `tests/test_test_homes.py` (the tests leave the developer's own home alone) | `(cd tests && python3 -m unittest test_update test_release test_release_workflows test_install test_test_homes)` |
| Upgrade from v1.9.0: preview, apply, rollback | `scripts/upgrade.py`, `scripts/upgrade_rehearsal.py`, `scripts/upgrade_files.py`, `scripts/upgrade_runs.py`, `docs/guide.md` (Upgrade from v1.9.0) | `tests/test_upgrade.py`, `tests/test_upgrade_rollback.py`, `tests/test_upgrade_interrupted.py`, `tests/test_upgrade_hooks.py`, `tests/test_upgrade_hooks_edited.py`, `tests/test_upgrade_malformed.py`, all on `tests/legacy_install.py` (needs the v1.9.0 tag; its own test is `tests/test_legacy_install.py`) | `(cd tests && python3 -m unittest test_upgrade test_upgrade_rollback test_upgrade_interrupted test_upgrade_hooks test_upgrade_hooks_edited test_upgrade_malformed test_legacy_install)` |
| `jig` binary, `jig init`, `jig doctor` | `scripts/binary.py`, `.github/workflows/binaries.yml`, `src/init/`, `src/doctor/` | `tests/test_binary.py`, `tests/test_binary_skipped.py` and `tests/test_init_doctor.py` (both import `test_binary`), `tests/fixtures/candidate-gh.sh` (the workflow's stand-in release) | `(cd tests && python3 -m unittest test_binary test_binary_skipped test_init_doctor)`; the builds and attestations only on GitHub |
| Skill references and no-regression | `scripts/skill_refs.py`, `scripts/no_regression.py` | `tests/test_no_regression.py` | `python3 -m unittest tests.test_no_regression` |
| Codex guards and setup | `scripts/codex_guard.py`, `scripts/codex_events.py`, `scripts/codex_workers.py`, `scripts/codex_setup.py` | `tests/test_codex_guard.py`, `tests/test_codex_limits.py`, `tests/test_codex_workers.py`, `tests/test_codex_setup.py` | `python3 -m unittest discover -s tests -p 'test_codex_*.py'` (offline), fresh session checks in `docs/guide.md` |
| Codex capability probes | `scripts/codex_probe.py` | `tests/test_codex_probe.py` | `python3 -m unittest tests.test_codex_probe` (offline); live: `python3 scripts/codex_probe.py --live` (manual, needs a Codex login) |
| Code standard (size, complexity and host rules, Clippy limits) | `CODING_STANDARDS.md`, `scripts/code_size.py`, `.ratchet/`, `Cargo.toml` `[lints]`, `clippy.toml` | `tests/test_code_standard.py` | `python3 -m unittest tests.test_code_standard` (needs ruff on PATH; the Clippy test needs cargo) |
| Placement rule (where a change belongs) and its pointers | `docs/decisions.md`, `CODING_STANDARDS.md`, `VISION.md`, `.claude/workflow.json` `steps.retro` | `tests/test_placement.py` | `(cd tests && python3 -m unittest test_placement)` |
| All the checks, and the parts CI runs them in | `scripts/check.sh`, `.github/workflows/checks.yml` | `tests/test_check_sh.py` | `(cd tests && python3 -m unittest test_check_sh test_parallel_tests)` |
| Website skill groups | `website/src/lib/groups.ts` | `tests/test_website_groups.py` | `python3 -m unittest tests.test_website_groups` (the build's group rule, without Node) |
| Website | `website/` | the Astro build | see the full suite below |

## Full end-to-end suite

Run once on the integration branch, in implement-spec's step 7. The project's `checks` setting stays the fast per-ticket check and doesn't build the website.

1. `python3 skills/setup-workflow/scripts/parallel_tests.py tests && python3 skills/setup-workflow/scripts/ratchet.py check` (the `checks` setting)
2. The website build, on the Node version in `website/.nvmrc`: `cd website && nvm use && npm ci && npm run build`. The website keeps its npm lockfile.

## Routes still to map

Move each route into a feature's row the first time a run touches it.

- (none found)
