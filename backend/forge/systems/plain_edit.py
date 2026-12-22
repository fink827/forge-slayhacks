"""One simple change, read by ordinary code: "wheel 80 mm", "make the arm 20 mm longer", "deck petg", "carry 2 kg".

    read(spec, sentence) -> Reading       "sure" with the line of shorthand that does it, or why code can't tell
    suggest(spec)        -> sentences that fit this machine, each of which `read` is sure of

IT NEVER GUESSES IN SILENCE. A sentence that can't be read as it stands is tried in simpler words, or as two to four changes made together
(`_loosely`), and each of those is read just as strictly. "Make the wheels bigger" gets an amount, and the answer says which. Sure means: every word of the sentence is accounted for, it names one part (or parts that share the size), one value
and what that value is. One word left over, a size that could be two of the part's sizes, a size that FORGE works out from
others: then it isn't sure, says why, and the sentence goes to the model, if there is one. So "don't make the wheel 80 mm" is not sure either.
A question ("is the deck red") never changes anything, with or without a question mark. A sentence offered instead is one `read` is sure of here.

No model, nothing is built here. systems/own_change.py applies the line and has FORGE build and check the machine.
"""
from __future__ import annotations

import difflib
import json
import math
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from ..materials import MATERIALS
from ..templates import TEMPLATES
from . import own, paint
from .graph import Resolved, resolve
from .library import LIBRARY


SUGGEST_S = 1.0


@dataclass
class Reading:
    status: str                                     # "sure", "same" (it is that already), "refused" (it can't be) or "unsure"
    answer: str = ""                                # sure: the lines of shorthand that change the machine
    why: str = ""                                   # the other three: one or two sentences for the visitor
    refs: list[str] = field(default_factory=list)   # sure: the values that are set, as part.value
    note: str = ""                                  # sure: what the visitor should know besides
    detail: str = ""                                # refused: the limit that stopped it, as the part's own rules say it
    question: bool = False                          # unsure: it only asks something, so the model isn't to change the machine for it either


class _Unsure(Exception):
    pass


class _Question(_Unsure):
    """It asks something. Nothing may change for it."""


class _Bare(Exception):
    """Not a colour request after all."""


class _Refused(Exception):
    """The sentence is clear, and what it asks can't be: said in one sentence, not given to the model."""


# ------------------------------------------------------------------------------------------ names and numbers, as people read them
DUTY = {"payload_kg": ("load it carries", "kg"), "slope_deg": ("slope it climbs", "°"), "speed_m_s": ("speed", "m/s"), "accel_m_s2": ("acceleration", "m/s²"),
        "payload_height": ("height of the load", "mm"), "object_width": ("width of the object", "mm"), "open_deg": ("opening", "°"),
        "contact_from_tip": ("grip, from the tip", "mm"), "load_torque_ncm": ("load torque", "N·cm"), "friction": ("friction", ""), "efficiency": ("efficiency", ""),
        "tilt_deg": ("tilt of the whole machine", "°"), "kind": ("job", "")}


def number(v: float) -> str:
    return f"{round(float(v), 3):g}" if abs(v) < 1e6 else str(v)


def definition(part: Any, param: str) -> tuple[str, str]:
    """(what the value is called, its unit), in the words of the part's own panel."""
    defs = TEMPLATES[part.template].params if part.template in TEMPLATES else LIBRARY[part.hardware].options if part.hardware in LIBRARY else []
    d = next((d for d in defs if d.name == param), None)
    if d is None:
        return param.replace("_", " "), ""
    label = re.sub(r"\s*\([^)]*\)", "", d.label).replace("Ø", "diameter").replace("Outer diameter", "Diameter")
    return (label if label[1:2].isupper() or label[1:2] in "-" else label[:1].lower() + label[1:]), d.unit or ""


def size_name(part: Any, param: str, values: dict[str, Any]) -> tuple[str, str]:
    """`definition`, but the height of a flat box or a disc is its thickness, and that of a shaft its length."""
    name, unit = definition(part, param)
    if part.template == "custom" and param == "height":
        shape = values.get("base_shape", "box")
        across = [float(values[k]) for k in (("length", "width") if shape == "box" else ("diameter",)) if isinstance(values.get(k), (int, float))]
        if across and float(values["height"]) < min(across) and (shape == "box" or re.search(r"disc|disk|plate|platter|table|lid|cover", f"{part.id} {part.name}".lower())):
            name = "thickness"
        elif shape == "cylinder" and re.search(r"shaft|axle|rod", f"{part.id} {part.name}".lower()):
            name = "length"
    return name, unit


def the(name: str, first: bool = False) -> str:
    """"Left wheel" → "the left wheel"; "Finger A", "Spacer 1" → "finger A", "spacer 1"."""
    low = name if name[1:2].isupper() else name[:1].lower() + name[1:]
    out = low if re.search(r"\s\w$|\s\d+$", name) else "the " + low
    return out[:1].upper() + out[1:] if first else out


def amount(v: Any, unit: str = "") -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        return number(v) + (unit if unit in ("°", "%") else " " + unit if unit else "")
    return "none" if v is None else str(v).replace("_", " ")


# ------------------------------------------------------------------------------------------ the words
POLITE = re.compile(r"^(?:(?:change it:|please|can you|could you|would you|will you|i want(?: you)? to|i want|i need|i would like(?: to)?|i'd like(?: to)?|ok|okay|now|also|then|and|so)(?!\w)[ ,]*)+")
THANKS = re.compile(r"[ ,]*\b(?:please|thanks|thank you)$")
ASKS = re.compile(r"^(?:please |ok |okay |now |also |then |and )*(?:can|could|would|will) you\b")
# a question without its question mark. "Can you make …" is a request (POLITE has taken its first words off); "can you carry 2 kg" may ask the robot
QUESTION = re.compile(r"(?:(?:is|are|was|were|am|does|did|has|can|could|would|will|should|shall|may|might)(?:n'?t)?|can'?t|won't|cannot|do(?= (?:the|it|they|you|we|i|my|these|those|all|both|any)\b)|"
                      r"(?:what|which|who|where|when|why|how)(?:'?s|'?re)?|whose|whether|tell|show|explain|describe|know|wonder|i wonder)(?![\w'])")
WISH = re.compile(r"(?:can|could|would|will|should|shall|may|might)\b")      # "can the gear be a little smaller": code leaves it alone, the model may read it
ABLE = re.compile(r"^(?:\w+[ ,]+)*?(?:can|could|would|will) you (?:carry|hold|lift|grip|climb|drive|go|run)\b")

UNITS = {"mm": "mm", "millimeter": "mm", "millimeters": "mm", "millimetre": "mm", "millimetres": "mm", "cm": "cm", "centimeter": "cm", "centimeters": "cm",
         "centimetre": "cm", "centimetres": "cm", "inch": "inch", "inches": "inch", '"': "inch", "in": "inch", "%": "%", "percent": "%", "kg": "kg",
         "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg", "g": "g", "gram": "g", "grams": "g", "deg": "°", "degree": "°", "degrees": "°",
         "°": "°", "m/s": "m/s", "teeth": "teeth", "tooth": "teeth", "lb": "lb", "lbs": "lb", "pound": "lb", "pounds": "lb", "oz": "oz", "ounce": "oz",
         "ounces": "oz", "m": "m", "meter": "m", "meters": "m", "metre": "m", "metres": "m"}
MM = {"mm": 1.0, "cm": 10.0, "inch": 25.4, "m": 1000.0}
KG = {"kg": 1.0, "g": 0.001, "lb": 0.45359237, "oz": 0.028349523125}

NEUTRAL = {"make", "set", "change", "resize", "adjust"}
VERBS = {"increase": (1, None), "enlarge": (1, "size"), "extend": (1, "length"), "lengthen": (1, "length"), "widen": (1, "width"), "thicken": (1, "thickness"),
         "decrease": (-1, None), "reduce": (-1, None), "shrink": (-1, "size"), "shorten": (-1, "short"), "narrow": (-1, "width")}
MORE = {"longer": (1, "length"), "wider": (1, "width"), "thicker": (1, "thickness"), "taller": (1, "height"), "bigger": (1, "size"), "larger": (1, "size"),
        "shorter": (-1, "short"), "narrower": (-1, "width"), "thinner": (-1, "thickness"), "smaller": (-1, "size")}
ADJECTIVES = {"long": "length", "wide": "width", "thick": "thickness", "tall": "height", "across": "diameter"}
NOUNS = ("length", "width", "height", "thickness", "diameter")
EVERY = {"both", "all", "every", "each"}
MATERIAL = [(re.compile(r"\b(?:" + p + r")\b"), m) for p, m in (
    (r"stainless(?: steel)?(?: 304)?|ss ?304", "ss304"), (r"(?:6061 )?alumini?um(?: 6061)?(?:[ -]t6)?|al ?6061", "al6061"), (r"(?:bearing steel )?100cr6|bearing steel", "steel100cr6"),
    (r"steel 1018|1018 steel", "steel1018"), (r"petg", "petg"), (r"pla", "pla"), (r"abs", "abs"), (r"asa", "asa"), (r"nylon(?: pa12)?", "nylon"), (r"tpu(?: 95a)?", "tpu"),
    (r"polycarbonate", "pc"), (r"pom|delrin", "pom"), (r"brass(?: c360)?", "brass")) if m in MATERIALS]
# what people ask for that FORGE has no material for. The ones that are colours too count only after "from" or "of"
NO_MATERIAL = re.compile(r"\b(?:wood(?:en)?|plywood|mdf|oak|pine|bamboo|cardboard|paper|titanium|carbon(?: fib(?:er|re))?|fib(?:er|re)glass|glass|acrylic|plexiglass|perspex|"
                         r"rubber|silicone|ceramic|concrete|stone|marble|leather|(?:cast )?iron|magnesium|zinc|foam|resin|pvc|hdpe|peek|(?<=from )(?:gold|silver|copper|bronze)|"
                         r"(?<=of )(?:gold|silver|copper|bronze))\b")
ALSO = {"spacer": ("standoff", "post", "pillar"), "post": ("spacer", "standoff", "pillar"), "disc": ("disk", "turntable", "platter"), "shaft": ("axle", "rod"),
        "arm": ("lever",), "cover": ("lid",), "lid": ("cover",), "leg": ("foot",), "motor": ("stepper",), "deck": ("platform",)}
SIDES = {"l": "left", "r": "right"}
# colours, as people say them. The palette is paint.PALETTE; the others are colours FORGE has no filament for, so that they get an answer
COLOUR_WORDS = {**{c: c for c in paint.PALETTE}, "gray": "grey"}
OTHER_COLOURS = {"gold", "golden", "silver", "teal", "brown", "cyan", "magenta", "violet", "lime", "beige", "tan", "maroon", "navy", "turquoise", "indigo",
                 "amber", "bronze", "copper", "lilac", "lavender", "mint", "olive", "cream", "ivory", "peach", "coral", "salmon", "crimson", "scarlet",
                 "aqua", "khaki", "burgundy", "rose", "transparent", "clear", "rainbow", "camo"}
