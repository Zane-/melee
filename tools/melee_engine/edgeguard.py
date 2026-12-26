"""Guarding the ledge: the player's ways back known before they choose one.

The search (general.py) guards weakly: of a player off the stage it asks
whether one plain way home gets there, and where it does not counts the
stock as taken (wrong 3 times in 4: they had another way), and where it
does it guards against their next move, not where they are going to be.
Here it is what the tech chase is (chase.py), for a player off the stage:

1. their ways back: the routes recover.py plays ahead for a fighter that
   recovers (`recover.decide`, `collect`), from where they are, a few of
   them kept that stand for the rest (`ways`). Each shows on the frame it
   parts from the others, and is seen `react` frames later;
2. how the guard waits until then (`stances`): where it is, at the edge,
   some way in to cover a landing, or on the ledge, taken and held; or a
   read: the answer to one way begun without waiting to see it;
3. its answer to each way from the frame it is seen on, searched with the
   wait as the search's pre-roll and the way as the player's inputs
   (`cover`). The game says what comes of it: whether they still have a way
   back after the hit, and whether the guard has one itself where the
   answer takes it off the stage. One that does not is no answer.

"sure": it connects (or the ledge is held) before the player can do
anything about it, on nearly every route home that looked the same when it
was seen (`alike`), and by then they had chosen; "late": they could still
change what they do, or it holds for a part of those routes only (`odds`).
A hit due after they can act again is none. Each is worth what one of its
kind did when it was played (`SURE`, `OPEN`, `UNDECIDED`). The waits
against the ways are a matrix game, mixed as `chase.choose` mixes a tech
chase's, the player's habits trusted as far as there.

    tab = table(n, guard=0, player=1, react=15)     # the game untouched
    s = chase.choose(n, tab, played=[], prior={}, rng=rng)

`Guard` plays it, a pad a frame. Whatever it decides is for `react` frames
after what it saw: a table made now may change nothing before that.
"""
import math
import random
import threading
import time

from melee_actor.ahead import look
from melee_engine import chase as CH
from melee_engine import recover as RC
from melee_engine import sense as S
from melee_engine.contracts import searched
from melee_engine.search import preroll

NONE = (0, 0, 0, 0, 0, 0, 0)
X, R = 0x400, 0x20
WAYS = 5                  # ways back a table covers, at most
BUDGET = 56               # routes played to find them
APART = 8.0               # units: routes that never part further are one way
SHOWN = 5.0               # units: a way has shown itself
FIT = 9.0                 # units off its path a player is still on a way
SPOTS = (5.0, 16.0, 30.0)       # units in from the edge it may wait at
RUNS = (2, 4, 7, 10, 14, 19, 25, 32, 40, 50, 62)     # frames toward a spot
GROUND = ("fsmash,dsmash,usmash,ftilt,dtilt,utilt,grab,down_b,dash_attack,"
          "sh_nair,sh_fair,sh_bair,sh_dair,fh_nair,fh_fair,fh_bair,fh_dair")
HOLDS = "none,in,walk_in"  # how it moves before a move from the ground
AIR = "nair,fair,bair,uair,dair"
SEARCH = dict(scan=3, near=40, enough=5, trial=20)
AFTER = 80                # frames after a way is seen an answer has
THEIRS = 15               # frames the player takes to see what it does
SAFE = 0.85               # a sure one holds over this much of what it may be
# what an answer is worth of its hit, by how often one of its kind did hit
# when it was played (480 tries of the drill fox-recovery-mixup, four guards
# at a reaction of 18): a sure one 85 in 100, a late one 75, and half of
# that where they had not chosen for good yet at what was seen of them
SURE, OPEN, UNDECIDED = 0.85, 0.75, 0.5
KO, HIT = 1.0, 0.25       # the stock; a hit they come back from
LOOK = 75                 # frames looked ahead for where a run ends
GRAB_MOST = 85            # ... and for the ledge to be taken
GRACE = 0.05              # s: what follows a hit, still played after the end
# what a way is known by afterwards: the special it used, by the game's own
# number for the move (FtMoveId; the state's "move"), or an air dodge
MOVES, AIRDODGE = {19: "side_b", 20: "up_b"}, 236
FIRST = 4                 # routes home played before the others
TRIED = 2                 # answers followed past their hit, a cell
LIKE = 4                  # routes an answer is tried against beside its way
MISSED = 15               # frames past its hit it is still followed, live
ALIKE = 4.0               # units: routes closer than this are one of them


UNDER = -20.0             # below this is under the stage (a throw into the
                          # floor takes a fighter to -7 on it)


def off_stage(p, half):
    """Off the stage and not hanging from it: what is guarded against."""
    return p["state"] > 13 and bool(p["air"]) and \
        p["state"] not in RC.LEDGE_ALL and \
        p["state"] not in S.CAPTURED and p["state"] not in S.THROWN and (
            abs(p["x"]) > half or p["y"] < UNDER)


