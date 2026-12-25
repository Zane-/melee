"""Check 2's verdict from its two runs' results, by the rule in
docs/ai/fox-pilot.md; the run that goes on becomes runs/long.

    PY -I tools/melee_pilot/decide.py [--dry CHECKS_DIR]

Exit 0: one passed (checks/verdict.json says which). 4: neither did.
"""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402

RUNS = ("check-v3", "check-scratch")


def choose(results):
    """{run: check2.py's result} -> (the run that goes on or None, why)."""
    ok = [r for r in RUNS if all(results[r]["passed"].values())]
    if len(ok) < 2:
        return (ok or [None])[0], "%d passed" % len(ok)
    loss = {r: results[r]["losses"]["goal_frames"]["right"] for r in ok}
    ratio = {}
    for r in ok:
        t = results[r]["told"][str(results[r]["strength"])]
        ratio[r] = t["go"] / t["hold"] if t["hold"] else float("inf")
    a, b = sorted(ok, key=loss.get)
    if ratio[a] < 0.5 * ratio[b]:
        return b, "both passed; %s has the lower loss, but its go / hold " \
            "is under half the other's" % a
    return a, "both passed; it has the lower loss with right goals"


def main():
    dry = sys.argv[2] if len(sys.argv) > 2 else None
    d = dry or os.path.join(paths.HOME, "checks")
    got = {r: json.load(open(os.path.join(d, r + ".json"))) for r in RUNS}
    run, why = choose(got)
    say = dict(goes_on=run, why=why, passed={r: got[r]["passed"]
                                              for r in RUNS})
    print(json.dumps(say), flush=True)
    if dry:
        return 0 if run else 4
    json.dump(say, open(os.path.join(d, "verdict.json"), "w"), indent=1)
    if run is None:
        return 4
    to = os.path.join(paths.HOME, "runs", "long")
    os.makedirs(to, exist_ok=True)
    if not os.path.exists(os.path.join(to, "latest.pkl")):
        shutil.copy(os.path.join(paths.HOME, "runs", run, "latest.pkl"),
                    os.path.join(to, "copy.tmp"))
        os.replace(os.path.join(to, "copy.tmp"),
                   os.path.join(to, "latest.pkl"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
