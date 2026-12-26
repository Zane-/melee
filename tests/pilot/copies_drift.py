"""Does a copy of a live game, given the pads the game read, stay the same
game (tools/melee_pilot/copies.py)? One copy, compared after every frame:
both fighters as the host describes them, the items, and the random seed.

    . .venv/bin/activate
    python -u tests/pilot/copies_drift.py [--seconds 60] [--headless]
        [--seed 1] [--plain] [--callers]

The window variant draws, on a virtual display; a copy draws nothing. The
two fighters press at random toward each other, so that they hit, grab and
launch one another. --plain: the copy is not told how a frame began, as
before 2026-12-26: it comes apart (seeds 1 and 2). --callers: who drew random numbers on the
first frame the seeds differ.
"""
import argparse
import collections
import json
import os
import random
import re
import select
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
for d in ("tools", "tools/melee_native"):
    sys.path.insert(0, os.path.join(ROOT, d))
import native                                            # noqa: E402
import window                                            # noqa: E402

A, B, X, Z, R = 0x100, 0x200, 0x400, 0x10, 0x20


class Copy:
    def __init__(self, n):
        with tempfile.TemporaryDirectory(prefix="melee-drift-") as d:
            i, o = os.path.join(d, "i"), os.path.join(d, "o")
            os.mkfifo(i), os.mkfifo(o)
            self.w, self.r = os.open(i, os.O_RDWR), os.open(o, os.O_RDWR)
            self.buf = b""
            n._cmd("engine fork %s %s" % (i, o))
            self.hear()

    def hear(self):
        while True:
            while b"\n" not in self.buf:
                assert select.select([self.r], [], [], 10)[0], "no reply"
                self.buf += os.read(self.r, 1 << 16)
            line, _, self.buf = self.buf.partition(b"\n")
            if line.startswith(b"@ "):
                assert not line.startswith(b"@ error"), line
                return line[2:].decode()

    def ask(self, text):
        os.write(self.w, (text + "\n").encode())
        return self.hear()

    def play(self, pads, began):
        words = " ".join("%x %d %d %d %d %d" % (
            tuple(p[:5]) + (max(p[5:]),)) for p in pads[:2])
        self.ask("play 1 %s%s" % (words, "" if began is None else
                                  " began %d %d" % tuple(began)))
        return json.loads(self.ask("state"))

    def close(self):
        os.close(self.w), os.close(self.r)


def person(rng, me, them, now):
    """A pad for a few frames: (frames, raw)."""
    to = 1 if them["x"] > me["x"] else -1
    if abs(me["x"]) > 75:
        to = -1 if me["x"] > 0 else 1
    s = lambda x, y=0: (int(127 * x), int(127 * y))
    kind = rng.choice(("dash", "dash", "jump", "aerial", "aerial", "smash",
                       "smash", "tilt", "grab", "special", "shield",
                       "wait"))
    x, y = {"special": s(0, rng.choice((-1, 0, 1)))}.get(kind, s(to))
    pad = dict(dash=(0,) + s(to) + (0, 0), jump=(X,) + s(to) + (0, 0),
               aerial=(0, 0, 0) + rng.choice((s(1), s(-1), s(0, 1),
                                              s(0, -1))),
               smash=(0, 0, 0) + rng.choice((s(to), s(0, 1), s(0, -1))),
               tilt=(A, int(40 * to), rng.choice((40, 0, -40)), 0, 0),
               grab=(Z, x, 0, 0, 0), special=(B, x, y, 0, 0),
               shield=(R, 0, 0, 0, 0), wait=(0,) * 5)[kind]
    k = rng.randint(4, 14) if kind in ("dash", "shield", "wait") else 3
    return now + k, pad + ((255 if kind == "shield" else 0), 0)


