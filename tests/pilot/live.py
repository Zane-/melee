"""Live (a pilot somebody else plays for a while) against the plain Agent,
without a game.

    CUDA_VISIBLE_DEVICES= PY -I tests/pilot/live.py RUN.pkl [--time]

Real games of the validation split are the state; the pads pressed are the
agents' own or another's.
"""
import collections
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "tools", "melee_pilot"))
import arena                                             # noqa: E402
import jax                                               # noqa: E402
import numpy as np                                       # noqa: E402
import goals as G                                        # noqa: E402
import live                                              # noqa: E402
import loader                                            # noqa: E402
import model as M                                        # noqa: E402
import pack                                              # noqa: E402
import verify                                            # noqa: E402

fails = []
N = 19


def check(what, ok, say=""):
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, say), flush=True)
    if not ok:
        fails.append(what)


def off(a, b):
    """The largest difference of two trees, against the size of the first."""
    return max(float(np.abs(np.asarray(x, np.float64) - np.asarray(
        y, np.float64)).max() / (1e-9 + np.abs(np.asarray(x)).max()))
        for x, y in zip(jax.tree.leaves(a), jax.tree.leaves(b)))


pilot = M.load(sys.argv[1])
games = loader.Games("val")
me, them, side = games.read(int(np.random.default_rng(5).integers(
    len(games))))
stage = np.full(1, side["stage"], np.uint8)
goal = G.make([40, 60], "dash_dance", "hold", age=30)[None]


def at(t):
    return me[t:t + 1], them[t:t + 1], stage


def raw7(r):
    return tuple(int(r[0][n]) for n in live.RAW_NAMES) + (0,)


# 1. nobody takes over: the same as the plain agent
for late in (0, 1):
    a = arena.Agent(pilot, 1, strength=3.0, seed=4, late=late)
    b = live.Live(pilot, 1, strength=3.0, seed=4, late=late)
    p = [(a.step(*at(t), goal), b.step(*at(t), goal)) for t in range(150)]
    check("no takeover: the same pads and memory, late %d" % late,
          all((x == y).all() for x, y in p) and off(a.hidden, b.hidden) == 0
          and (jax.random.key_data(a.key) == jax.random.key_data(b.key)).all())

# 2. the pads known ahead are the pads then played
want = [raw7(x) for x in b.queue]
got = [raw7(b.step(*at(t), None)) for t in range(150, 150 + len(want))]
check("the queue is what is played, whatever the goal", want == got,
      "%d after the one in hand" % len(want))

# 3. a takeover that presses what it had decided: the memory of a run
# nobody touched (goal shown all the while, as that run's was)
FRAMES = 60
a = arena.Agent(pilot, 1, strength=3.0, seed=9)
b = live.Live(pilot, 1, strength=3.0, seed=9)
hidden = {}                       # before each step
for t in range(FRAMES):
    hidden[t] = a.hidden
    a.step(*at(t), goal)
    pressed = b.step(*at(t), goal)
plan = [raw7(x) for x in b.queue]
for i in range(18):               # frames 60 .. 77: pads 61 .. 78
    t = FRAMES + i
    hidden[t] = a.hidden
    a.step(*at(t), goal)
    b.played(plan[i], *at(t), goal)
hidden[78] = a.hidden
d = off(hidden[78 - 18], b.base)
check("pressed its own pads: the memory of an untouched run", d < 1e-5,
      "%.1e" % d)
check("  and what the next step reads is the pad decided",
      live.same(plan[17], b.last))


# 4. other pads: against a run fed that history from the start, a plain
# network step after another, reading at t the pad of frame t + 18
def fed(states, pads, blank_from):
    """Memory after steps 0 .. len(pads) - 19, pads[f] the pad of frame f."""
    ag = arena.Agent(pilot, 1, strength=3.0, seed=1)
    for t in range(states):
        ag.prev = pads[t + 18]
        ag.step(*at(t), None if t + 19 >= blank_from else goal)
    return ag.hidden


