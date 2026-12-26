"""How well the player's unseen frames can be guessed: hold (they hold what
they hold), habit (player.Habits) and trained models that are told what they
really pressed (tools/melee_actor/follow.py), against what they then did.

    python tools/melee_engine/foresee.py --out DIR            # all of it
    python tools/melee_engine/foresee.py --out DIR --show     # what is there

Matches of the engine's player against a trained model (judge.py) are
recorded whole; at every tenth frame each guess of the next pads is played
in a copy of the game, with the engine's own real pads, and the copy's
player compared with the real one after 12 and 18 frames. "Right" is
judge.py's: less than one unit away, across and up together. The model that
plays must not be the one that guesses, but for what the best could be.
"""
import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "melee_native"),
                str(HERE.parent / "melee_client")]
from melee_engine import judge  # noqa: E402

SPANS = (12, 18)
EVERY = 10
SPECIALIST = {("marth", "fox"): "marth_d18_vs_fox_v3.1",
              ("sheik", "fox"): "sheik_d18_vs_fox_v3",
              ("fox", "fox"): "fox_d18_ditto_v4",
              ("fox", "falco"): "fox_d18_vs_falco_v4"}
# name: (how follow.py asks, the model, None the pairing's specialist)
MODELS = {"Grandmaster": ("1,0.2", "gm-v2"),
          "Grandmaster, a sample": ("1,1.0", "gm-v2"),
          "Grandmaster, not early": ("0,0.2", "gm-v2"),
          "Diamond": ("1,0.2", "diamond-v2"),
          "Specialist": ("1,0.2", None),
          "Grandmaster, human.py's way": ("peek", "gm-v2"),
          "Master itself": ("1,0.2", "master-v2")}


def record(me, them, seed, out, model):
    whole = []
    judge.play("habits,worlds,model:react=12", me, them, seed, 120, 100, 12, model,
               whole=whole)
    n = max(SPANS)
    at = [t for t in range(130, len(whole) - n - 1, EVERY)
          if all(all(whole[k][0]) for k in range(t - 60, t + n + 1))]
    Path(out).write_text(json.dumps(dict(
        me=me, them=them, seed=seed, model=model, whole=whole, at=at)))


def situation(f, half):
    if f["state"] in judge.CAUGHT or f["hitstun"] > 0:
        return "being hit"
    if abs(f["x"]) > half or f["y"] < -5:
        return "recovering"
    return "neutral"


def score(path):
    """[[match, frame, situation, {guess: {span: (distance, same state)}}]]"""
    from native import Native
    from melee_engine.fork import Fork
    from melee_engine.player import Habits, go
    m = json.loads(Path(path).read_text())
    whole, said = m["whole"], {}
    for name in MODELS:
        p = Path("%s.%s.said" % (path, name.replace(" ", "_")))
        if p.exists():
            said[name] = {int(k): v for k, v in
                          json.loads(p.read_text())["said"].items()}
    out, habits, asked = [], Habits(), set(m["at"])
    with Native() as n:
        n.start(m["me"], m["them"], "final-destination", m["seed"],
                p2_human=True)
        half = abs(n.ledge(side="right")[0])
        for t, (fighters, mine, theirs) in enumerate(whole):
            if t:
                habits.note(tuple(whole[t - 1][2]))
            if t in asked:
                now = n.state()["p"][1]
                if abs(now["x"] - fighters[1]["x"]) > 0.001:
                    raise SystemExit("%s: another match at %d" % (path, t))
                guesses = {"real": [w[2] for w in
                                    whole[t:t + max(SPANS)]]}
                for span in SPANS:      # (habit looks as far as is asked)
                    guesses["habit", span] = habits.guess(span)
                guesses["hold"] = [habits.seen[-1]] * max(SPANS)
                for name, by in said.items():
                    if by.get(t):
                        guesses[name] = by[t]
                got = defaultdict(dict)
                for name, pads in guesses.items():
                    for span in SPANS:
                        if isinstance(name, tuple) and name[1] != span:
                            continue
                        copy = Fork(n)
                        try:
                            where = go(copy, 0, 1, [
                                tuple(w[1]) for w in whole[t:t + span]],
                                [tuple(x) for x in pads[:span]])
                        finally:
                            copy.close()
                        real = whole[t + span][0][1]
                        name_ = name[0] if isinstance(name, tuple) else name
                        got[name_][span] = None if where is None else (
                            abs(where[1][1] - real["x"]) +
                            abs(where[1][2] - real["y"]),
                            where[1][0] == real["state"])
                out.append([m["them"], t, situation(fighters[1], half), got])
            n.pad(0, **pad_of(mine))
            n.pad(1, **pad_of(theirs))
            n.step()
    return out


