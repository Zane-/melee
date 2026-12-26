"""What a trained model expects the player to press (melee_actor/follow.py,
melee_engine/human.py's Foresight):

    python -u tests/engine/foresight.py

- the player it is told about is another copy of the same model: told what
  that one presses, it foresees the next frame much better than holding
  does, and the twelfth too; told somebody else's pads it does not (so it
  does go on from the pads, and they are lined up with the frames);
- it says as many frames as it is asked, nothing before it has seen enough
  and after a fighter was gone, and does not answer later than waited for;
- the player (player.py) plays by it, and holds to "they hold" where no
  answer comes, counted; none of it is on unless asked for.

Needs slippi-ai and its Fox models; says so and passes without.
"""
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import NONE, check, done  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(
    __file__)), "..", "..", "tools", "melee_client"))
os.environ.update(CUDA_VISIBLE_DEVICES="", JAX_PLATFORMS="cpu")
import opponents  # noqa: E402
from native import Native  # noqa: E402
from melee_engine.human import Foresight  # noqa: E402
from melee_engine.judge import KEYS  # noqa: E402
from melee_engine.player import Later, Player, _pad  # noqa: E402

MODEL = "gm-v2"
AHEAD = 12


def apart(a, b):
    return (abs(a[1] - b[1]) + abs(a[2] - b[2])) / 127.0 + (
        a[0] & 0xF70 != b[0] & 0xF70)


def main():
    if not opponents.available() or \
            not (opponents.MODELS / MODEL).is_file():
        print("ok    (no slippi-ai with %s here: nothing tested)" % MODEL)
        return 0
    bot = opponents.Bot(MODEL, port=1, opponent=0)
    ahead = Foresight(MODEL, early=1, waits=True, frames=(AHEAD, 5))
    try:
        start = time.time()
        while bot.ready() is None and time.time() - start < 120:
            time.sleep(0.1)
        if not check("the model that plays has loaded", bot.ready(),
                     bot.error):
            return done()
        with Native() as n:
            n.start("fox", "fox", "final-destination", 7, p2_human=True)
            half = abs(n.ledge(side="right")[0])
            foreseen(n, bot, ahead)
            plays(n, bot, ahead, half)
    finally:
        ahead.close()
        bot.close()
    check("its process is gone", ahead.p.poll() is not None)
    return done()


def step(n, bot, mine, theirs):
    """A frame, the model playing port 1: what it pressed."""
    st = n.state()
    bot.ask(st["p"], [dict(zip(KEYS, mine)), dict(zip(KEYS, theirs))])
    n.pad(0, **_pad(mine))
    pad = bot.answer(5.0)
    if pad is not None:
        n.pad(1, **pad)
        theirs = tuple(n.h.pads[1][k] for k in KEYS)
    n.step()
    return theirs


def foreseen(n, bot, ahead):
    pressed, said, theirs, early = [], {}, NONE, None
    for f in range(900):
        ask = AHEAD if f == 3 or (f > 60 and f % 6 == 0) else 0
        number = ahead.see(n.state()["p"][:2], [NONE, theirs], ask)
        if ask:
            said[f] = ahead.take(number, 5.0)
        theirs = step(n, bot, NONE, theirs)
        pressed.append(theirs)
    early = said.pop(3)
    check("nothing is said before enough is seen", early == [], repr(early))
    said = {f: s for f, s in said.items() if f + AHEAD < len(pressed)}
    check("as many frames as asked", len(said) > 100 and all(
        len(s) == AHEAD for s in said.values()), "%d answers" % len(said))

    def off(k, of):
        return sum(apart(of(f)[k], pressed[f + k]) for f in said) / len(said)
    for k, most in ((0, 0.9), (AHEAD - 1, 0.9)):
        model = off(k, lambda f: said[f])
        hold = off(k, lambda f: [pressed[f - 1]] * AHEAD)
        other = off(k, lambda f: said[f - 60 if f - 60 in said else f + 60])
        check("frame %d foreseen better than by holding, and than from "
              "another moment" % (k + 1),
              model < most * hold and model < 0.8 * other,
              "off by %.2f, %.2f and %.2f" % (model, hold, other))
    ahead.see([None, None], [NONE, NONE])
    number = ahead.see(n.state()["p"][:2], [NONE, NONE], 5)
    check("nothing right after a fighter was gone",
          ahead.take(number, 5.0) == [])
    start = time.time()
    got = ahead.take(number + 1000, 0.05)
    check("an answer that does not come is not waited for longer",
          got is None and time.time() - start < 0.2)


def plays(n, bot, ahead, half):
    def run(model, without, frames):
        p = Player(n, Later(n, 12), 0, 1, react=12, ms=60, workers=4,
                   half=half, rng=random.Random(1), model=model,
                   without=without)
        theirs = NONE
        for _ in range(frames):
            theirs = step(n, bot, p.pad(n.state(), theirs), theirs)
        p.close()
        return p
    p = run(ahead, ("habits", "worlds"), 600)
    check("the player plays by what is foreseen",
          p.foreseen["used"] > 10 and len(p.decisions) > 10,
          repr((p.foreseen, len(p.decisions))))
    p = run(ahead, ("habits", "worlds", "model"), 60)
    check("it is asked nothing unless the part is on",
          sum(p.foreseen.values()) == 0)

    class Slow:
        def see(self, *_):
            return 1

        def take(self, number, wait):
            time.sleep(max(0.0, wait))
    p = run(Slow(), ("habits", "worlds"), 200)
    check("with no answer in time it plays on, and counts them",
          p.foreseen["late"] > 2 and not p.foreseen["used"] and
          len(p.decisions) > 2, repr((p.foreseen, len(p.decisions))))


if __name__ == "__main__":
    sys.exit(main())
