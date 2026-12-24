# Jig

A generic Claude Code workflow core: skills, agents, scripts and hooks that take work from an idea to a merged change on any project. It holds no organisation's facts. Your own skills and rules go in a skill pack (see **Pack** in [GLOSSARY.md](GLOSSARY.md)).

Start with the [user guide](docs/guide.md), or read it alongside every skill on the website: [jig-neon.vercel.app](https://jig-neon.vercel.app/).

## Principles

- **Build the lever.** Do a step by hand the first time, then script it. Scripts are safe to rerun.
- **Encode lessons in structure.** A repeated instruction becomes a script, check or hook. Prose and memory keep only what nothing executable can prove.

## Install

You need macOS, Linux or WSL on Windows, with Claude Code, git and Python 3. Native Windows is not supported.

```bash
git clone https://github.com/arpydev/jig.git
cd jig
./install.sh --dry-run
./install.sh
```

Add `--pack <folder>` to both commands to install a skill pack as well. `install.sh` links the skills, agents and hooks into `~/.claude`, registers the hooks in `settings.json`, adds an import of `preferences.md` to `~/.claude/CLAUDE.md`, and is safe to rerun. Start a new Claude Code session afterwards, then run `/setup-workflow` in each repository.

To update, run `./update.sh --dry-run`, then `./update.sh`. It moves the core to the latest release tag, pulls each installed pack that has a remote, removes links to skills a release dropped, and reruns `install.sh`. A session-start hook says when a newer release is out, checking at most once a day. Owners of the core pull main instead and get no prompt. From v1.9.0, [the upgrade walkthrough](docs/guide.md#upgrade-from-v190) adds a preview, a backup and a rollback.

To remove it, run `./uninstall.sh --dry-run`, then `./uninstall.sh`. It removes only what `install.sh` added: links into the core or an installed pack, the hook entries it recorded, the `preferences.md` import and its record files. Backups and each repository's own files stay.

## Scripts

Each script answers one question on demand, so skills don't keep the answer in prose. The opening comment of each script gives its usage.

| Script | Question it answers |
|---|---|
| `install.sh` | Are the core's and each pack's skills, agents and hooks linked into `~/.claude`? |
| `update.sh` | Is the core on the latest release, with every installed pack pulled and relinked? |
| `release.sh` | What is the next release version, and what goes in its notes? |
| `uninstall.sh` | What did `install.sh` add to `~/.claude`, and can it be removed? |
| `scripts/check.sh` | Does the change pass the tests (the ratchet included), Ruff and ShellCheck? Runs all three, then exits 1 if any failed. CI runs it in parts, each on its own machine. |
| `scripts/hooks.py` | Are the hook entries from each `hooks/hooks.json` in `settings.json`? |
| `scripts/binary.py` | Is the release's `jig` binary the one GitHub built? `install.sh` runs it to check and install that binary, and `uninstall.sh` to remove it. |
| `scripts/upgrade.py` | What would moving a v1.9.0 install to a newer release change? `apply` does it with a backup and `rollback` undoes it: see [Upgrade from v1.9.0](docs/guide.md#upgrade-from-v190). |
| `scripts/upgrade_rehearsal.py` | What does the new release's installer change on a copy of the install? Imported by `upgrade.py`, not run directly. |
| `scripts/upgrade_files.py` | How is a file switched in one step, and Jig's change taken out of a file edited since? Imported by `upgrade.py`, not run directly. |
| `scripts/upgrade_runs.py` | Which runs are still active, so an upgrade must wait? Imported by `upgrade.py`, not run directly. |
| `scripts/doctor.py` | Would the installed guards stop a direct tool call? Checks the hook entries and links, then replays guarded calls through them, offline. |
| `hooks/jobs.py` | What has the developer left unfinished, and which jobs can close or have gone stale? Also the session-start reminder. |
| `hooks/tidy.py` | Which repositories are off their default branch, and which branches and worktrees are merged or gone and can be removed? `--apply` removes them. Also the session-start reminder. |
| `scripts/skill_refs.py` | Does every skill name only scripts, files and skills that exist? |
| `scripts/code_size.py` | Which lines run past the size limits (400 a file, 50 a Python function)? One `path:line` each, for the ratchet's size rules. |
| `scripts/no_regression.py` | Did moving skills between the core and a pack lose any line? |
| `scripts/pack_check.py` | How does a [pack check](docs/pack-checks.md) written in Python read its request and answer? Authors copy it into their pack. |
| `scripts/bench.py` | How fast are the commands the skills run, `jig` alone, and the same scripts at an older Git ref, on the same inputs and with the same output? Benchmark only. |
| `scripts/bench_fixtures.py` | What do the benchmark's runs, hook events and disposable repository hold? Imported by `bench.py`, not run directly. |
| `scripts/codex_setup.py` | Install, update, diagnose or remove [Codex guards](docs/guide.md#opt-in-to-codex-guards) for one repository. |
| `scripts/codex_guard.py` | Apply Jig guards to Codex events and consult the project's autonomy ledger at checkpoints. |
| `scripts/codex_workers.py` | Authorize one supervised Codex worker and validate its rollout and reads. |
| `scripts/codex_events.py` | Read Codex patch paths and session evidence for the guards and reminders. |
| `scripts/codex_probe.py` | Which Jig guarantees can Codex enforce in unattended `codex exec`? One probe per guarantee with stand-in hooks; `--live` runs them. |
| `skills/setup-workflow/scripts/detect.py` | What can be proven about this repository (remote, scripts, glossary, routes)? |
| `skills/setup-workflow/scripts/settings.py` | What do this repository's workflow settings say, and are they valid? |
| `skills/setup-workflow/scripts/ratchet.py` | Has any lint rule's breach count gone up? |
| `skills/setup-workflow/scripts/checks.py` | Do this repository's checks pass? Records the passing tree, which git-guard needs before a push |
| `skills/setup-workflow/scripts/parallel_tests.py` | Does every test module pass, run in parallel processes? |
| `skills/setup-workflow/scripts/verify_skeleton.py` | What should a new verify skill start from? |
| `skills/implement-spec/scripts/drive.py` | What is the next mechanical step of a spec-to-PR run? |
| `skills/implement-spec/scripts/ticket_file.py` | Is a run's tickets file ready, and what should change in it first? Imported by `drive.py`. |
| `skills/implement-spec/scripts/jig.py` | Is there a `jig` program to hand this command to, and is it new enough? Stops with how to install it. Imported by `drive.py` and `stage.py`, not run directly. |
| `skills/implement-spec/scripts/red_command.py` | Can this red run have failed only because of its tests, and is a changed file code? Imported by `drive.py` and `summary.py`, not run directly. |
| `skills/implement-spec/scripts/mutate.py` | Does each new test go red when the behaviour it protects is broken? Applies each break, runs the tests, stops whatever they started on a timeout, prints the break table, restores the files. |
| `skills/implement/scripts/stage.py` | Which stage is a ticket run in, what was agreed and is done, and may the run close (no unmerged retro branch)? `jig advance` decides whether a stage may end. |
| `skills/implement/scripts/for_jig.py` | What does `jig advance` need to know, or have logged, that Python owns (the pull request's state, the gate, the overrides log, a session's stats)? Run by `jig`, not directly. |
| `skills/implement/scripts/worktree.py` | Where does a run build, is its `runData` outside every `.claude/`, and can a new session's worktree adopt the run? Imported by `stage.py`. |
| `skills/grade-run/scripts/transcript.py` | What did a run do, as plain text for the grader? |
| `skills/grade-run/scripts/ticket.py` | What does the ticket being graded, and its parent, say? |
| `skills/grade-run/scripts/prompt.py` | What is the grader's prompt for this ticket of a spec run? |
| `skills/grade-run/scripts/summary.py` | What happened on this ticket of a spec run, before the developer grades it blind? |
| `skills/grade-run/scripts/report.py` | Which gates, scores and grade does a grader's report give, and do they agree with the rubric? Imported by `ledger.py`. |
| `skills/grade-run/scripts/ledger.py` | What grades has the project recorded, what is the autonomy level, and which runs had escaped defects? |
| `skills/track-record/scripts/track_record.py` | What has the developer done across their work repositories, and how does it hold up? |
| `skills/knowledge-map/scripts/knowledge.py` | How well does the developer know the area this work touches, and is their evidence still fresh? |
| `skills/writing-for-agents/scripts/skill_overlap.py` | Which skills does the developer have, how often is each used, and which pairs look like a skill overlap? |
| `skills/retro/scripts/log.py` | How do I start a friction log, add rows while preserving existing entries, and list the errored tool results in the sessions that have no row (`gaps`)? |
| `skills/retro/scripts/run-stats.py` | What did a run look up, how long did it take and where did its tokens go? Also records the code index trial row. |
| `skills/retro/scripts/lookups.py` | Which lookups and actions did a run repeat that a script could do, and what did the run cost? |
| `skills/retro/scripts/timing.py` | Where did a run's time go, by agent, phase, script and lane, and which script got slower? |
| `skills/retro/scripts/cost.py` | Where did a run's tokens go, by session, subagent and phase, and which phase or session ran too large? |
| `skills/retro/scripts/stage_stats.py` | What did a session spend, and how long did it take? Saved in the run's state at each stage end, and read back by `timing.py` and `cost.py`. |
| `skills/retro/scripts/rollout.py` | How is a Codex session read as the same records as a Claude one, so its tokens and timing are counted? |
| `skills/retro/scripts/overrides.py` | Which guard rules has the developer overridden, and which are overridden often enough to change or cut? |
| `skills/retro/scripts/trial.py` | Is a code index check due, or has the code index trial ended? |
| `skills/ast/scripts/ast_tool.py` | Which AST tool does this repository use for a language? |
| `skills/ast/scripts/code_index.py` | Where is this code defined, called, imported, exported or used as a type, and which Rust modules depend on which? |
| `skills/ast/scripts/extract_rust.py` | What does each Rust file define, call, import, export and use, from rust-analyzer? Imported by `code_index.py`. |
| `skills/ast/scripts/rust_graph.py` | Which Rust modules are there and what does each depend on? Imported by `code_index.py`. |
| `skills/ast/scripts/rust_source.py` | What does a Rust file write: its tokens, `use` trees and items? Imported by `extract_rust.py`. |
| `skills/ast/scripts/scip.py` | What does a SCIP index file say? Imported by `extract_rust.py`. |
| `skills/diagram/scripts/compare.mjs` | Does the proof diagram match the plan diagram? |
| `skills/to-tickets/scripts/publish.py` | Are the approved ticket drafts on GitHub, with their blocked-by links? |

## Releasing

Users are prompted to update only when a new `vX.Y.Z` tag reaches GitHub, so a change on main reaches them only once it is released. When a skill or two is ready, run `./release.sh --dry-run`, then `./release.sh`. It works out the version from the commit titles since the last tag: a patch if every title starts with "Fix", otherwise a minor. A major happens only with `--major`. The notes are those titles. It asks before it pushes, builds the `jig` binaries on GitHub, and publishes them with the tag. If it stops part-way, run it again. Never make a release on GitHub's website: that one has no binaries.

## Tests

```bash
scripts/check.sh
```

It needs [Ruff](https://docs.astral.sh/ruff/) and [ShellCheck](https://www.shellcheck.net/) on the PATH; the scripts themselves stay standard-library only. CI runs the same checks on every pull request and push to main, split into parts that run at the same time.

## Website

`website/` is an Astro site built from this repository's own files: the guide, glossary, decisions and each skill. A skill missing from `website/src/lib/groups.ts` fails the build.

It needs Node 22.23.4 or newer (`website/.nvmrc` says 24).

```bash
cd website
nvm use
npm install
npm run dev
```

To host it on Vercel, set the project's root directory to `website` and its production branch to `release`. The site deploys from `release`, which `release.sh` moves to each new release's tag, so it shows what `update.sh` installs. Nobody commits to `release` by hand, and `website/vercel.json` turns off deploys from `main`.

## Licence

Jig is MIT licensed: see [LICENSE](LICENSE). Many skills are forked from Matt Pocock's [mattpocock/skills](https://github.com/mattpocock/skills) and also carry his MIT notice in [LICENSE-mattpocock-skills](LICENSE-mattpocock-skills). The [user guide](docs/guide.md#credits) lists every credit.
