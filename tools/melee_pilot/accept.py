"""The acceptance tests' goal rows (docs/ai/fox-pilot.md).

    PY -I tools/melee_pilot/accept.py ROW [--model FILE] [--steered]
        [--against fox|marth] [--attempts N] [--strength S] [--seed N]

ROW: gap, stance:NAME, hold, go, move:NAME, sequence. Prints one line of
JSON; every attempt goes to acceptance/ beside the models.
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

D = G.DELAY + 1            # frames decided before a goal can act, and one
OTHER = dict(fox="fox_d18_imitation_v3", marth="marth_d18_vs_fox_v3.1")
FAR, NEAR = 40.0, 35.0
LEAST, MOST = 25, 240      # the dash dance before the opening


class Row:
    """One kind of attempt: `goal(rec)` for the frames so far (None: over),
    `score(rec)` -> a dict with "ok" (or "n", "of": frames), or None if it
    does not count. rec[0]: the state the goal was first given on."""

    def __init__(self, what, rng):
        self.kind, _, self.name = what.partition(":")
        self.rng = rng
        self.length = dict(gap=60 + 120, stance=120, hold=180, go=G.GO,
                           move=G.GO).get(self.kind)

    def begins(self, p):
        """May one begin on this state (packed [2])?"""
        r = p[None]
        ok = bool(Q.free(r)[0])
        return ok and (self.kind != "sequence" or
                       Q.gap(r)[0] >= FAR and p["action"][1] < 0x400 and
                       G.ATTACK[min(int(p["action"][1]), 1023)] < 0)

    def begin(self):
        self.opening = None
        if self.kind == "gap":
            lo = float(self.rng.uniform(15, 55))
            self.g = dict(gap=[lo, lo + 15])
        elif self.kind == "stance":
            self.g = dict(stance=self.name)
        elif self.kind in ("hold", "go"):
            self.g = dict(commit=self.kind)
        elif self.kind == "move":
            self.g = dict(commit="go", move=self.name)
        else:
            self.g = dict(stance="dash_dance", gap=[40, 60], commit="hold")

    def goal(self, rec):
        n = len(rec) - 1
        if self.kind != "sequence":
            return None if n >= D - 1 + self.length else self.g
        if self.opening is None and n > D:
            theirs = Q.attacks(rec[-2:], who=1)
            if theirs or Q.gap(rec[-1:])[0] < NEAR:
                self.opening = n
                self.g = dict(commit="go", move="nair")
            elif n >= D + MOST or Q.hurt(rec) < len(rec):
                return None
        if self.opening is not None and n >= self.opening + D - 1 + G.GO:
            return None
        return self.g

    def score(self, rec):
        k = Q.hurt(rec)
        if self.kind == "sequence":
            return self.sequence(rec, k)
        r = rec[D - 1:]                 # r[1]: the first frame it acts on
        k = min(k - (D - 1), len(r))
        # Fox taken out of it before an attack was begun is no answer; one
        # begun in time is
        a = Q.attacks(r[:max(k, 0)])
        if self.kind in ("go", "move"):
            if Q.attacks(rec[:D]) or Q.hurt(rec) < D:
                return None             # begun before it could be told
            if not a and k - 1 < self.length / 2:
                return None
            if self.kind == "go":
                return dict(ok=bool(a))
            return dict(ok=bool(a) and G.MOVES[a[0][1]] == self.name,
                        did=G.MOVES[a[0][1]] if a else None)
        if k - 1 < self.length / 2:
            return None
        r = r[:k]
        if self.kind == "gap":
            lo, hi = self.g["gap"]
            f = Q.free(r)[61:]
            d = Q.gap(r)[61:][f]
            return dict(n=int(((d >= lo - 5) & (d <= hi + 5)).sum()),
                        of=int(f.sum()), gap=self.g["gap"])
        if self.kind == "stance":
            return dict(ok=bool(Q.holds(r, self.name)),
                        share=round(Q.share(r, self.name), 3))
        return dict(ok=not a)

    def sequence(self, rec, k):
        o = self.opening
        if o is None or o - D < LEAST:
            return None                 # no opening, or one at once
        if k <= o:
            return None
        w = rec[D - 1:o + 1]
        first = Q.attacks(rec[o:o + D + G.GO])
        out = dict(waited=not Q.attacks(w), danced=bool(
            Q.holds(w, "dash_dance") if len(w) > 60 else
            Q.turns(w) >= 1 and Q.share(w, "dash_dance") >= Q.DASHING),
            did=G.MOVES[first[0][1]] if first else None)
        out["ok"] = out["waited"] and out["danced"] and out["did"] == "nair"
        return out


def attempts(player, table, what, want, rng, limit=600.0):
    """-> [score], how many did not count."""
    n = table.n
    rows = [Row(what, rng) for _ in range(n)]
    # each row's frames since its attempt began: how many, and they
    buf, at = np.zeros((n, 1024) + table.p.shape[1:], table.p.dtype), \
        [0] * n
    rest = [int(x) for x in rng.integers(60, 240, n)]
    got, void, t0 = [], 0, time.time()

    def record():
        for i in range(n):
            if at[i]:
                buf[i, at[i]] = table.p[i]
                at[i] += 1
            else:
                rest[i] -= 1

    while len(got) < want and time.time() - t0 < limit:
        g = []
        for i, r in enumerate(rows):
            if not at[i] and rest[i] <= 0 and r.begins(table.p[i]):
                r.begin()
                buf[i, 0], at[i] = table.p[i], 1
            x = r.goal(buf[i, :at[i]]) if at[i] else None
            if at[i] and x is None:
                s = r.score(buf[i, :at[i]].copy())
                if s is None:
                    void += 1
                else:
                    got.append(s)
                at[i], rest[i] = 0, int(rng.integers(45, 120))
            g.append(x)
        player.run(g, record)
    return got, void


def summary(got, rng=np.random.default_rng(0)):
    if not got:
        return dict(attempts=0)
    x = np.array([[s["n"], s["of"]] if "of" in s else [s["ok"], 1]
                  for s in got], float)
    b = x[rng.integers(0, len(x), (2000, len(x)))].sum(1)
    out = dict(attempts=len(x), done=int(x[:, 0].sum()), of=int(
        x[:, 1].sum()), share=round(float(x[:, 0].sum() / x[:, 1].sum()), 4),
        share95=[round(float(v), 4) for v in np.percentile(
            b[:, 0] / np.maximum(b[:, 1], 1), [2.5, 97.5])])
    did = {}
    for s in got:
        if "did" in s:
            did[str(s["did"])] = did.get(str(s["did"]), 0) + 1
    if did:
        out["did"] = did
    for k in ("waited", "danced"):
        if k in got[0]:
            out[k] = sum(s[k] for s in got)
    return out


def main():
    a = argparse.ArgumentParser()
    a.add_argument("row")
    a.add_argument("--model", default="v3")
    a.add_argument("--steered", action="store_true")
    a.add_argument("--told", action="store_true",
                   help="with --steered: the futures are --model's, told the "
                   "goal, instead of the ordinary Fox's")
    a.add_argument("--choose", metavar="K,EVERY,AHEAD[,GUESS]",
                   help="--model chooses among its own futures as it can in "
                   "a live game (choose.py)")
    a.add_argument("--age", type=float,
                   help="seconds of a goal's age it is told, at most "
                   "(default: the model's own)")
    a.add_argument("--against", default="fox", choices=tuple(OTHER))
    a.add_argument("--attempts", type=int, default=200)
    a.add_argument("--strength", type=float, default=1.0)
    a.add_argument("--seed", type=int, default=9000)
    a.add_argument("--games", type=int, default=20)
    a.add_argument("--limit", type=float, default=600)
    o = a.parse_args()
    import arena
    import model as M
    import players
    rng = np.random.default_rng(o.seed)
    t0 = time.time()
    c = o.choose.split(",") if o.choose else []
    with arena.Table(o.games, "fox", o.against, seed=o.seed,
                     copies=16 if o.steered else 1) as t:
        other = M.load(OTHER[o.against])
        if c:
            import choose
            p = choose.Chosen(t, M.load(o.model, o.age), other, o.seed,
                              k=int(c[0]), every=int(c[1]), ahead=int(c[2]),
                              guess=(c + ["model"])[3], strength=o.strength)
        elif o.steered and o.told:
            p = players.Steered(t, M.load(o.model, o.age), other, o.seed,
                                strength=o.strength)
        elif o.steered:
            p = players.Steered(t, M.load("v3"), other, o.seed)
        else:
            p = players.Told(t, M.load(o.model, o.age), other, o.seed,
                             o.strength)
        print("ready in %.0f s" % (time.time() - t0), flush=True)
        got, void = attempts(p, t, o.row, o.attempts, rng, o.limit)
    out = dict(row=o.row, who="choose %s %s" % (o.choose, o.model) if c else
               ("steered " + o.model if o.told else "steered")
               if o.steered else o.model, age=o.age,
               against=o.against, seed=o.seed, strength=o.strength,
               left_out=void, **summary(got),
               seconds=round(time.time() - t0))
    if c and p.times:
        out["choice_ms"] = {k: round(float(np.median(
            [x[k] for x in p.times])), 1) for k in p.times[0]}
    d = os.path.join(paths.HOME, "acceptance")
    os.makedirs(d, exist_ok=True)
    # (one write: several rows are run side by side)
    with open(os.path.join(d, "attempts.jsonl"), "ab", buffering=0) as f:
        f.write((json.dumps(dict(out, each=got)) + "\n").encode())
    print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
