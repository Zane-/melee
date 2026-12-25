"""The general search spread over copies of the game: what both fighters
should do from any position, neither seeing the other's choice.

`search.game` (src/host/engine_game.h, whose rules and score these are) does
it in one game, one thing after another: most of half a second for one
exchange. Its parts do not depend on each other, only on the position: each
move tried alone, each pair of moves played, each pair searched on from. So
`think` asks for them one at a time in as many copies as there are, and does
the choosing between them here:

1. what each side may do ("list=1"), and each move tried alone ("try="):
   its pads, and what it comes to against a side that does nothing;
2. the best of each kind of move of both sides against each other ("a= b="),
   the matrix solved, then every move left out against the mixes: those that
   beat them come in, until none does (`Plan.settled`);
3. the pairs both would play most, searched on from where they end, as many
   at once as there are copies, and the matrix settled again, while there is
   time.

When the time is up what has been found is the answer: a pair not played is
a guess from what its two moves did alone.

    python tools/melee_engine/general.py fox marth --at -20,20 --copies 12
"""
import argparse
import os
import queue
import random
import sys
import threading
import time

if __name__ == "__main__":
    _HERE = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.join(_HERE, "..", "melee_native"))
    sys.path.insert(0, os.path.join(_HERE, ".."))

from melee_engine.search import _segments, solve

KINDS = 6                     # engine_game.h's KIND_*
WIDTH = 6                     # moves a side begins with in the matrix
MOST = 24                     # and at most (a matrix is one line of text)
COME_IN = 2                   # moves of a side that come in at a time
SUPPORT = 0.03                # a mix's moves played less are not asked about
SEEN = 0.02                   # a pair met less is not searched deeper
GAIN = 0.25                   # what a move left out must gain to come in
DEEP_BUDGET = 6000            # frames a pair is searched on for


class Crew:
    """The copies, each with a thread of its own that waits for work: a
    search is some hundreds of questions of a millisecond, and a thread
    made for each round of them costs as much as the round."""

    def __init__(self, games):
        self.games = list(games)
        self.work = queue.SimpleQueue()
        self.lock = threading.Condition()
        self.left = 0
        self.lost = []            # copies that failed a question
        self.errors = []
        self.threads = [threading.Thread(target=self._run, args=(g,),
                                         daemon=True) for g in self.games]
        for t in self.threads:
            t.start()

    def _run(self, game):
        while True:
            job = self.work.get()
            if job is None:
                return
            fn, item, out, i, until, again = job
            failed = False
            if until is None or time.time() < until:
                try:
                    out[i] = fn(game, item)
                except Exception as e:
                    # (its reply may still come, and be read as the next
                    # question's: it is asked nothing more)
                    failed = True
                    self.errors.append(e)
            with self.lock:
                if failed:
                    self.lost.append(game)
                    if not again and len(self.lost) < len(self.games):
                        self.work.put((fn, item, out, i, until, True))
                        return
                self.left -= 1
                if failed and len(self.lost) == len(self.games):
                    # no copy is left to do what still waits
                    self.left = 0
                if self.left <= 0:
                    self.lock.notify_all()
            if failed:
                return

    def map(self, fn, items, until=None):
        """fn(game, item) for each, in order; None for those not begun by
        `until` and those that failed twice."""
        items = list(items)
        out = [None] * len(items)
        if not items:
            return out
        if len(self.lost) == len(self.games):
            raise self.errors[0]
        with self.lock:
            self.left = len(items)
            for i, x in enumerate(items):
                self.work.put((fn, x, out, i, until, False))
            while self.left > 0:
                self.lock.wait()
        if len(self.lost) == len(self.games):
            raise self.errors[0]
        return out

    def one(self):
        """A copy that answers, for a question between two rounds."""
        return next(g for g in self.games if g not in self.lost)

    def close(self):
        for _ in self.threads:
            self.work.put(None)


class Move:
    """One thing a side may do: `name`, `kind`, `solo` (what it comes to
    against a side that does nothing, to its own side), its `text` of pads
    as the search takes them, `frames` until it can act again."""

    def __init__(self, name, kind, solo, frames, pads):
        self.name, self.kind, self.solo = name, kind, solo
        self.frames, self.pads = frames, pads
        self.text = pads.replace(" ", ":") if pads else "-"
        self.share = 0.0

    def raw(self):
        """Its pads, one a frame ([]: it goes on with what it does)."""
        return [tuple(rest) for n, *rest in _segments(self.pads)
                for _ in range(n)]

    def __repr__(self):
        return "%s %.2f" % (self.name, self.share)


