"""The search engine's Python side (src/host/engine.c).

    from melee_engine.search import search
    res = search(n, port=1, target=0, horizon=60, budget=6000, depth=3,
                 contact=50)
    res.lines[0].names    # "dash_in+sh_nair_in"
    res.lines[0].pads     # [(frames, pad dict as Native.pad takes it)]

A line is the best the engine found starting with one first move; lines
come best first. The game is exactly as it was afterwards.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "melee_native"))

from native import BUTTONS  # noqa: E402

NAMES = {bit: name for name, bit in BUTTONS.items()}
CONTACT = {0: None, 1: "hit", 2: "shield", 3: "beaten", 4: "grab"}


class Line:
    __slots__ = ("value", "dmg", "taken", "ko", "contact", "contact_at",
                 "contact_air", "contact_state", "adv", "pos", "dist", "len",
                 "first_len", "side", "cross", "names", "segments")

    def __init__(self, text):
        v = text.split(" ", 13)
        rest = v[13] if len(v) > 13 else ""
        w = rest.split(" ", 1)
        if w[0].lstrip("-").isdigit():
            # SIDE (the target to its right, 1, or left, -1, at the line's
            # start) and CROSS (the first frame it was past the target, 0
            # never); a game built before them has neither
            side, cross, rest = rest.split(" ", 2)
            self.side, self.cross = int(side), int(cross)
        else:
            self.side, self.cross = 0, 0
        v = v[:13] + rest.split(" ", 1)
        self.value, self.dmg, self.taken = float(v[0]), float(v[1]), \
            float(v[2])
        self.ko, self.contact, self.contact_at = int(v[3]), \
            CONTACT[int(v[4])], int(v[5])
        self.adv, self.pos, self.dist = float(v[6]), float(v[7]), float(v[8])
        self.len, self.first_len = int(v[9]), int(v[10])
        # the target was in the air at the first contact; the searching
        # fighter's action state then (what it hit with)
        self.contact_air = v[11] == "1"
        self.contact_state = int(v[12])
        self.names = v[13]
        self.segments = _segments(v[14] if len(v) > 14 else "")

    @property
    def moves(self):
        return self.names.split("+")

    def pads(self):
        """[(frames, pad)] with pads as Native.pad takes them."""
        out = []
        for n, b, lx, ly, cx, cy, lt, rt in self.segments:
            pad = dict(stick=(lx / 127.0, ly / 127.0),
                       cstick=(cx / 127.0, cy / 127.0),
                       l=lt / 255.0, r=rt / 255.0)
            pad["buttons"] = [name for bit, name in NAMES.items() if b & bit]
            out.append((n, pad))
        return out

    def raw(self):
        """Per-frame raw pads: (buttons, lx, ly, cx, cy, lt, rt)."""
        out = []
        for n, *rest in self.segments:
            out += [tuple(rest)] * n
        return out

    def __repr__(self):
        return "<%s %.1f: dmg %.0f taken %.0f %s%s in %d>" % (
            self.names, self.value, self.dmg, self.taken,
            self.contact or "no contact",
            " KO" if self.ko > 0 else "", self.len)


def _segments(text):
    """"N BUTTONS LX LY CX CY L R,..." as [(frames, buttons, ...)]."""
    out = []
    for seg in text.split(",") if text else []:
        w = seg.split()
        out.append((int(w[0]), int(w[1], 16)) +
                   tuple(int(x) for x in w[2:8]))
    return out


class Answer:
    """One line of the tree (`tree=`): how often to play it (`share`), what
    it came to against each reply (`outcomes`: {reply: 1 caught, 0 got
    away, -0.5 hit first}), its `names` and raw pads."""

    __slots__ = ("share", "outcomes", "names", "segments")

    def __init__(self, text, replies):
        share, us, names, pads = (text.split(" ", 3) + [""])[:4]
        self.share, self.names = float(share), names
        self.outcomes = dict(zip(replies, (float(u) for u in us.split(","))))
        self.segments = _segments(pads)

    raw = Line.raw


class Tree:
    """The target's choices searched too (engine.c, `tree=`): `value`, what
    the mix of `answers` is worth at worst; `gap`, how far it is from the
    equilibrium; `replies` {name: share of the target's best mix}."""

    def __init__(self, text):
        value, gap, ms, frames, replies = text.split()
        self.value, self.gap = float(value), float(gap)
        self.ms, self.frames = float(ms), int(frames)
        self.replies = {}
        for r in replies.split(","):
            name, share = r.split(":")
            self.replies[name] = float(share)
        self.answers = []


class Result:
    tree = None               # a Tree, with tree= and no line that is sure

    def __init__(self, head, lines):
        w = head.split()
        self.ms, self.trials, self.frames = float(w[1]), int(w[2]), int(w[3])
        # the lines front= dropped (crossed up, overshot)
        self.crossed = int(w[5]) if len(w) > 5 else 0
        self.lines = lines

    @property
    def best(self):
        return self.lines[0] if self.lines else None


def search(n, port, target, horizon=60, budget=4000, depth=3, **weights):
    """Search PORT's lines against TARGET from the current frame. Keyword
    weights: dmg, taken, ko, pos, adv, contact, shield, hit, close, dist,
    held, lcancel; moves="dash_,sh_" (the first moves allowed, by name
    prefix), then="drift_,nair" (the moves after the first), ms=N (a time
    limit). See engine.c."""
    state = n.state()
    extra = " ".join(("%s=%s" if isinstance(v, str) else "%s=%g") % (k, v)
                     for k, v in weights.items())
    head = n._cmd("search %d %d %d %d %d %s" % (port, target, horizon,
                                                budget, depth, extra))
    lines, tree = [], None
    while True:
        reply = n._reply()
        if reply == "end":
            break
        if reply.startswith("line "):
            lines.append(Line(reply[5:]))
        elif reply.startswith("tree "):
            tree = Tree(reply[5:])
        elif reply.startswith("answer "):
            tree.answers.append(Answer(reply[7:], list(tree.replies)))
    n._state = state                       # nothing changed
    out = Result(head, lines)
    out.tree = tree
    return out


class Choice:
    """One side's candidate in a `game`: how often it is played (`share`),
    the macro's `name` ("goes_on": it is still busy), its `frames` and raw
    pads."""

    __slots__ = ("share", "name", "frames", "segments")

    def __init__(self, text):
        share, self.name, frames, pads = (text.split(" ", 3) + [""])[:4]
        self.share, self.frames = float(share), int(frames)
        self.segments = _segments(pads)

    raw = Line.raw

    def __repr__(self):
        return "%s %.2f" % (self.name, self.share)


class Game:
    """The general tree's answer (src/host/engine_game.h): `value` to PORT
    with both playing their best, `gap` how far from that the mixes are
    among the moves in the table, `open` what (PORT, TARGET) could still
    gain by a move left out of it (-1: no time to ask them all),
    `sides` ([PORT's Choices, TARGET's]), `table` (rows PORT's),
    `cells` ((frames, damage to PORT, to TARGET) of each exchange), the
    `nodes` searched, the `deepest` exchange reached, `ms`, `frames`."""

    def __init__(self, text, frames):
        value, gap, mine, theirs, nodes, deepest, ms = text.split()
        self.open = float(mine), float(theirs)
        self.value, self.gap, self.ms = float(value), float(gap), float(ms)
        self.nodes, self.deepest = int(nodes), int(deepest)
        self.frames = frames
        self.sides, self.table, self.cells = ([], []), [], []


def game(n, port, target, react=18, width=6, depth=3, budget=20000, ms=None,
         horizon=240, **weights):
    """What both fighters should do from here, whatever the position: each
    one's moves by its state, neither seeing the other's choice before
    `react` frames, `depth` exchanges ahead at most. Stops after `budget`
    frames or `ms` milliseconds with the best so far."""
    state = n.state()
    if ms is not None:
        weights["ms"] = ms
    extra = " ".join(("%s=%s" if isinstance(v, str) else "%s=%g") % (k, v)
                     for k, v in weights.items())
    head = n._cmd("search %d %d %d %d %d game=1 react=%d width=%d %s" % (
        port, target, horizon, budget, depth, react, width, extra))
    out = None
    while True:
        reply = n._reply()
        if reply == "end":
            break
        if reply.startswith("game "):
            out = Game(reply[5:], int(head.split()[3]))
        elif reply.startswith("choice "):
            _, side, text = reply.split(" ", 2)
            out.sides[int(side)].append(Choice(text))
        elif reply.startswith("row "):
            out.table.append([float(x) for x in reply[4:].split(",")])
        elif reply.startswith("cells "):
            out.cells.append([(int(f), float(a), float(b)) for f, a, b in (
                c.split(":") for c in reply[6:].split(","))])
    n._state = state                       # nothing changed
    return out


def solve(n, u):
    """A matrix game (nash.c): `u[row][column]` what the rows' side gets,
    neither seeing the other's choice. (value, the rows' mix, the
    columns')."""
    state = n._state
    w = n._cmd("engine solve %d %d %s" % (
        len(u), len(u[0]), " ".join("%.5f" % x for r in u for x in r)))
    n._state = state                       # nothing changed
    _, value, _, rows, cols = w.split()
    return (float(value), [float(x) for x in rows.split(",")],
            [float(x) for x in cols.split(",")])


def preroll(n, raws):
    """PORT's inputs for the next search's first frames, before it branches
    (raw pads, one a frame): the search is then for where they end."""
    words = ["1 %x %d %d %d %d %d %d" % tuple(r) for r in raws]
    n._cmd("engine preroll " + " ".join(words))


def player(n, segments=None):
    """The target's inputs for the next searches: [(frames, raw pad)] with
    raw pads (buttons, lx, ly, cx, cy, lt, rt); None: it holds its pad."""
    words = []
    for frames, raw in segments or []:
        b, lx, ly, cx, cy, lt, rt = raw
        words.append("%d %x %d %d %d %d %d %d" % (frames, b, lx, ly, cx, cy,
                                                  lt, rt))
    n._cmd("engine player " + " ".join(words))
