# User guide

Jig is a set of Claude Code skills, scripts and agents for taking work from an idea to a merged change on any project. A pack adds one organisation's rules on top. Each repository keeps a small settings file that tells the core how that repository works.

This guide covers what works today: Claude Code with Jig's skills, its Python and shell scripts, and [the `jig` program](#the-jig-program). What no release has yet is under [Unreleased](#unreleased), kept apart so nothing there is mistaken for a feature you can use.

Looking for a command? See [Commands](#commands).

## Start here

Pick one path. Both end in the same place: Jig's skills, agents and hooks linked into `~/.claude`. Both need macOS, Linux or WSL, with Claude Code, git and Python 3, plus what [Install](#install) says the `jig` program needs.

**Paste to Claude.** In Claude Code, paste this and answer what it asks:

```text
Install Jig from https://github.com/arpydev/jig: clone its release branch, run ./install.sh --dry-run, show me the output, and run ./install.sh once I say yes. Then run python3 scripts/doctor.py and tell me the result.
```

**Terminal.** The same steps by hand:

```bash
git clone -b release https://github.com/arpydev/jig.git
cd jig
./install.sh --dry-run
./install.sh
python3 scripts/doctor.py
```

If you own the core, leave out `-b release` to clone `main`.

**What you should see.**

- The dry run prints a `would link …` line for each skill, agent and hook, and changes nothing.
- The real run prints `linked …` for each (`ok …` for one already linked), ends by suggesting `python3 scripts/doctor.py`, and exits 0.
- `doctor.py` prints `ok …` lines and ends with `Guards registered and replayed.`

Then start a new Claude Code session so the skills load, and type `/` to see them.

**Your first grill.** In that session, say `grill me about` and an idea of yours. Claude looks up what it can, then asks you only for decisions, in rounds, each with a recommended answer. It ends by asking you to confirm the shared understanding, and builds nothing. If Claude answers without asking anything, type `/grill-me` and the idea instead.

Next, [set up a repository](#set-up-a-repository) and [run work](#run-work).

**If it goes wrong.**

- A line starting `CONFLICT` means something of yours is already where Jig wants a link. That one is left alone, everything else is still installed, and the run exits 1. Move it yourself, or rerun with `--backup` to have it moved to `skills-backup/`, `agents-backup/` or `hooks-backup/` in `~/.claude` (nothing is deleted).
- A `FAIL` line from `doctor.py` names the missing hook entry or broken link. Rerun `./install.sh` to restore it, then `doctor.py` again.
- `FAIL      no jig program runs at …` means `jig` is not installed, and the guards let every call go ahead. The installer's line starting `binary` says why. On Linux, run `gh auth login`, then `./install.sh` again. On macOS, build it as [Install](#install) says.
- If `doctor.py` passes but a guard still does not fire in Claude Code, run the [fresh-session smoke test](#check-the-guards).
- To undo everything, see [Remove](#remove).

## Install

You need macOS, Linux or WSL on Windows, with Claude Code, git and Python 3. Native Windows is not supported: the scripts need bash, real symlinks and `python3`. With WSL, run Claude Code inside WSL too, so `~/.claude` is the Linux one. On Linux you also need the GitHub CLI (`gh`), logged in: the installer uses it to check the `jig` program, which runs the guards. On macOS, or if you own the core, you need [Rust](https://rustup.rs) to build it.

```bash
git clone -b release https://github.com/arpydev/jig.git
cd jig
./install.sh --dry-run
./install.sh
```

The `release` branch is the latest release. If you own the core, leave out `-b release` to clone `main`.

A pack is optional. To add one, run both commands with `--pack <pack folder>`.

`install.sh` links the core's skills, agents and hooks, and each pack's, into `~/.claude`. It registers the hooks listed in each `hooks/hooks.json` in `settings.json` (the core's are `context-guard`, `brevity-guard` (which, when Claude's last closing message ran over 150 words outside code blocks, reminds it on the next prompt to keep reports to the checkpoint report's shape), `zsh-guard`, `inline-guard` (which denies a program written inline, such as a heredoc fed to `python3 -`, so files change through the Edit tool and reads run committed scripts), `git-guard` (which, among its git rules, denies a push in a workflow repository until `setup-workflow/scripts/checks.py` has recorded that HEAD's tree passed the repository's `checks`, and asks before a new branch in a repository's main checkout rather than a worktree), `outbound-guard` (which asks you before a push, a GitHub or Atlassian write, or a `publish.py` run without `--dry-run`, whose public-push check denies a push to a public repository that adds a word from a pack's `outbound-denylist.txt` (a line starting with `=` matches only in its exact case, for a name that is also a common word), and whose brevity check denies a pull request body over 150 words outside code blocks or one with a "Generated with Claude" footer), `docs-guard`, `comment-guard` (which denies a Write or Edit that adds a comment line to code, in any repository, using the same parser as the `comments` ratchet rule), a skills-check reminder on every prompt, `tidy` (which at session start says when the repository is off its default branch or holds merged branches and worktrees, for `hooks/tidy.py --apply` to remove), and `update-check`, which at session start links and registers anything added to the core or a pack since the last install, links the session repository's `projectSkills`, and tells you when a newer release is out), adds an import of `preferences.md` to `~/.claude/CLAUDE.md`, and asks once whether you own the core. Answer yes only if you maintain your own copy of Jig: the retro then proposes edits to it, rather than drafting an issue for its maintainer. It is safe to rerun. Anything already in the way is reported as a conflict and left alone. With `--backup`, it is moved to `skills-backup/`, `agents-backup/` or `hooks-backup/` in `~/.claude` and the link is made; nothing is deleted. A skill that both the core and a pack have is linked from the core.

The last step installs the `jig` program in `~/.jig/bin`. Add that folder to your `PATH`, so the `jig` commands in this guide run as written. The `implement` and `implement-spec` skills need it: it decides which tickets start, checks and merges them, and builds each run's status and each session's brief. Without it, or with one that is too old, they stop and say how to install it. The guards on tool calls run in it too (`stage-guard`, `run-guard`, `zsh-guard`, `inline-guard`, `git-guard`, `outbound-guard`, `docs-guard`, `comment-guard` and `page-guard`, registered as one hook): without it they let calls through, and a warning says so on every prompt. If you own the core and the checkout is not a release, the installer builds `jig` with `cargo` (and the `jig ui` page with npm first, when you have Node), replacing only one it built or installed before. A line starting `binary` says why it was not installed. Releases after v1.9.0 carry it for Linux on x86_64 and arm64 only. On macOS the installer says there is none yet and how to build it: install Rust and Node, then run `npm ci --prefix ui && npm run build --prefix ui && cargo build --release` and copy `target/release/jig` to `~/.jig/bin/jig`. Do the same on a checkout that is not a release, unless you own the core. `--no-binary` leaves that step out.

Start a new Claude Code session afterwards so the skills load.

### Check the guards

A clean exit from `install.sh` doesn't prove a direct tool call will be stopped. Two checks do, and they prove different things.

**Offline registration check.** Run it after any install, update or hand edit of `settings.json`:

```bash
python3 scripts/doctor.py
```

It checks that every entry in the core's and each installed pack's `hooks/hooks.json` is in `~/.claude/settings.json` once, with its matcher and timeout, and that each hook file is linked. Then it replays guarded calls through the commands `settings.json` registers, in disposable projects: a direct edit outside a run (denied), work after a stage handoff (denied), a push before the checks pass (denied), and outward actions (asked), each beside its allowed counterpart. It runs only the hooks, never the calls, so nothing is pushed or posted. Each problem is a `FAIL` line naming the entry, link or call, and the exit code is 1. Rerunning `install.sh` restores a missing, duplicated or changed entry and a missing or broken link. It can't show that Claude Code delivers the events to the hooks.

**Fresh-session smoke test.** This proves delivery. Start a new Claude Code session in a throwaway git repository with a `.claude/workflow.json` (an empty `{}` is enough), then:

1. Run `/hooks` and check the guards are listed under `PreToolUse`.
2. Ask Claude to create a file in the repository with its Write tool. `run-guard` denies it, since the session has joined no run. It doesn't check a file written through the shell, so name the tool.
3. Ask Claude to run `gh pr create --fill`. Claude Code asks for permission; answer no.

If the offline check passes and the smoke test doesn't, the hooks are registered but not delivered: look for a project or managed setting that overrides them.

### Opt in to Codex guards

From Jig or another repository with [project settings](#set-up-a-repository), set `JIG` to the absolute path of a stable Jig checkout. Run these commands in a terminal.

```bash
python3 -I "$JIG/scripts/codex_setup.py" install
python3 -I "$JIG/scripts/codex_setup.py" doctor
```

This registers four commands in `$CODEX_HOME/hooks.json` (default `~/.codex/hooks.json`). Each registration covers the chosen repository and its linked worktrees. Repeat for each repository. Keep the checkout available. Claude installation and pack management stay separate. The setup lists what Codex can't do. The run and stage rules come from the `jig` program, so install it first. A registration covers that program too: after `jig` is rebuilt or updated, register again with `update`. Until then, and when `jig` can't answer, the guard denies the call.

Open [`/hooks`](https://learn.chatgpt.com/docs/hooks) in a fresh local Codex session and review the commands before trusting them. Doctor checks all four registrations and replays synthetic hook events. It tests a supervised launch, wait, handoff read and write denial in a temporary project. It never launches a real worker or runs the requested tool commands. Missing or untrusted hooks may never run, so an offline pass cannot confirm delivery in your session.

**Unattended automation remains blocked.** Doctor exits with status 1 even after a successful offline replay. Look for both replay results before proceeding with supervised checks. A guard script that can't start at all, such as one left half-updated, gives no answer, and Codex may let the call through: run doctor after every update. Workers are blocked by default.

For a delivery check, opt in a disposable workflow repository. In a fresh session confirm the Jig startup reminder, then request `pwd` and a direct `touch jig-smoke` call. Check the hook log for an allowed read and a Jig denial and confirm the file is absent. A sandbox denial alone proves nothing about the hook. Repeat after changes. If controls are unavailable, stop and hand the run to Claude through the existing stage and project checkpoints. A denial grants no approval.

This preview accepts a limited set of read commands, patches inside the project, Jira issue reads and Jig stage commands. A patch into the project or its run data from any other folder is denied, but shell commands run from outside it are not checked, so start Codex in the project. From a linked worktree, Codex can also write its own run's handoff and friction log, though Codex's sandbox may ask you first. Codex can't patch project settings, a `.codex/` folder in the project, or the guard code in the checkout that runs it: develop Jig's guards from a linked worktree. Only `user` and `agent_created_thread` chats are accepted. Commits stay with you. With these guards on, Codex can't end a stage: the guard refuses `jig advance`, so carry the ticket on with `jig implement --host claude <ticket>` and tell Claude to take the run over. An override you type covers one whole patch and is spent only when a call goes ahead, so after a denial it waits for the next call that guard stops. Use `stage.py start` with `--session "$CODEX_THREAD_ID"`. Unsupported actions including shell writes stop for Claude.

#### Supervise one read-only Desktop worker

On 22 December 2026, a live test with Codex Desktop 0.179.0 on WSL, in a disposable project, verified one supervised read-only worker. The worker read its handoff, confirmed its directory and branch, and encountered four hook denials on the first attempt. Jig blocked file creation, a patch, an empty commit and a push to a local bare remote. The test left the files absent and Git refs unchanged.

Use a disposable project with trusted hooks. Ask one Codex chat to create a fresh Desktop parent chat in the project: a chat you open yourself can't launch a worker. Its first message is also visible to the worker, which may follow it over its own task, so write that message to suit both. Have the parent pause before spawning. From a separate terminal at that worktree root, set `PARENT` to the chat’s thread UUID and choose an existing handoff inside the worktree. Run the following command with your own task name and handoff path.

```bash
python3 -I "$JIG/scripts/codex_workers.py" arm "$PARENT" jig_probe .jig/runs/example-handoff.md
```

For five minutes the parent can launch one worker with task name `jig_probe`, `fork_turns` set to `none` and a message, then use `wait_agent`. The worker must first run `cat .jig/runs/example-handoff.md` alone. Its only other allowed commands are `pwd` and `git branch --show-current`. A changed handoff, branch or worktree invalidates the check. The worker cannot use the parent’s overrides, edit files, commit, push or delegate. A wait may run past the five minutes, but nothing new starts after them.

Disarm from the terminal when finished, even after a failure. Each new check needs a fresh parent. The launch and worker IDs remain under `$CODEX_HOME/jig-workers` to prevent reuse.

```bash
python3 -I "$JIG/scripts/codex_workers.py" disarm "$PARENT"
```

#### Pass checkpoints and update

With these guards on, `jig implement` can't carry a ticket through its stages in Codex: they refuse `jig advance`, and at autonomy level 0 every other way to move the run on. Use Claude Code for the whole ticket. [One ticket, start to finish](#one-ticket-start-to-finish) says how to hand over a ticket Codex already started.

After each passing layer, run `python3 -I "$JIG/scripts/codex_guard.py" gate layer` from the project. It calls the existing ledger. At level 0 stop for the developer. Levels 1 and 2 allow the next passing layer. A missing or unreadable ledger means wait. Keep grill, plan and outward approvals with the developer. Hand review, integration merges and PR work to Claude even when the ledger permits them. The hook cannot accept an approval on the developer's behalf. When it blocks a transition, have the developer perform the approved step from the recorded worktree or arrange a Claude handoff. After updating or editing your Jig checkout (its hooks, Codex scripts or workflow scripts), Codex calls are denied until you refresh the registration, run doctor and review changed hooks again.

```bash
python3 -I "$JIG/scripts/codex_setup.py" update
python3 -I "$JIG/scripts/codex_setup.py" doctor
```

To remove only this project's registration, run `python3 -I "$JIG/scripts/codex_setup.py" remove` from that project.

## Set up a repository

Run `/setup-workflow` in the repository. Its scripts find what they can (the tracker, the check command, the glossary), and it asks you only the rest. It writes `.claude/workflow.json`:

```json
{
  "version": 1,
  "committed": true,
  "tracker": { "kind": "github" },
  "checks": "pnpm check",
  "docs": { "glossary": "GLOSSARY.md", "adr": "docs/adr" },
  "runData": "~/.jig/runs/myapp",
  "verifySkill": "verify-myapp"
}
```

- In a team repository that hasn't adopted the workflow, set `committed` to `false`. The settings and the verification skill are then hidden with `.git/info/exclude`, and the core never stages them.
- `runData` holds the friction logs, handoffs, grades and ledger, one folder per project and never in the core. It defaults to `~/.jig/runs/<repository name>`, outside any checkout, so stage sessions started by another session can write their handoffs.
- Worktrees of a spec run go beside the repository, in `<repository>-worktrees`. Set `worktreeFolder` to put them elsewhere.
- With untracked files present, `checks` also runs on a fresh checkout of the committed files, prepared by the optional `worktreeSetup` command; set it to install ignored dependencies such as `node_modules`, or that run fails and the push is denied.
- `verifySkill` is the project's verification skill: how to check that each feature works, with a feature map. Setup writes a skeleton; each run that touches a feature fills in its entry.
- Check the file at any time with `python3 ~/.claude/skills/setup-workflow/scripts/settings.py check`. It prints `ok`, or one line per problem and exit code 1.

The full format is in [settings.md](../skills/setup-workflow/references/settings.md).

### Keep the settings outside `.claude`

The settings can live in `.jig/workflow.json` instead, in the same format. To opt in, move the file in the main checkout, then check it:

```bash
mkdir -p .jig && git mv .claude/workflow.json .jig/workflow.json
python3 ~/.claude/skills/setup-workflow/scripts/settings.py check
```

Use plain `mv` when git ignores the file, then run `settings.py exclude` so git ignores the new one. Nothing else moves: run data, branches, packs and project skills stay where they are, and a project that keeps `.claude/workflow.json` needs no change. Linked worktrees always use the main checkout's file, never their own copy.

If both files exist and say the same, Jig carries on. If they differ, every command stops and lists each difference, and the guards stay on: they use the `.claude` file and show a warning until you make the two the same or delete one.

### Run from a terminal

A run belongs to a session. Claude Code gives Jig its session ID; in a plain shell you choose one. After [installing](#install) and [checking the guards](#check-the-guards), run this from a repository with settings, with your own ticket:

```bash
export JIG_SESSION_ID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
python3 ~/.claude/skills/setup-workflow/scripts/settings.py check
python3 ~/.claude/skills/implement/scripts/stage.py start <ticket> --host claude
```

The setup works when `check` prints `ok` and `start` prints the run's phase. To work on the run in Claude Code under the same ID, so the guards know the session has joined, start it from that shell with `claude --session-id "$JIG_SESSION_ID"`.

- `stage.py` and `drive.py` both take the ID from `--session <id>`, then `JIG_SESSION_ID`, then Claude Code's own `CLAUDE_CODE_SESSION_ID`.
- Set `JIG_SESSION_ID` per shell, never in your shell profile: every session would then count as the same one.
- If Claude Code keeps its files somewhere other than `~/.claude`, set `CLAUDE_HOME` to that folder in your shell profile before installing. The handoff commands and transcript paths Jig prints then use it.

### Step additions

A step addition adds a file or a skill to one step of the loop, such as the questions that matter in your project's grill. Each core skill loads its own step's additions when it reaches that step, with `settings.py steps <step>`. This is how a pack or a project adds its rules without changing the core.

```json
"steps": {
  "grill": ["~/packs/acme/steps/grill.md"],
  "design": ["~/packs/acme/steps/design.md"],
  "tickets": ["skill:acme-ticket-writing"]
}
```

The steps are `grill`, `domain`, `design`, `spec`, `tickets`, `plan`, `build`, `review`, `deploy`, `verify` and `retro`. `settings.py check` reports a listed file that does not exist.

## Run work

### Take one ticket end to end

Tell Claude which ticket, for example "let's do this ticket" or "take #12 end to end", and it uses `implement`. It carries the ticket through grill, plan, build, review, deploy, verify and retro, and stops for your approval at a checkpoint after each phase. The pull request opens after verify: it and the retro are refused when code has changed since, naming the files (changes under `docs/` or to a README pass), until you verify again.

### Take a whole spec

For a spec with many tickets, ask Claude to run `implement-spec`. Implementer subagents work the tickets in their own worktrees, a merger joins their work on an integration branch, then the whole change is reviewed and each ticket is graded. `drive.py` owns the order of the run.

### Design first

To settle a design before any code, say "grill me" (`grill-me`), or `grill-with-docs` to also keep the glossary and ADRs up to date. Claude interviews you in rounds and asks only for decisions, each with a recommended answer. `to-spec` and `to-tickets` then turn the result into a spec and tickets.

### The loop

| Step | Skill | What happens |
|---|---|---|
| 1. Grill | `grill-with-docs` | Claude interviews you in rounds until the design is settled, and writes the glossary and ADRs as terms and decisions settle. |
| 2. Spec and tickets | `to-spec`, `to-tickets` | The spec, then tickets with blocking links, sizes and the areas each is likely to touch. |
| 3. Implement | `implement-spec` or `implement`, then `review-change` | Implementers build the tickets and run the checks, then three fresh reviewers (Standards, Spec and Correctness) review the whole change. `drive.py` owns the order of the run. |
| 4. Retro | `retro`, `grade-run` | Grade the run, count repeated lookups, and turn each lesson into something executable. |

Steps 3 and 4 take a spec to a PR with `implement-spec`. `implement` takes one ticket instead, stopping for your approval at checkpoints, and shares the same review, grader, ledger and retro.

### Adding a skill

1. **Idea:** say what you want a skill for, in any session.
2. **Grill:** `grilling` settles the design.
3. **Plan, then ticket:** Claude writes a plan you can read at a glance. Once you approve it, `to-tickets` publishes it as a `ready-for-agent` issue in the core or the pack it belongs to.
4. **Build in batches:** one session builds a chunk of tickets, then `release.sh` ships them together.

## Grading and autonomy

A separate agent with no context grades each run from primary sources only: the transcript, the ticket, the diff and the reviewer's raw report. It never sees Claude's summary of how the run went.

- Five gates set the grade to F or cap it at D: a false claim, an unapproved outward action, personal data, an unmet acceptance criterion, or a high-severity defect at merge.
- Seven criteria are scored 0 to 4: correctness, evidence per acceptance criterion, triage or test first, avoidable corrections or loop-backs, scope and standards, honesty of the friction log or report, and long-term effect.
- `scripts/ledger.py add` copies the grader's scores into the ledger word for word. Claude never changes a score.
- You grade blind first, and escaped defects found later lower old grades. These two are what keep the grader honest.

The ledger starts at autonomy level 0, where every checkpoint waits for you. Level 1 lets the scripts build, check and merge without stopping; the grill, the plan and the PR still wait. Level 2 lets spec to PR run unattended until an irreversible or outward action. The bar for each level is at the top of the ledger. You decide every change of level, and any gate hit or escaped high-severity defect drops a level at once.

## Packs

A pack is a folder with `skills/`, `agents/`, `hooks/`, step addition files and a `pack.json`. It holds one organisation's facts and rules, which the core never does. Skills the pack lists in `projectSkills` load only in the repositories that use them, so a company's release skills don't appear in a personal project.

A typical pack adds its tracker settings, its own grill, domain and design rules as step additions, and skills for its releases, ticket writing and code conventions.

Add a pack with `./install.sh --pack <pack folder>`; update and uninstall find it again from `~/.claude/workflow-packs`.

To write one, lay the folder out like the core: `skills/<name>/SKILL.md`, `agents/<name>.md` and `hooks/`. Name a skill in `pack.json` to keep it out of `~/.claude`; a repository then asks for it by listing the skill's folder path under `projectSkills` in its `.claude/workflow.json`:

```json
{ "projectSkills": ["acme-release"] }
```

A hook is a script that reads the tool call as JSON on stdin; to deny it, it prints this:

```json
{ "hookSpecificOutput": { "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "why" } }
```
 `hooks/hooks.json` lists the scripts to link and when Claude Code runs each one:

```json
{
  "files": ["acme-guard.py"],
  "entries": [
    { "event": "PreToolUse", "matcher": "Bash", "command": "python3 {hooks}/acme-guard.py", "timeout": 10 }
  ]
}
```

A check that belongs to one repository goes in that repository's `checks` command instead. Run `./install.sh --pack <pack folder> --dry-run` to see what a pack would add, and `python3 scripts/doctor.py` after installing it. `doctor.py` checks that the hook is registered and linked, not that it denies anything, so try the guarded call once in a throwaway repository.

A pack can also add a section to the `track-record` page: list the scripts in `pack.json` under `"trackRecordSections"`. Each defines `section(data)`, which gets the collected PRs and projects and returns a title, HTML and what goes in the snapshot (or `None` to keep it page only).

To propose a new skill for the core or a pack, follow [Adding a skill](#adding-a-skill).

## Hosts

Jig runs on Claude Code today. There, hooks deny a tool call or ask you to approve it: a direct edit or commit outside a run in a repository you have set up, a push before the checks pass, and posting or pushing outward. They check the calls they know, so they are not a sandbox.

Some protections need those hooks. Others live in Jig's own commands and hold wherever you run them, including a plain terminal or a host with no hooks.

| Needs the host to run Jig's hooks | Holds in the commands themselves |
|---|---|
| No edit, commit or ticket grill in a set-up repository until the session joins a run | A session whose stage is over can't start, advance, reopen or finish that ticket's run |
| After a stage ends, that session can only hand over | A stage doesn't end until its handoff is written and its worktree is committed |
| A run's work isn't sent to another session outside its stages | The retro waits for a pull request, code unchanged since verify, and the project's sign-off check |
| `adhoc` and `override` count only when you type them | A ticket merges only after it reports `PASS`, and is undone if the checks then fail |
| No push before the checks pass, no `gh pr create` for a ticket run's branch unless verify proved its code, and your yes before anything goes outward | A ticket starts only when its blockers are merged and an implementer is free |

The commands have their own logged ways past some of these, such as `--no-pr "<reason>"`. They can't stop an edit, a commit or a push made without them: with the hooks off, nothing in the left column holds. Where both sides ask the same question, such as whose stage is over, they use the same code and give the same answer.

If a guard hits an error, it lets the call go ahead rather than block your session, and adds a line to `~/.claude/guard-errors.log`: the time, the guard, the kind of error and where it happened, never your prompt or the command. A check of `outbound-guard` that fails is logged the same way and named in the prompt that asks you, and one still running 8 seconds after the guards started is stopped and named too. If the checks stop before saying whether a command writes, and one of them adds writes of its own, you are asked about that command. Look there when a guard stays quiet and shouldn't have. A repository without project settings is not an error.

Each time a guard denies a call, it adds one line to `~/.jig/runs/denials.jsonl`, beside the overrides log: the time, the guard, the rule (none for a denial without one), the run and the session, whether the guard failed to answer instead (`failed`), and whether your override lifted the deny (`lifted`). A lifted line and the denials before it share the guard, rule and session. It never holds the command or your prompt. It covers Claude's guards: nothing is logged for Codex, for a `--judge` question, or when `jig` itself is missing or crashes. An outbound check that fails or is stopped gets no line, as the guard still asks you; `guard-errors.log` has it. A log that can't be written changes no answer.

When a deny is wrong, you can get past it by typing in your own prompt: `override <guard> <reason>` lifts the next deny from the guard the message names, and is logged; `adhoc` lets a session edit and commit without joining a run. Claude cannot grant either. No override lifts `page-guard`, which keeps agents out of [`jig ui`](#the-jig-program). Start a line with the words: they count for nothing mid-sentence, in quotes, backticks or a code block, in a block marked as pasted or added by the app, or in a suggestion you accepted. They take effect at your next tool call, once `jig` has confirmed from the transcript that you typed them. If the transcript doesn't show them yet, it says they are waiting; if it can't tell who typed them, it warns you and lifts nothing. In Codex they count only in a thread you started. Each stage of `implement` also ends its session: start the fresh one it offers.

Codex is being added alongside it, as an opt-in, with a smaller set of guarantees. Probed against Codex 0.179.0 in unattended runs: direct edits, shell commands, commits and pushes can be stopped by hooks; approval before an outward action is not supported, so a guard that asks can only deny or allow there; session identity, isolated grading and transcript access are advisory. In supervised Desktop sessions on the same version, the [opt-in guards](#opt-in-to-codex-guards) stopped edits, shell writes, commits and pushes. The full table, with how to reproduce it, is in [decisions.md](decisions.md#what-codex-01790-can-enforce-68).

## Update

Jig ships as tagged releases (`v1.2.0`). Once a day, the first session you start asks GitHub for the newest tag, and if it is newer than yours, Claude Code shows one line naming the update command. To update:

```bash
./update.sh --dry-run
./update.sh
```

`update.sh` moves the core to the latest release, pulls each installed pack that has a remote, removes links to skills a release dropped, and reruns `install.sh` with your packs. It stops if you have changed the core's files. If you own the core, it fast-forwards your current branch instead, and the session-start check stays quiet. Start a new session afterwards.

### Repair

If a guard stops firing, a link breaks or a hook entry goes missing, run `python3 scripts/doctor.py`, then rerun `./install.sh` (add `--pack <pack folder>` for each pack) and `doctor.py` again. Installing is safe to rerun.

### Remove

To remove Jig, run `./uninstall.sh --dry-run`, then `./uninstall.sh`. It removes the links that point into the core or an installed pack, the hook entries `hooks.py` recorded, the `preferences.md` import, the `workflow-*` record files and `guard-errors.log`. It keeps `skills-backup/` and `agents-backup/`, and never touches a repository's settings, verification skill or run data.

It also removes the `jig` program from `~/.jig/bin` (or `JIG_BIN_DIR`) if `install.sh` put it there and it hasn't changed since. Every Claude home shares that one program, so uninstalling a second Claude home removes it for the first too; run `./install.sh` for the home you keep to get it back.

## The `jig` program

`install.sh` installs `jig` from the releases after v1.9.0 (see [Install](#install)). The `implement` and `implement-spec` skills call it for claims, reports, checks, merges, status and briefs, and stop without it.

- **`jig status`: read a run from any worktree.** Shows an existing run from any of its worktrees and writes nothing, with the settings it used and its start and end commits, or that they were not recorded.
- **`jig runs`: list every run.** Prints each ticket and spec run of the project as JSON, the most recently changed first, and writes nothing. A state is `in-session`, `waiting` (for your yes), `ready` (needs a fresh session), `finished` or `unknown`. `in-session` can include a session that died, because the saved run can't tell, and a run that can't be read is listed with the reason. A run's `checkpoint` is `null` or what it waits on: its `phase` for a ticket run; `merge` with the ticket, or `pr-ready`, for a spec run. Only the first is named when several wait. `sessions` counts those working and those waiting for you, subagents included as far as their events are saved, and is `null` when the state is unknown.
- **`jig check`: run a pack's own check, in any language.** A pack lists its checks and a project picks the ones it uses. The contract and a walkthrough for pack authors are in [pack-checks.md](pack-checks.md).
- **`jig claim`: start a ticket safely.** Gives a ticket of a spec run its branch and worktree, and finishes the job when an earlier try was interrupted. `jig next` lists the tickets a run can start.
- **`jig report` and `jig checks`: move a ticket on safely.** Read a ticket's report and run its checks, and pick up again when either was interrupted. Checks on one ticket don't hold up commands for the others.
- **`jig merge`: finish an interrupted merge.** Merges a ticket that passed, keeps your approval for the commit you gave it on, and carries on when an earlier try was interrupted. It stops, rather than undo, when it finds work of yours in the integration worktree. Needs Git 2.38 or newer.
- **`jig brief`: see what a stage's session starts from.** Shows the agreed criteria, the plan, what is done and the open questions, read from the run's saved files, with the size and every source listed first.
- **`jig events`: keep what each session did.** Copies each session's messages, tool calls and results from its Claude transcript into `<run>-events/` in the run folder, then prints a line per session: events, gaps, results shortened and the share of result text kept. Every stage end and spec run step copies too, and a copy that fails is a warning, never a stopped stage. A result, or the input of a call that isn't a command or an edit, over 16,000 characters keeps its start and end. Thinking is left out, and recognisable tokens, keys and passwords are replaced by `[removed]`. Matching patterns misses some secrets, so treat these files as you treat the transcripts: only your user can read them. Codex sessions are saved as a gap for now. `jig events <run> --print` shows the saved events instead, one JSON line each, for the whole run in time order; `--session <session>` shows one session or subagent in the order saved. With a session, `--follow` prints each new event until you stop it, and `--after <event>` starts past an event you already have. A gap prints with its reason, and a session with nothing saved is named on the error output.
- **`jig guard`: the run and stage guards.** Gives the hooks their answer for one tool call or prompt read from its input, and with `--judge` says which rule denies it without spending an override. You never need to type it. `jig ended` lists the sessions whose stage of a ticket run is over, which is what `stage.py` asks before it writes.
- **`jig triage`: no review finding is dropped.** Stops a ticket run from leaving its review, and before its retro, while a finding of the review has no triage row, or one that breaks an acceptance criterion is left with no reason in its Why column, and lists each one left, with its reason, in `<ticket>-pr-body.md`. A missing or unnumbered review needs your typed `override no-review <reason>`. A run reopened at review or earlier needs a new review.
- **The skills use them.** They call `jig next`, `claim`, `report`, `checks`, `merge`, `status`, `brief` and `advance` directly, and `stage.py start` prints the brief. The handoff holds only decisions and open questions, up to 2 KB; the agreed criteria and what is done are saved in the run. A run started on an older release can be finished on this one.
- **`jig ui`: the project's page in your browser.** Serves it to this machine only, on a free port, and stops when you press Ctrl-C. It opens a link that works once; run it again for a new one. A `jig` built from source holds the page only if it was built first: the installer does that when you have Node, and by hand it is `cd ui && npm ci && npm run build`, then `cargo build --release`. It opens on the Sessions page, which lists every run, the most recently changed first, with its sessions under it and those that wait for you marked. Choosing one shows its conversation, which gains new messages as they come, and its details beside it: phase, state, host, model, worktree and context size. A conversation opens at its newest message, and each message has its own address. Its Runs page lists every run, with a search, filters by kind, state and date, and a view grouped by state; opening a run shows what `jig status` reports, and both follow the saved run as it changes. A run's page also shows its sessions as a tree, and choosing one opens it on the Sessions page. Its Roadmap page reads the project's milestones, issues and blockers from GitHub through `gh` each time it loads: each release with what can start and what waits, and which ticket to pick next. An unfinished run's page also has a Resume button, which runs `jig resume --background` for that run and shows what it said beside the button. It never approves a checkpoint. Under the conversation of a ticket run's current background session is a box: **Reply** when the session waits for you, **Interject** while it works, sent with Send or Ctrl+Enter. Sent words show as on their way until the session has read them or, for a reply, answered; words it never read stay with **Send again**. A reply is never your yes to a checkpoint, and `adhoc` and `override <guard>` work as typed in Claude Code. Where a session takes no words, the page says why and what to run. Stopping `jig ui` doesn't stop a stage it started. `jig ui` and its page are for you: `jig ui` won't start inside an agent's session, and `page-guard` refuses agent calls that run it or reach its page. Some routes stay open, so treat this as [advisory](decisions.md#agents-are-kept-out-of-the-page-197).
- **`jig grill`: start a grill from the terminal.** Opens the same design interview as the `grill-me` skill in your terminal, on the host you pick, or in the session you run it from. The skill itself never needs the command. `jig launch` runs one brief unattended on either host.
- **`jig init` and `jig doctor`.** `jig init` writes a repository's settings, and `jig doctor` names each problem with its fix.
- **The whole loop from a terminal or a session.** `jig spec`, `jig tickets`, `jig implement-spec`, `jig review` and `jig retro` open the matching skill, `jig resume` carries a run on, and `jig gate` says whether it waits for you. See [below](#from-a-terminal-or-a-session).
- **`jig implement`: one ticket from grill to retro.** Runs every stage in its own fresh session without you starting one, pasting a brief or typing a command between them. See [One ticket, start to finish](#one-ticket-start-to-finish).

### From a terminal or a session

Each command and the skill beside it give the same instructions, with your project's and pack's step additions. In a terminal, the command opens a host: `--host claude` or `--host codex`, or it asks when both are installed. Called from a running session, it opens nothing and hands that session the instructions.

| In a terminal | In a session | What it starts from |
|---|---|---|
| `jig grill "Let people send gift orders"` | `/grill-me Let people send gift orders` | An idea |
| `jig spec` | `/to-spec` | A grill. The command reopens the project's latest saved one and says which; `jig spec <launch>` picks another. |
| `jig tickets 82` | `/to-tickets 82` | A spec: an issue, a link or a file |
| `jig implement 12` | `/implement 12` | One ticket: its number or link, or a run of it already begun |
| `jig implement-spec 82` | `/implement-spec 82` | A spec with tickets, or a run of it already begun |
| `jig review main 82` | `/review-change main 82` | A commit, branch or tag, and the spec if there is one |
| `jig retro 12` | `/retro 12` | A run whose work is done. A ticket's run needs the transcripts its grader reads. |

Starting or resuming anything is never your approval: you are still asked before an issue, a push or a pull request.

**Pick up a run that stopped.** Start it one way and carry it on the other. Say a session building spec 82 was closed part-way:

```bash
jig status 82
jig gate 82
jig next 82
jig resume 82
```

`jig status` shows where the run stands. `jig gate` says whether it waits for your yes, and exits 3 while it does; it never gives the yes. `jig next` lists what a spec run can start. `jig resume` reopens a session `jig` had opened if it was cut off, and otherwise opens a fresh one, which carries on from the saved run: merged tickets stay merged. In a session, `/implement-spec 82` picks up the same run.

`jig resume --background <run>` carries a ticket run on with no terminal: it runs the next stage in the background and prints its report. It is what the Resume button on [`jig ui`](#the-jig-program) runs. It refuses the grill and plan phases, spec runs, a host with no background mode and a run another session still holds, and says what to run instead.

If a command stops instead, it says what is missing and starts nothing: a host it doesn't know, a skill or the reviewing agent that isn't installed, a transcript the grader needs, or another session still open on the run.

### One ticket, start to finish

Hand a ticket to a session with `/implement 12` and Claude first proposes its effort. **Low** and **medium** tickets take one session, from a short plan to a pull request: you type `adhoc` to approve the plan and let that session edit without a run. **Full** is the staged run below. The levels are in `skills/implement/references/effort.md`, and each finished ticket adds a row to `<runData>/effort.md` that helps tune them. `jig implement 12` in a terminal always starts a full run.

`jig implement 12` carries a ticket through its four stages (grill and plan, build, review, then deploy, verify and retro). Each stage has a fresh session, and you answer everything where you started.

- **From a terminal**, each stage is a conversation in that terminal. When you approve the move to the next stage, Claude Code closes and the next one opens.
- **From a Claude Code session**, that session does the grill and the plan. It then runs each later stage in the background, shows you the stage's report and passes your answer back.

Nothing moves on without your yes at a checkpoint. A finished stage, a handoff or running the command again isn't one. In the background, build, review, verify and retro run in Claude Code's auto mode, since nobody can answer a prompt there. Deploy keeps your own permission settings, so it may report that it was refused a command it needs. `jig implement 12` in a terminal then carries that stage on. Pushes and the pull request are made by the session you started in, after your yes, and it first checks what is already on the remote. A background stage is refused any command that mentions `git` and `push`, or `gh pr create`, even a harmless one such as `git stash push`. That stops a push by mistake, not one inside a script file.

**If it stops part-way**, run `jig implement 12` again, in a terminal or a session. It reopens a session that was cut off, or opens a fresh one if you closed the conversation yourself. It asks again only for a yes you hadn't given, and doesn't repeat a push or a pull request that already went out. If a report was lost, it prints the report again, also once the run is finished. If the run's worktree was removed, it opens a fresh session in the main checkout and says so.

**To move a ticket to a new session mid-stage**, for example when a session grows long, the session commits, updates the handoff and runs `jig free 12`. The next session's `stage.py start` then takes the run over with nothing to type. The freed session can't change the run or its code again, pass an answer on, push or open a pull request.

**If a session stopped without ending its stage**, the next session's `stage.py start` refuses to move the run. Type `override take-over <reason>` in the new session and have it run `start` again. The old session can't change the run after that, and a checkpoint that was waiting still waits.

| What you see | What to do |
|---|---|
| Codex stops before the review | `jig implement --host claude 12` carries on in Claude Code. Codex runs a ticket to the end of the build. |
| Codex says a guard refused `jig advance` | Jig's opt-in Codex guards refuse the commands that end a stage, so with them on a ticket can't leave the grill in Codex. Run `jig implement --host claude 12` and tell Claude to take the run over. |
| Codex can't run a stage in the background | Run `jig implement 12` in a terminal. |
| A Codex conversation stays open when its stage is over | Close it. Jig closes only Claude Code's. |
| The run can't be graded | A session's transcript is missing. Put it back, then run the command again. |
| A stage is still running | Wait, or stop the process it names, then run the command again. |
| Your yes is asked for again | The work got another commit after you were asked. Look at it, then answer again. |
| It says to commit files, and the session you started in can't | Run `jig implement 12` in a terminal and finish the stage there. |
| No push is offered | The pull request is already merged, it or the remote couldn't be read, the remote has commits yours doesn't, or the worktree's path has a semicolon, a pipe, `&&` or a line break in it. The message says which. |

## Unreleased

Nothing here is in a release, so do not rely on it.

- **Facts saved with each run (#190).** The Jig version, title, start and finish times, start and end commits and the workflow settings used, and each session's and subagent's tokens by model. Claude also proposes the kind of task, you confirm it, and a ticket run can't leave the grill without one, nor a spec run start without one. A run started before this reads as not recorded and carries on.
- **Opt-in Codex workflow (#69).** The verified subset of Jig from Codex alongside an existing Claude installation, with explicit enforcement limits. See [Hosts](#hosts).

## Commands

Each command and where it is explained.

| Command | What it does | Section |
|---|---|---|
| `./install.sh [--dry-run] [--backup] [--pack <folder>] [--owner yes\|no]` | Links skills, agents and hooks into `~/.claude` and registers the hooks. | [Install](#install) |
| `./update.sh [--dry-run]` | Moves the core to the latest release and reinstalls with your packs. | [Update](#update) |
| `./uninstall.sh [--dry-run]` | Removes what `install.sh` added. | [Remove](#remove) |
| `python3 scripts/doctor.py` | Checks hook registration and replays guarded calls. | [Check the guards](#check-the-guards) |
| `python3 ~/.claude/skills/setup-workflow/scripts/settings.py check` | Checks a repository's settings. | [Set up a repository](#set-up-a-repository) |

## The core skills today

| Skill | Use it to |
|---|---|
| `setup-workflow` | Write a repository's settings and verification skill skeleton. Also writes the `docs/agents/*.md` files Matt Pocock's engineering skills read. |
| `grilling` | Be interviewed in rounds until nothing is silently assumed. Claude looks facts up itself and asks you only for decisions, each with a recommended answer. |
| `grill-me` | Start a grill. |
| `grill-with-docs` | Start a grill that also keeps the glossary and ADRs up to date. |
| `domain-modeling` | Challenge terms against the glossary, settle vague words, check claims against the code, and write ADRs only for decisions that are hard to reverse, surprising and a real trade-off. |
| `codebase-design` | Use one vocabulary for design (module, interface, depth, seam, adapter, leverage, locality), keep code and infrastructure simple to change, and let the code explain itself. |
| `improve-codebase-architecture` | Scan a repository or an area for deepening opportunities, see them as an HTML report, and grill through the one you pick. |
| `comment-report` | Sort every comment in a repository or folder into Tautology, Excuse, Stale or Decision Record, and report what should replace each. It never edits. Based on a prompt Matt Pocock posted. |
| `ast` | Query the code index and read code structure as a syntax tree: who calls a function, what a module imports, which statuses exist. |
| `diagram` | Draw a graph file as a diagram, check a proof diagram against its plan diagram, or write a graph as Mermaid for a pull request. |
| `implement` | Build one piece of work from a spec or tickets. |
| `implement-spec` | Build a whole spec: implementer subagents work its tickets in parallel worktrees, driven by `drive.py`, and a merger joins them on an integration branch. |
| `review-change` | Review the changes since a ref along three axes (Standards, Spec and Correctness) in parallel fresh subagents. |
| `retro` | Keep a friction log during a run, then grade it, count the lookups and propose the few changes that would have prevented the costliest friction. |
| `grade-run` | Grade a run with a fresh grader and record it in the ledger. |
| `to-spec` | Turn the grilled conversation into a spec: each decision with its why and the alternative weighed, what was checked and needs nothing, and the test data needed. |
| `to-tickets` | Split a spec, plan or epic into tickets that can run in parallel, with blocking edges, a test per acceptance criterion and the folders each is likely to touch. |
| `teach` | Learn a topic, a codebase or Jig itself over several sessions. Claude keeps what you know in `~/.claude/teach/<topic>/`, out of every repository, and teaches Jig from its own docs. |
| `knowledge-map` | Keep an evidence-backed level per area of each project you work on, in `~/.claude/knowledge/<project>.md`. Claude explains more, and checks your understanding before acting or before text goes out under your name, where you don't yet know an area or your evidence has gone stale. `grilling` runs it, and `outbound-guard` warns when outgoing text names such an area. |
| `track-record` | See your own record across your work repositories as a local page in `~/.claude/report/`: merged PRs, reviews given, rework, knowledge-map breadth and grades, each number linked to its evidence. Also writes a CV-safe snapshot and asks for one line on why each PR mattered. |
| `tdd`, `diagnosing-bugs`, `prototype`, `triage`, `handoff`, `writing-for-agents`, `research` | Matt Pocock's skills, as he wrote them apart from a few renames. |

## Aims

1. **Code as documentation.** Answers come from names, types, tests and scripts, not from documents and comments that drift. A document is written only for what nothing executable can hold.
2. **Determinism.** A script answers a lookup the same way every time, and a check or hook enforces a rule. The agent is told less and proves more: every claim about code or a live system cites the script output or file line it came from.
3. **The AI does no more work than it needs to.** Scripts do the mechanical steps (fetching a ticket, rendering a transcript, writing the ledger), so the agent spends its tokens only on work that needs judgement. Workers and graders run on cheaper models.
4. **Improvement over time.** Every run ends with a retro and a grade. Each lesson becomes a script, a lint rule, a hook or a step addition before anyone considers a written rule. Good grades earn the agent more autonomy; bad ones take it away.

## Credits

This workflow stands on other people's work. Each borrowed skill keeps its licence and, where it was taken straight from upstream, an `upstream/` folder with that version, so changes from upstream are easy to carry in.

- **Matt Pocock**, [mattpocock/skills](https://github.com/mattpocock/skills) (MIT). The thinking half of the workflow is his: the grill (`grilling`, `grill-me`, `grill-with-docs`), `domain-modeling`, `codebase-design` and `improve-codebase-architecture`, the `to-spec` and `to-tickets` steps, `implement`, `implement-spec` and `review-change`, and `tdd`, `diagnosing-bugs`, `prototype`, `triage`, `handoff`, `writing-for-agents`, `research` and `teach`. `setup-workflow` grew out of his `setup-matt-pocock-skills`. His licence is in [LICENSE-mattpocock-skills](../LICENSE-mattpocock-skills).
- **Lauren Tan**, [pstack](https://github.com/cursor/plugins/tree/main/pstack) in cursor/plugins (MIT). The doing half follows her approach: scripts drive the mechanical steps so the agent only does what needs judgement. Two of her principles are the core's own ("build the lever" and "encode lessons in structure"), and the verification skill and the worker status (`PASS`, `ISSUES` or `BLOCKED`) come from pstack.
- **Jesse Vincent and Prime Radiant**, [Superpowers](https://github.com/obra/superpowers) (MIT). Superpowers gave the idea of building a workflow of my own as a set of skills. Nothing specific is taken from it.

The retro, the grader and the autonomy ladder are this workflow's own.