def _pads(segs):
    return RC.frames(segs)


def _plan(segs):
    from melee_engine.behave import raw_pad
    return [(k, raw_pad(raw)) for k, raw in segs if k > 0]


def pressed(raw):
    """Something begun: a button, or the C-stick (a smash, an aerial)."""
    return bool(raw[0] or raw[3] or raw[4])


def home(game, port, target, rng, budget=12, ends=RC.GOOD, one=False):
    """Of the routes played for `port`, the share that get it back, the
    other standing still: 0 where it has no way back. A few first, and only
    if none of them does, the rest of `budget`. `ends`: where counts as
    back. `one`: only whether there is a way (more than 0)."""
    got = []
    RC.decide(game, port, target, [], [(1, NONE)], rng, budget=budget,
              horizon=260, predict=False, workers=1, collect=got, near=False,
              quick=True, first=FIRST, ends=ends, one=one)
    good = sum(c.res.end in ends for c in got)
    return good / float(len(got)) if good else 0.0


# ---- the player's ways back -----------------------------------------------

def _apart(a, b):
    """The first frame two paths are SHOWN units apart, and the most they
    ever are."""
    first, most = None, 0.0
    for i in range(max(len(a), len(b))):
        p, q = a[min(i, len(a) - 1)], b[min(i, len(b) - 1)]
        d = math.hypot(p[0] - q[0], p[1] - q[1])
        if first is None and d > SHOWN:
            first = i + 1
        most = max(most, d)
    return first, most


def ways(n, player, guard, their, rng, workers=6, most=WAYS):
    """The player's ways back from here, the guard playing `their` ([(k,
    raw)], its pads already promised, then nothing): [dict(name, key, segs,
    path, end, at (the frame they hang or stand), free, commit (the frame
    from which nothing can be changed, or None), share (how likely, by the
    routes' own worth), show (the frame it has parted from every other))],
    likeliest first; `tried`, `good`: of how many routes."""
    got = []
    out = RC.decide(n, player, guard, [], their, rng, budget=BUDGET,
                    predict=False, workers=workers, collect=got, quick=True)
    good = [c for c in got if c.res.end in RC.GOOD and c.res.path and
            c.score > 0]
    if out is None or not good:
        return [], len(got), 0
    best = max(c.score for c in good)
    good.sort(key=lambda c: -c.score)
    kept = []
    for c in good:
        w = math.exp((c.score - best) / 16.0)
        near = [(k, _apart(c.res.path, k["path"])[1]) for k in kept
                if k["end"] == c.res.end]
        near = min(near, key=lambda x: x[1], default=None)
        if near is not None and (near[1] <= APART or len(kept) >= most):
            near[0]["share"] += w
            continue
        if len(kept) >= most:
            continue
        kind = RC.route_key(c.kind + ">" + c.res.end)
        at = c.commit(c.k, c.g) if c.commit is not None else None
        kept.append(dict(name=kind, key=kind, label=c.label, segs=c.segs,
                         path=c.res.path, end=c.res.end, at=c.res.frame,
                         free=c.res.free or c.res.frame, commit=at, share=w))
    names = [w["name"] for w in kept]
    total = sum(w["share"] for w in kept)
    for i, w in enumerate(kept):
        if names.count(w["key"]) > 1:
            w["name"] = "%s %d" % (w["key"], names[:i + 1].count(w["key"]))
        w["share"] /= total
        others = [_apart(w["path"], v["path"])[0] for v in kept if v is not w]
        w["show"] = max([1] + [x for x in others if x is not None])
        w["pool"] = good
    kept.sort(key=lambda w: -w["share"])
    return kept, len(got), len(good)


def alike(opts, w, j):
    """What else the player may be flying when `w` is what `j` frames of
    flight look like: the routes home nearer to it then than to any other
    way of `opts`, in range of FIT, but not the same later on. [(part of
    the whole, segs, free)], `w` itself first; the parts sum to 1. The
    guard sees `j` frames of a way and answers all of these."""
    def at(path):
        return path[min(max(j, 1), len(path)) - 1]

    def gap(a, b):
        return math.hypot(a[0] - b[0], a[1] - b[1])
    best = max(c.score for c in w["pool"])
    mine = at(w["path"])
    out = [[0.0, w["segs"], w["free"], w["path"]]]
    for c in w["pool"]:
        here = at(c.res.path)
        d = gap(here, mine)
        if d > FIT or any(gap(here, at(v["path"])) < d for v in opts
                          if v is not w):
            continue
        near = min((_apart(c.res.path, o[3])[1], i)
                   for i, o in enumerate(out))
        part = math.exp((c.score - best) / 16.0)
        if near[0] > ALIKE and len(out) <= LIKE:
            out.append([part, c.segs, c.res.free or c.res.frame,
                        c.res.path])
        else:
            out[near[1]][0] += part
    out[0][0] = max(out[0][0], 0.05)
    total = sum(o[0] for o in out)
    return [(o[0] / total, o[1], o[2]) for o in out]


