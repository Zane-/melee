"""Goals: what the pilot can be told, and hindsight labels of them.

A goal is a vector of FIELDS (DIM numbers), each part with a flag that says
whether it is given at all:

    gap         has, min / 50, max / 50: horizontal distance, units
    stance      has, one of STANCES
    commitment  has, one of COMMITS ("hold": no attack, grab or special;
                "go": start one within GO frames)
    move        has, one of MOVES: the attack to start
    age         frames since this goal was given / 60, at most 3 (0: none)

Labels are read off what the Fox player did next (`label`). They are made
in the time the action is carried out: the goal of frame e is about frames
e, e+1, ... The network that acts on frame e saw the game DELAY + 1 frames
before, so `shown` moves the goals that much earlier. In play a goal given
on frame t steers the action of frame t + DELAY + 1: the same thing.

A segment (one goal, held) begins only on a frame of neutral, both free to
act: neither hit, grabbed, down, on the ledge, off the stage or dead. It
ends when neutral does, or as its first attack starts.
"""
import numpy as np

DELAY = 18
STANCES = ("dash_dance", "stand", "crouch", "shield")
DROPPED = {"crouch"}       # too few examples to learn (check 1): no labels
COMMITS = ("hold", "go")
MOVES = ("nair", "aerial", "grab", "up_smash", "dash_attack", "shine",
         "other")
GO = 45                    # frames "go" has to start an attack in
HOLD = 60                  # frames without one that make a "hold"
LONGEST = 180              # a segment, at most
KEEP = 20.0                # a distance kept: it changes by no more
LONG = (90, 240)           # a long goal's frames
GAP, STANCE, COMMIT, MOVE, AGE = 0, 3, 8, 11, 19
DIM = 20
SCALE = 50.0
P_ALL_BLANK, P_BLANK = 0.125, 0.3

# ---- action states (docs: ftCommon/forward.h, ftFox/forward.h) --------------
DASHING = (18, 19, 20, 21, 22)         # Turn, TurnRun, Dash, Run, RunDirect
ATTACK = np.full(1024, -1, np.int8)     # the move an action state starts
for _s, _m in {65: 0, 66: 1, 67: 1, 68: 1, 69: 1, 212: 2, 214: 2, 63: 3,
               50: 4, 360: 5, 365: 5}.items():
    ATTACK[_s] = _m
for _s in (44, 47, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 64,
           341, 344, 347, 350, 353, 354):
    ATTACK[_s] = 6         # jab, tilts, side and down smash, laser, B's


def _table(*ranges):
    t = np.zeros(1024, bool)
    for a, b in ranges:
        t[a:b + 1] = True
    return t


# free to act (moving about, in the air, shielding, landing)
FREE = _table((14, 34), (39, 43), (178, 180), (182, 182), (236, 236),
              (244, 246))
# out of neutral, whoever it is: dead or coming back, special fall, hit or
# tumbling, down, teching, shield broken, held, thrown, on the ledge, asleep
# or buried, entering
OUT = _table((0, 13), (35, 38), (75, 91), (183, 211), (223, 232),
             (239, 243), (247, 263), (266, 304), (322, 340))
STAND, CROUCH, SHIELD = _table((14, 14)), _table((39, 40)), \
    _table((178, 182))
DD = _table((18, 22))
HALF = {2: 63.35, 3: 87.75, 8: 56.0, 28: 77.27, 31: 68.4, 32: 85.57}


def blank(n=None):
    return np.zeros(DIM if n is None else (n, DIM), np.float32)


def make(gap=None, stance=None, commit=None, move=None, age=0.0):
    """One goal as the network reads it."""
    g = blank()
    if gap is not None:
        g[GAP:GAP + 3] = 1, gap[0] / SCALE, gap[1] / SCALE
    for at, names, v in ((STANCE, STANCES, stance), (COMMIT, COMMITS, commit),
                         (MOVE, MOVES, move)):
        if v is not None:
            g[at] = 1
            g[at + 1 + names.index(v)] = 1
    if g.any():
        g[AGE] = min(age / 60.0, 3.0)
    return g


