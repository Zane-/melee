"""A pilot choosing among its futures in one live game at 60 frames a
second: what it costs, and that no frame waits (tools/melee_pilot/choose.py).

    [CUDA_VISIBLE_DEVICES= JAX_PLATFORMS=cpu] PY -I
        tests/pilot/choose_live.py MODEL
        [--k 16] [--every 5] [--ahead 27] [--guess hold]
        [--seconds 30] [--against fox] [--fps 60]

The game and the model that stands in for the person run here, the pilot in
a process of its own, as the policy server is.
"""
import argparse
import json
import multiprocessing as mp
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools", "melee_pilot"))
os.environ.setdefault("MELEE_HEADLESS", os.path.join(
    ROOT, "build", "native", "melee_headless"))
import paths                                             # noqa: E402,F401
import numpy as np                                       # noqa: E402

GOALS = [dict(gap=[40, 55]), dict(stance="dash_dance"),
         dict(gap=[25, 40], stance="dash_dance"), None,
         dict(commit="go", move="nair")]


def pilot(conn, o):
    import arena
    import choose
    import copies
    import model as M
    p = M.load(o.model, 0.5)
    other = M.load(o.other) if o.guess == "model" else p
    mind = choose.Mind(p, other, 1, o.k, o.every, o.ahead, 3.0, o.guess)

    class Asked:                    # the live game, asked over the pipe
        def _cmd(self, text):
            conn.send(("ask", text))
            return conn.recv()
    # every call compiled before the match: on copies of another game
    with arena.Table(1, "fox", o.against, seed=1) as t:
        c = copies.Copies(t.g[0], o.k)
        for _ in range(20):
            mind.saw(t.p[:1], np.zeros(1, arena.RAW))
            mind.step([GOALS[0]])
        for g in GOALS[:3]:
            mind.think(c.play, [g])
            c._home()
        c.close()
    mind.again()
    conn.send(("ready", None))
    first = conn.recv()
    s = time.perf_counter()
    c = copies.Copies(Asked(), o.k)
    made = (time.perf_counter() - s) * 1e3
    x = choose.Live(mind, c, first)
    conn.send(("on", None))
    while True:
        m = conn.recv()
        if m is None:
            break
        x.frame(*m)
        conn.send(("pad", tuple(x.pad().tolist())))
    x.close()
    conn.send(("done", dict(times=x.times, lags=x.lags, late=x.late,
                            apart=x.apart, error=x.error, made=made)))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("model")
    a.add_argument("--k", type=int, default=16)
    a.add_argument("--every", type=int, default=5)
    a.add_argument("--ahead", type=int, default=27)
    a.add_argument("--guess", default="hold")
    a.add_argument("--seconds", type=float, default=30)
    a.add_argument("--fps", type=float, default=60)
    a.add_argument("--against", default="fox")
    a.add_argument("--other", default="fox_d18_imitation_v3")
    o = a.parse_args()
    conn, there = mp.get_context("spawn").Pipe()
    q = mp.get_context("spawn").Process(target=pilot, args=(there, o),
                                        daemon=True)
    q.start()
    # (the stand-in for the person never on the graphics card)
    os.environ["JAX_PLATFORMS"], os.environ["CUDA_VISIBLE_DEVICES"] = \
        "cpu", ""
    import accept
    import arena
    import model as M

    def hear(want):
        while True:
            assert conn.poll(60), "no word from the pilot"
            k, v = conn.recv()
            if k == "ask":
                s = time.perf_counter()
                conn.send(t.g[0]._cmd(v))
                asked.append((time.perf_counter() - s) * 1e3)
                continue
            assert k == want, k
            return v
    asked = []
    with arena.Table(1, "fox", o.against, seed=3) as t:
        you = arena.Agent(M.load(accept.OTHER[o.against]), 1, strength=None)
        for _ in range(3):
            you.step(*t.see(1))
        hear("ready")
        load0 = os.getloadavg()[0]
        conn.send(t.p[0].copy())
        hear("on")
        frames, busy, answer, mine = int(o.seconds * o.fps), [], [], \
            np.zeros(1, arena.RAW)
        rec, goal, at = [], None, time.perf_counter()
        for f in range(frames):
            s = time.perf_counter()
            goal = GOALS[f // 180 % len(GOALS)]
            theirs = you.step(*t.see(1))
            m = mine.copy()
            t.run(m[None], theirs[None])
            rec.append(t.p[0].copy())
            u = time.perf_counter()
            conn.send((t.p[0], tuple(m[0].tolist()),
                       tuple(theirs[0].tolist()), goal))
            mine[0] = hear("pad")
            answer.append((time.perf_counter() - u) * 1e3)
            busy.append((time.perf_counter() - s) * 1e3)
            at += 1 / o.fps
            time.sleep(max(0, at - time.perf_counter()))
        behind = time.perf_counter() - at
        conn.send(None)
        r = hear("done")
        q.join(10)
    assert not r["error"], r["error"]
    of = {k: [round(float(np.percentile([x.get(k, 0) for x in r["times"]],
                                        p)), 1) for p in (50, 99)]
          for k in r["times"][0]}
    print(json.dumps(dict(
        k=o.k, every=o.every, ahead=o.ahead, guess=o.guess, frames=frames,
        choices=len(r["times"]), choice_ms_p50_p99=of,
        frames_a_choice_took=[int(np.percentile(r["lags"], p))
                              for p in (50, 99, 100)],
        late_pads=r["late"], copies_apart=r["apart"],
        copies_made_ms=round(r["made"], 1),
        fork_in_the_live_game_ms=round(max(asked), 1),
        answer_ms_p99=round(float(np.percentile(answer, 99)), 2),
        frame_ms_p50_p99=[round(float(np.percentile(busy, p)), 1)
                          for p in (50, 99)],
        behind_s=round(behind, 2), load=[round(load0, 1), round(
            os.getloadavg()[0], 1)])))
    print("OK" if not r["late"] and not r["apart"] else "FAIL")


if __name__ == "__main__":
    main()
