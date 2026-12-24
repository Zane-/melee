"""The pilot's pieces without a game.

    CUDA_VISIBLE_DEVICES= PY -I tests/pilot/offline.py [RUN.pkl]

RUN.pkl: a trained pilot, for guidance (default: one whose goal encoder is
given random weights).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "tools", "melee_pilot"))
import numpy as np                                       # noqa: E402
import goals as G                                        # noqa: E402
import loader                                            # noqa: E402
import pack                                              # noqa: E402
import train                                             # noqa: E402
import arena                                             # noqa: E402
import model as M                                        # noqa: E402
import jax                                               # noqa: E402
import jax.numpy as jnp                                  # noqa: E402

fails = []


def check(what, ok, say=""):
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, say), flush=True)
    if not ok:
        fails.append(what)


# goals to numbers and back
g = G.make((20, 35), "shield", "go", "nair", age=30)
r = G.read(g)
check("a goal reads back", np.allclose(r.pop("gap"), (20, 35)) and
      r == dict(stance="shield", commit="go", move="nair") and g[G.AGE] == .5)
check("no goal is all zeros", not G.make(age=30).any())

games = loader.Games("val")
rng = np.random.default_rng(5)
sides = [games.read(i) for i in rng.permutation(len(games))[:12]]

# a label is about the frames it says, and is shown 19 before
bad = n = 0
for me, them, _ in sides:
    out = []
    lab = G.label(G.Events(me, them), np.random.default_rng(1), False, out)
    show = G.shown(lab)
    for a, b, v, s, _ in out:
        n += 1
        bad += not (lab[a, :-1] == v[:-1]).all() or lab[a, G.AGE] != 0
        if a >= 19:
            bad += not (show[a - 19] == lab[a]).all()
check("labels are shown 19 frames before their first frame", n and not bad,
      "%d segments" % n)

# mirrored: twice is nothing; the labels do not change (they have no sides)
me, them, _ = sides[0]
two = loader.mirrored(loader.mirrored(me))
check("mirrored twice is the same", (two == me).all())
a = G.label(G.Events(me, them), np.random.default_rng(2))
b = G.label(G.Events(loader.mirrored(me), loader.mirrored(them)),
            np.random.default_rng(2))
check("a mirrored game has the same goals", np.allclose(a, b, atol=1e-5))

# splits do not share a replay
names = [set(s["md5"] for s in loader.Games(k).sides)
         for k in ("train", "val", "test")]
check("no replay is in two splits", not (names[0] & names[1] |
                                         names[0] & names[2] |
                                         names[1] & names[2]),
      "%d %d %d" % tuple(map(len, names)))

# scrambled goals keep their ages and are mostly another's
x = next(loader.Source(games, 32, 80, 3, mirror=False))
s = train.scramble(x["goal"], np.random.default_rng(0))
on = x["goal"].any(-1)
check("scrambled: ages kept, goals moved",
      (s[..., -1] == x["goal"][..., -1]).all() and
      (s[on] != x["goal"][on]).any(-1).mean() > .9)

# the network
pilot = M.load(sys.argv[1]) if len(sys.argv) > 1 else M.build("v3")
if len(sys.argv) < 2:
    k = jax.random.key(0)
    for lin in (pilot.goal.to_input, pilot.goal.to_head):
        lin.kernel.value = 0.05 * jax.random.normal(k, lin.kernel.value.shape)
base = M.load("v3") if len(sys.argv) < 2 else None
st, act, goal, reset = jax.tree.map(jnp.asarray, loader.arrays(x))
if base is not None:
    la = pilot.losses(st, act, jnp.zeros_like(goal), reset,
                      pilot.initial_state(32))[0]
    lb = base.losses(st, act, goal, reset, base.initial_state(32))[0]
    check("a blank goal is the network it began as",
          float(jnp.abs(la - lb).max()) == 0.0)


def draws(strength, goal, n=256, seed=0):
    """The first frame's controllers for one state, n draws."""
    m = np.repeat(x["me"][40, :1], n), np.repeat(x["them"][40, :1], n)
    ag = arena.Agent(pilot, n, strength=strength, seed=seed)
    ag.queue.clear()
    return ag.step(m[0], m[1], np.repeat(x["stage"][40, :1], n), None if
                   goal is None else np.repeat(goal[None], n, 0))


none, go = draws(1, None), G.make(commit="go", move="grab")
check("strength 0 is no goal", (draws(0, go) == none).all())
check("with no goal the strength does nothing",
      (draws(4, None) == none).all())
one, four = draws(1, go), draws(4, go)
check("a goal changes what is pressed, more with strength",
      (four != none).mean() >= (one != none).mean() > 0,
      "%.2f, %.2f of draws" % ((one != none).mean(), (four != none).mean()))

# the queue: what is decided on frame t comes out DELAY later
ag = arena.Agent(M.load("v3"), 1)
check("the first %d answers are at rest" % G.DELAY, all(
    ag.step(x["me"][t, :1], x["them"][t, :1], x["stage"][t, :1]) ==
    np.zeros(1, arena.RAW) for t in range(G.DELAY)) and len(ag.queue) == 18)
k = ag.keep()
p = [ag.step(x["me"][t, :1], x["them"][t, :1], x["stage"][t, :1])
     for t in range(20, 50)]
ag.back(k)
q = [ag.step(x["me"][t, :1], x["them"][t, :1], x["stage"][t, :1])
     for t in range(20, 50)]
check("kept and put back, it plays the same", all(
    (u == v).all() for u, v in zip(p, q)))
v = arena.raw(np.array([[1, 0, .75, .5, 1.]]), np.zeros((1, 8)))[0]
check("full tilt is 80, half 40, a full trigger 140",
      tuple(v.tolist()) == (0, 80, -80, 40, 0, 140), v)

print("OK" if not fails else "%d FAILED" % len(fails))
sys.exit(bool(fails))
