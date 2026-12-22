"""What the offline rule-based reader knows about objects: a table, and the rules that use it.

Reading a request for a new part goes in three steps, all deterministic code:

1. `forge.sizes.scan` reads every size in the sentence as a tuple (value, unit, cue words, the noun it belongs to).
2. `find_head` names the object asked for from its head noun, not from a purpose clause: in "for my arcade buttons
   put two holes in a panel" the object is the panel; in "a washer to go over a 1/2 inch axle" it is the washer.
3. The object's own entry in `OBJECTS` places each size in that object's parameters (`make_*`). A size that cannot be
   placed, or a size the shape needs and the sentence does not give, becomes a short question; it is never dropped
   and never replaced by a default.

`judge` then compares this reading with what the older phrase rules in `ai.py` made of the same sentence: the older
result stands when it agrees with the sentence (same kind of object, every stated size in the part); otherwise the
reading here is used, or the request is asked about.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from .sizes import Scan, Size, scan

__all__ = ["OBJECTS", "Reading", "read", "judge", "find_head", "spec_numbers"]

CUSTOM_MAX = 1000.0     # the longest side the `custom` part type takes (mm)


# ----------------------------------------------------------------------------------------------- results
@dataclass
class Reading:
    """What the reader made of a request. kind: "build" (template, params, features), "ask" (question, options),
    or "none" (no opinion: the object is not one this table reads sizes for)."""
    kind: str = "none"
    obj: "Obj | None" = None
    head: str = ""                       # the object's name as typed ("axle", "panel")
    template: str = ""
    params: dict = field(default_factory=dict)
    features: list | None = None
    notes: list[str] = field(default_factory=list)     # assumptions, shown under the reply
    lead: list[str] = field(default_factory=list)      # said first: something asked for that is not in the part
    question: str = ""
    options: list[tuple[str, str]] = field(default_factory=list)   # (button label, request it sends)
    unmade: bool = False                 # the head noun is a thing FORGE has no part type for
    why: str = ""                        # when unmade: "machine" (several moving parts), "everyday" (a thing with no part type), "kind" (a variant)
    scan: Scan | None = None
    feature_question: bool = False


@dataclass
class Obj:
    key: str
    label: str                              # how the reply names it when the typed word will not do
    names: tuple[str, ...]                  # regex fragments, singular; a plural s is allowed
    family: tuple[str, ...] = ()            # part types that are this object
    make: Callable[["Ctx"], Reading] | None = None
    example: str = ""                       # a complete request that builds one (the button on a question)
    variants: tuple[tuple[str, str], ...] = ()   # (regex, name): kinds of this object FORGE does not make
    allows: str = ""                        # shape words `refusals.unsupported_shape` would stop that this object has
    made: bool = True
    differs: Callable[[str, dict], str] | None = None   # (the name typed, the built spec) -> a question when they disagree


# a washer about which nothing else is said: "a washer", "make me a plain metal washer", "a washer for a bolt"
PLAIN_WASHER = re.compile(r"\W*(?:(?:please|can|could|you|make|build|print|create|design|give|get|me|i|we|want|need|just|one|an?|the|simple|plain|basic|normal|regular|standard|small|little|flat|round|metal|steel|plastic|"
                          r"printed|pla|petg|abs|aluminum|aluminium)\s+)*washer(?:\s+(?:for|to go under)\s+(?:a|the|my)\s+(?:bolt|screw|nut))?(?:\s+please)?\W*")


class Ctx:
    """One request being placed on one object: the sizes not yet used, and helpers to take them."""

    def __init__(self, sc: Scan, obj: Obj, head: str, head_at: tuple[int, int]):
        self.scan, self.obj, self.head, self.head_at = sc, obj, head, head_at
        self.t = sc.text
        self.notes: list[str] = []
        self.lead: list[str] = []

    @property
    def free(self) -> list[Size]:
        return [s for s in self.scan.sizes if not s.used]

    def take(self, name: str, cues: tuple[str, ...] = (), nouns: tuple[str | None, ...] | None = None, quals: str = "",
             after: str = "", before: str = "", pred: Callable[[Size], bool] | None = None) -> float | None:
        """The first unused size that matches, marked as used for `name`. `nouns=None` accepts any noun; a tuple
        restricts (None in it accepts a size with no noun)."""
        for s in self.free:
            if cues and s.cue not in cues:
                continue
            if nouns is not None and s.noun not in nouns:
                continue
            if quals and not re.fullmatch(quals, s.qualifier or ""):
                continue
            if after and not re.match(rf"[\s-]*(?:{after})", s.after):
                continue
            if before and not re.search(rf"(?:{before})\s*$", s.before):
                continue
            if pred and not pred(s):
                continue
            s.used = name
            return s.mm
        return None

    def own(self, s: Size) -> bool:
        """The size is said of the object itself: no noun, or the object's own name."""
        return s.noun is None or self.is_me(s.noun)

    def is_me(self, noun: str | None) -> bool:
        return bool(noun) and (_one(noun) in self.head.split() or
                               any(re.fullmatch(rf"(?:{n})(?:e?s)?", noun) for n in self.obj.names + (re.escape(self.head),)))

    def chain(self, n: int) -> list[Size] | None:
        """An unused run of n sizes joined by x or by, with no size word of their own."""
        ids = {}
        for s in self.free:
            if s.chain:
                ids.setdefault(s.chain[0], []).append(s)
        for members in ids.values():
            if len(members) == n and len([x for x in self.scan.sizes if x.chain and x.chain[0] == members[0].chain[0]]) == n:
                return members
        return None

    def has(self, pattern: str) -> re.Match | None:
        return re.search(rf"\b(?:{pattern})\b", self.t)

    def count(self, noun: str) -> int | None:
        return self.scan.count_of(noun)

    # results
    def build(self, template: str, params: dict, features: list | None = None) -> Reading:
        left = [s for s in self.free]
        if left:
            return self.unplaced(left)
        return Reading("build", self.obj, self.head, template, params, features, self.notes, self.lead, scan=self.scan)

    def ask(self, question: str, *, feature: bool = False) -> Reading:
        if self.head not in question.lower():
            question = f"For the {self.obj.label if self.obj.label.lower() == self.head else self.head}: {question[0].lower()}{question[1:]}"
        options = [(f"Example: {self.obj.label}", self.obj.example)] if self.obj.example else []
        return Reading("ask", self.obj, self.head, question=question, options=options, scan=self.scan, feature_question=feature)

    def need(self, missing: list[str]) -> Reading:
        return self.ask(f"To build the {self.head} I also need the {_join(missing)}.")

    def unplaced(self, sizes: list[Size]) -> Reading:
        said = _join([s.shown() for s in sizes])
        return self.ask(f"I read this as {_a(self.head)}, but I can't tell which size {said} "
                        f"{'is' if len(sizes) == 1 else 'are'}. Say {'it' if len(sizes) == 1 else 'each'} with its name, "
                        "e.g. “40 mm long”.")


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _a(word: str) -> str:
    return ("an " if word[:1] in "aeio" or re.match(r"[lmnsx][ -]", word) else "a ") + word


def _g(v: float) -> str:
    return f"{round(v, 3):g}"


def _r(v: float) -> float:
    return round(v, 4)


def _over_limit(ctx: Ctx, **dims: float) -> Reading | None:
    for name, v in dims.items():
        if v > CUSTOM_MAX:
            return ctx.ask(f"The {name} of {_g(v)} mm is over the {CUSTOM_MAX:g} mm FORGE can make in this shape. "
                           f"Shall I make it {CUSTOM_MAX:g} mm, or a shorter piece?")
        if v <= 0:
            return ctx.ask(f"The {name} has to be more than zero. What should it be?")
    return None


# ----------------------------------------------------------------------------------------------- features shared by shapes
_FIT_NOUNS = ("bolt", "screw", "axle", "shaft", "rod", "pin", "stud", "spindle", "bar", "pipe", "tube", "tubing", "dowel", "post",
              "pole", "rail", "bearing", "hose", "conduit", "cable", "nail", "bit", "drill")


def _centre_hole(ctx: Ctx, limit: float, what: str, allow_fit: bool = True) -> tuple[float | None, float, Reading | None]:
    """One hole on the axis: its diameter (None when the sentence has none), its depth (0 = through)."""
    several = (ctx.count("hole") or 0) > 1 or bool(ctx.has(r"bolt circle|pcd|pitch circle"))    # then "6 mm holes" are the ring of holes
    d = ctx.take("hole", ("inner",), None, pred=lambda s: s.count in (None, 1)) \
        or ctx.take("hole", (None, "diameter", "across", "width"), ("hole", "bore"),
                    pred=lambda s: s.count in (None, 1) and s.qualifier not in ("cross", "transverse", "bolt", "mounting", "fixing")
                    and (not several or s.noun == "bore" or s.qualifier in ("centre", "center", "central", "middle", "shaft", "axle")))
    fit = None
    if allow_fit:
        fit = next((s for s in ctx.free if s.noun in _FIT_NOUNS and not ctx.is_me(s.noun) and s.cue in (None, "diameter", "outer", "across")), None)
    if fit is not None:
        if d is None:
            d = fit.mm
            fit.used = "hole"
            ctx.notes.append(f"The hole is the {fit.noun}'s size ({_g(d)} mm) exactly, with no clearance: say a larger hole for a loose fit.")
        elif d + 1e-6 >= fit.mm:
            fit.used = "fits"       # "over a 1/2 inch axle, hole 13 mm": the hole given is the one made
        else:
            return d, 0.0, ctx.ask(f"The hole ({_g(d)} mm) is smaller than the {fit.noun} it has to go over ({_g(fit.mm)} mm). Which hole size do you want?")
    depth = 0.0
    if d is not None:
        deep = ctx.take("hole depth", ("depth",)) or ctx.take("hole depth", (None,), (None,), after=r"(?:up|down|into|in\b)")
        if deep is None and ctx.has(r"blind|only go(?:es)? down|part ?way"):
            deep = ctx.take("hole depth", (None,), (None,))
            if deep is None:
                return d, 0.0, ctx.ask(f"How deep should the hole in the {what} be?")
        depth = deep or 0.0
        if d >= limit - 0.5:
            return d, depth, ctx.ask(f"The hole ({_g(d)} mm) has to be narrower than the {what} ({_g(limit)} mm). Which size should change?")
    return d, depth, None


def _bolt_circle(ctx: Ctx, od: float, inner: float, what: str) -> tuple[list, Reading | None]:
    """"eight 9 mm holes on a 120 mm bolt circle": count, hole size and circle, all three or a question."""
    n = ctx.count("hole") or ctx.count("bolt") or ctx.count("screw")
    wants = (n and n > 1) or ctx.has(r"bolt circle|pcd|pitch circle|bolt holes|bolt pattern")
    if not wants:
        return [], None
    hole = ctx.take("bolt hole", (None, "diameter", "across"), ("hole", "bolt", "screw"), pred=lambda s: s.qualifier not in ("centre", "center", "central", "middle")) \
        or ctx.take("bolt hole", (None, "diameter"), (None,), before=r"holes (?:of|at|each|each of|that are|are)")
    pcd = ctx.take("bolt circle", (None, "diameter"), ("bolt circle", "pitch circle", "pcd", "pattern")) \
        or ctx.take("bolt circle", (None, "diameter", "spacing"), None, after=r"pcd|bolt circle|pitch circle")
    missing = [w for w, v in (("number of bolt holes", n and n > 1), ("bolt hole diameter", hole), ("bolt circle diameter", pcd)) if not v]
    if missing:
        return [], ctx.need(missing)
    if pcd + hole >= od or pcd - hole <= inner:
        return [], ctx.ask(f"The bolt holes ({_g(hole)} mm on a {_g(pcd)} mm circle) must fit between the middle and the outside edge of the {what}. Which size should change?")
    if math.sin(math.pi / n) * pcd <= hole:
        return [], ctx.ask("The bolt holes would overlap each other on that bolt circle. Which size should change?")
    return [dict(op="circular_holes", count=int(n), pcd=_r(pcd), diameter=_r(hole))], None


_CROSS = r"cross[ -]?(?:hole|drill\w*|bore)|transverse hole|hole (?:across|through the side|sideways|through both walls)|side hole"