SHADES = {"dark", "light", "bright", "pale", "deep", "neon", "pastel", "dull", "ish", "sky", "hot", "baby", "forest", "royal"}
COLOUR_ASKS = {"colour", "color", "paint", "painted", "recolour", "recolor", "coloured", "colored"}
PAINT_FILLER = {"make", "paint", "painted", "colour", "color", "coloured", "colored", "recolour", "recolor", "change", "set", "turn", "dye", "print", "printed",
                "have", "give", "in", "to", "into", "of", "the", "my", "a", "an", "it", "its", "be", "should", "please", "for", "with", "from", "let", "s"}
HARDWARE = {"screw", "bolt", "nut", "washer", "fastener", "hardware", "bearing", "motor", "stepper"}    # bought, whatever the machine has
ASKED = {"make", "paint", "colour", "color", "change", "turn", "set", "recolour", "recolor", "dye"}
WHOLE = {"everything", "whole", "entire", "thing", "machine", "robot", "lot"}
NOT_COLOUR = {*MORE, *VERBS, *ADJECTIVES, "size", "bigger", "smaller", "more", "less", "than", "by", "not", "dont", "don", "no", "without", "but", "except", "only", "also"}


TIMES = {"twice": 2.0, "double": 2.0, "half": 0.5, "two times": 2.0, "three times": 3.0, "four times": 4.0}
IT = {"it", "this", "that", "them", "they", "everything", "whole", "entire", "thing", "machine", "robot", "lot"}
SIZE_WORDS = {*MORE, *VERBS, *ADJECTIVES, *NOUNS, "size", "big", "large", "small", "short", "thin", "narrow", "double", "twice", "half", "halve"} - {"across"}
SMALL_LARGE = {"length": ("short", "long"), "width": ("narrow", "wide"), "height": ("short", "tall"), "thickness": ("thin", "thick"), "diameter": ("small", "large")}


_MANY = {"foot": "feet", "box": "boxes", "shelf": "shelves"}
_ONE = {v: k for k, v in _MANY.items()}


def _one(word: str) -> str:
    """A word without its plural."""
    if word in _ONE:
        return _ONE[word]
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


class _Part:
    """A part, and the words it can be called by."""

    def __init__(self, p: Any):
        self.p, self.id, self.name = p, p.id, p.name or p.id
        words = [w for w in re.split(r"[^a-z0-9]+", self.name.lower()) if w]
        ids = p.id.split("_")
        ids = [*ids[:-1], SIDES.get(ids[-1], ids[-1])] if len(ids) > 1 else ids
        named = [w for w in words if len(w) > 1 and not w.isdigit()]
        self.heads = {_one(named[-1])} if named else set()
        if len([w for w in ids if not w.isdigit()]) == 1:
            self.heads.add(_one(ids[0]))
        for h in list(self.heads):
            self.heads |= set(ALSO.get(h, ()))
        self.words = {_one(w) for w in [*words, *ids]} | self.heads
        self.raw = {*words, *ids}
        self.defs = TEMPLATES[p.template].params if p.template in TEMPLATES else []
        self.params = {d.name: d for d in self.defs if d.kind in ("float", "int")}
        shape = p.params.get("base_shape", "box") if p.template == "custom" else None
        if shape:
            self.params = {k: d for k, d in self.params.items() if k in {"box": ("length", "width", "height"), "cylinder": ("diameter", "height"),
                                                                        "tube": ("diameter", "inner_diameter", "height")}.get(shape, ())}
        self.shape = shape

    def called(self, words: list[str]) -> bool:
        one = [_one(w) for w in words]
        return bool(one) and len(set(one)) == len(one) and set(one) <= self.words and bool(set(one) & self.heads)

    def labels(self) -> dict[tuple[str, ...], str]:
        """The exact names of its sizes: ("hub", "diameter") → hub_diameter."""
        out: dict[tuple[str, ...], str] = {}
        for k, d in self.params.items():
            for text in (k.replace("_", " "), definition(self.p, k)[0].lower()):
                w = tuple(re.findall(r"[a-z]+", text))
                out[w] = k
                if w[:1] == ("outer",) and len(w) > 1:
                    out.setdefault(w[1:], k)
        return out

    def size(self, what: str, v: dict[str, Any]) -> str | None:
        """The one parameter that "length", "thickness" ... can mean for this part, or None."""
        has = self.params
        if self.shape == "box" and what in ("thickness", "short"):
            sides = sorted((float(v[k]), k) for k in ("length", "width", "height"))
            if what == "thickness":
                return "height" if sides[0][1] == "height" and sides[0][0] < sides[1][0] else None
            return "length" if v["length"] > 2 * v["height"] else "height" if v["height"] > 2 * v["length"] else None
        if self.shape in ("cylinder", "tube"):
            tall = float(v["height"]) > float(v["diameter"])
            return {"height": "height", "length": "height" if tall else None, "short": "height" if tall else None, "diameter": "diameter",
                    "thickness": None if tall or self.shape == "tube" else "height", "size": None if tall else "diameter"}.get(what)
        if what == "size":
            return "diameter" if self.p.template == "wheel" else None
        if what == "short":
            found = {self.size("length", v), self.size("height", v)} - {None}
            return found.pop() if len(found) == 1 else None
        if what in has:
            return what
        close = [k for k in has if k.split("_")[-1] == what]
        return close[0] if len(close) == 1 else None


# ------------------------------------------------------------------------------------------ reading
def _tokens(text: str) -> list[str]:
    if re.search(r"\d,\d", text):
        raise _Unsure("Write numbers with a point, like 12.5.")
    text = re.sub(r"(?<=[a-z])-(?=\w)|(?<=\w)-(?=[a-z])", " ", text).replace("m / s", "m/s")
    found = re.findall(r"\d+/\d+|\d*\.?\d+|m/s|[a-z']+|[%°\"]|[,:=]|\S", text)
    out = [t for t in found if t not in (",", ":", "=")]
    odd = next((t for t in out if not re.fullmatch(r"\d+/\d+|\d*\.?\d+|m/s|[a-z']+|[%°\"]", t)), None)
    if odd:
        raise _Unsure(f"FORGE's code doesn't read “{odd}”.")
    return out


NUM = re.compile(r"\d+/\d+|\d*\.?\d+")


def _value(t: str) -> float:
    a, _, b = t.partition("/")
    if b and float(b) == 0:
        raise _Unsure("That number can't be read.")
    return float(a) / float(b) if b else float(a)


def _amount(toks: list[str]) -> tuple[float, str, list[str]]:
    """(the one number, its unit or "", the words around it with "#" in its place)."""
    at = [i for i, t in enumerate(toks) if NUM.fullmatch(t)]
    if not at:
        raise _Unsure("")
    united = [i for i in at if i + 1 < len(toks) and toks[i + 1] in UNITS]
    if len(united) > 1 or len(at) > 1 and not united:
        raise _Unsure("That is more than one number. One size at a time, please.")
    i = united[0] if united else at[0]
    start, v = i, _value(toks[i])
    if "/" in toks[i] and i and toks[i - 1].isdigit():              # 1 1/2 inch
        start, v = i - 1, v + float(toks[i - 1])
    unit = UNITS[toks[i + 1]] if united else ""
    return v, unit, [*toks[:start], "#", *toks[i + (2 if united else 1):]]


def _list(names: list[str], last: str = "and") -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" {last} " + names[-1]


def _materials() -> str:
    return _list([re.sub(r"\s*\(.*?\)", "", m["name"].split(",")[0]) for m in MATERIALS.values()])


@lru_cache(maxsize=512)
def _works(spec: str, text: str) -> bool:
    return read(json.loads(spec), text, hint=False).status == "sure"


