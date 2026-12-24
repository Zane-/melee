"""Where the Fox pilot's data and slippi-ai copy live (none of it in git)."""
import glob
import os
import sys

HOME = os.environ.get("FOX_PILOT", os.path.expanduser("~/melee-training"))
SLIPPI = os.environ.get("SLIPPI_AI", os.path.join(HOME, "src", "slippi-ai"))
RAW, PARSED, PACKED = (os.path.join(HOME, d) for d in
                       ("raw", "parsed", "packed"))
META = os.path.join(HOME, "meta")
# the owner's released models: read, never written
MODELS = os.path.expanduser("~/Games/Melee/slippi-ai/deployed_models")


def setup():
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (SLIPPI, os.path.join(here, "..", "melee_native"),
              os.path.dirname(here)):
        if p not in sys.path:
            sys.path.insert(0, p)


setup()
