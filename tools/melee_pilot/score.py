"""The acceptance tests from end to end (docs/ai/fox-pilot.md, "Scoring"):
the version by the written rule, the strength on tuning seeds, every row.

    ~/melee-training/bin/fpjob score PY -I tools/melee_pilot/score.py

Started again, it goes on: what is in scoring/ is not run again.
scoring/status.txt says where it is, scoring/table.json holds the results.
"""
import glob
import json
import os
import pickle
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths                                             # noqa: E402

PY = [sys.executable, "-I", "-u"]
OUT = os.path.join(paths.HOME, "scoring")
RUN = os.path.join(paths.HOME, "runs", "long")
SHARED = os.path.join(paths.HOME, "share", "fox_pilot_v1.pkl")
MOVES = ("nair", "aerial", "grab", "up_smash", "dash_attack", "shine",
         "other")
ROWS = ["gap", "stance:dash_dance", "stance:stand", "stance:shield", "hold",
        "go"] + ["move:" + m for m in MOVES] + ["sequence"]
MARK = dict(gap=.75, stance=.8, hold=.9, go=.8, move=.75, sequence=.6)
AGAINST = ("fox", "marth")
STRENGTHS, TUNE, SEED = (1.5, 2, 3, 4), 4000, 9000
lock = threading.Lock()


def say(what):
    with lock:
        os.makedirs(OUT, exist_ok=True)
        line = time.strftime("%F %T ") + what
        print(line, flush=True)
        with open(os.path.join(OUT, "status.txt"), "a") as f:
            f.write(line + "\n")


def run(name, args):
    """One script's JSON, once: kept as scoring/NAME.json."""
    at = os.path.join(OUT, name + ".json")
    if os.path.exists(at):
        return json.load(open(at))
    for _ in range(2):
        r = subprocess.run(PY + [os.path.join(HERE, args[0])] + args[1:],
                           capture_output=True, text=True,
                           cwd=paths.HOME)
        with open(os.path.join(OUT, name + ".log"), "a") as f:
            f.write(r.stdout + r.stderr[-20000:])
        if r.returncode == 0:
            text = r.stdout[r.stdout.index("{\n"):] if "{\n" in r.stdout \
                else r.stdout.strip().split("\n")[-1]
            out = json.loads(text)
            with open(at + ".part", "w") as f:
                json.dump(out, f)
            os.replace(at + ".part", at)
            return out
    say("NOT RUN %s (see its .log)" % name)
    return None


def all_of(jobs, wide):
    """{name: args} -> {name: result}, `wide` at a time."""
    from concurrent.futures import ThreadPoolExecutor
    done, t0 = [0], time.time()

    def one(j):
        out = run(*j)
        done[0] += 1
        say("%d of %d, %.0f min: %s %s" % (
            done[0], len(jobs), (time.time() - t0) / 60, j[0], json.dumps(
                {k: v for k, v in (out or {}).items() if k in (
                    "attempts", "share", "left_out", "seconds",
                    "difference", "right_test", "won", "lost")})))
        return j[0], out
    with ThreadPoolExecutor(wide) as ex:
        return dict(ex.map(one, jobs.items()))


def choose():
    """The version: the lowest mean of the two held-out losses."""
    files, seen = {}, set()
    for f in sorted(glob.glob(RUN + "/saves/*.pkl")) + [
            RUN + "/latest.pkl", RUN + "/best.pkl"]:
        if os.stat(f).st_ino not in seen:
            seen.add(os.stat(f).st_ino)
            files[os.path.basename(f)[:-4]] = f
    new = ",".join("mm_a%d" % i for i in range(1, 7))
    jobs = {}
    for k, f in files.items():
        jobs["loss-old-" + k] = ["losses.py", f]
        jobs["loss-new-" + k] = ["losses.py", f, "--data", new]
    got = all_of(jobs, 3)
    mean = {}
    for k in files:
        a, b = (got["loss-%s-%s" % (w, k)] for w in ("old", "new"))
        assert a and b, "no losses for " + k
        mean[k] = (a["all_frames"]["right"] + b["all_frames"]["right"]) / 2
    best = min(mean, key=mean.get)
    if not os.path.exists(SHARED):
        z = pickle.load(open(files[best], "rb"))
        with open(SHARED + ".part", "wb") as f:
            pickle.dump(dict(params=z["params"], step=z.get("step")), f)
        os.chmod(SHARED + ".part", 0o444)
        os.replace(SHARED + ".part", SHARED)
        json.dump(dict(chosen=best, mean=mean), open(
            os.path.join(OUT, "chosen.json"), "w"), indent=1)
    say("CHOSEN %s %s" % (best, json.dumps(mean)))


