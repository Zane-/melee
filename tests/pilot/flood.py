"""ModelBody kept away for a long time, faster than real time: nothing may
fill up and stop (each answer unread takes room in a pipe).

    . ~/Projects/melee/.venv/bin/activate
    CUDA_VISIBLE_DEVICES= JAX_PLATFORMS=cpu python -u tests/pilot/flood.py RUN.pkl
        [--frames 6000] [--pilot]

No game: made-up states. A hard timeout ends it, saying where it stood.
"""
import argparse
import os
import signal
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
for d in ("tools", "tools/melee_native", "tools/melee_client"):
    sys.path.insert(0, os.path.join(ROOT, d))
from melee_engine.pilot import ModelBody, NONE, Pilot           # noqa: E402


def state(f):
    """A Marth and a Fox walking to and fro."""
    def one(kind, x, state):
        return dict(kind=kind, x=x, y=0.0001, percent=12.0, state=state,
                    shield=60.0, frame=float(f % 40), facing=1, air=0,
                    jumps=0, stocks=4, hitstun=0, hitlag=0)
    w = abs(f % 120 - 60) - 30
    return dict(frame=f, p=[one(18, -30.0 + w / 3, 15),
                            one(1, 30.0 - w / 3, 14)])


def main():
    a = argparse.ArgumentParser()
    a.add_argument("model")
    a.add_argument("--frames", type=int, default=6000)
    a.add_argument("--pilot", action="store_true",
                   help="the plain Pilot instead, never waiting")
    a.add_argument("--limit", type=int, default=100, help="seconds")
    o = a.parse_args()
    at, body = ["loading"], None

    def stuck(*_):
        print("FAIL stuck: %s" % at[0], flush=True)
        if body:
            body.close()
        os._exit(1)
    signal.signal(signal.SIGALRM, stuck)
    signal.alarm(o.limit)
    ok = {}
    if o.pilot:
        body = Pilot(os.path.expanduser(o.model), wait=0.0)
        for f in range(o.frames):
            at[0] = "Pilot, frame %d" % f
            body.ready()
            body.ask(state(f), None)
        n = body.bot.asked - body.bot.answered
        print("%d frames, %d answers owed at the end\nOK" % (o.frames, n))
        return body.close()
    body = ModelBody({"stance": "dash_dance", "gap": [40, 60]},
                     os.path.expanduser(o.model))
    f = 0

    def away(n, what):
        nonlocal f
        for i in range(n):
            at[0] = "%s, played() %d" % (what, i)
            body.played((0x100, 40, 0, 0, 0, 0, 0) if i % 30 == 0 else NONE,
                        state(f))
            f += 1

    def back(n, what):
        """again(), then n pads: each the plan said it would be."""
        nonlocal f
        at[0] = what + ", again()"
        body.again(state(f))
        got, plans = [], []
        for i in range(n):
            at[0] = "%s, pad() %d" % (what, i)
            if i:
                plans.append(body.plan(state(f), 18))
            got.append(body.pad(state(f)))
            f += 1
        ok[what + ": each pad as planned"] = all(
            got[i + 1 + j] == p for i, plan in enumerate(plans)
            for j, p in enumerate(plan) if i + 1 + j < n)
        return got

    for _ in range(40):
        at[0] = "its own"
        body.pad(state(f))
        f += 1
    t = time.time()
    body.plan(state(f), 18)
    away(o.frames, "a long turn")
    t = time.time() - t
    ok["%d frames away in %.1f s, %.1f times real time" % (
        o.frames, t, o.frames / 60 / t)] = o.frames / 60 / t > 1
    ok["not far behind at its end (%d answers owed)" % len(body.owed)] = \
        len(body.owed) <= 40
    # (what its memory should be then is live.py's to test; here: the pads
    # complete and in order)
    got = back(60, "handed back")
    ok["it plays (%d different pads)" % len(set(got))] = len(set(got)) > 3
    # taken again at once, a frame after, and in the middle of a handback's
    # answers; the plan it leaves is whole
    for n in (1, 2, 5):
        away(25, "a short turn")
        body.again(state(f))
        for _ in range(n):
            body.pad(state(f))
            f += 1
        plan = body.plan(state(f), 18)
        ok["taken again %d after: all 18 pads known" % n] = \
            len(body.q) == 18 and plan == body.q[:18]
    away(25, "a plan asked before the first pad")
    body.again(state(f))
    plan, got = body.plan(state(f), 18), []
    for _ in range(18):
        got.append(body.pad(state(f)))
        f += 1
    ok["a plan asked before the first pad is what is played"] = plan == got
    away(25, "the last turn")
    back(40, "handed back again")
    ok["no pad late"] = body.missed == 0
    ok["nothing wrong said"] = not body.errors
    at[0] = "a new match"
    away(50, "before a new match")
    body.reset()
    got, plans = [], []
    for i in range(60):
        plans.append(body.plan(state(i), 18))
        got.append(body.pad(state(i)))
    ok["a match ended while away: 18 frames at rest, then its own"] = \
        got[:18] == [NONE] * 18 and len(set(got[18:])) > 1 and \
        body.missed == 0
    ok["  and nothing wrong said %s" % body.errors] = not body.errors
    ok["  and its pads in their places"] = all(
        got[i + j] == p for i, plan in enumerate(plans)
        for j, p in enumerate(plan) if i + j < 60)
    body.played(NONE, state(60))      # and one ended on its first frame
    body.reset()
    body.played(NONE, state(0))       # one that begins away
    body.again(state(1))
    got = [body.pad(state(i)) for i in range(1, 40)]
    ok["a match that begins away"] = not body.errors and \
        body.missed == 0 and got[:17] == [NONE] * 17
    at[0] = "closing"
    body.close()
    signal.alarm(0)
    for k, v in ok.items():
        print("ok  " if v else "FAIL", k)
    print("OK" if all(ok.values()) else "FAIL")
    sys.exit(not all(ok.values()))


if __name__ == "__main__":
    main()
