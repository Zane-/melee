"""The packed games as training batches, with goals drawn anew each time a
game is played through.

A game is one Fox's side of it (a ditto is two). Splits by the replay's MD5,
so both sides of a replay fall in the same one: 5% test, 5% validation, the
rest training. Test is only ever read by asking for it by name.
"""
import glob
import json
import os
import queue
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402
import numpy as np                                       # noqa: E402

import goals                                             # noqa: E402
import pack                                              # noqa: E402

FOX = 1
D = goals.DELAY


def split_of(md5):
    k = int(md5[:8], 16) % 100
    return "test" if k < 5 else "val" if k < 10 else "train"


def ready():
    """The batches of the first data set. Later ones (.new, not .ok) are
    only read when asked for by name."""
    return sorted(f[:-3].split("/")[-1] for f in glob.glob(
        os.path.join(paths.PACKED, "*.ok")))


class Games:
    def __init__(self, split, batches=None):
        self.maps, self.sides = [], []
        for f in sorted(glob.glob(os.path.join(paths.PACKED, "*.bin"))):
            b = os.path.basename(f)[:-4]
            if b not in batches if batches is not None else \
                    not os.path.exists(f[:-4] + ".ok"):
                continue
            self.maps.append(np.memmap(f, pack.FRAME, "r"))
            for r in json.load(open(f[:-4] + ".json")):
                if "at" in r and split_of(r["slp_md5"]) == split:
                    for i, p in enumerate(r["players"]):
                        if p["character"] == FOX:
                            self.sides.append(dict(
                                map=len(self.maps) - 1, at=r["at"],
                                n=r["frames"], me=i, md5=r["slp_md5"],
                                stage=r["stage_id"],
                                them=r["players"][1 - i]["character"]))

    def __len__(self):
        return len(self.sides)

    def read(self, i):
        s = self.sides[i]
        f = np.array(self.maps[s["map"]][s["at"]:s["at"] + s["n"]]["p"])
        return f[:, s["me"]], f[:, 1 - s["me"]], s


def mirrored(f):
    f = f.copy()
    f["x"] *= -1
    f["bits"] ^= pack.FACING
    f["lx"], f["cx"] = pack.AXIS - f["lx"], pack.AXIS - f["cx"]
    return f


class Row:
    """One row of a batch: games played through one after another."""

    def __init__(self, source):
        self.s, self.at, self.n = source, 0, 0

    def load(self, first=False):
        s = self.s
        while True:
            me, them, side = s.games.read(s.draw())
            if side["n"] > 2 * s.t + D + 2:
                break
        if s.mirror and s.rng.random() < 0.5:
            me, them = mirrored(me), mirrored(them)
        self.goal = goals.shown(goals.label(goals.Events(me, them), s.rng,
                                            long=s.long))
        self.me, self.them, self.side, self.n = me, them, side, side["n"]
        # rows out of step with each other from the start
        self.at = int(s.rng.integers(0, self.n - s.t - D - 1)) if first \
            else int(s.rng.integers(0, s.t))


class Source:
    """Batches of `b` rows by `t` frames: dict(me, them [t, b] packed
    players, act [t + 1, b] the controllers from the one before the first
    acted, goal [t, b, DIM], stage, reset [t, b])."""

    def __init__(self, games, b, t, seed=0, mirror=True, long=0.0):
        self.games, self.b, self.t, self.mirror = games, b, t, mirror
        self.long = long
        self.rng = np.random.default_rng(seed)
        self.order, self.drawn = [], 0
        self.rows = [Row(self) for _ in range(b)]
        self.fresh = True

    def draw(self):
        if not len(self.order):
            self.order = list(self.rng.permutation(len(self.games)))
        self.drawn += 1
        return self.order.pop()

    @property
    def epoch(self):
        return self.drawn / len(self.games)

    def __next__(self):
        t, b = self.t, self.b
        P = np.dtype(pack.PLAYER)
        out = dict(me=np.empty((t, b), P), them=np.empty((t, b), P),
                   act=np.empty((t + 1, b), P),
                   goal=np.empty((t, b, goals.DIM), np.float32),
                   stage=np.empty((t, b), np.uint8),
                   reset=np.zeros((t, b), bool))
        for j, r in enumerate(self.rows):
            if r.at + t + D + 1 > r.n:
                r.load(self.fresh)
                out["reset"][0, j] = True
            a = r.at
            out["me"][:, j] = r.me[a:a + t]
            out["them"][:, j] = r.them[a:a + t]
            out["act"][:, j] = r.me[a + D:a + D + t + 1]
            out["goal"][:, j] = r.goal[a:a + t]
            out["stage"][:, j] = r.side["stage"]
            r.at += t
        self.fresh = False
        return out


def arrays(batch):
    """A batch as the network's inputs (numpy)."""
    import model
    return (model.game(batch["me"], batch["them"], batch["stage"]),
            model.controller(batch["act"]), batch["goal"], batch["reset"])


def prefetch(source, n=4, put=lambda x: x):
    """The source's batches, made ready by a thread. Each: (inputs, epoch)."""
    q, stop = queue.Queue(n), threading.Event()

    def work():
        try:
            while not stop.is_set():
                q.put((put(arrays(next(source))), source.epoch))
        except BaseException as e:
            q.put(e)

    threading.Thread(target=work, daemon=True).start()

    def it():
        while True:
            x = q.get()
            if isinstance(x, BaseException):
                raise x
            yield x
    it.stop = stop.set
    return it()
