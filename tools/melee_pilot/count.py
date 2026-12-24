"""How many examples each goal value has: labelled segments of the training
split in one pass, before parts are left out at random.

    PY -I tools/melee_pilot/count.py [--every N] [--jobs N] [--data B,B]
"""
import argparse
import collections
import concurrent.futures as cf
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402,F401
import numpy as np                                       # noqa: E402

import goals as G                                        # noqa: E402
import loader                                            # noqa: E402


def part(job):
    k, jobs, every, data = job
    G.DROPPED = set()          # (counted all the same)
    games = loader.Games("train", data)
    c = collections.Counter()
    for i in range(k * every, len(games), jobs * every):
        me, them, _ = games.read(i)
        out = []
        G.label(G.Events(me, them), np.random.default_rng(i), blanks=False,
                out=out)
        c["sides"] += 1
        c["segments"] += len(out)
        for _, _, v, _, _ in out:
            for name, x in G.read(v).items():
                c[name if name == "gap" else "%s %s" % (name, x)] += 1
    return c


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--every", type=int, default=1)
    a.add_argument("--jobs", type=int, default=12)
    a.add_argument("--data")
    o = a.parse_args()
    data = o.data.split(",") if o.data else None
    c = {}
    for s, names in (("stance", G.STANCES), ("commit", G.COMMITS),
                     ("move", G.MOVES)):
        c.update({"%s %s" % (s, n): 0 for n in names})
    with cf.ProcessPoolExecutor(o.jobs) as ex:
        for got in ex.map(part, [(k, o.jobs, o.every, data)
                                 for k in range(o.jobs)]):
            for k, v in got.items():
                c[k] = c.get(k, 0) + v
    short = [k for k, v in c.items() if v < 10000 and " " in k]
    print(json.dumps(dict(every=o.every, short=short, counts=dict(
        sorted(c.items(), key=lambda x: -x[1]))), indent=1))


if __name__ == "__main__":
    main()
