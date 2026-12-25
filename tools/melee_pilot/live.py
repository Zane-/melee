"""An Agent that somebody else may play for a while (the engine's search in
an interaction, tools/melee_engine/hybrid.py), and take up again.

    a = Live(model.load(FILE), 1, strength=3.0)
    a.step(me, them, stage, goal)              # as arena.Agent, the same
    a.played(raw, me, them, stage)             # frame n: another pressed
                                               # `raw`, the pad of n + 1
    a.handback(me, them, stage, goals)         # frame n: ours again
        -> RAW [19]: the pads of frames n + 1 .. n + 19

Which pad goes with which frame. The network's step on frame t reads the
game after frame t and the controller of frame t + DELAY, the last one
decided, and decides frame t + DELAY + 1's: so it was trained (loader.py's
`act`), and so it plays. When another has pressed the pads through frame n,
steps through n - 19 have all they read and all they led to: those are its
memory (`played` runs one a frame, each fed the pad really pressed). Steps
n - 18 .. n are run at the handback: the first reads the pad really pressed
on n, the others what the one before decided, and they decide the pads of
n + 1 .. n + 19. What it had decided when it lost the fighter is forgotten.

Goals: a step's goal is about the pad it decides. For pads another pressed
none is shown (`goal` of played: another choice), as in training outside
neutral.
"""
import collections
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402,F401
import jax                                               # noqa: E402
import jax.numpy as jnp                                  # noqa: E402
import numpy as np                                       # noqa: E402
from flax import nnx                                     # noqa: E402

import arena                                             # noqa: E402
import goals as G                                        # noqa: E402
import model as M                                        # noqa: E402
import pack                                              # noqa: E402

N = G.DELAY + 1
PARTS = [slice(*p) for p in ((0, 1), (1, 2), (2, 3), (3, 7), (7, N))]
RAW_NAMES = [n for n, _ in arena.RAW]
A, Z, L, R = 0x0100, 0x0010, 0x0040, 0x0020
# PlCo.dat's stick and trigger dead zones and Z's trigger (tests/pilot/
# live.py checks them against the replays)
STICK_ZONE, TRIGGER_ZONE, Z_TRIGGER = 0.28, 0.30, 0.35


def _stick(x, y):
    """A raw stick as a replay has it: HSD_PadClamp, then fighter.c's dead
    zones; -1 .. 1."""
    r = math.sqrt(x * x + y * y)
    if r > 80:
        x, y = int(x * 80 / r), int(y * 80 / r)
    return [v / 80 if abs(v / 80) > STICK_ZONE else 0.0 for v in (x, y)]


def encode(raw):
    """A raw pad (buttons, lx, ly, cx, cy, lt[, rt]) as the packed
    controller pack.py makes of a replay's frame: what the game made of the
    pad (fighter.c's Fighter_procInput), then the same rounding."""
    b, lx, ly, cx, cy, lt = (int(v) for v in raw[:6])
    lt = max(lt, int(raw[6]) if len(raw) > 6 else 0)
    t = min(lt, 140) / 140
    t = t if t > TRIGGER_ZONE else 0.0
    if b & (L | R):
        t = 1.0
    if b & Z:
        b, t = b | A, Z_TRIGGER
    out = np.zeros(1, arena.P)
    for n, v in zip(("lx", "ly", "cx", "cy"), _stick(lx, ly) +
                    _stick(cx, cy)):
        out[n] = pack.discrete(np.float32(v / 2 + .5), pack.AXIS)
    out["shoulder"] = pack.discrete(np.float32(t), pack.SHOULDER)
    out["buttons"] = sum(1 << i for i, v in enumerate(arena.BITS) if b & v)
    return out


