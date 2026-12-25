"""The pilot through policy_server.py, asked frame by frame in a real game:
peek, a goal changed, a goal that cannot be read, and the time of an answer.

    . ~/Projects/melee/.venv/bin/activate
    CUDA_VISIBLE_DEVICES= JAX_PLATFORMS=cpu python -u tests/pilot/server.py RUN.pkl
        [--frames 900]
"""
import argparse
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools", "melee_native"))
from native import BUTTONS, Native                       # noqa: E402

PY = os.path.expanduser("~/Games/Melee/slippi-ai/venv/bin/python")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("model")
    a.add_argument("--frames", type=int, default=900)
    a.add_argument("--strength", default="3")
    o = a.parse_args()
    env = dict(os.environ)
    n = Native(exe=os.path.expanduser("~/melee-training/bin/melee_headless"),
               disc=os.path.expanduser("~/Projects/melee/build/disc"))
    s = subprocess.Popen(
        [PY, os.path.join(ROOT, "tools/melee_actor/policy_server.py")],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, env=env)

    def ask(**m):
        s.stdin.write(json.dumps(m) + "\n")
        s.stdin.flush()
        return json.loads(s.stdout.readline())
    ok = {}
    try:
        n.start("marth", "fox", seed=3)
        got = ask(load="pilot:%s:%s" % (os.path.abspath(o.model),
                                        o.strength), port=1, opponent=0)
        assert got.get("ready"), got
        pads, seen, took = [], [], []
        for f in range(o.frames):
            goal = {"stance": "dash_dance", "gap": [40, 60],
                    "commit": "hold"} if f // 120 % 2 == 0 else \
                {"commit": "go", "move": "nair"}
            if f == 50:
                goal = {"stance": "moonwalk"}
            t = time.perf_counter()
            r = ask(frame=dict(p=n.state()["p"][:2], pads=[None, None]),
                    goal=goal, peek=99)
            took.append((time.perf_counter() - t) * 1000)
            if f in (50, 51):
                ok["a bad goal said, frame %d" % f] = \
                    ("goal_error" in r) == (f == 50)
            pads.append(r["pad"])
            seen.append(r["next"])
            p = n.h.pads[1]
            q = r["pad"]
            p["buttons"] = sum(BUTTONS[b] for b in q["buttons"])
            p["lx"], p["ly"] = (round(v * 127) for v in q["stick"])
            p["cx"], p["cy"] = (round(v * 127) for v in q["cstick"])
            p["lt"] = int(q["l"] * 255)
            n._dirty.add(1)
            n.step()
        ok["17 pads ahead"] = all(len(x) == 17 for x in seen)
        ok["each came out as it was peeked, goal changes and all"] = all(
            seen[f] == pads[f + 1:f + 18] for f in range(o.frames - 18))
        ok["it plays"] = sum(p != pads[0] for p in pads) > o.frames / 3
        took = sorted(took[60:])
        print(json.dumps({k: round(took[int(len(took) * q)], 2) for k, q in (
            ("p50_ms", .5), ("p99_ms", .99), ("most_ms", .9999))}))
    finally:
        s.kill()
        n.close()
    for k, v in ok.items():
        print("ok  " if v else "FAIL", k)
    print("OK" if all(ok.values()) else "FAIL")
    sys.exit(not all(ok.values()))


if __name__ == "__main__":
    main()
