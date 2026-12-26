"""Leaving and resetting in the window build: the match's camera asked for
with no stage loaded (a drill left before the session's first match), and the
damage shown of a fighter knocked out and then put back by a reset, which
never respawns.

    python tools/native_build.py --window
    python -u tests/native/after_knockout.py [--shots DIR]

On a virtual display, drawn by the graphics card.
"""
import argparse
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, "tools/melee_native")
from native import NativeError  # noqa: E402
import window  # noqa: E402

checks = []


def check(name, ok, detail=""):
    checks.append(bool(ok))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name,
                        "  (%s)" % detail if detail else ""))


def white(path):
    """White pixels where the first two players' damage is shown, the
    left and the right (a 640x480 picture)."""
    out = []
    for x in (60, 212):
        raw = subprocess.run(
            ["magick", path, "-crop", "105x50+%d+405" % x, "+repage",
             "-depth", "8", "rgb:-"], capture_output=True, check=True).stdout
        out.append(sum(min(raw[i:i + 3]) > 205
                       for i in range(0, len(raw), 3)))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--shots")
    args = ap.parse_args()
    shots = args.shots or tempfile.mkdtemp(prefix="melee-knockout-")
    os.makedirs(shots, exist_ok=True)

    w = window.Window(gpu=True)
    try:
        w.step(30)
        try:
            w.camera("normal")
            w.step(5)
            check("the normal camera asked for before any match", True)
        except Exception as e:
            check("the normal camera asked for before any match", False,
                  str(e).split("\n")[0])
    finally:
        w.close()

    w = window.Window(gpu=True)
    try:
        w.start("fox", "fox")
        w.step(60)

        def shown(name):
            path = os.path.join(shots, name + ".png")
            w.shot(path)
            return white(path)

        w.place(0, -20, 0, 1, percent=48)
        w.place(1, 20, 0, -1, percent=48)
        w.step(40)
        first = shown("before")
        check("both fighters' damage is shown", min(first) > 100, first)
        for name, put in (
                ("placed", lambda: w.place(0, -20, 0, 1, percent=48)),
                ("hanging on the ledge", lambda: w.ledge(0, percent=48)),
                ("knocked away", lambda: w.launch(0, -20, 40, percent=48)),
                ("on a respawn platform", lambda: w.rebirth(0, 0, 40))):
            w.place(0, -200, -120, 1, air=True, percent=60)
            for _ in range(120):
                w.step()
                if w.state()["p"][0]["state"] <= 10:
                    break
            else:
                raise NativeError("never knocked out")
            w.step(20)              # (the number has burst)
            put()
            w.step(30)
            now = shown(name.replace(" ", "-"))
            check("knocked out, then %s: its damage is shown again" % name,
                  now[0] > 40, now)
    finally:
        w.close()
    print("%d of %d checks passed" % (sum(checks), len(checks)))
    sys.exit(0 if all(checks) else 1)


if __name__ == "__main__":
    main()
