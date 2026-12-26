"""The general search tree (src/host/engine_game.h, search.game) against
the game it plays:

    python -u tests/engine/game.py

- it leaves the game as it was, and searched twice says the same;
- each side is offered what its fighter can do, whatever the position:
  standing apart, holding a grab, lying down, in shield, on the ledge's
  side of a smash it cannot stop;
- every exchange of its matrix is the game's: the two candidates' pads
  played from the same frame hurt whom it said, or no one;
- two Foxes standing alike at any distance: neither is better off, and
  no move left out of the matrix would change that;
- a second exchange searched, it still ends within its budget of frames;
- with a time limit it answers in about that time;
- a side off the stage that cannot get back is as good as dead, one that
  can is not (at spots a recovery was flown from), and asking changes
  nothing else the search says.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import NONE, SHIELD, check, done, place, put  # noqa: E402

from native import Native  # noqa: E402
from melee_engine import sense as S  # noqa: E402
from melee_engine.general import _ask  # noqa: E402
from melee_engine.search import game  # noqa: E402

THROWS = {"fthrow", "bthrow", "uthrow", "dthrow"}
GETUPS = {"wait", "getup", "getup_attack", "getup_in", "getup_out"}
GRAB = (0x10, 0, 0, 0, 0, 0, 0)
FSMASH = (0, 0, 0, 127, 0, 0, 0)
DTHROW = (0, 0, -127, 0, 0, 0, 0)
BUDGET = 120                  # frames a situation is waited for


def names(choices):
    return [c.name for c in choices]


def until(n, pads, test, what):
    """Frames played with `pads(f)` ((port 0's, port 1's)) until `test` of
    the state holds."""
    for f in range(BUDGET):
        if test(n.state()["p"]):
            return
        mine, theirs = pads(f)
        put(n, 0, mine)
        put(n, 1, theirs)
        n.step()
    raise RuntimeError("waited %d frames for %s" % (BUDGET, what))


def against_game(n, g):
    """Every exchange of `g` played for real: (how many, those that hurt
    someone else than it said)."""
    wrong, tried = [], 0
    start = n.snapshot()
    before = [p["percent"] for p in n.state()["p"][:2]]
    for i, a in enumerate(g.sides[0]):
        for j, b in enumerate(g.sides[1]):
            frames, *hurt = g.cells[i][j]
            if not frames or "goes_on" in (a.name, b.name):
                continue
            n.restore(start)
            tried += 1
            pads = a.raw(), b.raw()
            for f in range(frames):
                for port in (0, 1):
                    put(n, port, pads[port][f] if f < len(pads[port])
                        else NONE)
                n.step()
            after = [p["percent"] for p in n.state()["p"][:2]]
            # (whom it hurt, not by how much: what a hit fighter does
            # next is the search's own choice, not these pads)
            got = [y > x for x, y in zip(before, after)]
            if got != [h > 0 for h in hurt]:
                wrong.append("%s against %s: %s, it said %s" % (
                    a.name, b.name, after, hurt))
    n.restore(start)
    n.drop(start)
    return tried, wrong


# off the stage: units past the ledge, height, jumps used, does it get back
# (recover.Pilot does from the first ones and not from the others)
SPOTS = {
    "fox": ((-20, -90, 2, False), (15, 10, 1, True), (15, -10, 2, True), (20, -55, 2, True),
            (75, 20, 2, True), (110, -40, 1, True), (100, -90, 2, False)),
    "sheik": ((15, 10, 1, True), (20, -55, 2, True), (75, 20, 1, True),
              (100, -90, 2, False)),
    "marth": ((15, -10, 2, True), (20, -55, 1, True), (75, 20, 1, True),
              (100, -70, 2, False)),
    "jigglypuff": ((15, 10, 1, True), (110, -40, 1, True),
                   (20, -55, 6, False)),
}


def answers(n, words):
    """The search's reply, without the time it took."""
    return [" ".join(x.split()[:-1]) if x.startswith("game ") else x
            for x in _ask(n, 0, 1, 18, 2, 3000, "width=4 " + words)]


def way_home(char):
    with Native() as n:
        n.start("fox", char, "final-destination", 1)
        half = abs(n.ledge(side="right")[0])
        wrong, was = [], None
        for out, y, used, back in SPOTS[char]:
            n.place(0, 0.0, 0.0, 1, False, 0.0)
            n.launch(1, half + out, y, 20.0, 1.0, 45, 1, used)
            put(n, 0, NONE)
            put(n, 1, NONE)
            n.step(4)
            was = n.state_hash()[0]
            said = next(x for x in _ask(n, 0, 1, 18, 1, 0, "back=1")
                        if x.startswith("back ")).split()
            if (said[1] == "1") != back or n.state_hash()[0] != was:
                wrong.append((out, y, used, said))
        check("%s off the stage: whether it gets back" % char, not wrong,
              repr(wrong) if wrong else "%d spots" % len(SPOTS[char]))
        # (the last spot: lost)
        off, on = (float(next(x for x in _ask(
            n, 0, 1, 18, 1, 0, "list=1 home=%d" % home)
            if x.startswith("still ")).split()[1]) for home in (0, 1))
        check("lost there, it is worth a stock", abs(on - off - 100) < 0.01,
              "%.1f, not asked %.1f" % (on, off))
        check("asked with a stock worth nothing, all else is the same",
              answers(n, "ko=0 home=1") == answers(n, "ko=0 home=0"))


