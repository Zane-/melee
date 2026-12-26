"""How the engine's player (player.py) does against a trained slippi-ai
model, whose pads come from outside the game: the game's own CPU is no
judge, a forked copy of the game knows what it will do.

    python tools/melee_engine/judge.py                       # as it is now
    python tools/melee_engine/judge.py --without home --without habits,kept
    python tools/melee_engine/judge.py --seeds 6 --out DIR   # and kept

One line a version (each `--without` is one, "none" leaving nothing out,
"none:react=12" with another reaction, "...:react=12,model=master-v2" with
the unseen frames foreseen by another model than Grandmaster): stocks and
damage a minute with the range 95% of resampled runs fall in, and how it
plays. A decision is there after the time it really took. The versions
are played by turns with the same pairings and seeds. `--out DIR` keeps
every match, frame by frame, and goes on where it was stopped; `--show`
only reads what is there. The model runs on the processor, a match of 120
seconds takes about as long. "--model cpu" is the game's own level 9 CPU
after all: for the faults it shows when it wins (does it fall by itself?),
not for how good it is.

Twenty matches a version show a difference of some 0.3 stocks or 27 damage
a minute, not a smaller one. Of several versions the one that leads after
twenty owes some of it to luck: judge it by new seeds (`--first`).
"""
import argparse
import itertools
import json
import os
import random
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "melee_native"),
                str(HERE.parent / "melee_client")]

PAIRINGS = "fox:marth,fox:fox,fox:sheik,falco:fox"
KEYS = ("buttons", "lx", "ly", "cx", "cy", "lt", "rt")
DEAD, GONE = 10, 13
HURT = set(range(75, 92))
CAUGHT = HURT | set(range(183, 205)) | set(range(223, 245))
ATTACKS = ("smash", "jab", "tilt", "air", "grab", "attack", "_b", "_nair")
STOCK_FRAMES = 600            # a death with no hit for so long is its own


# ---- one match --------------------------------------------------------------

def play(version, me, them, seed, seconds, ms, lead, name, copies=8,
         whole=None):
    """One match, a dict that can be written as JSON. `whole`: a list that
    gets, a frame, both fighters as the game says them and both raw pads."""
    import opponents
    from native import Native
    from melee_engine import player as P
    without, react, foresees = parse(version)
    out = dict(version=version, me=me, them=them, seed=seed, model=name,
               frames=[], decisions=[], guesses=[])
    cpu = name == "cpu"
    file = "" if cpu else next((m[0] for m in opponents.models(them, me)
                                if m[1] == name), None)
    if file is None:
        raise SystemExit("no model %r for %s against %s" % (name, them, me))
    bot = None if cpu else opponents.Bot(file, port=1, opponent=0)
    foresight = None
    try:
        start = time.time()
        while bot and bot.ready() is None and time.time() - start < 120:
            time.sleep(0.1)
        if bot and not bot.ready():
            raise SystemExit("the model did not load: %s" % bot.error)
        with Native() as n:
            n.start(me, them, "final-destination", seed, p2_human=not cpu,
                    levels=(9, 9))
            later = P.Later(n, lead, clocked=True)
            if "model" not in without:
                from melee_engine.human import Foresight
                # (a model that plays the player is a frame early)
                foresight = Foresight(foresees, 1, 0, early=0 if cpu else 1,
                                      frames=(lead, max(lead, react)),
                                      waits=True)
            p = P.Player(n, later, 0, 1, react=react, ms=ms, model=foresight,
                         workers=copies,
                         rng=random.Random(seed), without=without,
                         half=abs(n.ledge(side="right")[0]))
            take = p._take

            def taken(st):
                """Was the player where the copy had them?"""
                a = p.answer
                if a and p.frame >= a[0] and a[1] is not None:
                    t, w = st["p"][1], a[1][1]
                    # (of several guesses, whether one of them was right)
                    w = min((x[1] for x in getattr(a[2], "where_in", None)
                             or [a[1]]), key=lambda w: (
                                 abs(t["x"] - w[1]) + abs(t["y"] - w[2]) +
                                 (t["state"] != w[0])))
                    out["guesses"].append(
                        [t["state"] == w[0],
                         round(abs(t["x"] - w[1]) + abs(t["y"] - w[2]), 2)])
                take(st)
            p._take = taken
            theirs = mine = P.NONE
            for _ in range(int(seconds * 60)):
                st = n.state()
                if bot:
                    bot.ask(st["p"], [dict(zip(KEYS, mine)),
                                      dict(zip(KEYS, theirs))])
                # (its answer first: a person does not think on the
                # processor the player's decision is timed on)
                pad = bot.answer(5.0) if bot else None
                mine = p.pad(st, theirs)
                n.pad(0, **P._pad(mine))
                if pad is not None:
                    n.pad(1, **pad)
                    theirs = tuple(n.h.pads[1][k] for k in KEYS)
                if whole is not None:
                    whole.append((st["p"][:2], list(mine), list(theirs)))
                n.step()
                out["frames"].append(
                    [[f["state"], round(f["x"], 1), round(f["y"], 1),
                      round(f["percent"], 1)] if f else None
                     for f in n.state()["p"][:2]] + [list(mine)])
            p.close()
            out["decisions"] = [[f, move, round(share, 2)]
                                for f, move, share, _ in p.decisions]
            # the search behind each: guesses left after the merging, their
            # names, pairs, settled, moves of its own and of theirs in the
            # matrix, ms
            out["plans"] = [
                [len(getattr(q, "where_in", None) or [0]),
                 getattr(q, "guessed", None), q.pairs, bool(q.settled),
                 len(q.sides[0]), len(q.sides[1]), round(q.ms)]
                for _, _, _, q in p.decisions]
            out.update(missed=p.missed, kept=p.kept, late=p.late,
                       foreseen=p.foreseen,
                       waited=[round(1000 * x) for x in p.waited],
                       took=[round(1000 * x) for x in later.took],
                       habits=p.habits.used, seconds=seconds)
    finally:
        if foresight is not None:
            foresight.close()
        if bot:
            bot.close()
    return out


