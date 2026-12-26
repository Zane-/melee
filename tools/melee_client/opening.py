"""Where the client opens: straight at a page, a drill or a part of a drill.

    python tools/melee_client/client.py --open "crouch cancel" --part 5
    python tools/melee_client/client.py --open lab --as marth
    python tools/melee_client/client.py --places          # what can be opened

The owner, 2026-12-24: "the ability to open the game for me to any specific
page", so that saying "let's test out the crouch cancel" opens it there, as
Fox. What is asked for is found here, before a window opens, so a name that
is not known is said in the terminal; Client.open_at goes there.
"""
import re

import characters
import courses

# the pages, by the words they are asked for with
PAGES = {
    "main": ("main menu", "menu"),
    "characters": ("character select", "train"),
    "course": ("hub", "course hub"),
    "tech": ("tech skill",),
    "punish": (),
    "defense": (),
    "neutral": (),
    "lab": ("free practice",),
    "versus": ("vs",),
    "modes": ("local", "versus modes", "game modes"),
    "settings": (),
    "controls": ("settings controls",),
    "sound": ("settings sound",),
    "display": ("settings display",),
}


class NotFound(Exception):
    """Nothing, or more than one thing, is called that; says what is."""


class Place:
    """`page` (a key of PAGES, or "drill"), `character` (an id), and for a
    drill its `drill` (id) and `part` (from 0; None: where the player left
    it, its tutorial first if they have not seen it)."""

    def __init__(self, page, character="fox", drill=None, part=None):
        self.page, self.character = page, character
        self.drill, self.part = drill, part


def plain(text):
    """"L-cancel" and "l cancel" are the same words."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text).lower()).split())


def pick(text, named, what):
    """The key of `named` ({key: its names}) that `text` means: one of its
    names exactly, else the only one with a name holding every word."""
    want = plain(text)
    exact = [k for k, names in named.items()
             if want in [plain(n) for n in names]]
    found = exact or [
        k for k, names in named.items()
        if want and any(set(want.split()) <= set(plain(n).split())
                        for n in names)]
    if len(found) == 1:
        return found[0]
    if found:
        raise NotFound("\"%s\" is more than one %s: %s" % (
            text, what, ", ".join(found)))
    raise NotFound("no %s is called \"%s\". There are: %s" % (
        what, text, ", ".join(named)))


def character(text):
    """A character's id from its id or name."""
    named = {}
    for c in characters.roster():
        for one in (c, c.get("other")):
            if one is not None:
                named[one["id"]] = (one["id"], one["name"])
    return pick(text, named, "character")


def drills(cid):
    """{drill id: its names} of a character's course, those that play."""
    course = courses.load(cid)
    here = courses.scenarios()
    named = {}
    for part in (course["parts"].values() if course else ()):
        for d in part:
            if d["id"] in here:
                named.setdefault(d["id"], [
                    d["id"], d["id"].split("-", 1)[1]]).append(d["name"])
    return named


def parts(drill):
    """The names of a drill's parts, in order."""
    from melee_course import registry
    return [p["name"] for p in registry.get(drill).parts]


def find(what, part=None, who="fox"):
    """The Place asked for: a page or a drill by its name or id; `part` a
    number from 1 or words of the part's name."""
    cid = character(who)
    pages = {k: (k,) + names for k, names in PAGES.items()}
    exact = [k for k, names in pages.items() if plain(what) in names]
    if exact:
        page = exact[0]
        if part is not None:
            raise NotFound("only a drill has parts; %s is a page" % page)
        if page in ("course", "tech", "punish", "defense", "neutral") and \
                courses.load(cid) is None:
            raise NotFound("%s has no course yet" % cid)
        return Place(page, cid)
    named = drills(cid)
    if not named:
        raise NotFound("%s has no course yet, so no drills" % cid)
    drill = pick(what, named, "page or drill")
    if part is None:
        return Place("drill", cid, drill)
    names = parts(drill)
    if str(part).strip().isdigit():
        at = int(part) - 1
        if not 0 <= at < len(names):
            raise NotFound("%s has parts 1 to %d" % (drill, len(names)))
    else:
        at = pick(part, {i: (n,) for i, n in enumerate(names)}, "part")
    return Place("drill", cid, drill, at)


def places(who="fox"):
    """Everything that can be opened, as lines to print."""
    cid = character(who)
    out = ["pages: " + ", ".join(PAGES), "drills as %s:" % cid]
    for drill, names in drills(cid).items():
        out.append("  %s (%s)" % (drill, names[-1]))
        out += ["    %d  %s" % (i + 1, n)
                for i, n in enumerate(parts(drill))]
    return out
