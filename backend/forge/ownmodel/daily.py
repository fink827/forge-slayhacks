"""Everyday requests and the machine that answers each: "a plant stand", "can you make me a robot car", "something that spins a cake".

    generate(seed) -> Pair                     as factory.generate, with families named "daily_…"

factory.py's lessons nearly always state sizes and parts. Here there are few numbers or none. Every thing on the list has one plain
design whose sizes are always the same when nobody states them, and many ways to ask for it, so the words are enough to tell the
machine. What a person adds (a size, how many legs, a ratio, a load, a material, "small", "big") changes that design in one
fixed way. About a quarter of the lessons are things FORGE's parts can't make, each with the part that is missing.

The pairs are judged by verify.py exactly as factory.py's are: built, checked, every number measured. Ordinary code, no model.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from . import words as W
from .factory import ABOVE, Pair, Retry, Work, _true, f, ids, rows

STEPPER = "stepperonline_17hs19_2004s1"
SMALL, TINY, BIG = 0.75, 0.5, 1.5                   # what "small", "tiny" and "big" do to the sizes nobody stated
SIZE_WORDS = {"small": SMALL, "little": SMALL, "mini": SMALL, "tiny": TINY, "big": BIG, "large": BIG}
DECLINES = 0.25                                     # the share of things that can't be made


# ------------------------------------------------------------------------------------------ what can be added to a request
@dataclass
class Said:
    """One thing a person adds, in the three places it can stand: "a THREE-LEGGED table", "a table WITH THREE LEGS", "It should have three legs."."""
    pre: str = ""
    post: str = ""
    it: str = ""
    rank: int = 5                                   # order of the words before the noun: small, 200 mm, three-tier, aluminium


Option = Callable[[Work, dict[str, Any]], Said]


def size(key: str, parts: str, dim: str, lo: float, hi: float, step: float = 10, word: str = "long", pre: str = "{} {}", kind: str = "size", own: str = "") -> Option:
    """A stated length. `word` is how it is said after the number; `pre` how it stands before the noun ("" = it doesn't). `own`: it
    is the size of something the thing has: "wheels" → "with 80 mm wheels", "a spool" → "with a 50 mm spool"."""
    def make(w: Work, p: dict[str, Any]) -> Said:
        v, x = w.v, w.size(lo, hi, step)
        p[key] = x
        claim = dict(kind=kind, parts=parts.split(","), dim=dim)
        if own:
            has = lambda: (W.article if own.startswith("a ") else str)(f"{v.length(x, True, **claim)} {own.removeprefix('a ')}")             # noqa: E731
            return Said("", f"with {has()}", f"It should have {has()}.", 4)
        say = w.rng.choice(word.split("|"))
        return Said(pre.format(v.length(x, True, **claim), say) if pre else "", f"{v.length(x, **claim)} {say}", f"{v.pick(['Make it', 'It should be', 'It has to be'])} {v.length(x, **claim)} {say}.", 2)
    return make


def about(key: str, part: str, lo: float, hi: float, step: float = 10) -> Option:
    """ "a motor with a wheel, the wheel 80 mm across" """
    def make(w: Work, p: dict[str, Any]) -> Said:
        v, x = w.v, w.size(lo, hi, step)
        p[key] = x
        t = lambda: v.length(x, kind="size", parts=[part], dim="diameter")                            # noqa: E731
        return Said("", f"the {part} {t()} {v.pick(['across', 'in diameter'])}", f"The {part} should be {t()} across.", 8)
    return make


def holes(w: Work, p: dict[str, Any]) -> Said:
    """Room for 6, 10 or 12 pens, in two rows."""
    v, n = w.v, w.rng.choice([6, 10, 12])
    p["holes"] = n
    t = lambda: v.mark(W.NUMBERS[n] if v.spelled else str(n), kind="hole_count", parts=["top"], value=n, dia=16)      # noqa: E731
    return Said(v.pick(["{}-hole", "{}-slot"]).format(t()), v.pick(["with {} holes", "with room for {}", "that holds {}"]).format(t()), f"It should have {t()} holes.", 3)


def area(keys: tuple[str, str], part: str, lo: tuple[float, float], hi: tuple[float, float], dims: tuple[str, str] = ("length", "width"), step: float = 10) -> Option:
    """ "200 x 150 mm" """
    def make(w: Work, p: dict[str, Any]) -> Said:
        v = w.v
        a, b = w.size(lo[0], hi[0], step), w.size(lo[1], hi[1], step)
        if a < b:
            raise Retry("wider than long")
        p[keys[0]], p[keys[1]] = a, b
        it = W.Named(part.split(","), "plate", "plate")
        both = lambda adj: v.dims([(dims[0], a), (dims[1], b)], it, adj)                           # noqa: E731
        return Said(both(True), v.pick(["", "", "measuring "]) + both(False), f"{v.pick(['Make it', 'It should be'])} {both(False)}.", 2)
    return make


def count(key: str, stem: str, choices: list[int], pre: str, post: str, offset: int = 0) -> Option:
    """ "three-legged", "with three legs". Several wordings are separated by |."""
    def make(w: Work, p: dict[str, Any]) -> Said:
        v, n = w.v, w.rng.choice(choices)
        p[key] = n
        t = lambda: v.mark(W.NUMBERS[n] if v.spelled else str(n), kind="count", parts=ids(stem, n), value=n)      # noqa: E731
        after = v.pick(post.split("|"))
        return Said(v.pick(pre.split("|")).format(t()) if pre else "", after.format(t()), "It should have " + after.replace("with ", "", 1).format(t()) + "." if after.startswith("with ") else "", 3)
    return make


def duty(key: str, name: str, choices: list[float], unit: str, ways: str, its: str = "") -> Option:
    """A load the checks are run for: "that carries 2 kg"."""
    def make(w: Work, p: dict[str, Any]) -> Said:
        v, x = w.v, w.rng.choice(choices)
        p[key] = x
        if unit == "kg":
            text = f"{f(x * 1000)}{v.pick([' g', 'g', ' grams'])}" if x < 1 else f"{f(x)}{v.pick([' kg', 'kg', ' kg', ' kilos' if x > 1 else ' kilo'])}"
        elif unit == "Ncm":
            text = v.pick([f"{f(x)} Ncm", f"{f(x)} N·cm", f"{f(x / 100)} Nm"])
        else:
            text = f"{f(x)} {unit}"
        t = lambda: v.mark(text, kind="duty", key=name, value=x)                                     # noqa: E731
        put = lambda x: x.replace("a {}", W.article(t())) if "a {}" in x else x.format(t())       # noqa: E731
        return Said("", put(v.pick(ways.split("|"))), put(v.pick((its or "It has to carry {}.").split("|"))), 9)
    return make


def ratio(choices: list[float]) -> Option:
    def make(w: Work, p: dict[str, Any]) -> Said:
        v, x = w.v, w.rng.choice(choices)
        p["ratio"] = x
        t = lambda: v.mark(v.pick([f"{f(x)}:1", f"{f(x)}:1", f"{f(x)} to 1", f"{f(x)} : 1"]), kind="ratio", parts=["pinion", "gear"], value=x)      # noqa: E731
        times = v.mark(f"{f(x)} times", kind="ratio", parts=["pinion", "gear"], value=x)
        return Said(t(), v.pick([f"with a {t()} ratio", f"with a ratio of {t()}", f"that makes it {times} slower", f"with {times} the torque"]),
                    v.pick([f"The ratio should be {t()}.", f"It should turn {times} slower."]), 1)
    return make


def material(w: Work, p: dict[str, Any]) -> Said:
    v = w.v
    p["mat"] = m = w.rng.choice(["al6061"] * 5 + ["steel1018", "steel1018", "ss304", "brass", "pla", "pla", "abs", "nylon", "asa", "petg"])
    t = lambda: v.mark(v.pick(W.MATERIAL_WORDS[m]), kind="material", parts=p["made"], value=m)            # noqa: E731
    return Said(t(), v.pick(["in {}", "made of {}", "made from {}", "out of {}", "in {}"]).format(t()), v.pick(["Make it out of {}.", "Use {}.", "Everything in {}."]).format(t()), 6)


def printed(w: Work, p: dict[str, Any]) -> Said:
    """Changes nothing: PETG is printed already. Not said of a design with a steel shaft."""
    return Said("3D printed", w.v.pick(["that I can 3D print", "to 3D print", "3D printed"]), w.v.pick(["I want to 3D print it.", "It should be 3D printable."]), 6)


def how_big(factors: dict[str, float]) -> Option:
    def make(w: Work, p: dict[str, Any]) -> Said:
        word = w.rng.choice(list(factors))
        p["scale"] = factors[word]
        return Said(word, "", "", 0)
    return make


# ------------------------------------------------------------------------------------------ the parts the designs share
class Make:
    """Writes a design's lines into a Work. `x[...]` are its sizes: stated, scaled, or its own."""

    def __init__(self, w: Work, p: dict[str, Any], own: dict[str, float], scaled: tuple[str, ...]):
        self.w, self.p = w, p
        k = p.get("scale", 1.0)
        self.x = {n: p.get(n, round(v * k, 4) if n in scaled else v) for n, v in own.items()}
        self.mat = p.get("mat", "petg")

    def __getitem__(self, key: str) -> Any:
        return self.x[key]

    def changed(self, key: str, own: float) -> bool:
        return abs(self.x[key] - own) > 1e-9

    def part(self, pid: str, shape: str, **sizes: Any) -> None:
        """A part of the material the design is made of."""
        before = set(self.w.ids)
        self.w.part(pid, shape, self.mat, **sizes)
        self.p["made"] += sorted(self.w.ids - before)

    def plate(self, pid: str, length: Any, width: Any, thickness: Any = 6, **more: Any) -> None:
        self.part(pid, "plate", length=length, width=width, thickness=thickness, corner_holes=False, **more)

    def bought(self, pid: str, item: str) -> None:
        self.w.part(pid, "@" + item)

    def mate(self, *lines: str) -> None:
        self.w.mates += lines

    def join(self, *lines: str) -> None:
        self.w.joints += lines

    def fact(self, what: str, **kw: Any) -> None:
        self.w.fact(what, **kw)

    def screwed(self, part: str, to: str) -> None:
        self.fact("screwed", part=part, to=to)

    # ---------------------------------------------------------------- blocks
    def legs(self, plate: str, n: int, dia: float, height: Any, inset: float = 8, stem: str = "leg") -> None:
        """Legs round the edges of a plate, screwed from above. They are what the machine stands on."""
        self.part(f"{stem}_*{n}", "cylinder", diameter=dia, height=height)
        self.mate(f"{plate}.bottom > {stem}_*.top{rows(n, f'{plate}.length/2-{f(inset)}', f'{plate}.width/2-{f(inset)}')}")
        self.join(f"bolt {stem}_*.top M3 thru {plate} into {stem}_*")
        self.feet(ids(stem, n), plate)

    def feet(self, legs: list[str], under: str) -> None:
        for i in legs:
            self.fact("hangs_from", part=i, under=under)
            self.screwed(i, under)
        self.fact("feet", parts=legs)

    def on_top(self, part: str, on: str, screws: str, at: str = "", size_: str = "M3") -> None:
        """A part standing on a plate, held by screws from below."""
        stem = part.rstrip("0123456789").rstrip("*")
        one = part if "*" not in part else stem + "*"
        self.mate(f"{on}.top > {one}.bottom{at}")
        self.join(f"bolt {one}.bottom {size_} thru {on} into {one} at={screws}")
        for i in ids(stem[:-1], int(part.rpartition("*")[2])) if "*" in part else [part]:
            self.fact("stands_on", part=i, on=on)
            self.screwed(i, on)

    def motor_under(self, plate: str, motor: str = "motor", item: str = "nema17") -> None:
        self.bought(motor, item)
        self.mate(f"{plate}.bottom > {motor}.face")
        self.join(f"pass {motor}.pilot thru {plate} c=0.3", f"bolt {motor}.mount_* thru {plate}")
        self.fact("motor_on_plate", motor=motor, plate=plate, side="below")

    def motor_on_bracket(self, base: str, at_end: bool = True) -> None:
        """A motor lying on its side on an L-bracket at the end of a plate, its shaft pointing outward."""
        self.part("bracket", "bracket", base_length=50, upright_height="motor.flange+bracket.thickness+10", width="motor.flange+4", thickness=4, upright_holes=0, hole_diameter=3.4)
        self.bought("motor", "nema17")
        self.mate(f"{base}.top > bracket.base_bottom" + (f" dx=-({base}.length/2-bracket.base_length/2)" if at_end else ""), "bracket.upright_inner > motor.face")
        self.join("pass motor.pilot thru bracket c=0.3", "bolt motor.mount_* thru bracket", f"bolt bracket.base_hole_* M3 thru bracket into {base}")
        self.fact("motor_on_bracket", motor="motor", bracket="bracket", plate=base)
        self.screwed("bracket", base)

    def in_bearings(self, base: str, high: float, between: float, long: float, shaft: str = "shaft") -> None:
        """A level steel shaft in two ball bearings, each in an upright bracket on the base."""
        self.part("support_*2", "bracket", base_length=30, upright_height=f"2*{f(high)}-support_1.thickness", width="bearing_1.outer_diameter+12", thickness="bearing_1.width",
                  bend_radius=1, base_holes=1, upright_holes=0, hole_diameter=3.4)
        self.bought("bearing_*2", "bearing_608")
        self.w.part(shaft, "cylinder", "steel1018", diameter="bearing_1.bore_diameter", height=long)
        x = f"support_1.base_length/2-support_1.thickness/2-{f(between / 2 + 1)}"
        self.mate(f"{base}.top > support_*.base_bottom at={x},0,0;-({x}),0,180", "support_*.upright_inner > bearing_*.side_b +1-bearing_*.width",
                  f"bearing_1.bore = {shaft}.axis -({shaft}.height-{f(between)})/2")
        self.join(f"bolt support_*.base_hole_* M3 thru support_* into {base}", "pass bearing_*.outer thru support_* c=0 depth=bearing_*.width-1 opening=bearing_*.outer_diameter-2.6")
        for i in (1, 2):
            self.fact("bearing_in", bearing=f"bearing_{i}", host=f"support_{i}", shaft=shaft)
            self.screwed(f"support_{i}", base)
        self.fact("level", shaft=shaft, plate=base)

    def on_shaft(self, part: str, shaft: str, offset: str, end: str = "", swings: bool = False) -> None:
        """A part bored for a shaft, its back face `offset` from the shaft's start; `end`: held near its end, by that much."""
        on = f"{shaft}.shaft" if shaft.startswith(("motor", "elbow")) else f"{shaft}.axis"
        self.mate(f"{on} > {part}.bottom +{offset}" + (f" dx={part}.length/2-{end}" if end else ""))
        self.join(f"pass {on} thru {part} c=0.1")
        self.fact("on_shaft", part=part, shaft=shaft, where="end" if end else "centre")
        if swings:
            self.fact("swings", part=part, shaft=shaft)

    def groove(self, spool: str) -> None:
        """Turns a plain cylinder into a spool: two rims with a thinner middle."""
        a, b = f"{spool}.diameter/3", f"{spool}.diameter/2+1"
        self.w.parts.append(f"feature {spool} revolve mode=cut profile=[[{a},4],[{b},4],[{b},{spool}.height-4],[{a},{spool}.height-4]]")


# ------------------------------------------------------------------------------------------ the designs
@dataclass
class Design:
    key: str
    weight: float
    title: str                                       # the machine's name: what it is, also where that is simpler than what was asked for
    build: Callable[[Make], None]
    own: dict[str, float]                            # its sizes when nobody states them
    nouns: list[str]                                 # "plant stand": takes words before it ("a small plant stand"). "~": without an article
    ways: list[str]                                  # whole phrases: "something to put a plant on"
    uses: list[str] = field(default_factory=list)    # after a noun: "for my desk"
    wants: list[str] = field(default_factory=list)   # whole sentences
    options: list[Option] = field(default_factory=list)
    scaled: tuple[str, ...] = ()                     # the sizes that "small" and "big" change
    spoil: str = ""                                  # which of SPOILERS fit it


def _table(m: Make) -> None:
    m.plate("top", m["length"], m["width"])
    m.legs("top", int(m["legs"]), 12, _leg(m, "top.thickness"))


def _leg(m: Make, rest: str) -> Any:
    """A leg's height: the design's own, or what the stated height of the whole thing leaves for it."""
    return f"{f(m.p['tall'])}-{rest}" if "tall" in m.p else m["height"]


def _riser(m: Make) -> None:
    m.plate("top", m["length"], m["width"])
    m.legs("top", 4, 16, _leg(m, "top.thickness"), inset=10)


def _round(top: str) -> Callable[[Make], None]:
    """A round top on three or four legs."""
    def build(m: Make) -> None:
        n, d = int(m["legs"]), f"{top}.diameter"
        m.part(top, "cylinder", diameter=m["diameter"], height=8)
        m.part(f"leg_*{n}", "cylinder", diameter=14, height=_leg(m, f"{top}.height"))
        m.mate(f"{top}.bottom > leg_*.top " + (f"corners={d}*0.3,{d}*0.3" if n == 4 else f"at={d}*0.4,0;-{d}*0.2,{d}*0.35;-{d}*0.2,-{d}*0.35"))
        m.join(f"bolt leg_*.top M3 thru {top} into leg_*")
        m.feet(ids("leg", n), top)
    return build


def _shelf(m: Make) -> None:
    n = int(m["levels"])
    m.plate(f"shelf_*{n}", m["length"], m["width"])
    for k in range(1, n):
        s, a, b, i = f"post_{'abcdef'[k - 1]}", f"shelf_{k}", f"shelf_{k + 1}", 8 if k % 2 else 20           # the screws of two gaps must not meet
        first = f"({f(m.p['tall'])}-{n}*shelf_1.thickness)/{n - 1}" if "tall" in m.p else m["gap"]
        m.part(f"{s}_*4", "cylinder", diameter=12, height=first if k == 1 else "post_a_1.height")
        m.mate(f"{a}.top > {s}_*.bottom corners=shelf_1.length/2-{i},shelf_1.width/2-{i}", f"{a}.top > {b}.bottom +{s}_1.height")
        m.join(f"bolt {s}_*.bottom M3 thru {a} into {s}_*", f"bolt {s}_*.top M3 thru {b} into {s}_*")
        m.fact("over", upper=b, lower=a)
        m.screwed(f"{s}_1", a)
        m.screwed(f"{s}_1", b)


def _sandwich(m: Make) -> None:
    m.plate("bottom", m["length"], m["width"], 5)
    m.plate("top", "bottom.length", "bottom.width", "bottom.thickness")
    n = int(m["spacers"])
    m.part(f"spacer_*{n}", "cylinder", diameter=10, height=m["gap"])
    m.mate(f"bottom.top > spacer_*.bottom{rows(n, 'bottom.length/2-8', 'bottom.width/2-8')}", "bottom.top > top.bottom +spacer_1.height")
    m.join("bolt spacer_*.bottom M3 thru bottom into spacer_*", "bolt spacer_*.top M3 thru top into spacer_*")
    m.fact("over", upper="top", lower="bottom")
    m.fact("same_outline", a="top", b="bottom")


def _pedestal(m: Make) -> None:
    m.part("base", "cylinder", diameter="top.diameter*0.6", height=8)
    m.part("column", "cylinder", diameter=24, height=f"{f(m.p['tall'])}-base.height-top.height" if "tall" in m.p else m["height"])
    m.part("top", "cylinder", diameter=m["diameter"], height=8)
    m.on_top("column", "base", "6,0;-6,0")
    m.mate("column.top > top.bottom")
    m.join("bolt column.top M3 thru top into column at=6,0;-6,0")
    m.fact("stands_on", part="top", on="column")
    m.screwed("top", "column")


def _roll(m: Make) -> None:
    m.part("base", "cylinder", diameter=m["diameter"], height=8)
    m.part("stem", "cylinder", diameter=20, height=f"{f(m.p['tall'])}-base.height" if "tall" in m.p else m["height"])
    m.on_top("stem", "base", "5,0;-5,0")


def _lean(m: Make) -> None:
    """A back to lean against and a lip that stops it sliding."""
    m.plate("base", m["length"], m["depth"])
    m.part("back", "box", length="base.length", width=8, height=f"{f(m.p['tall'])}-base.thickness" if "tall" in m.p else m["height"])
    m.part("lip", "box", length="base.length", width=8, height=12)
    m.on_top("back", "base", "base.length/2-12,0;12-base.length/2,0", " dy=base.width/4")
    m.on_top("lip", "base", "base.length/2-12,0;12-base.length/2,0", " dy=-base.width/4")


def _bookend(m: Make) -> None:
    m.plate("base", m["length"], m["width"])
    m.part("wall", "box", length=8, width="base.width", height=f"{f(m.p['tall'])}-base.thickness" if "tall" in m.p else m["height"])
    m.on_top("wall", "base", "0,base.width/2-15;0,15-base.width/2", " dx=-(base.length/2-4)")


def _napkin(m: Make) -> None:
    m.plate("base", m["length"], m["width"])
    m.part("wall_*2", "box", length="base.length", width=8, height=m["height"])
    m.on_top("wall_*2", "base", "base.length/2-15,0;15-base.length/2,0", " at=0,base.width/2-4;0,4-base.width/2")


def _dividers(m: Make) -> None:
    n = int(m["walls"])
    m.plate("base", 30 * n + 10, 100)
    m.part(f"divider_*{n}", "box", length=8, width="base.width", height=m["height"])
    m.on_top(f"divider_*{n}", "base", "0,35;0,-35", " at=" + ";".join(f"{f(30 * (k - (n - 1) / 2))},0" for k in range(n)))


def _bench(m: Make) -> None:
    m.plate("seat", m["length"], m["width"], 8)
    m.part("side_*2", "box", length=12, width="seat.width", height=_leg(m, "seat.thickness"))
    m.mate("seat.bottom > side_*.top at=seat.length/2-20,0;20-seat.length/2,0")
    m.join("bolt side_*.top M3 thru seat into side_* at=0,seat.width/2-15;0,15-seat.width/2")
    m.feet(ids("side", 2), "seat")


def _bridge(m: Make) -> None:
    m.plate("deck", m["length"], m["width"], 8)
    m.part("pier_*2", "box", length=20, width="deck.width", height=_leg(m, "deck.thickness-rail_1.height"))
    m.part("rail_*2", "box", length="deck.length", width=8, height=16)
    m.mate("deck.bottom > pier_*.top at=deck.length/4,0;-deck.length/4,0")
    m.join("bolt pier_*.top M3 thru deck into pier_* at=0,deck.width/4;0,-deck.width/4")
    m.feet(ids("pier", 2), "deck")
    m.on_top("rail_*2", "deck", "deck.length/2-15,0;15-deck.length/2,0", " at=0,deck.width/2-4;0,4-deck.width/2")


def _tubes(m: Make) -> None:
    n = int(m["holes"]) // 2
    m.plate("base", 30 * n + 40, 80)
    m.plate("top", "base.length", "base.width", "base.thickness", pattern="grid", grid_rows=2, grid_cols=n, grid_spacing_x=30, grid_spacing_y=30, pattern_hole_diameter=m["hole"])
    m.part("post_*4", "cylinder", diameter=12, height=m["height"])
    m.mate("base.top > post_*.bottom corners=base.length/2-8,base.width/2-8", "base.top > top.bottom +post_1.height")
    m.join("bolt post_*.bottom M3 thru base into post_*", "bolt post_*.top M3 thru top into post_*")
    m.fact("over", upper="top", lower="base")


def _headphones(m: Make) -> None:
    m.plate("base", m["length"], m["width"], 8)
    m.part("column", "box", length=20, width=20, height=f"{f(m.p['tall'])}-base.thickness-bar.height" if "tall" in m.p else m["height"])
    m.part("bar", "box", length="base.length*0.75", width=24, height=12)
    m.on_top("column", "base", "5,0;-5,0")
    m.mate("column.top > bar.bottom")
    m.join("bolt column.top M3 thru bar into column at=5,0;-5,0")
    m.fact("stands_on", part="bar", on="column")


def _spin_base(m: Make, gap: float = ABOVE) -> None:
    m.plate("base", "max(disc.diameter,90)", "base.length")
    m.legs("base", 4, 12, 55)
    m.motor_under("base")
    m.part("disc", "cylinder", diameter=m["diameter"], height=8)
    m.on_shaft("disc", "motor", f"base.thickness+{f(gap)}")


def _turntable(m: Make) -> None:
    _spin_base(m)


def _carousel(m: Make) -> None:
    _spin_base(m, 8)                                                    # the poles' screw heads pass over those of the legs
    n = int(m["poles"])
    m.part(f"pole_*{n}", "cylinder", diameter=8, height=70)
    m.part("roof", "cylinder", diameter="disc.diameter", height=6)
    r = "(disc.diameter/2-10)"
    import math
    spots = ";".join(f"{r}*{f(round(math.cos(2 * math.pi * k / n), 3))},{r}*{f(round(math.sin(2 * math.pi * k / n), 3))}" for k in range(n))
    m.mate(f"disc.top > pole_*.bottom at={spots}", "disc.top > roof.bottom +pole_1.height")
    m.join("bolt pole_*.bottom M3 thru disc into pole_*", "bolt pole_*.top M3 thru roof into pole_*")
    m.fact("over", upper="roof", lower="disc")


def _susan(m: Make) -> None:
    m.plate("base", "disc.diameter*0.7", "base.length", "bearing.width")
    m.legs("base", 4, 14, 12, stem="foot")
    m.bought("bearing", "bearing_608")
    m.w.part("shaft", "cylinder", "steel1018", diameter="bearing.bore_diameter", height="bearing.width+disc.height+8")
    m.part("disc", "cylinder", diameter=m["diameter"], height=10)
    m.mate("base.top > bearing.side_b +1-bearing.width", "bearing.bore = shaft.axis -bearing.width/2-4")
    m.join("pass bearing.outer thru base c=0 depth=bearing.width-1 opening=bearing.outer_diameter-2.6")
    m.on_shaft("disc", "shaft", "shaft.height-disc.height")
    m.fact("bearing_in", bearing="bearing", host="base", shaft="shaft")
    m.fact("upright", shaft="shaft", plate="base")


def _robot(m: Make) -> None:
    w, p = m.w, m.p
    k = p.get("scale", 1.0)
    w.parts = ["from robot_base"]
    size_ = {"length": p.get("length", 170 * k), "width": p.get("width", 120 * k)}
    if size_ != {"length": 170, "width": 120}:
        w.parts.append(f"deck: length={f(size_['length'])} width={f(size_['width'])}")
    if (d := p.get("wheel", 90 * k)) != 90:
        w.parts.append(f"wheel_l: diameter={f(d)}")
    extra = {n: p[q] for n, q in (("payload_kg", "payload"), ("slope_deg", "slope"), ("speed_m_s", "speed")) if q in p}
    if extra:
        w.duty = "duty " + " ".join(f"{a}={f(b)}" for a, b in extra.items())
    w.fact("wheels_on_ground", wheels=["wheel_l", "wheel_r"])
    w.fact("kind", part="motor_l", is_=STEPPER)


def _driven(m: Make) -> None:
    """A deck with a motor for every wheel, half of them on each side."""
    n, half = int(m["wheels"]), int(m["wheels"]) // 2
    m.plate("deck", f"{half}*wheel_1.diameter+{10 * half}", m["width"])
    m.part(f"bracket_*{n}", "bracket", base_length=50, upright_height="motor_1.flange+bracket_1.thickness+10", width="motor_1.flange+4", thickness=4, bend_radius=2, upright_holes=0, hole_diameter=3.4)
    m.bought(f"motor_*{n}", STEPPER)
    m.part(f"wheel_*{n}", "wheel", diameter=m["wheel"], width=15, web_position="flush", hub_diameter=16, bore_diameter="motor_*.shaft_diameter",
           flat_depth="motor_*.shaft_diameter-motor_*.shaft_flat_across", bore_clearance=0.3, bore_lead_in=0.5, tire_groove=False)
    y = "deck.width/2-bracket_1.base_length/2"
    xs = ["wheel_1.diameter/2+5", "-(wheel_1.diameter/2+5)"] if half == 2 else ["wheel_1.diameter+10", "0", "-(wheel_1.diameter+10)"]
    m.mate("deck.top > bracket_*.base_bottom at=" + ";".join([f"{x},{y},-90" for x in xs] + [f"{x},-({y}),90" for x in xs]),
           "bracket_*.upright_inner > motor_*.face", "motor_*.shaft = wheel_*.bore +motor_*.shaft_length-wheel_*.width/2")
    m.join("pass motor_*.pilot thru bracket_* c=0.3", "bolt motor_*.mount_* thru bracket_*", "bolt bracket_*.base_hole_* M3 thru bracket_* into deck",
           "setscrew wheel_*.bore M3 onto motor_* along=wheel_*.web_thickness/2 access")
    m.w.duty = "duty wheeled_base drives=" + ",".join(f"motor_{i}:wheel_{i}" for i in range(1, n + 1)) + f" up=deck.top payload_kg={f(m['payload'])} payload_on=deck.top payload_height=40 slope_deg=5"
    m.fact("wheels_on_ground", wheels=ids("wheel", n))
    m.fact("feet", parts=ids("wheel", n))


def _rolling(cab: bool) -> Callable[[Make], None]:
    """A deck on two axles in ball bearings, a wheel on each end of both; pushed or pulled, no motor."""
    def build(m: Make) -> None:
        m.plate("deck", m["length"], m["width"], 8)
        if cab:
            m.part("cab", "box", length="deck.length*0.45", width="deck.width*0.8", height=40)
            m.on_top("cab", "deck", "20,0;-20,0")
        m.part("holder_*4", "bracket", base_length=30, upright_height="2*26-holder_1.thickness", width="bearing_1.outer_diameter+12", thickness="bearing_1.width", bend_radius=1, base_holes=1, upright_holes=0, hole_diameter=3.4)
        m.bought("bearing_*4", "bearing_608")
        m.w.part("axle_*2", "cylinder", "steel1018", diameter="bearing_1.bore_diameter", height="deck.width+40")
        m.part("wheel_*4", "wheel", diameter=m["wheel"], width=12, bore_type="round", bore_diameter="axle_1.diameter", hub_diameter="axle_1.diameter+12", tire_groove=False)
        x, y = "(deck.length/2-35)", "(deck.width/2-20)"
        m.mate(f"deck.bottom > holder_*.base_bottom at={x},{y},-90;{x},-{y},90;-{x},{y},-90;-{x},-{y},90", "holder_*.upright_inner > bearing_*.side_b +1-bearing_*.width",
               "bearing_1.bore = axle_1.axis -(axle_1.height-(deck.width-18))/2", "bearing_3.bore = axle_2.axis -(axle_2.height-(deck.width-18))/2",
               "axle_1.axis > wheel_1.hub_back", "axle_1.axis > wheel_2.hub_back +axle_1.height-wheel_2.width",
               "axle_2.axis > wheel_3.hub_back", "axle_2.axis > wheel_4.hub_back +axle_2.height-wheel_4.width")
        m.join("bolt holder_*.base_hole_* M3 thru holder_* into deck", "pass bearing_*.outer thru holder_* c=0 depth=bearing_*.width-1 opening=bearing_*.outer_diameter-2.6",
               "setscrew wheel_1.bore M3 onto axle_1 access", "setscrew wheel_2.bore M3 onto axle_1 access", "setscrew wheel_3.bore M3 onto axle_2 access", "setscrew wheel_4.bore M3 onto axle_2 access")
        for a, two in ((1, (1, 2)), (2, (3, 4))):
            for i in two:
                m.fact("bearing_in", bearing=f"bearing_{i}", host=f"holder_{i}", shaft=f"axle_{a}")
                m.fact("on_shaft", part=f"wheel_{i}", shaft=f"axle_{a}", where="centre")
        m.fact("feet", parts=ids("wheel", 4))
    return build


def _wheelset(m: Make) -> None:
    m.w.part("axle", "cylinder", "steel1018", diameter=8, height=m["length"])
    m.part("wheel_*2", "wheel", diameter=m["wheel"], width=15, bore_type="round", bore_diameter="axle.diameter", hub_diameter="axle.diameter+12", tire_groove=False)
    m.mate("axle.axis > wheel_1.hub_back", "axle.axis > wheel_2.hub_back +axle.height-wheel_2.width")
    m.join("setscrew wheel_*.bore M3 onto axle access")
    for i in (1, 2):
        m.fact("on_shaft", part=f"wheel_{i}", shaft="axle", where="centre")


def _arm_two(m: Make, wide: float = 20) -> None:
    m.plate("base", 100, 80)
    m.legs("base", 4, 12, 60)
    m.motor_under("base")
    m.part("arm", "box", length=m["arm"], width=46, height=8)
    m.bought("elbow_motor", "nema17")
    m.part("forearm", "box", length=m["forearm"], width=wide, height=10 if wide == 20 else 8)
    m.mate("motor.shaft > arm.bottom +base.thickness+4 dx=arm.length/2-23", "arm.bottom > elbow_motor.face dx=arm.length/2-23", f"elbow_motor.shaft > forearm.bottom +arm.height+4 dx=forearm.length/2-{10 if wide == 20 else 23}")
    m.join("pass motor.shaft thru arm c=0.1", "pass elbow_motor.pilot thru arm c=0.3", "bolt elbow_motor.mount_* thru arm", "pass elbow_motor.shaft thru forearm c=0.1")
    m.fact("motor_on_plate", motor="elbow_motor", plate="arm", side="below")
    m.fact("on_shaft", part="arm", shaft="motor", where="end")
    m.fact("on_shaft", part="forearm", shaft="elbow_motor", where="end")
    m.fact("clear", a="elbow_motor", b="base", turns="motor")


def _arm_three(m: Make) -> None:
    """The arm with two joints, its forearm wide enough to carry a third motor and the hand's plate."""
    _arm_two(m, 46)
    m.bought("wrist_motor", "nema17")
    m.part("hand", "box", length=60, width=20, height=8)
    m.mate("forearm.bottom > wrist_motor.face dx=forearm.length/2-23", "wrist_motor.shaft > hand.bottom +forearm.height+4 dx=hand.length/2-10")
    m.join("pass wrist_motor.pilot thru forearm c=0.3", "bolt wrist_motor.mount_* thru forearm", "pass wrist_motor.shaft thru hand c=0.1")
    m.fact("motor_on_plate", motor="wrist_motor", plate="forearm", side="below")
    m.fact("on_shaft", part="hand", shaft="wrist_motor", where="end")


def _arm_one(m: Make) -> None:
    m.plate("base", 100, 80)
    m.legs("base", 4, 12, 55)
    m.motor_under("base")
    m.part("arm", "box", length=m["arm"], width=20, height=10)
    m.on_shaft("arm", "motor", f"base.thickness+{ABOVE}", end="10", swings=True)


def _barrier(m: Make) -> None:
    m.plate("base", 90, 80)
    m.motor_on_bracket("base")
    m.part("arm", "box", length=m["arm"], width=16, height=8)
    m.on_shaft("arm", "motor", f"bracket.thickness+{ABOVE}", end="12")


def _gearbox(m: Make) -> None:
    w, p = m.w, m.p
    w.parts = ["from gear_reduction"]
    if "ratio" in p and p["ratio"] != 2.5:
        w.parts += [f"gear: teeth={f(18 * p['ratio'])}", "back: length=pinion.module*(pinion.teeth+gear.teeth+2)+30 width=max(84,gear.module*(gear.teeth+2)+6)"]
    if "torque" in p:
        w.duty = f"duty load_torque_ncm={f(p['torque'])}"
    w.fact("mesh", a="pinion", b="gear")
    w.fact("on_shaft", part="pinion", shaft="motor", where="centre")
    w.fact("on_shaft", part="gear", shaft="shaft", where="centre")


def _gripper(m: Make) -> None:
    w, p = m.w, m.p
    w.parts = ["from gripper"]
    if "finger" in p:
        w.parts.append(f"finger_a: length={f(p['finger'])}")
    extra = {n: p[q] for n, q in (("object_width", "object"), ("payload_kg", "mass")) if q in p}
    if extra:
        w.duty = "duty " + " ".join(f"{a}={f(b)}" for a, b in extra.items())
    w.fact("mesh", a="gear_a", b="gear_b")


def _motor_stand(m: Make) -> None:
    m.w.parts = ["from motor_stand"] + ([f"wheel: diameter={f(m['wheel'])}"] if m.changed("wheel", 60) else [])
    m.fact("motor_on_bracket", motor="motor", bracket="bracket", plate="base")
    m.fact("on_shaft", part="wheel", shaft="motor", where="centre")


def _motor_mount(m: Make) -> None:
    m.w.parts = ["from motor_stand", "drop wheel"]
    m.fact("motor_on_bracket", motor="motor", bracket="bracket", plate="base")


def _motor_wheel(m: Make) -> None:
    m.bought("motor", "nema17")
    m.part("wheel", "wheel", diameter=m["wheel"], width=15, bore_type="round", bore_diameter="motor.shaft_diameter", tire_groove=False)
    m.mate("motor.shaft > wheel.hub_back +4")
    m.fact("on_shaft", part="wheel", shaft="motor", where="centre")


def _motor_disc(m: Make) -> None:
    m.bought("motor", "nema17")
    m.part("disc", "cylinder", diameter=m["diameter"], height=8)
    m.on_shaft("disc", "motor", "4")


def _winch(m: Make) -> None:
    m.plate("base", 100, 80)
    m.motor_on_bracket("base")
    m.part("spool", "cylinder", diameter=m["diameter"], height=20)
    m.groove("spool")
    m.on_shaft("spool", "motor", f"bracket.thickness+{ABOVE}")


def _crank(m: Make) -> None:
    m.plate("base", 140, 80)
    m.in_bearings("base", 50, 90, 140)
    m.part("spool", "cylinder", diameter=m["diameter"], height=50)
    m.groove("spool")
    m.part("crank", "box", length=50, width=16, height=8)
    m.part("handle", "cylinder", diameter=10, height=25)
    m.on_shaft("spool", "shaft", "shaft.height/2-spool.height/2")
    m.on_shaft("crank", "shaft", "shaft.height-crank.height", end="8")                   # its handle turns with it, 47 mm out; the base is 50 away
    m.mate("crank.top > handle.bottom dx=crank.length/2-8")
    m.join("bolt handle.bottom M3 thru crank into handle")
    m.fact("between", parts=["spool"], of=["bearing_1", "bearing_2"], shaft="shaft")
    m.screwed("handle", "crank")


def _roller(m: Make) -> None:
    m.plate("base", 140, 80)
    m.in_bearings("base", f_up(m["diameter"] / 2 + 10, 30), 90, 120)
    m.part("roller", "cylinder", diameter=m["diameter"], height=60)
    m.on_shaft("roller", "shaft", "shaft.height/2-roller.height/2")
    m.fact("between", parts=["roller"], of=["bearing_1", "bearing_2"], shaft="shaft")


def f_up(v: float, least: float) -> float:
    return max(least, 5.0 * -(-v // 5))


def _shaft(m: Make) -> None:
    long = m["length"]
    m.plate("base", max(long, 110), 60)
    m.in_bearings("base", 30, long - 40, long)


def _prize(m: Make) -> None:
    m.plate("base", 110, 120, 8)
    high = f_up(m["diameter"] / 2 + 15, 60)
    m.in_bearings("base", high, 60, 110)
    m.part("wheel", "cylinder", diameter=m["diameter"], height=8)
    m.on_shaft("wheel", "shaft", "shaft.height-wheel.height")
    m.fact("along", part="wheel", shaft="shaft", where="top")


def _seesaw(m: Make) -> None:
    m.plate("base", 120, 80)
    m.in_bearings("base", 40, 80, 100)
    m.part("plank", "box", length=m["length"], width=14, height=40)
    m.mate("shaft.axis > plank.bottom +shaft.height/2-plank.height/2")
    m.join("pass shaft.axis thru plank c=0.1")
    m.fact("on_shaft", part="plank", shaft="shaft", where="centre")
    m.fact("between", parts=["plank"], of=["bearing_1", "bearing_2"], shaft="shaft")


def _stirrer(m: Make) -> None:
    m.plate("top", 140, 140)
    m.legs("top", 4, 14, m["height"])
    m.bought("motor", "nema17")
    m.part("paddle", "box", length=60, width=12, height=50)
    m.mate("top.top > motor.face")
    m.join("pass motor.pilot thru top c=0.3", "bolt motor.mount_* thru top")
    m.fact("motor_on_plate", motor="motor", plate="top", side="above")
    m.on_shaft("paddle", "motor", "top.thickness+4")


def _gears(m: Make) -> None:
    r = m["ratio"]
    half = "gear_1.module*(gear_1.teeth+gear_2.teeth)/4"
    m.plate("base", "gear_1.module*(gear_1.teeth+gear_2.teeth)+20", 80, "bearing_1.width")
    m.legs("base", 4, 12, 15, stem="foot")
    m.bought("bearing_*2", "bearing_608")
    m.w.part("shaft_*2", "cylinder", "steel1018", diameter="bearing_*.bore_diameter", height="bearing_*.width+28")
    for k, z in ((1, 20), (2, 20 * r)):
        m.part(f"gear_{k}", "gear", module=2 if k == 1 else "gear_1.module", teeth=z, face_width=8 if k == 1 else "gear_1.face_width", bore_diameter=f"shaft_{k}.diameter",
               hub_diameter=f"shaft_{k}.diameter+12", hub_length=8)
    m.mate(f"base.top > bearing_*.side_b +1-bearing_*.width at=-{half},0;{half},0", "bearing_*.bore = shaft_*.axis -bearing_*.width/2-4", "shaft_1.axis = gear_1.bore +bearing_1.width+7",
           "shaft_2.axis = gear_2.bore +bearing_2.width+7 angle=(1-mod(gear_2.teeth,2))*180/gear_2.teeth")
    m.join("pass bearing_*.outer thru base c=0 depth=bearing_*.width-1 opening=bearing_*.outer_diameter-2.6", "setscrew gear_*.bore M3 onto shaft_* along=gear_*.face_width+4")
    m.fact("mesh", a="gear_1", b="gear_2")


def _box(lid: bool) -> Callable[[Make], None]:
    """FORGE's enclosure: a hollow box, with a lid screwed on or open at the top."""
    def build(m: Make) -> None:
        m.part("box", "enclosure", length=m["length"], width=m["width"], height=m["height"], **({} if lid else {"bosses": False, "lid": False}))
    return build


def _cup(m: Make) -> None:
    m.part("cup", "cylinder", diameter=m["diameter"], height=m.p.get("tall", m["height"]))
    m.w.parts.append("feature cup hole diameter=cup.diameter-6 depth=cup.height-4")


TALL = "tall|tall|high"


def tall(lo: float, hi: float, parts: str = "") -> Option:
    """The height of the whole thing, from the table to its top."""
    return size("tall", parts, "height", lo, hi, 10, TALL, kind="overall")


ANY = how_big(SIZE_WORDS)
WHEELED = how_big({"small": 1.0, "little": 1.0, "big": BIG, "large": BIG})            # its motors don't shrink
SAME = how_big({"small": 1.0, "little": 1.0, "simple": 1.0, "basic": 1.0})             # small already
PLAIN = how_big({"simple": 1.0, "basic": 1.0, "plain": 1.0, "sturdy": 1.0, "nice": 1.0})

DESIGNS = [
    Design("table", 5, "Small table", _table, {"length": 160, "width": 120, "height": 100, "legs": 4},
           ["table", "table", "side table", "coffee table", "desk", "end table", "bedside table", "workbench", "display table", "table on legs", "doll table", "nightstand"],
           ["a flat top on [four|leg_1,leg_2,leg_3,leg_4] legs", "a plate on legs", "something with a flat top and legs", "a top with legs under it", "a tabletop with legs", "a platform on [four|leg_1,leg_2,leg_3,leg_4] legs"],
           ["for my desk", "for a dollhouse", "for my room", "for my workshop", "to put things on", "for tools", "for a model house", "for my lamp"],
           ["I have nowhere to put my tools, make me a table.", "I need somewhere to put my coffee, so a table."],
           [area(("length", "width"), "top", (100, 80), (400, 300)), size("length", "top", "length", 130, 400), tall(60, 250), tall(60, 250),
            count("legs", "leg", [3, 4, 6], "{}-legged|{}-leg", "with {} legs|on {} legs"), material, material, printed, ANY, ANY, PLAIN], ("length", "width", "height"), "furniture"),
    Design("riser", 3, "Low stand for a screen or a laptop", _riser, {"length": 240, "width": 180, "height": 60},
           ["monitor stand", "laptop riser", "laptop stand", "monitor riser", "screen riser", "printer stand", "speaker stand", "TV stand", "riser", "keyboard riser", "desk riser", "aquarium stand", "stand"],
           ["something to raise my laptop", "something to lift my monitor up a bit", "something to put my screen on", "a platform that raises my laptop", "a low stand on legs", "a thing to raise my monitor",
            "something to get my laptop higher", "a stand for my monitor", "a stand for my printer"],
           ["for my desk", "for my office", "for better posture", "so my neck stops hurting", "for work"],
           ["My screen is too low, I need something under it.", "My laptop sits too low. Can you make something to raise it?", "my monitor is too low", "my neck hurts because my screen is so low"],
           [area(("length", "width"), "top", (160, 120), (500, 300)), size("length", "top", "length", 190, 500), size("width", "top", "width", 120, 240, 10, "deep|wide"), tall(50, 160), tall(50, 160), material, material, printed, ANY, PLAIN],
           ("length", "width", "height"), "furniture"),
    Design("plant", 3, "Round stand on legs", _round("top"), {"diameter": 180, "height": 140, "legs": 4},
           ["plant stand", "flower pot stand", "round table", "pot stand", "stand for a plant", "stand for a flower pot", "planter stand", "vase stand", "round side table"],
           ["something to put my plant on", "something to hold a flower pot off the floor", "something for my plants to stand on", "a round top on [four|leg_1,leg_2,leg_3,leg_4] legs", "a place for my cactus", "something to set a vase on"],
           ["for my living room", "for my balcony", "for the garden", "for my windowsill", "for a cactus", "for my orchid"],
           ["My plant needs to be higher up, make a stand for it.", "my plant sits on the floor and gets no light, I need a stand for it", "I bought a plant and need something to put it on."],
           [size("diameter", "top", "diameter", 120, 360, 10, "across|in diameter|wide", "{} {}"), tall(80, 300), tall(80, 300), count("legs", "leg", [3, 4], "{}-legged", "with {} legs|on {} legs"), material, material, printed, ANY, ANY],
           ("diameter", "height"), "furniture"),
    Design("stool", 2, "Small stool with three legs", _round("seat"), {"diameter": 200, "height": 180, "legs": 3},
           ["stool", "milking stool", "kids stool", "round stool", "bar stool", "[three|leg_1,leg_2,leg_3]-legged stool"],
           ["something to sit on", "a round seat on legs", "a seat with legs", "a seat without a back"],
           ["for my kid", "for my workshop", "for the kitchen", "for a doll", "for milking cows"],
           ["I need something to sit on."],
           [size("diameter", "seat", "diameter", 140, 400, 10, "across|in diameter|wide"), tall(100, 450), tall(100, 450), material, material, printed, ANY], ("diameter", "height"), "furniture"),
    Design("shelf", 5, "Open shelves on posts", _shelf, {"length": 200, "width": 100, "gap": 80, "levels": 3},
           ["shelf", "shelf", "bookshelf", "shelving unit", "rack", "spice rack", "shoe rack", "storage rack", "set of shelves", "bookcase", "display shelf", "wine rack", "storage shelf", "shelf unit"],
           ["something to store my books on", "something to put my shoes on", "a place for my spices", "shelves on top of each other", "a few shelves", "a place to keep my jars", "shelves for my room", "something with several levels"],
           ["for my books", "for spices", "for the kitchen", "for shoes", "for my garage", "for my tools", "for my desk", "for model cars", "for my LEGO sets", "for plants"],
           ["My books are all over the floor, I need a shelf.", "I have too many shoes, make me a rack.", "I'm out of space for my jars, I need shelves."],
           [count("levels", "shelf", [2, 4, 5, 6], "{}-tier|{}-level|{}-shelf", "with {} levels|with {} shelves|with {} tiers"), count("levels", "shelf", [2, 3, 4, 5], "{}-tier|{}-level", "with {} levels|with {} shelves|with {} tiers"),
            size("length", "shelf_1", "length", 140, 400, 10, "wide|long"), tall(120, 500), area(("length", "width"), "shelf_1", (140, 80), (400, 200)), material, material, printed, ANY, ANY], ("length", "width", "gap"), "furniture"),
    Design("sandwich", 1.5, "Two plates on spacers", _sandwich, {"length": 120, "width": 80, "gap": 30, "spacers": 4},
           ["plate sandwich", "spacer frame", "standoff frame"],
           ["[two|bottom,top] plates with spacers between them", "[two|bottom,top] plates held apart", "a sandwich of [two|bottom,top] plates", "[two|bottom,top] plates one above the other", "a plate above another plate",
            "[two|bottom,top] plates on standoffs", "[two|bottom,top] flat plates with a gap between them", "[two|bottom,top] plates screwed together with spacers"],
           ["for a project", "for my electronics", "for a circuit board"], [],
           [area(("length", "width"), "bottom", (80, 60), (300, 200)), count("spacers", "spacer", [3, 4, 6], "", "with {} spacers|on {} spacers"), material, material, printed, ANY], ("length", "width", "gap"), "furniture"),
    Design("pedestal", 2.5, "Round top on a column", _pedestal, {"diameter": 220, "height": 100},
           ["cake stand", "pedestal", "display pedestal", "cupcake stand", "pedestal table", "bistro table", "bird bath stand", "fruit stand", "trophy stand"],
           ["something to show a cake on", "something to put a wedding cake on", "a round plate on a column", "a round top on a central leg", "something to display a trophy on"],
           ["for a wedding", "for my birthday", "for a bakery", "for a statue", "for the kitchen", "for a shop window"],
           ["I'm baking a cake and need something to present it on."],
           [size("diameter", "top", "diameter", 140, 400, 10, "across|in diameter|wide"), tall(80, 300), material, material, printed, ANY], ("diameter", "height"), "furniture"),
    Design("roll", 1.5, "Upright post on a round base", _roll, {"diameter": 140, "height": 260},
           ["paper towel holder", "kitchen roll holder", "ring holder", "bracelet holder", "toilet paper stand", "paper towel stand", "ring toss post", "donut stand", "kitchen paper holder"],
           ["something to put a paper towel roll on", "a post on a round base", "an upright rod on a base", "something to stack toilet rolls on", "something to hold my kitchen roll", "a post that stands on its own"],
           ["for the kitchen", "for the bathroom", "for my counter"], ["my paper towels keep rolling away"],
           [tall(150, 400), tall(150, 400), material, printed, ANY], ("diameter", "height"), "furniture"),
    Design("phone", 3, "Stand with a back and a lip", _lean, {"length": 80, "depth": 80, "height": 90},
           ["phone stand", "phone holder", "smartphone stand", "iPhone stand", "business card holder", "cell phone stand", "phone dock", "desk phone stand", "calendar stand"],
           ["something to lean my phone against", "something that holds my phone upright", "something to prop up my phone", "a stand for my phone", "a holder for my phone", "something to stand my phone on while I cook", "something to hold business cards"],
           ["for my desk", "for my nightstand", "for video calls", "for the kitchen", "for watching videos"],
           ["My phone keeps falling over, make something to hold it.", "I want to watch videos while I cook, make something for my phone."],
           [size("length", "base", "length", 60, 120, 5, "wide"), tall(70, 160), material, material, printed, ANY], ("length", "depth", "height"), "lean"),
    Design("book", 3, "Book stand with a back and a lip", _lean, {"length": 200, "depth": 120, "height": 160},
           ["tablet stand", "book stand", "cookbook stand", "iPad stand", "picture stand", "recipe book holder", "music stand for a table", "plate display stand", "sign holder", "photo stand", "menu stand", "cookbook holder"],
           ["something to lean a tablet against", "something that holds a book upright", "something to hold my cookbook", "a stand for my tablet", "something to prop up a picture", "a stand for a picture frame", "something to show a painting on",
            "something to hold sheet music on my desk"],
           ["for the kitchen", "for my desk", "for reading", "for a decorative plate", "for my grandma"],
           ["My cookbook always falls shut, I need something to stand it on.", "I read recipes on my tablet and need something to lean it on."],
           [size("length", "base", "length", 150, 350, 10, "wide"), tall(100, 260), material, material, printed, ANY], ("length", "depth", "height"), "lean"),
    Design("bookend", 2, "Bookend", _bookend, {"length": 100, "width": 120, "height": 140},
           ["bookend", "book end", "end stop for a row of books", "bookend", "book support", "L-shaped stand"],
           ["something to keep my books from falling over", "something that stops books tipping over", "a plate standing upright on a base", "an upright plate on a base", "something that holds books up at the end of a row", "a stop for a row of books"],
           ["for my shelf", "for heavy books", "for my records", "for DVDs"], ["My books keep falling over on the shelf."],
           [tall(100, 250), size("width", "base", "width", 80, 200, 10, "wide"), material, material, printed, ANY], ("length", "width", "height"), "lean"),
    Design("napkin", 1.5, "Holder with two walls", _napkin, {"length": 140, "width": 60, "height": 90},
           ["napkin holder", "letter holder", "mail holder", "serviette holder", "envelope holder", "tablet slot"],
           ["something to keep napkins in", "something that holds my letters", "[two|wall_1,wall_2] walls on a base to hold letters", "something for the mail on my desk", "something to stand envelopes in"],
           ["for the kitchen table", "for my desk", "for a restaurant", "for the hallway"], ["My mail is lying everywhere, make something to hold it."],
           [size("length", "base", "length", 100, 240, 10, "long|wide"), material, material, printed, ANY], ("length", "width", "height"), "lean"),
    Design("dividers", 2, "Rack with dividers", _dividers, {"height": 80, "walls": 5},
           ["toast rack", "file sorter", "dish rack", "plate rack", "record rack", "vinyl record holder", "drying rack for plates", "paper sorter", "magazine rack", "cutting board rack", "folder organizer", "desk organizer for files", "pan lid rack"],
           ["something to dry plates in", "something to sort my papers with", "something to stand plates in", "a base with dividers", "something to keep my records upright", "something to hold toast", "a base with upright dividers to sort files"],
           ["for my desk", "for the kitchen", "for my vinyl", "for baking trays", "for pot lids", "for the office"], ["My papers are a mess, I need something to sort them."],
           [count("walls", "divider", [3, 4, 6, 7], "", "with {} dividers"), count("walls", "divider", [3, 4, 5, 6], "", "with {} dividers"), material, material, printed, PLAIN], (), "lean"),
    Design("bench", 2.5, "Small bench", _bench, {"length": 240, "width": 90, "height": 100},
           ["bench", "footstool", "step stool", "foot rest", "garden bench", "step", "shoe bench", "park bench", "foot stool", "footrest"],
           ["something to rest my feet on", "a seat on [two|side_1,side_2] side panels", "something to step on", "something to reach the top shelf with", "a plank on [two|side_1,side_2] supports", "a bench without a back"],
           ["for the garden", "for my hallway", "for under my desk", "for the bathroom", "for my kid", "for a dollhouse"],
           ["I can't reach the top cupboard, make me a step.", "My feet don't reach the floor at my desk."],
           [area(("length", "width"), "seat", (160, 70), (500, 250)), size("length", "seat", "length", 160, 600), tall(80, 300), material, material, printed, ANY, ANY], ("length", "width", "height"), "furniture"),
    Design("bridge", 2, "Model bridge on two piers", _bridge, {"length": 300, "width": 80, "height": 60},
           ["bridge", "model bridge", "toy bridge", "train bridge", "bridge with railings", "footbridge"],
           ["something my toy trains can cross", "a bridge for toy cars", "a deck on [two|pier_1,pier_2] piers", "something that goes over my toy river"],
           ["for my train set", "for a model railway", "for toy cars", "for a school project", "for a diorama", "for my koi pond model"],
           ["My son wants a bridge for his toy trains."],
           [size("length", "deck", "length", 200, 600), tall(60, 150), material, material, printed, ANY, ANY], ("length", "width", "height"), "furniture"),
    Design("tubes", 2.5, "Rack with round holes", _tubes, {"hole": 16, "height": 60, "holes": 8},
           ["pen holder", "test tube rack", "pencil holder", "marker stand", "screwdriver rack", "paint brush holder", "toothbrush holder", "test tube stand", "pen stand", "tool holder with holes", "makeup brush holder"],
           ["something to keep my pens in", "something to stand test tubes in", "a plate with holes to put pens in", "something that holds my screwdrivers", "a holder for my paint brushes", "something to stick my pencils in"],
           ["for my desk", "for the lab", "for my workshop", "for chemistry class", "for the bathroom", "for my students"], ["My pens are all over my desk.", "I can never find a pen, make something to keep them in."],
           [holes, holes, material, material, printed, PLAIN], (), "lean"),
    Design("headphones", 2, "Post with a bar on top", _headphones, {"length": 120, "width": 120, "height": 220},
           ["headphone stand", "headset stand", "headphone holder", "necklace stand", "jewelry stand", "headset holder", "hat stand", "earphone stand"],
           ["something to hang my headphones on", "a place for my headset", "a post with a bar across the top", "something to hang necklaces on", "somewhere to put my headphones"],
           ["for my desk", "for my gaming setup", "for my dresser"], ["My headphones always lie on the floor."],
           [tall(180, 350), material, material, printed, ANY], ("length", "width", "height"), "lean"),
    Design("box", 3, "Box with a screwed-on lid", _box(True), {"length": 120, "width": 80, "height": 50},
           ["box", "box with a lid", "jewelry box", "storage box", "lunch box", "project box", "electronics enclosure", "enclosure", "gift box", "parts box", "case for a circuit board", "junction box", "keepsake box", "tool box", "toolbox", "screw box"],
           ["something to keep my screws in", "a box I can close", "a box to keep small parts in", "a case for my Raspberry Pi", "a case for my Arduino", "something to put my electronics in", "a container with a lid", "a box for my rings"],
           ["for screws", "for my desk", "for my LEGO bricks", "for my workshop", "for small parts", "for batteries", "for a present", "for tea bags"],
           ["My screws are all over the place, make me a box.", "I need to protect a circuit board from dust."],
           [area(("length", "width"), "box", (80, 50), (250, 180)), size("length", "box", "length", 90, 300), material, printed, ANY, ANY, PLAIN], ("length", "width", "height"), "box"),
    Design("tray", 2, "Open box", _box(False), {"length": 180, "width": 120, "height": 50},
           ["tray", "open box", "crate", "storage bin", "desk tray", "box without a lid", "parts bin", "planter box", "cat litter box", "bin", "toy box without a lid", "key tray", "sorting tray", "letter tray", "seed tray"],
           ["something to put my keys in when I come home", "a box that is open at the top", "a tray for my tools", "something to throw my toys in", "somewhere to put my coins", "a container without a lid"],
           ["for my keys", "for my tools", "for the hallway", "for toys", "for seedlings", "for my desk"], ["I always lose my keys, make something to put them in."],
           [area(("length", "width"), "box", (80, 60), (350, 250)), size("length", "box", "length", 130, 400), material, printed, ANY, ANY, PLAIN], ("length", "width", "height"), "box"),
    Design("cup", 2.5, "Round container, open at the top", _cup, {"diameter": 80, "height": 100},
           ["cup", "pencil cup", "vase", "flower pot", "plant pot", "pen cup", "round container", "tumbler", "bucket", "cylinder with a bottom", "utensil holder", "round bin", "toothbrush cup", "waste paper bin", "planter", "pot for a plant"],
           ["something to drink from", "something to put flowers in", "something to plant my basil in", "a round pot", "something to carry water in", "a round container for my pens", "a container for my cooking spoons"],
           ["for tulips", "for my desk", "for herbs", "for my windowsill", "for a cactus", "for the bathroom"], ["Someone gave me flowers and I have nothing to put them in."],
           [size("diameter", "cup", "diameter", 40, 200, 10, "across|in diameter|wide"), tall(60, 250), tall(60, 250), material, printed, ANY, ANY, PLAIN], ("diameter", "height"), "box"),

    Design("turntable", 5, "Motor-driven turntable", _turntable, {"diameter": 120},
           ["turntable", "turntable", "motorised turntable", "motorized turntable", "rotating platform", "rotating display stand", "electric turntable", "pottery wheel", "spinning platform", "revolving stage", "photo turntable", "rotating plate",
            "rotating table", "spinning display", "rotary table", "motorized lazy susan", "cake turntable with a motor", "rotating stage", "turning platform"],
           ["something that spins a cake", "something that slowly rotates a product for photos", "a plate that turns by itself", "a disc that a motor turns", "something that spins", "a thing that rotates", "a spinning disc", "something that turns a model around",
            "a platform that spins", "a motor that spins a disc", "something to rotate a camera target", "a machine that spins things", "something that makes my figurine turn", "a motor turning a plate on legs"],
           ["for product photos", "for my cake", "for a shop window", "for my figurines", "for a display case", "for spin art", "for taking pictures", "for pottery", "for my desk"],
           ["I sell shoes online and want to film them from every side.", "I want to photograph things from all sides.", "I want my trophy to spin slowly.", "I want to decorate a cake while it turns."],
           [size("diameter", "disc", "diameter", 100, 300, 10, "across|in diameter|wide", "{}"), size("diameter", "disc", "diameter", 100, 300, 10, "across|in diameter|wide", "{}"), material, printed, ANY, ANY], ("diameter",), "motor"),
    Design("carousel", 2, "Motor-driven carousel", _carousel, {"diameter": 160, "poles": 6},
           ["carousel", "merry-go-round", "toy carousel", "merry go round", "music box carousel without the music", "model carousel", "fairground carousel"],
           ["a ride that goes round with a roof on it", "something like a merry-go-round", "a roundabout with poles and a roof", "a spinning ride for dolls"],
           ["for my daughter", "for a model fairground", "for a school project", "for my toy horses", "for a doll"], ["My kids love the fair, make a little merry-go-round."],
           [count("poles", "pole", [4, 5, 8], "", "with {} poles"), size("diameter", "disc", "diameter", 130, 260, 10, "across|in diameter|wide"), material, printed, WHEELED], ("diameter",), "motor"),
    Design("susan", 3, "Turntable on a ball bearing, turned by hand", _susan, {"diameter": 180},
           ["lazy susan", "lazy susan", "hand-turned turntable", "lazy suzan", "spinning tray", "spinning spice tray", "rotating tray", "turntable without a motor", "manual turntable", "free-spinning turntable", "rotating serving tray", "cake decorating turntable",
            "revolving tray"],
           ["a turntable I can spin by hand", "a round tray that turns", "something so everyone can reach the salt", "a tray I can spin by hand", "a disc that spins freely on a bearing", "a turntable that spins freely"],
           ["for the dinner table", "for spices", "for the kitchen", "for board games", "for decorating cakes", "for painting miniatures"], ["We can never reach the sauces at dinner, make something that turns."],
           [size("diameter", "disc", "diameter", 140, 400, 10, "across|in diameter|wide", "{}"), size("diameter", "disc", "diameter", 140, 400, 10, "across|in diameter|wide"), material, material, ANY, ANY], ("diameter",), "hand"),

    Design("robot", 6, "", _robot, {},
           ["robot", "robot", "robot base", "robot chassis", "mobile robot", "rover", "robot on wheels", "driving robot", "wheeled robot", "robot platform", "[two|wheel_l,wheel_r]-wheeled robot", "[two|wheel_l,wheel_r]-wheel robot", "robot vacuum base",
            "robot that drives around", "robot I can drive", "delivery robot", "robot kit", "robot with [two|wheel_l,wheel_r] wheels", "robot with [two|motor_l,motor_r] motors", "battle bot base"],
           ["something that drives around", "a little robot that rolls around", "a robot for my kid to program", "something on wheels that drives by itself", "a base for my robot", "the bottom part of a robot", "a vehicle with [two|wheel_l,wheel_r] driven wheels",
            "a machine that can drive across the floor", "a moving platform", "a thing that drives"],
           ["for school", "for my robotics class", "for a beginner", "for my Arduino", "for my Raspberry Pi", "for a competition", "for my kids", "for carrying snacks"],
           ["I want to get into robotics, what can you make?", "I want to build my first robot.", "My son wants a robot.", "let's build a robot together"],
           [duty("payload", "payload_kg", [0.25, 0.5, 1.5, 2, 2, 2.5, 3], "kg", "that carries {}|that can carry {}|that holds {}|to carry {}", "It has to carry {}.|It should be able to carry {}."),
            duty("payload", "payload_kg", [0.5, 2, 3], "kg", "that carries {}|that can carry {}|for a load of {}"), size("wheel", "wheel_l,wheel_r", "diameter", 80, 130, 5, own="wheels") , duty("slope", "slope_deg", [3, 8, 10], "degree slope", "that can climb a {}|that drives up a {}", "It must climb a {}."),
            printed, WHEELED, WHEELED], (), "robot"),
    Design("car", 5, "Base with a motor for each of its four wheels", _driven, {"wheels": 4, "wheel": 90, "width": 120, "payload": 1},
           ["robot car", "[four|wheel_1,wheel_2,wheel_3,wheel_4]-wheeled robot", "[four|wheel_1,wheel_2,wheel_3,wheel_4]-wheel drive robot", "[4|wheel_1,wheel_2,wheel_3,wheel_4]WD robot", "[4|wheel_1,wheel_2,wheel_3,wheel_4]-wheel robot", "motorised car", "motorized car",
            "electric toy car", "robot buggy", "RC car chassis", "car with motors", "robot with [four|wheel_1,wheel_2,wheel_3,wheel_4] wheels", "robot with [4|wheel_1,wheel_2,wheel_3,wheel_4] wheels", "car that drives", "car that drives itself forward", "[four|wheel_1,wheel_2,wheel_3,wheel_4] wheel drive car",
            "all-wheel-drive robot", "motorized cart", "robot truck"],
           ["a car with a motor on every wheel", "a robot that looks like a car", "a robot with [four|wheel_1,wheel_2,wheel_3,wheel_4] driven wheels", "a chassis with [four|wheel_1,wheel_2,wheel_3,wheel_4] powered wheels", "something like an RC car",
            "a vehicle with [four|motor_1,motor_2,motor_3,motor_4] motors", "a base for a remote control car"],
           ["for school", "for my kid", "for my robotics club", "for driving outside", "for a race", "for rough ground", "for my Arduino"],
           ["My son wants a robot car.", "We're racing robots at school and I need a car."],
           [duty("payload", "payload_kg", [0.5, 2, 2, 3], "kg", "that carries {}|that can carry {}|to carry {}"), size("wheel", "wheel_1,wheel_2,wheel_3,wheel_4", "diameter", 80, 130, 5, own="wheels"), material, printed, WHEELED], ("wheel", "width"), "robot"),
    Design("rover", 2, "Base with a motor for each of its six wheels", _driven, {"wheels": 6, "wheel": 90, "width": 120, "payload": 1},
           ["[six|wheel_1,wheel_2,wheel_3,wheel_4,wheel_5,wheel_6]-wheeled rover", "Mars rover", "[six|wheel_1,wheel_2,wheel_3,wheel_4,wheel_5,wheel_6]-wheeled robot", "[6|wheel_1,wheel_2,wheel_3,wheel_4,wheel_5,wheel_6]-wheel robot", "moon rover", "space rover",
            "robot with [six|wheel_1,wheel_2,wheel_3,wheel_4,wheel_5,wheel_6] wheels", "[6|wheel_1,wheel_2,wheel_3,wheel_4,wheel_5,wheel_6]x[6|motor_1,motor_2,motor_3,motor_4,motor_5,motor_6] robot", "planet rover"],
           ["a robot like the ones on Mars", "something like the Mars rover", "a vehicle with [six|wheel_1,wheel_2,wheel_3,wheel_4,wheel_5,wheel_6] driven wheels", "a robot to explore the moon"],
           ["for school", "for my space project", "for rough ground", "for a science fair", "for the garden"], ["We're doing a project about Mars and need a rover."],
           [duty("payload", "payload_kg", [2, 3], "kg", "that carries {}|that can carry {}"), size("wheel", "wheel_1,wheel_2,wheel_3,wheel_4,wheel_5,wheel_6", "diameter", 80, 120, 5, own="wheels"), printed, SAME], (), "robot"),
    Design("toy_car", 3, "Push-along car on two axles", _rolling(True), {"length": 180, "width": 80, "wheel": 64},
           ["toy car", "push car", "toy truck", "model car", "pull-along toy", "car for my kid to push", "push-along car", "pinewood derby car", "car without a motor", "soapbox car model", "car"],
           ["a car my son can push around", "a car that rolls down a ramp", "a car with [four|wheel_1,wheel_2,wheel_3,wheel_4] wheels and no motor", "something my kid can push around the floor", "a simple car that rolls"],
           ["for my son", "for my daughter", "for a toddler", "for a ramp race", "for Christmas"], ["It's my nephew's birthday and he loves cars."],
           [size("length", "deck", "length", 150, 300), size("wheel", "wheel_1,wheel_2,wheel_3,wheel_4", "diameter", 60, 90, 2, own="wheels"), material, how_big({"small": 1.0, "little": 1.0, "simple": 1.0, "big": BIG, "large": BIG})], ("length", "width"), "wheels"),
    Design("cart", 3, "Flat cart on two axles", _rolling(False), {"length": 240, "width": 140, "wheel": 64},
           ["cart", "trolley", "wagon", "dolly", "hand cart", "rolling platform", "flatbed cart", "[four|wheel_1,wheel_2,wheel_3,wheel_4]-wheeled cart", "pull cart", "plant trolley", "cart with [four|wheel_1,wheel_2,wheel_3,wheel_4] wheels", "moving dolly", "rolling base",
            "board on wheels"],
           ["something to roll heavy things around on", "a platform on wheels I can push", "a board with wheels under it", "something to move my plants around with", "a flat thing with [four|wheel_1,wheel_2,wheel_3,wheel_4] wheels", "something with wheels to put boxes on"],
           ["for moving boxes", "for my plants", "for the warehouse", "for my garage", "for groceries", "for moving furniture"], ["My plant pots are too heavy to carry.", "I have to move a lot of boxes."],
           [area(("length", "width"), "deck", (180, 120), (500, 300)), size("length", "deck", "length", 180, 500), size("wheel", "wheel_1,wheel_2,wheel_3,wheel_4", "diameter", 60, 100, 2, own="wheels"), material, WHEELED], ("length", "width"), "wheels"),
    Design("wheelset", 1.5, "Two wheels on an axle", _wheelset, {"length": 140, "wheel": 80},
           ["wheelset", "wheel set", "set of wheels on an axle", "axle with [two|wheel_1,wheel_2] wheels", "axle with wheels"],
           ["[two|wheel_1,wheel_2] wheels on an axle", "[two|wheel_1,wheel_2] wheels joined by a rod", "an axle with a wheel on each end", "a shaft with a wheel at both ends", "wheels on a shaft", "some wheels on an axle"],
           ["for a cart", "for my wagon", "for a toy train", "for my project"], [],
           [size("length", "axle", "length", 100, 250, 10, own="a axle"), size("wheel", "wheel_1,wheel_2", "diameter", 50, 120, 10, own="wheels"), material, PLAIN], ("length", "wheel"), "wheels"),

    Design("arm", 6, "Robot arm with two joints", _arm_two, {"arm": 150, "forearm": 100},
           ["robot arm", "robot arm", "robotic arm", "mechanical arm", "[two|motor,elbow_motor]-joint robot arm", "robot arm with [two|motor,elbow_motor] joints", "SCARA arm", "drawing robot arm", "jointed arm", "arm with [two|motor,elbow_motor] joints",
            "arm with an elbow", "articulated arm", "industrial robot arm", "robot arm with [two|motor,elbow_motor] motors", "moving arm"],
           ["an arm that can reach for things", "something that moves like an arm", "an arm with a shoulder and an elbow", "a robot that can reach things on my desk", "an arm like the ones in car factories", "something to reach across my desk", "an arm that bends in the middle"],
           ["for my desk", "for school", "for a factory model", "for drawing", "for my robotics class", "for a beginner", "for my lab", "for moving parts around"],
           ["I want a robot that can reach things for me.", "I'd love to have one of those factory robots on my desk."],
           [size("arm", "arm", "length", 150, 220, 10, own="a upper arm"), size("forearm", "forearm", "length", 60, 140, 10, own="a forearm"), material, printed, SAME], (), "motor"),
    Design("arm_3", 1.5, "Robot arm with three joints", _arm_three, {"arm": 150, "forearm": 130},
           ["[three|motor,elbow_motor,wrist_motor]-joint robot arm", "robot arm with [three|motor,elbow_motor,wrist_motor] joints", "robot arm with [3|motor,elbow_motor,wrist_motor] joints", "robot arm with [three|motor,elbow_motor,wrist_motor] motors", "[3|motor,elbow_motor,wrist_motor]-axis robot arm", "[three|motor,elbow_motor,wrist_motor]-jointed arm", "robot arm with a wrist", "[3|motor,elbow_motor,wrist_motor] axis arm", "arm with [three|motor,elbow_motor,wrist_motor] joints"],
           ["an arm with a shoulder, an elbow and a wrist", "a robot arm that bends in [three|motor,elbow_motor,wrist_motor] places", "an arm with [three|motor,elbow_motor,wrist_motor] motors", "an arm that can turn its hand"],
           ["for my desk", "for school", "for my robotics class", "for my lab", "for a beginner"], [],
           [size("arm", "arm", "length", 150, 220, 10, own="a upper arm"), size("forearm", "forearm", "length", 130, 180, 10, own="a forearm"), material, printed, SAME], (), "motor"),
    Design("sweep", 2.5, "Arm turned by a motor", _arm_one, {"arm": 140},
           ["motorised arm", "motorized arm", "swinging arm", "rotating arm", "sweeping arm", "arm on a motor", "motor-driven arm", "arm with just a motor", "spinning arm"],
           ["a motor that swings an arm", "something that swings an arm around", "an arm that goes round and round", "something that sweeps across a table", "a motor with an arm that turns", "an arm that a motor turns"],
           ["for a demo", "for a sorting machine", "for my cat to chase", "for a school project"], ["I want something that pushes marbles off a table."],
           [size("arm", "arm", "length", 80, 200, 10, own="a arm"), size("arm", "arm", "length", 80, 200, 10, own="a arm"), material, printed, ANY], ("arm",), "motor"),
    Design("barrier", 2, "Barrier arm on a motor", _barrier, {"arm": 200},
           ["parking barrier", "barrier gate", "boom gate", "car park barrier", "toll gate", "railway crossing barrier", "boom barrier", "toy parking gate", "level crossing gate"],
           ["a barrier that goes up and down", "a gate arm that lifts", "something like the barrier at a parking garage", "an arm that goes up to let cars through"],
           ["for toy cars", "for my model railway", "for a model city", "for a parking garage model"], ["My kid is building a car park and wants a barrier."],
           [size("arm", "arm", "length", 120, 300, 10, own="a arm"), material, printed, PLAIN], (), "motor"),
    Design("gearbox", 6, "", _gearbox, {"ratio": 2.5},
           ["gearbox", "gearbox", "gear reduction", "gear reducer", "speed reducer", "reduction gearbox", "gearbox for a motor", "gearbox for a stepper motor", "torque multiplier", "transmission", "geared motor", "motor with a gearbox", "gear drive",
            "spur gear gearbox", "stepper gearbox", "gear motor"],
           ["something that makes a motor slower and stronger", "something to slow a motor down", "something that gives my motor more torque", "gears that make a motor stronger", "something that trades speed for torque", "gears to slow down a motor",
            "a box of gears for my motor", "something that makes a motor turn slower"],
           ["for my robot", "for a winch", "for a school project", "for more torque", "for my stepper", "for a garage door model"],
           ["My motor is too weak.", "My motor spins too fast, can you slow it down?", "my motor is too fast and has no power", "My motor isn't strong enough to lift the arm."],
           [ratio([2, 3, 4, 5]), ratio([2, 3, 4, 5]), ratio([2, 2.5, 3, 4, 5]), duty("torque", "load_torque_ncm", [20, 40, 60, 75], "Ncm", "for a load of {}|that delivers {}|that turns a load of {}", "It has to deliver {}."), SAME], (), "gears"),
    Design("gears", 2.5, "Two meshing gears on a plate", _gears, {"ratio": 2},
           ["gear demo", "gear toy", "set of gears", "gear model", "gear display", "gear train", "set of meshing gears"],
           ["[two|gear_1,gear_2] gears that turn each other", "[two|gear_1,gear_2] gears that mesh", "a small gear and a big gear", "gears I can turn by hand", "something that shows how gears work", "[two|gear_1,gear_2] gears on a board", "some gears that turn together",
            "a big gear driven by a small gear"],
           ["for my physics class", "for teaching", "for my kids", "for a museum", "for a science fair"], ["I teach physics and want to show how gears work."],
           [material, PLAIN], (), "gears"),
    Design("gripper", 5, "", _gripper, {},
           ["gripper", "gripper", "robot gripper", "robot hand", "claw", "robot claw", "grabber", "mechanical claw", "[two|finger_a,finger_b]-finger gripper", "claw machine claw", "gripper for a robot arm", "robotic claw", "motorised claw", "pincer", "picker", "[two|finger_a,finger_b]-fingered gripper",
            "clamp that opens and closes", "robotic gripper"],
           ["something that can grab things", "something to pick up small objects", "something that picks up an egg", "a claw that opens and closes", "a hand for my robot", "something that grabs a can", "something that can pick up a ball", "a thing that holds stuff and lets go",
            "something to pick up a cup", "[two|finger_a,finger_b] fingers that close on things", "something like a claw machine", "a tool that grips parts"],
           ["for my robot", "for my robot arm", "for picking up blocks", "for small boxes", "for sorting", "for school", "for picking up cans"],
           ["My robot needs a hand.", "I want my robot to pick things up."],
           [duty("mass", "payload_kg", [0.05, 0.08, 0.15, 0.2], "kg", "that can lift {}|that holds {}|that can pick up {}", "It has to hold {}."), size("finger", "finger_a,finger_b", "length", 70, 120, 10, own="fingers"), SAME, duty("object", "object_width", [20, 25, 30, 35, 45], "mm wide object", "that grips a {}|for a {}", "It has to grip a {}."), SAME],
           (), "motor"),

    Design("motor_stand", 2, "", _motor_stand, {"wheel": 60},
           ["motor stand with a wheel", "wheel on a motor stand", "motor with a wheel on a stand", "powered wheel", "motor test stand", "driven wheel on a base", "wheel driven by a motor"],
           ["a motor on a stand that turns a wheel", "a wheel that a motor turns", "something that spins a wheel", "a motor on a base with a wheel", "a wheel with its own motor on a base"],
           ["for testing", "for a demo", "for my class"], [], [about("wheel", "wheel", 40, 60, 5), SAME], (), "motor"),
    Design("motor_mount", 2, "", _motor_mount, {},
           ["motor mount", "motor holder", "motor bracket", "stepper motor mount", "stepper holder", "mount for a [NEMA 17|hw:motor]", "motor stand", "stand for a motor", "[NEMA 17|hw:motor] mount", "[NEMA 17|hw:motor] holder", "motor support"],
           ["something to hold a motor", "something to hold a [NEMA 17|hw:motor] motor", "a motor on a bracket", "a bracket that holds a motor", "something to bolt my stepper to", "a motor screwed to a base", "a holder for my stepper motor"],
           ["for my project", "for testing", "for my workbench", "for my CNC", "for a demo"], ["My motor keeps rolling off the table."], [PLAIN, SAME], (), "motor"),
    Design("motor_wheel", 1.5, "Motor with a wheel", _motor_wheel, {"wheel": 60},
           ["motor with a wheel", "wheel on a motor", "stepper with a wheel", "motor and wheel"], ["a wheel straight on a motor shaft", "just a motor with a wheel on it", "a motor with a wheel on its shaft", "only a motor and a wheel"],
           ["for my robot", "for a project", "for a test"], [], [about("wheel", "wheel", 40, 150), material, PLAIN], ("wheel",), "motor"),
    Design("motor_disc", 1.5, "Motor with a disc", _motor_disc, {"diameter": 80},
           ["motor with a disc", "disc on a motor", "spinning disk on a motor shaft", "motor with a flywheel", "flywheel on a motor"], ["just a motor with a disc on it", "a motor with a round plate on its shaft", "only a motor and a disc"],
           ["for a demo", "for a project", "for an experiment"], [], [about("diameter", "disc", 40, 150), material, PLAIN], ("diameter",), "motor"),
    Design("winch", 3, "Spool on a motor", _winch, {"diameter": 48},
           ["winch", "motorised spool", "spool winder", "motorized winch", "motorised reel", "electric winch", "filament winder", "thread winder", "yarn winder", "cable winder", "bobbin winder", "string winder", "electric reel", "wire winder", "winding machine", "fishing line winder"],
           ["something that winds up string", "something to wind thread onto a spool", "a motor that turns a spool", "something that reels in a line", "a machine that winds yarn", "something that rolls up my cable", "a motor with a spool on it"],
           ["for my kite", "for sewing thread", "for filament", "for fishing line", "for a toy crane", "for my workshop", "for yarn"], ["I have loose filament that needs to go on a spool.", "My yarn is a tangled mess, make something that winds it up."],
           [size("diameter", "spool", "diameter", 40, 65, 5, own="a spool"), material, printed, PLAIN], (), "motor"),
    Design("crank", 3, "Spool with a hand crank", _crank, {"diameter": 60},
           ["hand winch", "hand-cranked winch", "manual winch", "kite reel", "cable reel", "hand reel", "reel with a crank", "spool with a crank", "hand-cranked spool", "crank reel", "extension cord reel", "hose reel", "reel", "windlass", "manual reel"],
           ["something to roll up my cable by hand", "a spool I can turn with a handle", "a crank that winds up string", "something to wind a rope up with by hand", "a reel with a handle", "a spool with a handle to turn it", "something with a crank"],
           ["for the garden", "for my kite", "for Christmas lights", "for extension cords", "for a well model", "for my boat model"], ["My extension cord is always tangled, I want to crank it up."],
           [size("diameter", "spool", "diameter", 40, 80, 5, own="a spool"), material, PLAIN], (), "hand"),
    Design("roller", 2, "Roller in ball bearings", _roller, {"diameter": 50},
           ["roller", "rolling drum", "idler roller", "roller on bearings", "drum on a shaft", "roller stand", "paint roller stand", "guide roller", "roller support", "foot roller"],
           ["a drum that spins freely", "a cylinder that turns on a shaft", "something to roll a pipe on", "a roller that turns in bearings", "a roller for my feet", "a roller to feed paper over"],
           ["for a pipe", "for my feet", "for paper", "for my table saw", "for fabric"], [], [size("diameter", "roller", "diameter", 30, 80, 5, "across|in diameter", "{}"), material, PLAIN], (), "hand"),
    Design("shaft", 2, "Shaft in two ball bearings", _shaft, {"length": 130},
           ["shaft in bearings", "axle in bearings", "shaft on bearings", "rotating shaft", "shaft stand", "bearing stand", "shaft that spins freely", "free-spinning axle", "shaft support", "rotisserie spit stand"],
           ["a rod that spins freely", "a shaft turning in [two|bearing_1,bearing_2] bearings", "something to hold a spinning shaft", "an axle that turns in ball bearings", "a shaft held at both ends", "a rod I can spin by hand", "a shaft in ball bearings on a plate"],
           ["for my project", "for a test", "for a workshop demo", "for teaching"], [], [size("length", "shaft", "length", 100, 260, 10, own="a shaft"), size("length", "shaft", "length", 100, 260, 10, own="a shaft"), PLAIN], (), "hand"),
    Design("prize", 2.5, "Upright wheel that spins on ball bearings", _prize, {"diameter": 160},
           ["prize wheel", "wheel of fortune", "spinning wheel", "raffle wheel", "spin the wheel game", "lucky wheel", "wheel to spin for prizes", "party wheel", "roulette wheel", "decision wheel"],
           ["a wheel you spin to win a prize", "a big wheel I can spin by hand", "a wheel that decides who does the dishes", "an upright wheel that spins", "something to spin at a party", "a wheel that keeps spinning when I push it"],
           ["for a party", "for a fair", "for our shop", "for a fundraiser", "for my classroom", "for game night"], ["We never agree on what to eat, make a wheel that decides.", "We're having a school fair and need a game."],
           [size("diameter", "wheel", "diameter", 120, 300, 10, "across|in diameter", "{}"), material, how_big({"small": SMALL, "little": SMALL, "big": BIG, "large": BIG})], ("diameter",), "hand"),
    Design("seesaw", 2, "Seesaw on ball bearings", _seesaw, {"length": 260},
           ["seesaw", "see-saw", "teeter-totter", "toy seesaw", "balance beam", "rocker", "teeter totter", "tilting plank"],
           ["a plank that tips up and down", "a board that rocks on an axle", "something dolls can rock on", "a beam that tilts in the middle", "something that shows how a lever works"],
           ["for dolls", "for my hamster", "for physics class", "for a playground model", "for my parrot"], ["I want to teach my class about levers."],
           [size("length", "plank", "length", 180, 400), size("length", "plank", "length", 180, 400, 10, own="a plank"), material, PLAIN], (), "hand"),
    Design("stirrer", 2.5, "Motor-driven stirrer on legs", _stirrer, {"height": 130},
           ["stirrer", "mixer", "pot stirrer", "paint mixer", "paint stirrer", "automatic stirrer", "motorised stirrer", "motorized stirrer", "stirring machine", "drink stirrer", "sauce stirrer", "tea stirrer", "cocktail mixer", "epoxy mixer"],
           ["something that stirs my soup", "something to mix paint", "a paddle that a motor turns", "something that stirs a pot for me", "something that keeps my sauce moving", "a machine that stirs my coffee", "a motor that stirs a cup"],
           ["for the kitchen", "for paint", "for my lab", "for a cup of tea", "for resin", "for soup"], ["My sauce always burns because I forget to stir it.", "I'm tired of stirring risotto."],
           [size("height", "leg_1,leg_2,leg_3,leg_4", "height", 100, 220, 10, own="legs"), material, printed, PLAIN], (), "motor"),
]


# ------------------------------------------------------------------------------------------ what can't be made
NO = "cannot FORGE's parts include no "
LARGE = "cannot FORGE's parts are at most 1000 mm long"
NOT_A_MACHINE = "cannot FORGE builds machines out of solid parts, and this is not one"
NO_REQUEST = "cannot the request names nothing to build"
# (the rest of the sentence, things by name, whole phrases)
MISSING: list[tuple[str, list[str], list[str]]] = [
    (NO + "propellers", ["drone", "quadcopter", "helicopter", "toy helicopter", "toy plane with a propeller", "wind turbine", "flying robot", "hovercraft", "propeller plane", "flying drone", "windmill", "motor boat", "submarine"],
     ["something that flies", "a robot that can fly", "a drone that delivers packages", "something that hovers over my desk", "a drone for filming"]),
    (NO + "wings", ["airplane", "plane", "glider", "paper plane launcher", "jet", "ornithopter", "flying bird"], ["an aeroplane that really flies", "something with wings that flaps", "a bird that flies"]),
    (NO + "steering parts", ["bicycle", "bike", "scooter", "kick scooter", "tricycle", "go-kart", "soapbox racer I can steer", "car with a steering wheel", "wheelchair", "skateboard", "unicycle", "car I can steer"],
     ["something I can ride to school", "a car that can turn its front wheels", "a vehicle with a steering wheel", "a robot with Ackermann steering"]),
    (NO + "engines or pumps", ["motorcycle", "lawn mower", "chainsaw", "petrol engine", "steam engine", "V8 engine", "rocket", "jet engine", "water pump", "fish tank pump", "water gun", "squirt gun", "fountain", "leaf blower", "pressure washer", "real car", "tractor", "jetpack",
                                "aquarium pump", "bicycle pump", "soda machine", "washing machine", "dishwasher", "steam cleaner"], ["a car with an engine", "something that pumps water", "something that empties my flooded basement", "a rocket that goes to space", "something that waters my plants", "a car that runs on petrol"]),
    (NO + "belts or pulleys", ["treadmill", "conveyor belt", "conveyor", "belt sander", "belt drive", "escalator", "sushi conveyor", "belt-driven turntable"],
     ["a belt that moves boxes along", "something that carries parts along on a belt", "a motor that drives a wheel with a belt", "a moving belt for packages"]),
    (NO + "chains or sprockets", ["chain drive", "bike chain", "chain hoist", "motorcycle chain drive", "roller chain conveyor"], ["a motor that drives a wheel with a chain", "[two] sprockets with a chain around them"]),
    (NO + "springs", ["trampoline", "mousetrap", "mouse trap", "pogo stick", "jack-in-the-box", "wind-up toy", "nerf gun", "catapult", "crossbow", "shock absorber", "spring scale", "ballpoint pen", "pinball machine", "clothespin", "toy gun", "stapler", "wind-up car", "ball launcher"],
     ["something bouncy", "something that shoots darts", "something that launches a ball", "a car you pull back and let go", "a toy that jumps"]),
    (NO + "hinges", ["door", "folding table", "folding chair", "~scissors", "nutcracker", "folding stand", "garden gate", "~pliers", "cabinet door", "suitcase", "mailbox", "cabinet", "wardrobe", "treasure chest with a hinged lid", "trap door", "deck chair", "foldable shelf", "ironing board"],
     ["a table that folds flat", "something with a lid that opens", "a chair I can fold up", "a door that opens by itself", "a box whose lid flips open"]),
    (NO + "linear rails or linear bearings", ["3D printer", "CNC machine", "laser cutter", "camera slider", "plotter", "sliding door", "pen plotter", "drawer slide", "milling machine", "XY table", "sliding table", "engraving machine", "label printer"],
     ["something that slides back and forth", "a machine that draws pictures on paper", "a carriage that slides along a rail", "a machine that 3D prints"]),
    (NO + "lead screws or ball screws", ["standing desk", "car jack", "screw jack", "vise", "bench vise", "scissor lift", "linear actuator", "height-adjustable desk", "lifting platform", "screw press", "C-clamp"],
     ["a desk that goes up and down", "a table I can raise with a motor", "something that lifts a car", "a platform that moves up and down"]),
    (NO + "ropes or cables", ["crane", "elevator", "lift for my dollhouse", "yo-yo", "zip line", "pulley system", "puppet", "block and tackle", "tower crane", "cable car", "ski lift", "marionette", "swing", "well with a bucket on a rope"],
     ["a crane that lifts things with a hook", "something that hoists a bucket on a rope", "something that pulls a rope", "a winch with a rope and a hook on it"]),
    (NO + "fans", ["fan", "desk fan", "ceiling fan", "cooling fan", "vacuum cleaner", "air purifier", "ventilator", "PC fan", "hand fan with a motor", "air conditioner", "robot vacuum that sucks up dust"],
     ["something that blows air", "something to cool my room", "something to keep me cool in summer", "something that sucks up dust"]),
    (NO + "heaters", ["toaster", "kettle", "hair dryer", "oven", "coffee machine", "coffee maker", "soldering iron", "space heater", "waffle iron", "egg cooker", "rice cooker", "glue gun", "grill", "stove", "popcorn machine", "heated blanket", "electric blanket"],
     ["something that makes coffee", "something that boils water", "something that cooks an egg", "something to warm my hands", "something that makes toast"]),
    (NO + "lights or displays", ["lamp", "desk lamp", "flashlight", "TV", "television", "digital clock", "traffic light", "night light", "LED sign", "lighthouse with a light", "torch", "projector", "disco ball with lights", "computer monitor", "lava lamp", "chandelier", "reading light", "smartwatch", "e-reader"],
     ["something that lights up my desk", "something that glows in the dark", "a screen that shows the weather", "a light for my bike"]),
    (NO + "electronics", ["phone", "smartphone", "computer", "laptop", "calculator", "game console", "alarm clock", "radio", "power bank", "phone charger", "remote control", "robot that talks", "keyboard", "computer mouse", "circuit board", "battery", "Wi-Fi router", "walkie-talkie", "smart lock", "USB hub",
                          "battery charger", "solar panel", "record player", "electric guitar"],
     ["something to charge my phone", "a robot I can talk to", "a robot that answers my emails", "something that plays video games", "a device that tells me the time", "something that controls my lights"]),
    (NO + "speakers", ["speaker", "bluetooth speaker", "megaphone", "doorbell", "music player", "jukebox", "guitar amplifier", "siren", "alarm that beeps"], ["something that plays music", "something that makes noise", "a speaker for my phone", "something that sings"]),
    (NO + "sensors", ["metal detector", "smoke detector", "thermometer", "kitchen scale", "bathroom scale", "thermostat", "self-driving car", "line-following robot", "obstacle-avoiding robot", "security camera", "motion detector", "weather station", "webcam", "camera", "speedometer", "burglar alarm"],
     ["a robot that follows a line", "a robot that avoids walls", "a car that drives itself through the city", "something that measures temperature", "something that weighs my luggage", "a robot that follows me", "something that knows when I'm home"]),
    (NO + "cloth or leather", ["pillow", "tent", "umbrella", "sofa", "couch", "mattress", "hammock", "backpack", "parachute", "curtain", "bean bag", "T-shirt", "~shoes", "kite", "flag", "blanket", "sail", "teddy bear", "plush toy", "bouncy castle", "hat", "sleeping bag", "lampshade"],
     ["something soft to sleep on", "something to keep me dry in the rain", "something cuddly", "something warm to wear"]),
    (NO + "joints for legs", ["walking robot", "robot dog", "robot spider", "humanoid robot", "hexapod robot", "robot that walks", "robot horse", "walking toy", "robot crab", "android", "robot cat", "exoskeleton", "dancing robot", "robot that climbs stairs", "mechanical dinosaur that walks"],
     ["a robot that walks like a person", "a robot with legs that walk", "something that climbs stairs", "a robot that can dance", "a dog that walks by itself"]),
    (NO + "casters that swivel", ["[three]-wheeled robot", "[3]-wheel robot", "robot with [three] wheels", "robot with [3] wheels", "office chair", "shopping cart", "swivel chair", "rolling office chair", "caster wheel", "shopping trolley", "hospital bed", "tea trolley on casters"],
     ["a robot on [three] wheels", "a chair that rolls around my office", "a car with [three] wheels that drives", "a wheel that can turn in every direction"]),
    (NO + "tracks", ["tank", "toy tank", "bulldozer", "snow crawler", "tracked robot", "robot tank", "excavator", "snowmobile", "caterpillar vehicle"], ["a robot with tank tracks", "something that drives on tracks like a tank"]),
    (NO + "magnets", ["fridge magnet", "compass", "maglev train", "magnetic levitator", "magnet holder for knives", "electric generator", "magnetic phone mount", "dynamo"], ["something that sticks to my fridge", "something that floats in the air", "something that makes electricity", "a train that floats"]),
    (NO + "glass or lenses", ["telescope", "microscope", "mirror", "~glasses", "magnifying glass", "window", "glass table", "fish tank", "aquarium", "greenhouse", "periscope", "kaleidoscope", "hourglass", "snow globe", "~binoculars", "light bulb", "wine glass"],
     ["something to see the stars with", "something to look at bacteria with", "something to see my face in"]),
    (NO + "blades", ["blender", "knife", "circular saw", "saw", "pencil sharpener", "meat grinder", "food processor", "paper shredder", "razor", "hedge trimmer", "wood chipper", "axe", "lathe", "sword", "coffee grinder", "cheese grater", "juicer", "electric shaver", "can opener"],
     ["something that chops vegetables", "something that cuts paper", "something that slices bread", "something that shreds documents", "something to cut my grass"]),
    (NO + "nozzles or pipes", ["faucet", "shower", "sprinkler", "sink", "garden hose", "water slide", "toilet", "drinking fountain", "plumbing for my sink", "spray bottle", "bathtub", "water tap", "watering can", "flute", "trumpet", "bubble machine"], ["something that sprays water", "something that makes bubbles", "something to wash my hands in"]),
    (NO + "drawer slides", ["drawer", "chest of drawers", "filing cabinet", "dresser", "kitchen drawer", "tool chest with drawers", "cash register"], ["something with drawers", "a box that slides out of a cabinet", "a nightstand with a drawer"]),
    (NO + "cooling parts", ["fridge", "freezer", "mini fridge", "ice cream maker", "ice maker", "wine cooler", "refrigerator", "cool box that plugs in", "slushie machine"], ["something to keep my drinks cold", "something that makes ice", "a machine that makes ice cream"]),
    (NO + "switches or clockwork", ["clock", "wall clock", "cuckoo clock", "wristwatch", "watch", "metronome", "stopwatch", "kitchen timer", "grandfather clock", "combination lock", "padlock", "music box", "light switch", "door lock", "egg timer", "typewriter"], ["something that tells the time", "something that locks my door", "something that rings at noon"]),
    (NO + "figures or free shapes", ["statue of a dog", "chess piece", "dinosaur", "rubber duck", "bust of Einstein", "action figure", "garden gnome", "doll", "toy soldier", "cookie cutter", "face mask", "Statue of Liberty", "Eiffel Tower", "cat figurine", "dragon", "mask", "unicorn", "skull", "keychain with my name", "name tag", "ring", "necklace"],
     ["a sculpture of my cat", "a model of my head", "a figure of a superhero", "something shaped like a heart"]),
    (LARGE, ["house", "skyscraper", "real bridge over a river", "roller coaster", "cathedral", "football stadium", "cruise ship", "space station", "swimming pool", "ferris wheel people can ride", "garage", "real crane for a building site", "bus", "train people can ride", "castle", "tree house", "airport", "barn", "death star",
             "bridge for real cars", "bunk bed", "king-size bed", "shed", "staircase for my house", "carport", "playground", "yacht"],
     ["a building with many floors", "a bridge that trucks can drive over", "a house for my family", "something as big as a football field", "a table for twenty people", "a ship"]),
    (NOT_A_MACHINE, ["pizza", "poem", "sandwich", "birthday cake", "song", "website", "cat", "puppy", "girlfriend", "essay about Rome", "cup of coffee", "logo for my company", "joke", "story about a dragon", "recipe for pancakes", "business plan", "burger", "lasagna", "holiday in Spain", "tattoo design", "mobile app", "spreadsheet", "chocolate bar",
                     "picture of a sunset", "bar of soap", "movie", "million dollars", "password", "cover letter", "time machine", "perpetual motion machine", "teleporter", "lightsaber", "invisibility cloak", "unicorn that grants wishes", "Python script", "thank-you note"],
     ["world peace", "something to make me happy", "the meaning of life", "my homework", "dinner for my family", "a way to travel back in time", "something that does my taxes", "a machine that never stops without any power", "more time in the day", "a machine that reads my mind"]),
    (NO_REQUEST, [], [])]
TALK = ["hello there", "what can you do?", "who are you?", "how are you today?", "tell me a joke", "surprise me", "testing testing", "is anyone there?", "what is this?", "how does this work?", "hi, how are you", "make something", "build anything", "I don't know what to make",
        "asdfasdf asdf", "good morning", "what's the weather like?", "are you an AI?", "what is FORGE?", "can you help me?", "just looking around", "make me something cool", "do something", "blah blah blah", "who won the world cup?", "thanks, bye!", "what should I build?", "lorem ipsum dolor sit amet",
        "qwertyuiop", "is this free?", "how much does this cost?", "I'm bored", "what do you recommend?", "show me something", "anything you like", "what's your name?"]
# a thing that can be made, and something more that can't: by the kind of design it can be said of
SPOILERS: dict[str, list[tuple[str, list[str]]]] = {
    "furniture": [("hinges", ["that folds flat", "that folds up", "with folding legs", "that I can fold away"]), ("drawer slides", ["with a drawer", "with drawers", "with [two] drawers"]), ("lights or displays", ["with LED lights", "with a built-in lamp", "with lighting"]),
                  ("lead screws or ball screws", ["that goes up and down with a motor", "with motorised height adjustment"]), ("glass or lenses", ["with a glass top", "made of glass"]), ("cloth or leather", ["with a cushion", "with a leather cover"]),
                  ("casters that swivel", ["on swivel casters", "on casters"]), ("electronics", ["with a wireless charger", "with USB ports"])],
    "lean": [("electronics", ["with a built-in charger", "with a wireless charger", "with USB ports"]), ("hinges", ["that folds flat", "that folds up", "with a hinge to change the angle"]), ("magnets", ["with magnets", "that holds on by magnets"]), ("lights or displays", ["with LED lights", "that lights up"]),
             ("springs", ["with a spring clip", "with springs"]), ("speakers", ["with a speaker", "that plays music"]), ("glass or lenses", ["made of glass", "with a mirror"])],
    "box": [("hinges", ["with a hinged lid", "with a flip-top lid", "with a hinge"]), ("switches or clockwork", ["with a combination lock", "with a lock"]), ("lights or displays", ["that lights up", "with LED lights", "with a screen"]), ("magnets", ["that closes with a magnet", "with magnets"]), ("speakers", ["that plays music"]),
            ("heaters", ["that keeps things warm", "with a heater"]), ("cloth or leather", ["lined with velvet", "with a fabric lining"]), ("electronics", ["with the electronics in it", "with a battery"]), ("drawer slides", ["with drawers"])],
    "motor": [("belts or pulleys", ["driven by a belt", "with a timing belt"]), ("sensors", ["with a camera", "with sensors", "that stops when something is in the way"]), ("electronics", ["with a battery", "that runs on batteries", "with wifi", "that I control with my phone", "with bluetooth"]),
              ("lights or displays", ["with LED lights", "with a screen"]), ("servo motors", ["with servos", "with hobby servos", "that uses a servo"]), ("pneumatic parts", ["driven by compressed air", "with an air cylinder"]), ("worm gears", ["with a worm gear"]), ("springs", ["with a return spring", "with springs"]),
              ("speakers", ["that plays music", "with a speaker"]), ("heaters", ["that also heats"])],
    "robot": [("sensors", ["with a camera", "with a lidar", "that avoids obstacles", "that follows a line", "with sensors", "that follows me around"]), ("electronics", ["with a battery", "with the battery and the electronics", "with wifi", "that I can talk to", "with a Raspberry Pi built in"]),
              ("tracks", ["on tracks", "with tank tracks", "with caterpillar tracks"]), ("springs", ["with suspension", "with spring suspension"]), ("joints for legs", ["with legs", "that can walk"]), ("steering parts", ["with steering", "with steerable front wheels", "with a steering wheel"]),
              ("lights or displays", ["with headlights", "with LED eyes", "with a screen for a face"]), ("speakers", ["that talks", "that plays music"]), ("propellers", ["that can also fly"]), ("belts or pulleys", ["driven by belts"]), ("chains or sprockets", ["with a chain drive"]), ("DC motors", ["with DC motors", "with brushed DC motors"])],
    "wheels": [("springs", ["with suspension", "with springs"]), ("steering parts", ["with steering", "with a steering wheel", "that can steer"]), ("engines or pumps", ["with an engine", "with a petrol engine"]), ("casters that swivel", ["with swivel casters", "on swivel casters"]), ("tyres with air", ["with inflated tyres", "with air-filled tires"]),
               ("clutches or brakes", ["with brakes", "with a brake"]), ("lights or displays", ["with headlights"])],
    "gears": [("worm gears", ["with a worm gear", "with a worm drive"]), ("bevel gears", ["with bevel gears", "that turns a corner"]), ("planetary gears", ["with planetary gears", "with a planetary stage"]), ("clutches or brakes", ["with a clutch"]), ("chains or sprockets", ["with a chain"]), ("belts or pulleys", ["with a belt", "with pulleys and a belt"]),
              ("DC motors", ["with a DC motor"]), ("seals", ["filled with oil", "that is waterproof with seals"])],
    "hand": [("springs", ["with a spring that winds it back", "that springs back"]), ("ratchets", ["with a ratchet", "that can only turn forwards"]), ("clutches or brakes", ["with a brake"]), ("lights or displays", ["with lights", "with LED lights"]),
             ("ropes or cables", ["with the rope on it", "with a rope and a hook"]), ("sensors", ["that counts the turns", "with a sensor"]), ("speakers", ["that plays music"])],
}
FOR = ["for my desk", "for my kid", "for school", "for my workshop", "for a friend", "for my garden", "for my grandma", "for a school project", "for the kitchen", "for my room", "for my office", "for work", "for a present"]
STATED = ["200 mm long", "30 cm tall", "100 mm wide", "in aluminium", "made of steel", "that carries 5 kg", "15 cm across", "with four legs", "with two wheels", "with three buttons", "that weighs under 1 kg", "to 3D print", "made of plastic", "4 inches tall"]


# ------------------------------------------------------------------------------------------ one request
OPENERS = [x for x in W.OPENERS if x] + ["Can you make me ", "can you build ", "Build me ", "I could use ", "Show me ", "I want you to make ", "Could I have ", "i need ", "i want ", "make ", "make me ", "Can you design me ", "Could you build me ", "please make me ", "How about ",
                                         "Would you make ", "let's do ", "gimme ", "I'm after ", "Is it possible to make ", "Do you know how to make ", "I would love "]
LINK = re.compile(r"\[([^|\]]+)(?:\|([^\]]+))?\]")


def asks(opener: str) -> bool:
    return re.match(r"(hey, |please )?(can|could|would|is|do|how)\b", opener.strip(), re.I) is not None


def _marked(v: W.Voice, text: str) -> str:
    """ "[two|wheel_l,wheel_r] wheels": the number is a claim about those parts. "[NEMA 17|hw:motor]": what the part is."""
    def one(m: re.Match) -> str:
        if not m[2]:
            return m[1]
        if m[2].startswith("hw:"):
            return v.mark(m[1], kind="frame", value="NEMA 17", parts=[m[2][3:]])
        parts = m[2].split(",")
        return v.mark(m[1], kind="count", value=len(parts), parts=parts)
    return LINK.sub(one, text)


def bare(text: str) -> str:
    """A phrase as people read it."""
    return LINK.sub(lambda m: m[1], text).lstrip("~")


def _frame(w: Work, thing: str, noun: bool, article: bool) -> str:
    """The words round a thing: "thing", "a thing", "can you make me a thing?"."""
    v, r = w.v, w.rng
    roll = r.random()
    if noun and article and roll < 0.14:
        return thing + v.pick(["", "", "", ".", " please", " pls", "!"])
    text = W.article(thing) if article else thing
    polite = lambda say, ends: v.pick([x for x in ends if "please" not in x] if "please" in say.lower() else ends)           # noqa: E731
    if roll < 0.36:
        return text + v.pick(["", "", "", ".", ".", ", please", " please.", " pls", "!"])
    opener = v.pick(OPENERS)
    if r.random() < 0.06 and not asks(opener) and not opener.lower().startswith(("hey", "hi", "hello", "ok ", "what", "how")):
        opener = v.pick(W.CONTEXTS) + opener
    if opener.startswith("Let") or opener.startswith("let"):
        return opener + text + v.pick([".", "", "!"])
    return opener + text + (polite(opener, ["?", "?", "?", "", " please?"]) if asks(opener) else polite(opener, [".", ".", ".", "", "", ", please.", " please"]))


def _compose(w: Work, nouns: list[str], ways: list[str], uses: list[str], wants: list[str], said: list[Said]) -> str:
    v, r = w.v, w.rng
    kinds = [("noun", 62 if nouns else 0), ("way", 25 if ways else 0), ("want", min(4 * len(wants), 12))]
    kind = r.choices([k for k, _ in kinds], [x for _, x in kinds])[0]
    if kind == "want":
        more = [s.it for s in said]
        if any(not x for x in more):
            raise Retry("can't be said in a sentence of its own")
        text = _marked(v, v.pick(wants))
        return text if not more else (text if text[-1] in ".?!" else text + ".") + " " + " ".join(more)
    pre, post = [], []
    for s in sorted(said, key=lambda s: s.rank):
        if s.pre and kind == "noun" and (not s.post or r.random() < 0.55):
            pre.append(s.pre)
        elif s.post:
            post.append((s.rank, s.post))
        else:
            raise Retry("can't be said here")
    use = v.pick(uses) if uses and r.random() < (0.28 if kind == "noun" else 0.12) else ""
    core = _marked(v, v.pick(nouns if kind == "noun" else ways))
    if use and re.search(r"\b(for|on|at|over|in|from) (my|the|a)\b", W.bare(core)):
        use = ""
    one, core = not core.startswith("~"), core.lstrip("~")
    if kind == "noun" and pre and re.search(r"\b(with|for|on|that|I|to|of|like|in) ", bare(core)) and len(post) + bool(use) > 1:
        raise Retry("too long a phrase")
    post = [x for _, x in sorted(post, key=lambda x: x[0])]
    tail = ""
    busy = kind == "way" or bool(use) or re.search(r"\b(with|for|that|I|to)\b", W.bare(core)) is not None
    for x in post:
        tail += (", " if busy or tail or x.startswith("the ") else " ") + x
        busy = True
    late = use and post and r.random() < 0.4                                    # "a turntable 200 mm across for my cake"
    text = " ".join([*pre, core]) + ("" if late or not use else " " + use) + tail + (" " + use if late else "")
    return _frame(w, text, kind == "noun", kind == "noun" and one)


def _finish(w: Work, text: str) -> tuple[str, list[dict[str, Any]]]:
    """As people type: often without capitals, now and then with a slip."""
    roll = w.rng.random()
    if roll < 0.22:
        text = text.lower()
        w.v.terse = True                                                        # no capital is put back
    out, claims = w.v.finish(text)
    return out, claims


def _made(w: Work, d: Design) -> str:
    r, v = w.rng, w.v
    p: dict[str, Any] = {"made": []}
    n = r.choices([0, 1, 2], [52, 36, 12])[0] if d.options else 0
    said: list[Said] = []
    for opt in r.sample(d.options, min(n, len(d.options))):
        before = set(p)
        s = opt(w, p)
        if len(set(p)) == len(before) and s.pre != "3D printed":                # the same thing twice
            raise Retry("said twice")
        said.append(s)
    if {"length", "tall"} <= set(p) and d.key in ("shelf",) and p["tall"] < 140:
        raise Retry("too low")
    m = Make(w, p, d.own, d.scaled)
    w.name = d.title
    d.build(m)
    if "shelf" == d.key:
        for c in v.claims:                                                      # a stated size of the shelves is every shelf's
            if c.get("parts") == ["shelf_1"]:
                c["parts"] = ids("shelf", int(m["levels"]))
    has = "\n".join(w.parts)
    if any(s.pre == "3D printed" for s in said) and (re.search(r" (steel1018|al6061|brass|ss304) ", has) or p.get("mat")):
        raise Retry("not all of it is printed")
    text = _compose(w, d.nouns, d.ways, d.uses, d.wants, said)
    if r.random() < 0.07 and not text.endswith("!"):
        text = text.rstrip(",")
        text += ("" if text.endswith((".", "?")) else ".") + v.pick([t for t, when in W.CLOSERS if when in _true(w) and not re.search("belt|spring|camera|hinge|magnet|servo|chain|electronics|driver", t)])
    return text


def _cannot(w: Work) -> str:
    r = w.rng
    if r.random() < 0.3:                                                        # a thing that can be made, and something more that can't
        d = r.choice([x for x in DESIGNS if x.spoil])
        what, ways = r.choice(SPOILERS[d.spoil])
        core = bare(r.choice(d.nouns))
        if re.search(r"\b(with|for|that|I|on|and|without)\b", core):
            raise Retry("too long a phrase")
        w.parts = [NO + what]
        thing = f"{core} {bare(r.choice(ways))}"
        if r.random() < 0.2:
            thing = r.choice(list(SIZE_WORDS)) + " " + thing
        if r.random() < 0.2 and d.uses:
            thing += " " + r.choice(d.uses)
        return _frame(w, thing, True, True)
    reason, nouns, ways = r.choices(MISSING, [4 if x[0] == NO_REQUEST else 10 if x[0] in (NOT_A_MACHINE, LARGE) else 4 + len(x[1]) / 5 for x in MISSING])[0]
    w.parts = [reason]
    if reason == NO_REQUEST:
        return r.choice(TALK)
    said = []
    if r.random() < 0.22 and reason != NOT_A_MACHINE:
        x = r.choice([*STATED, *SIZE_WORDS, "simple", "simple"])
        said = [Said(x, "", "", 0)] if x in SIZE_WORDS or x == "simple" else [Said("", x, x, 5)]
    return _compose(w, nouns, ways, FOR if reason != NOT_A_MACHINE else [], [], said)


def families() -> dict[str, float]:
    """Every family and its share of the lessons."""
    total = sum(d.weight for d in DESIGNS)
    return {f"daily_{d.key}": (1 - DECLINES) * d.weight / total for d in DESIGNS} | {"daily_cannot": DECLINES}


def generate(seed: int, family: str | None = None) -> Pair:
    """The pair of a seed; the same seed always gives the same pair. A draw that can't be said or built is drawn again."""
    rng = random.Random(f"forge-own-model-daily-1:{seed}")
    share = families()
    name = family or rng.choices(list(share), list(share.values()))[0]
    d = next((x for x in DESIGNS if f"daily_{x.key}" == name), None)
    for _ in range(400):
        w = Work(rng)
        w.base, w.v.terse, w.v.unitless = None, False, False
        try:
            request = _made(w, d) if d else _cannot(w)
        except (Retry, IndexError):                                              # IndexError: no size on this person's grid
            continue
        if re.search(r"\b(\w+) \1\b", W.bare(request)) and name != "daily_cannot" or len(W.bare(request)) > 300:
            continue
        text, claims = _finish(w, request)
        if re.search(r"\b3D(?! print)", text, re.I) and d:                       # a slip in "printed": the 3 would read as a number
            continue
        if len(text) < 8:                                                        # the page takes no shorter request (own.MIN_REQUEST)
            continue
        if not d:
            claims, w.facts = [], []
        blocks = [] if not d else [d.key]
        return Pair(seed, name, text, w.text(), claims, w.facts, blocks)
    raise RuntimeError(f"seed {seed}: no draw of {name} fits together")
