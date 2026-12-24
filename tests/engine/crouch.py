"""An opponent whose attacks are to be crouched through
(tools/melee_engine/behave.py: Commit with `taken` "crouch"), and what it
remembers of the player (sense.py: {"habit": [HOW, SHARE]}).

    python -u tests/engine/crouch.py            # all of it: needs the game
    python -u tests/engine/crouch.py --offline  # only what needs no game

Offline, on made-up states and lookaheads: a held crouch is expected to
stay held, as a shield is, and a stick held a little less far down is the
same crouch; an attack counts as crouched through only if the player is
hit, stays on the floor, is hit once and is free before the opponent; the
habit is read off how each attack was met; the crouch cancel drill's last
opponent grabs more a player who crouches at every attack.

On the game: the opponent commits, crouched through every time, and the
punish the contract found lands when it is played.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import FD_HALF, NONE, SHIELD, check, done, drive  # noqa: E402
from common import place, put, restart  # noqa: E402

import melee_actor.ahead as ahead  # noqa: E402
from melee_engine import behave as B  # noqa: E402
from melee_engine import sense as S  # noqa: E402
from melee_engine.drill import CROUCH, Here  # noqa: E402
from melee_engine.script import Opponent  # noqa: E402

CONTRACT = {"answer": "dsmash,dtilt,grab,usmash,jab", "within": 14,
            "late": 2, "taken": "crouch"}


def posture():
    c = B.Commit("sh_nair")
    light = (0, 5, -62, 0, 0, 0, 0)
    check("a held crouch is expected to stay held, as a shield; a walk is not",
          c._their(CROUCH, 10) == [(240, CROUCH)] and
          c._their(SHIELD, 10) == [(240, SHIELD)] and
          c._their((0, 60, 0, 0, 0, 0, 0), 10)[-1] == (1, NONE))
    check("what is a crouch: the stick down; not a down smash, a down tilt, "
          "a diagonal run or a light press",
          B.crouching(CROUCH) and B.crouching(light) and
          not B.crouching((0, 0, 0, 0, -127, 0, 0)) and
          not B.crouching((0x100, 0, -127, 0, 0, 0, 0)) and
          not B.crouching((0, 90, -60, 0, 0, 0, 0)) and
          not B.crouching((0, 0, -30, 0, 0, 0, 0)) and
          not B.crouching(NONE))
    check("the stick moving within a crouch does not undo a decision",
          c.kept(CROUCH, light) and not c.kept(CROUCH, NONE) and
          not c.kept(NONE, CROUCH))
    t = B.Commit("sh_nair", answer="dsmash", taken="crouch")
    check("nor does crouching, where the hit is to be crouched through",
          t.kept(NONE, CROUCH) and not t.kept(NONE, SHIELD))


def row(a=60, t=39, pct=0.0, lag=0, air=0, alag=0):
    # a_state a_x a_y a_air a_pct a_lag a_box a_face, t_state t_x t_y t_air
    # t_pct t_shield t_lag gap gx, a_hitstun
    return ahead.Row("%d 0 0 0 0 %d 0 1 %d 20 0 %d %g 60 %d 999 0 0"
                     % (a, alag, t, air, pct, lag))


def through():
    def ask(rows):
        was = ahead.look
        ahead.look = lambda *a, **k: ahead.Outlook(rows, 0.0, 0.0, 0.0)
        try:
            return B.crouched_through(None, 1, 0, [NONE] * 3, CROUCH)
        finally:
            ahead.look = was
    before = [row()] * 4
    frozen = [row(t=75, pct=9, lag=3)] * 3
    lands = [row(t=42, pct=9)] * 4
    back = [row(t=40, pct=9)] * 6
    end = [row(a=14, t=40, pct=9)] * 3
    good = before + frozen + lands + back + end
    got = ask(good)
    check("crouched through: free on the frame the game puts it back in a "
          "crouch (12), the opponent not before its attack ends (17), the "
          "stick down until then",
          got is not None and got[0] == 12 and got[1] == 17 and
          got[2] == [CROUCH] * 11, str(got and got[:2]))
    bad = {
        "missed": before + [row()] * 10,
        "knocked down": before + frozen + [row(t=88, pct=9, air=1)] * 9,
        "lifted": before + frozen + [row(t=76, pct=9, air=1)] * 2 + back,
        "hit twice": before + frozen + [row(t=75, pct=15, lag=2)] + lands +
        back,
        "opponent free first": before + frozen + [row(a=14, t=42, pct=9)] *
        4 + back,
        "never free": before + frozen + [row(t=75, pct=9)] * 9,
    }
    passed = [k for k, rows in bad.items() if ask(rows) is not None]
    check("not crouched through: " + ", ".join(bad), not passed,
          ", ".join(passed))


def f(state=14, x=-20.0, pct=0.0, air=0):
    return dict(state=state, x=x, y=0.0, air=air, facing=1, percent=pct,
                shield=60.0, hitlag=0, vx=0.0, vy=0.0)


def met(posture_, after, air=0):
    """One attack against a player in state `posture_`, then `after`."""
    s = S.Sense(1, 0)
    for me, them in ((14, f(posture_, air=air)), (57, f(posture_, air=air)),
                     (57, after), (14, after), (14, after)):
        s.update(dict(p=[them, f(me, x=20.0)]))
    return s.habits


def habit():
    got = [met(40, f(75, pct=9)), met(40, f(223)), met(179, f(181)),
           met(14, f(75, pct=9)), met(26, f(75, pct=9), air=1),
           met(21, f(21))]
    check("how an attack was met: crouching (hit, then grabbed), in the "
          "shield, standing, in the air, not at all; each noted once",
          got == [["crouch"], ["crouch"], ["shield"], ["stand"], ["air"],
                  ["away"]], str(got))
    s = S.Sense(1, 0)
    s.update(dict(p=[f(), f(x=20.0)]))
    out = []
    for h in ([], ["crouch"] * 2, ["crouch"] * 3,
              ["crouch"] * 2 + ["away"] * 3, ["crouch"] * 6 + ["away"] * 6):
        s.habits = h
        out.append(s.test({"habit": ["crouch", 0.5]}))
    check("a habit: half of the last six or more, once there are three",
          out == [False, False, True, False, False], str(out))
    check("the format refuses a habit it does not know",
          not S.problems({"habit": ["crouch", 0.5]}) and
          S.problems({"habit": ["sleep", 0.5]}) and
          S.problems({"habit": ["crouch", 2]}))


def reads():
    """The drill's last part: grabs chosen, by what the player did."""
    from melee_drills import format as F
    d = F.load("universal-crouch-cancel")
    k = d["parts"][-1]["scenario"][0]
    op = d["scenarios"][k]["opponent"]

    def grabs(habits):
        """The share of grabs among what it goes in with, from the branch
        it takes; and whether a crouch it sees is always grabbed."""
        o = Opponent(None, 1, 0, op, seed=0, half=FD_HALF,
                     memory=dict(habits=habits))
        o.pad(dict(p=[f(), f(x=60.0)]))
        steps = o.steps
        while "if" in steps[0]:
            steps = steps[0]["then" if o.sense.test(steps[0]["if"])
                             else "else"]
        last = steps[-1]
        words = json.dumps
        mix = [m for m in last["else"][0]["mix"]]
        total = float(sum(m["weight"] for m in mix))
        return sum(m["weight"] for m in mix
                   if '"dash_grab' in words(m["steps"])) / total, \
            last["if"] == {"state": "squat"} and \
            all('"dash_grab' in words(x) for x in last["then"])
    (crouch, seen), (away, seen2) = grabs(["crouch"] * 4), \
        grabs(["away"] * 4)
    check("the drill's last opponent grabs a player who crouches a lot more "
          "than one who keeps away, and always a crouch it sees",
          crouch >= 0.5 and away <= 0.2 and seen and seen2,
          "%.0f%%, %.0f%%" % (crouch * 100, away * 100))


