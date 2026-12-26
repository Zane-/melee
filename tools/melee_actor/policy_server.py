"""A slippi-ai policy as a process of its own, for the native client.

    ~/Games/Melee/slippi-ai/venv/bin/python tools/melee_actor/policy_server.py

The client runs in the project's Python; slippi-ai needs its own (its
packages do not load in the other). So the policy sits here, in slippi-ai's
interpreter, and the two talk in lines of JSON over this process's
standard input and output (tools/melee_client/opponents.py is the other
end):

    {"load": MODEL, "port": 1, "opponent": 0, "stage": NAME}  ->  {"ready": true, "delay": N}
    {"frame": {"p": [fighter, fighter], "pads": [pad, pad]}}  ->  {"pad": {buttons, stick, cstick, l}}
    {"frame": ..., "own": true}: its own port's pad is given too (what a
        person there really pressed), not taken from its last answer
    {"frame": ..., "peek": N}  ->  {"pad": ..., "next": [pad, ...]}: also the N
        frames the model has already decided (it plays them DELAY frames
        late, so they are fixed now): what it will press next, the model
        of a player the search engine plays against (tools/melee_engine)
    {"load": "pilot:FILE[:STRENGTH[:AGE[:choose]]]", ...}: the Fox pilot
        (tools/melee_pilot, docs/ai/fox-pilot.md). AGE: it is told how long
        a goal has stood up to so many seconds (else, or if the file says
        less, as the file says: for v1 3 s). Each frame may carry its goal beside it:
    {"frame": ..., "goal": {"gap": [LO, HI], "stance": S, "commit": C,
        "move": M}}, any part left out; no goal, or null: its own play.
        A goal steers what is decided from that frame on: `peek`'s pads,
        decided before it, stay. A goal it cannot read is taken as none and
        said ("goal_error"). "own" and the pads given mean nothing to it:
        its last action is always its own last decision
    {"frame": ..., "goal": G, "fixed": true}  ->  {"pads": [raw]}: only the
        pad newly decided (the one of 19 frames on), as raw numbers
        (buttons, lx, ly, cx, cy, lt, rt)
    {"frame": ..., "played": raw[, "goal": G][, "then": G]}  ->  {"pads":
        [], "first": raw or null}: another plays its fighter and pressed
        this for the next frame; first: with "then", its own first pad if it
        is handed back on that frame with that goal
    {"frame": ..., "handback": true, "goal": G}  ->  {"pads": [raw, ...],
        "more": true or false}, several, 19 pads in all: its own again, from
        the next frame on; the goal begins now (tools/melee_pilot/live.py,
        melee_engine/pilot.py)
    With ":choose" (tools/melee_pilot/choose.py: while a goal has a gap or a
        stance it plays the game ahead in forked copies of it and takes the
        best of 16 futures; every other goal as without): only the three
        messages above, each frame with "pressed": [raw, raw, [seed,
        off]], the pads the game read for it and how it began (its command
        `pressed`), and
    {"fork": COMMAND}  ->  from the other side, after the frame it is on:
        {"forked": reply} or {"error": why, "forked": null}: the command run
        in the live game; the answers to "fixed" say "chose": {"took": ms
        by part or null, "copies": times made, "apart": times lost, "error"}
    {"again": true}                                            a new match: -> {"ok": true}

The game is never made to wait for an answer: the client asks about the
frame just played and uses the answer one frame later, which the policy is
told about (`console_delay=1`: it reacts one frame sooner to make up).
Anything a library prints goes to standard error; the answers have this
process's original standard output to themselves.
"""
import collections
import json
import os
import select
import sys
import time

answers = os.fdopen(os.dup(1), "w")
os.dup2(2, 1)                      # stray prints: to standard error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import policy  # noqa: E402  (sets up the paths to slippi-ai and our tools)
from native import BUTTONS, Fighter  # noqa: E402


class Game:
    """What the policy bridge asks of a game, filled from a message."""

    class _Pads:
        def __init__(self):
            self.pads = [dict(buttons=0, lx=0, ly=0, cx=0, cy=0, lt=0, rt=0)
                         for _ in range(4)]

    def __init__(self):
        self.h = Game._Pads()
        self.p = [None, None]
        self.out = None

    def fighter(self, i):
        return Fighter(self.p[i] if i < len(self.p) else None)

    def pad(self, port, buttons=(), stick=(0, 0), cstick=(0, 0), l=0, r=0):
        self.out = dict(buttons=list(buttons), stick=list(stick),
                        cstick=list(cstick), l=l)
        p = self.h.pads[port]
        p["buttons"] = sum(BUTTONS[b.upper()] for b in buttons)
        p["lx"], p["ly"] = (int(round(max(-1, min(1, v)) * 127))
                            for v in stick)
        p["cx"], p["cy"] = (int(round(max(-1, min(1, v)) * 127))
                            for v in cstick)
        p["lt"] = int(l * 255)


