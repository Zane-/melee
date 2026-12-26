"""The Fox pilot as a script's body: a trained Fox told a goal each frame
(docs/ai/fox-pilot.md).

    body = Pilot(model, port=1, target=0)       # its own process
    opp = Opponent(think, port=1, target=0, spec=..., pilot=body)

and in the script

    {"do": "pilot", "stance": "dash_dance", "gap": [40, 60],
     "commit": "hold", "until": "approach"},
    {"do": "pilot", "commit": "go", "move": "nair"}

`model` is a run's file (best.pkl or latest.pkl). What it decides on a frame
is played 19 frames later, so its goals are given at once: a script with a
pilot reads its conditions with no reaction time added (`react` 0 unless the
script says one). It is asked about every frame whatever the script is
doing, or it would have forgotten the last seconds when its turn comes.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for d in ("melee_client", "melee_actor", "melee_native"):
    p = os.path.join(os.path.dirname(HERE), d)
    if p not in sys.path:
        sys.path.append(p)

PARTS = ("gap", "stance", "commit", "move")
AGE = 0.5                     # seconds: see Pilot


class Pilot:
    def __init__(self, model, port=1, target=0, stage="final-destination",
                 strength=None, wait=1.0, age=AGE, choose=False, load=True):
        """wait: seconds a frame may wait for the answer to the one before
        (0 in the client: the last pad is held instead).
        age: it is told how long a goal has stood up to so many seconds and
        no further (None: as far as its file says, 3 s for v1, how the
        acceptance tests played it). v1 saw few goals older than this in
        training and lets go of older ones; docs/ai/fox-pilot.md has what it
        changes.
        choose: it chooses among its futures while a goal has a gap or a
        stance; only ModelBody can play it so.
        load: False does not wait for it to load (`bot.ready()` says)."""
        from melee_engine.human import _Model
        self.port, self.target, self.wait = port, target, wait
        name = "pilot:" + os.path.abspath(os.path.expanduser(model))
        if strength is not None or age is not None:
            name += ":%g" % (1 if strength is None else strength)
        if age is not None:
            name += ":%g" % age
        self.choose = choose
        if choose:
            name = "pilot:%s:%g:%s:choose" % (
                os.path.abspath(os.path.expanduser(model)),
                1 if strength is None else strength,
                "" if age is None else "%g" % age)
        if load:
            self.bot = _Model(name, port, target, stage).bot
        else:
            import opponents
            self.bot = opponents.Bot(name, port=port, opponent=target,
                                     stage=stage)
        self.last = (0,) * 7
        self.missed = 0           # frames whose answer had not come

    def ready(self):
        """The raw pad for the next frame: what it said of the state before
        the one now. Then ask()."""
        if self.choose:
            raise ValueError("a pilot that chooses among its futures is "
                             "played by a ModelBody")
        from melee_engine.human import raw_of
        if self.bot.asked:
            a = self.bot.answer(self.wait)
            if a is None:
                self.missed += 1
            else:
                self.last = raw_of(a)
        return self.last

    def ask(self, st, goal=None):
        """`st`: the game's state now; `goal`: a dict of PARTS, or None."""
        self.bot._send(dict(frame=dict(p=st["p"][:2], pads=[None, None]),
                            goal=goal))
        self.bot.asked += 1

    def again(self):
        """A new match, or the fighters put somewhere else."""
        self.bot.again()
        self.last = (0,) * 7

    def close(self):
        self.bot.close()


NONE = (0,) * 7
AHEAD = 18                    # pads it has decided when a frame begins
BEHIND = 32                   # answers it may owe while the engine plays