def parse(version):
    """("home,kept:react=12") -> ({"home", "kept"}, 12, "gm-v2")."""
    parts, _, more = version.partition(":")
    said = dict(x.split("=") for x in more.split(",") if x)
    return ({x for x in parts.split(",") if x != "none"},
            int(said.get("react", 18)), said.get("model", "gm-v2"))


# ---- what came of it --------------------------------------------------------

def count(match):
    """A match's numbers, all sums (so that matches can be added up)."""
    fs, c = match["frames"], Counter()
    c["minutes"] = match["seconds"] / 60.0
    hits = ([], [])           # frames on which each was hit
    for i in range(1, len(fs)):
        now, was = fs[i], fs[i - 1]
        if not (now[0] and now[1] and was[0] and was[1]):
            continue
        for s, name in ((0, "taken"), (1, "dealt")):
            more = now[s][3] - was[s][3]
            if more > 0:
                c[name] += more
                hits[s].append(i)
            if now[s][0] <= DEAD < was[s][0]:
                c["won" if s else "lost"] += 1
                if not s and not any(h > i - STOCK_FRAMES for h in hits[0]):
                    c["lost by itself"] += 1
    for s, name in ((1, "strings"), (0, "their strings")):
        last = None
        for h in hits[s]:
            if last is None or not all(
                    fs[k][s] and fs[k][s][0] in CAUGHT
                    for k in range(last + 1, h)):
                c[name] += 1
            c[name + " hits"] += 1
            last = h
    ds = match["decisions"]
    for frame, move, _ in ds:
        c["decided"] += 1
        c["wait"] += move == "wait"
        if "airdodge" in move or not any(a in move for a in ATTACKS):
            continue
        c["attacks"] += 1
        first = next(((s, h) for h, s in sorted(
            [(h, 1) for h in hits[1]] + [(h, 0) for h in hits[0]])
            if frame <= h < frame + 45), None)
        c["attacks beaten" if first and first[0] == 0 else
          "attacks hit" if first else "attacks missed"] += 1
    c["guesses"] = len(match["guesses"])
    c["guessed"] = sum(1 for g in match["guesses"] if g[1] < 1.0)
    c["guessed state"] = sum(1 for g in match["guesses"] if g[0])
    for worlds, _, pairs, settled, *_ in match.get("plans", ()):
        c["plans"] += 1
        c["worlds"] += worlds
        c["pairs"] += pairs
        c["settled"] += settled
        c["%d worlds" % worlds] += 1
    c["missed"], c["kept"] = match["missed"], match["kept"]
    c["late"] = match.get("late", 0)
    for k, v in (match.get("foreseen") or {}).items():
        c["foreseen"] += v
        c["foreseen " + k] += v
    return c


