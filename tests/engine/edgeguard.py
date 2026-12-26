"""Guarding the ledge with the player's ways back known beforehand
(tools/melee_engine/edgeguard.py, the `edgeguard` step, and the general
player's use of it), on the headless game.

    python -u tests/engine/edgeguard.py

- a player knocked off the stage has ways back, each played ahead in the
  game; played for real, each goes where the table says it goes;
- a table changes nothing in the game it is made from;
- no answer begins before its way could be seen: until then the pads are
  the wait's;
- every answer called sure or late hits (or takes the stock) when it is
  played frame by frame against its way;
- none is due after the player can act again; one called sure hits nearly
  every route home that looked the same when the way was seen, played for
  real, and only a way they have chosen for good by then has any;
- the ledge held is an answer to a way that only reaches the ledge;
- a line with no way back onto the stage for the guard is no answer
  (`safe`);
- the ledge is taken from the stage by a recipe played ahead: the guard
  hangs from it on the frame it says;
- a player thrown into the floor on the stage is not guarded against;
- recoveries played out: the guard takes stocks, and loses none;
- the same seed plays the same;
- the way a player came back by is remembered;
- the player's `without` "edgeguard" plays without it, `think` with
  `tables` false too, and the hybrid gets it with the player;
- a script's `edgeguard` step is over at once against a player who is not
  off the stage, and the format takes it with no parameter.
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import NONE, check, done, put, restart  # noqa: E402

from native import Native  # noqa: E402
from melee_engine import behave as B  # noqa: E402
from melee_engine import edgeguard as EG  # noqa: E402
from melee_engine import recover as RC  # noqa: E402
from melee_engine import recoveries as RV  # noqa: E402
from melee_engine import sense as S  # noqa: E402
from melee_engine.drill import Here  # noqa: E402
from melee_engine.script import Opponent  # noqa: E402

REACT = 15


def launched(n, i, rec):
    """The player (port 1) knocked off the stage, a start with a way back;
    the edge's x."""
    half = abs(n.ledge()[0])
    kinds = list(RV.table(scenario=rec)[0])
    side, kind = (1, -1)[i % 2], kinds[i % len(kinds)]
    for tryn in range(20):
        seed = 1000 * i + tryn + 1
        good, _, dr = RV.feasible(n, kind, side, seed, budget=32,
                                  scenario=rec)
        if good and dr["out"] >= RV.OUT_MIN:
            break
    n.clean()
    n.seed(seed)
    RV.launch(n, random.Random(seed), kind, side, half, scenario=rec)
    put(n, 0, NONE)
    put(n, 1, NONE)
    n.step()
    return half, seed


def ticks(n, mine, theirs, frames):
    """Both sides' pads played; the states, one a frame."""
    out = []
    for f in range(frames):
        put(n, 0, mine[f] if f < len(mine) else NONE)
        put(n, 1, theirs[f] if f < len(theirs) else NONE)
        n.step()
        out.append(n.state())
    return out


def play(n, rec, i, script, frames=700):
    """One recovery (recover.Pilot, port 1) against a script (port 0):
    (how it ended, the guard's pads, the opponent)."""
    half, seed = launched(n, i, rec)
    opp = Opponent(Here(n), 0, 1, dict(react=REACT, script=script),
                   seed=seed, half=half, char=rec)
    pilot = RC.Pilot(Here(n), 1, 0, rng=random.Random(seed + 7),
                     react=REACT, half=half, memory={}, char=rec)
    pads, end = [], "timeout"
    for f in range(frames):
        st = n.state()
        a, b = st["p"][0], st["p"][1]
        if a is None or a["state"] < 12:
            end = "guard dead"
            break
        if b is None or b["state"] < 12:
            end = "player dead"
            break
        theirs = pilot.pad(st, pads[-1] if pads else NONE)
        if pilot.done and pilot.ended == "stage":
            end = "back"
            opp.pad(st, theirs)   # (the guard sees it too)
            break
        mine = opp.pad(st, theirs)
        pads.append(tuple(mine))
        put(n, 0, mine)
        put(n, 1, theirs)
        n.step()
    opp.stop()
    pilot.stop()
    return end, pads, opp


