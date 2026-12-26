"""The general search when it is not known where the other fighter is.

A decision is made for a frame some frames on, and what the player does
until then has not been seen. general.think searches from one guess of it;
against a trained model that guess was right half the time, and a move made
for the other half's position hits nothing. `think` here searches from
several at once, each a world with a chance: one mix of its own moves for
all of them, since it does not know which it is in, and in each the best
the player has against that, since they do. A move that wins in one world
and loses in the next is worth what it is worth over both.

    plan = think([(0.6, [copies...]), (0.4, [copies...])], port, target)
    plan.move_in(plan.pick(), w)       # the move's pads in world w

It is one exchange deep: the time goes to the worlds. `plan.sides[0]` is
its own mix; the pads of a move differ by world ("in" is the other way
once they are past), so each world has its own.
"""
import itertools
import time

from melee_engine.general import (COME_IN, GAIN, SUPPORT, Crew, Move, Plan,
                                  _ask)

WIDTH = (6, 4)                # moves in the matrix at first: its own, theirs
MOST = (16, 8)                # and at most


def solve_worlds(game, u, cols):
    """`u`: a row for each of its moves, the worlds' columns side by side,
    already times their world's chance. (value, its mix, [their mixes])."""
    state = game._state
    w = game._cmd("engine solve-worlds %d %d %s %s" % (
        len(u), len(cols), " ".join(str(c) for c in cols),
        " ".join("%.5f" % x for r in u for x in r)))
    game._state = state           # nothing changed
    _, value, _, rows, mixes = w.split()
    q, out = [float(x) for x in mixes.split(",")], []
    for c in cols:
        out.append(q[:c])
        q = q[c:]
    return float(value), [float(x) for x in rows.split(",")], out


class World:
    """One guess: its `chance`, its copies, both sides' moves there (`mine`
    by name, `theirs` a list) and the pairs played."""

    def __init__(self, chance, games):
        self.chance, self.crew = chance, Crew(games)
        self.mine, self.theirs = {}, []
        self.within, self.mix = [], []     # their moves in the matrix
        self.found = {}                    # (name, their index): value

    def value(self, name, j):
        got = self.found.get((name, j))
        if got is not None:
            return got
        # not played: no better than the worst the move has shown here
        guess = 0.5 * (self.mine[name].solo - self.theirs[j].solo)
        shown = [v for (m, _), v in self.found.items() if m == name]
        return min([guess] + shown)


class WorldsPlan(Plan):
    """general.Plan, a move's pads by world: `pads_in[w][name]`."""

    def __init__(self):
        super().__init__()
        self.pads_in = []

    def move_in(self, move, w):
        return self.pads_in[w].get(move.name, move)


def _best(moves, width):
    """Of (key, Move)s the best of each kind, then the best of the rest."""
    order = sorted(moves, key=lambda m: -m[1].solo)
    kinds = {}
    for key, m in order:
        kinds.setdefault(m.kind, key)
    out = [key for key, _ in order if key in kinds.values()][:width]
    return out + [key for key, _ in order if key not in out][
        :width - len(out)]


