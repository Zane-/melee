"""A drill's list of scenarios turning by itself (tools/melee_course/
engine.py: Session._pick, _next, change_scenario), on the headless game.

    python -u tests/engine/deck.py

A drill that keeps its opponent (`"keep": "opponent"`: fox-uthrow-uair,
the owner, 2026-11-28, "it should switch scenarios on the same character
after success instead of needing the player to manually do it"; and
fox-kill-confirm, 2026-11-29), played as a person would: each scenario's
demonstration is recorded pad by pad, and a counted try is given those
pads again (a success), or only the throw's (a miss). The same checks on
both drills, the scenarios' names read from each drill's file:

- after a success the next try is another scenario of the same opponent;
  over a few successes every one the part has of it, and never another
  opponent;
- after a miss, the same scenario again;
- D-pad left and right (change_scenario) turn to another opponent, each of
  the part's in turn, and the list goes on turning by itself among that
  one's: it is not left "by hand";
- a part with one scenario an opponent stays on it;
- another part (chosen from the tutorial's cards, with a miss before it:
  the place the scenario had in the old list is another scenario in the
  new one, or past its end) keeps the opponent;
- a drill that does not keep its opponent (fox-wavedash-back-punish,
  every try) turns among all of its part's, as before.
"""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import check, done  # noqa: E402

from melee_course import engine  # noqa: E402
from melee_drills import format as F  # noqa: E402
from melee_drills.drill import JsonDrill  # noqa: E402

PAD = ("buttons", "lx", "ly", "cx", "cy", "lt", "rt")
THROW_ONLY = 24         # frames of a recording that are the grab and throw


class Played:
    """The scenario a try was played in: its name, its opponent."""

    def __init__(self, name, cpu):
        self.name, self.cpu = name, cpu


def record(s, at):
    """The demonstration of the part's scenario `at` (its place in the
    list): the player's pad on each frame of it, and its result."""
    pads = {}

    def each(game, frame):
        if s.demo_pass == 2:
            p = game.h.pads[s.person]
            pads[frame] = {k: p.get(k, 0) for k in PAD}
    r = s.run(demo=True, scenario=at, each_frame=each)
    return pads, r


def play(s, recs, upto=None):
    """One counted try, played with the pads recorded for the scenario the
    session turns to (`upto`: only its first frames, the grab and the
    throw: a miss). The pad seen on a frame of the recording is the one
    its last frame was given."""
    def each(game, frame):
        pads = recs[s.d.deck[s.scenario].data]
        p = pads.get(frame + 1) if upto is None or frame < upto else None
        p = p or dict.fromkeys(PAD, 0)
        s.player_pad = dict(p)
        s._set_pad(s.person, s.player_pad)
    r = s.run(each_frame=each, demo=False)
    # (the scenario as the try named it: a verdict that completes a part
    # turns the list to the next part's)
    return r, Played(r.get("scenario"), s.kept)


def recordings(game, spec, part):
    drill = JsonDrill(copy.deepcopy(spec))
    s = engine.Session(drill, game, character="fox", live=False, seed=1,
                       dpad=False)
    drill.set_part(part)
    out, bad = {}, []
    for at, e in enumerate(drill.deck):
        s.scenario = at
        drill.scenario_at = e.data
        pads, r = record(s, at)
        out[e.data] = pads
        if not r.get("success"):
            bad.append(e.name)
    return out, bad


def named(spec, part, cpu):
    """The names of `cpu`'s scenarios in the part's list, in its order."""
    return [spec["scenarios"][i]["name"]
            for i in spec["parts"][part]["scenario"]
            if spec["scenarios"][i]["opponent"]["character"] == cpu]


