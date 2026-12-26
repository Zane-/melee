"""The pilot: slippi-ai's Fox network with a goal.

The network and controller head are slippi-ai's own (3 LSTM layers, hidden
512, delay 18: fox_d18_imitation_v3's configuration, so a run can go on
from it). A goal (goals.py) goes through a small encoder and is added in two
places, each through a layer that begins at zero: to the embedded input, and
to the network's output, which the controller head reads. With those at zero
the pilot is the network it began as.

Guidance (`sample`): the network runs twice, with the goal and without, and
every part of the controller is drawn from

    no goal + strength * (goal - no goal)

strength 1 is the goal's own prediction, above 1 leans further toward it.
"""
import os
import pickle
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402,F401
import jax                                               # noqa: E402
import jax.numpy as jnp                                  # noqa: E402
import numpy as np                                       # noqa: E402
from flax import nnx                                     # noqa: E402
from slippi_ai import types                              # noqa: E402
from slippi_ai.jax import jax_utils, saving              # noqa: E402

import goals                                             # noqa: E402

BASE = os.path.join(paths.HOME, "models", "fox_d18_imitation_v3.jax")
WIDTH = 128


def where(state, g):
    """What a distance asked for means here: how far too near and too far,
    each also by side (the opponent's: + right), and that side. Zeros where
    no distance is asked for."""
    dx = state.p1.x - state.p0.x
    d, side = jnp.abs(dx) / goals.SCALE, jnp.where(dx >= 0, 1.0, -1.0)
    near = jnp.maximum(0, g[..., goals.GAP + 1] - d)
    far = jnp.maximum(0, d - g[..., goals.GAP + 2])
    return jnp.stack([near, far, near * side, far * side, side],
                     -1) * g[..., goals.GAP:goals.GAP + 1]


class Goal(nnx.Module):
    def __init__(self, rngs, inputs, outputs, age_cap=3.0):
        self.age_cap = age_cap      # seconds of a goal's age it is told
        self.a = nnx.Linear(goals.DIM + 5, WIDTH, rngs=rngs)
        self.b = nnx.Linear(WIDTH, WIDTH, rngs=rngs)
        zero = nnx.initializers.zeros_init()
        self.to_input = nnx.Linear(WIDTH, inputs, use_bias=False,
                                   kernel_init=zero, rngs=rngs)
        self.to_head = nnx.Linear(WIDTH, outputs, use_bias=False,
                                  kernel_init=zero, rngs=rngs)

    def __call__(self, g, state):
        g = g.at[..., goals.AGE].min(self.age_cap)
        # a blank goal adds nothing at all: the network alone
        on = jnp.any(g != 0, axis=-1, keepdims=True)
        x = nnx.gelu(self.b(nnx.gelu(self.a(
            jnp.concatenate([g, where(state, g)], -1))))) * on
        return self.to_input(x), self.to_head(x)


class Pilot(nnx.Module):
    def __init__(self, config, seed=0, age_cap=3.0):
        self.policy = saving.policy_from_config_dict(dict(config, seed=seed))
        net = self.policy.network
        self.goal = Goal(nnx.Rngs(seed + 1), net._embed_module.output_size,
                         net.output_size, age_cap)

    def initial_state(self, n):
        return self.policy.initial_state(n)

    def losses(self, state, actions, goal, reset, hidden):
        """All [T, B] (time first). state, goal: frames 0..T-1; actions:
        T + 1 encoded controllers, the first the one before. -> (loss per
        frame [T, B], network state after)."""
        prev = jax.tree.map(lambda x: x[:-1], actions)
        nxt = jax.tree.map(lambda x: x[1:], actions)
        x, y = self._embed(state, prev, goal)
        out, hidden = self.policy.network._network.unroll(x, reset, hidden)
        d = self.policy.controller_head.distance_outputs(
            out + y, [prev], [nxt])[0]
        return sum(jax.tree.leaves(d.distance)), hidden

    def _embed(self, state, prev, goal):
        name = jnp.full(state.stage.shape, NAME, jnp.int32)
        x = self.policy.network._embed(types.StateAction(
            state=state, action=[prev], name=name, rating=()))
        a, b = self.goal(goal, state)
        return x + a, b

    def sample(self, key, state, prev, goal, strength, reset, hidden):
        """One frame, batch B. `hidden`: a state for 2B rows (with the goal,
        then without). strength None: no goal and none of that, B rows
        once. -> (controller, hidden)."""
        if strength is None:
            x, y = self._embed(state, prev, goal * 0)
            out, hidden = self.policy.network._network.step_with_reset(
                x, reset, hidden)
            return self._head(key, out, prev, None), hidden
        two = lambda x: jnp.concatenate([x, x])
        s, p = jax.tree.map(two, state), jax.tree.map(two, prev)
        g = jnp.concatenate([goal, jnp.zeros_like(goal)])
        x, y = self._embed(s, p, g)
        net = self.policy.network._network
        out, hidden = net.step_with_reset(x, two(reset), hidden)
        return self._head(key, out + y, p, strength), hidden

    def _head(self, key, out, prev, strength):
        """The controller head's own sampling (ResidualAutoRegressive), each
        part drawn once for both rows."""
        head = self.policy.controller_head
        res = head.to_residual(out)
        n = out.shape[0] // (1 if strength is None else 2)
        got = []
        for block, q in zip(head.res_blocks,
                            head.embed_controller.flatten(prev)):
            e = block.embedder
            logits = block._encoder(jnp.concatenate([res, e(q)], -1))
            key, k = jax.random.split(key)
            if strength is None:
                v = both = e.sample(k, logits)
            else:
                w = strength.reshape((n,) + (1,) * (logits.ndim - 1))
                v = e.sample(k, logits[n:] + w * (logits[:n] - logits[n:]))
                both = jnp.concatenate([v, v])
            got.append(v)
            res = res + block.decoder(e(both))
        return head.embed_controller.unflatten(iter(got))