def _cross_sizes(ctx: Ctx) -> tuple[float | None, float | None] | None:
    """Take the sizes of a hole across a round part before anything else can claim them: (diameter, distance from
    the end), either None when the sentence does not give it; None when no cross hole is asked for."""
    if not ctx.has(_CROSS):
        return None
    cd = ctx.take("cross hole", (None, "diameter"), ("hole", "drill"), quals="cross|transverse") or \
        ctx.take("cross hole", (None, "diameter"), None, before=r"cross[ -]?(?:drill(?:ed)?|hole|bore)(?: of| is| at)?") or \
        ctx.take("cross hole", (None, "diameter"), ("hole",), pred=lambda s: bool(re.match(r"[\s-]*(?:hole )?(?:across|through the side|sideways|through both)", s.after)))
    return cd, ctx.take("cross hole position", ("inset",))


def _cross_hole(ctx: Ctx, taken: tuple | None, d: float, length: float, what: str) -> tuple[list, Reading | None]:
    """A hole across a round part, cut as a swept circle: its diameter and how far it is from the end."""
    if taken is None:
        return [], None
    cd, e = taken
    if cd is None:
        return [], ctx.ask("What diameter should the cross hole be, and how far from the end?")
    if e is None:
        if ctx.has(r"near (?:the |one |its )?(?:tip|end|top)|at (?:the |one )?(?:tip|end)|close to (?:the |one )?(?:tip|end)"):
            e = round(max(2 * cd, d / 2 + cd), 2)
            ctx.notes.append(f"“Near the end” has no size: the cross hole's centre is {_g(e)} mm from the end. Say e.g. “5 mm from the end” to move it.")
        elif ctx.has(r"(?:in|at|through) the (?:middle|cent(?:er|re))|half ?way"):
            e = length / 2
        else:
            return [], ctx.ask(f"How far from the end of the {what} should the cross hole be?")
    if cd >= d or e - cd / 2 <= 0 or e + cd / 2 >= length:
        return [], ctx.ask(f"The cross hole has to sit inside the {what}, clear of its ends and narrower than its diameter. Which size should change?")
    return [dict(op="sweep", path=[[_r(-d / 2 - 1), 0, _r(e)], [_r(d / 2 + 1), 0, _r(e)]], profile="circle", diameter=_r(cd), mode="cut")], None


# ----------------------------------------------------------------------------------------------- round stock
def make_round(ctx: Ctx) -> Reading:
    """Rod, bar, dowel, pin, axle, shaft: diameter and length; a flat, a cross hole, steps turned on it."""
    if ctx.has(r"hollow|tubular"):
        return make_tube(ctx)
    feature = ctx.has(r"slots?|slotted|grooves?|notch(?:es)?|pockets?|keyways?")
    if feature and not ctx.has(r"(?:no|without) (?:a |any )?" + feature[0]):
        return ctx.ask(f"I can't place “{feature[0]}” on this {ctx.head}. Should I leave that feature out?", feature=True)
    stepped = _steps(ctx)
    if stepped is not None:
        return stepped
    if ctx.has(r"both ends|each end|either end") and ctx.has(r"turn(?:ed)?|step(?:ped)?|reduc\w+|down to"):
        return Reading()            # a shaft stepped at both ends: the phrase rules read that one
    crossed = _cross_sizes(ctx)
    flat = ctx.has(r"flats?|flatted|d[ -]?(?:shaft|shaped|profile|cut)") and not ctx.has(r"flat (?:bar|plate|strip|head|belt|washer|end|ends|bottom|face)")
    fl = fd = None
    if flat:        # the flat's own sizes first, so "0.5 mm deep" is not read as the shaft's length
        fl = ctx.take("flat length", ("length",), ("flat",)) or ctx.take("flat length", (None, "length"), (None,), before=r"flat(?: for| of| along| over)?(?: the)?(?: last| first)?")
        fd = ctx.take("flat depth", ("depth",), ("flat", None))
    pair = ctx.chain(2)
    d = ctx.take("diameter", ("diameter", "outer", "thickness"), pred=ctx.own) or ctx.take("diameter", ("radius",), pred=ctx.own)
    if d is not None and any(s.used == "diameter" and s.cue == "radius" for s in ctx.scan.sizes):
        d *= 2
    length = None
    if not (pair and d is not None and len([s for s in pair if not s.used]) == 1):
        length = ctx.take("length", ("length", "height", "depth"), pred=lambda s: ctx.own(s) or s.noun in ("pin", "rod", "shaft", "bar"))
    if pair:
        rest = [s for s in pair if not s.used]
        if d is not None and length is None and len(rest) == 1:
            rest[0].used, length = "length", rest[0].mm
        elif d is None and length is not None and len(rest) == 1:
            rest[0].used, d = "diameter", rest[0].mm
        elif d is None and length is None and len(rest) == 2:
            a, b = sorted(rest, key=lambda s: s.mm)
            a.used, b.used, d, length = "diameter", "length", a.mm, b.mm
            ctx.notes.append(f"Read {a.shown()} as the diameter and {b.shown()} as the length.")
    if d is None:
        d = ctx.take("diameter", ("across", "width"), pred=ctx.own)
    if d is None and length is not None:
        d = ctx.take("diameter", (None,), pred=lambda s: ctx.is_me(s.noun) or (s.noun is None and s.unit is not None))
    if ctx.has(r"head(?:ed)?") and not ctx.has(r"no head|headless"):
        hd = ctx.take("head diameter", (None, "diameter", "across", "width"), ("head",))
        ht = ctx.take("head thickness", ("thickness", "height"), ("head",))
        missing = [w for w, v in (("shank diameter", d), ("length under the head", length), ("head diameter", hd), ("head thickness", ht)) if v is None]
        if missing:
            return ctx.need(missing)
        if hd <= d:
            return ctx.ask("The head has to be wider than the shank. Which size should change?")
        stop = _over_limit(ctx, length=length + ht, diameter=hd)
        if stop:
            return stop
        prof = [[0, 0], [_r(d / 2), 0], [_r(d / 2), _r(length)], [_r(hd / 2), _r(length)], [_r(hd / 2), _r(length + ht)], [0, _r(length + ht)]]
        return ctx.build("custom", {"base_shape": "revolve"}, [{"op": "revolve", "profile": prof}])
    missing = [w for w, v in (("diameter", d), ("length", length)) if v is None]
    if missing:
        return ctx.need(missing)
    stop = _over_limit(ctx, length=length, diameter=d)
    if stop:
        return stop
    feats: list = []
    cross, stop = _cross_hole(ctx, crossed, d, length, ctx.head)
    if stop:
        return stop
    feats += cross
    if flat:
        said = []
        if fl is None:
            fl = round(min(length / 4, max(3 * d, 10.0)), 2)
            said.append(f"{_g(fl)} mm long")
        if fd is None:
            fd = round(d / 8, 3)
            said.append(f"{_g(fd)} mm deep")
        if said:
            ctx.notes.append(f"The flat's size was not given: it is {_join(said)}, at one end. Say e.g. “flat 12 mm long, 0.5 mm deep” to change it.")
        if fd >= d / 2 or fl > length:
            return ctx.ask("The flat has to be shallower than half the diameter and no longer than the part. Which size should change?")
        feats.append(dict(op="pocket", x=_r(d / 2 - fd / 4), y=0, length=_r(1.5 * fd), width=_r(d + 2), depth=_r(fl)))
    if ctx.has(r"chamfer\w*") and not ctx.has(r"no chamfer\w*"):
        ctx.lead.append("No chamfer was added: it needs a size (say e.g. “0.5 mm chamfer”).")
    if ctx.has(r"knurl\w*") and not ctx.has(r"no knurl\w*"):
        ctx.lead.append(f"No knurl was added: FORGE does not make one, so the {ctx.head} is smooth.")
    if ctx.has(r"thread(?:ed|s)?") and not ctx.has(r"un-?threaded|no threads?|not threaded|smooth"):
        return ctx.ask(f"A threaded {ctx.head} is a different part. Do you want a plain one, or a threaded rod (say e.g. “M8 threaded rod 100 mm long”)?", feature=True)
    return ctx.build("custom", dict(base_shape="cylinder", diameter=_r(d), height=_r(length)), feats or None)


def _steps(ctx: Ctx) -> Reading | None:
    """"a 20 mm diameter for the first 50 mm then 12 mm diameter for another 30 mm": diameters, each with its length."""
    if not ctx.has(r"step(?:ped|s)?|then|shoulder(?:ed)?"):
        return None
    sizes = ctx.scan.sizes
    segs = []
    i = 0
    while i + 1 < len(sizes):
        a, b = sizes[i], sizes[i + 1]
        if a.cue in ("diameter", "outer") and re.search(r"\bfor\s+(?:the\s+|a\s+)?(?:first|next|last|another|further|remaining|rest)?\s*$", b.before) \
                and b.cue in (None, "length"):
            segs.append((a, b))
            i += 2
        else:
            i += 1
    if len(segs) < 2 or len(segs) * 2 != len(sizes):
        return None
    z, prof = 0.0, [[0, 0]]
    for a, b in segs:
        a.used, b.used = "step diameter", "step length"
        prof += [[_r(a.mm / 2), _r(z)], [_r(a.mm / 2), _r(z + b.mm)]]
        z += b.mm
    prof.append([0, _r(z)])
    stop = _over_limit(ctx, length=z)
    if stop:
        return stop
    ctx.notes.append(f"Overall length {_g(z)} mm: the steps added together.")
    return ctx.build("custom", {"base_shape": "revolve"}, [{"op": "revolve", "profile": prof}])


# ----------------------------------------------------------------------------------------------- blocks, bars, plates
def _row_of_holes(ctx: Ctx, length: float, width: float, thick: float, what: str) -> tuple[list, Reading | None]:
    """Holes in a flat piece: one in the middle, a row on a spacing, one at each end, one in each corner."""
    n = ctx.count("hole")
    corners = ctx.has(r"(?:each|every|all (?:4|the)?|the 4|4) corners?|corner holes")
    ends = ctx.has(r"(?:each|either|both) ends?|(?:at|near) the ends")
    hole_sizes = [s for s in ctx.free if s.noun in ("hole", "bore") and s.cue in (None, "diameter", "across", "width")]
    if not hole_sizes and not (n or corners or ends or ctx.has(r"holes?|drilled|bore")):
        return [], None
    if ctx.has(r"no holes?|without (?:any )?holes?|blank|undrilled"):
        return [], None
    if corners or ends or (n and n > 1) or any(s.count and s.count > 1 for s in hole_sizes):
        d = ctx.take("hole", (None, "diameter", "across", "width"), ("hole",))
        if d is None:
            return [], ctx.ask(f"What diameter should the holes in the {what} be?")
        if corners:
            inset = ctx.take("hole inset", ("inset",))
            if inset is None:
                return [], ctx.ask(f"How far in from the edges of the {what} should the corner holes' centres be?")
            if 2 * inset + d >= min(length, width) + 1e-9 or inset <= d / 2:
                return [], ctx.ask(f"Holes of {_g(d)} mm with centres {_g(inset)} mm in from the edges do not fit a {_g(length)} x {_g(width)} mm {what}. Which size should change?")
            return [dict(op="hole", x=_r(sx * (length / 2 - inset)), y=_r(sy * (width / 2 - inset)), diameter=_r(d), depth=0)
                    for sx in (-1, 1) for sy in (-1, 1)], None
        count = n or next((s.count for s in ctx.scan.sizes if s.used == "hole" and s.count), None) or (2 if ends else None)
        pitch = ctx.take("hole spacing", ("spacing",))
        if pitch is None and ends:
            inset = ctx.take("hole inset", ("inset",))
            if inset is not None and count == 2:
                pitch = length - 2 * inset
        if not count or pitch is None:
            return [], ctx.ask(f"How far apart should the {'holes' if not count else str(count) + ' holes'} in the {what} be, centre to centre?")
        from .templates.custom import MAX_FEATURES
        if count > MAX_FEATURES:
            return [], ctx.ask(f"This {what} can have at most {MAX_FEATURES} holes. How many should I use?", feature=True)
        centres = [_r((i - (count - 1) / 2) * pitch) for i in range(count)] if pitch > d else []
        if not centres or any(_r(b - a) <= _r(d) for a, b in zip(centres, centres[1:])):
            return [], ctx.ask(f"The hole centres must be more than {_g(d)} mm apart. What spacing should I use?", feature=True)
        span = pitch * (count - 1)
        if span + d >= length or d >= width:
            return [], ctx.ask(f"{count} holes of {_g(d)} mm, {_g(pitch)} mm apart, do not fit a {_g(length)} x {_g(width)} mm {what}. Which size should change?")
        ctx.notes.append(f"The {count} holes are in a row along the length, centred on the {what}.")
        return [dict(op="hole", x=x, y=0, diameter=_r(d), depth=0) for x in centres], None
    d, depth, stop = _centre_hole(ctx, min(length, width), what, allow_fit=False)
    if stop:
        return [], stop
    if d is None:
        if ctx.has(r"holes?|drilled"):
            return [], ctx.ask(f"What diameter should the hole in the {what} be, and where?")
        return [], None
    if depth and depth >= thick:
        return [], ctx.ask(f"A hole {_g(depth)} mm deep would go through a {what} {_g(thick)} mm thick. What depth should I use?")
    if not ctx.has(r"middle|cent(?:er|re)|through it|straight (?:down|through)"):
        ctx.notes.append("The hole is in the middle. Say “a hole at x=10 y=5” to place it yourself.")
    return [dict(op="hole", x=0, y=0, diameter=_r(d), depth=_r(depth))], None


