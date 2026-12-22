"""Shared building blocks for the offline (rule-based) request parser.

Templates use these to parse their own vocabulary through `Template.parse_text`, so a new part
family never needs to edit `ai.py`. `ai.py` imports the same names, so both stay consistent."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable

NUM = r"(?<![a-wyz\d.])(\d+(?:\.\d+)?)"  # "80x60x30" allowed, "m3" not
UNIT = r"\s*(mm|millimet(?:er|re)s?|cm|centimet(?:er|re)s?|in(?:ch(?:es)?)?\b|\"|m\b)?"
METRIC_CLEARANCE = {"m2": 2.4, "m2.5": 2.9, "m3": 3.4, "m4": 4.5, "m5": 5.5, "m6": 6.6, "m8": 9.0}
METRIC_TAP = {"m2": 1.6, "m2.5": 2.05, "m3": 2.5, "m4": 3.3, "m5": 4.2, "m6": 5.0, "m8": 6.8}


def to_mm(v: float, unit: str | None) -> float:
    """A length with an optional unit word (mm default; cm, in/inch/", m) in millimetres."""
    u = (unit or "mm").lower()
    if u.startswith("cm") or u.startswith("centi"):
        return v * 10
    if u.startswith("in") or u == '"':
        return v * 25.4
    if u == "m":
        return v * 1000
    return v


# "in." is the abbreviation: its period goes with it, so "a 1/4 in. plate" reads "6.35 mm plate" for the mm phrases
_INCH = r'(?:inch(?:es)?\b|in\.(?=\s|$)|in\b(?!\s+(?:each|every|both|all|the|a|an|one)\b)|")'
_NUMBER = r"(\d+/[1-9]\d*|\d+(?:\.\d+)?|\.\d+)"     # a fraction ("3/4") is one number


def inches_to_mm(text: str) -> str:
    """A request with its inch lengths written in mm ("0.063 inch aluminium, 1.5 inch and 1 inch flanges" →
    "1.6002 mm aluminium, 38.1 mm and 25.4 mm flanges"), for a `parse_text` whose phrases are looked for in mm. In
    a list the unit is said once, after the last number: "1.25, 2 and 1.25 inch" is three lengths in inches."""
    def mm(m: re.Match) -> str:
        def value(x: str) -> float:
            a, _, b = x.partition("/")
            return float(a) / float(b) if b else float(x)
        return re.sub(_NUMBER, lambda n: f"{round(value(n.group(1)) * 25.4, 4):g} mm", m.group(0)[:m.start("unit") - m.start()].rstrip(" \t-"))

    # no "/" between items: "a/b inch" is a fraction, not a list of two; "a 0.25-inch plate" has its unit after a hyphen
    return re.sub(rf"(?<![\d.])(?:{_NUMBER}\s*(?:,\s*and|,|and|x|by)\s*)*{_NUMBER}[\s-]*(?P<unit>{_INCH})", mm, text)


@dataclass
class ParseContext:
    """What a template's `parse_text` hook can see and change.

    - `text`: the normalised, lower-cased request (numbers like "1/4" already decimal). Remove
      the phrases you consumed (replace them with a space) so generic dimension matching later
      doesn't read them twice, and return the new text from `parse_text`.
    - `set(name, value, note=None)`: set one of this template's parameters (ignored if the
      template has no such parameter); `note` is an assumption shown to the user.
    - `updates`: parameters set so far for this request; `current`: the design being edited
      (None when creating); `action`: "create" or "modify"; `fastener`: "m3", "m4", … if the
      request mentions a metric size."""
    text: str
    set: Callable[..., None]
    updates: dict[str, Any]
    assumptions: list[str]
    current: dict | None
    action: str
    fastener: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def find(self, pattern: str) -> re.Match | None:
        return re.search(pattern, self.text)

    def consume(self, m: re.Match, replacement: str = " ") -> None:
        self.text = self.text.replace(m.group(0), replacement, 1)


def shared_lengths(text: str) -> str:
    """Distribute a single unit over dimensions, leaving counts and designations alone."""
    text = re.sub(r"(?<![\w.])\.(\d)", r"0.\1", text)
    units = {to_mm(1, u) for u in re.findall(
        r'(?:(?<=\d)[ -]*|\b)(mm\b|cm\b|millimet\w+|centimet\w+|inch(?:es)?\b|"|(?<=\d)in\b)', text)}
    if re.search(r'\d\s+in\b(?!\s+(?:a|the|each|every|both|all)\b)', text):
        units.add(25.4)
    if re.search(r"\d\s+m\b", text):
        units.add(1000)
    if not units and re.search(r"(?<![\w./-])(?:\d+[ -]+)?\d+/[1-9]\d*(?![\w./]|\s*-\s*\d|\s*(?:of|as|the|scale|ratio|%|times|x\b|by\b))", text):
        units = {25.4}       # "bushing 5/16 bore, 1/2 OD, 3/4 long": a fraction with no unit anywhere is inches, not 0.3 mm
    if len(units) != 1:
        return text
    scale = units.pop()
    unit = {25.4: "inch", 10: "cm", 1: "mm", 1000: "m"}[scale]
    dimension = (r"long|wide|high|tall|thick|deep|across|square|length|height|width|depth|thickness|"
                 r"dia(?:meter)?|od|id|inside|outside|bore|wall|floor|bottom|overall|apart|face|radius|shaft|axle|pitch|spacing|offset|inset|legs|arms")

    def supply(m: re.Match) -> str:
        before, after = text[:m.start()], text[m.end():]
        if re.match(r'[ -]*(?:mm|cm|m\b|inch|in\b|"|millimet|centimet|degrees?|°|%|teeth|t\b|kg\b|n\b|lbs?\b)', after):
            return m[0]
        if re.search(r"\bnema[ -]*$", before) or re.match(r"-\d", after):
            return m[0]
        if "/" not in m[0] and re.match(r"\s*(?:holes?|screws?|bolts?|rows?|columns?|slots?)\b", after):
            return m[0]
        if "/" in m[0] or (scale != 1 and (
                re.match(rf"\s*(?:{dimension})\b", after)
                or re.search(rf"\b(?:{dimension})\s*(?:of|is|=|:)?\s*$", before)
                or re.match(r"\s*(?:x|by)\s*\d", after)
                or re.search(r"\d\s*(?:x|by)\s*$", before))):
            return m[0] + " " + unit
        return m[0]

    return re.sub(r"(?<![a-wyz\d./])(?:\d+[ -]+)?\d+/[1-9]\d*|(?<![a-wyz\d./])\d+(?:\.\d+)?(?![\d/])", supply, text)


def spoken_lengths(t: str) -> str:
    """Expand mixed numbers before distributing a shared inch unit."""
    t = re.sub(r"\b(?:an? |one )?inch and (?:an? )?(half|quarter|eighth)\b",
               lambda m: f"{1 + 1 / {'half': 2, 'quarter': 4, 'eighth': 8}[m[1]]:g} inch", t)
    small = dict(zip("one two three four five six seven eight nine ten eleven twelve".split(), range(1, 13)))
    fraction = {"half": 2, "quarter": 4, "eighth": 8, "sixteenth": 16, "thirty-second": 32}

    def amount(m):
        whole, part = m.groups()
        return f"{float(small.get(whole, whole or 0)) + 1 / fraction[part]:g}"

    t = re.sub(rf"\b(?:(\d+|{'|'.join(small)}) and )?(?:a[n]? |one )?({'|'.join(fraction)})"
               r"(?= (?:of an |an )?inch| (?:thick|wide|long|high)\b)", amount, t)
    t = re.sub(r"(\d\.\d+) (?:of )?an inch\b", r"\1 inch", t)
    return re.sub(r"(?<![\d.])\binch (?=wide|thick|long|high)", lambda m:
                  m[0] if re.search(r"(?:\d|half|quarter|an|one)[ -]$", t[:m.start()]) else "1 inch ", t)


def fastener_dimensions(t: str, current_size: str | None) -> tuple[str, str | None, str]:
    """Resolve the mating thread against the same rows used by the generator."""
    from .threads import THREADS
    pitch = re.search(rf"{NUM}{UNIT}\s*(?:thread\s+)?pitch\b|\b(?:thread\s+)?pitch\s*(?:of|is|:|=)?\s*{NUM}{UNIT}", t)
    N2 = r"(?<![\w./-])(?<!x )(?<!by )(\d+(?:\.\d+)?)"   # not a part of a designation: 1/4-20, M8x30, M12 x 1.25
    metric_named = re.search(r"\bm\d+(?:\.\d+)?\b", t)
    length_said = re.search(rf"{NUM}{UNIT}\s*(?:long\b|length|under\b|overall|in length)|\b(?:length|long|overall)\s*(?:of|is|=|:)?\s*{NUM}", t)
    size = (re.search(rf"{NUM}{UNIT}\s*(?:thread (?:diameter|dia)|(?:coarse|fine) thread)\b"
                      rf"|\bthread (?:diameter|dia)\s*(?:of|is|:|=)?\s*{NUM}{UNIT}", t)
            # "an 8 mm thread": the thread's size, unless it is said to be a length ("8 mm thread length", "thread 8 mm long")
            or (re.search(rf"{N2}{UNIT}\s*dia(?:meter)?\s+(?:hex(?:agon\w*)?\s+|socket\s+|machine\s+)?(?:bolt|screw|stud|nut|threaded rod)\b", t)
                if not metric_named else None)
            or re.search(rf"{N2}{UNIT}\s*thread\b(?!\s*(?:length|long|depth|section|portion|part|engagement|pitch))", t)
            or re.search(rf"\b(?:for|to fit|fits?|takes?)\s+(?:an?\s+|the\s+)?{NUM}{UNIT}\s*(?:hex\s+)?(?:bolt|screw|stud|threaded rod)\b", t)
            # "an 8 mm bolt 30 mm long": with the length said elsewhere, the number by the noun is the thread
            or (re.search(rf"{N2}{UNIT}\s*(?:hex(?:agon\w*)?\s+|socket\s+|machine\s+)?(?:bolt|screw|stud|threaded rod)\b", t)
                if length_said and not metric_named else None)
            or (re.search(rf"{N2}{UNIT}\s*(?:hex(?:agon\w*)?\s+)?nut\b", t) if not metric_named else None))
    if size and length_said and size.start() == length_said.start():
        size = None
    if size and not pitch and not metric_named and re.search(r"inch|in\b|\"", size[0]):
        size = None      # an inch diameter is the fastener template's to read: it names the UNC/UNF row and says so
    if not (size or pitch):
        return t, None, ""

    def measure(m):
        groups = [v for v in m.groups() if v]
        return to_mm(float(groups[0]), groups[1] if len(groups) > 1 else None)

    metric = re.search(r"\bm(\d+(?:\.\d+)?)\b", t)
    d = measure(size) if size else float(metric[1]) if metric else THREADS.get(current_size, {}).get("d")
    if d is None or (metric and abs(float(metric[1]) - d) > 1e-6):
        return t, None, "Which nominal thread diameter goes with this pitch?"
    p = measure(pitch) if pitch else None
    for name, row in THREADS.items():
        if abs(row["d"] - d) > 1e-6 or (p is not None and abs(row["P"] - p) > 1e-6):
            continue
        if p is None and ("fine" in t) != (row["series"] in ("ISO fine", "UNF")):
            continue
        for m in (size, pitch, metric):
            if m:
                t = t.replace(m[0], " ", 1)
        return t, name, ""
    return t, None, f"No matching thread for Ø{d:g} mm" + (f" at {p:g} mm pitch." if p is not None else ".")


_LEN = (r"(?<![a-wyz\d.])(\d+(?:\.\d+)?)\s*(mm|millimet(?:er|re)s?|cm|centimet(?:er|re)s?|inch(?:es)?|"
        r"in\b(?!\s+(?:a|an|the|each|every|both|all|one|from|at|to|my|your|that)\b)|\"|m\b)?")


_SINK: list | None = None   # where read_labelled notes which numbers it took, while a request is being read


def read_labelled(t: str, labels: dict[str, tuple[str, str]]) -> dict[str, float]:
    """Read lengths that carry a word: "OD 22", "22 mm OD", "length 30", "30 long".

    `labels` maps a name to (pattern, sides): "ba" tries the number just before the word, then just after;
    "ab" the other way round; "b" or "a" one side only; an upper-case "B"/"A" insists the number has a unit
    (a bare "6 holes" is a count). Each number is read once, left to right, so "OD 22 ID 14" gives 22 to the
    OD and 14 to the ID, not 22 to both. A word that follows a number already taken ("6 mm hole 12 deep")
    only describes that number and takes nothing more."""
    numbers = [(m.start(), m.end(), to_mm(float(m[1]), m[2]), bool(m[2])) for m in re.finditer(_LEN, t)]
    words = []
    for name, (pattern, sides) in labels.items():
        for m in re.finditer(rf"\b(?:{pattern})\b", t):
            words.append((m.start(), -m.end(), m.end(), name, sides))
    words.sort()
    spans, kept = [], []
    for start, _, end, name, sides in words:      # a longer word wins ("inside diameter" over "diameter")
        if any(a <= start and end <= b and (a, b) != (start, end) for a, b, _ in spans):
            continue
        spans.append((start, end, name))
        kept.append((start, end, name, sides))
    got: dict[str, float] = {}
    taken: set[int] = set()
    for start, end, name, sides in kept:
        if name in got:
            continue
        before = next((i for i, n in enumerate(numbers) if n[1] <= start and re.fullmatch(
            r"[\s-]*(?:(?:blind|through|thru|central|centre|center|plain|round|d|clearance|pilot|drilled)\s+)*", t[n[1]:start])), None)
        after = next((i for i, n in enumerate(numbers) if n[0] >= end
                      and re.fullmatch(r"[\s,:=]*(?:(?:of|is|are|at|each|about|approx\w*|dia(?:meter)?|diameter of)\s*)?", t[end:n[0]])), None)
        if before is not None and before in taken and "a" in sides.lower() and after is not None and after not in taken:
            pass
        elif before is not None and before in taken:
            continue                                    # the word only describes a number already read
        order = sides.lower()
        picks = [("b", before), ("a", after)] if order.startswith("b") else [("a", after), ("b", before)]
        for side, idx in picks:
            if side not in order or idx is None or idx in taken:
                continue
            if side == "b" and "B" in sides and not numbers[idx][3]:
                continue
            got[name] = numbers[idx][2]
            taken.add(idx)
            if _SINK is not None:
                _SINK.append((numbers[idx][0], numbers[idx][1]))
            break
    return got


@dataclass
class Stock:
    """A fully dimensioned custom part built from labelled lengths, and what had to be said about it."""
    params: dict = field(default_factory=dict)
    features: list = field(default_factory=list)
    note: str = ""
    question: str = ""
    used: list = field(default_factory=list)


def _ask(what: str, missing: list[str]) -> Stock:
    return Stock(question=f"To build {what} I also need the {_join(missing)}.")


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


_OD = r"od|outer diameter|outside diameter|outside|outer|diameter|dia|across|wide|round"
_ID = r"id|inside diameter|inner diameter|inside|inner|bore|through hole|centre hole|center hole|central hole|hole"
_LONG = r"long|length|overall|tall|high|height"


def axial_stock(t: str, count: int | None) -> Stock | None:
    global _SINK
    used: list = []
    _SINK = used
    try:
        stock = _axial_stock(t, count, used)
    finally:
        _SINK = None
    if stock:
        stock.used = used
    return stock


def _mask(t: str, start: int, end: int) -> str:
    """The text with one stretch blanked out, so positions in it stay positions in the request."""
    return t[:start] + " " * (end - start) + t[end:]



# ISO 7089 plain washers by bolt size: (hole, outside diameter, thickness) in mm
ISO_7089 = {"2": (2.2, 5, 0.3), "2.5": (2.7, 6, 0.5), "3": (3.2, 7, 0.5), "4": (4.3, 9, 0.8), "5": (5.3, 10, 1.0),
            "6": (6.4, 12, 1.6), "8": (8.4, 16, 1.6), "10": (10.5, 20, 2.0), "12": (13.0, 24, 2.5)}


def _axial_stock(t: str, count: int | None, used: list) -> Stock | None:
    """Parts FORGE's `custom` can express, once every size the shape needs is given: bush, square washer, round
    disc with a hole, flanged bush, pipe or blind flange, stepped spindle, blind-bored knob, cross-drilled shaft.
    Returns None when the request is not one of them, a Stock with `question` when one size is missing."""
    bush = re.search(r"\b(?:bush(?:ing|es)?|sleeve)\b", t) and not re.search(r"coupl|set screws?|\bbearing (?:housing|block)", t)
    if not bush and re.search(r"\bspacers?\b", t) and re.search(r"\b(?:hole|bore|id|inside)\b", t) and re.search(
            r"\b(?:outside|outer|od|diameter|dia|across|round)\b", t) and not re.search(
            r"\b(?:hex(?:agon\w*)?|standoff|thread\w*|tapped|female|male|screw|nuts?|bolts?|between)\b", t):
        bush = True       # "spacer 8 long, 3.2 hole, 6 outside": a plain tube with the sizes given
    flange = re.search(r"\bflange\b", t) and not re.search(
        r"bearing|bracket|sheet metal|pulley|gear|\bflange[sd]? (?:hex )?(?:nut|bolt)\b|\b(?:nut|bolt) (?:with|and) (?:a )?(?:wide )?flange|"
        r"\bsocket\b|\bwall flange\b|\bbush|\bhex\b", t)
    square = re.search(r"\bwashers?\b", t) and re.search(r"\bsquare\b", t) and not re.search(r"\bwashers? (?:but|that is) square", t)
    disc = re.search(r"\b(?:(?:round|circular)\b(?:\s+\w+){0,2}\s+(?:plate|base(?:plate)?|pad)|(?:plate|base|baseplate)\s+(?:is\s+)?(?:round|circular)|discs?|disks?|puck)\b", t) and \
        not re.search(r"\b(?:brake|gear|wheel|knob|bearing|cam|pulley|spokes?|washers?|flange)\b", t)
    knob = re.search(r"\b(?:knob|knurled (?:cylinder|disc|disk))\b", t) and not re.search(r"revolv|loft|pointer|star|wing|scallop|lobe", t)
    step = re.search(r"\b(?:shaft|spindle|axle|pin|rod)\b", t) and re.search(
        r"\b(?:turned|stepped|reduced|ground|necked|narrowed)(?: down)? to\b|\bdown to\b", t) and \
        not re.search(r"both ends|each end|either end|\btapering\b(?! nowhere)", t)
    cross = re.search(r"\b(?:shaft|rod|dowel|pin|axle)\b", t) and re.search(r"cross[ -](?:hole|drill)|transverse hole|\bcross hole", t)
    slots = re.search(r"\bslot(?:s|ted)?\b", t) and re.search(r"\b(?:plates?|bars?|strips?)\b", t) and not re.search(
        r"vent|clamp|bracket|enclosure|\bbox\b|housing|pillow|coupl|bearing|hinge|gear|pulley|wheel|bolt|nut\b|\bhole in (?:each|every)|motor mount|\bmount(?:ing)? (?:bracket|assembly)", t)
    said = re.sub(r"(\bwashers?\b.*?)\bfor (?:an?|the|my)\b.*", r"\1", t)        # what the washer is for does not change its kind
    washer = re.search(r"\bwashers?\b", t) and not square and not re.search(r"\b(?:spring|lock|wave|tab|dished|belleville|fender|flange)\b|\b(?:conical|cone|tapered|countersunk|cup) washers?\b|\bwashers? with an? (?:conical|cone|tapered|countersunk) seat\b", said)
    if not (bush or flange or square or disc or knob or step or cross or slots or washer):
        return None
    def have(what, got, need):
        missing = [label for key, label in need if key not in got]
        return _ask(what, missing) if missing else None

    if square:
        r = read_labelled(t, {"side": (r"square|side|sides|across", "ba"), "h": (r"thick(?:ness)?|high|tall|height", "ba"),
                              "hole": (r"(?:(?:centre|center|central) )?(?:hole|bore|id)(?: (?:in|at|through) (?:the )?(?:middle|cent(?:er|re)))?", "ba")})
        trio = re.search(rf"{_LEN}\s*(?:x|by)\s*{_LEN}\s*(?:x|by)\s*{_LEN}", t)
        if trio:
            unit = trio[2] or trio[4] or trio[6]
            side, width, thick = (to_mm(float(trio[i]), trio[i + 1] or unit) for i in (1, 3, 5))
            if abs(side - width) > 1e-9:
                return Stock(question=f"A square washer has equal sides, but you gave {side:g} and {width:g} mm. Which side length do you want?")
            r.update(side=side, h=thick)
            used.append(trio.span())
        miss = have("the square washer", r, [("side", "side length"), ("h", "thickness"), ("hole", "centre hole diameter")])
        if miss:
            return miss
        if r["hole"] >= r["side"]:
            return Stock(question="The centre hole must be smaller than the washer's side. Which size should change?")
        return Stock(dict(base_shape="box", length=r["side"], width=r["side"], height=r["h"]), [dict(op="hole", x=0, y=0, diameter=r["hole"], depth=0)])
    if step:
        return _stepped(t)
    if cross:
        cut_at = re.search(r"cross[ -]|transverse", t).start()
        body, rest = _mask(t, cut_at, len(t)), _mask(t, 0, cut_at)
        r = read_labelled(body, {"d": (_OD, "ba"), "len": (_LONG, "ba")})
        c = re.search(rf"{_LEN}\s*(?:dia\w*\s+)?(?:cross|transverse)[ -]?(?:hole|drill\w*)|(?:cross|transverse)[ -]?(?:hole|drill\w*)\s*(?:of|is|at)?\s*{_LEN}", t)
        if not c:
            return Stock(question="What diameter should the cross hole be, and how far from the end?")
        cd = to_mm(float(c[1] or c[3]), c[2] or c[4])
        used.append(c.span())
        miss = have("the shaft", r, [("d", "diameter"), ("len", "length")])
        if miss:
            return miss
        away = re.search(rf"{_LEN}\s*(?:in )?(?:from|away from|back from|up from|along from|off)\s+(?:the |one |either )?(?:one |either |the )?(?:end|top|bottom|tip)", rest) or \
            re.search(rf"{_LEN}\s*in\s+from\s+(?:the |one |either )?(?:one |either |the )?(?:end|top|bottom|tip)", rest)
        if not away:
            return Stock(question="How far from the end of the shaft should the cross hole be?")
        e = to_mm(float(away[1]), away[2])
        used.append(away.span())
        d, length = r["d"], r["len"]
        if cd >= d or e - cd / 2 <= 0 or e + cd / 2 >= length:
            return Stock(question="The cross hole has to sit inside the shaft, clear of its ends and narrower than its diameter. Which size should change?")
        cut = dict(op="sweep", path=[[-d / 2 - 1, 0, e], [d / 2 + 1, 0, e]], profile="circle", diameter=cd, mode="cut")
        return Stock(dict(base_shape="cylinder", diameter=d, height=length), [cut])
    if knob:
        r = read_labelled(t, {"d": (_OD, "ba"), "h": (_LONG + r"|thick", "ba"),
                              "depth": (r"deep|depth|up|into", "b"),
                              "hole": (r"hole|bore|socket|recess|id", "ba")})
        if not r:
            return None
        miss = have("the knob", r, [("d", "diameter"), ("h", "height")])
        if miss:
            return miss
        d, h = r["d"], r["h"]
        if "hole" not in r:
            if re.search(r"\b(?:hole|bore)\b", t):
                return Stock(question="What diameter should the knob's hole be?")
            return None
        hole, depth = r["hole"], r.get("depth")
        note = "The knurl is not made: the outside is smooth." if "knurl" in t else ""
        from_bottom = re.search(r"\b(?:bottom|underside|underneath|beneath|below|base|up (?:the|from))\b|\bup\b", t)
        if hole >= d:
            return Stock(question="The hole has to be narrower than the knob. Which size should change?")
        if depth is None:
            if re.search(r"blind|\bdeep\b|depth|\bup\b", t):
                return Stock(question="How deep should the knob's hole be?")
            return Stock(dict(base_shape="cylinder", diameter=d, height=h), [dict(op="hole", x=0, y=0, diameter=hole, depth=0)], note)
        if depth >= h:
            return Stock(question=f"A blind hole {depth:g} mm deep would go through a knob {h:g} mm tall. What depth should I use?")
        if from_bottom:
            prof = [[hole / 2, 0], [d / 2, 0], [d / 2, h], [0, h], [0, depth], [hole / 2, depth]]
            return Stock({"base_shape": "revolve"}, [{"op": "revolve", "profile": prof}], note)
        return Stock(dict(base_shape="cylinder", diameter=d, height=h), [dict(op="hole", x=0, y=0, diameter=hole, depth=depth)], note)
    if bush:
        clean = re.sub(r"\bno (?:lip|flange)\b", lambda m: " " * len(m[0]), t)
        lip_at = re.search(r"\b(?:lip|flange)\b", clean)
        flanged = bool(lip_at) or "flanged" in clean
        body, lip = (_mask(clean, lip_at.start(), len(clean)), _mask(clean, 0, lip_at.start())) if lip_at else (clean, "")
        r = read_labelled(body, {"od": (_OD, "ba"), "id": (r"hole in (?:the |a |an )?(?:[a-z]+ ){0,2}?(?:sleeve|bush(?:ing)?)|" + _ID, "ba"),
                                 "len": (_LONG, "ba")})
        if not flanged:
            if len(r) == 3:
                if r["id"] >= r["od"] - 1:
                    return Stock(question="The bore has to be at least 1 mm smaller than the outside diameter. Which size should change?")
                return Stock(dict(base_shape="tube", diameter=r["od"], inner_diameter=r["id"], height=r["len"]))
            missing = [label for key, label in (("od", "outside diameter"), ("id", "bore"), ("len", "length")) if key not in r]
            if len(r) >= 2 or (len(r) == 1 and "len" not in r):
                return _ask("the bush", missing)
            return None
        rl = read_labelled(lip, {"lod": (_OD + r"|lip", "ba"), "th": (r"thick(?:ness)?|high|tall|long|deep", "ba")}) if lip else {}
        miss = have("the flanged bush", {**r, **rl}, [
            ("id", "bore"), ("od", "body outside diameter"), ("len", "overall length"), ("lod", "lip outside diameter"), ("th", "lip thickness")])
        if miss:
            return miss
        bore, d, h, outer, thick = r["id"], r["od"], r["len"], rl["lod"], rl["th"]
        if not (bore < d < outer and thick < h):
            return Stock(question="For a flanged bush the bore must be smaller than the body, the body smaller than the lip, and the lip thinner than the length. Which size should change?")
        return Stock({"base_shape": "revolve"}, [{"op": "revolve", "profile": [
            [bore / 2, 0], [d / 2, 0], [d / 2, h - thick], [outer / 2, h - thick], [outer / 2, h], [bore / 2, h]]}],
            "The overall length includes the lip.")
    if flange:
        blind = bool(re.search(r"\bblind\b", t))
        note = ""
        pipe = re.search(rf"\b(?:for|fits?|onto|over|on)\s+(?:an?|the|our|my)?\s*(?:[\w-]+\s+){{0,2}}?(?:pipe|tube|conduit)\s+(?:of\s+|with\s+)?{_LEN}\s*(?:outside|od|outer)", t)
        piped = None
        if pipe and not blind:
            piped = to_mm(float(pipe[1]), pipe[2])
            used.append((pipe.start(1), pipe.end(2) if pipe[2] else pipe.end(1)))
            t = t[:pipe.start(1)] + " " * (pipe.end() - pipe.start(1)) + t[pipe.end():]
        r = read_labelled(t, {"od": (r"od|outside diameter|outside|outer diameter|diameter|dia|across|wide|round", "ba"),
                              "th": (r"thick(?:ness)?|thk", "ba"),
                              "pcd": (r"pcd|pitch circle(?: diameter)?|bolt circle(?: diameter)?|bolt pattern|circle", "ba"),
                              "bolt": (r"(?:bolt |mounting |clearance )?holes", "Ba"),
                              "bore": (r"bore|id|inside diameter|(?:centre|center|central) hole|hole in the middle", "ba")})
        need = [("od", "outside diameter"), ("th", "thickness"), ("pcd", "bolt circle diameter"), ("bolt", "bolt hole diameter")]
        if piped and "bore" not in r:
            r["bore"] = piped
            note = f"The bore is the pipe's outside diameter ({piped:g} mm), with no clearance added."
        if not blind:
            need.insert(2, ("bore", "bore"))
        miss = have("the flange", r, need)
        if miss:
            return miss
        count = count or next((int(m[1]) for m in re.finditer(rf"\b(\d+)\s*(?:x|times)\s*{_LEN}\s*(?:bolt )?holes", t)), None)
        if not count:
            return _ask("the flange", ["number of bolt holes"])
        d, h, pcd, hole = r["od"], r["th"], r["pcd"], r["bolt"]
        bore = 0.0 if blind else r["bore"]
        if pcd + hole >= d or pcd - hole <= bore or bore >= d:
            return Stock(question="The bolt holes must fit between the bore and the outside edge of the flange. Which size should change?")
        if count > 1 and math.sin(math.pi / count) * pcd <= hole:
            return Stock(question="The bolt holes would overlap each other on that bolt circle. Which size should change?")
        ops = [] if blind else [dict(op="hole", x=0, y=0, diameter=bore, depth=0)]
        ops.append(dict(op="circular_holes", count=count, pcd=pcd, diameter=hole))
        return Stock(dict(base_shape="cylinder", diameter=d, height=h), ops, note)
    if slots:
        at = (re.search(r"\bslots?\b", t) or re.search(r"\bslotted\b", t)).start()
        pair = re.search(rf"{_LEN}\s*(?:x|by)\s*{_LEN}\s*(?:long\s+)?(?:slots?|slotted)", t)
        if pair:
            u = pair[2] or pair[4]
            a, b = to_mm(float(pair[1]), pair[2] or u), to_mm(float(pair[3]), pair[4] or u)
            sw, sl = min(a, b), max(a, b)
            used.append(pair.span())
            before = _mask(t, pair.start(), pair.end())
        else:
            seg = _mask(t, 0, at)
            sr = read_labelled(seg, {"w": (r"wide|width", "ba"), "l": (r"long|length", "ba")})
            if "w" not in sr or "l" not in sr:
                return Stock(question="What width and length should each slot be?")
            sw, sl = sr["w"], sr["l"]
            before = _mask(t, at, len(t))
        words = dict(zip("one two three four five six".split(), range(1, 7)))
        n = re.search(rf"\b(\d+|{'|'.join(words)})\s+(?:parallel |long |identical |straight |matching )*slots\b", t)
        if n:
            used.append(n.span(1))
        count_s = (int(n[1]) if n[1].isdigit() else words[n[1]]) if n else (1 if re.search(r"\b(?:a|an|one|1|single)\s+(?:\w+\s+)?slot\b|\bslot\b(?!s)", t) else None)
        if not count_s:
            return Stock(question="How many slots should the plate have?")
        trio = re.search(rf"{_LEN}\s*(?:x|by)\s*{_LEN}\s*(?:x|by)\s*{_LEN}", before if pair else t)
        if trio:
            u = trio[2] or trio[4] or trio[6]
            pl, pw, pt = (to_mm(float(trio[i]), trio[i + 1] or u) for i in (1, 3, 5))
            used.append(trio.span())
        else:
            pr = read_labelled(before, {"l": (r"long|length", "ba"), "w": (r"wide|width", "ba"), "t": (r"thick(?:ness)?", "ba")})
            miss = have("the plate", pr, [("l", "plate length"), ("w", "plate width"), ("t", "plate thickness")])
            if miss:
                return miss
            pl, pw, pt = pr["l"], pr["w"], pr["t"]
        gap = re.search(rf"{_LEN}\s*(?:apart|spacing|between (?:the )?(?:slots|centres|centers)|centre to centre|center to center)", t)
        note = ""
        if count_s > 1:
            if gap:
                pitch = to_mm(float(gap[1]), gap[2])
                used.append(gap.span())
            else:
                pitch = (pw - sw) / count_s
                note = f"The slots lie along the plate length, {pitch:g} mm apart across its width (you gave no spacing)."
        else:
            pitch = 0
        span = pitch * (count_s - 1) + sw
        if sl >= pl - 2 or span >= pw - 1:
            return Stock(question=f"{count_s} slot{'s' if count_s > 1 else ''} of {sw:g} x {sl:g} mm do not fit a {pl:g} x {pw:g} mm plate. Which size should change?")
        ops = [dict(op="slot", x=0, y=round((i - (count_s - 1) / 2) * pitch, 4), length=sl, width=sw, angle=0, depth=0) for i in range(count_s)]
        return Stock(dict(base_shape="box", length=pl, width=pw, height=pt), ops, note)
    if disc or washer:
        iso = ISO_7089
        centre = r"(?:(?:centre|center|central|dead[ -]?centre|dead[ -]?center) )?(?:hole|bore|id|inside)(?: (?:in|at|through) (?:the )?(?:middle|cent(?:er|re)))?"
        # "for a 30 mm thick plate" sizes the plate; "a round plate with an M6 washer" is a plate
        own = re.sub(rf"\bfor (?:an?|the|my) {_LEN}\s*(?:thick|wide|long|tall|high|deep)\s+[a-z]+", lambda m: " "*len(m[0]), t) if washer else t
        is_washer = washer and re.match(r"(?:(?!(?:with|for|and|under|plus)\b)\S+\s+)*?\S*washers?\b", t.strip())
        r = read_labelled(own, {"d": (r"diameter|dia|across|wide|round|od|outside", "ba"),
                              "th": (r"thick(?:ness)?|high|tall|height", "ba"),
                              "hole": (centre, "ba"),
                              "pcd": (r"pcd|pitch circle(?: diameter)?|bolt circle(?: diameter)?|bolt pattern|circle", "ba"),
                              "bolt": (r"(?:bolt |mounting |clearance )?holes", "Ba")})
        dxh = re.search(rf"{_LEN}\s*dia(?:meter)?\s*(?:x|by)\s*{_LEN}", t)
        if dxh:
            r.setdefault("d", to_mm(float(dxh[1]), dxh[2] or dxh[4]))
            r.setdefault("th", to_mm(float(dxh[3]), dxh[4] or dxh[2]))
            used.append(dxh.span())
        note = ""
        near = [*re.finditer(r"\bm(\d+(?:\.\d+)?)\s+(?:[a-z]+\s+){0,2}washers?\b", t)] if washer else []      # "an M6 bolt with an M8 washer"
        size = near[-1] if near else re.search(r"\bm(\d+(?:\.\d+)?)\b", t)
        if washer and size and size[1] in iso and not r:
            r = dict(zip(("hole", "d", "th"), iso[size[1]]))
            note = f"These are the ISO 7089 plain washer sizes for M{size[1]}: hole {r['hole']:g} mm, outside {r['d']:g} mm, {r['th']:g} mm thick."
            used.append(size.span(1))
        elif is_washer and size and size[1] in iso and r and "hole" not in r:
            table = dict(zip(("hole", "d", "th"), iso[size[1]]))          # "M8 washer 2 mm thick": the rest comes from the table
            note = f"The ISO 7089 plain washer for M{size[1]} gave " + " and ".join(f"{w} {table[k]:g} mm" for k, w in (("hole", "hole"), ("d", "outside"), ("th", "thickness")) if k not in r) + "."
            r = {**table, **r}
            used.append(size.span(1))
        if is_washer and r and "hole" not in r and not (size and size[1] in iso) and set(r) <= {"d", "th"}:
            return _ask("the washer", ["hole diameter"] + [w for w, k in (("outside diameter", "d"), ("thickness", "th")) if k not in r])
        if washer and not r and not re.search(r"\d", t):
            return Stock(question="What size washer do you need? Give a bolt size (e.g. M8), or the hole, outside diameter and thickness.")
        round_plate = re.search(r"\b(?:round|circular)\b(?:\s+\w+){0,2}\s+(?:plate|base(?:plate)?|pad)\b|\b(?:plate|base|baseplate)\s+(?:is\s+)?(?:round|circular)\b", t)
        n_bolts = count or 0
        if not washer:
            if not (round_plate or "hole" in r or n_bolts > 1 or "bolt" in r):
                return None            # a plain disc: the general reader builds it
            if round_plate and "d" in r and "th" not in r:
                return _ask("the round plate", ["thickness"])
        if not {"d", "th"} <= set(r) or (washer and "hole" not in r):
            return None          # not every size is there: the general reader makes what it can and says what it left out
        what = "the washer" if washer else "the disc"
        ops = []
        if "hole" in r:
            if r["hole"] >= r["d"] - 1:
                return Stock(question=f"The hole has to be narrower than the {what[4:]}. Which size should change?")
            ops.append(dict(op="hole", x=0, y=0, diameter=r["hole"], depth=0))
        if n_bolts > 1 or "bolt" in r:
            if n_bolts <= 1 or "bolt" not in r or "pcd" not in r:
                return _ask(what, [x for x, k in (("number of bolt holes", n_bolts > 1), ("bolt hole diameter", "bolt" in r), ("bolt circle diameter", "pcd" in r)) if not k])
            pcd, hole = r["pcd"], r["bolt"]
            if pcd + hole >= r["d"] or pcd - hole <= r.get("hole", 0):
                return Stock(question="The bolt holes must fit between the centre hole and the outside edge. Which size should change?")
            ops.append(dict(op="circular_holes", count=n_bolts, pcd=pcd, diameter=hole))
        return Stock(dict(base_shape="cylinder", diameter=r["d"], height=r["th"]), ops, note)
    return None


def _stepped(t: str) -> Stock:
    """A turned shaft with one end reduced: overall length, body diameter, the smaller diameter and its length."""
    taken: list[tuple[int, int]] = []

    def find(pattern):
        for m in re.finditer(pattern, t):
            if not any(a < m.end(1) and m.start(1) < b for a, b in taken):
                span = (m.start(1), m.end(2) if m[2] else m.end(1))
                taken.append(span)
                if _SINK is not None:
                    _SINK.append(span)
                return to_mm(float(m[1]), m[2])
        return None

    small = find(rf"(?:down|reduced|stepped|turned|narrowed|ground|necked)(?: down)? to\s+(?:a\s+)?(?:dia(?:meter)? (?:of )?)?{_LEN}")
    if small is None:
        small = find(rf"{_LEN}\s*(?:dia(?:meter)?\s+)?(?:step|spigot|neck|tenon|journal|reduced (?:end|section))")
    end = find(rf"(?:last|first|final|end)\s+{_LEN}") or find(rf"\bfor\s+(?:the\s+)?(?:last |first |final )?{_LEN}") \
        or find(rf"{_LEN}\s*(?:long\s+)?(?:step|spigot|neck|tenon|reduced|end\b)")
    length = find(rf"{_LEN}\s*(?:overall|in length|long\b|length)") or find(rf"(?:overall|total)(?: length)?\s*(?:of|is|=|:)?\s*{_LEN}")
    body = find(rf"{_LEN}\s*(?:body|main)") or find(rf"(?:body|main|shaft)(?: diameter| dia)?\s*(?:of|is|=|:)?\s*{_LEN}") \
        or find(rf"{_LEN}\s*(?:dia\w*|ø|round)") or find(rf"(?:dia\w*|ø)\s*(?:of|is|=|:)?\s*{_LEN}")
    missing = [n for n, v in (("overall length", length), ("body diameter", body), ("smaller diameter", small), ("length of the reduced end", end)) if v is None]
    if missing:
        return _ask("the stepped shaft", missing)
    if not (small < body and end < length):
        return Stock(question="The turned-down end has to be narrower than the body and shorter than the whole shaft. Which size should change?")
    prof = [[0, 0], [body / 2, 0], [body / 2, length - end], [small / 2, length - end], [small / 2, length], [0, length]]
    return Stock({"base_shape": "revolve"}, [{"op": "revolve", "profile": prof}])