def read(g):
    """A goal vector as words (the inverse of make)."""
    out = {}
    if g[GAP] > 0:
        out["gap"] = [float(g[GAP + 1] * SCALE), float(g[GAP + 2] * SCALE)]
    for at, names, k in ((STANCE, STANCES, "stance"),
                         (COMMIT, COMMITS, "commit"), (MOVE, MOVES, "move")):
        if g[at] > 0:
            out[k] = names[int(np.argmax(g[at + 1:at + 1 + len(names)]))]
    return out


class Events:
    """What happened in one game, seen from the Fox `me` (packed frames of
    both players): neutral, attack starts, stances' runs."""

    def __init__(self, me, them):
        a, b = me["action"].astype(np.int64), them["action"].astype(np.int64)
        a, b = np.minimum(a, 1023), np.minimum(b, 1023)
        n = self.n = len(a)
        self.gap = np.abs(me["x"] - them["x"])
        on = (me["y"] > -5) & (them["y"] > -5)
        self.neutral = on & ~OUT[a] & ~OUT[b]
        # The stage is not looked up: past its edge both ledge states and
        # y < -5 end neutral soon enough.
        self.free = self.neutral & FREE[a]
        # an attack starts: its state is new, or begins again from its top
        new = np.ones(n, bool)
        new[1:] = (a[1:] != a[:-1]) | (me["age"][1:] < me["age"][:-1])
        kind = ATTACK[a]
        self.starts = np.flatnonzero(new & (kind >= 0))
        # ground to air or back in one special is the same attack
        prev = np.concatenate([[14], a])[self.starts]
        self.starts = self.starts[~((prev >= 341) &
                                    (a[self.starts] >= 341) &
                                    (kind[self.starts] == 6))]
        self.moves = kind[self.starts]
        self.next = np.searchsorted(self.starts, np.arange(n + 1))
        out = np.flatnonzero(~self.neutral)
        k = np.searchsorted(out, np.arange(n))
        self.until = np.append(out, n)[k]     # first frame out of neutral
        # and the first Fox itself is out of it on (what ends an attempt of
        # the acceptance tests)
        out = np.flatnonzero(OUT[a] | (me["y"] <= -5))
        self.mine = np.append(out, n)[np.searchsorted(out, np.arange(n))]
        self.runs = self._runs(a, me["bits"] & 1)
        self.act, self.facing, self._longs = a, me["bits"] & 1, None
        self.keeps = self._keeps()

    def keeps_to(self, stance, a, b):
        """Is the stretch [a, b) this stance, with short breaks?"""
        t = {0: DD, 1: STAND, 3: SHIELD}[stance][self.act[a:b]]
        if stance:
            return t.mean() >= 0.85
        d = np.flatnonzero((self.act[a + 1:b] == 20) &
                           (self.act[a:b - 1] != 20)) + a + 1
        f = self.facing[d]
        return t.mean() >= 0.75 and int(
            ((f[1:] != f[:-1]) & (np.diff(d) <= 30)).sum()) >= 2

    @property
    def longs(self):
        """[(stance, first, one past the last)]: from a run on, LONG frames
        of its stance with short breaks, neutral throughout."""
        if self._longs is None:
            self._longs, free = [], 0
            for i, s, _ in self.runs:
                if i == 2 or s < free:
                    continue
                m = min(LONG[1], int(self.until[s]) - s)
                if m < LONG[0]:
                    continue
                t = {0: DD, 1: STAND, 3: SHIELD}[i][self.act[s:s + m]]
                ok = t & (np.cumsum(t) / np.arange(1, m + 1) >=
                          (0.85 if i else 0.75))
                n = int(np.flatnonzero(ok)[-1]) + 1 if ok.any() else 0
                if n >= LONG[0] and self.keeps_to(i, s, s + n):
                    self._longs.append((i, s, s + n))
                    free = s + n
        return self._longs

    def _keeps(self):
        """[(first, one past the last)]: 45 frames of neutral or more in
        which the distance changes by KEEP units at most, one after
        another."""
        out = []
        for a, b in spans(self.neutral):
            i = a
            while b - i >= 45:
                d = self.gap[i:min(b, i + LONGEST)]
                wide = np.maximum.accumulate(d) - np.minimum.accumulate(d)
                n = int(np.searchsorted(wide, KEEP, "right"))
                if n >= 45:
                    out.append((i, i + n))
                    i += n
                else:
                    i += 5
        return out

    def _runs(self, a, facing):
        """[(stance, first frame, one past the last)], 25 frames or more."""
        out = []
        for i, t in ((1, STAND), (2, CROUCH), (3, SHIELD)):
            for s, e in spans(t[a]):
                if e - s >= 25:
                    out.append((i, s, e))
        for s, e in spans(DD[a]):
            if e - s < 25:
                continue
            # dashes begun the other way from the dash before
            d = np.flatnonzero((a[s:e] == 20) &
                               (np.concatenate([[0], a[s:e - 1]]) != 20)) + s
            if len(d) < 3:
                continue
            flip = facing[d[1:]] != facing[d[:-1]]
            ok = flip & (np.diff(d) <= 30)
            for i, j in spans(ok):          # dashes i .. j, each turned
                if j - i >= 2:
                    last = min(d[j] + 12, e)
                    if last - d[i] >= 25:
                        out.append((0, int(d[i]), int(last)))
        return sorted(out, key=lambda r: r[1])


