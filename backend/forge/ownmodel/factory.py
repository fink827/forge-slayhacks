"""Requests in plain words and the shorthand of a machine that answers each: made by code, from a seed.

    generate(seed) -> Pair(request, shorthand, claims, facts, family, …)

A machine is put together from small blocks: a plate, and on it motors, brackets, blocks, bearings, shafts, gears, legs, and
another plate above on spacers with blocks of its own. Each block knows how much room it takes, writes its own lines of
shorthand and can say itself in several ways. Which sizes the request states is drawn at random. Every size it doesn't state
is the same plain choice each time, or follows from the stated ones by a rule, so that the text of a request is enough to
tell its machine.

`claims` are the numbers of the request, each with its place in the text and what it says about which part; `facts` are what
the words say without a number (the motor is below, the disc is on that shaft). verify.py measures both on the built machine.
Nothing here has been checked: a pair counts only after verify.py. Ordinary code, no model.
"""
from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Callable

from . import words as W
from .words import Named, Voice

FLANGE = 42.3                       # a NEMA 17's square face, mm (the library's own prop; a test compares them)
BEARINGS = {"625": (5, 16, 5), "626": (6, 19, 6), "688": (8, 16, 5), "608": (8, 22, 7), "6000": (10, 26, 8), "6001": (12, 28, 8),
            "6200": (10, 30, 9), "6201": (12, 32, 10), "6002": (15, 32, 9), "6202": (15, 35, 11), "6204": (20, 47, 14)}
USUAL = {5: "625", 6: "626", 8: "608", 10: "6000", 12: "6001", 15: "6002", 20: "6204"}     # the bearing for a shaft nobody named one for
ABOVE = 4                           # mm between a plate (with the heads of M3 screws on it) and what turns over it
METALS = ("al6061", "steel1018", "ss304", "brass", "pom")                                    # made parts of these aren't 3D printed
HOLE = {"M3": 3.4, "M4": 4.5, "M5": 5.5}       # clearance holes, ISO 273 medium


@dataclass
class Pair:
    seed: int
    family: str
    request: str
    shorthand: str
    claims: list[dict[str, Any]]
    facts: list[dict[str, Any]]
    blocks: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return dict(self.__dict__)


def up(v: float, step: float = 10) -> float:
    return math.ceil(v / step - 1e-9) * step


def f(v: float) -> str:
    return f"{round(v, 4):g}"


def move(dx: float | str = 0, dy: float | str = 0, angle: float | str = 0) -> str:
    out = ""
    for k, v in (("dx", dx), ("dy", dy), ("angle", angle)):
        t = v if isinstance(v, str) else f(v)
        if t not in ("0", "-0"):
            out += f" {k}={t}"
    return out


class Retry(Exception):
    """This draw doesn't fit together; the next one is tried."""


class Work:
    """One machine being put together: its lines of shorthand, its facts, and the voice that describes it."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.v = Voice(rng)
        self.detail = rng.choice([0.1, 0.25, 0.45, 0.65, 0.85])       # how likely a size is to be stated
        self.parts: list[str] = []
        self.mates: list[str] = []
        self.joints: list[str] = []
        self.facts: list[dict[str, Any]] = []
        self.ids: set[str] = set()
        self.name = ""
        # "all printed parts in PLA": then no part has a material of its own, and the sentence stands at the end
        self.base = rng.choice(["pla", "abs", "asa", "nylon", "petg", "pc"]) if rng.random() < 0.08 else None
        self.printed: list[str] = []
        self.duty = ""
        self.blocks: list[Any] = []
        self.decks: list[Deck] = []
        self.free = 0.15                                              # how often a shaft carries something less usual, or two things

    # ---------------------------------------------------------------- drawing sizes
    def size(self, lo: float, hi: float, step: float = 5) -> float:
        """A size someone would ask for: on this person's grid (half inches for who writes inches)."""
        if self.v.unit == "inch" and hi >= 25.4 and self.rng.random() < 0.85:
            q = [k / 2 for k in range(1, 40) if lo <= k * 12.7 <= hi]
            if q:
                return round(self.rng.choice(q) * 25.4, 4)
        a, b = math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9)
        k = [a + i for i in range(max(b - a, 0) + 1)]
        whole = [x for x in k if (x * step) % 10 == 0]
        return round(self.rng.choice(whole if whole and self.rng.random() < 0.6 else k) * step, 4)

    def said(self, weight: float = 1.0) -> bool:
        return self.rng.random() < self.detail * weight

    def stated(self, want: dict[str, tuple[float, float, float, float]], least: int = 0) -> dict[str, float]:
        """Draws which of the sizes are stated, and their values: {dimension: (low, high, step, weight)}."""
        out = {d: self.size(lo, hi, step) for d, (lo, hi, step, w) in want.items() if self.said(w)}
        if len(out) < least:
            d, (lo, hi, step, _) = next(iter(want.items()))
            out = {d: self.size(lo, hi, step)} | out
        return out

    def material(self, weight: float = 0.25, metal: bool = True) -> str | None:
        if self.base or not self.said(weight):
            return None
        return self.rng.choice(["petg", "pla", "abs", "nylon", "asa", "pom"] + (["al6061"] * 5 + ["steel1018", "ss304", "brass"] if metal else []))

    # ---------------------------------------------------------------- the shorthand
    def part(self, pid: str, shape: str, material: str = "", **sizes: Any) -> None:
        stem, group, n = pid.partition("_*")
        new = [f"{stem}_{i}" for i in range(1, int(n) + 1)] if group else [pid]
        self.ids |= set(new)
        if self.base and material == "petg":
            material = self.base
            self.printed += new
        self.parts.append(" ".join(x for x in [f"{pid}:", shape, material, *(
            f"{k}={v if isinstance(v, str) else ('yes' if v else 'no') if isinstance(v, bool) else f(v)}" for k, v in sizes.items())] if x))

    def fact(self, what: str, **kw: Any) -> None:
        self.facts.append({"fact": what} | kw)

    def new(self, base: str, where: str = "") -> str:
        """An id that isn't taken: the plain word, or with the plate's name in front."""
        for name in (base, f"{where}_{base}", f"second_{base}", f"third_{base}"):
            if name.strip("_") == name and not any(i == name or i.startswith(name + "_") and i[len(name) + 1:].isdigit() for i in self.ids):
                return name
        raise Retry(f"no free id for {base}")

    def call(self, kind: str, n: int = 1, where: str = "", noun: str | None = None, **kw: Any) -> Named:
        """Names a part, or `n` alike, by the word the request will use for it; its id is that word (a drum's is `drum`)."""
        noun = noun or self.v.pick(W.NOUNS[kind])
        p = self.v.named(ids(self.new(W.slug(noun), where), n), kind, noun, **kw)
        self.ids |= set(p.ids)
        return p

    def rename(self, taken: set[str]) -> None:
        """Every made part gets the word the request calls it by as its id: a "shelf" is `shelf`, four "feet" `foot_1` … `foot_4`.
        An id that is taken stays as it was. Lines, facts and claims all follow."""
        stems = {re.sub(r"_\d+$", "", i) for i in self.ids | taken} | self.ids | taken
        changed: dict[str, str] = {}
        for p in self.v.parts:
            old, new = p.stem, W.slug(p.noun)
            if p.kind in ("motor", "bearing") or old in taken or p.n == 1 and re.search(r"_\d$", old) or new in stems or not new.isidentifier() or p.ids[0] not in self.ids or any(not i.startswith(old) for i in p.ids) or p.ids != ids(old, p.n):
                continue
            stems.add(new)
            changed |= {old: new} | {a: new + a[len(old):] for a in p.ids}
            for lines in (self.parts, self.mates, self.joints):
                lines[:] = [_renamed(ln, old, new) for ln in lines]
            self.duty = _renamed(self.duty, old, new)
            p.ids = [changed[a] for a in p.ids]

        def follow(x: Any) -> Any:
            return changed.get(x, x) if isinstance(x, str) else [follow(y) for y in x] if isinstance(x, list) else x
        self.ids = {changed.get(i, i) for i in self.ids}
        self.printed = follow(self.printed)
        for q in self.facts:
            q |= {k: follow(x) for k, x in q.items() if k not in ("fact", "where", "side", "is_")}
        for c in self.v.claims:
            c |= {k: follow(c[k]) for k in ("parts", "over", "into", "by", "groups", "pairs") if k in c}

    def text(self) -> str:
        return "\n".join(([f"name {self.name}"] if self.name else []) + self.parts + self.mates + self.joints + ([self.duty] if self.duty else []))

    def say(self, *ways: Callable[[], str]) -> str:
        return self.rng.choice(ways)()


def _renamed(line: str, old: str, new: str) -> str:
    """One line with a part's id (or a group's) changed; the words of the language itself stay."""
    if line.startswith(("from ", "name ", "cannot ")):
        return line
    head, colon, rest = line.partition(": ")
    me = rf"{re.escape(old)}(?=(?:_\d+|_\*\d*)?(?![\w*]))"
    if colon and re.fullmatch(r"[a-z]\w*(\*\d+)?", head):                # a part's own line: after the colon an id has a dot behind it
        return re.sub("^" + me, new, head) + colon + re.sub(rf"(?<![\w.]){me}(?=(?:_\d+|_\*)?\.)", new, rest)
    return re.sub(rf"(?<![\w.]){me}(?!=)", new, line)


def less(whole: str, part: str, half: bool = False) -> str:
    """whole - part, or the place that puts a part in the middle of the whole: (whole - part) / 2."""
    part = f"({part})" if "+" in part else part
    return f"{whole}/2-{part}/2" if half else f"{whole}-{part}"


def ids(stem: str, n: int) -> list[str]:
    return [stem] if n == 1 else [f"{stem}_{i}" for i in range(1, n + 1)]


def star(stem: str, n: int) -> str:
    return stem if n == 1 else stem + "_*"


def many(stem: str, n: int) -> str:
    return stem if n == 1 else f"{stem}_*{n}"


# ------------------------------------------------------------------------------------------ what turns on a shaft
USUALS = ("arm", "arm", "arm", "disc", "disc", "disc", "wheel", "wheel", "wheel")
KINDS = ("arm", "arm", "disc", "disc", "wheel", "wheel", "drum", "drum", "pulley", "gear")


class Load:
    """What sits on a shaft: an arm, a disc, a wheel, a drum, a pulley or collar, or a gear; `n` of them when each of a group of
    shafts has its own, or when a `Row` puts them on one shaft."""

    def __init__(self, w: Work, kinds: tuple[str, ...] | None = None, longest: float = 160, n: int = 1, widest: float = 30,
                 end_ok: bool = True, least: int = 0):
        self.w, self.n = w, n
        kinds = kinds or (KINDS if w.rng.random() < w.free + 0.1 else USUALS)
        self.kind = k = w.rng.choice(kinds)
        self.end = False
        longest = max(longest, 40)
        metal = k not in ("wheel", "gear")
        if k == "arm":
            self.said = w.stated({"length": (40, min(longest, 200), 5, 1.6), "width": (12, 30, 1, 0.8), "thickness": (5, min(16, widest), 1, 0.8)}, least)
            self.size = {"length": 80.0, "width": 20.0, "thickness": 10.0} | self.said
            self.size["length"] = self.said.get("length", min(80.0, longest))
            self.end = end_ok and w.rng.random() < 0.4 and 2 * (self.size["length"] - 10) <= longest * 1.3
            self.radius = math.hypot(self.size["length"] - 10 if self.end else self.size["length"] / 2, self.size["width"] / 2)
            self.depth, self.along = self.size["thickness"], "height"
        elif k == "gear":
            self.said = w.stated({"face_width": (5, min(14, widest), 1, 0.6)})
            self.say_module, self.say_teeth = w.said(0.7), w.said(1.5)
            self.m, self.z = w.rng.choice([1, 1.5, 2, 2, 2.5]) if self.say_module else 1.5, w.rng.randint(22, 48) if self.say_teeth else 30
            self.size = {"face_width": 8.0} | self.said
            self.radius = self.m * (self.z + 2) / 2
            if 2 * self.radius > longest:
                raise Retry("the gear is too large here")
            self.depth, self.along = self.size["face_width"], "face_width"
        elif k == "wheel":
            self.said = w.stated({"diameter": (40, min(longest, 150), 5, 1.6), "width": (10, min(30, widest), 1, 0.8)}, least)
            self.size = {"diameter": min(60.0, longest), "width": 15.0} | self.said
            self.radius, self.depth, self.along = self.size["diameter"] / 2, self.size["width"], "width"
        else:                                                        # round and plain, each known by its own sizes
            across, deep, name, usual = {"disc": ((30, 160), (4, 16), "thickness", (60.0, 8.0)), "drum": ((20, 80), (15, 60), "length", (40.0, 40.0)),
                                         "pulley": ((15, 60), (8, 25), "face", (30.0, 12.0))}[k]
            self.said = w.stated({"diameter": (across[0], min(longest, across[1]), 5, 1.6), name: (deep[0], max(min(deep[1], widest), deep[0]), 5 if k == "drum" else 1, 1.2 if k == "drum" else 0.8)}, least)
            self.size = {"diameter": min(usual[0], longest), name: min(usual[1], max(widest, deep[0]))} | self.said
            self.radius, self.depth, self.along = self.size["diameter"] / 2, self.size[name], "height"
        self.mat = w.material(0.2, metal=metal)
        self.hole, self.hole_in = None, 7.0                          # a hole near the free end of an arm, or near both ends
        if k == "arm" and w.said(0.4) and self.size["width"] >= 14 and self.size["length"] >= 60:
            self.hole = w.rng.choice([3, 4, 4, 5, 5, 6])
            self.say_in = w.said(0.6)
            if self.say_in:
                self.hole_in = float(w.rng.choice([6, 8, 9, 10, 12]))
        self.ring = None                                            # holes on a circle in a disc: (how many, circle, diameter)
        if k == "disc" and w.said(0.35) and self.size["diameter"] >= 50:
            circle = w.size(30, self.size["diameter"] - 15, 5)
            if 30 <= circle <= self.size["diameter"] - 15:
                self.ring = (w.rng.choice([2, 3, 4, 5, 6, 7, 8] if circle >= 35 else [2, 3, 4, 5]), circle, w.rng.choice([3, 4, 5]))

    def cuts(self, me: str) -> None:
        if self.ring:
            self.w.parts.append(f"feature {me} circular_holes count={self.ring[0]} pcd={f(self.ring[1])} diameter={self.ring[2]}")

    def name_parts(self, where: str = "", stem: str | None = None) -> None:
        w = self.w
        if stem:
            self.named = w.v.named(ids(stem, self.n), self.kind, None, sizes=dict(self.said), material=self.mat)
        else:
            self.named = w.call(self.kind, self.n, where, sizes=dict(self.said), material=self.mat)
        self.id = self.named.stem

    def long(self, i: int | None = None) -> str:
        """How much of the shaft it takes, as an expression over its own size."""
        me = self.named.ids[0] if i is None else self.named.ids[i]
        return f"{me}.{self.along}" + (f"+{me}.hub_length" if self.kind == "gear" and self.hub else "")

    hub = False                                                      # a gear on a plain shaft has a hub for its set screw

    def part(self, shaft: str, flat: bool | str, end_screw: bool) -> None:
        """Its line: `shaft` is what it is bored for; `flat` is True for a motor's, or how deep the flat of a made shaft is."""
        w, s, mat, group, me = self.w, self.size, self.mat or "petg", many(self.id, self.n), star(self.id, self.n)
        if self.kind == "arm":
            w.part(group, "box", mat, length=s["length"], width=s["width"], height=s["thickness"])
            if self.hole:
                for sign in ("",) if self.end else ("", "-"):
                    w.parts.append(f"feature {me} hole x={f'{me}.length/2-{f(self.hole_in)}' if not sign else f'{f(self.hole_in)}-{me}.length/2'} diameter={self.hole}")
        elif self.kind in ("disc", "drum", "pulley"):
            w.part(group, "cylinder", mat, diameter=s["diameter"], height=self.depth)
            self.cuts(me)
        else:
            bore = (dict(bore_diameter=f"{shaft}.diameter", flat_depth=flat) if isinstance(flat, str) else
                    dict(bore_diameter=f"{shaft}.shaft_diameter", flat_depth=f"{shaft}.shaft_diameter-{shaft}.shaft_flat_across") if flat else
                    dict(bore_type="round", bore_diameter=f"{shaft}.diameter" if end_screw else f"{shaft}.shaft_diameter"))
            if flat and self.kind == "gear":
                bore["bore_type"] = "d_shaft"
            if end_screw:
                bore["hub_diameter"] = f"{shaft}.diameter+12"
                if self.kind == "gear":
                    bore["hub_length"] = 8
            if self.kind == "gear":
                bore.pop("bore_type", None) if not flat else None
                w.part(group, "gear", mat, module=self.m, teeth=self.z, face_width=s["face_width"], **bore)
            else:
                w.part(group, "wheel", mat, diameter=s["diameter"], width=s["width"], **bore, tire_groove=False)

    def settle(self, bore: float) -> None:
        """Told the shaft's diameter when that is a plain shaft: a gear then needs a hub, which must be smaller than its teeth."""
        if self.kind == "gear" and not self.hub:
            if self.m * (self.z - 2.5) < bore + 13:
                raise Retry("the hub is as large as the gear")
            self.hub, self.depth = True, self.depth + 8

    def mate(self, on: str, me: str, offset: str, first: str, flat: bool | str) -> str:
        shaft = on.split(".")[0]
        if flat is True and self.kind in ("wheel", "gear"):         # the flat is on the last 15 mm of the shaft
            offset = f"max({offset},{shaft}.shaft_length-15)"
        if self.kind == "gear":
            return f"{on} = {me}.bore +{offset}"
        if self.kind == "wheel":
            return f"{on} = {me}.bore +{offset}+{me}.width/2" if isinstance(flat, str) else f"{on} > {me}.hub_back +{offset}"
        return f"{on} > {me}.bottom +{offset}" + (f" dx={first}.length/2-10" if self.end else "")

    def emit(self, on: str, shaft: str, offset: str, flat: bool | str = False, end_screw: bool = False) -> None:
        """`on` is the shaft's interface, `shaft` its diameter as an expression; `flat`: the shaft has a flat (a D bore fits it)."""
        w, me = self.w, star(self.id, self.n)
        self.part(shaft, flat, end_screw)
        w.mates.append(self.mate(on, me, offset, self.named.ids[0], flat))
        self.fix(on, shaft, me, end_screw)
        host = on.split(".")[0]
        for a, b in zip(self.named.ids, ids(host[:-2], self.n) if host.endswith("_*") else [host]):
            w.fact("on_shaft", part=a, shaft=b, where="end" if self.end else "centre")
            if self.kind == "arm":
                w.fact("swings", part=a, shaft=b)

    def fix(self, on: str, shaft: str, me: str, end_screw: bool) -> None:
        if self.kind in ("arm", "disc", "drum", "pulley"):
            self.w.joints.append(f"pass {on} thru {me} c=0.1")
        elif end_screw:
            self.w.joints.append(f"setscrew {me}.bore M3 onto {shaft}" + (" access" if self.kind == "wheel" else f" along={me}.face_width+4"))

    def top(self, shaft: str, where: str = "top") -> None:
        self.w.fact("along", part=self.named.ids[-1], shaft=shaft, where=where)

    def first(self, each: bool = False) -> str:
        w, p = self.w, self.named
        flat = {"arm": ("length", "width", "thickness")}.get(self.kind, ())
        bare = {"arm": "length", "gear": None}.get(self.kind, "diameter")
        v = w.v
        if each and p.n > 1:                                      # "each turning an 80 mm arm"
            one = Named([p.ids[0]], p.kind, p.noun, p.sizes, p.material)
            mark = len(v.claims)
            text = self._gear(one) if self.kind == "gear" else v.first(one, bare, flat)
            for c in v.claims[mark:]:
                c["parts"] = p.ids
            p.met = True
        else:
            text = self._gear(p) if self.kind == "gear" else v.first(p, bare, flat)
        if self.end:
            text += " " + v.pick(["fixed to the shaft at one end", "with the shaft at one end", "held at one end", "attached at its end",
                                  "that is clamped to the shaft at one end"]) if not v.terse else " fixed at one end"
        if self.hole:
            hole = v.length(self.hole, True, kind="hole", parts=p.ids, n=1 if self.end else 2)
            if self.say_in:
                far = v.length(self.hole_in, kind="hole_in", parts=p.ids, dia=self.hole)
                text += f" and {W.article(hole)} hole {far} from the other end" if self.end else f" with {W.article(hole)} hole {far} from each end"
            else:
                text += (f" and {W.article(hole)} hole at the other end" if self.end else f" with {W.article(hole)} hole {v.pick(['at each end', 'near each end'])}")
        if self.ring:
            n, circle, dia = self.ring
            number = v.count(n, True, kind="hole_count", parts=p.ids, dia=dia)
            while "pair" in number:
                number = v.count(n, True, kind="hole_count", parts=p.ids, dia=dia)
            hole = v.length(dia, True, kind="hole", parts=p.ids, n=n)
            pcd = v.length(circle, True, kind="pcd", parts=p.ids, dia=dia)
            text += v.pick([f" with {number} {hole} holes on {W.article(pcd)} circle", f" with {number} {hole} holes evenly spaced on {W.article(pcd)} bolt circle"])
        return text

    def _gear(self, p: Named) -> str:
        """A gear that only sits on the shaft: 30 teeth, module 2."""
        v = self.w.v
        p.met = True
        teeth = v.mark(str(self.z), kind="teeth", parts=p.ids, value=self.z) if self.say_teeth else ""
        module = v.pick(["module ", "mod "]) + v.mark(f(self.m), kind="module", parts=p.ids, value=self.m) if self.say_module else ""
        mat = v.mark(v.pick(W.MATERIAL_WORDS[p.material]), kind="material", parts=p.ids, value=p.material) if p.material else ""
        noun = p.plural() if p.n > 1 else p.noun
        ahead = teeth and v.chance(0.5)
        text = " ".join(x for x in [module if not ahead or v.chance(0.5) else "", mat, f"{teeth}-tooth" if ahead else "", noun] if x)
        more = ([f"{teeth} teeth"] if teeth and not ahead else []) + ([module] if module and W.bare(module) not in W.bare(text) else [])
        if "face_width" in p.sizes:
            more.append(v.length(p.sizes["face_width"], kind="size", parts=p.ids, dim="face_width") + " face width")
        if more:
            text += v.pick([" with ", " with "]) + W.join(more) if not v.terse else " " + ", ".join(more)
        if p.n > 1:
            return v.count(p.n, True, kind="count", parts=p.ids) + " " + text
        return text if v.terse else W.article(text)


class Two:
    """Two different things one after the other on the same shaft (or on each of `n` shafts)."""
    end, kind, ring = False, "two", None

    def __init__(self, w: Work, longest: float = 160, n: int = 1, widest: float = 30, inner: float = 30):
        self.w, self.n = w, n
        self.a = Load(w, KINDS, longest, n, min(widest, inner), end_ok=False)
        self.b = Load(w, tuple(k for k in KINDS if k != self.a.kind), longest, n, widest, end_ok=False)
        if self.a.depth > inner:
            raise Retry("the shaft doesn't reach the second one")
        self.radius = max(self.a.radius, self.b.radius)

    @property
    def depth(self) -> float:
        return self.a.depth + 2 + self.b.depth

    @property
    def kinds(self) -> list[str]:
        return [self.a.kind, self.b.kind]

    def settle(self, bore: float) -> None:
        self.a.settle(bore)
        self.b.settle(bore)

    def name_parts(self, where: str = "") -> None:
        self.a.name_parts(where)
        self.b.name_parts(where)

    def long(self) -> str:
        return f"{self.a.long()}+2+{self.b.long()}"

    def emit(self, on: str, shaft: str, offset: str, flat: bool | str = False, end_screw: bool = False) -> None:
        if flat is True and self.a.kind in ("wheel", "gear"):
            raise Retry("the flat of the shaft is for the outer one")
        self.a.emit(on, shaft, offset, flat, end_screw)
        inner = star(self.a.id, self.n)
        self.b.emit(on, shaft, f"{offset}+{self.a.long().replace(self.a.named.ids[0], inner)}+2", flat, end_screw)
        for x, y, z in zip(self.a.named.ids, self.b.named.ids, ids(on.split(".")[0][:-2], self.n) if "_*" in on else [on.split(".")[0]]):
            self.w.fact("order", inner=x, outer=y, shaft=z)

    def top(self, shaft: str, where: str = "top") -> None:
        self.b.top(shaft, where)

    def first(self, each: bool = False) -> str:
        v = self.w.v
        a, b = self.a.first(each), self.b.first(each)
        return v.pick([f"{a} and then {b}", f"first {a}, then {b}", f"{a}, with {b} after it", f"{a} and, further out, {b}"])


