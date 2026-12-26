"""The Fox pilot as the opponent of a Lab match (experimental):

    python tools/melee_client/client.py --fox-pilot marth

A trained Fox told what to do by a script (data/pilot/dash_dance.json;
docs/ai/fox-pilot.md): its distance and its dash dance chosen among its
futures, played ahead in copies of the match (tools/melee_pilot/choose.py),
everything else its own. PilotBot stands in opponents.Bot's place: the
client asks it once a frame (`play`), and no frame waits for it.
"""
import json
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from melee_engine.pilot import ModelBody, NONE, Pilot  # noqa: E402
from melee_engine.script import Opponent, problems  # noqa: E402

KEY = "fox-pilot"             # among the client's players()
NAME = "Fox pilot"
WHAT = "Experimental: holds back, goes in on an opening"
MODEL = Path("~/melee-training/share/fox_pilot_v1.pkl").expanduser()
SCRIPT = ROOT / "data" / "pilot" / "dash_dance.json"
STAGE = "final-destination"


class NotHere(Exception):
    """It cannot be played on this machine; says why."""


def read(path):
    spec = json.loads(Path(path).read_text())
    spec = {k: spec[k] for k in ("script", "loop", "react") if k in spec}
    wrong = problems(spec)
    if wrong:
        raise NotHere("%s: %s" % (path, "; ".join(wrong)))
    return spec


def leave_the_game_room(pid):
    """The model's process  kept off the first four cores, and off the
    slow ones: with its threads on every core the window missed one picture
    in four, so in one of twenty (docs/ai/fox-pilot.md)."""
    if not hasattr(os, "sched_setaffinity"):
        return
    cores = sorted(os.sched_getaffinity(0))
    try:
        a, b = Path("/sys/devices/cpu_core/cpus").read_text().split("-")
        cores = [c for c in cores if int(a) <= c <= int(b)]
    except (OSError, ValueError):
        pass                      # (all its cores are alike, or unknown)
    if len(cores) >= 8:
        os.sched_setaffinity(pid, cores[4:])


class PilotBot:
    def __init__(self, model=None, script=None, port=1, target=0,
                 look_ahead=True, processor=False, seed=None):
        """processor: the model on the processor, the graphics card left to
        the game."""
        import opponents
        model = Path(model or MODEL).expanduser()
        if not model.exists():
            raise NotHere("the Fox pilot's file is not here: %s" % model)
        if not Path(opponents.PYTHON).exists():
            raise NotHere("the Fox pilot needs slippi-ai: %s" %
                          opponents.PYTHON)
        self.model, self.port, self.target = KEY, port, target
        self.spec = read(script or SCRIPT)
        self.look_ahead = look_ahead
        self.rng = random.Random(seed)
        self.delay = 18
        keep = {k: os.environ.get(k) for k in ("JAX_PLATFORMS",
                                               "CUDA_VISIBLE_DEVICES")}
        if processor:
            os.environ.update(JAX_PLATFORMS="cpu", CUDA_VISIBLE_DEVICES="")
        try:
            self.pilot = Pilot(str(model), port, target, STAGE, 3.0,
                               choose=look_ahead, load=False)
        finally:
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        if processor:
            leave_the_game_room(self.pilot.bot.p.pid)
        self.body = self.opp = None
        self.match = self.frame = None
        self.last = NONE

    # -- as opponents.Bot -----------------------------------------------------

    def ready(self):
        return self.pilot.bot.ready()

    @property
    def error(self):
        return self.pilot.bot.error

    def close(self):
        """Out of the match; the model stays loaded for the next one."""
        self.opp = None

    def end(self):
        self.close()
        self.pilot.close()

    # -- a match --------------------------------------------------------------

    def again(self):
        """A new match, or the fighters put somewhere else."""
        self.opp = None

    def _begin(self, game):
        if self.body is None:
            self.body = ModelBody(None, self.pilot, wait=0.005, plan_wait=0,
                                  game=game if self.look_ahead else None)
        else:
            self.body.game = game if self.look_ahead else None
        self.body.reset()
        self.opp = Opponent(None, self.port, self.target, self.spec,
                            seed=self.rng.randrange(1 << 30),
                            pilot=self.body)

    def play(self, game):
        """After a frame: its pad for the next one."""
        st = game.state()
        if not (st["p"][self.port] and st["p"][self.target]):
            return
        if st["match"] != self.match:
            self.match, self.opp = st["match"], None
        if st["frame"] == self.frame:      # the game stood still (a pause)
            return
        self.frame = st["frame"]
        if self.opp is None:
            self._begin(game)
        self.last = self.opp.pad(st)
        game.raw_pad(self.port, self.last)

    def doing(self):
        """The goal it is told now, in words."""
        g = self.body.goal if self.opp is not None else None
        if not g:
            return "By itself"
        if g.get("commit") == "go":
            return "Going in: %s" % g.get("move", "").replace("_", " ")
        return "Holding back"
