"""An opponent that plays a whole match by the general search
(tools/melee_engine/general.py): no script, no list of answers. Whenever
what it was doing runs out it asks what both fighters should do from there,
draws one of its own moves by the shares the search gives them, and plays
it.

    python tools/melee_engine/player.py fox marth --cpu 9 --seconds 60

    p = Player(n, think, port=1, target=0)
    raw = p.pad(n.state(), their_raw)       # once a frame, before the step

A decision takes some 130 ms beside a live game and the game does not wait,
so it is made for a frame `lead` frames on, never fewer than its reaction
(`react`): a copy of the game is forked now, played on those frames with
the pads it has already chosen and the player holding what they hold
("go=1", src/host/engine_game.h), and searched from there. What the player
does in those frames it has not seen, as a person would not have. Back in
the game, the answer is used only if the fighter is where the copy had it.

Hit, or having hit, it drops what it was doing and decides again, for as
soon as the search can answer, unless the copy had that hit too: then what
follows it was thought of before it landed.

Off the stage the search knows no way back past one move; there it is
recover.py's Pilot, the edgeguard drill's recovery.
"""
import argparse
import os
import random
import sys

if __name__ == "__main__":
    _HERE = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.join(_HERE, "..", "melee_native"))
    sys.path.insert(0, os.path.join(_HERE, ".."))

from native import NativeError
from melee_engine import sense as S
from melee_engine.general import _ask, think as plan_of
from melee_engine.recover import DAMAGE, Pilot, copies

NONE = (0, 0, 0, 0, 0, 0, 0)
SHIELD = (0x20, 0, 0, 0, 0, 0, 255)
TAP = (0x20, 0, 0, 0, 0, 0, 255)
AERIALS = range(65, 70)
SHIELDS = (178, 179, 181)               # raising it, holding it, stunned
GONE = 13                               # dead, or on the platform back
FAR = 6.0                               # units from where it was to be
HURT = 60.0                             # percent from which it DIs to live
EDGE = 35.0                             # units from the edge: too near to DI out


def packed(raws):
    """Raw pads, one a frame, as the search's a= and b= take them."""
    out = []
    for raw in raws:
        raw = tuple(raw)
        if out and out[-1][1] == raw:
            out[-1][0] += 1
        else:
            out.append([1, raw])
    return ",".join("%d:%x:%d:%d:%d:%d:%d:%d" % ((k,) + raw)
                    for k, raw in out) or "-"


def go(copy, port, target, mine, theirs):
    """A forked copy played on by both sides' pads: [(state, x, y,
    percent)] of PORT and TARGET where it then stands."""
    line = next(x for x in _ask(copy, port, target, 18, 1, 0, "go=1 a=%s "
                                "b=%s" % (packed(mine), packed(theirs)))
                if x.startswith("went "))
    copy._state = None
    w = line.split()
    if int(w[1]) < max(len(mine), len(theirs)):
        return None               # a fighter lost on the way
    return [(int(w[i]), float(w[i + 1]), float(w[i + 2]),
             float(w[i + 3])) for i in (2, 6)]


