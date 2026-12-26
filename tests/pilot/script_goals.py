"""The pilot in the native build, told what to do by a script, at the
console's speed: check 2's third part.

    python -u tests/pilot/script_goals.py RUN.pkl [--seconds 60] [--fast]
        [--strength S] [--time]

The project's Python; the pilot in slippi-ai's, through policy_server.py.
Fox (port 1) is the pilot, played by script.Opponent: dash dance out of
range and hold until the player comes in or two seconds pass, then go with a
nair. The player (port 0), a Marth, walks to and fro. Paced to 60 frames a
second: every frame must have its answer.
"""
import argparse
import collections
import json
import os
import select
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
for d in ("tools", "tools/melee_native", "tools/melee_client"):
    sys.path.insert(0, os.path.join(ROOT, d))

from native import Native                                # noqa: E402
from melee_engine.pilot import Pilot                     # noqa: E402
from melee_engine.script import Opponent, problems       # noqa: E402

SPEC = dict(loop=True, script=[
    {"do": "pilot", "stance": "dash_dance", "gap": [40, 60],
     "commit": "hold",
     "until": {"any": [{"distance": [0, 35]}, {"after": 120}]}},
    {"do": "pilot", "commit": "go", "move": "nair", "for": 70}])


def main():
    a = argparse.ArgumentParser()
    a.add_argument("model")
    a.add_argument("--seconds", type=float, default=60)
    a.add_argument("--fast", action="store_true")
    a.add_argument("--strength", type=float)
    a.add_argument("--age", type=float,
                   help="as Pilot's (default: as the model's file says, how "
                   "the speed row was taken)")
    a.add_argument("--time", action="store_true",
                   help="time each decision, from asked to answered")
    o = a.parse_args()
    assert problems(SPEC) == [], problems(SPEC)
    home = os.path.expanduser("~/melee-training/bin/melee_headless")
    main_ = os.path.expanduser("~/Projects/melee/build/disc")
    n = Native(exe=os.environ.get("MELEE_HEADLESS", home),
               disc=os.environ.get("MELEE_DISC", main_))
    body = None
    try:
        n.start("marth", "fox", seed=3)
        body = Pilot(o.model, port=1, target=0, strength=o.strength,
                     age=o.age)
        opp = Opponent(None, 1, 0, SPEC, seed=1, pilot=body)
        assert opp.sense.react == 0, "the script still waits to react"
        answered = []
        frames, late, took, states = int(o.seconds * 60), 0, [], \
            collections.Counter()
        t0 = time.perf_counter()
        for f in range(frames):
            due = t0 + f / 60
            if not o.fast:
                now = time.perf_counter()
                if now < due:
                    time.sleep(due - now)
            s = time.perf_counter()
            body.wait = 0.0 if f > 60 and not o.fast else 1.0
            raw = opp.pad(n.state())
            if o.time:
                # until the answer to this frame's question is here
                q = time.perf_counter()
                body.bot._buf = body.bot._buf or b""
                while b"\n" not in body.bot._buf:
                    line = select.select([body.bot.p.stdout], [], [], 1)[0]
                    assert line, "no answer in a second"
                    body.bot._buf += os.read(body.bot.p.stdout.fileno(),
                                             65536)
                answered.append(time.perf_counter() - q)
            p = n.h.pads[1]
            p["buttons"], p["lx"], p["ly"], p["cx"], p["cy"], p["lt"], \
                p["rt"] = raw
            n._dirty.add(1)
            n.pad(0, stick=((0.5 if f // 90 % 2 else -0.5), 0))
            n.step()
            if f == 60:
                body.missed = 0
            took.append(time.perf_counter() - s)
            late += took[-1] > 1 / 60
            states[n.state()["p"][1]["state"]] += 1
        took.sort()
        out = dict(frames=frames, seconds=round(time.perf_counter() - t0, 2),
                   frames_without_an_answer=body.missed,
                   frames_over_16ms=late,
                   steps=dict(collections.Counter(
                       w for _, w in opp.trace if w.startswith("do"))),
                   goes=opp.begun // 2, different_states=len(states),
                   most=states.most_common(8))
        if answered:
            z = sorted(answered[60:])
            out["decision_ms"] = {k: round(z[int(len(z) * q)] * 1000, 2)
                                  for k, q in (("half", .5), ("p99", .99),
                                               ("p999", .999))}
        print(json.dumps(out))
        assert opp.begun >= frames // 300, "the script did not go on"
        assert len(states) >= 10, "Fox hardly moved"
        assert body.missed == 0, "frames without an answer"
        print("OK")
    finally:
        if body:
            body.close()
        n.close()


if __name__ == "__main__":
    main()