def make_block(ctx: Ctx) -> Reading:
    """Block, cube, bar, strip, shim, plate as a plain rectangular solid: length, width, thickness; holes."""
    if ctx.has(r"round|circular|dia(?:meter)?|ø") and not ctx.has(r"square|rectang\w+|flat bar|hole|bore|slot") and re.fullmatch(r"bar|shim|stock|blank|spacer", ctx.head):
        return (make_disc if ctx.head == "shim" else make_round)(ctx)
    thin = bool(re.search(r"plate|panel|sheet|strip|shim|faceplate", ctx.head))
    L = W = H = None
    cube = re.search(r"cube", ctx.head)
    side = ctx.take("side", ("side",), pred=ctx.own)
    if cube:
        side = side or ctx.take("side", (None, "length", "width", "height", "across"), pred=ctx.own)
        if side is None:
            return ctx.need(["side length"])
        L = W = H = side
    trio, duo = ctx.chain(3), ctx.chain(2)
    if not cube and trio and all(s.cue is None for s in trio):
        for s, name in zip(trio, ("length", "width", "thickness")):
            s.used = name
        L, W, H = (s.mm for s in trio)
    elif not cube:
        H = ctx.take("thickness", ("thickness",), pred=ctx.own)
        L = ctx.take("length", ("length",), pred=ctx.own)
        W = ctx.take("width", ("width", "across"), pred=ctx.own)
        tall = ctx.take("height", ("height", "depth"), pred=ctx.own)
        if tall is not None:
            if H is None:
                H = tall
            elif W is None:
                W = tall
            elif L is None:
                L = tall
        if duo and all(not s.used and s.cue is None for s in duo):
            a, b = duo
            if side is None and L is None and W is None:
                a.used, b.used, L, W = "length", "width", a.mm, b.mm
            elif L is None and H is None and side is not None:
                pass
        if side is not None:
            # "32 mm square" is two of the three sizes: the face of a plate, the section of a bar
            if thin or (H is not None and L is None):
                L = W = side
            elif L is not None:
                W = H = side
            elif H is None and W is None:
                L = W = side
        got = [v for v in (L, W, H) if v is not None]
        if len(got) < 3:
            one = [s for s in ctx.free if s.cue is None and s.unit is not None and ctx.own(s) and not s.chain]
            if len(got) == 2 and len(one) == 1 and not ctx.has(r"holes?|bore|slot"):
                one[0].used = "thickness" if H is None else "length" if L is None else "width"
                if H is None:
                    H = one[0].mm
                elif L is None:
                    L = one[0].mm
                else:
                    W = one[0].mm
    if H is None and thin and L is not None and W is not None and not ctx.has(r"shim"):
        H = 3.0
        ctx.notes.append("Thickness not given: used 3 mm. Say e.g. “5 mm thick” to change it.")
    missing = [w for w, v in (("length", L), ("width", W), ("thickness" if thin else "height", H)) if v is None]
    if missing:
        return ctx.need(missing)
    stop = _over_limit(ctx, length=L, width=W, thickness=H)
    if stop:
        return stop
    feats, stop = _row_of_holes(ctx, L, W, H, ctx.head)
    if stop:
        return stop
    if ctx.has(r"slots?|slotted"):
        return Reading()            # slots: the phrase rules read those
    if ctx.has(r"round(?:ed)? corners?|filleted corners?|corner radius"):
        ctx.lead.append("The corners are square. I did not round them.")
    return ctx.build("custom", dict(base_shape="box", length=_r(L), width=_r(W), height=_r(H)), feats or None)


# ----------------------------------------------------------------------------------------------- discs and washers
def _washer_thickness(od: float) -> float:
    return 1.0 if od < 12 else 1.6 if od < 25 else 2.5 if od < 50 else 3.0


def make_disc(ctx: Ctx) -> Reading:
    """Disc, puck, round plate, washer, round shim: outside diameter, thickness, a centre hole, a bolt circle."""
    washer = bool(re.search(r"washer|gasket|shim|ring", ctx.head))
    if ctx.has(r"square") and washer:
        return Reading()        # a square washer: the phrase rules build it
    if ctx.scan.threads and washer and not ctx.scan.sizes:
        return Reading()        # "washer M8": the standard washer for that bolt, from the phrase rules' table
    od = ctx.take("outside diameter", ("outer", "diameter", "across", "width"), pred=lambda s: ctx.own(s) and s.count is None)
    pair = ctx.chain(2)
    th = ctx.take("thickness", ("thickness", "height", "length", "depth"), pred=ctx.own)
    if pair and th is None:
        rest = [s for s in pair if not s.used]
        if od is not None and len(rest) == 1:
            rest[0].used, th = "thickness", rest[0].mm
    if od is None:
        od = ctx.take("outside diameter", (None,), pred=lambda s: ctx.is_me(s.noun))
    if od is None:
        r = ctx.take("outside diameter", ("radius",), pred=ctx.own)
        od = 2 * r if r else None
    limit = od if od is not None else 1e9
    hole, depth, stop = _centre_hole(ctx, limit, ctx.head)
    if stop:
        return stop
    if (washer and ctx.head == "washer" and od is None and hole is None and th is None and not ctx.scan.sizes and not ctx.scan.threads
            and PLAIN_WASHER.fullmatch(ctx.t)):
        from .parsing import ISO_7089
        hole, od, th = ISO_7089["6"]
        ctx.notes.append(f"No size was given, so this is the M6 plain washer of ISO 7089: hole {_g(hole)} mm, outside {_g(od)} mm, {_g(th)} mm thick. "
                         "Say a bolt size such as M8 for another.")
    if washer and (od is None or hole is None):
        return ctx.need([w for w, v in (("outside diameter", od), ("hole diameter", hole)) if v is None] + ([] if th is not None else ["thickness"]))
    if th is None and washer:
        th = _washer_thickness(od)
        ctx.notes.append(f"Thickness not given: used {_g(th)} mm. Say e.g. “{_g(th + 1)} mm thick” to change it.")
    missing = [w for w, v in (("diameter", od), ("thickness", th)) if v is None]
    if missing:
        return ctx.need(missing)
    stop = _over_limit(ctx, diameter=od, thickness=th)
    if stop:
        return stop
    if hole is None and ctx.has(r"holes?(?! (?:saw|punch))|bore") and not ctx.has(r"no holes?|solid|blank") and not ctx.count("hole") \
            and not ctx.has(r"bolt holes|screw holes|mounting holes"):
        return ctx.ask(f"What diameter should the hole in the {ctx.head} be?")
    feats = []
    if hole is not None:
        if depth and depth >= th:
            return ctx.ask(f"A hole {_g(depth)} mm deep would go through a {ctx.head} {_g(th)} mm thick. What depth should I use?")
        feats.append(dict(op="hole", x=0, y=0, diameter=_r(hole), depth=_r(depth)))
    circle, stop = _bolt_circle(ctx, od, hole or 0.0, ctx.head)
    if stop:
        return stop
    return ctx.build("custom", dict(base_shape="cylinder", diameter=_r(od), height=_r(th)), feats + circle or None)


# ----------------------------------------------------------------------------------------------- tubes and bushes
def make_tube(ctx: Ctx) -> Reading:
    """Tube, pipe, sleeve, bush, round spacer, ring, plain collar: outside, inside, length; a flange (lip) on a bush."""
    if ctx.has(r"hex(?:agon\w*)?|standoff|thread\w*|tapped|female|male") and re.search(r"spacer|pillar", ctx.head):
        return Reading()        # a threaded or hex spacer is the standoff part type
    split = ctx.has(r"split|slit|clamp(?:ing|s)?|pinch|tightens?")
    if split:
        return ctx.ask(f"A {ctx.head} that is split to clamp is not a part FORGE makes. Shall I make a plain {ctx.head} "
                       "(give its outside diameter, bore and length), or a shaft coupler with a clamp slot?")
    clean = re.sub(r"\bno (?:lip|flange|shoulder)\b", lambda m: " " * len(m[0]), ctx.t)
    flanged = re.search(r"\b(?:lip|flanged?|shoulder(?:ed)?|top[ -]hat|collar(?:ed)?)\b", clean) and not re.search(r"collar", ctx.head)
    fd = ft = None
    crossed = _cross_sizes(ctx)
    if flanged:
        fd = ctx.take("flange diameter", ("diameter", "outer", "across", "width", None), ("flange", "lip", "shoulder", "collar")) or \
            ctx.take("flange diameter", ("diameter", "outer", "across"), None, quals="flange|lip")
        ft = ctx.take("flange thickness", ("thickness", "height", "length"), None, pred=lambda s: s.noun in ("flange", "lip", "shoulder", "collar") or s.qualifier in ("flange", "lip"))
        if ft is None and fd is not None:
            at = next(x.start for x in ctx.scan.sizes if x.used == "flange diameter")
            ft = ctx.take("flange thickness", ("thickness",), (None,), pred=lambda s: s.start > at)     # "a 20 mm flange 3 thick"
        if ft is None and fd is not None:
            mate = next((s for s in ctx.free if s.chain and any(x.used == "flange diameter" and x.chain and x.chain[0] == s.chain[0] for x in ctx.scan.sizes)), None)
            if mate is not None and mate.cue in (None, "thickness"):
                mate.used, ft = "flange thickness", mate.mm
    bore = ctx.take("bore", ("inner",), None) or ctx.take("bore", (None, "diameter", "across"), ("bore", "hole"), pred=lambda s: s.qualifier not in ("cross", "transverse"))
    od = ctx.take("outside diameter", ("outer",), None, pred=lambda s: s.noun not in ("flange", "lip")) or \
        ctx.take("outside diameter", ("diameter", "across", "width"), pred=lambda s: ctx.own(s) or s.noun == "body" or s.qualifier == "body")
    length = ctx.take("length", ("length", "height", "thickness", "depth", "gap", "width"), pred=lambda s: ctx.own(s) or s.qualifier == "overall")
    if length is None and ctx.has(r"that long|that (?:length|thick)"):
        length = ctx.take("length", (None, "spacing"), None, pred=lambda s: s.noun not in _FIT_NOUNS or s.noun == "bearing")
    wall = ctx.take("wall", ("wall",), None)
    fit = next((s for s in ctx.free if s.noun in _FIT_NOUNS and not ctx.is_me(s.noun) and s.cue in (None, "diameter", "outer", "across")), None)
    if fit is not None:
        if bore is None:
            bore, fit.used = fit.mm, "bore"
            ctx.notes.append(f"The bore is the {fit.noun}'s size ({_g(bore)} mm) exactly, with no clearance: say a larger bore for a loose fit.")
        elif bore + 1e-6 >= fit.mm:
            fit.used = "fits"
    if wall is not None:
        if od is not None and bore is None:
            bore = od - 2 * wall
        elif bore is not None and od is None:
            od = bore + 2 * wall
    need = [("outside diameter", od), ("bore", bore), ("length", length)]
    if flanged:
        need += [("flange diameter", fd), ("flange thickness", ft)]
    missing = [w for w, v in need if v is None]
    if missing:
        return ctx.need(missing)
    if bore >= od - 0.5:
        return ctx.ask(f"The bore ({_g(bore)} mm) has to be smaller than the outside diameter ({_g(od)} mm). Which size should change?")
    stop = _over_limit(ctx, length=length, diameter=od)
    if stop:
        return stop
    if flanged:
        if not (od < fd and ft < length):
            return ctx.ask("For a flanged bush the body must be narrower than the flange, and the flange thinner than the length. Which size should change?")
        ctx.notes.append("The overall length includes the flange.")
        prof = [[_r(bore / 2), 0], [_r(od / 2), 0], [_r(od / 2), _r(length - ft)], [_r(fd / 2), _r(length - ft)], [_r(fd / 2), _r(length)], [_r(bore / 2), _r(length)]]
        return ctx.build("custom", {"base_shape": "revolve"}, [{"op": "revolve", "profile": prof}])
    cross, stop = _cross_hole(ctx, crossed, od, length, ctx.head)
    if stop:
        return stop
    if ctx.has(r"set ?screws?|grub ?screws?"):
        ctx.lead.append(f"The set screw hole is not made: this is the plain {ctx.head}.")
    return ctx.build("custom", dict(base_shape="tube", diameter=_r(od), inner_diameter=_r(bore), height=_r(length)), cross or None)


