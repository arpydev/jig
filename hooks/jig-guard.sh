#!/bin/sh
guard=$1
jig=${JIG_BIN_DIR:-$HOME/.jig/bin}/jig
[ "$PWD" -ef . ] || cd /
if [ -e "$jig" ] && [ ! -s "$jig" ]; then
  status=127
elif out=$("$jig" --needs 12 guard "$guard" --hook "$0" 2>/dev/null); then
  [ -z "$out" ] || printf '%s\n' "$out"
  exit 0
else
  status=$?
fi

subject="the $guard guard is"
[ "$guard" != call ] || subject="the guards are"

case $status in
  126|127)
    kind=Missing
    problem="no \`jig\` program runs from JIG_BIN_DIR or ~/.jig/bin, so $subject off" ;;
  2)
    kind=TooOld
    problem="the installed \`jig\` is too old, so $subject off" ;;
  *)
    kind=Crashed
    problem="\`jig\` crashed, so this was not checked" ;;
esac

home=${CLAUDE_HOME:-$HOME/.claude}
log=$home/guard-errors.log
{
  mkdir -p "$home"
  if [ -f "$log" ] && [ "$(wc -c <"$log")" -gt 64000 ]; then : >"$log"; fi
  printf '%s %s-guard gave no answer: %s at run-jig\n' "$(date -u +%Y-%m-%dT%H:%M:%S+00:00)" "$guard" "$kind" >>"$log"
} 2>/dev/null

if [ "$kind" = Crashed ] || [ "$2" = prompt ]; then
  printf '{"systemMessage": "Jig: %s. Run update.sh in the Jig checkout, then scripts/doctor.py."}\n' "$problem"
fi
exit 0
