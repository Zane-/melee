"""Acceptance rows that ask whether the pilot plays like people, and how
well (docs/ai/fox-pilot.md).

    PY -I tools/melee_pilot/likeness.py contact|detector|strength
        --model FILE [--strength S] [--seed N] [--against fox|marth] [...]
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("XLA_PYTHON_CLIENT_PREALLOCATE", "false")
import paths                                             # noqa: E402
import numpy as np                                       # noqa: E402

import goals as G                                        # noqa: E402
import measures as Q                                     # noqa: E402
from accept import OTHER                                 # noqa: E402

CHAR = dict(fox=1, marth=18)            # as the replays number them
FD, CLIP, BINS = 0x19, 180, np.arange(0, 71, 10)


def people(against, sides, stage=None, seed=0):
    """Validation games of Fox against this character: rec [frames, 2]."""
    import loader
    games = loader.Games("val")
    at = [i for i, s in enumerate(games.sides)
          if s["them"] == CHAR[against] and stage in (None, s["stage"])]
    for i in np.random.default_rng(seed).permutation(at)[:sides]:
        me, them, s = games.read(i)
        yield np.stack([me, them], 1), s["md5"]


def played(o, goals, frames, games=20, warm=240):
    """The pilot's play, rec [frames, games, 2]. goals(f, i, p): a goal
    vector for game i's frame."""
    import arena
    import model as M
    with arena.Table(games, "fox", o.against, seed=o.seed) as t:
        me = arena.Agent(M.load(o.model), games, strength=o.strength,
                         seed=o.seed)
        you = arena.Agent(M.load(OTHER[o.against]), games, strength=None,
                          seed=o.seed + 1)
        rec = []
        for f in range(warm + frames):
            g = np.stack([goals(f, i, t.p[i]) for i in range(games)])
            r = me.step(*t.see(0), g)
            t.pads(1, you.step(*t.see(1)))
            t.pads(0, r)
            t.step()
            if f >= warm:
                rec.append(t.p.copy())
    return np.stack(rec)


def met(rec):
    """[(distance, contact)] of the attacks begun in neutral."""
    n, d = Q.neutral(rec), Q.gap(rec)
    return [(float(d[f - 1]), Q.contact(rec, f)) for f, _ in
            Q.attacks(rec) if n[f - 1] and f + 30 < len(rec)]


def contact(o):
    """Told "go" throughout, against people's attacks from the same
    distances (10 unit bins, weighted as the pilot's fall)."""
    hers = np.array([x for r, _ in people(o.against, 600) for x in met(r)])
    go = G.make(commit="go")
    rec = played(o, lambda f, i, p: go, o.frames)
    his = np.array([x for i in range(rec.shape[1]) for x in met(rec[:, i])])
    rows, a, b, w = [], 0, 0, 0
    for lo, hi in zip(BINS[:-1], BINS[1:]):
        x, y = (z[(z[:, 0] >= lo) & (z[:, 0] < hi), 1] for z in (his, hers))
        rows.append(dict(units=[int(lo), int(hi)], pilot=len(x),
                         people=len(y)))
        if len(x) and len(y):
            rows[-1].update(pilot_met=round(float(x.mean()), 3),
                            people_met=round(float(y.mean()), 3))
            a, b, w = a + x.sum(), b + y.mean() * len(x), w + len(x)
    return dict(pilot=round(float(a / w), 4), people=round(float(b / w), 4),
                difference=round(float((a - b) / w), 4), attacks=int(w),
                bins=rows)


def features(c):
    """A clip [CLIP, 2] as numbers: Fox's own movement and where the
    opponent is (the opponent is a model in one set and a person in the
    other: what it does is left out)."""
    me, them = c[:, 0], c[:, 1]
    d = them["x"] - me["x"]
    s = np.where(me["bits"] & 1, 1, -1)
    v = np.stack([
        np.abs(me["x"]) / 50, me["y"] / 30, d * s / 50,
        np.diff(me["x"], prepend=me["x"][:1]) * s,
        np.diff(me["y"], prepend=me["y"][:1]),
        np.diff(s, prepend=s[:1]) / 2, me["bits"] >> 1 & 1,
        me["shield"].astype(np.float32) / 60], -1).astype(np.float32)
    return np.clip(v, -5, 5), np.minimum(me["action"], 399).astype(np.int32)