def make_flange(ctx: Ctx) -> Reading:
    """Round flange: outside diameter, thickness, bore (none on a blind flange), bolt holes on a bolt circle."""
    if ctx.has(r"bearing|bracket|sheet metal|pulley|gear|nut|socket|wall flange|floor flange|bush\w*|hex|standoff|spacer|square"):
        return Reading()
    blind = bool(ctx.has(r"blind|blank(?:ing)?|solid"))
    od = ctx.take("outside diameter", ("outer", "diameter", "across", "width"), pred=lambda s: ctx.own(s) and s.count is None)
    th = ctx.take("thickness", ("thickness", "height"), pred=ctx.own)
    bore = ctx.take("bore", ("inner", "gap"), None) or ctx.take("bore", (None, "diameter", "across"), ("bore",)) or \
        ctx.take("bore", (None, "diameter", "across"), ("hole",), quals="centre|center|central|middle")
    pipe = next((s for s in ctx.free if s.noun in ("pipe", "tube", "tubing", "conduit", "shaft", "rod", "hose")), None)
    if pipe is not None and not blind:
        if bore is None:
            bore, pipe.used = pipe.mm, "bore"
            ctx.notes.append(f"The bore is the {pipe.noun}'s outside diameter ({_g(bore)} mm), with no clearance added.")
        elif bore + 1e-6 >= pipe.mm:
            pipe.used = "fits"
    n = ctx.count("hole") or ctx.count("bolt")
    hole = ctx.take("bolt hole", (None, "diameter", "across"), ("hole", "bolt", "screw")) \
        or ctx.take("bolt hole", (None, "diameter"), (None,), before=r"holes (?:of|at|each|each of|that are|are)")
    pcd = ctx.take("bolt circle", (None, "diameter"), ("bolt circle", "pitch circle", "pcd", "pattern")) \
        or ctx.take("bolt circle", (None, "diameter", "spacing"), None, after=r"pcd|bolt circle|pitch circle")
    need = [("outside diameter", od), ("thickness", th)] + ([] if blind else [("bore", bore)]) + \
        [("number of bolt holes", n), ("bolt circle diameter", pcd), ("bolt hole diameter", hole)]
    missing = [w for w, v in need if not v]
    if missing:
        return ctx.need(missing)
    inner = 0.0 if blind else bore
    if pcd + hole >= od or pcd - hole <= inner or inner >= od:
        return ctx.ask("The bolt holes must fit between the bore and the outside edge of the flange. Which size should change?")
    if n > 1 and math.sin(math.pi / n) * pcd <= hole:
        return ctx.ask("The bolt holes would overlap each other on that bolt circle. Which size should change?")
    stop = _over_limit(ctx, diameter=od, thickness=th)
    if stop:
        return stop
    feats = [] if blind else [dict(op="hole", x=0, y=0, diameter=_r(bore), depth=0)]
    feats.append(dict(op="circular_holes", count=int(n), pcd=_r(pcd), diameter=_r(hole)))
    return ctx.build("custom", dict(base_shape="cylinder", diameter=_r(od), height=_r(th)), feats)


# ----------------------------------------------------------------------------------------------- wedge, pulley
def make_wedge(ctx: Ctx) -> Reading:
    """Wedge: a ramp from a thick end to a thin one (or to nothing) over a length, with a width."""
    thick = ctx.take("thick end", (None, "thickness", "height"), None, before=r"from|thick end(?: of| is)?|tapers? from|taper it from|starting at") or \
        ctx.take("thick end", ("thickness", "height"), pred=ctx.own)
    thin = 0.0 if ctx.has(r"(?:down )?to (?:nothing|zero|a point|an edge|a (?:knife|sharp|feather) ?edge|0)|feather\w*") else \
        ctx.take("thin end", (None, "thickness", "height"), None, before=r"(?:down )?to|thin end(?: of| is)?")
    length = ctx.take("length", ("length",), pred=ctx.own) or ctx.take("length", (None,), None, before=r"over|along|across")
    width = ctx.take("width", ("width", "across"), pred=ctx.own)
    missing = [w for w, v in (("thickness at the thick end", thick), ("thickness at the thin end (or “down to nothing”)", thin), ("length", length)) if v is None]
    if missing:
        return ctx.need(missing)
    if thin >= thick:
        return ctx.ask("The thin end has to be thinner than the thick end. Which size should change?")
    if width is None:
        width = round(max(10.0, length / 2), 1)
        ctx.notes.append(f"Width not given: used {_g(width)} mm. Say e.g. “40 mm wide” to change it.")
    stop = _over_limit(ctx, length=length, width=width, thickness=thick)
    if stop:
        return stop
    land = 0.02     # the sharp end is a 0.02 mm land: a loft section cannot have no length at all
    sections = [dict(z=0, shape="rect", length=_r(length), width=_r(width))]
    if thin > 0:
        sections.append(dict(z=_r(thin), shape="rect", length=_r(length), width=_r(width)))
    sections.append(dict(z=_r(thick), shape="rect", length=land, width=_r(width), x=_r(-length / 2 + land / 2)))
    return ctx.build("custom", {"base_shape": "loft"}, [dict(op="loft", ruled=True, sections=sections)])


_ROPE = ("string", "cord", "rope", "line", "cable", "wire", "belt")


def make_pulley(ctx: Ctx) -> Reading:
    """A pulley with one groove for a rope or a V belt, turned as one piece: outside diameter, bore, width."""
    od = ctx.take("outside diameter", ("outer", "diameter", "across"), pred=lambda s: ctx.own(s) or s.noun == "rim")
    bore = ctx.take("bore", ("inner",), None) or ctx.take("bore", (None, "diameter", "across"), ("hole", "bore")) or \
        ctx.take("bore", (None, "diameter"), ("axle", "shaft", "rod", "pin", "bolt", "spindle", "nail"))
    width = ctx.take("width", ("width", "thickness"), pred=ctx.own)
    rope = ctx.take("groove", (None, "diameter", "width"), _ROPE)
    if od is None:
        od = ctx.take("outside diameter", (None,), pred=lambda s: ctx.is_me(s.noun))
    missing = [w for w, v in (("outside diameter", od), ("hole for the axle", bore)) if v is None]
    if missing:
        return ctx.need(missing)
    flat = ctx.has(r"flat belt")
    if width is None:
        width = round(max(8.0, 2.5 * (rope or 0), od / 6), 1)
        ctx.notes.append(f"Width not given: used {_g(width)} mm.")
    stop = _over_limit(ctx, diameter=od, width=width)
    if stop:
        return stop
    if bore >= od / 2:
        return ctx.ask(f"The axle hole ({_g(bore)} mm) is too large for a pulley {_g(od)} mm across. Which size should change?")
    R, b = od / 2, bore / 2
    if flat:
        if rope and rope + 2 > width:
            return ctx.ask(f"A {_g(rope)} mm belt needs a pulley wider than {_g(width)} mm. Which size should change?")
        ctx.notes.append("A flat belt runs on a plain rim: no groove, no crown.")
        return ctx.build("custom", dict(base_shape="tube", diameter=_r(od), inner_diameter=_r(bore), height=_r(width)))
    depth = round(min(max((rope or 0) * 1.2, od * 0.08, 2.0), (R - b) * 0.6), 2)
    land = round(max(0.8, (width - max((rope or 0) * 1.3, width * 0.6)) / 2), 2)
    if 2 * land >= width - 0.5:
        return ctx.ask(f"A groove for {_g(rope)} mm does not fit a pulley {_g(width)} mm wide. Which size should change?")
    ctx.notes.append(f"The groove is a V, {_g(depth)} mm deep and {_g(width - 2 * land)} mm wide at the rim"
                     + (f", for the {_g(rope)} mm line" if rope else ": no rope or belt size was given") + ".")
    prof = [[_r(b), 0], [_r(R), 0], [_r(R), _r(land)], [_r(R - depth), _r(width / 2)], [_r(R), _r(width - land)], [_r(R), _r(width)], [_r(b), _r(width)]]
    return ctx.build("custom", {"base_shape": "revolve"}, [{"op": "revolve", "profile": prof}])


# ----------------------------------------------------------------------------------------------- part types with their own template
def make_u_bracket(ctx: Ctx) -> Reading:
    """U bracket (two cheeks and a web), as the sheet-metal U channel: the width between the cheeks, a hole through both."""
    if ctx.has(r"sheet[ -]?metal|bent|folded|flanges?|channel|laser"):
        return Reading()        # said the sheet-metal way: that part type's own phrases read it
    gap = ctx.take("inside width", ("gap",), None)
    if gap is None:
        over = next((s for s in ctx.free if s.noun in ("tube", "tubing", "bar", "beam", "post", "rail", "pipe", "board", "plank") and ctx.has(r"fits? over|goes? over|to fit|around|straddl\w+|sits? over")), None)
        if over is not None:
            gap, over.used = over.mm, "inside width"
            ctx.notes.append(f"The width between the cheeks is the {over.noun}'s size ({_g(gap)} mm) exactly, with no clearance.")
    if gap is None:
        return ctx.need(["width between the two cheeks"])
    t = ctx.take("thickness", ("thickness",), None) or 2.0
    hole = ctx.take("hole", (None, "diameter", "across"), ("hole", "bolt", "pin", "screw"))
    leg = ctx.take("cheek length", ("height", "depth", "length"), None) or ctx.take("cheek length", (None,), ("cheek", "ear", "leg", "arm"))
    width = ctx.take("width", ("width",), pred=ctx.own)
    p: dict[str, Any] = dict(form="u_channel", flange_b=_r(gap + 2 * t), holes_b=0)
    said = []
    if any(s.used == "thickness" for s in ctx.scan.sizes):
        p["thickness"] = _r(t)
    else:
        said.append("2 mm sheet")
    cheek = leg if leg is not None else 40.0
    p.update(flange_a=_r(cheek), flange_c=_r(cheek))
    if leg is None:
        said.append("cheeks 40 mm long")
    if width is not None:
        p["width"] = _r(width)
    else:
        said.append("50 mm wide")
    if hole is not None:
        p.update(holes_a=1, holes_c=1, hole_diameter=_r(hole), hole_edge=_r(min(max(hole * 1.5, 10.0), cheek / 2)))
    elif ctx.has(r"no holes?|without holes?"):
        p.update(holes_a=0, holes_c=0)
    elif ctx.has(r"holes?"):
        return ctx.ask("What diameter should the hole through the two cheeks be?")
    else:
        p.update(holes_a=0, holes_c=0)
    ctx.notes.append(f"Made as a bent sheet-metal U: {_g(gap)} mm between the cheeks" + (f"; not given, so defaults: {_join(said)}" if said else "") + ".")
    return ctx.build("sheet_metal_bracket", p)