class Row:
    """Several alike on one shaft, evenly spaced."""
    end, kind, ring = False, "row", None

    def __init__(self, w: Work, longest: float = 120, room: float = 200):
        self.w, self.k, self.n = w, 2, 1
        self.one = Load(w, ("arm", "arm", "disc", "disc", "wheel", "pulley", "gear"), longest, 2, 20, end_ok=False)
        self.said, self.room = w.said(1.2), room
        self.gap = float(w.rng.choice([6, 8, 10, 12, 15, 20, 25])) if self.said else 10.0
        self.radius = self.one.radius

    @property
    def kinds(self) -> list[str]:
        return [self.one.kind]

    def settle(self, bore: float) -> None:
        self.one.settle(bore)
        most = min(8, int((self.room - self.one.depth) / self.pitch) + 1)        # as many as there is room for, or fewer
        if most < 2:
            raise Retry("no room for two on this shaft")
        self.k = self.one.n = self.w.rng.randint(2, most)

    @property
    def pitch(self) -> float:
        return self.one.depth + self.gap

    @property
    def depth(self) -> float:
        return (self.k - 1) * self.pitch + self.one.depth

    def name_parts(self, where: str = "") -> None:
        self.one.name_parts(where)

    def long(self) -> str:
        return f"{f((self.k - 1) * self.pitch)}+{self.one.long()}"

    def emit(self, on: str, shaft: str, offset: str, flat: bool | str = False, end_screw: bool = False) -> None:
        w, q = self.w, self.one
        q.part(shaft, flat, end_screw)
        for i, pid in enumerate(q.named.ids):
            w.mates.append(q.mate(on, pid, offset + (f"+{f(i * self.pitch)}" if i else ""), pid, flat))
            w.fact("on_shaft", part=pid, shaft=on.split(".")[0], where="centre")
            if q.kind == "arm":
                w.fact("swings", part=pid, shaft=on.split(".")[0])
        if q.kind in ("arm", "disc", "pulley"):
            w.joints.append(f"pass {on} thru {star(q.id, self.k)} c=0.1")
        else:
            q.fix(on, shaft, star(q.id, self.k), end_screw)

    def top(self, shaft: str, where: str = "top") -> None:
        self.one.top(shaft, where)

    def first(self, each: bool = False) -> str:
        v, q = self.w.v, self.one
        text = q.first()
        if self.said:
            if v.chance(0.5):
                t = v.length(self.pitch, kind="pitch", parts=q.named.ids)
                text += v.pick([f", {t} apart centre to centre", f" spaced {t} apart centre to centre"])
            else:
                t = v.length(self.gap, kind="between", parts=q.named.ids)
                text += v.pick([f" with {t} between them", f" with {t} of space between them", f", {t} clear of each other"])
        return text


def carry(w: Work, longest: float = 120, n: int = 1, widest: float = 30, end_ok: bool = True, row: float = 0, inner: float = 30) -> Any:
    """What one shaft (or each of `n`) carries: mostly one thing, in freer machines two different ones or, where there is `row` mm for it, several alike."""
    roll = w.rng.random()
    if roll < w.free * 0.35:
        return Two(w, longest, n, widest, inner)
    if n == 1 and row and roll < w.free * 0.7:
        return Row(w, longest, row)
    return Load(w, None, longest, n, widest, end_ok)


def kinds(load: Any) -> list[str]:
    return load.kinds if hasattr(load, "kinds") else [load.kind]


# ------------------------------------------------------------------------------------------ the motor itself
class Motor:
    """A NEMA 17: any maker's, with the body and shaft length the request states, or StepperOnline's, whose sizes are fixed."""

    def __init__(self, w: Work, n: int = 1, d_shaft: float = 0.25):
        self.w, self.n = w, n
        self.item, self.body, self.shaft, self.said = "nema17", 40.0, 24.0, {}
        if w.rng.random() < d_shaft:
            self.item, self.body = "stepperonline_17hs19_2004s1", 48.0
            if w.said(0.2):                                        # its own sizes, said as well
                self.said = w.rng.choice([{"body_length": 48}, {"shaft_length": 24}, {"body_length": 48, "shaft_length": 24}])
            return
        if w.said(0.4):
            self.said["body_length"] = w.rng.choice([20, 22, 24, 25, 26, 28, 30, 32, 33, 34, 36, 38, 39, 40, 42, 44, 45, 47, 48, 50, 52, 55, 58, 60, 65, 70])
        if w.said(0.35):
            self.said["shaft_length"] = w.rng.choice([16, 18, 20, 20, 22, 24, 25, 26, 28, 30, 32, 35, 38, 40])
        self.body, self.shaft = float(self.said.get("body_length", 40)), float(self.said.get("shaft_length", 24))

    def reaches(self, start: float, loads: list[Any]) -> None:
        """The shaft has to go well into what it carries, which begins `start` mm from the motor's face."""
        need = max([start + q.a.depth + 2 + min(q.b.depth, 6) for q in loads if isinstance(q, Two)], default=0)
        if need > self.shaft and self.item == "nema17" and need <= 40:
            self.shaft = float(self.w.rng.choice([x for x in (28, 30, 32, 35, 36, 38, 40) if x >= need]))
            self.said["shaft_length"] = int(self.shaft)
        for q in loads:
            inner = start + (q.a.depth + 2 if isinstance(q, Two) else 0)
            last = q.b if isinstance(q, Two) else q
            if self.shaft - inner < min(last.depth, 6):
                raise Retry("the motor's shaft is too short")
        if self.shaft < start + 2:
            raise Retry("the motor's shaft is too short")

    def name_parts(self, where: str = "") -> None:
        w, v = self.w, self.w.v
        self.id = w.new("motor", where)
        if self.item == "nema17":
            noun, hw = (v.pick(W.MOTOR), "nema17") if v.chance(0.85) else (v.pick(W.PLAIN_MOTOR), None)
        else:
            noun, hw = v.pick(W.STEPPERONLINE), self.item
        self.named = v.named(ids(self.id, self.n), "motor", noun, hardware=hw)
        if noun.endswith(("NEMA17", "NEMA 17", "17HS19-2004S1")):
            self.named.many = noun + ("s" if v.chance(0.6) else " motors")
        if noun.endswith("from StepperOnline"):
            self.named.many = noun.replace("motor", "motors")
        if self.said:
            t = {k: v.length(x, True, kind="size", parts=self.named.ids, dim=k) for k, x in self.said.items()}
            body, shaft = t.get("body_length"), t.get("shaft_length")
            if shaft and any(getattr(b, "tag", "") in ("shaft_bearings", "spindle", "gear_pair", "gear_train") for d in self.w.decks for b in d.blocks):
                whole = f"{shaft} of shaft"                        # beside another shaft, "a 22 mm shaft" is read as that one
                self.named.extra = v.pick([f"with {W.article(body)} body and {whole}", f"({body} body, {whole})", f"with a body {body} long and {whole}"] if body
                                          else [f"with {whole}", f"({whole})"])
            elif body and shaft:
                self.named.extra = v.pick([f"with {W.article(body)} body and {W.article(shaft)} shaft", f"({body} body, {shaft} shaft)", f"with a body {body} long and a shaft {shaft} long",
                                           f"with a body length of {body} and a shaft length of {shaft}", f"with {W.article(shaft)} long shaft and {W.article(body)} long body"])
            elif body:
                self.named.extra = v.pick([f"with {W.article(body)} long body", f"with {W.article(body)} body", f"(body {body} long)", f"with a body {body} long", f"with a body length of {body}"])
            else:
                self.named.extra = v.pick([f"with {W.article(shaft)} long shaft", f"with {W.article(shaft)} shaft", f"(shaft {shaft} long)", f"with a shaft {shaft} long", f"with a shaft length of {shaft}"])
            if self.n > 1 and self.named.extra.startswith("with "):
                self.named.extra = self.named.extra.replace("with", "each with", 1)

    def emit(self) -> str:
        self.w.part(many(self.id, self.n), "@" + self.item, **(self.said if self.item == "nema17" else {}))
        return star(self.id, self.n)

    @property
    def flat(self) -> bool:
        return self.item != "nema17"


