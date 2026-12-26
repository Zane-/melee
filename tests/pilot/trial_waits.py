"""What the trial's service waits for, and the slot it leaves (no game, no
graphics card).

    python3 tests/pilot/trial_waits.py
"""
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "tools", "melee_pilot"))
import trial                                             # noqa: E402

fails = []


def check(what, ok, say=""):
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, say))
    if not ok:
        fails.append(what)


def procs(*rows):
    d = tempfile.mkdtemp()
    for pid, up, state, args, env in rows:
        os.makedirs("%s/%d" % (d, pid))
        w = lambda n, t: open("%s/%d/%s" % (d, pid, n), "w").write(t)
        w("cmdline", "\0".join(args) + "\0")
        w("stat", "%d (a (b) c) %s %d 1 1" % (pid, state, up))
        w("environ", "\0".join(env) + "\0")
    return len(trial.playing(d))


client = (10, 1, "S", ["/usr/bin/python3", "client.py"], ["DISPLAY=:0"])
game = (11, 10, "S", ["/a/melee_native", "--x"], ["DISPLAY=:0"])
check("a game in a window", procs(client, game) == 1)
check("its copies count while the client is there", procs(
    client, game, (12, 11, "S", ["/a/melee_native"], ["DISPLAY=:0"])) == 2)
check("a copy left behind does not", procs(
    (12, 1, "S", ["/a/melee_native"], ["DISPLAY=:0"])) == 0)
check("a headless game does not", procs(
    client, (11, 10, "S", ["/a/melee_headless"], ["DISPLAY=:0"])) == 0)
check("a game on a hidden display does not", procs(
    (9, 1, "S", ["/usr/bin/Xvfb", ":77", "-screen"], []), client,
    (11, 10, "S", ["/a/melee_native"], ["DISPLAY=:77"])) == 0)
check("an ended one does not", procs(
    client, (11, 10, "Z", ["/a/melee_native"], ["DISPLAY=:0"])) == 0)
check("Dolphin does", procs(
    (11, 1, "S", ["/a/dolphin-emu"], ["WAYLAND_DISPLAY=w"])) == 1)
print("now:", trial.playing())

trial.playing = lambda: []
sleep, naps = time.sleep, []
trial.time.sleep = lambda s: (naps.append(s), sleep(.05))


def slot(**k):
    trial.OUT = trial.score.OUT = tempfile.mkdtemp()
    return lambda n: open(os.path.join(trial.OUT, n)).read()


read = slot()
t = threading.Thread(target=trial.slot)
t.start()
sleep(.3)
said = read("slot.txt")
want = time.time() + 35 * 60
check("open for 35 minutes", said.startswith("OPEN until ") and
      said.strip().endswith(" Pacific") and
      abs(float(read("slot.until")) - want) < 5, said.strip())
open(os.path.join(trial.OUT, "slot.done"), "w").close()
t.join(5)
check("slot.done ends it early", not t.is_alive() and
      read("slot.txt") == "CLOSED\n")
t0 = time.time()
trial.slot()
check("only once", time.time() - t0 < .1)
read = slot()
trial.slot(minutes=.01)
check("it ends by itself", read("slot.txt") == "CLOSED\n")
read = slot()
left = [3]
trial.playing = lambda: ["game"] * (left.__setitem__(0, left[0] - 1) or
                                    left[0] > 0)
trial.slot(minutes=0)
check("a game still open is waited for, then not", left[0] <= 0)
print("FAIL" if fails else "OK")
sys.exit(bool(fails))
