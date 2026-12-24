"""Download one batch of the data set, within the site's request limit.

    python -I tools/melee_pilot/fetch.py BATCH

Files of meta/files.json (SHA-256 -> path, size, batch) into raw/BATCH, each
checked against its size and SHA-256. Hugging Face allows 3000 requests in
300 s: this asks for at most 9 a second and waits as long as an answer's
Retry-After says. Run again to go on where it stopped.
"""
import concurrent.futures as cf
import hashlib
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402

BASE = ("https://huggingface.co/datasets/erickfm/slippi-public-dataset-v3.7"
        "/resolve/c82be5f6e43f3388555cfe0cf8652580601f396d/")
RATE = 9.0
_lock, _next = threading.Lock(), [0.0]


def turn():
    with _lock:
        now = time.time()
        at = _next[0] = max(now, _next[0] + 1 / RATE)
    time.sleep(max(0, at - now))


def hold(seconds):
    with _lock:
        _next[0] = max(_next[0], time.time() + seconds)


def right(data, oid, f):
    return len(data) == f["size"] and (
        not f["lfs"] or hashlib.sha256(data).hexdigest() == oid)


def fetch(oid, f, dst):
    if os.path.exists(dst) and right(open(dst, "rb").read(), oid, f):
        return True
    for _ in range(12):
        turn()
        try:
            q = urllib.request.Request(BASE + urllib.parse.quote(f["path"]),
                                       headers={"User-Agent": "python"})
            with urllib.request.urlopen(q, timeout=60) as r:
                data = r.read()
            if right(data, oid, f):
                with open(dst + ".part", "wb") as o:
                    o.write(data)
                os.replace(dst + ".part", dst)
                return True
        except urllib.error.HTTPError as e:
            hold(float(e.headers.get("Retry-After") or 15) + 1
                 if e.code == 429 else 2)
        except Exception:
            time.sleep(3)
    return False


def main():
    batch = sys.argv[1]
    want = {o: f for o, f in json.load(open(os.path.join(
        paths.META, "files.json"))).items() if f["batch"] == batch}
    d = os.path.join(paths.RAW, batch)
    os.makedirs(d, exist_ok=True)
    good, t = 0, time.time()
    with cf.ThreadPoolExecutor(24) as pool:
        jobs = [pool.submit(fetch, o, f, os.path.join(d, o + ".slp"))
                for o, f in want.items()]
        for i, j in enumerate(cf.as_completed(jobs)):
            good += j.result()
            if (i + 1) % 1000 == 0:
                print("%s: %d of %d, %.0f s" % (batch, i + 1, len(want),
                                                time.time() - t), flush=True)
    print("%s: %d of %d files right" % (batch, good, len(want)))
    sys.exit(good != len(want))


if __name__ == "__main__":
    main()
