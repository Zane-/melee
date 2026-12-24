"""Check one packed batch before its raw files go.

    python -I tools/melee_pilot/verify.py BATCH

Every file of the download list is there with its size and accounted for;
at least 90% became games; the packed file holds as many frames as its
index says; and 40 games drawn at random read back from their parquet file
with slippi-ai's own reader equal to the packed frames.
"""
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402
import numpy as np                                       # noqa: E402
import pack                                              # noqa: E402


def read_game(md5):
    import pyarrow.parquet as pq
    from slippi_ai.types import game_array_to_nt
    t = pq.read_table(os.path.join(paths.PARSED, "games", md5))
    return game_array_to_nt(t["root"].combine_chunks())


def main():
    batch = sys.argv[1]
    want = {o + ".slp": v for o, v in json.load(open(os.path.join(
        paths.META, "files.json"))).items() if v["batch"] == batch}
    rows = {r["name"]: r for r in json.load(open(os.path.join(
        paths.PACKED, batch + ".json")))}
    lost = [n for n in want if n not in rows or
            rows[n]["slp_size"] != want[n]["size"]]
    games = [r for r in rows.values() if "at" in r]
    m = np.memmap(os.path.join(paths.PACKED, batch + ".bin"), pack.FRAME, "r")
    bad = 0
    for r in random.Random(1).sample(games, min(40, len(games))):
        g = read_game(r["slp_md5"])
        f = m[r["at"]:r["at"] + r["frames"]]["p"]
        for i, p in enumerate((g.p0, g.p1)):
            bad += not (np.array_equal(p.x, f["x"][:, i]) and
                        np.array_equal(p.y, f["y"][:, i]) and
                        np.array_equal(p.action, f["action"][:, i]) and
                        np.array_equal(p.controller.buttons.A,
                                       f["buttons"][:, i] & 1 > 0) and
                        np.array_equal(p.on_ground,
                                       f["bits"][:, i] & pack.GROUND > 0))
    ok = not lost and not bad and len(m) == sum(r["frames"] for r in games) \
        and len(games) >= 0.9 * len(want)
    print("%s: %d of %d files, %d games, %d frames, %d mismatches: %s" % (
        batch, len(want) - len(lost), len(want), len(games), len(m), bad,
        "OK" if ok else "BAD"))
    sys.exit(not ok)


if __name__ == "__main__":
    main()
