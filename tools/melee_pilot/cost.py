"""What steering one live game costs: the time to play 16 futures of a pilot
told a goal ahead and choose (players.Steered), which must be done every 10
frames (167 ms).

    PY -I tools/melee_pilot/cost.py MODEL [--choices 40] [--futures 16]
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("XLA_PYTHON_CLIENT_PREALLOCATE", "false")
import paths                                             # noqa: E402,F401
import numpy as np                                       # noqa: E402


def main():
    import arena
    import model as M
    import players
    a = argparse.ArgumentParser()
    a.add_argument("model")
    a.add_argument("--choices", type=int, default=40)
    a.add_argument("--futures", type=int, default=16)
    o = a.parse_args()
    k = o.futures
    with arena.Table(1, "fox", "fox", seed=6900, copies=k) as t:
        p = players.Steered(t, M.load(o.model), M.load(
            "fox_d18_imitation_v3"), 6900, k=k, strength=3.0)
        g, took = [dict(gap=[40, 55], stance="dash_dance")], []
        for i in range(o.choices + 3):
            s = time.perf_counter()
            p.run(g, lambda: None)
            took.append((time.perf_counter() - s) * 1000)
    took = np.array(took[3:])
    print(json.dumps(dict(
        futures=k, choices=len(took), frames_each=10, budget_ms=167,
        ms_half=round(float(np.median(took)), 1),
        ms_p99=round(float(np.percentile(took, 99)), 1),
        load=os.getloadavg())))


if __name__ == "__main__":
    main()
