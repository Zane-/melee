"""ModelBody (tools/melee_engine/pilot.py) in the native game, 60 frames a
second: the pilot, with another taking the fighter now and then.

    . ~/Projects/melee/.venv/bin/activate
    CUDA_VISIBLE_DEVICES= JAX_PLATFORMS=cpu python -u tests/pilot/body.py RUN.pkl
        [--seconds 30] [--driver hybrid.py] [--live] [--choose]

--driver: the engine side's own Driver (its file), with a stand-in for the
search, instead of this file's turns.
"""
import argparse
import importlib.util
import json
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
for d in ("tools", "tools/melee_native", "tools/melee_client"):
    sys.path.insert(0, os.path.join(ROOT, d))
from native import Native                                # noqa: E402
from melee_engine.pilot import ModelBody                 # noqa: E402

GOALS = ({"stance": "dash_dance", "gap": [40, 60], "commit": "hold"},
         {"commit": "go", "move": "nair"}, None)


class Other:
    """Stands in for the search: presses the plan it was given, then its
    own (a shield, a jump, a tilt)."""
    port, target, react, KIND = 1, 0, 12, "fox"

    def __init__(self):
        self.think, self.plan, self.n = self, [], 0
        self.rng = random.Random(4)

    def lead_for(self, kind):
        return 18

    def take_over(self, plan):
        self.plan, self.n = [tuple(p) for p in plan], 0
        assert len(self.plan) == 18, self.plan

    def pad(self, st, their=None):
        self.n += 1
        if self.plan:
            return self.plan.pop(0)
        return self.rng.choice([(0x40, 0, 0, 0, 0, 255, 0),
                                (0x400, 80, 0, 0, 0, 0, 0),
                                (0x100, 40, 0, 0, 0, 0, 0)]) \
            if self.n % 5 == 0 else (0,) * 7

    def at_rest(self):
        return True

    def let_go(self):
        pass

    def follow(self, raw, their):
        pass

    def close(self):
        pass