def make_bracket(ctx: Ctx) -> Reading:
    """L bracket: the two legs by what the sentence says of each, width, thickness, hole size, a diagonal brace."""
    if ctx.has(r"sheet[ -]?metal|bent|folded|flanges?|laser|nema|motor|slot\w*|countersunk|\bfrom (?:each|the) (?:free )?end"):
        return Reading()
    p: dict[str, Any] = {}
    up = ctx.take("upright leg", (None, "height", "length"), None, after=r"(?:up\b|tall\b|high\b|vertical\w*|upright|against the wall|on the wall|up the wall)") or \
        ctx.take("upright leg", ("height",), pred=ctx.own)
    out = ctx.take("base leg", (None, "depth", "length"), None, after=r"(?:under|out\b|deep\b|horizontal\w*|along|across the|on the (?:shelf|bench|table|top)|beneath|below|sticking out|from the wall)") or \
        ctx.take("base leg", ("depth",), pred=ctx.own)
    legs = [s for s in ctx.free if s.noun in ("leg", "arm") and s.cue in (None, "length")]
    if len(legs) == 1 and (legs[0].count == 2 or re.search(r"\b(?:equal|both|same|each)\s*$", legs[0].before) or ctx.has(r"equal (?:legs|arms)|legs? each|arms? each")) and up is None and out is None:
        legs[0].used = "both legs"
        up = out = legs[0].mm
    elif len(legs) == 2 and up is None and out is None:
        legs[0].used, legs[1].used = "base leg", "upright leg"
        out, up = legs[0].mm, legs[1].mm
        ctx.notes.append("Used the first leg as the base and the second as the upright.")
    elif len(legs) == 1 and (up is None) != (out is None):
        legs[0].used = "leg"
        up, out = (legs[0].mm, out) if up is None else (up, legs[0].mm)
    duo = ctx.chain(2)
    if duo and up is None and out is None and all(s.cue is None and ctx.own(s) for s in duo):
        duo[0].used, duo[1].used = "base leg", "upright leg"
        out, up = duo[0].mm, duo[1].mm
        ctx.notes.append("Used the first size as the base leg and the second as the upright.")
    if out is not None:
        p["base_length"] = _r(out)
    if up is not None:
        p["upright_height"] = _r(up)
    for name, cues in (("width", ("width",)), ("thickness", ("thickness",))):
        v = ctx.take(name, cues, pred=ctx.own)
        if v is not None:
            p[name] = _r(v)
    hole = ctx.take("hole", (None, "diameter"), ("hole", "screw", "bolt"))
    if hole is not None:
        p["hole_diameter"] = _r(hole)
    if ctx.has(r"gusset(?:ed)?|brace[ds]?|triang\w+|web|diagonal|rib(?:bed)?|strut") and not ctx.has(r"no (?:gusset|brace|web|rib)|corner brace"):
        p["gusset"] = True
    elif ctx.has(r"corner brace") and ctx.has(r"gusset|web|triang\w+|diagonal"):
        p["gusset"] = True
    if ctx.scan.threads or not p:
        return Reading()        # thread-sized holes and bare requests: the phrase rules know those
    n = ctx.count("hole")
    if n is not None and ctx.has(r"(?:each|per|every|both) (?:leg|arm|side)s?"):
        p["base_holes"] = p["upright_holes"] = int(n)
    elif n is not None:
        return Reading()
    return ctx.build("bracket", p)


def make_box(ctx: Ctx) -> Reading:
    """Box with a lid (the enclosure part type): outside or inside length, width and height, wall thickness."""
    if ctx.has(r"arduino|raspberry|pi\b|esp32|pcb|board|vent\w*|cable|usb|port|boss(?:es)?|screw holes?|holes?|slots?|round|circular|cylind\w+|divid\w+|compartments?|drawer"):
        return Reading()
    p: dict[str, Any] = {}
    L = ctx.take("length", ("length",), pred=ctx.own)
    W = ctx.take("width", ("width", "across"), pred=ctx.own)
    H = ctx.take("height", ("height", "depth"), pred=ctx.own)
    side = ctx.take("side", ("side",), pred=ctx.own)
    trio = ctx.chain(3)
    if trio and L is None and W is None and H is None and all(s.cue is None for s in trio):
        for s, name in zip(trio, ("length", "width", "height")):
            s.used = name
        L, W, H = (s.mm for s in trio)
    if side is not None and L is None and W is None:
        L = W = side
    wall = ctx.take("wall", ("wall",), None) or ctx.take("wall", ("thickness",), ("wall",))
    floor = ctx.take("floor", (None, "thickness"), ("floor", "base")) or ctx.take("floor", (None,), None, after=r"(?:bottom|floor|base)")
    if L is None or W is None or H is None:
        if L is None and W is None and H is None and wall is None and not ctx.scan.sizes:
            return Reading()            # no sizes at all: the part type's own start
        return ctx.need([w for w, v in (("length", L), ("width", W), ("height", H)) if v is None])
    inside = ctx.has(r"inside|internal|inner|interior|usable|cavity|clear space|room for") and not ctx.has(r"on the outside|outside|outer|external|overall")
    w = wall if wall is not None else 2.0
    f = floor if floor is not None else 2.0
    if inside:
        L, W, H = L + 2 * w, W + 2 * w, H + f
        ctx.notes.append("Inside dimensions are wall to wall and floor to rim. Corner bosses and the lid lip occupy some space.")
    p.update(length=_r(L), width=_r(W), height=_r(H))
    if wall is not None:
        p["wall"] = _r(wall)
    if floor is not None:
        p["floor"] = _r(floor)
    if ctx.has(r"no lid|without (?:a )?lid|open[ -]top(?:ped)?|lidless"):
        p["lid"] = False
    else:
        kind = ctx.has(r"snap(?:s|ped)?(?:[ -]on| on| fit| shut)?|slid(?:e|es|ing)|hinged?|screw(?:s|ed)?[ -]on|threaded|friction|press[ -]fit|magnet\w*|latch\w*|clasp")
        if kind and ctx.has(r"lid|top|cover"):
            ctx.lead.append(f"The lid is FORGE's one kind, a lift-off lid with a lip that drops into the box: “{kind[0].strip()}” is not made.")
    return ctx.build("enclosure", p)


# ----------------------------------------------------------------------------------------------- the table
_FASTENER_KINDS = (
    (r"eye[ -]?(?:bolt|screw|nut)|(?:loop|ring|eye|hook)\b.*\binstead of (?:a |the )?head|(?:bolt|screw)\b.*\bwith an? (?:loop|eye|ring)\b|lifting eye", "an eye bolt (a loop in place of the head)"),
    (r"wing[ -]?(?:nut|bolt|screw)|(?:nut|bolt)\b.*\bwith (?:wings|ears)", "a wing nut"),
    (r"(?:knurled |thumb[ -]?)(?:nut|screw|wheel|bolt)|thumb ?nut", "a knurled thumb nut"),
    (r"u[ -]bolt|j[ -]bolt|hook bolt|l[ -]bolt|anchor bolt", "a bent bolt"),
    (r"carriage bolt|coach (?:bolt|screw)|lag (?:bolt|screw)", "a carriage or coach bolt"),
    (r"t[ -]nut|tee nut|cage nut|rivet ?nut|weld nut|square nut|coupling nut|long nut|castle nut|lock ?nut|nyloc|acorn nut|cap nut|dome nut", "that kind of nut"),
    (r"shoulder (?:bolt|screw)|set ?screw|grub ?screw", "that kind of screw"),
    # the thread's hand, said of the thread or of the fastener: not "for the left-hand side", "a left-handed guitar"
    (r"(?:(?:in|for|on|onto|fits?) (?:an? |the |my )?)?(?:(?:left[ -]?hand(?:ed)?|lh)[ -]+(?:(?:m\d\S*|\d\S*|hex|metric|machine|coarse|fine|steel|screw) ){0,3}"
     r"(?:thread(?:s|ed|ing)?|bolt|nut|screw|stud|rod)|thread(?:s|ed)?,? (?:(?:is|are|that is|to be) )?(?:left[ -]?hand(?:ed)?(?! side)|lh)|"
     r"revers(?:e|ed)[ -]?thread(?:s|ed)?)", "a left-hand thread"),
)
_GEAR_KINDS = (
    (r"teeth (?:are )?(?:on|around) the inside|internal(?:ly toothed)? (?:ring )?gear|ring gear|annulus|inside teeth|internal teeth", "an internal ring gear"),
    (r"bevel|mit(?:er|re) gear", "a bevel gear"), (r"worm", "a worm gear"), (r"rack", "a gear rack"),
    (r"planet\w*|epicyclic", "a planetary set"), (r"herringbone|double helical", "a herringbone gear"), (r"crown gear|face gear", "a crown gear"),
    (r"sprocket|chain ?ring", "a chain sprocket"),
)
_HINGE_KINDS = ((r"spring|self[ -]closing|soft[ -]close|concealed|cabinet hinge|euro\w*|living hinge|strap hinge|gate hinge|barrel hinge|pivot hinge|"
                 r"(?:one|single|just one|only one) (?:leaf|side|half)|one leaf|half of a hinge", "that kind of hinge"),)

def _bolt_or_nut(head: str, spec: dict) -> str:
    kind = spec.get("params", {}).get("kind", "")
    if spec.get("template") != "threaded_fastener":
        return ""
    if re.search(r"bolt|screw", head) and kind == "hex_nut" or head == "nut" and kind == "hex_bolt":
        return "A bolt and a nut are two parts, and FORGE makes one at a time. Which one first: the bolt or the nut?"
    return ""


