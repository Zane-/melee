"""Check 1: are the goals true? N labels drawn at random from what the
loader hands the network, each held against its replay by other means.

    PY -I tools/melee_pilot/audit.py [--n 100] [--seed 1] [--data BATCH,...]

What is other: the frames come from the replay's parquet file through
slippi-ai's reader, not the packed file; the states are known by their names
in the game's own source (forward.h), not the labeller's numbers; and each
part of a goal is judged by a rule of its own, written from what the words
mean. The goal is taken from the batch the network would get, so the check
covers when it is shown too: a goal on the network's frame t is about frame
t + 19 on. Every label, its verdict and what the Fox did, frame by frame, is
written to audit/labels-SEED.txt.
"""
import argparse
import itertools
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402
import numpy as np                                       # noqa: E402

import loader                                            # noqa: E402
import verify                                            # noqa: E402

LATE = 19               # frames from what the network sees to what it does
FT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                  "src", "melee", "ft", "kinds")


def state_names():
    """Action state number -> name, from the game's source."""
    out, n = {}, None
    text = open(os.path.join(FT, "ftCommon", "forward.h")).read()
    i = text.index("ftCo_MS_DeadDown")
    for k, m in enumerate(re.finditer(r"ftCo_MS_(\w+)",
                                      text[i:text.index("}", i)])):
        out[k] = m.group(1)
    n = [k for k, v in out.items() if v == "Count"][0]
    text = open(os.path.join(FT, "ftFox", "forward.h")).read()
    i = text.index("ftFx_MS_SpecialNStart")
    for k, m in enumerate(re.finditer(r"^\s*ftFx_MS_(\w+)",
                                      text[i - 4:text.index("}", i)], re.M)):
        out[n + k] = m.group(1)
    return out


NAMES = state_names()
HELPLESS = ("Dead", "Rebirth", "Damage", "Down", "Passive", "ShieldBreak",
            "Fura", "Capture", "Thrown", "Cliff", "Entry", "Bury",
            "FallSpecial", "Fly", "Stop", "Sleep", "MissFoot", "Koopa",
            "Yoshi", "Barrel")
MOVE = {"AttackAirN": "nair", "Catch": "grab", "CatchDash": "grab",
        "AttackHi4": "up_smash", "AttackDash": "dash_attack",
        "SpecialLwStart": "shine", "SpecialAirLwStart": "shine"}


def helpless(name):
    return name.startswith(HELPLESS)


def begins(name):
    """The move a state's name begins, or None."""
    if name in MOVE:
        return MOVE[name]
    if name.startswith("AttackAir"):
        return "aerial"
    if name.startswith("Attack") and name not in (
            "Attack12", "Attack13", "Attack100Loop", "Attack100End"):
        return "other"
    if name.startswith("Special") and (name.endswith("Start") or
                                       "HiHold" in name):
        return "other"
    return None