class Lines:
    """What the other side says, a line at a time, and whether more is
    waiting. An answer (`{"forked": ...}`) can be waited for while the frames
    that come meanwhile are kept, in their order."""

    def __init__(self, fd=0):
        self.fd, self.buf = fd, b""
        self.kept = collections.deque()

    def _take(self):
        while b"\n" in self.buf:
            line, _, self.buf = self.buf.partition(b"\n")
            try:
                self.kept.append(json.loads(line))
            except ValueError:
                pass

    def _read(self):
        got = os.read(self.fd, 1 << 16)
        self.buf += got
        self._take()
        return bool(got)

    def __iter__(self):
        while True:
            while not self.kept:
                if not self._read():
                    return
            yield self.kept.popleft()

    def pending(self):
        while select.select([self.fd], [], [], 0)[0]:
            if not self._read():
                break
        return len(self.kept)

    def wait(self, key, seconds):
        """-> (the first message with `key`, taken out, how many frames
        came before it)."""
        end = time.time() + seconds
        while True:
            for i, m in enumerate(self.kept):
                if key in m:
                    del self.kept[i]
                    return m, sum("frame" in x for x in
                                  list(self.kept)[:i])
            left = end - time.time()
            if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                raise RuntimeError("no word from the game")
            if not self._read():
                raise RuntimeError("the game's side ended")


class Asked:
    """The live game, asked for a fork over the pipe (copies.Copies' `n`):
    the other side runs the command between two of its frames."""

    def __init__(self, lines):
        self.lines, self.before = lines, 0

    def _cmd(self, text):
        say(dict(fork=text))
        m, self.before = self.lines.wait("forked", 5)
        if m.get("error"):
            raise RuntimeError(m["error"])
        return m["forked"]


