"""Check 2's "hold" against "go": the same moments, played on under each.

    PY -I tools/melee_pilot/respond.py MODEL [--strength S,S] [--seed N]
        [--moments N] [--games N]

MODEL as model.load's. The pilot (Fox, no goal) plays fox_d18_imitation_v3
and marth_d18_vs_fox_v3.1 on Final Destination in the native build. Every
second or so the games are kept as they are (Native.snapshot, both models'
memory and random keys), and each is played on 64 frames three times: told
"hold", told "go", told nothing. The first 18 frames are already decided,
so all three are the same there (checked). A moment counts if both fighters
are in neutral and Fox is free to act on it, and Fox neither attacks nor
leaves neutral in the frames already decided. Counted: does Fox start an
attack, grab or special (goals.ATTACK) in the 45 frames after.

The seeds from 1000 are for tuning the strength, those from 5000 for the
check itself.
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

FIXED = G.DELAY
WINDOW = FIXED + 1 + G.GO
TOLD = ("hold", "go", None)
OPPONENTS = ("fox_d18_imitation_v3", "marth_d18_vs_fox_v3.1")


def neutral(p):
    """[n]: both in neutral, port 0 free to act (packed [n, 2])."""
    a = np.minimum(p["action"], 1023)
    ok = ~G.OUT[a].any(1) & (p["y"] > -5).all(1)
    return ok, ok & G.FREE[a[:, 0]]


def starts(rec):
    """rec [t, n] of one port's packed players: frames (from 1) an attack
    begins on."""
    a = np.minimum(rec["action"], 1023).astype(int)
    kind = G.ATTACK[a]
    new = (a[1:] != a[:-1]) | (rec["age"][1:] < rec["age"][:-1])
    same = (a[:-1] >= 341) & (a[1:] >= 341) & (kind[1:] == 6)
    return np.concatenate([np.zeros((1, a.shape[1]), bool),
                           new & (kind[1:] >= 0) & ~same])


def moments(pilot, other, table, strength, seed, want, log=print):
    """-> [(told -> attacked) for each moment that counts]."""
    import arena
    n = len(table.g)
    me = arena.Agent(pilot, n, strength=strength, seed=seed)
    you = arena.Agent(other, n, seed=seed + 1, strength=None)
    got, differ, rng = [], 0, np.random.default_rng(seed)

    def frame(goal=None):
        r = me.step(*table.see(0), goal)
        table.pads(1, you.step(*table.see(1)))
        table.pads(0, r)
        table.step()

    for _ in range(240):
        frame()
    while len(got) < want:
        for _ in range(int(rng.integers(40, 80))):
            frame()
        free = neutral(table.p)[1]
        if free.sum() < max(1, n // 5):
            continue
        at, mine, yours = table.snapshot(), me.keep(), you.keep()
        ran = {}
        for told in TOLD:
            if ran:
                table.restore(at)
                me.back(mine)
                you.back(yours)
            rec = [table.p.copy()]
            for f in range(WINDOW):
                g = None if told is None else np.tile(
                    G.make(commit=told, age=f), (n, 1))
                frame(g)
                rec.append(table.p.copy())
            ran[told] = np.stack(rec)
        table.drop(at)
        base = ran["hold"]
        for t in TOLD[1:]:
            differ += int((ran[t][:FIXED + 1] != base[:FIXED + 1]).sum())
        for i in np.flatnonzero(free):
            head = base[:FIXED + 1, i:i + 1]
            if starts(head[:, :, 0]).any() or not all(
                    neutral(x)[0][0] for x in head):
                continue
            got.append({str(t): bool(starts(
                ran[t][FIXED:, i:i + 1, 0]).any()) for t in TOLD})
    assert differ == 0, "the branches differ in frames already decided"
    return got


def summary(rows, rng=np.random.default_rng(0)):
    x = np.array([[r["hold"], r["go"], r["None"]] for r in rows], float)
    b = x[rng.integers(0, len(x), (2000, len(x)))].mean(1)
    # told hold it never attacked: no ratio to give (None)
    r = b[b[:, 0] > 0]
    r = r[:, 1] / r[:, 0]
    h, g, n = x.mean(0)
    return dict(moments=len(x), hold=round(h, 4), go=round(g, 4),
                blank=round(n, 4), ratio=round(float(g / h), 3) if h else None,
                ratio95=[round(float(v), 3) for v in np.percentile(
                    r, [2.5, 97.5])] if len(r) else None)


def main():
    import model as M
    import arena
    a = argparse.ArgumentParser()
    a.add_argument("model")
    a.add_argument("--strength", default="1")
    a.add_argument("--seed", type=int, default=1000)
    a.add_argument("--moments", type=int, default=200, help="an opponent")
    a.add_argument("--games", type=int, default=20)
    a.add_argument("--against", choices=("fox", "marth"))
    a.add_argument("--each", action="store_true",
                   help="print every moment too")
    o = a.parse_args()
    pilot = M.load(o.model)
    for s in o.strength.split(","):
        rows = []
        for k, m in enumerate(OPPONENTS):
            if o.against not in (None, m.split("_")[0]):
                continue
            with arena.Table(o.games, "fox", m.split("_")[0],
                            seed=o.seed + 100 * k) as t:
                r = moments(pilot, M.load(m), t, float(s), o.seed + k,
                            o.moments)
            print(json.dumps(dict(strength=float(s), against=m,
                                  **summary(r))), flush=True)
            rows += [dict(x, against=m) for x in r]
        print(json.dumps(dict(strength=float(s), against=o.against or "both",
                              model=o.model, seed=o.seed, **summary(rows),
                              **(dict(each=rows) if o.each else {}))),
              flush=True)


if __name__ == "__main__":
    main()
