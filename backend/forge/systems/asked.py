"""What was asked, next to what FORGE measured: every number of a request, one row each.

A model's design can pass every check and still not be what was asked for: the checks know whether a machine fits
together, not whether the gap should have been 35 mm. This module reads the numbers out of the request and looks each
one up on the machine FORGE built. It is ordinary code, no model, and it changes nothing: not the design, not the checks.

Each row ends in one of three words:
  "matches"       the number belongs to one definite thing, and that thing measures the same
  "differs"       the number belongs to one definite thing, and that thing measures something else
  "not compared"  anything else, with the reason

The rule that shapes the code: a wrong "matches" is worse than "not compared", and so is a wrong "differs". So a number is
compared only when the words around it name a part (or a load) of this machine, and where two readings of the words
give two answers, there is no answer. `compare()` is the whole interface; `asked_view()` is the worker job.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable

import cadquery as cq
import numpy as np

from .. import engine
from .frames import inverse, location
from .library import LIBRARY

MATCH, DIFFER, SKIP = "matches", "differs", "not compared"
MEASURED, COUNTED, SET, USED = "measured on the solid", "counted", "the part's own dimension", "what the checks used"
MAX_ROWS = 40
log = logging.getLogger("forge.api")

# ------------------------------------------------------------------------------------------ words
NUMBER_WORDS = {w: i for i, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), start=1)}
ARTICLES = {"a", "an", "the", "this", "that", "these", "those", "its", "their", "my", "your", "our", "another", "other", "both"}
ABOUT = {"about", "around", "roughly", "approximately", "approx", "circa", "nearly", "almost", "some", "~", "≈"}
# words that make a number a limit, not a size
LIMIT = {"least", "most", "maximum", "max", "minimum", "min", "under", "over", "below", "than", "within", "exceed", "exceeding", "between",
         "from", "beyond", "only", "limit", "range", "<", ">", "≤", "≥", "until"}
COMPARED = {"more", "less", "so", "under", "over", "above", "below", "up", "beyond"}        # "or more"; and every "or …er"
NEGATION = {"not", "no", "without", "never", "instead", "rather", "except", "isn't", "don't", "doesn't", "shouldn't", "unlike", "nor", "avoid"}
COPULA = {"is", "are", "be", "being", "was", "measures", "measuring", "measure", "of", "each", "exactly", "just", "all", "has", "have", "having", "with",
          "a", "an", "the", "which", "that", "at", "overall", "total", ":", "=", "(", ",", "should", "must", "will", "can", "to"}
QUALIFIERS = {"long": "long", "length": "long", "wide": "wide", "width": "wide", "thick": "thick", "thickness": "thick", "tall": "tall",
              "high": "tall", "height": "tall", "diameter": "dia", "dia": "dia", "ø": "dia", "⌀": "dia", "across": "dia", "deep": "deep", "depth": "deep",
              "radius": "radius"}
# not part of a noun phrase: it ends where one of these stands
STOP = set("""in on onto into to from by for of at as with without and or but so if when while where which that who whose it they them he she
we i you is are was were be been being has have had do does did can could should must will would may might than then there here up down
out off over under above below between through across along around inside outside beside behind near next against per via using use uses
used so plus minus each every all any both either its their this these those the a an my your our his her apart together also not no nor
only just exactly very held sits sit stand stands hang hangs hold holds carry carries turn turns drive drives let lets leave leaves keep keeps
make makes need needs want wants please about roughly approximately approx facing flush centred centered spaced equal equally same
made driven cut bolt-on running set put connect connects deliver delivers reach reaches go goes run runs fit fits join joins
respectively overall total inner outer inside""".split())
ING_NOUNS = {"bearing", "bearings", "ring", "rings", "spring", "springs", "opening", "openings", "housing", "housings", "coupling", "couplings",
             "mounting", "fitting", "locating"}
ED_WORDS = {"toothed", "threaded", "slotted", "rounded", "flanged", "ribbed", "red", "bed", "curved", "bent", "fixed", "raised"}
# adjectives that say nothing about which of two parts is meant
PLAIN = set("""flat round solid small large big simple single plain square rectangular circular thin thick long short tall wide narrow strong light
new main metal steel aluminium aluminum plastic printed wooden pla petg abs machined identical matching similar separate parallel straight sturdy
spur ball stepper steppers dc electric driven driving mounting support supporting extra cylindrical l shaped""".split())
PLACES = {"on", "onto", "in", "into", "at", "under", "over", "above", "below", "to", "with", "behind", "beside", "against", "around", "through"}
# one family: words people use for the same kind of part. The first is the family's name.
FAMILIES = [
    ("plate", "deck", "panel", "board", "platform", "sheet", "slab"), ("standoff", "spacer", "post", "pillar", "column", "pillars"),
    ("disc", "disk", "turntable", "platter"), ("shaft", "axle", "rod", "spindle"), ("pin", "dowel"), ("arm", "lever", "bar", "beam", "link"),
    ("finger", "jaw"), ("foot", "leg"), ("block", "cube"), ("wheel", "tyre", "tire"), ("bracket", "angle"), ("gear", "cog"), ("pinion",),
    ("skid", "caster", "castor", "glide"), ("motor", "stepper"), ("bearing",), ("strip", "strap"), ("support", "upright"), ("crosspiece", "crossbar", "bridge"),
    ("collar",), ("hub",), ("tube", "sleeve", "bush", "bushing", "pipe"), ("insert",), ("knob",), ("body",), ("object", "item"), ("base",), ("cover", "lid"),
]
FAMILY = {w: f for f in FAMILIES for w in f}
# the whole machine, or a size that could be the machine's or its main part's
WHOLE = {"robot", "machine", "stand", "gripper", "gearbox", "reduction", "assembly", "frame", "vehicle", "rover", "system", "chassis", "fixture",
         "drive", "unit", "thing", "mechanism", "reducer", "gauge", "jig", "car", "cart"}
SCREWS = {"screw", "bolt"}
SIDES = {"left", "right", "front", "rear", "back", "upper", "lower", "top", "bottom", "a", "b", "c", "d", "one", "two", "first", "second", "near", "far", "outer", "inner"}
SAME_SIDE = {"top": "upper", "bottom": "lower", "rear": "back"}
IRREGULAR = {"feet": "foot", "axes": "axis", "bodies": "body", "discs": "disc", "disks": "disk", "bushes": "bush", "bushings": "bushing", "teeth": "tooth", "shelves": "shelf"}


def stem(word: str) -> str:
    w = word.lower()
    return IRREGULAR.get(w) or (w[:-1] if w.endswith("s") and not w.endswith("ss") and len(w) > 3 else w)


def plural(word: str) -> bool:
    return word in IRREGULAR or (word.endswith("s") and not word.endswith("ss"))


# ------------------------------------------------------------------------------------------ reading the request
@dataclass
class Tok:
    kind: str                       # "word" | "punct" | "count" | "len" | "dims" | "screw" | "hardware" | "ratio" | "mass" | "angle" | "torque" | "speed" | "module" | "teeth" | "other"
    text: str
    start: int
    end: int
    value: Any = None               # mm for lengths, kg, degrees, N·cm, m/s
    unit: str = ""
    hyphen: bool = False            # joined to the next word by a hyphen: "two-wheel"
    data: dict = field(default_factory=dict)


N = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|\d+(?:[.,]\d+)?"
UNIT = r"millimet(?:er|re)s?|centimet(?:er|re)s?|inch(?:es)?|mm|cm|in(?=\s*(?:long|wide|thick|tall|high|deep|apart|diameter|[x×.,;)]|$))|met(?:er|re)s?|m(?![a-z0-9/·*.])|\"|″"
END = r"(?![a-z0-9])"
SCALE = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}


def _unit(u: str) -> str:
    u = u.strip().lower()
    return "mm" if u in ("", "mm") or u.startswith("milli") else "cm" if u.startswith("c") else "in" if u.startswith(("in", '"', "″")) else "m"


def _num(s: str) -> float:
    return float(s.replace(",", "") if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", s) else s.replace(",", "."))


# tried in this order at each place; the first that fits takes the text
PATTERNS: list[tuple[str, re.Pattern]] = [(k, re.compile(p)) for k, p in (
    ("other", rf"\d+\s*/\s*\d+(?:\s*(?:{UNIT}))?{END}"),                                                    # 1/4 inch: not read
    ("other", rf"(?:{N})\s*(?:{UNIT})?\s*(?:±|\+/-|\+-)\s*(?:{N})\s*(?:{UNIT})?"),
    ("other", rf"(?:{N})\s*(?:m|cm|mm)\s*/\s*s\s*(?:²|\^\s*2|2|/\s*s)"),                                      # an acceleration
    ("other", rf"(?:{N})\s*(?:{UNIT})?\s*(?:-|–|to)\s*(?:{N})\s*(?:{UNIT}|kg|g|°){END}"),                   # a range
    ("ratio", rf"(?P<a>{N})\s*(?::|to)\s*(?P<b>1)(?![\d.:])"),
    ("hardware", r"(?:stepper\s?online\s+)?(?:nema\s*17\s+)?17hs19[- ]2004s1"),
    ("hardware", r"(?:stepper\s?online\s+)?nema\s*(?P<nema>\d+)"),
    ("hardware", r"(?P<brg>6\d{2,3})(?:\s*-?\s*(?:2rs|zz|rs|2z))?(?=\s*-?\s*(?:deep groove\s+)?(?:ball\s+)?bearing)"),
    ("screw", rf"m(?P<m>\d+(?:\.\d+)?)(?:\s*[x×]\s*(?P<l>\d+(?:\.\d+)?)(?:\s*mm)?)?{END}"),
    ("dims", rf"(?:{N})\s*(?:{UNIT})?\s*(?:[x×]|by)\s*(?:{N})(?:\s*(?:{UNIT})?\s*(?:[x×]|by)\s*(?:{N}))?\s*(?:{UNIT})?"),
    ("speed", rf"(?P<v>{N})\s*(?P<u>m|cm|mm)\s*/\s*s{END}"),
    ("torque", rf"(?P<v>{N})\s*(?P<u>n\s*[·*.⋅\-]?\s*(?:cm|mm|m)){END}"),
    ("mass", rf"(?P<v>{N})\s*(?P<u>kg|kilos?|kilograms?|g|grams?){END}"),
    ("angle", rf"(?P<v>{N})\s*(?:°|degrees?|deg){'(?![a-z0-9])'}"),
    ("module", rf"module(?:\s+of)?\s+(?P<v>{N})"),
    ("teeth", rf"(?P<v>{N})[\s-]*(?:teeth|tooth|toothed){END}"),
    ("len", rf"[ø⌀]\s*(?P<v>{N})\s*(?P<u>mm|cm)?"),
    ("dims", rf"(?P<sq>{N})[\s-]*(?:{UNIT})?[\s-]+square(?=\s+[a-z]|\s*[,.;)]|\s*$)(?!\s+(?:hole|cut|slot|pocket|opening|window))"),      # "a 100 mm square plate"
    ("len", rf"(?P<v>{N})(?:\s*|-)(?P<u>{UNIT})"),
    ("len", rf"(?P<v>{N})(?=\s*(?:long|wide|thick|tall|high)(?![a-z]))"),                                 # no unit given: millimetres
    ("count", r"(?P<v>\d{1,3})(?![\d.,]*\d)(?=[\s-]+[a-z])"),
    ("other", rf"(?:{N})[a-z°%/·]*"),
)]
WORD = re.compile(r"[a-z][a-z']*")
BARE = re.compile(rf"(?P<v>{N})(?=\s*(?:[,;)]|\.(?!\d)|$|and\s))")


def _size_named(out: list["Tok"]) -> bool:
    """"wheel diameter: 90", "thickness of 4": the number that follows is a size, in millimetres when no unit is given."""
    k = len(out) - 1
    while k >= 0 and k > len(out) - 3 and out[k].text in (":", "=", "of", "is"):
        k -= 1
    return k >= 0 and out[k].text in QUALIFIERS and out[k].text not in ("long", "wide", "thick", "tall", "high", "deep", "across")


def read(request: str) -> list[Tok]:
    """The request as words, marks and numbers with what they carry. Places are those of the given text."""
    low = "".join(c.lower() if len(c.lower()) == 1 else c for c in request).replace("\u00a0", " ").replace("\u202f", " ").replace("’", "'").replace("‑", "-")
    out: list[Tok] = []
    i = 0
    while i < len(low):
        c = low[i]
        if c.isspace():
            i += 1
            continue
        if c.isdigit() or c in "ø⌀" or (c in "mns1" and (i == 0 or not low[i - 1].isalnum())):
            hit = ("len", m) if c.isdigit() and _size_named(out) and (m := BARE.match(low, i)) else next(((k, m) for k, p in PATTERNS if (m := p.match(low, i)) and m.end() > i), None)
            if hit:
                kind, m = hit
                t = Tok(kind, request[i:m.end()].strip(), i, i + len(low[i:m.end()].rstrip()), data={k: v for k, v in m.groupdict().items() if v})
                if kind == "len":
                    t.unit = _unit(t.data.get("u", ""))
                    t.value = _num(t.data["v"]) * SCALE[t.unit]
                    t.data["round"] = low[i] in "ø⌀"
                elif kind == "dims" and t.data.get("sq"):
                    side = re.sub(r"[\s-]*square$", "", low[i:t.end])
                    _dims(t, f"{side} x {side}".replace("-", " "))
                elif kind == "dims":
                    _dims(t, low[i:t.end])
                elif kind == "count":
                    t.value = int(t.data["v"])
                elif kind == "ratio":
                    t.value = _num(t.data["a"])
                elif "v" in t.data:
                    t.value = _num(t.data["v"])
                t.hyphen = low[t.end:t.end + 1] == "-"
                out.append(t)
                i = t.end
                continue
        if m := WORD.match(low, i):
            w, j = m.group(), m.end()
            nxt = low[j:j + 1] == "-" and low[j + 1:j + 2].isalnum()
            if w in NUMBER_WORDS:
                out.append(Tok("count", request[i:j], i, j, value=NUMBER_WORDS[w], hyphen=nxt))
            else:
                out.append(Tok("word", w, i, j, hyphen=nxt))
            i = j
            continue
        if c != "-" or not (0 < i < len(low) - 1 and low[i - 1].isalnum() and low[i + 1].isalnum()):
            out.append(Tok("punct", c, i, i + 1))
        i += 1
    return out


def _dims(t: Tok, text: str) -> None:
    parts = [p for p in re.split(r"[x×]|(?<![a-z])by(?![a-z])", text) if p.strip()]
    nums, units = [], []
    for p in parts:
        m = re.match(rf"\s*({N})\s*(.*)$", p.strip())
        nums.append(_num(m.group(1)))
        units.append(m.group(2).strip())
    last = units[-1]
    t.data["stated_unit"] = any(units)
    t.data["bare_first"] = not units[0]
    t.value = [n * SCALE[_unit(u or last)] for n, u in zip(nums, units)]
    t.unit = _unit(last)


# ------------------------------------------------------------------------------------------ what a number is about
@dataclass
class Noun:
    """A noun phrase: "two solid end blocks" is head "block", words {"solid", "end"}, plural, count 2."""
    head: str
    words: list[str]
    many: bool
    count: int | None
    start: int
    end: int
    definite: bool = False


def _content(t: Tok) -> bool:
    if t.kind != "word" or t.text in STOP or t.text in QUALIFIERS or t.text in ABOUT:
        return False
    if t.text.endswith("ing") and t.text not in ING_NOUNS:
        return False
    return not (t.text.endswith("ed") and t.text not in ED_WORDS)


def _sentence(toks: list[Tok], i: int) -> tuple[int, int]:
    a = i
    while a > 0 and not (toks[a - 1].kind == "punct" and toks[a - 1].text in ".;!?"):
        a -= 1
    b = i
    while b < len(toks) and not (toks[b].kind == "punct" and toks[b].text in ".;!?"):
        b += 1
    return a, b


def _lead(toks: list[Tok], i: int) -> tuple[int | None, bool, int]:
    """Left of position i, over adjectives and sizes: (the count in front, is there an article, where the phrase starts)."""
    j = i - 1
    while j >= 0 and (_content(toks[j]) or toks[j].text in ABOUT or toks[j].kind in ("len", "dims") or toks[j].text in QUALIFIERS
                      or (toks[j].text == "," and j > 0 and toks[j - 1].kind in ("len", "dims", "word") and j + 1 < len(toks) and toks[j + 1].kind in ("len", "dims"))):
        if toks[j].text == "," and not (_lead_is_adjective(toks, j)):
            break
        if _content(toks[j]) and (stem(toks[j].text) in FAMILY or stem(toks[j].text) in WHOLE):
            break       # "a deck 4 mm thick, 100 mm wheels": the deck is another phrase
        j -= 1
    if j >= 0 and toks[j].kind == "count" and not toks[j].hyphen:
        return toks[j].value, False, j
    if j >= 0 and toks[j].text in ARTICLES:
        return (1 if toks[j].text in ("a", "an") else None), True, j
    return None, False, j + 1


def _lead_is_adjective(toks: list[Tok], j: int) -> bool:
    """A comma between two sizes in front of one noun: "a 60 mm wide, 4 mm thick plate"."""
    return j > 0 and (toks[j - 1].text in QUALIFIERS or toks[j - 1].kind in ("len", "dims"))


def _run(toks: list[Tok], i: int, over_sizes: bool = False) -> tuple[list[int], int]:
    """Content words from i on; with `over_sizes`, sizes and their adjectives are stepped over."""
    out = []
    while i < len(toks):
        t = toks[i]
        if _content(t):
            out.append(i)
        elif not (over_sizes and not out and (t.kind in ("len", "dims") or t.text in QUALIFIERS or (t.text in ("in", "x") and toks[i + 1:i + 2]
                  and toks[i + 1].text == "diameter"))) and not (over_sizes and (t.kind in ("len", "dims") or (t.text in QUALIFIERS and toks[i - 1].kind == "len"))):
            break
        i += 1
    return out, i


def _noun(toks: list[Tok], run: list[int], lead_from: int) -> Noun | None:
    if not run:
        return None
    last = toks[run[-1]]
    count, definite, start = _lead(toks, lead_from)
    words = [toks[k].text for k in range(max(start, 0), run[-1]) if _content(toks[k])]
    return Noun(stem(last.text), words, plural(last.text), count, toks[max(start, 0)].start, last.end, definite)


def after(toks: list[Tok], i: int) -> Noun | None:
    """The phrase a size in front of it describes: "an 80 mm wheel", "a 60 mm long body". i is the token after the size."""
    run, _ = _run(toks, i, over_sizes=True)
    return _noun(toks, run, run[0] if run else i)


def before(toks: list[Tok], i: int, lo: int) -> tuple[Noun | None, list[str], bool]:
    """The phrase that a size behind it describes: "a plate 90 mm long", "the crosspiece is 142 × 46 mm".
    Returns (phrase, the adjectives passed on the way, is another part's phrase tied to it by a comma)."""
    j, passed, comma = i - 1, [], False
    while j >= lo:
        t = toks[j]
        if t.kind in ("len", "dims"):
            pass
        elif t.text in QUALIFIERS or t.text in ABOUT or t.text == ")":
            passed.append(t.text)
        elif t.text in COPULA:
            comma |= t.text == ","
            passed.append(t.text)
        elif t.text == "in" and j + 1 < len(toks) and toks[j + 1].text in QUALIFIERS:
            pass
        elif t.text in ("and", "by") and _size_left(toks, j, lo):
            pass
        else:
            break
        j -= 1
    if j < lo or not _content(toks[j]):
        return None, passed, comma
    first = j
    while first - 1 >= lo and _content(toks[first - 1]):
        first -= 1
    noun = _noun(toks, list(range(first, j + 1)), first)
    if (noun and not set(passed) & COPULA and first - 2 >= lo and toks[first - 1].text in ("the", "its", "their") and toks[first - 2].text in PLACES
            and any(_content(t) for t in toks[lo:first - 2])):
        return None, passed, comma
    if noun and comma:      # "a bracket on a plate, 80 mm wide": the size may be either's
        k = toks.index(next(t for t in toks if t.start >= noun.start))
        if k - 1 >= lo and toks[k - 1].kind == "word" and toks[k - 1].text not in ("and",) and any(t.kind == "word" and _content(t) for t in toks[lo:k - 1]):
            return None, passed, True
    return noun, passed, comma


def _size_left(toks: list[Tok], j: int, lo: int) -> bool:
    k = j - 1
    while k >= lo and (toks[k].text in QUALIFIERS or toks[k].text == "in"):
        k -= 1
    return k >= lo and toks[k].kind in ("len", "dims")


# ------------------------------------------------------------------------------------------ the machine
@dataclass
class Item:
    """One part as the words of a request can name it."""
    id: str
    names: list[list[str]]          # the words of its name and of its id, without sides and numbers
    heads: set[str]                 # what it can be called by the last word
    words: set[str]
    template: str | None
    hardware: str | None
    values: dict[str, Any]
    placed: Any


def _name_words(text: str) -> list[str]:
    return [SAME_SIDE.get(w, w) for w in map(stem, re.findall(r"[a-z]+", text.lower().replace("_", " ")))]


def _items(built) -> list[Item]:
    out = []
    specs = {p.id: p for p in built.resolved.spec.parts}
    for pid, sp in specs.items():
        placed = built.parts[pid]
        names, heads = _called(pid, sp.name, sp.template, sp.hardware)
        out.append(Item(pid, names, heads, {w for ws in names for w in ws}, sp.template, sp.hardware, built.resolved.values[pid], placed))
    return out


def _called(pid: str, name: str | None, template: str | None, hardware: str | None) -> tuple[list[list[str]], set[str]]:
    """The words of a part's name and of its id, and the nouns it goes by."""
    heads: set[str] = set()
    names = []
    for text in (name or "", pid):
        ws = _name_words(text)
        names.append(ws)
        core = [w for w in ws if w not in SIDES and len(w) > 1]
        if core:
            heads.add(core[-1])
    if template:
        kind = {"mounting_plate": "plate", "bracket": "bracket", "wheel": "wheel", "spur_gear": "gear"}.get(template)
        if kind:
            heads.add(kind)
    elif hardware:
        heads = {"bearing"} if hardware.startswith("bearing") else {"motor"}
    return names, heads


class Machine:
    def __init__(self, built):
        self.b = built
        self.items = _items(built)
        self.duty = built.resolved.spec.duty
        self._box: dict[str, tuple[float, float, float]] = {}

    def known(self, head: str) -> bool:
        return head in FAMILY or any(head in it.heads for it in self.items)

    def box(self, it: Item, frame: np.ndarray | None = None):
        """The exact box of a part's solids, in its own axes or in a frame."""
        f = it.placed.transform if frame is None else frame
        w = [c.shape for c in it.placed.world if not c.reference] or [c.shape for c in it.placed.world]      # a bought part is all reference solids
        shape = w[0] if len(w) == 1 else cq.Compound.makeCompound(w)
        return engine.exact_bbox(shape.moved(location(inverse(f))))

    def size(self, it: Item) -> tuple[float, float, float]:
        if it.id not in self._box:
            bb = self.box(it)
            self._box[it.id] = (bb.xlen, bb.ylen, bb.zlen)
        return self._box[it.id]

    # ---------------------------------------------------------------- which parts a phrase names
    def find(self, n: Noun) -> tuple[list[Item], str | None]:
        """(the parts, None), or ([], why they cannot be told)."""
        mods = [SAME_SIDE.get(w, w) for w in map(stem, n.words)]
        if n.head in WHOLE or (n.head == "base" and any(m in WHOLE or m in ("wheel", "two") for m in mods)):
            return [], "it could be the whole machine or its main part"
        if n.head == "pinion":
            gears = sorted((it for it in self.items if "gear" in it.heads or "pinion" in it.heads), key=lambda it: it.values.get("teeth") or 0)
            named = [it for it in gears if "pinion" in it.words]
            return (named, None) if named else ([], "no part here is called a pinion")
        exact = [it for it in self.items if n.head in it.heads]
        wide = [it for it in self.items if it.heads & set(FAMILY.get(n.head, (n.head,)))]
        a, why_a = self._narrow(exact, mods, n)
        b, why_b = self._narrow(wide, mods, n)
        if not b:
            return [], why_b or why_a or f"no part here is called “{n.head}”"
        if a and {x.id for x in a} != {x.id for x in b}:
            return [], f"more than one kind of part here could be the “{n.head}”"
        return b, None

    def _narrow(self, items: list[Item], mods: list[str], n: Noun) -> tuple[list[Item], str | None]:
        if not items:
            return [], None
        for m in mods:
            if m in PLAIN or m == n.head:
                continue
            hit = [it for it in items if m in it.words]
            if hit:
                items = hit
            elif len(items) > 1 and not (n.many and n.count == len(items)):
                return [], f"which {n.head} is the “{m}” one can't be told from the parts' names"
            elif len(items) == 1 and m in SIDES:
                return [], f"no {n.head} here is called “{m}”"
        return items, None

    # ---------------------------------------------------------------- one part's sizes
    def sizes(self, it: Item) -> dict[str, float] | None:
        """long / wide / thick / tall / dia of a made part, by what its shape means by those words."""
        v, t = it.values, it.template
        if t == "mounting_plate":
            a, b = sorted((v["length"], v["width"]), reverse=True)
            return {"long": a, "wide": b, "thick": v["thickness"]}
        if t == "custom" and v.get("base_shape") == "box":
            s = sorted((v["length"], v["width"], v["height"]))
            return {"long": s[2], "wide": s[1], "thick": s[0], "tall": v["height"]}
        if t == "custom" and v.get("base_shape") in ("cylinder", "tube"):
            d, h = v["diameter"], v["height"]
            return {"dia": d, "tall": h} | ({"long": h} if h >= d else {"thick": h})
        if t == "wheel":
            return {"dia": v["diameter"], "wide": v["width"], "thick": v["width"]}
        if t == "bracket":
            return {"wide": v["width"], "thick": v["thickness"], "tall": v["upright_height"], "long": v["base_length"]}
        if t == "spur_gear":
            return {"thick": v["face_width"], "wide": v["face_width"]}
        return None

    def others(self, it: Item) -> list[float]:
        """Every size of the part a number could also be."""
        v = it.values
        keys = ("length", "width", "height", "thickness", "diameter", "inner_diameter", "bore_diameter", "hub_diameter", "base_length",
                "upright_height", "face_width", "hub_length", "bend_radius", "hole_diameter", "outer_diameter", "body_length", "shaft_length", "flange")
        return [float(v[k]) for k in keys if isinstance(v.get(k), (int, float))] + list(self.size(it))

    def on_solid(self, it: Item, value: float) -> bool:
        return any(abs(value - s) <= 0.02 for s in self.size(it))

    # ---------------------------------------------------------------- distances between parts
    def gaps(self, items: list[Item]) -> tuple[list[dict] | None, str | None]:
        """Clear distance between neighbours of a row of parts whose faces look at each other."""
        T = items[0].placed.transform
        boxes = [self.box(it, T) for it in items]
        lo = np.array([(b.xmin, b.ymin, b.zmin) for b in boxes])
        hi = np.array([(b.xmax, b.ymax, b.zmax) for b in boxes])
        for it in items[1:]:      # square to the first, or the box says nothing about its faces
            R = inverse(T)[:3, :3] @ it.placed.transform[:3, :3]
            if not np.allclose(np.sort(np.abs(R), axis=None)[-3:], 1.0, atol=1e-6):
                return None, "the parts are not parallel"
        rows = []
        for k in range(3):
            order = np.argsort(lo[:, k])
            pairs = list(zip(order, order[1:]))
            if all(lo[b, k] >= hi[a, k] - 1e-6 for a, b in pairs):
                others = [x for x in range(3) if x != k]
                if all(min(hi[a, o], hi[b, o]) - max(lo[a, o], lo[b, o]) > 1e-6 for a, b in pairs for o in others):
                    rows.append([{"clear": float(lo[b, k] - hi[a, k]), "centres": float((lo[b, k] + hi[b, k] - lo[a, k] - hi[a, k]) / 2),
                                  "over": float(hi[b, k] - lo[a, k])} for a, b in pairs])
        if len(rows) != 1:
            return None, "the parts don't face each other across one gap"
        return rows[0], None


# ------------------------------------------------------------------------------------------ the rows
def g(v: float) -> str:
    return f"{round(v, 2):g}"


def close(asked: float, got: float, about: bool) -> bool:
    """Half a millimetre at most, and less on small sizes: 3.6 mm is not a 4 mm plate. "About": 3 %."""
    return abs(got - asked) <= (max(0.5, 0.03 * asked) if about else max(0.05, min(0.5, 0.02 * asked)))


class Reader:
    def __init__(self, request: str, machine: Machine):
        self.text, self.m = request, machine
        self.toks = read(request)
        self.rows: list[dict] = []
        self.heads = self._heads()

    def _heads(self) -> list[tuple[int, Noun]]:
        """Every counted or sized phrase, to know whether a kind of part is spoken of more than once."""
        out = []
        for i, t in enumerate(self.toks):
            if _content(t) and not (i + 1 < len(self.toks) and _content(self.toks[i + 1])) and self.m.known(stem(t.text)):
                first = i
                while first > 0 and _content(self.toks[first - 1]):
                    first -= 1
                if n := _noun(self.toks, list(range(first, i + 1)), first):
                    out.append((i, n))
        return out

    def row(self, i: int, j: int, asked: str, status: str, thing: str = "", measured: str | None = None, basis: str | None = None, why: str = "") -> None:
        a, b = self.toks[i].start, self.toks[j].end
        self.rows.append({"quote": " ".join(self.text[a:b].split()), "start": a, "end": b, "asked": asked, "thing": thing, "measured": measured,
                          "status": status, "basis": basis if status != SKIP or measured else None, "why": why})

    def skip(self, i: int, j: int, asked: str, why: str) -> None:
        self.row(i, j, asked, SKIP, why=why)

    # ------------------------------------------------------------ the words around a number
    def blocked(self, i: int, j: int, load: bool = False) -> str | None:
        """Why the number from token i to j is no plain value: a limit, a range or something ruled out."""
        a, b = _sentence(self.toks, i)
        back = [t.text for t in self.toks[max(a, i - 5): i]]
        for k in range(len(back) - 1, -1, -1):
            if back[k] in (",", "(", ")", "and", "but", "with") and not (back[k] == "and" and "between" in back[:k]):
                back = back[k + 1:]
                break
        if set(back) & NEGATION or "n't" in " ".join(back):
            return "the request rules something out here; FORGE does not read that"
        if back[-2:] == ["up", "to"] or back[-1:] == ["to"] and "up" in back:
            if not load:
                return "a limit, not a size"
        tight = [w for w in back if w not in ABOUT and w not in ("of", "be", "is", "a")]
        if tight[-1:] and tight[-1] in LIMIT and not (self.toks[i - 1].text in ARTICLES and tight[-1] in ("under", "over", "below", "from", "within", "beyond", "between", "only")):
            return "a limit or a range, not one value"
        if "between" in back and "and" in back[back.index("between"):] and any(t.kind in ("len", "count", "other") for t in self.toks[max(a, i - 4): i]):
            return "a range, not one value"
        if set(back) & {"capped", "limited", "cap"}:
            return "a limit, not one value"
        nxt = [t.text for t in self.toks[j + 1: min(b, j + 5)]]
        if nxt[:1] and nxt[0] in (",", "("):
            nxt = nxt[1:] if nxt[1:2] and (nxt[1] in ("or", "max", "maximum", "min", "minimum") or nxt[1:3] == ["and", "up"]) else []
        if nxt[:2] == ["at", "the"] and nxt[2:3] and nxt[2] in ("most", "least"):
            return "a limit, not one value"
        if len(nxt) > 1 and (nxt[0] == "or" and (nxt[1] in COMPARED or nxt[1].endswith("er") and nxt[1] not in FAMILY)
                             or nxt[0] == "and" and nxt[1] in ("up", "above", "upwards", "over", "below", "under", "more")):
            return "a limit, not one value"
        if self.choice(i, j, a, b):
            return "the request gives more than one value here"
        if nxt[:2] in (["at", "most"], ["at", "least"]) and j + 3 < len(self.toks) and self.toks[j + 3].kind not in ("word", "punct"):
            nxt = []        # "plates at least 40 mm apart": about the next number
        if nxt[:2] in (["or", "more"], ["or", "less"], ["or", "so"], ["at", "most"], ["at", "least"], ["or", "under"], ["or", "over"], ["or", "longer"],
                       ["or", "shorter"], ["or", "bigger"], ["or", "smaller"]) or nxt[:1] and nxt[0] in ("max", "maximum", "minimum", "min", "+"):
            return "a limit, not one value"
        if nxt[:1] == ["or"] and j + 2 < len(self.toks) and self.toks[j + 2].kind in ("len", "count", "screw", "dims", "mass"):
            return "the request leaves a choice"
        if back[-1:] == ["or"]:
            return "the request leaves a choice"
        return None

    def choice(self, i: int, j: int, a: int, b: int) -> bool:
        """"4 mm and 6 mm thick", "two 90 mm wheels or two 100 mm wheels": one of several values."""
        t = self.toks
        num = ("len", "dims", "count", "screw", "hardware", "mass")
        if t[i].kind not in num:
            return False
        if i == j and t[i].kind == "len":
            if i + 2 < b and t[i + 1].text in ("and", "or", "/") and t[i + 2].kind == "len":
                return True
            if i - 2 >= a and t[i - 1].text in ("and", "or", "/") and t[i - 2].kind == "len":
                return True
        if i - 2 >= a and t[i - 1].text in ("and", "or", "/") and t[i].kind == t[i - 2].kind == "len":
            return True
        for k in range(j + 1, min(b, j + 6)):
            if t[k].text == "or":
                return any(x.kind in num for x in t[k + 1: min(b, k + 3)])
            if t[k].kind not in ("word",) and t[k].kind != t[i].kind:
                break
        for k in range(i - 1, max(a - 1, i - 4), -1):
            if t[k].text == "or":
                return any(x.kind in num for x in t[max(a, k - 5): k])
        return False

    def about(self, i: int) -> bool:
        return any(t.text in ABOUT for t in self.toks[max(0, i - 2): i])

    def near(self, i: int, j: int, words: set[str], back: int, ahead: int) -> bool:
        a, b = _sentence(self.toks, i)
        return any(t.text in words for t in self.toks[max(a, i - back): i] + self.toks[j + 1: min(b, j + 1 + ahead)])

    # ------------------------------------------------------------ deciding
    def verdict(self, i: int, j: int, asked: str, noun: Noun, items: list[Item], get: Callable[[Item], tuple[float | None, str]], want: float,
                about: bool, what: str, unit: str = " mm", test: Callable[[float, float, bool], bool] = close, exact_some: bool = False) -> None:
        """One number against the same size of every part the phrase names."""
        got = [(it, *get(it)) for it in items]
        if any(v is None for _, v, _ in got):
            return self.skip(i, j, asked, next(b for _, v, b in got if v is None))
        ok = [x for x in got if test(want, x[1], about)]
        label = self.label(noun, items, what)
        shown = " and ".join(dict.fromkeys(f"{g(v)}{unit}" for _, v, _ in got))
        basis = MEASURED if all(b == MEASURED for *_, b in got) else next(b for *_, b in got if b != MEASURED)
        if len(ok) == len(got):
            if noun.count and noun.many and noun.count > len(got):
                return self.skip(i, j, asked, f"the request names {noun.count}, and {len(got)} can be found here")
            return self.row(i, j, asked, MATCH, label, shown, basis)
        k = noun.count or (None if noun.many else 1)
        if ok and k == len(ok) and (exact_some or self.said_more_than_once(noun)):
            return self.row(i, j, asked, MATCH, f"{label} ({len(ok)} of {len(got)})", f"{g(ok[0][1])}{unit}", basis)
        if ok:
            return self.row(i, j, asked, SKIP, label, shown, basis, why=f"{len(ok)} of the {len(got)} parts it could be {'has' if len(ok) == 1 else 'have'} this size")
        if self.said_more_than_once(noun) and len(got) > 1:
            return self.row(i, j, asked, SKIP, label, shown, basis, why="the request speaks of more than one of these, so which one is meant is not certain")
        for it, *_ in got:
            if unit == " mm" and any(test(want, s, about) for s in self.m.others(it)):
                return self.row(i, j, asked, SKIP, label, shown, basis, why="another size of the same part is this number, so which one is meant is not certain")
        if self.elsewhere(i, want, about, {it.id for it, *_ in got}) and unit == " mm":
            return self.row(i, j, asked, SKIP, label, shown, basis, why="another part has a size like this, so which one is meant is not certain")
        self.row(i, j, asked, DIFFER, label, shown, basis)

    def said_more_than_once(self, n: Noun) -> bool:
        fam = set(FAMILY.get(n.head, (n.head,)))
        return sum(1 for _, x in self.heads if x.head in fam and (x.count or not x.definite)) > 1

    def elsewhere(self, i: int, want: float, about: bool, not_these: set[str]) -> bool:
        """Is this number a size of another part the same sentence speaks of? Then the words may have been read wrong."""
        a, b = _sentence(self.toks, i)
        for k, n in self.heads:
            if a <= k < b:
                for it in self.m.find(n)[0]:
                    if it.id not in not_these and it.template and any(close(want, s, about) for s in (self.m.sizes(it) or {}).values()):
                        return True
        return False

    @staticmethod
    def label(n: Noun, items: list[Item], what: str) -> str:
        name = (items[0].placed.label if len(items) == 1 else f"{len(items)} × {items[0].placed.label.rstrip(' 0123456789')}" if len({it.template for it in items}) == 1
                and len({it.placed.label.rstrip(' 0123456789') for it in items}) == 1 else ", ".join(it.placed.label for it in items[:4]) + (" …" if len(items) > 4 else ""))
        return f"{name}: {what}" if what else name

    # ------------------------------------------------------------ each kind of number
    def run(self) -> list[dict]:
        for i, t in enumerate(self.toks):
            if t.kind in ("word", "punct"):
                continue
            done = len(self.rows)
            try:
                getattr(self, "on_" + t.kind)(i, t)
            except Exception as e:  # noqa: BLE001  one number that can't be measured is said to be so; the others keep their answers
                log.warning("A number of a request could not be compared (%s)", type(e).__name__)
                del self.rows[done:]
                self.skip(i, i, t.text, "FORGE could not measure this")
        return sorted(self.rows, key=lambda r: r["start"])

    def on_other(self, i: int, t: Tok) -> None:
        self.skip(i, i, t.text, "FORGE does not read this kind of number")

    def asked_len(self, t: Tok) -> str:
        if "u" not in t.data:
            return f"{g(t.value)} mm (no unit given; read as mm)"
        return f"{g(t.value)} mm" if t.unit == "mm" else f"{g(t.value / SCALE[t.unit])} {t.unit} ({g(t.value)} mm)"

    def on_len(self, i: int, t: Tok) -> None:
        asked = self.asked_len(t)
        toks = self.toks
        a, b = _sentence(toks, i)
        j, q = i, "dia" if t.data.get("round") else None
        nx = toks[i + 1] if i + 1 < b else None
        if nx is not None and nx.text in QUALIFIERS:
            q, j = QUALIFIERS[nx.text], i + 1
        elif nx is not None and nx.text == "in" and i + 2 < b and toks[i + 2].text in QUALIFIERS:
            q, j = QUALIFIERS[toks[i + 2].text], i + 2
        if why := self.blocked(i, j):
            return self.skip(i, j, asked, why)
        if self.gap(i, j, t, asked, a, b):
            return None
        if j + 1 < b and toks[j + 1].text in ("above", "below", "from", "away", "off", "inside", "past", "beyond", "behind", "deeper", "offset", "clearance", "travel", "stroke"):
            return self.skip(i, j, asked, "a position, not a size")
        back = [x.text for x in toks[max(a, i - 4): i]]
        if set(back) & {"inner", "internal", "bore", "hole", "holes", "radius", "offset", "clearance", "gap", "spacing", "pitch", "pattern", "circle", "centres", "centers"}:
            return self.skip(i, j, asked, "a size FORGE does not look up (inside sizes, holes, spacings)")
        if q == "radius":
            return self.skip(i, j, asked, "a radius; FORGE compares whole sizes")
        near = [x.text for x in toks[max(a, i - 2): min(b, j + 4)] if x.text != "a"]
        if {"overall", "altogether"} & set(near) or "total" in near:
            return self.skip(i, j, asked, "a size of the whole machine; FORGE compares the sizes of its parts")
        noun = None
        fwd = j + 1 < b and (_content(toks[j + 1]) or toks[j + 1].kind in ("len", "dims"))
        if fwd:
            noun = after(toks[:b], j + 1)
        elif self.led(i, a):
            noun = self.after_comma(j + 1, b)
        if noun is None:
            if self.led(i, a):
                return self.skip(i, j, asked, "what this size belongs to can't be told")
            noun, passed, _ = before(toks, i, a)
            if q is None:
                q = next((QUALIFIERS[w] for w in passed[:3] if w in QUALIFIERS), None)
        if noun is None:
            return self.skip(i, j, asked, "what this size belongs to can't be told")
        self.size_row(i, j, t.value, asked, noun, q, self.about(i))

    def after_comma(self, k: int, b: int) -> Noun | None:
        """"a 200 mm long, 140 mm wide deck": one article, sizes with commas between them, then the part."""
        if k + 1 < b and self.toks[k].text in (",", "and") and self.toks[k + 1].kind in ("len", "dims"):
            return after(self.toks[:b], k + 1)
        return None

    def led(self, i: int, a: int) -> bool:
        """An article or a count right in front of the size: its noun has to follow, so nothing in front is meant."""
        k = i - 1
        while k >= a and self.toks[k].text in ABOUT:
            k -= 1
        return k >= a and (self.toks[k].kind == "count" or self.toks[k].text in ARTICLES - {"that"})

    def shared(self, i: int, j: int) -> bool:
        """"each bracket with two screws", "two screws in each block": a number that holds for each of several."""
        a, b = _sentence(self.toks, i)
        each = {"each", "every", "per"}
        for k in range(max(a, i - 8), i):
            if self.toks[k].text in each and self.toks[k + 1].kind in ("word", "punct") and self.toks[k + 1].text not in QUALIFIERS:
                return True
        for k in range(j + 1, min(b, j + 7)):
            t = self.toks[k]
            if t.text in each:
                if t.text == "per" or self.toks[k - 1].text in ("on", "in", "into", "at", "to", "for", "through", "from", "with", "of", "under"):
                    return True
                return k == j + 1 and (k + 1 >= b or self.toks[k + 1].kind == "punct" or self.toks[k + 1].text in ("and", "in", "into", "on", "to"))      # "two screws each"
            if t.kind not in ("word",):
                return False        # the next number or a comma: what comes after is about something else
        return False

    def size_row(self, i: int, j: int, want: float, asked: str, noun: Noun, q: str | None, about: bool) -> None:
        m = self.m
        if noun.head == "object" and m.duty is not None and m.duty.kind == "gripper" and q in (None, "wide", "dia"):
            got = m.duty.object_width
            return self.row(i, j, asked, MATCH if close(want, got, about) else DIFFER, "Width of the object to grip", f"{g(got)} mm", USED)
        if noun.head == "body":
            motors = [it for it in m.items if it.hardware and "motor" in it.heads]
            a, _ = _sentence(self.toks, i)
            said = next((t for t in reversed(self.toks[a:i]) if t.kind == "hardware" or stem(t.text) in ("motor", "stepper") or stem(t.text) in WHOLE), None)
            if "motor" not in noun.words and (said is None or stem(said.text) in WHOLE):
                return self.skip(i, j, asked, "which body is meant can't be told")
            if motors and q in ("long", None):
                return self.verdict(i, j, asked, Noun("motor", [], len(motors) > 1, None, 0, 0), motors, lambda it: (it.values.get("body_length"), SET), want, about, "body length")
        items, why = m.find(noun)
        if not items:
            return self.skip(i, j, asked, why or "what this size belongs to can't be told")
        if any(it.hardware for it in items):
            return self.skip(i, j, asked, "a bought part's own size; FORGE compares the type, not this")
        if q is None:
            fam = FAMILY.get(noun.head, ("",))[0]
            q = {"wheel": "dia", "disc": "dia", "shaft": "dia", "pin": "dia", "standoff": "tall", "arm": "long", "finger": "long",
                 "plate": "thick" if want <= 12 else None}.get(fam)
            if q is None:
                return self.skip(i, j, asked, f"which size of the {noun.head} is meant isn't said")
        if q == "deep":
            return self.skip(i, j, asked, "a depth can be more than one size of a part")

        def get(it: Item) -> tuple[float | None, str]:
            s = m.sizes(it) or {}
            v = s.get(q)
            if v is None:
                return None, f"the {noun.head} here has no single size that “{WORDS[q]}” means"
            return float(v), MEASURED if m.on_solid(it, float(v)) else SET
        self.verdict(i, j, asked, noun, items, get, want, about, WORDS[q])

    def on_dims(self, i: int, t: Tok) -> None:
        asked = " × ".join(g(v) for v in t.value) + " mm" + ("" if t.data["stated_unit"] else " (no unit given; read as mm)")
        toks = self.toks
        a, b = _sentence(toks, i)
        j = i
        if why := self.blocked(i, j):
            return self.skip(i, j, asked, why)
        noun = after(toks[:b], i + 1) if i + 1 < b and (_content(toks[i + 1]) or toks[i + 1].kind == "len") else None
        lead = t.value[0]
        if noun and noun.many and noun.count is None and 2 <= lead <= 12 and lead == int(lead) and lead < min(t.value[1:]) and t.data.get("bare_first"):
            return self.skip(i, j, asked, "the first number could be how many or a size")
        if noun is None:
            if self.led(i, a):
                return self.skip(i, j, asked, "what this size belongs to can't be told")
            noun, _, _ = before(toks, i, a)
        if noun is None:
            return self.skip(i, j, asked, "what this size belongs to can't be told")
        items, why = self.m.find(noun)
        if not items:
            return self.skip(i, j, asked, why or "what this size belongs to can't be told")
        if any(it.template not in ("mounting_plate", "custom") for it in items):
            return self.skip(i, j, asked, f"which sizes of the {noun.head} are meant isn't said")
        about, want = self.about(i), sorted(t.value)
        got = []
        for it in items:
            s = self.m.sizes(it)
            if not s:
                return self.skip(i, j, asked, "the part is not a plain box or cylinder")
            full = sorted({"dia": s["dia"], "tall": s["tall"]}.values()) if "dia" in s else sorted((s["long"], s["wide"], s["thick"]))
            flat = "dia" not in s and full[0] * 2 <= full[1]
            sets = [full] if len(want) == len(full) else [] if len(want) > len(full) else [full[1:]] if flat else [[full[x], full[y]] for x, y in ((0, 1), (0, 2), (1, 2))]
            fit = next((c for c in sets if all(close(w, v, about) for w, v in zip(want, c))), None)
            shown = fit or (sets[0] if len(sets) == 1 else full)
            loose = fit is None and all(any(close(w, v, about) for v in full) for w in want)
            got.append((it, fit, shown, loose, bool(sets), MEASURED if all(self.m.on_solid(it, v) for v in shown) else SET))
        ok = [x for x in got if x[1]]
        label = self.label(noun, items, "size")
        order = list(reversed(sorted(range(len(t.value)), key=lambda k: -t.value[k])))     # the request's own order

        def say(v: list[float]) -> str:
            if len(v) != len(t.value):
                return " × ".join(g(x) for x in reversed(v)) + " mm"
            out = [0.0] * len(v)
            for rank, k in enumerate(order):
                out[k] = v[rank]
            return " × ".join(g(x) for x in out) + " mm"
        shown = " and ".join(dict.fromkeys(say(x[2]) for x in got))
        basis = MEASURED if all(x[5] == MEASURED for x in got) else SET
        if not all(x[4] for x in got):
            return self.skip(i, j, asked, "the part has fewer sizes than the request states")
        if len(ok) == len(got) and not (noun.count and noun.many and noun.count > len(got)):
            return self.row(i, j, asked, MATCH, label, shown, basis)
        k = noun.count or (None if noun.many else 1)
        if ok and k == len(ok):
            return self.row(i, j, asked, MATCH, f"{label} ({len(ok)} of {len(got)})", say(ok[0][2]), basis)
        if ok or any(x[3] for x in got) or (len(got) > 1 and self.said_more_than_once(noun)):
            return self.row(i, j, asked, SKIP, label, shown, basis, why="which part or which of its sizes is meant is not certain")
        self.row(i, j, asked, DIFFER, label, shown, basis)

    # ------------------------------------------------------------ distances
    def gap(self, i: int, j: int, t: Tok, asked: str, a: int, b: int) -> bool:
        """"held 40 mm apart", "a 40 mm gap between the plates". True when the number was one of these (and has its row)."""
        toks = self.toks
        nx = [x.text for x in toks[j + 1: min(b, j + 4)]]
        back = [x.text for x in toks[max(a, i - 4): i]]
        apart = nx[:1] == ["apart"]
        words = {"gap", "space", "opening", "clearance", "distance"}
        between = next((k for k in range(j + 1, min(b, j + 4)) if toks[k].text == "between"), None)
        if between is not None and any(x.text not in words and x.text not in ("clear", "wide", "of") for x in toks[j + 1: between]):
            between = None
        if not (apart or between is not None):
            if nx[:1] and nx[0] in words or (set(back[-3:]) & {"gap", "spaced", "spacing", "distance"}):
                self.skip(i, j, asked, "a distance whose two ends aren't named")
                return True
            return False
        end = j + 1 if apart else between
        if set(nx) & {"centre", "center", "centres", "centers"} or set(back) & {"centre", "center", "centres", "centers", "centred", "holes", "hole", "axes", "screws"} or (
                apart and nx[1:3] and set(nx[1:3]) & {"centre", "center", "on"}):
            self.skip(i, end, asked, "a distance between centres or holes")
            return True
        pair: list[Item] | None = None
        noun = None
        if apart:
            seen = [(k, n) for k, n in self.heads if a <= k < i and n.many]
            if not seen:
                singles = [n for k, n in self.heads if a <= k < i]
                self.skip(i, end, asked, "which parts are meant can't be told" if singles else "what is apart isn't named")
                return True
            kinds = {n.head for _, n in seen}
            if len(kinds) > 1:
                self.skip(i, end, asked, "more than one kind of part could be meant")
                return True
            noun = seen[-1][1]
        else:
            later = [n for k, n in self.heads if between < k < b]
            stretch = toks[between + 1: b]
            if later and later[0].many:
                noun = later[0]
            elif len(later) >= 2 and "and" in [x.text for x in stretch]:
                one, two = (self.m.find(n)[0] for n in later[:2])
                if len(one) == len(two) == 1 and one[0].id != two[0].id:
                    pair, noun = [one[0], two[0]], later[0]
        if noun is None:
            self.skip(i, end, asked, "what the gap is between can't be told")
            return True
        if pair is None:
            pair, why = self.m.find(noun)
            if len(pair) < 2:
                self.skip(i, end, asked, why or "FORGE finds only one such part")
                return True
            if noun.count and noun.count != len(pair):
                self.skip(i, end, asked, f"the request names {noun.count}, and {len(pair)} can be found here")
                return True
        if any(it.hardware or it.template in ("wheel", "spur_gear") or it.values.get("base_shape") in ("cylinder", "tube") for it in pair):
            self.skip(i, end, asked, "for round parts this could be the gap or the distance between centres")
            return True
        rows, why = self.m.gaps(pair)
        label = self.label(noun, pair, "clear gap between them")
        if rows is None:
            self.skip(i, end, asked, why or "")
            return True
        about, want = self.about(i), t.value
        shown = " and ".join(dict.fromkeys(f"{g(r['clear'])} mm" for r in rows))
        good = [close(want, r["clear"], about) for r in rows]
        if all(good):
            self.row(i, end, asked, MATCH, label, shown, MEASURED)
        elif any(good) or any(close(want, r[k], about) for r in rows for k in ("centres", "over")):
            self.row(i, end, asked, SKIP, label, shown, MEASURED, why="measured another way (middle to middle, or over the outside) it could be this number")
        else:
            self.row(i, end, asked, DIFFER, label, shown, MEASURED)
        return True

    # ------------------------------------------------------------ counts and bought parts
    def on_count(self, i: int, t: Tok) -> None:
        toks = self.toks
        a, b = _sentence(toks, i)
        if i + 1 >= b:
            return None if t.text.lower() in NUMBER_WORDS else self.on_other(i, t)
        nx = toks[i + 1]
        if t.text.lower() == "one" and not (_content(nx) or nx.kind in ("len", "dims", "hardware", "screw")):
            return None          # "one of them", "one on each side"
        if nx.kind in ("hardware", "screw"):
            return None          # said on that token's row
        asked = str(t.value)
        if t.hyphen and nx.kind == "word":      # "a two-wheel base", "a two-finger gripper"
            noun = Noun(stem(nx.text), [], True, t.value, t.start, nx.end)
            j = i + 1
        else:
            run, end = _run(toks[:b], i + 1, over_sizes=True)
            if end < b and toks[end].kind in ("hardware", "screw") and not any(toks[k].kind in ("len", "dims") for k in range(i, end)):
                return None      # "two StepperOnline … motors": on that row
            if not run:
                return self.skip(i, i, asked, "what is counted can't be told")
            j = run[-1]
            noun = _noun(toks, run, run[0])
            if noun is None:
                return self.skip(i, i, asked, "what is counted can't be told")
            noun.count = t.value
            if (t.value > 1) != plural(toks[j].text):
                return self.skip(i, j, asked, "what is counted can't be told")
        if why := self.blocked(i, j):
            return self.skip(i, j, asked, why)
        if noun.head in SCREWS:
            return self.screws(i, j, asked, t.value, None, None)
        if self.shared(i, j):
            return self.skip(i, j, asked, "a number for each of several parts")
        items, why = self.m.find(noun)
        if not items:
            return self.skip(i, j, asked, why or "")
        if noun.head == "gear" and len(items) != t.value and any(x.text == "pinion" for x in toks):
            rest = [it for it in items if "pinion" not in it.words]         # "a pinion and one gear"
            items = rest if len(rest) == t.value else items
        label = self.label(noun, items, "")
        if len(items) == t.value:
            return self.row(i, j, asked, MATCH, label, str(len(items)), COUNTED)
        if self.said_more_than_once(noun) or any(stem(w) not in PLAIN and stem(w) not in {x for it in items for x in it.words} for w in noun.words):
            return self.row(i, j, asked, SKIP, label, str(len(items)), COUNTED, why="which of these parts are meant is not certain")
        self.row(i, j, asked, DIFFER, label, str(len(items)), COUNTED)

    def count_before(self, i: int) -> tuple[int | None, int]:
        j = i - 1
        while j >= 0 and _content(self.toks[j]) and i - j <= 4:
            j -= 1
        if j >= 0 and self.toks[j].kind == "count" and not self.toks[j].hyphen:
            return self.toks[j].value, j
        return (1, i) if j >= 0 and self.toks[j].text in ("a", "an", "one") else (None, i)

    def on_hardware(self, i: int, t: Tok) -> None:
        toks = self.toks
        a, b = _sentence(toks, i)
        n, first = self.count_before(i)
        j = i
        while j + 1 < b and _content(toks[j + 1]) and j - i < 3:
            j += 1
        brg, nema = t.data.get("brg"), t.data.get("nema")
        if brg:
            kind, got, name = "bearing", [it for it in self.m.items if it.hardware == f"bearing_{brg}"], f"ball bearing {brg}"
        elif nema == "17" or nema is None:
            branded = nema is None or "stepper" in t.text.lower()
            kind = "motor"
            got = [it for it in self.m.items if it.hardware and "motor" in it.heads and (not branded or it.hardware.startswith("stepperonline"))]
            name = "StepperOnline 17HS19-2004S1 motor" if branded else "NEMA 17 motor"
        else:
            return self.skip(i, i, t.text, f"FORGE has no NEMA {nema} motor in its library")
        asked = f"{n} × {name}" if n else name
        if why := self.blocked(first, i):
            return self.skip(first, j, asked, why)
        same = [it for it in self.m.items if it.hardware and kind in it.heads]
        names = [LIBRARY[x.hardware].name for x in same]
        have = ", ".join(f"{names.count(x)} × {x}" for x in dict.fromkeys(names)) or f"no {kind}"
        more = sum(x.kind == "hardware" and bool(x.data.get("brg")) == bool(brg) for x in toks) > 1 or self.shared(first, j)
        if not got:
            return self.row(first, j, asked, DIFFER, kind.capitalize() + "s", have, COUNTED)
        if n is None or len(got) == n:
            return self.row(first, j, asked, MATCH, kind.capitalize() + "s", have, COUNTED)
        if more or n == 1:
            return self.row(first, j, asked, SKIP, kind.capitalize() + "s", have, COUNTED, why="the request speaks of these more than once, or of each of several")
        self.row(first, j, asked, DIFFER, kind.capitalize() + "s", have, COUNTED)

    def bolts(self) -> list[dict]:
        return [r for r in self.m.b.joints if r["kind"] == "bolt" and r.get("screw_id")]

    def on_screw(self, i: int, t: Tok) -> None:
        toks = self.toks
        a, b = _sentence(toks, i)
        n, first = self.count_before(i)
        j = i
        while j + 1 < b and _content(toks[j + 1]) and j - i < 3:
            j += 1
        size = "M" + g(float(t.data["m"]))
        length = float(t.data["l"]) if "l" in t.data else None
        name = size + (f" × {g(length)}" if length else "")
        asked = f"{n} × {name}" if n and n > 1 else name
        heads = {stem(x.text) for x in toks[i + 1: j + 1]}
        prev = stem(toks[i - 1].text) if i > a else ""
        if heads and not heads & SCREWS or not heads and prev in FAMILY:
            return self.skip(first, j, asked, "FORGE compares screws, not this")
        if why := self.blocked(first, i):
            return self.skip(first, j, asked, why)
        self.screws(first, j, asked, n if n and n > 1 else None, size, length)

    def screws(self, i: int, j: int, asked: str, n: int | None, size: str | None, length: float | None) -> None:
        toks = self.toks
        a, b = _sentence(toks, i)
        rows = self.bolts()
        sized = [r for r in rows if size is None or r["size"] == size]
        have = ", ".join(f"{sum(r['size'] == s for r in rows)} × {s}" for s in sorted({r["size"] for r in rows})) or "no screws"
        if size and not sized:
            if sum(x.kind == "screw" for x in toks) > 1 and rows == []:
                return self.row(i, j, asked, SKIP, "Screws in the machine", have, COUNTED, why="there are no screws to compare")
            return self.row(i, j, asked, DIFFER, "Screws in the machine", have, COUNTED)
        if length is not None:
            fits = [r for r in sized if re.search(rf"×\s*{re.escape(g(length))}(?![\d.])", str(r.get("screw") or ""))]
            if len(fits) != len(sized):
                names = ", ".join(sorted({str(r.get("screw")) for r in sized}))
                return self.row(i, j, asked, SKIP if fits else DIFFER, "Screws of this size", names, COUNTED, why="only some of them have this length" if fits else "")
        each = next((k for k in range(max(a, i - 8), min(b, j + 8)) if toks[k].text in ("each", "every", "per")), None) if self.shared(i, j) else None
        if n is None:
            if size and len(sized) < len(rows):
                return self.row(i, j, asked, SKIP, "Screws in the machine", have, COUNTED, why="which screws are meant can't be told")
            return self.row(i, j, asked, MATCH, "Screws in the machine", have, COUNTED)
        if each is not None:
            run, _ = _run(toks[:b], each + 1)
            noun = _noun(toks, run, run[0]) if run else None
            items = self.m.find(noun)[0] if noun else []
            if not items:
                return self.row(i, j, asked, SKIP, "Screws in the machine", have, COUNTED, why="a number for each of several parts, and which parts can't be told")
            per = [sum(it.id == r.get("into") or it.id == r["at"].split(".", 1)[0] or it.id in [s["part"] for s in r.get("stack") or []] for r in sized) for it in items]
            label = self.label(noun, items, f"{size or ''} screws in each".strip())
            shown = " and ".join(str(x) for x in dict.fromkeys(per))
            if all(x == n for x in per):
                return self.row(i, j, asked + " each", MATCH, label, shown, COUNTED)
            return self.row(i, j, asked + " each", SKIP if any(x == n for x in per) or max(per) > n else DIFFER, label, shown, COUNTED,
                            why="some of these screws may belong to another joint" if any(x == n for x in per) or max(per) > n else "")
        if len(sized) == n:
            return self.row(i, j, asked, MATCH, "Screws in the machine", have, COUNTED)
        several = sum(x.kind == "screw" or (x.kind == "word" and stem(x.text) in SCREWS) for x in toks) > 2
        if len(sized) < n and not several:
            return self.row(i, j, asked, DIFFER, "Screws in the machine", have, COUNTED)
        self.row(i, j, asked, SKIP, "Screws in the machine", have, COUNTED, why="the machine has other screws too, and which are meant can't be told")

    # ------------------------------------------------------------ gears
    def gears(self) -> list[Item]:
        return [it for it in self.m.items if it.template == "spur_gear"]

    def on_ratio(self, i: int, t: Tok) -> None:
        asked = f"{g(t.value)} : 1"
        if why := self.blocked(i, i):
            return self.skip(i, i, asked, why)
        z = sorted(it.values["teeth"] for it in self.gears())
        if len(z) != 2:
            return self.skip(i, i, asked, "FORGE compares a ratio when the machine has one pair of gears")
        if sum(x.kind == "ratio" for x in self.toks) > 1:
            return self.skip(i, i, asked, "the request gives more than one ratio")
        r = z[1] / z[0]
        ok = abs(r / t.value - 1) <= 0.02
        self.row(i, i, asked, MATCH if ok else DIFFER, "Gear ratio", f"{g(r)} : 1 ({z[1]} and {z[0]} teeth)", COUNTED)

    def on_module(self, i: int, t: Tok) -> None:
        asked = f"module {g(t.value)}"
        got = sorted({float(it.values["module"]) for it in self.gears()})
        if not got or self.blocked(i, i):
            return self.skip(i, i, asked, "there are no gears here to compare" if not got else "a limit or a choice")
        if len(got) > 1:
            return self.skip(i, i, asked, "the gears here have different modules")
        self.row(i, i, asked, MATCH if abs(got[0] - t.value) < 1e-6 else DIFFER, "Gears: module", g(got[0]), SET)

    def on_teeth(self, i: int, t: Tok) -> None:
        asked = f"{g(t.value)} teeth"
        toks = self.toks
        a, b = _sentence(toks, i)
        if why := self.blocked(i, i):
            return self.skip(i, i, asked, why)
        noun = after(toks[:b], i + 1) if i + 1 < b and _content(toks[i + 1]) else before(toks, i, a)[0]
        items = self.m.find(noun)[0] if noun else []
        items = [it for it in items if it.template == "spur_gear"]
        if noun and noun.head == "gear" and len(items) == 2 and any(x.text == "pinion" for x in toks):
            items = [it for it in items if "pinion" not in it.words]        # the request tells the pinion and the gear apart
        if len(items) != 1:
            return self.skip(i, i, asked, "which gear is meant can't be told")
        z = items[0].values["teeth"]
        self.row(i, i, asked, MATCH if z == t.value else DIFFER, self.label(noun, items, "teeth"), str(z), COUNTED)

    # ------------------------------------------------------------ what the machine has to do
    def duty_row(self, i: int, j: int, asked: str, want: float, key: str, what: str, unit: str, scale: float = 1.0) -> None:
        got = float(getattr(self.m.duty, key))
        ok = abs(got - want) <= 1e-6 + 0.005 * abs(want) or (self.about(i) and abs(got - want) <= 0.03 * abs(want))
        self.row(i, j, asked, MATCH if ok else DIFFER, what, f"{g(got * scale)} {unit}".replace(" °", "°"), USED)

    def alone(self, kind: str) -> bool:
        return sum(t.kind == kind for t in self.toks) == 1

    def on_mass(self, i: int, t: Tok) -> None:
        grams = t.data["u"].startswith("g")
        want = t.value / 1000 if grams else t.value
        asked = f"{g(t.value)} {'g' if grams else 'kg'}"
        if why := self.blocked(i, i, load=True):
            return self.skip(i, i, asked, why)
        d = self.m.duty
        carry = {"carry", "carries", "carrying", "payload", "load", "loads", "haul", "hauls", "hauling", "transport", "transports", "cargo"}
        grip = {"hold", "holds", "holding", "grip", "grips", "gripping", "lift", "lifts", "lifting", "pick", "picks", "picking", "weighing", "weighs", "object", "grab", "grabs", "payload"}
        own = {"motor", "motors", "robot", "machine", "itself", "total", "filament", "wheel", "wheels"}
        a, _ = _sentence(self.toks, i)
        tight = {x.text for x in self.toks[max(a, i - 3): i]}
        ok = d is not None and ((d.kind == "wheeled_base" and self.near(i, i, carry, 5, 2)) or (d.kind in ("gripper", "arm") and self.near(i, i, grip | carry, 5, 2)))
        if not ok or not self.alone("mass") or ({"weighing", "weighs", "weight"} & tight and own & {x.text for x in self.toks[max(a, i - 6): i]}):
            return self.skip(i, i, asked, "the checks of this machine use no load like this" if d is None or d.kind == "gear_drive" else "which load this is can't be told")
        what = "Load the checks used" if d.kind in ("wheeled_base", "arm") else "Mass of the object to grip"
        self.duty_row(i, i, asked, want, "payload_kg", what, "g" if grams else "kg", 1000 if grams else 1)

    def on_angle(self, i: int, t: Tok) -> None:
        asked = f"{g(t.value)}°"
        if why := self.blocked(i, i, load=True):
            return self.skip(i, i, asked, why)
        d = self.m.duty
        if d is not None and d.kind == "wheeled_base" and self.alone("angle") and self.near(i, i, {"ramp", "slope", "incline", "hill", "grade", "climb", "climbs"}, 4, 2):
            return self.duty_row(i, i, asked, t.value, "slope_deg", "Slope the checks used", "°")
        self.skip(i, i, asked, "FORGE compares an angle only when it is the slope to climb")

    def on_torque(self, i: int, t: Tok) -> None:
        u = re.sub(r"[^a-z]", "", t.data["u"])
        want = t.value * {"nm": 100.0, "ncm": 1.0, "nmm": 0.1}[u]
        asked = f"{g(t.value)} " + {"nm": "N·m", "ncm": "N·cm", "nmm": "N·mm"}[u]
        if why := self.blocked(i, i, load=True):
            return self.skip(i, i, asked, why)
        d = self.m.duty
        out = {"output", "deliver", "delivers", "delivering", "load", "provide", "provides", "providing"}
        if d is not None and d.kind == "gear_drive" and self.alone("torque") and self.near(i, i, out, 4, 5) and not self.near(i, i, {"holding", "motor"}, 2, 2):
            return self.duty_row(i, i, asked, want, "load_torque_ncm", "Output torque the checks used", asked.split()[-1], t.value / want if want else 1)
        self.skip(i, i, asked, "the checks of this machine use no torque like this" if d is None or d.kind != "gear_drive" else "which torque this is can't be told")

    def on_speed(self, i: int, t: Tok) -> None:
        want = t.value * {"m": 1.0, "cm": 0.01, "mm": 0.001}[t.data["u"]]
        asked = f"{g(t.value)} {t.data['u']}/s"
        if why := self.blocked(i, i, load=True):
            return self.skip(i, i, asked, why)
        d = self.m.duty
        if d is not None and d.kind == "wheeled_base" and self.alone("speed"):
            return self.duty_row(i, i, asked, want, "speed_m_s", "Speed the checks used", "m/s")
        self.skip(i, i, asked, "the checks of this machine use no speed")


WORDS = {"long": "length", "wide": "width", "thick": "thickness", "tall": "height", "dia": "diameter", "deep": "depth", "radius": "radius"}


def compare(request: str, built) -> list[dict]:
    """One row for each number in `request`, against the machine `built` (forge/systems/build.py `Assembled`)."""
    return Reader(request, Machine(built)).run()


def asked_view(raw: Any, request: str) -> dict:
    """The worker job: builds the spec and compares. `summary` counts the rows by their word."""
    from .view import _assemble
    if not has_numbers(request) and not _features(request):      # nothing in the words to hold the machine to: nothing is built
        return _answer([])
    return answer(request, _assemble(raw))


def answer(request: str, built) -> dict:
    """The same for a machine that is already built."""
    every = compare(request, built) if has_numbers(request) else []
    return _answer(every, lacking(request, built, every))


def has_numbers(request: str) -> bool:
    return any(t.kind not in ("word", "punct") for t in read(request))


def _answer(every: list[dict], missing: list[dict] | None = None) -> dict:
    rows = every[:MAX_ROWS]
    out = {"rows": rows, "left_out": len(every) - len(rows), "summary": {s: sum(r["status"] == s for r in rows) for s in (MATCH, DIFFER, SKIP)}}
    return out | {"missing": missing} if missing else out        # no key when nothing is lacking: the kept files of /made have none either


# ------------------------------------------------------------------------------------------ what was asked for and is not there
# A request can name a part or a feature without a number: "a robot arm with a gripper at the end". The numbers above never see it, and the
# machine a model proposes can pass every check without it. So: the things the request says the machine HAS (after "with", "plus",
# "including", "has", "and a …" in the same clause), looked up in FORGE's own words for parts and kinds (kind.py, the part families above, the
# templates and the library), and each one the machine does not have is named. Same rule as the numbers: a thing is named only when the
# word is one FORGE knows, so a wrong "not in this machine" is as rare as a wrong "matches".
MAX_MISSING = 6
MISSING_WHY = "FORGE can't make this part. "
INTRO = re.compile(r"\b(?:with|plus|including|includes|featuring|having|has|have|equipped with|fitted with)\b")
# where a noun phrase ends: the words that begin a place, a purpose or another clause
PHRASE_END = set("""at on onto in into inside of for to that which who whose so because when while where but if using from by near next beside across under
above below between behind through over around along""".split())
LIST_END = set("""that which who whose so because when while where but if or using then however though although""".split())
GRIPPER = {"gripper", "grabber", "claw", "pincer", "jaw", "finger", "grip", "tong", "tongs", "gripping"}
JOINTS = {"joint", "hinge", "elbow", "shoulder", "wrist", "knuckle"}
ARMS = {"arm", "lever", "link", "boom"}
SPOOLS = {"spool", "drum", "reel", "winch", "windlass", "spooler"}
GEARBOXES = {"gearbox", "reducer", "transmission", "reduction"}
# parts that are a part of a part: not a thing a request asks to have more of, and too loose a word to say a machine lacks
LOOSE = {"base", "deck", "frame", "block", "cover", "lid", "body", "object", "item", "thing", "side", "end", "top", "bottom", "face", "edge", "corner",
         "hole", "slot", "pocket", "boss", "rib", "fillet", "chamfer", "thread", "screw", "bolt", "nut", "washer", "pad", "foot", "feet", "hub", "stand",
         "box", "table", "shelf", "rack", "tray", "step", "car", "cart", "robot", "machine", "vehicle", "unit", "system", "mechanism", "assembly"}


def _present_words(built, m: "Machine") -> set[str]:
    """Every word the machine's parts are called by: names, ids and what kind of part each is made of."""
    words: set[str] = set()
    for it in m.items:
        words |= it.words | it.heads | _made_of(it.template, it.hardware)
    return words


def _made_of(template: str | None, hardware: str | None) -> set[str]:
    """The words for what kind of part this is: its template's name, or the bought part's name and category."""
    from ..templates import TEMPLATES
    words: set[str] = set()
    for t in (template, hardware):
        if t and t in TEMPLATES:
            words |= set(_name_words(str(getattr(TEMPLATES[t], "label", None) or getattr(TEMPLATES[t], "name", None) or t)))
        elif t:
            words |= set(_name_words(t))
    if hardware and hardware in LIBRARY:
        words |= set(_name_words(LIBRARY[hardware].category + " " + LIBRARY[hardware].name))
    return words


def _features(request: str) -> list[tuple[str, str]]:
    """[(what it was called in the request, its noun)]: the things the request says the machine has, in order. A sentence that says
    "no", "not" or "without" anywhere gives none: what is wanted there is not clear enough to hold anyone to."""
    out: list[tuple[str, str]] = []
    for sentence in re.split(r"[.!?;\n]+", request):
        low = sentence.lower()
        if any(w in NEGATION or w.endswith("n't") for w in re.findall(r"[a-z']+", low)):
            continue
        for intro in INTRO.finditer(low):
            clause = sentence[intro.end():]
            # the clause is a list: "a gripper, a camera and a 20 mm base" ends where a new thought begins
            cut = re.search(r"\b(?:" + "|".join(sorted(LIST_END)) + r")\b", clause, re.I)
            clause = clause[:cut.start()] if cut else clause
            for element in re.split(r",|\band\b|&|\bplus\b", clause, flags=re.I):
                words = re.findall(r"[A-Za-z][A-Za-z'-]*|\d+(?:[.,]\d+)?(?:\s?(?:mm|cm|m|in|kg|g|n|deg|degrees?|°))?", element)
                if not words:
                    continue
                phrase: list[str] = []
                for w in words:
                    if w.lower() in PHRASE_END:
                        break
                    phrase.append(w)
                nouns = [w for w in phrase if re.fullmatch(r"[A-Za-z][A-Za-z'-]*", w) and w.lower() not in ARTICLES and w.lower() not in NUMBER_WORDS
                         and w.lower() not in ("two", "pair", "set", "couple", "few", "several", "one", "more")]
                if nouns and "-" not in nouns[-1]:
                    out.append((" ".join(phrase), nouns[-1].lower()))
    return out


def lacking(request: str, built, rows: list[dict] | None = None) -> list[dict]:
    """The parts and features the request says the machine has, that it does not: `{"quote", "what", "why", "kind"}`, kind "absent" (FORGE makes
    such a part, this machine has none) or "unavailable" (FORGE has no such part at all). [] for what is not clear, and for any failure."""
    try:
        return _lacking(request, built, rows or [])
    except Exception as e:  # noqa: BLE001  the numbers do not wait for this
        log.warning("What the machine lacks could not be worked out: %s", type(e).__name__)
        return []


def _lacking(request: str, built, rows: list[dict]) -> list[dict]:
    from . import kind
    feats = _features(request)
    if not feats:
        return []
    m = Machine(built)
    words = _present_words(built, m)
    k = kind.Machine(built.resolved.spec)
    counted = " ".join(f"{r.get('quote', '')} {r.get('thing', '')}".lower() for r in rows)
    phrases, out, seen = kind._phrases(), [], set()
    for quote, noun in feats:
        n = stem(noun)
        if n in seen or n in LOOSE or noun in LOOSE or len(n) < 2:
            continue
        seen.add(n)
        if re.search(rf"\b{re.escape(n)}", counted):          # a number of the request already says what this machine has of it
            continue
        got = _has(n, words, m, k)
        if got is True:
            continue
        lacks = _unavailable(noun, n, phrases, kind)
        if lacks:
            out.append({"quote": quote, "what": n, "why": MISSING_WHY + kind.WHY[lacks], "kind": "unavailable"})
        elif got is False:
            out.append({"quote": quote, "what": n, "why": f"This machine has no {n}.", "kind": "absent"})
    return out[:MAX_MISSING]


# ------------------------------------------------------------------------------------------ what the machine is called
# A model names its machine in a line of its own, and nothing held it to that name: "gripper" stood over one motor turning an arm, with every
# check passed. So the name is read like a request, with the same words: a part or a kind of machine it names that the machine does not
# have is said. Read from the proposal alone, before anything is built: FORGE then names the machine by what it is (kind.py) and says so.
def misnamed(raw: Any) -> dict | None:
    """`{"said", "lacks": [{"what", "why"}], "is", "name"}` when the name of the system `raw` (a spec as a dict) names a part or a kind of
    machine it does not have: `is`, what it is in a few plain words, and `name`, that as a name. None when the name holds, when it can't be
    told, and for any failure: a name is changed only on a word FORGE knows."""
    try:
        return _misnamed(raw)
    except Exception as e:  # noqa: BLE001  the machine is shown under the name it came with
        log.warning("Whether the machine's name fits it could not be worked out: %s", type(e).__name__)
        return None


def _misnamed(raw: Any) -> dict | None:
    from . import kind
    said = str((raw.get("name") if isinstance(raw, dict) else getattr(raw, "name", None)) or "").strip()
    if not said:
        return None
    k = kind.Machine(raw)
    words: set[str] = set()
    for p in k.part.values():
        names, heads = _called(p.id, p.name, p.template, p.hardware)
        words |= heads | {w for ws in names for w in ws} | _made_of(p.template, p.hardware)
    lacks, seen = [], set()
    # "Stand for a screen", "Arm to hold a gripper": what follows is what it is for. "Motor mount", "wheel holder": what it holds, not what it has
    nouns = re.findall(r"[A-Za-z]+", re.split(r"\b(?:for|to)\b", said, maxsplit=1, flags=re.I)[0])
    for i, word in enumerate(nouns):
        noun = word.lower()
        n = stem(noun)
        if n in seen or n in LOOSE or noun in LOOSE or len(n) < 3 or i + 1 < len(nouns) and re.fullmatch(kind._HOLDERS + "s?", nouns[i + 1].lower()):
            continue
        seen.add(n)
        if _name_holds(n, words, k) is False:
            lacks.append({"what": n, "why": f"This machine has no {n}."})
    if not lacks:
        return None
    what = k.name()
    return {"said": said, "lacks": lacks[:MAX_MISSING], "is": what, "name": _as_name(what)}


TOLD_BY_PARTS = ("motor", "gear", "bearing", "wheel")      # kinds of part FORGE tells by what they are, whatever a proposal calls them


def _name_holds(n: str, words: set[str], k) -> bool | None:
    """As `_has`, for a word in a machine's name. Only the families FORGE can tell from the parts themselves: a plate, a post or a drum goes
    by too many names (a lesson calls its drum a roller) for the name alone to say that it is missing."""
    from . import kind
    if words & set(FAMILY.get(n, ())):          # a part goes by a word of the same family: a lesson's "arm" is a part called bar
        return True
    if n in SPOOLS:         # any round part may be the drum
        return bool(words & SPOOLS or k.of("disc") or k.of("rod") or k.wheels)
    if n in GRIPPER or n in GEARBOXES or n in JOINTS or n in ARMS:
        return _has(n, words, None, k)
    if any(kind.PARTS.get(w) in TOLD_BY_PARTS for w in (n, *FAMILY.get(n, ()))):
        return _has(n, words, None, k)
    return None


def _as_name(what: str) -> str:
    """"a motor turning an arm" as a name: "Motor turning an arm"."""
    words = re.sub(r"^(?:an?|the)\s+", "", what.strip())
    return words[:1].upper() + words[1:]


def _unavailable(noun: str, n: str, phrases: dict, kind) -> str | None:
    """The key of what FORGE can't make, for a word that names such a part: from the lists of kind.py, by word."""
    for form in (noun, n):
        got = phrases.get(kind._plain(form))
        if got and got[0] == "lacks" and got[1] in kind.WHY and got[1] in kind.NEEDS:
            return got[1]
    hits = {key for key, pattern in kind.NEEDS.items() if key in kind.WHY and re.fullmatch(rf"(?:{pattern})s?", noun.lower())}
    return hits.pop() if len(hits) == 1 else None


def _has(n: str, words: set[str], m: "Machine", k) -> bool | None:
    """Whether the machine has what `n` names: True, False, or None when this module has no way to tell from its parts."""
    from . import kind
    if n in GRIPPER:
        return k.duty == "gripper" or bool(words & GRIPPER)
    if n in SPOOLS:
        return bool(words & SPOOLS)
    if n in GEARBOXES:
        return len(k.gears) >= 2 or bool(words & GEARBOXES)
    if n in JOINTS:
        return k.joints >= 1 or bool(words & JOINTS)
    if n in ARMS:
        return k.joints >= 1 or bool(k.of("bar")) or bool(words & ARMS)
    family = set(FAMILY.get(n, (n,)))
    cls = kind.PARTS.get(n)
    if cls in ("solid", "round"):
        return None
    if cls:
        family |= {w for w, c in kind.PARTS.items() if c == cls}
        family |= set(FAMILY.get(n, ()))
        have = {"motor": bool(k.motors), "plate": bool(k.plates), "gear": bool(k.gears), "bearing": bool(k.bearings), "bracket": bool(k.of("bracket")),
                "wheel": bool(k.wheels), "shaft": bool(k.of("rod")), "long": bool(k.of("bar") or k.joints), "post": False}.get(cls)
        if have:
            return True
    elif n not in FAMILY:
        return None
    return bool(words & {stem(w) for w in family} or words & family)
