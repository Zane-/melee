"""Models playing the native build: a batch of games stepped together.

    a = Agent(model.load("v3"), rows=24)              # the network alone
    b = Agent(pilot, rows=24, strength=2.0)
    t = Table(24, "fox", "marth")                     # 24 games
    while ...:
        t.pads(0, b.step(*t.see(0), goals))           # goals [24, DIM]
        t.pads(1, a.step(*t.see(1)))
        t.step()

An agent's answer to frame t is played DELAY + 1 frames later, as it was
trained: `step` returns the controllers for the next frame. `keep` and
`back` copy an agent's memory and put it back (with Native.snapshot, the
same moment played twice with different goals).

Sticks: a model's 1.0 is the game's full tilt, 80 raw units of 127, and a
full trigger 140 of 255 (gmmain.c's clamps; libmelee's fix_analog_stick).
"""
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402
import jax                                               # noqa: E402
import jax.numpy as jnp                                  # noqa: E402
import numpy as np                                       # noqa: E402
from flax import nnx                                     # noqa: E402
from slippi_ai import types                              # noqa: E402

import goals as G                                        # noqa: E402
import pack                                              # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.append(os.path.join(ROOT, "tools", "melee_native"))
P = np.dtype(pack.PLAYER)
STAGE = {"final-destination": 0x19, "battlefield": 0x18,
         "pokemon-stadium": 0x12, "dream-land": 0x1A,
         "fountain-of-dreams": 0x08, "yoshis-story": 0x06}
JUMPS = {0x04: 6, 0x0F: 6}
BITS = np.array([0x0100, 0x0200, 0x0400, 0x0800, 0x0010, 0x0040, 0x0020,
                 0x0008])                 # pack.BUTTONS's
RAW = [("buttons", "<u2"), ("lx", "i1"), ("ly", "i1"), ("cx", "i1"),
       ("cy", "i1"), ("shoulder", "u1")]


def seen(p, out):
    """A fighter of the game's state (Native.state's "p") as a packed
    player: what the replays the models learned from say of one."""
    k = p["kind"]
    out["x"], out["y"] = p["x"], p["y"]
    out["percent"] = max(0, int(p["percent"]))
    out["action"] = p["state"]
    out["shield"], out["char"] = p["shield"], k
    out["age"] = max(p["frame"], -1)
    out["jumps"] = max(0, JUMPS.get(k, 2) - p["jumps"])
    out["stocks"] = max(0, p["stocks"])
    out["bits"] = (pack.FACING * (p["facing"] > 0) |
                   pack.GROUND * (not p["air"]) |
                   pack.HITSTUN * (p["hitstun"] > 0) |
                   pack.HITLAG * (p["hitlag"] > 0))


class Agent:
    """A model.Pilot playing one side of `rows` games. strength: of the
    goal (model.py), one number or one a row; None: it is never told one,
    and runs in half the time. late: frames an answer is
    late by where it is played (the client's 1)."""

    def __init__(self, pilot, rows, strength=1.0, seed=0, late=0):
        import model as M
        self.graph, self.params = nnx.split(pilot)
        self.rows = rows
        self.strength = None if strength is None else np.broadcast_to(
            np.float32(strength), (rows,))
        head = pilot.policy.controller_head
        self.key = jax.random.key(seed)
        rest = types.Controller(
            types.Stick(*[np.full(rows, .5, np.float32)] * 2),
            types.Stick(*[np.full(rows, .5, np.float32)] * 2),
            np.zeros(rows, np.float32),
            types.Buttons(*[np.zeros(rows, bool)] * 8))
        self.prev = jax.device_put(jax.tree.map(
            jnp.asarray, head.embed_controller.from_state(rest)))
        self.hidden = pilot.initial_state(
            rows if strength is None else 2 * rows)
        self.fresh = np.ones(rows, bool)
        self.queue = collections.deque(
            [np.zeros(rows, RAW)] * (G.DELAY - late))

        graph = self.graph

        @jax.jit
        def act(params, key, me, them, stage, prev, goal, strength, reset,
                hidden):
            pilot = nnx.merge(graph, params)
            key, k = jax.random.split(key)
            c, hidden = pilot.sample(k, M.game(me, them, stage), prev, goal,
                                     strength, reset, hidden)
            d = pilot.policy.controller_head.decode_controller(c)
            axes = jnp.stack([d.main_stick.x, d.main_stick.y, d.c_stick.x,
                              d.c_stick.y, d.shoulder], -1)
            return key, c, axes, jnp.stack(list(d.buttons), -1), hidden

        self.act = act

    def step(self, me, them, stage, goal=None):
        """me, them: packed players [rows]; stage [rows]; goal [rows, DIM].
        -> RAW [rows], for the next frame."""
        if goal is None:
            goal = np.zeros((self.rows, G.DIM), np.float32)
        f = lambda x: {n: x[n] if n not in ("shield", "age")
                       else x[n].astype(np.float32) for n in P.names}
        self.key, self.prev, axes, buttons, self.hidden = self.act(
            self.params, self.key, f(me), f(them), stage, self.prev, goal,
            self.strength, self.fresh, self.hidden)
        self.fresh = np.zeros(self.rows, bool)
        self.queue.append(raw(np.asarray(axes), np.asarray(buttons)))
        return self.queue.popleft()

    def again(self, rows=None):
        """These rows (all) begin a new game."""
        self.fresh = self.fresh.copy()
        self.fresh[slice(None) if rows is None else rows] = True

    def keep(self):
        return (self.key, self.prev, self.hidden, self.fresh,
                list(self.queue))

    def back(self, k):
        self.key, self.prev, self.hidden, self.fresh = k[:4]
        self.queue = collections.deque(k[4])