class Plan:
    """What `think` found: `value` to PORT, `sides` ([PORT's Moves in the
    matrix, TARGET's], `share` how often each is played), `open` (what each
    side could still gain by a move left out, None where not every one was
    asked), `settled`, `deepest` (exchanges searched), `pairs` played,
    `ms`, `times` ({part: ms from the start it was over})."""

    def __init__(self):
        self.value, self.sides = 0.0, ([], [])
        self.open, self.settled = [None, None], False
        self.deepest, self.pairs, self.ms = 0, 0, 0.0
        self.times = {}

    def pick(self, side=0, rng=random):
        """One of a side's moves, drawn by their shares."""
        moves = self.sides[side]
        return rng.choices(moves, weights=[max(m.share, 0.0) + 1e-9
                                           for m in moves])[0]

    def __repr__(self):
        return "<%.1f %s; %s%s, %d deep, %d pairs, %.0f ms>" % (
            (self.value,) + tuple("/".join(
                repr(m) for m in sorted(s, key=lambda m: -m.share)
                if m.share > 0.02) for s in self.sides) +
            ("" if self.settled else " (not settled)", self.deepest,
             self.pairs, self.ms))


def _ask(game, port, target, react, depth, budget, words, horizon=240):
    """One part of the search asked of a copy: its reply's lines."""
    state = game._state
    game._cmd("search %d %d %d %d %d game=1 react=%d %s" % (
        port, target, horizon, budget, depth, react, words))
    out = []
    while True:
        reply = game._reply()
        if reply == "end":
            break
        out.append(reply)
    game._state = state           # nothing changed
    return out