def blind():
    """An approach with a "tell" does not look at a crouch or a shield."""
    c = B.Commit("sh_nair", answer="dsmash", taken="crouch", tell=24)
    check("an approach to be read is aimed the same at a player who "
          "crouches, shields or stands, and is never given up",
          c._their(CROUCH, 4) == c._their(SHIELD, 4) == c._their(NONE, 4) and
          c._their((0, 127, 0, 0, 0, 0, 0), 4)[0] ==
          (3, (0, 127, 0, 0, 0, 0, 0)) and not c.reacts)


def tell(n):
    """Against a player who stands and one who holds a crouch: the same
    attack chosen, run in at least 24 frames before it hits."""
    same, frames, lines = 0, [], []
    restart(n, "fox", "falco")
    for seed in range(24):
        got = []
        for pad in (NONE, CROUCH):
            place(n, -22, 22, pct=10.0)
            put(n, 0, pad)
            n.step(10)
            opp = Opponent(Here(n), 1, 0, dict(react=15, script=[
                {"do": "approach", "moves": "sh_nair,sh_bair,jc_usmash,"
                 "dash_attack", "lands": "hit", "tell": 24,
                 "contract": CONTRACT, "body": "stand"}]), seed=seed,
                half=FD_HALF)
            b = []

            def until(k, st):
                if not b and opp.cur is not None:
                    b.append(opp.cur)
                return st["p"][0]["percent"] > 10.0
            k, _ = drive(n, opp, lambda i, st: pad, 200, until=until,
                         what="the hit")
            o = b[0].opp
            got.append(o.line.names if o.line else None)
            if n.state()["p"][0]["percent"] > 10.0:
                frames.append(k - 1 - o.committed)
        # (the move: the frame its run in ends on may differ by one or two,
        # a crouching body stands up first)
        same += None not in got and \
            got[0].split("+")[-1] == got[1].split("+")[-1]
        lines.append(got)
    check("the same attack is chosen for a standing and a crouching player "
          "(at least 22 of 24), and none hits sooner than 24 frames after it sets off",
          same >= 22 and frames and min(frames) >= 24,
          "%d; least %s of %d hits; %s" % (
              same, min(frames or [0]), len(frames), [
                  g for g in lines if g[0] != g[1]]))


