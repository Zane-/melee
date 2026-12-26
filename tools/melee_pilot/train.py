"""Train the pilot by imitation.

    PY -I tools/melee_pilot/train.py NAME [--start scratch|v3] [--hours H]
        [--lr LR] [--batch B] [--unroll T] [--steps N]

Writes runs/NAME: latest.pkl (weights, optimizer, counters; written whole,
then renamed) every --save minutes and at the end, best.pkl (weights, by
validation loss), log.jsonl. Run again with the same NAME it goes on from
latest.pkl, with the batches named in runs/NAME/extra.txt (one a line) added
to the games: those are scored on held-out games of their own (val_new), and
val and best.pkl stay on the first ones'. --hours counts all of the run's training time, so a run that was
stopped does not get more.
"""
import argparse
import json
import os
import pickle
import signal
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("XLA_PYTHON_CLIENT_PREALLOCATE", "false")
import paths                                             # noqa: E402
import jax                                               # noqa: E402
import jax.numpy as jnp                                  # noqa: E402
import numpy as np                                       # noqa: E402
import optax                                             # noqa: E402
from flax import nnx                                     # noqa: E402

import loader                                            # noqa: E402
import model as M                                        # noqa: E402

KINDS = ("right", "blank", "scrambled")


def make_step(graph, tx):
    @jax.jit
    def step(params, opt, hidden, x):
        def f(params):
            loss, h = nnx.merge(graph, params).losses(*x, hidden)
            return loss.mean(), h
        (loss, h), g = jax.value_and_grad(f, has_aux=True)(params)
        up, opt = tx.update(g, opt, params)
        return optax.apply_updates(params, up), opt, h, loss
    return step


def make_eval(graph):
    @jax.jit
    def ev(params, hidden, x):
        return nnx.merge(graph, params).losses(*x, hidden)
    return ev


def scramble(goal, rng):
    """Each segment's goal swapped for another segment's, its age kept."""
    t, b, _ = goal.shape
    out, segs = goal.copy(), []
    for j in range(b):
        g = goal[:, j, :-1]
        on = g.any(1)
        cut = np.flatnonzero(np.concatenate(
            [[True], (g[1:] != g[:-1]).any(1) |
             (goal[1:, j, -1] < goal[:-1, j, -1]), [True]]))
        segs += [(j, a, e) for a, e in zip(cut[:-1], cut[1:]) if on[a]]
    for (j, a, e), k in zip(segs, rng.permutation(len(segs))):
        o = segs[k]
        out[a:e, j, :-1] = goal[o[1], o[0], :-1]
    return out


class Val:
    """A fixed piece of the validation split, scored with each segment's own
    goal, with none, and with another segment's."""

    def __init__(self, b=256, t=80, chunks=12, seed=7, batches=None):
        s = loader.Source(loader.Games("val", batches), b, t, seed,
                          mirror=False)
        rng = np.random.default_rng(seed)
        self.b, self.x = b, []
        whole = [next(s) for _ in range(chunks)]
        mixed = scramble(np.concatenate([w["goal"] for w in whole]), rng)
        for i, w in enumerate(whole):
            st, act, goal, reset = loader.arrays(w)
            self.x.append((st, act, reset, dict(
                right=goal, blank=np.zeros_like(goal),
                scrambled=mixed[i * t:(i + 1) * t])))

    def __call__(self, ev, params, hidden0):
        """-> {kind: (loss over all frames, over frames with a goal)}"""
        out = {}
        for k in KINDS:
            h, tot, n, gtot, gn = hidden0(self.b), 0., 0, 0., 0
            for i, (st, act, reset, g) in enumerate(self.x):
                loss, h = ev(params, h, (st, act, g[k], reset))
                if i == 0:
                    continue             # the network's memory warming up
                loss = np.asarray(loss)
                on = g["right"].any(-1)
                tot, n = tot + loss.sum(), n + loss.size
                gtot, gn = gtot + loss[on].sum(), gn + on.sum()
            out[k] = (float(tot / n), float(gtot / gn))
        return out


def save(path, x):
    with open(path + ".tmp", "wb") as f:
        pickle.dump(x, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".tmp", path)


