"""Fox recovering against the edgeguard (`fox-recovery-mixup`) in the native
client, at the console's speed, played by the engine's own recovery in place
of a person: a virtual display, no desktop.

    python -u tests/client/recovery.py [--gpu] [--still N] [--tries N]
        [--shots DIR] [--seed N]

`--still` tries of part 1 and `--tries` of part 2. The first three of part 2
are let go with nothing pressed: Fox is lost, and the coach comes up. After
them recover.Pilot flies him, thinking in copies of the game beside it as
the opponent does. Checked: the tutorial, the start of every try, each
verdict against where Fox really was, the coach, the opponent's tables, and
what the interface said. Printed: tables too late to be used, and how the
frames came.
"""
import argparse
import collections
import os
import random
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import drill_smoke as smoke  # noqa: E402
from drill_smoke import check, client, courses, window  # noqa: E402
from melee_engine import recover as RC  # noqa: E402
from melee_engine import recoveries as RV  # noqa: E402
from melee_engine import sense as S  # noqa: E402
from melee_engine.fork import InFork  # noqa: E402

DRILL = "fox-recovery-mixup"
FELL = 3                      # tries of part 2 with nothing pressed
SLOW = 0.0187                 # s: a frame 2 ms or more late (16.7 ms each)
KEYS = ("buttons", "lx", "ly", "cx", "cy", "lt", "rt")


class Flyer(smoke.Player):
    """The person: smoke.Player for the cards and the way out, a recovery's
    pads while a try goes on."""

    BUDGET = 400000

    def __init__(self, c, w, tries, still, shots=None):
        super().__init__(c, w, tries)
        self.still, self.shots = still, shots
        self.off = False          # the pad is ours, not the keyboard's
        self.pilot = None
        self.at = None
        self.rows, self.row = [], None
        self.took, self.saw = [], set()

    def picture(self, game, name):
        if self.shots and name not in self.saw:
            self.saw.add(name)
            game.shot(os.path.join(self.shots, name + ".png"))

    def ours(self, game, on):
        if on != self.off:
            self.off = on
            game.live(0, "off" if on else "keyboard")

    def __call__(self, game, frame):
        done = len(self.c.results_now()) + len(self.skipped)
        fly = frame >= 0 and self.started and self.leaving is None and \
            done < self.tries
        self.ours(game, fly and not self.release)
        super().__call__(game, frame)
        if not fly:
            self.at = None
            if frame == -6 and len(self.cards) in (1, 5):
                self.picture(game, "card%d" % len(self.cards))
            if frame == -4 and self.since > 2:
                self.picture(game, "coach")
            return
        now = time.perf_counter()
        if self.at is not None:
            self.took.append(now - self.at)
        self.at = now
        if self.off:
            self.fly(game, done)

    def begin(self, game, done):
        d, st = self.c.session.d, game.state()["p"]
        self.pilot = None
        self.row = dict(
            at=done, part=d.part_index, kind="fly", guards=[],
            name=d.scenario()["name"], ledge=False, hit=False,
            start=d.launched or {}, percent=st[0]["percent"],
            state=st[0]["state"], op=(st[1]["percent"], bool(st[1]["air"])))
        self.rows.append(self.row)
        part2 = sum(r["part"] == 1 for r in self.rows)
        if d.part_index == 1 and part2 <= FELL:
            self.row["kind"] = "nothing"

    def fly(self, game, done):
        if self.row is None or self.row["at"] != done:
            self.begin(game, done)
        row, st = self.row, game.state()
        me, op = st["p"][0], st["p"][1]
        if me is None or op is None:
            return
        body = self.c.session.d.op_script
        guard = getattr(getattr(body, "cur", None), "guard", None)
        if guard is not None and guard not in row["guards"]:
            row["guards"].append(guard)
        row["hit"] = row["hit"] or me["percent"] > row["percent"]
        if self.n == 12:
            self.picture(game, "start-part%d" % (row["part"] + 1))
        if op["state"] in S.LEDGE and row["part"] == 1:
            row["ledge"] = True
            self.picture(game, "guard-on-the-ledge")
        if row["kind"] == "nothing":
            game.pad(0)
            return
        if self.pilot is None:
            self.pilot = RC.Pilot(
                InFork(game), 0, 1, rng=random.Random(done * 31 + 7),
                react=15, half=abs(game.ledge()[0]), memory={}, char="fox")
        their = tuple(game.h.pads[1][k] for k in KEYS)
        RV.set_pad(game, 0, RV.NONE if self.pilot.done
                   else self.pilot.pad(st, their))

    def verdict(self, game, result):
        """A try was judged: where Fox is as it is said."""
        if self.row is None:
            return
        me = game.state()["p"][0]
        stands = me is not None and me["state"] > 13 and not me["air"]
        self.row.update(good=bool(result["success"]), stands=stands,
                        words=result["words"])
        if self.pilot is not None:
            self.pilot.stop()
            self.pilot = None