class _Sentence:
    def __init__(self, spec: dict, text: str, hint: bool = True):
        self.spec, self.hint, self.stop = spec, hint, time.monotonic() + SUGGEST_S
        self.res: Resolved = resolve(spec)
        if not self.res.ok:
            raise _Unsure("This machine has a fault in it already: " + self.res.errors[0])
        self.parts = [_Part(p) for p in self.res.spec.parts]
        said = own.clean(text).lower().replace("’", "'").replace("“", '"').replace("”", '"').strip()
        asked = said.endswith("?") and not ASKS.match(said)
        said = said.rstrip(" .!?")
        self.text = THANKS.sub("", POLITE.sub("", said)).strip()
        self.question = bool(self.text) and (asked or bool(QUESTION.match(self.text) or ABLE.match(said)))
        # "the big gear" of two that differ
        gears = sorted((p for p in self.parts if "teeth" in p.params), key=lambda p: self.res.values[p.id]["teeth"])
        if len(gears) == 2 and self.res.values[gears[0].id]["teeth"] != self.res.values[gears[1].id]["teeth"]:
            for rx, p in ((r"big|bigger|large|larger", gears[1]), (r"small|smaller|little", gears[0])):
                self.text = re.sub(rf"\bthe (?:{rx}) gear\b", the(p.name.lower()), self.text)
        # "the gears", "each gear": a pinion is one of them. "Both the pinion and the gear" names it by itself
        words = re.findall(r"[a-z]+", self.text)
        if "gears" in words or "gear" in words and set(words) & EVERY:
            for p in self.parts:
                if "gear" in (p.p.template or "") and "gear" not in p.heads and ("gears" in words or not p.heads & set(words)):
                    p.heads.add("gear")
                    p.words.add("gear")

    # ---------------------------------------------------------------- a sentence that works here, to say instead
    def works(self, text: str) -> bool:
        """Code is sure of this sentence on this machine. Looked up only for a visitor's own sentence, and not for longer than SUGGEST_S."""
        return self.hint and time.monotonic() < self.stop and _works(json.dumps(self.spec), text)

    def spoken(self) -> list[str]:
        """The words of the sentence that name a part, as they were said: "left wheel"."""
        toks = re.findall(r"[a-z]+|\d+", self.text)
        for n in range(min(4, len(toks)), 0, -1):
            for i in range(len(toks) - n + 1):
                if self.named(toks[i:i + n]):
                    return toks[i:i + n]
        return []

    def example(self, ways: tuple[str, ...] = (), only: bool = False) -> str:
        """A change of the part that the sentence names, or of one that this machine has: `ways` first ("10 mm wider"), then others unless `only`."""
        if not self.hint:
            return ""
        said = self.spoken()
        if said:
            name = the(" ".join(said))
            gears = [p for p in self.named(said) if "teeth" in p.params]
            gear = gears[0] if len({self.res.values[p.id]["teeth"] for p in gears}) == 1 else None      # not one number for a pinion and its gear
            more = ["10 mm longer", "10 mm bigger", "10 mm wider", *([f"{int(self.res.values[gear.id]['teeth']) + 2} teeth"] if gear else []), "2 mm thicker", "from aluminium", "red"]
            for way in [*ways, *(() if only else more)]:
                if self.works(text := f"make {name} {way}"):
                    return text
            if only:
                return ""
        made = self.made()
        made.sort(key=lambda p: 0 if p.p.template == "wheel" else 1 if p.heads & {"arm", "finger", "lever", "boom"} else 2 if p.p.template == "mounting_plate" or p.shape == "box" else 3)
        for way in [*ways, *(() if only else (None, "10 mm longer"))]:
            for p in made[:8]:
                if way is None and p.p.template != "wheel":
                    continue
                for name in _names(p, self):
                    if self.works(text := f"make {the(name)} " + (way or number((float(self.res.values[p.id]["diameter"]) // 10 + 1) * 10) + " mm")):
                        return text
        if only:
            return ""
        idea = next(iter(suggest(self.spec)), "")
        return idea[:1].lower() + idea[1:]

    def eg(self, before: str = ", for example ", ways: tuple[str, ...] = (), only: bool = False) -> str:
        got = self.example(ways, only)
        return f"{before}“{got}”" if got else ""

    def changes(self) -> str:
        return f"This box changes sizes, materials and colours{self.eg()}."

    def told(self, rest: str) -> str:
        """"wheels red" as something to do: "make the wheels red"."""
        words = rest.split()
        named = bool(words) and any(_one(words[0]) in p.words for p in self.parts)
        return " ".join(["make", *["the"] * named, *words])

    def answer(self) -> str:
        """What a question is told: that nothing changes for it, and how to say the change that it may mean."""
        t = "That reads as a question, so nothing was changed. "
        m = QUESTION.match(self.text)
        rest = re.sub(r"\bbe\b ?", "", self.text[m.end():]).strip() if m else self.text
        do = re.search(r"\b(?:make|set|change|paint|turn|carry|hold)\b.*", self.text)      # "how do i make the wheels 100 mm"
        for x in (self.text, self.told(rest), do[0] if do else self.text):
            if self.works(x):
                return t + f"To change it, say “{x}”."
            if self.hint and (same := read(self.spec, x, hint=False)).status == "same":      # "is the deck petg": so it is
                return t + same.why
        if self.hint and (out := self.facts()):
            return t + out
        if out := self.ratio():
            return t + out
        if re.search(r"\b(?:heavy|weighs?|weight|mass|light)\b", self.text):
            t += "The weight is at the bottom left of the view. "
        if re.search(r"\bcolou?rs\b", self.text):
            t += f"The colours FORGE has are {paint.listed()}. "
        if re.search(r"\bmaterials\b", self.text):
            t += f"The materials FORGE has are {_materials()}. "
        return t + self.changes()

    def facts(self) -> str:
        """"what size are the wheels", "what is the deck made of", "how long is the arm": it is known, so it is told."""
        asked = set(re.findall(r"[a-z]+", self.text))
        found = [p for p in self.named(self.spoken()) if p.p.template]
        if not found or not asked & {"what", "which", "how", "whats"}:
            return ""
        p = found[0]
        if asked & {"made", "material", "plastic", "metal"}:
            return f"{the(p.name, True)} is made of {MATERIALS[p.p.made_of]['name']}."
        if not asked & {"size", "big", "large", "long", "wide", "thick", "tall", "high", "small", *NOUNS}:
            return ""
        vals, sizes = self.res.values[p.id], {}
        for n in ("diameter", "length", "width", "height", "thickness"):
            if (k := p.size(n, vals)) and k not in sizes:
                sizes[k] = f"{amount(vals[k], definition(p.p, k)[1])} in {n}"
        return f"{the(p.name, True)} is {_list(list(sizes.values()))}." if sizes else ""

    def typo(self) -> str:
        """The sentence with one misspelt word put right, if code is sure of it then."""
        known = {x for p in self.parts for w in p.words for x in (w, w + "s", _MANY.get(w, w))} | {*SIZE_WORDS, *NEUTRAL, *COLOUR_WORDS, *UNITS, *COLOUR_ASKS, "aluminium", "nylon", "petg"}
        for w in re.findall(r"[a-z]{4,}", self.text):
            if w not in known:
                for near in difflib.get_close_matches(w, sorted(known), 2, 0.8):
                    if self.works(text := re.sub(rf"\b{w}\b", near, self.text)):
                        return f"FORGE's code couldn't place “{w}”. Did you mean “{text}”?"
        return ""

    def elsewhere(self) -> str:
        """The sentence is about the machine's job, in words that code doesn't read: how to say it, or where that number is."""
        d = self.res.spec.duty
        if d is None or self.spoken():
            return ""
        for rx, key in ((r"friction", "friction"), (r"efficiency", "efficiency"), (r"acceleration", "accel_m_s2")):
            if re.search(rf"\b(?:{rx})\b", self.text) and hasattr(d, key):
                return f"This box doesn't change the {DUTY[key][0]}. That number is under “What it has to do”, in the panel of the machine."
        kg = lambda: (d.payload_kg or 0.1) * 2      # noqa: E731
        for rx, key, say in ((r"open(?:s|ing)?|wider", "open_deg", lambda: f"open to {number(min(d.open_deg + 10, 120))} degrees"),
                             (r"torque", "load_torque_ncm", lambda: f"load torque {number(d.load_torque_ncm + 10)} Ncm"),
                             (r"fast(?:er)?|slow(?:er)?|speed|drive|go", "speed_m_s", lambda: f"go {number((d.speed_m_s or 0.1) * 2)} m/s"),
                             (r"slope|ramp|climb|steep(?:er)?", "slope_deg", lambda: f"climb a {number((d.slope_deg or 5) * 2)} degree slope"),
                             (r"carry|hold|lift|grip|payload|load|kg|weight", "payload_kg", lambda: f"{'carry' if d.kind == 'wheeled_base' else 'hold'} {number(kg())} kg")):
            if re.search(rf"\b(?:{rx})\b", self.text) and hasattr(d, key) and self.works(say()):
                return f"FORGE's code reads the {DUTY[key][0]} like this: “{say()}”."
        return ""

    def geared(self) -> Reading | None:
        """"make it 3:1", "change the gear ratio to 4": the teeth of the driven gear, with the motor's gear as it is."""
        d = self.res.spec.duty
        n = r"(\d*\.?\d+)"
        start = r"(?:(?:make|set|change) )?(?:it |the )?(?:(?:gear )?(?:ratio|reduction) )?(?:to |of )?"
        m = d is not None and d.kind == "gear_drive" and (re.fullmatch(rf"{start}{n} ?(?::|to) ?1", self.text) or
                                                          re.fullmatch(rf"(?:(?:make|set|change) )?(?:the )?(?:gear )?(?:ratio|reduction) (?:to |of )?{n}", self.text))
        if not m or "teeth" not in self.res.values[d.pinion] or "teeth" not in self.res.values[d.gear] or f"{d.gear}.teeth" in self.res.driven:
            return None
        small, now, teeth = self.res.values[d.pinion]["teeth"], self.res.values[d.gear]["teeth"], float(m[1]) * self.res.values[d.pinion]["teeth"]
        pinion, gear = (the(self.res.spec.part(i).name or i) for i in (d.pinion, d.gear))
        if teeth < 1 or abs(teeth - round(teeth)) > 1e-6:
            near = max(1, round(teeth))
            raise _Unsure(f"With {small} teeth on {pinion}, {number(float(m[1]))} to 1 isn't a whole number of teeth" + (
                f". The nearest is “make {gear} {near} teeth”." if self.works(f"make {gear} {near} teeth") else "."))
        teeth = round(teeth)
        if teeth == now:
            return Reading("same", why=f"The gear ratio is {number(float(m[1]))} to 1 already.")
        return Reading("sure", f"{d.gear}: teeth={teeth}", refs=[f"{d.gear}.teeth"], note=f"{number(float(m[1]))} to 1: {teeth} teeth on {gear} and {small} on {pinion}.")

    def torque(self) -> Reading | None:
        """"load torque 100 Ncm", in N·cm or N·m."""
        d = self.res.spec.duty
        m = d is not None and hasattr(d, "load_torque_ncm") and re.fullmatch(
            r"(?:(?:set|change|make) )?(?:the )?(?:load |output )?torque(?: to| of)? (\d*\.?\d+) ?(n ?[·*.-]? ?(?:cm|m))", self.text)
        if not m:
            return None
        v = round(float(m[1]) * (1 if m[2].endswith("cm") else 100), 6)
        if abs(d.load_torque_ncm - v) < 1e-9:
            return Reading("same", why=f"The load torque is {amount(v, 'N·cm')} already.")
        return Reading("sure", f"duty load_torque_ncm={v:.12g}", refs=["duty.load_torque_ncm"])

    def ratio(self) -> str:
        """The gear ratio isn't a size of a part: it follows from the teeth."""
        d = self.res.spec.duty
        if d is None or d.kind != "gear_drive" or not re.search(r"\bratio\b|\d ?(?::|to) ?1\b", self.text) or "teeth" in self.text:
            return ""
        a, b = (self.res.values[i].get("teeth") for i in (d.pinion, d.gear))
        if not a or not b:
            return ""
        big = self.res.spec.part(d.gear)
        out = f"The gear ratio follows from the teeth: {b} on {the(big.name or big.id)} and {a} on {the(self.res.spec.part(d.pinion).name or d.pinion)} make {number(b / a)} to 1."
        want = re.search(r"\d*\.?\d+", self.text)
        teeth = a * float(want[0]) if want else 0
        say = f"make {the(big.name or big.id)} {{}} teeth"
        if want and self.works(say.format(number(teeth))):
            return out + f" For {number(float(want[0]))} to 1, say “{say.format(number(teeth))}”."
        return out + (f" Change the teeth, for example “{say.format(b + 2)}”." if self.works(say.format(b + 2)) else "")

    def no_change(self) -> str:
        """There is no number in it, no material and no colour: what is missing."""
        if not self.hint:
            return ""
        words = re.findall(r"[a-z]+", self.text)
        if re.search(r"\b(?:two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)\b", self.text) and "times" not in words:
            return "Write the number in digits, like 100."
        if words and words[0] in ("remove", "delete", "add", "attach", "drop"):
            return "FORGE's code can't add or remove parts. " + self.changes()
        if out := self.elsewhere():
            return out
        if not set(words) & SIZE_WORDS:
            return "FORGE's code couldn't read that as a change. " + self.changes()
        how = next((w for w in words if w in MORE), "") or {"small": "smaller", "short": "shorter", "thin": "thinner", "narrow": "narrower", "thick": "thicker", "wide": "wider",
                                                             "tall": "taller", "long": "longer"}.get(next((w for w in words if w in SIZE_WORDS and w not in NOUNS), ""), "bigger")
        way = f"{2 if MORE[how][1] == 'thickness' else 10} mm {how}"
        if not self.spoken():
            return "Say which part and how much" + (self.eg(ways=(way,), only=True) or self.eg()) + "."
        said = re.sub(rf"\b{how}\b", way, self.text, count=1)
        if said != self.text and self.works(said):
            return f"Say how much, for example “{said}”."
        if out := self.eg(ways=(way,), only=True):
            return f"Say how much{out}."
        # no amount would do: the reason is the one that a sentence with an amount gets
        return _strict(self.spec, f"make {the(' '.join(self.spoken()))} {way}").why or "Say how much, in mm."

    # ---------------------------------------------------------------- the parts it names
    def made(self) -> list[_Part]:
        return [p for p in self.parts if p.p.template]

    def unknown(self, words: list[str]) -> _Unsure:
        known = {w for p in self.parts for w in p.words}
        names = []
        for p in self.made():
            n = re.sub(r"\s+\d+$", "", p.name)
            if n.lower() not in [x.lower() for x in names]:
                names.append(n)
        listed = _list([the(n).removeprefix("the ") for n in names[:8]]) + (" and more" if len(names) > 8 else "")
        if not words:
            return _Unsure(f"Say which part. This machine has: {listed}.")
        words = [w for w in words if w not in ("the", "my")] or words
        if not self.hint:
            return _Unsure("Not read.")
        if out := self.elsewhere():
            return _Unsure(out)
        if set(words) <= IT:
            named = [re.sub(r"\b(?:the )?(?:whole |entire )?(?:" + "|".join(sorted(IT)) + r")\b", the(n), self.text, count=1) for p in self.made()[:8] for n in _names(p, self)]
            wheels = [x for x in named if "wheel" in x]
            say = next((x for x in [*wheels, *named] if self.works(x)), "")
            return _Unsure("Say which part" + (f", for example “{say}”" if say else self.eg()) + ".")
        if "and" in words or set(words) & set(COLOUR_WORDS):
            return _Unsure(f"One change at a time, please{self.eg()}.")
        odd = [w for w in words if _one(w) not in known]
        what = " ".join(odd or words)
        if odd and self.named([w for w in words if w not in odd and w not in NOUNS]):
            return _Unsure(f"FORGE's code couldn't place “{what}”. It reads one part and one size at a time{self.eg(', like ')}.")
        return _Unsure(f"FORGE's code couldn't place “{what}”. It reads one part and one size at a time. The parts here: {listed}.")

    def named(self, words: list[str]) -> list[_Part]:
        return [p for p in self.parts if p.called(words)]

    # ---------------------------------------------------------------- what the machine has to do
    def duty(self, v: float, unit: str, w: list[str]) -> Reading | None:
        d = self.res.spec.duty
        s = " ".join(w)
        start = r"(?:(?:set|change|make) )?(?:the )?"
        does = r"(?:(?:make|let) it |it (?:should|must|has to|needs to) )?"
        if d is None:
            # an arm with no job yet: a load to hold, or a tilt, gives it the arm's duty (arm.py checks its motors against it)
            from . import arm
            new = None
            if unit in KG and (re.fullmatch(start + r"(?:payload|load)(?: mass| weight)?(?: to| of)? #", s) or re.fullmatch(does + r"(?:carry|hold|lift) #", s)):
                new = ("payload_kg", round(v * KG[unit], 6))
            elif unit == "°" and (re.fullmatch(start + r"tilt(?: to| of)? #", s) or re.fullmatch(does + r"(?:tilt|tip)(?: it)?(?: by| to)? #", s)):
                new = ("tilt_deg", round(v, 6))
            if new is None or not arm.like(self.res.spec):
                return None
            return Reading("sure", f"duty arm {new[0]}={new[1]:.12g}", refs=["duty.kind", "duty.payload_kg", "duty.tilt_deg"])
        carry = {"wheeled_base": "carry", "gripper": "hold|grip|lift", "arm": "carry|hold|lift"}.get(d.kind)
        key = None
        if unit in KG and hasattr(d, "payload_kg"):
            if re.fullmatch(start + r"(?:payload|load)(?: mass| weight)?(?: to| of)? #", s) or carry and re.fullmatch(
                    rf"(?:(?:make|let) it |it (?:should|must|has to|needs to) )?(?:{carry}) #", s):
                key, v = "payload_kg", v * KG[unit]
        elif unit == "°" and hasattr(d, "tilt_deg"):
            if re.fullmatch(start + r"tilt(?: to| of)? #", s) or re.fullmatch(does + r"(?:tilt|tip)(?: it)?(?: by| to)? #", s):
                key = "tilt_deg"
        elif unit == "°" and hasattr(d, "slope_deg"):
            if re.fullmatch(start + r"(?:slope|ramp)(?: angle)?(?: to| of)? #", s) or re.fullmatch(r"(?:(?:make|let) it |it (?:should|must|has to|needs to) )?climb (?:a )?#(?: (?:slope|ramp))?", s):
                key = "slope_deg"
        elif unit == "°" and hasattr(d, "open_deg"):
            if re.fullmatch(start + r"opening(?: to| of)? #", s) or re.fullmatch(does + r"open(?: the fingers| it)?(?: to)? #", s):
                key = "open_deg"
        elif unit == "m/s" and hasattr(d, "speed_m_s"):
            if re.fullmatch(start + r"speed(?: to| of)? #", s) or re.fullmatch(r"(?:(?:make|let) it |it (?:should|must|has to|needs to) )?(?:drive|go|run) (?:at )?#", s):
                key = "speed_m_s"
        elif unit in MM and hasattr(d, "object_width") and (re.fullmatch(start + r"object(?: width)?(?: to| of)? #(?: wide)?", s) or
                                                            re.fullmatch(does + r"(?:hold|grip|pick up) (?:an? )?#(?: wide)? object", s)):
            key, v = "object_width", v * MM[unit]
        if key is None:
            return None
        v, have = round(v, 6), getattr(d, key)
        if abs(have - v) < 1e-9:
            return Reading("same", why=f"The {DUTY[key][0]} is {amount(v, DUTY[key][1])} already.")
        return Reading("sure", f"duty {key}={v:.12g}", refs=[f"duty.{key}"], note=f"Each finger opens by {amount(v, '°')}." if key == "open_deg" else "")

    # ---------------------------------------------------------------- another material
    def material(self) -> Reading | None:
        hits = [(m, x) for rx, m in MATERIAL if (x := rx.search(self.text))]
        if not hits:
            if re.search(r"\b(?:steel|metal|plastic)\b", self.text) and not re.search(r"\d", self.text):
                kinds = [m["name"].split(",")[0] for k, m in MATERIALS.items() if k.startswith(("steel", "ss"))]
                raise _Unsure(f"Say which material exactly, for example {_list(kinds, 'or')}." if "steel" in self.text else "Say which material exactly, for example PETG or aluminium.")
            if x := NO_MATERIAL.search(self.text):
                soft = " TPU 95A is the flexible one." if x[0] in ("rubber", "silicone") and "tpu" in MATERIALS else ""
                why = f"FORGE has no {'wood' if x[0] == 'wooden' else x[0]}. The materials it has are {_materials()}.{soft}"
                left = [w for w in re.findall(r"[a-z]+|\d+", self.text.replace(x[0], " ", 1)) if w not in {*NEUTRAL, *EVERY, "print", "build", "the", "my", "from", "of", "out", "in", "to", "material"}]
                raise (_Refused if not left or set(left) <= IT or self.named(left) else _Unsure)(why)
            return None
        if len(hits) > 1:
            raise _Unsure("That names more than one material. One change at a time, please.")
        mat, x = hits[0]
        left = " ".join([self.text[:x.start()], "@", self.text[x.end():]]).split()
        s = re.sub(r"^(?:make|set|change|build|print) ", "", " ".join(left))
        s = re.sub(r" (?:(?:out )?of|from|in|to|into|material(?: to)?) @$| @$", "", s) if s.endswith("@") else s
        words = _tokens(s) if "@" not in s else []
        if "@" in s:
            raise _Unsure(f"FORGE's code reads one part and one material at a time{self.eg(', like ', ('from ' + x[0],))}.")
        words = [w for i, w in enumerate(words) if w not in ("the", "my")]
        every = bool(set(words) & EVERY)
        phrase = [w for w in words if w not in EVERY]
        found, note = self.named(phrase), ""
        if not found and phrase and set(phrase) <= WHOLE and paint.printed(mat):      # "print everything in PLA": what is machined stays so
            found = [p for p in self.made() if paint.printed(p.p.made_of)]
            kept = [p for p in self.made() if p not in found]
            note = f"{_list([the(p.name, i == 0) for i, p in enumerate(kept[:4])])} stay{'s' * (len(kept) == 1)} as {'it is' if len(kept) == 1 else 'they are'}: not printed." if kept else ""
        elif not found:
            raise self.unknown(phrase)
        if any(not p.p.template for p in found):
            raise _Unsure(f"{the(found[0].name, True)} is a bought part, so its material can't be changed.")
        if found and not note and not set(phrase) <= WHOLE:
            self.which(found, phrase, every)
            self.enough(found, phrase, "both" in words)
        todo = [p for p in found if p.p.made_of != mat]
        name = MATERIALS[mat]["name"]
        if not todo and not found:
            raise _Unsure("This machine has no printed parts.")
        if not todo:
            return Reading("same", why=f"{self.call(found)} {'is' if len(found) == 1 else 'are'} made of {name} already.")
        return Reading("sure", "\n".join(f"{p.id}: {mat}" for p in todo), refs=[f"{p.id}.material" for p in todo], note=note)


    # ---------------------------------------------------------------- the colour of printed parts
    def paint(self) -> Reading | None:
        """"make the wheels green", "paint the arm blue", "green wheels please", "wheels in red", "change the colour of the deck to black",
        "make it red", "red wheels and a black deck". None when the sentence is not about a colour; an answer only when every word is placed."""
        try:
            return self.paint_it()
        except _Bare as e:
            raise _Unsure(str(e))

    def paint_it(self) -> Reading | None:
        toks = re.findall(r"[a-z]+|\d+(?:\.\d+)?|\S", re.sub(r"(?<=[a-z])-(?=[a-z])", " ", self.text.replace("'", " ")))
        hue = lambda t: t in COLOUR_WORDS or t in OTHER_COLOURS      # noqa: E731
        if not (any(hue(t) for t in toks) or set(toks) & COLOUR_ASKS) or set(toks) & NOT_COLOUR or any(not t[0].isalnum() for t in toks):
            return None
        if any(t[0].isdigit() and not any(t in p.words and set(toks[:i][-1:]) & p.raw for p in self.parts) for i, t in enumerate(toks)):      # "spacer 1" is a name
            return None
        # "change the red deck": the colour may only say which part is meant
        if (i := next((i for i, t in enumerate(toks) if i and hue(t) and toks[i - 1] in ("the", "my") and toks[i + 1:]), 0)) and set(toks[:i]) & {*ASKED, "coloured", "colored"} and sum(map(hue, toks)) == 1:
            say = " ".join(["make", *toks[i - 1:i], *toks[i + 1:], toks[i]])
            raise _Unsure("That could be the colour it has or the colour it should get." + (f" To give it that colour, say “{say}”." if self.works(say) else ""))
        # one colour for everything named, or one colour for each of the things said: "red wheels and a black deck"
        cut = [[]]
        for t in toks:
            if t == "and" and sum(map(hue, toks)) > 1:
                cut.append([])
            else:
                cut[-1].append(t)
        said: list[tuple[str, list[str]]] = []
        for words in cut:
            hues = [w for w in words if hue(w)]
            if not hues:
                raise _Unsure("Say each colour with its part, like “red wheels and a black deck”." if len(cut) > 1 else f"Say which colour. FORGE has: {paint.listed()}.")
            if len(hues) > 1:
                raise _Unsure("That names more than one colour for the same thing. One colour at a time, please.")
            shade = [w for w in words if w in SHADES]
            if hues[0] in OTHER_COLOURS or shade:
                raise _Refused(f"FORGE can't print “{' '.join(w for w in words if w == hues[0] or w in SHADES and w != 'ish')}”: the colours it has are {paint.listed()}.")
            said.append((COLOUR_WORDS[hues[0]], [w for w in words if w != hues[0]]))
        done: list[tuple[str, list[_Part]]] = []
        for colour, words in said:
            every = bool(set(words) & EVERY)
            # "finger a" is a name, "the finger a red colour" isn't
            words = [w for i, w in enumerate(words) if w not in PAINT_FILLER or w == "it" or
                     w == "a" and i and words[max(i - 2, 0)] not in ("the", "my", *EVERY) and self.named([words[i - 1], "a"])]
            core = [w for w in words if w != "it" and w not in EVERY and w != "and"]
            if every:
                core = [w for w in core if w not in ("part", "parts")]
            if (not core and (every or "it" in words)) or core and set(core) <= WHOLE:
                found = self.made()
                if not found:
                    raise _Unsure("This machine has no parts that FORGE makes.")
            else:
                # "the wheels and the arm" are two parts of one colour
                found = []
                for piece in " ".join(w for w in words if w != "it" and w not in EVERY).split(" and "):
                    ws = piece.split()
                    if not ws:
                        continue
                    got = self.named(ws)
                    if not got and {_one(w) for w in ws} & HARDWARE:      # screws are chosen by FORGE, not parts of the machine
                        if not set(toks) & ASKED:
                            raise _Bare("Screws and other hardware are bought, so they come as they come. To colour a part FORGE makes, say “paint the wheels black”.")
                        raise _Refused(f"{the(' '.join(ws), True)} {'is' if len(ws) == 1 and _one(ws[0]) == ws[0] else 'are'} bought, so they come as they come: only parts FORGE makes have a colour to choose.")
                    if not got:
                        raise self.unplaced(ws)
                    if any(not p.p.template or p.p.bought_from for p in got):
                        if not set(toks) & ASKED and not every:
                            raise _Bare("A bought part comes as it comes. To colour a part FORGE makes, say “paint the wheels black”.")
                        bought = [p for p in got if not p.p.template or p.p.bought_from]
                        raise _Refused(f"{self.call(bought)} {'is a bought part' if len(bought) == 1 else 'are bought parts'}, so {'it comes' if len(bought) == 1 else 'they come'} as "
                                       f"{'it comes' if len(bought) == 1 else 'they come'}: only parts FORGE makes have a colour to choose.")
                    self.which(got, ws, every)
                    self.enough(got, ws)
                    found += [p for p in got if p not in found]
                if not found:
                    raise _Unsure("Say which part. " + self.listing())
            self.enough(found, [], "both" in words)
            done.append((colour, found))
        for i, (colour, found) in enumerate(done):
            if twice := next((p for c, other in done[:i] if c != colour for p in other if p in found), None):
                raise _Unsure(f"That names two colours for {the(twice.name)}. One change at a time, please.")
        lines: list[str] = []
        refs: list[str] = []
        kept: list[_Part] = []
        shown: list[_Part] = []
        for colour, found in done:
            for p in found:
                if not paint.printed(p.p.made_of):
                    kept += [p] * (p not in kept)
                    continue
                shown.append(p)
                if p.p.color != colour and f"{p.id}.color" not in refs:
                    lines.append(f"{p.id}: color={colour}")
                    refs.append(f"{p.id}.color")
        if not shown:
            raise _Refused(f"{the(kept[0].name, True)} is {MATERIALS[kept[0].p.made_of]['name']}, which is machined, not printed, so it stays bare metal. Only printed parts come in colours.")
        if not lines:
            return Reading("same", why=f"{self.call(shown)} {'is' if len(shown) == 1 else 'are'} {done[0][0]} already.")
        note = f"{_list([the(p.name, i == 0) for i, p in enumerate(kept)])} stay{'s' * (len(kept) == 1)} bare metal: not printed, so no colour." if kept else ""
        return Reading("sure", "\n".join(lines), refs=refs, note=note)

    def listing(self) -> str:
        names: list[str] = []
        for p in self.made():
            n = re.sub(r"\s+\d+$", "", p.name)
            if n.lower() not in [x.lower() for x in names]:
                names.append(n)
        return "This machine has: " + _list([the(n).removeprefix("the ") for n in names[:8]]) + (" and more" if len(names) > 8 else "") + "."

    def unplaced(self, words: list[str]) -> _Unsure:
        known = {w for p in self.parts for w in p.words}
        odd = [w for w in words if _one(w) not in known]
        return _Unsure(f"FORGE's code couldn't place “{' '.join(odd or words)}”. {self.listing()}")

    # ---------------------------------------------------------------- which parts
    @staticmethod
    def many(words: list[str], every: bool) -> bool:
        return every or any(_one(w) != w for w in words)

    def which(self, found: list[_Part], words: list[str], every: bool) -> None:
        if len(found) > 1 and not self.many(words, every):
            names = [p.name for p in found]
            short = _list([the(n) for n in names[:6]], "or")
            raise _Unsure(f"There are {len(found)} parts it could be: {short}. Say which, or “all”.")

    @staticmethod
    def enough(found: list[_Part], words: list[str], both: bool = False) -> None:
        """"The gears" or "both" of what is there once: not what the visitor has in mind."""
        if len(found) == 1 and (both or any(_one(w) != w and w not in found[0].raw for w in words)):
            raise _Unsure(f"There is only {the(found[0].name)} here. Say it without “both” or the plural.")

    @staticmethod
    def call(found: list[_Part]) -> str:
        return f"All {len(found)} of them" if len(found) > 3 else _list([the(p.name, i == 0) for i, p in enumerate(found)])

    # ---------------------------------------------------------------- one size of a part
    def root(self, p: _Part, param: str) -> tuple[str, bool]:
        """The value that decides this one: itself, or the one it copies. Not sure when FORGE works it out or it's a bought part's."""
        ref, moved = f"{p.id}.{param}", False
        for _ in range(len(self.res.driven) + 1):
            rule = self.res.driven.get(ref)
            if rule is None:
                break
            to = str(rule["to"]).strip()
            if not re.fullmatch(r"[a-z]\w*\.[a-z]\w*", to):
                reads = [self.say_ref(r) for r in rule["reads"]]
                raise _Unsure(f"FORGE works out {self.say_ref(f'{p.id}.{param}')}" + (f" from {_list(list(dict.fromkeys(reads))[:4])}" if reads else "")
                              + ", so it can't be set by itself" + (". Change what it follows." if self.free(ref, set()) else ", and those come from bought parts."))
            ref, moved = to, True
        owner = self.res.spec.part(ref.split(".")[0])
        if owner is None or not owner.template:
            raise _Unsure(f"{self.say_ref(f'{p.id}.{param}', True)} follows {self.say_ref(ref)}, which is fixed: that is a bought part.")
        return ref, moved

    def free(self, ref: str, seen: set[str]) -> bool:
        """Something that this value is worked out from can be changed: not all of it comes from bought parts."""
        rule = self.res.driven.get(ref)
        if rule is None:
            return bool(self.res.spec.part(ref.split(".")[0]).template)
        return any(self.free(r, seen | {ref}) for r in rule["reads"] if r not in seen)

    def say_ref(self, ref: str, first: bool = False) -> str:
        pid, _, param = ref.partition(".")
        p = self.res.spec.part(pid)
        return f"{'The' if first else 'the'} {size_name(p, param, self.res.values[pid])[0]} of {the(p.name or p.id)}"

    def change(self, v: float | None, unit: str, w: list[str], factor: float | None = None) -> Reading:
        at = w.index("#") if "#" in w else None
        sign, what, rel, verb = 0, None, None, None
        words = list(w)
        if words and (words[0] in NEUTRAL or words[0] in VERBS or words[0] == "add"):
            verb = words.pop(0)
        if words.count("to") > 1 or words.count("by") > 1:
            raise self.unknown(words)
        k = words.index("#") if at is not None else None
        before = words[:k] if k is not None else words
        to, by = "to" in before, bool(before) and before[-1] == "by"
        if "by" in words and not by or to and by:
            raise self.unknown([x for x in words if x != "#"])
        compare = [x for x in words if x in MORE]
        if len(compare) > 1:
            raise _Unsure("That is more than one change. One size at a time, please.")
        if verb in VERBS:
            sign, what = VERBS[verb]
        if compare:
            s2, w2 = MORE[compare[0]]
            if verb in VERBS:
                raise _Unsure("Say it once, for example “make it 20 mm longer”.")
            sign, what = s2, w2
        adj = [x for x in words if x in ADJECTIVES]
        if len(adj) > 1 or adj and compare:
            raise _Unsure("That is more than one size. One at a time, please.")
        if adj:
            if what:
                raise _Unsure("That is more than one size. One at a time, please.")
            what = ADJECTIVES[adj[0]]
            if k is not None and words.index(adj[0]) != k + 1 and adj[0] != "across":
                raise self.unknown([x for x in words if x != "#"])
        if factor is None:
            if verb == "add":
                after = words[k + 1:] if k is not None else []
                if before or after[:1] != ["to"] or sign:
                    raise _Unsure("FORGE's code reads “add” like this: “add 10 mm to the length of the arm”.")
                sign, rel = 1, True
            elif compare:
                i = words.index(compare[0])
                if i == k + 1 and not to and not by:                    # 20 mm longer
                    rel = True
                elif i < k and by and i == k - 2:                       # longer by 20 mm
                    rel = True
                elif i < k and to:                                      # longer, to 120 mm
                    rel = False
                else:
                    raise _Unsure("That could mean “to” or “by”. Say “20 mm longer”, or “120 mm long”.")
            elif verb in VERBS:
                if by == to:
                    raise _Unsure(f"Say “{verb} … by” or “{verb} … to”, so that it's clear which.")
                rel = by
            elif by:
                raise _Unsure("Say whether it gets bigger or smaller, for example “20 mm longer”.")
            else:
                rel = False
            if unit == "%" and not rel:
                raise _Unsure("Say “20% longer” or “20% shorter”, or the size in mm.")
        # every word that is left is the part's name, or the name of one of its sizes
        drop = {"#", "the", "my", "to", "by", *compare, *adj}
        rest: list[str] = []
        for i, x in enumerate(words):
            if x in drop:
                continue
            if x == "of" and (i and words[i - 1] in (*NOUNS, "size", "teeth") or words[i + 1:i + 2] == ["#"]):
                continue
            if x == "in" and words[i + 1:i + 2] and words[i + 1] in NOUNS:
                continue
            if x == "a" and words[i + 1:i + 2] and words[i + 1] in NOUNS:
                continue
            rest.append(x)
        every = bool(set(rest) & EVERY)
        rest = [x for x in rest if x not in EVERY]
        if "size" in rest and what is None:
            rest.remove("size")
            what = "size"
        if unit == "teeth":
            if what:
                raise self.unknown(rest)
            what = "teeth"
        return self.resolve_size(rest, every, what, v, unit, sign, rel, factor)

    def resolve_size(self, rest: list[str], every: bool, what: str | None, v: float | None, unit: str, sign: int, rel: bool | None, factor: float | None) -> Reading:
        ways: dict[str, set[str]] = {}
        phrase: list[str] = []
        blind: list[_Part] = []
        for p in self.parts:
            names: dict[tuple[str, ...], str | None] = {(): None, **p.labels()}
            vals = self.res.values[p.id]
            for n in NOUNS:
                if (n,) not in names:
                    names[(n,)] = p.size(n, vals) if p.p.template else None
            for label, param in names.items():
                for i in range(len(rest) - len(label) + 1) if label else [0]:
                    if tuple(rest[i:i + len(label)]) != label:
                        continue
                    left = rest[:i] + rest[i + len(label):]
                    if not p.called(left):
                        continue
                    if not label:
                        got = p.size(what, vals) if what and what != "teeth" and p.p.template else "teeth" if what == "teeth" and "teeth" in p.params else None
                        if what is None and p.p.template == "wheel" and factor is None:
                            got = "diameter"                # a wheel is called by its diameter
                    else:
                        last = (param or "").split("_")[-1]
                        got = param if what in (None, "size", last) or what == "short" and last in ("length", "height") \
                            or param == (p.size(what, vals) if p.p.template else None) else None
                    phrase = left
                    if got:
                        ways.setdefault(p.id, set()).add(got)
                    elif p not in blind:
                        blind.append(p)
        found = [p for p in self.parts if p.id in ways]
        if not found:
            if blind:
                p = blind[0]
                if not p.p.template:
                    raise _Unsure(f"{the(p.name, True)} is a bought part: it comes in the size it has.")
                sizes = [size_name(p.p, k, self.res.values[p.id])[0] for k in p.params if k in ("length", "width", "height", "thickness", "diameter", "teeth", "face_width", "base_length", "upright_height")]
                raise _Unsure(f"Say which size of {the(p.name)}" + (f": {_list(sizes, 'or')}." if sizes else "."))
            raise self.unknown([x for x in rest if x not in NOUNS])
        if any(p.id not in ways and p.p.template for p in blind) or any(len(x) > 1 for x in ways.values()):
            raise _Unsure("That could be more than one size. Say which, for example “length” or “width”.")
        many = self.many(phrase, every)
        if many and len(found) == 1 and (every or not set(phrase) & found[0].raw - {_one(w) for w in phrase}):
            raise _Unsure(f"There is only {the(found[0].name)} here. Say it without “all” or the plural.")
        roots: dict[str, bool] = {}
        for p in found:
            ref, moved = self.root(p, next(iter(ways[p.id])))
            roots[ref] = roots.get(ref, True) and moved
        if len(roots) > 1:
            self.which(found, phrase, every)
        lines, refs, notes = [], [], []
        for ref, moved in roots.items():
            pid, param = ref.split(".")
            part = self.res.spec.part(pid)
            d = next(x for x in TEMPLATES[part.template].params if x.name == param)
            have = float(self.res.values[pid][param])
            called = definition(part, param)
            if factor is not None:
                new = have * factor
            elif unit == "%":
                new = have * (1 + sign * v / 100)
            else:
                allowed = {"mm": MM, "°": {"°": 1.0}}.get(d.unit or "", {"teeth": 1.0} if param == "teeth" else {})
                if unit and unit not in allowed:
                    raise _Unsure(f"{self.say_ref(ref, True)} isn't measured in {unit}.")
                step = v * (allowed[unit] if unit else 1.0)
                new = have + sign * step if rel else step
            new = round(new, 4)
            if d.kind == "int":
                if abs(new - round(new)) > 1e-9:
                    raise _Unsure(f"{self.say_ref(ref, True)} has to be a whole number.")
                new = int(round(new))
            if new <= 0:
                return Reading("refused", why=f"{self.say_ref(ref, True)} is {amount(have, called[1])}, so nothing would be left of it.")
            if sign and not rel and factor is None and (new - have) * sign < 0:
                raise _Unsure(f"{self.say_ref(ref, True)} is {amount(have, called[1])} now, so {amount(new, called[1])} would go the other way.")
            if abs(new - have) < 1e-9:
                continue
            lines.append(f"{pid}: {param}={new:.12g}")
            refs.append(ref)
            if moved and len(found) == 1:
                notes.append(f"{self.say_ref(f'{found[0].id}.{next(iter(ways[found[0].id]))}', True)} follows {self.say_ref(ref)}, so FORGE changed that one, and both are the same.")
        if not lines:
            ref = next(iter(roots))
            part = self.res.spec.part(ref.split(".")[0])
            return Reading("same", why=f"{self.say_ref(ref, True)} is {amount(self.res.values[part.id][ref.split('.')[1]], definition(part, ref.split('.')[1])[1])} already.")
        return Reading("sure", "\n".join(lines), refs=refs, note=" ".join(notes))

    def read(self) -> Reading:
        if not self.text:
            raise _Unsure("Say what to change.")
        if self.question:
            raise _Question(self.answer() if self.hint else "")
        if re.search(r"\b(?:is|are)\b", self.text):                                   # "the deck is red" may be what the visitor sees
            say = self.told(re.sub(r"\b(?:is|are)(?: made)?\b", "", self.text))
            if self.works(say):
                raise _Unsure(f"That says how it is, not what to change. To change it, say “{say}”.")
        if found := self.material():
            return found
        if found := self.paint():
            return found
        if found := self.geared() or self.torque():
            return found
        toks = _tokens(self.text)
        toks = _tokens(re.sub(r"\b(?:should|must|has to|needs to) be\b|\bto be\b", "to", " ".join(toks)))
        twice = {"double": 2.0, "halve": 0.5}.get(toks[0]) if toks else None
        if twice and not any(NUM.fullmatch(t) for t in toks):                       # double the length of the arm
            return self.change(None, "", toks[1:], twice)
        said = " ".join(toks)
        m = re.search(r"\b(twice|half|(?:two|three|four|\d*\.?\d+) times) as (long|wide|thick|tall|big|large)\b", said) \
            or re.search(r"\b(twice|half|double) (?:the|its|their) (size|length|width|height|thickness|diameter)\b", said)
        if m:
            rest = said.replace(m[0], "size" if m[2] in ("big", "large") else m[2]).split()
            if not any(NUM.fullmatch(t) for t in rest):
                return self.change(None, "", rest, TIMES.get(m[1]) or float(m[1].split()[0]))
        if out := self.ratio():
            raise _Unsure(out)
        v, unit, w = _amount(toks)
        if found := self.duty(v, unit, w):
            return found
        if unit == "%" and re.search(r"\b(?:slope|ramp|climb)\b", self.text) and self.works("climb a 10 degree slope"):
            raise _Unsure("Give the slope in degrees, for example “climb a 10 degree slope”.")
        if unit in KG:
            load = next((x for x in (f"{do} {number(v)} {unit}" for do in ("carry", "hold")) if self.works(x)), "")
            if load and re.search(r"\b(?:carry|hold|lift|grip|payload|load)\b", self.text):
                raise _Unsure(f"FORGE's code reads the load like this: “{load}”.")
            raise _Unsure("The weight of a part can't be set: it follows from its sizes and its material." + (f" For the load, say “{load}”." if load else ""))
        return self.change(v, unit, w)


# ------------------------------------------------------------------------------------------ why a size can't be, in plain words
def _wrong(s: _Sentence, r: Resolved) -> str:
    """What is wrong with a machine whose sizes don't hold: "the front skid would be too short". "" when it can't be said in words."""
    found: dict[str, list[str]] = {}                     # what would be wrong → the parts that would be so
    for t, d in r.driven.items():
        pid, name = t.split(".", 1)
        p = r.spec.part(pid)
        lim = TEMPLATES[p.template].param(name) if p.template else None
        if lim is None or lim.kind not in ("float", "int") or not isinstance(d["value"], (int, float)):
            continue
        side = 0 if lim.min is not None and d["value"] < lim.min else 1 if lim.max is not None and d["value"] > lim.max else None
        if side is not None:
            told = SMALL_LARGE.get(size_name(p, name, s.res.values[pid])[0])
            found.setdefault("too " + (told or ("small", "large"))[side], []).append(the(p.name or pid) if told else s.say_ref(t))
    if found:
        what, names = next(iter(found.items()))
        return f"{_list(names) if len(names) < 4 else _list([*names[:2], 'others'])} would be {what}"
    pid, _, rule = r.errors[0].partition(": ") if r.errors else ("", "", "")
    p = s.res.spec.part(pid)
    rule = rule.split(" (set by a link")[0].rstrip(".").replace(" — ", "; ")
    if "undercut" in rule:
        rule = "with so few teeth, each one would be cut thin at its root"
    return f"{the(p.name or pid)} couldn't be made: {rule[:1].lower() + rule[1:]}" if p and rule else ""


def _too_far(s: _Sentence, out: Reading, errors: list[str]) -> Reading:
    """The refusal of a size that the machine can't have: which part would be wrong, because of what, and how far the size can go."""
    raw = errors[0].removeprefix("Line 1: ").split(" (set by a link")[0].rstrip(".") + "."
    if (job := re.fullmatch(r"duty (\w+)=([\d.]+)", out.answer)) and (lim := re.search(r"(less|greater) than (or equal to )?([\d.]+)", raw)) and job[1] in DUTY:
        name, unit = DUTY[job[1]]
        far = f"{'larger' if lim[1] == 'less' else 'smaller'} than" if lim[2] else f"{amount(float(lim[3]), unit)} or {'more' if lim[1] == 'less' else 'less'}"
        return Reading("refused", why=f"The {name} can't be {amount(float(job[2]), unit)}. It can't be {far}{' ' + amount(float(lim[3]), unit) if lim[2] else ''}.")
    sizes = [re.fullmatch(r"([a-z]\w*): (\w+)=(-?[\d.]+)", x) for x in out.answer.split("\n")]
    if not all(sizes):
        return Reading("refused", why=raw)
    pid, param, asked = sizes[0][1], sizes[0][2], float(sizes[0][3])
    d = TEMPLATES[s.res.spec.part(pid).template].param(param)
    ref, have, unit = f"{pid}.{param}", float(s.res.values[pid][param]), definition(s.res.spec.part(pid), param)[1]
    less = asked < have

    @lru_cache(maxsize=None)
    def at(v: float) -> Resolved:
        spec = s.res.spec.model_dump()
        for p in spec["parts"]:
            p["params"] |= {m[2]: int(v) if d.kind == "int" else v for m in sizes if m[1] == p["id"]}
        return resolve(spec)

    if at(asked).ok:                                     # it isn't the sizes that stand in the way
        return Reading("refused", why=raw)
    itself = d.min is not None and asked < d.min or d.max is not None and asked > d.max
    wrong = "" if itself else _wrong(s, at(asked))
    if not itself and not wrong:
        return Reading("refused", why=raw)
    noun = "number of teeth" if param == "teeth" else size_name(s.res.spec.part(pid), param, s.res.values[pid])[0]
    size_of = f"{noun} of {the(s.res.spec.part(pid).name or pid)}"
    why = f"The {size_of} can't be {amount(asked, unit)}." if itself else f"With the {size_of} at {amount(asked, unit)}, {wrong}."
    # how far it can go: the last step that holds on the way to what was asked. Told only when what lies beyond it fails too
    stop, step = time.monotonic() + SUGGEST_S, 0.1 if unit == "mm" else 1.0
    sign, whole = (1, math.floor) if less else (-1, math.ceil)
    good, bad = whole(round(have / step, 6)), whole(round(asked / step, 6))
    size = lambda n: round(n * step, 6)                  # noqa: E731
    if (good - bad) * sign > 0 and at(size(good)).ok and not at(size(bad)).ok:
        while abs(good - bad) > 1 and time.monotonic() < stop:
            mid = (good + bad) // 2
            good, bad = (mid, bad) if at(size(mid)).ok else (good, mid)
        far = round(asked / step)
        beyond = {round(bad + (far - bad) * k / 4) for k in range(1, 4)} | {far // 2 if less else far * 2}
        if abs(good - bad) == 1 and not any(at(size(n)).ok for n in beyond if (bad - n) * sign > 0):
            about = "about " if d.kind != "int" and at(size(good - 0.1 * sign)).ok else ""
            limit = d.min if less else d.max
            because = "" if not itself or size(good) == limit else _wrong(s, at(size(bad)))
            why += f" {'It' if itself else 'The ' + noun} can't be {'smaller' if less else 'larger'} than {about}{amount(size(good), unit)} here" + (f", because {because}." if because else ".")
    return Reading("refused", why=why, detail="" if itself else raw)


def read(spec: dict, sentence: str, hint: bool = True) -> Reading:
    """What one sentence asks of this machine, if ordinary code can tell for certain. Without `hint`, it is read as it stands, and no other
    sentence is looked for to offer. With it, a sentence that can't be read as it stands is read in simpler words, or piece by piece."""
    out = _strict(spec, sentence, hint)
    if hint and out.status == "unsure" and not out.question:
        return _loosely(spec, sentence) or out
    return out


# ------------------------------------------------------------------------------------------ the same thing in simpler words, and two changes in one sentence
_N = r"\d+/\d+|\d*\.?\d+"
_U = r"mm|cm|m|in|inch|inches|\""
SIMPLER = [(re.compile(a), b) for a, b in (
    (r"\bteh\b", "the"), (r" [-–—]+ ", ", "), (r"(^|, |but |and )(?:just|only) (?=(?:make|set|change|paint|print)\b)", r"\1"),
    (r"\b(?:beefier|sturdier|chunkier|stiffer|stronger)\b", "thicker"),                                      # by an amount that is told
    (rf"^(?:make )?(?:the )?({'|'.join(MORE)}) ([a-z ]+?),? (?:to |say |like |about |around |maybe )((?:{_N}) ?(?:{_U}))$", r"make the \2 \1 to \3"),
    (r"\b(?:pls|plz)\b", ""), (r"^(?:hey|hi|hello|lets|let's)\b[ ,]*", ""), (r"\b(?:for me|if possible|if you can|instead)$", ""),
    (r" than (?:it is|they are|it was|they were|before|now)(?: now)?$", ""),
    (rf"\b({'|'.join(MORE)}),? (?:like|about|around|roughly|maybe|say|at) (?=(?:{_N}))", r"\1 to "),          # wider, like 25 mm
    (rf",? \b(?:about|around|roughly|maybe|like|exactly) (?=(?:{_N}))", " "),
    (rf"^(?:replace|swap|switch|upgrade) (?:the |my )?([a-z ]+?) (?:with|to|for|by) (?:the |a )?((?:{_N}) ?(?:{_U}|teeth)) (?:\1|ones?)$", r"make the \1 \2"),
    (rf"^(?:replace|swap|switch|upgrade) (.+?) (?:with|to|for|by) (?=(?:{_N}) ?(?:{_U}|teeth)\b)", r"make \1 "),
    (r"^(.+?) (?:should|must|needs to|has to|have to|need to|ought to) have (?=.*\d)", r"make \1 "), (r"^(?:give|let) (.+?) (?:have )?(?=\d+ teeth$)", r"make \1 "))]
KEEP = re.compile(r"(?:(?:don'?t|do not|without|never) (?:change|changing|touch|touching|move|moving|resize|resizing)|keep|leave|not) (.+?)(?: (?:the same|as (?:it is|they are|is)|alone|unchanged))?")
REST = re.compile(r"(?:(?:keep|leave) )?(?:everything else|the rest|the others?|all else)(?: (?:stays?|stay|remains?|unchanged|alone|the same|as (?:it is|they are|is)|should|must|can|to))*")
NO_PIECES = re.compile(r"\b(?:if|unless|except|or|so that|instead of|as (?:long|wide|big|thick|tall) as the)\b")
BETWEEN = re.compile(r"(?:,|;)? (?:and then|and also|and|but|then|plus) |(?<!\d)[,;] | ?; |(?<=\d), (?=[a-z])| (?=without (?:chang|touch|mov|resiz)ing )")
MOST_PIECES = 4


def _amount_for(s: _Sentence) -> tuple[str, str]:
    """"make the wheels bigger" with an amount in it, and what to tell: 10 mm, or 2 mm for a thickness. ("", "") when that isn't what is missing."""
    more = [w for w in re.findall(r"[a-z]+", s.text) if w in MORE]
    if len(more) != 1 or re.search(r"\d|\b(?:than|as|much|twice|half|double|times)\b", s.text) or not s.spoken():
        return "", ""
    much = f"{2 if MORE[more[0]][1] == 'thickness' else 10} mm"
    plain = re.sub(r"\b(?:a (?:little|bit|little bit|lot)|slightly|somewhat|way) ", "", s.text)
    return re.sub(rf"\b{more[0]}\b", f"{much} {more[0]}", plain, count=1), f"You didn't say how much {more[0]}, so FORGE took {much}."


def _piece(spec: dict, text: str, about: str = "") -> tuple[Reading, str]:
    """One change, read strictly: as it stands, for the part the sentence was about, or with an amount that FORGE chose and tells."""
    out = _strict(spec, text, hint=False)
    if out.status != "unsure" or out.question:
        return out, text
    tries = [text]
    if about:                                              # "it" is the machine
        tries.append(f"make {the(about) if about != 'it' else about} " + re.sub(r"^(?:make|set|change|paint) (?:it|them|its|their)?\b ?|^(?:it|them) ", "", text))
    for x in tries:
        got = _strict(spec, x, hint=False)
        if got.status != "unsure":
            return got, x
        try:
            amounted, tell = _amount_for(_Sentence(spec, x, False))
        except _Unsure:
            continue
        if amounted and (got := _strict(spec, amounted, hint=False)).status == "sure":
            got.note = " ".join(x for x in (got.note, tell) if x)
            return got, x
    return out, text


def _pieces(text: str) -> list[list[str]]:
    """The ways to cut a sentence into changes, the finest first. "The pinion and the gear" may be one piece."""
    at = [m.span() for m in BETWEEN.finditer(text)][:MOST_PIECES - 1]
    cuts = sorted(range(1, 2 ** len(at)), key=lambda n: -n.bit_count())
    out = []
    for n in cuts:
        here, start = [], 0
        for i, (a, b) in enumerate(at):
            if n >> i & 1:
                here.append(text[start:a].strip())
                start = b
        out.append([*here, text[start:].strip()])
    return [x for x in out if all(x)]


def _sized(text: str) -> list[str]:
    """"make the deck 200 by 140 mm": its length and its width, and with a third number its thickness."""
    m = re.fullmatch(rf"(?:(?:make|set|change|resize) )?(.+?)(?: to| be)? ({_N}) ?({_U})? ?(?:by|x|×) ?({_N}) ?({_U})?(?: ?(?:by|x|×) ?({_N}) ?({_U})?)?", text)
    if not m or re.search(r"\d", re.sub(r"\b[a-z]+ \d\b", "", m[1])):
        return []
    unit = m[7] or m[5] or m[3] or "mm"
    return [f"make {m[1]} {n} {u or unit} {way}" for n, u, way in ((m[2], m[3], "long"), (m[4], m[5], "wide"), (m[6], m[7], "thick")) if n]


def _loosely(spec: dict, sentence: str) -> Reading | None:
    """A sentence that isn't read as it stands: in simpler words, with an amount, or as two to four changes made together. Every piece is read
    by `_strict`, so each is as certain as a sentence of its own; what FORGE chose itself is said in the note. None when it can't be read so either."""
    try:
        s = _Sentence(spec, sentence, False)
    except _Unsure:
        return None
    text = s.text
    for rx, to in SIMPLER:
        text = re.sub(r" +", " ", rx.sub(to, text)).strip(" ,")
    if not text or s.question:
        return None
    stop = time.monotonic() + 2 * SUGGEST_S
    if text != s.text or not BETWEEN.search(text):
        got, said = _piece(spec, text)
        if got.status != "unsure":
            return _strict(spec, said) if got.status == "refused" else got
    if out := _aim(s):
        return Reading("unsure", why=out)
    if NO_PIECES.search(text):
        return None
    both = _sized(text)
    ways = [both] if both else _pieces(text)
    told: Reading | None = None
    for pieces in ways:
        if time.monotonic() > stop:
            break
        got = _together(spec, pieces)
        if got.status != "unsure":
            return got
        told = told or (got if got.why else None)
    return told


def _together(spec: dict, pieces: list[str]) -> Reading:
    """Several changes as one: all of them, or none."""
    about, kept, reads, lost, rest = "", [], [], [], False
    for text in (x for y in pieces for x in (_sized(y) or [y])):
        if REST.fullmatch(text):                           # "everything else stays": only what is named may change
            rest = True
            continue
        if m := KEEP.fullmatch(text):                      # "don't change the pinion": held against what the others change
            parts = _Sentence(spec, m[1], False)
            found = parts.named([w for w in re.findall(r"[a-z]+|\d+", parts.text) if w not in ("the", "my")])
            if not found:
                lost.append(text)
            kept += found
            continue
        got, said = _piece(spec, text, about)
        if got.status == "refused":
            return _strict(spec, said)                     # the same, with its reason in plain words
        if got.status == "unsure":
            lost.append(text)
            continue
        reads.append((got, said))
        about = " ".join(_Sentence(spec, said, False).spoken()) or about or ("it" if re.match(r"(?:make|paint) it\b", said) else "")
    if lost:
        if not reads and not kept:
            return Reading("unsure")
        why = _strict(spec, lost[0]).why
        return Reading("unsure", why=(f"FORGE's code can read “{reads[0][1]}”, but not “{lost[0]}”" if reads else f"FORGE's code can't read “{lost[0]}”") + ", so nothing was changed."
                       + (f" {why}" if why and len(why) < 200 else ""))
    sure = [r for r, _ in reads if r.status == "sure"]
    if not sure:
        return reads[0][0] if reads else Reading("unsure")
    refs = [x for r in sure for x in r.refs]
    if len(set(refs)) != len(refs):
        return Reading("unsure")                           # the same thing twice: the strict reading says what is wrong
    lines = [x for r in sure for x in r.answer.split("\n")]
    job = [x.removeprefix("duty ") for x in lines if x.startswith("duty ")]        # one line for what the machine has to do
    lines = [x for x in lines if not x.startswith("duty ")] + (["duty " + " ".join(job)] if job else [])
    out = Reading("sure", "\n".join(lines), refs=refs, note=" ".join(dict.fromkeys(r.note for r in sure if r.note)))
    out = _held(spec, out, None)
    if (kept or rest) and out.status == "sure":
        from . import own_edit

        moved = {k.split(".")[0] for k in own_edit.difference(spec, own_edit.apply(spec, out.answer))["values"]}
        if rest:
            kept = [*kept, *(p for p in _Sentence(spec, "x", False).parts if p.id not in {x.split(".")[0] for x in refs})]
        if held := next((p for p in kept if p.id in moved), None):
            return Reading("unsure", why=f"{the(held.name, True)} can't stay as it is: that change sets it, or it follows what changes. Nothing was changed.")
    return out


def _aim(s: _Sentence) -> str:
    """What someone wants from the machine, in words that name no size: which change gives it."""
    d, words = s.res.spec.duty, set(re.findall(r"[a-z]+", s.text))
    if words & {"swap", "replace", "exchange", "upgrade"} and {_one(w) for w in words} & HARDWARE:
        what = next(w for w in re.findall(r"[a-z]+", s.text) if _one(w) in HARDWARE)
        s.hint = True
        return f"{the(what, True)} {'are' if _one(what) != what else 'is'} bought, and this box can't change {'them' if _one(what) != what else 'it'} for another kind. " + s.changes()
    if d is None or d.kind != "gear_drive" or re.search(r"\d", s.text) or s.spoken() or not words & {"torque", "speed", "faster", "slower", "fast", "slow", "stronger", "strong", "power", "powerful"}:
        return ""
    a, b = (s.res.values[i].get("teeth") for i in (d.pinion, d.gear))
    if not a or not b:
        return ""
    quick = bool(words & {"faster", "fast"} or words & {"speed"} and words & {"more", "double", "increase", "raise", "higher", "up"} or words & {"torque", "power"} and words & {"less", "halve", "reduce"} or words & {"twice", "double"} and words & {"speed"})
    by = 2 if words & {"twice", "double"} or words & {"half", "halve"} else 0
    aim = f" {'Twice' if quick else 'Half'} the speed takes {number(b / a / by if quick else b / a * by)} to 1. A step that way:" if by else ""
    whole = math.ceil(b / a) - 1 if quick else math.floor(b / a) + 1
    if whole < 1 or _strict(s.spec, f"make it {whole}:1", hint=False).status != "sure":
        return ""
    return f"The gear ratio decides that: it is {number(b / a)} to 1 now, and a {'lower' if quick else 'higher'} one turns {'faster with less' if quick else 'slower with more'} torque.{aim} {'say' if aim else 'Say'} “make it {whole}:1”."


def _strict(spec: dict, sentence: str, hint: bool = True) -> Reading:
    """The sentence as it stands: every word accounted for, one change."""
    try:
        s = _Sentence(spec, sentence, hint)
    except _Unsure as e:
        return Reading("unsure", why=str(e))
    try:
        out = s.read()
    except _Refused as e:
        return Reading("refused", why=str(e))
    except _Question as e:
        return Reading("unsure", why=str(e), question=not WISH.match(s.text))
    except _Unsure as e:
        return Reading("unsure", why=(s.typo() if hint else "") or str(e) or s.no_change())
    return _held(spec, out, s if hint else None) if out.status == "sure" else out


def _held(spec: dict, out: Reading, s: _Sentence | None) -> Reading:
    """The reading, or why it can't be. With `s`, a size that can't be is explained."""
    # what it is about to do, held against what it said it would do: the two are worked out in different ways
    from . import own_edit

    try:
        values = own_edit.difference(spec, own_edit.apply(spec, out.answer))
    except ValueError as e:
        errors = getattr(e, "errors", None)
        return _too_far(s, out, errors if isinstance(errors, list) and errors else [str(e)]) if s else Reading("refused", why=re.sub(r"^Line \d+: ", "", str(e)))
    done = {k for k, x in values["values"].items() if x["how"] == "set"}
    if done != set(out.refs) or values["new"] or values["gone"] or values["rules"]["new"] or values["rules"]["gone"]:
        return Reading("unsure", why="FORGE's code couldn't tell for certain what that changes.")
    return out


# ------------------------------------------------------------------------------------------ what one could ask for here
def _phrase(p: _Part) -> list[str | None]:
    """[the plural of its last word, that word, its name]: the plural only when `read` takes it back to that word ("boxes",
    never "boxs"), and first only when several parts are called by that word ("the wheels"; one box is "the box")."""
    head = re.sub(r"\s+\S$", "", p.name.lower()).split()[-1]
    many = next((m for m in (_MANY.get(head), head + ("es" if re.search(r"(?:s|x|z|ch|sh)$", head) else "s")) if m and _one(m) == head), None)
    return [many, head, p.name.lower()]


def _names(p: _Part, s: _Sentence) -> list[str]:
    many, head, name = _phrase(p)
    return [n for n in ([head, name] if len(s.named([head])) == 1 else [many, head, name]) if n]


def suggest(spec: dict, model: bool = False) -> list[str]:
    """Two or three changes that fit this machine, in words that `read` is sure of. With the model on, the last is one for the model.
    No new one is tried after SUGGEST_S: this runs in the web server's own process, and a machine can have 40 parts."""
    stop = time.monotonic() + SUGGEST_S
    try:
        res = resolve(spec)
        s = _Sentence(spec, "x")
    except (_Unsure, ValueError):
        return []
    out: list[str] = []

    def offer(p: _Part, how: str) -> bool:
        for name in _names(p, s):
            if time.monotonic() > stop:
                return False
            text = how.format(name)
            got = read(spec, text, hint=False)
            if got.status == "sure" and len(text) <= 48:
                out.append(text)
                return True
        return False

    made = s.made()
    for p in made:                                          # what rolls, reaches or turns
        if p.p.template == "wheel":
            d = float(res.values[p.id]["diameter"])
            if offer(p, "Make the {} " + number((d // 10 + 1) * 10) + " mm"):
                break
    moving = [p for p in made if p.heads & {"arm", "finger", "lever", "boom"}]
    d = res.spec.duty
    gripper = d is not None and d.kind == "gripper"
    for p in moving[:1]:
        offer(p, "Make the {} 2 mm thicker" if gripper else "Make the {} 20 mm longer")      # a longer finger grips less, and a warning comes
    if d is not None and d.kind == "gear_drive" and (p := next((p for p in made if p.id == d.gear), None)) and "teeth" in res.values[d.pinion] and "teeth" in p.params:
        small = res.values[d.pinion]["teeth"]
        offer(p, f"Make the {{}} {small * (int(res.values[d.gear]['teeth'] // small) + 1)} teeth")                       # the next whole ratio
    flat = [p for p in made if p not in moving and (p.p.template == "mounting_plate" or p.shape == "box")]
    flat.sort(key=lambda p: -float(res.values[p.id]["length"]) * float(res.values[p.id]["width"]))
    for p in flat:
        if offer(p, "Make the {} 10 mm longer"):
            break
    if d is not None and getattr(d, "payload_kg", 0) > 0:
        # more, up to what small motors carry; past that, less: a machine that can't hold 1 kg isn't asked to hold 2
        kg = d.payload_kg * (2 if d.payload_kg * 2 <= {"wheeled_base": 2, "arm": 1}.get(d.kind, 0) else 0.5)
        text = ("Hold " if d.kind in ("gripper", "arm") else "Carry ") + (f"{number(kg)} kg" if kg >= 1 else f"{number(kg * 1000)} g")
        if read(spec, text, hint=False).status == "sure":
            out.append(text)
    elif d is None or d.kind == "arm":       # an arm with no load yet: one to hold at its tool end
        if time.monotonic() <= stop and read(spec, "Hold 200 g", hint=False).status == "sure":
            out.append("Hold 200 g")
    if len(out) < 2:
        for p in sorted(flat or made, key=lambda p: p.p.made_of == "al6061"):
            if offer(p, "Make the {} from aluminium"):
                break
    if model and (flat or moving):
        head = _phrase((moving or flat)[0])
        out = [*out[:2], f"Make the {head[1] if len(s.named([head[1]])) == 1 else head[0] or head[2]} sturdier"]
    return out[:3]
