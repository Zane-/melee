"""The opponent that plays by the general search (melee_engine/player.py):

    python -u tests/engine/player.py

- a forked copy played on ("go=1") stands where the game itself comes to
  with the same pads, and can be searched from, played on again and copied;
  the game itself will not be played on that way;
- it plays: against a fighter that stands still it hits, and its decisions
  are for places it then is in;
- knocked off the stage it comes back;
- hit, held or thrown over the stage it is not "off" it, whatever height
  it is read at, and a recovery under way ends there; it mashes and holds
  a direction, never away over a near edge;
- what the player will do unseen is guessed from what they did: a dash
  dance goes on, a stick held stays held, taps on their own are let go of;
- a hit the copy had foreseen does not end what it does, any other does.
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import NONE, check, done, place, put  # noqa: E402

from native import Native, NativeError  # noqa: E402
from melee_engine.fork import Fork  # noqa: E402
from melee_engine.general import think  # noqa: E402
from melee_engine.player import (Habits, Later, Player, go,  # noqa: E402
                                 match)  # noqa: E402
from melee_engine.recover import copies  # noqa: E402

DASH = (0, 127, 0, 0, 0, 0, 0)
JUMP = (0x400, 0, 0, 0, 0, 0, 0)
NAIR = (0x100, 0, 0, 0, 0, 0, 0)


def same(where, st):
    return all(w[0] == p["state"] and abs(w[1] - p["x"]) < 0.001 and
               abs(w[2] - p["y"]) < 0.001 for w, p in zip(where, st["p"]))


def habits():
    left, right = (0, -127, 0, 0, 0, 0, 0), (0, 127, 0, 0, 0, 0, 0)

    def after(pad_at, frames=18):
        h = Habits()
        for t in range(120):
            h.note(pad_at(t))
        return h.guess(frames), [pad_at(120 + k) for k in range(frames)]

    def alike(a, b):
        return sum(x == y for x, y in zip(a, b)) / len(b)
    got, real = after(lambda t: left if t // 14 % 2 else right)
    check("a dash dance is expected to go on", alike(got, real) >= 0.8,
          "%.0f%% of the frames" % (100 * alike(got, real)))
    got, real = after(lambda t: right)
    check("a stick held, to stay held", got == real)
    got, real = after(lambda t: JUMP if t in (90, 91, 119) else NONE)
    check("a tap, to be let go of", alike(got, real) >= 0.9)


def main():
    habits()
    with Native() as n:
        n.start("fox", "marth", "final-destination", 1)
        half = abs(n.ledge(side="right")[0])
        place(n, -20.0, 20.0)
        mine = [DASH] * 7 + [JUMP] * 3 + [NONE] * 4 + [NAIR] * 2 + \
            [NONE] * 24
        theirs = [(0x20, 0, 0, 0, 0, 0, 255)] * 20 + [NONE] * 20
        with Fork(n) as copy:
            half_way = go(copy, 0, 1, mine[:12], theirs[:12])
            where = go(copy, 0, 1, mine[12:], theirs[12:])
            state = copy.state()
            again = copies(copy, 2)
            from_there = [think([copy] + again, 0, 1, depth=1).value,
                          think([copy] + again, 0, 1, depth=1).value]
            for g in again:
                g.close()
        try:
            go(n, 0, 1, mine, theirs)
            refused = False
        except NativeError:
            refused = True
        check("the game itself is not played on", refused)
        for f, (a, b) in enumerate(zip(mine, theirs)):
            put(n, 0, a)
            put(n, 1, b)
            n.step()
            if f == 11:
                check("a copy played on 12 frames stands where the game "
                      "does", same(half_way, n.state()), repr(half_way))
        put(n, 0, NONE)
        put(n, 1, NONE)
        check("and 28 more", same(where, n.state()) and same(where, state),
              repr(where))
        with Fork(n) as copy:
            real = think([copy], 0, 1, depth=1).value
        check("searched from there it says what the game there says",
              from_there == [real, real], repr((from_there, real)))

        place(n, -20.0, 20.0)
        p = Player(n, Later(n), 0, 1, depth=1, ms=100, half=half,
                   rng=random.Random(1))
        came = match(n, p, 8)
        check("against one who stands still it hits, and is not hit",
              came["dealt"] > 20 and came["taken"] == 0, repr(came))
        check("its decisions are for places it is then in",
              len(p.decisions) > 5 and p.missed <= len(p.decisions) // 5,
              "%d decisions, %d missed" % (len(p.decisions), p.missed))
        p.close()

        place(n, -20.0, 0.0)
        n.place(0, half + 25.0, 5.0, -1, True, 40.0)
        p = Player(n, Later(n), 0, 1, depth=1, ms=100, half=half,
                   rng=random.Random(2))
        back, died = None, 0
        for f in range(300):
            died += match(n, p, 1 / 60)["died"]
            me = n.state()["p"][0]
            if back is None and not me["air"] and abs(me["x"]) < half and \
                    me["state"] > 13:
                back = f
        check("put off the stage it comes back, and does not fall again",
              back is not None and not died,
              "on it after %s frames, at %.0f, %.0f" % (
                  back, me["x"], me["y"]))
        p.close()

        p = Player(n, Later(n), 0, 1, half=half)

        def at(state, x, y, percent=0.0, them=0.0):
            return dict(p=[dict(state=state, x=x, y=y, air=1, percent=percent),
                           dict(state=14, x=them, y=0.0, air=0, percent=0.0)])

        hit = at(86, -25.0, -6.0)           # knocked down, read below 0
        over, off = p._off(hit["p"][0]), p._off(at(86, half + 10.0, -6.0)[
            "p"][0])
        check("hit over the stage it is not off it, past the edge it is",
              not over and off, repr((over, off)))

        class Going:
            stopped = done = False

            def pad(self, st, their):
                return NONE

            def stop(self):
                self.stopped = True

        p.pilot = going = Going()
        raw = p._recover(at(227, -15.0, 0.0), NONE)     # held
        check("held over the stage, a recovery under way ends",
              raw is None and going.stopped and p.pilot is None)
        mash = {p._idle(at(227, -15.0, 0.0), k) for k in range(4)}
        check("held, it mashes", len(mash) > 1, repr(mash))
        low, high, edge = (p._idle(s)[1:3] for s in (
            at(88, 10.0, 5.0), at(88, 10.0, 5.0, 100.0),
            at(88, half - 10.0, 5.0)))
        check("sent flying it holds away, up and in when hurt, never out "
              "over a near edge", low[0] > 0 and high[0] < 0 < high[1] and
              edge[0] < 0, repr((low, high, edge)))

        check("falling helpless it drifts to the middle",
              p._idle(at(35, half, 60.0))[1] < 0 < p._idle(
                  at(35, -half, 60.0))[1])

        def ahead(percent):
            p.pending, p.answer = None, (99, None, None)
            p.ahead = {"where": [(0, 0.0, 0.0, 0.0), (0, 0.0, 0.0, percent)]}
            st = at(14, 0.0, 0.0)
            st["p"][1]["percent"] = 12.0
            return p._foreseen(st)
        check("a hit the copy had is kept, one it had not is not",
              ahead(12.0) and not ahead(0.0))
        p.answer = None
        p.close()
    return done()


if __name__ == "__main__":
    sys.exit(main())
