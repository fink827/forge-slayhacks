"""How a machine works, and why each of its sizes is what it is: in plain sentences, for someone who has never built one.

Ordinary code, no model. It reads the finished answer of a build (view.view): the parts, how they are screwed and fitted
together (joints), what turns and by how much (motion.plan), the links between the sizes (graph.resolve) and the duty's own
numbers (build.py). Nothing is measured again and nothing is guessed: where it can't tell what a part is for, it says what the
part is joined to, or leaves it out. So it needs no CAD kernel and answers in a few hundredths of a second.

`explain(build, request)` gives
    steps   3 to 7, in the order the movement travels: {"id", "title", "say", "parts", "move", "words"}
    hand    the turning of a machine without a motor, as motion.plan writes one, or None
    sizes   for each part {"intro", "rows", "words"}; a row is {"label", "param", "value", "why", "kind", "follow", "parts"}"""
from __future__ import annotations

import ast
import base64
import math
import re
from collections import Counter
from functools import cached_property
from types import SimpleNamespace
from typing import Any, Iterable

import numpy as np

from ..templates import TEMPLATES
from . import asked as asked_
from .library import LIBRARY

MAX_STEPS = 7
NEAR = 0.05            # mm: two sizes this close are one
PLATE_NAMES = {"lower", "upper", "middle", "bottom", "top", "base", "back", "front", "left", "right", "side", "wall", "end"}


# ------------------------------------------------------------------------------------------ words and numbers
def n(v: float) -> str:
    """A size as one says it: 5, 5.2, 13.4."""
    return f"{round(float(v), 2):g}"


def sig(v: float) -> str:
    """A worked-out amount, to the three figures that mean something: 159, 3.36, 0.5."""
    return f"{float(f'{float(v):.3g}'):g}"


def times(v: float) -> str:
    """How many times, with "about" where two decimals don't say it exactly."""
    return n(v) if abs(v - round(v, 2)) < 1e-6 else f"about {n(v)}"


def listed(names: Iterable[str]) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def plural(word: str) -> str:
    if word.endswith("shelf"):
        return word[:-1] + "ves"
    if re.search(r"[^aeiou]y$", word):
        return word[:-1] + "ies"
    return word + ("es" if re.search(r"(s|x|ch|sh)$", word) else "s")


def poss(name: str) -> str:
    return name + ("'" if name.endswith("s") and re.match(r"(the )?\d|both |the other ", name) else "'s")


# Each word is explained where it first comes up. (what to find in the sentence, the word, what it means)
WORDS = [
    (r"\bmotors?\b", "Motor", "an electric motor. This kind is a stepper motor: it turns in small equal steps, so a small computer can set exactly how far it goes."),
    (r"\bshafts?\b", "Shaft", "a round rod that turns, or that something turns on."),
    (r"\bbearings?\b", "Bearing", "two rings with small balls between them. The inner ring turns with the shaft while the outer one stays still, so there is hardly any rubbing."),
    (r"\bgears?\b", "Gear", "a wheel with teeth. The teeth of one gear push the teeth of the next."),
    (r"\bpinion\b", "Pinion", "another word for the small gear of a pair."),
    (r"N·cm\b", "N·cm", "a measure of turning strength, called torque. 1 N·cm is about what a weight of 100 g does at the end of a lever 1 cm long."),
    (r"\d N(?!·)\b", "N", "newton, the unit of force. 1 N is about the weight of 100 g."),
    (r"before losses", "Losses", "some of the motor's strength is used up by rubbing, so a real machine gives a little less."),
    (r"\bset screws?\b", "Set screw", "a small screw without a head. It goes in from the side and presses on the shaft."),
    (r"\bM\d", "M3, M4 …", "names of standard screws. The number is how thick the screw is: M3 is 3 mm."),
    (r"\b(spacer|standoff)s?\b", "Spacer", "a short rod that keeps two plates apart. Also called a standoff."),
    (r"\bskids?\b", "Skid", "a smooth foot that slides over the floor."),
    (r"\bbrackets?\b", "Bracket", "a piece shaped like an L. It joins two parts at a right angle."),
    (r"\bmodule\b", "Module", "how big the teeth of a gear are, in millimetres. Two gears only fit together when it is the same for both."),
    (r"\b[Hh]ub (width|length)\b", "Hub", "the thick middle of a wheel or a gear, round the hole for the shaft."),
]


def words_in(text: str, known: set[str]) -> list[dict]:
    out = []
    for find, word, means in WORDS:
        if word not in known and re.search(find, text):
            known.add(word)
            out.append({"word": word, "means": means})
    return out


