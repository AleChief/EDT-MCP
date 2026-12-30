#!/usr/bin/env bash
# stop-edt.sh — stop the EDT a workflow started under xvfb-run, with everything it started, and check that it is gone.
#
# A signal sent to the pid of `xvfb-run ... eclipse ... &` ends the script alone and leaves EDT, its WebKit helpers
# and Xvfb running. So the launch step marks what it starts instead: it runs `setsid xvfb-run ...` with
# EDT_SCOPE=<a fresh uuid>. Every process below inherits the mark, and every process below stays in the new session
# unless it starts one of its own. A process is EDT's when it carries the mark, or when it is in a session whose leader
# carried the mark when this script started: the session also holds a helper started with another environment, and a
# process left without a parent. A process that is neither is never signalled, so a pid used again by another program
# is safe. EDT's JVM is stopped first; xvfb-run then cleans up after itself (Xvfb, its temporary folder).
#
# USAGE.  stop-edt.sh "$edt_scope"
# An empty mark, or a mark no process carries, means that EDT was never started or has already exited. Leftovers
# are killed and named in a warning; the step stays green, because the verdict of the job is made before EDT is
# stopped.
set -uo pipefail

scope=${1:-}
sessions=" "  # the sessions of EDT, as " sid sid ... "

# Whether process $1 carries the mark. grep reads the file itself: a pipe into `grep -q` may fail under pipefail
# when grep stops reading early, and a file of another user's process is not readable.
carries() { grep -qzxF "EDT_SCOPE=$scope" "/proc/$1/environ" 2>/dev/null; }
# The session of process $1: the fourth field after the name, which may itself hold spaces and parentheses.
session() { sed 's/.*) //' "/proc/$1/stat" 2>/dev/null | awk '{ print $4 }'; }
# Whether process $1 is EDT's.
ours() { carries "$1" || { local sid; sid=$(session "$1"); [ -n "$sid" ] && [[ $sessions == *" $sid "* ]]; }; }
# The live processes of EDT, as "pid ppid name", one per line. One pass reads the list of processes first, so a
# process started during the pass, once its parent has gone, can be missed: see remaining().
marked() {
  local pid ppid sid name
  [ -n "$scope" ] || return 0
  ps -e -o pid=,ppid=,sid=,stat=,comm= | awk '$4 !~ /^Z/ { print $1, $2, $3, $5 }' |
    while read -r pid ppid sid name; do
      if [[ $sessions == *" $sid "* ]] || carries "$pid"; then echo "$pid $ppid $name"; fi
    done
}
# Signal $1 to the pids that follow, each only if it is still EDT's.
signal() {
  local sig=$1 pid
  shift
  for pid in "$@"; do
    ours "$pid" && kill "-$sig" "$pid" 2>/dev/null
  done
}

# A session counts only when its leader is alive and carries the mark now, so a session of another program never does.
if [ -n "$scope" ]; then
  for sid in $(ps -e -o pid=,sid= | awk '$1 == $2 { print $1 }'); do
    carries "$sid" && sessions+="$sid "
  done
fi
all=$(marked)
if [ -z "$all" ]; then
  echo "[edt] nothing to stop: EDT was not started or has already exited"
  exit 0
fi
# EDT is the java whose parent is no java; a java below it is a worker of EDT.
jvm=$(awk 'NR == FNR { name[$1] = $3; next } $3 == "java" && name[$2] != "java" { print $1; exit }' <(echo "$all") <(echo "$all"))
echo "[edt] stopping EDT (pid ${jvm:-not found}):"
echo "$all"
# shellcheck disable=SC2046 # a list of pids
signal TERM ${jvm:-$(awk '{ print $1 }' <<<"$all")}

# Milliseconds: $SECONDS counts whole seconds, so a wait measured by it can end almost at once.
now() { date +%s%3N; }
end=$(($(now) + ${EDT_STOP_SECONDS:-30} * 1000))
# What still carries the mark: nothing only when two passes, one after the other, find nothing.
remaining() {
  local left
  left=$(marked)
  [ -n "$left" ] || { sleep 0.2; left=$(marked); }
  [ -z "$left" ] || echo "$left"
}
while left=$(remaining); [ -n "$left" ]; do
  if [ "$(now)" -ge "$end" ]; then
    echo "::warning::EDT did not stop by itself; killed: $(awk '{ print $1, $3 }' <<<"$left" | tr '\n' ' ')"
    # What the kill leaves, or what is started while it is sent, is killed too.
    for _ in 1 2 3 4 5; do
      # shellcheck disable=SC2046 # a list of pids
      signal KILL $(awk '{ print $1 }' <<<"$left")
      sleep 0.2
      left=$(remaining)
      [ -n "$left" ] || break
    done
    exit 0
  fi
  sleep 0.2
done
echo "[edt] stopped, nothing left running"
exit 0