def differ(a, b, at=""):
    if isinstance(a, dict) and isinstance(b, dict):
        return [x for k in a for x in differ(a[k], b.get(k), at + "." + k)]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [x for i, (p, q) in enumerate(zip(a, b))
                for x in differ(p, q, "%s[%d]" % (at, i))]
    return [] if a == b else ["%s %s, in the copy %s" % (at, a, b)]


def names(exe, words):
    out = subprocess.run(["addr2line", "-f", "-e", str(exe)] + words,
                         capture_output=True, text=True).stdout.split("\n")
    return collections.Counter(out[0::2][:len(words)])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--plain", action="store_true")
    ap.add_argument("--callers", action="store_true")
    ap.add_argument("--knockouts", action="store_true",
                    help="140%% every five seconds: out at the top too")
    o = ap.parse_args()
    rng = random.Random(o.seed)
    if o.headless:
        n = native.Native(exe=os.path.join(
            ROOT, "build/native/melee_headless"), disc=os.path.join(
                ROOT, "build/disc"))
    else:
        n = window.Window(gpu=True, sound=False)
    exe = window.EXE if not o.headless else os.path.join(
        ROOT, "build/native/melee_headless")
    first, apart, t0 = {}, collections.Counter(), time.time()
    copy = None
    try:
        n.start("marth", "fox", seed=o.seed)
        copy = Copy(n)
        until = [(0, (0,) * 7)] * 2
        before = n.state()
        frames = int(o.seconds * 60)
        states, died = set(), collections.Counter()
        for f in range(frames):
            assert time.time() - t0 < 280, "too slow"
            p = before["p"]
            for i in (0, 1):
                if f >= until[i][0]:
                    until[i] = person(rng, p[i], p[1 - i], f)
                n.raw_pad(i, until[i][1])
            n.step()
            pads = n.pressed()
            st = n.state()
            mine = copy.play(pads, None if o.plain else pads[2])
            states.add(st["p"][1]["state"])
            for q, v in zip(st["p"], mine["p"]):
                if 6 <= q["state"] <= 10 and v["state"] == q["state"]:
                    # out, falling at the screen: placed by the drawing.
                    # All else is compared, and this too once it is back
                    v.update(x=q["x"], y=q["y"])
            wrong = [x for x in differ(st, mine)]
            for q in st["p"]:
                died[q["state"]] += q["state"] <= 10
            for x in wrong:
                k = "the random seed" if x.startswith(".rng") else \
                    "percent alone" if all(
                        "percent" in y or ".rng" in y for y in wrong) else \
                    "the fighters or items"
                apart[k] += 1
                if k not in first:
                    first[k] = (f, wrong[:4])
                    if k == "the random seed" and o.callers:
                        live, dark = (c.split() for c in (
                            n._cmd("rng"), copy.ask("rng")))
                        print("drew in the game:", dict(names(exe, live)))
                        print("drew in the copy:", dict(names(exe, dark)))
            real = [x for x in wrong if ".rng" not in x]
            if real and not all("percent" in x for x in real):
                copy.close()           # a new one, and on
                copy = Copy(n)
                apart["copies made anew"] += 1
            before = st
            if o.knockouts and f % 300 == 299 and all(
                    q["state"] > 13 for q in st["p"]):
                copy.close()       # (told to the game alone: copied anew)
                for i in (0, 1):
                    n.place(i, -12 + 24 * i, 0, 1 - 2 * i, percent=140)
                copy, before = Copy(n), n.state()
        print(json.dumps(dict(frames=frames, states=len(states),
                              apart=dict(apart),
                              frames_out={k: v for k, v in died.items()
                                          if v},
                              seconds=round(time.time() - t0, 1))))
        for k, (f, x) in first.items():
            print("first apart in %s: frame %d: %s" % (k, f, "; ".join(x)))
        ok = not apart
        print("OK" if ok else "FAIL")
    finally:
        if copy:
            copy.close()
        n.close()
    sys.exit(not ok)


if __name__ == "__main__":
    main()
