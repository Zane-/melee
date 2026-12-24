"""Check 2's loss test: do the right goals tell the network something about
the next input on replays it never saw, and wrong ones not?

    PY -I tools/melee_pilot/losses.py MODEL [--sides N] [--split val]

Whole games of the split are read from their first frame, three times over,
each with a memory of its own: with every segment's own goal, with none, and
with each segment given another segment's goal (its age kept). Per replay
the loss is summed; the differences' 95% intervals resample replays (both
sides of a ditto stay together).
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("XLA_PYTHON_CLIENT_PREALLOCATE", "false")
import paths                                             # noqa: E402,F401
import numpy as np                                       # noqa: E402

import goals as G                                        # noqa: E402

KINDS = ("right", "blank", "scrambled")
T, B, CHUNKS, WARM = 80, 128, 40, 80       # 3,200 frames of each side


def batch(games, sides, rng):
    import loader
    import pack
    P = np.dtype(pack.PLAYER)
    n = T * CHUNKS
    x = dict(me=np.zeros((n, B), P), them=np.zeros((n, B), P),
             act=np.zeros((n + 1, B), P), stage=np.zeros((n, B), np.uint8),
             goal=np.zeros((n, B, G.DIM), np.float32),
             reset=np.zeros((n, B), bool))
    on, md5 = np.zeros((n, B), bool), []
    for j, i in enumerate(sides):
        me, them, s = games.read(i)
        g = G.shown(G.label(G.Events(me, them), rng))
        k = min(n, s["n"] - G.DELAY - 1)
        x["me"][:k, j], x["them"][:k, j] = me[:k], them[:k]
        x["act"][:k + 1, j] = me[G.DELAY:G.DELAY + k + 1]
        x["goal"][:k, j], x["stage"][:, j] = g[:k], s["stage"]
        on[WARM:k, j] = True
        md5.append(s["md5"])
    x["reset"][0] = True
    return x, on, md5


def main():
    import jax
    import loader
    import model as M
    import train
    from flax import nnx
    a = argparse.ArgumentParser()
    a.add_argument("model")
    a.add_argument("--sides", type=int, default=1024)
    a.add_argument("--split", default="val", choices=("val", "test"))
    a.add_argument("--seed", type=int, default=11)
    a.add_argument("--data")
    o = a.parse_args()
    pilot = M.load(o.model)
    ev = train.make_eval(nnx.graphdef(pilot))
    params = nnx.state(pilot, nnx.Param)
    games = loader.Games(o.split, o.data.split(",") if o.data else None)
    rng = np.random.default_rng(o.seed)
    order = rng.permutation(len(games))[:o.sides]
    rows = {}
    for b in range(0, len(order) - B + 1, B):
        x, on, md5 = batch(games, order[b:b + B], rng)
        goal = dict(right=x["goal"], blank=np.zeros_like(x["goal"]),
                    scrambled=train.scramble(x["goal"], rng))
        told = on & x["goal"].any(-1)
        tot = {}
        for k in KINDS:
            h, out = pilot.initial_state(B), []
            for c in range(CHUNKS):
                z = {q: v[c * T:(c + 1) * T + (q == "act")]
                     for q, v in x.items()}
                z["goal"] = goal[k][c * T:(c + 1) * T]
                loss, h = ev(params, h, loader.arrays(z))
                out.append(np.asarray(loss))
            out = np.concatenate(out)
            tot[k] = ((out * told).sum(0), (out * on).sum(0))
        for j, m in enumerate(md5):
            r = rows.setdefault(m, np.zeros((2, 4)))
            for w, mask in enumerate((told, on)):
                r[w] += [tot[k][w][j] for k in KINDS] + [mask[:, j].sum()]
    r = np.stack(list(rows.values()))            # [replays, 2, 4]
    pick = rng.integers(0, len(r), (2000, len(r)))
    out = dict(model=o.model, split=o.split, replays=len(r),
               sides=len(order) // B * B)
    for w, name in enumerate(("goal_frames", "all_frames")):
        s, b = r[:, w].sum(0), r[pick, w].sum(1)
        m, bm = s[:3] / s[3], b[:, :3] / b[:, 3:]
        ci = lambda i: [round(float(v), 5) for v in np.percentile(
            bm[:, i] - bm[:, 1], [2.5, 97.5])]
        out[name] = dict(
            frames=int(s[3]), **{k: round(float(m[i]), 5)
                                 for i, k in enumerate(KINDS)},
            right_minus_blank=round(float(m[0] - m[1]), 5), right95=ci(0),
            scrambled_minus_blank=round(float(m[2] - m[1]), 5),
            scrambled95=ci(2))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
