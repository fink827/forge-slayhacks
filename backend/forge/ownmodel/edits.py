"""Changes to a machine in plain words, and the lines of shorthand that make them: written by code, from a seed.

    propose(spec, facts, rng) -> Edit(request, answer, ops, claims, facts)

`spec` is the machine on screen, `answer` the lines that change (systems/own_edit.py reads them), `ops` what has to be different
on the built machine and by how much, `claims` the numbers of the request with their places in it, `facts` what is true of the new
machine besides (factory.py's kind). verify_edits.py builds both machines and measures the ops; nothing here has been checked.

What a request leaves open has one answer, the same each time, so that it can be learned:
    longer, bigger, thicker ...   x 1.25        shorter, smaller ...   x 0.8
    a bit, slightly               x 1.1                                x 0.9
    much, a lot                   x 1.5                                x 0.6
    sturdier, stiffer             thickness x 1.5
    a bigger plate                length and width
    right / left                  along the plate's length, + / - (x of the plate it stands on)
    a new part without sizes      the sizes the factory gives it (arm 80 x 20 x 10, disc 60 x 8, wheel 60 x 15 ...)
    a second motor next to it     50 mm to the right
Sizes keep their old text with a sum behind it (length=90+20), so nothing has to be worked out. Inches stay a product: 1.5*25.4.

Ordinary code, no model. Uses only the nouns of words.py and the facts of factory.py.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from ..systems import own_edit, shorthand
from ..systems.graph import resolve
from . import words as W

FIRST_SEED = 5_000_000
HOLE = {"M3": 3.4, "M4": 4.5, "M5": 5.5}
SO = "stepperonline_17hs19_2004s1"
OPEN, MID, SHUT = "\ue000", "\ue001", "\ue002"
MARKED = re.compile(f"{OPEN}(\\d+){MID}([^{SHUT}]*){SHUT}")


class No(Exception):
    """This change doesn't go with this machine: another one is drawn."""


@dataclass
class Edit:
    kinds: list[str]
    request: str
    answer: str
    ops: list[dict[str, Any]]
    claims: list[dict[str, Any]]
    facts: list[dict[str, Any]]

    def to_json(self) -> dict[str, Any]:
        return dict(self.__dict__)


def f(v: float) -> str:
    return f"{round(v, 4):g}"


# ------------------------------------------------------------------------------------------ one person's way of writing
TOO = {"length": ("short", "long"), "width": ("narrow", "wide"), "thickness": ("thin", "thick"), "height": ("short", "tall"), "diameter": ("small", "big")}