# ---- how the guard waits --------------------------------------------------

def _squat(game, guard, target, lead):
    """The frames of its jump squat, from its attributes as the game plays
    them."""
    rows = look(game, guard, target, _plan(lead + [(1, (X,) + NONE[1:]),
                                                   (9, NONE)]), stop=0).rows
    return max(2, sum(r.a_state == 24 for r in rows))


def stances(games, guard, target, prefix, side, half, team):
    """([(name, pads, the frame it hangs from the ledge or None)], the
    first frame the guard is free): from the frame after `prefix`, each a
    pad a frame; past their end nothing is pressed."""
    game = games[0]
    head = RC.segments(prefix)
    rows = look(game, guard, target, _plan(head + [(50, NONE)]), stop=0).rows
    base = len(prefix)
    free = next((i + 1 for i, r in enumerate(rows)
                 if i >= base and (r.a_state in S.FREE or
                                   r.a_state in S.LEDGE)), None)
    if free is None:
        return [("stand", list(prefix), None)], len(rows)
    r0 = rows[free - 1]
    lead = list(prefix) + [NONE] * (free - 1 - base)
    if r0.a_state in S.LEDGE:
        up = lead + [NONE] * 2 + [(0, -127 * side, 0, 0, 0, 0, 0)]
        return [("ledge", lead, 1), ("up", up, None)], free
    if r0.a_air:
        return [("stand", lead, None)], free
    out = [("stand", lead, None)]
    x0 = r0.a_x * side                    # toward the edge is up
    lead_segs = RC.segments(lead)

    def run(game, item):
        amount, k = item
        segs = lead_segs + [(k, (0, amount * side, 0, 0, 0, 0, 0)),
                            (LOOK - k, NONE)]
        rs = look(game, guard, target, _plan(segs), stop=0).rows
        at = [r.a_x * side for r in rs]
        return at[len(lead) + k - 1], rs[-1]
    asks = [(sign * v, k) for v in (127, 60) for k in RUNS
            for sign in (1, -1)
            if k * (1.3 if v == 127 else 0.4) <
            (half - x0 + 15 if sign > 0 else x0 - half + 45)]
    ends = [(a, r) for a, r in zip(asks, team.map(run, asks))
            if r is not None]
    for spot in SPOTS:
        want = half - spot
        if abs(want - x0) < 5.0:
            continue
        fit = [(abs(last.a_x * side - want) + 0.15 * k, amount, k)
               for (amount, k), (_, last) in ends
               if not last.a_air and last.a_state in S.FREE and
               last.a_x * side < half - 2.0]
        if fit and min(fit)[0] < 14.0:
            _, amount, k = min(fit)
            out.append(("%d in" % spot, lead +
                        [(0, amount * side, 0, 0, 0, 0, 0)] * k, None))
    # the ledge: turned to face the stage, a wavedash or a hop back off it
    squat = _squat(game, guard, target, lead_segs)
    runs = [(0, 0)] + [(a, k) for (a, k), (mid, _) in ends
                       if a > 0 and half - 48.0 < mid < half - 1.0]
    runs = sorted(runs, key=lambda r: r[1] / (1.0 if r[0] == 127 else 0.6))
    asks = []
    for amount, k in runs[:7]:
        go = [(k, (0, amount * side, 0, 0, 0, 0, 0))] if k else []
        turn = [(1, (0, -127 * side, 0, 0, 0, 0, 0))]
        for deg in (-17, -35, -60):
            a = math.radians(deg)
            asks.append(go + turn + [
                (1, (X,) + NONE[1:]), (squat - 1, NONE),
                (2, (R, int(127 * math.cos(a)) * side,
                     int(127 * math.sin(a)), 0, 0, 0, 255))])
        for k2 in (0, 6, 14):
            asks.append(go + turn + [
                (1, (X, 127 * side, 0, 0, 0, 0, 0)),
                (squat + k2, (0, 127 * side, 0, 0, 0, 0, 0)),
                (45, (0, -70 * side, 0, 0, 0, 0, 0))])

    def hang(game, segs):
        segs = lead_segs + segs
        segs = segs + [(max(1, len(lead) + GRAB_MOST -
                            sum(k for k, _ in segs)), NONE)]
        rs = look(game, guard, target, _plan(segs), stop=0).rows
        return next((i + 1 for i, r in enumerate(rs)
                     if r.a_state in S.LEDGE), None)
    if x0 > half - 75.0:
        took = [(at, segs) for at, segs in zip(asks, team.map(hang, asks))]
        took = [(at, i) for i, (_, at) in enumerate(took) if at]
        if took:
            at, i = min(took)
            pads = lead + _pads(asks[i])
            out.append(("ledge", pads[:at], at))
    return out, free