# ------------------------------------------------------------------------------------------ the built machine, as facts
class Facts:
    def __init__(self, build: dict):
        self.b = build
        self.spec = build["spec"]
        self.specs = {p["id"]: p for p in self.spec["parts"]}
        self.parts = {p["id"]: p for p in build["parts"]}
        self.duty, self.job = build.get("duty"), self.spec.get("duty")
        self.motion = (build.get("run") or {}).get("motion")
        self.bolts = [j for j in build["joints"] if j["kind"] == "bolt" and j.get("screw_id")]
        self.holes = [j for j in build["joints"] if j["kind"] == "pass"]
        self.values: dict[str, dict[str, Any]] = {}
        for pid, sp in self.specs.items():
            base = dict(LIBRARY[sp["hardware"]].props) | {o.name: o.default for o in LIBRARY[sp["hardware"]].options} if sp.get("hardware") else {}
            self.values[pid] = base | (sp.get("params") or {})
        for ref, d in build["driven"].items():
            pid, _, key = ref.partition(".")
            if pid in self.values:
                self.values[pid][key] = d["value"]
        self._stems = Counter(self._split(p)[0] for p in self.specs)

    # ---------------------------------------------------------------- what a part is called in a sentence
    def _split(self, pid: str) -> tuple[str, str]:
        """(its name without a number, the number): ("spacer", "2"), ("finger", "A"), ("left wheel", "")."""
        label = " ".join((self.parts[pid]["label"] or pid).split())[:60] if pid in self.parts else pid
        m = re.fullmatch(r"(.*\S)((?: [A-Za-z])? \d+| [A-Z])", label)
        stem, no = (m[1], m[2].strip()) if m else (label, "")
        if not re.match(r"[A-Z0-9]{2}|[A-Z][a-z]*[A-Z]", stem):
            stem = stem[:1].lower() + stem[1:]
        last, sp = stem.split()[-1].lower(), self.specs.get(pid, {})
        if sp.get("template") == "mounting_plate" and last in PLATE_NAMES:
            stem += " plate"
        elif sp.get("template") == "bracket" and last in ("angle", "corner"):
            stem += " bracket"
        elif self.is_motor(pid) and not re.search("motor|stepper", stem, re.I):
            stem += " motor"
        return stem, no

    def the(self, pid: str) -> str:
        stem, no = self._split(pid)
        return f"{stem} {no}" if no else stem if stem.startswith("the ") else f"the {stem}"

    def them(self, ids: Iterable[str]) -> str:
        """Several parts: "both wheels", "the 4 spacers", "4 of the 6 posts", "the arm and the disc"."""
        ids = list(dict.fromkeys(ids))
        if pair := self._pair(ids):
            return f"both {plural(pair)}"
        by: dict[str, list[str]] = {}
        for i in ids:
            by.setdefault(self._split(i)[0] if self._split(i)[1] else i, []).append(i)
        out = []
        for stem, some in by.items():
            if len(some) == 1:
                out.append(self.the(some[0]))
            elif len(some) == self._stems[stem]:
                out.append(f"the {len(some)} {plural(stem)}")
            else:
                out.append(f"{len(some)} of the {self._stems[stem]} {plural(stem)}" if len(some) > 2 else listed(self.the(i) for i in some))
        return listed(out)

    def _pair(self, ids: list[str]) -> str | None:
        """"wheel" for the left wheel and the right one; None for any two others."""
        two = [self.the(i).removeprefix("the ").split(" ", 1) for i in ids]
        if len(two) == 2 and all(len(t) == 2 for t in two) and two[0][1] == two[1][1] and {two[0][0], two[1][0]} in ({"left", "right"}, {"front", "rear"}, {"front", "back"}):
            return two[0][1]
        return None

    def kinds(self, ids: list[str]) -> str:
        """"6 legs", or their names when they have no name in common."""
        stems = {self._split(i)[0] for i in ids}
        return f"{len(ids)} {plural(stems.pop())}" if len(stems) == 1 and len(ids) > 1 else self.them(ids)

    def is_motor(self, pid: str) -> bool:
        hw = self.specs.get(pid, {}).get("hardware")
        return bool(hw) and LIBRARY[hw].category == "Motors"

    def is_bearing(self, pid: str) -> bool:
        hw = self.specs.get(pid, {}).get("hardware")
        return bool(hw) and LIBRARY[hw].category == "Bearings"

    @cached_property
    def motors(self) -> list[str]:
        return [p for p in self.specs if self.is_motor(p)]

    # ---------------------------------------------------------------- where things are
    @cached_property
    def points(self) -> dict[str, np.ndarray]:
        """The corners of every solid's mesh, in the machine's own axes."""
        out = {}
        for c in self.b["components"]:
            raw = (c.get("mesh") or {}).get("positions")
            if raw:
                out[c["name"]] = np.frombuffer(base64.b64decode(raw), dtype="<f4").reshape(-1, 3).astype(float)
        return out

    def axis(self, pid: str, kinds: tuple[str, ...], names: tuple[str, ...] | None = None) -> tuple[np.ndarray, np.ndarray, float, float] | None:
        """(a point, a direction, the diameter, the length) of a part's shaft or bore."""
        T = np.array(self.parts[pid]["transform"], dtype=float)
        for i in self.parts[pid]["interfaces"]:
            if i["kind"] in kinds and i.get("diameter") and i.get("length") and (names is None or i["name"] in names):
                z = T[:3, :3] @ np.array(i["z"], dtype=float)
                return T[:3, :3] @ np.array(i["origin"], dtype=float) + T[:3, 3], z / np.linalg.norm(z), float(i["diameter"]), float(i["length"])
        return None

    def shaft_of(self, pid: str):
        return self.axis(pid, ("shaft",), ("shaft", "axis"))

    def _on_line(self, a, b, along: bool = True) -> bool:
        """Two axes on one line, and overlapping along it."""
        (p, z, _, la), (q, w, _, lb) = a, b
        if abs(abs(z @ w) - 1) > 1e-4 or np.linalg.norm(np.cross(q - p, z)) > 0.1:
            return False
        s0, s1 = sorted(((q - p) @ z, (q + lb * w - p) @ z))
        mid = isinstance(b, _Centred)
        if mid:
            s0, s1 = (q - p) @ z - lb / 2, (q - p) @ z + lb / 2
        return not along or (s1 > 0.2 and s0 < la - 0.2)

    @cached_property
    def through(self) -> dict[str, list[tuple[str, float]]]:
        """For each part used as a shaft: the parts whose hole was cut for it, with the hole's width."""
        out: dict[str, list[tuple[str, float]]] = {}
        for j in self.holes:
            s, _, iface = j["at"].partition(".")
            if iface in ("axis", "shaft"):
                out.setdefault(s, []).extend((t["part"], float(j["opening_mm"])) for t in j["through"])
        return out

    @cached_property
    def rides(self) -> dict[str, list[str]]:
        """What sits on each shaft: bearings, wheels, gears, and what has a hole cut for it. {shaft: [parts]}"""
        out: dict[str, list[str]] = {}
        bores = {}
        for p in self.specs:
            ax = self.axis(p, ("bore",), ("bore",))
            if ax:
                bores[p] = _Centred(ax) if self.specs[p].get("template") == "wheel" else ax
        for s in self.specs:
            ax = self.shaft_of(s)
            if ax is None or s in bores:
                continue
            on = [p for p, b in bores.items() if p != s and -NEAR <= b[2] - ax[2] <= 0.6 and self._on_line(ax, b)]
            on += [p for p, _ in self.through.get(s, []) if p not in on and p in self.specs]
            if on:
                out[s] = on
        return out

    @cached_property
    def body(self) -> dict[str, int]:
        """Which parts are one piece once it is together: screwed, pressed on by a set screw, or a bearing in its seat."""
        boss = {p: p for p in self.parts}

        def top(x: str) -> str:
            while boss[x] != x:
                boss[x] = boss[boss[x]]
                x = boss[x]
            return x
        for j in self.bolts:
            if j.get("press_on"):
                continue
            some = [*(t["part"] for t in j.get("stack") or []), j.get("into") or j["at"].split(".")[0]]
            for a, b in zip(some, some[1:]):
                if a in boss and b in boss:
                    boss[top(a)] = top(b)
        for j in self.holes:
            a, _, iface = j["at"].partition(".")
            if iface == "outer":
                for t in j["through"]:
                    boss[top(a)] = top(t["part"])
        ids = {t: k for k, t in enumerate(dict.fromkeys(top(p) for p in self.parts))}
        return {p: ids[top(p)] for p in self.parts}

    def carried(self, shaft: str) -> list[str]:
        """What a shaft carries round: not its bearings, and not a plate it passes."""
        ground = self.body.get(self.spec.get("ground") or "", -1)
        return [p for p in self.rides.get(shaft, []) if not self.is_bearing(p) and (self.body[p] != ground or self.body[shaft] == ground)]

    def bearings(self, shaft: str) -> list[str]:
        return [p for p in self.rides.get(shaft, []) if self.is_bearing(p)]

    def pressed(self, part: str, shaft: str) -> bool:
        return any(j.get("press_on") and {j.get("into"), j["press_on"]} == {part, shaft} for j in self.bolts)

    def flat(self, part: str) -> bool:
        return self.values[part].get("bore_type") in ("d_shaft", "double_d", "hex")

    def grip(self, part: str, shaft: str) -> str | None:
        """How a part on a shaft is kept from slipping round it, as a sentence; None when nothing in the design does that."""
        it = self.the(part)
        pressed = self.pressed(part, shaft)
        if self.flat(part):
            shape = "six flat sides" if self.values[part]["bore_type"] == "hex" else "two flat sides" if self.values[part]["bore_type"] == "double_d" else "one flat side"
            return f"The hole in {it} has {shape}, like the shaft, so it can't slip round" + (", and a set screw holds it in place." if pressed else ".")
        return f"A set screw presses on the shaft and holds {it} there." if pressed else None

    # ---------------------------------------------------------------- what holds what
    @cached_property
    def ties(self) -> list[tuple[list[str], str, list[dict]]]:
        """The screws by what they join: ([the parts under the head], the part they go into, the rows)."""
        out: dict[tuple, list[dict]] = {}
        for j in self.bolts:
            if j.get("press_on"):
                continue
            stack = tuple(dict.fromkeys(t["part"] for t in j.get("stack") or []))
            out.setdefault((stack, j.get("into") or j["at"].split(".")[0]), []).append(j)
        return [(list(s), into, rows) for (s, into), rows in out.items() if s]

    def screws(self, ids: Iterable[str]) -> list[str]:
        ids = set(ids)
        return [j["screw_id"] for s, into, rows in self.ties if into in ids or ids & set(s) for j in rows]

    @cached_property
    def layers(self) -> list[tuple[str, str, list[str], float]]:
        """Plates held apart: (one plate, the other, the rods between them, how far apart). A rod counts when it has a screw into each
        end through a different plate."""
        ends: dict[str, list[str]] = {}
        for stack, into, _ in self.ties:
            if self.values.get(into, {}).get("base_shape") == "cylinder" and len(stack) == 1 and stack[0] not in ends.setdefault(into, []):
                ends[into].append(stack[0])
        by: dict[tuple, list[str]] = {}
        order = {p: i for i, p in enumerate(self.specs)}
        for rod, two in ends.items():
            if len(two) == 2:
                a, b = sorted(two, key=order.get)
                by.setdefault((a, b, round(float(self.values[rod]["height"]), 3)), []).append(rod)
        return [(a, b, rods, h) for (a, b, h), rods in by.items()]


class _Centred(tuple):
    """An axis whose point is the middle of its length (a wheel's bore)."""


# ------------------------------------------------------------------------------------------ how it works
def _held(f: Facts, part: str, shaft: str) -> str:
    """One sentence on what keeps it on the shaft, or that nothing does yet."""
    return f.grip(part, shaft) or (f"Nothing in this design fixes {f.the(part)} to the shaft yet. The picture shows it turning as if it were fixed, "
                                   "so you would have to fix it there yourself.")


def _size_of(f: Facts, pid: str) -> str:
    """"110 × 60 mm and 6 mm thick", for a flat part; "" where its size isn't said so simply."""
    v, t = f.values[pid], f.specs[pid].get("template")
    if t == "mounting_plate":
        return f"{n(v['length'])} × {n(v['width'])} mm and {n(v['thickness'])} mm thick"
    if t == "custom" and v.get("base_shape") == "box":
        return f"{n(v['length'])} × {n(v['width'])} × {n(v['height'])} mm"
    return ""