class Pilot:
    """The Fox pilot in PolicyPlayer's place: act(goal). `lines`: given if it
    may choose among its futures (choose.py; "FILE:STRENGTH:AGE:choose")."""

    def __init__(self, game, port, opponent, what, stage, lines=None):
        sys.path.insert(0, os.path.join(HERE, "..", "melee_pilot"))
        # the graphics card is shared (training, the game's own window)
        os.environ.setdefault("XLA_PYTHON_CLIENT_PREALLOCATE", "false")
        import goals
        import model
        import numpy as np
        import arena
        import live
        path, _, rest = what.partition(":")
        strength, age, how = (rest.split(":") + ["", "", ""])[:3]
        if how not in ("", "choose"):
            raise ValueError("a pilot is told FILE:STRENGTH:AGE:choose")
        if how and sys.platform == "win32":
            raise ValueError("choosing among futures needs copies of the "
                             "game, which Windows cannot make")
        self.G, self.np, self.arena = goals, np, arena
        self.game, self.port, self.opponent = game, port, opponent
        self.stage = policy.STAGES.get(stage, 0)
        pilot = model.load(path)
        if age and float(age) < pilot.goal.age_cap:
            pilot = model.load(path, float(age))
        self.age_cap = pilot.goal.age_cap
        self.agent = live.Live(pilot, 1,
                               strength=float(strength or 1), late=1,
                               seed=int.from_bytes(os.urandom(4), "little"))
        self.delay = goals.DELAY
        self.goal, self.age = None, 0
        self.p = np.zeros((1, 2), arena.P)
        self.first = False
        # compiled before the first frame is asked about
        now = self.p[:, 0], self.p[:, 1], np.zeros(1, np.uint8)
        key, prev = self.agent.key, self.agent.prev
        hidden, queue = self.agent.hidden, list(self.agent.queue)
        # (a takeover as in a match, after frames of its own: else the first
        # one compiles what an empty memory never ran, and its pads are late)
        for _ in range(goals.DELAY + 2):
            self.agent.step(*now)
        for _ in range(2):
            self.agent.played((0,) * 7, *now)
        self.agent.first(np.zeros((1, goals.DIM), np.float32))
        list(self.agent.handback(*now))
        self.agent.again()
        self.agent.key, self.agent.prev = key, prev
        self.agent.hidden = hidden
        self.agent.queue.clear()
        self.agent.queue.extend(queue)
        self.guide, self.lines = None, lines
        if how:
            import choose
            self.guide = choose.Guide(
                self.agent, pilot, port, self.copy, float(strength or 1),
                self.stage)
            self.guide.warm(dict(gap=[40, 60], stance="dash_dance"))

    def copy(self):
        import copies
        game = Asked(self.lines)
        return copies.Copies(game, self.guide.mind.k), game.before

    def saw(self, now, msg):
        """The frame shown to the guide. Without the pads the game read
        there is no choosing."""
        pads = msg.get("pressed")
        if not pads:
            raise ValueError("a pilot that chooses is told the pads the "
                             "game read (\"pressed\")")
        if self.guide.mind.stage[0] != self.stage:
            self.guide.mind.stage[:] = self.stage
        self.guide.saw(self.p, self.np.array(
            [tuple(p[:5]) + (max(p[5:]),) for p in pads[:2]],
            self.arena.RAW), pads[2])

    def begin(self):
        """A new match, if one was said: before anything asks whose turn it
        is, or a match that ended with the engine playing leaves it away."""
        if self.first:
            self.agent.again()
            self.first, self.goal = False, None
            if self.guide:
                self.guide.again()

    def see(self):
        """The game's state as the network's players and stage."""
        self.begin()
        for j, i in enumerate((self.port, self.opponent)):
            self.arena.seen(self.game.p[i], self.p[0, j])
        return self.p[:, 0], self.p[:, 1], self.np.full(
            1, self.stage, self.np.uint8)

    def told(self, goal):
        """The goal, or None if there is none or it cannot be read."""
        G, np = self.G, self.np
        self.error, told = None, None
        try:
            if goal:
                told = G.make(*(goal.get(k) for k in (
                    "gap", "stance", "commit", "move")), 0)
                if not (np.isfinite(told).all() and told.any()):
                    raise ValueError("nothing in it")
        except Exception as e:
            self.error = "%s: %s" % (type(e).__name__, e)
            told = None
        return goal if told is not None else None

    def vector(self, goal, age):
        """[1, DIM], or None for no goal."""
        return None if goal is None else self.G.make(
            goal.get("gap"), goal.get("stance"), goal.get("commit"),
            goal.get("move"), age)[None]

    def act(self, goal=None):
        self.begin()
        if self.agent.away:         # asked for a pad: its own again
            pads = [p for part in self.handback(goal) for p in part]
            self.game.out = self.pad(dict(zip(
                ("buttons", "lx", "ly", "cx", "cy", "shoulder"), pads[1])))
            return
        now = self.see()
        goal = self.told(goal)
        self.age = self.age + 1 if goal == self.goal else 0
        self.goal = goal
        r = self.agent.step(*now, self.vector(goal, self.age))[0]
        self.game.out = self.pad(r)

    def fixed(self, goal, msg=None):
        """The pad newly decided, for 19 frames on."""
        self.took = None
        g = self.guide
        if g is None:
            self.act(goal)
            return [self.raw(self.agent.queue[-1])]
        self.saw(self.see(), msg)
        told = self.told(goal)
        idle = not self.lines.pending()
        if idle and g.due(told):
            self.took = g.think(told, self.age if told == self.goal else 0)
        elif idle and g.behind():
            g.catch_up()
        self.act(goal)
        g.put(self.goal)
        return [self.raw(self.agent.queue[-1])]

    def played(self, raw, goal=None, msg=None):
        now = self.see()
        if self.guide:
            self.saw(now, msg)
            self.guide.away()
            if self.guide.behind() and not self.lines.pending():
                self.guide.catch_up()
        self.goal = self.told(goal)
        self.agent.played(raw, *now, self.vector(self.goal, 0))
        return []

    def early(self, goal):
        """The first pad, should it be handed back on the next frame."""
        return self.raw(self.agent.first(self.vector(self.told(goal), 0)))

    def handback(self, goal, msg=None):
        """Its own again: the pads of the next 19 frames, in parts."""
        now = self.see()
        if self.guide:
            self.saw(now, msg)
        if not self.agent.away:
            raise ValueError("handed back but never taken")
        self.goal, self.age = self.told(goal), 18
        goals = None if self.goal is None else self.np.concatenate(
            [self.vector(self.goal, i) for i in range(19)])
        for pads in self.agent.handback(*now, goals):
            if self.guide:
                self.guide.back([pads[i:i + 1] for i in range(len(pads))])
            yield [self.raw(pads[i:i + 1]) for i in range(len(pads))]

    @staticmethod
    def raw(r):
        return [int(r[0][n]) for n in ("buttons", "lx", "ly", "cx", "cy",
                                       "shoulder")] + [0]

    def next(self, n):
        """The pads after the one just answered, decided already (17)."""
        return [self.pad(r[0]) for r in list(self.agent.queue)[:n]]

    @staticmethod
    def pad(r):
        b = int(r["buttons"])
        # sticks and trigger as Native.pad scales them: raw units / 127, 255
        return dict(
            buttons=[n for n, v in BUTTONS.items() if b & v],
            stick=[int(r["lx"]) / 127, int(r["ly"]) / 127],
            cstick=[int(r["cx"]) / 127, int(r["cy"]) / 127],
            l=(int(r["shoulder"]) + 0.5) / 255 if r["shoulder"] else 0.0)


