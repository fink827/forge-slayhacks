"""Every size in a sentence, read once, as a tuple: value, unit, cue words and the noun it belongs to.

This is deterministic text reading (regular expressions and a small matching step), used by the offline
rule-based reader. It knows nothing about any part: `forge/objects.py` decides where a size goes.

    >>> from forge.sizes import read_sizes
    >>> [(s.mm, s.cue, s.noun) for s in read_sizes("bush 16mm od 12mm id length 25mm")]
    [(16.0, 'outer', None), (12.0, 'inner', None), (25.0, 'length', None)]
    >>> s = read_sizes("two 28 mm holes 40 mm apart in a 100 by 50 mm panel")
    >>> [(x.mm, x.cue, x.noun, x.count) for x in s]
    [(28.0, None, 'hole', 2), (40.0, 'spacing', None, None), (100.0, None, 'panel', None), (50.0, None, 'panel', None)]

Use `scan(text)` when the thread designations ("M2.5", "1/4-20"), the counts ("eight holes", "20 teeth") and the
normalised text are wanted too.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["Size", "Count", "Scan", "read_sizes", "scan", "normalise"]


@dataclass
class Size:
    """One length the sentence states.

    mm      the value in millimetres
    text    as it was read, e.g. "1.2 m", "0.5 inch" (after "half an inch" is put in figures)
    unit    "mm", "cm", "m", "inch", "foot", or None when no unit was typed or implied (then mm is assumed)
    cue     the kind of size its words give: length, width, thickness, height, depth, diameter, outer, inner,
            across, side, radius, spacing, inset, gap, wall, flats, pitch; None when the words give none
    noun    the thing it measures when the sentence says so: "hole", "leg", "axle", "bolt circle", "panel" ...
    qualifier  a word in front of that noun: "cross" hole, "shaft" hole, "body" diameter, "flange" thickness
    count   "two 28 mm holes": 2
    chain   (chain number, place in it) for sizes joined by x or by: "100 by 50", "120 x 70 x 4"
    before, after  the few words on either side, for a part's own cue words ("up the wall", "down to")
    start, end  where it is in the normalised text (`Scan.text`)
    """
    mm: float
    text: str
    unit: str | None
    cue: str | None = None
    noun: str | None = None
    qualifier: str | None = None
    count: int | None = None
    chain: tuple[int, int] | None = None
    before: str = ""
    after: str = ""
    start: int = 0
    end: int = 0
    used: str = ""      # set by whoever places the size: the name of the parameter it went to

    def shown(self) -> str:
        return self.text


@dataclass
class Count:
    """"eight holes", "20 teeth", "three spokes": how many of a thing, not a size."""
    n: int
    noun: str
    start: int = 0
    end: int = 0


@dataclass
class Scan:
    text: str                                   # the normalised sentence the positions refer to
    sizes: list[Size] = field(default_factory=list)
    counts: list[Count] = field(default_factory=list)
    threads: list[tuple[str, int, int]] = field(default_factory=list)   # ("m8", start, end), ("1/4-20", ...)
    unit_note: str = ""                         # said when a unit was supplied to bare numbers

    def count_of(self, pattern: str) -> int | None:
        return next((c.n for c in self.counts if re.fullmatch(pattern, c.noun)), None)


# ----------------------------------------------------------------------------------------------- vocabulary
_SMALL = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
          "eleven": 11, "twelve": 12}
_PART = {"half": 2, "halve": 2, "third": 3, "quarter": 4, "fifth": 5, "eighth": 8, "sixteenth": 16, "thirty-second": 32}
_UNIT_WORD = r"(?:inch(?:es)?|foot|feet|ft|met(?:er|re)s?|centimet(?:er|re)s?|millimet(?:er|re)s?|cm|mm)"
_UNITS = (r"(mm\b|millimet(?:er|re)s?\b|cm\b|centimet(?:er|re)s?\b|met(?:er|re)s?\b|inch(?:es)?\b|in\.(?=\s|$)|"
          r"in\b(?!\s+(?:a|an|the|each|every|both|all|one|from|at|to|my|your|that|mm|cm|inch(?:es)?|diameter|length|width|height|total|"
          r"front|back|it|its|between|place|line|pla|petg|abs|steel|brass|alumin\w+|nylon|wood|plastic|metal|white|black|red|blue)\b)|"
          r"\"|''|ft\b|foot\b|feet\b|m\b(?!\d))")
_SCALE = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "inch": 25.4, "foot": 304.8}
# what a number can be followed by when it is not a length at all
_NOT_LENGTH = (r"\s*(?:%|percent\b|°|deg(?:rees?)?\b|kg\b|kilos?\b|g\b|grams?\b|n\b|newtons?\b|lbs?\b|pounds?\b|oz\b|ounces?\b|rpm\b|"
               r"volts?\b|v\b|amps?\b|watts?\b|w\b|hz\b|(?:st|nd|rd|th)\b|d\b|:\s*\d|x\s+(?:bigger|larger|smaller|wider|longer|thicker)|"
               r"times\b|part\b|piece\b|way\b|cubic\b|sided\b|point\b|hours?\b|minutes?\b|years?\b|days?\b|cups?\b|litres?\b|liters?\b|ml\b)")
_NOT_LENGTH_BEFORE = (r"(?:\b(?:nema|module|mod|size|gt|ratio|factor|number|no\.?|type|grade|class|model|step|htd|"
                      r"arduino|pi|raspberry|uno|iso|din|ansi|awg|gauge)\s*[-=:]?\s*|\b[xyz]\s*[=:]\s*|#\s*)$")
_BEARINGS = r"(?:6[0-3]\d\d|6[0-9]{2}|62[0-9]|68\d|69\d|608|625|626)"

# words straight after a number: what kind of size it is
_POST_CUE = (
    ("flats", r"(?:across|over)(?: the)? flats|a/?f\b"),
    ("outer", r"(?:outside|outer|external|major)(?: dia(?:meter)?)?\b|o\.?d\.?\b"),
    ("inner", r"(?:inside|inner|internal|minor)(?: dia(?:meter)?)?\b|i\.?d\.?\b"),
    ("diameter", r"(?:in )?dia(?:meter|m)?\b\.?|round\b(?! (?:hole|bore|edges?|corners?|ends?|tips?|head|over|on)\b)"),
    ("radius", r"(?:in )?rad(?:ius)?\b"),
    ("length", r"long\b|(?:in |of )?length\b|end[ -]to[ -]end\b|lengthwise\b|overall(?: length)?\b|oal\b|worth\b"),
    ("thickness", r"thick(?:ness)?\b|thk\b"),
    ("height", r"tall\b|high\b|(?:in )?height\b"),
    ("depth", r"deep\b|(?:in )?depth\b|front[ -]to[ -]back\b"),
    ("side", r"square\b|sq\b|(?:on|per|to) (?:a|each|every|one) side\b|a side\b|each side\b|each way\b"),
    ("pitch", r"(?:thread |belt |tooth )pitch\b|pitch\b(?= (?:belt|thread|timing))"),
    ("spacing", r"apart\b|(?:on|between|at) cent(?:er|re)s?\b|cent(?:er|re)s\b|cent(?:er|re)[ -]to[ -]cent(?:er|re)\b|c(?:[-/]| to )c\b|spacing\b|"
                r"between (?:the |its |both |two )?(?:screws?|holes?|bolts?|fixings?|slots?|studs?)\b|(?:hole |bolt |screw )?pitch\b"),
    ("inset", r"in from\b|from (?:the |each |either |both |one |every |an? )?(?:edges?|ends?|sides?|corners?|tip|top|bottom)\b|inset\b|"
              r"(?:away |back |up |down |along )from\b"),
    ("gap", r"(?:clear )?between (?:the |its |both |two |my )?(?:cheeks?|arms?|ears?|legs?|sides?|boards?|plates?|walls?|jaws?|prongs?|forks?|"
            r"flanges?|uprights?|tines?)\b|clear(?:ance)?\b|opening\b|gap\b"),
    ("width", r"wide\b|(?:in )?width\b|side[ -]to[ -]side\b"),
    ("across", r"across\b"),
    ("wall", r"walls?\b"),
)
# words straight before a number
_PRE_CUE = (
    ("flats", r"across(?: the)? flats|a/?f"),
    ("outer", r"(?:outside|outer|external|major)(?: dia(?:meter)?)?|o\.?d\.?"),
    ("inner", r"(?:inside|inner|internal|minor)(?: dia(?:meter)?)?|i\.?d\.?"),
    ("diameter", r"dia(?:meter|m)?\.?|ø"),
    ("radius", r"rad(?:ius)?"),
    ("length", r"(?:overall |total )?length|overall|long|cut(?: down)?|oal"),
    ("thickness", r"thick(?:ness)?|thk"),
    ("height", r"height|tall|high"),
    ("depth", r"depth|deep"),
    ("width", r"width|wide"),
    ("side", r"sides?|square"),
    ("pitch", r"(?:thread |belt |tooth )pitch"),
    ("spacing", r"spacing|cent(?:er|re)s|apart|(?:hole |bolt |screw )pitch"),
    ("inset", r"inset|edge distance|margin"),
    ("gap", r"gap|opening|clearance"),
    ("wall", r"walls?"),
)
# nouns a size can belong to (the things parts are made of and fit on). Object names are added by the caller.
NOUNS = ("hole", "bore", "slot", "pocket", "recess", "socket", "leg", "arm", "cheek", "ear", "flange", "lip", "rim", "collar", "head",
         "body", "shank", "stem", "step", "shoulder", "neck", "journal", "flat", "groove", "wall", "floor", "lid", "base",
         "bolt circle", "pitch circle", "pcd", "pattern", "thread", "chamfer", "fillet", "tip", "end", "hub", "web", "tooth", "band",
         "bolt", "screw", "nut", "rod", "bar", "shaft", "axle", "pin", "pipe", "tube", "tubing", "hose", "conduit", "cable", "wire", "cord",
         "string", "rope", "line", "belt", "door", "board", "rail", "bearing", "stud", "nail", "dowel", "post", "pole", "spindle",
         "drawer", "shelf", "plank", "bit", "drill", "magnet", "bottle", "jar", "fan", "motor", "table", "desk", "glass")
_QUALIFIERS = ("clearance", "through", "thru", "blind", "bolt", "mounting", "fixing", "shaft", "axle", "cross", "transverse", "centre",
               "center", "central", "middle", "pivot", "screw", "pilot", "drilled", "tapped", "threaded", "plain", "dead", "body",
               "main", "flange", "lip", "head", "hub", "inside", "outside", "inner", "outer", "overall", "square", "round", "hex",
               "d", "copper", "steel", "brass", "nylon", "plastic", "wooden", "rubber", "closet", "curtain", "flat", "coarse", "fine",
               "timing", "v", "little", "small", "big", "large", "tiny")
_COUNT_NOUNS = (r"holes|screws|bolts|slots|teeth|tooth|knuckles|grooves|bosses|ribs|vents|spokes|pieces|parts|lobes|"
                r"steps|rails|rollers|plates|wheels|legs|arms|ears|sides|ends|corners|rows|columns|bits|pins|"
                r"pulleys|gears|flats|tabs|feet|prongs|fingers|leaves|leafs|balls|blades|magnets|sections|notches|points|"
                r"studs|nuts|washers|springs|hooks|lugs|fins|tines|pegs|keys|wires|cables|ear\b|knuckle\b|spoke\b|lobe\b")
_ONE_NOUNS = (r"holes?|screws?|bolts?|slots?|knuckles?|grooves?|boss(?:es)?|ribs?|vents?|spokes?|lobes?|steps?|legs?|arms?|ears?|"
              r"sides?|ends?|corners?|rows?|pins?|flats?|tabs?|prongs?|lugs?")


def _plural(word: str) -> str:
    return rf"{re.escape(word)}(?:e?s)?"


# ----------------------------------------------------------------------------------------------- normalising
def _num(x: float) -> str:
    return f"{x:.6f}".rstrip("0").rstrip(".")


def normalise(text: str) -> str:
    """The sentence in lower case with every spoken or fractional amount in figures: "half an inch" → "0.5 inch",
    "2 and a half inches" → "2.5 inches", "1 1/2" → "1.5", "a foot" → "1 foot", "two 28 mm holes" → "2 28 mm holes".
    Thread names ("1/4-20", "M8x1.25") are left as typed."""
    t = " " + text.lower() + " "
    for a, b in (("×", "x"), ("–", "-"), ("—", ", "), ("”", '"'), ("“", '"'), ("″", '"'), ("’", "'"), ("‘", "'"), ("′", "'"),
                 ("½", " 1/2"), ("¼", " 1/4"), ("¾", " 3/4"), ("⅛", " 1/8"), ("⅜", " 3/8"), ("⅝", " 5/8"), ("⌀", "ø")):
        t = t.replace(a, b)
    t = re.sub(r"(\d),(\d)(?!\d{2}\b)", r"\1.\2", t)             # 22,5 mm
    t = re.sub(r"(?<![\w.])\.(\d)", r"0.\1", t)                    # .020 inch
    t = re.sub(r"(\d)\s*-\s*(?=(?:inch|foot|mm|cm)\b)", r"\1 ", t)  # "a 1-foot plate", "0.25-inch"
    small = "|".join(_SMALL)
    t = re.sub(rf"\b({small})\b(?=[\s-]+(?:\d|and a |{_UNIT_WORD}\b|[a-z]+\b))", lambda m: str(_SMALL[m[1]]), t)
    part = "|".join(_PART)
    # "an inch and a half", "a foot and a quarter", "2 and a half inches", "inch and a half"
    t = re.sub(rf"\b(?:(\d+(?:\.\d+)?)|an?|one)?\s*({_UNIT_WORD})\s+and\s+(?:a|an|one)\s+({part})\b",
               lambda m: f" {_num(float(m[1] or 1) + 1 / _PART[m[3]])} {m[2]}", t)
    t = re.sub(rf"\b(\d+)\s+and\s+(?:a|an|one)\s+({part})\b", lambda m: _num(float(m[1]) + 1 / _PART[m[2]]), t)
    t = re.sub(rf"\b(\d+)\s+and\s+(\d+)\s+({part})s\b", lambda m: _num(float(m[1]) + float(m[2]) / _PART[m[3]]), t)
    # "three quarters of an inch", "half an inch", "a quarter inch", "half a metre", "about a sixteenth thick"
    after = rf"(?:\s+of)?(?:\s+an?)?\s+(?:of\s+an?\s+)?(?={_UNIT_WORD}\b)"
    t = re.sub(rf"\b(\d+)\s+({part})s?{after}", lambda m: _num(float(m[1]) / _PART[m[2]]) + " ", t)
    t = re.sub(rf"\b(?:an?\s+|one\s+)?({part}){after}", lambda m: _num(1 / _PART[m[1]]) + " ", t)
    t = re.sub(r"\b(?:an?|one)\s+(eighth|sixteenth|thirty-second|quarter)\s+(?=thick|wide|long|high|tall|deep)",
               lambda m: _num(1 / _PART[m[1]]) + " inch ", t)
    # "an inch", "a foot", "one metre"; a bare "inch wide"
    t = re.sub(rf"\b(?:an?|one)\s+({_UNIT_WORD})\b(?!\s+(?:and|or)\s+a\b)", r"1 \1", t)
    t = re.sub(r"(?<![\d.] )(?<![\d.])(?<!an )(?<!a )(?<!per )(?<!the )\binch (?=wide|thick|long|high|tall|deep|square|across)", "1 inch ", t)
    # mixed numbers and fractions: "1 1/2", "1-1/2", "3/4"; not the thread "1/4-20" or a ratio "1/2 scale"
    thread = r"(?!\s*-\s*\d{1,2}(?!\s*/|\d|\.\d|\s*(?:mm|cm|inch|in\b|\")))"
    t = re.sub(rf"(?<![\w./#-])(\d+)[\s-]+(\d+)\s*/\s*([1-9]\d*)(?![\d/]){thread}",
               lambda m: _num(float(m[1]) + float(m[2]) / float(m[3])) if float(m[2]) < float(m[3]) else m[0], t)
    t = re.sub(rf"(?<![\w./#-])(\d+)\s*/\s*([1-9]\d*)(?![\d/]){thread}(?!\s*(?:scale|ratio|of the|as\b))",
               lambda m: _num(float(m[1]) / float(m[2])), t)
    return t


def _unit_name(u: str) -> str:
    u = u.strip().rstrip(".")
    if u.startswith("mm") or u.startswith("milli"):
        return "mm"
    if u.startswith("cm") or u.startswith("centi"):
        return "cm"
    if u in ('"', "''") or u.startswith("in"):
        return "inch"
    if u in ("ft", "foot", "feet"):
        return "foot"
    return "m"


# ----------------------------------------------------------------------------------------------- the scan
def scan(text: str, nouns: tuple[str, ...] = ()) -> Scan:
    """Read every size, count and thread name in `text`. `nouns` are extra names a size may belong to (a caller's
    part names: "panel", "cube", "dowel pin"), on top of the general ones in NOUNS."""
    original_fraction = bool(re.search(r"(?<![\w./#-])\d+\s*/\s*[1-9]", text))
    t = normalise(text)
    out = Scan(t)
    taken: list[tuple[int, int]] = []

    def free(a: int, b: int) -> bool:
        return not any(x < b and a < y for x, y in taken)

    noun_words = tuple(dict.fromkeys(NOUNS + tuple(nouns)))
    noun_rx = "|".join(_plural(w).replace(r"\ ", r"[ -]") for w in sorted(noun_words, key=len, reverse=True))
    qual_rx = "|".join(map(re.escape, _QUALIFIERS))
    # thread names first, so their figures are never sizes: "M8", "M2.5", "M6x40" (the 40 is a length), "M12 x 1.25",
    # "1/4-20", "#8-32", "3/8-16 UNC"
    for m in re.finditer(r"(?<![\w.])m\s?(\d{1,2}(?:\.\d+)?)(?:\s*x\s*(\d+(?:\.\d+)?))?(?![\w.]|\s*(?:mm|cm|inch|in\b|\"|met))", t):
        pitch = m[2] and float(m[2]) <= 3 and float(m[2]) < float(m[1])
        end = m.end() if pitch else m.end(1)
        out.threads.append(("m" + m[1] + (f"x{m[2]}" if pitch else ""), m.start(), end))
        taken.append((m.start(), end))
    for m in re.finditer(r"(?<![\w./])(#\d{1,2}|\d+/\d+|\d+(?:\.\d+)?)\s*-\s*(\d{1,2})(?:\s*un[cf]\b)?(?![\d/.]|\s*(?:mm|cm|inch|in\b|\"))", t):
        if free(m.start(), m.end()) and int(m[2]) in (80, 72, 64, 56, 48, 44, 40, 36, 32, 28, 24, 20, 18, 16, 14, 13, 12, 11, 10, 9, 8) \
                and (m[1][0] == "#" or "/" in m[1] or "." in m[1]):
            out.threads.append((f"{m[1]}-{m[2]}", m.start(), m.end()))
            taken.append((m.start(), m.end()))
    # bearing and alloy codes, belt names
    for m in re.finditer(rf"\b{_BEARINGS}(?:zz|rs|2rs)?\b(?=\s+(?:ball\s+|skate\s+)?bearing)|\bbearing\s+{_BEARINGS}\b|"
                         r"\b(?:6061|6063|7075|5052|2024|304|316|4140|1018)\b(?=\s*-?\s*(?:t\d|alumin|stainless|steel|alloy))|"
                         r"\b(?:8020|2020|2040|3030|4040)\b(?=\s+(?:extrusion|profile|rail))|\b(?:gt2|2gt|gt3)\b|\bhtd\s*\d+m\b|"
                         r"\b[35]m\b(?=\s+(?:belt|pulley|pitch|profile|htd))|\b\dd\b", t):
        if free(m.start(), m.end()):
            taken.append((m.start(), m.end()))

    raw = []
    for m in re.finditer(rf"(?<![a-wyz\d./#])(ø\s*)?(\d+(?:\.\d+)?)(?![\d/])(?:\s*{_UNITS})?", t):
        a, b = m.start(), m.end()
        if not free(a, b):
            continue
        before, after = t[:a], t[b:]
        if not m[3] and re.match(_NOT_LENGTH, after):
            continue
        if re.search(_NOT_LENGTH_BEFORE, before) and not m[3]:
            continue
        if not m[3] and re.match(r"[a-wyz]", after):          # "3d", "2x4"-like words, "5v"
            continue
        raw.append((m, a, b))
    # counts: a bare whole number in front of things ("6 holes", "20 tooth", "2 28 mm holes", "4 bolt holes")
    sizes_at = []
    for i, (m, a, b) in enumerate(raw):
        after = t[b:]
        is_count = None
        if not m[3] and not m[1] and "." not in m[2]:
            c = re.match(rf"[\s-]*(?:x\s+)?(?:(?:[a-z]+[\s-]+){{0,2}}?)({_COUNT_NOUNS})\b", after)
            direct = re.match(rf"[\s-]*(?:(?:{qual_rx}|equal|identical|parallel|evenly spaced|more|extra|nested|little|small|big|"
                              rf"number)[\s-]+){{0,2}}({_COUNT_NOUNS})\b", after)
            nxt = raw[i + 1] if i + 1 < len(raw) else None
            before_size = nxt and re.fullmatch(r"\s*(?:x\s*)?(?:off\s+)?", t[b:nxt[1]]) and (nxt[0][3] or nxt[0][1]) \
                and re.match(rf"[\s-]*(?:(?:dia(?:meter)?|wide|long|deep|{qual_rx})[\s-]+){{0,3}}({_COUNT_NOUNS})\b", t[nxt[2]:])
            if direct and not re.search(rf"(?:{'|'.join(c for _, c in _PRE_CUE)})\s*{_PRE_FILL}$", t[:a]):
                is_count = direct[1]
            elif before_size:
                is_count = "+" + before_size[1]
            elif c and int(m[2]) <= 12 and not re.match(r"\s*(?:x|by)\s*\d", after) \
                    and not re.search(r"(?:\d\s*(?:x|by)\s*|(?:dia(?:meter)?|length|width|height|thickness|bore|od|id)\s*)$", t[:a]) \
                    and not re.match(rf"[\s-]*(?:{'|'.join(c for _, c in _POST_CUE)})", after):
                is_count = c[1]
        if is_count:
            noun = _singular(is_count.lstrip("+"))
            out.counts.append(Count(int(m[2]), noun, a, b))
            sizes_at.append(None)
            continue
        if not m[3] and not m[1] and re.match(r"[\s-]*(?:t\b|tooth\b|teeth\b)", after):
            out.counts.append(Count(int(float(m[2])), "tooth", a, b))
            sizes_at.append(None)
            continue
        unit = _unit_name(m[3]) if m[3] else None
        if not unit and not m[1]:
            # a bare number is a size only when what stands by it says so: a size word, a part noun, x or by, the end
            follows = re.match(r"[\s-]*([a-z]+)?", after)[1]
            led = re.search(rf"(?:{'|'.join(c for _, c in _PRE_CUE)}|{noun_rx})\s*{_PRE_FILL}$|\d\s*(?:x|by|and|,)\s*$|\bm\d+(?:\.\d+)?\s*(?:x|by)\s*$", t[:a])
            known = follows and (re.match(rf"[\s-]*(?:{'|'.join(c for _, c in _POST_CUE)}|(?:(?:{qual_rx})[\s-]+){{0,2}}(?:{noun_rx})\b|x\b|by\b|and\b|or\b|mm|all\b|in\b)", after))
            if follows and not known and not led:
                sizes_at.append(None)
                continue
            if not follows and not led and not re.match(r"\s*(?:x|by)?\s*\d", after) and not re.match(r"\s*[,.;)]|\s*$", after):
                sizes_at.append(None)
                continue
        sizes_at.append(Size(float(m[2]) * _SCALE[unit or "mm"], m[0].strip(), unit, start=a, end=b))
    for w, n in (("both", 2), ("pair of", 2), ("couple of", 2), ("a single", 1), ("single", 1), ("one", 1), ("an?", 1)):
        for m in re.finditer(rf"\b{w}\s+(?:(?:{qual_rx}|little|small|big)\s+){{0,2}}({_ONE_NOUNS})\b", t):
            noun = _singular(m[1])
            if not any(c.start <= m.start() < c.end + 12 and c.noun == noun for c in out.counts) and w not in ("an?",):
                out.counts.append(Count(n, noun, m.start(), m.end()))
    sizes = [s for s in sizes_at if s]

    # chains: "100 by 50", "120 x 70 x 4 mm", "8cm long by 5cm wide by 3cm high"
    chain_no = 0
    for i, s in enumerate(sizes):
        if i and re.fullmatch(r"\s*(?:[a-z]+\s+){0,2}?(?:x|by)\s*(?:ø\s*)?", t[sizes[i - 1].end:s.start]) \
                and not re.search(r"\b(?:and|with|for|then|to)\b", t[sizes[i - 1].end:s.start]):
            prev = sizes[i - 1]
            if prev.chain is None:
                chain_no += 1
                prev.chain = (chain_no, 0)
            s.chain = (prev.chain[0], prev.chain[1] + 1)

    # units for bare numbers: the unit of the same chain, a unit declared for everything ("all in mm", "in inches"),
    # the one unit the sentence uses at all (when the number has a size word or sits in a chain), inches for a fraction
    declared = re.search(r"\b(?:all|everything|dimensions|sizes|measurements)\s+(?:are\s+|is\s+)?(?:in\s+)?(mm|millimet\w+|cm|centimet\w+|inch(?:es)?|metric)\b|"
                         r"\bin (mm|millimet(?:er|re)s|cm|centimet(?:er|re)s|inches)\b(?!\s*(?:thick|wide|long))|\((mm|cm|in|inch(?:es)?)\)", t)
    declared_unit = None
    if declared:
        word = next(g for g in declared.groups() if g)
        declared_unit = "mm" if word == "metric" else _unit_name(word)
    for s in sizes:
        if s.unit is None and s.chain:
            mates = [x for x in sizes if x.chain and x.chain[0] == s.chain[0] and x.unit]
            if mates:
                later = [x for x in mates if x.start > s.start]      # "50 x 60 mm x 1/4 inch": the unit that follows
                s.unit = later[0].unit if later else mates[-1].unit
                s.mm = s.mm * _SCALE[s.unit]
                s.text = f"{s.text} {s.unit}"
    kinds = {s.unit for s in sizes if s.unit}
    for i, s in enumerate(sizes):
        _label(t, sizes, i, noun_rx, qual_rx)
    _settle(sizes)
    for i, s in enumerate(sizes):
        # "M6 by 40", "M8 x 40": the figure after a thread name is the length
        if any(re.fullmatch(r"\s*(?:x|by)\s*", t[e:s.start]) for _, _, e in out.threads):
            s.cue, s.noun, s.qualifier = s.cue or "length", None, None
        # "legs 75 and 40 mm": a list shares its unit, and its words when the later figure has none of its own
        if i and re.fullmatch(r"\s*(?:,|and|,\s*and|&|or)\s*", t[sizes[i - 1].end:s.start]):
            prev = sizes[i - 1]
            if prev.unit is None and s.unit:
                prev.unit, prev.mm, prev.text = s.unit, prev.mm * _SCALE[s.unit], f"{prev.text} {s.unit}"
            if not s.cue and not s.noun and prev.noun and not prev.cue:
                s.noun, s.qualifier = prev.noun, prev.qualifier
    for s in sizes:
        if s.unit is not None:
            continue
        unit = None
        if declared_unit:
            unit = declared_unit
        elif len(kinds) == 1 and kinds != {"mm"} and (s.cue or s.chain or s.noun) and "." not in s.text[:1]:
            unit = next(iter(kinds))
            out.unit_note = f"Read the sizes with no unit in {'inches' if unit == 'inch' else unit}, like the others."
        elif not kinds and original_fraction and re.search(r"(?<![\w./#-])\d+\s*/\s*[1-9]", text) and "." in f"{s.mm}" \
                and abs(s.mm - round(s.mm)) > 1e-9:
            unit = "inch"
        elif not kinds and original_fraction and not declared_unit:
            unit = "inch"     # "5/16 bore, 1/2 OD, 3 long": a fraction with no unit anywhere means inches for all of them
        if unit and unit != "mm":
            s.unit, s.mm, s.text = unit, s.mm * _SCALE[unit], f"{s.text} {unit}"
        elif unit:
            s.unit = "mm"
    for s in sizes:                      # "100 by 50 mm panel": the noun is the whole chain's
        if s.chain and not s.noun:
            mate = next((x for x in sizes if x.chain and x.chain[0] == s.chain[0] and x.noun and not x.cue), None)
            if mate and not s.cue:
                s.noun, s.qualifier = mate.noun, mate.qualifier
    for s in sizes:
        s.before = t[max(0, s.start - 60):s.start]
        s.after = t[s.end:s.end + 60]
    # the count in front of a size belongs to it: "2 28 mm holes"
    for c in out.counts:
        nxt = next((s for s in sizes if s.start >= c.end and re.fullmatch(r"\s*(?:x\s*)?(?:off\s+)?", t[c.end:s.start])), None)
        if nxt is not None and nxt.count is None:
            nxt.count = c.n
    out.sizes = sizes
    return out


_STOP = (r"(?:and|or|with|for|to|the|a|an|in|on|of|at|by|x|from|that|which|is|are|it|its|then|plus|but|so|if|as|per|each|every|all|"
         r"up|down|under|over|into|onto|through|thru|off|out|i|we|you|my|our|your|this|these|those|no|not|only|just|please|pls|"
         r"thanks|going|counting|measured|when|where|while|would|should|could|can|will|does|do|has|have|had|was|were|be|been|"
         r"long|wide|thick|tall|high|deep|across|square|round|outside|inside|apart|overall|diameter|dia|between|behind|worth|"
         r"inner|outer|more|less|than|about|max|min|total|clear|both|either|one|two|another|other|me|us|them|there|here|now)")
_PRE_FILL = r"(?:(?:of|is|are|was|be|=|:|to|about|approx(?:imately)?\.?|roughly|around|maybe|say|only|just|a|an|should be|measures?|measuring|exactly|nearly|almost|~)\s*)*"


def _label(t: str, sizes: list[Size], i: int, noun_rx: str, qual_rx: str) -> None:
    """What the words on either side of size i say: stored as candidates, settled by `_settle`."""
    s = sizes[i]
    nxt = sizes[i + 1].start if i + 1 < len(sizes) else len(t)
    prv = sizes[i - 1].end if i else 0
    after, before = t[s.end:nxt], t[prv:s.start]
    post = {"cue": None, "noun": None, "qual": None, "cue_span": None, "noun_span": None}
    pos = re.match(r"[\s-]*(?:of\s+)?", after).end()
    for cue, rx in _POST_CUE:
        c = re.match(rf"(?:{rx})", after[pos:])
        if c:
            post["cue"], post["cue_span"] = cue, (s.end + pos, s.end + pos + c.end())
            pos += c.end()
            break
    if post["cue"] not in ("inset", "gap", "spacing"):
        n = re.match(rf"[\s-]*(?:of\s+)?((?:(?:{qual_rx})[\s-]+){{0,3}})((?!{_STOP}\b)[a-z]+[\s-]+)?({noun_rx})\b", after[pos:])
        if n and not (n[2] and post["cue"]):
            post["noun"], post["qual"] = _singular(n[3]), ((n[1].split() or [None])[0] or (n[2] or "").strip() or None)
            post["noun_span"] = (s.end + pos + n.start(3), s.end + pos + n.end())
    pre = {"cue": None, "noun": None, "qual": None, "cue_span": None, "noun_span": None}
    stem = re.search(rf"(?:^|[\s(]){_PRE_FILL}$", before)
    head = before[:stem.start() + 1] if stem else before
    for cue, rx in _PRE_CUE:
        c = re.search(rf"(?:^|[\s,(])((?:({noun_rx}|{qual_rx})\s+)?(?:{rx}))\s*$", head)
        if c:
            pre["cue"], pre["cue_span"] = cue, (prv + c.start(1), prv + c.end(1))
            if c[2]:
                if re.fullmatch(noun_rx, c[2]):
                    pre["noun"] = _singular(c[2])
                pre["qual"] = c[2]
            break
    if not pre["cue"]:
        c = re.search(rf"(?:^|[\s,(])((?:(?:{qual_rx})\s+)?({noun_rx}))\s*$", head) or \
            re.search(rf"(?:^|[\s,(])(({noun_rx})\s+(?:in|through|of|on)\s+(?:the|a|an|my)\s+(?:[a-z]+\s+){{1,3}})$", head)
        if c:
            pre["noun"], pre["noun_span"] = _singular(c[2]), (prv + c.start(1), prv + c.end(1))
            q = c[1].split()
            if len(q) > 1 and re.fullmatch(qual_rx, q[0]):
                pre["qual"] = q[0]
    s._post, s._pre = post, pre     # type: ignore[attr-defined]


def _singular(word: str) -> str:
    word = word.replace("-", " ")
    if word in ("teeth",):
        return "tooth"
    if word == "feet":
        return "foot"
    if word in ("leaves", "leafs"):
        return "leaf"
    if word == "bosses":
        return "boss"
    if word.endswith("ches") or word.endswith("shes") or word.endswith("sses") or word.endswith("xes"):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def _hit(a: tuple | None, b: tuple | None) -> bool:
    return bool(a and b and a[0] < b[1] and b[0] < a[1])


def _settle(sizes: list[Size]) -> None:
    """A word between two numbers can describe only one of them ("outside 10mm inside 4mm", "16mm od 12mm id",
    "15mm long overall lip 18mm across"). A kind-of-size word goes to the number before it, unless that number has
    one in front already; a noun goes to the number before it unless that number already has its kind-of-size word."""
    for i in range(len(sizes) - 1):
        a, b = sizes[i]._post, sizes[i + 1]._pre          # type: ignore[attr-defined]
        b_span = b["cue_span"] or b["noun_span"]
        if _hit(a["noun_span"], b_span):
            if a["cue"]:
                a["noun"] = a["qual"] = a["noun_span"] = None
            else:
                b["cue"] = b["noun"] = b["qual"] = b["cue_span"] = b["noun_span"] = None
        if _hit(a["cue_span"], b_span):
            if sizes[i]._pre["cue"]:                      # type: ignore[attr-defined]
                a["cue"] = a["cue_span"] = None
                a["noun"] = a["qual"] = a["noun_span"] = None
            else:
                b["cue"] = b["noun"] = b["qual"] = b["cue_span"] = b["noun_span"] = None
    for s in sizes:
        post, pre = s._post, s._pre                       # type: ignore[attr-defined]
        s.cue = post["cue"] or pre["cue"]
        s.noun = post["noun"] or pre["noun"]
        s.qualifier = post["qual"] if post["noun"] else pre["qual"] if (pre["noun"] or pre["cue"]) else post["qual"]
        if post["cue"] and pre["cue"] in ("outer", "inner") and post["cue"] in ("diameter", "width", "across"):
            s.cue = pre["cue"]          # "outside 10 mm diameter"
        del s._post, s._pre             # type: ignore[attr-defined]


def read_sizes(text: str, nouns: tuple[str, ...] = ("panel", "plate", "cube", "block", "disc", "strip")) -> list[Size]:
    """Every length stated in `text`, in the order written. See `Size` for the fields and the module text for examples.
    Counts ("6 holes"), thread names ("M8"), angles, loads, percentages and part numbers are not sizes and are left out."""
    return scan(text, nouns).sizes
