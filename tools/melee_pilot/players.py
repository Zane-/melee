"""Who plays Fox in the acceptance tests: the pilot told a goal, or the
steered baseline.

Both: `goals` one dict a row (goals.make's arguments; {} or None: no goal),
`run(goals, record)` plays `every` frames of the table with them, both
fighters, and calls record() after each.
"""
import numpy as np

import arena
import goals as G
import measures


class Told:
    """The pilot. every: 1."""
    every = 1

    def __init__(self, table, pilot, other, seed, strength):
        n = len(table.g)
        self.t = table
        self.me = arena.Agent(pilot, n, strength=strength, seed=seed)
        self.you = arena.Agent(other, n, seed=seed + 1, strength=None)
        self.last, self.age = [None] * n, [0] * n

    def run(self, goals, record):
        g = np.zeros((len(goals), G.DIM), np.float32)
        for i, x in enumerate(goals):
            x = x or None
            self.age[i] = self.age[i] + 1 if x == self.last[i] else 0
            self.last[i] = x
            if x:
                g[i] = G.make(age=self.age[i], **x)
        r = self.me.step(*self.t.see(0), g)
        self.t.pads(1, self.you.step(*self.t.see(1)))
        self.t.pads(0, r)
        self.t.step()
        record()


class Steered:
    """An ordinary model whose future is chosen: `k` futures of it are
    played ahead in the game, AHEAD frames after the ones already decided,
    and the one that fits the goal best (measures.fit) is kept; then again
    `every` frames on. The model is delayed 18 frames and so is the
    opponent, so what happens in the frames before the next choice is the
    same in every future: the future chosen goes on exactly as it was
    played ahead. A row without a goal keeps its first future.

    `table` has `k` copies of each game (arena.Table's copies): each plays
    one future, then goes back to where they parted."""
    AHEAD = G.GO

    def __init__(self, table, model, other, seed, k=16, every=10,
                 strength=None):
        """strength: the model is a pilot, told the goal so strongly while
        its futures are made (None: an ordinary one, told nothing)."""
        assert every <= G.DELAY and len(table.g) == k * table.n
        n = self.n = table.n
        self.t, self.k, self.every = table, k, every
        self.told = strength is not None
        self.last, self.age = [None] * n, [0] * n
        self.me = arena.Agent(model, n, seed=seed, strength=strength)
        self.you = arena.Agent(other, n, seed=seed + 1, strength=None)
        self.me_k = arena.Agent(model, n * k, seed=seed + 2,
                                strength=strength)
        self.you_k = arena.Agent(other, n * k, seed=seed + 3, strength=None)

    def _see(self, port):
        return [x[:self.n] for x in self.t.see(port)]

    def _play(self, mine):
        """One real frame, every copy the same."""
        yours = self.you.step(*self._see(1))
        self.t.pads(0, np.tile(mine, self.k))
        self.t.pads(1, np.tile(yours, self.k))
        self.t.step()
        p = self.t.p.reshape(self.k, self.n, 2)
        assert (p == p[:1]).all(), "the copies of a game came apart"

    def _spread(self, agent, wide):
        import jax
        import jax.numpy as jnp
        many = lambda x: jnp.concatenate([x] * self.k)
        # a pilot's memory: the rows with the goal, then those without
        both = many if wide.strength is None else lambda x: jnp.concatenate(
            [x[:self.n]] * self.k + [x[self.n:]] * self.k)
        _, prev, hidden, fresh, queue = agent.keep()
        wide.back((wide.key, jax.tree.map(many, prev),
                   jax.tree.map(both, hidden), np.tile(fresh, self.k),
                   [np.tile(q, self.k) for q in queue]))

    def run(self, goals, record):
        import jax
        import jax.numpy as jnp
        for i, g in enumerate(goals):
            g = g or None
            self.age[i] = self.age[i] + self.every if g == self.last[i] \
                else 0
            self.last[i] = g
        if not any(goals):
            for _ in range(self.every):
                self._play(self.me.step(*self._see(0)))
                record()
            return
        at = self.t.snapshot()
        self._spread(self.me, self.me_k)
        self._spread(self.you, self.you_k)
        rec = [self.t.p.copy()]
        for f in range(G.DELAY + self.AHEAD):
            # the last DELAY frames' pads are decided already
            if f < self.AHEAD:
                g = None
                if self.told:
                    g = np.tile(np.stack([G.make(age=self.age[i] + f, **x)
                                          if x else G.blank() for i, x in
                                          enumerate(goals)]), (self.k, 1))
                a = self.me_k.step(*self.t.see(0), g)
                b = self.you_k.step(*self.t.see(1))
            else:
                a, b = (x.queue.popleft() for x in (self.me_k, self.you_k))
            self.t.pads(0, a)
            self.t.pads(1, b)
            self.t.step()
            rec.append(self.t.p.copy())
            if f + 1 == self.every:
                after = self.me_k.keep()
        self.t.restore(at)
        self.t.drop(at)
        for x in (self.me_k, self.you_k):       # refilled by _spread
            x.queue.clear()
        rec = np.stack(rec).reshape(len(rec), self.k, self.n, 2)
        fits = np.zeros((self.k, self.n))
        for i, g in enumerate(goals):
            if g:
                for k in range(self.k):
                    fits[k, i] = measures.fit(rec[G.DELAY:, k, i], g)
        rows = fits.argmax(0) * self.n + np.arange(self.n)
        first = rec[:self.every + 1, 0]
        for r in list(self.me.queue)[:self.every]:
            self._play(r)
            record()
        assert (self.t.p[:self.n] == first[-1]).all(), \
            "the game did not go as it was played ahead"
        take = lambda x: jnp.asarray(x)[rows]
        both = take if not self.told else lambda x: jnp.asarray(x)[
            np.concatenate([rows, rows + self.n * self.k])]
        self.me.back((self.me.key, jax.tree.map(take, after[1]),
                      jax.tree.map(both, after[2]), after[3][rows],
                      [q[rows] for q in after[4]]))
