"""The label audit can say no: it is run on labels made wrong on purpose.

    CUDA_VISIBLE_DEVICES= PY -I tests/pilot/audit_catches.py [BATCH]
"""
import contextlib
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "tools", "melee_pilot"))
import audit                                             # noqa: E402
import goals                                             # noqa: E402
import numpy as np                                       # noqa: E402

real, shown = goals.label, goals.shown


def score(late=19, label=real):
    audit.LATE, goals.label = late, label
    out = io.StringIO()
    sys.argv = ["audit", "--n", "60", "--seed", "98"] + (
        ["--data", sys.argv0] if sys.argv0 else [])
    with contextlib.redirect_stdout(out):
        audit.main()
    return int(out.getvalue().split()[0])


def other_move(ev, rng, **k):
    g = real(ev, rng, **k)
    m = g[:, goals.MOVE + 1:goals.AGE]
    m[:] = np.roll(m, 1, axis=1)
    return g


def flipped(ev, rng, **k):
    g = real(ev, rng, **k)
    c = g[:, goals.COMMIT + 1:goals.MOVE]
    c[:] = c[:, ::-1]
    return g


sys.argv0 = sys.argv[1] if len(sys.argv) > 1 else None
ok = score()
got = dict(shown_19_frames_off=score(late=0), shown_10_off=score(late=9),
           wrong_move=score(label=other_move), hold_go_swapped=score(
               label=flipped))
print("as made: %d of 60 right;" % ok, got)
assert ok >= 57 and all(v < 57 for v in got.values()), "it does not catch it"
print("OK")