def think(games, port, target, react=18, depth=3, ms=None, width=WIDTH,
          weights=""):
    """What both should do from the position the copies `games` stand at:
    a `Plan`. `ms`: the time it may take (None: until the pairs that matter
    are searched `depth` exchanges deep). `weights`: more words for the
    search's score ("dmg=1.5 pos=0")."""
    t0 = time.time()
    until = None if ms is None else t0 + ms / 1000.0
    plan = Plan()
    crew = games if isinstance(games, Crew) else Crew(games)

    def told(what):
        plan.times[what] = (time.time() - t0) * 1000.0

    def ask(game, deep, budget, words):
        return _ask(game, port, target, react, deep, budget,
                    words + " " + weights)

    def late():
        return until is not None and time.time() >= until

    try:
        still, can = 0.0, ([], [])
        for line in ask(crew.one(), 1, 0, "list=1"):
            w = line.split()
            if w[0] == "still":
                still = float(w[1])
            elif w[0] == "can" and len(w) > 2:
                can[int(w[1])].extend(
                    (int(m), int(k), name) for m, k, name in (
                        x.split(":") for x in w[2].split(",")))
        told("list")

        # -- each move alone -------------------------------------------------
        def attempt(game, item):
            side, (macro, kind, name) = item
            line = next(x for x in ask(game, 1, 0, "try=%d:%d" % (
                side, macro)) if x.startswith("tried "))
            _, solo, frames, pads = (line.split(" ", 3) + [""])[:4]
            return Move(name, kind, float(solo), int(frames), pads.strip())
        # (one of each kind first, in case there is no time for all)
        asks = []
        for side in (0, 1):
            nth = {}
            for m in can[side]:
                nth[m[1]] = nth.get(m[1], 0) + 1
                asks.append((nth[m[1]], side, m))
        asks.sort(key=lambda a: a[0])
        asks = [(side, m) for _, side, m in asks]
        moves = ([], [])
        for (side, _), m in zip(asks, crew.map(attempt, asks, until)):
            if m is not None and m.pads:
                moves[side].append(m)
        for side in (0, 1):
            if not moves[side]:
                moves[side].append(Move("goes_on", KINDS - 1, still if
                                        side == 0 else -still, 0, ""))
        told("moves")

        # -- the pairs -------------------------------------------------------
        found = {}                # (i, j): [value, over, searched deeper]

        def pair(game, item):
            (i, j), deep = item
            left = "" if until is None else \
                " ms=%.1f" % max(1.0, (until - time.time()) * 1000.0)
            line = next(x for x in ask(
                game, deep, DEEP_BUDGET, "width=%d a=%s b=%s%s" % (
                    width, moves[0][i].text, moves[1][j].text,
                    left if deep > 1 else ""))
                if x.startswith("pair "))
            w = line.split()
            return float(w[1]), w[2] == "1", int(w[7])

        def play(cells):
            cells = [c for c in dict.fromkeys(cells) if c not in found]
            for c, r in zip(cells, crew.map(pair, [(c, 1) for c in cells],
                                            until)):
                if r is not None:
                    found[c] = [r[0], r[1], False]

        def value(i, j):
            if (i, j) in found:
                return found[i, j][0]
            return 0.5 * (moves[0][i].solo - moves[1][j].solo)

        def first(side):
            """The best of each kind, then the best of the rest."""
            order = sorted(range(len(moves[side])),
                           key=lambda i: -moves[side][i].solo)
            best = {}
            for i in order:
                best.setdefault(moves[side][i].kind, i)
            out = [best[k] for k in sorted(best)][:width]
            return out + [i for i in order
                          if i not in out][:width - len(out)]
        within = [first(0), first(1)]
        mix = [[], []]

        def solved():
            plan.value, mix[0], mix[1] = solve(crew.one(), [
                [value(i, j) for j in within[1]] for i in within[0]])

        def fill():
            play([(i, j) for i in within[0] for j in within[1]])

        def settle():
            """Moves left out come in until none beats the mixes."""
            while True:
                plan.open = [None, None]
                asked = []
                for side in (0, 1):
                    against = [y for y, p in zip(within[1 - side],
                                                 mix[1 - side])
                               if p >= SUPPORT]
                    asked += [(x, y) if side == 0 else (y, x)
                              for x in range(len(moves[side]))
                              if x not in within[side] for y in against]
                play(asked)
                came = False
                for side in (0, 1):
                    sign = 1.0 if side == 0 else -1.0
                    held = [(y, p) for y, p in zip(within[1 - side],
                                                   mix[1 - side])
                            if p >= SUPPORT]
                    total = sum(p for _, p in held) or 1.0
                    gains, whole = [], True
                    for x in range(len(moves[side])):
                        if x in within[side]:
                            continue
                        cells = [(x, y) if side == 0 else (y, x)
                                 for y, _ in held]
                        if any(c not in found for c in cells):
                            whole = False
                            continue
                        got = sum(p * sign * value(*c) for c, (_, p) in
                                  zip(cells, held)) / total
                        gains.append((got - sign * plan.value, x))
                    gains.sort(reverse=True)
                    if whole:
                        plan.open[side] = max(0.0, gains[0][0]) \
                            if gains else 0.0
                    least = GAIN + 0.01 * abs(plan.value)
                    for gain, x in gains[:COME_IN]:
                        if gain > least and len(within[side]) < MOST:
                            within[side].append(x)
                            came = True
                if not came:
                    break
                fill()
                solved()
                if late():
                    # (asked with the mixes as they were before)
                    plan.open = [None, None]
                    break
            plan.settled = None not in plan.open and all(
                (i, j) in found for i in within[0] for j in within[1])
        fill()
        solved()
        told("pairs")
        settle()
        plan.deepest = 1
        told("settled")

        # -- on from the pairs that matter -----------------------------------
        while depth > 1 and not late():
            cells = sorted(
                ((p * q, (i, j)) for i, p in zip(within[0], mix[0])
                 for j, q in zip(within[1], mix[1])
                 if p * q > SEEN and (i, j) in found and
                 not found[i, j][1] and not found[i, j][2]), reverse=True)
            cells = [c for _, c in cells[:len(crew.games)]]
            if not cells:
                break
            for c, r in zip(cells, crew.map(
                    pair, [(c, depth) for c in cells], until)):
                if r is not None:
                    found[c] = [r[0], r[1], True]
                    plan.deepest = max(plan.deepest, r[2])
            solved()
            settle()
        told("deeper")
        plan.pairs = len(found)
        for side in (0, 1):
            for i, share in zip(within[side], mix[side]):
                moves[side][i].share = share
                plan.sides[side].append(moves[side][i])
    finally:
        if crew is not games:
            crew.close()
    plan.ms = (time.time() - t0) * 1000.0
    return plan


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("p1", nargs="?", default="fox")
    ap.add_argument("p2", nargs="?", default="fox")
    ap.add_argument("--at", default="-20,20", help="where each stands")
    ap.add_argument("--percent", default="0,0")
    ap.add_argument("--copies", type=int, default=8)
    ap.add_argument("--react", type=int, default=18)
    ap.add_argument("--depth", type=int, default=3)
    ap.add_argument("--ms", type=float, default=None)
    args = ap.parse_args()
    from native import Native
    from melee_engine.recover import copies
    x = [float(v) for v in args.at.split(",")]
    pct = [float(v) for v in args.percent.split(",")]
    with Native() as n:
        n.start(args.p1, args.p2, "final-destination", 1)
        n.place(0, x[0], 0.0, 1 if x[1] > x[0] else -1, False, pct[0])
        n.place(1, x[1], 0.0, -1 if x[1] > x[0] else 1, False, pct[1])
        n.step(3)
        games = copies(n, args.copies)
        try:
            plan = think(games, 0, 1, args.react, args.depth, args.ms)
        finally:
            for g in games:
                g.close()
        print(plan)
        print("  ".join("%s %.0f ms" % kv for kv in plan.times.items()))


if __name__ == "__main__":
    main()