class Habits:
    """What the player will hold in the frames a decision cannot see. Of a
    few guesses (they hold what they hold, they let go, they do again what
    they did L frames ago: a dash dance, a jump on the spot repeats), the
    one that would have been nearest over the last second."""

    KEEP, LOOK = 120, 45      # frames remembered, and judged by
    LAGS = tuple(range(8, 50, 2))
    EASY = 1.15               # a repeat must beat holding by this much

    def __init__(self):
        self.seen = []
        self.used = {}

    def note(self, raw):
        self.seen.append(raw)
        del self.seen[:-self.KEEP]

    @staticmethod
    def _apart(a, b):
        """How different two pads are to the fighter."""
        return (abs(a[1] - b[1]) + abs(a[2] - b[2])) / 127.0 + \
            (a[0] & 0xF70 != b[0] & 0xF70)

    def guess(self, frames):
        seen, half = self.seen, max(1, frames // 2)
        if not seen or not frames:
            return [NONE] * frames
        end = len(seen)
        judged = range(max(0, end - self.LOOK), end)

        def cost(pad_for):
            wrong = [self._apart(pad_for(t), seen[t]) for t in judged
                     if pad_for(t) is not None]
            # (one that could not say for most of them is not judged)
            return sum(wrong) / len(wrong) if len(wrong) > \
                len(judged) // 2 else 99.0

        def before(t):
            return seen[t] if t >= 0 else None
        best, how = cost(lambda t: before(t - half)), "hold"
        least = best / self.EASY
        if cost(lambda t: NONE) < least:
            how, least = "let go", cost(lambda t: NONE)
        for lag in self.LAGS:
            back = lag * -(-half // lag)
            c = cost(lambda t: before(t - back))
            if c < least and end >= lag + self.LOOK // 2:
                how, least = lag, c
        name = how if isinstance(how, str) else "repeat"
        self.used[name] = self.used.get(name, 0) + 1
        if how == "hold":
            return [seen[-1]] * frames
        if how == "let go":
            return [NONE] * frames
        return [seen[end - how + k % how] for k in range(frames)]


class Player:
    """`think`: where decisions are made (fork.InFork). `react`: the frames
    it takes to see what the player does, `ms`: the time a decision may
    take, None in a run nobody watches (then `depth` alone limits it).
    `without`: parts left out, to measure what each is worth (judge.py):
    "home" (a move with no way back costs the stock), "habits" (the unseen
    frames guessed; else the player holds what they hold), "kept" (hits
    the copy had foreseen do not end what it does). Of itself without
    "habits": measured, they guess where the player will be no better.
    `decisions`: [(frame, move, its share, the plan)], `late`, `missed`:
    answers that came too late, or to a place it was not in."""

    KIND = "engine"

    def __init__(self, n, think, port, target, react=18, workers=8, ms=100,
                 depth=3, half=85.0, rng=None, without=("habits",)):
        self.n, self.think = n, think
        self.without = frozenset(without)
        self.port, self.target, self.react = port, target, react
        self.workers, self.ms, self.depth, self.half = workers, ms, depth, \
            half
        self.rng = rng or random.Random(0)
        self.frame = -1
        self.queue = []
        self.pending = None       # (tag, the frame it is for)
        self.answer = None        # (that frame, its move, where, the plan)
        self.tag = 0
        self.ahead = {}           # where the copy stood, once it is there
        self.habits = Habits()
        self.quick = False        # hit, or having hit: no wait to react
        self.percents = None
        self.pilot = None
        self.memory = {}
        self.decisions = []
        self.late = self.missed = 0
        self.kept = 0             # hits foreseen, the answer after them kept

    # -- a decision ----------------------------------------------------------

    def _decide(self, mine, theirs):
        port, target, react, depth = (self.port, self.target, self.react,
                                      self.depth)
        live = bool(mine)
        workers, ms = self.workers, self.ms if live else None
        ahead = self.ahead = {}
        weights = "home=0" if "home" in self.without else ""

        def fn(n):
            where = None
            if mine:
                where = go(n, port, target, mine, theirs)
                if where is None:
                    return None
                ahead["where"] = where
            more = copies(n, workers - 1)
            try:
                return where, plan_of([n] + more, port, target, react,
                                      depth, ms, weights=weights)
            finally:
                for g in more:
                    g.close()
        return fn

    def _ask(self, st):
        lead = self.think.lead_for(self.KIND)
        if lead and not self.quick:
            lead = max(lead, self.react)
        if len(self.queue) > lead:
            return
        mine = self.queue[:lead]
        mine += [self._idle(st, k) for k in range(lead - len(mine))]
        self.queue = list(mine)   # (as promised to the copy)
        self.tag += 1
        tag = ("player", id(self), self.tag)
        self.pending = (tag, self.frame + lead)
        self.quick = False
        self.think.submit(tag, self._decide(
            mine, self.habits.guess(lead) if "habits" not in self.without
            else self.habits.seen[-1:] * lead), self.KIND)

    def _collect(self):
        if self.pending is None or not self.think.ready(self.pending[0]):
            return
        tag, at = self.pending
        self.pending = None
        out = self.think.result(tag)
        if out is None:
            return
        if self.frame > at:
            self.late += 1
            self.quick = True
            return
        self.answer = (at,) + out

    def _take(self, st):
        """The answer for this frame, if it still fits."""
        at, where, plan = self.answer
        if self.frame < at:
            return
        self.answer = None
        me = st["p"][self.port]
        if where is not None and (
                me["state"] != where[0][0] or
                abs(me["x"] - where[0][1]) + abs(me["y"] - where[0][2]) >
                FAR or not self._hits_as(where, st)):
            self.missed += 1
            self.quick = True
            return
        move = plan.pick(0, self.rng)
        self.queue = move.raw() or [self._idle(st, k) for k in range(4)]
        self.decisions.append((self.frame, move.name, move.share, plan))

    # -- meanwhile -----------------------------------------------------------

    def _idle(self, st, k=0):
        """What it holds with nothing decided: a shield it is in, an
        aerial's landing cancelled, a way back to the middle."""
        state = st["p"][self.port]["state"]
        if state in SHIELDS:
            return SHIELD
        if state in AERIALS and (self.frame + k) % 6 == 3:
            return TAP
        if state in S.CAPTURED and (self.frame + k) % 4 < 2:
            return (0x100, 127, 0, 0, 0, 0, 0)      # mashing out
        if state in DAMAGE or state in S.THROWN:
            return self._di(st)
        if state in S.FALL_SPECIAL:                 # helpless: drift in
            x = st["p"][self.port]["x"]
            return (0, -127 if x > 0 else 127, 0, 0, 0, 0, 0)
        return NONE

    def _di(self, st):
        """The stick it holds while it is sent flying: hurt, up and toward
        the middle, to live; else away from the player, out of reach of
        what follows, but not off a near edge."""
        me, them = st["p"][self.port], st["p"][self.target]
        if me["percent"] >= HURT:
            return (0, -90 if me["x"] > 0 else 90, 90, 0, 0, 0, 0)
        away = 127 if me["x"] > them["x"] else -127
        if me["x"] * away > 0 and abs(me["x"]) > self.half - EDGE:
            away = -away
        return (0, away, 0, 0, 0, 0, 0)

    def _hits_as(self, where, st):
        """Nobody was hit but as the copy had it."""
        if "kept" in self.without:
            return True
        return all(abs(st["p"][port]["percent"] - w[3]) < 0.01
                   for port, w in zip((self.port, self.target), where))

    def _foreseen(self, st):
        """A hit the decision being made (or made) already counts with:
        what follows it was searched before it landed."""
        where = self.ahead.get("where") if "kept" not in self.without \
            else None
        return where is not None and self._hits_as(where, st) and (
            self.pending is not None or self.answer is not None)

    def _drop(self):
        """What it was doing is over, and what it was thinking of."""
        self.queue, self.answer = [], None
        if self.pending is not None:
            self.think.forget(self.pending[0])
            self.pending = None

    def _off(self, me):
        """Off the stage, able to move or not: the Pilot's. On the ledge
        too."""
        return me["state"] > GONE and not self._beaten(me) and (
            me["state"] in S.LEDGE or
            bool(me["air"]) and (abs(me["x"]) > self.half or
                                 me["y"] < -5.0))

    def _beaten(self, me):
        """Hit, held, thrown or down over the stage: not a recovery, though
        a fighter knocked down there can be read below its floor. (The
        Pilot gives the fighter back only once it stands free: it kept one
        for eleven seconds of throws, pressing nothing.)"""
        state = me["state"]
        return abs(me["x"]) < self.half - 5.0 and me["y"] > -15.0 and (
            state in DAMAGE or state in S.CAPTURED or
            state in S.THROWN or state in S.DOWN)

    def _recover(self, st, their):
        me = st["p"][self.port]
        if self.pilot is not None and self._beaten(me):
            self.pilot.stop()
            self.pilot = None
            self.quick = True
        if self.pilot is None:
            if not self._off(me):
                return None
            self._drop()
            self.pilot = Pilot(
                self.think, self.port, self.target,
                rng=random.Random(self.rng.random()), react=self.react,
                half=self.half, memory=self.memory)
        raw = self.pilot.pad(st, their)
        if self.pilot.done or me["state"] <= GONE:
            self.pilot.stop()
            self.pilot = None
            self.quick = True
        return raw

    def pad(self, st, their=NONE):
        """The raw pad for the next frame."""
        self.frame += 1
        self.habits.note(tuple(their))
        p = st.get("p") or []
        if len(p) <= max(self.port, self.target) or not p[self.port] or \
                not p[self.target]:
            return NONE
        me, them = p[self.port], p[self.target]
        raw = self._recover(st, tuple(their))
        if raw is not None:
            self.percents = None
            return raw
        if me["state"] <= GONE or them["state"] <= GONE:
            self._drop()
            self.percents = None
            return NONE
        now = me["percent"], them["percent"]
        if self.percents is not None and (
                now[0] > self.percents[0] or now[1] > self.percents[1]):
            if self._foreseen(st):
                self.kept += 1
            else:
                self._drop()
                self.quick = True
        self.percents = now
        # (headless the answer is there at once; while a person plays it
        # is asked for on one frame and taken on another)
        for _ in range(2):
            self._collect()
            if self.answer is not None:
                self._take(st)
            if self.pending is not None or self.answer is not None:
                break
            self._ask(st)
            if not self.think.ready(self.pending[0] if self.pending
                                    else None):
                break
        return self.queue.pop(0) if self.queue else self._idle(st)

    def close(self):
        self._drop()
        if self.pilot is not None:
            self.pilot.stop()
            self.pilot = None


def raw_of(pad):
    """The client's pad of a person (a dict, or None) as a raw one."""
    if not pad:
        return NONE
    return tuple(int(pad.get(k, 0)) for k in (
        "buttons", "lx", "ly", "cx", "cy", "lt", "rt"))


class Bot:
    """`Player` with the face of a trained model (melee_client.opponents
    .Bot), so that Versus and the Lab play it the same way. Nothing to
    load, no process: it thinks in copies of the game itself."""

    loaded, error = True, ""

    def __init__(self, n, model, port=1, opponent=0, stage=None, react=18):
        from melee_engine.fork import InFork
        self.n, self.model = n, model
        self.port, self.opponent = port, opponent
        self.delay = react
        self.stage_told = stage
        self.think = InFork(n)
        self.player = None
        self.their = NONE
        self.asked = False

    def ready(self):
        return True

    def _start(self):
        try:
            half = abs(self.n.ledge(side="right")[0])
        except NativeError:
            half = 0.0
        if half < 1.0:
            half = 85.0           # (a stage with no ledge there)
        return Player(self.n, self.think, self.port, self.opponent,
                      react=self.delay, half=half, rng=random.Random())

    def ask(self, fighters, pads):
        self.their = raw_of(pads[self.opponent]
                            if self.opponent < len(pads) else None)
        self.asked = True

    def answer(self, wait=0.0):
        """This frame's pad, as keywords for Native.pad()."""
        from melee_engine.opponent import raw_to_pad
        if not self.asked:
            return None
        if self.player is None:
            self.player = self._start()
        return raw_to_pad(self.player.pad(self.n.state(), self.their))

    def tell_stage(self, stage):
        self.stage_told = stage
        self.again()

    def again(self):
        if self.player is not None:
            self.player.close()
        self.player = None
        self.asked = False

    def close(self):
        self.again()


class Later:
    """Decisions as a live game has them, in a run nobody watches: made in
    a copy forked at the frame they are asked on, for one `lead` frames on,
    the game waiting meanwhile."""
    timed = False

    def __init__(self, n, lead=12):
        self.n, self.lead, self.results = n, lead, {}

    def lead_for(self, kind):
        return self.lead

    def submit(self, tag, fn, kind="any"):
        from melee_engine.fork import Fork
        with Fork(self.n) as copy:
            self.results[tag] = fn(copy)

    def ready(self, tag):
        return tag in self.results

    def result(self, tag):
        return self.results.pop(tag, None)

    forget = result


def match(n, p, seconds):
    """`p` plays its port of the match `n` stands in: {what came of it}."""
    dealt, lost = [0.0, 0.0], [0, 0]
    was = [dict(x) for x in n.state()["p"][:2]]
    for _ in range(int(seconds * 60)):
        n.pad(p.port, **_pad(p.pad(n.state())))
        n.step()
        now = n.state()["p"][:2]
        for i in (0, 1):
            if not now[i]:
                continue
            if was[i]:
                dealt[i] += max(0.0, now[i]["percent"] - was[i]["percent"])
                lost[i] += now[i]["state"] <= 10 < was[i]["state"]
            was[i] = dict(now[i])
    return dict(taken=dealt[p.port], dealt=dealt[p.target],
                died=lost[p.port], killed=lost[p.target])


def _pad(raw):
    from melee_engine.opponent import raw_to_pad
    return raw_to_pad(raw)


def main():
    ap = argparse.ArgumentParser(description="The search against the "
                                 "game's own CPU, as fast as it goes.")
    ap.add_argument("p1", nargs="?", default="fox", help="the search's")
    ap.add_argument("p2", nargs="?", default="fox", help="the CPU's")
    ap.add_argument("--cpu", type=int, default=9)
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--copies", type=int, default=8)
    ap.add_argument("--ms", type=float, default=100)
    ap.add_argument("--lead", type=int, default=12)
    ap.add_argument("--react", type=int, default=18)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    from collections import Counter
    from native import Native
    with Native() as n:
        n.start(args.p1, args.p2, "final-destination", args.seed,
                p2_human=False, levels=(9, args.cpu))
        p = Player(n, Later(n, args.lead), 0, 1, react=args.react,
                   workers=args.copies, ms=args.ms,
                   rng=random.Random(args.seed),
                   half=abs(n.ledge(side="right")[0]))
        print(match(n, p, args.seconds))
        print("%d decisions, %d not where they were for; %d settled" % (
            len(p.decisions), p.missed,
            sum(d[3].settled for d in p.decisions)))
        print("  ".join("%s %d" % x for x in Counter(
            d[1] for d in p.decisions).most_common(20)))
        p.close()


if __name__ == "__main__":
    main()
