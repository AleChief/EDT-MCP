#!/usr/bin/env python3
"""Runs EDT so that Stop EDT ends all it started and nothing else (#1679).

    edt_scope.py run DIR COMMAND...   run COMMAND (xvfb-run ... eclipse ...) and stay until it and all it started end
    edt_scope.py stop DIR             ask the scope in DIR to stop EDT, wait and print what it reports

The scope is a child subreaper (prctl PR_SET_CHILD_SUBREAPER): when a process below it ends, the kernel hands that
process's children to the scope instead of to init, whatever session or environment they have. So all EDT starts stays
below the scope, and once waitpid says the scope has no child left, nothing EDT started runs: no listing of processes
is taken for proof. A process is signalled through a pidfd and only while it runs below the scope, so a pid that
another program got in the meantime is never signalled.

The stop step signals nobody. It leaves DIR/stop and waits for DIR/report, which the scope writes when the last process
has ended.
"""
import ctypes
import os
import signal
import sys
import time

PR_SET_CHILD_SUBREAPER = 36
POLL_SECONDS = 0.1


def processes():
    """{pid: (name, parent pid)} of every running process."""
    found = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                with open("/proc/%s/stat" % name, encoding="utf-8", errors="replace") as stat:
                    text = stat.read()
                fields = text.rsplit(")", 1)[1].split()
                if fields[0] != "Z":
                    found[int(name)] = (text[text.index("(") + 1:text.rindex(")")], int(fields[1]))
            except (OSError, IndexError, ValueError):
                continue
    return found


def below(table):
    """The processes of `table` that run below this one."""
    tree, frontier = {}, [os.getpid()]
    while frontier:
        parent = frontier.pop()
        for pid, (name, ppid) in table.items():
            if ppid == parent and pid not in tree:
                tree[pid] = name
                frontier.append(pid)
    return tree


def is_below(pid):
    """Whether `pid` runs below this process now. A process below a subreaper stays below it, and no other process
    can come below it, so a parent read that is already stale only makes this answer no."""
    me = os.getpid()
    for _ in range(4096):
        try:
            with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as stat:
                pid = int(stat.read().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            return False
        if pid == me:
            return True
        if pid <= 1:
            return False
    return False


def send(pid, sig):
    """Signals `pid` only if it is below this process: a pidfd holds that very process while it is checked, so a pid
    that another program got in the meantime is never signalled."""
    try:
        handle = os.pidfd_open(pid)
    except OSError:
        return
    try:
        if is_below(pid):
            signal.pidfd_send_signal(handle, sig)
    except OSError:
        pass
    finally:
        os.close(handle)


def write(folder, name, text):
    """Writes DIR/name whole or not at all."""
    path = os.path.join(folder, name)
    with open(path + ".part", "w", encoding="utf-8") as out:
        out.write(text)
    os.replace(path + ".part", path)


def run(folder, command):
    if ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        sys.exit("[edt] cannot keep what EDT starts below this process: prctl failed")
    asked = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: asked.append(True))
    write(folder, "pid", "%d\n" % os.getpid())
    try:
        os.posix_spawnp(command[0], command, os.environ)
    except OSError as error:
        write(folder, "report", "[edt] EDT could not be started: %s\n" % error)
        return 127
    stopping, asked_jvm, killed, seconds = None, False, {}, float(os.environ.get("EDT_STOP_SECONDS", "30"))
    while True:
        try:
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
        except ChildProcessError:
            break  # no child left, so nothing that EDT started runs
        if stopping is None and (asked or os.path.exists(os.path.join(folder, "stop"))):
            stopping, seconds = time.monotonic(), asked_seconds(folder, seconds)
        if stopping is not None:
            table = processes()
            tree = below(table)
            if not asked_jvm:
                # EDT's JVM first: it shuts EDT down, and xvfb-run then ends its display and cleans up after itself.
                jvms = [pid for pid, name in tree.items() if name == "java" and tree.get(table[pid][1]) != "java"]
                for pid in jvms or tree:
                    send(pid, signal.SIGTERM)
                asked_jvm = True
            elif time.monotonic() - stopping >= seconds:
                for pid, name in tree.items():
                    killed.setdefault(pid, "%s[%d]" % (name, pid))
                    send(pid, signal.SIGKILL)
        time.sleep(POLL_SECONDS)
    if stopping is None:
        write(folder, "report", "[edt] nothing to stop: EDT has already exited\n")
    elif killed:
        write(folder, "report", "::warning::EDT did not stop by itself within %g seconds; killed: %s\n"
              "[edt] stopped, nothing left running\n" % (seconds, " ".join(killed.values())))
    else:
        write(folder, "report", "[edt] stopped, nothing left running\n")
    return 0


def asked_seconds(folder, default):
    """How long the stop step lets EDT stop by itself: it writes that into DIR/stop."""
    try:
        with open(os.path.join(folder, "stop"), encoding="utf-8") as request:
            return float(request.read())
    except (OSError, ValueError):
        return default


def scope_runs(folder):
    """Whether the scope that wrote DIR/pid still runs: its command line names DIR, which is made fresh for one EDT."""
    try:
        with open(os.path.join(folder, "pid"), encoding="utf-8") as pid_file:
            pid = int(pid_file.read())
        with open("/proc/%d/cmdline" % pid, "rb") as cmdline:
            return os.fsencode(folder) in cmdline.read().split(b"\0")
    except (OSError, ValueError):
        return False


def stop(folder):
    report = os.path.join(folder, "report") if folder else ""
    if not folder or not os.path.exists(os.path.join(folder, "pid")):
        print("[edt] nothing to stop: EDT was not started")
        return 0
    if not os.path.exists(report):
        print("[edt] stopping EDT", flush=True)
        seconds = float(os.environ.get("EDT_STOP_SECONDS", "30"))
        write(folder, "stop", "%g\n" % seconds)
        end = time.monotonic() + seconds + 15
        while not os.path.exists(report):
            if not scope_runs(folder):
                print("::warning::the process that ran EDT is gone without a report; what EDT started may still run")
                return 0
            if time.monotonic() > end:
                print("::warning::EDT is still being stopped after the wait; what EDT started may still run")
                return 0
            time.sleep(POLL_SECONDS)
    with open(report, encoding="utf-8") as text:
        print(text.read(), end="")
    return 0


def main(args):
    if len(args) >= 3 and args[0] == "run":
        return run(args[1], args[2:])
    if len(args) in (1, 2) and args[0] == "stop":
        return stop(args[1] if len(args) == 2 else "")
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