def spans(x):
    """[(first, one past the last)] of a boolean array's true runs."""
    d = np.diff(np.concatenate([[False], x, [False]]).astype(np.int8))
    return list(zip(np.flatnonzero(d == 1).tolist(),
                    np.flatnonzero(d == -1).tolist()))


def long_goal(ev, e, rng):
    """A goal of LONG frames from the free frame e, or shortly after it:
    (first, one past the last, goal), or None. A stance about to be kept so
    long; else the band the distance is in for most of the time, once there."""
    v = blank()
    for i, s, b in ev.longs:
        if b - LONG[0] < e:
            continue
        a = max(e, s - int(rng.integers(0, 16)))
        if s - e < 40 and ev.free[a] and ev.until[a] >= b and \
                ev.keeps_to(i, max(a, s), b):
            v[STANCE] = v[STANCE + 1 + i] = 1
            break
        if s - e >= 40:
            a = None
            break
    else:
        a = None
    if not v.any():
        a = e
        b = min(e + int(rng.integers(120, LONG[1] + 1)), int(ev.mine[e]),
                ev.n)
        t0 = e + int(rng.integers(0, 61))
        if b - e < LONG[0]:
            return None
        # (whatever the opponent is doing: hit or off the stage, it is as
        # far away as it is)
        d = np.sort(ev.gap[t0:b][FREE[ev.act[t0:b]]])
        if len(d) < 45:
            return None
        w = min(rng.uniform(10, 20), float(d[-1] - d[0]) + 10)
        n = np.searchsorted(d, d + w, "right") - np.arange(len(d))
        k = int(np.argmax(n))
        if n[k] < 0.8 * len(d):
            return None
        # the frames in it leave room at one side: it lies anywhere there
        lo = max(0.0, float(d[k]) - rng.uniform(0, 1) * (
            w - float(d[k + n[k] - 1] - d[k])))
        v[GAP:GAP + 3] = 1, lo / SCALE, (lo + w) / SCALE
    i = ev.next[a + 1]
    if (i >= len(ev.starts) or ev.starts[i] >= b) and rng.random() < 0.5:
        v[COMMIT] = v[COMMIT + 1] = 1
    return a, b, v


