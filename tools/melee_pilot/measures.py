"""What a stretch of play was: the measures of the acceptance tests
(docs/ai/fox-pilot.md). `rec`: packed players [frames, 2], Fox first; its
first frame is the one before the first that counts."""
import numpy as np

import goals as G

TURNS, DASHING = 2, 0.70


def acts(rec):
    return np.minimum(rec["action"], 1023).astype(int)


def attacks(rec, who=0):
    """[(frame, move)] of the attacks begun, from frame 1."""
    a, age = acts(rec)[:, who], rec["age"][:, who]
    kind = G.ATTACK[a]
    new = (a[1:] != a[:-1]) | (age[1:] < age[:-1])
    same = (a[:-1] >= 341) & (a[1:] >= 341) & (kind[1:] == 6)
    f = np.flatnonzero(new & (kind[1:] >= 0) & ~same) + 1
    return [(int(i), int(kind[i])) for i in f]


def neutral(rec):
    a = acts(rec)
    return ~G.OUT[a].any(1) & (rec["y"] > -5).all(1)


def free(rec):
    return neutral(rec) & G.FREE[acts(rec)[:, 0]]


def hurt(rec):
    """The first frame Fox is hit, held, down, off the stage or dead; the
    length if none."""
    bad = G.OUT[acts(rec)[:, 0]] | (rec["y"][:, 0] <= -5)
    return int(np.argmax(bad)) if bad.any() else len(rec)


def gap(rec):
    return np.abs(rec["x"][:, 0] - rec["x"][:, 1])


def turns(rec):
    """Dashes begun the other way from the dash before, 30 frames apart at
    most."""
    a = acts(rec)[:, 0]
    d = np.flatnonzero((a[1:] == 20) & (a[:-1] != 20)) + 1
    f = rec["bits"][:, 0][d] & 1
    return int(((f[1:] != f[:-1]) & (np.diff(d) <= 30)).sum())


def share(rec, stance):
    t = dict(dash_dance=G.DD, stand=G.STAND, shield=G.SHIELD,
             crouch=G.CROUCH)[stance]
    return float(t[acts(rec)[1:, 0]].mean())


def holds(rec, stance):
    """Is the stretch this stance?"""
    if stance == "dash_dance":
        return turns(rec) >= TURNS and share(rec, stance) >= DASHING
    return share(rec, stance) >= 0.8


def contact(rec, f, within=30):
    """The attack begun on frame f: does it hit, grab or meet a shield in
    the frames after?"""
    b = acts(rec)[f:f + within + 1, 1]
    met = ((b >= 75) & (b <= 91)) | (b == 181) | ((b >= 223) & (b <= 243))
    return bool((met[1:] & ~met[:-1]).any())


def fit(rec, goal):
    """How well a future fits a goal, 0 to 1 a part (the baseline's
    choice). `rec` begins on the last frame already decided."""
    n = len(rec) - 1
    k = min(hurt(rec), n + 1)
    a = attacks(rec[:k])
    out = []
    if goal.get("gap"):
        lo, hi = goal["gap"]
        d = gap(rec[1:k])
        off = np.maximum(0, np.maximum(lo - d, d - hi))
        out.append((1 - np.minimum(off, 30) / 30).sum() / n)
    s = goal.get("stance")
    if s:
        x = share(rec[:k], s) * (k - 1) / n if k > 1 else 0
        out.append(0.5 * x + 0.5 * min(turns(rec[:k]), TURNS) / TURNS
                   if s == "dash_dance" else x)
    if goal.get("commit") == "hold":
        out.append((a[0][0] if a else k - 1) / n)
    if goal.get("commit") == "go":
        out.append(1 - 0.3 * a[0][0] / n if a else 0)
    if goal.get("move"):
        out.append(float(bool(a) and G.MOVES[a[0][1]] == goal["move"]))
    return float(np.mean(out)) if out else 0.0
