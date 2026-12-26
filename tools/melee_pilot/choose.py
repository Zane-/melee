"""Choosing among a pilot's own futures as it can be done in a live game.

players.Steered, the acceptance tests' baseline, plays ahead with the pads
the opponent has really decided for the next 18 frames. A person's are not
known. Here nothing is used that a live game does not have:

  - on frame n the pilot's pads of n+1 .. n+18 are decided. The opponent's
    are guessed (`guess`) from what it did up to n;
  - those 18 frames are the same in every future: played once;
  - then `k` futures of the pilot (told its goal) and of the guessed
    opponent, `ahead` frames on, in calls of 18 steps: a step's pad is
    played 19 frames after what it reads, so 18 frames are always decided;
  - the best future (measures.fit) gives the pads of n+19 .. n+18+every.
    They are not needed before frame n+18: the thinking may take `every`
    frames of the game, and holds nothing up;
  - its memory goes on from what really happened, not from the future.

Chosen only while a goal has a gap or a stance (WHEN); on all other goals,
and as soon as the goal changes, it is the pilot answering each frame.

    Mind(pilot, other, n, ...)      the network's side: no game in it
    Chosen(table, ...)              a player of the acceptance tests
    Live(mind, copies)              one live game's: nothing waits for it
    Guide(agent, ...)               the policy server's: choices for a
                                    live.Live agent, which the engine may
                                    take the fighter from
"""
import collections
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402,F401
import jax                                               # noqa: E402
import jax.numpy as jnp                                  # noqa: E402
import numpy as np                                       # noqa: E402
from flax import nnx                                     # noqa: E402

import arena                                             # noqa: E402
import goals as G                                        # noqa: E402
import live                                              # noqa: E402
import measures                                          # noqa: E402
import model as M                                        # noqa: E402

D = G.DELAY
WHEN = ("gap", "stance")
NAMES = arena.P.names
AT_SCREEN = (6, 7, 8, 9, 10)       # DeadUpFall and what follows it


def fields(p):
    return {n: p[n].astype(np.float32) if n in ("shield", "age") else p[n]
            for n in NAMES}


def many(x, k):
    """Each row k times over: copy c of row i is c * n + i."""
    return jax.tree.map(lambda v: jnp.concatenate([v] * k), x)