# ---- an answer ------------------------------------------------------------

def _late(w, at, began):
    """Whether the player could still do something about what connects on
    frame `at`, begun on `began`."""
    if at - began <= THEIRS + 3 or at > w["at"]:
        return False
    return w["commit"] is None or w["commit"] > began + THEIRS


def after(game, guard, player, mine, theirs, rng, half):
    """The player's share of routes home once both have played these pads
    (raw, one a frame): 1.0 where they need none, 0.0 where there is none
    or they are gone."""
    from melee_engine.fork import Fork
    from melee_engine.player import go
    with Fork(game) as g:
        gone = go(g, guard, player, mine, theirs) is None
        them = g.state()["p"][player]
        if gone or them is None or them["state"] <= 13:
            return 0.0
        if off_stage(them, half) or (them["state"] in RC.DAMAGE and
                                     them["air"]):
            return home(g, player, guard, rng)
        return 1.0


def safe(game, guard, player, mine, theirs, rng, half):
    """Whether the guard, having played all of `mine`, is on the stage or
    has a way back onto it: not to the ledge, which the player may hang
    from by then. (The line whole, not up to its hit: they may do something
    else, and it misses.)"""
    from melee_engine.fork import Fork
    from melee_engine.player import go
    with Fork(game) as g:
        long = mine + [NONE] * 3
        gone = go(g, guard, player, long,
                  (list(theirs) + [NONE] * len(long))[:len(long)]) is None
        me = g.state()["p"][guard]
        if me is None or me["state"] <= 13:
            return False
        if gone:
            return not me["air"] and abs(me["x"]) < half
        if not me["air"] or (abs(me["x"]) < half - 6.0 and me["y"] > -2.0):
            return True
        return home(g, guard, player, rng, 16, ("stage",), True) > 0.0


def _worth(dmg, left):
    """A hit's worth: the stock where they have no way back after it, else
    by how few they have left, and a little its damage."""
    if left <= 0.0:
        return KO
    return min(0.9, HIT + 0.45 * max(0.0, 1.0 - 2.0 * left) + dmg / 150.0)


def holds_over(game, guard, player, mine, at, w, until=None):
    """The part of the ways that look like `w` (`alike`) the pads `mine`,
    that hit it on frame `at`, still hit, before the player can act again.
    Out of time (`until`): of those tried, and never a sure one's."""
    if len(w.get("like") or ()) < 2:
        return 1.0
    got = w["like"][0][0]         # (its own: the search's)
    tried = got
    if until is not None:
        mine = mine[:at + MISSED]
    plan = _plan(RC.segments(mine) + [(1, NONE)])
    for part, segs, free in w["like"][1:]:
        if until is not None and time.time() > until:
            return min(got / tried, SAFE - 0.01)
        tried += part
        seen = look(game, guard, player, plan, stop=1, their=segs)
        at = seen.frame if seen.contact == "hit" else next(
            (i for i, x in enumerate(seen.rows)
             if x.t_state in S.CAPTURED), None)
        if at is not None and at + 1 <= free:
            got += part
    return got


def answers(game, guard, player, w, prefix, horizon, moves, holds, rng, half,
            extra=(), until=None):
    """The best answers found to way `w` having played `prefix`: [(worth,
    dict)]. `extra`: pads played after `prefix` first (a getup, a drop off
    the ledge and the jump). `until`: the time it must be done by."""
    raws = list(prefix) + list(extra)
    if len(raws) + 4 >= horizon:
        return []
    preroll(game, raws)
    limit = {} if until is None else dict(
        ms=max(5.0, (until - time.time()) * 1000.0))
    r = searched(game, guard, player, w["segs"], horizon, then=moves,
                 hold=holds, stop=1, hit=10, held=50, fresh=1, **SEARCH,
                 **limit)
    seen, best = set(), []
    good = [l for l in r.lines if l.contact in ("hit", "grab") and
            l.taken == 0]
    good.sort(key=lambda l: -(l.dmg - 0.15 * l.contact_at +
                              (60 if l.ko > 0 else 0)))
    for l in good:
        name = l.moves[-1]
        if name in seen:
            continue
        seen.add(name)
        late = _late(w, l.contact_at, len(prefix))
        unsaid = w["commit"] is not None and w["commit"] > w.get("seen", 0)
        part = (OPEN if late else SURE) * (UNDECIDED if unsaid else 1.0)
        if best and KO * part <= max(v for v, _ in best):
            continue              # (it can be no better, whatever follows)
        if until is not None and time.time() > until + GRACE:
            break                 # (no time to say what comes of it)
        pads = l.raw()
        mine = raws + pads
        theirs = _pads(w["segs"])
        if not safe(game, guard, player, mine, theirs, rng, half):
            continue              # no way back of its own: no answer
        # (through the hit's freeze, then where they can go)
        left = 0.8 if l.contact == "grab" else after(
            game, guard, player, mine[:l.contact_at + 14],
            theirs[:l.contact_at] + [NONE] * 14, rng, half)
        odds = holds_over(game, guard, player, mine, l.contact_at, w,
                          until)
        v = _worth(l.dmg, left) * part * odds
        best.append((v, dict(kind="late" if late or unsaid or odds < SAFE
                             else "sure",
                             odds=odds, at=l.contact_at, contact=l.contact,
                             line=l.names, pads=list(extra) + pads, worth=v,
                             left=left)))
        if len(best) >= TRIED:
            break
    return best


