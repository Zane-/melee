"""The client opened straight at a page, a drill or a part of a drill
(client.py --open), on a virtual display with a stand-in at the keys.

    python -u tests/client/opening.py             # about a minute
    python -u tests/client/opening.py --offline   # only what needs no game
"""
import argparse
import os
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
for folder in ("tools", "tools/melee_native", "tools/melee_client"):
    sys.path.insert(0, os.path.join(ROOT, folder))

import courses  # noqa: E402
import opening  # noqa: E402

CC = "universal-crouch-cancel"
RECOVER = "fox-recovery-mixup"
checks = []


def check(name, ok, detail=""):
    checks.append(bool(ok))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name,
                        "  (%s)" % detail if detail else ""))


def refused(*args):
    try:
        opening.find(*args)
    except opening.NotFound as e:
        return str(e)
    return ""


def names():
    p = opening.find("crouch cancel", "5")
    check("a drill by its name and a part by its number, as Fox",
          (p.page, p.drill, p.part, p.character) == ("drill", CC, 4, "fox"))
    check("a part by words of its name",
          opening.find("Crouch-Cancel", "getup attack").part == 1)
    check("no part asked for: where the player left it",
          opening.find(CC).part is None)
    lost = []
    for drill, called in opening.drills("fox").items():
        for name in called:
            if name in opening.PAGES:
                continue            # ("tech" is the page of Tech skill)
            try:
                if opening.find(name).drill != drill:
                    lost.append(name)
            except opening.NotFound as e:
                lost.append(str(e))
    check("every drill opens by its id and each of its names", not lost,
          "; ".join(lost))
    check("a name for several drills says which",
          "fox-edgeguard" not in refused("waveshine up") and
          "fox-shine-grab" in refused("shine"), refused("shine")[:60])
    check("an unknown name, part, character or course is refused",
          refused("nothing like it") and refused("crouch cancel", "8") and
          refused("lab", None, "goku") and refused("defense", None, "marth")
          and refused("lab", "2"))
    check("another character's Lab opens",
          opening.find("lab", None, "Marth").character == "marth")


def game(gpu):
    import client
    import window
    from pausekeys import Chooser

    save = os.path.join(tempfile.mkdtemp(prefix="melee-client-"),
                        "client.json")
    w = None
    try:
        w = window.Window(window=(1280, 720), gpu=gpu)
        w.step(30)
        c = client.Client(w, source="keyboard", save=save,
                          out=tempfile.mkdtemp(prefix="melee-ui-"))
        w.pace(False)
        for page, screen in (
                ("main", "main"), ("characters", "chars"),
                ("course", "hub"), ("tech", "cats"), ("punish", "list"),
                ("defense", "list"), ("neutral", "list"), ("lab", "opp"),
                ("versus", "vmenu"), ("modes", "modes"),
                ("settings", "settings"), ("controls", "controls"),
                ("sound", "sub"), ("display", "sub")):
            c.open_at(opening.find(page))
            for _ in range(5):
                c.frame()
            check("--open %s" % page, c.screen == screen and
                  c.roster[c.at]["id"] == "fox", c.screen)
        c.open_at(opening.find("lab", None, "marth"))
        c.frame()
        check("the Lab as Marth", c.screen == "opp" and
              c.me["id"] == "marth", c.me["id"])

        for name, drill, part in (("crouch cancel", CC, 5),
                                  ("crouch cancel", CC, 2),
                                  ("fox-recovery-mixup", RECOVER, 2)):
            saw = dict(calls=0)

            def person(game, frame):
                saw["calls"] += 1
                if saw["calls"] > 3000:
                    raise RuntimeError("the pause menu never led out")
                if saw["calls"] == 1:
                    s = c.session
                    saw.update(part=s.d.part_index, who=s.c.fd.id,
                               drill=s.d.spec["id"],
                               tutorial=c.tutorial_now)
                if saw["calls"] > 60:
                    saw.setdefault("out", Chooser(c, "list"))(game)

            c.person = person
            c.open_at(opening.find(name, part))
            c.person = None
            for key in ("x", "Return", "Down", "s"):
                w.key(key, False)
            w.pace(False)
            for _ in range(6):
                c.frame()
            check("%s at part %d, as Fox, no tutorial first" % (name, part),
                  saw.get("part") == part - 1 and
                  saw.get("drill") == drill and saw.get("who") == "fox" and
                  saw.get("tutorial") is None, str(saw)[:120])
            check("leaving it goes to its row of the Defense list",
                  c.screen == "list" and
                  courses.PARTS[c.part] == "Defense" and
                  c.drills()[c.row[c.part]]["id"] == drill, c.screen)
        check("the tutorial is still shown the first time it is opened "
              "from the list",
              not courses.Progress(save).drill(CC).get("tutorial"))
    finally:
        if w is not None:
            w.close()
        left = window.leftovers()
        check("nothing left running", not left, str(left))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--gpu", action="store_true",
                    help="drawn by the graphics card")
    args = ap.parse_args()
    names()
    if not args.offline:
        game(args.gpu)
    print("%d of %d checks passed" % (sum(checks), len(checks)))
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
