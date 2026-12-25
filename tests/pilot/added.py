"""Games added to a run at a checkpoint: tried on a copy, on the GPU.

    PY -I tests/pilot/added.py RUN BATCH,BATCH...

Copies runs/RUN/latest.pkl to runs/addtest; trains it a few steps as it is,
then stops it with SIGTERM (as the chain's restart does) and goes on with
the batches added. The counters must go on, the first games' held-out loss
must be the same number before and after the change (same weights, same held-
out games), the new games must be scored apart, and training must go on.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
T = os.path.join(HERE, "..", "..", "tools", "melee_pilot")
sys.path.insert(0, T)
import paths                                             # noqa: E402

D = os.path.join(paths.HOME, "runs", "addtest")


def go(seconds):
    """Train until `seconds` after the first loss, then SIGTERM."""
    n = len(rows())
    p = subprocess.Popen([sys.executable, "-I", os.path.join(T, "train.py"),
                          "addtest", "--hours", "25.5", "--eval", "999"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         text=True)
    end = time.time() + 240
    while not any("loss" in r for r in rows()[n:]):
        assert time.time() < end and p.poll() is None, "no loss in time"
        time.sleep(1)
    time.sleep(seconds)
    p.send_signal(signal.SIGTERM)
    out = p.communicate(timeout=120)[0]
    assert p.returncode == 3, p.returncode
    return rows()[n:], out


def rows():
    f = os.path.join(D, "log.jsonl")
    return [json.loads(x) for x in open(f)] if os.path.exists(f) else []


def main():
    run, extra = sys.argv[1], sys.argv[2].split(",")
    shutil.rmtree(D, ignore_errors=True)
    os.makedirs(D)
    shutil.copy(os.path.join(paths.HOME, "runs", run, "latest.pkl"), D)
    a, _ = go(5)
    open(os.path.join(D, "extra.txt"), "w").write("\n".join(extra) + "\n")
    b, said = go(35)
    print(said)
    va, vb = ([r for r in x if "val" in r] for x in (a, b))
    ok = {
        "same held-out loss across the change": va[-1]["val"] == vb[0]["val"],
        "no new games scored before": "val_new" not in va[-1],
        "new games scored apart": "val_new" in vb[0] and
        vb[0]["val_new"] != vb[0]["val"],
        "counters go on": vb[0]["step"] == va[-1]["step"] and
        vb[-1]["step"] > vb[0]["step"] and vb[0]["hours"] == va[-1]["hours"],
        "still training": all(r["loss"] < 1.2 for r in b if "loss" in r),
        "goals still help": vb[-1]["val"]["right"][1] <
        vb[-1]["val"]["blank"][1],
    }
    for k, v in ok.items():
        print("ok  " if v else "FAIL", k)
    print(json.dumps(vb[0]), json.dumps(vb[-1]), sep="\n")
    shutil.rmtree(D)
    print("OK" if all(ok.values()) else "FAIL")
    sys.exit(not all(ok.values()))


if __name__ == "__main__":
    main()
