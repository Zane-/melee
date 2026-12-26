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

Having thrown the player at the floor it is the tech chase's tables
(behave.Chase, chase.py). The search plans from one guess of the frames it
has not seen, a player who presses nothing, and so for a missed tech: a
roll away was met 1 time in 100 by Captain Falcon, where the tables, which
have an answer ready for each tech, meet nearly all.
"""
import argparse
import math
import os
import random
import sys
import threading
import time

if __name__ == "__main__":
    _HERE = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.join(_HERE, "..", "melee_native"))
    sys.path.insert(0, os.path.join(_HERE, ".."))

from native import NativeError
from melee_engine import edgeguard
from melee_engine import sense as S
from melee_engine import worlds
from melee_engine.general import _ask, think as plan_of
from melee_engine.recover import DAMAGE, LEDGE_ALL, Pilot, copies

NONE = (0, 0, 0, 0, 0, 0, 0)
RESTS = ("wait", "walk_in", "walk_out", "goes_on")   # may be cut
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
    "home" (a move with no way back costs the stock), "chase" (the tech
    chase's tables after its throws), "edgeguard" (the tables of their ways
    back while they are off the stage, edgeguard.py), "habits" (the unseen
    frames guessed; else the player holds what they hold), "kept" (hits
    the copy had foreseen do not end what it does). Of itself without
    "habits": measured, they guess where the player will be no better.
    "worlds": several guesses of the unseen frames at once, one mix for
    all of them (worlds.py), each believed as often as it was right;
    without it one guess.
    "model": their pads in the unseen frames as a trained model expects
    them (`model`, a human.Foresight that is told every frame): the one
    guess, or, where it does not answer in time, that they hold.
    `foreseen`: how often it did, was late, or had seen too little.
    `decisions`: [(frame, move, its share, the plan)], `late`, `missed`:
    answers that came too late, or to a place it was not in."""

    KIND = "engine"

    def __init__(self, n, think, port, target, react=18, workers=8, ms=100,
                 depth=3, half=85.0, rng=None, model=None,
                 without=("habits", "worlds", "model"), strict=False,
                 ctx=None):
        # `ctx`: the behave.Ctx of the script it is part of, kept up to
        # date there (its senses, what it remembers of the player); else
        # one of its own
        self.n, self.think = n, think
        self.without = frozenset(without)
        self.model = model if "model" not in self.without else None
        self.strict = strict      # it reacts to a hit no sooner either
        self.foreseen = dict(used=0, late=0, nothing=0)
        self.waited = []          # seconds each of its answers took
        self.own = NONE           # what it pressed last
        self.playing = None       # the move it chose last
        self.port, self.target, self.react = port, target, react
        self.workers, self.ms, self.depth, self.half = workers, ms, depth, \
            half
        self.rng = rng or random.Random(0)
        self.frame = -1
        self.queue = []
        self.pending = None       # (tag, the frame it is for)
        self.answer = None        # (that frame, its move, where, the plan)
        self.tag = 0
        self.ahead = {}           # where the copies stood, once there
        self.right = {}           # guess: how often it was, fading
        self.last_plan = None
        self.habits = Habits()
        self.quick = False        # hit, or having hit: no wait to react
        self.percents = None
        self.pilot = None
        self.ctx, self.own_ctx = ctx, ctx is None
        self.chaser = None        # the tech chase it is in
        self.guard = None         # the edgeguard it is in
        self.guards = []          # every one, for a test and a tool
        self.met = False          # the throw under way has been looked at
        self.chases = self.chased = 0     # begun; ended by a hit or grab
        self.memory = {}
        self.decisions = []
        self.late = self.missed = 0
        self.kept = 0             # hits foreseen, the answer after them kept

    # -- a decision ----------------------------------------------------------

    # what each guess of the unseen frames is believed at first
    PRIOR = {"hold": 3.0, "habit": 1.5, "search": 1.5}
    FADE = 0.93

    def _guesses(self, lead):
        """[(names, its chance, their pads for the unseen frames)]: they
        hold what they hold, do again what they have been doing, or begin
        now what the last search would have them do."""
        out = [("hold", (self.habits.seen[-1:] or [NONE]) * lead),
               ("habit", self.habits.guess(lead))]
        theirs = [m for m in self.last_plan.sides[1] if m.pads] \
            if self.last_plan is not None else []
        if theirs:
            best = max(theirs, key=lambda m: m.share)
            out.append(("search", (best.raw() + [NONE] * lead)[:lead]))
        same = {}                 # (guesses alike are one)
        for name, pads in out:
            weight = self.PRIOR[name] + self.right.get(name, 0.0)
            had = same.setdefault(tuple(pads), [[], 0.0, pads])
            had[0].append(name)
            had[1] += weight
        return [tuple(x) for x in same.values()]

    def _decide_worlds(self, mine, guesses):
        port, target, react = self.port, self.target, self.react
        workers, ms, depth = self.workers, self.ms, self.depth
        ahead = self.ahead = {}
        weights = "home=0" if "home" in self.without else ""

        def fn(n):
            heads = [n] + copies(n, len(guesses) - 1)
            games = list(heads)
            try:
                there = {}        # (guesses that end alike are one)
                for head, (name, chance, pads) in zip(heads, guesses):
                    where = go(head, port, target, mine, pads)
                    if where is None:
                        continue
                    key = tuple((w[0], round(w[1]), round(w[2]),
                                 round(w[3])) for w in where)
                    had = there.setdefault(key, [0.0, head, where, []])
                    had[0] += chance
                    had[3].extend(name)
                if not there:
                    return None
                ws = sorted(there.values(), key=lambda w: -w[0])
                ahead["where"] = ws[0][2]
                ahead["all"] = [w[2] for w in ws]
                each = max(1, workers // len(ws))
                teams = [None] * len(ws)

                def team(i):
                    teams[i] = [ws[i][1]] + copies(ws[i][1], each - 1)
                ts = [threading.Thread(target=team, args=(i,), daemon=True)
                      for i in range(len(ws))]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()
                for t in teams:
                    games += (t or [])[1:]
                if None in teams:
                    return None
                plan, start = None, time.time()
                if len(ws) > 1:
                    plan = worlds.think(
                        [(w[0], t) for w, t in zip(ws, teams)], port,
                        target, react, ms, weights)
                if plan is None:
                    # (in what is left of the time)
                    left = None if ms is None else max(
                        0.4 * ms, ms - (time.time() - start) * 1000.0)
                    plan = plan_of(teams[0], port, target, react, depth, left,
                                   weights=weights)
                    ws = ws[:1]
                plan.where_in = [w[2] for w in ws]
                plan.guessed = [w[3] for w in ws]
                return ws[0][2], plan
            finally:
                for g in games:
                    if g is not n:
                        g.close()
        return fn

    # Seconds of the lead that are neither the search's nor the model's:
    # the copies made, the frames played on in them (23 ms, seldom 40).
    SPARE = 0.040

    def _expected(self, st, theirs):
        """fn() that says their pads for the unseen frames, the model's if
        it answers in time, else `theirs`. Called where the decision is
        made: what it waits is the decision's time."""
        lead = len(theirs)
        start = time.time()
        number = self.model.see(st["p"][:2], self._pads(theirs[0]), lead)
        wait = lead / 60.0 - self.ms / 1000.0 - self.SPARE

        def fn():
            got = self.model.take(number, start + wait - time.time())
            self.waited.append(time.time() - start)
            self.foreseen["late" if got is None else
                          "used" if got else "nothing"] += 1
            return (got + got[-1:] * lead)[:lead] if got else theirs
        return fn

    def _pads(self, their):
        out = [self.own, self.own]
        out[self.target] = their
        return out

    def _decide(self, mine, theirs):
        port, target, react, depth = (self.port, self.target, self.react,
                                      self.depth)
        workers, ms = self.workers, self.ms if mine else None
        ahead = self.ahead = {}
        weights = "home=0" if "home" in self.without else ""

        def fn(n):
            where = None
            if mine:
                where = go(n, port, target, mine,
                           theirs() if callable(theirs) else theirs)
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
        if lead and (self.strict or not self.quick):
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
        if lead and "worlds" not in self.without:
            self.think.submit(tag, self._decide_worlds(
                mine, self._guesses(lead)), self.KIND)
            return
        theirs = self.habits.guess(lead) if "habits" not in self.without \
            else self.habits.seen[-1:] * lead
        if lead and self.model is not None:
            self.told = True      # (this frame, with the question)
            theirs = self._expected(st, theirs)
        self.think.submit(tag, self._decide(mine, theirs), self.KIND)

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
        w = 0
        if where is not None:
            # the world it is in: the nearest of those that have its own
            # fighter where it is (a mix was drawn for all of them)
            wheres = getattr(plan, "where_in", None) or [where]
            fits = [i for i, x in enumerate(wheres)
                    if self._apart(st, x, 0) <= FAR and self._hits_as(x, st)]
            self._learn(st, plan, wheres)
            if not fits:
                self.missed += 1
                self.quick = True
                return
            w = min(fits, key=lambda i: self._apart(st, wheres[i], 1))
        move = plan.pick(0, self.rng)
        share = move.share
        if hasattr(plan, "move_in"):
            move = plan.move_in(move, w)
        self.last_plan = plan
        self.queue = move.raw() or [self._idle(st, k) for k in range(4)]
        self.playing = move.name
        self.decisions.append((self.frame, move.name, share, plan))

    def _apart(self, st, where, side):
        """How far a side is from where a copy had it (its own fighter in
        another state is not there at all)."""
        f = st["p"][(self.port, self.target)[side]]
        state, x, y, _ = where[side]
        off = abs(f["x"] - x) + abs(f["y"] - y)
        if f["state"] != state:
            off += 1000.0 if side == 0 else 10.0
        return off

    def _learn(self, st, plan, wheres):
        """Which guess was nearest, for the next ones' chances."""
        names = getattr(plan, "guessed", None)
        if not names or len(names) < 2:
            return
        for k in self.right:
            self.right[k] *= self.FADE
        best = min(range(len(wheres)),
                   key=lambda i: self._apart(st, wheres[i], 1))
        for name in names[best]:
            self.right[name] = self.right.get(name, 0.0) + 1.0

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
        if "kept" in self.without or (self.pending is None and
                                      self.answer is None):
            return False
        where = self.ahead.get("where")
        return any(self._hits_as(x, st) for x in self.ahead.get("all") or
                   ([where] if where is not None else []))

    def _drop(self):
        """What it was doing is over, and what it was thinking of."""
        self.queue, self.answer, self.playing = [], None, None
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

    # -- the player off the stage ----------------------------------------------

    def _guarding(self, st):
        """The edgeguard's pad, or None: they are not off the stage, or it
        is over."""
        me, them = st["p"][self.port], st["p"][self.target]
        if self.guard is None:
            if "edgeguard" in self.without or \
                    not edgeguard.off_stage(them, self.half) or \
                    min(me["state"], them["state"]) <= GONE or \
                    me["state"] in DAMAGE or me["state"] in S.CAPTURED or \
                    me["state"] in S.THROWN or me["state"] in S.DOWN or (
                        me["state"] not in LEDGE_ALL and self._off(me)):
                return None
            self._drop()
            if self.pilot is not None:
                self.pilot.stop()
                self.pilot = None
            self.guard = edgeguard.Guard(
                self.ctx.think if self.ctx is not None else self.think,
                self.port, self.target, react=self.react, half=self.half,
                rng=random.Random(self.rng.random()), memory=self.memory)
            self.guards.append(self.guard)
        raw = self.guard.pad(st)
        if raw is None:
            self.guard = None
            self.quick = True
        return raw

    # -- the tech chase -------------------------------------------------------

    def chase(self, throw=None):
        """A tech chase from now: of the throw under way or, holding them,
        of `throw`, which it then makes."""
        from melee_engine import behave as B
        self._drop()
        self.chaser = B.Chase(self.ctx, dict(throw=throw) if throw else {})
        self.chases += 1

    def _sense(self, st, their):
        if not self.own_ctx:
            return
        if self.ctx is None:
            from melee_engine import behave as B
            self.ctx = B.Ctx(
                self.think, self.port, self.target,
                S.Sense(self.port, self.target, react=self.react,
                        think=self.think, half=self.half),
                rng=random.Random(self.rng.random()), react=self.react,
                half=self.half)
        self.ctx.sense.update(st, their)
        self.ctx.their = their

    def _end_chase(self):
        if self.chaser is not None:
            self.chaser.stop()
            self.chaser = None
            self.quick = True

    def _chasing(self, st):
        """The tech chase's pad, or None: there is none, or it is over."""
        me, them = st["p"][self.port], st["p"][self.target]
        thrown = them["state"] in S.THROWN
        if self.chaser is None:
            # (not an up throw: what follows it is a combo in the air,
            # the search's, and waiting for a tech lets that go)
            if thrown and them["state"] != S.THROWN_UP and \
                    not self.met and "chase" not in self.without:
                self.chase()
            self.met = thrown
            if self.chaser is None:
                return None
        self.met = thrown
        c = self.chaser
        tables = any(g["tab"] is not None for g in c.stages)
        # (the throw's own damage is no hit of the chase's)
        hits = c.mode == "live" or any(g["answer"] is not None
                                       for g in c.stages)
        hurt = c.start is not None and them["percent"] > c.start
        if not hits:
            c.start = None        # (counted from its first answer on)
        elif hurt:
            self.chased += 1
            self._end_chase()
            return None
        if me["state"] in DAMAGE or me["state"] in S.CAPTURED or \
                me["state"] in S.THROWN or min(me["state"],
                                               them["state"]) <= GONE:
            self._end_chase()
            return None
        raw = c.pad(st)
        if c.mode == "live" and not tables and not any(
                g["tab"] is not None for g in c.stages):
            self._end_chase()     # this throw does not send them down
            return None
        if c.done:
            self.chased += them["state"] in S.CAPTURED
            self._end_chase()
            return None
        return raw

    def pad(self, st, their=NONE):
        """The raw pad for the next frame."""
        self.frame += 1
        self.habits.note(tuple(their))
        self.told = False
        raw = self._next(st, their)
        if self.model is not None and not self.told:
            both = (list(st.get("p") or []) + [None, None])[:2]
            self.model.see(both, self._pads(tuple(their)))
        self.own = tuple(raw)
        return raw

    def _next(self, st, their):
        p = st.get("p") or []
        if len(p) <= max(self.port, self.target) or not p[self.port] or \
                not p[self.target]:
            return NONE
        me, them = p[self.port], p[self.target]
        self._sense(st, tuple(their))
        raw = self._guarding(st)
        if raw is not None:
            self._end_chase()
            self.percents = None
            return raw
        raw = self._recover(st, tuple(their))
        if raw is not None:
            self._end_chase()
            self.percents = None
            return raw
        raw = self._chasing(st)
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

    # -- one of two who play the fighter (hybrid.py) ---------------------------

    def follow(self, raw, their=NONE):
        """A frame another plays: what both pressed."""
        self.frame += 1
        self.habits.note(tuple(their))
        self.own = tuple(raw)
        self.percents = None

    def take_over(self, pads):
        """The fighter is its own from now; `pads` are already decided."""
        self._drop()
        self._end_chase()
        self._end_guard()
        self.queue = [tuple(raw) for raw in pads]
        self.last_plan = None

    def at_rest(self):
        """Nothing it chose is still being played."""
        return self.pilot is None and self.chaser is None and \
            self.guard is None and (
            not self.queue or self.playing in RESTS)

    def let_go(self):
        self._drop()
        self._end_chase()
        self._end_guard()

    def _end_guard(self):
        if self.guard is not None:
            self.guard.stop()
            self.guard = None

    def close(self):
        self._drop()
        self._end_chase()
        self._end_guard()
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
    the game waiting meanwhile. `clocked`: an answer is there only after
    the frames it took, as if the game had not waited."""
    timed = False

    def __init__(self, n, lead=12, clocked=False):
        self.n, self.lead, self.results = n, lead, {}
        self.clocked, self.there = clocked, {}
        self.took = []            # seconds, each decision

    def lead_for(self, kind):
        return self.lead

    def submit(self, tag, fn, kind="any"):
        from melee_engine.fork import Fork
        start = time.time()
        with Fork(self.n) as copy:
            self.results[tag] = fn(copy)
        self.took.append(time.time() - start)
        self.there[tag] = self.n.frame + (
            math.ceil(self.took[-1] * 60) if self.clocked else 0)

    def ready(self, tag):
        return tag in self.results and self.n.frame >= self.there[tag]

    def result(self, tag):
        self.there.pop(tag, None)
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