NOTHING = dict(kind=None, worth=0.0, pads=None, line=None, at=None,
               contact=None)


def waiting(game, guard, player, stance, w, see):
    """What the wait itself does to way `w`: where it takes the stock (the
    ledge held), the cover that says so (`held`), else None."""
    _, pads, hang = stance
    path = (list(pads) + [NONE] * see)[:max(see, len(pads))]
    res = RC.route(game, player, guard, w["segs"], RC.segments(path) +
                   [(1, NONE)], 420, quick=True)
    if res.end != "lost":
        return None
    late = _late(w, min(res.frame, w["at"]), hang or see)
    return dict(NOTHING, kind="late" if late else "sure", held=True,
                worth=KO * (OPEN if late else SURE), at=res.frame,
                pads=[NONE], line="held", left=0.0)


def parts(stance, see):
    """The searches an answer out of `stance` takes, done side by side:
    three once it hangs from the ledge, one on the stage, none between."""
    hang = stance[2]
    return 1 if hang is None else 3 if see >= hang else 0


def cover(game, guard, player, stance, w, see, part, rng, half, side,
          until=None):
    """The guard's answer to way `w` out of `stance`, from frame `see` + 1
    on, by search `part` of `parts`: dict(kind, at, worth, pads, line,
    left (the share of routes home the player has after it))."""
    _, pads, hang = stance
    prefix = (list(pads) + [NONE] * see)[:see]
    extra, moves, holds = (), GROUND, HOLDS
    if hang is not None:
        # (its hands on the ledge: dropped with the jump and an aerial, up
        # and then, the attack)
        down = [(0, 0, -127, 0, 0, 0, 0)] if see > hang + 8 else \
            [NONE] * 8 + [(0, 0, -127, 0, 0, 0, 0)]
        up = down[:-1] + [(0, -127 * side, 0, 0, 0, 0, 0)] + [NONE] * 34
        extra, moves, holds = (
            (down + [(X, 0, 0, 0, 0, 0, 0)] + [NONE] * 2, AIR, "none,in"),
            (up, GROUND, "none,in"),
            (down[:-1], "ledge_attack", "none"))[part]
    found = answers(game, guard, player, w, prefix,
                    min(see + AFTER, w["free"], 240), moves, holds, rng,
                    half, extra, until)
    return max(found, key=lambda x: x[0])[1] if found else NOTHING


# ---- the table ------------------------------------------------------------