def rows(n: int, x: str, y: str) -> str:
    """Where `n` alike stand, with the outermost at ±x and ±y: two at the ends; otherwise two rows along the long sides, the
    larger half in the first, each spread evenly from end to end. Four are the corners."""
    if n == 1:
        return ""
    if n == 2:
        return f" at={x},0;-({x}),0"
    if n == 4:
        return f" corners={x},{y}"
    spread = {1: ["0"], 2: [x, f"-({x})"], 3: [x, "0", f"-({x})"], 4: [x, f"({x})/3", f"-({x})/3", f"-({x})"]}
    return " at=" + ";".join([f"{a},{y}" for a in spread[(n + 1) // 2]] + [f"{a},-({y})" for a in spread[n // 2]])


def grid(n: int, step: float, line: bool = False) -> list[tuple[float, float]]:
    """Centres of `n` alike, `step` apart: up to three (or all of them, when they are to be in line) in a row, more in two rows."""
    if n <= 3 or line:
        return [((k - (n - 1) / 2) * step, 0.0) for k in range(n)]
    a, b = (n + 1) // 2, n // 2
    return [((k - (a - 1) / 2) * step, step / 2) for k in range(a)] + [((k - (b - 1) / 2) * step, -step / 2) for k in range(b)]


def at(places: list[tuple[float, float]], x: float = 0) -> str:
    if len(places) == 1:
        return move(x + places[0][0], places[0][1])
    return " at=" + ";".join(f"{f(x + a)},{f(b)}" for a, b in places)


def _line_words(v: Voice, n: int, line: bool, ids_: list[str], plate: str) -> str:
    if n < 3:
        return ""
    if line:
        return v.pick([" in a row", " in one row", " in a line"]) if n > 3 or v.chance(0.25) else ""
    return v.pick([" in two rows", "", ""]).replace("two", v.mark("two", kind="in_rows", value=2, parts=ids_, over=plate)) if n > 3 else ""


def _off(w: Work, alone: bool, n: int) -> float:
    """How far from the plate's middle, along its length, a block that is alone on it is asked to be; mostly 0."""
    return w.size(10, 40) if alone and n == 1 and w.said(0.22) else 0.0


def _off_words(v: Voice, off: float, ids_: list[str], plate: str) -> str:
    if not off:
        return ""
    t = v.length(off, kind="off_centre", parts=ids_, over=plate)
    return v.pick([f", {t} off centre along the length", f", {t} from the middle along its length", f", shifted {t} lengthwise from the centre"])


# ------------------------------------------------------------------------------------------ what stands on a plate
class Deck:
    """A plate and what is on it. `x0` … `x1` is the room along it that its own blocks get."""

    def __init__(self, w: Work, pid: str, kind: str, stated: dict[str, float], mat: str | None):
        self.w, self.id, self.kind = w, pid, kind
        self.said, self.mat = stated, mat
        self.named = w.v.named(pid, kind, sizes={}, material=mat)
        self.blocks: list[Any] = []
        w.decks.append(self)
        self.same_as: str | None = None
        self.posts: Any = None                                          # the spacers that stand on it
        self.seat: Any = None                                           # what has a bearing in it, which then sets its thickness

    @property
    def thickness(self) -> float:
        return float(self.seat.t) if self.thick == "SEAT" else float(self.thick)

    def ref(self) -> str:
        p = self.named
        if p.met:
            return self.w.v.the(p)
        return self.w.v.first(p, None, ("length", "width", "thickness"))


class Through:
    """Motors fastened to a plate with their shafts through it, each with or without something that turns."""
    tag = "motor_plate"

    def __init__(self, w: Work, d: Deck, alone: bool, n: int | None = None, longest: float = 120, below: bool | None = None, posts: bool = False):
        self.w, self.d = w, d
        self.n = n or w.rng.choices([1, 2, 3, 4, 5, 6, 7, 8], [54, 16, 9, 7, 5, 5, 3, 3])[0]
        self.below = w.rng.random() < 0.8 if below is None else below
        self.motor = Motor(w, self.n)
        self.line = self.n <= 3 or self.n <= 5 and w.rng.random() < 0.4
        self.loads: list[Any] = []
        roll = w.rng.random()
        reach = longest if self.n == 1 else min(longest, 100 if self.n < 4 else 60)
        if self.n in (2, 3) and roll < 0.3:
            self.loads = [Load(w, None, longest=reach, end_ok=False) for _ in range(self.n)]
            if len({q.kind for q in self.loads}) < self.n:
                self.loads = []
        if not self.loads and roll < 0.85:
            self.loads = [carry(w, reach, self.n, end_ok=self.n == 1, inner=20)]
        r = max([FLANGE / 2, *(q.radius for q in self.loads)])
        step = up(2 * r + 6)
        self.spacing = step if self.n > 1 else 0.0
        self.say_spacing = False
        if self.n > 1 and (self.line or self.n == 4) and w.said(0.9):
            self.spacing, self.say_spacing = w.size(step, step + 60), True
        self.places = grid(self.n, self.spacing, self.line)
        crowd = not alone or posts or self.n > 1
        self.width = 2 * max(x for x, _ in self.places) + (2 * r if crowd else FLANGE + 6)
        self.deep = 2 * max(y for _, y in self.places) + (2 * r if posts else FLANGE + 6)
        self.off = _off(w, alone, self.n)
        self.width += 2 * self.off
        load = max([q.depth for q in self.loads], default=0)
        out = max(self.motor.shaft - 4, ABOVE + load)
        self.above, self.under = (out, self.motor.body) if self.below else (self.motor.body, out)

    def emit(self, x: float) -> None:
        w, p = self.w, self.d.id
        x += self.off
        self.motor.reaches(self.d.thickness + (ABOVE if self.loads else 0), self.loads)
        self.motor.name_parts(p)
        m, n = self.motor.emit(), self.n
        face = "bottom" if self.below else "top"
        s = self.spacing / 2
        w.mates.append(f"{p}.{face} > {m}.face" + (f" corners={f(s)},{f(s)}" if n == 4 and not self.line and x == 0 else at(self.places, x)))
        w.joints += [f"pass {m}.pilot thru {p} c=0.3", f"bolt {m}.mount_* thru {p}"]
        for k, load in enumerate(self.loads):
            on = m if load.n == n else f"{self.motor.id}_{k + 1}"
            load.name_parts(p)
            load.emit(f"{on}.shaft", on, f"{p}.thickness+{ABOVE}", flat=self.motor.flat)
        for pid in self.motor.named.ids:
            w.fact("motor_on_plate", motor=pid, plate=p, side="below" if self.below else "above")
        if n > 2:
            w.fact("in_rows", parts=self.motor.named.ids, on=p, rows=1 if self.line else 2)

    # ---------------------------------------------------------------- in words
    def _off(self) -> str:
        me = self.motor.named.ids
        return _off_words(self.w.v, self.off, me, self.d.id) + _line_words(self.w.v, self.n, self.line, me, self.d.id)

    def _apart(self) -> str:
        v = self.w.v
        ids_ = self.motor.named.ids
        text = v.length(self.spacing, kind="pitch", parts=ids_, near=self.n == 4 and not self.line)
        if self.n == 4 and not self.line:
            return v.pick([f"in a square, {text} apart", f"{text} apart both ways", f"in a {text} square"])
        each = "" if self.n == 2 else " from one to the next"
        return v.pick([f"{text} apart{each}", f"{text} apart between shafts{each}", f"spaced {text} apart{each}", f"{text} apart centre to centre{each}",
                       f"with {text} between their shafts"])

    def _load(self) -> str:
        v = self.w.v
        if not self.loads:
            return ""
        if len(self.loads) == 3:
            a, b, c = self.loads
            return self.w.say(lambda: f"the first turning {a.first()}, the second {b.first()} and the third {c.first()}", lambda: f"one turning {a.first()}, one {b.first()} and one {c.first()}",
                              lambda: f"with {a.first()} on the first shaft, {b.first()} on the second and {c.first()} on the third")
        if len(self.loads) == 2:
            a, b = self.loads
            return self.w.say(lambda: f"one turning {a.first()} and the other {b.first()}", lambda: f"one with {a.first()} on its shaft, the other with {b.first()}",
                              lambda: f"one driving {a.first()}, the other one {b.first()}")
        q = self.loads[0]
        if self.n > 1:
            return self.w.say(lambda: f"each turning {q.first(True)}", lambda: f"each with {q.first(True)} on its shaft", lambda: f"each driving {q.first(True)}",
                              lambda: f"each one spinning {q.first(True)}")
        return self.w.say(lambda: f"turning {q.first()}", lambda: f"that turns {q.first()}", lambda: f"driving {q.first()}",
                          *([] if q.end else [lambda: f"with {q.first()} on its shaft", lambda: f"with {q.first()} on the shaft"]),
                          lambda: f"that {v.pick(['spins', 'rotates', 'swings'] if q.kind == 'arm' else ['spins', 'rotates'])} {q.first()}")

    def _shaft(self) -> str:
        v, one = self.w.v, self.n == 1
        if self.below:
            return v.pick([f"with {'its shaft' if one else 'their shafts'} pointing up through {v.the(self.d.named)}", "shaft up" if one else "shafts up",
                           f"{'its shaft' if one else 'their shafts'} coming up through {v.the(self.d.named)}",
                           f"with the {'shaft' if one else 'shafts'} sticking out on top"])
        return v.pick([f"with {'its shaft' if one else 'their shafts'} pointing down through {v.the(self.d.named)}", "shaft down" if one else "shafts down",
                       f"{'its shaft' if one else 'their shafts'} going down through {v.the(self.d.named)}"])

    def clause(self) -> str:
        """After "a plate with …"."""
        v = self.w.v
        m = v.first(self.motor.named)
        where = v.pick(["underneath", "mounted underneath", "on its underside", "bolted to the underside", "below", "mounted from below"] if self.below else
                       ["on top", "mounted on top", "bolted on top", "standing on top"])
        out = [f"{m} {where}" + self._off()]
        if self.say_spacing:
            out.append(self._apart())
        if not self.below or v.chance(0.6):
            out.append(self._shaft())
        if self.loads:
            out.append(self._load())
        return ", ".join(out)

    def sentence(self) -> str:
        v, one = self.w.v, self.n == 1
        m = v.first(self.motor.named)
        verb = v.pick(["sits", "is mounted", "is bolted", "goes", "is screwed"] if one else ["sit", "are mounted", "are bolted", "go", "are screwed"])
        out = f"{m} {verb} {'under' if self.below else 'on top of'} {self.d.ref()}" + self._off()
        if self.say_spacing:
            out += ", " + self._apart()
        if not self.below or v.chance(0.6):
            out += ", " + self._shaft()
        if not self.loads:
            return out + "."
        if not one or v.chance(0.4):
            return out + ", " + self._load() + "."
        q = self.loads[0]
        return out + ". " + self.w.say(lambda: f"It turns {q.first()}.", lambda: f"The motor drives {q.first()}.",
                                       *([] if q.end else [lambda: f"On its shaft is {q.first()}.", lambda: f"The shaft carries {q.first()}."]),
                                       lambda: f"The motor {'swings' if q.kind == 'arm' else 'spins'} {q.first()}.")

    def lead(self) -> str:
        """The machine told from this block: "a NEMA 17 motor under a 100 x 80 mm plate, …"."""
        v = self.w.v
        m = v.first(self.motor.named)
        out = [f"{m} {v.pick(['under', 'below', 'mounted under', 'bolted under'] if self.below else ['on top of', 'mounted on top of', 'bolted on top of'])} {self.d.ref()}" + self._off()]
        if self.say_spacing:
            out.append(self._apart())
        if not self.below or v.chance(0.6):
            out.append(self._shaft())
        if self.loads:
            out.append(self._load())
        return ", ".join(out)

    def terse(self) -> str:
        v = self.w.v
        out = [f"{v.first(self.motor.named)} {'under' if self.below else 'on top of'} {v.the(self.d.named)}" + self._off()]
        if self.say_spacing:
            out.append(v.length(self.spacing, kind="pitch", parts=self.motor.named.ids) + " apart")
        if not self.below or v.chance(0.5):
            out.append(("shaft " if self.n == 1 else "shafts ") + ("up" if self.below else "down"))
        if len(self.loads) == 3:
            out.append("on their shafts " + W.join([q.first() for q in self.loads]))
        elif len(self.loads) == 2:
            out.append(f"one with {self.loads[0].first()}, the other with {self.loads[1].first()}")
        elif self.loads:
            q = self.loads[0]
            out.append(f"{q.first(True)} on {'the shaft' if self.n == 1 else 'each shaft'}")
        return ", ".join(out)


class Mount:
    """A motor on an L-bracket at the end of a plate, its shaft level and pointing outward; or one at each end."""
    tag = "motor_bracket"

    def __init__(self, w: Work, d: Deck, alone: bool, longest: float = 160, n: int | None = None, **_: Any):
        self.w, self.d = w, d
        self.n = n or w.rng.choices([1, 2], [80, 20])[0]
        self.motor = Motor(w, self.n, 0.3)
        self.loads = [carry(w, longest, self.n, end_ok=self.n == 1, inner=20)] if w.rng.random() < 0.85 else []
        if self.n == 2 and w.rng.random() < 0.35:
            pair = [Load(w, None, longest, end_ok=False), Load(w, None, longest, end_ok=False)]
            self.loads = pair if pair[0].kind != pair[1].kind else self.loads
        self.said = w.stated({"thickness": (3, 6, 1, 0.3)})
        self.t = self.said.get("thickness", 4.0)
        self.base = max(50.0, up(self.motor.body + 2 * self.t))
        self.mat = w.material(0.15)
        self.screw = w.rng.choice(["M3", "M4"]) if w.said(0.4) else None
        self.room = self.base + 6                                   # from the plate's end inward, at each end used
        self.width = self.room * self.n
        self.deep = FLANGE + 10
        self.above, self.under = FLANGE + self.t + 10, 0.0

    def emit(self, x: float) -> None:
        w, p, n = self.w, self.d.id, self.n
        self.motor.reaches(self.t + (ABOVE if self.loads else 0), self.loads)
        self.motor.name_parts(p)
        self.id = w.new("bracket", p)
        self.named = w.v.named(ids(self.id, n), "bracket", sizes=dict(self.said), material=self.mat)
        one, me = (self.id, self.id) if n == 1 else (f"{self.id}_1", f"{self.id}_*")
        m1 = self.motor.named.ids[0]
        sizes = dict(base_length=self.base, upright_height=f"{m1}.flange+{one}.thickness+10", width=f"{m1}.flange+4", thickness=self.t,
                     upright_holes=0, hole_diameter=HOLE[self.screw or "M3"])
        w.part(many(self.id, n), "bracket", self.mat or "petg", **sizes)
        m = self.motor.emit()
        end = f"{p}.length/2-{one}.base_length/2"
        if n == 1:
            w.mates.append(f"{p}.top > {me}.base_bottom dx=-({end})")
        else:
            w.mates.append(f"{p}.top > {me}.base_bottom at=-({end}),0,0;{end},0,180")
        w.mates.append(f"{me}.upright_inner > {m}.face")
        w.joints += [f"pass {m}.pilot thru {me} c=0.3", f"bolt {m}.mount_* thru {me}", *(
            f"bolt {b}.base_hole_* {self.screw or 'M3'} thru {b} into {p}" for b in ([me] if n == 1 else [me]))]
        for k, load in enumerate(self.loads):
            load.name_parts(p)
            on, held = (m, me) if load.n == n else (f"{self.motor.id}_{k + 1}", f"{self.id}_{k + 1}")
            load.emit(f"{on}.shaft", on, f"{held}.thickness+{ABOVE}", flat=self.motor.flat)
        for a, b in zip(self.motor.named.ids, self.named.ids):
            w.fact("motor_on_bracket", motor=a, bracket=b, plate=p)
            w.fact("screwed", part=b, to=p)

    def _bracket(self, each: bool = False) -> str:
        v, p = self.w.v, self.named
        if p.n > 1 and each:
            one = Named([p.ids[0]], p.kind, p.noun, p.sizes, p.material)
            at = len(v.claims)
            text = v.first(one)
            for c in v.claims[at:]:
                c["parts"] = p.ids
            p.met = True
            return text
        return v.first(p)

    def _screws(self) -> str:
        if not self.screw:
            return ""
        v = self.w.v
        return " with " + v.mark(self.screw, kind="screw", value=self.screw, parts=self.named.ids, into=[self.d.id]) + " screws"

    _load = Through._load

    def lead(self) -> str:
        v = self.w.v
        m = v.first(self.motor.named)
        if self.n == 1:
            out = [f"{m} on {self._bracket()} {v.pick(['screwed to', 'fixed to', 'bolted to', 'standing on'])} {self.d.ref()}{self._screws()}"]
        else:
            out = [f"{m}, each on {self._bracket(True)}, {v.pick(['one at each end of', 'one at either end of'])} {self.d.ref()}"
                   + (f", the brackets screwed down{self._screws()}" if self.screw else "")]
            if v.chance(0.6):
                out.append("shafts pointing outward")
        if self.loads:
            out.append(self._load())
        return ", ".join(out)

    def clause(self) -> str:
        v = self.w.v
        m = v.first(self.motor.named)
        if self.n == 1:
            out = [f"{m} on {self._bracket()} {v.pick(['screwed on top', 'fixed to the top', 'bolted on top', 'on top'])}{self._screws()}"]
        else:
            out = [f"{m} on top, each on {self._bracket(True)}{self._screws()}, one at each end"]
            if v.chance(0.6):
                out.append("shafts pointing outward")
        if self.loads:
            out.append(self._load())
        return ", ".join(out)

    def sentence(self) -> str:
        v = self.w.v
        if self.n > 1:
            return self.lead() + "."
        m = v.first(self.motor.named)
        out = f"{m} {v.pick(['is held by', 'sits on', 'is mounted on', 'hangs on'])} {self._bracket()} {v.pick(['screwed to', 'fixed to', 'bolted to'])} {self.d.ref()}{self._screws()}"
        if not self.loads:
            return out + "."
        q = self.loads[0]
        return out + ". " + self.w.say(lambda: f"It turns {q.first()}.", lambda: f"The motor drives {q.first()}.",
                                       *([] if q.end else [lambda: f"On its shaft is {q.first()}."]))

    def terse(self) -> str:
        v = self.w.v
        out = [f"{v.first(self.motor.named)} on {self._bracket(True)}" + (", one at each end" if self.n > 1 else "") + self._screws()]
        if len(self.loads) == 2:
            out.append(f"one with {self.loads[0].first()}, the other with {self.loads[1].first()}")
        elif self.loads:
            out.append(f"{self.loads[0].first(True)} on {'the shaft' if self.n == 1 else 'each shaft'}")
        return ", ".join(out)


class Screwed:
    """A block or a plain bracket screwed on top of a plate; or two or three of them in a row."""
    tag = "screwed"

    def __init__(self, w: Work, d: Deck, alone: bool, **_: Any):
        self.w, self.d = w, d
        self.kind = w.rng.choice(["block", "bracket"])
        self.n = w.rng.choices([1, 2, 3, 4], [62, 25, 9, 4])[0]
        self.screw = w.rng.choice(["M3", "M3", "M4", "M4", "M5"]) if w.said(0.6) else None
        size = self.screw or "M3"
        self.mat = w.material(0.25)
        self.count = 2
        self.say_count = w.said(0.6)
        if self.kind == "block":
            self.said = w.stated({"length": (30, 100, 5, 1.2), "width": (20, 60, 5, 1.1), "thickness": (12, 50, 1, 1.0)}, 1)
            self.size = {"length": 40.0, "width": 30.0, "thickness": 20.0} | self.said
            if self.said.get("width", 0) > self.size["length"]:
                self.said["length"] = self.size["length"] = self.size["width"]
            if self.say_count and w.rng.random() < 0.7 and self.size["length"] >= 36 and self.size["width"] >= 28:
                most = 2 * int((self.size["length"] - 14) // 14 + 1)          # in two rows, 14 mm apart or more
                self.count = w.rng.choice([k for k in (3, 4, 4, 5, 6, 6, 7, 8) if (k + 1) // 2 * 2 <= most])
            long, self.deep, self.above = self.size["length"], self.size["width"] + 10, self.size["thickness"]
            self.hole = w.rng.choice([h for h in (5, 6, 8, 10, 12, 15, 20) if h <= min(self.size["length"] - 34, self.size["width"] - 12)] or [0]) if w.said(0.35) and self.count in (2, 4) else 0             # else a screw is near the middle
        else:
            self.said = w.stated({"height": (25, 100, 5, 1.0), "width": (20, 60, 5, 0.9), "thickness": (3, 8, 1, 0.6), "leg": (30, 70, 5, 0.6)})
            self.size = {"height": 40.0, "width": 30.0, "thickness": 4.0, "leg": 40.0} | self.said
            if self.say_count:
                self.count = w.rng.choice([1, 2, 3, 3, 4] if self.size["leg"] >= 60 else [1, 2, 2, 3] if self.size["leg"] >= 50 else [1, 2, 2])
            long, self.deep, self.above = self.size["leg"], self.size["width"] + 10, self.size["height"]
            if self.size["width"] < 2 * HOLE[size] + 12:
                self.screw = None
        self.spacing, self.say_spacing = up(long + 10) if self.n > 1 else 0.0, False
        self.off = _off(w, alone, self.n)
        self.width = long + (self.n - 1) * self.spacing + 2 * self.off
        self.top = None                                              # an angle bracket on top of the block
        if self.kind == "block" and self.n == 1 and not self.hole and self.size["length"] >= 50 and self.size["width"] >= 30 and self.size["thickness"] >= 24 and w.rng.random() < 0.4:
            self.top = w.stated({"upright_height": (30, 80, 5, 1.2), "width": (20, min(40, self.size["width"]), 5, 0.7)})
            self.above += self.top.get("upright_height", 40.0)
        self.under = 4.0 if self.kind == "block" else 0.0

    def emit(self, x: float) -> None:
        w, p, n, size = self.w, self.d.id, self.n, self.screw or "M3"
        x += self.off
        self.id = w.new("block" if self.kind == "block" else "angle", p)
        s = self.size
        me, one = star(self.id, n), self.id if n == 1 else self.id + "_1"
        place = move(x) if n == 1 else " at=" + ";".join(f"{f(x + (k - (n - 1) / 2) * self.spacing)},0" for k in range(n))
        if self.kind == "block":
            w.part(many(self.id, n), "box", self.mat or "petg", length=s["length"], width=s["width"], height=s["thickness"])
            w.mates.append(f"{p}.top > {me}.bottom{place}")
            if self.hole:
                w.parts.append(f"feature {me} hole diameter={self.hole}")
            at = rows(self.count, f"{one}.length/2-7", f"{one}.width/2-7")[1:] if self.count > 2 else f"at={one}.length/2-8,0;8-{one}.length/2,0"
            w.joints.append(f"bolt {me}.bottom {size} thru {p} into {me} {at}")
            sizes = {k: v for k, v in self.said.items()}
        else:
            w.part(many(self.id, n), "bracket", self.mat or "petg", base_length=s["leg"], upright_height=s["height"], width=s["width"], thickness=s["thickness"],
                   **({"base_holes": self.count} if self.count != 2 else {}), upright_holes=1, hole_diameter=HOLE[size])
            w.mates.append(f"{p}.top > {me}.base_bottom{place}")
            w.joints.append(f"bolt {me}.base_hole_* {size} thru {me} into {p}")
            sizes = {{"height": "upright_height", "leg": "base_length"}.get(k, k): v for k, v in self.said.items()}
        self.named = w.v.named(ids(self.id, n), self.kind, sizes={k: v for k, v in sizes.items() if k != "base_length"}, material=self.mat)
        if "base_length" in sizes:
            self.named.extra = "with a " + w.v.length(sizes["base_length"], True, kind="size", parts=self.named.ids, dim="base_length") + " long foot"
            if f(sizes["base_length"])[0] == "8":
                self.named.extra = self.named.extra.replace("with a ", "with an ")
        for pid in self.named.ids:
            w.fact("screwed", part=pid, to=p)
            w.fact("stands_on", part=pid, on=p)
        if self.top is not None:
            q = w.new("angle", p)
            w.part(q, "bracket", self.mat or "petg", **({"base_length": 40.0, "upright_height": 40.0, "width": 30.0} | self.top), thickness=4, upright_holes=1, hole_diameter=3.4)
            w.mates.append(f"{me}.top > {q}.base_bottom")
            w.joints.append(f"bolt {q}.base_hole_* M3 thru {q} into {me}")
            self.angle = w.v.named(q, "bracket", sizes=dict(self.top))
            w.fact("screwed", part=q, to=self.id)
            w.fact("stands_on", part=q, on=self.id)

    def _top(self, sentence: bool = False) -> str:
        if self.top is None:
            return ""
        v = self.w.v
        if sentence:
            return f" {v.first(self.angle)} {v.pick(['is screwed on top of', 'is bolted on top of', 'stands on'])} {v.the(self.named)}."
        return v.pick([", and {} screwed on top of {}", ", with {} bolted on top of {}"]).format(v.first(self.angle), v.the(self.named))

    def _off(self) -> str:
        return _off_words(self.w.v, self.off, self.named.ids, self.d.id)

    def _np(self) -> str:
        v = self.w.v
        text = v.first(self.named, None, ("length", "width", "thickness") if self.kind == "block" else ())
        if self.kind == "block" and self.hole:
            hole = W.article(v.length(self.hole, True, kind="hole", parts=self.named.ids, n=1))
            text += v.pick([f" with {hole} hole through {'its' if self.n == 1 else 'each'}" + (" middle" if self.n == 1 else ""),
                            f" with {hole} vertical hole in {'the middle' if self.n == 1 else 'the middle of each'}"])
        return text

    def _screws(self) -> str:
        v = self.w.v
        if not (self.say_count or self.screw):
            return ""
        if not self.say_count:
            size = v.mark(self.screw, kind="screw", value=self.screw, parts=self.named.ids, into=self.named.ids if self.kind == "block" else [self.d.id])
            return v.pick([f" with {size} screws", f" using {size} screws"])
        size = v.mark(self.screw, kind="screw", value=self.screw, parts=self.named.ids, into=self.named.ids if self.kind == "block" else [self.d.id]) + " " if self.screw else ""
        number = v.count(self.count, kind="screw_count", parts=self.named.ids, into=self.named.ids if self.kind == "block" else [self.d.id], by=[self.d.id] if self.kind == "block" else self.named.ids)
        if self.count == 1 and W.bare(number) == "one":
            number = number.replace("one", "a single")
        return f" with {number} {size}screw{'s' if self.count > 1 else ''}" + (" each" if self.n > 1 else "")

    def clause(self) -> str:
        v = self.w.v
        return f"{self._np()} {v.pick(['screwed on top', 'screwed to the top', 'bolted on top', 'fixed on top'])}{self._off()}{',' if self.off and (self.say_count or self.screw) else ''}{self._screws()}{self._top()}"

    def sentence(self) -> str:
        v = self.w.v
        one = self.n == 1
        return (f"{self._np()} {v.pick(['is', 'gets'] if one else ['are', 'get'])} {v.pick(['screwed to the top of', 'bolted on top of', 'screwed onto'])} "
                f"{self.d.ref()}{self._screws()}{self._off()}.{self._top(True)}")

    def lead(self) -> str:
        v = self.w.v
        return f"{self._np()} {v.pick(['screwed to', 'bolted to', 'screwed on top of', 'fixed on top of'])} {self.d.ref()}{self._screws()}{self._off()}{self._top()}"

    def terse(self) -> str:
        return f"{self._np()} screwed on top{self._screws()}{self._off()}{self._top()}"


class Axle:
    """A level shaft in two ball bearings, each in the upright of its own bracket on the plate; perhaps a wheel or a disc on it."""
    tag = "shaft_bearings"

    def __init__(self, w: Work, d: Deck, alone: bool, longest: float = 120, **_: Any):
        self.w, self.d = w, d
        self.said_bore, self.said_bearing = w.said(1.4), w.said(0.8)
        bore = w.rng.choice([5, 6, 8, 8, 8, 10, 10, 12, 15]) if self.said_bore or self.said_bearing else 8
        self.bearing = w.rng.choice([k for k, b in BEARINGS.items() if b[0] == bore]) if self.said_bearing else USUAL[bore]
        self.bore, self.od, self.t = BEARINGS[self.bearing]
        self.where = w.rng.choice([None, "end", "middle", "ends"] if w.rng.random() > w.free else ["end", "middle", "ends", "two", "two"])
        longest = min(longest, 120)
        self.load = self.mid = None
        if self.where == "ends":
            self.load = Load(w, tuple(k for k in KINDS if k != "arm"), longest, 2, end_ok=False)
        elif self.where == "middle":
            self.load = carry(w, longest, end_ok=False, row=170)
        elif self.where:
            self.load = carry(w, longest, end_ok=self.where == "end", row=100)
        if self.where == "two":                                        # another thing between the bearings
            self.mid = Load(w, tuple(k for k in KINDS if k not in kinds(self.load)), longest, end_ok=False)
        for q in (self.load, self.mid):
            if q:
                q.settle(self.bore)
        out = self.load if self.where in ("end", "ends", "two") else None
        mid = self.load if self.where == "middle" else self.mid
        r, depth = max([q.radius for q in (self.load, self.mid) if q], default=0.0), out.depth if out else 0.0
        low = up(max(30.0, self.od / 2 + self.t + 6, r + 10), 5)
        self.say_high = w.said(0.5)
        self.high = w.size(low, low + 40) if self.say_high else low
        near = up(max(60.0, 40 + 2 * self.t, (2 * 34 + mid.depth) if mid else 0))
        self.say_between = w.said(0.7)
        self.between = w.size(near, near + 80) if self.say_between else max(near, 80.0)
        least = self.between + self.t + (2 * (depth + ABOVE + 2) if out else 10)
        self.say_long = w.said(1.2)
        self.long = w.size(least, least + 80) if self.say_long else up(least)
        self.mat = w.rng.choice(["steel1018", "al6061", "ss304", "steel1018"]) if w.said(0.35) else None
        ends = out is not None
        self.width = max(self.between + self.t + 8, self.long + 4 if not alone else 0)
        self.reach = self.long
        self.deep = max(self.od + 22, 2 * r if (mid or ends) and not alone else 0)
        self.above = max(2 * self.high - self.t, self.high + r)
        self.under = 0.0

    def emit(self, x: float) -> None:
        w, p, v = self.w, self.d.id, self.w.v
        sup, b, sh = w.new("support", p), w.new("bearing", p), w.new("shaft", p)
        self.support = v.named(ids(sup, 2), "support")
        noun = v.pick([f"{self.bearing} bearing", f"{self.bearing} ball bearing", f"{self.bearing}"]) if self.said_bearing else None
        self.bearings = v.named(ids(b, 2), "bearing", noun, hardware="bearing_" + self.bearing if self.said_bearing else None)
        if noun == self.bearing:
            self.bearings.many = f"{self.bearing} bearings"
        self.shaft = v.named(sh, "shaft", material=self.mat, sizes=({"diameter": float(self.bore)} if self.said_bore else {}) | ({"length": self.long} if self.say_long else {}))
        w.part(f"{sup}_*2", "bracket", "petg", base_length=30, upright_height=f"2*{f(self.high)}-{sup}_1.thickness", width=f"{b}_1.outer_diameter+12",
               thickness=f"{b}_1.width", bend_radius=1, base_holes=1, upright_holes=0, hole_diameter=3.4)
        w.part(f"{b}_*2", "@bearing_" + self.bearing)
        w.part(sh, "cylinder", self.mat or "steel1018", diameter=f"{b}_1.bore_diameter", height=self.long)
        x1 = f"{sup}_1.base_length/2-{sup}_1.thickness/2-{f(self.between / 2 + 1)}"    # a bearing stands 1 mm out of its bracket
        if x:
            w.mates.append(f"{p}.top > {sup}_*.base_bottom at={f(x)}+{x1},0,0;{f(x)}-({x1}),0,180")
        else:
            w.mates.append(f"{p}.top > {sup}_*.base_bottom at={x1},0,0;-({x1}),0,180")
        w.mates += [f"{sup}_*.upright_inner > {b}_*.side_b +1-{b}_*.width", f"{b}_1.bore = {sh}.axis -({sh}.height-{f(self.between)})/2"]
        w.joints += [f"bolt {sup}_*.base_hole_* M3 thru {sup}_* into {p}", f"pass {b}_*.outer thru {sup}_* c=0 depth={b}_*.width-1 opening={b}_*.outer_diameter-2.6"]
        for a, c in zip(self.bearings.ids, self.support.ids):
            w.fact("bearing_in", bearing=a, host=c, shaft=sh)
            w.fact("screwed", part=c, to=p)
        w.fact("level", shaft=sh, plate=p)
        q = self.load
        if q:
            q.name_parts(p)
        if self.mid:
            self.mid.name_parts(p)
        if self.where == "ends":
            q.part(sh, False, True)
            for pid, at in zip(q.named.ids, ("0", less(f"{sh}.height", q.long(1)))):
                w.mates.append(q.mate(f"{sh}.axis", pid, at, pid, False).replace(" +0", ""))
                w.fact("on_shaft", part=pid, shaft=sh, where="centre")
            q.fix(f"{sh}.axis", sh, ",".join(q.named.ids) if q.kind not in ("wheel", "gear") else star(q.id, 2), True)
            w.fact("along", part=q.named.ids[0], shaft=sh, where="start")
            w.fact("along", part=q.named.ids[1], shaft=sh, where="top")
        elif q:
            q.emit(f"{sh}.axis", sh, less(f"{sh}.height", q.long(), self.where == "middle"), end_screw=True)
            if self.where != "middle":
                q.top(sh, "end")
        mid = self.mid or (q if self.where == "middle" else None)
        if self.mid:
            self.mid.emit(f"{sh}.axis", sh, less(f"{sh}.height", self.mid.long(), True), end_screw=True)
        if mid:
            w.fact("between", parts=[i for x in ([mid.a, mid.b] if isinstance(mid, Two) else [mid.one] if isinstance(mid, Row) else [mid]) for i in x.named.ids], of=self.bearings.ids, shaft=sh)

    def _in(self) -> str:
        v = self.w.v
        out = v.first(self.bearings)
        if self.say_between:
            gap = v.length(self.between, kind="pitch", parts=self.bearings.ids, along=True)
            out += v.pick([f" {gap} apart", f" spaced {gap} apart", f" set {gap} apart", f" {gap} apart centre to centre"])
        return out

    def _up(self) -> str:
        v = self.w.v
        return v.length(self.high, kind="axis_height", parts=self.shaft.ids, over=self.d.id)

    def _held(self) -> str:
        v = self.w.v
        self.support.met = True
        one = W.article(self.support.noun)
        return v.pick([f"each in its own {self.support.noun}", f"each held in {one}", f"each pressed into {one}", f"each bearing in {one}"])

    def _load(self) -> str:
        v, q = self.w.v, self.load
        if self.where == "two":
            a, b = self.mid.first(), q.first()
            return v.pick([f"with {a} between the bearings and {b} on one end", f"carrying {a} in the middle and {b} at one end"])
        if self.where == "ends":
            return v.pick(["with {} on each end", "with {} at each end of the shaft", "carrying {} at either end"]).format(q.first(True))
        if self.where == "end":
            return v.pick(["with {} on one end", "with {} on the end of the shaft", "carrying {} at one end", "and {} on one end of it"]).format(q.first())
        return v.pick(["with {} in the middle", "with {} on it between the bearings", "carrying {} midway between the bearings"]).format(q.first())

    def lead(self) -> str:
        v = self.w.v
        out = f"{v.first(self.shaft, 'diameter')} {v.pick(['running in', 'turning in', 'in', 'carried by', 'supported by'])} {self._in()}, {self._held()} {v.pick(['screwed to', 'bolted to', 'standing on'])} {self.d.ref()}"
        if self.say_high:
            out += v.pick([f", the {self.shaft.noun} {self._up()} above {v.the(self.d.named)}", f", with the {self.shaft.noun} {self._up()} above the top of {v.the(self.d.named)}"])
        return out + (", " + self._load() if self.load else "")

    def clause(self) -> str:
        v = self.w.v
        out = f"{v.first(self.shaft, 'diameter')} on top {v.pick(['running in', 'turning in', 'in'])} {self._in()}, {self._held()}"
        if self.say_high:
            out += f", the {self.shaft.noun} {self._up()} above {v.the(self.d.named)}"
        return out + (", " + self._load() if self.load else "")

    def sentence(self) -> str:
        v = self.w.v
        out = f"{v.first(self.shaft, 'diameter')} {v.pick(['runs in', 'turns in', 'sits in', 'is carried by'])} {self._in()}, {self._held()} {v.pick(['on', 'screwed to', 'bolted to'])} {self.d.ref()}."
        if self.say_high:
            out += f" The {self.shaft.noun} is {self._up()} above {v.the(self.d.named)}."
        if self.load:
            out += " " + (self.w.say(lambda: f"It carries {self.mid.first()} between the bearings and {self.load.first()} on one end.", lambda: f"{self.mid.first()} sits between the bearings, and {self.load.first()} on one end of it.") if self.where == "two" else
                          self.w.say(lambda: f"It has {self.load.first(True)} on each end.", lambda: f"It carries {self.load.first(True)} at each end.") if self.where == "ends" else
                          self.w.say(*([] if self.load.kind in ("row", "two") else [lambda: f"{self.load.first()} sits on one end of it."]), lambda: f"It carries {self.load.first()} at one end.") if self.where == "end" else
                          self.w.say(*([] if self.load.kind in ("row", "two") else [lambda: f"{self.load.first()} sits in the middle of it."]), lambda: f"It carries {self.load.first()} midway between the bearings."))
        return out

    def terse(self) -> str:
        v = self.w.v
        out = f"{v.first(self.shaft, 'diameter')} in {self._in()}, {self._held()}"
        if self.say_high:
            out += f", {self.shaft.noun} {self._up()} above {v.the(self.d.named)}"
        if self.mid:
            return out + f", {self.mid.first()} in the middle, {self.load.first()} on one end"
        return out + (f", {self.load.first(True)} { {'end': 'on one end', 'ends': 'on each end', 'middle': 'in the middle'}[self.where]}" if self.load else "")


class Spindle:
    """An upright shaft in a ball bearing set into the plate (or in two, one in this plate and one in the plate above)."""
    tag = "spindle"

    def __init__(self, w: Work, d: Deck, alone: bool, longest: float = 120, top: Deck | None = None, posts: bool = False, **_: Any):
        self.w, self.d, self.top = w, d, top
        self.said_bore, self.said_bearing = w.said(1.3), w.said(0.8)
        bore = w.rng.choice([5, 6, 8, 8, 8, 10, 10, 12]) if self.said_bore or self.said_bearing else 8
        self.bearing = w.rng.choice([k for k, b in BEARINGS.items() if b[0] == bore]) if self.said_bearing else USUAL[bore]
        self.bore, self.od, self.t = BEARINGS[self.bearing]
        self.load = carry(w, longest, end_ok=w.rng.random() < w.free, row=130) if w.rng.random() < 0.8 + w.free / 5 else None
        if self.load:
            self.load.settle(self.bore)
        r, depth = (self.load.radius, self.load.depth) if self.load else (0.0, 0.0)
        self.mat = w.rng.choice(["steel1018", "al6061", "ss304", "brass"]) if w.said(0.35) else None
        self.say_long = not top and w.said(1.1)
        low = up(self.t + 5 + ABOVE + depth + 5)
        self.long = w.size(low, low + 80) if self.say_long else max(60.0, low)
        self.width = max(self.od + 10, 2 * r if posts or not alone else 0)
        self.deep = max(self.od + 10, 2 * r if posts else 0)
        self.above, self.under = self.long, 8.0

    def emit(self, x: float) -> None:
        w, p, v = self.w, self.d.id, self.w.v
        n = 2 if self.top else 1
        b, sh = w.new("bearing", p), w.new("shaft", p)
        noun = v.pick([f"{self.bearing} bearing", f"{self.bearing} ball bearing"]) if self.said_bearing else None
        self.bearings = v.named(ids(b, n), "bearing", noun, hardware="bearing_" + self.bearing if self.said_bearing else None)
        self.shaft = v.named(sh, "shaft", material=self.mat, sizes=({"diameter": float(self.bore)} if self.said_bore else {}) | ({"length": self.long} if self.say_long else {}))
        w.part(many(b, n), "@bearing_" + self.bearing)
        b1 = self.bearings.ids[0]
        depth = self.load.depth if self.load else 0
        if self.top:
            t = self.top.id
            w.part(sh, "cylinder", self.mat or "steel1018", diameter=f"{b1}.bore_diameter", height=f"{p}.thickness+{self.d.posts.named.ids[0]}.height+{t}.thickness+{f(up(ABOVE + depth + 10, 5))}")
            w.mates += [f"{p}.top > {b}_1.side_b +1-{b}_1.width{move(x)}", f"{t}.top > {b}_2.side_b +1-{b}_2.width{move(x)}", f"{b}_1.bore = {sh}.axis -{b}_1.width/2-4"]
            w.joints += [f"pass {b}_1.outer thru {p} c=0 depth={b}_1.width-1 opening={b}_1.outer_diameter-2.6",
                         f"pass {b}_2.outer thru {t} c=0 depth={b}_2.width-1 opening={b}_2.outer_diameter-2.6"]
            w.fact("bearing_in", bearing=f"{b}_1", host=p, shaft=sh)
            w.fact("bearing_in", bearing=f"{b}_2", host=t, shaft=sh)
        else:
            w.part(sh, "cylinder", self.mat or "steel1018", diameter=f"{b}.bore_diameter", height=self.long)
            w.mates += [f"{p}.top > {b}.side_b +1-{b}.width{move(x)}", f"{b}.bore = {sh}.axis -{b}.width/2-4"]
            w.joints.append(f"pass {b}.outer thru {p} c=0 depth={b}.width-1 opening={b}.outer_diameter-2.6")
            w.fact("bearing_in", bearing=b, host=p, shaft=sh)
        w.fact("upright", shaft=sh, plate=p)
        if self.load:
            self.load.name_parts(p)
            self.load.emit(f"{sh}.axis", sh, less(f"{sh}.height", self.load.long()), end_screw=True)
            self.load.top(sh)

    def _load(self) -> str:
        v = self.w.v
        return v.pick(["with {} on top", "with {} at its top end", "carrying {} at the top", "with {} on its upper end"]).format(self.load.first())

    def _in(self) -> str:
        v = self.w.v
        if self.top:
            return f"{v.first(self.bearings)}, one in each plate"
        return v.first(self.bearings)

    def clause(self) -> str:
        v = self.w.v
        if self.top:
            out = f"{v.pick(['an upright', 'a vertical'])} {v.first(self.shaft, 'diameter', article_=False)} running in {self._in()}"
        else:
            out = f"{v.pick(['an upright', 'a vertical'])} {v.first(self.shaft, 'diameter', article_=False)} in {self._in()} {v.pick(['set into it', 'pressed into it', 'in its surface'])}"
        return out + (", " + self._load() if self.load else "")

    def lead(self) -> str:
        v = self.w.v
        out = f"{v.first(self.shaft, 'diameter')} {v.pick(['standing upright', 'standing vertically', 'mounted vertically'])} in {self._in()} {v.pick(['set into', 'pressed into', 'in'])} {self.d.ref()}"
        return out + (", " + self._load() if self.load else "")

    def sentence(self) -> str:
        v = self.w.v
        if self.top:
            out = f"{v.first(self.shaft, 'diameter')} runs {v.pick(['vertically', 'upright'])} through both plates in {self._in()}"
        else:
            out = f"{v.first(self.shaft, 'diameter')} {v.pick(['stands upright', 'stands vertically', 'turns upright'])} in {self._in()} {v.pick(['set into', 'pressed into'])} {self.d.ref()}"
        return out + (", " + self._load() if self.load else "") + "."

    def terse(self) -> str:
        v = self.w.v
        out = f"vertical {v.first(self.shaft, 'diameter')} in {self._in()}" + ("" if self.top else f" in {v.the(self.d.named)}")
        return out + (f", {self.load.first()} on top" if self.load else "")


class Gears:
    """A motor under the plate with a pinion on its shaft that turns a gear on an upright shaft in a bearing in the same plate."""
    tag = "gear_pair"

    def __init__(self, w: Work, d: Deck, alone: bool, posts: bool = False, **_: Any):
        self.w, self.d = w, d
        self.motor = Motor(w, 1, 0.55)
        self.say_ratio = w.said(0.9)
        self.say_teeth = not self.say_ratio or w.said(0.5)
        self.ratio = w.rng.choice([1.5, 2, 2, 2.5, 3, 3, 3.5, 4]) if self.say_ratio else None
        self.say_both = not self.ratio or w.rng.random() < 0.35
        self.say_gear = not self.say_both and w.rng.random() < 0.3                 # "3:1 with a 60-tooth gear": the pinion has 20
        self.z1 = w.rng.choice([18, 20, 20, 20, 22, 24, 25, 30]) if self.say_teeth else 20
        if self.ratio:
            if self.z1 * self.ratio % 1:
                self.z1 = 20
            self.z2 = int(self.z1 * self.ratio)
        else:
            self.z2 = w.rng.choice([24, 30, 36, 40, 45, 48, 50, 60])
        self.say_module = w.said(0.6)
        self.m = w.rng.choice([1, 1.5, 1.5, 2]) if self.say_module else 1.5
        self.say_apart = w.said(0.35)                                # the module then follows from the distance, unless it is said too
        if self.say_apart and not self.say_module and (self.say_teeth or self.ratio):
            self.m = w.rng.choice([1, 1.25, 1.5, 2])
        self.say_face = w.said(0.4)
        self.face = w.rng.choice([6, 8, 10]) if self.say_face else 8
        self.load = carry(w, 100, end_ok=False, row=100) if w.rng.random() < 0.35 + w.free / 2 else None
        most = 59 * self.z2 / self.z1 * 0.9 / 2                       # a stepper is sized to twice what it has to deliver
        self.torque = w.rng.choice([t for t in (5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 80) if t <= most]) if self.motor.flat and w.said(0.8) else None
        self.said_bore, self.said_bearing = w.said(0.6), w.said(0.6)
        bore = w.rng.choice([5, 6, 8, 8, 10]) if self.said_bore or self.said_bearing else 8
        self.bearing = w.rng.choice([k for k, b in BEARINGS.items() if b[0] == bore]) if self.said_bearing else USUAL[bore]
        self.bore, self.od, self.t = BEARINGS[self.bearing]
        self.apart = self.m * (self.z1 + self.z2) / 2
        if self.apart * 2 % 1:                                          # nobody asks for 40.625 mm
            self.say_apart = False
        if self.apart < FLANGE / 2 + self.od / 2 + 4:                    # the bearing needs room beside the motor
            raise Retry("the bearing doesn't fit beside the motor")
        if self.m * (self.z2 - 2.5) < self.bore + 13:
            raise Retry("the hub is as large as the gear")
        if self.load:
            self.load.settle(self.bore)
        r1, r2 = self.m * (self.z1 + 2) / 2, self.m * (self.z2 + 2) / 2
        left = max(FLANGE / 2 + 3, r1 if posts or not alone else 0)
        self.width = 2 * (self.apart / 2 + max(left, r2 if posts or not alone else self.od / 2 + 4, self.load.radius if self.load and (posts or not alone) else 0))
        self.deep = max(FLANGE + 6, 2 * r2 if posts else 0, 2 * self.load.radius if self.load and posts else 0)
        self.high = self.face + 30 + (self.load.depth if self.load else 0)      # of the shaft beyond the bearing
        self.above, self.under = self.t + self.high + 10, self.motor.body

    def emit(self, x: float) -> None:
        w, p, v = self.w, self.d.id, self.w.v
        self.motor.name_parts(p)
        b, sh, g1, g2 = w.new("bearing", p), w.new("shaft", p), w.new("pinion", p), w.new("gear", p)
        noun = v.pick([f"{self.bearing} bearing", f"{self.bearing} ball bearing"]) if self.said_bearing else None
        self.bearings = v.named(b, "bearing", noun, hardware="bearing_" + self.bearing if self.said_bearing else None)
        self.shaft = v.named(sh, "shaft", sizes={"diameter": float(self.bore)} if self.said_bore else {})
        self.pinion, self.gear = v.named(g1, "pinion", "pinion"), v.named(g2, "gear")
        self.motor.emit()
        m = self.motor.id
        self.axes = [m, sh]
        if self.motor.shaft < self.d.thickness + ABOVE + min(self.face, 6):
            raise Retry("the motor's shaft is too short")
        w.part(b, "@bearing_" + self.bearing)
        w.part(sh, "cylinder", "steel1018", diameter=f"{b}.bore_diameter", height=f"{b}.width+{f(self.high)}")
        w.part(g1, "gear", "petg", module=self.m, teeth=self.z1, face_width=self.face, bore_diameter=f"{m}.shaft_diameter",
               **(dict(bore_type="d_shaft", flat_depth=f"{m}.shaft_diameter-{m}.shaft_flat_across") if self.motor.flat else {}))
        w.part(g2, "gear", "petg", module=f"{g1}.module", teeth=self.z2, face_width=f"{g1}.face_width", bore_diameter=f"{sh}.diameter",
               hub_diameter=f"{sh}.diameter+12", hub_length=8)
        half = f"{g1}.module*({g1}.teeth+{g2}.teeth)/4"
        w.mates += [f"{p}.bottom > {m}.face dx={f(x) if x else ''}-{half}", f"{p}.top > {b}.side_b +1-{b}.width dx={f(x) + '+' if x else ''}{half}",
                    f"{b}.bore = {sh}.axis -{b}.width/2-4", f"{m}.shaft = {g1}.bore +{p}.thickness+{ABOVE}",
                    f"{sh}.axis = {g2}.bore +{b}.width+{3 + ABOVE} angle=(1-mod({g2}.teeth,2))*180/{g2}.teeth"]
        w.joints += [f"pass {m}.pilot thru {p} c=0.3", f"bolt {m}.mount_* thru {p}",
                     f"pass {b}.outer thru {p} c=0 depth={b}.width-1 opening={b}.outer_diameter-2.6", f"setscrew {g2}.bore M3 onto {sh} along={g2}.face_width+4"]
        if self.load:
            self.load.name_parts(p)
            self.load.emit(f"{sh}.axis", sh, less(f"{sh}.height", self.load.long()), end_screw=True)
            self.load.top(sh)
        if self.torque:
            w.duty = f"duty gear_drive motor={m} pinion={g1} gear={g2} output={sh} load_torque_ncm={f(self.torque)}"
        w.fact("motor_on_plate", motor=m, plate=p, side="below")
        w.fact("on_shaft", part=g1, shaft=m, where="centre")
        w.fact("on_shaft", part=g2, shaft=sh, where="centre")
        w.fact("mesh", a=g1, b=g2)
        w.fact("bearing_in", bearing=b, host=p, shaft=sh)
        w.fact("upright", shaft=sh, plate=p)

    def _teeth(self, p: Named, z: int) -> str:
        v = self.w.v
        p.met = True
        n = v.mark(str(z), kind="teeth", parts=p.ids, value=z)
        size = []
        if p is self.pinion and self.say_module:
            size.append(v.pick(["module ", "mod "]) + v.mark(f(self.m), kind="module", parts=[*self.pinion.ids, *self.gear.ids], value=self.m))
        form = v.pick(["{n} tooth {p}", "{n}-tooth {p}", "{p} with {n} teeth"])
        return W.article(" ".join(size + [form.format(n=n, p=p.noun)]))

    def _pair(self, joined: str) -> str:
        v = self.w.v
        if self.say_teeth and not self.say_both:
            self.pinion.met = self.gear.met = True
            if self.say_gear:
                module = v.pick(["module ", "mod "]) + v.mark(f(self.m), kind="module", parts=[*self.pinion.ids, *self.gear.ids], value=self.m) + " " if self.say_module else ""
                return joined.format(W.article(module + "pinion"), self._teeth(self.gear, self.z2))
            return joined.format(self._teeth(self.pinion, self.z1), v.pick(["a larger ", "a bigger ", "a "]) + self.gear.noun)
        if self.say_teeth:
            a = self._teeth(self.pinion, self.z1)
            out = joined.format(a, self._teeth(self.gear, self.z2))
        else:
            self.pinion.met = self.gear.met = True
            module = v.pick(["module ", "mod "]) + v.mark(f(self.m), kind="module", parts=[*self.pinion.ids, *self.gear.ids], value=self.m) + " " if self.say_module else ""
            out = joined.format(W.article(module + "pinion"), "a larger " + self.gear.noun)
        return out

    def _ratio(self) -> str:
        v = self.w.v
        k = v.mark(v.pick([f"{f(self.ratio)}:1", f"{f(self.ratio)} : 1", f"{f(self.ratio)} to 1"]), kind="ratio", parts=[*self.pinion.ids, *self.gear.ids], value=self.ratio)
        return k

    def _face(self) -> str:
        v = self.w.v
        t = v.length(self.face, kind="size", parts=[*self.pinion.ids, *self.gear.ids], dim="face_width")
        return v.pick([f"both gears {t} wide", f"gear faces {t} wide"])

    def _between(self, sentence: bool) -> str:
        """The distance of the two axes."""
        v = self.w.v
        t = v.length(self.apart, kind="pitch", parts=self.axes, axes=True)
        two = v.mark("two", kind="two", value=2)
        return v.pick([f"the {two} shafts are {t} apart", f"the shafts are {t} apart", f"there is {t} between the {two} axes", f"the axes are {t} apart"] if sentence else
                      [f"shafts {t} apart", f"{t} between the axes", f"{t} from shaft to shaft"])

    def _held(self) -> str:
        v = self.w.v
        return f"{v.first(self.shaft, 'diameter')} {v.pick(['in', 'turning in', 'running in'])} {v.first(self.bearings)}"

    def _rest(self, sentences: bool = True) -> str:
        """What the output shaft carries and has to turn."""
        v, out = self.w.v, []
        if self.say_apart:
            out.append(self._between(sentences))
        if self.load:
            out.append(self.w.say(*([] if self.load.kind in ("row", "two") else [lambda: f"{self.load.first()} sits on top of the output shaft"]), lambda: f"the output shaft carries {self.load.first()} at its top end",
                                  lambda: f"the gear's shaft carries {self.load.first()} on top"))
        if self.torque:
            t = v.mark(v.pick([f"{f(self.torque)} N·cm", f"{f(self.torque)} Ncm", f"{f(self.torque / 100)} Nm"]), kind="duty", key="load_torque_ncm", value=self.torque)
            out.append(v.pick([f"the output has to turn a load of {t}", f"it has to deliver {t} at the output shaft", f"the load on the output shaft is {t}"]))
        return "".join(f". {x}" for x in out) if sentences else "".join(f", {x}" for x in out)

    def clause(self) -> str:
        v = self.w.v
        out = f"{v.first(self.motor.named)} underneath, " + self._pair(v.pick(["{} on its shaft driving {}", "{} on its shaft turning {}"])) + f" on {self._held()} in the same plate"
        if self.say_ratio:
            out += f", {v.pick(['for a ', 'giving a '])}{self._ratio()} reduction"
        return out + (", " + self._face() if self.say_face else "") + self._rest()

    def lead(self) -> str:
        v = self.w.v
        red = ""
        if self.say_ratio:
            red = f"a {self._ratio()} gear reduction: "
        out = red + f"{v.first(self.motor.named)} under {self.d.ref()}, " + self._pair(v.pick(["{} on its shaft driving {}", "{} on its shaft meshing with {}"])) + f" on {self._held()} in the same plate"
        return out + (", " + self._face() if self.say_face else "") + self._rest()

    def sentence(self) -> str:
        v = self.w.v
        out = f"{v.first(self.motor.named)} {v.pick(['sits', 'is mounted', 'is bolted'])} under {self.d.ref()}. " + self._pair(v.pick(["{} on its shaft drives {}", "{} on its shaft turns {}"]))
        out += f" on {self._held()} in the same plate."
        if self.say_ratio:
            out += f" The reduction is {self._ratio()}."
        more = self._rest()
        return out + (f" {self._face()}." if self.say_face else "") + (more[1:] + "." if more else "")

    def terse(self) -> str:
        v = self.w.v
        out = f"{v.first(self.motor.named)} below, " + self._pair("{} on shaft, {}") + f" on {self._held()} in the plate"
        if self.say_ratio:
            out += f", {self._ratio()}"
        return out + (", " + self._face() if self.say_face else "") + self._rest(False)


class GearTrain(Gears):
    """Two gears in mesh, each on its own upright shaft in a ball bearing in the plate; no motor."""
    tag = "gear_train"

    def __init__(self, w: Work, d: Deck, alone: bool, posts: bool = False, **kw: Any):
        super().__init__(w, d, alone, posts)
        self.load = self.torque = None
        self.apart = self.m * (self.z1 + self.z2) / 2
        if self.apart < self.od + 4 or self.m * (self.z1 - 2.5) < self.bore + 13:
            raise Retry("the bearings don't fit side by side")
        r1, r2 = self.m * (self.z1 + 2) / 2, self.m * (self.z2 + 2) / 2
        self.width = 2 * (self.apart / 2 + max(self.od / 2 + 4, r2 if posts or not alone else 0))
        self.deep = max(self.od + 8, 2 * r2 if posts else 0)
        self.above, self.under = self.t + self.face + 40, 10.0
        self.r1 = r1

    def emit(self, x: float) -> None:
        w, p, v = self.w, self.d.id, self.w.v
        b, sh, g = w.new("bearing", p), w.new("shaft", p), w.new("gear", p)
        noun = v.pick([f"{self.bearing} bearing", f"{self.bearing} ball bearing"]) if self.said_bearing else None
        self.bearings = v.named(ids(b, 2), "bearing", noun, hardware="bearing_" + self.bearing if self.said_bearing else None)
        self.axes = ids(sh, 2)
        self.shaft = v.named(ids(sh, 2), "shaft", sizes={"diameter": float(self.bore)} if self.said_bore else {})
        self.pinion, self.gear = v.named(f"{g}_1", "gear"), v.named(f"{g}_2", "gear")
        self.gear.noun = self.pinion.noun
        w.part(f"{b}_*2", "@bearing_" + self.bearing)
        w.part(f"{sh}_*2", "cylinder", "steel1018", diameter=f"{b}_*.bore_diameter", height=f"{b}_*.width+{f(self.face)}+30")
        w.part(f"{g}_1", "gear", "petg", module=self.m, teeth=self.z1, face_width=self.face, bore_diameter=f"{sh}_1.diameter", hub_diameter=f"{sh}_1.diameter+12", hub_length=8)
        w.part(f"{g}_2", "gear", "petg", module=f"{g}_1.module", teeth=self.z2, face_width=f"{g}_1.face_width", bore_diameter=f"{sh}_2.diameter",
               hub_diameter=f"{sh}_2.diameter+12", hub_length=8)
        half = f"{g}_1.module*({g}_1.teeth+{g}_2.teeth)/4"
        at = f"{f(x) if x else ''}-{half},0;{f(x) + '+' if x else ''}{half},0"
        w.mates += [f"{p}.top > {b}_*.side_b +1-{b}_*.width at={at}", f"{b}_*.bore = {sh}_*.axis -{b}_*.width/2-4",
                    f"{sh}_1.axis = {g}_1.bore +{b}_1.width+{3 + ABOVE}", f"{sh}_2.axis = {g}_2.bore +{b}_2.width+{3 + ABOVE} angle=(1-mod({g}_2.teeth,2))*180/{g}_2.teeth"]
        w.joints += [f"pass {b}_*.outer thru {p} c=0 depth={b}_*.width-1 opening={b}_*.outer_diameter-2.6", f"setscrew {g}_*.bore M3 onto {sh}_* along={g}_*.face_width+4"]
        w.fact("mesh", a=f"{g}_1", b=f"{g}_2")
        for i in (1, 2):
            w.fact("on_shaft", part=f"{g}_{i}", shaft=f"{sh}_{i}", where="centre")
            w.fact("bearing_in", bearing=f"{b}_{i}", host=p, shaft=f"{sh}_{i}")
            w.fact("upright", shaft=f"{sh}_{i}", plate=p)

    def _both(self) -> str:
        v = self.w.v
        if self.say_teeth:
            a, b = (v.mark(str(z), kind="teeth", parts=q.ids, value=z) for z, q in ((self.z1, self.pinion), (self.z2, self.gear)))
            two = v.count(2, True, kind="count", parts=[*self.pinion.ids, *self.gear.ids])
            out = v.pick([f"{two} meshing gears with {a} and {b} teeth", f"{two} gears of {a} and {b} teeth in mesh", f"{two} meshing spur gears ({a} and {b} teeth)"])
        else:
            two = v.count(2, True, kind="count", parts=[*self.pinion.ids, *self.gear.ids])
            out = v.pick([f"{two} meshing gears", f"{two} spur gears in mesh", f"{two} gears that mesh"])
        self.pinion.met = self.gear.met = True
        if self.say_module:
            out += ", module " + v.mark(f(self.m), kind="module", parts=[*self.pinion.ids, *self.gear.ids], value=self.m)
        self.shaft.met = self.bearings.met = True
        one = Named([self.shaft.ids[0]], "shaft", self.shaft.noun, self.shaft.sizes)
        at = len(v.claims)
        out += f", each on {W.article('upright ' + v.first(one, 'diameter', article_=False))}"
        for c in v.claims[at:]:
            c["parts"] = self.shaft.ids
        held = Named([self.bearings.ids[0]], "bearing", self.bearings.noun, hardware=self.bearings.hardware)
        at = len(v.claims)
        out += f" in {W.article(v.first(held, article_=False))}"
        for c in v.claims[at:]:
            c["parts"] = self.bearings.ids
        if self.say_ratio:
            out += f", ratio {self._ratio()}"
        if self.say_apart:
            out += ", " + self._between(False)
        return out + (", " + self._face() if self.say_face else "")

    def clause(self) -> str:
        return self._both() + ", both bearings set into the plate"

    def lead(self) -> str:
        return self._both() + f", the bearings {self.w.v.pick(['set into', 'pressed into'])} {self.d.ref()}"

    def sentence(self) -> str:
        return self.lead() + "."

    def terse(self) -> str:
        return self._both() + f", bearings in {self.w.v.the(self.d.named)}"


# ------------------------------------------------------------------------------------------ plates, legs, spacers
def spots(n: int, x: float, y: float) -> list[tuple[float, float]]:
    """The places `rows` means, as numbers."""
    if n == 2:
        return [(x, 0.0), (-x, 0.0)]
    row = lambda k: [0.0] if k == 1 else [x - 2 * x * i / (k - 1) for i in range(k)]           # noqa: E731
    return [(a, y) for a in row((n + 1) // 2)] + [(a, -y) for a in row(n // 2)]


def _apart(a: list[tuple[float, float]], b: list[tuple[float, float]] | None = None) -> float:
    """The least distance between two places of a, or between one of a and one of b."""
    if b is None:
        return min([math.dist(p, q) for i, p in enumerate(a) for q in a[:i]], default=1e9)
    return min([math.dist(p, q) for p in a for q in b], default=1e9)


class Feet:
    """What legs and spacers share: how many, how far in from the edges, and how that is said."""
    n, inset, say_inset, usual = 4, 8.0, False, 8.0

    def draw(self, d: Deck, n: int, inset: float, blocked: float, in_y: float | None = None) -> None:
        """`n` of them round the edges of `d`, `inset` mm in unless another distance is stated."""
        w = self.w
        self.n, self.usual = n, inset
        self.inset = self.in_y = inset
        if inset > 8:                                               # beside the screws of others: further in along the length, and
            self.in_y = in_y or (8.0 if n == 4 else inset)                     # where some stand between the corners along the width too
        elif w.said(0.45):
            self.inset = self.in_y = float(w.rng.choice([9, 10, 10, 12, 12, 14, 15, 15, 16, 18, 20]))
            self.say_inset = True
        self.spots = spots(n, d.length / 2 - self.inset, d.width / 2 - self.in_y)
        if _apart(self.spots) < self.dia + 8:
            raise Retry("too many round this plate")
        if blocked and (d.width < blocked + 2 * (self.in_y + self.dia / 2) + 6 or n == 2):
            raise Retry("no room between them")

    def where(self, plate: str) -> str:
        if self.n == 2:
            return f" at={plate}.length/2-{f(self.inset)},0;{f(self.inset)}-{plate}.length/2,0"
        return rows(self.n, f"{plate}.length/2-{f(self.inset)}", f"{plate}.width/2-{f(self.in_y)}")

    def _inset(self) -> str:
        if not self.say_inset:
            return ""
        v = self.w.v
        t = v.length(self.inset, kind="inset", parts=self.named.ids, over=self.over)
        return v.pick([f", centred {t} from the edges", f", each {t} from the edges", f", their centres {t} from the edges of the plate"]
                      + ([] if v.unitless else [f", set {t} in from the edges", f", {t} in from the sides", f", centred {t} in from the edges"]))


def _how_many(w: Work, low: int = 3) -> int:
    """Legs or spacers: any sensible number, four a little more often."""
    return w.rng.choices([2, 3, 4, 5, 6, 7, 8][low - 2:], [16, 22, 16, 15, 18, 11, 12][low - 2:])[0]


class Legs(Feet):
    tag = "legs"

    def __init__(self, w: Work, d: Deck, under: float, inset: float = 8.0, blocked: float = 0.0, in_y: float | None = None):
        self.w, self.d = w, d
        low = up(max(30.0, under + 6), 5)
        self.said = w.stated({"height": (low, low + 60, 5, 1.3), "diameter": (10, 25 if inset == 8 else 15, 1, 1.0)})
        self.high, self.dia = self.said.get("height", low), self.said.get("diameter", 12.0)
        self.screw = w.rng.choice(["M3", "M4"]) if w.said(0.4) and self.dia >= 12 else None
        self.mat = w.material(0.2)
        self.draw(d, _how_many(w), inset, blocked, in_y)
        self.over = d.id

    def emit(self) -> None:
        w, p, n = self.w, self.d.id, self.n
        self.named = w.v.named(ids("leg", n), "leg", sizes=dict(self.said), material=self.mat, counted=n != 4 or w.v.chance(0.9))
        w.part(f"leg_*{n}", "cylinder", self.mat or "petg", diameter=self.dia, height=self.high)
        w.mates.append(f"{p}.bottom > leg_*.top{self.where(p)}")
        w.joints.append(f"bolt leg_*.top {self.screw or 'M3'} thru {p} into leg_*")
        for pid in self.named.ids:
            w.fact("hangs_from", part=pid, under=p)
            w.fact("screwed", part=pid, to=p)

    def clause(self) -> str:
        v = self.w.v
        return f"{v.first(self.named, 'height')} {v.pick(['under it', 'at the corners', 'underneath, one in each corner'] if self.n == 4 else ['under it', 'underneath', 'to stand on'])}{self._screw()}{self._inset()}"

    def _screw(self) -> str:
        if not self.screw:
            return ""
        return f", fixed with {self.w.v.mark(self.screw, kind='screw', value=self.screw, parts=self.named.ids, into=self.named.ids)} screws"

    def sentence(self) -> str:
        v = self.w.v
        return v.pick(["{} stands on ", "{} rests on ", "{} sits on "]).format(v.the(self.d.named)) + v.first(self.named, "height") + self._screw() + self._inset() + "."

    def terse(self) -> str:
        return self.w.v.first(self.named, "height") + self._screw() + self._inset()


class Posts(Feet):
    """Spacers between a plate and the one above it."""

    def __init__(self, w: Work, low: Deck, high: Deck, stem: str, gap: float, say_gap: bool, inset: float, blocked: float = 0.0):
        self.w, self.low, self.high, self.stem, self.gap, self.say_gap = w, low, high, stem, gap, say_gap
        self.said = w.stated({"diameter": (9, 16, 1, 1.0)})
        self.dia = self.said.get("diameter", 10.0)
        self.screw = w.rng.choice(["M3", "M3", "M4"]) if w.said(0.45) else None
        if self.screw == "M4" and self.dia < 11:
            self.said["diameter"] = self.dia = 12.0
        self.mat = w.material(0.2)
        self.draw(high, _how_many(w, 3 if blocked else 2), inset, blocked)
        self.say_n = self.n != 4 or w.rng.random() < 0.85
        self.over = high.id

    def emit(self) -> None:
        w, a, b, s = self.w, self.low.id, self.high.id, self.stem
        self.low.posts = self
        self.named = w.v.named(ids(s, self.n), "post", sizes=dict(self.said), counted=self.say_n, material=self.mat)
        w.part(f"{s}_*{self.n}", "cylinder", self.mat or "petg", diameter=self.dia, height=self.gap)
        w.mates += [f"{a}.top > {s}_*.bottom{self.where(b)}", f"{a}.top > {b}.bottom +{s}_1.height"]
        w.joints += [f"bolt {s}_*.bottom {self.screw or 'M3'} thru {a} into {s}_*", f"bolt {s}_*.top {self.screw or 'M3'} thru {b} into {s}_*"]
        w.fact("stands_on", part=self.named.ids[0], on=a)
        w.fact("over", upper=b, lower=a)
        for pid in self.named.ids:
            w.fact("screwed", part=pid, to=a)
            w.fact("screwed", part=pid, to=b)

    def _gap(self) -> str:
        return self.w.v.length(self.gap, kind="gap", parts=[self.low.id, self.high.id])

    def _by(self) -> str:
        """The spacers, with the gap as their height when it isn't said as a distance."""
        v = self.w.v
        out = v.first(self.named, "height")
        if self.screw:
            out += f" and {v.mark(self.screw, kind='screw', value=self.screw, parts=self.named.ids, into=self.named.ids)} screws"
        return out + self._inset()

    def apart(self) -> str:
        """After "two plates": held 40 mm apart by four spacers."""
        v = self.w.v
        if self.say_gap and v.chance(0.6):
            if v.chance(0.3):
                return v.pick([f"with {self._gap()} between them, held by", f"with {self._gap()} of space between them on"]) + " " + self._by()
            return v.pick(["held {} apart by", "kept {} apart by", "{} apart on", "spaced {} apart by", "separated by {} with"]).format(self._gap()) + " " + self._by()
        if self.say_gap:
            self.named.sizes = {"height": self.gap} | self.named.sizes
        return v.pick(["held apart by", "joined by", "stacked on", "connected by"]) + " " + self._by()

    def above(self) -> str:
        """After the upper plate: 40 mm above the lower one on four spacers."""
        v = self.w.v
        if self.say_gap and v.chance(0.6):
            return f"{v.pick(['held ', '', 'sitting ', 'raised '])}{self._gap()} above {v.pick([v.the(self.low.named), v.the(self.low.named), 'it'])} {v.pick(['on', 'by'])} {self._by()}"
        if self.say_gap:
            self.named.sizes = {"height": self.gap} | self.named.sizes
        return f"above {v.the(self.low.named)} on {self._by()}"


class Walls(Posts):
    """Two blocks across the ends instead of spacers."""

    def __init__(self, w: Work, low: Deck, high: Deck, gap: float, say_gap: bool):
        self.w, self.low, self.high, self.stem, self.gap, self.say_gap, self.n = w, low, high, "side", gap, say_gap, 2
        self.inset = 0.0
        self.said = w.stated({"wall": (10, 25, 1, 1.0)})
        self.dia = self.said.get("wall", 15.0)
        self.screw = w.rng.choice(["M3", "M4"]) if w.said(0.45) else None
        self.say_n = True
        self.mat = w.material(0.2)

    @staticmethod
    def fit(low: Deck, high: Deck) -> bool:
        inside = sum(b.width for d in (low, high) for b in d.blocks) if len(low.blocks) + len(high.blocks) < 2 else 1e9
        return inside + 2 * 25 + 20 <= high.length and high.width >= 50

    def emit(self) -> None:
        w, a, b, s = self.w, self.low.id, self.high.id, self.stem
        self.named = w.v.named(ids(s, 2), "side", sizes=dict(self.said), material=self.mat)
        w.part(f"{s}_*2", "box", self.mat or "petg", length=self.dia, width=f"{b}.width", height=self.gap)
        at, holes = f"({b}.length-{s}_1.length)/2", f"at=0,{b}.width/2-10;0,10-{b}.width/2"
        w.mates += [f"{a}.top > {s}_*.bottom at={at},0;-{at},0", f"{a}.top > {b}.bottom +{s}_1.height"]
        w.joints += [f"bolt {s}_*.bottom {self.screw or 'M3'} thru {a} into {s}_* {holes}", f"bolt {s}_*.top {self.screw or 'M3'} thru {b} into {s}_* {holes}"]
        w.fact("over", upper=b, lower=a)
        for pid in self.named.ids:
            w.fact("stands_on", part=pid, on=a)
            w.fact("hangs_from", part=pid, under=b)
            w.fact("screwed", part=pid, to=a)
            w.fact("screwed", part=pid, to=b)

    def _by(self) -> str:
        return Posts._by(self) + self.w.v.pick([", one at each end", " at the two ends", ", one across each end"]).replace("the two", "both")


# ------------------------------------------------------------------------------------------ whole machines
BLOCKS = {"through": Through, "mount": Mount, "screwed": Screwed, "axle": Axle, "spindle": Spindle, "gears": Gears, "train": GearTrain}


def _draw(w: Work, d: Deck, names: list[str], posts: bool, top: Deck | None = None) -> None:
    """Blocks for a plate, each told how much room there is."""
    alone = len(names) == 1
    for name in names:
        kw: dict[str, Any] = dict(longest=160 if alone and not posts else 100 if alone else 80)
        if name == "spindle" and top is not None:
            kw["top"] = top
        d.blocks.append(BLOCKS[name](w, d, alone, posts=posts, **kw))


def _room(d: Deck, posts: bool, legs: bool) -> tuple[float, float]:
    """The least length and width of a plate for what is on it."""
    inner = sum(b.width for b in d.blocks) + 10 * max(len(d.blocks) - 1, 0)
    deep = max([b.deep for b in d.blocks], default=20)
    return inner + 12, deep + (36 if posts or legs else 6)


def _plate(w: Work, d: Deck, length: float, width: float, like: Deck | None = None) -> None:
    """The plate's size: what was drawn to be stated, at least as large as it has to be, or a plain choice."""
    say = w.rng.random() < w.detail + 0.25
    if like is not None and not say:
        d.length, d.width = like.length, like.width
        d.same_as = like.id
    elif say:
        hi_l, hi_w = (like.length, like.width) if like else (1e9, 1e9)
        d.length = w.size(max(length, 40), min(max(length * 1.6, length + 60), hi_l))
        d.width = w.size(max(width, 30), min(max(width * 1.5, width + 40), hi_w))
        if not (length - 1e-6 <= d.length <= hi_l and width - 1e-6 <= d.width <= hi_w):
            raise Retry("no size on this grid fits")
        if d.length < d.width:
            if d.width > hi_l or d.length < width:
                raise Retry("wider than long")
            d.length, d.width = d.width, d.length
        d.said |= {"length": d.length, "width": d.width}
    else:
        d.length, d.width = max(100.0, up(length)), max(80.0, up(width))
    seat = next((b for b in d.blocks if isinstance(b, (Spindle, Gears))), None)           # its bearing is as thick as the plate
    d.thick: float | str = 6.0
    if seat or getattr(d, "seat", None):
        seat = seat or d.seat
        d.thick, d.seat = "SEAT", seat
        return
    if w.said(0.8):
        d.thick = d.said["thickness"] = w.size(4, 10, 1) if w.v.unit != "inch" else float(w.rng.choice([4, 5, 6, 6.35, 8, 10]))


def _plate_line(w: Work, d: Deck, holes: "Holes | None" = None) -> None:
    at = len(w.parts)
    size: dict[str, Any] = ({"length": f"{d.same_as}.length", "width": f"{d.same_as}.width"} if d.same_as else {"length": d.length, "width": d.width})
    size["thickness"] = d.thick
    if holes is None:
        size["corner_holes"] = False
    else:
        size |= {k: x.replace("{me}", d.id) if isinstance(x, str) else x for k, x in holes.keys().items()}
    w.part(d.id, "plate", d.mat or "petg", **size)
    d.at = at
    d.named.sizes = {k: d.said[k] for k in ("length", "width", "thickness") if k in d.said}
    v, r = w.v, w.rng
    if d.blocks or holes is not None or d.thick == "SEAT" or getattr(d, "seat", None) or not w.said(0.45):
        return
    ring = [c for c in (25, 30, 35, 40, 45, 50, 60, 70, 80) if c <= d.width - 40]
    if ring and r.random() < 0.4:                                    # holes on a circle
        n, circle, dia = r.randint(2, 8), r.choice(ring), r.choice([3, 4, 4.5, 5, 6])
        if n * (dia + 4) > 3 * circle:
            return
        w.parts[at] += f" pattern=circular circle_count={n} circle_pcd={circle} pattern_hole_diameter={f(dia)}"
        number = v.mark(W.NUMBERS[n] if v.chance(0.75) else str(n), kind="hole_count", value=n, parts=[d.id], dia=dia)
        hole, pcd = v.length(dia, True, kind="hole", parts=[d.id], n=n), v.length(circle, True, kind="pcd", parts=[d.id], dia=dia)
        d.named.extra = v.pick([f"with {number} {hole} holes on {W.article(pcd)} circle", f"with {number} {hole} holes evenly spaced on {W.article(pcd)} bolt circle"])
    elif r.random() < 0.5:                                         # one hole in the middle
        dia = r.choice([x for x in (8, 10, 12, 15, 20, 25, 30, 40, 50) if x <= d.width - 40] or [8])
        w.parts[at] += f" center_hole_diameter={dia}"
        hole = W.article(v.length(dia, True, kind="hole", parts=[d.id], n=1))
        d.named.extra = v.pick([f"with {hole} hole in the middle", f"with {hole} centre hole", f"with {hole} hole in its centre"])
    else:
        rows, cols, step, dia = r.choice([2, 2, 3]), r.choice([2, 3, 4, 5]), r.choice([10, 15, 20, 25]), r.choice([4, 5, 6])
        if (cols - 1) * step + dia > d.length - 46 or (rows - 1) * step + dia > d.width - 46 or cols < rows:
            return
        w.parts[at] += f" pattern=grid grid_rows={rows} grid_cols={cols} grid_spacing_x={step} grid_spacing_y={step} pattern_hole_diameter={dia}"
        number = v.mark(W.NUMBERS[rows * cols] if rows * cols <= 12 else str(rows * cols), kind="hole_count", value=rows * cols, parts=[d.id], dia=dia)
        hole, apart = v.length(dia, True, kind="hole", parts=[d.id], n=rows * cols), v.length(step, kind="hole_pitch", parts=[d.id], dia=dia)
        grid = v.mark(f"{rows} rows", kind="rows", value=rows, parts=[d.id], dia=dia)
        d.named.extra = v.pick([f"with a grid of {number} {hole} holes in {grid}, {apart} apart", f"with {number} {hole} holes in {grid}, spaced {apart} apart"])



def _place(w: Work, d: Deck) -> None:
    """Each block's place along the plate: motors on brackets at its end, the rest in a row in the space left."""
    ends = [b for b in d.blocks if isinstance(b, Mount)]
    rest = [b for b in d.blocks if not isinstance(b, Mount)]
    left = ends[0].room if ends else 0.0
    right = ends[0].room if ends and ends[0].n == 2 else 0.0
    total = sum(b.width for b in rest) + 10 * max(len(rest) - 1, 0)
    x = (left - right) / 2 - total / 2
    for b in ends:
        b.emit(0)
    for b in rest:
        b.emit(0.0 if not ends and len(rest) == 1 else round((x + b.width / 2) * 2) / 2)
        x += b.width + 10
    for b in d.blocks:
        if isinstance(b, (Spindle, Gears)):
            w.parts[d.at] = w.parts[d.at].replace("thickness=SEAT", f"thickness={b.bearings.ids[0]}.width")


def machine(w: Work, levels: int, names: list[list[str]], legs: bool = False, walls: bool | None = None) -> str:
    """A machine of one to three plates with blocks on them. Returns its request, marked."""
    posts = levels > 1
    labels = [("plate", "plate")] if levels == 1 else [("lower", "lower"), ("upper", "upper")] if levels == 2 else [("lower", "lower"), ("middle", "middle"), ("upper", "upper")]
    decks = [Deck(w, pid, kind, {}, w.material(0.3)) for pid, kind in labels]
    both = levels == 2 and names[0] == ["spindle"]
    for k, d in enumerate(decks):
        _draw(w, d, names[k], posts or legs, decks[1] if both and k == 0 else None)
        if both and k == 1:
            d.seat = decks[0].blocks[0]
    needs = [_room(d, posts, legs and k == 0) for k, d in enumerate(decks)]
    for k, d in enumerate(decks):
        low = max(n[0] for n in needs[k:]), max(n[1] for n in needs[k:])
        _plate(w, d, *low, like=decks[0] if k else None)
    if both:
        decks[1].thick, decks[1].mat = "SEAT", decks[1].mat
    if any(d.length < d.width for d in decks):
        raise Retry("wider than long")
    under = max([b.under for b in decks[0].blocks], default=0.0)
    holes = None
    if not posts and not legs and w.said(0.45) and all(d.width > 40 for d in decks):
        n0 = _room(decks[0], True, False)
        if n0[1] <= decks[0].width and not any(isinstance(b, Mount) for b in decks[0].blocks):
            holes = Holes(w, decks[0])
            if decks[0].blocks and (holes.inset > 10 or decks[0].width < n0[1] + 2 * (holes.inset - 8)):
                holes = None
    for d in decks:
        _plate_line(w, d, holes if d is decks[0] else None)
    deep = [max([b.deep for b in d.blocks], default=0.0) for d in decks]
    if both:
        deep[1] = deep[0]
    stand = Legs(w, decks[0], under, 20.0 if posts else 8.0, deep[0]) if legs else None
    gaps: list[Posts] = []
    for k in range(levels - 1):
        low_need = max([b.above for b in decks[k].blocks], default=0.0) if not both else 0.0
        up_need = max([b.under for b in decks[k + 1].blocks], default=0.0)
        least = up(max(20.0, low_need + up_need + 6), 5)
        say = w.said(1.3)
        gap = w.size(least, least + 50) if say else max(least, 30.0)
        if levels == 2 and not both and Walls.fit(*decks) and (w.rng.random() < 0.3 if walls is None else walls):
            gaps.append(Walls(w, decks[0], decks[1], gap, say))
        elif walls:
            raise Retry("no room for walls")
        else:
            gaps.append(Posts(w, decks[k], decks[k + 1], "post" if k == 0 else "top_post", gap, say, 8 if k == 0 else 20, max(deep[k], deep[k + 1])))
    rings = ([stand] if stand else []) + [q for q in gaps if not isinstance(q, Walls)]      # in a plate between two of them, the ones above stand beside the screws of the ones below
    for a, b in zip(rings, rings[1:]):
        if _apart(a.spots, b.spots) < max(a.dia, b.dia) / 2 + 5:
            raise Retry("they get in each other's way")
        if any(x > d.length / 2 - 6 or y > d.width / 2 - 6 for q, d in ((a, decks[0]), (b, decks[-2])) for x, y in q.spots):
            raise Retry("beyond the plate")
    if stand and any(isinstance(q, Walls) for q in gaps):
        raise Retry("walls over the legs' screws")
    for q in gaps:
        q.emit()
    if stand:
        stand.emit()
    for d in decks:
        _place(w, d)
    if both:
        w.parts[decks[1].at] = w.parts[decks[1].at].replace("thickness=SEAT", f"thickness={decks[0].blocks[0].bearings.ids[1]}.width")
    blocks = w.blocks = [b for d in decks for b in d.blocks]
    w.name = _name(decks, blocks, stand)
    if holes is not None:
        w.fact("corner_holes", plate=decks[0].id, n=holes.n)
    return _tell(w, decks, gaps, stand, holes)


def _name(decks: list[Deck], blocks: list[Any], legs: Any) -> str:
    what = {"motor_plate": "motor", "motor_bracket": "motor bracket", "screwed": "", "shaft_bearings": "shaft in bearings", "spindle": "spindle", "gear_pair": "gear pair", "gear_train": "gears"}
    bits = []
    for b in blocks[:3]:
        t = what[b.tag] or ("bracket" if b.kind == "bracket" else "block")
        if getattr(b, "n", 1) > 1:
            t = t + "s"
        if t not in bits:
            bits.append(t)
        for q in (getattr(b, "loads", None) or ([b.load] if getattr(b, "load", None) else [])):
            bits += [k for k in dict.fromkeys(kinds(q)) if k not in bits]
    first = "Plate" if len(decks) == 1 else f"{W.NUMBERS[len(decks)].capitalize()} plates"
    return (first + (" with " + W.join(bits) if bits else "") + (" on legs" if legs else ""))[:78]


def _holes(w: Work, d: Deck, holes: "Holes", how: str) -> str:
    v, k = w.v, holes.n
    n = v.count(k, True if v.chance(0.7) else None, kind="corner_holes", parts=[d.id], all=k)
    while "pair" in W.bare(n):
        n = v.count(k, True, kind="corner_holes", parts=[d.id], all=k)
    s = v.length(holes.dia, True, kind="corner_hole", parts=[d.id], all=k)
    far = ""
    if holes.say_inset:
        t = v.length(holes.inset, kind="hole_inset", parts=[d.id], all=k)
        far = v.pick([f", {t} from the edges", f", {t}{'' if v.unitless else ' in'} from the edges", f", their centres {t} from each edge", f", centred {t} from the edges"])
    if k != 4:
        two = v.mark("two", kind="hole_rows", value=2, parts=[d.id], all=k)
        along = v.pick([f"in {two} rows along the long edges", "along the two long edges".replace("two", two), f"in {two} rows along the sides"])
        return {"with": f"{n} {s} holes {along}{far}", "sentence": f"It has {n} {s} holes {along}{far}.", "terse": f"{n} {s} holes {along}{far}"}[how]
    return {"with": f"{n} {s} holes in the corners{far}", "sentence": f"It has {n} {s} holes in its corners{far}.", "terse": f"{n} {s} corner holes{far}"}[how]


class Holes:
    """Holes along the edges of a plate: one in each corner, or two rows along its long edges."""

    def __init__(self, w: Work, d: Deck):
        self.n = w.rng.choice([4, 4, 4, 6, 6, 8])
        self.dia = w.rng.choice([3.4, 4, 4.5, 4.5, 5, 5.5, 6, 6.5])
        self.say_inset = w.said(1.0)
        self.inset = float(w.rng.choice([5, 7, 8, 8, 9, 10, 10, 12, 12, 15])) if self.say_inset else 6.0 if self.n == 4 else 8.0
        if self.inset < self.dia / 2 + 2 or d.length < 2 * self.inset + (self.n // 2 - 1) * (self.dia + 6):
            raise Retry("the holes are too near the edge")

    def keys(self) -> dict[str, Any]:
        if self.n == 4:
            return {"corner_hole_diameter": self.dia} | ({"corner_hole_inset": self.inset} if self.say_inset else {})
        me, i = "{me}", f(2 * self.inset)
        return {"corner_holes": False, "pattern": "grid", "grid_rows": 2, "grid_cols": self.n // 2, "grid_spacing_x": f"({me}.length-{i})/{self.n // 2 - 1}" if self.n > 4 else f"{me}.length-{i}",
                "grid_spacing_y": f"{me}.width-{i}", "pattern_hole_diameter": self.dia}


def _tell(w: Work, decks: list[Deck], gaps: list[Posts], legs: Any, holes: "Holes | None") -> str:
    """The request: the same machine can be told plate first, block first, in one sentence, in several, or in telegram style."""
    v, d0 = w.v, decks[0]
    opener = v.pick(W.OPENERS) if not v.terse else v.pick(["", "", "", "need ", "design "])
    end = "?" if W.asks(opener) else "."
    blocks0 = d0.blocks
    flat = ("length", "width", "thickness")
    if v.terse:
        sep = v.pick([", ", "; ", "; ", ". ", "\n"])
        out = []
        if len(decks) == 2 and decks[1].same_as and not decks[1].mat and not d0.mat and "thickness" not in decks[1].said and "thickness" not in d0.said and not blocks0 and not decks[1].blocks:
            out.append(_two(w, decks) + " " + gaps[0].apart())
        else:
            out.append(v.first(d0.named, None, flat))
            out += [b.terse() for b in blocks0 if not getattr(b, "top", None)]
            for d, g in zip(decks[1:], gaps):
                out.append(f"{v.first(d.named, None, flat)} {g.above()}")
                out += [_on(w, d, b, "terse") for b in d.blocks]
            out += [b.terse() for b in blocks0 if getattr(b, "top", None)]
        if legs:
            out.append(legs.terse())
        if holes:
            out.append(_holes(w, d0, holes, "terse"))
        return opener + sep.join(out)
    if len(decks) > 1:
        return opener + _stack(w, decks, gaps, end) + (" " + legs.sentence() if legs else "")
    more = ([legs] if legs else [])
    roll = w.rng.random()
    if blocks0 and roll < 0.45:                                          # from its first block
        order = blocks0[:]
        w.rng.shuffle(order)
        out = order[0].lead() + end
        rest = [b.sentence() for b in order[1:]]
        if rest and v.chance(0.4):
            out += " " + v.pick(["Also, ", "In addition, ", "Next to it, "]) + rest[0] + "".join(" " + r for r in rest[1:])
        else:
            out += "".join(" " + r for r in rest)
        out += "".join(" " + b.sentence() for b in more)
        if holes:
            out += f" {v.the(d0.named)} has {_holes(w, d0, holes, 'with')}."
    elif len(blocks0) + len(more) <= 2 and blocks0 + more and roll < 0.75:   # one sentence: a plate with …
        said = [b.clause() for b in blocks0] + [b.clause() for b in more] + ([_holes(w, d0, holes, "with")] if holes else [])
        said.sort(key=lambda t: ". " in t)                       # what has a sentence of its own after it comes last
        if any(". " in t for t in said[:-1]):
            raise Retry("two with a sentence of their own")
        head = v.first(d0.named, None, flat)
        if len(said) > 1:
            body = said[0] + v.pick([", and ", ", plus ", " and also "]) + (", and ".join(said[1:]))
        else:
            body = said[0]
        out = f"{head} with {body}{end}"
    else:
        out = v.first(d0.named, None, flat) + (end if not holes else "")
        if holes:
            out += f" with {_holes(w, d0, holes, 'with')}{end}"
        out += "".join(" " + b.sentence() for b in blocks0 + more)
    return opener + out


def _true(w: Work) -> set[str]:
    """Which of the conditions of words.CLOSERS this machine meets, by its shorthand."""
    has = "\n".join(w.parts)
    taken = any(ln.startswith("from ") for ln in w.parts)           # an example brings parts of its own
    motor, gear, turns = "@nema17" in has or "@stepper" in has, " gear " in has, any(x["fact"] == "on_shaft" for x in w.facts)
    out = {"", "open"}
    if taken:
        return out
    if not any(f" {m} " in has for m in METALS):
        out.add("printable")
    if len(w.ids) <= 8:
        out.add("simple")
    if not w.duty:
        out.add("no duty")
    if not motor:
        out |= {"no motor"} | ({"turned by hand"} if "bearing" in has and turns else set())
    if not gear:
        out |= {"no gears"} | ({"direct"} if motor and turns else set())
    return out


def _close(w: Work, text: str) -> str:
    """What stands round the request: what it is for, the material of everything printed, the screws, thanks."""
    v = w.v
    more = []
    if w.printed:
        mat = v.mark(v.pick(W.MATERIAL_WORDS[w.base]), kind="material", parts=w.printed, value=w.base)
        ways = [f"All printed parts in {mat}.", f"The printed parts are {mat}.", f"Everything that is printed is {mat}."]
        if "printable" in _true(w):
            ways += [f"Print everything in {mat}.", f"All made parts in {mat}."]
        more.append(v.pick(ways) if not v.terse else f"all printed parts {mat}")
    has = "\n".join(w.joints)
    if "bolt " in has and not any(ln.startswith("from ") for ln in w.parts) and not any(c["kind"] == "screw" for c in v.claims) and v.chance(0.1):
        m3 = v.mark("M3", kind="all_screws", value="M3")
        more.append(v.pick([f"Use {m3} screws everywhere.", f"{m3} screws throughout.", f"All screws {m3}."]) if not v.terse else f"all screws {m3}")
    for x in more:
        text = text.rstrip() + (" " if text.rstrip().endswith((".", "?")) else ". " if not v.terse else ", ") + x
    if v.terse:
        return text
    if v.chance(0.1) and not text.lower().startswith(("hey", "hi", "hello", "ok ")):
        text = v.pick(W.CONTEXTS) + text
    if v.chance(0.5):
        true = _true(w)
        text += v.pick([t for t, when in W.CLOSERS if when in true])
    return text


def _two(w: Work, decks: list[Deck]) -> str:
    v = w.v
    a = decks[0].named
    both = Named([d.id for d in decks], "plate", "plate", dict(a.sizes))
    text = v.first(both, None, ("length", "width", "thickness"))
    for d in decks:
        d.named.met = True
    return text


def _on(w: Work, d: Deck, b: Any, how: str) -> str:
    """A block told with the plate it is on, where there is more than one plate."""
    v = w.v
    if how == "terse":
        t = b.terse()
        the = v.the(d.named)
        return t if W.bare(the) in W.bare(t) else f"on {the}: {t}"
    return b.sentence()


def _stack(w: Work, decks: list[Deck], gaps: list[Posts], end: str) -> str:
    v = w.v
    flat = ("length", "width", "thickness")
    a, b = decks[0], decks[1]
    same = (len(decks) == 2 and b.same_as and not a.mat and not b.mat
            and a.said.get("thickness") == b.said.get("thickness") and a.thick == b.thick)
    if same and (v.chance(0.75) or not a.blocks):
        names = [v.the(a.named), v.the(b.named)]
        out = f"{_two(w, decks)} {gaps[0].apart()}{end}"
        for d in decks:                                                  # called by place from here on
            d.named.noun = v.pick(W.NOUNS[d.kind])
        assert names
    else:
        out = v.first(a.named, None, flat)
        for k, (d, g) in enumerate(zip(decks[1:], gaps)):
            out += (f" {v.pick(['with', 'and'])} " if k == 0 else ", and ") + v.first(d.named, None, flat) + " " + g.above()
        out += end
    told = [(d, x) for d in decks for x in d.blocks]
    return out + "".join(" " + x.sentence() for _, x in told)


# ------------------------------------------------------------------------------------------ small machines without a base plate
def lid(w: Work) -> str:
    """A block with a thin cover plate screwed on top."""
    v = w.v
    said = w.stated({"length": (40, 120, 5, 1.6), "width": (30, 80, 5, 1.6), "thickness": (15, 60, 5, 1.2)}, 1)
    size = {"length": 80.0, "width": 50.0, "thickness": 30.0} | said
    if size["width"] > size["length"]:
        raise Retry("wider than long")
    t = w.stated({"thickness": (3, 8, 1, 1.0)})
    screw = w.rng.choice(["M3", "M4"]) if w.said(0.6) else None
    n = w.rng.choice([4, 4, 6, 8, 3, 5]) if w.said(0.8) and size["width"] >= 30 else 4 if size["width"] >= 30 else 2
    if size["length"] < 16 + ((n + 1) // 2 - 1) * 12:
        raise Retry("too many screws for this cover")
    mats = w.material(0.3), w.material(0.3)
    w.part("block", "box", mats[0] or "petg", length=size["length"], width=size["width"], height=size["thickness"])
    w.part("cover", "plate", mats[1] or "petg", length="block.length", width="block.width", thickness=t.get("thickness", 4.0), corner_holes=False)
    w.mates.append("block.top > cover.bottom")
    w.joints.append(f"bolt block.top {screw or 'M3'} thru cover into block{rows(n, 'block.length/2-8', 'block.width/2-8') if n > 2 else ' corners=block.length/2-8,block.width/2-8'}")
    w.fact("screwed", part="cover", to="block")
    w.fact("stands_on", part="cover", on="block")
    w.fact("same_outline", a="cover", b="block")
    block = v.named("block", "block", sizes=said, material=mats[0])
    cover = v.named("cover", "cover", v.pick(["cover plate", "lid", "cover", "plate"]), sizes=t, material=mats[1])
    w.name = "Block with a cover"
    size_ = v.mark(screw, kind="screw", value=screw, parts=["block"], into=["block"]) + " " if screw else ""
    count = v.count(n, kind="screw_count", parts=["block"], into=["block"]) + " " if n not in (2, 4) or w.said(0.8) else ""
    tail = f" with {count}{size_}screws" if count or size_ else ""
    return w.say(
        lambda: f"{v.pick(W.PLAIN_OPENERS)}{v.first(block, None, ('length', 'width', 'thickness'))} with {v.first(cover)} of the same outline screwed on top{tail}.",
        lambda: f"{v.first(cover)} screwed on top of {v.first(block, None, ('length', 'width', 'thickness'))}{tail}, the {cover.noun} the same length and width as the {block.noun}.")


def bare_motor(w: Work) -> str:
    """Only a motor and what it turns."""
    v = w.v
    m = Motor(w, 1, 0.4)
    q = Load(w, None, 200, least=1) if w.rng.random() < 0.7 else carry(w, 160, inner=20)
    m.reaches(ABOVE, [q])
    m.name_parts()
    m.emit()
    q.name_parts()
    q.emit("motor.shaft", "motor", str(ABOVE), flat=m.flat)
    w.name = f"Motor with {W.join(kinds(q))}"
    opener = v.pick(W.OPENERS)
    end = "?" if W.asks(opener) else "."
    only = v.pick(["", "", " No plate, just the motor and the {}.", " Nothing else on it."]).format(q.named.noun) if isinstance(q, Load) else ""
    if q.end:
        return w.say(lambda: f"{opener}{v.first(m.named)} turning {q.first()}{end}{only}", lambda: f"{opener}{v.first(m.named)} that swings {q.first()}{end}{only}")
    return w.say(lambda: f"{opener}{v.first(m.named)} with {q.first()} on its shaft{end}{only}", lambda: f"{opener}{q.first()} on the shaft of {v.first(m.named)}{end}{only}",
                 lambda: f"{opener}{v.first(m.named)} turning {q.first()}{end}{only}")


def two_joints(w: Work) -> str:
    """An arm that a motor under the plate turns, and at its far end a second motor that turns a second arm (or a disc)."""
    v = w.v
    d = Deck(w, "plate", "plate", {}, w.material(0.25))
    one, two = Motor(w, 1), Motor(w, 1)
    if w.said(1.2):
        d.said = {"length": w.size(70, 120), "width": w.size(60, 100)}
        if d.said["length"] < d.said["width"]:
            raise Retry("wider than long")
    d.length, d.width, d.same_as = d.said.get("length", 100.0), d.said.get("width", 80.0), None
    d.thick, d.blocks = 6.0, ["motor"]
    least = math.hypot(d.length, d.width) / 2 + FLANGE * 0.75 + 5 + 46          # the second motor hangs beside the plate at every angle
    size = {"length": w.size(least, least + 80)} if w.said(1.3) else {}
    if w.said(0.5):
        size["thickness"] = w.size(6, 10, 1)
    long, thick = size.get("length", up(least)), size.get("thickness", 8.0)
    if not least <= long <= 300:
        raise Retry("the arm is too short or too long")
    second = Load(w, ("arm", "arm", "disc"), longest=120, end_ok=True)
    second.hole = None
    mat = w.material(0.25)
    _plate_line(w, d)
    one.name_parts()
    one.emit()
    w.part("arm", "box", mat or "petg", length=long, width=46, height=thick)
    w.ids.add("elbow")
    two.id = "elbow_motor"
    two.named = v.named("elbow_motor", "motor", "second " + v.pick(["motor", "NEMA 17", "stepper"] if two.item == "nema17" else ["StepperOnline NEMA 17"]))
    if "NEMA 17" in two.named.noun:
        two.named.hardware = two.item
    if two.said:
        two.said, two.body = {}, 40.0
    two.emit()
    word = v.pick(["second arm", "forearm", "lever"])              # its id is the request's own word: there are two arms to tell apart
    second.name_parts(stem=word.replace(" ", "_") if second.kind == "arm" else "disc")
    if second.kind == "arm":
        second.named.noun = word
    w.mates += ["plate.bottom > motor.face", f"motor.shaft > arm.bottom +plate.thickness+{ABOVE} dx=arm.length/2-23", "arm.bottom > elbow_motor.face dx=arm.length/2-23"]
    w.joints += ["pass motor.pilot thru plate c=0.3", "bolt motor.mount_* thru plate", "pass motor.shaft thru arm c=0.1", "pass elbow_motor.pilot thru arm c=0.3",
                 "bolt elbow_motor.mount_* thru arm"]
    second.emit("elbow_motor.shaft", "elbow_motor", f"arm.thickness+{ABOVE}".replace("thickness", "height"), flat=two.flat)
    w.fact("motor_on_plate", motor="motor", plate="plate", side="below")
    w.fact("motor_on_plate", motor="elbow_motor", plate="arm", side="below")
    w.fact("on_shaft", part="arm", shaft="motor", where="end")
    w.fact("clear", a="elbow_motor", b="plate", turns="motor")
    w.name = "Arm with two joints"
    arm = v.named("arm", "arm", v.pick(["arm", "arm", "bar", "flat arm"]), sizes=size, material=mat)
    opener = v.pick(W.OPENERS) if not v.terse else ""
    end = "?" if W.asks(opener) else "."
    other = v.pick([f"at the other end of {v.the(arm)}", "at its far end", "under its far end"])
    turns = v.pick(["turns", "swings", "moves"])
    if v.chance(0.5):
        text = f"{v.first(one.named)} under {d.ref()}, shaft up, turning {v.first(arm, 'length', ('length', 'thickness')[:1])}{end} {other[0].upper() + other[1:]}"
        return opener + text + f" a {_no_article(v, two.named)} {turns} {second.first()}."
    text = f"{v.first(arm, 'length')} turned at one end by {v.first(one.named)} under {d.ref()}, and {other} a {_no_article(v, two.named)} that {turns} {second.first()}{end}"
    return opener + text


def upright(w: Work) -> str:
    """A plate that stands on edge at the end of a base plate, held by two angle brackets; mostly with a motor through it."""
    v, r = w.v, w.rng
    tall = w.stated({"length": (105, 160, 5, 1.2), "width": (60, 110, 5, 1.2), "thickness": (5, 8, 1, 0.5)})
    size = {"length": 120.0, "width": 80.0, "thickness": 6.0} | tall
    d = Deck(w, "base", "base", {}, w.material(0.25))
    if w.said(1.2):
        d.said = {"length": w.size(120, 200), "width": w.size(size["length"], size["length"] + 50)}
    d.length, d.width, d.same_as, d.thick, d.blocks = d.said.get("length", 140.0), d.said.get("width", up(size["length"])), None, 6.0, []
    if d.length < d.width and "length" in d.said:
        raise Retry("wider than long")
    motor = Motor(w, 1) if r.random() < 0.8 else None
    load = carry(w, min(2 * d.length, 160), inner=20) if motor and r.random() < 0.8 else None
    screw = r.choice(["M3", "M4"]) if w.said(0.4) else None
    mat = w.material(0.25)
    w.part("base", "plate", d.mat or "petg", length=d.length, width=d.width, thickness=d.thick, corner_holes=False)
    d.named.sizes = dict(d.said)
    w.part("wall", "plate", mat or "petg", length=size["length"], width=size["width"], thickness=size["thickness"], corner_holes=False)
    w.part("angle_*2", "bracket", "petg", base_length=40, upright_height=40, width=24, thickness=4, hole_diameter=HOLE[screw or "M3"], upright_holes=0)
    wall = v.named("wall", "upright", sizes=tall, material=mat)
    angle = v.named(["angle_1", "angle_2"], "angle")
    y = "wall.length/2-angle_1.width/2"
    w.mates += [f"base.top > angle_*.base_bottom at=angle_1.base_length/2+wall.thickness-base.length/2,{y};angle_1.base_length/2+wall.thickness-base.length/2,-({y})",
                f"angle_1.upright_outer > wall.bottom dx=-({y}) dy=(angle_1.upright_height+angle_1.thickness-wall.width)/2"]
    s = screw or "M3"
    w.joints += [f"bolt angle_*.base_hole_* {s} thru angle_* into base", f"bolt angle_*.upright_outer {s} thru angle_* into wall reverse at=0,10;0,-10"]
    if motor:
        motor.reaches(size["thickness"] + (ABOVE if load else 0), [load] if load else [])
        motor.name_parts()
        motor.emit()
        w.mates.append("wall.bottom > motor.face")
        w.joints += ["pass motor.pilot thru wall c=0.3", "bolt motor.mount_* thru wall"]
        w.fact("motor_on_plate", motor="motor", plate="wall", side="below")
    if load:
        load.name_parts()
        load.emit("motor.shaft", "motor", f"wall.thickness+{ABOVE}", flat=motor.flat)
    w.fact("on_edge", plate="wall", base="base")
    for a in angle.ids:
        w.fact("screwed", part=a, to="base")
        w.fact("screwed", part=a, to="wall")
    w.name = "Upright plate on a base" + (" with a motor" if motor else "")
    opener = v.pick(W.OPENERS) if not v.terse else ""
    end = "?" if W.asks(opener) else "."
    flat = ("length", "width", "thickness")
    by = f"{v.first(angle)}" + (f" and {v.mark(screw, kind='screw', value=screw, parts=angle.ids, into=['base', 'wall'])} screws" if screw else "")
    if v.chance(0.5):
        text = f"{v.first(wall, None, flat)} {v.pick(['standing on edge on', 'standing upright at the end of', 'fixed on edge to'])} {d.ref()}, held by {by}{end}"
    else:
        text = f"{v.first(d.named, None, flat)} with {v.first(wall, None, flat)} {v.pick(['standing at one end', 'standing on edge at one end'])}, held by {by}{end}"
    if motor:
        text += f" {v.first(motor.named)} {v.pick(['is mounted on', 'is bolted to', 'sits on'])} {v.the(wall)}, its shaft going through it"
        if load:
            text += v.pick([" and turning ", ", and turns ", ", driving "]) + load.first()
        text += "."
    return opener + text


LOOSE: list[tuple[str, str, str, list[str]]] = [                # block, what it must carry ("" = nothing), an example's name instead of a block, ways to ask
    ("through", "disc", "", ["a turntable", "a small turntable turned by a motor", "something that spins a disc", "a motorised turntable", "a rotating platform driven by a stepper",
                             "a plate with a motor that turns a disc", "a thing that slowly rotates a round plate", "a rotating display stand"]),
    ("through", "arm", "", ["a motor that swings an arm", "something that swings an arm", "a motorised arm on a plate", "a plate with a motor that turns a lever"]),
    ("through", "wheel", "", ["a motor under a plate with a wheel on top", "a wheel that a motor under a plate turns"]),
    ("mount", "wheel", "", ["a motor that drives a wheel, on a bracket", "a wheel driven by a motor on an L-bracket and a base plate", "a bracket with a motor and a wheel on a base"]),
    ("mount", "", "", ["a bracket that holds a stepper motor on a base plate", "a motor mount on a plate", "something to hold a NEMA 17 level on a plate"]),
    ("spindle", "disc", "", ["a turntable that spins freely on a ball bearing, no motor", "a lazy susan on a ball bearing", "a free-spinning disc on a shaft in a bearing"]),
    ("axle", "wheel", "", ["a wheel on an axle that runs in ball bearings", "an axle with a wheel, in bearings, on a plate"]),
    ("gears", "", "", ["a motor that turns a shaft through a pair of gears, on one plate", "a plate with a motor, a pinion and a bigger gear"]),
    ("", "", "robot_base", ["a small robot base", "a robot chassis", "a little rover that can drive around", "the base of a mobile robot", "a robot on wheels", "a driving robot platform"]),
    ("", "", "gear_reduction", ["a gearbox for a stepper motor", "a gear reduction", "a small gearbox", "a spur gear reducer", "something that makes a stepper turn slower but stronger"]),
    ("", "", "gripper", ["a gripper", "a small robot gripper", "a gripper for a robot arm", "something that can grab small things", "a claw that opens and closes with a motor"]),
    ("", "", "motor_stand", ["a motor stand with a wheel", "a small motor stand with a wheel on the motor"])]


def loose(w: Work) -> str:
    """A request with no numbers at all, answered by the plain choice for each of them."""
    v, r = w.v, w.rng
    block, load, example, ways = r.choice(LOOSE)
    w.detail, w.base, w.free, v.terse = 0.0, None, 0.0, False
    if example:
        w.parts = [f"from {example}"]
    else:
        machine(w, 1, [[block]])
        b = w.blocks[0]
        carried = getattr(b, "loads", None) or ([b.load] if getattr(b, "load", None) else [])
        motor = getattr(b, "motor", None)
        if any(k in ("two", "row") for k in (q.kind for q in carried)) or [q.kind for q in carried] != ([load] if load else []) or getattr(b, "n", 1) != 1 or any(q.end for q in carried):
            raise Retry("another machine than this one")
        if motor and motor.flat and block != "gears" or getattr(b, "where", None) in ("ends", "two") or getattr(b, "below", True) is False:
            raise Retry("another machine than this one")
        v.claims = []
        for p in v.parts:
            p.met = True
    text = r.choice(ways)
    text = text.replace("a pair of", v.mark("a pair of", kind="count", value=2, parts=[b.pinion.ids[0], b.gear.ids[0]]) if not example and block == "gears" else "a pair of")
    text = text.replace("NEMA 17", v.mark("NEMA 17", kind="frame", value="NEMA 17", parts=["motor"]))
    opener = v.pick(W.OPENERS)
    if opener and r.random() < 0.2:
        opener = ""
    return opener + text + ("?" if W.asks(opener) else v.pick([".", ".", ".", " pls.", ", please."]))


def _no_article(v: Voice, p: Named) -> str:
    p.met = True
    return v.noun(p, False)


# ------------------------------------------------------------------------------------------ changes to the four examples
def _mix(w: Work, offers: dict[str, Callable[[], Any]], least: int = 1) -> dict[str, Any]:
    """Some of the changes on offer, at least `least`."""
    keys = [k for k in offers if w.said(1.0)]
    while len(keys) < least:
        keys.append(w.rng.choice([k for k in offers if k not in keys]))
    return {k: offers[k]() for k in offers if k in keys}


def _with(v: Voice, bits: list[str]) -> str:
    return (" with " + W.join(bits)) if bits else ""


def _nema(v: Voice, parts: list[str]) -> str:
    """The examples' motor: named, or only by its size (which it is, too)."""
    if v.chance(0.55):
        return v.mark("StepperOnline NEMA 17", kind="hardware", parts=parts, value="stepperonline_17hs19_2004s1")
    return v.mark("NEMA 17", kind="frame", parts=parts, value="NEMA 17")


def robot(w: Work) -> str:
    """The two-wheel base with other sizes, loads, and perhaps a second deck."""
    v, r = w.v, w.rng
    c = _mix(w, {"deck": lambda: (w.size(150, 260, 10), w.size(120, 180, 10)), "thick": lambda: w.size(5, 10, 1), "wheel": lambda: w.size(80, 130),
                 "wide": lambda: w.size(10, 25, 1), "payload": lambda: r.choice([0.2, 0.25, 0.3, 0.5, 0.75, 0.8, 1.2, 1.5, 2, 2.5]), "slope": lambda: r.choice([3, 4, 6, 7, 8, 10, 12]),
                 "speed": lambda: r.choice([0.1, 0.15, 0.2, 0.25, 0.35, 0.4, 0.5])})
    if "deck" in c and c["deck"][0] < c["deck"][1]:
        raise Retry("wider than long")
    if c.get("wheel", 90) / 2 - 30.2 - c.get("thick", 6) < 5:       # the skids under the deck need some height for their screws
        raise Retry("the wheels are too small for this deck")
    lines = ["from robot_base"]
    size = []
    if "deck" in c:
        size += [f"length={f(c['deck'][0])}", f"width={f(c['deck'][1])}"]
    if "thick" in c:
        size.append(f"thickness={f(c['thick'])}")
    top = None
    w.ids |= {"deck", "skid_front", "skid_rear", "bracket_l", "bracket_r", "motor_l", "motor_r", "wheel_l", "wheel_r"}
    if r.random() < 0.35:
        top = {"gap": w.size(60, 120)}
        up_deck = Deck(w, "top_deck", "upper", {}, None)
        up_deck.named.noun = v.pick(["upper deck", "top deck", "second deck"])
        up_deck.length, up_deck.width, up_deck.same_as, up_deck.thick = *c.get("deck", (170.0, 120.0)), None, 4.0
        if r.random() < 0.7:
            up_deck.thick = 5.0
            _draw(w, up_deck, [r.choice(["screwed", "screwed", "spindle", "through", "axle", "mount"])], True)
            need = _room(up_deck, True, False)
            if need[0] > up_deck.length or need[1] > up_deck.width or up_deck.blocks[0].under + (62 if up_deck.blocks[0].under > 10 else 12) > top["gap"]:     # its own motors stand 57 mm high
                raise Retry("no room on the upper deck")
            if isinstance(up_deck.blocks[0], Spindle):
                up_deck.thick, up_deck.seat = "SEAT", up_deck.blocks[0]
    if size:
        lines.append("deck: " + " ".join(size))
    wheel = ([f"diameter={f(c['wheel'])}"] if "wheel" in c else []) + ([f"width={f(c['wide'])}"] if "wide" in c else [])
    if wheel:
        lines.append("wheel_l: " + " ".join(wheel))
    if c.get("wide", 0) > 15:                                      # a wider wheel would reach the bracket's screws: it goes further out
        for q in "lr":
            lines += [f"drop motor_{q}.shaft = wheel_{q}.bore", f"motor_{q}.shaft = wheel_{q}.bore +bracket_{q}.thickness+5+wheel_{q}.width/2"]
    if top:
        up_deck.at = len(lines)
        lines += [f"top_deck: plate petg length=deck.length width=deck.width thickness={up_deck.thick if up_deck.thick == 'SEAT' else f(up_deck.thick)} corner_holes=no", f"post_*4: cylinder petg diameter=10 height={f(top['gap'])}",
                  "deck.top > post_*.bottom corners=deck.length/2-8,deck.width/2-8", "deck.top > top_deck.bottom +post_1.height",
                  "bolt post_*.bottom M3 thru deck into post_*", "bolt post_*.top M3 thru top_deck into post_*"]
        w.fact("over", upper="top_deck", lower="deck")
    duty = {k: c[q] for k, q in (("payload_kg", "payload"), ("slope_deg", "slope"), ("speed_m_s", "speed")) if q in c}
    if duty:
        lines.append("duty " + " ".join(f"{k}={f(x)}" for k, x in duty.items()))
    w.parts = lines
    if top and up_deck.blocks:
        w.ids |= {"top_deck", "post_1", "post_2", "post_3", "post_4"}
        up_deck.named.met = True
        _place(w, up_deck)
    for m in ("motor_l", "motor_r"):
        w.fact("kind", part=m, is_="stepperonline_17hs19_2004s1")
    w.fact("wheels_on_ground", wheels=["wheel_l", "wheel_r"])
    deck = v.named("deck", "base", v.pick(["deck", "base plate", "plate"]), sizes=({"length": c["deck"][0], "width": c["deck"][1]} if "deck" in c else {}) | ({"thickness": c["thick"]} if "thick" in c else {}))
    wheels = v.named(["wheel_l", "wheel_r"], "wheel", "wheel", sizes=({"diameter": c["wheel"]} if "wheel" in c else {}) | ({"width": c["wide"]} if "wide" in c else {}), counted=v.chance(0.4))
    two = v.count(2, kind="count", parts=["wheel_l", "wheel_r"])
    base = v.pick([f"{two}-wheeled robot base", f"{two}-wheel robot base", "robot base", "small robot chassis", "mobile robot base", "robot platform on wheels", f"{two}-wheel drive robot chassis",
                   "rover base"])
    if "a pair of" in W.bare(base):
        base = "wheeled robot base"
    bits = []
    if deck.sizes:
        bits.append(v.first(deck, None, ("length", "width", "thickness")))
    if wheels.sizes:
        bits.append(v.first(wheels, "diameter"))
    if v.chance(0.35):
        n = v.count(2, kind="count", parts=["motor_l", "motor_r"])
        hw = _nema(v, ["motor_l", "motor_r"])
        bits.append(f"{n} {hw} motors")
    if top:
        gap = v.length(top["gap"], kind="gap", parts=["deck", "top_deck"])
        bits.append(v.pick([f"{W.article(up_deck.named.noun)} {gap} above the first on {v.count(4, False, kind='count', parts=ids('post', 4))} spacers", f"{W.article(up_deck.named.noun)} {gap} above it"]))
    does = []
    if "payload" in c:
        x = c["payload"]
        t = v.mark(f"{f(x * 1000)} g" if x < 1 and v.chance(0.6) else f"{f(x)} kg" if v.chance(0.8) else f"{f(x)}kg", kind="duty", key="payload_kg", value=x)
        does.append(v.pick([f"carries {t}", f"can carry {t}", f"takes a {t} payload" if f(x * 1000)[0] != "8" and f(x)[0] != "8" else f"carries {t}"]))
    if "slope" in c:
        t = v.mark(f"{c['slope']}{v.pick([' degree', '°', ' deg'])}", kind="duty", key="slope_deg", value=c["slope"])
        does.append(v.pick([f"climbs {W.article(t)} slope", f"drives up {W.article(t)} ramp", f"can climb {W.article(t)} incline"]))
    if "speed" in c:
        t = v.mark(f"{f(c['speed'])} m/s", kind="duty", key="speed_m_s", value=c["speed"])
        does.append(v.pick([f"drives at {t}", f"moves at {t}", f"runs at {t}"]))
    opener = v.pick(W.OPENERS)
    end = "?" if W.asks(opener) else "."
    w.name = ""
    text = W.article(base) + _with(v, bits)
    if does:
        how = v.pick([" that ", ", it ", f"{end} It "]) if bits else " that "
        text += how + W.join(does)
        end = "." if " It " in how else end                           # "Can you make a robot base? It carries 1 kg."
    if top and up_deck.blocks:
        return opener + text + end + " " + up_deck.blocks[0].sentence()
    return opener + text + end


def reduction(w: Work) -> str:
    """The boxed gear reduction with another ratio, module, face or load."""
    v, r = w.v, w.rng
    c = _mix(w, {"ratio": lambda: r.choice([1.5, 2, 2, 3, 3, 3.5, 4, 4, 5]), "module": lambda: r.choice([1, 1.25, 2]), "face": lambda: r.choice([8, 12, 14]),
                 "torque": lambda: r.choice([20, 30, 40, 60, 75, 80, 90, 100, 120, 150])})
    z1 = 18
    say_teeth = "ratio" in c and w.said(0.5)
    if say_teeth:
        z1 = r.choice([18, 20, 22, 24])
    if "ratio" in c and z1 * c["ratio"] % 1:
        z1 = 18
    z2 = int(z1 * c.get("ratio", 2.5))
    lines = ["from gear_reduction"]
    pin = ([f"teeth={z1}"] if z1 != 18 else []) + ([f"module={f(c['module'])}"] if "module" in c else []) + ([f"face_width={f(c['face'])}"] if "face" in c else [])
    if pin:
        lines.append("pinion: " + " ".join(pin))
    if "ratio" in c and z2 != 45:
        lines.append(f"gear: teeth={z2}")
    if "ratio" in c or "module" in c:
        lines.append("back: length=pinion.module*(pinion.teeth+gear.teeth+2)+30 width=max(84,gear.module*(gear.teeth+2)+6)")
    if "torque" in c:
        lines.append(f"duty load_torque_ncm={f(c['torque'])}")
    w.parts = lines
    w.fact("mesh", a="pinion", b="gear")
    w.fact("on_shaft", part="pinion", shaft="motor", where="centre")
    w.fact("on_shaft", part="gear", shaft="shaft", where="centre")
    w.fact("kind", part="motor", is_="stepperonline_17hs19_2004s1")
    ratio = ""
    if "ratio" in c:
        ratio = v.mark(v.pick([f"{f(c['ratio'])}:1", f"{f(c['ratio'])} : 1", f"{f(c['ratio'])} to 1", f"{f(c['ratio'])}:1"]), kind="ratio", parts=["pinion", "gear"], value=c["ratio"]) + " "
    what = v.pick(["gear reduction", "spur gear reduction", "gearbox", "simple gearbox", "reduction gearbox", "gear reducer"])
    motor = _nema(v, ["motor"])
    bits, does = [], []
    if "module" in c:
        bits.append(v.pick(["module ", "mod "]) + v.mark(f(c["module"]), kind="module", parts=["pinion", "gear"], value=c["module"]) + " gears")
    if say_teeth:
        bits.append(f"{W.article(v.mark(str(z1), kind='teeth', parts=['pinion'], value=z1))} tooth pinion" + (f" and {W.article(v.mark(str(z2), kind='teeth', parts=['gear'], value=z2))} tooth gear" if v.chance(0.5) else ""))
    if "face" in c:
        bits.append(f"a pinion {v.length(c['face'], kind='size', parts=['pinion'], dim='face_width')} wide")
    if "torque" in c:
        t = c["torque"]
        does.append(v.mark(v.pick([f"{f(t)} N·cm", f"{f(t)} Ncm", f"{f(t / 100)} Nm", f"{f(t / 100)} N·m"]), kind="duty", key="load_torque_ncm", value=t))
    opener = v.pick(W.OPENERS)
    end = "?" if W.asks(opener) else "."
    text = W.article(ratio + what) + v.pick([f" for {W.article(motor)} motor", f" driven by {W.article(motor)}", f" on {W.article(motor)} stepper"]) + _with(v, bits)
    if does:
        text += v.pick([f", delivering {does[0]} at the output shaft", f" that delivers {does[0]} at the output", f", {does[0]} at the output shaft", f" that has to turn a load of {does[0]}"])
    elif v.chance(0.3):
        text += v.pick([", output shaft in ball bearings", ", the output shaft running in two ball bearings"]).replace("two", v.count(2, True, kind="count", parts=["bearing_back", "bearing_front"]))
    return opener + text + end


def grip(w: Work) -> str:
    """The two-finger gripper with other fingers, gears or object."""
    v, r = w.v, w.rng
    c = _mix(w, {"finger": lambda: w.size(70, 120), "object": lambda: w.size(20, 45), "mass": lambda: r.choice([0.05, 0.08, 0.1, 0.12, 0.15, 0.2, 0.25]), "open": lambda: r.choice([20, 25, 35, 40])})
    lines = ["from gripper"]
    if "finger" in c:
        lines.append(f"finger_a: length={f(c['finger'])}")
    duty = {k: c[q] for k, q in (("open_deg", "open"), ("object_width", "object"), ("payload_kg", "mass")) if q in c}
    if duty:
        lines.append("duty " + " ".join(f"{k}={f(x)}" for k, x in duty.items()))
    w.parts = lines
    w.fact("kind", part="motor", is_="stepperonline_17hs19_2004s1")
    w.fact("mesh", a="gear_a", b="gear_b")
    two = v.count(2, kind="count", parts=["finger_a", "finger_b"])
    what = v.pick([f"{two}-finger gripper", f"{two} finger gripper", "gripper", "parallel gear gripper", "robot gripper", "geared gripper"])
    if "a pair" in W.bare(what):
        what = "gripper"
    what = what.replace("parallel gear", "geared")
    bits, does = [], []
    if "finger" in c:
        t = v.length(c["finger"], True, kind="size", parts=["finger_a", "finger_b"], dim="length")
        bits.append(v.pick([f"{t} fingers", f"{t} long fingers", f"fingers {t} long"]))
    if v.chance(0.4):
        bits.append(W.article(_nema(v, ["motor"])) + " motor")
    if "open" in c:
        does.append(f"opens {v.mark(str(c['open']) + v.pick([' degrees', '°', ' deg']), kind='duty', key='open_deg', value=c['open'])}" + v.pick([" per finger", " on each side"]))
    if "object" in c or "mass" in c:
        o = v.length(c["object"], kind="duty", key="object_width") if "object" in c else ""
        g = v.mark(f"{f(c['mass'] * 1000)}{v.pick([' g', 'g', ' grams'])}", kind="duty", key="payload_kg", value=c["mass"]) if "mass" in c else ""
        does.append(v.pick(["holds ", "grips ", "picks up ", "can hold "]) + (f"{W.article(o + ' wide')} object" if o else "an object") + (f" weighing {g}" if g else ""))
    opener = v.pick(W.OPENERS)
    end = "?" if W.asks(opener) else "."
    return opener + W.article(what) + _with(v, bits) + (" that " + W.join(does) if does else "") + end


def stand(w: Work) -> str:
    """The motor stand with other sizes, and perhaps another motor or a disc or an arm in place of the wheel."""
    v, r = w.v, w.rng
    swap = r.choice([None, None, "disc", "arm"])
    c = _mix(w, {"base": lambda: (w.size(80, 160), w.size(60, 120)), "thick": lambda: w.size(4, 10, 1), "body": lambda: r.choice([30, 34, 44, 48, 55, 60]),
                 "wheel": lambda: w.size(40, 75), "wide": lambda: w.size(8, 16, 1), "motor": lambda: "stepperonline_17hs19_2004s1"})
    if "motor" in c and ("body" in c or swap is None):
        c.pop("motor")
    if "base" in c and c["base"][0] < c["base"][1]:
        raise Retry("wider than long")
    if swap:
        c.pop("wheel", None)
        c.pop("wide", None)
    lines = ["from motor_stand"]
    if swap:
        lines.append("drop wheel")
    size = ([f"length={f(c['base'][0])}", f"width={f(c['base'][1])}"] if "base" in c else []) + ([f"thickness={f(c['thick'])}"] if "thick" in c else [])
    if size:
        lines.append("base: " + " ".join(size))
    if "motor" in c:
        lines.append(f"motor: @{c['motor']}")
    if "body" in c:
        lines.append(f"motor: body_length={c['body']}")
        if c["body"] > 44:
            lines.append(f"bracket: base_length={f(up(c['body'] + 8))}")
    wheel = ([f"diameter={f(c['wheel'])}"] if "wheel" in c else []) + ([f"width={f(c['wide'])}"] if "wide" in c else [])
    if wheel:
        lines.append("wheel: " + " ".join(wheel))
    w.parts = lines
    load = None
    if swap:
        load = Load(w, (swap,), longest=55, end_ok=False, least=1)
        load.name_parts()
        load.emit("motor.shaft", "motor", f"bracket.thickness+{ABOVE}")
    elif len(lines) == 1:
        raise Retry("nothing changed")
    w.fact("motor_on_bracket", motor="motor", bracket="bracket", plate="base")
    w.fact("screwed", part="bracket", to="base")
    base = v.named("base", "base", v.pick(["base plate", "base", "plate"]), sizes=({"length": c["base"][0], "width": c["base"][1]} if "base" in c else {}) | ({"thickness": c["thick"]} if "thick" in c else {}))
    hw = "stepperonline_17hs19_2004s1" if "motor" in c else "nema17"
    motor = v.named("motor", "motor", v.pick(["StepperOnline NEMA 17 motor", "StepperOnline NEMA 17"] if "motor" in c else W.MOTOR), hardware=hw)
    if "body" in c:
        motor.extra = f"with a body {v.length(c['body'], kind='size', parts=['motor'], dim='body_length')} long"
    if load:
        on = load.first()
    else:
        wheel_ = v.named("wheel", "wheel", sizes=({"diameter": c["wheel"]} if "wheel" in c else {}) | ({"width": c["wide"]} if "wide" in c else {}))
        on = None
    opener = v.pick(W.OPENERS)
    end = "?" if W.asks(opener) else "."
    text = v.pick(["a motor stand: ", "a motor stand with ", "a small motor stand: ", "a stand for "])
    text += v.first(motor) + v.pick([" on an L-bracket", " on a bracket", " held by an L-bracket"]) + v.pick([" screwed to ", " bolted to ", " on "]) + v.first(base, None, ("length", "width", "thickness"))
    return opener + text + ", " + v.pick(["with {} on the shaft", "turning {}", "and {} on its shaft"]).format(on or v.first(wheel_, "diameter")) + end


# ------------------------------------------------------------------------------------------ what the parts can't make
MISSING: list[tuple[str, list[str]]] = [
    ("pneumatic parts", ["a pneumatic cylinder that pushes a {n} kg load {l}", "an air cylinder with a {l} stroke", "a compressed-air piston for a {n} kg press", "a vacuum suction cup lifter"]),
    ("hydraulic parts", ["a hydraulic jack for {n} kg", "a hydraulic ram with a {l} stroke", "a small hydraulic press"]),
    ("belts or pulleys", ["a belt drive with two pulleys {l} apart", "a GT2 timing belt reduction", "a conveyor belt {l} long", "a NEMA 17 motor turning a shaft through a timing belt", "a V-belt drive"]),
    ("chains or sprockets", ["a chain drive with two sprockets", "a bicycle-style chain and sprocket reduction", "a roller chain drive between two shafts {l} apart"]),
    ("worm gears", ["a worm gear reduction for a NEMA 17", "a {r}:1 worm drive", "a self-locking worm gearbox"]),
    ("bevel gears", ["a right-angle drive with bevel gears", "a bevel gear pair that turns the axis by 90 degrees", "a differential for a small car"]),
    ("planetary gears", ["a planetary gearbox with a {r}:1 ratio", "an epicyclic gear stage", "a planetary reduction on a NEMA 17 motor"]),
    ("rack and pinion gears", ["a rack and pinion that moves a slide {l}", "a gear rack {l} long driven by a NEMA 17", "a rack-and-pinion steering"]),
    ("lead screws or ball screws", ["a lead screw lift with {l} of travel", "a ball screw axis {l} long", "a linear actuator with a T8 lead screw", "a Z axis with a threaded rod and nut that raises {n} kg"]),
    ("linear rails or linear bearings", ["a carriage on linear rails {l} long", "a slide on two MGN12 rails", "a linear guide with LM8UU bearings", "an XY gantry with {l} of travel"]),
    ("springs", ["a spring-loaded plunger", "a suspension with coil springs for a {n} kg robot", "a clamp held shut by a torsion spring", "a shock absorber"]),
    ("servo motors", ["a pan-tilt head with two SG90 servos", "a hobby servo that turns an arm {l} long", "a robot arm with MG996R servos"]),
    ("DC motors", ["a brushed DC motor on a plate with a fan on it", "a brushless motor with a propeller", "a 12 V DC gear motor driving a wheel", "a drone motor mount with the motor"]),
    ("NEMA 23 motors", ["a NEMA 23 motor on a bracket", "a plate with a NEMA 23 stepper under it and a {l} arm on its shaft", "a NEMA 34 motor turning a disc", "two NEMA 23 motors on one plate", "a NEMA 14 motor on a small plate"]),
    ("electronics", ["a circuit board with a Raspberry Pi", "a battery pack for a small robot", "a motor driver board with a fan", "a distance sensor with its wiring"]),
    ("solenoids", ["a solenoid that pulls a pin {l}", "an electromagnetic lock for a door"]),
    ("magnets", ["a magnetic coupling between two shafts", "a holder with neodymium magnets for {n} kg"]),
    ("ropes or cables", ["a winch with a steel rope that lifts {n} kg", "a cable hoist", "a string-driven drawing machine"]),
    ("clutches or brakes", ["a shaft with an electromagnetic brake", "a friction clutch between two shafts", "a disc brake for a wheel"]),
    ("hinges", ["a box with a hinged lid", "a folding bracket with two hinges", "a door on hinges {l} tall"]),
    ("shaft couplings", ["a flexible coupling between a NEMA 17 and an 8 mm shaft", "a universal joint between two shafts"]),
    ("ratchets", ["a ratchet and pawl that turns one way only", "a socket wrench with a ratchet"]),
    ("engines or pumps", ["a one-cylinder petrol engine", "a peristaltic pump driven by a stepper", "a centrifugal water pump", "a gear pump for oil"]),
    ("heaters", ["a hot end for a 3D printer", "a heated bed {l} square"]),
    ("tracks", ["a tracked robot with rubber caterpillar tracks", "a small tank chassis on tracks"]),
    ("joints for legs", ["a walking robot with four legs", "a hexapod", "a humanoid robot hand with five moving fingers"]),
    ("casters that swivel", ["a trolley on four swivel casters for {n} kg"]),
    ("gas struts", ["a hatch held open by two gas struts"]),
    ("propellers", ["a quadcopter frame with four propellers and motors", "a wind turbine with three blades and a generator"]),
    ("seals", ["a waterproof housing with O-ring seals and a {l} shaft", "an oil-filled gearbox with shaft seals"]),
    ("tapered roller bearings", ["a wheel hub with two tapered roller bearings", "a shaft in needle roller bearings"]),
    ("glass or lenses", ["a telescope with two lenses", "a camera slider with a lens and a mirror"])]
MISSING += [
    ("thrust bearings", ["a turntable on an axial thrust bearing", "a heavy turntable for {n} kg on a slewing ring"]),
    ("freewheels", ["a wheel with a one-way bearing", "a bicycle freewheel on an axle"]),
    ("internal gears", ["a ring gear with teeth on the inside and a pinion", "a cycloidal drive", "a harmonic drive with a {r}:1 ratio"]),
    ("sensors", ["a shaft with a rotary encoder", "a plate with an ultrasonic sensor and a limit switch", "a load cell that weighs up to {n} kg"]),
    ("lights or displays", ["an LED lamp on an arm", "a box with a small screen and two buttons"]),
    ("tyres with air", ["a trolley with inflated tyres for {n} kg", "a pneumatic tyre {l} in diameter on an axle"]),
    ("cloth or leather", ["a conveyor with a canvas web", "a chair with a leather seat"]),
    ("fans", ["a desk fan with five blades and its motor", "a 120 mm cooling fan in a frame"]),
    ("nozzles or pipes", ["a garden sprinkler that turns", "a pipe valve with a handle", "a water wheel with a pipe feeding it"]),
    ("handles that fold", ["a folding crank", "a pocket knife with a folding blade"])]
MOTORS_NOT = ["NEMA 8", "NEMA 11", "NEMA 14", "NEMA 23", "NEMA 24", "NEMA 34", "NEMA 42"]
BEARINGS_NOT = ["623", "624", "604", "605", "698", "6003", "6005", "6203", "6205", "6206", "6301", "6304", "6805", "6902", "51105", "30204"]
BORES_NOT = [3, 4, 7, 9, 11, 13, 14, 17, 18, 25, 30, 35, 40]
# one sentence more, and a machine that could be made can't be
SPOILERS: list[tuple[str, list[str]]] = [
    ("belts or pulleys", [" The motor should drive it through a timing belt.", " Use a GT2 belt between the motor and the shaft.", " Add a belt and two pulleys."]),
    ("chains or sprockets", [" It has to be driven by a roller chain.", " Connect them with a chain and two sprockets."]),
    ("springs", [" A spring should pull it back.", " Add a coil spring under the plate.", " It has to be spring-loaded."]),
    ("hinges", [" The plate should fold up on a hinge.", " Put a hinged cover over it."]),
    ("linear rails or linear bearings", [" The whole thing slides on linear rails.", " Mount the plate on two MGN12 rails."]),
    ("lead screws or ball screws", [" A lead screw moves it up and down.", " Its height is set by a motorised lead screw."]),
    ("shaft couplings", [" Join the motor to the shaft with a flexible coupling.", " Use a flexible shaft coupling."]),
    ("servo motors", [" Use a servo instead of the stepper.", " An SG90 servo tilts the plate."]),
    ("worm gears", [" The last stage is a worm gear.", " It needs a worm drive so it can't turn back."]),
    ("bevel gears", [" Bevel gears turn the motion by 90 degrees."]),
    ("pneumatic parts", [" An air cylinder lifts it."]),
    ("clutches or brakes", [" Include an electromagnetic brake on the shaft.", " It needs a slip clutch."]),
    ("sensors", [" An encoder on the shaft has to be part of it.", " Include a limit switch at both ends."]),
    ("electronics", [" Include the motor driver and the battery.", " The electronics have to be part of it.", " Add the electronics and the wiring too."]),
    ("magnets", [" The plate is held by neodymium magnets."]),
    ("casters that swivel", [" It stands on four swivel casters."])]


def _fill(r: random.Random, text: str) -> str:
    text = text.replace("{n}", str(r.choice([1, 2, 3, 5, 8, 10, 15, 20, 25, 40, 50, 100]))).replace("{r}", str(r.choice([5, 10, 20, 30, 40, 50])))
    if "{l}" in text:
        mm = r.choice([40, 50, 60, 80, 100, 120, 150, 200, 250, 300, 400, 500])
        size = r.choice([f"{mm} mm", f"{mm}mm", f"{mm / 10:g} cm", f"{mm} mm"])
        for a in ("an {l}", "a {l}"):
            text = text.replace(a, W.article(size))
        text = text.replace("{l}", size)
    return text


def _size_not(w: Work) -> tuple[str, str]:
    """(what is missing, the request): hardware FORGE knows, in a size it doesn't have."""
    r = w.rng
    roll = r.random()
    if roll < 0.4:
        m = r.choice(MOTORS_NOT)
        load = r.choice(["an {l} arm on its shaft", "a {l} disc on its shaft", "a wheel {l} in diameter", "nothing on its shaft yet"])
        return f"{m} motors", _fill(r, r.choice([f"a {m} motor under a plate with {load}", f"a {m} stepper on an L-bracket, with {load}", f"two {m} motors side by side on one plate",
                                                 f"a plate {{l}} long with a {m} motor on it", f"a {m} motor turning {load}"])).replace("turning nothing on its shaft yet", "on a bracket")
    if roll < 0.75:
        b = r.choice(BEARINGS_NOT)
        return f"{b} bearings", _fill(r, r.choice([f"a shaft in two {b} bearings on two brackets", f"a shaft {{l}} long running in {b} bearings", f"a plate with a {b} bearing pressed into it and a shaft through it",
                                                   f"an axle with a wheel in the middle, held by two {b} ball bearings {{l}} apart"]))
    d = r.choice(BORES_NOT)
    return f"ball bearings for a {d} mm shaft", _fill(r, r.choice([f"a {d} mm shaft in two ball bearings, each in its own bracket", f"a {d} mm shaft standing upright in a ball bearing in a plate",
                                                                   f"two ball bearings with a {d} mm bore {{l}} apart and a shaft through them", f"a wheel on a {d} mm axle in ball bearings"]))


def cannot(w: Work) -> str:
    """A request for something that works by a kind of part FORGE doesn't have; often along with parts it has."""
    v, r = w.v, w.rng
    roll = r.random()
    if roll < 0.28:                                                # a machine that could be made, and one thing more
        what, ways = r.choice(SPOILERS)
        text = FAMILIES[r.choice(["motor_plate", "motor_bracket", "plates", "stack", "shaft_bearings", "spindle", "screwed", "mixed", "upright", "grow", "grow", "grow", "tower"])][1](w)
        text = text.rstrip(".?") + "." + r.choice(ways) if not v.terse else text.rstrip(".") + "," + r.choice(ways).rstrip(".").lower()
        w.mates, w.joints, w.facts, w.duty, w.name, v.claims = [], [], [], "", "", v.claims
        w.parts = [f"cannot FORGE's parts include no {what}"]
        return text
    if roll < 0.5:
        what, text = _size_not(w)
    else:
        what, ways = r.choice(MISSING)
        text = _fill(r, r.choice(ways))
    roll = r.random()
    if roll < 0.25:
        have = r.choice(["on a {a} x {b} mm base plate", "bolted to a {a} by {b} mm plate", "mounted on a {a} mm long plate", "with everything screwed to one plate", "between two plates {c} mm apart",
                         "on a steel plate", "standing on four legs {c} mm high"])
        text += " " + have.format(a=r.choice([100, 120, 150, 180, 200, 240, 300]), b=r.choice([60, 80, 100, 120]), c=r.choice([40, 50, 60, 80]))
    elif roll < 0.4:
        text += r.choice([", made of aluminium", ", 3D printed", " for a school project", " for my workshop"])      # nothing that only a declined request would say
    elif roll < 0.55:
        text = r.choice(["a plate with a NEMA 17 motor and ", "a {a} x {b} mm plate with ", "two 608 bearings, an 8 mm shaft and ", "a bracket, a motor and "]).format(
            a=r.choice([100, 120, 160, 200]), b=r.choice([60, 80, 100])) + text
    v.terse = False
    w.parts = [f"cannot FORGE's parts include no {what}"]
    opener = v.pick(W.OPENERS)
    if v.chance(0.1) and not W.asks(opener) and not opener.lower().startswith(("hey", "hi", "hello", "ok ")):
        opener = v.pick(W.CONTEXTS) + opener
        return opener + text + "."
    return opener + text + ("?" if W.asks(opener) else ".") + (r.choice([" Thanks.", " Keep it simple.", " The rest is up to you."]) if v.chance(0.15) else "")


# ------------------------------------------------------------------------------------------ the families
def _one(*names: str) -> Callable[[Work], str]:
    return lambda w: machine(w, 1, [list(names)], legs=w.rng.random() < 0.15)


def _mixed(w: Work) -> str:
    """Two or three different blocks on one plate."""
    pool = ["through", "mount", "screwed", "axle", "spindle", "gears", "train"]
    k = 2 if w.rng.random() < 0.75 else 3
    names = w.rng.sample(pool, k)
    if len(seats := [n for n in names if n in ("spindle", "gears", "train")]) > 1:       # one kind of bearing to a plate
        names = [n for n in names if n not in seats[1:]]
    return machine(w, 1, [names], legs=w.rng.random() < 0.15)


def _stacked(w: Work) -> str:
    """Plates on spacers, with something on one or both of them."""
    levels = 3 if w.rng.random() < 0.15 else 2
    some = lambda p: [w.rng.choice(["through", "through", "screwed", "mount", "screwed", *more])] if w.rng.random() < p else []     # noqa: E731
    more: list[str] = []
    names = [some(0.6)]
    more = ["axle", "spindle", "gears", "train", "axle"]
    names += [some(0.6 if levels == 2 else 0.4) for _ in range(levels - 1)]
    if levels == 2 and w.rng.random() < 0.2:
        names = [["spindle"], []]
    elif not any(names):
        names[-1] = ["through"]
    return machine(w, levels, names)


# ------------------------------------------------------------------------------------------ machines that grow
@lru_cache
def _example_ids(name: str) -> tuple[str, ...]:
    from ..systems import shorthand

    return tuple(p["id"] for p in shorthand.read(f"from {name}")["parts"])


GROWN, TOWER = 145.0, 9.0                        # how often, beside the weights of the recipes
THINGS = ["through"] * 5 + ["mount"] * 4 + ["axle"] * 4 + ["spindle"] * 3 + ["gears"] * 3 + ["screwed"] * 2 + ["train"]


def _things(w: Work, most: int) -> list[str]:
    """What attaches to one plate: any of the blocks, one kind of bearing seat and one set of brackets at its ends."""
    names: list[str] = []
    for _ in range(w.rng.choices([1, 2, 3][:most], [60, 32, 8][:most])[0]):
        names.append(w.rng.choice([t for t in THINGS if not (t in ("spindle", "gears", "train") and any(n in ("spindle", "gears", "train") for n in names)) and not (t in ("mount", "axle", "through") and t in names)]))
    return names


def grow(w: Work) -> str:
    """A machine grown from a support: any of them, then whatever can attach to it, and on every shaft whatever can sit on one."""
    r = w.rng
    w.free = r.choice([0.5, 0.8, 1.0])
    w.detail = r.choice([0.3, 0.45, 0.6, 0.75, 0.9])
    support = r.choices(["plate", "legs", "stack", "stack on legs", "walls", "three", "upright", "example"], [20, 20, 15, 6, 8, 4, 8, 19])[0]
    if support == "upright":
        return upright(w)
    if support == "example":
        w.base = None                                                # an example's own parts keep their material
        return r.choice([on_reduction, on_reduction, on_stand, robot])(w)
    if support in ("plate", "legs"):
        return machine(w, 1, [_things(w, 3)], legs=support == "legs")
    levels = 3 if support == "three" else 2
    if support == "walls":
        return machine(w, 2, r.choice([[_things(w, 1), []], [[], _things(w, 1)]]), walls=True)
    names = [_things(w, 2) if r.random() < 0.55 else [] for _ in range(levels)]
    if not any(names):
        names[-1] = _things(w, 2)
    if levels == 2 and r.random() < 0.12:
        names = [["spindle"], []]
    if len([n for d in names for n in d if n == "gears"]) > 1:
        raise Retry("one duty to a machine")
    return machine(w, levels, names, legs=support == "stack on legs", walls=False)


def tower(w: Work) -> str:
    """Two to eight plates of one size above each other, with the same number of spacers in each gap; perhaps on legs, perhaps with something on the top one."""
    v, r = w.v, w.rng
    n = r.choice([2, 3, 3, 4, 4, 5, 5, 6, 7, 8])
    w.detail = r.choice([0.3, 0.5, 0.7, 0.9])
    k = r.choice([3, 4] if n > 5 else [3, 4, 5, 5, 6, 8])
    stand = r.random() < 0.3
    if n + (n - 1) * k + (4 if stand else 0) > 37:
        raise Retry("too many parts")
    top = Deck(w, "shelf_0", "shelf", {}, None)
    if r.random() < 0.3 and not v.terse:
        _draw(w, top, [r.choice(["screwed", "mount", "axle"])], True)
    need = _room(top, True, False)
    size = w.stated({"length": (max(60, need[0]), max(220, need[0] + 60), 5, 1.6), "width": (max(45, need[1]), max(150, need[1] + 40), 5, 1.6), "thickness": (3, 8, 1, 1.0)})
    length, width, thick = size.get("length", max(100.0, up(need[0]))), size.get("width", max(80.0, up(need[1]))), size.get("thickness", 5.0)
    if length < width:
        raise Retry("wider than long")
    say_gap, mat = w.said(1.4), w.material(0.3)
    gap = w.size(20, 80) if say_gap else 30.0
    say_dia = w.said(0.9)
    dia = float(r.randint(8, 14)) if say_dia else 10.0
    say_in = w.said(0.6)
    inset = float(r.choice([9, 10, 12, 14, 15])) if say_in else 8.0
    a, b = spots(k, length / 2 - inset, width / 2 - inset), spots(k, length / 2 - inset - 12, width / 2 - inset - 12)
    if min(_apart(a), _apart(b)) < dia + 8 or _apart(a, b) < dia / 2 + 5 or inset < dia / 2 + 1:
        raise Retry("the spacers get in each other's way")
    if top.blocks and max(x.deep for x in top.blocks) > width - 2 * inset - dia - 24:
        raise Retry("no room between the screws")
    noun = v.pick(W.NOUNS["shelf"])
    plates = v.named(ids("shelf", n), "shelf", noun, sizes=dict(size), material=mat)
    w.part(f"shelf_*{n}", "plate", mat or "petg", length=length, width=width, thickness=thick, corner_holes=False)
    posts = []
    word = v.pick(W.NOUNS["post"])
    for g in range(1, n):                                        # the spacers of every second gap stand 12 mm further in, beside the screws of their neighbours
        stem = f"{W.slug(word)}_{'abcdefgh'[g - 1]}" if n > 2 else W.slug(word)
        x = inset if g % 2 else inset + 12
        w.part(f"{stem}_*{k}", "cylinder", "petg", diameter=dia, height=gap)
        place = f" corners={f(length / 2 - x)},{f(width / 2 - x)}" if k == 4 else " at=" + ";".join(f"{f(round(a_, 3))},{f(b_)}" for a_, b_ in spots(k, length / 2 - x, width / 2 - x))
        w.mates += [f"shelf_{g}.top > {stem}_*.bottom{place}", f"shelf_{g}.top > shelf_{g + 1}.bottom +{stem}_1.height"]
        w.joints += [f"bolt {stem}_*.bottom M3 thru shelf_{g} into {stem}_*", f"bolt {stem}_*.top M3 thru shelf_{g + 1} into {stem}_*"]
        posts.append(ids(stem, k))
        w.fact("over", upper=f"shelf_{g + 1}", lower=f"shelf_{g}")
        for pid in posts[-1]:
            w.fact("screwed", part=pid, to=f"shelf_{g}")
            w.fact("screwed", part=pid, to=f"shelf_{g + 1}")
    legs = None
    if stand:
        bottom = Deck(w, "shelf_1", "shelf", {}, None)
        bottom.length, bottom.width = length, width
        bottom.named.noun = "bottom " + noun.rpartition(" ")[2]
        legs = Legs(w, bottom, 0.0, 20.0)
        if _apart(legs.spots, a) < max(legs.dia, dia) / 2 + 5:
            raise Retry("the legs get in the way of the screws")
        legs.emit()
    w.name = f"{W.NUMBERS[n].capitalize()} plates above each other"
    all_posts = Named([i for p in posts for i in p], "post", word, {"diameter": dia} if say_dia and n == 2 else {}, counted=False)
    v.parts.append(all_posts)
    shelves = v.first(plates, None, ("length", "width", "thickness"))
    each = v.count(k, None if n == 2 else True, kind="count_each", groups=posts) + " "
    what = v.first(all_posts)
    far = ""
    if say_in and n == 2:
        far = v.pick([", centred {} from the edges", ", {} from the edges"]).format(v.length(inset, kind="inset", parts=posts[0], over="shelf_1"))
    elif say_in:
        raise Retry("only one gap has this distance")
    if say_dia and n > 2:                                        # the size after the place: "four posts in each gap, 10 mm across" counts a gap's posts, not all
        far = v.pick([", {} across", ", each {} across", " ({} across)", ", with a diameter of {}", *([] if v.unitless else [", {} in diameter"])]).format(v.length(dia, kind="size", parts=all_posts.ids, dim="diameter"))
    distance = v.length(gap, kind="gap_each", pairs=[[f"shelf_{g}", f"shelf_{g + 1}"] for g in range(1, n)]) if say_gap else ""
    opener = v.pick(W.OPENERS) if not v.terse else ""
    end = "?" if W.asks(opener) else "."
    between = "between them" if n == 2 else v.pick(["in every gap", "in each gap", "per gap", "to each gap", "in each of the gaps"])
    ways = [f"{shelves} above each other{', ' + distance + ' apart' if distance else ''}, with {each}{what} {between}{far}{end}",
            f"a stack of {shelves}{' with ' + distance + ' between neighbours' if distance else ''}, held by {each}{what} {between}{far}{end}",
            f"a rack with {shelves}{', ' + distance + ' of space between them' if distance else ''}, {each}{what} {between}{far}{end}"]
    text = v.pick(ways)
    if legs:
        text += " " + legs.sentence() if not v.terse else " " + legs.terse() + " under the bottom one."
    if top.blocks:
        top.id, top.length, top.width, top.same_as, top.thick = f"shelf_{n}", length, width, None, thick
        top.named.noun, top.named.met = "top " + noun.rpartition(" ")[2], True
        _place(w, top)
        for b in top.blocks:
            text += " " + b.sentence()
        w.blocks = top.blocks
    v.parts = [q for q in v.parts if q.ids != ["shelf_0"] and not (q.ids == ["shelf_1"] or q.ids == [f"shelf_{n}"])]
    return opener + text


# ------------------------------------------------------------------------------------------ the examples with something added
def _under(w: Work, plate: str, length: float, width: float, hangs: float, in_x: float = 8.0) -> Legs:
    """Legs under a plate of an example. `hangs` is what is below it."""
    d = Deck(w, plate, "plate", {}, None)
    w.v.parts.pop()
    d.length, d.width = length, width
    return Legs(w, d, hangs, in_x, in_y=8.0)


def on_reduction(w: Work) -> str:
    """The boxed gear reduction with something on its output shaft, legs under it, or a plate it stands over."""
    v, r = w.v, w.rng
    ratio = r.choice([2, 2.5, 3, 3, 3.5, 4, 5]) if w.said(0.7) else None
    z1 = r.choice([18, 20, 22, 24]) if ratio and w.said(0.5) else 18
    if ratio and z1 * ratio % 1:
        raise Retry("no such gear")
    z2 = int(z1 * (ratio or 2.5))
    load = carry(w, 110, end_ok=True, inner=14, widest=14) if r.random() < 0.8 else None
    if load:
        if load.depth > 40:
            raise Retry("too long for the shaft")
    legs = r.random() < 0.5 or load is None
    lines = ["from gear_reduction"]
    length, width = 120.0, 84.0
    if ratio:
        if z1 != 18:
            lines.append(f"pinion: teeth={z1}")
        if z2 != 45:
            lines.append(f"gear: teeth={z2}")
        if len(lines) > 1:                                            # 2.5:1 with 18 teeth is what the example has
            lines.append("back: length=pinion.module*(pinion.teeth+gear.teeth+2)+30 width=max(84,gear.module*(gear.teeth+2)+6)")
            length, width = 1.5 * (z1 + z2 + 2) + 30, max(84, 1.5 * (z2 + 2) + 6)
    torque = r.choice([20, 30, 40, 45, 60, 75, 80]) if w.said(0.8) else None
    if torque and torque > 25 * (ratio or 2.5):
        raise Retry("more than this motor turns")
    w.parts = lines
    w.ids = set(_example_ids("gear_reduction"))
    if load:
        load.name_parts()
        out = "back.height+spacer_1.height+front.height"
        if load.depth > 9:                                          # the shaft it has sticks out 15 mm: a longer one, no longer the bought one
            w.parts.append(f"shaft: height={out}+{f(math.ceil(load.depth) + ABOVE + 2)}")
        load.emit("shaft.axis", "shaft", out + f"+{ABOVE}", flat="gear.flat_depth")       # the shaft has a flat up to its end
    stand = None
    if legs:
        stand = _under(w, "back", length, width, 48.0, in_x=20.0)
        stand.emit()
        stand.over = "back"
        stand.d.named.noun, stand.d.named.met = "gearbox", True
    if torque:
        w.duty = f"duty load_torque_ncm={f(torque)}"
    w.fact("mesh", a="pinion", b="gear")
    w.fact("kind", part="motor", is_="stepperonline_17hs19_2004s1")
    plate = None
    if stand and r.random() < 0.35:                                  # the legs stand on a plate of their own
        size = w.stated({"length": (up(length, 5), up(length) + 80, 5, 1.6), "width": (up(width, 5), up(width) + 60, 5, 1.6), "thickness": (4, 10, 1, 1.0)})
        low = {"length": up(length), "width": up(width), "thickness": 6.0} | size
        if low["length"] < low["width"]:
            raise Retry("wider than long")
        plate = v.named("plate", "base", v.pick(["base plate", "base plate", "bottom plate", "plate"]), sizes=size)
        w.part("plate", "plate", "petg", **low, corner_holes=False)
        w.mates.append("plate.top > back.bottom +leg_1.height")
        w.joints.append("bolt leg_*.bottom M3 thru plate into leg_*")
        stand.screw = None
        w.joints = [j.replace(" M4 ", " M3 ") if j.startswith("bolt leg_*.top") else j for j in w.joints]
        w.fact("over", upper="back", lower="plate")
        for pid in stand.named.ids:
            w.fact("stands_on", part=pid, on="plate")
            w.fact("screwed", part=pid, to="plate")
    ratio_ = v.mark(v.pick([f"{f(ratio)}:1", f"{f(ratio)} to 1", f"{f(ratio)}:1"]), kind="ratio", parts=["pinion", "gear"], value=ratio) + " " if ratio else ""
    what = v.pick(["gear reduction", "spur gear reduction", "gearbox", "gearbox", "reduction gearbox", "gear reducer"])
    if stand:
        stand.d.named.noun = what
    motor = _nema(v, ["motor"])
    opener = v.pick(W.OPENERS)
    end = "?" if W.asks(opener) else "."
    text = W.article(ratio_ + what) + v.pick([f" for {W.article(motor)} motor", f" driven by {W.article(motor)}", f" on {W.article(motor)} stepper"])
    if z1 != 18:
        text += f", {W.article(v.mark(str(z1), kind='teeth', parts=['pinion'], value=z1))} tooth pinion"
    rest = []
    if load:
        q = load.first()
        if v.chance(0.5):
            text += v.pick([", with {} on its output shaft", " that turns {} on its output shaft", ", its output shaft carrying {}"]).format(q)
        else:
            rest.append(v.pick(["The output shaft carries {}.", "On the output shaft sits {}.", "Put {} on the output shaft.", "The output turns {}."]).format(q))
    if torque:
        t = v.mark(v.pick([f"{f(torque)} N·cm", f"{f(torque)} Ncm", f"{f(torque / 100)} Nm"]), kind="duty", key="load_torque_ncm", value=torque)
        rest.append(v.pick([f"The load on the output is {t}.", f"It has to deliver {t}.", f"It must turn a load of {t}."]))
    if stand:
        if plate:
            legs_ = v.first(stand.named, "height") + stand._inset()
            on = v.first(plate, None, ("length", "width", "thickness"))
            rest.append(v.pick([f"It stands above {on} on {legs_}.", f"Below it is {on}, and {legs_} between the two.", f"Mount it over {on} on {legs_}."]).replace(
                "the two", "the " + v.mark("two", kind="two", value=2)))
        elif v.chance(0.5):
            rest.append(stand.sentence())
        else:
            rest.append("It stands on " + v.first(stand.named, "height") + stand._screw() + stand._inset() + ".")
    return opener + text + end + "".join(" " + x for x in rest)


def on_stand(w: Work) -> str:
    """The motor stand with anything on its motor, perhaps on legs."""
    v, r = w.v, w.rng
    size = w.stated({"length": (90, 160, 5, 1.0), "width": (70, 120, 5, 1.0), "thickness": (5, 10, 1, 0.8)})
    length, width = size.get("length", 90.0), size.get("width", 70.0)
    if length < width:
        raise Retry("wider than long")
    motor = Motor(w, 1, 0.3)
    if motor.body > 44:
        motor.said.pop("body_length", None)
        motor.body = 40.0 if motor.item == "nema17" else 48.0
    load = carry(w, 55, end_ok=False, inner=20)
    motor.reaches(4.0 + ABOVE, [load])
    lines = ["from motor_stand", "drop wheel"]
    if size:
        lines.append("base: " + " ".join(f"{k}={f(x)}" for k, x in size.items()))
    if motor.item != "nema17":
        lines += [f"motor: @{motor.item}", "bracket: base_length=60"]
    elif motor.said:
        lines.append("motor: " + " ".join(f"{k}={f(x)}" for k, x in motor.said.items()))
    w.parts = lines
    w.ids = {"base", "bracket", "motor", "wheel"}
    said = dict(motor.said)
    w.ids.discard("motor")
    motor.name_parts()
    w.ids.add("motor")
    if load.kind == "wheel" and not motor.flat and not load.mat and motor.shaft == 24:          # the example's own wheel, with other sizes
        lines.remove("drop wheel")
        if load.said:
            lines.append("wheel: " + " ".join(f"{k}={f(x)}" for k, x in load.said.items()))
        if len(lines) == 1:
            raise Retry("nothing changed")
        load.named, load.id = v.named("wheel", "wheel", "wheel", sizes=dict(load.said)), "wheel"
    else:
        w.ids.discard("wheel")                                        # dropped: its name is free again
        load.name_parts()
        load.emit("motor.shaft", "motor", f"bracket.thickness+{ABOVE}", flat=motor.flat)
    base = v.named("base", "base", v.pick(["base plate", "base", "plate"]), sizes=size)
    stand = None
    if r.random() < 0.6:
        stand = _under(w, "base", length, width, 0.0)
        if width / 2 - stand.in_y < 27:                               # the bracket is there
            raise Retry("the legs' screws are under the bracket")
        stand.emit()
        stand.d.named = base
    assert said == motor.said
    w.fact("motor_on_bracket", motor="motor", bracket="bracket", plate="base")
    w.fact("screwed", part="bracket", to="base")
    opener = v.pick(W.OPENERS)
    end = "?" if W.asks(opener) else "."
    text = v.pick(["a motor stand: ", "a small motor stand: ", "a stand for ", "a motor stand with "])
    text += v.first(motor.named) + v.pick([" on an L-bracket", " on a bracket", " held by an L-bracket"]) + v.pick([" screwed to ", " bolted to ", " on "]) + v.first(base, None, ("length", "width", "thickness"))
    text += ", " + v.pick(["with {} on the shaft", "turning {}", "and {} on its shaft"]).format(load.first()) + end
    return opener + text + (" " + stand.sentence() if stand else "")


FAMILIES: dict[str, tuple[float, Callable[[Work], str]]] = {
    "motor_plate": (13, lambda w: machine(w, 1, [["through"]], legs=w.rng.random() < 0.2)),
    "motor_bracket": (9, _one("mount")),
    "plates": (7, lambda w: machine(w, 3 if w.rng.random() < 0.2 else 2, [[], [], []])),
    "stack": (12, _stacked),
    "shaft_bearings": (9, _one("axle")),
    "spindle": (5, _one("spindle")),
    "gear_pair": (6, _one("gears")),
    "gear_train": (3, _one("train")),
    "two_joints": (3, two_joints),
    "upright": (4, upright),
    "loose": (3, loose),
    "screwed": (6, _one("screwed")),
    "mixed": (13, _mixed),
    "lid": (2, lid),
    "motor_only": (3, bare_motor),
    "from_robot": (4, robot),
    "from_gears": (3, reduction),
    "from_gripper": (3, grip),
    "from_stand": (3, stand),
    "cannot": (14, cannot)}
FAMILIES = {k: (round(x * 0.38, 2) if k != "cannot" else 18.0, make) for k, (x, make) in FAMILIES.items()} | {"grow": (GROWN, grow), "tower": (TOWER, tower)}


def _how_often(lines: list[str], item: str) -> int:
    """How many parts of a library item the lines hold."""
    found = [re.match(rf"\w+?(?:_\*(\d+))?: @{item}\b", ln) for ln in lines]
    return sum(int(m[1] or 1) for m in found if m)


def generate(seed: int, family: str | None = None) -> Pair:
    """The pair of a seed. A draw that doesn't fit together is drawn again from the same random state, so a seed always gives
    the same pair."""
    rng = random.Random(f"forge-own-model-3:{seed}")
    name = family or rng.choices(list(FAMILIES), [x[0] for x in FAMILIES.values()])[0]
    for _ in range(400):
        w = Work(rng)
        if name.startswith("from_"):                                # an example's own parts keep their material
            w.base = None
        try:
            request = FAMILIES[name][1](w)
        except Retry:
            continue
        except IndexError:                       # no size on the grid between the limits
            continue
        text = request if name == "cannot" else _close(w, request)
        example = next((ln.split()[1] for ln in w.parts if ln.startswith("from ")), None)
        if name != "cannot":
            w.rename(set(_example_ids(example)) if example else set())
            if len(W.bare(text)) > 480 or len(w.text()) > 2100:          # longer than the page or the answer may be
                continue
        text, claims = w.v.finish(text)
        if any(c["kind"] == "hardware" and str(c["value"]).startswith("bearing_") and len(c["parts"]) != _how_often(w.parts, c["value"]) for c in claims):
            continue                                                # "two 6001 bearings", and a third one elsewhere: which are meant?
        if name != "cannot" and not any(ln.startswith("from ") for ln in w.parts):
            w.fact("whole", ids=sorted({i for n in w.v.met() for i in n.ids}))
        blocks = sorted({ln.split(":")[0].rstrip("0123456789").rstrip("*_") for ln in w.parts if ":" in ln.split(" ")[0]})
        if name == "cannot":
            claims, w.facts = [], []
        return Pair(seed, name, text, w.text(), claims, w.facts, blocks)
    raise RuntimeError(f"seed {seed}: no draw of {name} fits together")
