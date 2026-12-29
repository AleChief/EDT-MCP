#!/usr/bin/env bash
# jvm-crashes.sh — collect the crash reports the JVMs of a run left behind and name the crashed processes.
#
# EDT renders forms in a separate JVM. When that one crashes, EDT keeps running and the tool answers without a
# picture or bounds, so the tests stay green (issue #1688). The JVM leaves hs_err_pid<pid>.log in its working
# directory, or in /tmp when it cannot write there. A process that ended with abort() may leave no report.
#
# USAGE.  jvm-crashes.sh <destination> <folder>...
# Moves the reports found directly in the folders to the destination, which is created only when there is one, and
# prints a warning for each. A crash does not fail the step: the verdict stays with the tests.
set -uo pipefail

dest=${1:?destination}
shift
found=0
while IFS= read -r -d '' report; do
  found=$((found + 1))
  mkdir -p "$dest"
  # The first line with a signal or an internal error, the frame below "Problematic frame:", and the main class.
  what=$(sed -n 's/^#  \([^ ].*\) at pc=.*/\1/p; s/^#  \(Internal Error.*\)/\1/p; s/^# \(Out of Memory Error.*\)/\1/p' "$report" | head -n 1)
  frame=$(sed -n '/^# Problematic frame:/{n;s/^# *//p;q}' "$report")
  process=$(sed -n 's/^java_command: \([^ ]*\).*/\1/p' "$report" | head -n 1)
  echo "::warning title=A JVM crashed during the tests::${process:-unknown process}: ${what:-unknown reason}${frame:+ in $frame}. Report: $(basename "$report")"
  mv "$report" "$dest/"
done < <(find "$@" -maxdepth 1 -name 'hs_err_pid*.log' -print0 2>/dev/null)
[ "$found" -gt 0 ] || echo "[crash] no JVM crash report"
exit 0