class Steps:
    def __init__(self, f: Facts):
        self.f = f
        self.out: list[dict] = []
        self.told: set[str] = set()        # parts some step was about
        self.hand: dict | None = None

    def add(self, sid: str, title: str, say: list[str], parts: Iterable[str], move: bool = False) -> None:
        parts = [p for p in dict.fromkeys(parts) if p in self.f.parts]
        self.told.update(parts)
        self.out.append({"id": sid, "title": title, "say": [s for s in say if s], "parts": parts, "move": move})

    def run(self) -> list[dict]:
        if self.f.motion:
            self.motors()
            self.direct()
            self.meshes()
            self.output()
            self.result()
            self.unturned()
        self.by_hand()
        if not self.out:
            self.still()
        self.stands()
        self.holds()
        self.short()
        known: set[str] = set()
        for s in self.out:
            s["words"] = words_in(" ".join([s["title"], *s["say"]]), known)
        return self.out

    # ---------------------------------------------------------------- a machine with a motor
    @cached_property
    def groups(self) -> list[dict]:
        return self.f.motion["groups"] if self.f.motion else []

    def of(self, g: dict) -> list[str]:
        """The parts that turn with a group, without the motor."""
        return [p for p in dict.fromkeys(c.split("/")[0] for c in g["components"]) if not self.f.is_motor(p)]

    def motors(self) -> None:
        f = self.f
        ms = list(dict.fromkeys(g["motor"] for g in self.groups))
        shafts = {n(f.values[m]["shaft_diameter"]) for m in ms}
        rod = f"a round rod {next(iter(shafts))} mm thick" if len(shafts) == 1 else "a round rod"
        hold = {f.values[m].get("holding_torque_ncm") or 0 for m in ms}
        strong = ""
        if len(hold) == 1 and (h := hold.pop()) > 0:
            strong = (f"{'It' if len(ms) == 1 else 'Each'} can hold {sig(h)} N·cm: as much as a weight of about {float(f'{h / 9.80665:.1g}') if h > 10 else round(h / 9.80665, 1):g} kg hanging 1 cm from the middle of the shaft.")
        if len(ms) == 1:
            self.add("motor", "The motor starts it", [f"The movement starts at {f.the(ms[0])}. It turns its shaft, {rod}.", strong], ms, True)
        else:
            self.add("motor", f"{len(ms)} motors start it", [f"The movement starts at {f.them(ms)}. Each one turns its own shaft, {rod}.", strong], ms, True)

    def direct(self) -> None:
        """What sits on the motor's own shaft."""
        f = self.f
        first = [g for g in self.groups if not g.get("mesh")]
        if not first:
            return
        on = [g["part"] for g in first]
        extra = [p for g in first for p in self.of(g) if p != g["part"] and p in f.specs]
        ways = {(f.grip(g["part"], g["motor"]) is None, f.flat(g["part"]), f.pressed(g["part"], g["motor"])) for g in first}
        if len(first) == 1:
            g = first[0]
            say = [f"{cap(f.the(g['part']))} sits on the shaft of {f.the(g['motor'])} and turns with it: one turn of the motor is one turn of {f.the(g['part'])}."]
            title = f"{cap(f.the(g['part']))} turns with it"
        else:
            pairs = [(f.the(g["part"]), f.the(g["motor"])) for g in first]
            say = [f"Each motor has a part on its shaft that turns with it: {listed(f'{a} on {b}' for a, b in pairs)}." if len(pairs) <= 3 else
                   f"Each motor has a part on its shaft that turns with it: {f.them(on)}."]
            title = f"{cap(f.them(on))} turn with them"
        if len(ways) == 1:
            if len(first) == 1:
                say.append(_held(f, on[0], first[0]["motor"]))
            else:
                loose, flat, pressed = next(iter(ways))
                say.append("Nothing in this design fixes them to the shafts yet. The picture shows them turning as if they were fixed, so you would have to fix them there yourself." if loose
                           else "Their holes have a flat side, like the shafts, so they can't slip round" + (", and a set screw holds each one in place." if pressed else ".") if flat
                           else "A set screw presses on each shaft and holds them there.")
        else:
            say += [_held(f, g["part"], g["motor"]) for g in first]
        if extra:
            say.append(f"{cap(f.them(extra))} {'is' if len(extra) == 1 else 'are'} screwed to {f.them(on)}, so {'it turns' if len(extra) == 1 else 'they turn'} too.")
        self.add("direct", title, say, [*on, *extra, *(g["motor"] for g in first)], True)

    def mesh(self, a: str, b: str) -> tuple[str, list[str]]:
        """Two gears, the first driving the second: (title, sentences)."""
        f = self.f
        za, zb = int(f.values[a]["teeth"]), int(f.values[b]["teeth"])
        A, B = f.the(a), f.the(b)
        if za == zb:
            return (f"{cap(A)} turns {B}", [f"The teeth of {A} push the teeth of {B}. Both have {za} teeth, so they turn equally fast, but in opposite directions."])
        r = zb / za
        head = f"The teeth of {A} push the teeth of {B}. {cap(A)} has {za} teeth and {B} has {zb}"
        if r > 1:
            return (f"{cap(A)} turns {B}", [f"{head}, so {A} has to turn {times(r)} times for {B} to turn once.",
                                            f"{cap(B)} turns the other way round, {times(r)} times slower and {times(r)} times stronger (before losses)."])
        return (f"{cap(A)} turns {B}", [f"{head}, so {B} turns {times(1 / r)} times while {A} turns once.",
                                        f"It turns the other way round, {times(1 / r)} times faster, but with {times(1 / r)} times less strength (before losses)."])

    def meshes(self) -> None:
        f, seen = self.f, 0
        for g in self.groups:
            if g.get("mesh") and all(p in f.specs and "teeth" in f.values[p] for p in g["mesh"]):
                title, say = self.mesh(*g["mesh"])
                extra = [p for p in self.of(g) if p != g["part"] and any(p in (*s, into) and g["part"] in (*s, into) for s, into, _ in f.ties)]
                if extra:
                    say.append(f"{cap(f.them(extra))} {'is' if len(extra) == 1 else 'are'} screwed to {f.the(g['part'])} and {'turns' if len(extra) == 1 else 'turn'} with it.")
                seen += 1
                self.add(f"mesh{seen}", title, say, [*g["mesh"], *extra], True)

    def output(self) -> None:
        """The shafts in bearings that the motor's movement reaches."""
        f = self.f
        moving = {p for g in self.groups for p in self.of(g)}
        for s in self.f.rides:
            rings, on = f.bearings(s), [p for p in f.carried(s) if p in moving]
            if f.is_motor(s) or not rings or not (on or s in moving):
                continue
            S = f.the(s)
            if s in moving:
                first = next((p for p in on if "teeth" in f.values[p]), on[0] if on else None)
                rest = [p for p in on if p != first]
                say = [f"{cap(f.the(first))} sits on {S}, so {S} turns with it{f', and so ' + ('does ' if len(rest) == 1 else 'do ') + f.them(rest) if rest else ''}." if first else f"{cap(S)} turns."]
                loose = [p for p in rest if f.grip(p, s) is None]
                if loose:
                    it = "it" if len(loose) == 1 else "them"
                    say.append(f"Nothing in this design fixes {f.them(loose)} to the shaft yet: the picture shows {it} as if fixed.")
                title = f"{cap(S)} turns with {f.the(first)}" if first else f"{cap(S)} turns"
            else:
                say = [f"{cap(f.them(on))} {'sits' if len(on) == 1 else 'sit'} on {S}."]
                title = f"{cap(S)} carries {f.them(on)}"
            say.append(_rings(f, rings, S))
            self.add("output", title, say, [s, *on, *rings], True)

    def result(self) -> None:
        """What the machine does with it, in the numbers its checks used."""
        f, m = self.f, self.f.motion
        kind = (f.duty or {}).get("kind")
        if kind == "wheeled_base" and m.get("ground"):
            wheels = [w["wheel"] for w in f.duty["ground"]["wheels"]]
            say = [f"One turn of a wheel rolls the robot {n(round(m['ground']['mm_per_unit'] * 360))} mm: that is the way once round the edge of the wheel."]
            rpm = next((s["rpm"] for s in m["speeds"] if s.get("rpm")), None)
            if rpm and m.get("speed_m_s"):
                say.append(f"To drive {n(m['speed_m_s'])} m each second, the wheels turn {n(round(rpm))} times a minute.")
            say.append("When one wheel turns faster than the other, the robot drives a curve." if len(wheels) == 2 else "")
            self.add("result", "The wheels roll the robot", say, wheels, True)
        elif kind == "gear_drive" and f.duty.get("output_holding_ncm"):
            d, job = f.duty, f.job or {}
            out = job.get("output")
            say = [f"The gears make the motor stronger: it can hold {sig(d['motor_holding_ncm'])} N·cm itself, and {sig(d['output_holding_ncm'])} N·cm at {f.the(out) if out in f.specs else 'the output'}, with losses counted."
                   if d["output_holding_ncm"] > d["motor_holding_ncm"] else f"At {f.the(out) if out in f.specs else 'the output'} the motor can hold {sig(d['output_holding_ncm'])} N·cm, with losses counted."]
            if d.get("load_ncm") and d.get("margin"):
                say.append(f"The machine is checked for a load of {sig(d['load_ncm'])} N·cm, so it has {sig(d['margin'])} times what it needs.")
            ends = [p for p in f.carried(out) if p != job.get("gear")] if out in f.specs else []
            self.add("result", "What comes out", say, [out, job.get("gear"), *ends], True)
        elif kind == "gripper" and m.get("jaw_mm"):
            fingers = [p for p in ((f.job or {}).get("finger_a"), (f.job or {}).get("finger_b")) if p in f.specs]
            say = [f"The two gears turn opposite ways, so the fingers open and close together: from {n(round(m['jaw_mm']['closed'], 1))} mm apart to {n(round(m['jaw_mm']['open'], 1))} mm."]
            if m.get("grip_n") and m.get("object"):
                need = (f.duty.get("grip") or {}).get("needed_n")
                say.append(f"On an object {n(m['object']['width_mm'])} mm wide they press with {sig(m['grip_n'])} N" + (f"; {sig(need)} N is enough to hold it." if need and need < m["grip_n"] else "."))
            self.add("result", "The fingers close on the object", say, fingers, True)

    def unturned(self) -> None:
        """Motors that turn something the machine's job does not name, or nothing at all."""
        f = self.f
        for o in self.f.motion.get("left_out") or []:
            on = [p for p in f.rides.get(o["motor"], []) if p in f.specs]
            if on:
                self.add("also", "There is one more motor",
                         [f"{cap(f.the(o['motor']))} carries {f.them(on)} on its shaft.",
                          f"The job this machine is checked for doesn't include {f.them(on)}, so the picture leaves {'it' if len(on) == 1 else 'them'} still."], [o["motor"], *on])

    # ---------------------------------------------------------------- shafts no motor turns
    def by_hand(self) -> None:
        f = self.f
        moving = {p for g in self.groups for p in self.of(g)}
        free = [s for s in f.rides if not f.is_motor(s) and f.bearings(s) and s not in moving and not set(f.carried(s)) & moving]
        if not free:
            return
        driven = bool(self.groups)
        pair = _gear_pair(f, free)
        groups, loose = [], []
        for s in free:
            on = f.carried(s)
            loose += [(p, s) for p in on if f.grip(p, s) is None]
        S = f.them(free)
        one = len(free) == 1
        on = [p for s in free for p in f.carried(s)]
        say = [f"{f'No motor drives {S}' if driven else 'There is no motor in this machine'}: {('it' if one else 'they') if driven else S} can be turned by hand."]
        if on:
            say.append(f"{cap(f.them(on))} {'sits' if len(on) == 1 else 'sit'} on {'it' if one else 'them'} and {'turns' if len(on) == 1 else 'turn'} with {'it' if one else 'them'}.")
        grips = [(p, s) for s in free for p in f.carried(s) if f.grip(p, s)]
        if loose and grips:
            say.append(f"A set screw or a flat side holds {f.them(p for p, _ in grips)} there. Nothing in this design fixes {f.them(p for p, _ in loose)} yet, so you would have to do that yourself.")
        elif loose:
            it = "it" if len(loose) == 1 else "them"
            say.append(f"Nothing in this design fixes {it} to the shaft{'' if one else 's'} yet, so you would have to do that yourself.")
        elif grips:
            say.append(f.grip(*grips[0]) if len(grips) == 1 else "A set screw presses on each shaft and holds them there." if all(f.pressed(p, s) and not f.flat(p) for p, s in grips) else "")
        say = say[:3]
        rings = [r for s in free for r in f.bearings(s)]
        ground = {s: _hand_group(f, s) for s in free}
        if not driven and all(ground.values()):
            groups = [g for g in ground.values() if g]
            if pair:
                a, b, sa, sb = pair
                ratio = f.values[a]["teeth"] / f.values[b]["teeth"]
                same = float(np.dot(ground[sa]["axis"], ground[sb]["axis"])) > 0
                ground[sb] |= {"per_unit": (-ratio if same else ratio), "ratio_to_motor": -ratio, "mesh": [a, b]}
            else:
                groups = groups[:1] if len(groups) > 1 and not pair else groups
            self.hand = {"kind": "turn", "of": groups[0]["part"], "of_label": groups[0]["label"], "groups": groups, "how": [], "speeds": [],
                         "speed_from": "Turned by hand: the speed is only for the picture.", "left_out": [], "assumed": [], "still": [], "parts_moving": len(groups)}
        self.add("hand", f"{cap(S)} {'turns' if one else 'turn'} by hand" if not driven else f"{cap(S)} {'turns' if one else 'turn'} freely", say, [*free, *on], self.hand is not None)
        if pair:
            a, b, sa, sb = pair
            title, lines = self.mesh(a, b)
            self.add("mesh1", title, lines, [a, b, sa, sb], self.hand is not None)
        seats = list(dict.fromkeys(t["part"] for j in f.holes if j["at"].split(".")[0] in rings and j["at"].endswith(".outer") for t in j["through"]))
        say = [_rings(f, rings, S if one else "the shafts")]
        if seats:
            say.append(f"{'Each bearing sits' if len(rings) > 1 else 'The bearing sits'} in a hole in {f.them(seats) if len(seats) == 1 else 'its own holder: ' + f.them(seats)}.")
        self.add("rings", f"{cap(f.them(rings))} let{'s' if len(rings) == 1 else ''} {'it' if one else 'them'} turn", say, [*rings, *seats, *free], self.hand is not None)

    # ---------------------------------------------------------------- nothing turns
    def still(self) -> None:
        f = self.f
        g = self.f.spec.get("ground")
        if f.motors:
            self.add("motor", f"{cap(f.them(f.motors))} {'has' if len(f.motors) == 1 else 'have'} nothing to turn yet",
                     [f"{cap(f.them(f.motors))} {'is' if len(f.motors) == 1 else 'are'} in place, but nothing sits on {'its shaft' if len(f.motors) == 1 else 'their shafts'}, so nothing else moves.",
                      f"{'Its shaft is' if len(f.motors) == 1 else 'Each shaft is'} {n(f.values[f.motors[0]]['shaft_diameter'])} mm thick: a wheel, a gear or an arm with a hole of that size could go on it."], f.motors)
        if g in f.specs:
            size = _size_of(f, g)
            self.add("ground", f"It starts with {f.the(g)}",
                     ["" if f.motors else "Nothing in this machine turns: it is made to stand still and hold things.",
                      f"{cap(f.the(g))}{f', {size},' if size else ''} is the part the rest is built on."], [g])
        rows = f.layers
        if len(rows) > 3 or (len(rows) > 1 and len({(len(r), h) for _, _, r, h in rows}) == 1):
            rods = [r for *_, rs, _ in rows for r in rs]
            plates = list(dict.fromkeys(p for a, b, *_ in rows for p in (a, b)))
            each = {len(r) for _, _, r, _ in rows}
            highs = sorted({h for *_, h in rows})
            self.add("layers", f"{cap(f.kinds(rods) if len({f._split(r)[0] for r in rods}) == 1 else f'{len(rods)} rods')} keep the plates apart",
                     [f"Between each two plates stand {each.pop()} rods." if len(each) == 1 else f"{len(rods)} rods stand between the plates.",
                      f"Each is {n(highs[0])} mm long, so that is the space between one plate and the next." if len(highs) == 1 else f"They are {listed(n(h) for h in highs)} mm long, so the plates are that far apart.",
                      f"There are {len(plates)} plates, one above the other."], [*rods, *plates])
        else:
            for k, (a, b, rods, h) in enumerate(rows, 1):
                self.add(f"layer{k}", f"{cap(f.kinds(rods))} hold {f.the(b)}", [_apart(f, a, b, rods, h)], [a, b, *rods])

    # ---------------------------------------------------------------- what it stands on, and what holds it
    def stands(self) -> None:
        f = self.f
        if (f.duty or {}).get("kind") == "wheeled_base":
            rows = f.duty["ground"].get("supports") or []
            ids = [r["part"] for r in rows if r["part"] in f.specs]
            gaps = {round(r["gap_mm"], 2) for r in rows}
            if ids and len(gaps) == 1:
                gap = gaps.pop()
                tip = (f.duty.get("stability") or {}).get("tip_angle_deg")
                self.add("stands", f"{cap(f.them(ids))} {'keeps' if len(ids) == 1 else 'keep'} it level",
                         [f"The robot stands on its {len(f.duty['ground']['wheels'])} wheels. {cap(f.them(ids))} {'ends' if len(ids) == 1 else 'end'} {n(gap)} mm above the floor and {'catches' if len(ids) == 1 else 'catch'} it when it leans."
                          if gap > 0.01 else f"The robot stands on its {len(f.duty['ground']['wheels'])} wheels and on {f.them(ids)}, which {'slides' if len(ids) == 1 else 'slide'} over the floor.",
                          f"It would only fall over on a slope steeper than {n(round(tip))}°." if tip else ""], ids)
                return
        legs = {}
        for stack, into, _ in f.ties:
            if f.values.get(into, {}).get("base_shape") == "cylinder" and re.search(r"\b(leg|foot|feet)\b", f._split(into)[0], re.I) and not any(into in r for *_, r, _ in f.layers):
                legs[into] = stack[0]
        if legs and len(set(legs.values())) == 1 and len({f.values[x]["height"] for x in legs}) == 1:
            on, ids = next(iter(legs.values())), list(legs)
            self.add("stands", f"It stands on {f.kinds(ids)}", [f"{cap(f.them(ids))} {'is' if len(ids) == 1 else 'are'} screwed to {f.the(on)}. "
                                                                f"{'It is' if len(ids) == 1 else 'Each is'} {n(f.values[ids[0]]['height'])} mm long."], [*ids, on, *f.screws(ids)])

    def holds(self) -> None:
        """What holds it together: the screws, by what they join."""
        f = self.f
        if not f.ties:
            on = [(s, p) for s, ps in f.rides.items() for p in ps]
            seats = [(j["at"].split(".")[0], t["part"]) for j in f.holes if j["at"].endswith(".outer") for t in j["through"]]
            say = [f"The only screws are {len(f.bolts)} set screw{'' if len(f.bolts) == 1 else 's'} on the shaft{'' if len(f.rides) == 1 else 's'}." if f.bolts else "There are no screws in this machine."]
            say[0] += " The other parts sit in or on each other." if seats and f.bolts else " Its parts only sit in or on each other." if seats else \
                " The design says where each part goes, but not yet what keeps it there."
            if seats:
                say.append(f"{cap(f.them(a for a, _ in seats))} {'sits' if len(seats) == 1 else 'sit'} in {f.them(b for _, b in seats)}" + (f", and {f.the(on[0][0])} in {f.them(a for a, _ in seats)}." if on and len(f.rides) == 1 else "."))
            self.add("holds", "What holds it together", say, f.parts)
            return
        # rods between plates are one thing: they hold two plates apart
        rods = {r for *_, rs, _ in f.layers for r in rs}
        legs = {p for s in self.out if s["id"] == "stands" for p in s["parts"] if f.values.get(p, {}).get("base_shape") == "cylinder" and (f.duty or {}).get("kind") != "wheeled_base"}
        say, lit = [], [f.spec.get("ground")]
        if not any(s["id"].startswith("layer") for s in self.out):
            for a, b, rs, h in f.layers[:2]:
                say.append(_apart(f, a, b, rs, h))
                lit += [a, b, *rs]
        by: dict[tuple[str, str], tuple[list[str], list[str], int]] = {}
        for stack, into, rows in f.ties:
            if into in rods or (into in legs and stack):
                continue
            x, y = ([into], stack) if not f.is_motor(stack[0]) and (f.is_motor(into) or f.body[into] == f.body.get(f.spec.get("ground") or "") and f.values[into].get("base_shape") == "cylinder") else (stack, [into])
            key = (self.sort(x[0]), self.sort(y[0]))
            a, b, k = by.get(key, ([], [], 0))
            by[key] = (a + x, b + y, k + len(rows))
        pairs = sorted(by.values(), key=lambda t: not any(f.is_motor(p) for p in t[0]))
        links = [f"{k} screw{'' if k == 1 else 's'} {'holds' if k == 1 else 'hold'} {f.them(a)} to {f.them(b)}" for a, b, k in pairs]
        for a, b, _ in pairs[:3]:
            lit += [*a, *b]
        if links and len(links) <= 3:
            say.append(cap(listed(links)) + ".")
        elif links:
            say.append(cap(listed(links[:2])) + ".")
        told = sum(k for *_, k in pairs) if len(links) <= 3 else sum(k for *_, k in pairs[:2])
        ends = sum(len(rows) for _, into, rows in f.ties if into in rods)
        if ends and any(s["id"].startswith("layer") for s in self.out):
            say.append(f"{ends} screws go through the plates into the ends of the rods.")
            told += ends
        kinds = Counter(j["size"] for j in f.bolts)
        total = sum(kinds.values())
        if told == total and len(kinds) == 1:
            say.append(f"{'It is an' if total == 1 else 'They are all'} {next(iter(kinds))}{'' if total == 1 else ' screws'}." if total > 1 else f"It is an {next(iter(kinds))} screw.")
        else:
            say.append(f"In all there {'is' if total == 1 else 'are'} {total} screw{'' if total == 1 else 's'}: " + (f"{'it is' if total == 1 else 'all'} {next(iter(kinds))}." if len(kinds) == 1 else listed(f"{k} × {s}" for s, k in sorted(kinds.items())) + "."))
        self.add("holds", "What holds it together", say, [*lit, *(j["screw_id"] for j in f.bolts)])

    def sort(self, pid: str) -> str:
        """Parts that are told of together: the two motors of a base, its two skids."""
        f = self.f
        stem = f._split(pid)[0]
        return "motor" if f.is_motor(pid) else re.sub(r"^(left|right|front|rear|back) ", "", stem) if f.specs[pid].get("template") != "mounting_plate" else stem

    def short(self) -> None:
        """Never more than seven steps: the ones that say least go first; at least three where there are as many things to say."""
        for sid in ("also", "stands", "direct", "output"):
            if len(self.out) > MAX_STEPS:
                self.out = [s for s in self.out if s["id"] != sid]
        self.out = self.out[:MAX_STEPS - 1] + self.out[-1:] if len(self.out) > MAX_STEPS else self.out