def raw(axes, buttons):
    out = np.zeros(len(axes), RAW)
    s = np.round((axes[:, :4] * 2 - 1) * 80).astype(np.int8)
    for i, n in enumerate(("lx", "ly", "cx", "cy")):
        out[n] = s[:, i]
    out["shoulder"] = np.round(axes[:, 4] * 140).astype(np.uint8)
    out["buttons"] = (buttons.astype(bool) * BITS).sum(1)
    return out


class Table:
    """`n` native games side by side, each a process, stepped together.
    copies: of each, the same game again (the same seed: told the same, it
    plays the same); copy c of game i is number c * n + i."""

    def __init__(self, n, p1="fox", p2="fox", stage="final-destination",
                 seed=1, stocks=0, p2_human=True, levels=(9, 9),
                 copies=1):
        from concurrent.futures import ThreadPoolExecutor
        from native import Native
        exe = os.environ.get("MELEE_HEADLESS", GAME[0])
        disc = os.environ.get("MELEE_DISC", GAME[1])

        self.n, n = n, n * copies
        # made here, not by the threads: a game ends with the thread that
        # started it (die_with_parent)
        self.g = [Native(exe=exe, disc=disc) for _ in range(n)]

        def begin(i):
            self.g[i].start(p1, p2, stage, seed=seed + i % self.n, stocks=stocks,
                            p2_human=p2_human, levels=levels)
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(begin, range(n)))
        self.stage = np.full(n, STAGE.get(stage, 0), np.uint8)
        self.st = [g.state() for g in self.g]
        self.look()

    def look(self):
        self.p = np.zeros((len(self.g), 2), P)
        for i, s in enumerate(self.st):
            for j in (0, 1):
                if s["p"][j]:
                    seen(s["p"][j], self.p[i, j])

    def see(self, port):
        return self.p[:, port], self.p[:, 1 - port], self.stage

    def pads(self, port, r):
        for g, v in zip(self.g, r.tolist()):
            p = g.h.pads[port]
            p["connected"] = True
            p["buttons"], p["lx"], p["ly"], p["cx"], p["cy"], p["lt"] = v
            g._dirty.add(port)

    def step(self):
        """One frame of every game: asked of all, then all awaited."""
        import json
        for g in self.g:
            words = " ".join(g._pad_words(p) for p in sorted(g._dirty))
            g._dirty.clear()
            g.p.stdin.write("tick 1 %s\n" % words)
            g.p.stdin.flush()
        for i, g in enumerate(self.g):
            g._state = self.st[i] = json.loads(g._reply())
            g.frame = g._state["frame"]
        self.look()

    def run(self, a, b):
        """Several frames of every game in one go: a, b: RAW [frames,
        games], the two ports'. -> packed [frames, games, 2]."""
        import json
        frames, out = len(a), np.zeros((len(a), len(self.g), 2), P)
        a, b = a.tolist(), b.tolist()
        for i, g in enumerate(self.g):
            g._dirty.clear()
            g.p.stdin.write("".join(
                "tick 1 0 %x %d %d %d %d %d 0 1 %x %d %d %d %d %d 0\n" % (
                    a[f][i] + b[f][i]) for f in range(frames)))
            g.p.stdin.flush()
        for i, g in enumerate(self.g):
            for f in range(frames):
                s = json.loads(g._reply())
                for j in (0, 1):
                    if s["p"][j]:
                        seen(s["p"][j], out[f, i, j])
            g._state = self.st[i] = s
            g.frame = s["frame"]
        self.p = out[-1].copy()
        return out

    def snapshot(self):
        return [g.snapshot() for g in self.g]

    def restore(self, snaps):
        for g, s in zip(self.g, snaps):
            g.restore(s)
        self.st = [g.state() for g in self.g]
        self.look()

    def drop(self, snaps):
        for g, s in zip(self.g, snaps):
            g.drop(s)

    def close(self):
        for g in self.g:
            g.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _game():
    """(the game, its disc). A copy of the game kept beside the models if
    there is one: a build in the checkout does not change it half way
    through a test."""
    disc = [d for d in (os.path.join(r, "build", "disc") for r in (
        ROOT, os.path.expanduser("~/Projects/melee"))) if os.path.exists(d)]
    exe = [e for e in (os.path.join(paths.HOME, "bin", "melee_headless"),
                       os.path.join(ROOT, "build/native/melee_headless"))
           if os.path.exists(e)]
    return (exe + [""])[0], (disc + [""])[0]


GAME = _game()
