"""The Fox pilot in the native client (client.py --fox-pilot, experimental):
a Lab match against it on a virtual display, at 60 frames a second, a
stand-in playing the person.

    . .venv/bin/activate
    python -u tests/client/fox_pilot.py [--seconds 60] [--as marth]
        [--on graphics|processor] [--person model|still|walk]
        [--shots DIR] [--film DIR] [--save FILE.json] [--real]

What it checks: the match opens straight from the command's way in; no pad
came late; the copies of the game it plays ahead in stayed the same game;
it chose; the positions put back with the D-pad and it goes on. What it
says: how long the client's frames took, and what a person would see wrong:
standing still, attacks out of reach, the stick flickering at each new
choice. --film: a picture every third frame. --real: on this desktop.
Needs ~/melee-training's pilot, slippi-ai and a build with "play".
"""
import argparse
import collections
import json
import os
import re
import sys
import tempfile
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
for d in ("melee_native", "melee_client", ""):
    sys.path.insert(0, os.path.join(ROOT, "tools", d))
import client  # noqa: E402
import foxpilot  # noqa: E402
import opponents  # noqa: E402
import window  # noqa: E402
from melee_engine import sense as S  # noqa: E402

PERSON = {"marth": "marth_d18_vs_fox_v3.1", "fox": "fox_d18_imitation_v3"}
checks = []


def check(name, ok, detail=""):
    checks.append(ok)
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name,
                        "  (" + detail + ")" if detail else ""), flush=True)


def at(v, q):
    v = sorted(v)
    return round(float(v[min(len(v) - 1, int(len(v) * q))]), 1) if v else None


def faults(rec):
    """What a person would see wrong, from the frames of the match:
    [(frame, fox, them, goal, pad, a choice began)]."""
    out = {}
    # -- standing still: free on the ground, not moved for half a second
    still = run = 0
    runs = []
    for (_, a, _, g, _, _), (_, b, _, _, _, _) in zip(rec, rec[1:]):
        if g and "stance" in g and b["state"] == S.WAIT and \
                abs(a["x"] - b["x"]) < .05:
            run += 1
        else:
            if run >= 20:
                runs.append(run)
            run = 0
    still = sum(runs)
    held = sum(1 for r in rec if r[3] and "stance" in r[3])
    out["holding back"] = dict(
        frames=held, stood_still_20_frames_or_more=len(runs),
        longest=max(runs or [0]), share=round(still / max(1, held), 3))
    # -- how far it was while told to hold back, and doing what
    d = [abs(a["x"] - b["x"]) for _, a, b, g, _, _ in rec
         if g and "stance" in g]
    out["distance while holding back"] = dict(
        p10=at(d, .1), p50=at(d, .5), p90=at(d, .9), in_its_range=round(
            sum(40 <= x <= 60 for x in d) / max(1, len(d)), 2))
    states = collections.Counter(
        "dash or turn" if a["state"] in (S.TURN, S.TURN_RUN, S.DASH) else
        "run" if a["state"] in (S.RUN, S.RUN_DIRECT, S.RUN_BRAKE) else
        "stand" if a["state"] == S.WAIT else
        "walk" if a["state"] in S.WALKS else
        "crouch" if a["state"] in S.SQUATS else
        "shield" if a["state"] in S.SHIELDING else
        "attack" if a["state"] in S.ATTACKING else
        "in the air" if a["air"] else "other"
        for _, a, _, g, _, _ in rec if g and "stance" in g)
    out["what it does then"] = {k: round(v / max(1, held), 2)
                                for k, v in states.most_common()}
    # -- its attacks: thrown from where, and did they meet anybody
    attacks = []
    now = None
    for f, a, b, g, _, _ in rec:
        s = a["state"]
        if s in S.ATTACKING:
            if now is None or now["state"] != s:
                now = dict(frame=f, state=s, away=round(abs(
                    a["x"] - b["x"]), 1), nearest=1e9, met=False,
                    goal=("go" if g and g.get("commit") == "go" else
                          "hold" if g else "itself"),
                    was=b["percent"], shield=b["shield"])
                attacks.append(now)
            now["nearest"] = min(now["nearest"], round(
                abs(a["x"] - b["x"]), 1))
            if b["percent"] > now["was"] or b["state"] in S.CAPTURED or \
                    b["state"] == S.GUARD_STUN:
                now["met"] = True
        else:
            now = None
    by = {}
    for goal in ("go", "hold", "itself"):
        v = [x for x in attacks if x["goal"] == goal]
        by[goal] = dict(attacks=len(v), met=sum(x["met"] for x in v),
                        out_of_reach=sum(not x["met"] and x["nearest"] > 25
                                         for x in v),
                        nearest_p50=at([x["nearest"] for x in v], .5))
    out["attacks"] = by
    # -- twitching: the stick's side changed and changed back in 4 frames,
    # near the frames a choice's first pad is played and otherwise
    side = [0 if abs(p[1]) < 30 else (1 if p[1] > 0 else -1)
            for *_, p, _ in rec]
    first = set()
    for i, r in enumerate(rec):
        if r[5]:
            first |= {i + j for j in range(-1, 3)}
    twitch = [i for i in range(1, len(side) - 4)
              if rec[i][3] and "stance" in rec[i][3] and side[i] and
              side[i - 1] == -side[i] and
              -side[i] in side[i + 1:i + 4]]
    near = sum(i in first for i in twitch)
    out["stick turned and turned back within 4 frames"] = dict(
        times=len(twitch), a_second=round(len(twitch) / max(1, held) * 60, 2),
        at_a_new_choice=near, frames_at_a_new_choice=round(
            len([i for i in first if i < len(rec) and rec[i][3] and
                 "stance" in rec[i][3]]) / max(1, held), 2))
    turns = sum(1 for (_, a, *_), (_, b, *_) in zip(rec, rec[1:])
                if a["facing"] != b["facing"] and not b["air"])
    out["turns a second"] = round(turns / max(1, len(rec)) * 60, 2)
    return out