def tests(seed, s, n):
    """The rows that depend on the strength."""
    say_s = ["--model", SHARED, "--strength", str(s), "--seed", str(seed)]
    jobs = {}
    for a in AGAINST:
        for r in ROWS:
            jobs["%d-pilot-%g-%s-%s" % (seed, s, a, r.replace(":", "-"))] = [
                "accept.py", r, "--against", a, "--attempts", str(n),
                "--games", "50", "--limit", "1800"] + say_s
        for r in ("contact", "detector"):
            jobs["%d-pilot-%g-%s-%s" % (seed, s, a, r)] = [
                "likeness.py", r, "--against", a] + say_s
    return jobs


def passes(name, out):
    if out is None:
        return None
    if "difference" in out:
        return abs(out["difference"]) <= .10
    if "right_test" in out:
        return out["right_test"] <= .70
    if "won" in out:
        return out["share"] >= .40
    if not out.get("attempts"):
        return None
    return out["share"] >= MARK[out["row"].split(":")[0]]


def tune():
    """One strength for everything: the most tests at their mark, then the
    higher mean share of the goal tests."""
    jobs = {}
    for s in STRENGTHS:
        jobs.update(tests(TUNE, s, 100))
    got = all_of(jobs, 8)
    score = {}
    for s in STRENGTHS:
        mine = {k: v for k, v in got.items() if "-pilot-%g-" % s in k}
        share = [v["share"] for v in mine.values() if v and "share" in v]
        score[s] = (sum(bool(passes(k, v)) for k, v in mine.items()),
                    round(sum(share) / len(share), 4))
    best = max(score, key=score.get)
    json.dump(dict(strength=best, score={str(k): v for k, v in
                                         score.items()}),
              open(os.path.join(OUT, "strength.json"), "w"), indent=1)
    say("STRENGTH %g %s" % (best, json.dumps(score)))
    return best


def speed(s, where=None):
    """where: "cpu", off the graphics card. One game at 60 frames a second for 5 minutes, nothing else of ours
    running; how busy the computer was is kept beside it."""
    at = os.path.join(OUT, "speed.json")
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="", JAX_PLATFORMS="cpu") \
        if where == "cpu" else None
    if os.path.exists(at):
        return json.load(open(at))
    root = os.path.join(HERE, "..", "..")
    others = lambda: int(subprocess.run(
        ["pgrep", "-c", "melee_headless"], capture_output=True,
        text=True).stdout or 0)
    before = dict(load=os.getloadavg(), games=others())
    r = subprocess.run([os.path.expanduser(
        "~/Projects/melee/.venv/bin/python"), "-u", os.path.join(
            root, "tests", "pilot", "script_goals.py"), SHARED, "--seconds",
        "300", "--strength", str(s), "--time"], capture_output=True,
        text=True, cwd=root, env=env)
    after = dict(load=os.getloadavg(), games=others())
    with open(os.path.join(OUT, "speed.log"), "a") as f:
        f.write(r.stdout + r.stderr[-20000:])
    out = dict(before=before, after=after, code=r.returncode,
               said=r.stdout[-3000:])
    json.dump(out, open(at, "w"), indent=1)
    say("SPEED " + json.dumps(out))
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    say("START")
    choose()
    s = tune()
    got = all_of(tests(SEED, s, 200), 8)
    say("the pilot's rows done")
    got.update(all_of({"9000-pilot-strength": [
        "likeness.py", "strength", "--model", SHARED]}, 1))
    say("the speed row begins (no other games now, please)")
    time.sleep(30)
    fast = speed(s)
    say("the speed row is over; the baseline begins")
    got.update(all_of({
        "9000-steered-%s-%s" % (a, r.replace(":", "-")): [
            "accept.py", r, "--steered", "--against", a, "--attempts",
            "200", "--limit", "7200"] for r in ROWS for a in AGAINST}, 2))
    # (each is 320 games, 19 GB)
    table = {k: dict(v or {}, passed=passes(k, v)) for k, v in got.items()}
    json.dump(dict(strength=s, speed=fast, rows=table), open(
        os.path.join(OUT, "table.json"), "w"), indent=1)
    say("DONE")


if __name__ == "__main__":
    main()
