# Pack checks

A pack check is a program in your [pack](guide.md#packs) that looks at a project and answers `pass`, `fail` or `needs developer`. Write it in any language: `jig check <name>` runs it, reads its answer and decides what counts.

`jig check` is not in a release yet. To try it, build it in Jig's folder with `cargo build` (this needs Rust) and use `target/debug/jig` wherever this page says `jig`. Packs without checks work as they always have.

## Write one in Python

This check says a project needs a `CHANGELOG.md`.

1. Copy Jig's `scripts/pack_check.py` into your pack's `checks/` folder. It needs Python 3.8 or later and nothing else.

2. Write `checks/changelog.py` beside it:

   ```python
   import sys
   from pathlib import Path

   from pack_check import answer, failed, needs_developer, passed


   def check(request):
       log = Path("CHANGELOG.md")
       if not log.exists():
           return failed("there is no CHANGELOG.md")
       if "BREAKING" in log.read_text(encoding="utf-8"):
           return needs_developer("the changelog has a breaking change", "CHANGELOG.md")
       return passed("the changelog has no breaking change")


   if __name__ == "__main__":
       sys.exit(answer(check))
   ```

   The first argument is the summary. Any others are details, one line each.

3. Name the check in the pack's `pack.json`:

   ```json
   {
     "checks": {
       "changelog": { "command": ["python3", "{pack}/checks/changelog.py"], "timeoutSeconds": 10 }
     }
   }
   ```

4. Install the pack once, from Jig's folder: `./install.sh --pack <pack folder>`.

5. List the check in the settings of each project that uses it (`.claude/workflow.json`), beside what is already there:

   ```json
   { "packChecks": ["changelog"] }
   ```

6. Run `jig check changelog` anywhere in the project. Without a `CHANGELOG.md` it prints this and exits 1:

   ```text
   changelog: fail: there is no CHANGELOG.md
   ```

Try all three results before you rely on it, and make the check crash once to see what that looks like.

The same check in [Python](../tests/fixtures/pack-checks/python/checks/migrations.py) and in [Node](../tests/fixtures/pack-checks/node/checks/migrations.mjs) shows what another language has to do. Jig's tests run one suite against both.

## The contract

### `pack.json`

| Field | Meaning |
|---|---|
| `command` | The program, then its arguments. Each reaches the program exactly as written: there is no shell, so `$HOME`, `*` and `;` mean nothing. `{pack}` becomes the pack's folder. |
| `timeoutSeconds` | Optional. A whole number from 1 to 3600; 60 if left out. |

A program named without a slash is found on your `PATH`. Any other path must start with `{pack}/` or be absolute. Write `{pack}/` before your script too: a relative argument means a file in the project, not in the pack.

Jig doesn't install what a check needs. If `python3` or `node` is missing, the check doesn't pass, and the message names the program.

### What the check gets

- **Working directory:** the top of the worktree `jig check` was run in.
- **Environment:** yours, unchanged.
- **stdin:** one JSON object, then end of file.

  ```json
  { "version": 1, "check": "changelog" }
  ```

  `check` is the name in `pack.json`, so one program can serve several. Refuse a `version` you don't know: print why on stderr and exit nonzero.

### What it answers

On **stdout**, one JSON object and nothing else, up to 64 KB. A program your check runs shares its stdout, so send that output to stderr; `pack_check.py` does this for you.

```json
{ "version": 1, "result": "needs developer", "summary": "the changelog has a breaking change", "details": ["CHANGELOG.md"] }
```

| Field | Meaning |
|---|---|
| `version` | `1` |
| `result` | `pass`, `fail` or `needs developer` |
| `summary` | One line of text |
| `details` | Optional. A list, each item one line of text |

Any other field is refused, so a misspelt one can't go unnoticed. So is a field given twice.

Exit 0 whenever you have an answer, `fail` included. A nonzero exit means the check itself broke.

**stderr** is for diagnostics. Jig shows the last 4 KB under the answer.

### What `jig check` does with it

| Exit code | Meaning |
|---|---|
| 0 | `pass` |
| 1 | `fail` |
| 2 | `jig check` was called wrongly |
| 3 | `needs developer` |
| 4 | No valid answer |

Exit code 4 covers everything else: a check that isn't set up, can't start, times out, exits nonzero or answers outside this contract. None of these is ever a pass, even if the check printed `pass` first.

A check has finished when it has exited and nothing it started still holds its output open. At the timeout, Jig stops the check and the processes it started. A process that moved itself to its own session or process group is beyond its reach; Jig says one may still be running if it holds the output open. Stopping `jig check` itself, with Ctrl-C or `kill`, leaves the check running with no timeout: stop the check yourself.

## What a check is allowed to do

**A check is not sandboxed.** It runs with your own permissions: it can read, change and delete any file you can, use the network and see your environment variables. Install only packs you trust, and read a pack's checks before you install or update it.

Two things must both be true before a check runs. You installed its pack, and the project lists it in `packChecks`. So a repository you clone can't bring a check of its own, though it can ask for one from a pack you already trust. If two installed packs have a check with the same name, neither runs.
