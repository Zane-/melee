"""Fox's openers, one flowchart per matchup: the percent from which landing
each of his neutral moves starts a punish. Laid out as Frogchip's Fox vs Fox
chart ("Move Choice - How to Punish like Top Players").

    python tools/melee_data/knockdowns.py                 the field
    python tools/melee_data/knockdowns.py marth sheik     some opponents
    python tools/melee_data/knockdowns.py --out FILE      to a file

Drill, shine and grab open the opponent up at any percent. The rest do once
they knock down (tumble: knockback of 80 or more). Percents are the damage
before the hit: a fresh, clean hit on a standing opponent, no DI. They were
measured in the native headless game for every opponent in FIELD and are the
same.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import calc  # noqa: E402
from query import effects, get_move, load  # noqa: E402

OPENERS = ["Drill", "Shine", "Grab"]
# (label, move key, its row in `query.py fox MOVE`)
MOVES = [
    ("Up smash", "usmash", 0),
    ("Up air", "uair", 1),
    ("Up tilt", "utilt", 0),
    ("Down tilt", "dtilt", 0),
    ("Back air", "bair", 0),
    ("Neutral air", "nair", 0),
    ("Late neutral air", "nair", 1),
    ("Late back air", "bair", 2),
    ("Forward air", "fair", 0),
]
FIELD = ["fox", "falco", "marth", "sheik", "jigglypuff", "captain-falcon",
         "peach", "ice-climbers", "pikachu", "yoshi", "samus", "luigi",
         "dr-mario", "ganondorf", "donkey-kong", "young-link", "link",
         "mario", "roy", "mewtwo", "ness", "zelda", "kirby",
         "mr-game-and-watch", "bowser", "pichu"]
KEY = """Fox's openers: the percent the opponent needs to be at, before the hit, for
each move to start a punish. Clean, fresh hits on a standing opponent, no DI.
Crouching lets them take most of these at much higher percents.
Shine knocks down Fox, Falco, Jigglypuff, Pikachu, Young Link, Roy, Mewtwo,
Kirby, Mr. Game & Watch and Pichu; the rest stay standing.


"""


def percent(key, i, weight):
    """The lowest percent the hit knocks down from."""
    r = effects(get_move(load("fox"), key))[i]
    return calc.percent_for_kb(calc.TUMBLE_KB, r["damage"], weight,
                               r["kbg"], r["bkb"], r["wdsk"])


def chart(opponent):
    d = load(opponent)
    weight = d["attributes"]["weight"]
    steps = {0: list(OPENERS)}
    for label, key, i in MOVES:
        steps.setdefault(percent(key, i, weight), []).append(label)
    lines = ["Fox vs %s" % d["name"], ""]
    lines.append("\n  |\n".join("%-5s %s" % ("%d%%" % p, " / ".join(steps[p]))
                                for p in sorted(steps)))
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("opponents", nargs="*", default=FIELD)
    ap.add_argument("--out")
    o = ap.parse_args()
    text = "\n\n\n".join(chart(c) for c in o.opponents) + "\n"
    if o.out:
        with open(o.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(KEY + text)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
