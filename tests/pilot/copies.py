"""Copies of a live game kept in step by its pads alone (choose.py's):
every frame the same as the live game's, after any number of futures.

    PY -I tests/pilot/copies.py [--copies 8] [--rounds 60]
"""
import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools", "melee_pilot"))
os.environ.setdefault("MELEE_HEADLESS", os.path.join(
    ROOT, "build", "native", "melee_headless"))
import paths                                             # noqa: E402,F401
import numpy as np                                       # noqa: E402

import arena                                             # noqa: E402
import copies                                            # noqa: E402

a = argparse.ArgumentParser()
a.add_argument("--copies", type=int, default=8)
a.add_argument("--rounds", type=int, default=60)
o = a.parse_args()
rng = np.random.default_rng(1)
K, E = o.copies, 10


def pads(t, n):
    """Pads held some frames, of all sorts."""
    r = np.zeros((t, n), arena.RAW)
    for i in range(n):
        f = 0
        while f < t:
            g = f + int(rng.integers(1, 9))
            r[f:g, i] = (int(rng.choice([0, 0, 0, 0x100, 0x200, 0x400])),
                         int(rng.integers(-80, 81)),
                         int(rng.integers(-80, 81)), 0, 0,
                         int(rng.choice([0, 0, 0, 140])))
            f = g
    return r


with arena.Table(1, "fox", "marth", seed=5) as t:
    for _ in range(30):
        t.step()
    live = t.g[0]
    s = time.perf_counter()
    c = copies.Copies(live, K)
    print("%d copies made in %.1f ms" % (K, (time.perf_counter() - s) * 1e3))
    took, apart = [], 0
    for i in range(o.rounds):
        p = pads(E, 2)
        real = t.run(p[:, :1], p[:, 1:])[:, 0]
        s = time.perf_counter()
        there = c.follow(p)
        m = time.perf_counter()
        assert (there == real).all(), "round %d: the copies came apart" % i
        c.play(pads(18, 1), pads(18, 1), True)
        for n in (18, 18, 9):
            f = c.play(pads(n, K), pads(n, K), False)
        apart += len(np.unique(f[-1, :, 0]["x"])) > 1
        took.append((m - s, time.perf_counter() - m))
    # (not while the fighter is dead or on the platform it comes back on)
    assert apart > o.rounds / 2, "the futures are all one"
    took = np.median(took, 0) * 1e3
    print("ok  %d frames the same in %d copies; following 10 frames "
          "%.1f ms, 63 frames ahead %.1f ms" % (
              o.rounds * E, K, took[0], took[1]))
    c.close()
print("OK")
