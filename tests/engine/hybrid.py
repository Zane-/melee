"""Who plays a two-part opponent, and when (tools/melee_engine/hybrid.py):

    python -u tests/engine/hybrid.py       # no game: made-up states

- the body has it while the two are apart, the engine from the frame they
  are close, first with the pads the body had already decided;
- it goes back once both have stood free and apart, not before;
- an attack in reach is seen `react` frames late, a hit at once;
- the script step is checked: its body, and what a body may be.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import check, done  # noqa: E402

from melee_engine import behave  # noqa: E402
from melee_engine import hybrid as H  # noqa: E402
from melee_engine import script  # noqa: E402
from melee_engine.player import Player  # noqa: E402

REACT = 8


class Never:
    """A thinker whose answers do not come."""

    def lead_for(self, kind):
        return 6

    def ready(self, tag):
        return False

    def submit(self, *a):
        pass

    def forget(self, tag):
        pass


class Body:
    def __init__(self):
        self.calls = []

    def pad(self, st, their):
        return (0, 1, 0, 0, 0, 0, 0)

    def plan(self, st, k):
        return [(0, 2, 0, 0, 0, 0, 0)] * k

    def played(self, raw, st, their):
        self.calls.append("played")

    def again(self, st):
        self.calls.append("again")

    def close(self):
        pass


def fighter(x, state=14):
    return dict(x=x, y=0.0, state=state, air=0, percent=0.0, hitlag=0,
                facing=1, hitstun=0)


def drive(frames):
    """`frames`: (its x, the player's state) a frame."""
    body = Body()
    player = Player(None, Never(), 1, 0, react=REACT, strict=True)
    d = H.Driver(body, player, H.Meeting(1, 0, REACT, 85.0))
    sticks = [d.pad({"p": [fighter(0.0, state), fighter(x)]})[1]
              for x, state in frames]
    return sticks, d, body


def main():
    sticks, d, body = drive([(40.0, 14)] * 10 + [(10.0, 14)] * 20 +
                            [(40.0, 14)] * 30)
    check("the body's until they are close, then the engine's",
          d.turns[0] == (10, "engine", "close") and sticks[:10] == [1] * 10,
          repr(d.turns))
    check("first the pads the body had decided",
          sticks[10:10 + REACT] == [2] * REACT and sticks[18] == 0,
          repr(sticks))
    back = 30 + H.CALM - 1
    check("the body's again once both have stood free and apart",
          d.turns[1][:2] == (back, "body") and len(d.turns) == 2 and
          sticks[back:] == [1] * (60 - back), repr(d.turns))
    check("the body is told what the engine pressed, and begins again once",
          body.calls == ["played"] * (back - 10) + ["again"])
    _, d, _ = drive([(30.0, 14)] * 10 + [(30.0, 60)] * 15)
    check("an attack in reach is seen its reaction late",
          d.turns[:1] == [(10 + REACT, "engine", "attack")], repr(d.turns))
    _, d, _ = drive([(30.0, 14)] * 10 + [(30.0, 80)] * 15)
    check("a hit at once", d.turns[:1] == [(10, "engine", "contact")],
          repr(d.turns))

    _, d, _ = drive([(10.0, 14)] * 30 + [(50.0, 14), (50.0, 60)] * 15)
    check("the player's attacks out of reach do not hold it",
          [t[1] for t in d.turns] == ["engine", "body"], repr(d.turns))

    # what the engine began is still being played when they are free and
    # apart; the player comes near again by its end
    player = Player(None, Never(), 1, 0, react=REACT, strict=True)
    body, played = Body(), []
    d = H.Driver(body, player, H.Meeting(1, 0, REACT, 85.0))
    player.at_rest = lambda: len(played) >= 60
    for x in [10.0] * 20 + [40.0] * 30 + [25.0] * 30 + [40.0] * 30:
        played.append(d.pad({"p": [fighter(0.0), fighter(x)]}))
    check("not given back for a moment as the player comes near again",
          d.turns == [(0, "engine", "close"),
                      (80 + H.CALM - 1, "body", "over")], repr(d.turns))

    # its own throw is the tech chase's from the first frame, once
    class Table:
        def __init__(self, ctx, spec):
            self.mode, self.start, self.done = "table", None, False
            self.stages = [dict(tab={}, answer=None)]
            self.frames, self.stopped = 0, False

        def pad(self, st):
            if self.start is None:
                self.start = st["p"][0]["percent"]
            self.frames += 1
            return (0, 3, 0, 0, 0, 0, 0)

        def stop(self):
            self.stopped = True

    def thrown(frames):
        player = Player(None, Never(), 1, 0, react=REACT, strict=True)
        made, kept = [], behave.Chase
        behave.Chase = lambda *a: made.append(Table(*a)) or made[-1]
        try:
            for k, (state, percent, answer) in enumerate(frames):
                f = fighter(0.0, state)
                f["percent"] = percent
                if made and answer:
                    made[-1].stages[0]["answer"] = [1]
                player.pad({"p": [f, fighter(10.0)]})
        finally:
            behave.Chase = kept
        return player, made
    p, made = thrown([(14, 0.0, 0)] * 3 + [(239, 0.0, 0)] * 10 +
                     [(80, 7.0, 0)] * 10 + [(183, 7.0, 1)] * 10)
    check("its throw begins one tech chase, whose damage does not end it",
          len(made) == 1 and p.chaser is made[0] and made[0].frames == 30 and
          not p.at_rest(), repr((len(made), made[0].frames)))
    p, made = thrown([(239, 0.0, 0)] * 10 + [(183, 7.0, 1)] * 5 +
                     [(80, 15.0, 1)] * 5)
    check("a hit of its answer does", len(made) == 1 and p.chaser is None and
          made[0].stopped and p.chased == 1)
    p, made = thrown([(239, 0.0, 0)] * 4)
    made[0].mode, made[0].stages = "live", []
    p.pad({"p": [fighter(0.0, 239), fighter(10.0)]})
    p.pad({"p": [fighter(0.0, 239), fighter(10.0)]})
    check("a throw with no table is the search's again",
          p.chaser is None and p.chases == 1)

    def wrong(step):
        return script.problems(dict(react=18, script=[step]))
    check("the script step is checked", not wrong(
        {"do": "hybrid", "body": {"do": "footsies"}, "close": 20}) and
        not wrong({"do": "hybrid", "body": {"model": {"gap": [20, 40]}}}) and
        wrong({"do": "hybrid"}) and
        wrong({"do": "hybrid", "body": {"do": "think"}}) and
        wrong({"do": "hybrid", "body": {"do": "hold", "pad": "fly"}}))
    return done()


if __name__ == "__main__":
    sys.exit(main())
