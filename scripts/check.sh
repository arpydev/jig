#!/usr/bin/env bash
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
failed=()
case "$#:${1:-}" in
  0:) part=all shard=() ;;
  1:rest) part=rest shard=() ;;
  2:tests) part=tests shard=(--shard "$2") ;;
  *) echo "usage: check.sh [tests <K/N> | rest]" >&2; exit 2 ;;
esac

finish() {
  if [ ${#failed[@]} -gt 0 ]; then
    echo "FAILED: ${failed[*]}"
    exit 1
  fi
  echo "All checks passed."
  exit 0
}

export PATH="$HOME/.local/bin:$PATH"

for tool in ruff shellcheck; do
  command -v "$tool" >/dev/null || { echo "$tool is not installed: pipx install $tool (shellcheck: your package manager)"; exit 1; }
done

page=
if command -v npm >/dev/null; then
  if npm --prefix ui ci --loglevel=error && npm --prefix ui run build --silent; then page=built; else failed+=(ui); fi
else
  echo "npm is not installed: skipping the page's build and tests (https://nodejs.org)"
fi

if [ "$part" != rest ]; then
  python3 skills/setup-workflow/scripts/parallel_tests.py tests ${shard[@]+"${shard[@]}"} || failed+=(tests)
fi
[ "$part" != tests ] || finish

ruff check . || failed+=(ruff)
python3 skills/setup-workflow/scripts/ratchet.py check || failed+=(ratchet)
git ls-files -z '*.sh' ':!:**/upstream/**' | xargs -0 shellcheck || failed+=(shellcheck)

if [ -n "$page" ]; then
  npm --prefix ui test --silent || failed+=(ui)
fi

if command -v cargo >/dev/null; then
  cargo fmt --check || failed+=(rustfmt)
  cargo clippy --all-targets -- -D warnings || failed+=(clippy)
  cargo test -q || failed+=(cargo-test)
  python3 scripts/bench.py --check || failed+=(bench)
else
  echo "cargo is not installed: skipping the Rust checks and bench.py --check (https://rustup.rs)"
fi

if command -v npm >/dev/null; then
  (cd website && npm ci --loglevel=error && npm run build --silent && npm test --silent) || failed+=(website)
else
  echo "npm is not installed: skipping the website build and tests (https://nodejs.org)"
fi

finish
