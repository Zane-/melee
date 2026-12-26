"""Yoshi's egg throw on the native build, headless.

    python tests/native/yoshi.py

Its numbers (how the stick aims it, the speed a held B adds, where the egg
leaves, its spin) are read through one struct and were converted from the
disc by another that calls them bytes (src/host/archive.c, "numbers a
header calls bytes"): the egg left at 7e7 units a frame, and one throw
(FREEZE, found by a search) looped for ever on the egg's angle. Checked:

- the egg leaves up and forward, held B throws it harder, the stick aims it;
- the throw that froze the game plays on;
- the whole flight, frame by frame, is the console's own code's, played in
  the simulator (tools/melee_native/compare.py; needs
  build/GALE01/main.dol, and says so where that is missing).
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path[:0] = [os.path.join(ROOT, "tools", "melee_native"),
                os.path.join(ROOT, "tests", "engine")]

import json  # noqa: E402

import compare  # noqa: E402
from common import check, checks, place, put  # noqa: E402
from native import Native, NativeError  # noqa: E402

EGG = 86   # It_Kind_Yoshi_EggThrow
NO = (0, 0, 0, 0, 0, 0, 0)
UP_B = (0x200, 0, 127, 0, 0, 0, 0)
B = 0x200
AWAY = (0, -127, 0, 0, 0, 0, 0)
# Yoshi (port 1 at 25, facing Fox at -25, both 60%) jumps away, air dodges
# at the edge's side, pulls back to the ledge and throws an egg from it.
FREEZE = [(0x400, -127, 0, 0, 0, 0, 0)] + [AWAY] * 4 + \
    [(0, -127, 0, 0, -127, 0, 0)] + [AWAY] * 3 + \
    ([(0x20, -127, 0, 0, 0, 0, 255)] + [AWAY] * 5) * 7 + \
    [(0x20, -127, 0, 0, 0, 0, 255)] + [AWAY] * 4 + [NO] * 12 + \
    [(0x200, 0, 127, 0, 0, 0, 0)] + [NO] * 90


def eggs(n):
    r = n._cmd("item list")
    return [i for i in json.loads(r[r.index("["):]) if i["kind"] == EGG]


def throw(facing, held, stick=0):
    """The egg's speed on its first frame in the air, None if it never
    flew: thrown from standing, B held `held` frames, the stick at `stick`
    after the first."""
    with Native() as n:
        n.start("fox", "yoshi")
        n.place(0, -70.0 * facing, 0.0, facing)
        n.place(1, 0.0, 0.0, facing)
        n.step(3)
        for f in range(70):
            put(n, 1, UP_B if f == 0 else
                (B if f < held else 0, stick, 0, 0, 0, 0, 0))
            n.step()
            for e in eggs(n):
                if e["state"] == 1:
                    return e["vx"], e["vy"]
    return None


def freeze():
    with Native(timeout=15) as n:
        n.start("fox", "yoshi")
        place(n, -25, 25, 60, 60)
        f = 0
        try:
            for f, p in enumerate(FREEZE):
                put(n, 1, p)
                n.step()
        except NativeError as e:
            check("the throw that froze the game plays on", False,
                  "stopped at frame %d: %s" % (f, str(e)[:80]))
            return
        check("the throw that froze the game plays on", True,
              "%d frames" % len(FREEZE))


def flights():
    """Three throws as the console's code plays them: (frame, port, pad)."""
    out = []
    for t, held, aim in ((150, 2, 0), (260, 30, 0.6), (380, 60, -1)):
        out += [(t, 0, dict(buttons=["B"], stick=(0, 1))),
                (t + 2, 0, dict(buttons=["B"], stick=(aim, 0))),
                (t + held, 0, dict(stick=(aim, 0))),
                (t + held + 14, 0, dict())]
    return out


def console():
    if not (compare.ROOT / "build/GALE01/main.dol").exists():
        print("--    against the console's code: NOT RUN, there is no "
              "build/GALE01/main.dol", flush=True)
        return
    class Args:
        p1, p2, stage, seed = "yoshi", "marth", "final-destination", 7
        frames, show = 500, 0
    compare.TOLERANCE = 1e-4   # rounding: the CPU emulator's
    seen = [0]
    differences = compare.differences

    def counted(a, b):
        seen[0] += sum(i["kind"] == EGG and i["state"] == 1
                       for i in b["items"])
        return differences(a, b)
    compare.differences = counted
    try:
        same = compare.run(Args, flights(), "      three throws")
    finally:
        compare.differences = differences
    check("three throws, frame by frame, are the console's",
          same and seen[0] > 60, "an egg in the air on %d frames" % seen[0])


def main():
    quick, held, back = throw(1, 1), throw(1, 40), throw(-1, 40)
    say = "quick %s, held %s, facing left %s" % (quick, held, back)
    check("the egg flies, up and forward",
          quick and held and 0.05 < quick[0] < 5.0 and
          1.0 < held[1] < 5.0, say)
    check("holding B throws it harder",
          quick and held and held[0] > 2 * quick[0] and
          held[1] > quick[1] + 1.0)
    check("and to the left it is the mirror image", held and back and
          abs(held[0] + back[0]) < 1e-4 and abs(held[1] - back[1]) < 1e-4)
    fwd, away = throw(1, 40, 127), throw(1, 40, -127)
    check("the stick aims it", held and fwd and away and
          fwd[0] > held[0] + 0.5 and away[0] < held[0] - 0.5,
          "forward %s, back %s" % (fwd, away))
    freeze()
    console()
    print("%d of %d checks passed" % (sum(checks), len(checks)))
    sys.exit(0 if all(checks) else 1)


if __name__ == "__main__":
    main()
