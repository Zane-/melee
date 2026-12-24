"""Check 2 of one run (docs/ai/fox-pilot.md): its three parts, and the
verdict.

    PY -I tools/melee_pilot/check2.py RUN [--practice]

Reads runs/RUN/latest.pkl; writes checks/RUN.json. --practice: fewer
moments on other seeds (2000s), so a try never sees the check's own.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths                                             # noqa: E402
import respond                                           # noqa: E402

STRENGTHS = (1.0, 1.5, 2.0, 3.0)


def start(script, *a):
    return subprocess.Popen([sys.executable, "-I", os.path.join(
        HERE, script)] + [str(x) for x in a], stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True)


def read(p):
    out = p.communicate()[0]
    assert p.returncode == 0, "%s failed" % " ".join(p.args)
    return out


def moments(model, strengths, seed, count, at_once=4):
    """{strength: [rows]}, both opponents, a process each."""
    jobs = [(s, k) for s in strengths for k in range(2)]
    got = {s: [] for s in strengths}
    for i in range(0, len(jobs), at_once):
        ps = [(s, start("respond.py", model, "--strength", s, "--against",
                        respond.OPPONENTS[k].split("_")[0], "--seed", seed,
                        "--moments", count, "--each"))
              for s, k in jobs[i:i + at_once]]
        for s, p in ps:
            got[s] += json.loads(read(p).strip().split("\n")[-1])["each"]
    return got


def main():
    a = argparse.ArgumentParser()
    a.add_argument("run")
    a.add_argument("--practice", action="store_true")
    o = a.parse_args()
    model = os.path.join(paths.HOME, "runs", o.run, "latest.pkl")
    tune, final, n = (2000, 2500, 60) if o.practice else (1000, 5000, 200)
    out = dict(run=o.run, practice=o.practice)

    def say(k, v):
        out[k] = v
        print(json.dumps({k: v}), flush=True)

    say("losses", json.loads(read(start(
        "losses.py", model, "--sides", 256 if o.practice else 1024))))
    t = {s: respond.summary(r) for s, r in moments(
        model, STRENGTHS, tune, n // 2).items()}
    say("tuning", t)
    best = max(STRENGTHS, key=lambda s: t[s]["go"] - t[s]["hold"])
    say("strength", best)
    r = moments(model, sorted({1.0, best}), final, n)
    say("told", {s: dict(respond.summary(x), against={
        m: respond.summary([y for y in x if y["against"] == m])
        for m in {y["against"] for y in x}}) for s, x in r.items()})
    root = os.path.dirname(os.path.dirname(HERE))
    p = subprocess.run([
        os.path.expanduser("~/Projects/melee/.venv/bin/python"), "-u",
        os.path.join(root, "tests", "pilot", "script_goals.py"), model,
        "--seconds", "20" if o.practice else "60", "--strength", str(best)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        timeout=240)
    lines = p.stdout.strip().split("\n")
    say("end_to_end", dict(ok=lines[-1] == "OK", said=lines[-2:]))
    g, told = out["losses"]["goal_frames"], out["told"][best]
    say("passed", dict(
        right_goals_help=g["right_minus_blank"] < 0 and g["right95"][1] < 0,
        scrambled_do_not=g["scrambled_minus_blank"] >= 0,
        go_twice_hold=bool(told["go"] > 0 and
                           told["go"] >= 2 * told["hold"]),
        end_to_end=out["end_to_end"]["ok"]))
    d = os.path.join(paths.HOME, "checks")
    os.makedirs(d, exist_ok=True)
    json.dump(out, open(os.path.join(d, o.run + (
        "-practice" if o.practice else "") + ".json"), "w"), indent=1)
    print("PASSED" if all(out["passed"].values()) else "NOT PASSED")


if __name__ == "__main__":
    main()
