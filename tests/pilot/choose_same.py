"""With no gap or stance to choose for, choose.Mind is the pilot itself: the
same pads as arena.Agent's from the same random keys, goals begun, changed
and ended. No game: made-up states.

    CUDA_VISIBLE_DEVICES= JAX_PLATFORMS=cpu PY -I tests/pilot/choose_same.py
        MODEL
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "tools", "melee_pilot"))
import paths                                             # noqa: E402,F401
import jax                                               # noqa: E402
import numpy as np                                       # noqa: E402

import arena                                             # noqa: E402
import choose                                            # noqa: E402
import model as M                                        # noqa: E402
import players                                           # noqa: E402

rng = np.random.default_rng(2)
N, F = 4, 150
GOALS = [None, dict(commit="go", move="up_smash"), dict(commit="hold"),
         dict(commit="go"), dict(commit="go", move="grab")]
said = [[GOALS[int(rng.integers(5))] for _ in range(N)] for _ in range(5)]


class Table:
    """What players.Told asks of one."""

    def __init__(self):
        self.g, self.f, self.out = [0] * N, 0, []
        self.stage = np.full(N, 0x19, np.uint8)
        self.p = np.zeros((N, 2), arena.P)
        self.step()

    def see(self, port):
        return self.p[:, port], self.p[:, 1 - port], self.stage

    def pads(self, port, r):
        if port == 0:
            self.out.append(r.copy())

    def step(self):
        self.f += 1
        p = self.p
        p["char"], p["shield"], p["stocks"], p["jumps"] = 1, 60, 4, 2
        p["x"][:, 0] = np.sin(self.f / 20 + np.arange(N)) * 40
        p["x"][:, 1] = 30
        p["action"], p["bits"] = 14 + self.f // 30 % 6, 3
        p["age"] = self.f % 30


pilot = M.load(sys.argv[1], 0.5)
a = Table()
told = players.Told(a, pilot, pilot, 7, 3.0)
for f in range(F):
    told.run(said[f // 30], lambda: None)
b = Table()
mind = choose.Mind(pilot, None, N, 2, 5, 27, 3.0, "hold", seed=7)


def key():
    """The agent's own: it splits one a frame, in its step."""
    k, mind.key = mind.key, jax.random.split(mind.key)[0]
    return k


mind._key = key
for f in range(F):
    mind.saw(b.p, np.zeros(N, arena.RAW))
    assert not mind.due(said[f // 30])
    b.pads(0, mind.step(said[f // 30]))
    b.step()
same = [(x == y).all() for x, y in zip(a.out, b.out)]
print("%d of %d frames the same" % (sum(same), F),
      "" if all(same) else "first apart: %d" % same.index(False))
moved = len(np.unique(np.concatenate(a.out)))
print("%d different pads" % moved)
print("OK" if all(same) and moved > 20 else "FAIL")
sys.exit(not all(same))