def judge(goal, first, last, me, them):
    """[] or what is wrong. The goal holds on frames first .. last."""
    fox = [NAMES.get(int(a), "?") for a in me.action]
    opp = [NAMES.get(int(a), "special") for a in them.action]
    bad = []
    if helpless(fox[first]) or helpless(opp[first]):
        bad.append("not neutral: %s / %s" % (fox[first], opp[first]))
    # every attack begun from `first` on, walking the frames
    begun = []
    for f in range(first + 1, min(last + 60, len(fox))):
        m = begins(fox[f])
        if m and fox[f] != fox[f - 1] and not (
                m == "other" and fox[f - 1].startswith("Special") and
                fox[f].startswith("Special")):
            begun.append((f, m))
    long = last - first + 1 >= 90      # told for so long: the tests' words
    dist = [abs(float(me.x[f]) - float(them.x[f]))
            for f in range(first, last + 1)]
    if "gap" in goal:
        lo, hi = goal["gap"]
        k = 60 if long else min(45, max(0, len(dist) - 20))
        seen = [d for i, d in enumerate(dist) if i >= k and
                not begins(fox[first + i]) and
                not fox[first + i].startswith(("Special", "Escape", "Catch",
                                               "Attack", "LandingAir"))]
        room, need = (5.0, 0.75) if long else (0.5, 0.95)
        within = sum(lo - room <= d <= hi + room for d in seen)
        if seen and within < need * len(seen):
            bad.append("gap: %d of %d frames in %.0f-%.0f" % (
                within, len(seen), lo, hi))
        if hi - lo > max(dist) - min(dist) + 17:
            bad.append("gap: wider than what happened")
    if "stance" in goal:
        s = goal["stance"]
        part = fox[min(first + 15, last - 20):last + 1]
        if s == "dash_dance":
            moving = sum(n in ("Dash", "Turn", "TurnRun", "Run", "RunDirect")
                         for n in fox[min(first + 15, last):last + 1])
            v = [float(me.x[f + 1] - me.x[f]) for f in range(first, last)]
            way = [x > 0 for x in v if abs(x) > 0.8]
            turns = sum(a != b for a, b in zip(way, way[1:]))
            if moving < 0.7 * max(1, last + 1 - min(first + 15, last)) or \
                    turns < 1:
                bad.append("dash dance: %d moving, %d turns" % (moving,
                                                                turns))
        else:
            want = {"stand": ("Wait",), "crouch": ("Squat", "SquatWait"),
                    "shield": ("GuardOn", "Guard", "GuardOff", "GuardSetOff",
                               "GuardReflect")}[s]
            n = sum(x in want for x in part)
            if n < 0.8 * len(part):
                bad.append("%s: %d of %d frames" % (s, n, len(part)))
    if goal.get("commit") == "hold":
        inside = [x for x in begun if x[0] <= last]
        if inside:
            bad.append("hold: %s on frame %d" % (inside[0][1],
                                                 inside[0][0] - first))
        if last - first + 1 < 60:
            bad.append("hold: only %d frames" % (last - first + 1))
    if goal.get("commit") == "go" and not (begun and
                                           begun[0][0] - first <= 45):
        bad.append("go: no attack in 45 frames")
    if "move" in goal:
        if not begun or begun[0][1] != goal["move"]:
            bad.append("move: %s came" % (begun[0][1] if begun else "none"))
        else:
            # pressed for: A, B, Z or the C-stick just before (0.13 here is
            # 0.26 of full tilt: people's aerials come from 0.28 on)
            f = begun[0][0]
            c = me.controller
            r = slice(max(0, f - 12), f + 1)
            if not (c.buttons.A[r].any() or c.buttons.B[r].any() or
                    c.buttons.Z[r].any() or
                    (np.abs(c.c_stick.x[r] - 0.5) > 0.13).any() or
                    (np.abs(c.c_stick.y[r] - 0.5) > 0.13).any()):
                bad.append("move: nothing was pressed for it")
    return bad


def line(first, last, me, them):
    fox = [NAMES.get(int(a), "?") for a in
           me.action[first:min(last + 6, len(me.action))]]
    out = " ".join("%s*%d" % (k, len(list(g)))
                   for k, g in itertools.groupby(fox))
    g = [abs(float(me.x[f] - them.x[f])) for f in (first, (first + last) // 2,
                                                   last)]
    return out + " | gap %.0f, %.0f, %.0f" % tuple(g)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--n", type=int, default=100)
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--data")
    a.add_argument("--long", type=float, default=0.0,
                   help="how often a segment is a long goal")
    a.add_argument("--least", type=int, default=1,
                   help="only goals told for so many frames")
    o = a.parse_args()
    import goals
    games = loader.Games("train", o.data.split(",") if o.data else None)
    src = loader.Source(games, 1, 80, o.seed, mirror=False, long=o.long)
    rng = np.random.default_rng(o.seed + 1000)
    d = os.path.join(paths.HOME, "audit")
    os.makedirs(d, exist_ok=True)
    out, right = [], 0
    for i in range(o.n):
        row = src.rows[0]
        while True:
            row.load()
            g = row.goal
            key = g[:, :-1]
            cut = np.flatnonzero(np.concatenate(
                [[True], (key[1:] != key[:-1]).any(1) |
                 (g[1:, -1] < g[:-1, -1]), [True]]))
            segs = [(s, e) for s, e in zip(cut[:-1], cut[1:]) if key[s].any()
                    and e - s >= o.least]
            if segs:
                break
        s, e = segs[int(rng.integers(len(segs)))]
        side = row.side
        game = verify.read_game(side["md5"])
        me, them = (game.p0, game.p1) if side["me"] == 0 else (game.p1,
                                                               game.p0)
        goal = goals.read(g[s])
        first, last = s + LATE, e - 1 + LATE
        bad = judge(goal, first, last, me, them)
        right += not bad
        out.append("%3d %s  %s port %d, frames %d-%d (shown from %d)\n"
                   "    goal %s\n    did  %s\n%s" % (
                       i + 1, "WRONG" if bad else "right", side["md5"],
                       side["me"], first, last, s, goal,
                       line(first, last, me, them),
                       "    " + "; ".join(bad) + "\n" if bad else ""))
    f = os.path.join(d, "labels-%d.txt" % o.seed)
    open(f, "w").write("\n".join(out) + "\n%d of %d right\n" % (right, o.n))
    print("%d of %d right: %s" % (right, o.n, f))


if __name__ == "__main__":
    main()