class ModelBody:
    """The pilot as the body of a hybrid opponent (hybrid.py): it plays
    towards `goal` until the engine takes the fighter, sees what the engine
    pressed, and goes on from there.

        body = ModelBody({"stance": "dash_dance", "gap": [40, 60]}, FILE)

    On the frame n the game has just shown, before `pad`, the pads of
    n + 1 .. n + 18 are decided: the one in hand and 17 more. `pad` gives the
    first of them and has n + 19's worked out meanwhile, so an answer may be
    17 frames late before anything is missed. `goal` may be changed at any
    time (the attribute): it steers the pads of 19 frames on. While the
    engine plays, the model is shown no goal, as in training outside
    neutral. After `again` the goal is new and all pads are decided afresh.

    `model`: a run's file, its process started here and ended by close(), or
    a Pilot already running, which stays.

    `game` (Native or Window): with it the pilot chooses among its futures
    while the goal has a gap or a stance (tools/melee_pilot/choose.py). It
    forks this game once, between two frames, reads from it which pads were
    pressed, and is told `reset()` whenever a fighter is put anywhere or a
    match begins. A choice takes 2 to 12 frames, and only the pads decided
    before it are there meanwhile: `plan` then has fewer than 18 with
    plan_wait=0. `chose`: what the last choices took, `lost`: what went
    wrong with the copies.

    It is a script's body too (script.Opponent's `pilot`): ready(), then
    ask(st, goal)."""

    def __init__(self, goal, model, port=1, target=0,
                 stage="final-destination", strength=3.0, wait=1.0,
                 plan_wait=None, age=AGE, game=None):
        """age: Pilot's. wait: seconds `pad` may wait for a pad that is not there yet;
        plan_wait: `plan`'s (None: the same). For a game a person plays
        wait=0.005, plan_wait=0: a few frames after a handback `plan` then
        has at rest what is not decided yet, instead of holding a frame up
        until it is."""
        self.mine = not isinstance(model, Pilot)
        self.pilot = Pilot(model, port, target, stage, strength, age=age,
                           choose=game is not None) if self.mine else model
        if self.pilot.choose and game is None:
            raise ValueError("a pilot that chooses among its futures needs "
                             "`game`, the live one")
        self.game = game if self.pilot.choose else None
        self.fork = None          # a command its process wants run
        self.chose, self.lost, self.copies = [], [], 0
        self.bot, self.goal, self.wait = self.pilot.bot, goal, wait
        self.plan_wait = plan_wait
        self.missed = 0           # frames whose pad had not come
        self.errors = []
        self.reset(tell=not self.mine)

    def reset(self, tell=True):
        """A new match, or the fighters put somewhere else."""
        if tell and self.game is not None and self.plan_wait == 0:
            # (a live game: nothing waits; what is owed still comes, and is
            # of no use)
            self.bot._send(dict(again=True))
            self.owed = [False] * len(getattr(self, "owed", []))
        elif tell:
            while self._waiting() and self._read(self.wait):
                self._run_fork()
            self.bot.answer(self.wait)
            self.bot._send(dict(again=True))
            while True:           # (what it owed first, if any still)
                line = self.bot._line(max(self.wait, 0.2))
                if line is None or "ok" in line:
                    break
                if "fork" in line:
                    self.fork = line["fork"]
                    self._run_fork()
        self.q = [NONE] * AHEAD   # the next frames' pads
        if not (tell and self.game is not None and self.plan_wait == 0):
            self.owed = []        # answers to come: are they still wanted?
        self.skip = 0             # pads whose frame has passed
        self.last = NONE
        self.away = self.back = False
        self.first_only = False   # ask() has nothing to say this frame
        self.first = self.then = None     # its first pad if handed back now

    # -- the process ----------------------------------------------------------

    def _waiting(self):
        return bool(getattr(self, "owed", None)) and self.bot.loaded

    def _read(self, wait):
        """One answer, if there is one within `wait`."""
        line = self.bot._line(wait)
        if line is None:
            return False
        if "fork" in line:
            self.fork = line["fork"]
        if line.get("chose"):
            c = line["chose"]
            self.copies = c["copies"]
            if c["took"]:
                self.chose = self.chose[-9999:] + [dict(
                    c["took"], owed=len(self.owed))]
            if c["error"]:
                self.lost = self.lost[-9:] + [c["error"]]
        if "pads" in line:
            wanted = self.owed[0] if line.get("more") else self.owed.pop(0)
            if line.get("first") and self.away:
                self.first = tuple(line["first"])
            wrong = line.get("error") or line.get("goal_error")
            if wrong:
                self.errors = self.errors[-9:] + [wrong]
            pads = [tuple(p) for p in line["pads"]] if wanted else []
            late = min(self.skip, len(pads))
            self.skip -= late
            self.q += pads[late:]
        return True

    def _until(self, n, wait=None):
        """Wait for `n` pads; those that have come are always taken."""
        import time
        end = time.time() + (self.wait if wait is None else wait)
        while self._waiting():
            left = max(0.0, end - time.time()) if len(self.q) < n else 0.0
            if not self._read(left) or self.fork:
                break             # (it waits for the fork, we for it)

    def _keep_up(self):
        """Take the answers that have come, and wait if too many are owed.
        One left unread stays in the pipe: with some 1,500 there (64 KB) the
        model cannot write, stops reading, and both processes wait for ever.
        The wait: asked faster than it answers (a headless run), it would
        be far behind when the fighter is handed back."""
        import time
        self._until(0)
        end = time.time() + self.wait
        while len(self.owed) >= BEHIND and self.bot.loaded and \
                self._read(max(0.0, end - time.time())):
            pass

    def _ask(self, st, **more):
        if self.game is not None:
            more["pressed"] = self.game.pressed()
        self.bot._send(dict(frame=dict(p=st["p"][:2]), **more))
        self.owed.append(True)
        # (after the frame it is told of: that is the game the copy is of)
        self._run_fork()

    def _run_fork(self):
        """What its process asked of the live game, run between two frames
        (a fork of the game takes some 8 ms, once a match)."""
        if self.fork is None:
            return
        text, self.fork = self.fork, None
        try:
            self.bot._send(dict(forked=self.game._cmd(text)))
        except Exception as e:
            self.bot._send(dict(forked=None, error=str(e)[:200] or "failed"))

    # -- a body ---------------------------------------------------------------

    def ready(self):
        """The next frame's pad: a script's step asks for it before it has
        said this frame's goal (ask())."""
        if self.back and self.first and self.then == self.goal and \
                not self.q:
            # (the frames are few that a handback has: its first pad was
            # worked out while the engine played; it comes again, too late)
            self.last, self.first = self.first, None
            self.skip += 1
            self.back, self.first_only = False, True
            return self.last
        self._until(1)
        if self.q:
            self.last = self.q.pop(0)
        else:                     # held; its pad, when it comes, is past
            self.missed += 1
            self.skip += 1
        return self.last

    def ask(self, st, goal=None):
        """This frame, and what the pads of 19 frames on are for."""
        self.goal = goal
        if self.back:             # (again() showed it this frame)
            self.back = False
        elif self.first_only:
            self.first_only = False
        elif st["p"][self.pilot.port] and st["p"][self.pilot.target]:
            self._ask(st, goal=goal, fixed=True)

    def pad(self, st, their=None):
        raw = self.ready()
        self.ask(st, self.goal)
        return raw

    def plan(self, st, k):
        """The next k pads (18 are decided at most), and at rest (NONE)
        from the first not decided or not come. That matters to nobody's
        memory: what is really pressed is told (`played`)."""
        self._until(min(k, AHEAD), self.plan_wait)
        out = self.q[:k]
        if self.back and not out and self.first and self.then == self.goal:
            out = [self.first]    # (handed back this frame)
        return out + [NONE] * (k - len(out))

    def played(self, raw, st, their=None):
        if not self.away:
            self.away, self.q, self.skip = True, [], 0
            self.owed = [False] * len(self.owed)
        self._keep_up()
        self.first, self.then = None, self.goal
        self._ask(st, played=[int(v) for v in raw], then=self.goal)
        self.last = tuple(raw)

    def again(self, st):
        if not self.away:
            return
        self._until(0)            # is the first pad here?
        if self.owed:
            self.first = None     # (no: that is an earlier frame's)
        self.away, self.back = False, True
        self.owed = [False] * len(self.owed)
        self._ask(st, handback=True, goal=self.goal)

    def close(self):
        if self.mine:
            self.pilot.close()
