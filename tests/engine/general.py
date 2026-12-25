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
  centre.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import check, done, place  # noqa: E402

from native import Native  # noqa: E402
from melee_engine.general import Crew, _ask, think  # noqa: E402
from melee_engine.recover import copies  # noqa: E402
from melee_engine.search import game  # noqa: E402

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
    return done()


if __name__ == "__main__":
    sys.exit(main())
