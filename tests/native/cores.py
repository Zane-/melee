"""The window build keeps to the processor's fast cores (src/host/cores.c),
off screen:

    python -u tests/native/cores.py

- every thread of the game is on the fast cores alone, and a forked copy,
  and a copy of the copy, may use every core;
- MELEE_ALL_CORES=1 leaves it alone;
- so does a start by someone who had limited the cores already, and its
  copies keep that limit.

On a processor whose cores are all alike (or that the system does not tell
apart) it is only checked that nothing is limited.
"""
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "tools", "melee_native"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import window  # noqa: E402
from melee_engine.fork import Fork  # noqa: E402

checks = []


def check(name, ok, detail=""):
    checks.append(ok)
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name,
                        "  (" + detail + ")" if detail else ""), flush=True)


def listed(path):
    try:
        text = open(path).read().strip()
    except OSError:
        return set()
    out = set()
    for part in filter(None, text.split(",")):
        a, _, b = part.partition("-")
        out |= set(range(int(a), int(b or a) + 1))
    return out


def threads(pid):
    """The cores each thread of a process may use, those that are alike
    together: {cores: threads}."""
    out = {}
    for t in os.listdir("/proc/%d/task" % pid):
        try:
            c = frozenset(os.sched_getaffinity(int(t)))
        except OSError:
            continue                      # (it has ended)
        out[c] = out.get(c, 0) + 1
    return out


def seen(env=None):
    """A game started with `env`: its threads', its copy's and its copy's
    copy's cores."""
    old = dict(os.environ)
    os.environ.update(env or {})
    try:
        w = window.Window(gpu=True)
    finally:
        os.environ.clear()
        os.environ.update(old)
    try:
        w.start("fox", "marth", "final-destination", 1)
        w.step(30)
        with Fork(w) as f, Fork(f) as g:
            return (threads(w.p.pid), os.sched_getaffinity(f.pid),
                    os.sched_getaffinity(g.pid))
    finally:
        w.close()


def main():
    every = os.sched_getaffinity(0)
    if every != listed("/sys/devices/system/cpu/online"):
        sys.exit("this test needs to start with every core")
    fast = listed("/sys/devices/cpu_core/cpus") & every
    mixed = bool(fast) and fast != every
    want = fast if mixed else every
    game, copy, second = seen()
    check("every thread of the game on the fast cores" if mixed else
          "all cores alike: nothing limited", set(game) == {frozenset(want)},
          "; ".join("%d threads on %d cores" % (n, len(c))
                    for c, n in game.items()))
    check("a copy may use every core, and a copy's copy",
          copy == every and second == every,
          "%d and %d of %d" % (len(copy), len(second), len(every)))
    game, copy, second = seen({"MELEE_ALL_CORES": "1"})
    check("MELEE_ALL_CORES=1: left alone",
          set(game) == {frozenset(every)} and copy == every)
    some = set(sorted(every)[1:-1])
    os.sched_setaffinity(0, some)
    try:
        game, copy, second = seen()
    finally:
        os.sched_setaffinity(0, every)
    check("limited by whoever started it: left at that, the copies too",
          set(game) == {frozenset(some)} and copy == some and
          second == some, "%d cores" % len(copy))
    print("%d of %d checks passed" % (sum(checks), len(checks)))
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