class Net:
    """A pilot's steps, several in a call. strength None: no goal."""

    def __init__(self, pilot, strength=None):
        self.graph, self.params = nnx.split(pilot)
        self.pilot, self.strength = pilot, strength
        graph, told = self.graph, strength is not None

        def two(x):
            return jax.tree.map(lambda v: jnp.concatenate([v, v]), x) \
                if told else x

        @jax.jit
        def roll(params, key, me, them, stage, prev, goal, hidden):
            """[T, B] frames; -> actions, axes, buttons [T, B], memory."""
            pilot = nnx.merge(graph, params)
            b = stage.shape[0]
            s = None if not told else jnp.full(b, strength, jnp.float32)
            no = jnp.zeros(b, bool)

            def one(c, x):
                key, prev, hidden = c
                me, them, goal = x
                key, k = jax.random.split(key)
                a, hidden = pilot.sample(k, M.game(me, them, stage), prev,
                                         goal, s, no, hidden)
                d = pilot.policy.controller_head.decode_controller(a)
                axes = jnp.stack([d.main_stick.x, d.main_stick.y,
                                  d.c_stick.x, d.c_stick.y, d.shoulder], -1)
                return (key, a, hidden), (a, axes, jnp.stack(
                    list(d.buttons), -1))
            c, out = jax.lax.scan(one, (key, prev, hidden),
                                  (me, them, goal))
            return out, c[2]

        @jax.jit
        def force(params, me, them, stage, prev, goal, hidden):
            """[T, B] frames whose actions were given: the memory after."""
            pilot = nnx.merge(graph, params)
            no = two(jnp.zeros(stage.shape[0], bool))

            def one(hidden, x):
                me, them, prev, goal = x
                g = jnp.concatenate([goal, goal * 0]) if told else goal
                e = pilot._embed(two(M.game(me, them, stage)), two(prev),
                                 g)[0]
                return pilot.policy.network._network.step_with_reset(
                    e, no, hidden)[1], None
            return jax.lax.scan(one, hidden, (me, them, prev, goal))[0]
        self._roll, self._force = roll, force

    def rest(self, n):
        return arena.Agent(self.pilot, n).prev

    def memory(self, n):
        return self.pilot.initial_state(
            n if self.strength is None else 2 * n)

    def spread(self, hidden, k):
        if self.strength is None:
            return many(hidden, k)
        return jax.tree.map(lambda v: jnp.concatenate(
            [v[:len(v) // 2]] * k + [v[len(v) // 2:]] * k), hidden)

    def roll(self, key, rec, port, stage, prev, goal, hidden):
        """rec: packed [T, B, 2]. -> actions [T, B], RAW [T, B], memory."""
        t, b = rec.shape[:2]
        if goal is None:
            goal = np.zeros((t, b, G.DIM), np.float32)
        (a, axes, buttons), hidden = self._roll(
            self.params, key, fields(rec[:, :, port]),
            fields(rec[:, :, 1 - port]), stage, prev, goal, hidden)
        axes, buttons = np.asarray(axes), np.asarray(buttons)
        raw = arena.raw(axes.reshape(t * b, -1), buttons.reshape(t * b, -1))
        return a, raw.reshape(t, b), hidden

    def force(self, rec, port, stage, prev, goal, hidden):
        if goal is None:
            goal = np.zeros(rec.shape[:2] + (G.DIM,), np.float32)
        return self._force(self.params, fields(rec[:, :, port]), fields(
            rec[:, :, 1 - port]), stage, prev, goal, hidden)


class Mind:
    """The futures of `n` games' pilots (port 0). A frame at a time:
    `saw(p, theirs)`, then `step(goals)` -> the pads of the next frame;
    `think(play, goals)` before a step gives that step and the `every - 1`
    after it their pads.

    guess: how the opponent is thought to go on: "model" (`other`, from its
    memory of the last frames), "stand" (hands off), "hold" (the pad it
    holds). play(mine, theirs, shared): the game on from its last frame,
    RAW [T, B]: -> packed [T, B, 2], and stays there; shared: B is n, the
    frames before the futures part, else k * n."""

    def __init__(self, pilot, other, n, k=16, every=10, ahead=45,
                 strength=3.0, guess="model", seed=0, stage=0x19,
                 groups=None):
        assert every <= D and every <= ahead
        self.n, self.k, self.every, self.ahead = n, k, every, ahead
        self.guess = guess
        self.groups = groups or (1 if jax.default_backend() == "gpu" else 2)
        self.pool = ThreadPoolExecutor(self.groups + 1)
        self.me = Net(pilot, strength)
        self.you = Net(other) if guess == "model" else None
        self.stage = np.full(n, stage, np.uint8)
        self.key = jax.random.key(seed)
        self.again()

    def again(self):
        n = self.n
        self.rec = collections.deque(maxlen=D + 1)    # frames n-18 .. n
        self.theirs = collections.deque(maxlen=D + 1)
        self.prev = self.me.rest(n)
        self.mem = self.me.memory(n)
        self.queue = collections.deque([np.zeros(n, arena.RAW)] * D)
        self.last, self.age = [None] * n, np.zeros(n, int)
        self.plan = [None] * n    # [goal, actions, RAW, next]
        self.took = {}
        if self.you:
            self.ymem, self.yrest = self.you.memory(n), self.you.rest(n)

    def _key(self):
        self.key, k = jax.random.split(self.key)
        return k

    def saw(self, p, theirs):
        """The game after a frame, packed [n, 2]; theirs: the RAW [n] pads
        the opponents pressed for it."""
        # (the window's first step, on frame n - 18, read n's pad, which is
        # known, and led to the pad of the frame that is here now)
        if self.you and len(self.rec) == D + 1:
            self.ymem = self.you.force(
                self.rec[0][None], 1, self.stage, jax.tree.map(
                    lambda v: v[None], self._pressed(D)), None, self.ymem)
        self.rec.append(p.copy())
        self.theirs.append(theirs.copy())

    def _pressed(self, i):
        """The opponents' pads of frame i of the window, as actions."""
        e = np.concatenate([live.encode(tuple(int(r[x]) for x in
                                              live.RAW_NAMES))
                            for r in self.theirs[i]])
        return jax.tree.map(lambda x, like: jnp.asarray(x, like.dtype),
                            M.controller(e), self.yrest)

    def due(self, goals):
        """Is there a goal to choose for whose pads are used up?"""
        return len(self.rec) == D + 1 and any(
            g and any(g.get(w) for w in WHEN) and (
                self.plan[i] is None or self.plan[i][0] != g or
                self.plan[i][3] >= self.every)
            for i, g in enumerate(goals))

    def _goals(self, goals, f):
        return np.stack([G.make(age=(int(self.age[i]) if g == self.last[i]
                                     else 0) + f, **g) if g else G.blank()
                         for i, g in enumerate(goals)])

    def think(self, play, goals):
        n, k = self.n, self.k
        t0 = time.perf_counter()
        took = collections.Counter()

        def lap(name):
            nonlocal t0
            t = time.perf_counter()
            took[name] += (t - t0) * 1000
            t0 = t
        # the 18 frames decided, the opponent's part of them guessed
        rec = np.stack(self.rec)
        mine = np.stack(list(self.queue)[:D])
        if self.you:
            ya, theirs, ymem = self.you.roll(
                self._key(), rec[:D], 1, self.stage, self._pressed(D), None,
                self.ymem)
            yprev = many(jax.tree.map(lambda v: v[-1], ya), k)
            ymem = self.you.spread(ymem, k)
        else:
            theirs = np.repeat(self.theirs[-1][None], D, 0)
            if self.guess == "stand":
                theirs = np.zeros_like(theirs)
        lap("guess")
        shared = play(mine, theirs, True)
        lap("frames")
        wide = np.tile(np.concatenate([rec[-1:], shared]), (1, k, 1))
        stage = np.tile(self.stage, k)
        # the pilot's rows in GROUPS calls and the opponent's in one, side
        # by side: each keeps to about one core
        h = k // self.groups
        assert h * self.groups == k
        prev = [many(self.prev, h)] * self.groups
        mem = [self.me.spread(self.mem, h)] * self.groups
        acts, raws, seen, f = [], [], [wide[-1:]], 0
        while f < self.ahead:
            t = min(D, self.ahead - f)
            g = np.stack([np.tile(self._goals(goals, f + i), (k, 1))
                          for i in range(t)])
            # (each reads the frames up to 18 before the pads it decides)
            jobs = [self.pool.submit(
                self.me.roll, self._key(), wide[:t, c * h * n:(c + 1) * h * n],
                0, stage[:h * n], prev[c], g[:, :h * n], mem[c])
                for c in range(self.groups)]
            if self.groups == 1:
                # (the graphics card does one after the other faster)
                jobs[0].result()
            if self.you:
                theirs = self.pool.submit(self.you.roll, self._key(),
                                          wide[:t], 1, stage, yprev, None,
                                          ymem)
            got = [x.result() for x in jobs]
            a = jax.tree.map(lambda *v: np.concatenate(
                [np.asarray(x) for x in v], 1), *[x[0] for x in got])
            raw = np.concatenate([x[1] for x in got], 1)
            prev = [jax.tree.map(lambda v: v[-1], x[0]) for x in got]
            mem = [x[2] for x in got]
            lap("pilot")
            if self.you:
                ya, yraw, ymem = theirs.result()
                yprev = jax.tree.map(lambda v: v[-1], ya)
            else:
                yraw = np.tile(theirs[-1], (t, k))
            lap("waiting for the guess")
            new = play(raw, yraw, False)
            lap("frames")
            wide = np.concatenate([wide, new])[t:]
            acts, raws = acts or [a], raws or [raw]
            seen.append(new)
            f += t
        seen = np.concatenate(seen).reshape(-1, k, n, 2)
        raws, a = raws[0], jax.tree.map(np.asarray, acts[0])
        for i, g in enumerate(goals):
            self.plan[i] = None
            if g and any(g.get(w) for w in WHEN):
                fits = [measures.fit(seen[:, c, i], g) for c in range(k)]
                r = int(np.argmax(fits)) * n + i
                self.plan[i] = [g, jax.tree.map(lambda v: v[:, r], a),
                                raws[:, r], 0]
        lap("choice")
        self.took = dict(took)

    def step(self, goals):
        """-> RAW [n], the pads of the next frame."""
        goals = [g or None for g in goals]
        for i, g in enumerate(goals):
            self.age[i] = self.age[i] + 1 if g == self.last[i] else 0
        self.last = goals
        a, raw, mem = self.me.roll(
            self._key(), self.rec[-1][None], 0, self.stage, self.prev,
            self._goals(goals, 0)[None], self.mem)
        a = jax.tree.map(lambda v: np.array(v[0]), a)
        raw = raw[0].copy()
        for i, g in enumerate(goals):
            p = self.plan[i]
            # (past `every` if the next choice is late)
            if p is None or p[0] != g or p[3] >= len(p[2]):
                self.plan[i] = None
                continue

            def put(v, w, i=i, j=p[3]):
                v[i] = w[j]
            jax.tree.map(put, a, p[1])
            raw[i] = p[2][p[3]]
            p[3] += 1
        self.prev = jax.tree.map(jnp.asarray, a)
        self.mem = mem
        self.queue.append(raw)
        return self.queue.popleft()


class Chosen:
    """The acceptance tests' player (players.Told's form). Each of the
    table's games has `k` copies (copies.Copies), as a live game has."""

    def __init__(self, table, model, other, seed, k=16, every=10, **kw):
        import copies
        self.t, self.n = table, table.n
        self.mind = Mind(model, kw.pop("thought", other), self.n, k, every,
                         seed=seed, stage=table.stage[0], **kw)
        self.copies = [copies.Copies(g, k) for g in table.g]
        self.you = arena.Agent(other, self.n, seed=seed + 1, strength=None)
        self.mind.saw(table.p, np.zeros(self.n, arena.RAW))
        self.since, self.times, self.f = [], [], 0

    def _play(self, mine, theirs, shared):
        """[T, n] or [T, k * n]; the copies are a game's together."""
        n, w = self.n, 1 if shared else self.mind.k
        t = len(mine)
        a, b = (x.reshape(t, w, n) for x in (mine, theirs))
        for i, c in enumerate(self.copies):     # all asked, then all heard
            c.ask(a[:, :, i], b[:, :, i], shared)
        return np.stack([c.hear(shared) for c in self.copies], 2).reshape(
            t, w * n, 2)

    def run(self, goals, record):
        m = self.mind
        if m.due(goals) and self.f % m.every == 0:
            t = time.perf_counter()
            pads = np.stack(self.since)          # [T, 2, n]
            for i in range(0, len(pads), 40):
                for j, c in enumerate(self.copies):
                    c.follow(pads[i:i + 40, :, j])
            assert all((c.last == p).all() for c, p in zip(
                self.copies, self.t.p)), "a copy came apart"
            self.since = []
            t = time.perf_counter() - t
            m.think(self._play, goals)
            self.times.append(dict(m.took, follow=t * 1e3))
        self.f += 1
        mine = m.step(goals)
        theirs = self.you.step(*self.t.see(1))
        self.t.run(mine[None], theirs[None])
        self.since.append(np.stack([mine, theirs]))
        m.saw(self.t.p, theirs)
        record()


class Live:
    """One live game's pilot, port 0. A thread of its own does the steps and
    the choices; the frame a person watches waits for neither:

        x.frame(p, mine, theirs, goal)   after a frame: the game packed [2],
                                         both pads really pressed for it
                                         (RAW [2] numbers), the goal now
        x.pad()                          RAW for the next frame

    A choice is begun only when every frame that came has been stepped: it
    is made from the newest. The frames that come meanwhile are stepped when
    it is over; their pads are 18 frames away. `copies`: copies.Copies of
    the game as it stands."""

    def __init__(self, mind, copies, first):
        """first: the frame the copies were made on, packed [2]."""
        import queue
        import threading
        self.mind, self.copies = mind, copies
        self.inbox, self.pads = queue.Queue(), collections.deque(
            [np.zeros(1, arena.RAW)] * D)
        self.since = []            # pads pressed the copies do not have
        self.last = self.pads[0][0]
        self.late = self.skip = 0  # frames whose pad had not come
        self.times, self.lags, self.apart = [], [], 0
        self.error = None
        mind.saw(first[None], np.zeros(1, arena.RAW))
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._work, daemon=True)
        self.goal = None
        self.thread.start()
        self.inbox.put((None, None, None, None))

    def frame(self, p, mine, theirs, goal):
        self.inbox.put((p.copy(), mine, theirs, goal))

    def pad(self):
        while self.skip and self.pads:     # their frames have passed
            self.pads.popleft()
            self.skip -= 1
        if self.pads:
            self.last = self.pads.popleft()[0]
        else:
            self.late += 1
            self.skip += 1
        return self.last

    def _work(self):
        try:
            while True:
                x = self.inbox.get()
                if x == "end":
                    return
                self._frame(*x)
        except Exception:
            import traceback
            self.error = traceback.format_exc()

    def _play(self, mine, theirs, shared):
        return self.copies.play(mine, theirs, shared)

    def _frame(self, p, mine, theirs, goal):
        m = self.mind
        if p is not None:
            m.saw(p[None], np.array([theirs], arena.RAW))
            self.since.append(np.array([mine, theirs], arena.RAW))
        self.goal = goal
        if self.inbox.empty() and m.due([goal]):
            t = time.perf_counter()
            for i in range(0, len(self.since), 40):
                self.copies.follow(np.stack(self.since[i:i + 40]))
            self.since = []
            if (self.copies.last != p).any():
                self.apart += 1
            f = time.perf_counter() - t
            m.think(self._play, [goal])
            self.times.append(dict(m.took, follow=f * 1e3, all=(
                time.perf_counter() - t) * 1e3))
            self.lags.append(self.inbox.qsize())
        self.pads.append(self._after(m))

    def _after(self, m):
        m.step([self.goal])          # (its queue is ours, kept in `pads`)
        return m.queue[-1]

    def close(self):
        self.inbox.put("end")
        self.thread.join(timeout=5)
        self.copies.close()


class Guide:
    """Choices for a live.Live `agent` (the policy server's pilot): the agent
    does every step, is taken away and handed back as without one; while its
    goal has a gap or a stance, what it decides is replaced by the best
    future's. In the order of a frame:

        g.saw(p, pressed, began)     the game after it, packed [1, 2], the
                                     pilot's fighter first; both ports' pads
                                     as the game read them, RAW [2]; how the
                                     frame began (Native.pressed)
        g.think(goal, age)           if due() and nothing is waiting
        agent.step(...); g.put(goal) its new pad replaced, if there is a plan

    `make()`: copies.Copies of the live game, called when the first choice
    is due and after any loss of them; it returns (copies, how many of the
    frames still to come they have played already). The game is never held
    up: the copies follow by what was pressed."""
    CHUNK = 40                     # "play" takes 45 frames at most

    def __init__(self, agent, pilot, port, make, strength, stage, k=16,
                 every=5, ahead=27):
        self.agent, self.port, self.make = agent, port, make
        self.mind = Mind(pilot, None, 1, k, every, ahead, strength, "hold",
                         stage=stage)
        self.copies, self.failed = None, 0
        self.made = self.apart = self.choices = 0
        self.error = None
        self.again()

    def warm(self, goal):
        """Everything compiled before the match: on frames made up."""
        rows = {True: 1, False: self.mind.k}
        blank = np.zeros((1, 2), arena.P)
        for _ in range(D + 1):
            self.mind.saw(blank, np.zeros(1, arena.RAW))
        for _ in range(3):
            self.mind.prev, self.mind.mem = self.agent.prev, \
                self.agent.hidden
            self.mind.queue = collections.deque(
                [np.zeros(1, arena.RAW)] * D)
            self.mind.think(lambda a, b, shared: np.zeros(
                (len(a), rows[shared], 2), arena.P), [goal])
        self.again()

    def again(self):
        """A new match, or the fighters put somewhere else."""
        self.drop()
        self.mind.rec.clear()
        self.mind.theirs.clear()
        self.mind.plan = [None]
        self.decided = collections.deque([np.zeros(1, arena.RAW)] * D,
                                         maxlen=D)

    def drop(self):
        if self.copies is not None:
            self.copies.close()
        self.copies, self.since, self.has = None, [], 0

    def saw(self, p, pressed, began):
        self.mind.saw(p, pressed[1 - self.port][None])
        self.now = p[0] if self.port == 0 else p[0, ::-1]
        if self.has:                  # (the copies were made after it)
            self.has -= 1
        elif self.copies is not None:
            self.since.append((pressed, began))

    def due(self, goal):
        return self.failed < 5 and self.has == 0 and self.mind.due([goal])

    def behind(self):
        """Have the copies a lot to catch up on (no choices for a while)?"""
        return len(self.since) >= self.CHUNK

    def follow(self):
        while self.since:
            pads, began = zip(*self.since[:self.CHUNK])
            self.copies.follow(np.stack(pads), began)
            self.since = self.since[self.CHUNK:]

    def _play(self, mine, theirs, shared):
        a = (mine, theirs) if self.port == 0 else (theirs, mine)
        r = self.copies.play(*a, shared)
        return r if self.port == 0 else r[..., ::-1]

    def catch_up(self):
        """-> are there copies of the game as it is now?"""
        try:
            if self.copies is None:
                self.since = []
                self.copies, self.has = self.make()
                self.made += 1
                return False           # from the next frame on
            behind = len(self.since)
            self.follow()
            last = self.copies.last
            if last is not None and not self._same(last):
                self.apart += 1
                self.drop()
                return False
            return last is not None
        except Exception as e:
            self._lost(e)
            return False

    def _same(self, last):
        """Are the copies the game as it is?"""
        # (one out at the top who falls at the screen is placed by the
        # drawing: a copy has it elsewhere, until it is back in play)
        gone = np.isin(self.now["action"], AT_SCREEN) & (
            last["action"] == self.now["action"])
        away = [n for n in NAMES if ((last[n] != self.now[n]) & ~(
            gone & (n in ("x", "y")))).any()]
        if not away:
            return True
        self.error = "the copies of the game came apart from it: " +             "; ".join("%s %s, in the copy %s" % (
                n, self.now[n].tolist(), last[n].tolist()) for n in away)
        self.failed += 1
        return False

    def _lost(self, e):
        self.failed += 1
        self.error = "%s: %s" % (type(e).__name__, str(e)[:200])
        self.drop()

    def think(self, goal, age):
        """-> milliseconds it took, by part; None: no choice made."""
        t = time.perf_counter()
        if not self.catch_up():
            return None
        f = time.perf_counter() - t
        m = self.mind
        m.prev, m.mem = self.agent.prev, self.agent.hidden
        m.queue = self.decided
        m.last, m.age = [goal], np.array([age])
        try:
            m.think(self._play, [goal])
        except Exception as e:
            m.plan = [None]
            self._lost(e)
            return None
        self.failed = 0
        self.choices += 1
        return dict(m.took, follow=f * 1e3,
                    all=(time.perf_counter() - t) * 1e3)

    def put(self, goal):
        """After the agent's step."""
        p = self.mind.plan[0]
        if p is not None and (p[0] != goal or p[3] >= len(p[2])):
            p = self.mind.plan[0] = None
        if p is not None:
            j = p[3]
            self.agent.prev = jax.tree.map(
                lambda like, v: jnp.asarray(v[j][None], like.dtype),
                self.agent.prev, p[1])
            self.agent.queue[-1] = p[2][j:j + 1].copy()
            p[3] += 1
        self.decided.append(self.agent.queue[-1])

    def away(self):
        """Another presses the fighter's pads."""
        self.mind.plan = [None]

    def back(self, pads):
        """Handed back: the 19 pads the agent has decided."""
        self.decided.extend(pads)
