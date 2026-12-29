#!/usr/bin/env bash
# stop-edt.sh — stop the EDT a workflow started under xvfb-run, with everything it started, and check that it is gone.
#
# The pid a step gets for `xvfb-run ... eclipse ... &` is the xvfb-run script. A signal sent to it ends the script
# alone and leaves EDT, its WebKit helpers and Xvfb running. The script cleans up after itself (Xvfb, its temporary
# folder) when its command ends, so it is EDT's JVM that is stopped here.
#
# USAGE.  stop-edt.sh "$edt_pid"
# An empty pid means that EDT was never started. Leftovers are killed and named in a warning; the step stays green,
# because the verdict of the job is made before EDT is stopped.
set -uo pipefail

root=${1:-}
if [ -z "$root" ] || ! kill -0 "$root" 2>/dev/null; then
  echo "[edt] nothing to stop: EDT was not started or has already exited"
  exit 0
fi

# A process and all it started, parents first.
tree() {
  local child
  echo "$1"
  for child in $(pgrep -P "$1"); do tree "$child"; done
}
# Which of the processes listed in $1 still run, one per line.
running() { ps -o pid=,stat=,comm= -p "$(tr '\n' ',' <<<"$1" | sed 's/,$//')" | awk '$2 !~ /^Z/ { print $1, $3 }'; }

all=$(tree "$root")
# The first java below the script is EDT; one further down is a worker of EDT.
jvm=$(running "$all" | awk '$2 == "java" { print $1; exit }')
echo "[edt] stopping EDT (pid ${jvm:-not found}):"
running "$all"
kill "${jvm:-$root}" 2>/dev/null

for _ in $(seq 1 "${EDT_STOP_SECONDS:-30}"); do
  [ -n "$(running "$all")" ] || { echo "[edt] stopped, nothing left running"; exit 0; }
  sleep 1
done
left=$(running "$all")
echo "::warning::EDT did not stop by itself; killed: $(tr '\n' ' ' <<<"$left")"
# shellcheck disable=SC2046 # a list of pids
kill -9 $(awk '{ print $1 }' <<<"$left") 2>/dev/null
exit 0
