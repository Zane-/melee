"""A drill's opponent in two parts (the owner, 2026-12-25: "Our own AI model
for the macro shape of the drill, but the engine to make fine adjustments
when interactions demand it").

The body moves it: where it stands, when it comes in, what the drill is
about. A body is a drill script's behaviour (`ScriptBody`: footsies, hold,
approach ...) or a model that plays towards a goal, anything with

    pad(st, their)      this frame's raw pad
    plan(st, k)         the pads it has decided for the next k frames
    played(raw, st, their)   the engine pressed this instead (it follows on)
    again(st)           the opponent is the body's again
    close()

The engine (player.py) plays the interactions: `Meeting` says when one is
on. It decides for a frame its reaction ahead, so it takes over with the
pads the body had already decided for the frames until then; the body gets
the fighter back when the interaction is over and what the engine began has
been played out.

In a script: {"do": "hybrid", "body": {"do": "footsies"}, "close": 18}.
"""
from melee_engine import sense as S
from melee_engine.recover import DAMAGE

NONE = (0, 0, 0, 0, 0, 0, 0)
CLOSE = 18.0                  # units apart: near enough to be hit at once
ROOM = 12.0                   # further apart than CLOSE by this: over
REACH = 35.0                  # an attack this near is an interaction
CALM = 12                     # frames both must stand free and apart
LEAST = 20                    # frames the engine has it at least


def _held(f):
    """Hit, held, down, on its shield, on the ledge: not moving about."""
    s = f["state"]
    return s in DAMAGE or s in S.CAPTURED or s in S.THROWN or \
        s in S.DOWN or s in S.TECHS or s in S.SHIELD_BREAK or \
        s in S.CATCHING or s in S.LEDGE or s in S.LEDGE_OPTIONS or \
        s == S.GUARD_STUN or s == S.TUMBLE


class Meeting:
    """Is an interaction on? Begun when either is hit, held, down, on the
    ledge or off the stage, when the player attacks in reach (seen `react`
    frames late, as all it does by its own choice), or when they are
    `close`; over when none of that has been so for CALM frames, the
    fighter can move and what the engine began is played out (`rest`).
    Until it is over, `close` is ROOM further."""

    def __init__(self, port, target, react, half, close=CLOSE):
        self.port, self.target, self.react = port, target, react
        self.half, self.close = half, close
        self.seen = []            # the player, the last `react` frames
        self.on = False
        self.since = self.calm = 0
        self.why = None
        self.held = {}            # why it went on: {reason: frames}

    def _reason(self, me, them, then):
        if _held(me) or _held(them):
            return "contact"
        if any(abs(f["x"]) > self.half and f["air"] for f in (me, them)):
            return "off the stage"
        apart = abs(them["x"] - me["x"]) + 0.5 * abs(them["y"] - me["y"])
        if then["state"] in S.ATTACKING and apart < REACH:
            return "attack"
        if apart < self.close + (ROOM if self.on else 0.0):
            return "close"
        return None

    def update(self, st, rest=True):
        me, them = st["p"][self.port], st["p"][self.target]
        self.seen.append(them)
        del self.seen[:-(self.react + 1)]
        why = self._reason(me, them, self.seen[0])
        self.since += 1
        if not self.on:
            if why is not None:
                self.on, self.since, self.calm, self.why = True, 0, 0, why
            return self.on
        self.held[why] = self.held.get(why, 0) + 1
        # (a hop's landing, or the player's attack out of reach, is no part
        # of it; given back only when it can move)
        self.calm = self.calm + 1 if why is None else 0
        if self.calm >= CALM and self.since >= LEAST and rest and \
                S.free(me):
            self.on = False
        return self.on


class ScriptBody:
    """A script's behaviour as a body: begun anew each time it gets the
    fighter back."""

    def __init__(self, make):
        self.make = make          # () -> the behaviour
        self.b = make()

    def pad(self, st, their):
        if self.b.done:
            self.again(st)
        return self.b.pad(st)

    def plan(self, st, k):
        out = [tuple(raw) for raw in self.b.plan(st, k)][:k]
        return out + [NONE] * (k - len(out))

    def played(self, raw, st, their):
        pass

    def again(self, st):
        self.b.stop()
        self.b = self.make()

    def close(self):
        self.b.stop()


class Driver:
    """The two parts as one controller: `pad(st, their)` once a frame.
    `turns`: [(frame, "engine" or "body", why)]."""

    def __init__(self, body, player, meeting):
        self.body, self.player, self.meeting = body, player, meeting
        self.engine = False       # whose the fighter is
        self.frame = -1
        self.turns = []

    def _lead(self):
        p = self.player
        lead = p.think.lead_for(p.KIND)
        return max(lead, p.react) if lead else 0

    def pad(self, st, their=NONE):
        self.frame += 1
        their = tuple(their)
        p = st.get("p") or []
        if len(p) <= max(self.player.port, self.player.target) or \
                not p[self.player.port] or not p[self.player.target]:
            return NONE
        on = self.meeting.update(
            st, not self.engine or self.player.at_rest())
        if on and not self.engine:
            # what the body has decided is played while the engine thinks
            self.engine = True
            self.player.take_over(self.body.plan(st, self._lead()))
            self.turns.append((self.frame, "engine", self.meeting.why))
        elif self.engine and not on:
            self.engine = False
            self.player.let_go()
            self.body.again(st)
            self.turns.append((self.frame, "body", "over"))
        if self.engine:
            raw = tuple(self.player.pad(st, their))
            self.body.played(raw, st, their)
        else:
            raw = tuple(self.body.pad(st, their))
            self.player.follow(raw, their)
        return raw

    def close(self):
        self.player.close()
        self.body.close()
