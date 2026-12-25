"""Replays (.slp) -> slippi-ai's parquet games, and the packed training file.

    python -I tools/melee_pilot/pack.py BATCH [--jobs N] [--limit N]

Reads raw/BATCH/*.slp. Each replay goes through slippi-ai's own parser
(slippi_db: read_slippi, get_metadata, is_training_replay, from_peppi,
check_game_data) into parsed/games/MD5, and, in the same pass, into
packed/BATCH.bin: one FRAME record a frame, the fields the models read
already encoded as slippi-ai's embedding wants them. packed/BATCH.json
says where each game is. A replay whose MD5 an earlier batch had is
dropped. Replays are untrusted: a file that does not parse is recorded and
skipped.
"""
import argparse
import concurrent.futures as cf
import glob
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402
import numpy as np                                       # noqa: E402

BUTTONS = ("A", "B", "X", "Y", "Z", "L", "R", "D_UP")     # bit 0 first
PLAYER = [("x", "<f4"), ("y", "<f4"), ("percent", "<u2"), ("action", "<u2"),
          ("shield", "<f2"), ("age", "<f2"), ("char", "u1"), ("jumps", "u1"),
          ("bits", "u1"),        # FACING, GROUND, INVULN, HITSTUN, HITLAG
          ("stocks", "u1"),
          ("buttons", "u1"), ("lx", "u1"), ("ly", "u1"), ("cx", "u1"),
          ("cy", "u1"), ("shoulder", "u1")]
FACING, GROUND, INVULN, HITSTUN, HITLAG = 1, 2, 4, 8, 16
FRAME = np.dtype([("p", PLAYER, (2,))])
AXIS, SHOULDER = 16, 4           # DiscreteEmbedding's n, sticks and trigger


def discrete(x, n):
    return (np.clip(x, 0, 1).astype(np.float32) * n + 0.5).astype(np.uint8)


def pack_player(out, p, post):
    for a, b in (("x", p.x), ("y", p.y), ("percent", p.percent),
                 ("action", p.action), ("shield", p.shield_strength),
                 ("char", p.character), ("jumps", p.jumps_left)):
        out[a] = b
    out["age"] = np.nan_to_num(post.state_age.to_numpy(zero_copy_only=False))
    out["stocks"] = post.stocks.to_numpy(zero_copy_only=False)
    bits = (p.facing * FACING | p.on_ground * GROUND |
            p.invulnerable * INVULN).astype(np.uint8)
    flags = post.state_flags
    if flags is not None:
        f = [np.nan_to_num(x.to_numpy(zero_copy_only=False)).astype(np.uint8)
             for x in flags]
        bits |= np.where(f[3] & 0x02, HITSTUN, 0).astype(np.uint8)
        bits |= np.where(f[1] & 0x20, HITLAG, 0).astype(np.uint8)
    out["bits"] = bits
    c = p.controller
    out["buttons"] = sum(getattr(c.buttons, b).astype(np.uint8) << i
                         for i, b in enumerate(BUTTONS))
    out["lx"], out["ly"] = (discrete(v, AXIS) for v in c.main_stick)
    out["cx"], out["cy"] = (discrete(v, AXIS) for v in c.c_stick)
    out["shoulder"] = discrete(c.shoulder, SHOULDER)


def one(path):
    """-> (metadata, packed bytes or None)."""
    from slippi_ai.types import game_array_to_nt
    from slippi_db import parse_peppi, parsing_utils, preprocessing
    raw = open(path, "rb").read()
    md5 = hashlib.md5(raw).hexdigest()
    row = dict(name=os.path.basename(path), slp_md5=md5, slp_size=len(raw))
    del raw
    try:
        game = parse_peppi.read_slippi(path)
        meta = preprocessing.get_metadata(game)
        row.update(meta)
        # The data set is Slippi 2.0.1. slippi-ai asks for 2.1.0, which added
        # one field it reads, hurtbox_state (invulnerable); without it that
        # field is all False, and the pilot is never shown it, in training
        # or in play (model.py). All else it reads is in 2.0.0.
        if tuple(meta["slippi_version"]) >= (2, 0, 0):
            meta = dict(meta, slippi_version=max(
                tuple(meta["slippi_version"]),
                preprocessing.MIN_SLP_VERSION))
        ok, why = preprocessing.is_training_replay(meta)
        row.update(is_training=ok, not_training_reason=why)
        if not ok:
            return row, None
        arr = parse_peppi.from_peppi(game)
        bad = preprocessing.check_game_data(arr)
        row.update(data_ok=bad is None, data_error=bad)
        if bad:
            return row, None
        data = parsing_utils.convert_game(
            arr, compression=parsing_utils.CompressionType.SNAPPY)
        row.update(compression="snappy", pq_size=len(data))
        dst = os.path.join(paths.PARSED, "games", md5)
        with open(dst + ".tmp", "wb") as f:
            f.write(data)
        os.replace(dst + ".tmp", dst)
        nt = game_array_to_nt(arr)
        out = np.zeros(len(nt.stage), FRAME)
        for i, port in enumerate(game.frames.ports):
            pack_player(out["p"][:, i], (nt.p0, nt.p1)[i], port.leader.post)
        row.update(frames=len(out), stage_id=int(nt.stage[0]))
        return row, out.tobytes()
    except BaseException as e:                # untrusted: recorded, skipped
        if isinstance(e, KeyboardInterrupt):
            raise
        row.update(invalid=True, is_training=False,
                   not_training_reason="%s: %s" % (type(e).__name__,
                                                   str(e)[:200]))
        return row, None


def main():
    a = argparse.ArgumentParser()
    a.add_argument("batch")
    a.add_argument("--jobs", type=int, default=20)
    a.add_argument("--limit", type=int)
    o = a.parse_args()
    os.makedirs(os.path.join(paths.PARSED, "games"), exist_ok=True)
    os.makedirs(paths.PACKED, exist_ok=True)
    out = os.path.join(paths.PACKED, o.batch)
    seen = set()
    for f in glob.glob(os.path.join(paths.PACKED, "*.json")):
        # the batches verified before this one
        if f[:-5] != out and (os.path.exists(f[:-5] + ".ok") or
                              os.path.exists(f[:-5] + ".new")):
            seen |= {r["slp_md5"] for r in json.load(open(f))}
    files = sorted(glob.glob(os.path.join(paths.RAW, o.batch, "*.slp")) or
                   glob.glob(os.path.join(paths.RAW, o.batch, "slp",
                                          "*.slp")))
    files = [f for f in files if not os.path.exists(f + ".aria2")]
    files = files[:o.limit]
    rows, at, t = [], 0, time.time()
    with cf.ProcessPoolExecutor(o.jobs) as pool, \
            open(out + ".bin.tmp", "wb") as bin_:
        for row, data in pool.map(one, files, chunksize=4):
            if row["slp_md5"] in seen:
                row.update(is_training=False, not_training_reason="duplicate")
                data = None
            seen.add(row["slp_md5"])
            if data is not None:
                row["at"] = at
                bin_.write(data)
                at += row["frames"]
            rows.append(row)
            if len(rows) % 500 == 0:
                print("%d of %d, %.0f s" % (len(rows), len(files),
                                            time.time() - t), flush=True)
    os.replace(out + ".bin.tmp", out + ".bin")
    json.dump(rows, open(out + ".json", "w"), default=str)
    good = sum("at" in r for r in rows)
    print("%s: %d files, %d games kept, %d frames, %.0f s" % (
        o.batch, len(rows), good, at, time.time() - t))


if __name__ == "__main__":
    main()
