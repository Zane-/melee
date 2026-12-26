"""What a slippi-ai policy expects a player to press in the coming frames,
the player's own presses known up to now.

A policy of delay D learned to say the pad D + 1 frames after a state from
that state, all before it and the pads in between (slippi-ai's
imitation_loss). Playing, those pads are its own samples; asked about
somebody else ("peek" in policy_server.py) they still are, and it goes
its own way, not theirs. `Follower` gives it the pads they really pressed,
as in training: its memory is kept D frames back, where every pad is known,
and a prediction is played on from there over the states already seen.

`early`: the frames sooner than it learned to that a pad of the player's
came. A policy played through PolicyPlayer with console_delay 1 is 1 early;
a person, 0.

Runs in slippi-ai's Python. As a program: predictions for recorded
matches (tools/melee_engine/foresee.py), or, "--serve", for a match as it
goes (tools/melee_engine/human.py, Foresight), in lines of JSON:

    {"load": MODEL, "port", "opponent", "early", "temperature", "frames"}
        -> {"ready": true, "most": N}, or {"ready": false, "error": ...}
    {"see": [fighter, fighter], "pads": [pad, pad]}   -> {}
    {"see": ..., "id": N, "frames": M}  -> {"id": N, "next": [pad, ...]}
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import policy  # noqa: E402  (sets up the paths)
from native import Fighter  # noqa: E402

import numpy as np  # noqa: E402

KEYS = ("buttons", "lx", "ly", "cx", "cy", "lt", "rt")


class Seen:
    """The game as the policy bridge asks for it, from recorded frames."""

    class _H:
        pads = None

    def __init__(self):
        self.h, self.p = Seen._H(), [None, None]
        self.h.pads = [dict.fromkeys(KEYS, 0) for _ in range(2)]

    def fighter(self, i):
        return Fighter(self.p[i])

    def pad(self, port, **_):
        pass                      # (what it would press goes nowhere)

    def put(self, fighters, pads):
        self.p = fighters
        self.h.pads = [dict(zip(KEYS, p)) for p in pads]


def raw(c):
    """A decoded controller as a raw pad."""
    def axis(v):
        return int(round(max(-1.0, min(1.0, float(v) * 2 - 1)) * 127))
    b = sum(bit for k, bit in policy.PAD_BITS.items()
            if bool(getattr(c.buttons, k)))
    lt = int(float(c.shoulder) * 255)
    if b & 0x60 and not lt:
        lt = 255
    return (b, axis(c.main_stick.x), axis(c.main_stick.y),
            axis(c.c_stick.x), axis(c.c_stick.y), lt, 0)


class Follower:
    def __init__(self, model, port, opponent, stage="final-destination",
                 early=0, temperature=1.0, frames=18):
        from slippi_ai import eval_lib, policies, saving
        self.seen, self.frames = Seen(), frames
        self.bridge = policy.PolicyPlayer.__new__(policy.PolicyPlayer)
        b = self.bridge
        b.sim, b.port, b.opponent = self.seen, port, opponent
        b.stage = policy.STAGES.get(stage, 0)
        self.whole = eval_lib.build_delayed_agent(
            saving.load_state_from_disk(os.path.join(
                policy.SLIPPI_AI, "deployed_models", model)),
            console_delay=0, batch_size=1, sample_temperature=temperature)
        self.agent, self.policy = self.whole._agent, self.whole.policy
        if self.policy.platform != policies.Platform.TF:
            raise ValueError("only slippi-ai's TensorFlow policies")
        self.lag = self.policy.delay - early
        if self.lag < frames - 1:
            raise ValueError("it cannot say %d frames" % frames)
        self.embed = self.policy.controller_head.controller_embedding
        self.reset()

    def reset(self):
        self.states = []          # not yet in the memory: (game, reset)
        self.hidden = self.policy.initial_state(1)
        self.first = True
        self.last = None

    def see(self, fighters, pads):
        """The frame now, and the pads that led to it."""
        from slippi_ai import utils
        self.seen.put(fighters, pads)
        game = utils.map_single_structure(
            lambda x: np.expand_dims(np.asarray(x), 0), self.bridge.game())
        reset = np.array([self.first])
        self.whole._observation_filter.reset_batched(reset)
        self.whole._observation_filter.filter_batched(game)
        self.last = self.embed.from_state(game.p0.controller)
        self.states.append((self.policy.network.encode_game(game), reset))
        self.first = False
        if len(self.states) > self.lag + 1:
            # the oldest state goes into the memory, with the pad that is
            # `lag` after it: the one before this frame's
            from slippi_ai.data import StateAction
            old, reset = self.states.pop(0)
            _, self.hidden = self.agent._sample(StateAction(
                state=old, action=self.before, name=self.agent.name_code,
                rating=()), self.hidden, reset)
        self.before = self.last

    def warm(self, lengths):
        """Both functions compiled before a match needs them (seconds)."""
        from slippi_ai.data import StateAction
        game = self.policy.network.dummy((1,)).state
        pad, no = self.embed.dummy([1]), np.array([False])
        self.agent._sample(StateAction(
            state=game, action=pad, name=self.agent.name_code, rating=()),
            self.hidden, no)
        for n in lengths:
            self.agent._multi_sample([(game, no)] * n, pad, self.hidden)

    def expect(self, frames=None):
        """Their next `frames` raw pads, or [] while too little is seen."""
        if len(self.states) < self.lag + 1:
            return []
        out, _ = self.agent._multi_sample(
            self.states[:frames or self.frames], self.last, self.hidden)
        return [raw(self.embed.decode(first(o.controller_state)))
                for o in out]


def first(tree):
    """The one of a batch of one."""
    from slippi_ai import utils
    return utils.map_single_structure(lambda x: np.asarray(x)[0], tree)


def serve():
    """A match as it goes: every line is answered with one."""
    answers = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)                 # stray prints: to standard error

    def say(**what):
        answers.write(json.dumps(what) + "\n")
        answers.flush()
    f = None
    for line in sys.stdin:
        msg = json.loads(line)
        if "load" in msg:
            try:
                f = Follower(msg["load"], msg["port"], msg["opponent"],
                             early=msg["early"],
                             temperature=msg["temperature"],
                             frames=max(msg["frames"]))
                f.warm(msg["frames"])
                say(ready=True, most=f.lag + 1)
            except Exception as e:
                say(ready=False, error="%s: %s" % (type(e).__name__,
                                                   str(e)[:300]))
            continue
        if not all(msg["see"]):
            f.reset()
            say(**({"id": msg["id"], "next": []} if "id" in msg else {}))
            continue
        f.see(msg["see"], msg["pads"])
        if "id" in msg:
            say(id=msg["id"], next=f.expect(msg["frames"]))
        else:
            say()


def main():
    """follow.py MATCH OUT HOW MODEL: `HOW` "peek" or "EARLY,TEMPERATURE"."""
    if sys.argv[1:] == ["--serve"]:
        return serve()
    match, out, how, model = sys.argv[1:]
    m = json.load(open(match))
    frames, asked, said, took = m["whole"], set(m["at"]), {}, [[], []]
    none = [0] * 7
    if how == "peek":
        import policy_server
        game = policy_server.Game()
        p = policy.PolicyPlayer(game, 1, 0, os.path.join(
            policy.SLIPPI_AI, "deployed_models", model), console_delay=1)
        for t, (fighters, _, _) in enumerate(frames):
            if not all(fighters):
                continue
            pads = frames[t - 1][1:] if t else (none, none)
            game.p = fighters
            for i in (0, 1):
                game.h.pads[i].update(zip(KEYS, pads[i]))
            start = time.perf_counter()
            p.act()
            took[0].append(time.perf_counter() - start)
            if t in asked:
                start = time.perf_counter()
                got = [raw(p.agent.decode_controller(
                    first(o.controller_state)))
                    for o in list(p.agent._output_queue)]
                took[1].append(time.perf_counter() - start)
                said[t] = (got + got[-1:] * 18)[:18]
    else:
        early, temperature = how.split(",")
        f = Follower(model, 1, 0, early=int(early),
                     temperature=float(temperature))
        for t, (fighters, _, _) in enumerate(frames):
            if not all(fighters):
                f.reset()
                continue
            start = time.perf_counter()
            f.see(fighters, frames[t - 1][1:] if t else (none, none))
            took[0].append(time.perf_counter() - start)
            if t in asked:
                start = time.perf_counter()
                said[t] = f.expect()
                took[1].append(time.perf_counter() - start)
    took = [sorted(x[len(x) // 10:]) for x in took]    # (not the compiling)
    json.dump(dict(said=said, ms=[
        [round(1000 * x[int(len(x) * q)], 2) for q in (0.5, 0.95)]
        for x in took if x]), open(out, "w"))


if __name__ == "__main__":
    main()