def tables(n):
    """Tables from three starts, everything they say played for real."""
    apart, leaks, answers, missed, held, takes, wrong = 0, 0, 0, [], 0, 0, []
    same, counted, off = True, 0, []
    tardy, sure, early, loose = 0, 0, 0, 0
    for i in range(3):
        half, _ = launched(n, i, "fox")
        was = n.state()
        tab = EG.table(n, 0, 1, REACT, half, rng=random.Random(i),
                       workers=6)
        same = same and n.state()["p"] == was["p"]
        snap = n.snapshot()
        for w in tab["options"]:
            counted += 1
            n.restore(snap)
            pads = RC.frames(w["segs"])
            got = ticks(n, [], pads, min(w["at"], 60) - 2)
            far = max(abs(g["p"][1]["x"] - p[0]) + abs(g["p"][1]["y"] - p[1])
                      for g, p in zip(got, w["path"]))
            if far > 1.0:
                off.append("%s %.1f" % (w["name"], far))
        for s in tab["stances"]:
            if s["hang"]:
                n.restore(snap)
                got = ticks(n, s["pads"], [], s["hang"] + 2)
                takes += 1
                if got[-1]["p"][0]["state"] not in S.LEDGE:
                    wrong.append(s["name"])
            if s["read"]:
                continue
            for w in tab["options"]:
                c = s["covers"][w["name"]]
                if not c["kind"]:
                    continue
                see = tab["see"][w["name"]]
                leaks += see < w["show"] + REACT
                wait = (list(s["pads"]) + [NONE] * see)
                mine = wait if c.get("held") else wait[:see] + c["pads"]
                n.restore(snap)
                pct = n.state()["p"][1]["percent"]
                if not c.get("held"):
                    tardy += c["at"] > w["free"]
                    if c["kind"] == "sure":
                        sure += 1
                        early += (w["commit"] or 0) > see - REACT
                        part = 0.0
                        for share, segs, free in w["like"]:
                            n.restore(snap)
                            got = ticks(n, mine, RC.frames(segs), free)
                            part += share * any(
                                g["p"][1] and (g["p"][1]["percent"] > pct or
                                               g["p"][1]["state"] in
                                               S.CAPTURED) for g in got)
                        loose += part < EG.SAFE - 0.01
                        n.restore(snap)
                got = ticks(n, mine, RC.frames(w["segs"]),
                            c["at"] + (12 if not c.get("held") else 40))
                last = got[-1]["p"][1]
                answers += 1
                held += bool(c.get("held"))
                if not (last is None or last["state"] <= 13 or
                        last["percent"] > pct or
                        last["state"] in S.CAPTURED or
                        last["state"] in S.THROWN):
                    missed.append("%s: %s to %s" % (s["name"], c["line"],
                                                    w["name"]))
    check("a table leaves the game as it was", same)
    check("the ways back go where the table says", counted >= 9 and not off,
          "%d ways %s" % (counted, off[:3]))
    check("the ledge is taken on the frame said", takes >= 2 and not wrong,
          "%d recipes %s" % (takes, wrong[:3]))
    check("no answer begins before its way can be seen", leaks == 0)
    check("every answer hits, played frame by frame",
          answers >= 20 and not missed,
          "%d answers, %d missed %s" % (answers, len(missed), missed[:3]))
    check("none is due after the player can act again", tardy == 0,
          "%d" % tardy)
    check("a sure one hits what else looked the same when it was seen",
          sure >= 5 and loose == 0 and early == 0,
          "%d sure; %d do not, %d before they had chosen" % (
              sure, loose, early))
    check("holding the ledge is one of them", held >= 1, "%d" % held)


