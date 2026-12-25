"""One archive of the ranked replays (Fox, master against master) ->
raw/mm_aN/slp/*.slp and its list, meta/mm_aN.json.

    python -I tools/melee_pilot/ranked.py mm_aN

Pinned to one revision; the archive is checked against its size and SHA-256
before it is opened. Its members are untrusted: only ordinary files with a
plain .slp name and a sane size are written, under that bare name, into a
new empty directory; anything else is counted and left out. The archive is
removed once all is out. Run again to go on where a download stopped.
"""
import hashlib
import json
import os
import re
import sys
import tarfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths                                             # noqa: E402

BASE = ("https://huggingface.co/datasets/erickfm/melee-ranked-replays"
        "/resolve/ef54ddc230e01373ff2a179b49a7e559af788081/FOX/"
        "FOX_master-master_%s.tar.gz")
WANT = {
    "a1": (6723053662, "52af617a0a7680e834d919caf4d176ca"
                       "ea9f186bd3b21114adebedc03f260542"),
    "a2": (4941611851, "50e5d8da47cec3bc0caf2ebce224f023"
                       "570e7064201a1688ad12171f8281b81a"),
    "a3": (7366921318, "9f0d122fa095afbd393db30b7644137c"
                       "b827526fd3ec1b0e5caa5d818eaa2de5"),
    "a4": (8553741557, "11b91fe63cc857ea4bdd1a6842d24b51"
                       "c5e271ae082f1ef788132958dc31b6c4"),
    "a5": (6955505129, "99f9b687c8947b80fd6d52dafaaf1525"
                       "9a2f2fc6a71c0a09dd72351d1f53c674"),
    "a6": (6219833677, "176e58e28daf7c22912389d08a53c3d6"
                       "81c4b17ed1ea854e5faf4db2ef8cce05"),
}
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,150}\.slp")
MOST = 60 << 20                  # bytes, one replay: an 8 minute game is ~12M
ALL = 80 << 30


def download(url, dst, size):
    for _ in range(30):
        have = os.path.getsize(dst) if os.path.exists(dst) else 0
        if have >= size:
            return
        q = urllib.request.Request(url, headers={
            "User-Agent": "python", "Range": "bytes=%d-" % have})
        try:
            with urllib.request.urlopen(q, timeout=60) as r, \
                    open(dst, "ab") as f:
                if r.status != 206:
                    f.truncate(0)
                while True:
                    b = r.read(1 << 22)
                    if not b:
                        break
                    f.write(b)
        except Exception as e:
            print("again after %s" % type(e).__name__, flush=True)
            time.sleep(10)
    raise RuntimeError("the download keeps stopping")


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    batch = sys.argv[1]
    size, want = WANT[batch.split("_")[1]]
    d = os.path.join(paths.RAW, batch)
    out, tar = os.path.join(d, "slp"), os.path.join(d, "archive.tar.gz")
    man = os.path.join(paths.META, batch + ".json")
    if os.path.exists(man):
        return print("%s: already out" % batch)
    os.makedirs(d, exist_ok=True)
    t = time.time()
    download(BASE % batch.split("_")[1], tar, size)
    print("%s: %.1f GB in %.0f s" % (batch, size / 1e9, time.time() - t),
          flush=True)
    if os.path.getsize(tar) != size or sha(tar) != want:
        os.remove(tar)
        raise SystemExit("%s: wrong size or SHA-256, removed" % batch)
    t, n = time.time(), 0
    while os.path.exists(out + (".old%d" % n)):
        n += 1
    if os.path.exists(out):             # half out from a stopped run
        os.rename(out, out + ".old%d" % n)
    os.mkdir(out)
    files, refused, total = {}, 0, 0
    with tarfile.open(tar, "r|gz") as z:
        for m in z:
            if m.isdir():
                continue
            parts = m.name.split("/")
            if not m.isreg() or m.name.startswith("/") or ".." in parts or \
                    not NAME.fullmatch(parts[-1]) or m.size > MOST or \
                    parts[-1] in files:
                refused += 1
                continue
            data = z.extractfile(m).read()
            total += len(data)
            if total > ALL:
                raise SystemExit("%s: far larger than it should be" % batch)
            with open(os.path.join(out, parts[-1]), "xb") as f:
                f.write(data)
            files[parts[-1]] = len(data)
    with open(man + ".tmp", "w") as f:
        json.dump(files, f)
    os.replace(man + ".tmp", man)
    os.remove(tar)
    print("%s: SHA-256 right, %d replays, %.1f GB, %d members refused, %.0f s"
          % (batch, len(files), total / 1e9, refused, time.time() - t))


if __name__ == "__main__":
    main()
