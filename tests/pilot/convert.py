"""The converted JAX checkpoint says what the TensorFlow original says, on
slippi-ai's toy games (CPU).

    CUDA_VISIBLE_DEVICES= JAX_PLATFORMS=cpu PY tests/pilot/convert.py
"""
import glob
import importlib.util
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "tools", "melee_pilot"))
import paths                                             # noqa: E402
import numpy as np                                       # noqa: E402

spec = importlib.util.spec_from_file_location("conv", os.path.join(
    paths.SLIPPI, "scripts", "convert_tf_checkpoint_to_jax.py"))
conv = importlib.util.module_from_spec(spec)
sys.modules["conv"] = conv
spec.loader.exec_module(conv)

from pathlib import Path                                 # noqa: E402
import jax.numpy as jnp                                  # noqa: E402
import tree                                              # noqa: E402
from slippi_ai import utils                              # noqa: E402
from slippi_ai.jax import saving                         # noqa: E402


def jax_logits(path, game):
    policy = saving.load_policy_from_state(saving.load_state_from_disk(path))
    f = conv._frames(game)
    sa = f.state_action._replace(action=[f.state_action.action])
    f = f._replace(state_action=policy.network.encode(sa))
    f = utils.map_single_structure(
        lambda x: jnp.expand_dims(jnp.asarray(x), 1), f)
    out = policy.unroll(f, policy.initial_state(1))
    return [np.squeeze(np.asarray(x), 1)[::100]
            for x in tree.flatten(out.distances[0].logits)]


name = "fox_d18_imitation_v3"
games = sorted(g for g in glob.glob(os.path.join(
    paths.SLIPPI, "slippi_ai", "data", "toy_dataset", "games", "*")))[:2]
assert games
worst = 0
for g in games:
    a = tree.flatten(conv._tf_logits(Path(paths.MODELS, name), Path(g)))
    b = jax_logits(os.path.join(paths.HOME, "models", name + ".jax"), Path(g))
    worst = max([worst] + [float(np.abs(x - y).max()) for x, y in zip(a, b)])
print("%d games, largest logit difference %.5f" % (len(games), worst))
assert worst < 0.01
print("OK")