def safety(n):
    half = abs(n.ledge()[0])
    n.clean()
    n.place(0, half - 10, 0, 1, False, 0.0)
    n.place(1, half + 60, 20, -1, True, 0.0)
    n.step(2)
    rng = random.Random(1)
    check("standing still on the stage is safe",
          EG.safe(n, 0, 1, [NONE] * 20, [], rng, half))
    walk = [(0, 127, 0, 0, 0, 0, 0)] * 40
    down = walk + [(0, 0, -127, 0, 0, 0, 0)] * 70
    check("a run off the edge and a fast fall to the bottom is not",
          not EG.safe(n, 0, 1, down, [], rng, half))


def on_stage(n):
    """Thrown into the floor in the middle of the stage: a fighter dips
    under its level there, and is not off it."""
    restart(n, "fox", "marth")
    n.place(0, 0, 0, -1, False, 20.0)
    n.place(1, -12, 0, 1, False, 0.0)
    opp = Opponent(Here(n), 1, 0, dict(react=24, script=[
        {"do": "chain_grab", "throw": "dthrow", "chase": True},
        {"do": "think"}]), seed=1, half=abs(n.ledge()[0]))
    low, guards = 0.0, 0
    for _ in range(120):
        st = n.state()
        low = min(low, st["p"][0]["y"])
        put(n, 1, opp.pad(st, NONE))
        n.step()
        if opp.doing == "think":
            guards = len(opp.cur.controller.guards)
    opp.stop()
    check("a player thrown into the floor is not off the stage",
          low < -5.0 and guards == 0, "lowest %.1f, %d" % (low, guards))
    restart(n, "marth", "fox")


def played(n):
    ends, opps = [], []
    for i in range(20):
        end, pads, opp = play(n, "fox", i, [{"do": "think"}])
        ends.append(end)
        opps.append((pads, opp))
    check("it takes stocks and loses none of its own",
          ends.count("player dead") >= 4 and "guard dead" not in ends,
          ", ".join(ends))
    _, again, _ = play(n, "fox", 0, [{"do": "think"}])
    check("the same seed plays the same", again == opps[0][0],
          "%d frames" % len(again))
    guards = [g for _, o in opps for g in o.cur.controller.guards]
    ended = [g.ended for g in guards]
    check("its guards say how they ended",
          all(e in ("back", "off", "hit", "gone", None) for e in ended) and
          len(guards) >= 10, str(ended))
    kept = [g.memory.get("edgeguard") for g in guards
            if g.ended in ("back", "gone") and g.way is not None]
    check("the way a player came back by is remembered",
          kept and all(kept), str(kept[:1]))
    _, _, bare = play(n, "fox", 0, [{"do": "think", "tables": False}], 90)
    check("`tables` false guards without it",
          not bare.cur.controller.guards)
    end, _, opp = play(n, "fox", 1, [{"do": "edgeguard"}], 700)
    check("a script's step guards by itself", end in ("player dead", "back")
          or opp.over, end)


def step(n):
    restart(n, "marth", "fox")
    n.place(0, 0, 0, 1, False, 0.0)
    n.place(1, 30, 0, -1, False, 0.0)
    n.step(3)
    half = abs(n.ledge()[0])
    opp = Opponent(Here(n), 0, 1, dict(react=REACT,
                                       script=[{"do": "edgeguard"}]),
                   seed=1, half=half, char="fox")
    for _ in range(3):
        put(n, 0, opp.pad(n.state(), NONE))
        n.step()
    check("a player who is on the stage: the step is over at once",
          opp.over)
    ok = "edgeguard" in B.BEHAVIOURS and "edgeguard" not in B.NOT_BUILT \
        and B.PARAMS["edgeguard"] == {}
    check("the format knows the step, with no parameter", ok)


def main():
    with Native() as n:
        n.start("marth", "fox", "final-destination", 1)
        tables(n)
        safety(n)
        on_stage(n)
        played(n)
        step(n)
    done()


if __name__ == "__main__":
    main()
