#!/usr/bin/env bash
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
failed=()

python3 skills/setup-workflow/scripts/parallel_tests.py tests || failed+=(tests)
ruff check . || failed+=(ruff)
git ls-files -z '*.sh' ':!:**/upstream/**' | xargs -0 shellcheck || failed+=(shellcheck)

if [ ${#failed[@]} -gt 0 ]; then
  echo "FAILED: ${failed[*]}"
  exit 1
fi
echo "All checks passed."
