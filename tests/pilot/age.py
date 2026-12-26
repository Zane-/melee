"""How far a goal's age is told, through the policy server and ModelBody.

    CUDA_VISIBLE_DEVICES= JAX_PLATFORMS=cpu PY -I tests/pilot/age.py V1.pkl

PY: slippi-ai's Python. No game: made-up states. v1's own is 3 s; with 0.5
it must play the same until a goal is 30 frames old, and be told no more
after; without a goal always the same.
"""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
for d in ("tools", "tools/melee_actor", "tools/melee_pilot",
          "tools/melee_native", "tools/melee_client"):
    sys.path.insert(0, os.path.join(ROOT, d))
import jax                                               # noqa: E402
import numpy as np                                       # noqa: E402
import policy_server as S                                # noqa: E402
from melee_engine import pilot as P                      # noqa: E402

fails = []


def check(what, ok, say=""):
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, say), flush=True)
    if not ok:
        fails.append(what)


def states(f):
    def one(kind, x, state):
        return dict(kind=kind, x=x, y=0.0001, percent=12.0, state=state,
                    shield=60.0, frame=float(f % 40), facing=1, air=0,
                    jumps=0, stocks=4, hitstun=0, hitlag=0)
    w = abs(f % 120 - 60) - 30
    return [one(1, 30.0 - w / 3, 14), one(18, -30.0 + w / 3, 15)]


def play(server, goal, n=90):
    """The network's memory and pads after each of n frames, from the same
    random key."""
    a = server.agent
    a.again()
    a.key, server.goal, server.age = jax.random.key(4), None, 0
    # (again() leaves the last game's pads and buttons: at rest here)
    a.prev = a.rest
    a.queue.clear()
    a.queue.extend([np.zeros(1, S_RAW)] * (server.delay - a.late))
    out = []
    for f in range(n):
        server.game.p = states(f)
        server.act(goal)
        out.append([np.asarray(x) for x in jax.tree.leaves(a.hidden)] +
                   [a.queue[-1].copy()])
    return out


def same(a, b):
    return [all((x == y).all() for x, y in zip(p, q)) for p, q in zip(a, b)]


v1 = os.path.abspath(sys.argv[1])
new = lambda what: S.Pilot(types.SimpleNamespace(out={}), 0, 1, what,
                           "final-destination")
own, half, wide = new(v1 + ":3"), new(v1 + ":3:0.5"), new(v1 + ":3:9")
S_RAW = own.agent.queue[0].dtype
check("the file's own unless told", own.age_cap == 3 and
      half.age_cap == .5 and wide.age_cap == 3)
goal = dict(stance="shield")
a, b = play(own, goal), play(half, goal)
check("the same play twice, from the same key", all(same(a, play(own, goal))))
s = same(a, b)
check("the same until the goal is 30 frames old, not after",
      all(s[:31]) and not any(s[31:]), "first apart: %d" % s.index(False))
check("without a goal always the same", all(same(play(own, None),
                                                 play(half, None))))

# ModelBody and Pilot ask for it, and can leave it alone
asked = []


class Fake:
    def __init__(self, name, *_):
        asked.append(name)
        self.bot = None


import melee_engine.human as human                       # noqa: E402
human._Model, keep = Fake, human._Model
P.ModelBody.reset = lambda self, tell=True: None
P.ModelBody(goal, v1)
P.ModelBody(goal, v1, age=None)
P.Pilot(v1)
P.Pilot(v1, age=None)
P.Pilot(v1, strength=2, age=1)
check("what is asked of the server", asked == [
    "pilot:" + v1 + x for x in (":3:0.5", ":3", ":1:0.5", "", ":2:1")],
    [x[len(v1) + 6:] for x in asked])
print("FAIL" if fails else "OK")
sys.exit(bool(fails))
