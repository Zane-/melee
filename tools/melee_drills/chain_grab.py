"""Fox's chain grab on a fast faller, measured in the game.

For an opponent, its damage and its DI through Fox's up throw (the stick
held anywhere from hard away from Fox to hard behind him): the inputs
that regrab it before it can act, and how many frames wide each is. Each
case is played in the native build: the grab, the up throw with the
opponent's stick held, then one way of following it and a grab on one
frame, every way and every frame in turn:

- "z": Z where Fox stands;
- "walk": the stick tilted toward where it falls for N frames (behind
  him: a turn), then Z;
- "dash": a dash that way for N frames, then X or Y and Z on the next
  frame (the jump-cancelled grab).

    python tools/melee_drills/chain_grab.py [--opponents fox,falco]
        [--percents 10-50] [--jobs N] [--out FILE]
    python tools/melee_drills/chain_grab.py --table [--least N]

Writes data/actor/chain_grab.json:
    {"di": [...], "regrabs": {OPPONENT: {PERCENT: {DI: CASE}}}}
DI: the game's stick value, +1 hard away from Fox, -1 hard behind him
(0.35 slight, 0.65 mid). CASE, in frames of the try (1: the up throw's
first frame): "release" (the opponent leaves Fox's hands), "free" (Fox
can act), "over" (the opponent can: its hitstun is over or it is on its
feet), "lands" (where it comes down, units in front of Fox), and "plan":
the way with the most frames its grab may be pressed on ("kind",
"frames" N, "press": the middle one of them, "window": how many; for a
dash the X or Y, Z a frame later), or null: no regrab. "ways": every way
that regrabs, by kind and frames ("dash2"), its "window" and "press".

fox-uthrow-chaingrab's last part draws its opponent's DI at every throw
and its damage for every try: `top(opponent)` is the most damage up to
which every DI leaves a window of LEAST frames or more, which the drill's
range ends at. tests/engine/chain_grab.py plays the drill with a stand-in
that reads the DI and plays the plan.
"""
import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for _p in (os.path.join(ROOT, "tools", "melee_native"),
           os.path.join(ROOT, "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

OUT = os.path.join(ROOT, "data", "actor", "chain_grab.json")
DIS = (0.0, 0.35, -0.35, 0.65, -0.65, 1.0, -1.0)
WORDS = {0.0: "no DI", 0.35: "slight DI away", -0.35: "slight DI behind",
         0.65: "mid DI away", -0.65: "mid DI behind", 1.0: "hard DI away",
         -1.0: "hard DI behind"}
LEAST = 3               # frames a regrab's window has at least, in the drill
NONE = (0, 0, 0, 0, 0, 0, 0)
Z, X = 0x10, 0x400
THROW_UP = 221
STICK = 80              # the pad's value that is the stick all the way
TILT = 50               # a tilt: a walk, a turn (no dash)
# (frames of the stick: more than these found no wider window anywhere)
DASHES = (2, 3, 4, 5, 6)
WALKS = (1, 2, 3, 4)


def put(n, port, raw):
    b, lx, ly, cx, cy, lt, rt = raw
    n.h.pads[port].update(buttons=b, lx=lx, ly=ly, cx=cx, cy=cy, lt=lt,
                          rt=rt, connected=True)
    n._dirty.add(port)


def follow(free, side, kind, frames, g):
    """Fox's pad on frame `t` after the release: the stick toward `side`
    from his first free frame for `frames` frames ("dash": all the way,
    then X at `g` and Z at `g` + 1; "walk": tilted, then Z at `g`); "z": Z
    alone at `g`."""
    def plan(t):
        if t < free:
            return NONE
        lx = 0
        if kind != "z" and t < free + frames:
            lx = (127 if kind == "dash" else TILT) * side
        b = 0
        if kind == "dash" and t == g:
            b = X
        if t == (g + 1 if kind == "dash" else g):
            b = Z
        return (b, lx, 0, 0, 0, 0, 0)
    return plan


def run(n, pct, di, plan=None, frames=160):
    """One throw: Fox at 0 grabs the opponent at 9 on frame 1 and throws
    it up; its stick held at `di` while it is held and thrown; `plan(t)`:
    Fox's pad from the release on. The record of every frame."""
    from melee_engine import sense as S
    n.clean()
    n.seed(1)
    n.place(0, 0.0, 0.0, 1, False, 0.0)
    n.place(1, 9.0, 0.0, -1, False, pct)
    put(n, 0, NONE)
    put(n, 1, NONE)
    n.step(3)
    lx = int(round(STICK * di))
    rec, thrown, released = [], None, None
    for f in range(1, frames + 1):
        st = n.state()
        me, op = st["p"][0], st["p"][1]
        if thrown is None and me["state"] == THROW_UP:
            thrown = f
        if released is None and thrown and op["state"] not in S.THROWN \
                and op["state"] not in S.CAPTURED:
            released = f
        pad = NONE
        if f == 1:
            pad = (Z, 0, 0, 0, 0, 0, 0)
        elif me["state"] == S.CATCH_WAIT:
            pad = (0, 0, 127, 0, 0, 0, 0)
        elif released and plan:
            pad = plan(f - released)
        put(n, 0, pad)
        put(n, 1, (0, lx, 0, 0, 0, 0, 0)
            if op["state"] in S.CAPTURED or op["state"] in S.THROWN
            else NONE)
        n.step()
        st = n.state()
        me, op = st["p"][0], st["p"][1]
        rec.append(dict(f=f, st=me["state"], ost=op["state"], ox=op["x"],
                        oy=op["y"], hs=op["hitstun"], free=S.free(me),
                        released=released))
    return rec


def case(n, pct, di):
    """The regrabs of one throw (the module's CASE), or None: no throw."""
    from melee_engine import sense as S
    rec = run(n, pct, di)
    rel = next((r["f"] for r in rec if r["released"]), None)
    ts = next((r["f"] for r in rec if r["st"] == THROW_UP), None)
    if rel is None or ts is None:
        return None
    free = next(r["f"] - rel for r in rec if r["f"] > rel and r["free"])
    over = next((r["f"] - rel for r in rec if r["f"] > rel and (
        r["hs"] <= 0 or r["ost"] in S.FREE)), 150)
    land = next((r for r in rec if r["f"] > rel + 3 and r["oy"] <= 0.01),
                None)
    off = rel - ts + 1
    side = 0 if di == 0 else (1 if di > 0 else -1)
    plans = [("z", 0)]
    if side:
        plans += [("dash", k) for k in DASHES] + [("walk", k) for k in WALKS]
    ways, best = {}, None
    for kind, k in plans:
        won = []
        for g in range(free + k, over + 2):
            r2 = run(n, pct, di, follow(free, side, kind, k, g),
                     frames=rel + over + 3)
            got = next((r["f"] - rel for r in r2 if r["f"] > rel + 3 and
                        r["ost"] in S.CAPTURED), None)
            if got and got <= over:
                won.append(g)
        if won:
            ways["%s%d" % (kind, k)] = dict(
                window=len(won), press=off + won[(len(won) - 1) // 2])
            # (the widest; of those, the simplest: Z alone, the fewest
            # frames of the stick)
            if best is None or len(won) > len(best[2]):
                best = (kind, k, won)
    out = dict(release=off, free=off + free, over=off + over,
               lands=round(land["ox"], 1) if land else None, ways=ways,
               plan=None)
    if best is not None:
        kind, k, won = best
        out["plan"] = dict(kind=kind, frames=k, window=len(won),
                           press=off + won[(len(won) - 1) // 2])
    return out


def work(job):
    from native import Native
    cpu, percents = job
    out = {}
    with Native() as n:
        n.start("fox", cpu, "final-destination", 1)
        for pct in percents:
            out[pct] = {}
            for di in DIS:
                out[pct][di] = case(n, float(pct), di)
    return cpu, out


def load(path=OUT):
    return json.load(open(path))


def window(data, cpu, pct, di):
    """The window of the widest regrab (0: none)."""
    c = data["regrabs"][cpu][str(pct)]["%g" % di]
    return c["plan"]["window"] if c and c["plan"] else 0


def top(data, cpu, least=LEAST):
    """The most damage up to which, from the least measured, every DI
    leaves a regrab `least` frames wide or more."""
    out = None
    for pct in sorted(int(p) for p in data["regrabs"][cpu]):
        if min(window(data, cpu, pct, di) for di in data["di"]) < least:
            break
        out = pct
    return out


def table(data, least=LEAST):
    dis = sorted(data["di"])
    print("%-12s" % "" + "".join("%13s" % ("%+g" % d) for d in dis))
    for cpu in data["regrabs"]:
        for pct in sorted(int(p) for p in data["regrabs"][cpu]):
            cells = []
            for d in dis:
                c = data["regrabs"][cpu][str(pct)]["%g" % d]
                p = c and c["plan"]
                cells.append("-" if not p else "%s%s x%d" % (
                    p["kind"], p["frames"] or "", p["window"]))
            print("%-7s %3d%%" % (cpu, pct) +
                  "".join("%13s" % c for c in cells))
        print("%s: every DI %d frames wide or more up to %s%%" % (
            cpu, least, top(data, cpu, least)))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--opponents", default="fox,falco")
    ap.add_argument("--percents", default="10-50",
                    help="LO-HI (every one) or a list: 10,20,30")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--table", action="store_true")
    ap.add_argument("--least", type=int, default=LEAST)
    args = ap.parse_args()
    if args.table:
        table(load(args.out), args.least)
        return 0
    if "-" in args.percents:
        lo, hi = (int(v) for v in args.percents.split("-"))
        percents = list(range(lo, hi + 1))
    else:
        percents = [int(v) for v in args.percents.split(",")]
    cpus = args.opponents.split(",")
    each = max(1, args.jobs // len(cpus))
    jobs = [(cpu, percents[i::each]) for cpu in cpus for i in range(each)]
    jobs = [j for j in jobs if j[1]]
    regrabs = {}
    with ProcessPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        for cpu, out in pool.map(work, jobs):
            regrabs.setdefault(cpu, {}).update(out)
    data = dict(di=list(DIS), words={"%g" % k: v for k, v in WORDS.items()},
                regrabs={cpu: {str(p): {"%g" % d: c for d, c in
                                        regrabs[cpu][p].items()}
                               for p in sorted(regrabs[cpu])}
                         for cpu in regrabs})
    json.dump(data, open(args.out, "w"), indent=1)
    print("wrote %s" % os.path.relpath(args.out, ROOT))
    table(data, args.least)
    return 0


if __name__ == "__main__":
    sys.exit(main())