def _apart(f: Facts, a: str, b: str, rods: list[str], h: float) -> str:
    one = len(rods) == 1
    return f"{cap(f.them(rods))}, {'' if one else 'each '}{n(h)} mm long, {'keeps' if one else 'keep'} {f.the(a)} and {f.the(b)} {n(h)} mm apart."


def _rings(f: Facts, rings: list[str], shaft: str) -> str:
    if len(rings) == 1:
        return f"{cap(f.the(rings[0]))} holds {shaft} in place and still lets it turn easily."
    many = shaft == "the shafts"
    return f"{cap(f.them(rings))} hold {shaft} in place and still let {'them' if many else 'it'} turn easily."


def _gear_pair(f: Facts, shafts: list[str]) -> tuple[str, str, str, str] | None:
    """Two gears on two of these shafts whose teeth are in each other, the smaller first: (gear, gear, its shaft, the other's)."""
    on = [(p, s) for s in shafts for p in f.carried(s) if f.specs[p].get("template") == "spur_gear"]
    hits = []
    for i, (a, sa) in enumerate(on):
        for b, sb in on[i + 1:]:
            va, vb = f.values[a], f.values[b]
            A, B = f.axis(a, ("bore",)), f.axis(b, ("bore",))
            if sa == sb or A is None or B is None or abs(va["module"] - vb["module"]) > 1e-6 or abs(abs(A[1] @ B[1]) - 1) > 1e-4:
                continue
            far = np.linalg.norm(np.cross(B[0] - A[0], A[1]))
            along = sorted(((B[0] - A[0]) @ A[1], (B[0] + B[1] * vb["face_width"] - A[0]) @ A[1]))
            m = va["module"]
            if -0.02 * m <= far - m * (va["teeth"] + vb["teeth"]) / 2 <= 0.5 * m and along[0] < va["face_width"] - 0.5 and along[1] > 0.5:
                hits.append((a, b, sa, sb) if va["teeth"] <= vb["teeth"] else (b, a, sb, sa))
    return hits[0] if len(hits) == 1 else None


