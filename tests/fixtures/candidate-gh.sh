#!/usr/bin/env bash
set -euo pipefail

if [ "$1 $2" = "release download" ]; then
  while [ "$1" != --dir ]; do shift; done
  cp "$CANDIDATE"/* "$2"
  exit 0
fi
args=()
for arg in "$@"; do
  case "$arg" in refs/heads/main) arg="$GITHUB_REF" ;; esac
  args+=("$arg")
done
exec "$REAL_GH" "${args[@]}"