def history(before, length, seed):
    """Live: `before` frames of its own, `length` of another's random
    pads. -> (it, encoded pads by frame, frame n: the last state seen)."""
    rng = np.random.default_rng(seed)
    b = live.Live(pilot, 1, strength=3.0, seed=2)
    pads = [b.rest] * 19
    for t in range(before):
        b.step(*at(t), goal)
        pads.append(b.prev)       # step t decides the pad of t + 19
    pads = pads[:before + 1]      # those through frame `before` were played
    for i in range(length):
        raw = (int(rng.choice([0, 0x100, 0x200, 0x400, 0x10, 0x40])),
               *(int(v) for v in rng.integers(-127, 128, 4)),
               int(rng.integers(0, 200)), 0)
        b.played(raw, *at(before + i))
        pads.append(jax.tree.map(lambda x, y: np.asarray(x, y.dtype),
                                 M.controller(live.encode(raw)), b.rest))
    return b, pads, before + length


b, pads, n = history(60, 25, 7)
d = off(fed(n - 18, pads[1:] + pads[-1:], 61), b.base)
check("(pads a frame out are told apart)", d > 1e-3, "%.1e" % d)

# ... and against training itself: a replay's own pads, as the loss reads
# them (loader.Source's alignment), its memory after 100 frames
T = 100
b = live.Live(pilot, 1, strength=3.0)
for t in range(T + 18):
    f = me[t + 1]
    b.played(tuple(int(v) for v in (
        sum(int(v) for k, v in enumerate(arena.BITS)
            if f["buttons"] >> k & 1),
        *(round((int(f[k]) / 8 - 1) * 80) for k in ("lx", "ly", "cx",
                                                    "cy")),
        round(int(f["shoulder"]) * 35))) + (0,), *at(t))
import jax.numpy as jnp                                  # noqa: E402
x = jax.tree.map(jnp.asarray, (
    M.game(me[:T, None], them[:T, None], np.repeat(stage[None], T, 0)),
    M.controller(me[18:18 + T + 1, None]), np.zeros((T, 1, G.DIM),
                                                    np.float32),
    np.arange(T)[:, None] == 0))
h = pilot.losses(*x, pilot.initial_state(1))[1]
# base: steps 0 .. (T + 17) - 18; the two rows are alike with no goal
d = off(h, jax.tree.map(lambda v: v[:1], b.base))
check("a replay's pads: the memory training gives", d < 1e-4, "%.1e" % d)

for before, length in ((60, 25), (60, 1), (60, 7), (60, 90), (5, 40), (0, 30),
                       (3, 4)):
    b, pads, n = history(before, length, 7)
    first = max(0, n - 18)        # the steps the handback runs begin here
    if n > 18:
        d = off(fed(first, pads, before + 1), b.base)
        ok = d < 1e-5
    else:
        d, ok = 0.0, off(b.base, live.Live(pilot).hidden) == 0
    # ... and the handback is the plain agent going on from there
    ages = np.concatenate([G.make([0, 15], None, "go", "grab", age=i)[None]
                           for i in range(N)])
    ref = arena.Agent(pilot, 1, strength=3.0, seed=0)
    ref.key, ref.hidden = b.key, b.base
    ref.fresh = np.array([first == 0])
    ref.prev = b.last if n >= 18 else b.rest
    ref.queue.clear()
    said = []
    for t in range(n - 18, n + 1):
        said.append(ref.step(*at(t), ages[t - n + 18:t - n + 19])
                    if t >= 0 else np.zeros(1, arena.RAW))
        ref.queue.clear() if t < 0 else None
    # (worked out ahead for this goal, for another, or not at all)
    early = b.first(ages[:1]) if length % 3 == 0 else \
        b.first(goal) if length % 3 == 1 else None
    parts = list(b.handback(*at(n), goals=ages))
    pads2 = np.concatenate(parts)
    same = sum((x == y).all() for x, y in zip(pads2, np.concatenate(said)))
    d2 = off(ref.hidden, b.hidden)
    # and both go on alike
    more = all((ref.step(*at(t), goal) is not None) for t in range(n + 1, n + 3))
    [b.step(*at(t), goal) for t in range(n + 1, n + 3)]
    d3 = off(ref.hidden, b.hidden)
    check("%d frames, %d of another's: the memory of that history" % (
        before, length), ok, "%.1e" % d)
    check("  handback: the plain agent from there", same == 19 and d2 < 1e-4
          and d3 < 1e-4 and [len(x) for x in parts] == [1, 1, 1, 4, 12]
          and more and (length % 3 != 0 or (early == parts[0]).all()),
          "%d of 19 pads, %.1e, then %.1e" % (same, d2, d3))
    check("  18 pads kept for the frames after", len(b.queue) == 18)
    # taken again at once, and given back
    b.played((0,) * 7, *at(n + 3))
    pads = pads + [None]
    x = np.concatenate(list(b.handback(*at(n + 4))))
    check("  taken again right after", len(x) == 19)