def shown(w):
    """What the window itself says of each second (window.c): pictures shown
    more than 20 ms after the one before, controller readings more than
    22 ms after the one before or less than 12."""
    rows = [r for r in w.log if "timing:" in r][4:]

    def all_(what):
        return [int(m.group(1)) for r in rows
                for m in [re.search(r"(\d+) " + what, r)] if m]
    late = all_("of 60 late")
    return dict(seconds=len(late), pictures_late=sum(late),
                worst_ms=max([float(m.group(1)) for r in rows for m in [
                    re.search(r"every ([\d.]+) ms", r)] if m] or [0]),
                controller_read_late=sum(all_("further than")),
                controller_read_early=sum(all_("closer than")))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--as", dest="me", default="marth")
    ap.add_argument("--on", choices=("graphics", "processor"),
                    default="graphics")
    ap.add_argument("--person", choices=("model", "still", "walk"),
                    default="model")
    ap.add_argument("--no-look-ahead", action="store_true")
    ap.add_argument("--no-pilot", action="store_true",
                    help="only the window's timing, the Fox left standing: "
                    "what the pilot's is compared with")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--script", help="another script than data/pilot's")
    ap.add_argument("--shots")
    ap.add_argument("--film")
    ap.add_argument("--film-from", type=float, default=5)
    ap.add_argument("--film-for", type=float, default=12)
    ap.add_argument("--save")
    ap.add_argument("--real", action="store_true")
    ap.add_argument("--every-frame", action="store_true",
                    help="a copy of the test's own, compared every frame")
    o = ap.parse_args()
    w = bot = person = None
    os.environ["MELEE_TIMING"] = "1"
    t0 = time.time()
    try:
        bot = foxpilot.PilotBot(script=o.script, processor=o.on == "processor", seed=o.seed,
                                look_ahead=not o.no_look_ahead)
        if o.person == "model":
            # (never on the graphics card: it would not be there)
            env = {k: os.environ.get(k) for k in ("JAX_PLATFORMS",
                                                  "CUDA_VISIBLE_DEVICES")}
            os.environ.update(JAX_PLATFORMS="cpu", CUDA_VISIBLE_DEVICES="")
            person = opponents.Bot(PERSON[o.me], port=0, opponent=1,
                                   stage=foxpilot.STAGE)
            for k, v in env.items():
                os.environ.pop(k) if v is None else os.environ.update({k: v})
        while bot.ready() is None or person and person.ready() is None:
            assert time.time() - t0 < 200, "a model is still loading"
            time.sleep(.1)
        check("the models load", bot.ready() and
              (not person or person.ready()), "%s; %.0f s" % (
                  bot.error, time.time() - t0))
        w = window.Window(real=o.real, gpu=True, window=(1280, 720))
        w.step(30)
        c = client.Client(w, source="keyboard",
                          out=tempfile.mkdtemp(prefix="melee-ui-"),
                          save=os.path.join(tempfile.mkdtemp(), "s.json"))
        c.open_fox_pilot(o.me, bot)
        check("the match opens straight away: the Lab, on Final "
              "Destination, the Fox pilot in it",
              c.screen == "versus" and c.mode == "lab" and
              c.stage_now == foxpilot.STAGE and c.bot is bot, c.screen)
        w.scripted(0)               # the stand-in's pads, read as a person's
        rec, took, chosen, late0 = [], [], 0, None
        if o.no_pilot:
            bot.play, bot.doing = lambda game: None, lambda: ""
        frames = int(o.seconds * 60)
        load0 = os.getloadavg()[0]
        gone, filmed = 0, 0
        paced = time.perf_counter()
        own, apart, said = None, [], []
        if o.every_frame:
            sys.path.append(os.path.join(ROOT, "tests", "pilot"))
            import copies_drift
            plain = w._cmd

            def told(text, *more, **kw):
                said.append(text)
                return plain(text, *more, **kw)
            w._cmd = told
        for f in range(frames):
            s = time.perf_counter()
            c.frame()
            took.append((time.perf_counter() - s) * 1000)
            st = w.state()
            if o.every_frame:
                if own and f > frames // 2 >= own.at:
                    own.close()              # (they were put back)
                    own = None
                if own:
                    mine = own.play(w.pressed(), w.pressed()[2])
                    for q, v in zip(st["p"], mine["p"]):
                        if q and v and 6 <= q["state"] <= 10:
                            v.update(x=q["x"], y=q["y"])
                    wrong = copies_drift.differ(st, mine)
                    if wrong:
                        apart.append((f, wrong[:6], said[-40:]))
                        own.close()
                        own = None
                if own is None and f != frames // 2:
                    own = copies_drift.Copy(w)
                    own.at = f
                said = said[-60:]
            a, b = st["p"][1], st["p"][0]
            if not (a and b and bot.opp):
                continue
            if person:
                pad = person.answer(0.0)
                if pad:
                    w.pad(0, **pad)
                person.ask(st["p"], [None, None])
            elif o.person == "walk":
                x = b["x"]
                go = -1 if x > 50 else 1 if x < -50 else \
                    1 if f // 100 % 2 else -1
                w.pad(0, stick=(.6 * go, 0))
            n = len(bot.body.chose)
            rec.append((f, a, b, dict(bot.body.goal) if bot.body.goal
                        else None, tuple(bot.last), n > chosen))
            chosen = n
            if f == 120:
                late0 = bot.body.missed
            if f == frames // 2:
                # both put back, as D-pad down does
                w.clean()
                w.place(0, -20, 0, 1)
                w.place(1, 20, 0, -1, percent=0)
                c.fox_moved()
                if person:
                    person.again()
                gone = f
            if o.shots and f in (240, 600, 1200, 2400):
                w.shot(os.path.join(o.shots, "fox-pilot-%d.png" % f))
            if o.film and f % 3 == 0 and o.film_from * 60 <= f < (
                    o.film_from + o.film_for) * 60:
                w.shot(os.path.join(o.film, "f%05d.png" % filmed))
                filmed += 1
        wall = time.perf_counter() - paced
        if o.no_pilot:
            print(json.dumps(dict(window=shown(w), seconds=round(wall, 1),
                                  p99=at(took[120:], .99))))
            return
        if o.every_frame:
            for x in apart[:4]:
                print("frame %d: %s; told before it: %s" % x)
            check("a copy of the test's own was the game on every frame",
                  not apart, "%d times apart" % len(apart))
        b = bot.body
        t = [x["all"] for x in b.chose]
        check("no pad came late", b.missed == late0 == 0, str(b.missed))
        check("nothing wrong said", not b.errors, str(b.errors[:2]))
        if not o.no_look_ahead:
            check("it chose among its futures", len(t) > frames / 60,
                  "%d times" % len(t))
            check("the copies stayed the same game, made once for the match "
                  "and once after the fighters were put back",
                  b.copies == 2 and not b.lost, "made %d times: %s" % (
                      b.copies, b.lost))
        after = [r for r in rec if r[0] > gone + 60]
        check("it goes on after they were put back",
              len({r[1]["state"] for r in after}) >= 8)
        inner = took[120:]
        out = dict(
            frames=frames, seconds=round(wall, 1), on=o.on,
            person=o.person, client_frame_ms=dict(
                p50=at(inner, .5), p99=at(inner, .99), p999=at(inner, .999),
                most=at(inner, 1)),
            frames_over_20ms=sum(x > 20 for x in inner),
            frames_over_33ms=sum(x > 33 for x in inner),
            worst=[(i + 120, round(x, 1)) for i, x in sorted(
                enumerate(inner), key=lambda v: -v[1])[:5]],
            choices=len(t), choice_ms=[at(t, .5), at(t, .99)],
            choice_frames=[at([x["owed"] for x in b.chose], q)
                           for q in (.5, .99, 1)],
            choice_parts={k: at([x.get(k, 0) for x in b.chose], .5)
                          for k in (b.chose[0] if b.chose else ())},
            goes=sum(1 for x, y in zip(rec, rec[1:]) if (y[3] or {}).get(
                "commit") == "go" != (x[3] or {}).get("commit")),
            load=[round(load0, 1), round(os.getloadavg()[0], 1)])
        out["window"] = shown(w)
        print(json.dumps(out))
        print(json.dumps(faults(rec), indent=1))
        if o.save:
            with open(o.save, "w") as fh:
                json.dump(dict(out=out, rec=[
                    (f, a, b, g, p, n) for f, a, b, g, p, n in rec]), fh)
    finally:
        if bot:
            bot.end()
        if person:
            person.close()
        if w:
            w.close()
    print("OK" if checks and all(checks) else "FAIL")
    sys.exit(not (checks and all(checks)))


if __name__ == "__main__":
    main()
