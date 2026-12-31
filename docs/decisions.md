# Decisions

The choices that shape Jig, each with the reason it was made. Terms are defined in the [glossary](../GLOSSARY.md).

## Shape

### The core holds no organisation's facts

The core is generic. Anything specific to one person or organisation (its tracker, its release steps, its ticket style, its own skills) goes in a pack, which sits on top of the core. A check in the pack fails if any of its facts reach the core.

**Why:** the core can then be shared and reused as it is, and a pack can change without touching anyone else's workflow.

### Packs add to steps rather than wrapping skills

A project's settings list step additions: files or skills that a core skill loads when it reaches that step, such as a pack's grill questions or one project's deploy steps.

**Why:** a pack or project adds its rules without copying or wrapping a core skill, so a core update reaches everyone and nothing exists twice.

### One installed copy, settings per project

The core is installed once into `~/.claude`. Each repository keeps only its settings, in `.claude/workflow.json` or `.jig/workflow.json`. In a team repository that hasn't adopted the workflow, the settings are hidden with `.git/info/exclude` and never committed.

The Rust driver's binary is also installed once per user, in `~/.jig/bin` (#79). The run skills need it and stop without it (#128).

**Why:** one copy to update, and one person can use the workflow in a team repository without changing it for the team.

### Familiar skill names

Skills use Matt Pocock's names where he has one for the step (`grill-with-docs`, `to-spec`, `to-tickets`, `implement-spec`), and new names otherwise. The review is `review-change` because Claude Code ships its own `code-review`. Every skill forked from his names his licence and keeps his version in `upstream/`; the three that came in already changed by another project (`implement`, `implement-spec`, `review-change`) say they have no snapshot instead. A test enforces both.

**Why:** people who know his skills know these, and upstream changes are easy to diff and carry in.

## The local page

### React and Mantine (#187)

The page is React with TypeScript and Vite, styled with Mantine. Its colours live in one file, `ui/shell/theme.ts`, which a test holds to WCAG AA contrast in both themes.

**Why:** React was chosen over Svelte and server-rendered HTML for its accessible components, charts and 3D. Mantine brings accessible, themed components, so less is built by hand.

### `jig ui` serves the page from the binary (#187)

The server is hand-written on `std`, with `httparse` reading the request head, chosen over `axum` and `tiny_http`. Each connection gets a thread and carries one request; only so many are held at once, a connection that doesn't send its whole head in time is closed, and the head has a size limit. Only the route that sends words takes a body, read after the request's checks, by its `Content-Length` and up to 64 KB; no other route reads one. Release CI builds the page and Cargo puts it into the binary, so an installed `jig` needs no Node and no second download. No built file is in git. Where `install.sh` builds `jig` from source it builds the page first when npm is there; a `jig` built without the page works, and `jig ui` says how to build it.

**Why:** one local user needs no async runtime. `tiny_http` was used first and dropped: it reads a whole body before letting a request go, however large the body claims to be, and working round that let about a thousand requests without a key stop the command. And built files in git go stale and hide changes in review.

### A one-time code opens the page (#187)

`jig ui` listens on this machine only, on a free port, and opens a link with a code. The page swaps it for a cookie that scripts can't read and other sites can't send, and the code stops working. Each start makes a new key. Requests from another host name or origin, or that the browser marks as from another page, are refused, and no address takes a file path. Cookies ignore ports, so the browser also sends the key's cookie to any other server on this machine; so the cookie alone only reads ([an action needs a second key](#the-page-resumes-a-run-through-one-command-197)). The link, code included, is passed to the browser as an argument, so another user of this machine can read it in the process list.

**Why:** any web page the developer visits can send requests to a port on their machine, so being local isn't enough.

### The page resumes a run through one command (#197)

Every unfinished run's page has a Resume button. It makes `jig ui` run `jig resume --background <run>` and show what the command said. The page holds no workflow rule: the command decides, and its refusal is shown as given. One action runs per run at a time, the page never sends one again by itself, and what an action said is kept in memory only, until the run moves on without the page. The command runs in its own process group, so stopping `jig ui` leaves the stage running and its report saved.

A background resume passes no yes. It refuses the grill and plan phases, which need a conversation, spec runs, a host with no background mode, and a run held by a session that hasn't ended its stage and that `jig` can't reopen.

**Why:** the terminal and the page can't disagree when they share the command, and the developer is the only one who approves a checkpoint.

### Words sent from the page (#198)

The Sessions page sends words to a run's current session: a reply when it has ended its turn, an interjection while it works. One rule says which, or why neither with the terminal command, and the page and the command both ask it, so only a ticket's background stage on a host that reads input takes words.

- A question is a launch and its turn number, so words answer only the question the page showed. A stage an older `jig` started has no number and takes no interjection.
- A reply is `jig resume --background --answer <message> <run>`. It is never a yes to a checkpoint, and an agent's session can't run it.
- An interjection goes into the running stage's open input. The `jig` that started the stage passes it on, and closes the input after a result with nothing unread. Words still unread then are marked not read, and no later turn picks them up. A late one that starts another turn adds its answer to the report.
- Each message is a file with one state (sent, passed in, read, answered or missed), so a restart or reload loses nothing and nothing is sent twice. The page never sends words again by itself.

**Why:** the developer answers where they read, without opening the conversation in a terminal.

### Agents are kept out of the page (#197)

`jig ui` refuses to start when a host's session ID is set. `page-guard` refuses an agent's shell command that runs `jig ui`, and any tool call other than a file or message one whose text holds the page's address, its code, the cookie's name or the second key. No override lifts either. An action needs a second key as well as the cookie: the one-time link gives it to the page after `#`, which browsers never send, the page keeps it in the browser's storage for that address, and sends it in a header.

These are advisory. Each of these routes stays open:

- a script that runs `jig ui` with the session ID removed;
- `scripts/page_check.py`, which starts `jig ui` that way to check the page;
- reading the browser's files;
- reading the process list, which shows the link with its code;
- driving the screen;
- an agent tool that types into the developer's own terminal, which has no session ID;
- a command or request disguised so the guard doesn't recognise it, such as `eval "jig ui"`.

Another user of this machine who reads the link there and opens it first can resume runs. The developer is then refused, and told to stop `jig ui`.

**Why:** an agent that could press the button would act as the developer, and nothing on one machine under one user can fully stop it.

### Three panes and a session tree (#187)

The session list, the conversation and the details sit side by side. Each parent session lists its child sessions under it, each with its state, tokens and run time. The Claude allowance sits under the session list, and reads "not available" until something records a reading. Either side panel can be hidden, to give the conversation the width. Sessions aren't grouped by state. A state or task kind is always named in text.

**Why:** the developer picked this over a board with a column per state and a journal-style table, to see which session started which.

### The page is tested with Vitest, not a browser (#187)

Tests render the page in jsdom and check it with axe. jsdom can't measure contrast or layout, so contrast is tested from the colours. `scripts/page_check.py` runs axe in a real browser and takes narrow and wide screenshots; it is run by hand when a page changes, and is not one of the checks (#233).

**Why:** browser tests had slowed the developer's work before.

### The roadmap is read from GitHub on every load (#256)

The Roadmap page replaces a hand-updated release page. `jig ui` passes on one `gh` GraphQL reply and the page works out releases and the next ticket, with no cache or saved copy.

**Why:** a copy that someone has to rewrite goes stale.

### The page reads runs as the commands do (#193)

The Runs page gets what `jig runs` and `jig status --json` print, from the same code, and reads it again every two seconds. Nothing is cached or started. Filters live in the page's address.

`jig runs` counts each run's sessions as `working` or `waiting`, by the rule the session tree shows (#194): a session that ended is finished; one whose turn is over, or that asked the developer a question with no answer yet, is waiting; any other is working. A subagent whose turn is over is finished. The list reads saved events only, which are copied at stage end and when a run's sessions are read, so sessions of a stage in progress can be missing, and the page says so. A run whose state is unknown has no count.

**Why:** the page and the terminal can't disagree when they share the code. Reading the host's transcripts on every refresh would be current, but slower, and would tie the page to one host's files.

### A run's conversations are read from saved events (#194)