def spread(counts, of, per="minutes", rng=None, times=2000):
    """(sum of `of` over sum of `per`, low, high): 95% of the values got
    from as many matches drawn again from these."""
    rng = rng or random.Random(0)

    def ratio(cs):
        down = sum(c[per] for c in cs)
        return sum(c[of] for c in cs) / down if down else 0.0
    if not counts:
        return 0.0, 0.0, 0.0
    drawn = sorted(ratio(rng.choices(counts, k=len(counts)))
                   for _ in range(times))
    return ratio(counts), drawn[int(times * 0.025)], \
        drawn[int(times * 0.975)]


def against(a, b, of, rng=None, times=4000):
    """How much more `of` a minute the matches `a` had than `b`, pairing
    by pairing and seed by seed ({key: count}): (mean, low, high)."""
    rng = rng or random.Random(0)
    both = [a[k][of] / a[k]["minutes"] - b[k][of] / b[k]["minutes"]
            for k in a if k in b]
    if not both:
        return 0.0, 0.0, 0.0
    drawn = sorted(sum(rng.choices(both, k=len(both))) / len(both)
                   for _ in range(times))
    return sum(both) / len(both), drawn[int(times * 0.025)], \
        drawn[int(times * 0.975)]


def report(matches, base=None):
    """The table: one block a version, the differences from `base`."""
    found = {}
    for m in matches:
        found.setdefault(m["version"], {})[
            m["me"], m["them"], m["seed"]] = count(m)
    for version, by in found.items():
        cs, t = list(by.values()), Counter()
        for c in cs:
            t.update(c)
        for c in cs:
            c["net"] = c["dealt"] - c["taken"]
            c["stocks"] = c["won"] - c["lost"]
        print("\n%s  (%d matches, %.0f minutes)" % (
            "all of it" if version == "none" else "without " + version
            if not version.startswith("none") else version,
            len(cs), t["minutes"]))
        for of in ("lost", "won", "dealt", "taken"):
            print("  %-6s a minute %6.2f  (%.2f to %.2f)" % (
                (of,) + spread(cs, of)))
        if base in found and base != version:
            for of, word in (("stocks", "stocks, won less lost"),
                             ("net", "damage, dealt less taken")):
                if any(of not in c for c in found[base].values()):
                    for c in found[base].values():
                        c["net"] = c["dealt"] - c["taken"]
                        c["stocks"] = c["won"] - c["lost"]
                d = against(by, found[base], of)
                print("  against %s: %s a minute %+.2f (%+.2f to %+.2f)%s" % (
                    ("without " + base, word) + d +
                    ("" if d[1] <= 0 <= d[2] or len(by) < 6
                     else "  <- clear",)))

        def part(a, b):
            return "%d of %d (%.0f%%)" % (t[a], t[b],
                                          100.0 * t[a] / max(1, t[b]))
        print("  lost by itself " + part("lost by itself", "lost") +
              ", the player where guessed " + part("guessed", "guesses") +
              ", doing what was guessed " + part("guessed state", "guesses"))
        print("  attacks: hit %s, missed %s, beaten %s" % tuple(
            part("attacks " + x, "attacks")
            for x in ("hit", "missed", "beaten")))
        print("  hits a string %.2f, theirs %.2f; waits %s; %d kept, %d "
              "not where it was for" % (
                  t["strings hits"] / max(1, t["strings"]),
                  t["their strings hits"] / max(1, t["their strings"]),
                  part("wait", "decided"), t["kept"], t["missed"]) +
              ", %d late" % t["late"])
        if t["foreseen"]:
            print("  the model's guess: used %s, too late %s, too little "
                  "seen %s" % tuple(part("foreseen " + k, "foreseen")
                                    for k in ("used", "late", "nothing")))
        if t["plans"]:
            print("  a decision: %.2f guesses (1: %s, 2: %s, 3: %s), %.0f "
                  "pairs, settled %s" % (
                      (t["worlds"] / t["plans"],) + tuple(
                          part("%d worlds" % k, "plans") for k in (1, 2, 3)) +
                      (t["pairs"] / t["plans"], part("settled", "plans"))))