def _hand_group(f: Facts, shaft: str) -> dict | None:
    """A shaft with what it carries, as one turning group. None unless it has room to turn: every solid that isn't round about the
    shaft has to clear everything that stands still by the circle it sweeps, judged by boxes round the solids (so on the safe side)."""
    ax = f.shaft_of(shaft)
    mine = {shaft, *f.carried(shaft)}
    body = {p for p in f.parts if any(f.body[p] == f.body[m] for m in mine)} | mine
    body |= {j["screw_id"] for j in f.bolts if j.get("press_on") and ({j.get("into"), j["press_on"]} & mine)}
    if any(f.body.get(f.spec.get("ground") or "") == f.body[p] for p in body):
        return None
    p0, z, _, _ = ax
    x = np.cross(z, [1.0, 0, 0] if abs(z[0]) < 0.9 else [0, 1.0, 0])
    x /= np.linalg.norm(x)
    frame = np.stack([x, np.cross(z, x), z])
    names = {c["name"]: c["part"] for c in f.b["components"]}
    local = {c: (pts - p0) @ frame.T for c, pts in f.points.items()}
    still = {c: (v.min(0), v.max(0)) for c, v in local.items() if names[c] not in body}
    for c, v in local.items():
        part = names[c]
        if part not in body:
            continue
        if part in f.specs and (f.specs[part].get("template") in ("wheel", "spur_gear") or f.values[part].get("base_shape") in ("cylinder", "tube")):
            continue
        r, lo, hi = float(np.hypot(v[:, 0], v[:, 1]).max()), v[:, 2].min(), v[:, 2].max()
        for a, b in still.values():
            near = math.hypot(*(max(a[k], -b[k], 0.0) for k in (0, 1)))
            if near < r + 0.2 and a[2] < hi - NEAR and b[2] > lo + NEAR:
                return None
    comps = [c for c, part in names.items() if part in body]
    return {"part": shaft, "label": f.parts[shaft]["label"], "motor": "", "motor_label": "", "components": comps, "origin": p0.tolist(), "axis": z.tolist(),
            "per_unit": 1.0, "ratio_to_motor": 1.0, "mesh": None}


# ------------------------------------------------------------------------------------------ what the request said
class _Items(asked_.Machine):
    """asked.Machine on the finished answer instead of the solids: a part's box is that of its mesh."""

    def __init__(self, f: Facts):
        self.f = f
        self.duty = SimpleNamespace(**f.job) if f.job else None
        parts = {pid: SimpleNamespace(id=pid, transform=np.array(p["transform"], dtype=float), label=p["label"]) for pid, p in f.parts.items()}
        spec = SimpleNamespace(parts=[SimpleNamespace(id=i, name=s.get("name"), template=s.get("template"), hardware=s.get("hardware")) for i, s in f.specs.items()], duty=self.duty)
        self.b = SimpleNamespace(parts=parts, joints=f.b["joints"], resolved=SimpleNamespace(spec=spec, values=f.values))
        self.items = asked_._items(self.b)
        self._box = {}

    def box(self, it, frame=None):
        T = np.linalg.inv(it.placed.transform if frame is None else frame)
        pts = np.concatenate([self.f.points[c] for c in self.f.parts[it.id]["components"] if c in self.f.points])
        v = pts @ T[:3, :3].T + T[:3, 3]
        (a, b, c), (d, e, g) = v.min(0), v.max(0)
        return SimpleNamespace(xmin=a, ymin=b, zmin=c, xmax=d, ymax=e, zmax=g, xlen=d - a, ylen=e - b, zlen=g - c)


SIZE_KEYS = {
    "mounting_plate": {"long": "length", "wide": "width", "thick": "thickness"},
    "bracket": {"wide": "width", "thick": "thickness", "tall": "upright_height", "long": "base_length"},
    "wheel": {"dia": "diameter", "wide": "width", "thick": "width"},
    "spur_gear": {"thick": "face_width", "wide": "face_width"},
}