def gap(path):
    """The coach card's empty columns between "How to fix it" and its words
    (a 1280 by 720 picture): the longest run past the green edge."""
    w, h = 1280, 720
    raw = subprocess.run(["magick", path, "-resize", "%dx%d!" % (w, h),
                          "-depth", "8", "rgb:-"], check=True,
                         capture_output=True).stdout

    def pixel(x, y):
        return raw[3 * (y * w + x):3 * (y * w + x) + 3]
    near = [(x, y) for x in range(w // 4) for y in range(h // 2, h)
            if all(abs(a - b) < 12 for a, b in
                   zip(pixel(x, y), (0x22, 0xB8, 0xA0)))]
    if not near:
        return 0
    tall = collections.Counter(p[0] for p in near)
    x = max(at for at, n in tall.items() if n == max(tall.values()))
    rows = [y for at, y in near if at == x]
    low, high = min(rows), max(rows)
    best = run = 0
    inked = False
    for at in range(x + 4, x + 260):
        if all(min(pixel(at, y)) > 235
               for y in range(low + 6, high - 5)):
            run += 1
            best = max(best, run) if inked else 0
        else:
            inked, run = True, 0
    return best


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--still", type=int, default=2)
    ap.add_argument("--tries", type=int, default=6)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--shots", help="a directory for pictures (not the "
                                    "repository)")
    ap.add_argument("--gpu", action="store_true")
    args = ap.parse_args()
    random.seed(args.seed)
    if args.shots:
        os.makedirs(args.shots, exist_ok=True)
    w = c = None

    def frames(n):
        for _ in range(n):
            c.frame()

    def tap(key, after=6):
        w.key(key)
        frames(2)
        w.key(key, False)
        frames(after)

    try:
        w = window.Window(window=(1280, 720), gpu=args.gpu)
        w.step(30)
        print("drawn by: %s" % "; ".join(
            x.strip()[:120] for x in w.log if "dapter" in x or
            "llvmpipe" in x or "enderer" in x)[:400], flush=True)
        if not args.gpu and not any("llvmpipe" in x for x in w.log):
            raise RuntimeError("not drawn in software: stopped")
        c = client.Client(w, source="keyboard", out=tempfile.mkdtemp(
            prefix="melee-ui-"), save=os.path.join(tempfile.mkdtemp(
                prefix="melee-client-"), "client.json"))
        c.settings["coach"], c.settings["delay"] = 3, 0
        w.delay(0)
        w.pace(True)
        frames(6)
        tap("x")
        tap("x")
        frames(6)
        for _ in range(4):
            if c.screen == "hub" and DRILL in [
                    d["id"] for d in c.course["parts"][
                        courses.PARTS[int(c.hub_at[1:])]]]:
                break
            tap("Right")
        part = courses.PARTS[int(c.hub_at[1:])] if c.screen == "hub" \
            else None
        tap("x")
        for _ in range(40):
            if c.drills()[c.row[c.part]]["id"] == DRILL:
                break
            tap("Down")
        check("the drill opens from Fox's course, Defense",
              part == "Defense" and
              c.drills()[c.row[c.part]]["id"] == DRILL, str(part))
        p = Flyer(c, w, args.still + args.tries, args.still, args.shots)
        told = []
        show, say = c.show_result, c.banner_say

        def counted(result, results):
            told.append(dict(result))
            p.verdict(w, result)
            print("   try %d: %s (%s)" % (len(told), result["words"],
                                          result.get("scenario")),
                  file=sys.stderr, flush=True)
            show(result, results)
            p.shown_at = p.calls
            if len(told) >= args.still and c.session.d.part_index == 0:
                c.session.d.set_part(1)

        def banner(word, text):
            if word == "Not counted":
                p.skipped.append(text)
            say(word, text)
        c.show_result, c.banner_say = counted, banner
        c.person = p
        w.key("x")
        for _ in range(400000):
            if c.screen != "drill" and p.leaving is not None:
                break
            c.frame()
            if told and getattr(p, "shown_at", None) and \
                    p.calls == p.shown_at + 6:
                p.picture(w, "verdict-%s" % (
                    "success" if told[-1]["success"] else "lost"))
        for key in smoke.KEYS:
            w.key(key, False)
        c.person, c.show_result, c.banner_say = None, show, say
        frames(6)

        subs = [x.get("sub", "") for x in p.cards]
        check("first open: the 4 lessons, then the first part's card",
              sum(s.startswith("LESSON") for s in subs) == 4 and
              any(s.startswith("PART 1 OF 2") for s in subs),
              "; ".join(s.replace("\n", " ") for s in subs))
        rows = [r for r in p.rows if "good" in r]
        two = [r for r in rows if r["part"] == 1]
        check("%d tries of part 1 and %d of part 2 judged" % (
            args.still, args.tries),
            len(rows) - len(two) >= args.still and
            len(two) >= args.tries, "%d, %d; not counted %s" % (
                len(rows) - len(two), len(two), p.skipped))
        wrong = [(r["at"], r["words"]) for r in rows
                 if r["good"] != r["stands"]]
        check("each verdict is where Fox was: standing, or lost",
              rows and not wrong, str(wrong[:3]))
        unclean = [r for r in p.rows if
                   abs(r["percent"] - r["start"].get("percent", -9)) > 12 or
                   r["state"] not in RC.DAMAGE or r["op"][0] > 0 or
                   r["op"][1]]
        check("each try begins clean: Fox knocked off at the damage drawn, "
              "the opponent unhurt on its feet", p.rows and not unclean,
              str([(r["at"], r["percent"], r["start"].get("percent"),
                    r["state"], r["op"]) for r in unclean[:3]]))
        check("nothing pressed: lost each time",
              not any(r["good"] for r in two if r["kind"] == "nothing"))
        check("the coach comes up after three misses in a row",
              len(p.coaches) >= 1, "%d times" % len(p.coaches))
        if args.shots and p.coaches:
            wide = gap(os.path.join(args.shots, "coach.png"))
            check("its \"How to fix it\" stands clear of the words",
                  wide >= 12, "%d pixels" % wide)
        guards = [g for r in two for g in r["guards"]]
        tables = sum(len(g.tables) for g in guards)
        late = sum(g.late for g in guards)
        flown = [r for r in two if r["kind"] == "fly"]
        check("the opponent guards the ledge", tables >= len(two) // 2 and
              any(r["ledge"] or r["hit"] for r in flown),
              "%d tables; on the ledge in %d of %d tries flown, a hit in "
              "%d" % (tables, sum(r["ledge"] for r in flown), len(flown),
                      sum(r["hit"] for r in flown)))
        print("   part 2, flown: back %s" % ", ".join("%s %d of %d" % (
            k, sum(r["good"] for r in flown if r["name"] == k), v)
            for k, v in sorted(collections.Counter(
                r["name"] for r in flown).items())))
        print("   tables too late: %d of %d" % (late, late + tables))
        t = sorted(p.took)
        if t:
            print("   %d frames of play: %.1f ms in the middle, 99 in 100 "
                  "within %.1f, the longest %.1f; %d more than 2 ms late "
                  "(%.2f%%), %d a whole frame" % (
                      len(t), 1000 * t[len(t) // 2],
                      1000 * t[int(len(t) * .99)], 1000 * t[-1],
                      sum(x > SLOW for x in t),
                      100.0 * sum(x > SLOW for x in t) / len(t),
                      sum(x > 2 / 60.0 for x in t)))
        think = getattr(c.session, "thinker", None) if c.session else None
        errors = list(getattr(think, "errors", []) or [])
        check("nothing wrong in an opponent's thinking", not errors,
              errors[0].strip().splitlines()[-1] if errors else "")
        check("back on the drill list", c.screen == "list", str(c.screen))
        bad = [line.strip()[:160] for line in w.log
               if "aurora" in line and ("warn" in line or "error" in line)]
        check("the interface raised no warnings", not bad,
              "; ".join(bad[:3]))
    finally:
        if w is not None:
            w.close()
        left = window.leftovers()
        check("nothing left running", not left, str(left))
    print("%d of %d checks passed" % (sum(smoke.checks), len(smoke.checks)))
    return 0 if all(smoke.checks) else 1


if __name__ == "__main__":
    sys.exit(main())
