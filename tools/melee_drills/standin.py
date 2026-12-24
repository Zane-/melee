"""Stand-in players against a drill's live opponents: does it reward the
skill it teaches, and only that?

    python tools/melee_drills/standin.py DRILL --part N --who react|hold
        [--runs R] [--scenarios i,j] [--char fox] [--seed S]

react: moves about (footwork, 30 to 48 units away) and sees the game
`SEES` frames late, only what is on the screen: when the opponent has come
in fast enough it lets its dash end and crouches, a fake too; hit, it keeps
the stick down and then presses a down tilt. hold: sits in a crouch from the
start, and presses the same down tilt after a hit. Over an opponent on the
floor both walk up and crouch; react then dashes in with an attack once its
getup attack has hit or it is seen to stand or roll, and jabs one that lies
there; hold only holds down.

Said for each try: what the opponent went in with, the verdict, and the
frames from the opponent setting off to the hit. Then the counts.
"""
import argparse
import collections
import os
import random
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tools", "melee_native"))

from native import Native  # noqa: E402
from melee_course import engine  # noqa: E402
from melee_drills import format as F  # noqa: E402
from melee_drills.drill import JsonDrill  # noqa: E402
from melee_engine import sense as S  # noqa: E402
from melee_engine.behave import family  # noqa: E402
from melee_engine.drill import CROUCH, NONE, Footsies  # noqa: E402

SEES = 15           # frames late
CLOSED, OVER = 8.0, 6     # units come in over so many frames: it is coming
A = 0x100
LIES, STANDS = (184, 192), (186, 194)
ROLLS = (188, 189, 196, 197)
FLOOR = tuple(range(183, 199))


class Player:
    def __init__(self, s, drill, who, seed):
        self.s, self.d, self.who = s, drill, who
        self.body = Footsies(s.person, s.cpu_port, band=(30.0, 48.0),
                             rng=random.Random(seed), half=85.5)
        self.body.keep = True
        self.hist = collections.deque(maxlen=SEES + OVER + 1)
        self.down = 0           # frames it still means to crouch
        self.was_hit = False
        self.t = 0
        self.went = None        # what the opponent went in with, last
        self.go = 0             # frames since it set off, at the hit
        self.seen = collections.deque(maxlen=SEES + 1)
        self.stop = 0           # a frame count: crouching over it since
        self.play = []          # pads still to press

    def over(self, me, op):
        """Someone on the floor: walk up to it and crouch; "react" then
        answers what it sees it do, `hold` only holds down."""
        self.seen.append((op["state"], op["x"]))
        way = 1 if op["x"] >= me["x"] else -1
        if self.play:
            b, x, y = self.play.pop(0)
            return (b, x * 127 * way, y * 127) + NONE[3:]
        if not self.stop:
            if abs(op["x"] - me["x"]) > 12:
                return (0, 60 * way) + NONE[2:]
            self.stop = self.t
        did = self.seen[0][0]
        if self.who == "react" and me["state"] in S.SQUATS[:2]:
            dash = [(0, 1, 0)] * 8 + [(A, 1, 0)] * 2 + [(0, 0, 0)] * 40
            if self.was_hit or did in STANDS or did in ROLLS:
                self.went = "attack" if self.was_hit else \
                    "stand" if did in STANDS else "roll"
                self.play = dash
            elif did in LIES and self.t - self.stop > 55:
                self.went = "lay there"
                self.play = [(0, 0, 0)] * 9 + [(A, 0, 0)] * 2 + \
                    [(0, 0, 0)] * 30
        return CROUCH

    def coming(self):
        """As seen: the opponent, moving itself, has closed in."""
        if len(self.hist) < self.hist.maxlen:
            return False
        old, now = self.hist[0], self.hist[OVER]
        side = 1 if old[0] >= old[1] else -1
        return (old[0] - now[0]) * side >= CLOSED and \
            abs(now[0] - now[1]) < 40

    def __call__(self, game, frame):
        st = game.state()
        me, op = st["p"][self.s.person], st["p"][self.s.cpu_port]
        self.t += 1
        self.hist.append((op["x"], me["x"]))
        o = getattr(getattr(self.d.op_script, "cur", None), "opp", None)
        if o is not None and o.line is not None and \
                o.committed is not None and not self.was_hit:
            self.went, self.go = family(o.line.names), o.frame - o.committed
        if 75 <= me["state"] <= 91:
            self.was_hit = True
        raw = NONE
        if op["state"] in FLOOR or self.stop:
            raw = self.over(me, op)
        elif self.was_hit:
            raw = CROUCH
            if me["state"] in S.SQUATS[:2] + (42,) and self.t % 2:
                raw = (A,) + CROUCH[1:]
        elif self.who == "hold":
            raw = CROUCH
        else:
            if self.coming():
                self.down = 30
            if self.down:
                self.down -= 1
                raw = NONE if me["state"] in (S.DASH, S.TURN) else CROUCH
                self.body.queue = []
            else:
                raw = self.body.next(st)
        b, lx, ly, cx, cy, lt, rt = raw
        self.s.set_player_pad(b, lx, ly, cx, cy, max(lt, rt))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("drill")
    ap.add_argument("--part", type=int, default=0)
    ap.add_argument("--who", choices=("react", "hold"), default="react")
    ap.add_argument("--runs", type=int, default=6)
    ap.add_argument("--scenarios")
    ap.add_argument("--char", default="fox")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    spec = F.load(a.drill)
    drill = JsonDrill(spec)
    said, went = collections.Counter(), collections.Counter()
    with Native() as game:
        s = engine.Session(drill, game, character=a.char, live=False, seed=1,
                           dpad=False)
        sc = spec["parts"][a.part]["scenario"]
        for k in [int(x) for x in a.scenarios.split(",")] if a.scenarios \
                else sc:
            for n in range(a.runs):
                drill.set_part(a.part)
                drill.scenario_at = k
                s.scenario = at = sc.index(k)
                p = Player(s, drill, a.who, a.seed + 1000 * k + n)
                r = s.run(demo=False, scenario=at,
                          run=a.seed + 1000 * k + n, each_frame=p)
                w = "right" if r.get("success") else \
                    r.get("words", "?").split(":")[0]
                said[w] += 1
                went[p.went] += 1
                print("try | %s | %s | %s | %d" % (
                    spec["scenarios"][k]["name"], p.went, w, p.go),
                    flush=True)
    print("%s, part %d, %s: %s | %s" % (a.drill, a.part + 1, a.who,
                                        dict(said), dict(went)))


if __name__ == "__main__":
    main()