class _Reader(asked_.Reader):
    """The comparison of asked.py, which also keeps which size of which part each number was compared with."""

    def __init__(self, request: str, f: Facts):
        self.f = f
        self.hits: list[tuple[dict, str, str]] = []      # (row, part, param)
        super().__init__(request, _Items(f))

    def _keep(self, before: int, refs: list[tuple[str, str]], unsure: bool = False) -> None:
        """`unsure`: some of the parts the words could mean have this size and some don't."""
        for r in self.rows[before:]:
            if r["status"] in (asked_.MATCH, asked_.DIFFER) or unsure:
                self.hits += [(r, p, k) for p, k in refs]

    def _key(self, it, q: str) -> str | None:
        """The parameter behind "long", "wide", "thick" … of a part; of two equal ones, the one of that name."""
        t = it.template
        size = (self.m.sizes(it) or {}).get(q)
        if size is None:
            return None
        if t == "custom":
            if it.values.get("base_shape") != "box":
                return "diameter" if q == "dia" else "height"
            own = {"long": "length", "wide": "width", "thick": "height", "tall": "height"}[q]
            return next((k for k in (own, "length", "width", "height") if abs(float(it.values[k]) - size) < 1e-6), None)
        own = SIZE_KEYS.get(t or "", {}).get(q)
        if t == "mounting_plate" and own and abs(float(it.values[own]) - size) > 1e-6:
            own = {"length": "width", "width": "length"}[own]
        return own

    def verdict(self, i, j, asked, noun, items, get, want, about, what, *a, **kw):
        before = len(self.rows)
        super().verdict(i, j, asked, noun, items, get, want, about, what, *a, **kw)
        q = next((k for k, w in asked_.WORDS.items() if w == what), None)
        if what == "body length":
            return self._keep(before, [(it.id, "body_length") for it in items])
        if q:
            fits = [it for it in items if asked_.close(want, float(get(it)[0] or 0), about)]
            unsure = bool(fits) and any(r["status"] == asked_.SKIP and r["measured"] for r in self.rows[before:])
            same = fits if fits and not unsure else items
            self._keep(before, [(it.id, k) for it in same if (k := self._key(it, q))], unsure)

    def on_dims(self, i, t):
        before, get = len(self.rows), self.m.find
        seen: list = []

        def find(noun):
            got = get(noun)
            seen[:] = got[0]
            return got
        self.m.find = find
        try:
            super().on_dims(i, t)
        finally:
            self.m.find = get
        for r in self.rows[before:]:
            if r["status"] not in (asked_.MATCH, asked_.DIFFER):
                continue
            for it in seen:
                keys = ("diameter", "height") if it.values.get("base_shape") in ("cylinder", "tube") and it.template == "custom" else ("length", "width", "thickness" if it.template == "mounting_plate" else "height")
                left = list(t.value)
                if r["status"] == asked_.DIFFER:
                    keys = keys[:len(left)] if len(left) < len(keys) else keys
                    self.hits += [(r, it.id, k) for k in keys]
                    continue
                for k in keys:
                    hit = next((v for v in left if asked_.close(v, float(it.values[k]), self.about(i))), None)
                    if hit is not None:
                        left.remove(hit)
                        self.hits.append((r, it.id, k))

    def on_ratio(self, i, t):
        before = len(self.rows)
        super().on_ratio(i, t)
        self._keep(before, [(it.id, "teeth") for it in self.gears()])

    def on_module(self, i, t):
        before = len(self.rows)
        super().on_module(i, t)
        self._keep(before, [(it.id, "module") for it in self.gears()])

    def on_teeth(self, i, t):
        before = len(self.rows)
        super().on_teeth(i, t)
        self._keep(before, [(it.id, "teeth") for it in self.gears() if it.values["teeth"] == t.value][:1] if self.rows[before:] and self.rows[-1]["status"] == asked_.MATCH else [])

    def on_hardware(self, i, t):
        before = len(self.rows)
        super().on_hardware(i, t)
        brg = t.data.get("brg")
        self._keep(before, [(it.id, "") for it in self.m.items if it.hardware and (it.hardware == f"bearing_{brg}" if brg else "motor" in it.heads)])


# ------------------------------------------------------------------------------------------ why this size
def _sum(tree: ast.expr, get) -> str | None:
    """A formula with its numbers put in: "2 × 50 − 8". None for anything but + − × ÷ of numbers."""
    def at(x: ast.expr, level: int) -> str:
        if isinstance(x, ast.Constant) and isinstance(x.value, (int, float)) and not isinstance(x.value, bool):
            return n(x.value)
        if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name):
            v = get(x.value.id, x.attr)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
                return n(v)
        if isinstance(x, ast.BinOp) and type(x.op) in OPS:
            sign, own = OPS[type(x.op)]
            out = f"{at(x.left, own)} {sign} {at(x.right, own + (sign in '−÷'))}"
            return f"({out})" if own < level else out
        raise ValueError
    try:
        return at(tree, 0)
    except ValueError:
        return None


OPS = {ast.Add: ("+", 1), ast.Sub: ("−", 1), ast.Mult: ("×", 3), ast.Div: ("÷", 3)}
MAIN = {
    "mounting_plate": ["length", "width", "thickness"],
    "bracket": ["base_length", "upright_height", "width", "thickness"],
    "wheel": ["diameter", "width", "hub_diameter"],
    "spur_gear": ["teeth", "module", "face_width"],
}
SHAPE = {"box": ["length", "width", "height"], "cylinder": ["diameter", "height"], "tube": ["diameter", "inner_diameter", "height"]}
# a size that only counts when another setting is on: {its name: that setting}
NEEDS = {"corner_hole_diameter": "corner_holes", "corner_hole_inset": "corner_holes", "countersink_diameter": "countersink", "pattern_hole_diameter": "pattern",
         "circle_pcd": "circle", "circle_count": "circle", "grid_rows": "grid", "grid_cols": "grid", "grid_spacing_x": "grid", "grid_spacing_y": "grid",
         "slot_length": "slotted_holes", "gusset_thickness": "gusset", "gusset_size": "gusset", "tire_groove_width": "tire_groove", "tire_groove_depth": "tire_groove",
         "traction_groove_width": "traction_grooves", "traction_groove_depth": "traction_grooves", "lightening_hole_diameter": "lightening_holes",
         "mounting_hole_diameter": "mounting_holes", "mounting_hole_pcd": "mounting_holes", "tire_thickness": "include_tire", "hub_length": "hub_diameter"}
SAYS = {       # (part, param) as a sentence names it; a template's own label otherwise
    "outer_diameter": "outside width", "bore_diameter": "hole", "shaft_diameter": "shaft", "flange": "square front", "body_length": "body length",
    "shaft_length": "shaft length", "pilot_diameter": "round collar", "bolt_square": "screw spacing", "width": "width", "upright_height": "height", "base_length": "foot length",
    "face_width": "tooth width", "hub_diameter": "hub width", "shaft_flat_across": "shaft across its flat side", "height": "height", "diameter": "diameter", "teeth": "number of teeth",
    "module": "module", "hub_length": "hub length", "flat_depth": "flat side", "thickness": "thickness", "length": "length", "inner_diameter": "inside width",
    "hole_diameter": "hole size", "web_thickness": "web thickness", "bend_radius": "inner corner radius", "base_holes": "number of holes in the foot", "upright_holes": "number of holes in the upright",
}
HARD = {"Motors": [("shaft_diameter", "Shaft thickness"), ("shaft_length", "Shaft length"), ("body_length", "Body length"), ("flange", "Square front"), ("pilot_diameter", "Round collar"), ("bolt_square", "Screw spacing")],
        "Bearings": [("bore_diameter", "Hole"), ("outer_diameter", "Outside width"), ("width", "Width")]}


RANK = [asked_.MATCH, asked_.DIFFER, asked_.SKIP]


