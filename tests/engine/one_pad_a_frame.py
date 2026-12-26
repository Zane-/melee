"""A drill's scripted opponent is asked for one pad a frame. A try is judged
before its last frame is played, and the game that plays on after it
(Session.settle) begins on that same frame: asked again there, a script was a
frame ahead of the game.

    python tools/native_build.py
    python -u tests/engine/one_pad_a_frame.py [DRILL] [--tries N]
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
for d in ("tools", "tools/melee_native", "tools/melee_drills"):
    sys.path.insert(0, os.path.join(ROOT, d))
import format as F  # noqa: E402
from drill import JsonDrill  # noqa: E402
from melee_course import engine  # noqa: E402
from melee_engine import script  # noqa: E402
from native import Native  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("drill", nargs="?", default="fox-whiff-punish")
    ap.add_argument("--tries", type=int, default=6)
    args = ap.parse_args()
    asked, real = [], script.Opponent.pad

    def pad(self, st, their=None):
        asked.append((id(self), st["frame"]))
        return real(self, st, their)

    script.Opponent.pad = pad
    twice = gaps = 0
    played = []
    with Native() as n:
        s = engine.Session(JsonDrill(F.load(args.drill)), n,
                           character="fox", live=False, seed=1, dpad=False)
        for k in range(args.tries):
            asked.clear()
            s.run(run=k, demo=False)
            judged = len(asked)
            s.settle(lambda game, frame: None)
            for (a, f), (b, g) in zip(asked, asked[1:]):
                twice += a == b and f == g
                gaps += a == b and g - f > 1
            played.append((judged, len(asked) - judged))
    script.Opponent.pad = real
    ok = twice == 0 and all(a > 0 and b > 0 for a, b in played)
    print("%s  asked once a frame, in a try and after it: %d times twice, "
          "%d frames passed over; frames (the try, after it) %s" % (
              "ok  " if ok else "FAIL", twice, gaps, played))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