def pad_of(raw):
    from melee_engine.player import _pad
    return _pad(tuple(raw))


def show(out):
    rows = []
    for p in sorted(out.glob("*.scored")):
        rows += json.loads(p.read_text())
    names = ["real", "hold", "habit"] + list(MODELS)
    for span in map(str, SPANS):
        for where in ("all", "neutral", "being hit", "recovering"):
            some = [r[3] for r in rows if where in ("all", r[2])]
            print("\nafter %s frames, %s (%d positions)" % (
                span, where, len(some)))
            for name in names:
                got = [r[name][span] for r in some
                       if name in r and r[name].get(span)]
                if not got:
                    continue
                away = sorted(g[0] for g in got)
                print("  %-28s right %3.0f%%  in the same state %3.0f%%  "
                      "median %5.1f away, three in four within %5.1f" % (
                          name, 100 * sum(a < 1 for a in away) / len(got),
                          100 * sum(g[1] for g in got) / len(got),
                          away[len(away) // 2], away[len(away) * 3 // 4]))
    took = defaultdict(list)
    for p in out.glob("*.said"):
        name = p.name.split(".json.")[1][:-5].replace("_", " ")
        took[name].append(json.loads(p.read_text())["ms"])
    print()
    for name, ms in took.items():
        print("%-28s %5.1f ms a frame, %5.1f ms a prediction (medians)" % (
            name, *(sorted(m[i][0] for m in ms)[len(ms) // 2]
                    for i in (0, 1))))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--pairings", default=judge.PAIRINGS)
    ap.add_argument("--first", type=int, default=101)
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--model", default="Master", help="that plays")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--one", nargs="+", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.one:
        if args.one[0] == "score":
            path = args.one[1]
            Path(path + ".scored").write_text(json.dumps(score(path)))
        else:
            me, them, seed, path = args.one
            record(me, them, int(seed), path, args.model)
        return 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if not args.show:
        import opponents
        env = dict(os.environ, CUDA_VISIBLE_DEVICES="", JAX_PLATFORMS="cpu")
        again = [sys.executable, str(HERE / "foresee.py"), "--out", str(out),
                 "--model", args.model, "--one"]
        follow = [str(opponents.PYTHON),
                  str(HERE.parent / "melee_actor" / "follow.py")]
        matches = []
        for pair in args.pairings.split(","):
            me, them = pair.split(":")
            matches += [(me, them, s, out / ("%s.%s.%d.json" % (me, them, s)))
                        for s in range(args.first, args.first + args.seeds)]

        def run(what):
            made, cmd = what
            if Path(made).exists():
                return
            r = subprocess.run(cmd, env=env, capture_output=True, text=True,
                               timeout=900)
            sys.stdout.write("%s %s\n" % (
                "made" if r.returncode == 0 else
                "FAILED\n" + r.stderr[-400:], made))
            sys.stdout.flush()
        for step in ([(p, again + [me, them, str(s), str(p)])
                      for me, them, s, p in matches],
                     [("%s.%s.said" % (p, name.replace(" ", "_")),
                       follow + [str(p), "%s.%s.said" % (
                           p, name.replace(" ", "_")), how,
                           model or SPECIALIST[them, me]])
                      for name, (how, model) in MODELS.items()
                      for me, them, s, p in matches],
                     [(str(p) + ".scored", again + ["score", str(p)])
                      for *_, p in matches]):
            with ThreadPoolExecutor(args.jobs) as pool:
                list(pool.map(run, step))
    show(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
