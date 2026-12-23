#!/usr/bin/env bash
# Cut the next Jig release from main: work out the version and notes, confirm, build, then publish and tag.
#
# Usage: ./release.sh [--major] [--dry-run] [--yes]
#
# The version comes from the commit titles since the last vX.Y.Z tag (merges ignored):
#   every title starts with "Fix" -> patch (1.0.0 -> 1.0.1)
#   anything else                 -> minor (1.0.0 -> 1.1.0)
#   --major                       -> major (1.4.2 -> 2.0.0), only ever by hand
# The notes are those titles, oldest first. It shows both and asks before changing anything;
# --yes skips the question (needed without a terminal), --dry-run stops after showing them.
# Main must not be behind origin/main; commits not yet pushed are pushed first. binaries.yml builds this commit,
# scripts/binary.py proves the files, and a draft release gets them. Publishing it creates the tag, so update.sh
# never sees a version without its files. Rerun after any failure: a finished build is reused, a leftover draft replaced.
set -euo pipefail

core="$(cd "$(dirname "$0")" && pwd)"
major=0
dry=0
yes=0
while [ $# -gt 0 ]; do
  case "$1" in
    --major) major=1; shift ;;
    --dry-run) dry=1; shift ;;
    --yes) yes=1; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

g() { git -C "$core" "$@"; }
stop() { printf '%s\n' "$@" >&2; exit 1; }
cd "$core"

branch="$(g rev-parse --abbrev-ref HEAD)"
[ "$branch" = main ] || { echo "releases are cut from main; you are on $branch" >&2; exit 1; }
g fetch --quiet --tags origin
behind="$(g rev-list --count HEAD..origin/main)"
[ "$behind" = 0 ] || { echo "main is $behind commit(s) behind origin/main; pull first" >&2; exit 1; }
ahead="$(g rev-list --count origin/main..HEAD)"
head="$(g rev-parse HEAD)"
if g rev-parse --quiet --verify origin/release >/dev/null && ! g merge-base --is-ancestor origin/release HEAD; then
  stop "the release branch has commits that main does not, so it can't move to this release; sort that out first"
fi

last="$(g tag -l 'v[0-9]*.[0-9]*.[0-9]*' --sort=-v:refname | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -n 1 || true)"
if [ -n "$last" ]; then
  titles="$(g log --no-merges --reverse --format=%s "$last..HEAD")"
else
  titles="$(g log --no-merges --reverse --format=%s HEAD)"
fi
[ -n "$titles" ] || { echo "nothing to release: no commits since $last"; exit 0; }

IFS=. read -r x y z <<< "${last#v}"
x="${x:-0}"; y="${y:-0}"; z="${z:-0}"
if [ "$major" = 1 ]; then
  next="v$((x + 1)).0.0"
elif ! grep -qvE '^Fix(es|ed)?( |$)' <<< "$titles"; then
  next="v$x.$y.$((z + 1))"
else
  next="v$x.$((y + 1)).0"
fi
notes="$(printf '%s\n' "$titles" | sed 's/^/- /')"

echo "Release $next (last: ${last:-none})"
[ "$ahead" = 0 ] || echo "Also pushes $ahead unpushed commit(s) on main."
echo
echo "$notes"
echo

[ "$dry" = 1 ] && exit 0

releases="$(gh release list --limit 100 --json tagName,isDraft --jq '.[] | [.tagName, .isDraft] | map(tostring) | join("|")')"
drafts="$(grep -cxF "$next|true" <<< "$releases" || true)"
[ "$drafts" = 0 ] || echo "Replaces $drafts draft(s) of $next already on GitHub."

if [ "$yes" = 0 ]; then
  [ -t 0 ] || { echo "no terminal to confirm on; rerun with --yes" >&2; exit 1; }
  read -r -p "Push, build and publish $next? [y/N] " answer
  case "$answer" in [yY]*) ;; *) echo "stopped; nothing changed"; exit 1 ;; esac
fi

[ "$ahead" = 0 ] || g push --quiet origin main

runs="$(gh run list --workflow binaries.yml --commit "$head" --branch main --event workflow_dispatch \
  --json databaseId,status,conclusion,displayTitle \
  --jq '.[] | [.databaseId, .status, .conclusion, .displayTitle] | map(tostring) | join("|")')"
run="$(awk -F '|' -v title="Binaries $next" \
  '$4 == title && ($2 != "completed" || $3 == "success") && !n++ { print $1 }' <<< "$runs")"
if [ -z "$run" ]; then
  url="$(gh workflow run binaries.yml --ref main --raw-field "version=$next")"
  run="${url##*/}"
  [[ "$run" =~ ^[0-9]+$ ]] || stop "started the build, but gh didn't say which run it is; rerun in a minute to carry on with it"
fi
viewed="$(gh run view "$run" --json headSha,url --jq '[.headSha, .url] | join("|")')" ||
  stop "can't read build $run. Nothing is tagged. Rerun to carry on with it."
IFS='|' read -r built url <<< "$viewed"
[ "$built" = "$head" ] || stop "$url builds $built, not $head: main moved." \
  "Nothing is tagged. Pull, then rerun."
echo "building  $url"
gh run watch "$run" --interval 15 --exit-status >/dev/null || true
result="$(gh run view "$run" --json conclusion --jq '.conclusion')"
[ "$result" = success ] || stop "$url: ${result:-not finished, or gh lost contact}." "Nothing is tagged. Look there, then rerun."

files="$(mktemp -d)"
trap 'rm -rf "$files"' EXIT
gh run download "$run" --name candidate --dir "$files" ||
  stop "can't download the files of $url. Nothing is tagged. Rerun; if they expired, delete that run first."
python3 scripts/binary.py verify "$files" "$next" "$head" || stop "Nothing is tagged. To build again, delete $url, then rerun."

for ((; drafts > 0; drafts--)); do gh release delete "$next" --yes; done
gh release create "$next" "$files"/* --draft --target "$head" --title "$next" --notes "$notes" >/dev/null ||
  stop "can't make the draft release. Nothing is tagged. Rerun."
gh release edit "$next" --draft=false >/dev/null ||
  stop "can't tell whether $next was published. Rerun: it carries on, or says there is nothing to release."
g fetch --quiet --tags origin || stop "$next is published, but fetching its tag failed. Check it is at $head."
tagged="$(g rev-parse --quiet --verify "$next^{commit}" || true)"
[ "$tagged" = "$head" ] || stop "$next is not at $head but at ${tagged:-no tag}. Check the release on GitHub now."
g push --quiet origin "$head:refs/heads/release" || stop "$next is published, but the release branch did not move. Run:" \
  "  git -C $core push origin $next^{commit}:refs/heads/release"
echo "released  $next"
