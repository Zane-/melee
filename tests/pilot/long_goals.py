"""The long goals and the goal's age (docs/ai/fox-pilot.md, "The trial").

    CUDA_VISIBLE_DEVICES= PY -I tests/pilot/long_goals.py [v1.pkl]
"""
import collections
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "tools", "melee_pilot"))
import numpy as np                                       # noqa: E402
import goals as G                                        # noqa: E402
import loader                                            # noqa: E402
import measures as Q                                     # noqa: E402
import model as M                                        # noqa: E402

fails = []


def check(what, ok, say=""):
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, say), flush=True)
    if not ok:
        fails.append(what)


games = loader.Games("val")
pick = np.random.default_rng(6).permutation(len(games))[:300]
n, frames, long_frames = collections.Counter(), 0, 0
bad, over, kept, stances = [], 0, [], collections.Counter()
slow = [0.0, 0.0]
for i in pick:
    me, them, _ = games.read(i)
    t = time.time()
    a = G.label(G.Events(me, them), np.random.default_rng(1))
    slow[0] += time.time() - t
    out = []
    t = time.time()
    b = G.label(G.Events(me, them), np.random.default_rng(1), out=out,
                long=0.8)
    slow[1] += time.time() - t
    rec = np.stack([me, them], 1)
    frames += len(rec)
    last = 0
    for s, e, v, _, _ in out:
        over += s < last
        last = e
        g = G.read(v)
        n["all"] += 1
        if e - s < G.LONG[0]:
            continue
        r = rec[max(0, s - 1):e]
        if "gap" in g and "stance" not in g:
            n["gap"] += 1
            long_frames += e - s
            f = Q.free(r)[61:]
            d = Q.gap(r)[61:][f]
            lo, hi = g["gap"]
            if len(d) >= 20:
                kept.append(((d >= lo - 5) & (d <= hi + 5)).mean())
        if "stance" in g:
            n["stance"] += 1
            stances[g["stance"]] += 1
            if Q.share(r[15:], g["stance"]) < 0.7:
                bad.append((int(i), s, e, g))
        if g.get("commit") == "hold" and Q.attacks(r):
            bad.append((int(i), s, e, g))
check("long goals are found", n["gap"] > 300 and n["stance"] > 20,
      "%s %s" % (dict(n), dict(stances)))
check("no two goals overlap", over == 0)
check("a long stance is kept, a long hold holds", not bad, bad[:2])
check("a long distance is kept", np.mean(np.array(kept) >= .75) > .95,
      "%.3f of %d by the test's measure" % (
          np.mean(np.array(kept) >= .75), len(kept)))
check("labelling is not much slower", slow[1] < 1.6 * slow[0],
      "%.1f and %.1f ms a game" % tuple(1e3 * x / len(pick) for x in slow))

# without them, the labels are those v1 was trained on, to the bit
import hashlib                                           # noqa: E402
h = hashlib.sha256()
for i in pick[:40]:
    me, them, _ = games.read(i)
    h.update(G.label(G.Events(me, them), np.random.default_rng(2)).tobytes())
print("frames told a long distance: %.1f%% of all" % (100 * long_frames /
                                                      frames))
print("labels of before: %s" % h.hexdigest()[:16])

# the age: told no further than the cap
import jax.numpy as jnp                                  # noqa: E402
f = sys.argv[1] if len(sys.argv) > 1 else "scratch"
me, them, _ = games.read(pick[0])
st = M.game(me[500:501], them[500:501], np.zeros(1, np.uint8))
for cap, same in ((3.0, False), (0.5, True)):
    p = M.load(f, cap) if f.endswith(".pkl") else M.build(f, 0, cap)
    if f == "scratch":
        p.goal.to_input.kernel.value += 0.1
    x, y = (np.asarray(p.goal(jnp.asarray(G.make(
        [30, 45], "shield", age=k)[None]), st)[0]) for k in (30, 150))
    check("age 30 and 150 %s with a cap of %.1f s" % (
        "alike" if same else "differ", cap), np.array_equal(x, y) == same)
print("FAIL" if fails else "OK")
sys.exit(bool(fails))
