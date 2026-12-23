"""Knockdown flowcharts: the percent from which each of Fox's neutral moves
knocks an opponent down (tumble: knockback of 80 or more), one per matchup.

    python tools/melee_data/knockdowns.py                 the field
    python tools/melee_data/knockdowns.py marth sheik     some opponents
    python tools/melee_data/knockdowns.py --out FILE      to a file

Percents are the opponent's damage before the hit: a fresh move on a standing
opponent, no DI. In brackets, the same against a crouch cancel, from the
formula alone. The standing percents were measured in the native headless
game for every opponent in FIELD and are the same (all but the weak up tilt on
Falco, which was not measured).
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import calc  # noqa: E402
from query import effects, get_move, load  # noqa: E402

# (label, move key, its row in `query.py fox MOVE`)
MOVES = [
    ("Shine", "special_lw_start", 0),
    ("Up smash", "usmash", 0),
    ("Up air (2nd hit)", "uair", 1),
    ("Up tilt", "utilt", 0),
    ("Down tilt", "dtilt", 0),
    ("Up tilt (weak hit)", "utilt", 1),
    ("Back air", "bair", 0),
    ("Neutral air", "nair", 0),
    ("Late neutral air", "nair", 1),
    ("Late back air", "bair", 2),
    ("Forward air (1st hit)", "fair", 0),
]
FIELD = ["fox", "falco", "marth", "sheik", "jigglypuff", "captain-falcon",
         "peach", "ice-climbers", "pikachu", "yoshi", "samus", "luigi",
         "dr-mario", "ganondorf"]


def percent(row, weight, crouch=False):
    """The lowest percent the hit knocks down from, or None: never."""
    args = (row["damage"], weight, row["kbg"], row["bkb"], row["wdsk"])
    if row["wdsk"]:
        kb = calc.knockback(0, *args, crouch_cancel=crouch)
        return 0 if kb >= calc.TUMBLE_KB else None
    return calc.percent_for_kb(calc.TUMBLE_KB, *args, crouch_cancel=crouch)


def table(opponent):
    """[(label, move key, row index, percent, percent crouching)]"""
    fox, weight = load("fox"), load(opponent)["attributes"]["weight"]
    out = []
    for label, key, i in MOVES:
        row = effects(get_move(fox, key))[i]
        out.append((label, key, i, percent(row, weight),
                    percent(row, weight, True)))
    return out


def chart(opponent):
    d = load(opponent)
    steps, openers = {}, ["Drill", "Grab"]
    for label, _, _, p, cc in table(opponent):
        if p is None:
            openers.append(label)
            continue
        held = "never" if cc is None else "%d%%" % cc
        steps.setdefault(p, []).append("%s [%s]" % (label, held))
    lines = ["Fox vs %s (weight %d)" % (d["name"],
                                        d["attributes"]["weight"]),
             "", "any %   " + " / ".join(openers) + "   (no knockdown)"]
    for p in sorted(steps):
        lines += ["  |", "%-7s %s" % ("%d%%" % p, " / ".join(steps[p]))]
    return "\n".join(lines)


KEY = """Fox's knockdown percents: the damage an opponent needs, before the hit, for
each move to knock them down. Fresh moves, standing opponent, no DI.
[In brackets]: the same if they crouch cancel. "never": it can't.
Written by tools/melee_data/knockdowns.py.


"""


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