def host(x):
    return jax.tree.map(np.asarray, x)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("name")
    a.add_argument("--start", default="scratch",
                   help="scratch, v3, or a run's file")
    a.add_argument("--long", type=float, default=0.0,
                   help="how often a segment is a long goal")
    a.add_argument("--age", type=float, default=3.0,
                   help="seconds of a goal's age the network is told")
    a.add_argument("--hours", type=float, default=2.0)
    a.add_argument("--lr", type=float, default=2e-4)
    a.add_argument("--batch", type=int, default=512)
    a.add_argument("--unroll", type=int, default=80)
    a.add_argument("--steps", type=int)
    a.add_argument("--save", type=float, default=15.0)
    a.add_argument("--eval", type=float, default=5.0)
    a.add_argument("--data", help="only these packed batches, by commas")
    a.add_argument("--seed", type=int, default=0)
    o = a.parse_args()
    d = os.path.join(paths.HOME, "runs", o.name)
    os.makedirs(d, exist_ok=True)
    latest = os.path.join(d, "latest.pkl")
    batches = o.data.split(",") if o.data else loader.ready()
    extra = os.path.join(d, "extra.txt")
    extra = [b for b in open(extra).read().split() if b not in batches] \
        if os.path.exists(extra) else []

    pilot = M.build(o.start, o.seed, o.age)
    graph, params = nnx.split(pilot, nnx.Param)[0], nnx.state(pilot,
                                                              nnx.Param)
    rest = nnx.state(pilot, nnx.Not(nnx.Param))
    assert not jax.tree.leaves(rest), "state that is not a parameter"
    graph = nnx.graphdef(pilot)
    hidden0 = pilot.initial_state
    total = max(1.0, o.hours * 3600)

    # cosine over the run's training time, so its end is the end of --hours
    tx = optax.chain(optax.clip_by_global_norm(1.0),
                     optax.inject_hyperparams(optax.adamw)(
                         learning_rate=o.lr, weight_decay=1e-4))
    opt = tx.init(params)
    c = dict(step=0, frames=0, seconds=0.0, best=1e9, args=vars(o))
    if os.path.exists(latest):
        z = pickle.load(open(latest, "rb"))
        params, opt, c = z["params"], z["opt"], dict(z["counters"])
        print("going on from step %d, %.2f h" % (c["step"],
                                                 c["seconds"] / 3600))
    params, opt = jax.device_put((params, opt))
    step, ev = make_step(graph, tx), make_eval(graph)

    games = loader.Games("train", batches + extra)
    src = loader.Source(games, o.batch, o.unroll, o.seed + 1 + c["step"],
                        long=o.long)
    val = Val(batches=batches)
    new = Val(batches=extra) if extra else None
    print("games: %s; added: %s" % (" ".join(batches), " ".join(extra)))
    print("%d games' sides, %d parameters, %d frames a step" % (
        len(games), M.count(pilot), o.batch * o.unroll), flush=True)
    it = loader.prefetch(src, 4, jax.device_put)
    log = open(os.path.join(d, "log.jsonl"), "a")
    stop = []
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.append(1))

    def note(**k):
        k.update(step=c["step"], hours=round(c["seconds"] / 3600, 4),
                 frames=c["frames"], epoch=round(src.epoch, 3))
        log.write(json.dumps(k) + "\n")
        log.flush()
        print(json.dumps(k), flush=True)

    def check():
        v = val(ev, params, hidden0)
        w = new(ev, params, hidden0) if new else {}
        note(val={k: [round(x, 5) for x in v[k]] for k in v},
             **(dict(val_new={k: [round(x, 5) for x in w[k]] for k in w})
                if w else {}))
        if v["right"][0] < c["best"]:
            c["best"] = v["right"][0]
            save(os.path.join(d, "best.pkl"), dict(
                params=host(params), counters=dict(c), age_cap=o.age))
        if not np.isfinite(v["right"][0]):
            raise RuntimeError("the loss is no longer a number")

    def keep():
        save(latest, dict(params=host(params), opt=host(opt),
                          counters=dict(c), age_cap=o.age))

    hidden = hidden0(o.batch)
    check()
    # Time counts by the step, a gap of a minute as none: the run may be
    # frozen for a while (bin/pause), which is not training.
    wait, losses, n0 = 0.0, [], c["step"]
    last = saved = evaled = at = time.time()
    while not stop and c["seconds"] < total:
        now = time.time()
        if now - at < 60:
            c["seconds"] += now - at
        else:
            print("%.0f s not counted (paused)" % (now - at), flush=True)
            last, wait, c["noted"] = now, 0.0, c["step"]
        at = now
        if o.steps and c["step"] - n0 >= o.steps:
            break
        t = time.time()
        x, _ = next(it)
        wait += time.time() - t
        frac = min(1.0, c["seconds"] / total)
        warm = min(1.0, (c["step"] + 1) / 500)
        opt[1].hyperparams["learning_rate"] = jnp.asarray(
            o.lr * warm * (0.05 + 0.95 * 0.5 * (1 + np.cos(np.pi * frac))),
            jnp.float32)
        params, opt, hidden, loss = step(params, opt, hidden, x)
        losses.append(loss)
        c["step"] += 1
        c["frames"] += o.batch * o.unroll
        if len(losses) >= 50:
            m = float(np.mean([np.asarray(q) for q in losses]))
            losses = []
            now = time.time()
            if now - last > 30:
                k = c["step"] - c.get("noted", n0)
                note(loss=round(m, 5), steps_s=round(k / (now - last), 2),
                     frames_s=int(k * o.batch * o.unroll / (now - last)),
                     waiting=round(wait / (now - last), 3))
                last, wait, c["noted"] = now, 0.0, c["step"]
            if now - evaled > o.eval * 60:
                check()
                evaled = last = at = time.time()
                wait, c["noted"] = 0.0, c["step"]
            if now - saved > o.save * 60:
                keep()
                saved = at = time.time()
    jax.block_until_ready(params)
    check()
    keep()
    ms = jax.local_devices()[0].memory_stats() or {}
    note(end=True, peak_gpu_gb=round(ms.get("peak_bytes_in_use", 0) / 1e9, 2))
    if stop and c["seconds"] < total:
        sys.exit(3)                      # stopped, not finished


if __name__ == "__main__":
    main()