def show(g):
    return "value %.1f, %d nodes, %d deep, %d frames, %.0f ms; %s; %s" % (
        (g.value, g.nodes, g.deepest, g.frames, g.ms) + tuple(
            "/".join("%s %.2f" % (c.name, c.share) for c in side
                     if c.share > 0.02) for side in g.sides))


def main():
    with Native() as n:
        n.start("fox", "fox", "final-destination", 1)
        # -- standing apart ---------------------------------------------------
        place(n, -20.0, 20.0)
        was = n.state_hash()[0]
        g = game(n, 0, 1, depth=1)
        check("the game is as it was after a search",
              n.state_hash()[0] == was)
        again = game(n, 0, 1, depth=1)
        check("searched again it says the same",
              again.table == g.table and again.value == g.value and
              names(again.sides[0]) == names(g.sides[0]))
        check("standing apart both have a choice, and each mix is whole",
              all(len(s) >= 5 and abs(sum(c.share for c in s) - 1) < 0.01
                  for s in g.sides), show(g))
        even = []
        for x in (5.0, 7.0, 10.0, 15.0, 20.0):
            place(n, -x, x)
            even.append((x, game(n, 0, 1, depth=1, budget=60000)))
        check("two Foxes standing alike, near or far: neither better off, "
              "and no move left out would change it",
              all(abs(e.value) < 1.5 and max(e.open) < 1.0 and
                  min(e.open) >= 0 for _, e in even),
              "; ".join("%g: %.2f, open %.2f %.2f, %d frames" % (
                  (x, e.value) + e.open + (e.frames,)) for x, e in even))
        place(n, -20.0, 20.0)
        tried, wrong = against_game(n, game(n, 0, 1, depth=1))
        check("its exchanges are the game's", tried > 20 and not wrong,
              "%d played; %s" % (tried, "; ".join(wrong[:3]) or "all alike"))
        place(n, -7.0, 7.0)
        near = game(n, 0, 1, depth=1)
        tried, wrong = against_game(n, near)
        check("and close by, where most of them connect",
              tried > 20 and not wrong and any(
                  c[1] > 0 or c[2] > 0 for r in near.cells for c in r),
              "%d played; %s; %s" % (tried, "; ".join(wrong[:3]) or
                                     "all alike", show(near)))
        # -- more than one exchange, on a budget ------------------------------
        deep = game(n, 0, 1, depth=3, budget=30000)
        check("a second exchange is searched, within the budget",
              deep.deepest >= 2 and deep.frames < 45000, show(deep))
        quick = game(n, 0, 1, depth=3, ms=60)
        check("with 60 ms it answers in about that",
              quick.ms < 120 and bool(quick.sides[0]), show(quick))
        # -- other positions --------------------------------------------------
        place(n, -5.0, 5.0)
        until(n, lambda f: (GRAB if f < 2 else NONE, NONE),
              lambda p: p[0]["state"] == S.CATCH_WAIT, "a grab")
        g = game(n, 0, 1)
        check("holding a grab: throws, and the held one goes on",
              set(names(g.sides[0])) <= THROWS and
              names(g.sides[1]) == ["goes_on"] and g.value > 0, show(g))
        until(n, lambda f: (DTHROW if f < 3 else NONE, NONE),
              lambda p: p[1]["state"] in (184, 192), "a missed tech")
        g = game(n, 0, 1)
        check("lying down: the getups", len(g.sides[1]) > 1 and
              set(names(g.sides[1])) <= GETUPS, show(g))
        place(n, -6.0, 6.0)
        for _ in range(12):
            put(n, 1, SHIELD)
            n.step()
        g = game(n, 0, 1)
        check("in shield: what comes out of it",
              len(g.sides[1]) > 2 and all(
                  x.startswith("oos_") or x.startswith("shield_") or
                  x in ("spotdodge", "roll_in", "roll_out")
                  for x in names(g.sides[1])), show(g))
        place(n, -12.0, 12.0)
        n.place(1, 12.0, 0.0, 1, False, 0.0)       # facing away
        n.step(3)
        for f in range(20):
            put(n, 1, FSMASH if f < 2 else NONE)
            n.step()
        g = game(n, 0, 1, react=10)
        idle = [row[0] for c, row in zip(g.sides[0], g.table)
                if c.name == "wait"]
        check("beside a smash that missed: they go on, and it pays to act",
              names(g.sides[1]) == ["goes_on"] and len(idle) == 1 and
              g.value > 0.0 and g.value - idle[0] > 1.0,
              "%s; waiting %s" % (show(g), idle))
    for char in SPOTS:
        way_home(char)
    return done()


if __name__ == "__main__":
    sys.exit(main())
