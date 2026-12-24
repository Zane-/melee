"""The Fox pilot as a script's body: a trained Fox told a goal each frame
(docs/ai/fox-pilot.md).

    body = Pilot(model, port=1, target=0)       # its own process
    opp = Opponent(think, port=1, target=0, spec=..., pilot=body)

and in the script

    {"do": "pilot", "stance": "dash_dance", "gap": [40, 60],
     "commit": "hold", "until": "approach"},
    {"do": "pilot", "commit": "go", "move": "nair"}

`model` is a run's file (best.pkl or latest.pkl). What it decides on a frame
is played 19 frames later, so its goals are given at once: a script with a
pilot reads its conditions with no reaction time added (`react` 0 unless the
script says one). It is asked about every frame whatever the script is
doing, or it would have forgotten the last seconds when its turn comes.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for d in ("melee_client", "melee_actor", "melee_native"):
    p = os.path.join(os.path.dirname(HERE), d)
    if p not in sys.path:
        sys.path.append(p)

PARTS = ("gap", "stance", "commit", "move")


class Pilot:
    def __init__(self, model, port=1, target=0, stage="final-destination",
                 strength=None, wait=1.0):
        """wait: seconds a frame may wait for the answer to the one before
        (0 in the client: the last pad is held instead)."""
        from melee_engine.human import _Model
        self.port, self.wait = port, wait
        name = "pilot:" + os.path.abspath(os.path.expanduser(model))
        if strength is not None:
            name += ":%g" % strength
        self.bot = _Model(name, port, target, stage).bot
        self.last = (0,) * 7
        self.missed = 0           # frames whose answer had not come

    def ready(self):
        """The raw pad for the next frame: what it said of the state before
        the one now. Then ask()."""
        from melee_engine.human import raw_of
        if self.bot.asked:
            a = self.bot.answer(self.wait)
            if a is None:
                self.missed += 1
            else:
                self.last = raw_of(a)
        return self.last

    def ask(self, st, goal=None):
        """`st`: the game's state now; `goal`: a dict of PARTS, or None."""
        self.bot._send(dict(frame=dict(p=st["p"][:2], pads=[None, None]),
                            goal=goal))
        self.bot.asked += 1

    def again(self):
        """A new match, or the fighters put somewhere else."""
        self.bot.again()
        self.last = (0,) * 7

    def close(self):
        self.bot.close()