OBJECTS: tuple[Obj, ...] = (
    # ---- stock shapes, built with the feature-based `custom` part type
    Obj("wedge", "wedge", (r"wedge block", r"wedge shim", r"wedge", r"door ?stop", r"ramp block"), ("custom",), make_wedge,
        "Make a wedge 60 mm long and 30 mm wide, tapering from 8 mm down to nothing."),
    Obj("flanged_bush", "flanged bush", (r"flanged? bush(?:ing)?", r"flanged? sleeve", r"top[ -]hat bush(?:ing)?", r"shoulder(?:ed)? bush(?:ing)?"), ("custom",), make_tube,
        "Make a flanged bush: bore 8 mm, body diameter 12 mm, overall length 14 mm, flange diameter 18 mm, flange thickness 2 mm.",
        allows=r"flang\w*"),
    Obj("flange", "flange", (r"blind flange", r"pipe flange", r"round flange", r"flange"), ("custom",), make_flange,
        "Make a flange 100 mm outside diameter, 10 mm thick, 40 mm bore, with 4 bolt holes of 9 mm on a 70 mm bolt circle."),
    Obj("washer", "washer", (r"washer", r"gasket", r"round shim", r"shim washer", r"shim ring", r"spacer washer"), ("custom",), make_disc,
        "Make a washer 20 mm outside diameter with an 8 mm hole, 2 mm thick.",
        variants=((r"spring washer|lock ?washer|wave washer|star washer|tab washer|belleville|dished|toothed washer|split washer|(?:conical|cone|tapered|countersunk|cup) washer|washers? with an? (?:conical|cone|tapered|countersunk) seat", "that kind of washer"),)),
    Obj("disc", "disc", (r"dis[ck]", r"puck", r"coin", r"round (?:base ?)?plate", r"circular plate", r"round blank", r"round base", r"round cover",
                         r"round slab", r"solid cylinder"), ("custom", "mounting_plate"), make_disc,
        "Make a disc 60 mm in diameter and 5 mm thick."),
    Obj("tube", "tube", (r"spacer tube", r"tubular spacer", r"tube", r"pipe", r"sleeve", r"bush(?:ing)?", r"ferrule", r"round spacer",
                         r"shaft collar", r"collar", r"ring", r"distance piece", r"hollow (?:rod|shaft|bar|cylinder)"), ("custom", "standoff", "shaft_coupler"), make_tube,
        "Make a tube 16 mm outside diameter, 12 mm inside diameter, 25 mm long.", allows=r"split|slit"),
    Obj("pulley_groove", "grooved pulley", (r"v[ -]?belt pulley", r"v[ -]?groove pulley", r"v[ -]pulley", r"rope pulley", r"grooved pulley",
                                            r"flat belt pulley", r"round belt pulley", r"sheave", r"clothesline (?:wheel|pulley)"), ("custom",), make_pulley,
        "Make a rope pulley 60 mm across with an 8 mm axle hole, 14 mm wide, for 6 mm rope.",
        allows=r"flat belt|(?:rope|string|cord) pulley|pulley\b.*?\b(?:rope|string|cord)"),
    Obj("rod", "rod", (r"dowel pin", r"hinge pin", r"clevis pin", r"round (?:rod|bar|stock)", r"stepped (?:shaft|spindle|axle|pin)", r"rod", r"dowel", r"axle",
                       r"shaft", r"spindle", r"pin", r"peg", r"cylinder", r"round post", r"pillar"), ("custom", "standoff"), make_round,
        "Make a rod 10 mm in diameter and 100 mm long."),
    Obj("block", "block", (r"spacer block", r"square (?:bar|rod|stock|tube)", r"flat bar", r"rectangular (?:bar|block|shim|plate)", r"block", r"cube", r"brick", r"slab",
                           r"billet", r"bar", r"strip", r"shim", r"cuboid"), ("custom", "mounting_plate"), make_block,
        "Make a block 40 mm long, 20 mm wide and 10 mm high."),
    Obj("transition", "duct transition", (r"duct transition", r"transition(?: piece)?", r"duct", r"nozzle", r"reducer", r"cone", r"elbow",
                                          r"bent (?:tube|pipe|rod)"), ("custom",), None,
        "Make a duct transition from a 40 x 20 mm rectangle to a 25 mm circle over 50 mm."),
    Obj("tray", "tray", (r"tray", r"hollow box"), ("custom", "enclosure"), None, "Make a tray 80 mm long, 50 mm wide and 20 mm high with 2 mm walls."),
    Obj("u_bracket", "U bracket", (r"u[ -]?(?:shaped[ -])?bracket", r"clevis bracket", r"u[ -]clip bracket"), ("sheet_metal_bracket",), make_u_bracket,
        "Make a U bracket with 42 mm between the cheeks and an 8 mm hole through both.", allows=r"u[ -](?:shaped[ -])?brac?c?ke?t"),
    # ---- part types with their own template: the phrase rules read them; the makers here place sizes those rules miss
    Obj("plate", "plate", (r"mounting plate", r"base ?plate", r"adapter plate", r"motor plate", r"face ?plate", r"cover plate", r"plate", r"panel", r"sheet(?! metal)"),
        ("mounting_plate", "custom", "motor_mount"), make_block,
        "Make a 100 x 60 x 5 mm mounting plate with M3 corner holes."),
    Obj("bracket", "L bracket", (r"l[ -]?bracket", r"angle bracket", r"corner bracket", r"corner brace", r"shelf bracket", r"shelf support", r"angle brace",
                                 r"bracket"), ("bracket", "sheet_metal_bracket", "motor_mount"), make_bracket,
        "Make an L-bracket 80 mm by 60 mm, 40 mm wide and 6 mm thick, with two M5 holes on each leg."),
    Obj("box", "box", (r"project box", r"electronics box", r"enclosure", r"box", r"case"), ("enclosure", "custom"), make_box,
        "Make a box 80 mm long, 50 mm wide and 30 mm high with 2 mm walls and a lid."),
    Obj("gear", "gear", (r"spur gear", r"helical gear", r"gear", r"pinion", r"cog"), ("spur_gear", "gear_pair"), None,
        "Make a 30-tooth spur gear, module 1.5, 10 mm thick, with a 5 mm bore.", variants=_GEAR_KINDS),
    Obj("timing_pulley", "timing pulley", (r"timing (?:belt )?pulley", r"toothed pulley", r"belt pulley", r"pulley", r"idler"), ("timing_pulley", "belt_drive"), None,
        "Make a 30-tooth HTD 5M pulley for a 9 mm belt with an 8 mm bore and no flanges."),
    Obj("wheel", "wheel", (r"motor wheel", r"wheel", r"roller", r"tyre", r"tire"), ("wheel",), None,
        "Make a 65 mm wheel, 15 mm wide, with a 5 mm D-shaped shaft hole, printable without supports."),
    Obj("fastener", "bolt", (r"hex(?:agon(?:al)?)?(?: head)? bolt", r"hex(?:agon(?:al)?)? nut", r"threaded rod", r"all[ -]?thread", r"machine screw", r"wing ?nut", r"thumb ?nut", r"eye ?bolt", r"u[ -]bolt", r"bolt", r"nut", r"screw", r"stud"),
        ("threaded_fastener",), None, "Make an M6 x 20 hex bolt.", variants=_FASTENER_KINDS, differs=_bolt_or_nut),
    Obj("hinge", "hinge", (r"butt hinge", r"piano hinge", r"door hinge", r"lid hinge", r"hinge"), ("hinge",), None,
        "Make a hinge 60 mm long with 25 mm leaves, 3 mm thick, 3 knuckles and a 2 mm pin.", variants=_HINGE_KINDS),
    Obj("standoff", "standoff", (r"hex(?:agon(?:al)?)? (?:standoff|spacer)", r"pcb standoff", r"stand[ -]?off", r"spacer"), ("standoff", "custom"), None,
        "Make an M4 hex spacer 20 mm long."),
    Obj("coupler", "shaft coupler", (r"shaft coupl(?:er|ing)", r"coupl(?:er|ing)", r"shaft adapter"), ("shaft_coupler",), None,
        "Make a shaft coupler from a 5 mm shaft to an 8 mm shaft, 30 mm long, with M4 set screws.", allows=r"split|slit"),
    Obj("bearing_housing", "bearing housing", (r"bearing (?:housing|holder|block|mount|seat)", r"pillow block", r"flange bearing"), ("bearing_housing", "custom"), None,
        "Make a pillow block for a 608 bearing with M5 mounting slots."),
    Obj("motor_mount", "motor mount", (r"motor mount(?:ing)?(?: bracket| plate| assembly)?", r"motor bracket", r"stepper (?:mount|bracket)", r"nema ?\d+ (?:mount|bracket|plate)"),
        ("motor_mount", "mounting_plate", "sheet_metal_bracket", "bracket"), None, "Make a NEMA 17 motor mount."),
    Obj("sheet_metal", "sheet-metal bracket", (r"sheet[ -]?metal (?:bracket|part|clip|channel)?", r"u[ -]channel", r"z[ -]bracket", r"bent (?:bracket|sheet|plate|tab)", r"folded bracket", r"channel"),
        ("sheet_metal_bracket",), None, "Make a sheet metal bracket with a 4 mm bend radius."),
    Obj("snap_fit", "snap-fit clip", (r"snap[ -]?fit(?: clip| hook| joint)?", r"snap (?:hook|clip|latch|joint)", r"cantilever (?:clip|hook|snap)"), ("snap_fit",), None,
        "Make a snap-fit clip 25 mm long, 2 mm thick and 8 mm wide, with a 2.5 mm hook, in PETG."),
    Obj("gear_pair", "gear pair", (r"gear (?:pair|train|set|reduction)", r"gear ?box", r"pair of gears", r"meshing gears", r"speed reducer"), ("gear_pair",), None,
        "Make a 3:1 gear pair, module 1.5, with an 18-tooth pinion."),
    Obj("belt_drive", "belt drive", (r"belt (?:drive|reduction|transmission)", r"pulley pair"), ("belt_drive",), None,
        "Make an HTD 5M belt drive with a 20-tooth driver, a 40-tooth driven pulley and a 9 mm belt."),
)

# Things people ask for that FORGE has no part type for. Everyday objects (hooks, knobs, handles, clips ...) are left
# to be refused here, so a later recipe module can pick them up; machines of several moving parts are declined.
EVERYDAY = (r"knob", r"hook", r"(?:crank |grab |pull |door |drawer )?handle", r"drawer pull", r"pull", r"(?:pipe |hose |tube |saddle |c[ -]|g[ -]|bar |cable |conduit |split ring pipe )?clamp",
            r"(?:cable |cord |wire |saddle |pipe |spring |paper |belt |money )?clip", r"(?:phone |tablet |card |test tube |display |plant )?stand", r"holder", r"coaster",
            r"(?:furniture |table |chair )?(?:foot|feet)", r"adapt[eo]r", r"cap", r"lid", r"cover", r"crank", r"lever", r"key", r"cup", r"bowl", r"mug", r"funnel",
            r"hanger", r"strap", r"buckle", r"handwheel", r"hand wheel", r"thumb ?screw", r"rivet", r"spring", r"magnet", r"zipper", r"bottle", r"jar", r"pot",
            r"vase", r"spoon", r"fork", r"knife", r"comb", r"whisk", r"stamp", r"cookie cutter", r"stool", r"shelf", r"rack", r"saddle", r"socket", r"plug", r"stopper", r"bung",
            r"grommet", r"keychain", r"key ?ring", r"token", r"badge", r"sign", r"frame", r"mount", r"cleat", r"dolly", r"jig",
            r"guide", r"template", r"stencil", r"tee", r"fitting", r"connector", r"joiner", r"clasp", r"latch", r"catch", r"bumper", r"pad",
            r"glasses", r"sunglasses", r"shoe", r"croc", r"toothbrush", r"watering can", r"bracelet", r"ring holder", r"doorstop", r"s[ -]hook", r"j[ -]hook",
            r"carabiner", r"shackle", r"thimble", r"bobbin", r"spool", r"reel", r"cam", r"propell[eo]r", r"fan blade", r"impeller", r"blade", r"faceplate")
MACHINES = (r"winch", r"vi[sc]e", r"(?:steam |petrol |gas |stirling |jet )?engine", r"(?:wind )?turbine", r"clock(?: movement| mechanism|work)?", r"watch",
            r"padlock", r"lock", r"scissors", r"shears", r"pliers", r"tape measure", r"drawer slide", r"drawer runner", r"lazy susan", r"turntable", r"(?:bicycle |bike |roller )?chain",
            r"conveyor", r"pump", r"music box", r"ratchet(?: wrench)?", r"wrench", r"spanner", r"(?:ball |roller |thrust |needle )bearing", r"feeder", r"stapler", r"fan",
            r"caster", r"castor", r"robot(?: arm)?", r"gripper", r"mechanism", r"machine", r"motor", r"generator", r"valve", r"tap", r"faucet", r"syringe", r"press",
            r"clothes ?peg", r"clothespin", r"french press", r"garlic press", r"stapler", r"trigger", r"gun", r"crossbow", r"catapult", r"trebuchet", r"car", r"truck", r"train",
            r"bike", r"bicycle", r"drone", r"quadcopter", r"helicopter", r"plane", r"boat", r"differential", r"transmission", r"actuator", r"piston", r"cylinder head",
            r"compressor", r"printer", r"extruder", r"lathe", r"mill", r"drill", r"saw", r"jack", r"crane", r"hoist", r"windlass", r"capstan", r"toggle clamp", r"mousetrap",
            r"stroller", r"wheelchair", r"umbrella", r"tripod", r"gimbal", r"folding \w+", r"telescop\w+ \w+", r"assembly", r"kit", r"linkage", r"escapement", r"gyroscope",
            r"spinner", r"fidget spinner", r"yo-?yo", r"whistle", r"speaker", r"lamp", r"phone", r"controller", r"keyboard", r"mouse", r"remote", r"dispenser", r"grinder")

_WORKS = (r"working|functional|functioning|that (?:actually |really )?(?:works?|runs?|opens?|shuts?|closes?|spins?|turns?|moves?|folds?|slides?|plays?|winds?|locks?|extends?)\b|"
          r"complete (?:with|little)|(?:the )?(?:whole|entire|full|complete) (?!thing\b)|all fitted together|all joined up|moving parts?|free to (?:spin|roll|turn|move)|"
          r"fold(?:ing|s)? (?:out|up|into|down)|spring[ -]loaded|wind[ -]?up|retractable|telescop\w+|self[ -]closing|motori[sz]ed")

_GENERIC_NOUNS = (r"board|holder|stand|mount|socket|cover|case|guide|kit|set|assembly|mechanism|system|tool|machine|thing|cutter|driver|puller|rack|"
                  r"clamp|clip|hook|handle|knob|wrench|press|stool|chair|table|door|wall|lid|cap|box|tray|slide|runner|joint|rail|pole|post|stop|rest")
_FEATURE_NOUNS = r"holes?|heads?|threads?|pattern|circle|slots?|pitch|size|diameter|length|spacing|ends?|teeth|tooth|bore|grooves?|flats?"

_LEAD = (r"\b(?:i(?:'m| am)? (?:need|want|after|looking for|hunting for|missing|short)|i'?d (?:like|love)|i would (?:like|love)|we (?:need|want)|we'?d like|"
         r"needs?|needed|wants?(?: to (?:see|have|get|make))?|wanna (?:see|have|get)?|would (?:like|love)(?: to (?:see|have|get))?|looking for|hunting for|searching for|after|in need of|"
         r"(?:can|could|would|will) (?:you|u|i|we|this)(?: please)? (?:make|do|draw|build|model|show|design|print|get|have|see|put together)(?: me| us)?|"
         r"is there a way to (?:make|get|do)|any chance of|think you could do|is it possible to (?:show|make|get|do|have)|"
         r"make(?: me| us)?|draw(?: me| us)?|model|design|build(?: me)?|show(?: me| us| my \w+)?|print(?: me)?|gimme|give me|let'?s see|got|have to (?:draw|make|bring in)|"
         r"lost|(?:trying to |to )?replace|do(?: me| us)?(?= an? | the )|put|drill|cut|what would|what does|how about|how bout)\b")

_MOD = (r"\b(?:for|to fit|fits?|onto|on|over|under|underneath|into|in|inside|through|thru|from|off|of|with|without|between|behind|against|around|round|like|as|than|"
        r"via|using|by|at|to|hold(?:s|ing)?|takes?|mount(?:s|ing)?|join(?:s|ing)?|turn(?:s|ing)?|driv(?:es?|ing)|push(?:es|ing)?|keeps?|stops?|goes?|go|sits?|hangs?|"
        r"hanging|clamps?|screws?|bolts?|fix|fit|and|drives?|mesh(?:es)? with|next to|near|beside|above|below|across|along|past|up|down|out|"
        r"where|so|because|when|while|which|that|whose)\s+"
        r"(?:(?:an?|the|my|our|your|his|her|their|this|that|these|those|some|both|each|every|all|one|little|small|big|old|new|other|single)\s+)*"
        r"(?:(?!(?:an?|the|my|our|your)\b)[a-z'-]+\s+){0,2}$")
