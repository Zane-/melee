"""Does the drill fox-recovery-mixup punish a habit? Its second part played
headless by stand-ins for the player, each a session of its own (the
opponent remembers the ways it has seen from one try to the next, as it
does while a person plays):

    python tools/melee_drills/recovery_habits.py [--runs 30] [--react 18]
        [--arms side_b>stage,mix] [--scenarios 4,5,6,7] [--still]
        [--forget] [--out FILE]

An arm is a way back (recover.route_key's: side_b>stage, up_b>stage,
side_b>ledge, up_b>ledge): the stand-in flies it whenever a route of that
kind gets it back, else the best there is. "mix": one of those four drawn
anew for each decision. "reads": the engine's own recovery, that looks at
the opponent and changes its way (recover.Pilot as it is). None of the
others looks. --still: against an opponent that stands still (what the
ways themselves are worth). --forget: the opponent remembers nothing from
one try to the next (what its memory is worth).

The same seeds in every arm: the same starts.
"""
import argparse
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "melee_native"))

from native import Native  # noqa: E402
from melee_course import engine  # noqa: E402
from melee_drills import format as F  # noqa: E402
from melee_drills.drill import JsonDrill  # noqa: E402
from melee_engine import recover as RC  # noqa: E402
from melee_engine.drill import Here  # noqa: E402

DRILL = "fox-recovery-mixup"
WAYS = ("side_b>stage", "up_b>stage", "side_b>ledge", "up_b>ledge")
STAND = [{"do": "hold", "pad": "stand"}]
KEYS = ("buttons", "lx", "ly", "cx", "cy", "lt", "rt")
NONE = (0, 0, 0, 0, 0, 0, 0)


def flown(n, port, target, wants, rng, flew):
    """A `decide` for the stand-in on `port`: `wants(rng)` names the way to
    take (None: the engine's choice)."""
    whole = RC.decide

    def decide(n_, port_, target_, *a, **k):
        if port_ != port or k.get("collect") is not None:
            return whole(n_, port_, target_, *a, **k)
        got = []
        d = whole(n_, port_, target_, *a, **dict(k, collect=got))
        want = wants(rng)
        cs = [c for c in got if want and c.res is not None and
              c.res.end in RC.GOOD and RC.route_key(
                  "%s>%s" % (c.kind.partition(">")[0], c.res.end)) == want]
        if cs and d and d.get("pads") is not None:
            c = max(cs, key=lambda c: c.score)
            d = dict(d, pads=[raw for frames, raw in c.segs
                              for _ in range(frames)],
                     kind="%s>%s" % (c.kind.partition(">")[0], c.res.end),
                     end=c.res.end, score=c.score)
        if d and d.get("kind"):
            flew.append(RC.route_key(d["kind"]))
        return d
    return whole, decide


class StandIn:
    """A Session's each_frame: the player's pad, from the reset on."""

    def __init__(self, s, arm):
        self.s, self.arm = s, arm
        self.pilot, self.flew, self.memory = None, [], {}
        self.pads, self.path = [], []

    def begin(self, run):
        self.rng = random.Random(run * 31 + 7)
        self.pilot, self.flew = None, []
        self.pads, self.path = [], []

    def __call__(self, n, frame):
        s = self.s
        st = n.state()
        if frame < 0 or st["p"][s.person] is None:
            return
        if self.pilot is None:
            reads = self.arm == "reads"
            half = abs(n.ledge()[0])
            self.pilot = RC.Pilot(
                Here(n), s.person, s.cpu_port, rng=self.rng, react=15,
                half=half, memory={}, char="fox", adapt=reads,
                predict=reads)
            wants = {"mix": lambda r: r.choice(WAYS),
                     "reads": lambda r: None}.get(
                         self.arm, lambda r: self.arm)
            self.swap = flown(n, s.person, s.cpu_port, wants, self.rng,
                              self.flew)
        their = tuple(n.h.pads[s.cpu_port][k] for k in KEYS)
        RC.decide = self.swap[1]
        try:
            raw = NONE if self.pilot.done else self.pilot.pad(st, their)
        finally:
            RC.decide = self.swap[0]
        self.pads.append(raw)
        s.player_pad = dict(zip(KEYS, raw))
        s._set_pad(s.person, s.player_pad)


def session(n, react=None, still=False, spec=None):
    spec = spec or json.loads(json.dumps(F.load(DRILL)))
    for sc in spec["scenarios"]:
        if still:
            sc["opponent"].update(script=STAND)
            sc["opponent"].pop("loop", None)
        elif react is not None:
            sc["opponent"]["react"] = react
    d = JsonDrill(spec)
    d.set_part(1)
    return d, engine.Session(d, n, character="fox", live=False, seed=1,
                             dpad=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--runs", type=int, default=30)
    ap.add_argument("--react", type=int)
    ap.add_argument("--arms", default=",".join(WAYS) + ",mix,reads")
    ap.add_argument("--scenarios", default="4,5,6,7")
    ap.add_argument("--still", action="store_true")
    ap.add_argument("--forget", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()
    out = []
    for k in map(int, args.scenarios.split(",")):
        for arm in args.arms.split(","):
            with Native() as n:
                d, s = session(n, args.react, args.still)
                d.scenario_at = k
                at = d._part_scenarios().index(k)
                who = StandIn(s, arm)
                back = first = 0
                for run in range(args.runs):
                    if args.forget:
                        d.op_memory, d.habits = {}, []
                        d.op_script = None
                    s.scenario = at
                    who.begin(run)
                    r = s.run(run=run, scenario=at, demo=False,
                              each_frame=who)
                    good = bool(r.get("success"))
                    back += good
                    first += good and run < args.runs // 2
                    out.append(dict(scenario=k, arm=arm, run=run, back=good,
                                    flew=who.flew, words=r.get("words"),
                                    start=(d.launched or {}).get("name")))
                print("%-16s %-14s back %d of %d (first half %d)" % (
                    d.spec["scenarios"][k]["name"], arm, back, args.runs,
                    first), flush=True)
                if args.out:
                    with open(args.out, "w") as f:
                        json.dump(out, f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