class Say:
    """Units, spacing and the numbers said so far, each marked so that its place in the finished text is known."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.unit = rng.choices(["mm", "cm", "inch"], [80, 12, 8])[0]
        self.gap = rng.choice([" ", " ", ""])
        self.inch = rng.choice(["inch", "in", '"', "inches"])
        self.terse = rng.random() < 0.2
        self.claims: list[dict[str, Any]] = []

    def pick(self, *ways: str) -> str:
        return self.rng.choice(ways)

    def chance(self, p: float) -> bool:
        return self.rng.random() < p

    def mark(self, text: str, value: float, kind: str) -> str:
        self.claims.append({"kind": kind, "value": value})
        return f"{OPEN}{len(self.claims) - 1}{MID}{text}{SHUT}"

    def length(self, mm: float) -> tuple[str, str]:
        """(as it is said, as the answer writes it)."""
        q = mm / 25.4
        if self.unit == "inch" and abs(q * 4 - round(q * 4)) < 1e-6 and q >= 0.25:
            q = round(q * 4) / 4
            word = '"' if self.inch == '"' else " " + (self.inch if self.inch == "in" else "inch" if q <= 1 or self.inch == "inch" else "inches")
            return self.mark(f(q) + word, mm, "mm"), f"{f(q)}*25.4" if q != 1 else "25.4"
        if self.unit == "cm" and mm >= 10:
            return self.mark(f(mm / 10) + self.gap + "cm", mm, "mm"), f(mm)
        return self.mark(f(mm) + self.gap + "mm", mm, "mm"), f(mm)

    def size(self, lo: float, hi: float, step: float = 5) -> float:
        """A size between the limits on this person's grid."""
        if self.unit == "inch" and hi >= 12.7:
            q = [k / 4 for k in range(1, 80) if lo <= k * 6.35 <= hi and (k % 2 == 0 or k < 8)]
            if q:
                return round(self.rng.choice(q) * 25.4, 4)
        a, b = -int(-lo // step), int(hi // step)
        if b < a:
            raise No("no size between the limits")
        k = [x * step for x in range(a, b + 1)]
        tens = [x for x in k if x % 10 == 0]
        return round(self.rng.choice(tens if tens and step >= 5 and self.rng.random() < 0.6 else k), 4)

    def finish(self, text: str) -> tuple[str, list[dict[str, Any]]]:
        text = re.sub(r"\s+", " ", text).replace(" ,", ",").replace(" .", ".").replace("..", ".").strip()
        roll = self.rng.random()
        if roll < 0.7 and not self.terse:
            text = re.sub(r"(^|[.!?] )([a-z])", lambda m: m[1] + m[2].upper(), text)
            text = re.sub(r"\bi\b(?=[ '])", "I", text)
        elif roll > 0.9:
            text = text.lower()
        out, claims, at = "", [], 0
        for m in MARKED.finditer(text):
            out += text[at:m.start()]
            claims.append({"text": m[2], "at": [len(out), len(out) + len(m[2])]} | self.claims[int(m[1])])
            out += m[2]
            at = m.end()
        return out + text[at:], claims


# ------------------------------------------------------------------------------------------ what the sizes are called
@dataclass(frozen=True)
class Dim:
    key: str                            # what it is measured as (verify.size)
    param: str                          # the parameter that sets it
    noun: str
    adj: tuple[str, ...]                # 90 mm ...
    more: tuple[str, ...]
    less: tuple[str, ...]
    grow: str = ""                      # verbs, where there is one
    shrink: str = ""
    step: float = 5
    low: float = 5
    high: float = 400


LEN = dict(noun="length", adj=("long",), more=("longer",), less=("shorter",), grow="lengthen", shrink="shorten")
WID = dict(noun="width", adj=("wide",), more=("wider",), less=("narrower",), grow="widen", shrink="narrow")
THI = dict(noun="thickness", adj=("thick",), more=("thicker",), less=("thinner",), step=1)
HIG = dict(noun="height", adj=("tall", "high"), more=("taller", "higher"), less=("shorter", "lower"))
DIA = dict(noun="diameter", adj=("in diameter", "across"), more=("bigger", "larger", "bigger in diameter"), less=("smaller", "smaller in diameter"))
PLATE = (Dim("length", "length", **LEN, low=50), Dim("width", "width", **WID, low=40), Dim("thickness", "thickness", **THI, low=3, high=16))
DIMS: dict[str, tuple[Dim, ...]] = {
    "plate": PLATE,
    "arm": (Dim("length", "length", **LEN, low=35, high=220), Dim("width", "width", **(WID | {"step": 1}), low=12, high=40), Dim("thickness", "height", **THI, low=4, high=20)),
    "finger": (Dim("length", "length", **LEN, low=60, high=130), Dim("width", "width", **(WID | {"step": 1}), low=11, high=20)),
    "block": (Dim("length", "length", **LEN, low=25, high=120), Dim("width", "width", **WID, low=15, high=80), Dim("height", "height", **HIG, low=12, high=80)),
    "disc": (Dim("diameter", "diameter", **DIA, low=25, high=200), Dim("thickness", "height", **THI, low=4, high=20)),
    "wheel": (Dim("diameter", "diameter", **DIA, low=35, high=180), Dim("width", "width", **(WID | {"step": 1}), low=8, high=30)),
    "post": (Dim("height", "height", **HIG, low=15, high=160), Dim("diameter", "diameter", **(DIA | {"more": ("thicker", "bigger in diameter"), "less": ("thinner",), "step": 1}), low=8, high=20)),
    "angle": (Dim("upright_height", "upright_height", **HIG, low=20, high=120), Dim("width", "width", **WID, low=15, high=80), Dim("thickness", "thickness", **THI, low=3, high=10)),
    "bracket": (Dim("thickness", "thickness", **THI, low=3, high=8),),
    "shaft": (Dim("length", "height", **LEN, low=30, high=320),),
    "gear": (Dim("face_width", "face_width", **(WID | {"step": 1, "more": ("wider", "thicker"), "less": ("narrower", "thinner"), "adj": ("wide", "thick")}), low=5, high=16),),
    "drum": (Dim("diameter", "diameter", **DIA, low=12, high=150), Dim("height", "height", **HIG, low=6, high=120)),
    "motor": (Dim("body_length", "body_length", **(LEN | {"step": 1}), low=20, high=70),),
}
KIND = {"base": "plate", "plate": "plate", "lower": "plate", "upper": "plate", "middle": "plate", "deck": "plate", "top_deck": "plate", "cover": "plate",
        "arm": "arm", "block": "block", "disc": "disc", "wheel": "wheel", "post": "post", "leg": "post", "spacer": "post", "angle": "angle",
        "bracket": "bracket", "shaft": "shaft", "gear": "gear", "pinion": "gear", "motor": "motor", "finger": "finger", "bearing": "bearing",
        "support": "support", "skid": "skid", "drum": "drum"}
CALLED = {"base": ["base plate", "base", "plate", "bottom plate"], "plate": ["plate", "mounting plate", "base plate", "panel"], "lower": ["bottom plate", "lower plate", "base plate"],
          "upper": ["top plate", "upper plate"], "middle": ["middle plate"], "deck": ["deck", "platform", "base plate"], "top_deck": ["top deck", "upper deck"],
          "cover": ["lid", "cover", "cover plate"], "arm": ["arm", "arm", "lever", "bar"], "block": ["block", "block", "box"], "disc": ["disc", "disk", "turntable", "platter", "round plate"],
          "wheel": ["wheel"], "post": ["spacer", "standoff", "post", "pillar"], "leg": ["leg", "leg", "foot"], "spacer": ["spacer", "standoff", "post"],
          "angle": ["bracket", "angle bracket", "L-bracket"], "bracket": ["motor bracket", "bracket", "motor mount", "L-bracket"], "shaft": ["shaft", "axle", "rod"],
          "gear": ["big gear", "larger gear", "driven gear"], "pinion": ["pinion", "small gear"], "motor": ["motor", "motor", "stepper", "stepper motor"],
          "finger": ["finger"], "bearing": ["bearing", "ball bearing"], "support": ["bearing bracket", "bearing support"], "skid": ["skid"],
          "drum": ["drum"]}
WHERE = {"upper": ("top", "upper"), "middle": ("middle",)}
# the other words that a part gets as its id (words.NOUNS) → the word of KIND it stands for; it is called by its own word first
ALIAS = {"foot": "leg", "standoff": "post", "pillar": "post", "column": "post", "axle": "shaft", "rod": "shaft", "bar": "arm", "lever": "arm", "panel": "plate", "tray": "plate",
         "shelf": "plate", "tier": "plate", "round_plate": "disc", "disk": "disc", "turntable": "disc", "platter": "disc", "box": "block",
         **{x: "drum" for x in ("pulley", "collar", "hub", "knob", "spool", "cylinder", "roller")}}
# what tells two parts of one kind apart, when the id says it: upper_plate → the top plate
SIDE = {"upper": ("upper", "top"), "top": ("top", "upper"), "lower": ("lower", "bottom"), "bottom": ("bottom", "lower"), "middle": ("middle",), "second": ("second",), "base": ("base",),
        "side": ("side",), "standing": ("standing", "upright"), "upright": ("upright", "vertical"), "vertical": ("vertical", "upright"), "wall": ("wall",), "mounting": ("mounting",), "elbow": ("elbow",)}


@dataclass
class Item:
    """One part, or a group the machine treats as one (leg_*, the two wheels)."""
    ids: list[str]
    stem: str                           # leg, upper_motor ...
    what: str                           # the word of KIND it goes by
    kind: str
    star: str | None                    # leg_* when the text can say it so
    names: list[str] = field(default_factory=list)      # what only this item is called
    own: str = ""                       # its id's own word, where `what` is another: pillar, where what is post
    first: str = ""                     # what stands before the word in its id: upper

    @property
    def n(self) -> int:
        return len(self.ids)


def plural(noun: str) -> str:
    head, _, tail = noun.rpartition(" ")
    return (head + " " if head else "") + {"foot": "feet", "box": "boxes", "shelf": "shelves"}.get(tail, tail + "s")


class Scene:
    """The machine on screen: its items and what each can be called without being mistaken for another."""

    def __init__(self, spec: dict[str, Any], facts: list[dict[str, Any]]):
        self.spec, self.facts = spec, facts
        self.w = shorthand._Writer(spec)
        self.res = resolve(spec)
        self.part = {p.id: p for p in self.w.s.parts}
        self.view = own_edit.view(spec).split("\n")
        self.said = {pid: self.w.settings(p) for pid, p in self.part.items()}
        self.ground = self.w.s.ground or self.w.ids[0]
        self.on = {}                                          # part → (the interface that holds it, its own)
        for m in self.w.s.mates:
            self.on.setdefault(m.b.split(".")[0], (m.a, m.b))
        self.items = self._items()
        self._names()

    def _items(self) -> list[Item]:
        groups = self.w.groups()
        out, done = [], set()
        for pid in self.part:
            if pid in done:
                continue
            stem = pid[:-2] if pid.endswith("_1") and pid[:-1] in groups else None
            if stem:
                ids = [f"{stem}_{i}" for i in range(1, groups[stem + "_"] + 1)]
                star = stem + "_*"
            elif (m := re.fullmatch(r"(.*)_(l|a|front)", pid)) and (other := m[1] + {"l": "_r", "a": "_b", "front": "_rear"}[m[2]]) in self.part:
                ids, stem, star = [pid, other], m[1], None
            else:
                ids, stem, star = [pid], re.sub(r"_\d+$", "", pid), None
            if len({(self.part[i].template, self.part[i].hardware, self.part[i].made_of) for i in ids}) > 1 or any(x in done for x in ids):
                ids, star = [pid], None
            done |= set(ids)
            word = next((k for k in sorted({**KIND, **ALIAS}, key=len, reverse=True) if stem == k or stem.endswith("_" + k)), None)
            if word:
                what = ALIAS.get(word, word)
                out.append(Item(ids, stem, what, KIND[what], star, own=word.replace("_", " ") if word in ALIAS else "", first=stem[:-len(word)].strip("_")))
        return out

    def _names(self) -> None:
        two = {"upper", "top_deck", "cover"} & set(self.part)
        for it in self.items:
            names = list(CALLED[it.what]) if it.what != "drum" or not it.own else []
            if it.own:
                names = [it.own] * 3 + names
            if two and it.what in ("base", "plate"):
                names = ["bottom plate", "lower plate"] if "upper" in two else ["base plate", "base"]
            if it.what == "deck" and "top_deck" in self.part:
                names = ["main deck", "lower deck", "bottom deck"]
            if it.what == "gear" and it.n > 1:
                names = ["gear"]
            same = [x for x in self.items if x.what == it.what]
            if len(same) > 1:
                first, others = it.first, [x.first for x in same if x is not it]
                if "upper" in self.part and not it.own and (first in WHERE or not first) and all(x.first in (*WHERE, "") for x in same):
                    names = [f"{w} {n}" for n in names for w in (WHERE.get(first) or ("lower", "bottom"))]
                elif first in SIDE and first not in others:
                    nouns = [it.own] if it.own else [n for n in CALLED[it.what] if " " not in n][:2]
                    names = [f"{w} {n}" for n in nouns for w in SIDE[first]]
                elif not first and others == [o for o in others if o in ("upper", "top")]:
                    names = [f"{w} {it.own or it.what}" for w in ("lower", "bottom")]
                else:
                    names = [it.own] * 3 if it.own and all(x.own != it.own for x in same if x is not it) and not first else []
            it.names = names
        for it in self.items:
            other = {n for x in self.items if x is not it for n in x.names}
            it.names = [n for n in it.names if n not in other]

    # ---------------------------------------------------------------- looking things up
    def item(self, pid: str) -> Item | None:
        return next((x for x in self.items if pid in x.ids), None)

    def of(self, *kinds: str) -> list[Item]:
        return [x for x in self.items if x.kind in kinds and x.names]

    def value(self, it: Item, d: Dim) -> float:
        return float(self.res.values[it.ids[0]][d.param])

    def text(self, pid: str, param: str) -> str:
        """A size as the machine's text has it: a number or an expression."""
        return self.said[pid].get(param) or shorthand._plain(self.res.values[pid][param])

    def standing_on(self, pid: str) -> list[str]:
        """The parts that are placed on this one, and on those."""
        out = [b for b, (a, _) in self.on.items() if a.split(".")[0] == pid]
        return out + [y for x in out for y in self.standing_on(x)]

    def load(self, motor: Item) -> list[Item]:
        out = []
        for m in motor.ids:
            for b, (a, _) in self.on.items():
                it = self.item(b)
                if a == m + ".shaft" and it and it not in out:
                    out.append(it)
        return out

    def lines(self, start: str) -> list[str]:
        return [x for x in self.view if x.startswith(start)]

    def placing(self, it: Item) -> str:
        """The one line that places this item."""
        me = it.star or it.ids[0]
        for x in self.view:
            if re.match(rf"\S+ [>=] {re.escape(me)}\.", x):
                return x
        raise No("no one line places it")

    def flat(self, motor: str) -> bool:
        return "shaft_flat_across" in self.res.values[motor]


# ------------------------------------------------------------------------------------------ the answer's lines
class Lines:
    """Lines of an answer, put together from several changes: what goes, parts, mates, joints, the duty."""

    def __init__(self) -> None:
        self.drops: list[str] = []
        self.parts: dict[str, tuple[str, dict[str, str]]] = {}
        self.mates: list[str] = []
        self.joints: list[str] = []
        self.duty: dict[str, str] = {}

    def set(self, me: str, head: str = "", **values: str) -> None:
        h, have = self.parts.get(me, ("", {}))
        if h and head or set(have) & set(values):
            raise No("set twice")
        self.parts[me] = (h or head, have | values)

    def add(self, o: "Lines") -> None:
        for me, (h, v) in o.parts.items():
            self.set(me, h, **v)
        if set(o.drops) & set(self.drops) or set(o.duty) & set(self.duty) or set(o.mates) & set(self.mates):
            raise No("said twice")
        self.drops += o.drops
        self.mates += o.mates
        self.joints += o.joints
        self.duty |= o.duty

    def text(self) -> str:
        gone = {d.split()[1] for d in self.drops if len(d.split()) == 2}
        if gone & set(self.parts) and not all(self.parts[x][0] for x in gone & set(self.parts)):
            raise No("changes a part that goes")
        return "\n".join([*self.drops, *(" ".join([f"{me}:", *([h] if h else []), *(f"{k}={v}" for k, v in vals.items())]) for me, (h, vals) in self.parts.items()),
                          *self.mates, *self.joints, *(["duty " + " ".join(f"{k}={v}" for k, v in self.duty.items())] if self.duty else [])])


@dataclass
class Piece:
    """One change: how it is asked for, its lines, what it does. `make` is (the part, its new size) when "make A x and B y" can say it."""
    kind: str
    ask: str
    lines: Lines
    ops: list[dict[str, Any]]
    touches: set[str]
    make: tuple[str, str] | None = None
    facts: list[dict[str, Any]] = field(default_factory=list)
    stale: Callable[[dict[str, Any]], bool] = lambda x: False          # facts that this change makes untrue
    alone: bool = False                                              # a whole sentence, not to be joined to another


class Maker:
    def __init__(self, scene: Scene, rng: random.Random):
        self.s, self.rng, self.v = scene, rng, Say(rng)

    # ---------------------------------------------------------------- naming
    def pick_item(self, *kinds: str, where: Callable[[Item], bool] = lambda x: True) -> Item:
        found = [x for x in self.s.of(*kinds) if where(x)]
        if not found:
            raise No("no such part here")
        return self.rng.choice(found)

    def the(self, it: Item, noun: str | None = None) -> str:
        n = noun or self.rng.choice(it.names)
        v = self.v
        if it.n == 1:
            roles = self.roles(it)
            if roles and v.chance(0.12):
                return self.rng.choice(roles)
            return ("my " if v.chance(0.02) else "" if v.terse and v.chance(0.5) else "the ") + n
        many = plural(n)
        return v.pick("the ", "the ", "the ", "both " if it.n == 2 else "all the ", "both the " if it.n == 2 else "all ") + many

    def roles(self, it: Item) -> list[str]:
        """The part by what it does, when only one part does it."""
        s = self.s
        motors = s.of("motor")
        if len(motors) == 1 and motors[0].n == 1:
            m = motors[0]
            if s.load(m) == [it]:
                return ["the part on the motor shaft", "the thing the motor turns", f"the motor's {it.names[0]}", f"the {it.names[0]} on the motor shaft"]
            n = min(it.names, key=len)
            held = s.on.get(m.ids[0], ("",))[0].split(".")[0]
            if held == it.ids[0]:
                return [f"the {n} that holds the motor", f"the {n} the motor is bolted to"]
        return []

    def set_size(self, lines: Lines, it: Item, param: str, change: Callable[[str], str]) -> None:
        """Writes a size of an item: once for a group, and for each part of a pair that has its own."""
        s = self.s
        if it.star:
            lines.set(it.star, **{param: change(s.text(it.ids[0], param))})
            return
        for pid in it.ids:
            t = s.text(pid, param)
            if any(t == f"{x}.{param}" for x in it.ids):
                continue
            lines.set(pid, **{param: change(t)})

    # ---------------------------------------------------------------- sizes
    def draw(self, it: Item, how: str, d: Dim | None = None) -> tuple[Dim, float, str, str, dict[str, Any], Callable[[str], str]]:
        """A new size: (dimension, value, complement as "20 mm longer", sentence or "", op, how the answer writes it)."""
        v, rng = self.v, self.rng
        dims = [x for x in DIMS[it.kind] if x.param in self.s.res.values[it.ids[0]]]
        if not dims:
            raise No("nothing to set")
        d = d or rng.choices(dims, [3, 2, 1.5][:len(dims)])[0]
        now = self.s.value(it, d)
        big = rng.random() < 0.58
        op = {"op": "size", "parts": it.ids, "dim": d.key, "param": d.param}
        ref = lambda: self.the(it)                                                 # noqa: E731
        is_ = "is" if it.n == 1 else "are"
        if how == "to":
            lo, hi = max(d.low, now * 0.55), min(d.high, max(now * 1.7, now + 2 * d.step))
            val = v.size(lo, hi, d.step)
            if abs(val - now) < 0.6:
                raise No("the same size")
            t, w = v.length(val)
            adj = rng.choice(d.adj)
            r = ref()
            say = rng.choice([f"make {r} {t} {adj}", f"make {r} {t} {adj}", f"set the {d.noun} of {r} to {t}", f"change the {d.noun} of {r} to {t}", f"{r} should be {t} {adj}",
                              f"{r} {'needs' if it.n == 1 else 'need'} to be {t} {adj}", f"I want {r} to be {t} {adj}", f"{r}: {t} {adj}", f"put {r} back to {t} {adj}",
                              f"{d.noun} of {r} {t}", f"{d.noun} of {r} = {t}", f"let's have {r} {t} {adj}", f"make {r} {t} {adj} instead"])
            if v.chance(0.22):
                bad = TOO[d.noun][0 if val > now else 1]
                me = "it" if it.n == 1 else "them"
                say = rng.choice([f"{r} {is_} too {bad}, make {me} {t}", f"{r} {is_} too {bad}, {t} would be right", f"{r} {is_} too {bad}. Go to {t}", f"go {'up' if val > now else 'down'} to {t} on the {d.noun} of {r}",
                                  f"bring {r} {'up' if val > now else 'down'} to {t} {adj}", f"I got the {d.noun} of {r} wrong, it has to be {t}", f"{t} for the {d.noun} of {r}", f"{r} {'has' if it.n == 1 else 'have'} to be {t} {adj} after all"])
            if d.key == "thickness" and it.n == 1 and it.kind == "plate" and v.chance(0.2):
                n = rng.choice(it.names)
                say = rng.choice([f"use {W.article(marked(t))} {n}", f"{t} {n} instead", f"I want {W.article(marked(t))} thick {n}", f"change to {W.article(marked(t))} {n}"])
            if d.key == "diameter" and it.n == 1 and it.kind in ("wheel", "disc") and v.chance(0.35):
                n = rng.choice(it.names)
                say = rng.choice([f"use {W.article(marked(t))} {n}", f"use {W.article(marked(t))} {n} instead", f"switch to {W.article(marked(t))} {n}", f"I'd rather have {W.article(marked(t))} {n}"])
            return d, val, f"{t} {adj}", say, op | {"how": "to", "value": val}, lambda old: w
        if how == "by":
            room = min(d.high - now, now * 0.8) if big else min(now - d.low, now * 0.45)
            val = v.size(1 if d.step == 1 else 5, room, d.step if d.step == 1 or rng.random() < 0.8 else 2)
            t, w = v.length(val)
            word = rng.choice(d.more if big else d.less)
            r = ref()
            ways = [f"make {r} {t} {word}", f"make {r} {t} {word}", f"make {r} {t} {word}", f"{r} should be {t} {word}", f"{r} {'needs' if it.n == 1 else 'need'} to be {t} {word}",
                    f"{'increase' if big else 'reduce'} the {d.noun} of {r} by {t}", f"{'add ' + t + ' to' if big else 'take ' + t + ' off'} the {d.noun} of {r}",
                    f"{r} {t} {word}", f"I want {r} {t} {word}", f"could {r} be {t} {word}"]
            verb = d.grow if big else d.shrink
            if verb:
                ways += [f"{verb} {r} by {t}"] * 2
            bad = TOO[d.noun][0 if big else 1]                                  # 10 mm too short: 10 mm longer
            ways += [f"{r} {is_} {t} too {bad}", f"{r} {'came' if v.chance(0.5) else 'turned'} out {t} too {bad}", f"{r} {is_} too {bad} by {t}"]
            return d, val, f"{t} {word}", rng.choice(ways), op | {"how": "by", "value": val if big else -val}, lambda old: f"{old}{'+' if big else '-'}{w}"
        if how == "times":
            k, says = rng.choice([(2, "twice"), (2, "twice"), (2, "double"), (0.5, "half"), (0.5, "half"), (1.5, "1.5 times"), (3, "three times"), (None, "%"), (None, "%"), (None, "%")])
            r = ref()
            word = rng.choice(d.more if big else d.less)
            if says == "%":
                p = rng.choice([10, 10, 15, 20, 20, 25, 30, 40, 50])
                k = 1 + p / 100 if big else 1 - p / 100
                t = v.mark(f"{p}{v.pick('%', '%', ' %', ' percent')}", float(p), "percent")
                compl = f"{t} {word}"
                say = rng.choice([f"make {r} {compl}", f"make {r} {compl}", f"{'increase' if big else 'reduce'} the {d.noun} of {r} by {t}", f"{r} should be {compl}"])
                t = f(k)
            else:
                adj = {"diameter": v.pick("big", "large")}.get(d.noun, d.adj[0])
                mark = v.mark({"double": "twice", "1.5 times": v.pick("1.5 times", "one and a half times")}.get(says, says), k, "times")
                compl = f"{mark} as {adj}"
                say = f"make {r} {compl}" if v.chance(0.7) else f"{r} should be {compl}"
                if says == "double":
                    say, compl = f"{v.mark('double', 2, 'times')} the {d.noun} of {r}", ""
                elif k == 0.5 and v.chance(0.3):
                    say, compl = f"{v.mark('halve', 0.5, 'times')} the {d.noun} of {r}", ""
                t = f(k)
            new = now * k
            if not d.low <= new <= d.high:
                raise No("too large or too small")
            return d, k, compl, say, op | {"how": "times", "value": k}, lambda old: times(old, t)
        # ---- no number at all
        roll = rng.random()
        k, much = ((1.25, 0.8), "") if roll < 0.6 else ((1.1, 0.9), v.pick("a bit", "slightly", "a little", "a touch")) if roll < 0.85 else ((1.5, 0.6), v.pick("much", "a lot", "way"))
        k = k[0 if big else 1]
        if not d.low <= now * k <= d.high:
            raise No("too large or too small")
        word = rng.choice(d.more if big else d.less)
        r = ref()
        compl = f"{much} {word}".strip()
        ways = [f"make {r} {compl}", f"make {r} {compl}", f"{r} should be {compl}", f"I'd like {r} {compl}", f"can {r} be {compl}"]
        if not much:
            ways += [f"{r} {is_} too {TOO[d.noun][0 if big else 1]}"] * 2 + ([f"{d.grow if big else d.shrink} {r}"] if d.grow else [])
        if much in ("", "a bit", "slightly", "a little", "a touch"):           # a complaint: what is wished for is the other way
            bad, look = TOO[d.noun][0 if big else 1], "looks" if it.n == 1 else "look"
            ways += [f"{r} {is_} {much or 'rather'} too {bad}", f"{r} {look} {much or 'rather'} {bad}", f"{r} {look} too {bad} to me", f"isn't {r} {much or 'rather'} {bad}" if it.n == 1 else f"aren't {r} {much or 'rather'} {bad}",
                     f"{r} {'came' if v.chance(0.5) else 'turned'} out {much or 'rather'} {bad}"]
        if it.n == 1 and word.split()[0] == word and much in ("", "much", "slightly"):
            n = rng.choice(it.names)
            ways += [f"use {W.article(compl)} {n}", f"I want {W.article(compl)} {n}", f"give it {W.article(compl)} {n}"]
        return d, k, compl, rng.choice(ways), op | {"how": "times", "value": k}, lambda old: times(old, f(k))

    def sizes(self, how: str, only: tuple[str, ...] = ()) -> Piece:
        kinds = only or tuple(DIMS)
        it = self.pick_item(*kinds, where=lambda x: x.kind != "motor" or self.s.part[x.ids[0]].hardware == "nema17")
        lines = Lines()
        d, _, compl, say, op, change = self.draw(it, how)
        self.set_size(lines, it, d.param, change)
        ops = [op]
        if how in ("to", "by") and compl and len(DIMS[it.kind]) > 1 and self.rng.random() < 0.18:
            d2 = self.rng.choice([x for x in DIMS[it.kind] if x is not d and x.param in self.s.res.values[it.ids[0]]])
            _, _, c2, _, op2, change2 = self.draw(it, how, d2)
            self.set_size(lines, it, d2.param, change2)
            ops.append(op2)
            compl = f"{compl} and {c2}"
            say = f"make {self.the(it)} {compl}"
        return Piece("size " + how, say, lines, ops, set(it.ids), make=(self.the(it), compl) if compl else None)

    def bigger_plate(self) -> Piece:
        it, v = self.pick_item("plate"), self.v
        big = v.chance(0.7)
        k = 1.25 if big else 0.8
        lines = Lines()
        for p in ("length", "width"):
            if f"{it.ids[0]}.{p}" in self.s.w.linked:
                raise No("follows another plate")
            self.set_size(lines, it, p, lambda old: times(old, f(k)))
        r = self.the(it)
        say = v.pick(f"make {r} bigger", f"{r} is too small", f"I need a bigger {it.names[0]}", f"{r} should be larger") if big else v.pick(f"make {r} smaller", f"{r} is too big", f"use a smaller {it.names[0]}")
        return Piece("size vague", say, lines, [{"op": "size", "parts": it.ids, "dim": x, "param": x, "how": "times", "value": k} for x in ("length", "width")], set(it.ids))

    def sturdier(self) -> Piece:
        it, v = self.pick_item("plate", "arm", "bracket", "angle"), self.v
        d = next(x for x in DIMS[it.kind] if x.noun == "thickness")
        if self.s.value(it, d) * 1.5 > d.high or f"{it.ids[0]}.{d.param}" in self.s.w.linked:
            raise No("thick enough")
        lines = Lines()
        self.set_size(lines, it, d.param, lambda old: times(old, "1.5"))
        r = self.the(it)
        is_ = "is" if it.n == 1 else "are"
        say = v.pick(f"make {r} sturdier", f"make {r} stiffer", f"{r} {is_} too flimsy", f"{r} {'feels' if it.n == 1 else 'feel'} weak, beef {'it' if it.n == 1 else 'them'} up", f"make {r} stronger", f"{r} {'bends' if it.n == 1 else 'bend'} too much")
        return Piece("size vague", say, lines, [{"op": "size", "parts": it.ids, "dim": d.key, "param": d.param, "how": "times", "value": 1.5}], set(it.ids))

    # ---------------------------------------------------------------- materials and bought parts
    def material(self) -> Piece:
        s, v, rng = self.s, self.v, self.rng
        key = rng.choice(["al6061"] * 4 + ["pla", "petg", "abs", "nylon", "asa", "pom", "steel1018", "ss304", "brass"])
        word = rng.choice(W.MATERIAL_WORDS[key])
        lines = Lines()
        if rng.random() < 0.25:
            its = [x for x in s.items if s.part[x.ids[0]].template]
            loose = [p for p in s.part if s.part[p].template and not any(p in x.ids for x in its)]
            ids = [p for x in its for p in x.ids] + loose
            if not ids or all(s.part[p].made_of == key for p in ids):
                raise No("already so")
            for x in its:
                for me in ([x.star] if x.star else x.ids):
                    if s.part[x.ids[0]].made_of != key:
                        lines.set(me, key)
            for p in loose:
                if s.part[p].made_of != key:
                    lines.set(p, key)
            if len(lines.parts) > 9:
                raise No("too many lines")
            say = v.pick(f"make everything {word}", f"make it all out of {word}", f"make all the parts from {word}", f"I want the whole thing in {word}", f"make it {word}", f"change every part to {word}",
                         f"everything in {word}", f"switch the whole machine to {word}")
            return Piece("material", say, lines, [{"op": "material", "parts": ids, "value": key}], set(s.part))
        it = self.pick_item("plate", "arm", "block", "disc", "post", "angle", "bracket", "shaft", "gear", "wheel", "finger")
        if s.part[it.ids[0]].made_of == key:
            raise No("already so")
        for me in ([it.star] if it.star else it.ids):
            lines.set(me, key)
        r = self.the(it)
        say = v.pick(f"make {r} {word}", f"make {r} out of {word}", f"make {r} from {word}", f"{r} in {word}", f"{r} should be {word}", f"use {word} for {r}", f"switch {r} to {word}", f"I want {r} in {word} instead")
        return Piece("material", say, lines, [{"op": "material", "parts": it.ids, "value": key}], set(it.ids), make=(r, word))

    def motor(self) -> Piece:
        s, v = self.s, self.v
        it = self.pick_item("motor")
        now = s.part[it.ids[0]].hardware
        lines = Lines()
        loads = [x for x in s.load(it) if x.kind == "wheel"]
        if now == "nema17":
            new = SO
            for x in loads:
                for me in ([x.star] if x.star else x.ids):
                    m = it.star if x.star and it.star else it.ids[0]
                    lines.set(me, bore_type="d_shaft", flat_depth=f"{m}.shaft_diameter-{m}.shaft_flat_across")
                    old = s.placing(x)
                    got = re.fullmatch(r"(\S+ > \S+) \+(\S+)", old)
                    if not got:
                        raise No("the wheel sits another way")
                    lines.mates.append(f"{got[1]} +max({got[2]},{m}.shaft_length-15)")
            name = v.pick("StepperOnline NEMA 17", "StepperOnline motor", "17HS19-2004S1", "StepperOnline 17HS19-2004S1")
        else:
            if loads or any(a.startswith(it.ids[0]) and "bore" in b for a, b in s.on.values()) or any("shaft_flat_across" in str(x.to) for x in s.w.s.links):
                raise No("its flat is used")
            new, name = "nema17", v.pick("plain NEMA 17", "generic NEMA 17", "standard NEMA 17")
        for me in ([it.star] if it.star else it.ids):
            lines.set(me, "@" + new)
        r, name = self.the(it, "motor"), name
        one = it.n == 1
        say = v.pick(f"swap {r} for {'a ' if one else ''}{name}{'' if one else 's'}", f"use {'the ' if one else ''}{name}{'' if one else 's'} instead", f"change {r} to {'a ' if one else ''}{name}{'' if one else 's'}",
                     f"replace {r} with {'a ' if one else ''}{name}{'' if one else 's'}")
        return Piece("bought part", say, lines, [{"op": "hardware", "parts": it.ids, "value": new}, *({"op": "fits", "parts": x.ids} for x in loads)], set(it.ids) | {p for x in loads for p in x.ids},
                     stale=lambda x: x["fact"] == "kind" and x["part"] in it.ids)

    def bearing(self) -> Piece:
        from .factory import BEARINGS
        s, v = self.s, self.v
        it = self.pick_item("bearing")
        now = s.part[it.ids[0]].hardware.removeprefix("bearing_")
        bore = BEARINGS[now][0]
        new = self.rng.choice([k for k, b in BEARINGS.items() if k != now and abs(b[0] - bore) <= 2])
        lines = Lines()
        for me in ([it.star] if it.star else it.ids):
            lines.set(me, "@bearing_" + new)
        r, s_ = self.the(it, "bearing"), "" if it.n == 1 else "s"
        a = "a " if it.n == 1 else ""
        t = v.mark(new, float(new), "name")
        say = v.pick(f"use {a}{t} bearing{s_} instead", f"swap {r} for {a}{t}{s_}", f"change {r} to {t}{s_}", f"{r} should be {a}{t}{s_}")
        return Piece("bought part", say, lines, [{"op": "hardware", "parts": it.ids, "value": "bearing_" + new}], set(it.ids))

    def screws(self) -> Piece:
        s, v = self.s, self.v
        it = self.pick_item("post", "block", "angle", "bracket", "support")
        me = [it.star, *it.ids] if it.star else it.ids
        rows = [x for x in s.view if x.startswith("bolt ") and any(re.match(rf"bolt {re.escape(m)}\.\S+ M\d", x) for m in me)]
        if not rows:
            raise No("no screws of its own")
        now = {re.search(r" (M\d) ", x)[1] for x in rows}
        new = self.rng.choice([m for m in HOLE if m not in now] or ["M4"])
        if now == {new}:
            raise No("already so")
        lines = Lines()
        lines.joints = [re.sub(r" M\d ", f" {new} ", x) for x in rows if f" {new} " not in x]
        if it.kind in ("angle", "bracket", "support"):                 # its own holes are drawn, not cut by the screw
            for m in ([it.star] if it.star else it.ids):
                lines.set(m, hole_diameter=f(HOLE[new]))
        r = self.the(it)
        if it.kind == "bracket":
            r = r.replace("motor mount", "bracket")
        t = v.mark(new, float(new[1]), "name")
        say = v.pick(f"use {t} screws for {r}", f"{t} screws for {r}", f"fasten {r} with {t} screws", f"change the screws of {r} to {t}" if not r.endswith(" to") else f"use {t} screws for {r}", f"hold {r} with {t} screws instead", f"switch {r} to {t} bolts")
        return Piece("screws", say, lines, [{"op": "screw", "parts": it.ids, "value": new}], set(it.ids))

    # ---------------------------------------------------------------- parts that go
    def _drop(self, its: list[Item]) -> Lines:
        lines = Lines()
        for x in its:
            lines.drops += [f"drop {me}" for me in ([x.star] if x.star else x.ids)]
        return lines

    def remove(self) -> Piece:
        s, v = self.s, self.v
        roll = self.rng.random()
        if roll < 0.62:
            it = self.pick_item("arm", "disc", "wheel", "block", "angle", "post", where=lambda x: x.what != "spacer" and x.what != "post" and not any(s.standing_on(p) for p in x.ids))
            if it.kind == "wheel" and s.w.s.duty:
                raise No("the duty needs it")
            its = [it]
            r = self.the(it)
        elif roll < 0.85:
            it = self.pick_item("motor", "bracket")
            its = [it] + [x for x in s.items if x is not it and any(p in s.standing_on(i) for i in it.ids for p in x.ids)]
            if it.kind == "motor" and any(x.kind == "gear" for x in its):
                raise No("it drives the gears")
            names = {p for x in its for p in x.ids}
            if any(p not in names for i in it.ids for p in s.standing_on(i)):
                raise No("something unnamed stands on it")
            r = self.the(it, it.names[0]) + ("" if len(its) == 1 else v.pick(" and everything on it", " with everything on it", " and what it carries") if it.kind == "bracket" or it.n > 1 else
                                             v.pick(" and what it turns", f" and the {self.rng.choice(its[1].names or ['rest'])}" if its[1].n == 1 else " and what it turns", " with everything on its shaft"))
            if it.n > 1:
                r = r.replace("everything on it", "everything on them").replace("what it ", "what they ").replace("carries", "carry").replace("turns", "turn").replace("its shaft", "their shafts")
        else:
            it = self.pick_item("plate", where=lambda x: x.what in ("upper", "cover", "top_deck"))
            posts = [x for x in s.items if x.what in ("post",) and any(f"thru {it.ids[0]} into {me}" in row for row in s.view for me in [x.star or x.ids[0], x.ids[0]])]
            if len(posts) != 1:
                raise No("its spacers aren't plain")
            its = [it, posts[0]] + [x for x in s.items if any(p in s.standing_on(it.ids[0]) for p in x.ids)]
            names = {p for x in its for p in x.ids}
            if any(p not in names for p in s.standing_on(it.ids[0])):
                raise No("something unnamed stands on it")
            r = self.the(it, it.names[0]) + (" and its spacers" if len(its) == 2 else ", its spacers and everything on it")
        if len(its) == 1 and len(s.part) - it.n < 2 and s.part[it.ids[0]].template:
            raise No("hardly a machine left")
        gone = [p for x in its for p in x.ids]
        if s.w.s.duty and any(p in re.findall(r"\w+", str(s.w.s.duty)) for p in gone):
            raise No("the duty needs it")
        if len(s.part) == len(gone) or s.ground in gone:
            raise No("nothing left")
        say = v.pick(f"take {r} off", f"remove {r}", f"remove {r}", f"get rid of {r}", f"delete {r}", f"I don't need {r}", f"{r} can go", f"drop {r}", f"lose {r}", f"leave out {r}")
        return Piece("remove", say, self._drop(its), [{"op": "gone", "parts": gone}], set(gone))

    # ---------------------------------------------------------------- parts that come
    def _load(self, kind: str, lines: Lines, motor: Item, offset: str, pid: str, sizes: dict[str, float]) -> tuple[list[dict], list[dict]]:
        """The lines of a new arm, disc or wheel on a motor's shaft, as the factory writes them."""
        m, me = motor.star or motor.ids[0], pid + ("_*" if motor.n > 1 else "")
        group = pid + (f"_*{motor.n}" if motor.n > 1 else "")
        ids = [f"{pid}_{i}" for i in range(1, motor.n + 1)] if motor.n > 1 else [pid]
        if kind == "arm":
            size = {"length": 80, "width": 20, "thickness": 10} | sizes
            lines.set(group, "box petg", length=f(size["length"]), width=f(size["width"]), height=f(size["thickness"]))
        elif kind == "disc":
            size = {"diameter": 60, "thickness": 8} | sizes
            lines.set(group, "cylinder petg", diameter=f(size["diameter"]), height=f(size["thickness"]))
        else:
            size = {"diameter": 60, "width": 15} | sizes
            if self.s.flat(motor.ids[0]):
                bore = dict(bore_diameter=f"{m}.shaft_diameter", flat_depth=f"{m}.shaft_diameter-{m}.shaft_flat_across")
                offset = offset if offset.startswith("max(") else f"max({offset},{m}.shaft_length-15)"
            else:
                bore = dict(bore_type="round", bore_diameter=f"{m}.shaft_diameter")
            lines.set(group, "wheel petg", diameter=f(size["diameter"]), width=f(size["width"]), **bore, tire_groove="no")
        lines.mates.append(f"{m}.shaft > {me}.{'hub_back' if kind == 'wheel' else 'bottom'} +{offset}")
        if kind != "wheel":
            lines.joints.append(f"pass {m}.shaft thru {me} c=0.1")
        ops = [{"op": "new", "parts": ids, "is": kind}, *({"op": "size", "parts": ids, "dim": k, "how": "to", "value": x} for k, x in size.items())]
        return ops, [{"fact": "on_shaft", "part": a, "shaft": b, "where": "centre"} for a, b in zip(ids, motor.ids)]

    def _new_load(self, not_: str = "") -> tuple[str, str, dict[str, float]]:
        """(kind, "a 90 mm disc", its stated sizes)."""
        v, rng = self.v, self.rng
        kind = rng.choice([k for k in ("arm", "disc", "wheel") if k != not_])
        sizes: dict[str, float] = {}
        n = rng.choice(CALLED[kind][:2] if kind != "disc" else ["disc", "disk", "turntable"])
        if rng.random() < 0.25:
            return kind, W.article(n), sizes
        big = "length" if kind == "arm" else "diameter"
        sizes[big] = v.size(40, 100)
        text = W.article(marked(v.length(sizes[big])[0])) + (" long" if kind == "arm" and v.chance(0.4) else "") + " " + n
        if rng.random() < 0.35:
            other = {"arm": "width", "disc": "thickness", "wheel": "width"}[kind]
            sizes[other] = v.size(*{"arm": (14, 30), "disc": (5, 14), "wheel": (10, 24)}[kind], 1)
            t = v.length(sizes[other])[0]
            text += v.pick(f", {t} {'thick' if other == 'thickness' else 'wide'}", f" that is {t} {'thick' if other == 'thickness' else 'wide'}")
        return kind, text, sizes

    def free_id(self, base: str) -> str:
        s = self.s
        for name in (base, "second_" + base, "third_" + base):
            if not any(p == name or re.fullmatch(re.escape(name) + r"_\d+", p) for p in s.part):
                return name
        raise No("no free id")

    def swap(self) -> Piece:
        s, v = self.s, self.v
        motor = self.pick_item("motor")
        load = s.load(motor)
        if len(load) != 1 or load[0].n != motor.n or load[0].kind not in ("arm", "disc", "wheel") or not load[0].names or s.w.s.duty:
            raise No("nothing to swap")
        old = load[0]
        line = s.placing(old)
        got = re.fullmatch(r"\S+ [>=] \S+ \+(\S+)( dx=\S+)?", line)
        if not got or line.split()[1] != ">":
            raise No("it sits another way")
        offset = re.sub(r"^max\((.*),[\w.*]+\.shaft_length-15\)$", r"\1", got[1])
        kind, text, sizes = self._new_load(old.kind)
        lines = self._drop([old])
        ops, facts = self._load(kind, lines, motor, offset, self.free_id(kind), sizes)
        if motor.n > 1:
            text = re.sub(r"^an? ", "", text)
            noun = text.split(",")[0].split(" that is ")[0]
            text = text.replace(noun, plural(noun), 1).replace("that is", "that are")
        r = self.the(old)
        say = v.pick(f"replace {r} with {text}", f"swap {r} for {text}", f"use {text} instead of {r}", f"put {text} on the motor instead of {r}" if motor.n == 1 else f"swap {r} for {text}", f"change {r} to {text}")
        return Piece("swap", say, lines, [{"op": "gone", "parts": old.ids}, *ops], {*old.ids}, facts=facts)

    def add_load(self) -> Piece:
        s, v = self.s, self.v
        motor = self.pick_item("motor", where=lambda x: not s.load(x) and not any(p in str(s.w.s.duty or "") for p in x.ids))
        held = s.on.get(motor.ids[0])
        if held and s.item(held[0].split(".")[0]) is None:
            raise No("what it hangs on has no name of its own")
        offset = f"{held[0].split('.')[0] if motor.n == 1 or not motor.star or s.item(held[0].split('.')[0]).n == 1 else s.item(held[0].split('.')[0]).star}.thickness+4" if held else "4"
        kind, text, sizes = self._new_load()
        lines = Lines()
        ops, facts = self._load(kind, lines, motor, offset, self.free_id(kind), sizes)
        if motor.n > 1:
            say = v.pick(f"put {text} on each motor", f"add {text} to each motor shaft", f"give each motor {text}")
        else:
            say = v.pick(f"put {text} on the motor", f"add {text} on the motor shaft", f"have the motor turn {text}", f"put {text} on the shaft of the motor", f"the motor should turn {text}", f"attach {text} to the motor shaft")
        return Piece("add", say, lines, ops, set(motor.ids) | {"new load"}, facts=facts)

    def add_block(self) -> Piece:
        """A block or a bracket on top of a plate: in the middle if nothing is there, else at the end the request names."""
        s, v, rng = self.s, self.v, self.rng
        it = self.pick_item("plate", where=lambda x: x.n == 1)
        p = it.ids[0]
        block = rng.random() < 0.6
        pid = self.free_id("block" if block else "angle")
        taken = any(a == p + ".top" for a, _ in s.on.values()) or any(a == p + ".bottom" for a, _ in s.on.values())
        lines, sizes = Lines(), {}
        screw = rng.choice(["M3", "M4", "M5"]) if rng.random() < 0.4 else None
        m = screw or "M3"
        if block:
            size = {"length": 40.0, "width": 30.0, "height": 20.0}
            if rng.random() < 0.7:
                sizes = {"length": v.size(30, 60), "width": v.size(20, 40), "height": v.size(12, 40)}
                if sizes["width"] > sizes["length"]:
                    sizes["length"], sizes["width"] = sizes["width"], sizes["length"]
            elif rng.random() < 0.6:
                sizes = {"height": v.size(12, 50)}
            size |= sizes
            if len(sizes) == 3:
                t = [v.length(x) for x in sizes.values()]
                x = v.pick(" x ", " by ", "x" if v.gap == "" else " x ")
                text = rng.choice([f"a block of {x.join(a for a, _ in t)}", f"{W.article(marked(x.join(a for a, _ in t)))} block", f"a block, {x.join(a for a, _ in t)}"])
            else:
                t = [v.length(x) for x in sizes.values()]
                text = f"a block {t[0][0]} {v.pick('tall', 'high')}" if t else v.pick("a block", "a solid block")
            lines.set(pid, "box petg", length=f(size["length"]), width=f(size["width"]), height=f(size["height"]))
            lines.joints.append(f"bolt {pid}.bottom {m} thru {p} into {pid} at={pid}.length/2-8,0;8-{pid}.length/2,0")
            dims, face, long = size, "bottom", "length"
        else:
            size = {"upright_height": 40.0, "width": 30.0}
            if rng.random() < 0.6:
                sizes = {"upright_height": v.size(25, 80)}
            size |= sizes
            text = v.pick("an L-bracket", "a bracket", "an angle bracket") + (f" {v.length(sizes['upright_height'])[0]} {v.pick('tall', 'high')}" if sizes else "")
            lines.set(pid, "bracket petg", base_length="40", upright_height=f(size["upright_height"]), width="30", thickness="4", upright_holes="1", hole_diameter=f(HOLE[m]))
            lines.joints.append(f"bolt {pid}.base_hole_* {m} thru {pid} into {p}")
            dims, face, long = size, "base_bottom", "base_length"
        end = ""
        if taken or rng.random() < 0.3:
            side = rng.choice(["right", "left"])
            end = v.pick(f"at the {side} end", f"at the {side} end", f"on the {side}", f"near the {side} end")
            lines.mates.append(f"{p}.top > {pid}.{face} dx={'' if side == 'right' else '-('}{p}.length/2-{pid}.{long}/2-5{'' if side == 'right' else ')'}")
        else:
            lines.mates.append(f"{p}.top > {pid}.{face}")
        r = self.the(it)
        on = v.pick(f"on {r}", f"on top of {r}", f"on {r}") if len(s.of("plate")) > 1 or v.chance(0.6) else v.pick("on top", "")
        with_ = f", with {v.mark(m, float(m[1]), 'name')} screws" if screw else ""
        say = v.pick(f"add {text} {on} {end}", f"put {text} {on} {end}", f"bolt {text} {on} {end}" if not block else f"screw {text} {on} {end}", f"I also need {text} {on} {end}") + with_
        ops = [{"op": "new", "parts": [pid], "is": "block" if block else "angle"}, *({"op": "size", "parts": [pid], "dim": k, "how": "to", "value": x} for k, x in dims.items()),
               {"op": "screw", "parts": [pid], "value": m}, {"op": "end", "part": pid, "plate": p, "side": side if end else "middle"}]
        return Piece("add", say, lines, ops, {p + " top"}, facts=[{"fact": "screwed", "part": pid, "to": p}, {"fact": "stands_on", "part": pid, "on": p}])

    def legs(self) -> Piece:
        s, v = self.s, self.v
        it = self.pick_item("plate", where=lambda x: x.what in ("plate", "base", "lower"))
        p = it.ids[0]
        if any(x.what in ("leg", "post", "spacer") for x in s.items) or "corner_holes" in s.said[p] and s.said[p]["corner_holes"] != "no":
            raise No("its corners are taken")
        high = v.size(50, 110)
        t, w = v.length(high)
        lines = Lines()
        dia = v.size(10, 18, 1) if v.chance(0.25) else 12
        lines.set("leg_*4", "cylinder petg", diameter=f(dia), height=w)
        lines.mates.append(f"{p}.bottom > leg_*.top corners={p}.length/2-8,{p}.width/2-8")
        lines.joints.append(f"bolt leg_*.top M3 thru {p} into leg_*")
        four = v.pick(v.mark("four", 4, "n"), v.mark("4", 4, "n"))
        thick = f", {v.length(dia)[0]} in diameter," if dia != 12 else ""
        r = self.the(it)
        say = v.pick(f"put it on {four} legs {t} tall{thick}", f"stand {r} on {four} {t} legs{thick}", f"add {four} legs under {r}, {t} high{thick}", f"give it {four} legs, {t} long{thick}")
        ids = [f"leg_{i}" for i in range(1, 5)]
        return Piece("add", say.rstrip(","), lines, [{"op": "new", "parts": ids, "is": "leg"}, {"op": "size", "parts": ids, "dim": "height", "how": "to", "value": high},
                                                     {"op": "size", "parts": ids, "dim": "diameter", "how": "to", "value": dia}], {p + " corners"},
                     facts=[x for i in ids for x in ({"fact": "hangs_from", "part": i, "under": p}, {"fact": "screwed", "part": i, "to": p})])

    def second_plate(self) -> Piece:
        s, v = self.s, self.v
        it = self.pick_item("plate", where=lambda x: x.what in ("plate", "base"))
        p = it.ids[0]
        if len(s.of("plate")) > 1 or any(x.kind == "post" for x in s.items):
            raise No("it has spacers or legs")
        high = v.size(50, 120)
        t, w = v.length(high)
        lines = Lines()
        lines.set("upper", "plate petg", length=f"{p}.length", width=f"{p}.width", thickness=f"{p}.thickness", corner_holes="no")
        lines.set("post_*4", "cylinder petg", diameter="10", height=w)
        lines.mates += [f"{p}.top > post_*.bottom corners=upper.length/2-8,upper.width/2-8", f"{p}.top > upper.bottom +post_1.height"]
        lines.joints += [f"bolt post_*.bottom M3 thru {p} into post_*", "bolt post_*.top M3 thru upper into post_*"]
        four = v.mark("four", 4, "n")
        n = v.pick("plate", "plate of the same size")
        say = v.pick(f"add a second {n} {t} above it on {four} spacers", f"put another {n} {t} above this one, on {four} standoffs", f"I need a top plate too, {t} above the {it.names[0]}, held by {four} spacers")
        ids = [f"post_{i}" for i in range(1, 5)]
        val = self.s.res.values[p]
        return Piece("add", say, lines, [{"op": "new", "parts": ["upper"], "is": "plate"}, {"op": "new", "parts": ids, "is": "post"}, {"op": "gap", "lower": p, "upper": "upper", "how": "to", "value": high},
                                         *({"op": "size", "parts": ["upper"], "dim": k, "how": "to", "value": float(val[k])} for k in ("length", "width", "thickness"))], {p + " top", p + " corners"},
                     facts=[{"fact": "over", "lower": p, "upper": "upper"}, *({"fact": "screwed", "part": i, "to": q} for i in ids for q in (p, "upper"))], alone=True)

    def second_motor(self) -> Piece:
        """Another motor beside the one that is there, in the same plate, on the same side."""
        s, v = self.s, self.v
        it = self.pick_item("motor", where=lambda x: x.n == 1)
        m = it.ids[0]
        line = s.placing(it)
        got = re.fullmatch(r"(\w+)\.(top|bottom) > \w+\.face(?: dx=(\S+))?", line)
        if not got or s.w.s.duty or any(x.kind == "gear" for x in s.items):
            raise No("not on a plate")
        p, side, dx = got.groups()
        right = v.chance(0.65)
        stated = v.chance(0.6)
        far = v.size(45, 110) if stated else 50
        t, w = v.length(far) if stated else ("", "50")
        base = dx or ""
        lines = Lines()
        pid = self.free_id("second_motor") if "second_motor" in s.part else "second_motor"
        if pid in s.part:
            raise No("two already")
        body = s.said[m].get("body_length")
        lines.set(pid, "@" + s.part[m].hardware, **({"body_length": f"{m}.body_length"} if body else {}))
        lines.mates.append(f"{p}.{side} > {pid}.face dx={base}{('+' if base else '') if right else '-'}{w}")
        lines.joints += [f"pass {pid}.pilot thru {p} c=0.3", f"bolt {pid}.mount_* thru {p}"]
        way = "right" if right else "left"
        same = v.pick("a second motor", "another motor", "one more motor", "a second one of those motors")
        if stated:
            say = v.pick(f"add {same} {t} to the {way} of it", f"put {same} {t} to the {way} of the first", f"I need {same}, {t} to the {way} of the first one")
        else:
            say = v.pick(f"add {same} next to it", f"put {same} next to the first", f"add {same} beside the motor") + ("" if right else " on the left")
        ops = [{"op": "new", "parts": [pid], "is": "motor"}, {"op": "hardware", "parts": [pid], "value": s.part[m].hardware}, {"op": "pitch", "parts": [m, pid], "value": far, "sign": 1 if right else -1, "plate": p}]
        return Piece("add", say, lines, ops, {m, p + " top"}, facts=[{"fact": "motor_on_plate", "motor": pid, "plate": p, "side": "below" if side == "bottom" else "above"}], alone=True)

    def holes(self) -> Piece:
        s, v = self.s, self.v
        it = self.pick_item("plate")
        p = it.ids[0]
        if s.said[p].get("corner_holes") != "no" or any(x.kind == "post" for x in s.items):
            raise No("its corners are taken")
        lines = Lines()
        roll = self.rng.random()
        r = self.the(it)
        if roll < 0.45:
            dia, text = 3.4, v.pick("holes", "mounting holes", "screw holes")
            lines.set(p, corner_holes="yes")
        elif roll < 0.75:
            m = self.rng.choice(["M3", "M4", "M5"])
            dia, text = HOLE[m], v.pick(f"holes for {v.mark(m, float(m[1]), 'name')} screws")
            lines.set(p, corner_holes="yes", **({"corner_hole_diameter": f(dia)} if m != "M3" else {}))
        else:
            dia = self.rng.choice([4.0, 5.0, 6.0])
            text = f"{v.mark(f(dia) + v.gap + 'mm', dia, 'mm')} holes"
            lines.set(p, corner_holes="yes", corner_hole_diameter=f(dia))
        say = v.pick(f"add {text} in the corners of {r}", f"drill {text} in the corners of {r}", f"put {text} in each corner of {r}", f"{r} needs {text} in the corners", f"give {r} {text} in the corners")
        return Piece("holes", say, lines, [{"op": "holes", "parts": [p], "value": dia}], {p + " corners"})

    # ---------------------------------------------------------------- where things are
    def move(self) -> Piece:
        s, v = self.s, self.v
        it = self.pick_item("motor", "block", "angle", "bracket", where=lambda x: x.n == 1)
        line = s.placing(it)
        got = re.fullmatch(r"(\w+)\.(top|bottom) > (\S+)((?: dx=(\S+))?(?: angle=\S+)?)", line)
        if not got or any(x.kind == "gear" for x in s.items) or s.w.s.duty:
            raise No("it can't be moved by itself")
        p, side, face, _, dx = got.groups()
        angle = re.search(r" angle=\S+", line)
        tail = angle[0] if angle else ""
        lines = Lines()
        r = self.the(it)
        if v.chance(0.25):
            if not dx:
                raise No("it is in the middle")
            lines.mates.append(f"{p}.{side} > {face}{tail}")
            say = v.pick(f"move {r} to the middle of the plate", f"centre {r} on the plate", f"put {r} in the middle", f"{r} should sit in the centre of the plate")
            return Piece("move", say, lines, [{"op": "end", "part": it.ids[0], "plate": p, "side": "middle"}], set(it.ids))
        right = v.chance(0.5)
        far = v.size(5, 40)
        t, w = v.length(far)
        lines.mates.append(f"{p}.{side} > {face} dx={dx or ''}{('+' if dx else '') if right else '-'}{w}{tail}")
        way, back = ("right", "left") if right else ("left", "right")          # too far to the left: it has to go right
        say = v.pick(f"move {r} {t} to the {way}", f"shift {r} {t} to the {way}", f"move {r} {t} {way}", f"slide {r} {t} to the {way}", f"{r} should sit {t} further to the {way}", f"nudge {r} {way} by {t}",
                     *[f"{r} is {t} too far to the {back}", f"{r} is {t} too far {back}", f"{r} ended up {t} too far to the {back}, move it back"] * (2 if v.chance(0.5) else 1))
        return Piece("move", say, lines, [{"op": "move", "part": it.ids[0], "plate": p, "value": far if right else -far}], set(it.ids))

    def flip(self) -> Piece:
        s, v = self.s, self.v
        it = self.pick_item("motor")
        line = s.placing(it)
        got = re.match(r"(\w+)\.(top|bottom) > ", line)
        if not got or any(x.kind == "gear" for x in s.items):
            raise No("not on a plate")
        p, side = got.groups()
        new = "top" if side == "bottom" else "bottom"
        lines = Lines()
        lines.mates.append(line.replace(f"{p}.{side} >", f"{p}.{new} >", 1))
        r = self.the(it, "motor")
        plate = self.the(s.item(p)) if s.item(p) and s.item(p).names else "the plate"
        say = (v.pick(f"put {r} on top of {plate} instead", f"move {r} to the top of {plate}", f"flip {r} to the other side of {plate}", f"mount {r} on top instead of underneath") if new == "top" else
               v.pick(f"put {r} under {plate} instead", f"move {r} to the underside of {plate}", f"flip {r} to the other side of {plate}", f"mount {r} underneath instead of on top"))
        return Piece("move", say, lines, [{"op": "flip", "parts": it.ids}], set(it.ids),
                     facts=[{"fact": "motor_on_plate", "motor": m, "plate": p, "side": "above" if new == "top" else "below"} for m in it.ids],
                     stale=lambda x: x["fact"] == "motor_on_plate" and x["motor"] in it.ids)

    def pitch(self) -> Piece:
        s, v = self.s, self.v
        it = self.pick_item("motor", "block", "angle", where=lambda x: x.star is not None and x.n in (2, 3))
        line = s.placing(it)
        got = re.fullmatch(r"(\S+ > \S+) at=(\S+)", line)
        rows = [x.split(",") for x in got[2].split(";")] if got else []
        if not rows or any(len(r) != 2 or r[1] != "0" or not re.fullmatch(r"-?[\d.]+", r[0]) for r in rows) or abs(sum(float(r[0]) for r in rows)) > 1e-6:
            raise No("not in a plain row")
        now = float(rows[1][0]) - float(rows[0][0])
        far = v.size(max(45, now * 0.7), now * 1.5)
        if abs(far - now) < 1:
            raise No("already so")
        t, w = v.length(far)
        lines = Lines()
        lines.mates.append(f"{got[1]} at=" + (f"-{w}/2,0;{w}/2,0" if it.n == 2 else f"-{w},0;0,0;{w},0"))
        r = self.the(it)
        say = v.pick(f"put {r} {t} apart", f"space {r} {t} apart", f"{r} should be {t} apart", f"set the distance between {r} to {t}")
        return Piece("move", say, lines, [{"op": "pitch", "parts": it.ids, "value": far}], set(it.ids))

    def gap(self) -> Piece:
        s, v = self.s, self.v
        it = self.pick_item("post", where=lambda x: x.what in ("post", "spacer") and x.star is not None)
        pair = [x for x in s.facts if x["fact"] == "over"]
        if len(pair) != 1 or not s.lines(f"{pair[0]['lower']}.top > {pair[0]['upper']}.bottom"):
            raise No("not two plates")
        if it.stem != "post" and f"+{it.ids[0]}.height" not in s.lines(f"{pair[0]['lower']}.top > {pair[0]['upper']}.bottom")[0]:
            raise No("something else holds it up")
        d = DIMS["post"][0]
        now = s.value(it, d)
        lo, up = pair[0]["lower"], pair[0]["upper"]
        top = self.the(s.item(up)) if s.item(up).names else "the top plate"
        lines = Lines()
        if v.chance(0.5):
            val = v.size(5, 40)
            big = v.chance(0.6)
            if not big and now - val < 20:
                raise No("too low")
            t, w = v.length(val)
            self.set_size(lines, it, "height", lambda old: f"{old}{'+' if big else '-'}{w}")
            say = v.pick(f"{'raise' if big else 'lower'} {top} by {t}", f"{'lift' if big else 'lower'} {top} {t}", f"I need {t} {'more' if big else 'less'} space between the plates",
                         f"{top} is {t} too {'low' if big else 'high'}", f"the plates are {t} too {'close' if big else 'far apart'}", f"bring {top} {t} {'up' if big else 'down'}")
            op = {"op": "gap", "lower": lo, "upper": up, "how": "by", "value": val if big else -val}
        else:
            val = v.size(max(20, now * 0.6), now * 1.6)
            if abs(val - now) < 1:
                raise No("already so")
            t, w = v.length(val)
            self.set_size(lines, it, "height", lambda old: w)
            say = v.pick(f"leave {t} between the plates", f"the gap between the plates should be {t}", f"put {top} {t} above the lower one", f"I need {t} of space between the two plates",
                         f"bring {top} {'up' if val > now else 'down'} until it is {t} above the lower one", f"{'raise' if val > now else 'lower'} {top} to leave {t} between the plates")
            op = {"op": "gap", "lower": lo, "upper": up, "how": "to", "value": val}
        return Piece("size gap", say, lines, [op, {"op": "size", "parts": it.ids, "dim": "height", "param": "height", "how": op["how"], "value": op["value"]}], set(it.ids))

    # ---------------------------------------------------------------- gears and what the machine has to do
    def gears(self) -> Piece:
        s, v, rng = self.s, self.v, self.rng
        if not {"gear", "pinion"} <= set(s.part):
            raise No("no gears")
        if "back" in s.part and "back.length" not in s.w.linked:
            raise No("its housing has a fixed size")
        z1, z2 = (int(s.res.values[p]["teeth"]) for p in ("pinion", "gear"))
        roll = rng.random()
        lines = Lines()
        if roll < 0.45:
            k = rng.choice([x for x in (1.5, 2, 2.5, 3, 3.5, 4) if abs(z1 * x - round(z1 * x)) < 1e-9 and abs(z1 * x - z2) > 0.5])
            t = v.mark(rng.choice([f"{f(k)}:1", f"{f(k)} to 1", f"{f(k)} : 1"]), k, "n")
            lines.set("gear", teeth=f"{s.text('pinion', 'teeth')}*{f(k)}")
            say = v.pick(f"make the ratio {t}", f"change the gear ratio to {t}", f"I need a {t} reduction instead", f"the gears should give {t}")
            ops = [{"op": "teeth", "parts": ["gear"], "value": round(z1 * k)}]
        elif roll < 0.8:
            big = rng.random() < 0.7
            pid, now = ("gear", z2) if big else ("pinion", z1)
            new = rng.choice([x for x in range(max(16, int(now * 0.7)), int(now * 1.5)) if x != now])
            t = v.mark(str(new), float(new), "n")
            name = rng.choice(s.item(pid).names or [pid])
            lines.set(pid, teeth=str(new))
            say = v.pick(f"the {name} should have {t} teeth", f"give the {name} {t} teeth", f"change the {name} to {t} teeth", f"use a {t} tooth {name}" if not t.startswith(("8", "11", "18")) else f"{t} teeth on the {name}")
            ops = [{"op": "teeth", "parts": [pid], "value": new}]
        else:
            now = float(s.res.values["pinion"]["module"])
            new = rng.choice([x for x in (1, 1.25, 1.5, 2) if abs(x - now) > 0.01])
            t = v.mark(f(new), float(new), "n")
            lines.set("pinion", module=f(new))
            say = v.pick(f"use module {t} gears", f"change the gears to module {t}", f"make the gears module {t}", f"module {t} for both gears")
            ops = [{"op": "module", "parts": ["pinion", "gear"], "value": new}]
        return Piece("gears", say, lines, ops, {"pinion", "gear"})

    def duty(self) -> Piece:
        s, v, rng = self.s, self.v, self.rng
        d = s.w.s.duty
        if d is None:
            raise No("no duty")
        lines = Lines()
        key = rng.choice({"wheeled_base": ["payload_kg", "payload_kg", "slope_deg"], "gear_drive": ["load_torque_ncm"], "gripper": ["payload_kg", "object_width"]}[d.kind])
        now = float(getattr(d, key))
        if key == "payload_kg":
            small = d.kind == "gripper"
            new = rng.choice([x for x in ((0.05, 0.08, 0.12, 0.15, 0.2, 0.25) if small else (0.5, 1, 1.5, 2, 2.5, 3)) if abs(x - now) > 1e-9])
            if rng.random() < 0.3:
                add = rng.choice([0.02, 0.05, 0.1] if small else [0.2, 0.5, 1])
                t = v.mark(f"{f(add * 1000)}{v.gap}g" if add < 1 else f"{f(add)}{v.gap}kg", add, "kg")
                lines.duty[key] = f"{shorthand._plain(now)}+{f(add)}"
                say = v.pick(f"it has to {'lift' if small else 'carry'} {t} more", f"add {t} to the load it {'holds' if small else 'carries'}")
                return Piece("duty", say, lines, [{"op": "duty", "key": key, "how": "by", "value": add}], {"duty"}, alone=True)
            t = v.mark(f"{f(new * 1000)}{v.gap}g" if new < 1 else f"{f(new)}{v.gap}kg", new, "kg")
            say = v.pick(f"it has to {'hold' if small else 'carry'} {t}", f"the {'object weighs' if small else 'payload is'} {t}", f"check it for {t} instead", f"it should be able to {'lift' if small else 'carry'} {t}")
        elif key == "slope_deg":
            new = rng.choice([x for x in (3, 4, 6, 8, 10) if x != now])
            t = v.mark(f"{new}{v.pick(' degree', '°', ' deg')}", float(new), "n")
            say = v.pick(f"it has to climb {W.article(marked(t))} slope", f"it should get up {W.article(marked(t))} ramp", f"make the slope {t}".replace(" degree", " degrees"))
        elif key == "object_width":
            new = rng.choice([x for x in (20, 25, 30, 35, 45) if x != now])
            t, _ = v.length(new)
            say = v.pick(f"it has to grip something {t} wide", f"the object is {t} wide")
        else:
            new = rng.choice([x for x in (20, 30, 40, 60, 75, 80, 90, 100) if x != now])
            t = v.mark(v.pick(f"{new} N·cm", f"{new} Ncm", f"{f(new / 100)} Nm"), float(new), "ncm")
            say = v.pick(f"the output has to turn a load of {t}", f"it needs to deliver {t}", f"check it for {t} at the output")
        lines.duty[key] = f(new)
        return Piece("duty", say, lines, [{"op": "duty", "key": key, "how": "to", "value": float(new)}], {"duty"}, alone=True)

    # ---------------------------------------------------------------- what can't be done
    def cannot(self) -> Piece:
        s, v, rng = self.s, self.v, self.rng
        roll = rng.random()
        op: dict[str, Any] = {"op": "cannot"}
        if roll < 0.45:
            what, adds = rng.choice(LACKING)
            x = rng.choice(adds)
            motors = s.of("motor")
            ways = [f"add {x}", f"add {x}", f"put {x} on it", f"can it have {x}", f"I also want {x}", f"now add {x} to it", f"give it {x}"]
            some = [i for i in s.items if i.names and i.n == 1]
            if some:
                ways += [f"put {x} on {self.the(rng.choice(some))}", f"replace {self.the(rng.choice(some))} with {x}"]
            if motors and what in ("servo motors", "DC motors", "NEMA 23 motors", "engines or pumps", "pneumatic parts", "hydraulic parts", "solenoids"):
                ways = [f"use {x} instead of {self.the(motors[0], 'motor')}", f"swap {self.the(motors[0], 'motor')} for {x}", f"replace {self.the(motors[0], 'motor')} with {x}", f"drive it with {x} instead"] + ways[:2]
            say, why, op["why"] = rng.choice(ways), f"FORGE's parts include no {what}", "lacking"
        elif roll < 0.75:
            here = {x.what for x in s.items} | {x.kind for x in s.items}
            names = {n for x in s.items for n in (*CALLED[x.what], *x.names, x.own)}
            options = [k for k in ("wheel", "arm", "disc", "gear", "block", "leg", "bearing", "shaft", "motor", "bracket", "spacer", "lid", "top plate") if k not in here and k not in names
                       and not (k == "spacer" and "post" in here) and not (k == "bracket" and here & {"angle", "support", "bracket"}) and not (k == "lid" and "cover" in here)
                       and not (k == "top plate" and (here & {"upper", "top_deck", "cover"} or any(x.first in ("upper", "top", "second") or x.n > 1 and x.kind == "plate" for x in s.items))) and not (k == "gear" and "pinion" in here)]
            if not options:
                raise No("everything is here")
            k = rng.choice(options)
            many = k in ("leg", "spacer", "bearing")
            r, n = "the " + (plural(k) if many else k), plural(k) if many else k
            t = v.length(v.size(10, 60))[0]
            say = rng.choice([f"make {r} {v.pick('bigger', 'longer', 'smaller', 'thicker')}", f"remove {r}", f"make {r} {t} {v.pick('longer', 'wider')}", f"move {r} {t} to the left", f"make {r} aluminium", f"take {r} off",
                              f"{r} {'are' if many else 'is'} too small"])
            why, op["why"], op["is"] = f"there {'are' if many else 'is'} no {n} on this machine", "absent", k
        elif roll < 0.83:
            say = rng.choice(["undo", "undo that", "undo the last change", "go back", "go back to how it was", "revert that", "put it back the way it was", "undo my last edit", "no, the previous one was better", "take that back",
                              "restore the previous version", "ctrl z", "that was wrong, go back one step"])
            why, op["why"] = "the machine before this one isn't known here; the Undo button brings it back", "undo"
        elif roll < 0.9:
            its = [x for x in s.items if x.kind in ("bearing", "motor") and x.names and s.part[x.ids[0]].hardware != "nema17"]
            if not its:
                raise No("nothing bought here")
            it = rng.choice(its)
            t = v.length(v.size(5, 30))[0]
            bear = it.kind == "bearing"
            say = f"make {self.the(it, it.kind)} {t} {'wider' if bear else 'longer'}" if v.chance(0.6) else f"{'widen' if bear else 'shorten'} {self.the(it, it.kind)} by {t}"
            why, op["why"], op["parts"] = f"{'a bearing' if bear else 'that motor'} is a bought part with fixed sizes", "fixed", it.ids
        else:
            say = rng.choice(NOT_A_CHANGE)
            some = [i for i in s.items if i.names]
            if some and rng.random() < 0.5:
                it = rng.choice(some)
                r, is_ = self.the(it), "is" if it.n == 1 else "are"
                say = rng.choice([f"how heavy {is_} {r}?", f"what {is_} {r} made of?", f"why {is_} {r} there?", f"how long does it take to print {r}?", f"paint {r} {v.pick('red', 'black', 'blue', 'white')}",
                                  f"what {'does' if it.n == 1 else 'do'} {r} do?", f"will {r} break?", f"where can I buy {r}?", f"tell me about {r}", f"show me {r} from below", f"{is_} {r} strong enough?", f"hide {r}"])
            why, op["why"] = "that isn't a change to the machine's parts, sizes or materials", "no change"
        lines = Lines()
        lines.drops = ["cannot " + why]
        return Piece("cannot", say, lines, [op], set(), alone=True)


def marked(t: str) -> str:
    return t


def times(old: str, k: str) -> str:
    """old x k, with brackets where old is a sum."""
    if k == "0.5":
        k, sign = "2", "/"
    else:
        sign = "*"
    return (old if re.fullmatch(r"[\w.]+(\*[\w.]+)*", old) else f"({old})") + sign + k


LACKING: list[tuple[str, list[str]]] = [
    ("springs", ["a spring", "a spring under the plate", "a coil spring", "spring suspension"]), ("servo motors", ["a servo", "an SG90 servo", "a hobby servo"]),
    ("DC motors", ["a DC motor", "a brushless motor", "a 12 V gear motor", "a drone motor"]), ("NEMA 23 motors", ["a NEMA 23", "a NEMA 23 motor", "a NEMA 23 stepper"]),
    ("belts or pulleys", ["a timing belt", "a belt drive", "a GT2 belt and pulleys", "a pulley"]), ("chains or sprockets", ["a chain drive", "a chain and two sprockets", "a sprocket"]),
    ("worm gears", ["a worm gear", "a worm drive"]), ("bevel gears", ["a bevel gear", "a pair of bevel gears"]), ("planetary gears", ["a planetary gearbox", "a planetary stage"]),
    ("rack and pinion gears", ["a gear rack", "a rack and pinion"]), ("lead screws or ball screws", ["a lead screw", "a ball screw", "a T8 lead screw"]),
    ("linear rails or linear bearings", ["a linear rail", "an MGN12 rail", "a linear bearing"]), ("pneumatic parts", ["an air cylinder", "a pneumatic cylinder", "a suction cup"]),
    ("hydraulic parts", ["a hydraulic ram", "a hydraulic cylinder"]), ("electronics", ["a Raspberry Pi", "a battery", "an Arduino", "a fan", "a camera", "a limit switch", "LEDs", "a distance sensor"]),
    ("solenoids", ["a solenoid", "an electromagnet"]), ("magnets", ["magnets", "a neodymium magnet"]), ("ropes or cables", ["a rope winch", "a steel cable", "a string drive"]),
    ("clutches or brakes", ["a brake", "a clutch", "a disc brake"]), ("hinges", ["a hinge", "a hinged door", "a hinged lid"]), ("shaft couplings", ["a flexible coupling", "a universal joint"]),
    ("cams or ratchets", ["a cam", "a ratchet", "a Geneva drive"]), ("engines or pumps", ["a pump", "a petrol engine", "a water pump"]), ("heaters", ["a heated bed", "a hot end", "a heater"]),
    ("tracks", ["rubber tracks", "caterpillar tracks"]), ("casters that swivel", ["a swivel caster", "caster wheels"]), ("propellers", ["a propeller", "propellers"]),
    ("seals", ["an O-ring", "shaft seals"]), ("glass or lenses", ["a lens", "a mirror", "a glass window"])]
NOT_A_CHANGE = ["how much does it weigh?", "is it strong enough?", "what does this cost?", "how do I print this?", "thanks, looks great", "what is the arm made of?", "email this to my teacher", "paint it red",
                "make it blue", "can you explain how it works?", "what's the weather like", "write me a poem about motors", "export it as STL", "who made you?", "make it talk", "make it better", "surprise me",
                "fix it", "make it cooler", "is this safe?", "what would you change?", "can it fly?", "show me the back", "zoom in", "spin it round", "save it", "hello", "why is that check yellow?", "how fast can it go?",
                "translate this into Spanish", "make it look nicer", "print it for me", "order the parts", "do something else", "hmm", "ok"]

SIMPLE: list[tuple[str, float, Callable[[Maker], Piece]]] = [
    ("to", 18, lambda m: m.sizes("to")), ("by", 18, lambda m: m.sizes("by")), ("times", 8, lambda m: m.sizes("times")), ("vague", 9, lambda m: m.sizes("vague")),
    ("bigger", 1.5, Maker.bigger_plate), ("sturdier", 2, Maker.sturdier), ("material", 8, Maker.material), ("motor", 3, Maker.motor), ("bearing", 2.5, Maker.bearing), ("screws", 5, Maker.screws),
    ("remove", 9, Maker.remove), ("swap", 10, Maker.swap), ("add_load", 6, Maker.add_load), ("add_block", 6, Maker.add_block), ("legs", 3, Maker.legs), ("plate", 3, Maker.second_plate),
    ("second", 4.5, Maker.second_motor), ("holes", 4, Maker.holes), ("move", 9, Maker.move), ("flip", 7, Maker.flip), ("pitch", 16, Maker.pitch), ("gap", 12, Maker.gap), ("gears", 18, Maker.gears),
    ("duty", 6, Maker.duty)]
JOINED = ("to", "by", "times", "vague", "material", "screws", "remove", "swap", "add_load", "add_block", "holes", "gap", "gears", "move")


def _piece(m: Maker, names: tuple[str, ...] = ()) -> Piece:
    rows = [x for x in SIMPLE if not names or x[0] in names]
    return m.rng.choices(rows, [x[1] for x in rows])[0][2](m)


ASKED = ("can ", "could ", "isn't ", "aren't ")


def _dress(v: Say, text: str, question: bool) -> str:
    """Openings and endings around the change itself."""
    imperative = re.match(r"(make|set|change|use|switch|increase|reduce|add|take|put|lengthen|shorten|widen|narrow|double|halve|swap|replace|fasten|hold|remove|get|delete|drop|lose|leave|bolt|screw|stand|give|drill|move|shift|"
                          r"slide|nudge|centre|flip|mount|space|raise|lower|lift|attach|have|spin)\b", re.sub(f"^{OPEN}\\d+{MID}", "", text))
    if text.startswith(ASKED):
        return text + "?"
    if v.terse:
        return text
    if imperative:
        head = v.rng.choices(["", "please ", "can you ", "could you ", "now ", "ok now ", "ok, ", "actually, ", "I'd like you to ", "let's ", "hmm, ", "could you please ", "next, ", "also "],
                             [46, 8, 9, 6, 6, 3, 3, 5, 2, 2, 2, 2, 2, 3])[0]
    else:
        head = v.rng.choices(["", "ok, ", "hmm, ", "actually, ", "I think "], [80, 5, 5, 5, 5 if not text.startswith(("I ", "I'd", "let's", "it ")) and " should " in text else 0])[0]
    ask = head.startswith(("can ", "could "))
    tail = v.rng.choices(["", " please", " and keep everything else the same", ", the rest can stay as it is", ", thanks", ". Don't change anything else", ". Leave the rest alone"], [78, 6, 4, 3, 4, 3, 2])[0]
    if "please" in head:
        tail = tail.replace(" please", "")
    end = "?" if ask and "." not in tail else v.pick(".", ".", ".", "")
    return head + text + tail + end


def propose(spec: dict[str, Any], facts: list[dict[str, Any]], rng: random.Random) -> Edit:
    """A change to this machine. Draws again from the same random state until one fits, so a state always gives the same change."""
    scene = Scene(spec, facts)
    roll = rng.random()
    for tries in range(400):
        if tries == 200:                                              # two changes don't fit on every machine
            roll = 0.2
        m = Maker(scene, rng)
        v = m.v
        try:
            if roll < 0.1:
                p = m.cannot()
                text = p.ask if p.ask.endswith("?") else _dress(v, p.ask, False) if p.ops[0]["why"] in ("lacking", "absent", "fixed") else p.ask
                pieces = [p]
            elif roll < 0.74:
                pieces = [_piece(m)]
                text = _dress(v, pieces[0].ask, False)
            else:
                n = 2 if rng.random() < 0.78 else 3
                pieces, listed = [], ""
                for _ in range(n):
                    p = _piece(m, JOINED)
                    if any(p.touches & q.touches for q in pieces) or p.alone:
                        raise No("two changes to one part")
                    if p.ask.startswith(ASKED):
                        raise No("a question inside a list")
                    pieces.append(p)
                if all(p.make for p in pieces) and rng.random() < 0.6:
                    a = [f"{p.make[0]} {p.make[1]}" for p in pieces]
                    text = "make " + (", ".join(a[:-1]) + " and " + a[-1])
                elif rng.random() < 0.75:
                    a = [p.ask for p in pieces]
                    text = ", ".join(a[:-1]) + v.pick(" and ", ", and ", " and also ", ", then ") + a[-1]
                elif rng.random() < 0.6:
                    text = v.pick(". ", ". Also ", "; ").join(p.ask for p in pieces)
                else:                                                 # a list with a heading
                    say = [f"{p.make[0]} {p.make[1]}" if p.make and rng.random() < 0.5 else p.ask for p in pieces]
                    count = {2: "two", 3: "three"}[n]
                    head = v.pick(f"{count} changes", f"{count} more changes", "a few changes", "some changes", "changes", "to do", f"{count} small edits")
                    body = v.pick("; ".join(say), ", ".join(say[:-1]) + ", and " + say[-1], ". ".join(say), " ".join(f"{i}) {x}" for i, x in zip("abc", say)), " - " + " - ".join(say))
                    listed = f"{head}: {body.strip()}"
                text = listed if listed else _dress(v, text, False)
            lines = Lines()
            for p in pieces:
                lines.add(p.lines)
            answer = lines.text()
            own_edit.apply(spec, answer)                              # sizes that don't go together are drawn again
        except No:
            continue
        except (IndexError, ValueError, KeyError):                    # no such size, or a machine written in an unusual way
            continue
        request, claims = v.finish(text)
        gone = {i for p in pieces for op in p.ops if op["op"] == "gone" for i in op["parts"]}
        keep = [x for x in facts if x["fact"] != "whole" and not any(p.stale(x) for p in pieces)
                and not gone & {i for y in x.values() for i in (y if isinstance(y, list) else [y]) if isinstance(i, str)}]
        return Edit([p.kind for p in pieces], request, answer, [op for p in pieces for op in p.ops], claims, keep + [x for p in pieces for x in p.facts])
    raise RuntimeError("no change fits this machine")