# the same, for what the part is for or goes on only: "a screw for an M5 t-nut" does not ask for a t-nut
_PURPOSE = (r"\b(?:for|to fit|fits?|onto|on|over|under|into|in|inside|through|thru|from|off|against|around|round|next to|near|beside|"
            r"hold(?:s|ing)?|takes?|mesh(?:es)? with|drives?|turns?)\s+"
            r"(?:(?:an?|the|my|our|your|his|her|their|this|that|these|those|some|both|each|every|all|one|other)\s+)*"
            r"(?:(?!(?:an?|the|my|our|your)\b)[a-z'-]+\s+){0,2}$")
_QUANTITY = r"\bone of (?:those|them|these|the|your)\b|\b(?:an? |one |some |the )?(?:bit|piece|length|pair|kind|sort|type|couple|bunch|set|lot|chunk|slice|section|offcut)s? of (?:those |them |these |that |the )?"
_DET = (r"(?:^|\b(?:an?|the|my|our|your|this|that|these|those|some|another|any|one|two|new|whole|entire|complete|working|little|tiny|small|big|simple|proper|"
        r"of|for|like|plain|round|square|flat|long|short|chunky|sturdy|strong|double|single|replacement|spare)\s+(?:[a-z-]+\s+){0,2})$")


def _names_rx(names) -> str:
    return "|".join(rf"(?:{n})(?:e?s)?" for n in names)


_ENTRIES: list[tuple[re.Pattern, str, Any]] = []
for _o in OBJECTS:
    for _n in _o.names:
        _ENTRIES.append((re.compile(rf"\b(?:{_n})(?:e?s)?\b"), "made", _o))
for _n in MACHINES:
    _ENTRIES.append((re.compile(rf"\b(?:{_n})(?:e?s)?\b"), "machine", _n))
for _n in EVERYDAY:
    _ENTRIES.append((re.compile(rf"\b(?:{_n})(?:e?s)?\b"), "everyday", _n))
NOUN_WORDS = tuple(dict.fromkeys(w for o in OBJECTS for n in o.names for w in [re.sub(r"\(\?:[^)]*\)\??|\[[^\]]*\]\??|\\\w|[?()]", " ", n).strip()]
                                 if re.fullmatch(r"[a-z ]+", w)))


def _matches(t: str) -> list[tuple[int, int, str, Any]]:
    found = []
    for rx, kind, what in _ENTRIES:
        for m in rx.finditer(t):
            found.append((m.start(), m.end(), kind, what))
    found.sort(key=lambda f: (f[0], -(f[1] - f[0]), {"made": 0, "machine": 1, "everyday": 2}[f[2]]))
    kept: list[tuple[int, int, str, Any]] = []
    for f in found:
        if any(k[0] <= f[0] and f[1] <= k[1] for k in kept):
            continue
        kept[:] = [k for k in kept if not (f[0] <= k[0] and k[1] <= f[1])]
        kept.append(f)
    return sorted(kept)


_SIZE_TOKEN = re.compile(r"(?:ø\s*)?\d+(?:\.\d+)?(?:\s*(?:mm|cm|m\b|inch(?:es)?|in\b|\"|ft|foot|feet))?(?:\s*(?:x|by)\s*)?|\bm\d+(?:\.\d+)?\b")


def find_head(t: str) -> tuple[str, Any, str, tuple[int, int]]:
    """The thing asked for in a normalised sentence: ("made", Obj, word, span), ("machine" | "everyday", name, word,
    span) or ("", None, "", (0, 0)) when no object this table knows is the subject.

    A known noun is the subject unless it sits in a purpose or detail clause ("for my arcade buttons", "over a 1/2
    inch axle", "with a lid", "through the gears") or is only the first word of another thing ("peg board", "pipe
    clamp"). A noun that a hole or slot is put in ("two holes in a strip", "a hole down the middle of a cube") is the
    subject. What follows the words of asking ("I need", "could you do", "make") counts before what comes ahead of
    them ("we use a peg board in class and I need a straight peg")."""
    t = re.sub(_QUANTITY, lambda m: " " * len(m[0]), t)
    found = _matches(t)
    lead = [m.end() for m in re.finditer(_LEAD, t)]
    cands = []
    for i, (a, b, kind, what) in enumerate(found):
        before = _SIZE_TOKEN.sub(" ", t[:a])
        cut = max([0] + [e for e in lead if e <= a])
        clause = _SIZE_TOKEN.sub(" ", t[cut:a]) if cut else before
        if re.search(r"\b(?:no|not an?|without(?: an?| any)?|instead of(?: an?| the)?)\s+(?:[a-z]+\s+)?$", before):
            continue
        if re.search(r"\d\s*$", t[:a]) and re.fullmatch(r"foot|feet|m|in", t[a:b]):
            continue                                    # "1 foot long": a unit, not a furniture foot
        gap = t[max([0] + [e for e in lead if e <= a]):a].split()
        if kind != "made" and " " not in t[a:b].strip() and (
                re.search(r"\b(?:to|can|could|will|would|should|must|that|which|it|i|you|we|they|and|not|just)\s*$", t[:a])
                or not (re.search(_DET, " ".join(t[:a].split()) + " ") or (lead and len(gap) <= 3))):
            continue                                    # "can you", "to mount a camera": a verb, not a thing asked for
        if kind != "made" and lead and a < min(lead) and re.search(r"\b(?:my|our|his|her|their)\s+(?:[a-z-]+\s+){0,2}$", t[:a]):
            continue                                    # "my printer wobbles, make me ...": what they have, not what they ask for
        after = t[b:]
        nxt = re.match(r"[\s-]+([a-z]+)", after)
        if nxt and i + 1 < len(found) and found[i + 1][0] == b + (nxt.start(1)):
            continue                                    # "pipe clamp", "shaft collar": the next word is the thing
        if nxt and re.fullmatch(_GENERIC_NOUNS, nxt[1]) and not re.fullmatch(rf"(?:{_GENERIC_NOUNS})s?", t[a:b]):
            continue                                    # "peg board": something else
        if nxt and re.fullmatch(_FEATURE_NOUNS, nxt[1]):
            continue                                    # "bolt holes", "shaft hole"
        if re.match(r"[\s-]*(?:style|type|shaped)\b|-(?:like|ish|sized?|mount(?:ed)?)\b", after):
            continue                                    # "clamp-style coupler", "wedge-shaped block": says what kind
        modifier = bool(re.search(_MOD, " " + clause))
        host = modifier and bool(re.search(r"\b(?:holes?|slots?|pockets?|grooves?|notch(?:es)?|flats?|threads?|drill\w*|bored?|cut)\b[^.;]*"
                                           r"\b(?:in|into|through|thru|on|of|across|along)\s+(?:(?:an?|the|my|this|that|each|both)\s+)*(?:[a-z-]+\s+){0,2}$", " " + clause)) \
            and kind == "made"
        after_lead = bool(lead) and a >= min(lead)
        cands.append((a, b, kind, what, modifier, host, after_lead))
    if not cands:
        return "", None, "", (0, 0)
    order = ([c for c in cands if c[6] and not c[4]] or [c for c in cands if not c[6] and not c[4] and not lead]
             or [c for c in cands if c[5]] or [c for c in cands if not c[4]])
    if not order:
        return "", None, "", (0, 0)         # every known noun is in a purpose clause: the thing asked for has no name here
    a, b, kind, what = order[0][:4]
    return kind, what, t[a:b], (a, b)


def _reroute(obj: Obj, t: str, word: str) -> Obj:
    """The same noun can be two objects: a pulley with a groove for string is not a timing pulley."""
    by_key = {o.key: o for o in OBJECTS}
    rope = re.search(r"\b(?:string|cord|rope|clothes ?line|washing line|v[ -]?belt|round belt|flat belt|cable|wire|line|twine|v[ -]?groove|groove[sd]?|sheave)\b", t)
    if obj.key in ("timing_pulley", "wheel") and rope and not re.search(r"\b(?:timing|tooth|teeth|toothed|gt2|htd|tyre|tire|traction|d[ -]shaft)\b", t) \
            and (obj.key == "timing_pulley" or re.search(r"\bgroove", t) and re.search(r"\b(?:string|cord|rope|clothes ?line|washing line|cable|line)\b", t)):
        return by_key["pulley_groove"]
    if obj.key == "standoff" and word.startswith("spacer") and not re.search(r"\b(?:hex\w*|thread\w*|tapped|female|male|m\d|screw|pcb|board|standoff)\b", t):
        if re.search(r"\b(?:block|solid|rectang\w+|square)\b", t) or re.search(r"\bx\b|\bby\b", t) and not re.search(r"\b(?:round|dia\w*|od|id|bore|tube|tubular)\b", t):
            return by_key["block"]
        return by_key["tube"]
    if obj.key == "block" and word in ("bar", "shim", "strip") and re.search(r"\b(?:round|dia(?:meter)?|ø)\b", t) and not re.search(r"\b(?:square|flat|rectang\w+|hole|x|by)\b", t):
        return by_key["washer" if word == "shim" else "rod"]
    if obj.key == "tube" and re.search(r"\b(?:lip|flanged?|shoulder(?:ed)?|top[ -]hat)\b", re.sub(r"\bno (?:lip|flange|shoulder)\b", " ", t)) and word.startswith(("bush", "sleeve")):
        return by_key["flanged_bush"]
    if obj.key == "rod" and word == "cylinder" and re.search(r"\b(?:knurl\w*|hollow)\b", t):
        return obj
    if obj.key == "plate" and re.search(r"\b(?:round|circular)\b", t) and not re.search(r"\b(?:rounded|round(?:ed)? corners?|round holes?)\b", t):
        return by_key["disc"]
    return obj


def _one(word: str) -> str:
    """The singular of a name as typed: "bushes" -> "bush", "pulls" -> "pull"; "scissors" stays."""
    if not word.endswith("s") or re.search(r"(?:ss|scissors|shears|pliers|glasses|chassis)$", word):
        return word
    if re.search(r"(?:sh|ch|x|z|ss)es$", word):
        return word[:-2]
    return word[:-1]