def decode(player, out):
    """A sample's controller as the pad keywords the client uses."""
    from slippi_ai import utils
    try:
        import jax
        out = jax.device_get(out)
    except ImportError:
        pass
    action = utils.map_single_structure(lambda x: x[0], out.controller_state)
    c = player.agent.decode_controller(action)
    buttons = [("UP" if k == "D_UP" else k)
               for k, v in c.buttons._asdict().items() if bool(v)]
    full = lambda v: float(v) * 2.0 - 1.0
    return dict(buttons=buttons,
                stick=[full(c.main_stick.x), full(c.main_stick.y)],
                cstick=[full(c.c_stick.x), full(c.c_stick.y)],
                l=float(c.shoulder))


def say(message):
    answers.write(json.dumps(message) + "\n")
    answers.flush()


def main():
    game, player, port, opponent = Game(), None, 1, 0
    lines = Lines()
    for msg in lines:
        if "load" in msg:
            port, opponent = msg.get("port", 1), msg.get("opponent", 0)
            try:
                if msg["load"].startswith("pilot:"):
                    player = Pilot(game, port, opponent, msg["load"][6:],
                                   msg.get("stage", "final-destination"),
                                   lines)
                    say(dict(ready=True, delay=int(player.delay)))
                    continue
                player = policy.PolicyPlayer(
                    game, port, opponent,
                    os.path.join(policy.SLIPPI_AI, "deployed_models",
                                 msg["load"]),
                    stage=msg.get("stage", "final-destination"),
                    # one frame of the answer's own lateness is ours
                    console_delay=1)
                say(dict(ready=True, delay=int(player.delay)))
            except Exception as e:      # a model that does not load
                player = None
                say(dict(ready=False, error="%s: %s" % (
                    type(e).__name__, str(e)[:300])))
        elif "again" in msg:
            if player is not None:
                player.first = True
            say(dict(ok=True))
        elif "stage" in msg and "load" not in msg:
            # the stage, told once it is chosen: the model loaded before
            # (the client starts loading it when the characters are in)
            if player is not None:
                player.stage = policy.STAGES.get(msg["stage"], 0)
                player.first = True
            say(dict(ok=True))
        elif "frame" in msg and player is not None:
            frame = msg["frame"]
            game.p = frame["p"]
            for i, pad in enumerate(frame.get("pads", [])):
                if pad is not None and (i != port or msg.get("own")):
                    # "own": the pad its own port really had (a person's:
                    # the model then predicts them, not itself)
                    game.h.pads[i].update(pad)
            if not (game.p[port] and game.p[opponent]):
                say(dict(pad=None))
                continue
            if isinstance(player, Pilot) and (
                    "played" in msg or msg.get("handback") or
                    msg.get("fixed")):
                try:
                    if "played" in msg:
                        pads = player.played(msg["played"],
                                             msg.get("goal"), msg)
                        say(dict(pads=pads, first=player.early(
                            msg["then"]) if "then" in msg else None))
                    elif msg.get("fixed"):
                        pads = player.fixed(msg.get("goal"), msg)
                        out = dict(pads=pads, goal_error=player.error)
                        if player.guide:
                            g = player.guide
                            out["chose"] = dict(
                                took=player.took, copies=g.made,
                                apart=g.apart, error=g.error)
                            g.error = None
                        say(out)
                    else:
                        n = 0
                        for pads in player.handback(msg.get("goal"), msg):
                            n += len(pads)
                            say(dict(pads=pads, more=n < 19))
                except Exception as e:       # said, and it goes on
                    # (a pad was asked for: one, so the others stay in
                    # their places)
                    say(dict(pads=[[0] * 7] if msg.get("fixed") else [],
                             error="%s: %s" % (type(e).__name__,
                                               str(e)[:300])))
                continue
            if isinstance(player, Pilot):
                if player.guide:
                    say(dict(pad=None, goal_error="a pilot that chooses "
                             "among its futures is asked ahead "
                             "(pilot.ModelBody), not frame by frame"))
                    continue
                player.act(msg.get("goal"))
            else:
                player.act()
            answer = dict(pad=game.out)
            if isinstance(player, Pilot):
                if msg.get("peek"):
                    answer["next"] = player.next(int(msg["peek"]))
                if player.error:
                    answer["goal_error"] = player.error
            if msg.get("peek") and not isinstance(player, Pilot):
                try:
                    # the agent's queue holds what it decided DELAY frames
                    # ago for each frame to come, the next one first
                    # (eval_lib.DelayedAgent; peek_n gives the newest)
                    queued = list(player.agent._output_queue)
                    answer["next"] = [decode(player, o) for o in
                                      queued[:int(msg["peek"])]]
                except Exception as e:   # said, not fatal
                    answer["next_error"] = "%s: %s" % (type(e).__name__, e)
            say(answer)


if __name__ == "__main__":
    main()
