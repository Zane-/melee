"""Copies of a live game to play a pilot's futures in, one a future, kept
from one choice to the next (choose.py).

    c = Copies(n, 16)                  # n: the live game (Native): 16 forks
    c.follow(pads)                     # RAW [frames, 2]: what was really
                                       # pressed since: the copies catch up
    c.play(mine, theirs, shared)       # ahead from there (Mind.think)
    c.now()                            # packed [2]: the game they stand at

A copy is the game as it was at the fork, and what is pressed is all that
moves it: given the same pads it stays the same game (tests/pilot/choose.py
compares every frame). A game that draws has two things more, found
2026-12-26 (tests/pilot/copies_drift.py): drawing decides who is off the
screen, whose 1% a second the next frame's logic takes; and that damage
shakes the number on the screen with random numbers the fighters draw from
too, so a launch later spins in one game and not in the other. A copy draws
nothing: it is told both (`began`). So the live game is forked once, not at each choice.
What is changed in it by other ways than a pad (fighters placed, a new
match) makes them old: Copies anew.
"""
import os
import select
import shutil
import tempfile

import numpy as np

import arena
import pack

WIDE = 13                      # numbers a fighter in "play"'s reply


class Copies:
    def __init__(self, n, k, timeout=10.0):
        """The live game is forked once; its copy makes the others, by
        doubling, so that the live game's own frame pays for one."""
        self.k, self.timeout = k, timeout
        self.w, self.r, self.rest, self.poll = [], [], [], []
        self.ahead = False
        base = "/dev/shm" if os.path.isdir("/dev/shm") else None
        try:
            n._cmd("rb start")          # (its mirror comes with the fork)
        except Exception:
            pass
        self.dir = tempfile.mkdtemp(prefix="melee-futures-", dir=base)
        try:
            n._cmd("engine fork " + self._pipes(0))
            self._ok(0)
            while len(self.w) < k:
                have = len(self.w)
                new = min(have, k - have)
                for i in range(new):
                    self._say(i, "engine fork " + self._pipes(have + i))
                for i in range(new):
                    self._ok(i)
                    self._ok(have + i)
        finally:
            shutil.rmtree(self.dir, ignore_errors=True)
        self._all("rb start")
        self._all("rb mark")
        self.last = None

    def _pipes(self, i):
        got = [os.path.join(self.dir, "%s%d" % (x, i)) for x in "io"]
        for f in got:
            os.mkfifo(f)
        self.w.append(os.open(got[0], os.O_RDWR))
        self.r.append(os.open(got[1], os.O_RDWR))
        self.rest.append(b"")
        # (poll: select has no numbers for the thousand pipes of a test)
        self.poll.append(select.poll())
        self.poll[-1].register(self.r[-1], select.POLLIN)
        return " ".join(got)

    def _say(self, i, text):
        os.write(self.w[i], (text + "\n").encode())

    def _ok(self, i):
        """Copy i's next reply."""
        while True:
            while b"\n" not in self.rest[i]:
                if not self.poll[i].poll(self.timeout * 1000):
                    raise RuntimeError("no reply from a copy of the game")
                self.rest[i] += os.read(self.r[i], 1 << 16)
            line, _, self.rest[i] = self.rest[i].partition(b"\n")
            if line.startswith(b"@ "):
                if not line.startswith(b"@ ok"):
                    raise RuntimeError("a copy of the game said " +
                                       line.decode(errors="replace"))
                return line

    def _all(self, text):
        for i in range(self.k):
            self._say(i, text)
        return [self._ok(i) for i in range(self.k)]

    def _ask(self, a, b, began=None):
        """a, b: RAW [T, k], the two ports'. began: [T] (seed, off)."""
        tail = "" if began is None else " began " + " ".join(
            "%d %d" % tuple(x) for x in began)
        t = len(a)
        a, b = a.tolist(), b.tolist()
        for i in range(self.k):
            self._say(i, "play %d %s" % (t, " ".join(
                "%x %d %d %d %d %d" % x for f in range(t)
                for x in (a[f][i], b[f][i])) + tail))

    def _hear(self):
        out = []
        for i in range(self.k):
            v = np.array(self._ok(i).split()[2:], np.float64)
            out.append(v[1:].reshape(-1, 2, WIDE))
            assert v[0] == len(out[-1]) == len(out[0]), "a match ended"
        return packed(np.stack(out, 1))

    def _home(self):
        """Back to the last frame followed."""
        if self.ahead:
            self._all("rb mark\nrb back 1")
            for i in range(self.k):
                self._ok(i)            # (two commands, two replies)
            self.ahead = False

    def follow(self, pads, began=None):
        """pads: RAW [T, 2] pressed in the live game since. began: how each
        of those frames began there (Native.pressed's last), for a game that
        draws. -> packed [T, 2]: the frames they made."""
        self._home()
        a, b = (np.repeat(pads[:, p][:, None], self.k, 1) for p in (0, 1))
        self._ask(a, b, began)
        rec = self._hear()
        self._all("rb mark")
        self.last = rec[-1, 0]
        return rec[:, 0]

    def play(self, mine, theirs, shared):
        self.ask(mine, theirs, shared)
        return self.hear(shared)

    def ask(self, mine, theirs, shared):
        k = self.k if shared else 1
        self.ahead = True
        self._ask(np.tile(mine, k), np.tile(theirs, k))

    def hear(self, shared):
        rec = self._hear()
        return rec[:, :1] if shared else rec

    def close(self):
        for f in self.w + self.r:
            os.close(f)
        self.w, self.r = [], []


def packed(v):
    """"play"'s numbers [..., WIDE] as packed players (arena.seen's)."""
    out = np.zeros(v.shape[:-1], arena.P)
    kind = v[..., 0]
    out["char"], out["x"], out["y"] = kind, v[..., 1], v[..., 2]
    out["percent"] = np.maximum(0, v[..., 3].astype(int))
    out["action"], out["shield"] = v[..., 4], v[..., 5]
    out["age"] = np.maximum(v[..., 6], -1)
    most = np.full(kind.shape, 2)
    for c, j in arena.JUMPS.items():
        most[kind == c] = j
    out["jumps"] = np.maximum(0, most - v[..., 9])
    out["stocks"] = np.maximum(0, v[..., 10])
    out["bits"] = (pack.FACING * (v[..., 7] > 0) |
                   pack.GROUND * (v[..., 8] == 0) |
                   pack.HITSTUN * (v[..., 11] > 0) |
                   pack.HITLAG * (v[..., 12] > 0))
    return out