def detector(o):
    """A small network told people's clips from the pilot's: trained on half
    of the games, tested on the rest."""
    import jax
    import jax.numpy as jnp
    import optax
    import loader
    from flax import nnx
    rng = np.random.default_rng(o.seed)
    clips, label, group = [], [], []

    def cut(rec, k, name):
        for a in range(0, len(rec) - CLIP + 1, CLIP):
            # Fox alive throughout (dead, back, coming in: states 0 to 13)
            if (rec[a:a + CLIP]["action"][:, 0] > 13).all():
                clips.append(features(rec[a:a + CLIP]))
                label.append(k)
                group.append(name)
    for r, md5 in people(o.against, 400, FD, o.seed):
        cut(r[600:], 0, md5)
    # goals as people's games had them: the pilot is told what the Fox of a
    # validation game went on to do
    games, n = loader.Games("val"), 20
    told = []
    for i in rng.permutation(len(games)):
        me, them, s = games.read(i)
        if s["n"] > o.frames + 300:
            told.append(G.shown(G.label(G.Events(me, them), rng)))
        if len(told) == n:
            break
    rec = played(o, lambda f, i, p: told[i][f], o.frames, n)
    for i in range(n):
        cut(rec[:, i], 1, "game %d" % i)
    y = np.array(label)
    k = min((y == 0).sum(), (y == 1).sum())
    names = sorted(set(group))
    half = set(rng.permutation(names)[:len(names) // 2])
    first = np.array([g in half for g in group])
    pick = np.concatenate([np.concatenate([
        rng.permutation(np.flatnonzero((y == c) & (first == h)))[:k // 2]
        for c in (0, 1)]) for h in (True, False)]).astype(int)
    print("%d clips of people, %d of the pilot" % (
        (y == 0).sum(), (y == 1).sum()), flush=True)
    x = [np.stack([clips[i][j] for i in range(len(clips))]) for j in (0, 1)]
    train, test = ([i for i in pick if first[i] == h] for h in (True, False))

    class Net(nnx.Module):
        def __init__(self, r):
            self.e = nnx.Embed(400, 24, rngs=r)
            self.c = nnx.List([nnx.Conv(a, 64, (7,), strides=2, rngs=r)
                               for a in (32, 64, 64)])
            self.o = nnx.Linear(128, 1, rngs=r)
            self.d = nnx.Dropout(0.3, rngs=r)

        def __call__(self, v, a, train=False):
            h = jnp.concatenate([v, self.e(a)], -1)
            for c in self.c:
                h = nnx.relu(c(h))
            h = jnp.concatenate([h.mean(1), h.max(1)], -1)
            return self.o(self.d(h, deterministic=not train))[..., 0]

    net = Net(nnx.Rngs(o.seed))
    opt = nnx.Optimizer(net, optax.adamw(1e-3, weight_decay=1e-2),
                        wrt=nnx.Param)

    @nnx.jit
    def step(net, opt, v, a, y):
        def f(net):
            return optax.sigmoid_binary_cross_entropy(
                net(v, a, True), y).mean()
        loss, g = nnx.value_and_grad(f)(net)
        opt.update(net, g)
        return loss

    say = nnx.jit(lambda net, v, a: net(v, a) > 0)
    train = np.array(train)
    for _ in range(o.epochs):
        for b in np.array_split(rng.permutation(train),
                                max(1, len(train) // 64)):
            step(net, opt, x[0][b], x[1][b], y[b].astype(np.float32))
    right = lambda i: float((np.asarray(say(net, x[0][i], x[1][i])) ==
                             y[i]).mean())
    test = np.array(test)
    return dict(clips=len(pick), trained_on=len(train), tested_on=len(test),
                right_train=round(right(train), 4),
                right_test=round(right(test), 4))


def strength(o):
    """Whole games, 4 stocks, no goals, against fox_d18_imitation_v3; the
    sides changed half way. A game not over in 8 minutes goes to the more
    stocks, then the less damage."""
    import arena
    import model as M
    a, b = M.load(o.model), M.load(OTHER["fox"])
    won, lost, times, k = 0, 0, 0, 0
    while won + lost < o.count:
        port, n = k % 2, min(50, o.count)
        with arena.Table(n, "fox", "fox", stocks=4,
                         seed=o.seed + 100 * k) as t:
            x = arena.Agent(a, n, strength=1.0, seed=o.seed + k)
            z = arena.Agent(b, n, strength=None, seed=o.seed + k + 500)
            over = np.zeros(n, bool)
            for f in range(8 * 3600):
                r = x.step(*t.see(port))
                t.pads(1 - port, z.step(*t.see(1 - port)))
                t.pads(port, r)
                t.step()
                s = t.p["stocks"]
                out = (s == 0).any(1) & ~over
                for i in np.flatnonzero(out):
                    ok = s[i, port] > 0
                    won, lost = won + ok, lost + (not ok)
                over |= out
                if over.all():
                    break
            for i in np.flatnonzero(~over):
                me, you = t.p[i, port], t.p[i, 1 - port]
                ok = (me["stocks"], -int(me["percent"])) > (
                    you["stocks"], -int(you["percent"]))
                won, lost, times = won + ok, lost + (not ok), times + 1
        k += 1
        print("%d won, %d lost" % (won, lost), flush=True)
    return dict(won=int(won), lost=int(lost), out_of_time=times,
                share=round(won / (won + lost), 4))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("what", choices=("contact", "detector", "strength"))
    a.add_argument("--model", default="v3")
    a.add_argument("--against", default="fox", choices=tuple(OTHER))
    a.add_argument("--strength", type=float, default=1.0)
    a.add_argument("--seed", type=int, default=9000)
    a.add_argument("--frames", type=int, default=7200)
    a.add_argument("--epochs", type=int, default=30)
    a.add_argument("--count", type=int, default=200)
    o = a.parse_args()
    t = time.time()
    out = dict(what=o.what, who=o.model, against=o.against, seed=o.seed,
               **globals()[o.what](o), seconds=round(time.time() - t))
    d = os.path.join(paths.HOME, "acceptance")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "likeness.jsonl"), "ab", buffering=0) as f:
        f.write((json.dumps(out) + "\n").encode())
    print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
