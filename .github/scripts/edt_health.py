#!/usr/bin/env python3
"""Checks that show whether EDT itself is healthy on a CI runner (#1675): the e2e suite only sees what tools answer.

    edt_health.py trace PID FILE   append the load of the machine to FILE every 15 seconds until PID ends
    edt_health.py idle PID         fail when the EDT started as PID is still busy with nobody calling it

PID is what the step that starts EDT gets for `xvfb-run ... eclipse ... &`; the processes below it are measured.
"""
import os
import re
import subprocess
import sys
import time

TRACE_SECONDS = 15
# How long EDT is measured at once, and how often before it counts as busy: it may still finish a build.
IDLE_SECONDS = float(os.environ.get("EDT_IDLE_SECONDS", "10"))
IDLE_ATTEMPTS = 6
# Processor time a second, in cores. An idle EDT needs a few hundredths.
BUSY_CORES = 0.5
SHOWN = 5
STACK_LINES = 12

_TICKS = os.sysconf("SC_CLK_TCK")
_THREAD = re.compile(r'^"(?P<name>.*)" .*?\bcpu=(?P<cpu>[\d.]+)ms')


def processes():
    """Every running process by pid: its parent, its name, its threads and the processor seconds it has used. A
    process that has exited and waits to be reaped is not one."""
    found = {}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open("/proc/%s/stat" % pid, encoding="utf-8", errors="replace") as f:
                name, rest = f.read().split("(", 1)[1].rsplit(")", 1)
        except (OSError, IndexError):
            continue  # it ended meanwhile
        fields = rest.split()
        if fields[0] == "Z":
            continue
        found[int(pid)] = {"parent": int(fields[1]), "name": name, "threads": int(fields[17]),
                           "cpu": (int(fields[11]) + int(fields[12])) / _TICKS,
                           "reaped": (int(fields[13]) + int(fields[14])) / _TICKS}
    return found


def below(root, all_processes):
    """The pids of `root` and of everything it started that is still attached to it."""
    tree = [root] if root in all_processes else []
    for pid in tree:
        tree.extend(child for child, process in all_processes.items() if process["parent"] == pid)
    return tree


def cores(before, after, seconds):
    """How many cores each process of `after` used since `before`, with what its children that ended meanwhile used.

    A child that a process reaps adds all it ever used to the process's `reaped` time, so what such a child had used
    by `before` is taken off again: only the time within the window counts, and only once."""
    nothing = {"cpu": 0, "reaped": 0}
    ended = {pid: process for pid, process in before.items() if pid not in after}
    used = {}
    for pid, process in after.items():
        was = before.get(pid, nothing)
        spent = process["cpu"] - was["cpu"] + process["reaped"] - was["reaped"]
        spent -= sum(child["cpu"] + child["reaped"] for child in ended.values() if child["parent"] == pid)
        used[pid] = max(spent, 0) / seconds
    return used


def busiest(used, all_processes, floor=0.01):
    """The processes that used the most, as `name[pid] cores, threads`."""
    top = sorted((pid for pid in used if used[pid] >= floor), key=used.get, reverse=True)[:SHOWN]
    return ["%s[%d] %.2f cores, %d threads" % (all_processes[pid]["name"], pid, used[pid], all_processes[pid]["threads"])
            for pid in top]


def machine():
    """The processor time of the whole machine by kind."""
    with open("/proc/stat", encoding="ascii") as f:
        user, nice, system, idle, iowait, irq, softirq, steal = map(int, f.readline().split()[1:9])
    return {"user": user + nice, "system": system + irq + softirq, "idle": idle + iowait, "steal": steal}


def trace(root, path):
    """One line a sample: the time, the load average, the shares of processor time, the busiest processes."""
    now, load, all_processes = time.time(), machine(), processes()
    with open(path, "a", encoding="utf-8") as out:
        while root in all_processes:
            time.sleep(TRACE_SECONDS)
            was, before, earlier = now, load, all_processes
            now, load, all_processes = time.time(), machine(), processes()
            spent = {kind: load[kind] - before[kind] for kind in load}
            total = sum(spent.values()) or 1
            print(time.strftime("%H:%M:%S", time.gmtime(now)), "load " + " ".join("%.1f" % n for n in os.getloadavg()),
                  ", ".join("%s %d%%" % (kind, round(100 * ticks / total)) for kind, ticks in spent.items()),
                  "; ".join(busiest(cores(earlier, all_processes, now - was), all_processes)),
                  sep=" | ", file=out, flush=True)