def table(n, guard, player, react, half, prefix=(), rng=None, workers=12,
          deadline=None, reads=True, going=(), hang=None):
    """The waits and the answer of each to each way back (the module's
    text), or None where the player has none, or is not off the stage.
    `prefix`: the guard's pads already decided, `react` of them at least
    (what it sees now it can act on no sooner). `going`: what it would go on
    to press after them, a wait of its own ("on"), `hang` the frame it
    then hangs from the ledge. As chase.table's: dict(kind
    "edgeguard", options (the ways), stances [dict(name, pads, covers {way:
    cover}, read)], see {way: the frame it is seen by}, start, wall,
    searches, partial)."""
    t0 = time.time()
    until = None if deadline is None else t0 + max(0.05, deadline)
    rng = rng or random.Random(0)
    prefix = [tuple(p) for p in prefix]
    prefix += [NONE] * (react - len(prefix))
    st = n.state()
    me, them = st["p"][guard], st["p"][player]
    if me is None or them is None:
        return None
    side = 1 if them["x"] >= 0 else -1
    games = RC.copies(n, workers) if workers >= 2 else []
    own = games or [n]
    times = {}
    try:
        lookers = own[1:] if len(own) > 3 else own
        box = {}
        their = RC.segments(prefix) + [(1, NONE)]

        def routes():
            try:
                box["ways"] = ways(own[0], player, guard, their, rng,
                                   workers=max(1, len(games) // 2))
            except Exception as e:
                box["error"] = e
        t = threading.Thread(target=routes, daemon=True)
        if lookers is own:
            routes()
        else:
            t.start()
        team = RC.Team(n, 0, lookers)
        waits, free = stances(lookers, guard, player, prefix, side, half,
                              team)
        if any(tuple(raw) != NONE for raw in going):
            waits.append(("on", prefix + [tuple(x) for x in going], hang))
        times["waits"] = (time.time() - t0) * 1000.0
        if lookers is not own:
            t.join()
        if "error" in box:
            raise box["error"]
        opts, tried, good = box["ways"]
        times["ways"] = (time.time() - t0) * 1000.0
        if not opts:
            return dict(kind="edgeguard", options=[], stances=[], tried=tried,
                        see={}, start=len(prefix) + 1, partial=False,
                        wall=times["ways"], searches=0, times=times)
        see = {w["name"]: max(w["show"] + react, len(prefix)) for w in opts}
        for w in opts:
            w["seen"] = see[w["name"]] - react
            w["like"] = alike(opts, w, w["seen"])
        for w in opts:
            del w["pool"]
        team = RC.Team(n, 0, own)
        cells = [(s, w) for w in opts for s in waits]
        found = {}
        for (s, w), c in zip(cells, team.map(
                lambda game, x: waiting(game, guard, player, x[0], x[1],
                                        see[x[1]["name"]]), cells, until)):
            if c is not None:
                found[(s[0], w["name"])] = c
        rest = [(s, w, part, rng.random()) for s, w in cells
                if (s[0], w["name"]) not in found
                for part in range(parts(s, see[w["name"]]))]
        searches = 0

        def one(game, item):
            s, w, part, seed = item
            return cover(game, guard, player, s, w, see[w["name"]], part,
                         random.Random(seed), half, side, until)
        for (s, w, _, _), c in zip(rest, team.map(one, rest, until)):
            if c is None:
                continue
            searches += 1
            key = (s[0], w["name"])
            if key not in found or c["worth"] > found[key]["worth"]:
                found[key] = c
        out = []
        for s in waits:
            covers = {w["name"]: found.get((s[0], w["name"]), NOTHING)
                      for w in opts}
            out.append(dict(name=s[0], pads=s[1], covers=covers, read=None,
                            hang=s[2]))
        times["covers"] = (time.time() - t0) * 1000.0
        # a read: a way no wait answers well, answered from the first frame
        # it can be; against the others, what that line comes to
        lines = []
        if reads and (until is None or time.time() < until):
            weak = [w for w in opts if max(
                s["covers"][w["name"]]["worth"] for s in out) < 0.5][:3]
            stand = (waits[0][0], waits[0][1], waits[0][2])

            def read(game, item):
                w, seed = item
                c = cover(game, guard, player, stand, w, free, 0,
                          random.Random(seed), half, side, until)
                if not c["pads"]:
                    return None
                pads = (list(stand[1]) + [NONE] * free)[:free] + c["pads"]
                covers = {w["name"]: dict(c, pads=[NONE])}
                for v in opts:
                    if v is w:
                        continue
                    r = RC.route(game, player, guard, v["segs"],
                                 RC.segments(pads) + [(1, NONE)], 420,
                                 quick=True)
                    hit = r.end == "hit"
                    covers[v["name"]] = dict(
                        kind="late" if hit else None, pads=[NONE],
                        line="by the way", at=r.frame,
                        worth=0.2 if hit else KO if r.end == "lost" else 0.0)
                # (and missed, it must get back itself)
                if not safe(game, guard, player, pads, [],
                            random.Random(seed), half):
                    return None
                return dict(name="read " + w["name"], pads=pads, hang=None,
                            covers=covers, read=w["name"])
            lines = team.map(read, [(w, rng.random()) for w in weak], until)
        out += [s for s in lines if s]
    finally:
        for g in games:
            g.close()
    return dict(kind="edgeguard", options=opts, stances=out, see=see,
                start=len(prefix) + 1, tried=tried, good=good,
                wall=(time.time() - t0) * 1000.0, searches=searches,
                partial=searches < len(rest), times=times)


def describe(tab):
    """The table as lines for a person."""
    out = ["%d ways of %s good routes (%d tried); %d searches, %.0f ms%s" % (
        len(tab["options"]), tab.get("good"), tab["tried"], tab["searches"],
        tab["wall"], ", not all" if tab["partial"] else "")]
    for w in tab["options"]:
        out.append("  %-24s %2.0f%% shows %d, seen %d, there %d  (%s)" % (
            w["name"], 100 * w["share"], w["show"], tab["see"][w["name"]],
            w["at"], w["label"]))
    for s in tab["stances"]:
        out.append("%-22s %s" % (s["name"], "  ".join("%s %.2f %s" % (
            (c["kind"] or "-")[:4], c["worth"], (c["line"] or "")[-14:])
            for c in (s["covers"][w["name"]] for w in tab["options"]))))
    return out


# ---- playing it -----------------------------------------------------------

class Guard:
    """The guard's controller while the player is off the stage: `pad(st)`
    once a frame, None once it is over (`ended`: "back" (the player hangs
    or stands again), "hit" (the guard was), "gone"). It asks for a table,
    waits as `chase.choose` draws from it, and plays a way's answer from
    the frame its reaction allows; the table is made again when the player
    is on none of its ways, is hit, or after `EVERY` frames, each for
    `react` frames on: what it does until then is promised. `memory`: what
    this player came back by before ("edgeguard": {way's key: weight}).
    `log`: [(frame, words)]; `tables`: each one's (wall ms, ways,
    searches)."""
    kind = "edgeguard"
    EVERY = 26
    KEEP = 0.08               # a new wait must be worth this much more
    LEAD = 30                 # frames on a table is for, thought out live
    SPARE = 10                # ... the last search is begun this long before
    LATE = 2                  # frames late an answer is still played

    def __init__(self, think, port, target, react=15, half=85.0, rng=None,
                 memory=None, workers=None):
        from melee_engine.behave import Chase
        self.think, self.port, self.target = think, port, target
        self.react, self.half = react, half
        self.rng = rng or random.Random(0)
        self.memory = memory if memory is not None else {}
        self.live = bool(think.lead_for(self.kind))
        self.workers = workers or (Chase.LIVE if self.live else Chase.COPIES)
        self.frame = -1
        self.hist = []            # where the player was, a frame
        self.plan = []            # its pads from the next frame on
        self.tab = self.stance = None
        self.at = 0               # the frame `tab` counts from
        self.pending = None       # dict(tag, asked, pre)
        self.answer = None        # the way being answered
        self.hangs = -1           # the frame its hands are on the ledge
        self.going = False        # on its way there, nothing changes it
        self.need = True
        self.asked = -999
        self.way = None           # the way they were last seen on
        self.took = None          # the special they chose (MOVES)
        self.percent = None
        self.ended = None
        self.tag = 0
        self.late = 0             # tables back too late to be used
        self.log, self.tables, self.played = [], [], []

    # -- tables --------------------------------------------------------------

    def _ask(self):
        lead = self.react
        if self.live:
            lead = max(lead, self.LEAD)
        pre = list(self.plan[:lead])
        if any(map(pressed, pre)) or (self.answer and
                                      any(map(pressed, self.plan))):
            pre = list(self.plan)     # (a move begun is played out)
        pre += [NONE] * (lead - len(pre))
        rest = list(self.plan[len(pre):])
        port, target, react, half = self.port, self.target, self.react, \
            self.half
        rng = random.Random(self.rng.random())
        hang = self.hangs - self.frame if self.hangs > self.frame else None
        deadline = (lead - self.SPARE) / 60.0 if self.live else None
        workers = self.workers

        def fn(n):
            return table(n, port, target, react, half, prefix=pre, rng=rng,
                         workers=workers, deadline=deadline, going=rest,
                         hang=hang)
        self.tag += 1
        tag = ("edgeguard", id(self), self.tag)
        self.pending = dict(tag=tag, asked=self.frame, pre=pre)
        self.asked, self.need = self.frame, False
        self.think.submit(tag, fn, self.kind)

    def _collect(self):
        p = self.pending
        if p is None or not self.think.ready(p["tag"]):
            return
        self.pending = None
        tab = self.think.result(p["tag"])
        k = self.frame - p["asked"]
        if tab is None or k > len(p["pre"]):
            self.need = True      # (too late: what it was made for is past)
            self.late += tab is not None
            return
        self.tables.append((tab["wall"], len(tab["options"]),
                            tab["searches"]))
        if not tab["stances"]:
            return                # (no way back found: it looks again)
        prior = {w["name"]: w["share"] for w in tab["options"]}
        for key, seen in self.memory.get("edgeguard", {}).items():
            same = [w for w in tab["options"] if w["key"] == key]
            for w in same:
                prior[w["name"]] += seen / len(same)
        stance = CH.choose(self.think.n, tab, (), prior, self.rng)
        if stance is None:
            return
        total = sum(prior.values())

        def mean(s):
            return sum(prior[w["name"]] * CH.worth(s["covers"][w["name"]])
                       for w in tab["options"]) / total
        on = next((s for s in tab["stances"] if s["name"] == "on"), None)
        if on is not None and mean(on) >= mean(stance) - self.KEEP:
            stance = dict(on, share=1.0, worth=stance["worth"])
        self.tab, self.stance, self.at = tab, stance, p["asked"]
        self.answer = None
        self.plan = list(stance["pads"][k:])
        self.hangs = self.at + stance["hang"] if stance["hang"] else -1
        self.log.append((self.frame, "waits %s (%.2f)" % (
            stance["name"], mean(stance))))

    # -- what is seen --------------------------------------------------------

    def _see(self):
        """The way the player is on, as seen `react` frames ago; its answer
        begun on the frame it is due."""
        if self.tab is None or self.stance is None:
            return
        k = self.frame - self.at
        j = k - self.react
        if j < 1:
            return
        x, y, state, move = self.hist[self.at + j]
        doing = MOVES.get(move) if state >= 341 else None

        def off(w):
            # (its special begun by now, and they are in none, or in
            # another: near it, but not it)
            base = w["key"].partition(">")[0]
            if base in MOVES.values() and w["commit"] and \
                    j > w["commit"] + 1 and doing != base:
                return math.inf
            q = w["path"][min(j, len(w["path"])) - 1]
            return math.hypot(q[0] - x, q[1] - y)
        w = min(self.tab["options"], key=off)
        if off(w) > FIT:
            self.need = True
            self.way = None
            return
        self.way = w
        see = self.tab["see"][w["name"]]
        if self.answer is not None or self.stance["read"] or \
                not see <= k <= see + self.LATE:
            return
        c = self.stance["covers"][w["name"]]
        self.answer = w["name"]
        if c["kind"] is None or not c["pads"]:
            self.need = True      # (nothing for it from here: look again)
            return
        if not c.get("held"):
            self.hangs = -1
            self.plan = list(c["pads"])
        self.log.append((self.frame, "%s seen: %s (%s, %.2f)" % (
            w["name"], c["line"], c["kind"], c["worth"])))

    def _note(self, base, them=None):
        """What they chose, remembered: `base`, and where it ended (still
        out: where their last way was going)."""
        self.took = None
        if base is None:
            return
        if them is not None and them["state"] > 13 and (
                them["state"] in RC.LEDGE_ALL or not them["air"]):
            end = "ledge" if them["state"] in RC.LEDGE_ALL else "stage"
        else:
            end = self.way["key"].partition(">")[2] if self.way else "stage"
        CH.noted(self.memory.setdefault("edgeguard", {}),
                 "%s>%s" % (base, end))

    def _over(self, why, them=None):
        self.ended = why
        if why == "back" and self.took is None and self.way is not None:
            self._note(self.way["key"].partition(">")[0], them)
        else:
            self._note(self.took, them)
        self.stop()
        return None

    def pad(self, st):
        """This frame's raw pad, or None: over."""
        self.frame += 1
        me, them = st["p"][self.port], st["p"][self.target]
        if me is None or them is None or min(me["state"],
                                             them["state"]) <= 13:
            return self._over("gone")
        if me["state"] in RC.DAMAGE or me["state"] in S.CAPTURED or \
                me["state"] in S.THROWN:
            return self._over("hit")
        self.hist.append((them["x"], them["y"], them["state"],
                          them.get("move")))
        if them["air"]:
            self.took = "airdodge" if them["state"] == AIRDODGE else \
                MOVES.get(them.get("move"), self.took) \
                if them["state"] >= 341 else self.took
        # (landed in its lag, or knocked down on the stage: only an answer
        # already on its way is played out)
        if them["state"] in RC.LEDGE_ALL or (not them["air"] and (
                them["state"] in S.FREE or self.answer is None or
                not any(map(pressed, self.plan)))):
            return self._over("back", them)
        if self.percent is not None and them["percent"] > self.percent and \
                (them.get("hitlag") or 0) > 0:
            self.need, self.tab, self.answer = True, None, None
            self._note(self.took)
        self.percent = them["percent"]
        if not (self.answer is not None and any(map(pressed, self.plan))) \
                and self.hangs + 4 < self.frame and me["air"] and \
                me["state"] not in RC.LEDGE_ALL and (
                abs(me["x"]) > self.half or me["y"] < -5.0):
            # (nothing left to press out here, or its hit has landed: a wait
            # would only be a fall)
            return self._over("off")      # (its own recovery's)
        self._collect()
        self._see()
        # (the jump off the ledge's side begun: it goes to hang there)
        self.going = self.hangs > self.frame and \
            not any(r[0] & X for r in self.plan)
        busy = self.going or \
            self.answer is not None and any(map(pressed, self.plan))
        if self.pending is None and (
                (self.need and not self.going and
                 self.frame - self.asked >= 6) or
                (not busy and self.frame - self.asked >= self.EVERY)):
            self._ask()
            self._collect()
        raw = tuple(self.plan.pop(0)) if self.plan else NONE
        self.played.append(raw)
        return raw

    def stop(self):
        if self.pending is not None:
            self.think.forget(self.pending["tag"])
            self.pending = None