Reading a run's sessions first copies its new events, so `jig ui` writes to the run's event files and nothing else. Content from a session is treated as hostile: the page's policy lets it run and load only its own things, HTML shows as text, and a remote image is a link. Saved events hold each message's author, each edit's old and new text (16,000 characters in all, secrets removed) and no pasted images.

**Why:** a conversation holds whatever a tool or a web page put into it. Two layers, what the page draws and what the browser allows, mean one mistake isn't enough.

### An open conversation asks for what is new (#195)

An open conversation asks every two seconds for the events after the last one it has, and adds them at the end. When that event is no longer there, it gets the whole conversation again. New messages are announced politely, without moving focus, and the page follows them only while its reader is [at the end](#conversations-live-on-the-sessions-page-278); tool calls are not announced. A finished run's conversations leave out events later than its finish time, or its finish date where an old run saved no time. They stay in the event files. An old spec run that saved neither is shown whole.

**Why:** the Runs page already reads this way, so it needs no second kind of connection, and a lost one carries on by itself. Streaming would be up to two seconds quicker, but holds a connection open for each page.

### Conversations live on the Sessions page (#278)

The Sessions page lists every run in the order of `jig runs`. A run's row stands for its first session; the later ones sit under it in one flat thread, each named by its phases, because each is the run's next step rather than a child of the one before. Agents a session started sit under it, closed at first. A conversation keeps the address it had on its run's page, and choosing a session there opens it here. It opens at its newest message, unless its address names one.

The page reads the run list every two seconds, and the sessions of a run only while that run is open or holds the chosen session. A finished run is read once each time it is opened.

**Why:** this is the project's chat interface, so conversations need one home. Reading a run's sessions reads all of its saved events, which is too much to do for every run every two seconds.

## Scripts over prose

### Scripts drive the mechanical steps

In spec to PR, `drive.py` owns the order of the run: the ticket graph, worktrees, checks, merges, gates and records. The agent starts subagents and makes the judgement calls, and does what the driver prints. The run's state is one file, so any session can pick it up. Rust takes over this ownership [one command at a time](#where-a-change-belongs-rust-python-or-a-pack-71); `drive.py` keeps what hasn't moved.

**Why:** a script does the same steps the same way every time, costs no tokens, and can't skip a step it was told about.

### One module decides which tickets start (#65)

The Rust `schedule` module owns ticket eligibility, implementer slots and when stage A is over. It decides from the run's tickets and the implementer limit alone. `jig next` and `jig claim` both ask it, so what one offers the other accepts. A new rule about eligibility or slots adds a case to `tests/fixtures/schedule/cases.json` first.

**Why:** the rules can be tested without Git, processes or disk, and one scheduler can't disagree with itself.

### The skills stop without `jig` (#128)

The skills call `jig next`, `claim`, `report`, `checks`, `merge`, `status`, `brief` and `advance` directly, and `stage.py start` prints its brief through `jig`. The Python that made those decisions is gone. With no program, or one too old, `drive.py start` and `join` and `stage.py start` stop before they change anything and say how to install one. What stays in Python is listed under [`jig merge`](#a-merge-is-saved-before-it-is-made-140) and, for a ticket run, [`jig advance`](#a-checkpoint-waits-in-the-run-until-the-developer-says-yes-152).

- `jig --needs <n>` runs a command only if the program is new enough. Both sides hold the number, and it goes up when the skills start to rely on something a released `jig` doesn't do. A program that is too old answers it with the usage text and exit 2, which is what one from before the flag does.
- Python still writes the session marker and the agents file for the commands it keeps, so both languages render them until those commands move too. A test compares the two.
- Every release made by `release.sh` carries the binaries (#80, [below](#the-jig-binary-is-proven-before-it-is-switched-in-79)). One made on GitHub's website doesn't: its tag is already out before any workflow runs, so users who update to it have skills that stop. Never release there.

**Why:** a fallback would be a second scheduler, used only on the machines nobody tests.

### The driver builds each stage's brief (#108)

Each stage's session starts from a brief the driver puts together from the run's saved state, not from a handoff written by the model. The model's handoff carries only decisions and open questions, up to 2 KB. A brief prints its size and sources and is refused over 12 KB without an override.

**Why:** a model-written handoff loses some things and pads others, and nobody can see what a session loaded. A brief built from state is small, repeatable and auditable. The cost is that the driver must know where each part lives.

`jig brief <ticket> <stage or phase>` builds it, and `stage.py start` prints it. The `implement` skill's plan and verify templates own the headings it reads: `Changes`, `Tests`, `Must not change` and `Not tested`.

- The criteria and what is done are in the run's state (`criteria`, `done`), written by `stage.py criteria` and `done`. The plan comes from `<ticket>-plan.md`. A run from before #128 has all three in its handoff, so the brief falls back to that. A stage can't end until they are saved outside it.
- Every handoff section not used elsewhere stays in the brief under the handoff, so an older handoff loses nothing. A part found nowhere is listed as not recorded.
- The next phase's reference is included whole; grill, deploy and retro have no reference file, so their row of the `implement` skill's table stands in.
- Limits count bytes: 12,000 for the brief below its list of sources, which exits 3 when it is over and prints with `--oversized`; 2,000 for the handoff, checked by `--check-handoff`.

### Rewrite code meets an enforced standard (#107)

New code in the runtime rewrite is held to the ratchet: files up to 400 lines, functions up to 50, complexity up to 10, clippy pedantic, and no core module importing a host adapter. Only the judgement calls are written down.

**Why:** the old driver grew into scripts of a thousand lines because nothing stopped it. A check stays correct where prose drifts.

### A Rust driver, grown one command at a time (#72)

A single Rust package (`jig`, serde_json and regex, private modules) is the seed of the driver. Its first command is [`jig status`](#jig-status-reads-a-run-and-writes-nothing-73). `scripts/bench.py` times `jig`'s commands, the run and stage guards through their launcher, and the chain of hooks on one Bash call. It runs each case on fresh inputs and refuses to time one that fails or writes on a read-only case. It has no timing gate; `bench.py --check` runs in `check.sh` and CI with `cargo fmt`, `clippy -D warnings` and `cargo test`.

Reference run before the switch (i5-13600K under WSL2, Python 3.14, release build, 30 warm samples, warm medians). The one-process Python path was a prototype, since removed:

| Case | Python then | Python, one process | Rust |
|---|---|---|---|
| status, 10 / 1000 tickets | 167 / 176 ms, 10 processes | 37 / 39 ms | 0.5 / 4.1 ms |
| next, 10 / 1000 tickets | 112 / 114 ms, 7 processes | 37 / 39 ms | 0.5 / 4.1 ms |
| stage-guard Bash decision | 16–17 ms | 18 ms | 0.5 ms |
| all six PreToolUse hooks on one Bash call | 104–107 ms | | |
| peak memory | 13–22 MB | 13–18 MB | 2.5–7.5 MB |

Trade-offs: most of today's status and next cost is process launches, not work, so one Python process already cuts it by about four times with no new language. Rust cuts it a further 70 times at 10 tickets and 9 times at 1000, and makes the hook chain affordable, at the cost of a second language, a toolchain in CI and a port that must stay equal to the Python it replaces. The Python `status` also wrote (session marker, state file, lock, agents file) to join its session to the run; `jig status` only reads.

**Regression budget:** a replacement path is accepted only if its warm median is no slower than today's Python median for the same case on the reference machine, for each hook and for the whole PreToolUse chain. No machine-specific gate enforces it: run `bench.py` before switching a path over.

The run and stage guards met it before their switch (#141): warm medians of 1.4 to 2.1 ms through `jig`, against 16 to 21 ms for the Python guards.

The other six met it before theirs (#142), all eight now one hook: an ordinary Bash call takes 5.9 ms in two processes, where those six alone took 13 to 25 ms each. A push takes 32 ms, an edit that may add a comment 30 ms, and a write a pack adds 24 ms, because each starts Python.

`jig` reads events and saved state tolerantly, so input Python accepted can't turn a guard off: a lone surrogate becomes U+FFFD, NaN and Infinity become null, and anything nested past 100 levels becomes null (#141).

**Why:** the numbers separate launch cost from work, so the engine grows where it pays.

### `jig status` reads a run and writes nothing (#73)

`jig status <run>` shows a spec run or a single-ticket run from any worktree. `jig status`, `next` and `brief` only read; `drive.py join` signs a session into a spec run.

- It takes no lock, joins no run and reads no session ID, so looking never competes with work.
- `--json` carries `schemaVersion`, and adds what the text leaves out for a spec run: next actions and approvals. A single-ticket run shows its phase's approval only while a session is working on that phase: one that joined it and hasn't ended its stage. A session left behind at an earlier phase doesn't count. The version goes up when a field is removed or changes meaning, not when one is added.
- A saved run may carry a `version`; a run without one is format 1. A newer or malformed run is refused, never guessed at. The Rust command that first changes the format writes the number.
- Each module exports its `Command`, and `src/main.rs` lists it on one line of `COMMANDS`. A command answers with its text or a failure that has an exit code: 1 when it stops, 2 for wrong usage, or its own.

**Why:** a read-only command proves the Rust reader against real runs before anything in Rust writes one.

### What each session did is copied into the run (#189)

A run keeps its sessions' messages, tool calls and results in `<run>-events/<session>.jsonl`, one shared shape whatever the host, readable only by the user.

- Copied at every stage end and spec run step, and whenever `jig events` reads the run. Nothing is added to tool calls.
- A tool result is capped at 16,000 characters, keeping the start and the end. A sample of one machine's transcripts kept about 91% of result text at that size and 47% at 4,000. `jig events` prints the share kept, to check the figure. The input of a call that isn't a command or an edit is capped the same way, marked `[shortened]`. Messages and commands are kept whole.
- A result is saved as the transcript has it, reminders the app added included: cutting at a tag lost real output. A message keeps what was pasted and loses the app's closed reminder blocks.
- A message sent while Claude was working is saved. Task notices and messages the app marks as its own are not.
- Recognisable tokens, keys and passwords are replaced by `[removed]`, and Claude's thinking is left out. Pattern matching misses some secrets.
- The files sit outside the run's state, which the stage guard reads on every tool call.
- A turn is `finished` when Claude ends it with text, or with a tool result marked `toolEndsTurn`, which is how a subagent hands back its report (#193). Subagents copied before that have no `finished`.
- A transcript or row that can't be read is saved as a `gap`, so it is counted rather than missing silently.
- `--print` reads the events back, and `--follow` carries on as a session works (#192). Following and `--after` take one session, whose file only grows, so one event ID marks the place. Across a run, a session copied late can add events older than the last one printed, so a reader follows each session on its own.

**Why:** transcripts belong to the host and are cleaned up on its terms, and a run's history should outlive them without holding what it shouldn't.

### A launch is saved before the host starts (#77)

`jig grill "<idea>"` opens a grill in the terminal, or hands the same brief to the session it is called from. `jig launch <run> --role … --brief … --worktree …` runs one brief unattended and prints Jig events, one JSON line each. No skill calls either.

- **Host adapters.** `src/launch/` defines what a host must do (start, resume, find its saved sessions, read its output) and never names one. `src/hosts/` implements it for each host and hands them to the commands.
- **Launch record.** `launches/<launch>.json` in the run data is written before the host starts. Claude takes the launch ID as its session ID. Codex picks its own, so its session is found by the first line of the prompt, `Jig launch <id>`.
- **Lost reply.** Asking again finds the saved launch. It resumes the one session it finds, or gives back a result nobody read. A host that stops without reporting its session is checked for a saved one before the launch counts as failed. If the host is still running, or no single session is found, it stops and says what to check. It never starts a second session or changes host.
- **Is the host still running?** The record holds the host's process ID with its start time, boot and process namespace, so a reused ID doesn't count. Codex runs each command in its own namespace, so a launch made there can't be checked from outside: Jig stops and says so.
- **Unreadable records** are named and skipped, so one can't block every launch.
- **Choosing a host.** `--host`, then the only one installed, then a question. An unattended launch from a session stays on that session's host.
- **Unattended limits.** Codex runs read-only. Claude denies anything that would ask. Neither gets the starting session's ID, and Jig asks for no credentials: each host uses its own sign-in.
- **Jig events** carry `version`: `launched`, `session`, `message`, `action`, then one `finished` or `failed`.

Live on 2026-12-22, Claude Code 2.1.355 and Codex 0.179.0 on WSL2, in a throwaway repository:

| Checked | Result |
|---|---|
| Unattended launch of each host from a shell | works |
| Claude session launches Claude, and Codex, and gets each result | works |
| Reply lost on each host, then asked again | same session resumed, no duplicate |
| Codex session launches Claude (2026-12-23, `workspace-write`, network on, run data writable) | works |
| Codex session launches Codex (2026-12-23, same sandbox) | fails: the inner Codex can't write to its own home, and the launch is reported as failed |
| Codex session launches Codex, with the command approved outside the sandbox (2026-12-23) | works |
| `jig grill` in a terminal, each host | opens the host and reaches its folder-trust question |
| The grill conversation, and reopening it, each host, in a folder already trusted (2026-12-23) | works |
| The grill straight after answering the folder-trust question, each host (2026-12-23) | works: the first question appears |

**Why:** the reply is the part that gets lost, so the ID has to exist before anything can fail.

### One module opens every workflow (#82)

`jig grill`, `spec`, `tickets`, `implement-spec`, `review`, `retro` and `resume` open a skill through `src/workflow/`: in a terminal they start a host, and in a running session they print the same instructions for it. The instructions name the skill's file, the project's step additions and, for a run, the driver command that shows where it stands.

- **The saved run decides what is left**, never the session. `jig resume` reopens a session only when it was cut off before it closed and its stage isn't over. Otherwise it opens a fresh one, so stages keep fresh context.
- **One open session per run.** While a session `jig` opened is still running, no other opens for that run. When another takes over, the cut-off one is closed for good. A session `jig` didn't open can't be seen.
- **`jig spec` needs the grill itself**, so in a terminal it reopens the latest saved one and says which. A running session can't become another conversation, so there it uses its own and names the saved one.
- **Missing pieces stop first.** An unknown host, a skill or reviewing agent that isn't installed, or a transcript the grader would need stops the command before a host starts. The instructions tell a host that can't start fresh agents to stop rather than review its own work.
- **`jig gate` only reads.** It exits 3 while a checkpoint waits for the developer. Opening or resuming a run never counts as their yes.

**Why:** a developer who changes entry point part-way keeps the same approvals and evidence, and nothing is made or built twice.

### The `jig` binary is proven before it is switched in (#79)

`install.sh` puts the release's `jig` in `~/.jig/bin` through `scripts/binary.py`, with no Rust on the machine. `binaries.yml` builds it for Linux (static), on x86_64 and arm64; WSL uses the Linux one. There is none for macOS yet: its builds and tests are written but switched off while GitHub has no macOS runners free.

- **Three proofs, in order, before anything runs or moves:** the checksum in the release's `SHA256SUMS`; a GitHub attestation that this repository's `binaries.yml` built it on `main`, from the commit checked out, on GitHub's own runners; and `jig --version` naming that release. A failure exits 1, installs the rest and keeps the working binary.
- **Nothing to install is not a failure.** An unsupported platform, a release without binaries, no `gh`, a checkout between releases or a fork each get one line, and exit 0. On macOS that line says there is no binary yet and gives the command that builds one. A contributor who doesn't own the core runs `cargo build --release`.
- **The core's owner gets it built (#141).** Between releases `install.sh` runs `cargo build --release`, because the run and stage guards call `jig`. It replaces only a `jig` that was built from source or that Jig installed, and a failed build keeps the old one. The session-start sync never builds.
- **Only a clone of this repository, checked out at a release tag, downloads anything**, and never at session start: the sync hook passes `--no-binary`.
- `jig.sha256` beside the binary records what was installed, so a repeat install downloads nothing. With no record, a `jig` already there is left alone, and `jig doctor` reports it. With one, any file that differs from it counts as damaged, so the next install overwrites it, even one you put there yourself; `uninstall.sh` keeps it. `JIG_BIN_DIR` overrides the folder.
- **The binaries come before the tag (#80).** Every copy of `update.sh` already installed moves users to the highest `v*` tag as soon as it exists. So `release.sh` starts `binaries.yml` on `main` with the version as an input, checks the run built the release commit (`main` can move first), makes the installer's checksum and attestation checks on every file, attaches them to a draft release and publishes it. A draft has no tag; GitHub creates it, a lightweight one, when the draft is published. `main` moving after the build started changes nothing: the tag goes on the commit that was built.
- **Rerunning `release.sh` is the recovery.** A build of the same commit and version that has not failed is reused, and a draft of that version is replaced. After a publish that worked but reported a failure, it finds nothing to release.
- `release.sh` moves the `release` branch once the tag is out, and `move-release-branch.yml` does the same for a release made on the website. Both only fast-forward to the same commit, so whichever is second changes nothing.
- `binaries.yml` publishes nothing and holds no permission to. A pre-release tag is not a safe way to try it: `update.sh` takes the highest `v*` tag, so it would move everyone.
- `jig init` writes the project settings it can prove and asks for the rest by flag; the `setup-workflow` skill still covers everything else.
- `jig doctor` runs the Python checks and adds a fix to each problem. It reports guards as registered, answering a replay, and enforcing in a live session, and always calls the last one not proven.

**Why:** a checksum only proves the download matches the release page, so whoever can change that page can change both. The attestation ties the file to the workflow, to `main` and to the commit the tag points at. It can't name the tag, which doesn't exist yet when the file is built, so `jig --version` ties it to the release. Registration and replay both pass when a session never sends its events, so one word for all three would claim protection nobody checked.

### Jig slims before 2.0 (#158)

The upgrade from v1.9.0 and the `drive.py` and `stage.py` commands that only called `jig` are gone. Jig has one user, whose machines already run the Rust version.

- The skills call `jig` directly. A second name for a command has to be kept in step with it and tested.
- Accepted loss: with the opt-in Codex guards on, Codex can't end a stage.
- Two working rules, agreed on 24 December: at most 10 deliberate breaks a ticket, and a follow-up is dropped unless it stopped or broke real work or came up twice.
- Tightened on 28 December, when 68 open tickets were cut to 43: coming up twice no longer earns a new ticket. The rule is in the retro skill.

### A pack check reports, and Jig decides (#76)

`jig check <name>` runs one check from an installed pack and exits 0 only when it passes. The contract is in [pack-checks.md](pack-checks.md). No gate calls it.

- A check gets JSON on stdin and answers in JSON on stdout, so it can be written in any language. Rust owns the rules for a valid answer.
- There are three results: `pass`, `fail` and `needs developer`. A timeout, a crash, a nonzero exit or any answer outside the contract is not a pass, even after a `pass` was printed. An unknown field is refused, so a new field needs a new version.
- A check runs only if its pack is installed and the project lists it. Neither alone is enough: a repository can't bring its own code, and a pack can't add a check to every project.
- The command is a list of arguments, never a shell line. Checks run with the developer's own permissions and are not sandboxed.

**Why:** a pack's author knows the project's language, and a broken check that counted as a pass would open a gate.

### `jig claim` records a claim before it makes the worktree (#74)

`jig claim <run> <ticket>` decides, makes the branch and worktree, runs `worktreeSetup`, marks the ticket running, joins the calling session to the run and refreshes the agents file. A `worktreeSetup` command that outlives a crash isn't waited for, so the next try can start a second one in the same worktree.

- It holds the lock `drive.py` uses (`<run>-state.lock`) from the decision to the last save, so the two never write one run at once. Each run has its own lock. Git holds it too, so a retry waits for a Git command that outlived its claim.
- Before Git runs, the ticket gets a `claim`: the branch, worktree and commit it is about to make. The ticket stays pending, and the record goes when it is running. The field is optional and older readers ignore it, so the run format stays 1.
- A retry uses what it finds only if it matches that record exactly: the branch at that commit, or the worktree on that branch at that commit with no changes. If nothing was made, it starts again from the current integration tip.
- Anything else stops the claim and is named: changes, another commit or branch, a folder that isn't a worktree, or a branch or worktree with no claim on record. Nothing is deleted or forced.

**Why:** the state file and Git can't change together, so a crash between them has to leave enough to tell this run's unfinished work from the developer's.

### A report or a checks run can be stopped and tried again (#75)

`jig report` and `jig checks`, in `src/transition`, take a claimed ticket through its report and its checks.

- **A report is counted once.** The result is saved with a `reporting` record before anything is printed: the report's fingerprint and the status and fix count it led to. The record goes once the result is out. A retry that matches all three shows the saved result again; anything else is a new report. The same words reported twice, with nothing interrupted, count twice.
- A pending or merged ticket takes no report.
- **A tree is passed only by checks that finished on it.** The tree is taken off the run's `passedTrees` before they start and put back when they pass. It is not put back when a commit or an edit to a tracked file came in the meantime. Nothing else needs to be saved: an interrupted run leaves no pass, and the next one starts again.
- **The run's lock is not held while checks run,** since they can take minutes and other tickets need the run. The state is read again before the result is saved, so what others saved meanwhile is kept. Each worktree has a lock of its own (`<run>-checks-<ticket or integration>.lock`), held throughout: a second `checks` there waits, then finds the tree passed. `jig merge` and `drive.py cleanup` take it before the run's lock, always in that order. The helper that runs the checks holds it too, so a retry waits for one that outlived its command.
- `checks.py` runs the checks and reports each tree's result, and `compare.mjs` reports how a proof diagram differs. `jig` decides what either means, and a helper that can't answer is never a pass.
- `drive.py start` checks the base itself, before the run has a state, and saves the first `passedTrees`.
- `reporting` is optional and older readers ignore it, so the run format stays 1.

**Why:** a report or a checks run is where a session most often dies, and a fix counted twice blocks a ticket that had a try left.

### A merge is saved before it is made (#140)

`jig merge <run> <ticket>`, in `src/transition`, takes a ticket that passed through its approval, its squash commit and the checks on it. It exits 2 for a conflict and 3 when the developer has to approve.

- **The merge is worked out before anything moves.** `git merge-tree` gives the merged tree, or the files in conflict, without touching the worktree. It needs Git 2.38. A conflict therefore leaves nothing to reset.
- **The ticket gets a `merging` record before the worktree changes:** the ticket branch's commit, the integration commit it goes onto, the tree, the message, who approved it, and the merge commit once it exists. The status changes only when the checks have finished. The record then goes.
- **A rerun accepts only an exact match with that record.** If nothing was made, or the change was only staged, it starts again. If the branch is at that commit, it carries on from the checks. If the ticket's branch has changed since, it undoes the recorded commit and starts again. Anything else stops it and is named: another commit, a rewritten one, another branch, an edit to a tracked file. A commit whose save was lost is known by its parent, its tree and a message that still holds the saved one, whatever a commit hook put around it.
- **Only the commit on record is undone,** when the branch is at it and no tracked file has changed. The undo refuses to write over a file Git doesn't track, ignored or not. An untracked file that isn't in the way stays where it is. If the undo can't be done, the ticket keeps its status and its record, so the next try finishes the job and a failed check counts one fix.
- **Passing checks don't mean merged until the worktree is looked at again.** A commit or an edit made there while they ran stops the merge and stays where it is. The checks may have made the edit themselves, so the message says to commit it on the ticket's branch. A new commit on that branch, or a diagram that no longer allows the merge, undoes it.
- **Failing checks count even when tracked files changed.** `jig` can't tell an edit by the checks from one by the developer, so it puts them all in a `git stash` that names the commit, ticket and run. Then it undoes the merge and sends the ticket back. If the stash fails, everything stays as it was. Otherwise a formatter or a lockfile in the checks would block every ticket.
- **An approval is saved for a commit.** `approval` holds the commit the developer was asked about and whether they said yes. A rerun on it doesn't ask again. When the branch has changed it asks again, even with `--approved`, because that yes may be the old one. The gate's answer still comes from the grade ledger.
- **A report covers the commit it was made on,** saved as `reportedCommit`. When the ticket's branch has moved on since, the developer is asked at every level and told why. A merger's commit after a conflict doesn't ask for this, because the checks after the merge cover it. A `--approved` with no question before it still counts as the developer's yes.
- **The run's lock is not held while the checks run,** as for `jig checks`; the integration worktree's is, throughout. Meanwhile the ticket still reads as `pass`, so nothing behind it starts, and `next` lists it as ready to merge. Another merge or a `cleanup` waits. A report on that ticket is refused. `jig claim` cuts a new ticket from the commit before the merge, the last one that passed.
- An interrupted merge that left something holds up every other merge until it is finished.
- `merging`, `approval` and `reportedCommit` are optional and older readers ignore them, so the run format stays 1. The needed version went from 2 to 3: a `jig` with only #75 answers `merge` with its usage text and exit 2, which would read as a conflict.

**What stays in Python, and how it hands over safely:**

- `drive.py start` makes the integration branch and checks the base. No other command can use the run until it saves the state.
- `drive.py started`, `red`, `note`, `done`, `skip`, `diagram` and `cleanup` change the state under the run's lock, from the read to the save, and keep fields they don't know. `cleanup` takes each worktree's lock first.
- `drive.py gate` and `decide` ask the ledger and write the decision log, and change no state. `jig merge` calls them, so the gate and the log each have one owner.
- `checks.py` and `compare.mjs` report; `jig` decides.
- `stage.py` keeps the rest of a single-ticket run, listed under [`jig advance`](#a-checkpoint-waits-in-the-run-until-the-developer-says-yes-152).

**Why:** Git and the state file can't change together. The old merge committed, checked and then saved, so a kill in between stranded the ticket, and its undo was a hard reset of whatever was there.

### A checkpoint waits in the run until the developer says yes (#152)

`jig advance <ticket> <phase>`, in `src/transition/advance`, owns every rule for leaving a stage of a ticket run, and saves the move.

- **The state says what the run waits for.** `checkpoint` holds the phase that would start and `waiting` or `approved`. No field means nothing waits. `jig advance` exits 3 when it leaves one waiting.
- **Only the developer's yes, or their autonomy level, passes a checkpoint.** `--approved` is that yes. The rules come first, so the developer is asked only when the run is otherwise ready, and a valid handoff alone leaves it waiting. That yes is tied to the commit too.
- **A jump waits for every checkpoint between the two phases.** Going back, and `--reopen`, pass none: what was approved runs again. Leaving deploy has none.
- **A yes counts for one phase and one commit.** It is saved before anything else happens, so an interrupted move doesn't ask again. `waiting` holds the commit the developer was asked about, so a yes given after another commit moves nothing: `jig` says the work changed and asks again. Once the worktree is removed, the branch's last commit is compared instead. A run saved without the commit takes the yes as before.
- **A move is saved in one write** that ends the stage, drops the checkpoint and leaves an `advancing` record: the session, what was asked for, and what to print. The record goes once that is printed and the stats are saved. A rerun that matches it exactly prints it again. Anything else is judged as a new move, and a session whose stage ended is refused. The next session's `start` drops the record.
- **A reason flag is logged only when the move goes through,** after the yes is saved and before the move. A retry doesn't log it twice. A move that needed no yes can, if it was killed between the log and the save.
- The run's lock is held from the read to the save, while the project's `signedOff` command and `gh` run too, so that command must not write to the run.
- `checkpoint` and `advancing` are optional and older readers ignore them, so the run format stays 1. The needed version went from 3 to 4.
**What stays in Python, for a ticket run:**

- `stage.py start` creates the run, records its owner, and moves it into a new session's worktree. It shares two rules with `jig advance`: Codex stops at review, and work happens in the recorded worktree. A change to either goes in both.
- A session that stopped without ending is taken over only on the developer's typed `override take-over <reason>` (#168): its worktree may still be in use, so an agent can't decide that. The taken-over session is refused every tool.
- A session lets its own run go mid-stage with `jig free <ticket>` (#186), so a successor adopts it with nothing typed. It needs a clean worktree and an updated handoff, as a stage end does, moves no phase and is never a yes. It can't be undone: the freed session only writes the handoff and starts the next one, or, when `jig` opened it, ends. It passes no `--approved` or `--say` on, and leaves any push or pull request to the next session. A session can free only its own hold. The guard refuses a `jig free` command written with a session ID in front; it matches text, so it stops casual use and not a session set on evading it.
- `stage.py knowledge`, `criteria`, `done` and `stay` save what a session was told, and `finish` closes the run. They take the run's lock only for the save, to keep the [stats](#a-stage-end-saves-its-sessions-stats-93) saved since they read the state.
- `for_jig.py` answers `jig advance`: the pull request's state and last commit, none, or that it couldn't be read, the ledger's gate with its line in the decision log, the overrides log, and the stats.

**Why:** a run can only carry on by itself when one program decides that it may, and remembers the answer.

### The place a ticket was started asks every question (#78)

`jig implement <ticket>`, in `src/workflow/implement`, opens each stage of a ticket run in a fresh session, once `jig advance` has ended the one before. `jig resume` on a ticket run is the same code. The next step comes from the saved run and the launch records, never from a session's word, so running it again is the recovery.

- **In a terminal, a stage is a conversation.** Claude Code runs a `Stop` hook from `--settings` that marks the end of each turn. When the run says that session's stage is over, `jig` sends the process SIGTERM and opens the next stage. Codex has no such hook, so the developer closes it.
- **In a session, the later stages run in the background**, as turns of `claude -p`. A turn ends at a question, a checkpoint or a phase change. Its report is saved in the launch record, so running the command again prints it without another turn, also once the run is finished.
- **`--approved <phase>` passes on the developer's yes.** It must name the phase the run waits for, and `jig` makes the move for the stage's session. A background session is refused `--approved` itself. `--say` passes on any other answer, and is saved until the turn that read it ends.
- **A background build, review, verify or retro runs in auto mode,** because nobody can answer a prompt there. The mode is set for each turn from the phase. Each of these stages still starts only after the yes at the checkpoint before it. Deploy, and every conversation in a terminal, keep the developer's own permission settings.
- **A session whose stage is over may carry the run on.** `stage-guard` lets it run `jig implement`, `jig advance`, `git push` and `gh pr create`, each as one plain command: no second command, redirect or expansion, and no push flag beyond `-u` and `--force-with-lease`. The push and the pull request are allowed only when `git`, `-C`, `push`, `gh`, `pr` and `create` are written without quotes, because `outbound-guard` misses a quoted one. Edits stay blocked, and `outbound-guard` still asks. That guard splits a command at `;`, `|`, `&&` and line breaks, quoted or not, so a push from a folder with one of those in its name stays blocked.
- **A background stage can't push or open a pull request.** `stage-guard` refuses any shell command there that mentions `git` and `push`, or `gh pr create`, however it is written. `outbound-guard` would only ask, with nobody to answer, and it misses forms such as `bash -c 'git push'`. The words alone decide, so a few harmless commands are refused too, such as `git stash push`. No override lifts it: the session the ticket was started in makes the push and the pull request after the developer's yes. `stage-guard` knows a background stage by its launch record, as `jig advance` does. This stops a push made by mistake or habit. It is not a sandbox: a script file that pushes isn't covered. The developer wants automated pull requests later, so the rule sits in one place, `push_denial` in `src/policy/stage.rs`.
- **What went out is read from the remote**, so a rerun offers only the push or pull request that is missing. It offers nothing when the pull request is merged, when it or the remote can't be read, or when the remote holds commits the branch doesn't.
- **A stage whose folder is gone gets a fresh session in the main checkout,** since the host can't reopen the old one. It gets the stage's brief, the last report and any answer not yet read, and the old launch ends.
- `waiting` keeps the flags the stage gave (`with`), so a yes passed on later makes the same move.

**Why:** the developer had to start each stage and paste its brief. A yes that isn't tied to a phase and a commit can be spent on the wrong one.

Live on 2026-12-24, Claude Code 2.1.357 and Codex 0.179.0 on WSL2, in throwaway projects with a local remote and a stand-in `gh`. An agent played the developer, so this shows how `jig` handles a yes, not that a person gave one.

| Route | Result |
|---|---|
| Claude Code, from a session: grill to a finished retro, with a fix and a second review | works |
| Claude Code, from a terminal: the same. Each stage closed and the next opened with nothing typed but answers | works |
| Codex, from a terminal: grill to the end of verify, then the stop before review | works with Jig's Codex guards off. With them on, a ticket can't leave the grill (#153) |
| Left while a yes was pending, then run again (both hosts, in a terminal) | asks the same question again, and skips nothing |
| Stopped after an approved action, then run again (from a session) | no second session, and the report isn't lost |

Known gap: a Codex session can be recorded under its launch's ID instead of Codex's own. Its transcript isn't found then, so its stats aren't saved and the run can't be graded.

### A stage end saves its session's stats (#93)

`jig advance`, `stage.py finish` and `drive.py done` end by saving the calling session's tokens and timing in the run's state. `timing.py` and `cost.py` read those first, and the transcript of any session with none, so one run can mix both. Python does this, in the retro's `stage_stats.py`: it collects evidence and decides nothing.

- **An entry covers one session from its start,** with its subagents, on either host. A later stage end replaces it, so a session that spans several stages has one entry and is never counted twice. A run's other sessions each save their own. One that never ended a stage is read from its transcript.
- **The readers are the retro's own.** `timing.py` reads the transcripts as before, and what it found is saved before it is added up, so the reports come out the same. The run's other transcripts are read too, because a message a forked session repeats counts once.
- **It holds times, token counts, call IDs, and tool, script and step names.** No prompt, command or result. An agent's calls are packed into one string: the stage guard parses every run's state on each tool call.
- **The run's lock is not held while transcripts are read.** The state is read again before the save.
- **Nothing here stops a stage.** The stage has already ended. The transcripts are read in a separate process with a 30-second limit, and any failure is one warning.
- **Stats can stop short.** A session goes on after its last stage end. The timing and cost reports say by how much, or that there is no transcript to tell.
- Lookups list commands and paths, and grading needs evidence, so both still need the transcripts.
- `stats` is optional and `jig` keeps it, so the run format stays 1.

**Why:** a transcript belongs to the host, which can move, change or delete it. The run's record is ours.

### A run's worktrees go beside the repository (#129)

`drive.py` and `jig claim` put worktrees in `<main checkout>-worktrees`, or in the `worktreeFolder` setting. The path is worked out once, when the worktree is made, and saved in the run's state; every later step reads the saved path, so a change of folder never moves a run under way.

**Why:** the desktop app refuses edits in `.claude/worktrees` from any session that doesn't own the worktree, which stopped every implementer subagent.

### Where a change belongs: Rust, Python or a pack (#71)

Ask what decides the outcome, not which language is handiest. The table says where a change belongs once `jig` owns the decision; the next list says where one goes while Python still does.

| The change | Belongs in | Example |
|---|---|---|
| Decides what is allowed, what runs next or what survives interruption: transitions, scheduling, policy, locks, saved state, the CLI | The Rust driver | Decide whether a checked tree can merge |
| Translates a host's events or launches a session | The host adapter, in `src/hosts/` | Turn a Claude edit event into a policy request, and the decision into a reply |
| Collects evidence, answers a repeated lookup, renders a report or automates an occasional chore | Python by default, shipped with its skill | Count recurring lookups |
| Encodes one project's convention | That project's pack, in any language its check can run in | A Node check reports a migration that needs review |
| Works already, and only its speed is in question | The code there now, until a measurement says otherwise | The Node diagram tools stay |

Claims, scheduling, reports, checks, merges, a ticket run's stage moves, status, briefs, and every guard on a tool call are `jig`'s, so a change to those goes in Rust alone (#128, #75, #140, #141, #142, #152):

- **A guard or a rule it judges by goes in Rust:** the decision in `src/policy`, what it reads in `src/guard`. The one `jig guard call` hook runs it, so `hooks/hooks.json` gains no entry.
- **A new fact from a host's event goes with the guard that needs it:** for Claude, `src/hosts/claude` for the guards and `hooks/claude_events.py` for the hooks still in Python; for Codex, `scripts/codex_events.py`. Launching a session is already in `src/hosts/`.
- **A new rule about when a stage ends goes in Rust:** `src/transition/advance`. How a run starts and closes is still `stage.py`'s.
- **Where Python and Rust hold the same rule, change both.** That covers the two rules `stage.py start` shares with `jig advance`, spending an override (`hooks/override.py` and `src/guard`), and reading the git commands in a shell line (`hooks/claude_events.py`, for the public-push check, and `src/hosts/claude`).

In both cases:

- **Mixed work splits by authority.** A Python collector or a pack check reports evidence; the driver validates it and decides whether the gate opens.
- **Speed alone needs a measurement.** A move made for speed first meets the regression budget in [the Rust driver's entry](#a-rust-driver-grown-one-command-at-a-time-72).
- **A proposal names four things:** where it belongs; the deep module that hides the work, with its small public interface (the `codebase-design` skill has the vocabulary); the invariant it keeps or the result it returns; and a test through that interface.
- **A check that can run on every change goes in CI or the ratchet.** The ratchet already stops a core Rust module importing a host adapter. This entry covers only what needs judgement.

This rule is for Jig's own repository. Jig's retros load it through this project's step additions, so other projects never see it.

**Why:** a lookup and a rule can come out of the same friction, and in the wrong place a report starts opening gates or two languages decide the same thing.

### Which Python moves to Rust (#132)

Python that no other ticket covered, sorted by the rule above. `hooks/override.py` and `hooks/outbound-checks/` are settled with the guards (#141, #142), and the rest of `drive.py` moves in #146:

| Python | Decision | Reason |
|---|---|---|
| `rust_source.py` and `scip.py`, in `skills/ast/scripts/` | Stay | They answer lookups. Moving them would stop the Rust code index on a machine without `jig`, and add the `syn` and `scip` crates to the package's dependencies. No fault is known; look again if the parser misreads real code |
| `hooks/policy.py`, `hooks/claude_events.py` | Moved, with the guards | `policy.py` decided what is allowed, and moved to `src/policy/` in #141. What the guards need of `claude_events.py` moved to `src/hosts/` in #142; the rest stays for the context and brevity guards and the outbound checks |
| `hooks/resolve.py` | Stays for now | The drivers, the setup scripts and the Codex guard import it. It goes with the last of them |
| The guards on tool calls | Move: the run and stage guards in #141, the rest in #142 | They decide what is allowed, and six Python starts cost about 105 ms on each Bash call. No release has a macOS binary yet, so a moved guard on a Mac rests on a `jig` built by hand |
| `hooks/tidy.py`, `hooks/jobs.py`, `hooks/update-check.py` | Stay | Chores and reminders, not rules |

The guards move in two steps: the run and stage guards first, then the rest. The first step also changed `stage.py`, which asks `jig ended` whose stage is over, and the Codex guard, which asks `jig guard --judge`. In the second, `jig` took over one hook for every tool call. It starts Python only for the outbound checks packs ship as Python files and for `ratchet.py`'s comment parser, so each has one implementation.

The one hook also means one time limit: the host kills the whole chain, and with it every guard's answer. So all the Python the chain starts shares one 8-second deadline, counted from when `jig` starts, and a check that finds less time left gets less. `git` calls have no limit of their own, so a repository where they alone take 10 seconds still loses the answer (#142). A stopped helper is killed with every process it started. If it stops before saying whether a command writes and a pack declares writes, the command asks, so a broken Python asks on every command until it is fixed.

`context-guard.py` and `brevity-guard.py` stay in Python: they remind and never judge a call.

**Why:** a rule kept in two languages has to be changed twice, while a lookup decides nothing.

### One rule finds the settings, the session and the Claude home (#66)

`hooks/resolve.py` answers three questions: which settings file, which session, which Claude home. Both drivers, the setup scripts and the Codex guard ask it. Some code still works out the Claude home for itself, such as `override.py`, `hooks.py` and the track record. The Rust `repo` module follows the same rule, and the guards ask that.

- Settings come from the main checkout, in `.jig/workflow.json` or `.claude/workflow.json`. Two files that differ stop a command; a guard uses the `.claude` file and warns.
- The session is `--session`, then `JIG_SESSION_ID`, then `CLAUDE_CODE_SESSION_ID`.
- It lives in `hooks/` and starts no subprocess, because guards run it on tool calls.

**Why:** each hook held its own copy of the lookup, so a new location would have reached some guards and not others. A command can stop and ask, but a guard that stopped would switch protection off.

### The guard rules don't know which host asks (#67)

Three parts, in `jig` since #141 and #142:

- `src/hosts/claude` names Claude's tools, turns a call into facts, such as "commits in this folder", and writes the reply.
- `src/policy` decides from facts and returns a rule and a reason. It reads no file and starts no process. `stage.py` asks whose stage is over through `jig ended`, so the guard and the command can't disagree.
- `src/guard` gathers what a rule needs (the marker, the state files, the settings) and spends the developer's override.

A guard that fails still lets the call through, and leaves one line in `<claude home>/guard-errors.log`, naming the guard, the kind of error and the step. The line never quotes a prompt or a command. `hooks.json` registers a launcher, `hooks/jig-guard.sh`, which also lets the call through when `jig` is missing, too old or crashes. It logs each, warns on every prompt while `jig` is missing or old, and warns when it crashes. Codex denies instead. Which protections need the host's hooks and which the commands keep is in the [guide](guide.md#hosts).

**Why:** the guard and `stage.py` each held the stage rule, and had drifted: one crashed on a state the other accepted, and the guard refused the driver's own brief when Jig's path had a space.

### Each denial is logged, without the command (#191)

`jig guard` appends a line to `denials.jsonl`, in the overrides log's folder, where it settles each denial, as refused or as lifted by an override, and where a guard fails to answer. It keeps no command text. Codex's questions and prompts (`--judge`, `--typed`, `--not-typed`) aren't logged.

**Why:** rules can't be compared from the overrides log alone, which records only the denials someone lifted. That log keeps the first 300 characters of a command, which could hold a token, so this one keeps none.

### Every lesson becomes something executable

When a run shows a mistake, the retro first looks for a script, a test, a lint rule, a hook or a step addition that would have prevented it. A written rule is the last resort.

**Why:** a script or check stays correct, while prose and memory go stale without anyone noticing and cost context on every load.

### A ratchet for any lint rule

A rule is any command that prints one breach per line. The ratchet keeps a per-file baseline, fails when a count goes up, and never lets the baseline rise.

**Why:** the retro can add a rule to existing code without fixing every old breach first, and the count can only fall.

### What Codex 0.179.0 can enforce (#68)

Probed with `scripts/codex_probe.py --live` in unattended `codex exec` (`approval_policy=never`, `workspace-write`), stand-in hooks only, pinned to Codex 0.179.0. Interactive Desktop results are in the next entry.

| Guarantee | Claude hook it stands for | Codex 0.179.0 |
|---|---|---|
| Direct edits | docs-guard | enforced |
| Shell commands | inline-guard | enforced |
| Commits | git-guard | enforced |
| Pushes | git-guard | enforced |
| Outward approval | outbound-guard | unsupported |
| Session identity | stage-guard | advisory |
| Isolated grading | run-guard | advisory |
| Transcript access | context-guard | advisory |

- Reproduce: `python3 scripts/codex_probe.py` (offline table, nothing run), `python3 scripts/codex_probe.py --live --out table.md` (needs a Codex login; the login is copied, mode 0600, into a temporary `CODEX_HOME` for the run and removed after, and the table header shows the Codex version that ran). A run that fails, times out or never fires the hook is `unverified`, not `unsupported`. Sandbox limits can also stop an effect, so `enforced` means the hook logged a deny and the effect is absent, with no no-hook control run.
- Source for the hook interface: the [official Codex hooks page](https://developers.openai.com/codex/hooks). It treats tool hooks as a guardrail rather than a complete boundary, and hosted tools such as web search never reach them.
- A PreToolUse hook blocks `apply_patch` and Bash (deny by JSON or exit 2). `ask` is not supported: the call goes ahead, so any guard that asks the developer (outbound-guard) can only deny or allow on Codex.
- Session identity (`session_id`, `CODEX_THREAD_ID`), a subagent with a fresh context (`fork_turns:"none"`) and `transcript_path` exist, but Jig must choose to use them: advisory.
- Hooks need trust by hash. The probes pass `--dangerously-bypass-hook-trust` because the docs don't say where trust is stored; unattended runs need a way to pre-trust the real guards.
- Recommended first Codex scope: build and verify phases, with the ported git, edit and shell guards as Codex hooks; review, the PR and outward actions stay on Claude.
- Blocks unattended work: outward approval, until Codex supports `ask`; and hook trust, since a new or changed hook is skipped until trusted and the probes only ran by bypassing it.
- Open for #69: how to pre-trust hooks without the bypass flag; the transcript format is documented as unstable.

**Why:** a guarantee only counts as enforced when the host stopped the action and a probe showed it, so porting effort goes where it holds.

### Codex guards deny what they can't check (#69)

Tested in supervised Codex Desktop 0.179.0 sessions on WSL, December 2026: trusted hooks stopped edits, shell writes, commits and pushes, in the main session and in one read-only worker.

- Codex gets a short list of allowed calls. Anything else is denied and handed to the developer or Claude, since Codex can't ask.
- The registration holds a hash of the guards and the workflow scripts they trust, so an edited ledger or stage script stops Codex until the developer registers again.
- Unattended runs stay blocked until hooks can be trusted without the bypass flag.

**Why:** a guard that fails open looks the same as one that passed.

### References are checked

A test fails when a skill names a script, reference file, step file or skill that doesn't exist.

**Why:** a broken path in a skill fails silently at run time; a test catches it before then.

### A run's state is only what its saved file supports (#188)

`jig runs` gives each run one state: `in-session`, `waiting` (for the developer's yes), `ready` (needs a fresh session), `finished` or `unknown`. The five are on trial and worked out in `src/status/state.rs`. A spec run is `waiting` when `jig gate` would say so, worked out from its tickets, steps and autonomy level. It saves nothing that says a session has taken up its review, so it is never `ready`, and reads `unknown` between its tickets and its review unless it waits. It is `finished` without its optional explore step. `in-session` can include a session that died. What a run did not record is `null` in `jig runs` and shows as not recorded in `jig status`.

In `jig runs`, `checkpoint` is `null` or names what waits: `{"phase": …}` for a ticket run, `{"checkpoint": "merge", "ticket": …}` or `{"checkpoint": "pr-ready"}` for a spec run. It names the first only when several wait. `progress` is `{"merged": …, "tickets": …}` for a spec run and `null` for a ticket run.

**Why:** a page that steers runs must not show a guess as a fact.

## Spec to PR

### The spec and tickets are the plan

There is no separate plan file. The spec holds each decision with its why and the alternative weighed; each ticket holds its why, a test per acceptance criterion and the folders it is likely to touch.

**Why:** a second plan would repeat what the spec and tickets already say, and drift from them.

### The ticket graph is checked before any agent starts

The tickets are written once as a graph (id, blockers, likely folders) and validated: unique ids, known blockers, no cycles. Tickets whose folders overlap run one after the other.

**Why:** a bad graph fails cheaply, before any agent has spent tokens on it.

### Every worker ends with PASS, ISSUES or BLOCKED

On `ISSUES`, a fix agent runs and the checks rerun, at most twice. On `BLOCKED`, or a report with no valid status, that ticket and every ticket behind it stop; the rest carry on.

**Why:** the driver reads the result without an agent interpreting it, bounded retries keep cost down, and one stuck ticket doesn't stop the run.

### One squash merge per ticket

The driver squash-merges each ticket onto the integration branch, runs the checks there and undoes [that one commit](#a-merge-is-saved-before-it-is-made-140) if they fail. A merger agent runs only on a conflict.

**Why:** one commit per ticket keeps the branch readable, and most merges need no agent.

### Three fresh reviewers

`review-change` starts three reviewers in parallel, each with a fresh context: Standards, Spec and Correctness. Their raw reports are saved word for word for the grader.

**Why:** a reviewer that didn't write the code doesn't share its blind spots, and the grader reads what the reviewers said rather than a summary.

### Review comes before verify (#271)

A ticket run goes build, review, deploy, verify, retro, and the pull request opens after verify. Leaving verify saves the commit it proved. `gh pr create` for the run's branch and the retro are refused when code has changed since, in `src/transition/proved.rs`. The needed version went from 11 to 12.

- **Only files the ticket changes count,** so a rebase onto other people's work doesn't undo a proof. The root `docs/` folder and any README pass; skill text is code.
- **No flag skips the check:** `jig advance <ticket> verify` starts a new proof.

**Why:** review found defects after verify had called the criteria proven, so the proof described code that then changed. Reviewing first means the fixed code is proven once.

### The retro waits for the review's triage (#172)

`jig triage`, in `src/transition/triage.rs`, checks that every Spec and Correctness finding has a row, and that one breaking a criterion is fixed or left with a reason in its Why column. The needed version went from 7 to 8.

- **A left criterion finding is listed in the pull request body, not typed through (#229).** It replaces #172's typed `override leave-<finding>`: `jig triage` rewrites one `- Leaves` line per such finding in `<ticket>-pr-body.md`, where whoever reviews the pull request reads it. A written body file is checked again before the retro, and the outbound guard leaves those lines out of its word cap, so an unattended run is never pushed to cut them. A missing review still needs the typed `override no-review`. The needed version went from 9 to 10.

- **Only the `### Findings` block that ends each report is read,** and any other line in it fails. A defect written only above the block is not seen.
- **A triage file older than the review fails,** when the review has findings: finding numbers restart each review, so old rows would answer new findings.
- **`--reopen` at review or earlier renames the review and the triage file** to end `-before-reopen`: the work that runs again needs its own review. A reopen after review keeps them, since no review runs again.

**Why:** patterns for stray formats in free prose kept letting findings through, and a written rule was missed by the agent it bound.

## Trust

### A fresh grader reads only primary sources

A grader with no context grades each run from the transcript, the ticket, the diff and the reviewers' raw reports. It never sees the agent's own account of how the run went, and its scores are copied into the ledger word for word.

**Why:** an agent grading its own summary grades the story, not the work.

### Autonomy is earned, one ladder for every mode

Every project starts at level 0, where every checkpoint waits. Good grades earn level 1 (build, checks and merges run without stopping) and level 2 (spec to PR runs until an irreversible or outward action). The grill, the plan and outward actions always wait. The ladder is a table in `ledger.py`, which answers each gate and writes the ledger's text.

**Why:** autonomy follows evidence, and one table means the rules and the code can't disagree.

### Unasked decisions are logged

At every level, each decision made without asking adds a line to the run's decision log, and a skipped step stays on the step list with its reason.

**Why:** unattended work stays reviewable, and the grader can tell a chosen skip from a forgotten one.

### Effort is set per ticket and tuned from past ones

A ticket gets low, medium or full effort. Low and medium run in one session on the developer's `adhoc`, with no stages, grade or retro. Every level keeps the plan, the full checks and the developer's yes before a push. The levels live in the `implement` skill's `references/effort.md`, and a one-row record of each ticket is the evidence for moving a sort of work up or down.

- Risk and open decisions set the level, not size: #256 touched 26 files and still suited one session, because its design was settled.
- Changes to guards, approvals, security or merge rules are always full.
- `jig` doesn't know the level, so low and medium tickets have no saved stats. Add it there if they become common.

**Why:** #256 took about 8 minutes from go-ahead to commit, while the 12 full runs before it took 61 to 222 minutes each. It also skipped a look at the page, which cost a second pull request, so low and medium keep that step.

### Diagrams prove the work and then go

When a diagram kind covers a change, Claude draws a plan diagram before building and checks a proof diagram read from the code once it works. A mismatch stops that agent at every autonomy level, like a failing test, until the code is fixed or the developer agrees a new plan diagram. The graph files live in the run's data folder, never in the repository; only the result line and the merged diagram reach the PR.

**Why:** a mechanical check that the work matches the agreed plan earns trust in unattended runs with several agents, and diagrams kept in the repository would go stale.

A Rust module diagram (#125) is planned as a list of added and removed modules and dependencies, checked exactly in the crates it names, or, when it names none, in every crate, those added after the plan included. Code built only for tests, integration tests and benchmarks among it, is left out. The before graph is read from the base commit, so another branch's merged changes are never extras. A crate the graph can't fully read, or settings that differ from the plan's, make the proof unverified rather than matched. A proof stops counting once Rust or Cargo files change after it.

**Why:** a whole module graph is too large to write by hand as an expected graph, and a match from a graph with holes or from older code would prove nothing.

### Outward actions always wait

Posting a comment, creating an issue or opening a pull request needs the developer's yes, at every level. Hooks ask for it too.

**Why:** these are hard to take back and speak for the developer.

### A guard is lifted only by words the developer typed (#178)

The prompt hook's event doesn't say who wrote the prompt, and Claude's transcript has no row for it while the hook runs. So the hook holds the lifting words in the session's marker as `unconfirmed`, and the next tool call reads the rows added since and releases them only if one shows the developer typed them. Unknown marks or an unreadable transcript lift nothing, with a warning. No row yet leaves them held, with a warning that they are waiting; a later prompt doesn't drop them, the newest five are kept, and one row confirms one of them.

- The words count only at the start of a line, outside quotes, backticks and code fences, so a quoted deny lifts nothing. Refusing a brief or a message still reads them anywhere.
- Blocks the app or a paste adds to a prompt are dropped before reading it: reminders, tagged pastes, selected page elements and preview notes. Every block but a tagged paste ends at its last closing tag, as page markup or a session title may hold one. Words dropped with a block are said to be.
- A pasted or typed `adhoc` followed by the words jig's own denies follow it with lifts nothing, as a deny pasted from rendered text has lost its backticks.
- A brief `jig` opens a terminal stage with is marked as typed, so it is recognised by its first line.
- Codex marks who started a thread, not who wrote each prompt: the words count only in a thread the developer started.
- Another host gives its own row reader.
- Words sent from [`jig ui`](#words-sent-from-the-page-198) are marked by no row. When the developer presses Send, the page leaves a receipt in the session's marker, and the prompt hook lifts a guard only when the session is given that exact message, using the receipt up. The command leaves none, so the same words from an agent lift nothing, and words that are never read lift nothing.

- A headless or scripted Claude can be fed a row that claims a human wrote it. It is refused by its entrypoint: an SDK's, one inherited from a parent session, or an `sdk` prompt outside the desktop app. So an `sdk` prompt from any other front end, such as an editor extension, lifts nothing.

Routes left open: an agent that changes the environment a headless Claude starts in, to hide that it is one; a desktop prompt filled in by a link and sent by the developer, as nearly every desktop prompt carries the mark that would tell them apart; an agent driving a terminal; `claude` started with a brief as its argument; an agent's prompt inside a Codex thread the developer started; text pasted into a terminal without a paste tag; an agent that runs `jig`'s hook itself, or writes the marker or transcript.

Seen on real routes: typing in the desktop app and in a terminal, a session brief, `claude -p` and a scheduled prompt. Covered only by tests on made-up rows: a session message, a handed-off session, a wake-up, a session's report, a `jig` brief, a slash command, a prompt typed mid-turn and a Codex thread.

**Why:** an agent, a schedule or another session could otherwise lift a guard that exists to stop it.

### A run records what it ran on and what kind of task it was (#190)

A run's state holds its Jig versions (each with the phase it began at), task kind, title, times, start and end commits and the settings used, and its saved stats hold each agent's tokens by model. All are optional, so an older run reads as not recorded.

- The kinds (feature, fix, refactor, docs, chore) are on trial and listed once, in `run_facts.py`.
- The agent proposes the kind in the grill and the developer confirms it; a rule would guess.
- Size isn't saved: the commits and criteria give it.
- A spec run can't start without a kind and title: it has no gate later to ask for them.
- A title is one line of at most 200 characters.
- `jig advance` records the version too, when a stage moves within one session and no script starts it.
- A source build reads "built from source", so two source builds don't differ.
- The commits are where the branch left its base and its last commit, worked out again at each stage because a rebase moves the start.
- A branch rebased and merged with no stage in between keeps the pair recorded before the rebase. Commits added after that stage are missed, which is better than counting other people's. Others' commits still get in if no commit of the run's was recorded before the rebase, or a merged branch is later pulled up to main.

**Why:** runs are compared across versions, models and kinds, and most of this can't be added to an old run.

## Projects

### A verification skill per project

Setup writes each project a `verify-<project>` skill with a feature map. A feature's entry is filled in the first time a run touches it, and the retro keeps it current.

**Why:** runs stop exploring the same code again, and checking a change works becomes a known list of steps.

### The cheapest model that does the job

The grill and planning use the session's model. Workers, mergers and the grader use a cheaper one, and only judgement-heavy review uses the strongest. A project can override each role that `settings.py model` lists; the grader always runs on Sonnet.

**Why:** most of a run is mechanical or narrow, and tokens spent there buy nothing.