def keeps(game, did):
    spec = F.load(did)
    print("   %s" % did, flush=True)
    check("%s keeps its opponent and turns after a success" % did,
          spec.get("keep") == "opponent" and spec.get("switch") == "success")
    # (recorded before the session below is made: another session on the
    # same game swaps its opponents under it)
    recs, bad = recordings(game, spec, 2)
    check("every scenario's demonstration is a success (what the tries "
          "below are played with)", not bad, ", ".join(bad))
    drill = JsonDrill(copy.deepcopy(spec))
    s = engine.Session(drill, game, character="fox", live=False, seed=7,
                       dpad=False)
    drill.set_part(2)                   # Any DI: Marth's three and others
    names = [e.name for e in drill.deck]
    r, first = play(s, recs)
    check("a counted try played with the recording is a success",
          r.get("success") is True, str(r.get("words")))
    # D-pad right until Marth (three scenarios here): each opponent once
    seen = [first.cpu]
    for _ in range(len(names)):
        if s.kept == "marth":
            break
        s.change_scenario(1)
        seen.append(s.kept)
    check("D-pad right turns to another opponent, each in turn",
          s.kept == "marth" and
          len(seen) == len(set(seen)) and
          s.common[engine.OPT_SWITCH] == engine.SWITCH_ON_SUCCESS,
          " > ".join(seen))
    r, e = play(s, recs)
    marth = named(spec, 2, "marth")
    check("the try after it is that opponent's first scenario of the part",
          e.name == marth[0] and r.get("success") is True, e.name)
    got = [e.name]
    for _ in range(6):
        r, e = play(s, recs)
        got.append(e.name)
    check("after each success another scenario of the same opponent: all "
          "of its %d, never the same twice running, no other opponent" %
          len(marth),
          set(got) == set(marth) and
          all(a != b for a, b in zip(got, got[1:])), " > ".join(got))
    r, e = play(s, recs, upto=THROW_ONLY)
    check("a throw and nothing after it is a miss", r.get("success") is
          False, str(r.get("words")))
    missed = e.name
    r, e2 = play(s, recs, upto=THROW_ONLY)
    r, e3 = play(s, recs)
    check("after a miss the same scenario again", missed == e2.name ==
          e3.name, "%s > %s > %s" % (missed, e2.name, e3.name))
    r, e4 = play(s, recs)
    check("and after the success another of the same opponent",
          e4.name != e3.name and e4.cpu == "marth", e4.name)
    s.change_scenario(-1)
    back = s.kept
    r, e = play(s, recs)
    check("D-pad left turns the other way", back == seen[-2] == e.cpu
          if len(seen) > 1 else back != "marth", back)
    # another part, chosen after a miss: the opponent is kept
    s.change_scenario(1)
    r, e = play(s, recs, upto=THROW_ONLY)
    drill.set_part(1)                   # Follow the DI: two an opponent
    r, e = play(s, recs)
    first = e.name
    two = named(spec, 1, "marth")
    check("another part's list, chosen after a miss, keeps the opponent",
          e.cpu == "marth" and r.get("success") is True and first in two,
          first)
    r, e = play(s, recs)
    check("and turns between its two there",
          len(two) == 2 and {first, e.name} == set(two),
          "%s > %s" % (first, e.name))
    drill.set_part(0)                   # Straight up: one an opponent
    got = []
    for _ in range(2):
        r, e = play(s, recs)
        got.append((e.name, r.get("success")))
    one = named(spec, 0, "marth")
    check("a part with one scenario an opponent stays on it",
          len(one) == 1 and got == [(one[0], True)] * 2, str(got))
    s.change_scenario(1)
    r, e = play(s, recs)
    check("until D-pad right: the next opponent", e.cpu == "sheik" and
          r.get("success") is True, e.name)
    check("three successes in a row: the part is done, on to the next",
          spec["parts"][0]["streak"] == 3 and r.get("part_passed") and
          r.get("next_part") == spec["parts"][1]["name"],
          "%s, %s" % (r.get("part_passed"), r.get("next_part")))
    r, e = play(s, recs)
    check("and the next part begins with the opponent kept",
          e.name in named(spec, 1, "sheik") and r.get("success") is True,
          e.name)


def turns(game, did="fox-wavedash-back-punish", part=0):
    spec = F.load(did)
    drill = JsonDrill(copy.deepcopy(spec))
    s = engine.Session(drill, game, character="fox", live=False, seed=7,
                       dpad=False)
    drill.set_part(part)
    who = []
    for _ in range(8):
        # (nothing pressed: hit, or not counted; a drill that turns every
        # try turns either way)
        s.run(each_frame=None, demo=False)
        who.append(s.kept)
    check("a drill that does not keep its opponent turns among all of its "
          "part's (%s, every try)" % did,
          spec.get("keep") is None and spec.get("switch") == "every" and
          len(set(who)) >= 3, " ".join(who))
    s.change_scenario(1)
    check("and its D-pad leaves the list by hand, as before",
          s.common[engine.OPT_SWITCH] == engine.SWITCH_MANUAL)


def main():
    from native import Native
    with Native() as game:
        for did in ("fox-uthrow-uair", "fox-kill-confirm"):
            keeps(game, did)
        turns(game)
    return done()


if __name__ == "__main__":
    sys.exit(main())