NAME = 4             # the name map's "", no name: most of the data set's


def config():
    return pickle.load(open(BASE, "rb"))["config"]


def build(start="scratch", seed=0, age_cap=3.0):
    """start: "scratch", "v3" (fox_d18_imitation_v3's weights), or a run's
    file."""
    p = Pilot(config(), seed, age_cap)
    if start.endswith(".pkl"):
        nnx.update(p, jax.tree.map(jnp.asarray, pickle.load(
            open(start, "rb"))["params"]))
    if start == "v3":
        st = saving.load_state_from_disk(BASE)
        params = st["state"]["policy"]
        saving.upgrade_policy(params)
        jax_utils.set_module_state(p.policy,
                                   jax.tree.map(jnp.asarray, params))
    return p


def load(what, age_cap=None):
    """A pilot to play: "v3" or another converted slippi-ai checkpoint's
    name in models/ (no goals: its own play), or a run's file (best.pkl,
    latest.pkl). age_cap: instead of the file's own."""
    if what.endswith(".pkl"):
        z = pickle.load(open(what, "rb"))
        p = build(age_cap=z.get("age_cap", 3.0) if age_cap is None
                  else age_cap)
        nnx.update(p, jax.tree.map(jnp.asarray, z["params"]))
        return p
    path = BASE if what == "v3" else os.path.join(
        paths.HOME, "models", what + ".jax")
    st = saving.load_state_from_disk(path)
    p = Pilot(st["config"])
    params = st["state"]["policy"]
    saving.upgrade_policy(params)
    jax_utils.set_module_state(p.policy, jax.tree.map(jnp.asarray, params))
    return p


def count(p):
    return sum(np.size(x) for x in jax.tree.leaves(nnx.state(p, nnx.Param)))


# ---- packed frames to the network's inputs ----------------------------------

STICK = types.Stick
BUTTON_BITS = {b: i for i, b in enumerate(types.Buttons._fields)}


def controller(f):
    """A packed player's controller, as the network's encoded action."""
    return types.Controller(
        main_stick=STICK(f["lx"], f["ly"]), c_stick=STICK(f["cx"], f["cy"]),
        shoulder=f["shoulder"],
        buttons=types.Buttons(**{b: (f["buttons"] >> i) & 1 > 0
                                 for b, i in BUTTON_BITS.items()}))


def player(f):
    """The fields the network reads. `invulnerable` is never told: the data
    set's replays (Slippi 2.0) do not have it."""
    return types.Player(
        percent=f["percent"], facing=f["bits"] & 1 > 0, x=f["x"], y=f["y"],
        action=np.minimum(f["action"], 0x18E) if isinstance(
            f["action"], np.ndarray) else jnp.minimum(f["action"], 0x18E),
        invulnerable=f["bits"] < 0, character=f["char"],
        jumps_left=f["jumps"], shield_strength=f["shield"].astype(np.float32),
        on_ground=f["bits"] & 2 > 0, controller=(), nana=())


def game(me, them, stage):
    return types.Game(p0=player(me), p1=player(them), stage=stage,
                      randall=(), fod_platforms=(), items=())