# ---- many -------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--without", action="append", metavar="PARTS",
                    help='a version: "home,habits,kept", "none", '
                    '"none:react=12"')
    ap.add_argument("--pairings", default=PAIRINGS)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--first", type=int, default=1, help="the first seed")
    ap.add_argument("--seconds", type=float, default=120)
    ap.add_argument("--ms", type=float, default=100)
    ap.add_argument("--copies", type=int, default=8, help="that think")
    ap.add_argument("--lead", type=int, default=12)
    ap.add_argument("--model", default="Master")
    ap.add_argument("--jobs", type=int, default=3, help="matches at once")
    ap.add_argument("--out", help="a directory to keep the matches in")
    ap.add_argument("--show", action="store_true", help="play nothing")
    ap.add_argument("--one", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.one:
        version, me, them, seed, path = args.one.split("|")
        m = play(version, me, them, int(seed), args.seconds, args.ms,
                 args.lead, args.model, args.copies)
        Path(path + ".part").write_text(json.dumps(m))
        os.replace(path + ".part", path)
        return 0
    import tempfile
    out = Path(args.out or tempfile.mkdtemp(prefix="melee-judge-"))
    out.mkdir(parents=True, exist_ok=True)
    versions = args.without or ["none"]
    todo = []
    for seed, pair, version in itertools.product(
            range(args.first, args.first + args.seeds),
            args.pairings.split(","), versions):
        me, them = pair.split(":")
        path = out / ("%s.%s.%s.%d.json" % (
            version.replace(",", "+").replace(":", "-"), me, them, seed))
        if not path.exists() and not args.show:
            todo.append("|".join((version, me, them, str(seed), str(path))))
    failed = []
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="", JAX_PLATFORMS="cpu")
    running = {}
    try:
        while todo or running:
            while todo and len(running) < args.jobs:
                one = todo.pop(0)
                log = open(one.split("|")[-1] + ".log", "w")
                running[subprocess.Popen(
                    [sys.executable, "-u", __file__, "--one", one,
                     "--seconds", str(args.seconds), "--ms", str(args.ms),
                     "--lead", str(args.lead), "--model", args.model,
                     "--copies", str(args.copies)],
                    env=env, stdout=log, stderr=log)] = (one, time.time())
                log.close()
            time.sleep(0.5)
            for p, (one, since) in list(running.items()):
                if p.poll() is None and \
                        time.time() - since > 10 * args.seconds:
                    p.kill()
                    p.wait()
                if p.poll() is None:
                    continue
                del running[p]
                log = Path(one.split("|")[-1] + ".log")
                if p.returncode:
                    failed.append((one, log.read_text()[-300:]))
                    print("FAILED", one, flush=True)
                else:
                    log.unlink()
                    print("played %s, %d to go" % (
                        one.rsplit("|", 1)[0], len(todo) + len(running)),
                        flush=True)
    finally:
        for p in running:
            p.terminate()
        for p in running:
            p.wait()
    matches = [json.loads(p.read_text()) for p in sorted(out.glob("*.json"))]
    order = {v: i for i, v in enumerate(versions)}
    matches = [m for m in matches if m["version"] in order]
    matches.sort(key=lambda m: order[m["version"]])
    report(matches, versions[0])
    for one, why in failed:
        print("\nfailed: %s\n%s" % (one, why))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