def is_jvm(pid):
    """Whether a process runs a JVM, by the library it loaded: the native Eclipse launcher hosts one under its own name."""
    try:
        with open("/proc/%d/maps" % pid, encoding="utf-8", errors="replace") as maps:
            return any(line.rstrip().endswith("/libjvm.so") for line in maps)
    except OSError:
        return False


def thread_dump(pid):
    """The threads of a JVM by the header line of each: the processor seconds it has used and its stack."""
    jcmd = os.path.join(os.environ["JAVA_HOME"], "bin", "jcmd") if os.environ.get("JAVA_HOME") else "jcmd"
    try:
        dump = subprocess.run([jcmd, str(pid), "Thread.print"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        print("[edt] no thread dump of %d: %s" % (pid, e))
        return {}
    threads = {}
    for block in re.split(r"\n(?=\")", dump):
        header = _THREAD.match(block)
        if header:
            # Names repeat; the rest of the header up to the counters does not.
            key = block.split(" cpu=", 1)[0]
            threads[key] = {"name": header["name"], "cpu": float(header["cpu"]) / 1000, "stack": block.splitlines()[1:]}
    return threads


def busy_threads(before, after, seconds):
    """The threads that used the most between two dumps, each with the top of its stack."""
    used = {key: (thread["cpu"] - before.get(key, {"cpu": 0})["cpu"]) / seconds for key, thread in after.items()}
    lines = []
    for key in sorted(used, key=used.get, reverse=True)[:SHOWN]:
        if used[key] >= 0.01:
            lines.append("  %.2f cores: %s" % (used[key], after[key]["name"]))
            lines += ["    " + line.strip() for line in after[key]["stack"][:STACK_LINES] if line.strip()]
    ended = len(before.keys() - after.keys())
    if ended:
        lines.append("  %d threads ended meanwhile; what they used is not counted" % ended)
    return lines


def measure(root, attempt, note=""):
    """(cores in use, cores by pid, the processes, seconds) of EDT's tree over IDLE_SECONDS; None when it does not run."""
    started, before = time.time(), processes()
    time.sleep(IDLE_SECONDS)
    seconds, after = time.time() - started, processes()
    tree = below(root, after)
    if not tree:
        print("[edt] nothing to measure: EDT is not running")
        return None
    used = cores(before, {pid: after[pid] for pid in tree}, seconds)
    total = sum(used.values())
    print("[edt] %.2f cores in use with no call running (measurement %d%s): %s"
          % (total, attempt, note, "; ".join(busiest(used, after)) or "nothing"), flush=True)
    return total, used, after, seconds


def idle(root):
    """0 as soon as EDT rests, 1 when it never does; then the threads that keep it busy are printed."""
    for attempt in range(1, IDLE_ATTEMPTS + 1):
        measured = measure(root, attempt)
        if measured is None or measured[0] <= BUSY_CORES:
            return 0
    # The last measurement may have caught the end of the work. One more, with the thread dumps around it, decides.
    _, used, after, _ = measured
    jvms = [pid for pid in sorted(used, key=used.get, reverse=True) if used[pid] > BUSY_CORES / 2 and is_jvm(pid)]
    dumps = {}
    for pid in jvms:  # each JVM is timed from its own dump: a slow dump of one says nothing of another
        dumps[pid] = (thread_dump(pid), time.time())
    measured = measure(root, IDLE_ATTEMPTS + 1, ", to confirm")
    if measured is None or measured[0] <= BUSY_CORES:
        return 0
    for pid in jvms:
        first, taken = dumps[pid]
        second = thread_dump(pid)
        print("[edt] the busiest threads of %s[%d]:" % (after[pid]["name"], pid))
        print("\n".join(busy_threads(first, second, time.time() - taken)), flush=True)
    print("::error title=EDT does not come to rest::%.2f cores in use %d seconds after the last call. "
          "The log of this step names the busiest processes and threads." % (measured[0], (IDLE_ATTEMPTS + 1) * IDLE_SECONDS))
    return 1


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("trace", "idle"):
        sys.exit(__doc__)
    if not sys.argv[2].isdigit():
        print("[edt] nothing to measure: EDT was not started")
    elif sys.argv[1] == "trace":
        trace(int(sys.argv[2]), sys.argv[3])
    else:
        sys.exit(idle(int(sys.argv[2])))
