"""The drill fox-recovery-mixup's own words, and what its opponent knows.

    python -u tests/engine/recovery_drill.py [--tries 2]

- the player's "launch": every try begins with the player knocked off the
  stage, by a hit drawn for the try, the opponent standing in from that
  ledge; the same number, the same start;
- the event "returns": standing on the stage free to act ends a try as a
  success, hanging from the ledge does not;
- the opponent does not know what the player does before its reaction time:
  the same try played twice, the player's pads the same up to a frame and
  others from there on (a jump, the other way, a special, an air dodge); the
  opponent's pads stay the same for `react` frames after it.
"""
import argparse
import copy
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tools", "melee_native"))
sys.path.insert(0, os.path.join(ROOT, "tools", "melee_drills"))

from native import Native  # noqa: E402
from melee_drills import format as F  # noqa: E402
from melee_drills import recovery_habits as H  # noqa: E402

NONE = H.NONE
results = []


def check(what, ok, said=""):
    results.append(bool(ok))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", what,
                        "  (%s)" % said if said else ""), flush=True)


class Pads:
    """The player's pads, one a frame of the try, then `rest`; what both
    did. `alike`: a recovery's pads (H.StandIn) until its frame `at`."""

    def __init__(self, s, pads, stop=None):
        self.s, self.pads, self.stop = s, pads, stop
        self.theirs, self.states, self.k = [], [], 0

    def __call__(self, n, frame):
        s = self.s
        if frame < 0:
            return
        self.theirs.append(tuple(n.h.pads[s.cpu_port][k] for k in H.KEYS))
        p = n.state()["p"]
        self.states.append((p[s.person], p[s.cpu_port]))
        raw = self.pads[self.k] if self.k < len(self.pads) else NONE
        self.k += 1
        if self.stop and self.k > self.stop:
            s.end(None, "stopped")
        s.player_pad = dict(zip(H.KEYS, raw))
        s._set_pad(s.person, s.player_pad)


def fresh(d):
    d.op_memory, d.habits, d.op_script = {}, [], None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tries", type=int, default=2)
    args = ap.parse_args()
    spec = F.load(H.DRILL)
    starts = {}
    with Native() as n:
        d, s = H.session(n)
        half = None
        for run in range(24):
            for again in range(2):
                fresh(d)
                d.scenario_at = 5
                who = Pads(s, [], 3)
                s.run(run=run, scenario=1, demo=False, each_frame=who)
                half = half or abs(n.ledge()[0])
                me, op = who.states[1]
                starts.setdefault(run, []).append(
                    (d.launched["name"], d.launched["side"],
                     round(me["x"], 2), round(me["y"], 2), me["percent"],
                     round(op["x"], 2), me["state"]))
    a = [v[0] for v in starts.values()]
    check("the same try begins the same", all(
        v[0] == v[1] for v in starts.values()), next((
            v for v in starts.values() if v[0] != v[1]), ""))
    check("knocked off by a hit, in its hitstun", all(
        75 <= x[6] <= 91 for x in a), sorted({x[6] for x in a}))
    check("off both ledges", {x[1] for x in a} == {1, -1})
    check("by many kinds of hit", len({x[0] for x in a}) >= 6,
          "%d kinds in %d tries" % (len({x[0] for x in a}), len(a)))
    check("its damage drawn", len({x[4] for x in a}) > 12,
          "%d to %d%%" % (min(x[4] for x in a), max(x[4] for x in a)))
    check("the opponent stands in from that ledge", all(
        x[5] * x[1] > 0 and 7 <= half - abs(x[5]) <= 31 for x in a),
        "%.0f to %.0f units" % (min(half - abs(x[5]) for x in a),
                                max(half - abs(x[5]) for x in a)))

    # back, by the ledge: the try goes on while it hangs
    with Native() as n:
        d, s = H.session(n, still=True)
        hung = 0
        for run in range(8):
            fresh(d)
            who = H.StandIn(s, "up_b>ledge")
            who.begin(run)
            seen = []

            def each(g, f, who=who, seen=seen):
                who(g, f)
                if f >= 0:
                    me = g.state()["p"][s.person]
                    seen.append(me["state"] in (252, 253))
            d.scenario_at = 5
            r = s.run(run=run, scenario=1, demo=False, each_frame=each)
            if any(seen):
                hung += 1
                check("hung from the ledge, then stood on the stage: one "
                      "try, a success", r["success"] and not seen[-1],
                      "try %d" % run)
        check("the ledge was one of its ways", hung > 0, "%d of 8" % hung)

    # what it knows, and when
    react = spec["scenarios"][5]["opponent"]["react"]
    others = {"jump": (0x400, 0, 0, 0, 0, 0, 0),
              "the other way": (0, 127, 0, 0, 0, 0, 0),
              "up B": (0x200, 0, 127, 0, 0, 0, 0),
              "air dodge": (0x20, 0, -127, 0, 0, 0, 255)}
    early, compared, moved = [], 0, 0
    for k in (4, 5, 6, 7):
        with Native() as n:
            d, s = H.session(n)

            def play(run, pads, stop):
                fresh(d)
                d.scenario_at = k
                who = Pads(s, pads, stop)
                s.run(run=run, scenario=k - 4, demo=False, each_frame=who)
                return who
            for run in range(args.tries):
                fresh(d)
                d.scenario_at = k
                who = H.StandIn(s, "mix")
                who.begin(run)
                s.run(run=run, scenario=k - 4, demo=False, each_frame=who)
                base = copy.copy(who.pads)
                full = play(run, base, len(base))
                for i in range(3):
                    # (three frames of the try, two other things on each)
                    at = 25 + (len(base) - react - 30) * i // 3
                    for name in list(others)[i % 2::2]:
                        raw = others[name]
                        if raw == base[at]:
                            continue
                        w = play(run, base[:at] + [raw] * 3, at + react + 40)
                        # (theirs[j]: its pad of the frame before j's)
                        same = next((j for j in range(min(
                            len(w.theirs), len(full.theirs)))
                            if w.theirs[j] != full.theirs[j]), None)
                        compared += 1
                        if same is None:
                            continue
                        moved += 1
                        if same - 1 - at < react:
                            early.append((k, run, at, name, same - 1 - at))
    check("it answers nothing before its %d frames" % react, not early,
          "%d pairs, %d answered differently later; early: %s" % (
              compared, moved, early[:6]))
    print("%d of %d checks passed" % (sum(results), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