def label(ev, rng, blanks=True, out=None, long=0.0):
    """Goals for every frame of a game, by the time the action is carried
    out: float32 [n, DIM]. `out`: a list to be given each segment as
    (first, one past the last, goal, attack frame or None, gap's first).
    `long`: how often a segment is a long goal, where there is one."""
    g = blank(ev.n)
    e, k, q = 0, 0, 0
    keeps = ev.keeps
    runs = [r for r in ev.runs if STANCES[r[0]] not in DROPPED]
    while True:
        e += int(rng.integers(1, 20))
        if e >= ev.n - 25:
            return g
        if not ev.free[e]:
            # on to the next frame both are free on
            nxt = int(np.argmax(ev.free[e:]))
            if not ev.free[e + nxt]:
                return g
            e += nxt + int(rng.integers(0, 10))
            if e >= ev.n - 25 or not ev.free[e]:
                continue
        got = long_goal(ev, e, rng) if long and rng.random() < long else None
        if got:
            e, end, v = got
            if blanks and rng.random() < P_ALL_BLANK:
                v[:] = 0
            if v.any():
                g[e:end] = v
                g[e:end, AGE] = np.minimum(np.arange(end - e) / 60.0, 3.0)
                if out is not None:
                    out.append((e, end, v, None, e))
            e = end
            continue
        while k < len(runs) and runs[k][2] - e < 25:
            k += 1
        stance = None
        if k < len(runs) and runs[k][1] - e < 40 and rng.random() < 0.9:
            # a stance coming up: begin at most 15 frames before it (a
            # person needs some to get into it), or inside it
            s0, s1 = runs[k][1], runs[k][2]
            e = max(e, int(rng.integers(max(e, s0 - 15),
                                        max(e, s1 - 25) + 1)))
            if not ev.free[e]:
                continue
            stance = runs[k][0]
        keep = None
        while q < len(keeps) and keeps[q][1] - e < 45:
            q += 1
        if stance is None and q < len(keeps) and keeps[q][0] - e < 60 \
                and rng.random() < 0.7:
            # a distance about to be kept: begin at most 45 frames before
            # it (getting there), or inside it
            s0, s1 = keeps[q]
            f = max(e, int(rng.integers(max(e, s0 - 45),
                                        max(e, s1 - 45) + 1)))
            if ev.free[f] and ev.until[f] >= s1:
                e, keep = f, (max(f, s0), s1)
        end = min(ev.until[e], ev.n, e + (
            int(rng.integers(30, LONGEST + 1))
            if stance is None and keep is None else LONGEST))
        if keep is not None:
            end = min(end, keep[1])
        if stance is not None:
            if ev.until[e] < runs[k][2]:
                stance = None
            else:
                end = min(end, runs[k][2])
        i = ev.next[e + 1]
        s = int(ev.starts[i]) if i < len(ev.starts) else 1 << 30
        commit = move = None
        if s < end and keep is not None and rng.random() < 0.7:
            pass                 # the distance alone, attacks and all
        elif s < end:
            if s - e <= GO:
                commit, move, end = 1, int(ev.moves[i]), s + 1
            else:
                end = s - int(rng.integers(0, 10))
                commit = 0 if end - e >= HOLD else None
        elif end - e >= HOLD:
            commit = 0
        if move is not None:
            stance = None if stance is None or s - e < 25 else stance
        if end - e < 4:
            continue
        v = blank()
        # the gap: where it settles (the frames before are getting there)
        t0 = e + int(rng.integers(0, 46))
        if end - t0 < 20:
            t0 = e
        if keep is not None and end - keep[0] >= 20:
            t0 = keep[0]
        d = ev.gap[t0:end][ev.free[t0:end]]
        if len(d) >= 10:
            slack = 8 if keep is None else 3
            lo = max(0.0, float(d.min()) - rng.uniform(0, slack))
            hi = float(d.max()) + rng.uniform(0, slack)
            v[GAP:GAP + 3] = 1, lo / SCALE, hi / SCALE
        for at, x in ((STANCE, stance), (COMMIT, commit), (MOVE, move)):
            if x is not None:
                v[at] = v[at + 1 + x] = 1
        if blanks:
            if rng.random() < P_ALL_BLANK:
                v[:] = 0
            for at, to in ((GAP, STANCE), (STANCE, COMMIT), (COMMIT, MOVE),
                           (MOVE, AGE)):
                if rng.random() < P_BLANK:
                    v[at:to] = 0
        if v.any():
            g[e:end] = v
            g[e:end, AGE] = np.minimum(np.arange(end - e) / 60.0, 3.0)
            if out is not None:
                out.append((e, end, v, s if move is not None else None, t0))
        e = end


def shown(g):
    """Goals by the frame the network sees them on: it acts DELAY + 1
    frames later."""
    k = DELAY + 1
    return np.concatenate([g[k:], blank(k)])