class Sizes:
    def __init__(self, f: Facts, request: str | None):
        self.f, self.request = f, (request or "").strip()
        self.hits: dict[tuple[str, str], dict] = {}
        self.loose: list[tuple[float, str, bool]] = []      # numbers of the request no size was compared with: (it, its words, a count)
        if self.request and asked_.has_numbers(self.request):
            r = _Reader(self.request, f)
            rows = r.run()
            for row, p, k in r.hits:
                have = self.hits.get((p, k))
                if have is None or RANK.index(row["status"]) < RANK.index(have["status"]):
                    self.hits[(p, k)] = row
            used = [(x["start"], x["end"]) for x, *_ in r.hits]
            for t in r.toks:
                if t.kind in ("len", "dims", "count", "teeth") and not any(a <= t.start < b for a, b in used):
                    row = next((x for x in rows if x["start"] <= t.start < x["end"]), None)
                    for v in (t.value if t.kind == "dims" else [t.value]):
                        self.loose.append((float(v), row["quote"] if row else t.text, t.kind in ("count", "teeth")))
        self.reads: dict[str, list[str]] = {}
        for ref, d in f.b["driven"].items():
            for r_ in d["reads"]:
                self.reads.setdefault(r_, []).append(ref)

    def all(self) -> dict[str, dict]:
        out = {}
        for pid in self.f.parts:
            rows, intro = self.screw(pid) if pid not in self.f.specs else self.bought(pid) if self.f.specs[pid].get("hardware") else self.made(pid)
            if rows or intro:
                out[pid] = {"intro": intro, "rows": rows, "words": words_in(" ".join([intro, *(w for r in rows for w in (r["label"], *r["why"]))]), {"Motor", "Shaft", "M3, M4 …"})}
        return out

    # ---------------------------------------------------------------- the pieces of a sentence
    def unit(self, pid: str, key: str) -> str:
        sp = self.f.specs[pid]
        ps = LIBRARY[sp["hardware"]].options if sp.get("hardware") else TEMPLATES[sp["template"]].params
        p = next((p for p in ps if p.name == key), None)
        u = p.unit if p else "" if key in ("teeth",) else "mm"
        return f" {u}" if u and u != "°" else u or ""

    def says(self, pid: str, key: str, short: bool = False) -> str:
        """"the bearing's hole", "the plate's thickness"."""
        sp = self.f.specs.get(pid, {})
        what = SAYS.get(key) or key.replace("_", " ")
        if sp.get("template") == "custom" and key == "height":
            what = self.tall(pid)
        return what if short else f"{poss(self.f.the(pid))} {what}"

    def tall(self, pid: str) -> str:
        """What the third size of a plain block or cylinder is called: a rod has a length, a disc or a plate a thickness."""
        v = self.f.values[pid]
        h = float(v["height"])
        if v.get("base_shape") == "box":
            return "thickness" if h * 2 <= min(v["length"], v["width"]) else "height"
        return "length" if h >= v["diameter"] else "thickness" if h * 2 <= v["diameter"] else "height"

    def name(self, pid: str, key: str) -> str:
        sp = self.f.specs[pid]
        if sp["template"] == "custom" and key == "height":
            return cap(self.tall(pid))
        special = {"bore_lead_in": "Wider start of the hole", "pressure_angle": "Slope of the teeth", "web_thickness": "Thickness between hub and rim", "teeth": "Number of teeth", "module": "Tooth size (module)", "face_width": "Tooth width", "base_length": "Foot length", "upright_height": "Height", "hub_diameter": "Hub width",
                   "flat_depth": "Flat side of the hole", "bend_radius": "Inner corner radius", "diameter": "Diameter"}
        label = next((p.label for p in TEMPLATES[sp["template"]].params if p.name == key), key.replace("_", " "))
        return special.get(key) or label.replace("Ø", "width")

    def follow(self, pid: str, key: str) -> tuple[str, list[str]]:
        """What else changes with this size: (a sentence without its verb, the parts)."""
        seen, queue = [], [f"{pid}.{key}"]
        while queue:
            for r in self.reads.get(queue.pop(0), []):
                if r not in seen:
                    seen.append(r)
                    queue.append(r)
        if not seen:
            return "", []
        by: dict[tuple[str, str], list[str]] = {}
        for r in seen:
            p, _, k = r.partition(".")
            if p in self.f.specs:
                by.setdefault((self.f._split(p)[0] if self.f._split(p)[1] else p, k), []).append(p)
        parts = list(dict.fromkeys(p for ps in by.values() for p in ps))

        def those(ps: list[str]) -> str:
            stem = self.f._split(pid)[0]
            rest = len(ps) == self.f._stems[stem] - 1 and pid not in ps and all(self.f._split(p)[0] == stem for p in ps)
            return poss(f"the other {len(ps)} {plural(stem)}" if rest else self.f.them(ps))
        names = [self.says(ps[0], k) if len(ps) == 1 else f"{those(ps)} {self.says(ps[0], k, True)}" for (_, k), ps in by.items()]
        n_more = len(names) - 3
        said = listed(names) if n_more <= 0 else ", ".join(names[:3]) + f" and {n_more} more size{'' if n_more == 1 else 's'}"
        return said, parts

    def because(self, pid: str, key: str, d: dict) -> list[str]:
        """A linked size in words: what it is the same as, or how it is worked out; and the reason where the two sizes tell it."""
        f, me = self.f, self.f.specs[pid]
        try:
            tree = ast.parse(d["to"].strip(), mode="eval").body
        except SyntaxError:
            return []
        if isinstance(tree, ast.Constant):
            return ["Set to this number in the design."]

        def ref(x) -> tuple[str, str] | None:
            return (x.value.id, x.attr) if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id in f.specs else None

        def val(p: str, k: str) -> str:
            v = f.values[p].get(k)
            return f"{n(v)}{self.unit(p, k)}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)
        if r := ref(tree):
            p, k = r
            hw, src = f.specs[p].get("hardware"), (k, key)
            if f.is_bearing(p) and src == ("bore_diameter", "diameter"):
                return [f"It has to fit the hole in {f.the(p)}, which is {val(p, k)}."]
            if f.is_bearing(p) and src[0] == "width":
                return [f"As thick as {f.the(p)} is wide ({val(p, k)}), because the bearing sits in it."] if any(
                    j["at"] == f"{p}.outer" and any(t["part"] == pid for t in j["through"]) for j in f.holes) else [f"The same as {self.says(p, k)} ({val(p, k)})."]
            if key == "module":
                return [f"The same as {poss(f.the(p))}. Gears only fit together when their teeth have the same size."]
            if key == "bore_diameter" and (f.is_motor(p) or k in ("diameter", "bore_diameter")):
                return [f"It has to fit {f.the(p)}: {self.says(p, k, True)} {val(p, k)}."]
            same = "The same as " + self.says(p, k) + f" ({val(p, k)})"
            return [same + ("." if hw or f._split(p)[0] != f._split(pid)[0] or me.get("template") != f.specs[p].get("template") else ", so that they match.")]
        if isinstance(tree, ast.BinOp) and isinstance(tree.op, (ast.Add, ast.Sub)):
            a, b = ref(tree.left), ref(tree.right)
            num = lambda x: float(x.value) if isinstance(x, ast.Constant) and isinstance(x.value, (int, float)) else None  # noqa: E731
            if a and (c := num(tree.right)) is not None:
                return [f"{n(c)} mm {'more' if isinstance(tree.op, ast.Add) else 'less'} than {self.says(*a)} ({val(*a)})."]
            if b and isinstance(tree.op, ast.Add) and (c := num(tree.left)) is not None:
                return [f"{n(c)} mm more than {self.says(*b)} ({val(*b)})."]
            if a and b:
                return [f"{cap(self.says(*a))} ({val(*a)}) {'and' if isinstance(tree.op, ast.Add) else 'less'} {self.says(*b)} ({val(*b)}){' together' if isinstance(tree.op, ast.Add) else ''}."]
        reads = [r.partition(".") for r in d["reads"]]
        if reads and all(p in f.specs for p, _, _ in reads):
            names = [f"{self.says(p, k)} ({val(p, k)})" for p, _, k in reads]
            how = _sum(tree, lambda p, k: f.values[p].get(k) if p in f.specs else None)
            how = f": {how} = {n(d['value'])}" if how else ""
            return [f"Worked out from {listed(names)}{how}." if len(names) <= 4 else f"Worked out from {len(names)} other sizes, among them {listed(names[:2])}{how}."]
        return []

    def origin(self, pid: str, key: str, value: float) -> tuple[str, list[str]]:
        """(kind, why) for one size of a made part."""
        f, row = self.f, self.hits.get((pid, key))
        d = f.b["driven"].get(f"{pid}.{key}")
        why, kind = [], ""
        if row and row["status"] == asked_.MATCH:
            why, kind = [f"You asked for “{row['quote']}”: the gears here give {row['measured']}." if row["thing"] == "Gear ratio" else f"You asked for it: “{row['quote']}”."], "asked"
        elif row and row["status"] == asked_.DIFFER:
            why, kind = [f"Your request says “{row['quote']}”. This machine has {row['measured']}."], "differs"
        elif row:
            why, kind = [f"Your request says “{row['quote']}”. FORGE can't tell for sure which part that means."], "unsure"
        if d:
            why += self.because(pid, key, d)
            kind = kind or "linked"
        if kind:
            return kind, why
        flat = f.specs[pid]["template"] == "mounting_plate" or f.values[pid].get("base_shape") == "box"
        same = next((q for v, q, count in sorted(self.loose, key=lambda x: bool(re.search(r"\d\s*(x|×|by)\s*\d", x[1])) != flat) if count == (key == "teeth") and v >= 5 and abs(v - value) < NEAR), None)
        if same:
            return "asked", [f"Your request has this number too: “{same}”."]
        default = next((p.default for p in TEMPLATES[f.specs[pid]["template"]].params if p.name == key), None)
        if isinstance(default, (int, float)) and abs(float(default) - value) < 1e-6:
            return "default", ["FORGE's usual size for this." + (" It found no number for it in your request." if self.request else "")]
        return "design", ["Chosen in the design, or set by you since." + (" FORGE found no number for it in your request." if self.request else "")]

    def row(self, pid: str, label: str, value: str, why: list[str], kind: str, param: str | None = None, note: str = "") -> dict:
        said, parts = self.follow(pid, param) if param else ("", [])
        return {"label": label, "param": param, "value": value, "why": [w for w in why if w], "kind": kind, "note": note, "follow": said, "parts": parts}

    # ---------------------------------------------------------------- one part
    def made(self, pid: str) -> tuple[list[dict], str]:
        f, sp, v = self.f, self.f.specs[pid], self.f.values[pid]
        tpl = TEMPLATES[sp["template"]]
        first = SHAPE.get(v.get("base_shape"), []) if sp["template"] == "custom" else MAIN.get(sp["template"], [])
        bored = sp["template"] in ("wheel", "spur_gear")
        rows = []
        for p in sorted(tpl.params, key=lambda p: first.index(p.name) if p.name in first else 99):
            x = v.get(p.name)
            ref = f"{pid}.{p.name}"
            if p.kind not in ("float", "int") or not isinstance(x, (int, float)) or isinstance(x, bool) or not self.counts(p.name, sp["template"], v, first):
                continue
            if not x or (p.name == "hole_diameter" and any(abs((j.get("clearance_hole_mm") or 0) - x) < NEAR and any(t["part"] == pid for t in j.get("stack") or []) for j in f.bolts)):
                continue
            if p.name not in first and ref not in f.b["driven"] and (pid, p.name) not in self.hits and abs(float(x) - float(p.default)) < 1e-6:
                continue
            if bored and p.name in ("bore_diameter", "bore_clearance", "flat_depth"):
                continue
            kind, why = self.origin(pid, p.name, float(x))
            note = (f.b["driven"].get(ref) or {}).get("why") or ""
            rows.append(self.row(pid, self.name(pid, p.name), f"{n(x)}{self.unit(pid, p.name)}", why, kind, p.name, note))
        if bored:
            rows.append(self.bore(pid))
        return rows + self.openings(pid), ""

    @staticmethod
    def counts(key: str, template: str, v: dict, first: list[str]) -> bool:
        if template == "custom":
            return key in first
        need = NEEDS.get(key)
        if need in ("circle", "grid"):
            return need in str(v.get("pattern", ""))
        if key == "hole_diameter" and template == "bracket":
            return bool(v.get("base_holes") or v.get("upright_holes"))
        return need is None or v.get(need) not in (False, 0, 0.0, None, "none")

    def bore(self, pid: str) -> dict:
        """The hole a wheel or a gear sits on its shaft with."""
        f, v = self.f, self.f.values[pid]
        d, more = float(v["bore_diameter"]), float(v.get("bore_clearance") or 0)
        shaft = next((s for s, on in f.rides.items() if pid in on), None)
        why = []
        if shaft:
            t = f.shaft_of(shaft)[2]
            name = f"the shaft of {f.the(shaft)}" if f.is_motor(shaft) else f.the(shaft)
            gap = d + more - t
            why.append(f"{cap(name)} is {n(t)} mm thick. " + (f"The hole is {n(gap)} mm wider, so that it slides on." if gap > 0.004 else "The hole has the same size, so that it sits on it without play."))
            if f.flat(pid):
                shape = v["bore_type"]
                why.append("It has six flat sides, like the shaft." if shape == "hex" else "One side of the hole is flat, like the shaft, so that the two can't slip." if shape == "d_shaft" else "Two sides of the hole are flat, like the shaft.")
        else:
            why = self.origin(pid, "bore_diameter", d)[1]
            if more:
                why.append(f"{n(more)} mm of it is room, so that a shaft slides in.")
        return self.row(pid, "Hole for the shaft", f"{n(d + more)} mm", why, "fit" if shaft else "design", "bore_diameter", (f.b["driven"].get(f"{pid}.bore_diameter") or {}).get("why") or "")

    def openings(self, pid: str) -> list[dict]:
        """The holes the joints cut: for shafts and bearings, for screws to pass, and for their threads."""
        f, rows = self.f, []
        for j in f.holes:
            t = next((t for t in j["through"] if t["part"] == pid), None)
            at, _, iface = j["at"].partition(".")
            i = next((i for i in f.parts[at]["interfaces"] if i["name"] == iface), None) if at in f.parts else None
            if t is None or i is None or not i.get("diameter") or at not in f.specs:
                continue
            w, d = float(j["opening_mm"]), float(i["diameter"])
            gap = w - d
            what = (f"{f.the(at)}" if iface in ("outer", "axis") else f"the round collar of {f.the(at)}" if iface == "pilot" else f"the shaft of {f.the(at)}" if iface == "shaft" else f.the(at))
            name = "the collar" if iface == "pilot" else "the bearing" if iface == "outer" else "the shaft" if iface in ("shaft", "axis") and f.rides.get(at) else "it"
            why = [f"{cap(what)} is {n(d)} mm {'wide' if iface in ('outer', 'pilot') else 'thick'}. " +
                   (f"The hole is {n(gap)} mm wider, so that {name} goes in." if gap > 0.004 else f"The hole has the same size, so that {name} sits in it without play." if gap > -0.004 else
                    f"The hole is {n(-gap)} mm narrower, so that {name} sits tight.")]
            if t.get("lip_mm") and t.get("lip_opening_mm"):
                why.append(f"The last {n(t['lip_mm'])} mm of it {'is' if abs(t['lip_mm'] - 1) < 1e-6 else 'are'} only {n(t['lip_opening_mm'])} mm wide: an edge that stops the bearing from going through.")
            rows.append(self.row(pid, f"Hole for {'the motor' if f.is_motor(at) and len(f.motors) == 1 else f.the(at)}", f"{n(w)} mm", why, "fit"))
        free: dict[tuple, int] = {}
        bite: dict[tuple, int] = {}
        for j in f.bolts:
            if j.get("clearance_hole_mm"):
                for t in j.get("stack") or []:
                    if t["part"] == pid:
                        free[(j["size"], j["clearance_hole_mm"])] = free.get((j["size"], j["clearance_hole_mm"]), 0) + 1
            if j.get("into") == pid and j.get("tap_drill_mm"):
                bite[(j["size"], j["tap_drill_mm"], bool(j.get("press_on")))] = bite.get((j["size"], j["tap_drill_mm"], bool(j.get("press_on"))), 0) + 1
        for (size, w), k in free.items():
            d = float(size[1:])
            rows.append(self.row(pid, f"Hole{'' if k == 1 else 's'} for {size} screws" if k > 1 else f"Hole for an {size} screw", f"{k} × {n(w)} mm" if k > 1 else f"{n(w)} mm",
                                 [f"An {size} screw is {n(d)} mm thick. The hole is {n(w - d)} mm wider, so that the screw goes through without catching."], "fit"))
        for (size, w, press), k in bite.items():
            d = float(size[1:])
            rows.append(self.row(pid, f"{'Set screw h' if press else 'Screw h'}ole{'' if k == 1 else 's'} with thread ({size})", f"{k} × {n(w)} mm" if k > 1 else f"{n(w)} mm",
                                 [f"An {size} screw is {n(d)} mm thick. The hole is drilled {n(d - w)} mm narrower, so that there is material for the thread the screw turns into."], "fit"))
        return rows

    def bought(self, pid: str) -> tuple[list[dict], str]:
        item, v = LIBRARY[self.f.specs[pid]["hardware"]], self.f.values[pid]
        row = self.hits.get((pid, ""))
        intro = (f"You asked for it: “{row['quote']}”. " if row and row["status"] == asked_.MATCH else "") + "You buy this part, so the other parts are made to fit it."
        options = {o.name: o for o in item.options}
        rows = []
        for key, label in HARD.get(item.category, []):
            x = v.get(key)
            if not isinstance(x, (int, float)) or not x:
                continue
            if key in options:
                kind, why = "design", ["This differs from model to model. Check it on the one you buy."]
                if (hit := self.hits.get((pid, key))) and hit["status"] == asked_.MATCH:
                    kind, why = "asked", [f"You asked for it: “{hit['quote']}”."]
            else:
                kind, why = "bought", ["Fixed: this is how the part is sold."]
            rows.append(self.row(pid, label, f"{n(x)} mm", why, kind, key))
        return rows, intro

    def screw(self, pid: str) -> tuple[list[dict], str]:
        f = self.f
        j = next((j for j in f.bolts if j["screw_id"] == pid), None)
        if j is None:
            return [], ""
        d = float(j["size"][1:])
        if j.get("press_on"):
            into = f.the(j["into"]) if j.get("into") in f.specs else "its hole"
            on = f.the(j["press_on"]) if j["press_on"] in f.specs else "the shaft"
            return [self.row(pid, "Length", f"{n(j['length_mm'])} mm", [f"Long enough to go through the side of {into} and press on {'the shaft of ' + on if f.is_motor(j['press_on']) else on}."], "fit")], \
                f"A set screw, {j['size']}: it holds {into} on the shaft."
        stack = [t["part"] for t in j.get("stack") or [] if t["part"] in f.specs]
        into = j.get("into") or j["at"].split(".")[0]
        if not stack or into not in f.specs:
            return [], ""
        a, b, long = float(j["clamp_mm"]), float(j["engagement_mm"]), float(j["length_mm"])
        exact = abs(a + b - long) < NEAR
        why = [f"It goes {n(a)} mm through {f.them(stack)} and {n(b)} mm into {f.the(into)}."] if exact else \
            [f"It has to go through {n(a)} mm of {f.them(stack)} and still reach {n(b)} mm into {f.the(into)}."]
        if least := j.get("minimum_d"):
            why.append(f"FORGE asks for at least {n(least * d)} mm of thread for this screw, so that it can't pull out; here it has {'only ' if not j.get('meets_minimum') else ''}{n(b)} mm.")
        return [self.row(pid, "Length", f"{n(long)} mm", why, "fit")], f"An {j['size']} screw is {n(d)} mm thick. This one holds {f.them(stack)} to {f.the(into)}."


# ------------------------------------------------------------------------------------------ the answer
def explain(build: dict, request: str | None = None) -> dict:
    """`build`: the finished answer of a build (view.view); `request`: what the machine was asked to be, when it was."""
    f = Facts(build)
    s = Steps(f)
    steps = s.run() if len(f.specs) > 1 else []      # a single part is no machine: its sizes are all there is to say
    return {"steps": steps, "hand": s.hand, "sizes": Sizes(f, request).all()}