def contract(n):
    """The opponent against a player who crouches, then plays the punish
    the contract found."""
    committed = through_ = punished = 0
    out = []
    for ch in ("fox", "falco", "sheik", "captain-falcon"):
        restart(n, "fox", ch)
        for seed in range(4):
            place(n, -20, 20, pct=10.0)
            put(n, 0, CROUCH)
            n.step(10)
            opp = Opponent(Here(n), 1, 0, dict(react=15, script=[
                {"do": "approach", "moves": "ftilt,dtilt,fsmash,run_attack,"
                 "sh_nair,sh_fair,sh_bair", "lands": "hit",
                 "contract": CONTRACT}]), seed=seed, half=FD_HALF)
            b, down = [], []

            def standin(k, st):
                a = b[0].answer if b and b[0].answer else None
                if a is None:
                    return CROUCH
                i = b[0].opp.frame - a[0]
                return a[1][i] if 0 <= i < len(a[1]) else NONE

            def until(k, st):
                if not b and opp.cur is not None:
                    b.append(opp.cur)
                me, op = st["p"][0], st["p"][1]
                down.append(me["state"] in B.KNOCKED_DOWN)
                return op["percent"] > 0 or op["state"] in S.CAPTURED
            drive(n, opp, standin, 420, until=until, what="the punish")
            st = n.state()["p"]
            line = b[0].opp.line if b else None
            hit = st[0]["percent"] > 10.0 and not any(down)
            won = st[1]["percent"] > 0 or st[1]["state"] in S.CAPTURED
            committed += line is not None
            through_ += hit
            punished += hit and won
            out.append("%s/%d %s%s" % (ch, seed, line.names if line else "-",
                                       "" if hit and won else " NOT"))
    check("the opponent commits to attacks a crouch holds through, and the "
          "punish it was promised lands (16 of 16)",
          committed == through_ == punished == 16, "; ".join(out))


def main():
    for test in (posture, through, habit, reads, blind):
        test()
    if "--offline" not in sys.argv:
        from native import Native
        with Native() as n:
            restart(n, "fox", "fox")
            contract(n)
            tell(n)
    return done()


if __name__ == "__main__":
    sys.exit(main())
