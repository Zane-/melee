"""The general search spread over copies of the game
(tools/melee_engine/general.py) against the same search in one game:

    python -u tests/engine/general.py

- the game is left as it was, and thought about twice says the same;
- it finds what one game finds: the same value for one exchange, both
  settled;
- two Foxes standing alike at any distance: neither is better off;
- with a time limit it answers in about that;
- a copy lost on the way changes nothing;
- with the other past the ledge, the ledge is a better place than the
  centre;
- its techs tech, each its own way, off throws that land late (Sheik's down
  throw, on the 22nd frame) and soon (Marth's forward throw), and its
  getups get up out of the bounce (Fox's down throw).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chase import to_throw  # noqa: E402
from common import NONE, check, done, place, put  # noqa: E402

from native import Native  # noqa: E402
from melee_engine.general import Crew, _ask, think  # noqa: E402
from melee_engine.recover import copies  # noqa: E402
from melee_engine.search import _segments, game  # noqa: E402

COPIES = 8


def said(plan):
    return [[(m.name, round(m.share, 3)) for m in s] for s in plan.sides]


def still(n):
    """What the position is worth as it is, to player 1."""
    for line in _ask(n, 0, 1, 18, 1, 0, "list=1"):
        if line.startswith("still "):
            return float(line.split()[1])
    raise RuntimeError("the list has no 'still'")


def with_copies(n, fn, count=COPIES):
    games = copies(n, count)
    if len(games) < count:
        raise RuntimeError("%d copies of %d" % (len(games), count))
    try:
        return fn(games)
    finally:
        for g in games:
            g.close()


def played(n, cpu, throw, names):
    """The states Fox goes through off `cpu`'s throw with each of the moves
    `names` of the search, played by hand: {name: [state, ...]}."""
    n.start("fox", cpu, "final-destination", 1)
    to_throw(n, throw, release=True)
    can = {}
    for line in _ask(n, 1, 0, 18, 1, 0, "list=1"):
        w = line.split()
        if w[0] == "can" and w[1] == "1" and len(w) > 2:
            can = {x.split(":")[2]: x.split(":")[0] for x in w[2].split(",")}
    out = {}
    for name in names:
        if name not in can:
            out[name] = []
            continue
        to_throw(n, throw, release=True)
        tried = next(x for x in _ask(n, 1, 0, 18, 1, 0, "try=1:" + can[name])
                     if x.startswith("tried ")).split(" ", 3)[3]
        to_throw(n, throw, release=True)
        seen = []
        for count, *raw in _segments(tried):
            for _ in range(count):
                put(n, 1, NONE)
                put(n, 0, tuple(raw))
                n.step()
                state = n.fighter(0).state
                if state not in seen[-1:]:
                    seen.append(state)
        out[name] = seen
    return out


def main():
    with Native() as n:
        n.start("fox", "fox", "final-destination", 1)
        place(n, -20.0, 20.0)
        was = n.state_hash()[0]

        def twice(games):
            return think(games, 0, 1, depth=1), think(games, 0, 1, depth=1)
        a, b = with_copies(n, twice)
        check("the game is as it was", n.state_hash()[0] == was)
        check("thought about twice it says the same",
              said(a) == said(b) and a.value == b.value, repr(a))
        even, alike = [], []
        for x in (5.0, 7.0, 10.0, 15.0, 20.0):
            place(n, -x, x)
            one = game(n, 0, 1, depth=1, budget=60000)
            many = with_copies(n, lambda g: think(g, 0, 1, depth=1))
            even.append((x, many))
            alike.append((x, one, many))
        check("two Foxes standing alike: neither better off, all settled",
              all(abs(p.value) < 1.5 and p.settled for _, p in even),
              "; ".join("%g: %r" % e for e in even))
        check("one game and many find the same value",
              all(abs(o.value - m.value) < 1.0 for _, o, m in alike),
              "; ".join("%g: %.2f %.2f" % (x, o.value, m.value)
                        for x, o, m in alike))
        place(n, -10.0, 10.0)
        plan = with_copies(n, lambda g: think(g, 0, 1, depth=3))
        check("given time it searches a second exchange", plan.deepest >= 2,
              repr(plan))
        plan = with_copies(n, lambda g: think(g, 0, 1, depth=3, ms=100))
        check("with 100 ms it answers in about that",
              plan.ms < 160 and all(plan.sides), repr(plan))

        def one_lost(games):
            crew = Crew(games)
            try:
                games[3].close()
                return think(crew, 0, 1, depth=1), len(crew.lost)
            finally:
                crew.close()
        whole = with_copies(n, lambda g: think(g, 0, 1, depth=1))
        plan, lost = with_copies(n, one_lost)
        check("a copy lost on the way changes nothing",
              lost == 1 and said(plan) == said(whole), repr(plan))

        # -- the ledge -------------------------------------------------------
        worth = {}
        for x in (0.0, 75.0):
            place(n, -20.0, 20.0)
            n.place(0, x, 0.0, 1, False, 0.0)
            n.place(1, 110.0, 10.0, -1, True, 0.0)
            worth[x] = still(n)
        check("the other past the ledge: beside it is better than centre",
              worth[75.0] > worth[0.0], repr(worth))

        # -- techs and getups ------------------------------------------------
        for cpu, throw in (("sheik", "dthrow"), ("marth", "fthrow")):
            got = played(n, cpu, throw, ("tech", "tech_in", "tech_out"))
            check("%s's %s: a tech in place, and one each way" % (cpu, throw),
                  199 in got["tech"] and
                  sorted(s for k in ("tech_in", "tech_out") for s in got[k]
                         if s in (200, 201)) == [200, 201], repr(got))
        got = played(n, "fox", "dthrow", ("getup", "getup_attack",
                                          "getup_in", "getup_out"))
        check("fox's dthrow: the getups get up", 186 in got["getup"] and
              187 in got["getup_attack"] and
              sorted(s for k in ("getup_in", "getup_out") for s in got[k]
                     if s in (188, 189)) == [188, 189], repr(got))
    return done()


if __name__ == "__main__":
    sys.exit(main())