# 5. raw pads read as the replays have them: every frame of two games, the
# controller the replay holds turned into a raw pad and back
bad = n = 0
for i in np.random.default_rng(1).permutation(len(games))[:6]:
    s = games.sides[i]
    c = [x for x in (verify.read_game(s["md5"]).p0,
                     verify.read_game(s["md5"]).p1)][s["me"]].controller
    f, _, _ = games.read(i)
    ax = [np.round((np.asarray(v, np.float64) * 2 - 1) * 80).astype(int)
          for v in (c.main_stick.x, c.main_stick.y, c.c_stick.x, c.c_stick.y)]
    tr = np.round(np.asarray(c.shoulder, np.float64) * 140).astype(int)
    for t in range(0, len(f), 7):
        b = int(sum(int(v) for k, v in enumerate(arena.BITS)
                    if f["buttons"][t] >> k & 1))
        e = live.encode((b, *(int(v[t]) for v in ax), int(tr[t]), 0))[0]
        n += 1
        bad += any(e[k] != f[k][t] for k in ("buttons", "lx", "ly", "cx",
                                             "cy", "shoulder"))
check("a raw pad is read as pack.py packs the replay's", bad <= n * .002,
      "%d of %d frames differ" % (bad, n))
one = lambda *r: [int(live.encode(r)[0][k]) for k in ("lx", "ly", "shoulder")]
check("dead zones, clamp, L, Z", one(0, 22, 23, 0, 0, 42) == [8, 10, 0] and
      one(0, 127, 0, 0, 0, 43)[::2] == [16, 1] and
      one(0, 80, 80, 0, 0, 0)[:2] == [14, 14] and
      one(0x40, 0, 0, 0, 0, 0)[2] == 4 and one(0x10, 0, 0, 0, 0, 0)[2] == 1
      and int(live.encode((0x10,) + (0,) * 5)[0]["buttons"]) & 1)

if "--time" in sys.argv:
    b = live.Live(pilot, 1, strength=3.0)
    out = collections.defaultdict(list)

    def timed(name, f):
        s = time.perf_counter()
        r = f()
        jax.block_until_ready(getattr(b, "base", None) if name == "played"
                              else b.hidden)
        out[name].append((time.perf_counter() - s) * 1000)
        return r
    t = 0
    for i in range(60):
        for _ in range(20):
            timed("step", lambda: b.step(*at(t), goal))
            t += 1
        for _ in range(8):
            timed("played", lambda: b.played((0x200, 50, 0, 0, 0, 0, 0),
                                             *at(t)))
            t += 1
        s = time.perf_counter()
        it = b.handback(*at(t))
        next(it)
        out["handback, the first pad"].append((time.perf_counter() - s) * 1e3)
        list(it)
        out["handback, all"].append((time.perf_counter() - s) * 1000)
        t = (t + 1) % (len(me) - 60)
    print(jax.devices()[0].platform, json.dumps({
        k: dict(n=len(v) - 3, p50=round(float(np.percentile(v[3:], 50)), 2),
                p99=round(float(np.percentile(v[3:], 99)), 2),
                most=round(max(v[3:]), 2)) for k, v in out.items()}))
print("OK" if not fails else "FAIL: %s" % fails)
sys.exit(bool(fails))