def think(worlds, port, target, react=18, ms=None, weights=""):
    """What to do from the frame the copies stand at. `worlds`: [(its
    chance, the copies that stand in it)]. A WorldsPlan, or None where its
    fighter has no move that every world has (it is then not free there)."""
    t0 = time.time()
    until = None if ms is None else t0 + ms / 1000.0
    total = sum(c for c, _ in worlds) or 1.0
    ws = [World(c / total, games) for c, games in worlds]
    plan = WorldsPlan()

    def ask(game, words):
        return _ask(game, port, target, react, 1, 0, words + " " + weights)

    def late():
        return until is not None and time.time() >= until

    def everywhere(fn, items):
        """fn(game, item) for each world's items, all at the same time:
        the answers, by world."""
        jobs = [w.crew.ask(fn, xs, until) for w, xs in zip(ws, items)]
        for w, js in zip(ws, jobs):
            if js:
                w.crew.wait(js)
        return [[j.out for j in js] for js in jobs]

    def listed(game, _):
        can = ([], [])
        still = 0.0
        for line in ask(game, "list=1"):
            x = line.split()
            if x[0] == "still":
                still = float(x[1])
            elif x[0] == "can" and len(x) > 2:
                can[int(x[1])].extend(
                    (int(m), int(k), name) for m, k, name in (
                        y.split(":") for y in x[2].split(",")))
        return still, can

    def attempt(game, item):
        side, (macro, kind, name) = item
        line = next(x for x in ask(game, "try=%d:%d" % (side, macro))
                    if x.startswith("tried "))
        _, solo, frames, pads = (line.split(" ", 3) + [""])[:4]
        return Move(name, kind, float(solo), int(frames), pads.strip())

    try:
        # -- the moves, in every world ----------------------------------------
        lists = [w.crew.one(listed) for w in ws]
        names = set.intersection(*({m[2] for m in can[0]}
                                   for _, can in lists))
        if not names:
            return None
        items = []
        for still, can in lists:
            nth, asks = {}, []
            for side in (0, 1):
                for m in can[side]:
                    if side == 0 and m[2] not in names:
                        continue
                    key = side, m[1]
                    nth[key] = nth.get(key, 0) + 1
                    asks.append((nth[key], side, m))
            asks.sort(key=lambda a: a[0])
            items.append([(side, m) for _, side, m in asks])
        for w, xs, got, (still, _) in zip(ws, items,
                                          everywhere(attempt, items), lists):
            for (side, _), m in zip(xs, got):
                if m is None or not m.pads:
                    continue
                if side == 0:
                    w.mine[m.name] = m
                else:
                    w.theirs.append(m)
            if not w.theirs:
                w.theirs.append(Move("goes_on", 5, -still, 0, ""))
        names = [x for x in ws[0].mine if all(x in w.mine for w in ws)]
        if not names:
            return None
        plan.times["moves"] = (time.time() - t0) * 1000.0

        # -- the pairs --------------------------------------------------------
        def pair(game, item):
            mine, theirs = item
            line = next(x for x in ask(game, "a=%s b=%s" % (
                mine.text, theirs.text)) if x.startswith("pair "))
            return float(line.split()[1])

        def play(wanted):
            """`wanted`: the pairs, by world."""
            todo = [[c for c in dict.fromkeys(cells) if c not in w.found]
                    for w, cells in zip(ws, wanted)]
            for w, cells, got in zip(ws, todo, everywhere(pair, [
                    [(w.mine[x], w.theirs[j]) for x, j in cells]
                    for w, cells in zip(ws, todo)])):
                for c, v in zip(cells, got):
                    if v is not None:
                        w.found[c] = v

        def whole(name):
            """A move's average over the worlds, tried alone."""
            m = ws[0].mine[name]
            return Move(name, m.kind, sum(
                w.chance * w.mine[name].solo for w in ws), 0, "")
        # (the most promising first: what time runs out on is the rest)
        names.sort(key=lambda x: -whole(x).solo)
        rows = _best([(x, whole(x)) for x in names], WIDTH[0])
        for w in ws:
            w.within = _best(list(enumerate(w.theirs)), WIDTH[1])
        mix = []

        def fill():
            play([[(x, j) for x in rows for j in w.within] for w in ws])

        def solved():
            plan.value, got, theirs = ws[0].crew.one(
                lambda g, _: solve_worlds(g, [
                    [w.chance * w.value(x, j) for w in ws for j in w.within]
                    for x in rows], [len(w.within) for w in ws]))
            mix[:] = got
            for w, q in zip(ws, theirs):
                w.mix = q
        fill()
        solved()
        plan.times["pairs"] = (time.time() - t0) * 1000.0
        while not late():
            against = [[(j, q) for j, q in zip(w.within, w.mix)
                        if q >= SUPPORT] for w in ws]
            played = [(x, p) for x, p in zip(rows, mix) if p >= SUPPORT]
            left = [x for x in names if x not in rows]
            wanted = []
            for w, held in zip(ws, against):
                ours = [[(x, j) for j, _ in held] for x in left]
                replies = [[(x, j) for x, _ in played] for j in sorted(
                    (j for j in range(len(w.theirs)) if j not in w.within),
                    key=lambda j: -w.theirs[j].solo)]
                wanted.append([c for two in itertools.zip_longest(
                    ours, replies, fillvalue=[]) for cs in two for c in cs])
            play(wanted)
            # what time ran out on does not come in; what was played does
            whole_round = all(c in w.found
                              for w, cells in zip(ws, wanted) for c in cells)
            left = [x for x in left if all(
                (x, j) in w.found for w, held in zip(ws, against)
                for j, _ in held)]
            least, came = GAIN + 0.01 * abs(plan.value), False
            gains = sorted(((sum(
                w.chance * sum(q * w.value(x, j) for j, q in held) /
                (sum(q for _, q in held) or 1.0)
                for w, held in zip(ws, against)) - plan.value, x)
                for x in left), reverse=True)
            coming = [x for g, x in gains[:COME_IN] if g > least][
                :MOST[0] - len(rows)]
            part = sum(p for _, p in played) or 1.0
            for w in ws:
                def got(j):
                    return sum(p * w.value(x, j) for x, p in played) / part
                now = min(got(j) for j in w.within)
                better = sorted((got(j) - now, j)
                                for j in range(len(w.theirs))
                                if j not in w.within and
                                all((x, j) in w.found for x, _ in played))
                more = [j for g, j in better[:COME_IN]
                        if g * w.chance < -least][:MOST[1] - len(w.within)]
                w.within += more
                came = came or bool(more)
            rows += coming
            if not came and not coming:
                plan.settled = whole_round
                break
            fill()
            solved()
        plan.deepest = 1
        plan.pairs = sum(len(w.found) for w in ws)
        plan.pads_in = [w.mine for w in ws]
        for x, p in zip(rows, mix):
            m = ws[0].mine[x]
            m.share = p
            plan.sides[0].append(m)
        for w in ws:
            for j, q in zip(w.within, w.mix):
                w.theirs[j].share = q * w.chance
                plan.sides[1].append(w.theirs[j])
    finally:
        for w in ws:
            w.crew.close()
    plan.ms = (time.time() - t0) * 1000.0
    return plan