class Live(arena.Agent):
    def __init__(self, pilot, rows=1, strength=1.0, seed=0, late=0):
        assert rows == 1 and strength is not None
        super().__init__(pilot, rows, strength, seed, late)
        self.late = late
        self.rest = self.prev
        self.log = collections.deque(maxlen=N - 1)    # the last steps
        self.away = False           # somebody else plays
        self.early = None           # what first() worked out
        graph, rest = self.graph, self.rest

        def game(e):
            return M.game(e["me"], e["them"], e["stage"])

        @jax.jit
        def force(params, e, prev, hidden):
            pilot = nnx.merge(graph, params)
            two = lambda x: jnp.concatenate([x, x])
            s, p = jax.tree.map(two, game(e)), jax.tree.map(two, prev)
            g = jnp.concatenate([e["goal"], jnp.zeros_like(e["goal"])])
            return pilot.policy.network._network.step_with_reset(
                pilot._embed(s, p, g)[0], two(e["fresh"]), hidden)[1]

        @jax.jit
        def decide(params, key, es, there, prev, strength, hidden):
            """Steps one after another, each reading what the one before
            decided. there: False, a frame before the first: at rest."""
            def one(c, x):
                key, prev, hidden = c
                e, there = x
                pilot = nnx.merge(graph, params)
                k2, k = jax.random.split(key)
                a, h2 = pilot.sample(k, game(e), prev, e["goal"], strength,
                                     e["fresh"], hidden)
                pick = lambda u, v: jax.tree.map(
                    lambda s, t: jnp.where(there, s, t), u, v)
                a, h2 = pick(a, rest), pick(h2, hidden)
                key = jax.random.wrap_key_data(jnp.where(
                    there, jax.random.key_data(k2),
                    jax.random.key_data(key)))
                d = pilot.policy.controller_head.decode_controller(a)
                axes = jnp.stack([d.main_stick.x, d.main_stick.y,
                                  d.c_stick.x, d.c_stick.y, d.shoulder], -1)
                return (key, a, h2), (axes, jnp.stack(list(d.buttons), -1),
                                      prev, hidden)
            return jax.lax.scan(one, (key, prev, hidden), (es, there))

        self.force, self.decide = force, decide

    def _entry(self, me, them, stage, goal):
        f = lambda x: {n: np.array(x[n]) if n not in ("shield", "age")
                       else x[n].astype(np.float32) for n in arena.P.names}
        return dict(me=f(me), them=f(them), stage=np.array(stage),
                    goal=np.zeros((1, G.DIM), np.float32) if goal is None
                    else np.array(goal, np.float32),
                    fresh=np.array(self.fresh))

    def step(self, me, them, stage, goal=None):
        assert not self.away, "handback() first"
        e = self._entry(me, them, stage, goal)
        self.log.append((e, self.prev, self.hidden))
        return super().step(me, them, stage, goal)

    def again(self, rows=None):
        super().again(rows)
        if self.away:             # a new game: nothing of the old is used
            self.away = False
            self.prev = self.rest
            self.queue = collections.deque(
                [np.zeros(1, arena.RAW)] * (G.DELAY - self.late))
        self.log.clear()
        self.early = None

    def played(self, raw, me, them, stage, goal=None):
        """After frame n's game: another pressed `raw` for frame n + 1."""
        if not self.away:
            self.away = True
            log = list(self.log)
            # steps n - 18 .. n - 1; None: before the first
            self.hold = collections.deque(
                [None] * (N - 1 - len(log)) + [e for e, _, _ in log])
            # what the first of them read
            self.last, self.base = log[0][1:] if log else (self.prev,
                                                          self.hidden)
            # the pads it had decided, n + 1 on: one of them pressed as it
            # was decided is read as it was (the game's own reading of a
            # stick in its dead zone differs)
            self.own = collections.deque(
                [x[1] for x in log[1:]] + [self.prev] if log else [])
            while len(self.own) < N - 1:
                self.own.appendleft(self.rest)
        e = self.hold.popleft()
        if e is not None:
            e = dict(e, goal=np.zeros((1, G.DIM), np.float32)
                     if goal is None else np.array(goal, np.float32))
            self.base = self.force(self.params, e, self.last, self.base)
        self.early = None
        self.hold.append(self._entry(me, them, stage, None))
        self.fresh = np.zeros(1, bool)
        self.last = self._pressed(raw)

    def handback(self, me, them, stage, goals=None):
        """After frame n's game, all pads through n pressed by another: the
        generator of the pads of n + 1 .. n + 19, RAW, in PARTS: each is
        there before its frame, though all take several frames. goals: the goals of those 19
        pads [19, DIM]; None: none."""
        assert self.away
        self.hold.append(self._entry(me, them, stage, None))
        self.fresh = np.zeros(1, bool)
        es = list(self.hold)
        assert len(es) == N
        there = np.array([e is not None for e in es])
        es = [dict(e or es[-1], goal=np.zeros((1, G.DIM), np.float32)
                   if goals is None else np.array(goals[i:i + 1], np.float32))
              for i, e in enumerate(es)]
        carry, pads = (self.key, self.last, self.base), []
        self.log.clear()
        for part in PARTS:
            x = jax.tree.map(lambda *v: np.stack(v), *es[part])
            if part.stop == 1 and there[0] and self.early is not None and \
                    np.array_equal(self.early[0], es[0]["goal"]):
                carry, (axes, buttons, prev, hidden) = self.early[1]
            else:
                carry, (axes, buttons, prev, hidden) = self.decide(
                    self.params, carry[0], x, there[part], carry[1],
                    self.strength, carry[2])
            got = arena.raw(np.asarray(axes)[:, 0], np.asarray(buttons)[:, 0])
            pads += [got[i:i + 1] for i in range(len(got))]
            for i in range(len(got)):
                if there[part][i]:
                    self.log.append((es[part][i], *jax.tree.map(
                        lambda v, i=i: v[i], (prev, hidden))))
            if part.stop == N:
                self.key, self.prev, self.hidden = carry
                self.queue = collections.deque(pads[1 + self.late:])
                self.away = False
            yield got

    def first(self, goal=None):
        """After played(): the pad of n + 2 if it is handed back on the next
        frame, with this goal [1, DIM]. The handback then begins with it,
        if its goal is the same, instead of working it out again."""
        e = self.hold[0]
        if e is None:
            return np.zeros(1, arena.RAW)
        e = dict(e, goal=np.zeros((1, G.DIM), np.float32) if goal is None
                 else np.array(goal, np.float32))
        got = self.decide(
            self.params, self.key, jax.tree.map(lambda v: v[None], e),
            np.ones(1, bool), self.last, self.strength, self.base)
        axes, buttons, _, _ = got[1]
        self.early = e["goal"], got
        return arena.raw(np.asarray(axes)[:, 0], np.asarray(buttons)[:, 0])

    def _pressed(self, raw):
        raw = tuple(int(v) for v in raw)
        if self.own:
            own = self.own.popleft()
            if same(raw, own):
                return own
        return jax.tree.map(lambda x, like: jnp.asarray(x, like.dtype),
                            M.controller(encode(raw)), self.rest)


def same(raw, own):
    """Is this raw pad what arena.raw makes of that decision?"""
    b = own.buttons
    s = [np.asarray(v) for v in (own.main_stick.x, own.main_stick.y,
                                 own.c_stick.x, own.c_stick.y)]
    o = arena.raw(np.stack([v / pack.AXIS for v in s] + [
        np.asarray(own.shoulder) / pack.SHOULDER], -1).astype(np.float32),
        np.stack([np.asarray(v) for v in b], -1))[0]
    return raw[:6] == tuple(int(o[n]) for n in RAW_NAMES) and \
        not any(raw[6:])
