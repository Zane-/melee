"""The trial after the first long run, unattended (docs/ai/fox-pilot.md).

    ~/melee-training/bin/fpjob trial2 PY -I tools/melee_pilot/trial.py

Waits for the acceptance tests to end, takes three measurements of v1 on
tuning seeds, trains runs/trial2 for 2 h from it, tests it on the same seeds
and says whether it passed. Started again, it goes on. All in trial2/:
status.txt, one .json a test, verdict.json.
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402
import score                                             # noqa: E402

score.OUT = OUT = os.path.join(paths.HOME, "trial2")
V1, RUN, SEED = score.SHARED, "trial2", 6000
NEW = os.path.join(paths.HOME, "runs", RUN, "latest.pkl")
LONG = ["--long", "0.8", "--age", "0.5"]


def tests(who, model, more=(), like=True):
    jobs = {}
    base = ["--model", model, "--strength", "3", "--seed", str(SEED)]
    for a in score.AGAINST:
        for r in score.ROWS:
            jobs["%s-%s-%s" % (who, a, r.replace(":", "-"))] = [
                "accept.py", r, "--against", a, "--attempts", "200",
                "--games", "50", "--limit", "1800", *base, *more]
        for r in ("contact", "detector") if like else ():
            jobs["%s-%s-%s" % (who, a, r)] = [
                "likeness.py", r, "--against", a, *base]
    return jobs


def losses(who, model):
    new = ",".join("mm_a%d" % i for i in range(1, 7))
    return {who + "-loss-old": ["losses.py", model],
            who + "-loss-new": ["losses.py", model, "--data", new]}


def playing(proc="/proc"):
    """Games a person can see on this computer now: ours in a window
    (melee_native), Dolphin, Steam's. Not one without a window
    (melee_headless), nor one on a display of its own that nobody sees
    (Xvfb: the tests), nor a copy of ours left behind by a client that has
    ended: none of those may hold the trial up."""
    got, unseen = {}, set()
    for d in os.listdir(proc):
        if not d.isdigit():
            continue
        try:
            read = lambda n: open("%s/%s/%s" % (proc, d, n), "rb").read()
            args = [x.decode("utf8", "replace")
                    for x in read("cmdline").split(b"\0")]
            stat = read("stat").decode("utf8", "replace")
            state, up = stat.rsplit(")", 1)[1].split()[:2]
            env = read("environ")
        except OSError:
            continue                   # ended, or another user's
        got[d] = args, state, up, dict(
            x.split(b"=", 1) for x in env.split(b"\0") if b"=" in x)
        if args[0].endswith("Xvfb"):
            unseen |= {x.encode() for x in args[1:] if x[:1] == ":"}
    out = []
    for d, (args, state, up, env) in got.items():
        name = os.path.basename(args[0])
        ours = name.startswith("melee_native")
        if state == "Z" or not (
                ours or name in ("dolphin-emu", "slippi-dolphin") or
                "steamapps/common/" in args[0]):
            continue
        shown = env.get(b"DISPLAY", b"").split(b".")[0]
        if shown in unseen or not (shown or env.get(b"WAYLAND_DISPLAY")):
            continue
        # ours is played through a client in Python that is still there
        for _ in range(4 if ours else 0):
            if up not in got:
                break
            if "python" in os.path.basename(got[up][0][0]):
                ours = False
                break
            up = got[up][2]
        if not ours:
            out.append("%s %s" % (d, name))
    return out


def slot(minutes=35):
    """The graphics card is left to another for so long, once: slot.txt says
    "OPEN until HH:MM Pacific", then "CLOSED"; slot.done ends it early."""
    at, done = (os.path.join(OUT, n) for n in ("slot.txt", "slot.done"))
    until = os.path.join(OUT, "slot.until")

    def write(path, text):
        with open(path + ".part", "w") as f:
            f.write(text + "\n")
        os.replace(path + ".part", path)
    if os.path.exists(at) and open(at).read().strip() == "CLOSED":
        return
    if os.path.exists(until):         # (started again in the middle of it)
        end = float(open(until).read())
    else:
        end = time.time() + 60 * minutes
        write(until, "%f" % end)
    here = dict(os.environ, TZ="America/Los_Angeles")
    text = "OPEN until %s Pacific" % subprocess.run(
        ["date", "-d", "@%d" % end, "+%H:%M"], env=here,
        capture_output=True, text=True).stdout.strip()
    write(at, text)
    score.say("the graphics card is free for another: " + text)
    while time.time() < end and not os.path.exists(done):
        time.sleep(5)
    write(at, "CLOSED")
    score.say("the graphics card is ours again")
    quiet("go on")


def quiet(what):
    said = False
    while playing():
        if not said:
            score.say("WAITING to %s: a game is being played" % what)
            said = True
        time.sleep(60)


def verdict(got):
    g = lambda w, a, r: (got.get("%s-%s-%s" % (w, a, r)) or {}).get("share")
    out = {}

    def rule(name, ok):
        out[name] = bool(ok)
    for a in score.AGAINST:
        n, o = g("trial", a, "gap"), g("v1", a, "gap")
        rule("gap " + a, n is not None and n >= .50 and n >= o + .15)
        n, o = (g(w, a, "stance-dash_dance") for w in ("trial", "v1"))
        rule("dash dance " + a, n is not None and n >= .55 and n >= o + .10)
        rule("go " + a, (g("trial", a, "go") or 0) >= .80)
        rule("hold " + a, (g("trial", a, "hold") or 0) >= .90)
        for m in ("nair", "aerial", "shine", "other"):
            rule("%s %s" % (m, a), (g("trial", a, "move-" + m) or 0) >= .75)
        n, o = g("trial", a, "move-grab"), g("v1", a, "move-grab")
        rule("grab " + a, n is not None and n >= o - .05)
    mean = lambda w: sum(got["%s-loss-%s" % (w, k)]["all_frames"]["right"]
                         for k in ("old", "new")) / 2
    rule("held-out loss", mean("trial") <= mean("v1") + .005)
    return dict(passed=all(out.values()), rules=out,
                loss=dict(v1=mean("v1"), trial=mean("trial")))


def main():
    os.makedirs(OUT, exist_ok=True)
    score.say("START, waiting for the acceptance tests to end")
    while open(os.path.join(paths.HOME, "logs", "score.status")
               ).read().strip() == "RUNNING":
        time.sleep(15)
    end = open(os.path.join(paths.HOME, "logs", "score.status")).read()
    if end.strip() != "DONE":
        score.say("STOPPED: the acceptance tests ended as " + end)
        sys.exit(1)
    quiet("measure")
    time.sleep(60)
    score.speed(3, "cpu")
    score.say("the processor's speed test is over")
    slot()
    got = score.all_of(dict(tests("v1", V1), **losses("v1", V1)), 8)
    got.update(score.all_of(tests("v1age30", V1, ("--age", "0.5"), False),
                            8))
    cost = {"cost-%d" % k: ["cost.py", V1, "--futures", str(k)]
            for k in (16, 8)}
    got.update(score.all_of(cost, 1))
    for k in cost:
        score.say("%s %s" % (k, json.dumps(got[k])))
    got.update(score.all_of({"v1steered-%s-%s" % (a, r.replace(":", "-")): [
        "accept.py", r, "--steered", "--told", "--model", V1, "--strength",
        "3", "--seed", str(SEED), "--against", a, "--attempts", "100",
        "--limit", "3600"] for r in ("gap", "stance:dash_dance")
        for a in score.AGAINST}, 2))
    d = os.path.dirname(NEW)
    if not os.path.exists(os.path.join(OUT, "trained")):
        quiet("train")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "extra.txt"), "w") as f:
            f.write("\n".join("mm_a%d" % i for i in range(1, 7)))
        score.say("TRAINING trial2, 2 h")
        r = subprocess.run(score.PY + [
            os.path.join(score.HERE, "train.py"), RUN, "--start", V1,
            "--hours", "2", "--save", "10", "--eval", "10", *LONG])
        if r.returncode:
            score.say("STOPPED: training ended with %d" % r.returncode)
            sys.exit(1)
        open(os.path.join(OUT, "trained"), "w").close()
    score.say("TRAINED")
    got.update(score.all_of(dict(tests("trial", NEW),
                                 **losses("trial", NEW)), 8))
    v = verdict(got)
    json.dump(dict(v, results=got), open(os.path.join(
        OUT, "verdict.json"), "w"), indent=1)
    score.say("VERDICT %s %s" % ("PASSED" if v["passed"] else "NOT PASSED",
                                 json.dumps(v)))


if __name__ == "__main__":
    main()
