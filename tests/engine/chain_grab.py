"""The chain grab's last part (data/drills/fox-uthrow-chaingrab.json, "Any
DI"), played on the headless game against the opponent a person meets: it
draws its DI at every throw (none, slight, mid or hard, away from Fox or
behind him) and its damage for every try.

    python -u tests/engine/chain_grab.py [--tries N]

A stand-in grabs, throws up, reads the stick the opponent holds through
the throw and its damage, and plays the regrab measured for that case
(tools/melee_drills/chain_grab.py, data/actor/chain_grab.json). For Fox
and for Falco, N tries each (40):

- the part's scenarios are the two opponents, nothing else;
- every try is counted and a regrab: whatever the opponent draws, the
  drill's promise holds (a regrab exists, three frames wide or more);
- the draws are a person's: every one of the seven DIs comes up, the
  damage covers its range, and no DI comes more than three tries running;
- the demonstration (hard DI away at the range's top) is a regrab;
- the drill's range ends within what was measured: every DI three frames
  wide or more at every damage of it.
"""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import check, done  # noqa: E402

from melee_course import engine  # noqa: E402
from melee_drills import chain_grab as CG  # noqa: E402
from melee_drills import format as F  # noqa: E402
from melee_drills.drill import JsonDrill  # noqa: E402
from melee_engine import sense as S  # noqa: E402

PART = 2
Z = 0x10
NAMES = {"fox": "Fox", "falco": "Falco"}


class StandIn:
    """Fox's pad for one try, frame by frame (chain_grab.run's own
    control: the grab, the throw, then the measured plan from the frame
    the opponent leaves his hands)."""

    def __init__(self, s, data, cpu):
        self.s, self.data, self.cpu = s, data, cpu
        self.new()

    def new(self):
        self.thrown = self.released = self.plan = None
        self.raw = 0
        self.pct = None
        self.case = None

    def __call__(self, game, frame):
        s = self.s
        me, op = s.c.me, s.c.cpu
        if frame == 0:
            self.new()
        if self.pct is None:
            self.pct = int(round(op.percent))
        if self.thrown is None and me.state == CG.THROW_UP:
            self.thrown = frame
        held = op.state in S.CAPTURED or op.state in S.THROWN
        if held:
            # (the stick it holds through the throw, as the game is given
            # it: read while it is held, played after)
            self.raw = game.h.pads[s.cpu_port].get("lx", 0) or self.raw
        if self.released is None and self.thrown is not None and not held:
            self.released = frame
            di = min(self.data["di"], key=lambda d: abs(
                d * CG.STICK - max(-CG.STICK, min(CG.STICK, self.raw))))
            self.di = di
            self.case = self.data["regrabs"][self.cpu][str(self.pct)][
                "%g" % di]
            p = self.case["plan"]
            rel = self.case["release"]
            self.plan = CG.follow(
                self.case["free"] - rel,
                0 if di == 0 else (1 if di > 0 else -1), p["kind"],
                p["frames"], p["press"] - rel)
        pad = CG.NONE
        if self.thrown is None and me.state == S.WAIT and frame % 4 == 2:
            pad = (Z, 0, 0, 0, 0, 0, 0)         # the grab
        elif me.state == S.CATCH_WAIT:
            pad = (0, 0, 127, 0, 0, 0, 0)       # the up throw
        elif self.plan is not None:
            pad = self.plan(frame - self.released)
        b, lx, ly, cx, cy, lt, rt = pad
        s.player_pad = dict(buttons=b, lx=lx, ly=ly, cx=cx, cy=cy, lt=lt,
                            rt=rt)
        s._set_pad(s.person, s.player_pad)


def plays(game, spec, data, cpu, tries):
    drill = JsonDrill(copy.deepcopy(spec))
    s = engine.Session(drill, game, character="fox", live=False,
                       seed=11 if cpu == "fox" else 12, dpad=False)
    drill.set_part(PART)
    at = next(i for i, e in enumerate(drill.deck) if e.cpu == cpu)
    s.scenario = at
    s.kept = cpu
    drill.scenario_at = drill.deck[at].data
    who = StandIn(s, data, cpu)
    lo, hi = spec["scenarios"][drill.deck[at].data]["opponent"]["percent"]
    seen, bad, others = [], [], 0
    for k in range(tries):
        r = s.run(each_frame=who, demo=False)
        others += s.kept != cpu
        if who.case is None:
            bad.append("try %d: no throw (%s)" % (k + 1, r.get("words")))
            continue
        seen.append((who.pct, who.di))
        if r.get("success") is not True:
            bad.append("%d%% %s: %s" % (who.pct, CG.WORDS[who.di],
                                        r.get("words")))
    name = NAMES[cpu]
    check("%s: every try a regrab, whatever it drew (%d tries)" % (
        name, tries), not bad and len(seen) == tries, "; ".join(bad[:6]))
    dis = [d for _, d in seen]
    pcts = [p for p, _ in seen]
    check("%s: every one of the seven DIs comes up" % name,
          set(dis) == set(data["di"]),
          ", ".join("%s x%d" % (CG.WORDS[d], dis.count(d))
                    for d in sorted(data["di"])))
    run = longest = 1
    for a, b in zip(dis, dis[1:]):
        run = run + 1 if a == b else 1
        longest = max(longest, run)
    check("%s: no DI more than three tries running" % name, longest <= 3,
          "%d running" % longest)
    check("%s: its damage drawn over the range (%d%% to %d%%)" % (
        name, lo, hi), min(pcts) >= lo and max(pcts) <= hi and
        max(pcts) - min(pcts) >= (hi - lo) * 0.6 and len(set(pcts)) >= 8,
        "%d%% to %d%%, %d different" % (min(pcts), max(pcts),
                                        len(set(pcts))))
    check("%s: it stays the opponent (the drill keeps it)" % name,
          others == 0)
    top = CG.top(data, cpu)
    check("%s: the range ends within the measured top: every DI %d frames "
          "wide or more at every damage of it" % (name, CG.LEAST),
          top is not None and lo >= 10 and hi <= top < hi + 5,
          "its range to %d%%, measured to %s%%" % (hi, top))
    # the demonstration: hard DI away at the top
    s2 = engine.Session(JsonDrill(copy.deepcopy(spec)), game,
                        character="fox", live=False, seed=3, dpad=False)
    s2.d.set_part(PART)
    s2.d.scenario_at = s2.d.deck[at].data
    s2.scenario = at
    r = s2.run(demo=True, scenario=at)
    check("%s: the demonstration is a regrab" % name,
          r.get("success") is True, str(r.get("words")))


def main():
    tries = 40
    if "--tries" in sys.argv:
        tries = int(sys.argv[sys.argv.index("--tries") + 1])
    from native import Native
    spec = F.load("fox-uthrow-chaingrab")
    data = CG.load()
    part = spec["parts"][PART]
    names = [spec["scenarios"][i]["name"] for i in part["scenario"]]
    check("the last part's scenarios are the opponents, and the drill keeps "
          "its opponent", names == ["Fox", "Falco"] and
          spec.get("keep") == "opponent", ", ".join(names))
    with Native() as game:
        for cpu in ("fox", "falco"):
            plays(game, spec, data, cpu, tries)
    return done()


if __name__ == "__main__":
    sys.exit(main())