def _one_slip(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 1 or a == b or a[0] != b[0]:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


_TYPO_TARGETS = ("bracket", "washer", "spacer", "pulley", "bushing", "flange", "hinge", "wedge", "sleeve", "collar", "dowel", "shaft", "plate", "block", "standoff")


def _typos(text: str) -> tuple[str, list[tuple[str, str]]]:
    """A misspelt part name, when no part name is in the sentence as typed: "braket", "pully", "spaver"."""
    fixed = []

    def fix(m: re.Match) -> str:
        w = m[0]
        if len(w) < 5:
            return w
        for target in _TYPO_TARGETS:
            if _one_slip(w.lower(), target) and not w.lower().rstrip("s") == target:
                fixed.append((w, target))
                return target
        return w
    return re.sub(r"[A-Za-z]+", fix, text), fixed


# ----------------------------------------------------------------------------------------------- reading a request
def read(message: str) -> Reading:
    """Read a request for a new part: name the object, place every size. See the module text."""
    from .refusals import read_everyday_names
    message, renamed = read_everyday_names(message)      # "shelf support" is a bracket, "threaded bar" a threaded rod
    sc = scan(message, NOUN_WORDS)
    kind, what, word, span = find_head(sc.text)
    typos: list[tuple[str, str]] = list(renamed)
    if kind != "made":
        fixed, slips = _typos(message)
        typos += slips
        if slips:
            sc2 = scan(fixed, NOUN_WORDS)
            k2, w2, word2, span2 = find_head(sc2.text)
            if k2 == "made":
                sc, kind, what, word, span = sc2, k2, w2, word2, span2
            else:
                typos = list(renamed)
    t = sc.text
    if kind in ("machine", "everyday"):
        word = _one(word)
        whole = re.search(rf"\b([a-z]+[ -]{re.escape(word)})s?\b", message.lower())
        if whole and kind == "everyday" and re.match(r"egg[ -]", whole[1]):     # FORGE does make a plain cup
            word = whole[1]
        r = Reading("ask", None, word, unmade=True, scan=sc)
        works = re.search(rf"\b(?:{_WORKS})", t)
        r.why = "machine" if kind == "machine" or works else "everyday"
        if kind == "machine" or works:
            r.question = (f"FORGE can't build the whole {word}. A request here makes one part at a time; "
                          "simple machines are made under Machines. Which part do you need?")
        else:
            r.question = (f"FORGE has no part type for {word if word.endswith('s') else _a(word)}. What does your part need to do?")
        return r
    if kind != "made":
        r = Reading("none", scan=sc)
        if re.search(rf"\b(?:{_WORKS})", t) and re.search(r"\bwith\b|\band\b", t):
            r.kind, r.unmade, r.why = "ask", True, "machine"
            r.question = ("FORGE can't build that whole design. A request here makes one part at a time; "
                          "simple machines are made under Machines. "
                          "Which single part of it do you need (a gear, a shaft, a bracket, a plate …)?")
        return r
    head = _one(word)
    obj = _reroute(what, t, head)
    if obj.key == "pulley_groove" and "pulley" not in head:
        head = "pulley"
    notes = [f"Read “{a}” as “{b}”." for a, b in typos]
    for rx, name in obj.variants:
        hit = re.search(rf"\b(?:{rx})\b", t)
        if hit and not re.search(_PURPOSE, " " + _SIZE_TOKEN.sub(" ", t[:hit.start()])):
            r = Reading("ask", obj, head, unmade=True, why="kind", scan=sc)
            label, example = obj.label, obj.example
            if obj.key == "fastener":
                label, example = ("hex nut", "Make an M8 nut.") if "nut" in hit[0] or "nut" in head else ("hex bolt", obj.example)
            r.question = (f"FORGE does not make {name}. The nearest part it makes is {_a(label)}: "
                          f"shall I make that, and in what size?")
            r.options = [(label.capitalize(), example)]
            return r
    if re.search(rf"\b(?:{_WORKS})", t) and obj.key in ("gear", "rod", "block", "plate", "tube", "box", "wheel", "fastener", "disc") \
            and re.search(r"\b(?:whole|complete|entire|full|working)\b[^,.]{0,40}\b(?:movement|mechanism|machine|assembly|set|kit|system)\b", t):
        r = Reading("ask", None, head, unmade=True, why="machine", scan=sc)
        r.question = ("FORGE can't build that whole design. A request here makes one part at a time; "
                      "simple machines are made under Machines. "
                      "Which single part of it do you need (a gear, a shaft, a bracket, a plate …)?")
        return r
    if obj.make is None:
        return Reading("none", obj, head, notes=notes, scan=sc)
    ctx = Ctx(sc, obj, head, span)
    ctx.notes += notes
    for s in sc.sizes:      # "two bushes": how many, not a size
        if s.unit is None and s.cue is None and s.mm == int(s.mm) and 1 <= s.mm <= 100 and re.match(rf"\s*(?:[a-z]+\s+)?{re.escape(head)}", s.after) \
                and not s.chain:
            s.used = "quantity"
            if s.mm > 1:
                ctx.notes.append(f"One {head} is made: FORGE builds one part at a time.")
    if sc.unit_note:
        ctx.notes.append(sc.unit_note)
    try:
        r = obj.make(ctx)
    except (TypeError, ValueError, ZeroDivisionError):      # a size the rules did not expect: no opinion, never a crash
        return Reading("none", obj, head, scan=sc)
    r.obj, r.head, r.scan = obj, head, sc
    return r


# ----------------------------------------------------------------------------------------------- judging a built part
def spec_numbers(spec: dict, stated: set[str] | None = None) -> set[float]:
    """Every length a built spec states or implies, for "is the size they typed in the part?". `stated` names the
    parameters the request set: a default that happens to equal a typed size does not count as that size."""
    out: set[float] = set()
    p = spec.get("params", {})
    feats = spec.get("features") or []

    def walk(x: Any) -> None:
        if isinstance(x, bool):
            return
        if isinstance(x, (int, float)):
            out.add(float(x))
        elif isinstance(x, str):
            m = re.match(r"m(\d+(?:\.\d+)?)", x)
            if m:
                out.add(float(m[1]))
            f = re.match(r"(\d+)/(\d+)_", x)
            if f:
                out.add(float(f[1]) / float(f[2]) * 25.4)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    shape = p.get("base_shape")
    if spec.get("template") == "custom":
        keep = {"box": ("length", "width", "height"), "cylinder": ("diameter", "height"), "tube": ("diameter", "inner_diameter", "height")}.get(shape, ())
        walk({k: p[k] for k in keep if k in p and (stated is None or k in stated)})
    else:
        walk({k: v for k, v in p.items() if stated is None or k in stated})
    walk(feats)
    for f in feats:
        if not isinstance(f, dict):
            continue
        if f.get("op") == "revolve":
            rs = sorted({a for a, _ in f["profile"]})
            zs = sorted({b for _, b in f["profile"]})
            out.update(2 * r for r in rs)
            out.update(abs(a - b) for a in zs for b in zs)
            out.update(abs(a - b) for a in rs for b in rs)
        if f.get("op") == "loft":
            zs = [s["z"] for s in f["sections"]]
            out.update(abs(a - b) for a in zs for b in zs)
        if f.get("op") == "sweep":
            pts = f["path"]
            out.update(abs(c) for pt in pts for c in pt)
            if shape in ("cylinder", "tube") and "height" in p:
                out.update(abs(p["height"] - pt[2]) for pt in pts)
        if f.get("op") == "grid_holes":
            out.update((f.get("spacing_x", 0), f.get("spacing_y", 0)))
            out.update((f.get("spacing_x", 0) * (f.get("cols", 1) - 1), f.get("spacing_y", 0) * (f.get("rows", 1) - 1)))
        if f.get("op") == "pocket" and shape == "cylinder":
            out.add(f.get("depth", 0))
    holes = [(f.get("x", 0), f.get("y", 0)) for f in feats if isinstance(f, dict) and f.get("op") in ("hole", "slot", "threaded_hole", "boss", "pocket")]
    for a in holes:
        for b in holes:
            out.add(abs(a[0] - b[0]))
            out.add(abs(a[1] - b[1]))
        if shape == "box" and "length" in p:
            out.add(p["length"] / 2 - abs(a[0]))
            out.add(p["width"] / 2 - abs(a[1]))
    if spec.get("template") == "enclosure":
        out.update((p["length"] - 2 * p["wall"], p["width"] - 2 * p["wall"], p["height"] - p["floor"]))
    if spec.get("template") == "mounting_plate":
        out.update((p["length"] - 2 * p["corner_hole_inset"], p["width"] - 2 * p["corner_hole_inset"]))
    if spec.get("template") == "sheet_metal_bracket":
        out.add(p["flange_b"] - 2 * p["thickness"])
    if spec.get("template") == "threaded_fastener":
        from .threads import THREADS
        row = THREADS.get(p.get("size"))
        if row:
            out.update((float(row["d"]), float(row["P"])))
    return out


def missing_sizes(sc: Scan, spec: dict, stated: set[str] | None = None) -> list[Size]:
    """The sizes of the sentence that are not in the part, by value (a size used for two things counts once)."""
    have = spec_numbers(spec, stated)
    lost = []
    for s in sc.sizes:
        if s.unit is None and s.cue is None and s.noun is None and not s.chain:
            continue        # a bare figure with nothing said of it
        if any(abs(n - s.mm) <= max(0.011, 0.001 * s.mm) for n in have):
            continue
        if s.unit is None and any(abs(n - s.mm * k) <= 0.011 * k for n in have for k in (25.4, 10.0)):
            continue        # a bare figure the phrase rules read in inches or centimetres ("a 5 x 3 in PLA plate")
        if (s.noun in ("hole", "bore") or s.noun in _FIT_NOUNS) and any(0 <= n - s.mm <= max(1.0, 0.1 * s.mm) for n in have):
            continue        # a hole made a little larger than what goes through it: a clearance, said in the reply
        lost.append(s)
    return lost


_ROLE_FIELD = {"cylinder": {"diameter": "diameter", "outside diameter": "diameter", "length": "height", "thickness": "height"},
               "tube": {"outside diameter": "diameter", "diameter": "diameter", "bore": "inner_diameter", "length": "height"},
               "box": {"length": "length", "width": "width", "thickness": "height", "height": "height"}}


def _contradicts(reading: Reading, spec: dict) -> bool:
    """The reader placed a size on one dimension and the built part has another value there ("a peg 9 mm thick"
    built 9 mm tall)."""
    if spec.get("template") != "custom" or reading.scan is None:
        return False
    p = spec["params"]
    fields = _ROLE_FIELD.get(p.get("base_shape"), {})
    for s in reading.scan.sizes:
        f = fields.get(s.used)
        if f and s.cue != "radius" and abs(float(p[f]) - s.mm) > max(0.011, 0.001 * s.mm):
            return True
    return False


def judge(reading: Reading, spec: dict | None, stated: dict | None = None, stopped_on: str = "", declared: str = "", said: str = "") -> str:
    """Compare the reading with the part the phrase rules built (`spec`, None when they asked or declined; `stated`
    the parameters they set; `stopped_on` the shape word they declined for, if that is why).
    Returns "keep" (the older result stands), "use" (take the reading: a part or a question), or "ask" (the older
    part contradicts the sentence and the reading has nothing better: ask about the sizes it left out)."""
    obj = reading.obj
    if spec is None:
        if reading.kind == "build":
            return "use"
        if reading.kind == "ask" and stopped_on and obj is not None and obj.allows and re.fullmatch(obj.allows, stopped_on):
            return "use"            # "U bracket", "rope pulley": a shape this table does read
        return "ask" if reading.kind == "ask" else "keep"
    if reading.feature_question:
        return "use"
    if reading.unmade:
        if obj is None and reading.question.startswith("FORGE has no part type") and reading.scan is not None \
                and len(reading.scan.sizes) >= 2 and not declared and not missing_sizes(reading.scan, spec):
            return "keep"           # an everyday name on a part whose every size the phrase rules placed ("an adapter from ... to ...")
        return "use"
    if obj is not None and spec["template"] not in obj.family:
        return "use" if reading.kind in ("build", "ask") else "ask"
    if obj is not None and obj.differs and reading.kind == "none" and obj.differs(reading.head, spec):
        reading.kind, reading.question = "ask", obj.differs(reading.head, spec)
        reading.options = [("Hex bolt", obj.example), ("Hex nut", "Make an M8 nut.")]
        return "use"
    lost = missing_sizes(reading.scan, spec) if reading.scan else []
    if reading.kind == "build":
        # a size the phrase rules could not place ("Not used: 2 cm") and the reader can
        lost += [s for s in reading.scan.sizes if s not in lost and _said_unused(s, declared)]
    else:
        # left out and said so is an honest part, not a wrong one
        lost = [s for s in lost if not _said_unused(s, declared)]
    inside = reading.kind == "build" and reading.template == spec["template"] == "enclosure" and any(
        abs(float(reading.params[k]) - float(spec["params"][k])) > 1e-6 for k in ("length", "width", "height") if k in reading.params)
    if inside:
        return "use"                # sizes said to be the inside of the box, built as its outside
    if not lost and not _contradicts(reading, spec):
        if reading.kind == "build" and stated is not None and reading.template == spec["template"] and (_adds(reading, spec, stated) or any(x not in said for x in reading.lead)):
            return "use"            # the same part with a word more read ("a diagonal brace"), or one said not made
        return "keep"
    if reading.kind in ("build", "ask"):
        return "use"
    return "ask" if obj is not None and obj.make is not None else "keep"


def _said_unused(s: Size, declared: str) -> bool:
    low = declared.lower()
    return bool(low) and (s.shown().lower() in low or re.search(rf"(?<![\d.]){re.escape(_g(s.mm))}\s*mm\b", low) is not None
                          or s.text.lower() in low)


def _adds(reading: Reading, spec: dict, stated: dict) -> bool:
    """The reader's part says everything the phrase rules' part says, and something more."""
    if spec.get("features") or reading.features:
        return False
    for k, v in stated.items():
        mine = reading.params.get(k, None)
        if mine is None:
            if spec["params"].get(k) != _default(spec["template"], k):
                return False
        elif isinstance(v, (int, float)) and not isinstance(v, bool) and isinstance(mine, (int, float)):
            if abs(float(v) - float(mine)) > 1e-6:
                return False
        elif mine != v:
            return False
    return any(k not in stated for k in reading.params)


def _default(template: str, name: str) -> Any:
    from .templates import TEMPLATES
    return TEMPLATES[template].defaults().get(name)
