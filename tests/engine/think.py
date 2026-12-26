"""The general search as a step of a drill's script (tools/melee_engine/
behave.py, Think; docs/ai/melee-engine.md, "The general tree"):

    python -u tests/engine/think.py

- after a step of another kind it plays on, by its own choices, and does
  nothing before its reaction time has passed;
- headless the same seed plays the same pads, another seed others;
- holding the player, it throws as the drill says first, chase or none;
- a reaction longer than rollback keeps frames works too;
- it leaves no copy of the game behind.
"""
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (FD_HALF, NONE, SHIELD, check, done, drive,  # noqa: E402
                    place, restart)

from native import Native  # noqa: E402
from melee_engine import sense as S  # noqa: E402
from melee_engine.drill import Here  # noqa: E402
from melee_engine.script import Opponent, problems  # noqa: E402

REACT = 15


def below():
    """The processes started by this one, theirs too."""
    up = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                w = open("/proc/%s/stat" % d).read().rsplit(")", 1)[1]
            except OSError:
                continue
            if w.split()[0] != "Z":
                up[int(d)] = int(w.split()[1])
    found, new = set(), {os.getpid()}
    while new:
        found |= new
        new = {p for p, of in up.items() if of in new} - found
    return len(found)


def played(n, seed, frames=240):
    """Its shield held 20 frames, then the search, against one who walks
    about: (the opponent, its pads, what the player lost)."""
    n.clean()
    n.seed(7)
    place(n, -15.0, 5.0)
    opp = Opponent(Here(n), 1, 0, dict(react=REACT, script=[
        {"do": "hold", "pad": "shield", "for": 20}, {"do": "think"}]),
        seed=seed, half=FD_HALF)
    rng, pads = random.Random(3), []
    for _ in range(frames // 20 + 1):
        pads += [(0, rng.choice((-60, 0, 60)), 0, 0, 0, 0, 0)] * 20
    _, log = drive(n, opp, lambda f, st: pads[f], frames)
    return opp, [raw for _, _, raw in log], n.state()["p"][0]["percent"]


def main():
    before = below()
    check("the step is one a script may have", not problems(dict(
        react=REACT, script=[{"do": "think", "throw": "dthrow"}])) and
        problems(dict(react=REACT, script=[{"do": "think", "x": 1}])))
    with Native() as n:
        restart(n, "fox", "marth")
        idle = below()
        opp, first, hurt = played(n, 11)
        moves = [m for _, m in opp.cur.log]
        at = [f for f, _ in opp.cur.log]
        check("after a shield held it plays on, and hits", opp.doing ==
              "think" and len(moves) >= 4 and hurt > 0,
              "%d decisions, %.0f damage: %s" % (len(moves), hurt, moves))
        check("nothing decided before its reaction time",
              at and at[0] == REACT and first[:20] == [SHIELD] * 20,
              repr(at[:3]))
        opp.stop()
        opp, again, _ = played(n, 11)
        opp.stop()
        check("the same seed, the same pads", again == first)
        opp = Opponent(Here(n), 1, 0, dict(react=REACT, script=[
            {"do": "think", "react": REACT - 5}]), seed=1, half=FD_HALF)
        restart(n, "fox", "marth")
        drive(n, opp, lambda f, st: NONE, 60)
        check("its own reaction time, the script's as it was",
              opp.cur.log[:1] and opp.cur.log[0][0] == REACT - 5 and
              opp.ctx.react == REACT and problems(dict(script=[
                  {"do": "think", "react": 7.5}])), repr(opp.cur.log[:2]))
        opp.stop()
        others = []
        for seed in (12, 13):
            opp, pads, _ = played(n, seed)
            opp.stop()
            others.append(pads)
        check("other seeds, other pads", any(p != first for p in others))

        n.clean()
        n.place(0, 0.0, 0.0, -1, False, 20.0)
        n.place(1, -12.0, 0.0, 1, False, 0.0)
        opp = Opponent(Here(n), 1, 0, dict(react=REACT, script=[
            {"do": "chain_grab", "throw": "fthrow", "chase": True},
            {"do": "think", "throw": "fthrow"}]), seed=1, half=FD_HALF)
        seen = []

        def thrown(f, st):
            seen.append(st["p"][1]["state"])
            return st["p"][0]["state"] in S.THROWN
        f, _ = drive(n, opp, lambda f, st: NONE, 240, thrown, "the throw")
        check("holding the player it throws as told", f < 240 and
              seen[-1] == 219 and opp.doing == "think",
              "state %d, frame %d" % (seen[-1], f))
        opp.stop()

        # (Fox's up throw at 40% leaves nothing to chase: with no table it
        # threw another way)
        made = []
        for cpu, throw, state, at in (("fox", "uthrow", 221, 40.0),
                                      ("fox", "dthrow", 222, 120.0),
                                      ("marth", "bthrow", 220, 120.0)):
            restart(n, "fox", cpu)
            n.place(0, 0.0, 0.0, -1, False, at)
            n.place(1, -12.0, 0.0, 1, False, 0.0)
            opp = Opponent(Here(n), 1, 0, dict(react=REACT, script=[
                {"do": "chain_grab", "throw": throw, "chase": True},
                {"do": "think", "throw": throw}]), seed=1, half=FD_HALF)
            seen = []
            drive(n, opp, lambda f, st: NONE, 240, thrown, "the throw")
            made.append((seen[-1], state))
            opp.stop()
        check("told a throw it has nothing to chase after, it makes that "
              "one", all(a == b for a, b in made), repr(made))
        restart(n, "fox", "marth")

        # (the search waits for a side's first free frame, up to the
        # reaction: more frames than rollback keeps records, it stopped)
        for react in (24, 40):
            n.clean()
            n.place(0, 0.0, 0.0, -1, False, 20.0)
            n.place(1, -12.0, 0.0, 1, False, 0.0)
            opp = Opponent(Here(n), 1, 0, dict(react=react, script=[
                {"do": "chain_grab", "throw": "dthrow", "chase": True},
                {"do": "think", "throw": "dthrow"}]), seed=1, half=FD_HALF)
            # (he ends off the stage: the edgeguard's table is first)
            drive(n, opp, lambda f, st: NONE, 360)
            moves = opp.cur.log if opp.doing == "think" else []
            check("a reaction of %d frames, the player thrown: it goes on"
                  % react, len(moves) > 1, repr(moves[:4]))
            opp.stop()
        end = time.time() + 5
        while below() > idle and time.time() < end:
            time.sleep(0.05)
        check("no copy is left behind", below() <= idle,
              "%d processes, %d before" % (below(), idle))
    check("nor the game", below() <= before)
    return done()


if __name__ == "__main__":
    sys.exit(main())