def main():
    a = argparse.ArgumentParser()
    a.add_argument("model")
    a.add_argument("--seconds", type=float, default=30)
    a.add_argument("--driver")
    a.add_argument("--wait", type=float, default=0.005,
                   help="with --live: seconds a pad may take")
    a.add_argument("--live", action="store_true",
                   help="as the client: a pad may take --wait, a plan nothing; "
                   "a plan is asked on every frame of its own, a handback's "
                   "too")
    a.add_argument("--choose", action="store_true",
                   help="look-ahead for the goals of a distance or a stance "
                   "(this checkout's own build)")
    a.add_argument("--often", action="store_true",
                   help="taken for 1 to 30 frames, 1 to 60 frames apart")
    o = a.parse_args()
    n = Native(exe=os.path.join(ROOT, "build/native/melee_headless")
               if o.choose else
               os.path.expanduser("~/melee-training/bin/melee_headless"),
               disc=os.path.expanduser("~/Projects/melee/build/disc"))
    ok, took, after, body = {}, [], [], None
    try:
        n.start("marth", "fox", seed=3)
        body = ModelBody(GOALS[0], os.path.expanduser(o.model),
                         game=n if o.choose else None)
        other, driver = Other(), None
        if o.driver:
            spec = importlib.util.spec_from_file_location("hybrid", o.driver)
            hy = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(hy)
            driver = hy.Driver(body, other, hy.Meeting(1, 0, 12, 85))
        body.wait, plans, played, away = 1.0, {}, {}, 0
        if o.live:
            body.wait, body.plan_wait = o.wait, 0.0
        whose, backs, gone = [], 0, 0
        turns, take = random.Random(11), 70
        frames = int(o.seconds * 60)
        t0 = time.perf_counter()
        for f in range(frames):
            time.sleep(max(0.0, t0 + f / 60 - time.perf_counter()))
            st = n.state()
            body.goal = GOALS[f // 100 % 3]
            s = time.perf_counter()
            if driver:
                was = driver.engine
                raw = driver.pad(st)
                if o.live and not driver.engine:
                    # (as script.py asks, after the pad)
                    body.plan(st, 18)
                if was and not driver.engine:
                    backs += 1
                    after.append((time.perf_counter() - s) * 1000)
                away = driver.engine
            else:
                back = False
                if away == 0 and (f == take if o.often else f % 150 == 70):
                    # taken for 20 to 80 frames; the plan is played first
                    away = random.Random(f).randrange(20, 80)
                    if o.often:
                        away = turns.randrange(2, 32)
                        take = f + away + turns.randrange(0, 60)
                    other.take_over(body.plan(st, 18))
                if away:
                    away -= 1
                    if away == 0:
                        body.again(st)
                        back, backs = True, backs + 1
                if away:
                    raw = other.pad(st)
                    body.played(raw, st)
                else:
                    if o.live or f % 7 == 0 and not any(whose[-6:]) and \
                            not back:
                        plans[f] = body.plan(st, 18)
                    raw = body.pad(st)
                    if back:
                        after.append((time.perf_counter() - s) * 1000)
            took.append((time.perf_counter() - s) * 1000)
            whose.append(bool(away))
            played[f] = tuple(raw)
            p = n.h.pads[1]
            p["buttons"], p["lx"], p["ly"], p["cx"], p["cy"], p["lt"], \
                p["rt"] = raw
            n._dirty.add(1)
            # to and fro, and back in from near the edge
            x = st["p"][0]["x"]
            go = -1 if x > 45 else 1 if x < -45 else \
                1 if f // 90 % 2 else -1
            gone += abs(x) > 85
            n.pad(0, stick=(0.6 * go, 0))
            n.step()
        good = bad = 0
        for f, plan in plans.items():
            while o.live and plan and plan[-1] == (0,) * 7:
                plan = plan[:-1]  # not decided or not come yet
            for i, q in enumerate(plan):
                if f + i >= frames or whose[f + i]:
                    break
                good, bad = good + (played[f + i] == q), \
                    bad + (played[f + i] != q)
        if driver:
            print("held", json.dumps(getattr(driver.meeting, "held", None),
                                     default=str))
            print("turns", driver.turns)
            print("the player off the stage %d frames" % gone)
        if not driver:
            ok["a plan is what is then played (%d pads)" % good] = \
                good > 500 and bad == 0
        # (whose turn it is with --driver is the engine side's to say)
        ok["%d handbacks" % backs] = backs >= (1 if driver else 3)
        ok["no pad late (%d)" % body.missed] = body.missed == 0
        ok["nothing wrong said"] = not body.errors
        mine = [played[f] for f in range(frames) if not whose[f]]
        ok["it plays"] = len(set(mine)) > 30
        if o.choose:
            c = sorted(x["all"] for x in body.chose)
            print(json.dumps(dict(
                choices=len(c), choice_ms_p50=round(c[len(c) // 2], 1),
                choice_ms_p99=round(c[int(len(c) * .99)], 1),
                copies_made=body.copies, lost=body.lost)))
            ok["it chose (%d times)" % len(c)] = len(c) > frames / 60
            ok["the copies stayed the same game"] = \
                body.copies == 1 and not body.lost
        took.sort()
        after.sort()
        print(json.dumps(dict(
            frames=frames, seconds=round(time.perf_counter() - t0, 1),
            engine_frames=sum(whose),
            pad_ms_p50=round(took[len(took) // 2], 2),
            pad_ms_most=round(took[-1], 2),
            pad_ms_p99=round(took[int(len(took) * .99)], 2),
            handback_ms_p50=round(after[len(after) // 2], 2),
            handback_ms_most=round(after[-1], 2), errors=body.errors[:3])))
    finally:
        if body:
            body.close()
        n.close()
    for k, v in ok.items():
        print("ok  " if v else "FAIL", k)
    print("OK" if all(ok.values()) else "FAIL")
    sys.exit(not all(ok.values()))


if __name__ == "__main__":
    main()
