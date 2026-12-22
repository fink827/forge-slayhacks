"""Everyday objects for the offline rule-based parser: a phone stand, hooks, a knob, a drawer handle, a hose
adapter, a funnel, a coaster, a pen holder, a furniture foot, a leg cap and a door stop.

Each is a recipe: fixed rules that turn a few sizes into the features of FORGE's Custom Part (lofts, sweeps,
revolves and holes that the CAD kernel already builds, measures and exports). No part type is added and nothing
here is AI: the words are matched by regular expressions and the shapes come from the formulas below.

A recipe is tried only where the parser would otherwise ask "What does your part need to do?" (`create`), and
a size change is read here only for a part that one of these recipes made (`edit`). The sizes of a made part
are read back from its features (`recipe_of`), so nothing is stored beside the design.

Defaults are FORGE's own choices unless a line says where a number comes from. They are stated in the reply."""
from __future__ import annotations

import dataclasses
import functools
import json
import math
import random
import re
from dataclasses import dataclass
from typing import Any, Callable

from .fits import FDM_TOLERANCE_MM
from .materials import MATERIALS
from . import phrasing
from .parsing import METRIC_TAP, inches_to_mm

G = 9.81
SNUG = 0.2   # mm on the diameter between a printed hole and what goes in it: "snug" in fits.printing_note
FREE = 0.4   # the same, "free"
BY_RULES = "Read by FORGE's everyday-object rules (fixed recipes, not AI)."


# ----------------------------------------------------------------------------- features
def _r(v: float) -> float:
    return round(float(v), 4) + 0.0


def _rect(z: float, x0: float, x1: float, y0: float, y1: float, r: float = 0.0) -> dict:
    return {"z": _r(z), "shape": "rect", "length": _r(x1 - x0), "width": _r(y1 - y0), "corner_radius": _r(r),
            "x": _r((x0 + x1) / 2), "y": _r((y0 + y1) / 2)}


def _prism(sections: list[dict], mode: str = "add") -> dict:
    return {"op": "loft", "sections": sections, "ruled": True, "mode": mode}


def _box(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float, r: float = 0.0, mode: str = "add") -> dict:
    return _prism([_rect(z0, x0, x1, y0, y1, r), _rect(z1, x0, x1, y0, y1, r)], mode)


def _strap(path: list[tuple[float, float, float]], width: float, thickness: float, bend: float) -> dict:
    """A flat strap bent in the X–Z plane: `width` across (Y), `thickness` in the plane of the bends."""
    return {"op": "sweep", "path": [[_r(a) for a in p] for p in path], "path_type": "polyline", "bend_radius": _r(bend),
            "profile": "rect", "width": _r(width), "height": _r(thickness), "mode": "add"}


def _drill(p0: tuple[float, float, float], p1: tuple[float, float, float], d: float) -> dict:
    """A round hole along any straight line (the Custom Part's own hole only drills down from the top)."""
    return {"op": "sweep", "path": [[_r(a) for a in p0], [_r(a) for a in p1]], "path_type": "polyline", "bend_radius": 0.0,
            "profile": "circle", "diameter": _r(d), "mode": "cut"}


def _groove(p0: tuple[float, float, float], p1: tuple[float, float, float], width: float, height: float) -> dict:
    return {"op": "sweep", "path": [[_r(a) for a in p0], [_r(a) for a in p1]], "path_type": "polyline", "bend_radius": 0.0,
            "profile": "rect", "width": _r(width), "height": _r(height), "mode": "cut"}


def _turn(profile: list[tuple[float, float]], mode: str = "add", cx: float = 0.0) -> dict:
    return {"op": "revolve", "profile": [[_r(a), _r(b)] for a, b in profile], "mode": mode, "angle": 360, "cx": _r(cx), "cy": 0.0}


def _hole(x: float, y: float, d: float, depth: float = 0.0) -> dict:
    return {"op": "hole", "x": _r(x), "y": _r(y), "diameter": _r(d), "depth": _r(depth)}


STRAIGHT = 3.0   # mm of straight strap kept between two bends and after the last one


def _bend(width: float, thickness: float) -> float:
    """The centre-line radius of a strap's bends: the sweep needs more than half the section's diagonal."""
    return float(math.ceil(math.hypot(width, thickness) / 2 + 1))


# ----------------------------------------------------------------------------- recipes
@dataclass(frozen=True)
class Size:
    name: str
    label: str
    default: float
    lo: float
    hi: float
    words: tuple[str, ...] = ()        # "70 mm wide", "width 70 mm"
    more: tuple[str, ...] = ()         # "wider"
    less: tuple[str, ...] = ()         # "narrower"
    patterns: tuple[str, ...] = ()     # the recipe's own phrases, with {N} where the number is
    unit: str = "mm"
    why: str = ""                      # why this default, said when the request did not give the size
    upper: Callable[[dict], float] | None = None  # hi describes the default part, upper({}) the absolute limit

    def maximum(self, p: dict) -> float:
        return self.upper(p) if self.upper else self.hi


@dataclass(frozen=True)
class Recipe:
    id: str
    name: str
    subject: str                                   # what a request calls it
    sizes: tuple[Size, ...]
    build: Callable[[dict], list[dict]]
    read: Callable[[list[dict]], dict]
    own: str = ""                                  # words a request for it may use besides its sizes
    limits: Callable[[dict], list[str]] = lambda p: []
    fit: Callable[[dict, set, dict], list[str]] = lambda p, stated, hints: []   # unstated sizes that follow stated ones; notes
    notes: Callable[..., list[str]] = lambda p, material, hints=None: []    # (sizes, material, what the request said besides sizes)
    variants: tuple[tuple[str, dict, str], ...] = ()   # (pattern, other defaults, note)
    material: Callable[[str], tuple[str, str] | None] = lambda t: None
    example: str = ""
    printing: str = ""
    loads: bool = False                            # a stated load means something to it (fit and notes read hints["load_n"])

    def size(self, name: str) -> Size:
        return next(s for s in self.sizes if s.name == name)

    def defaults(self) -> dict[str, float]:
        return {s.name: s.default for s in self.sizes}


WIDTH = dict(words=("wide", "width"), more=("wider",), less=("narrower",))
HEIGHT = dict(words=("tall", "high", "height"), more=("taller", "higher"), less=("shorter", "lower"))
LENGTH = dict(words=("long", "length"), more=("longer",), less=("shorter",))
THICK = dict(words=("thick", "thickness"), more=("thicker",), less=("thinner",))
DIAMETER = dict(words=("diameter", "dia", "across", "wide", "width"), more=("bigger", "larger", "wider"), less=("smaller", "narrower"))
WALL = dict(words=("wall", "walls", "wall thickness", "thick walls", "thick wall", "thick", "thickness"),
            more=("thicker", "thicker walls", "thicker wall"), less=("thinner", "thinner walls", "thinner wall"))


# ---- phone stand
PHONE = {"tall": 160.0, "thick": 12.0, "mass_g": 230.0}    # the phone the statics are worked for (FORGE's choice)
TABLET = {"tall": 250.0, "thick": 12.0, "mass_g": 500.0}
NOTCH = 16.0   # mm, the gap in the lip
DEVICE_MAX_N = 2 * 9.81   # a weight up to 2 kg stated with a stand is the device's; more is a load nothing here estimates
BEHIND = 57.0  # mm of base behind the top of the back, unless the request gives the base's depth


def _stand_frame(p: dict) -> dict:
    a = math.radians(p["angle"])
    t = p["thickness"]
    xb = t + p["slot"]                               # foot of the back's front face
    lx = t / math.sin(a)                             # the back's length along X
    run = (p["height"] - t) / math.tan(a)            # how far the back leans over its own foot
    return {"a": a, "xb": xb, "lx": lx, "run": run, "top": xb + lx + run, "r": min(6.0, p["width"] / 4),
            "rib_h": t + 0.7 * (p["height"] - t), "rib_w": max(4.0, t), "rib_end": p["depth"] - 8.0}


def _stand_build(p: dict) -> list[dict]:
    f, t, w = _stand_frame(p), p["thickness"], p["width"]
    hr = f["rib_h"]
    back = f["xb"] + f["lx"]                         # foot of the back's rear face
    lean = (hr - t) / math.tan(f["a"])
    return [
        _box(0, p["depth"], -w / 2, w / 2, 0, t, f["r"]),
        _box(0, t, -w / 2 + f["r"], w / 2 - f["r"], t, t + p["lip"]),
        _prism([_rect(t, f["xb"], back, -w / 2, w / 2), _rect(p["height"], f["xb"] + f["run"], back + f["run"], -w / 2, w / 2)]),
        _prism([_rect(t, back - 0.2, f["rib_end"], -f["rib_w"] / 2, f["rib_w"] / 2),
                _rect(hr, back - 0.2 + lean, back + lean + 3.0, -f["rib_w"] / 2, f["rib_w"] / 2)]),
        _box(-1, t + 1, -NOTCH / 2, NOTCH / 2, t, t + p["lip"] + 1, mode="cut"),   # a gap in the lip for a charging cable
    ]


def _stand_read(f: list[dict]) -> dict:
    base, lip, back = (x["sections"] for x in f[:3])
    t = base[1]["z"]
    run = back[1]["x"] - back[0]["x"]
    return {"width": base[0]["width"], "depth": base[0]["length"], "height": back[1]["z"], "thickness": t,
            "angle": math.degrees(math.atan2(back[1]["z"] - t, run)), "slot": back[0]["x"] - back[0]["length"] / 2 - t,
            "lip": lip[1]["z"] - t}


def stand_statics(p: dict, material: str, device: dict) -> dict:
    """Where the weight of the stand and a device leaning on it acts, and the push that tips it backwards.

    Closed form: the stand is four prisms (rounded corners and the 0.2 mm the rib is sunk into the back are
    ignored; tests/test_everyday.py compares mass and centre with the CAD kernel's). The device is a uniform
    slab standing in the corner between base and back. The push is a tap square on the screen at its top edge;
    it tips the stand about the rear edge of the base when its moment exceeds the weight's."""
    f, t, w = _stand_frame(p), p["thickness"], p["width"]
    a, rho = f["a"], MATERIALS[material]["density"] / 1000.0   # g/mm³
    back = f["xb"] + f["lx"]
    parts = [(p["depth"] * w * t, p["depth"] / 2, t / 2),
             (t * (w - 2 * f["r"] - NOTCH) * p["lip"], t / 2, t + p["lip"] / 2),
             (f["lx"] * w * (p["height"] - t), f["xb"] + f["lx"] / 2 + f["run"] / 2, (p["height"] + t) / 2)]
    h = f["rib_h"] - t
    la, lb = f["rib_end"] - back, 3.0
    ca, cb = (back + f["rib_end"]) / 2, back + h / math.tan(a) + 1.5
    dl, dc = lb - la, cb - ca
    parts.append((f["rib_w"] * h * (la + lb) / 2, (la * ca + (la * dc + dl * ca) / 2 + dl * dc / 3) / ((la + lb) / 2),
                  t + h * (la / 2 + dl / 3) / ((la + lb) / 2)))
    vol = sum(v for v, _, _ in parts)
    mass = vol * rho
    sx = sum(v * x for v, x, _ in parts) / vol
    sz = sum(v * z for v, _, z in parts) / vol
    u, n = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    dx = f["xb"] + device["tall"] / 2 * u[0] + device["thick"] / 2 * n[0]
    top = (f["xb"] + device["tall"] * u[0] + device["thick"] * n[0], t + device["tall"] * u[1] + device["thick"] * n[1])
    total = mass + device["mass_g"]
    cx = (mass * sx + device["mass_g"] * dx) / total
    weight = total / 1000 * G
    arm = top[1] * math.sin(a) + (top[0] - p["depth"]) * math.cos(a)   # of a push square on the screen, about the rear edge
    return {"mass_g": mass, "cg": (sx, sz), "device_x": dx, "cx": cx, "margin_rear": p["depth"] - cx, "margin_front": cx,
            "tip_n": weight * (p["depth"] - cx) / arm if arm > 0 else float("inf"), "top": top}


def _stand_limits(p: dict) -> list[str]:
    f, e = _stand_frame(p), []
    if f["top"] > p["depth"] - 8:
        e.append(f"The back, {p['height']:g} mm tall at {p['angle']:g}°, leans {f['top']:.0f} mm from the front: the base must be at least "
                 f"{math.ceil(f['top'] + 8)} mm deep to stand under it (it is {p['depth']:g} mm).")
    if p["lip"] + p["thickness"] > p["height"] / 2:
        e.append("The lip must be lower than half the stand's height.")
    if not e:
        d, _ = _device(p, None)
        if stand_statics(p, "pla", d)["margin_rear"] < 10:
            e.append("With a device on it the weight would act less than 10 mm inside the rear edge: make the base deeper.")
    return e


def _stand_fit(p: dict, stated: set, hints: dict) -> list[str]:
    if hints.get("diag"):   # sized for that screen: the phone's or the tablet's sizes, in proportion to how tall the device is
        dev, what = _device(p, hints)
        ref = {**PHONE_STAND.defaults(), **(PHONE_STAND.variants[0][1] if what == "tablet" else {})}
        k = dev["tall"] / (TABLET if what == "tablet" else PHONE)["tall"]
        for name in ("width", "height", "thickness", "lip"):
            if name not in stated:
                size = PHONE_STAND.size(name)
                p[name] = float(min(max(round(ref[name] * (k if name in ("width", "height") else 1.0)), size.lo), size.hi))
    if "depth" in stated:
        return []
    was, p["depth"] = p["depth"], float(min(max(math.ceil(_stand_frame(p)["top"] + BEHIND), 60), 300))
    return [f"Base made {p['depth']:g} mm deep: it reaches {math.floor(p['depth'] - _stand_frame(p)['top']):g} mm behind the top of the back."] if p["depth"] != was else []


def _device(p: dict, hints: dict | None) -> tuple[dict, str]:
    """The device the statics are worked for: FORGE's phone or tablet, or the one the request describes by its screen
    diagonal (taken as 16:10 for a tablet and 20:9 for a phone, standing upright) or by its weight."""
    hints = hints or {}
    d = hints.get("diag")
    tablet = d >= 178 if d else p["width"] >= 100
    dev = dict(TABLET if tablet else PHONE)
    if d:
        dev["tall"] = float(round((0.85 if tablet else 0.9) * d))
        dev["mass_g"] = float(round(dev["mass_g"] * (d / (254 if tablet else 165)) ** 2, -1))
    if hints.get("load_n") and hints["load_n"] <= DEVICE_MAX_N:
        dev["mass_g"] = float(round(hints["load_n"] / G * 1000))
    if hints.get("device"):
        dev["thick"] = float(hints["device"])   # the thickness the request gave: the statics are worked for that slab
    else:
        dev["thick"] = min(dev["thick"], p["slot"] - _SLOT_ROOM)
    return dev, "tablet" if tablet else "phone"


def _stand_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    d, what = _device(p, hints)
    s = stand_statics(p, material, d)
    said = []
    if (hints or {}).get("diag"):
        said.append(f"Read {hints['diag'] / 25.4:.3g} inches as the screen's diagonal: a {what} about {d['tall']:g} mm tall is assumed, standing upright.")
    return said + [f"Slot {p['slot']:g} mm: a {what} up to {p['slot'] - _SLOT_ROOM:g} mm thick with its case.",
                   f"Tipping, by statics for a device {d['thick']:g} mm thick (calculated for a solid print, not tested): "
                   f"with a {d['tall']:g} mm, {d['mass_g']:g} g {what} on it the weight acts "
                   f"{s['margin_rear']:.0f} mm inside the rear edge; " + (f"a push over {s['tip_n']:.1f} N on the top of the screen tips it back, unless it slides first (friction is not calculated)."
                   if math.isfinite(s["tip_n"]) else "a push square on the top of the screen cannot tip it back: its line passes over the "
                   "base, inside the rear edge, so it presses the stand down.")]


PHONE_STAND = Recipe(
    "phone_stand", "Phone stand",
    r"\b(?:(?:phone|smartphone|iphone|mobile|cell\s?phone|tablet|ipad|kindle|e-?reader)\s+(?:stand|holder|dock|rest|easel)|"
    r"(?:stand|holder|dock|rest|easel)\s+(?:for|to\s+hold)\s+(?:my\s+|an?\s+|the\s+)?(?:[\w.#\"-]+\s+){0,3}?(?:phone|smartphone|iphone|mobile|cell\s?phone|tablet|ipad|kindle|e-?reader))\b",
    (Size("width", "width", 70, 40, 250, **WIDTH),
     Size("depth", "base depth", 120, 60, 300, ("deep", "depth", "long", "length"), ("deeper", "longer"), ("shallower", "shorter")),
     Size("height", "height", 90, 50, 250, **HEIGHT),
     Size("thickness", "thickness", 4, 2.4, 12, **THICK),
     Size("angle", "back angle", 65, 45, 80, ("angle",), ("steeper", "more upright"), ("flatter", "more reclined"),
          (r"{N}\s*(?:°|deg(?:rees?)?\b)",), unit="°", why="measured from the table"),
     Size("slot", "slot", 14, 6, 40, ("slot", "wide slot", "slot width"),
          ),
     Size("lip", "lip", 10, 4, 30, ("lip", "lip height", "high lip"))),
    _stand_build, _stand_read,
    own="phone phones smartphone iphone mobile cell cellphone tablet ipad kindle reader e-reader ereader stand holder dock rest easel desk table "
        "bedside nightstand kitchen charging charge charger cable screen display inch video videos watch watching recipes portrait landscape slot lip back base angle upright",
    limits=_stand_limits, fit=_stand_fit, notes=_stand_notes, loads=True,
    variants=((r"\b(?:tablet|ipad|kindle|e-?reader)\b", {"width": 120, "depth": 143, "height": 135, "thickness": 5, "lip": 14},
               "Sized for a tablet."),),
    example="a stand for my phone", printing="Print it standing, as drawn, no supports.")
# a stated device thickness is the slot less its 2 mm of room
_SLOT_ROOM = 2.0


# ---- hooks (bent straps)
def _desk_frame(p: dict) -> dict:
    r = _bend(p["width"], p["thickness"])
    return {"r": r, "x1": -(r + 9.0), "x2": -(p["plate"] - 9.0)}


def _desk_build(p: dict) -> list[dict]:
    f = _desk_frame(p)
    path = [(-p["plate"], 0, 0), (0, 0, 0), (0, 0, -p["drop"]), (p["reach"], 0, -p["drop"]), (p["reach"], 0, -p["drop"] + p["tip"])]
    return [_strap(path, p["width"], p["thickness"], f["r"]), _hole(f["x1"], 0, p["hole"]), _hole(f["x2"], 0, p["hole"])]


def _desk_read(f: list[dict]) -> dict:
    s, path = f[0], f[0]["path"]
    return {"width": s["width"], "thickness": s["height"], "drop": -path[2][2], "reach": path[3][0], "tip": path[4][2] - path[3][2],
            "plate": -path[0][0], "hole": f[1]["diameter"]}


def _strap_limits(p: dict, straight: dict[str, str], ends: dict[str, str]) -> list[str]:
    r, e = _bend(p["width"], p["thickness"]), []
    for name, label in straight.items():
        if p[name] < 2 * r + STRAIGHT:
            e.append(f"The {label} must be at least {2 * r + STRAIGHT:g} mm for a strap {p['width']:g} mm wide and {p['thickness']:g} mm thick: "
                     f"its two bends (radius {r:g} mm) need that much (it is {p[name]:g} mm).")
    for name, label in ends.items():
        if p[name] < r + STRAIGHT:
            e.append(f"The {label} must be at least {r + STRAIGHT:g} mm: the bend below it has a radius of {r:g} mm (it is {p[name]:g} mm).")
    if p["hole"] > p["width"] - 8:
        e.append(f"A {p['hole']:g} mm hole leaves under 4 mm beside it in a strap {p['width']:g} mm wide.")
    return e


def _grow(p: dict, stated: set, need: dict[str, float], labels: dict[str, str]) -> list[str]:
    """Sizes the request did not give are made as long as the others need, and the reply says so."""
    notes = []
    for name, least in need.items():
        if name not in stated and p[name] < least:
            p[name] = float(math.ceil(least))
            notes.append(f"{labels[name].capitalize()} made {p[name]:g} mm: a strap {p['width']:g} mm wide and {p['thickness']:g} mm thick "
                         f"bends on a {_bend(p['width'], p['thickness']):g} mm radius and needs that much.")
    return notes


def _desk_fit(p: dict, stated: set, hints: dict) -> list[str]:
    def follow() -> list[str]:
        r = _bend(p["width"], p["thickness"])
        notes = _grow(p, stated, {"reach": 2 * r + STRAIGHT, "tip": r + STRAIGHT, "plate": r + 18 + p["hole"] + 8},
                      {"reach": "reach", "tip": "tip", "plate": "plate"})
        return notes + _grow(p, stated, {"drop": max(2 * r + STRAIGHT, p["tip"] + p["thickness"] + 15)}, {"drop": "drop"})
    start = dict(p)
    sized = _strap_for_load("desk_hook", p, stated, hints, desk_section, follow)
    p.update({k: start[k] for k in ("reach", "tip", "plate", "drop")})   # said once, for the strap as it ends up
    return sized + follow()


def _desk_limits(p: dict) -> list[str]:
    e = _strap_limits(p, {"drop": "drop", "reach": "reach"}, {"tip": "tip"})
    r = _desk_frame(p)["r"]
    if p["plate"] < r + 18 + p["hole"] + 8:
        e.append(f"The plate must be at least {r + 18 + p['hole'] + 8:g} mm long for its two screws beside the bend (it is {p['plate']:g} mm).")
    if p["tip"] > p["drop"] - p["thickness"] - 15:
        e.append("The tip must end at least 15 mm below the desk, or nothing can be hung over it: make the drop longer or the tip shorter.")
    return e


def hook_stress(p: dict, arm: float, hole: float = 0.0, k: float = 1.0) -> float:
    """Nominal bending stress in MPa where the strap is held, for 1 kg hung `arm` mm from there: σ = 6·F·a / (w·t²).
    Where that section is drilled for a screw (`hole`, its diameter) only the width beside the hole carries it:
    σ = 6·F·a / ((w − d)·t²). The stress concentration at the hole's edge is not in it. In a bend the inside of
    the strap carries `k` times the straight strap's stress (`bend_factor`)."""
    return k * 6 * G * arm / ((p["width"] - hole) * p["thickness"] ** 2)


def bend_factor(p: dict) -> float:
    """How much more the inside of a bend is stressed than a straight strap under the same moment (curved-beam theory,
    Winkler–Bach, rectangular section): 1.13 for the default 5 mm strap on its 14 mm radius, 1.6 for a 12 mm strap on 11 mm."""
    r, t = _bend(p["width"], p["thickness"]), p["thickness"]
    ri = r - t / 2
    rn = t / math.log((r + t / 2) / ri)          # the radius of the neutral axis
    return (rn - ri) * t / (6 * (r - rn) * ri)


def _hook_x(p: dict, hints: dict | None) -> float:
    return p["reach"] if (hints or {}).get("at_tip") else p["reach"] / 2


def wall_section(p: dict, hints: dict | None = None) -> dict:
    """Where the wall hook is judged: the bend below its back, which carries the load's whole moment about the back."""
    return {"arm": _hook_x(p, hints), "hole": 0.0, "k": bend_factor(p), "where": "where it leaves the wall"}


def desk_section(p: dict, hints: dict | None = None) -> dict:
    """Where the desk hook is judged: beside its first screw's hole, or in the bend under the plate where that is worse."""
    ways = ({"arm": desk_arm(p, hints), "hole": p["hole"], "k": 1.0, "where": "at the first screw"},
            {"arm": _hook_x(p, hints) + _desk_frame(p)["r"], "hole": 0.0, "k": bend_factor(p), "where": "in the bend under the plate"})
    return max(ways, key=lambda s: _sigma(p, s))


def _sigma(p: dict, s: dict) -> float:
    return hook_stress(p, s["arm"], s["hole"], s["k"])


def _formula(s: dict) -> str:
    return (f"σ = 6·F·a / ((w − d)·t²), a = {s['arm']:.0f} mm" if s["hole"] else
            f"σ = k·6·F·a / (w·t²), a = {s['arm']:.0f} mm, k = {s['k']:.2f} for the inside of the bend")


def _position(hints: dict | None) -> str:
    return "hung at the tip" if (hints or {}).get("at_tip") else "hung at the middle of the reach"


SF_LEAST = 2.0  # below this in the beam estimate a hook is not built for the stated load (FORGE's choice)
SF_AIM = 4.0   # the safety factor FORGE aims for in the beam estimate when a request states a load (FORGE's choice)


def _hook_bending(p: dict, sec: dict, material: str, hints: dict | None = None, *, adhesive=False) -> str:
    m, where = MATERIALS[material], sec["where"]
    load = (hints or {}).get("load_n")
    tip = (hints or {}).get("at_tip")
    if not load:
        return (f"Beam estimate: {_sigma(p, sec):.1f} MPa of bending {where} per kilogram {_position(hints)} ({_formula(sec)}); "
                f"{m['name']} is listed at {m['tensile_mpa']:g} MPa and printed layers are weaker."
                + ("" if tip or adhesive else " Ask “will it hold 2 kg?” for a finite-element check."))
    kg, sigma = float(f"{load / G:.3g}"), _sigma(p, sec) * load / G
    sf = m["tensile_mpa"] / sigma
    return (f"For {kg:g} kg {_position(hints)} the beam estimate ({_formula(sec)}) gives {sigma:.0f} MPa {where}: a safety factor of {sf:.1f} "
            f"on {m['name']}'s listed {m['tensile_mpa']:g} MPa" + ("" if sf >= SF_AIM else f", under the {SF_AIM:g} FORGE aims for") + ". "
            + ("Printed layers can be weaker." if adhesive else
               "An estimate, not a promise: printed layers are weaker, and the screws and the wall are not checked.")
            + ("" if tip or adhesive else f" Ask “will it hold {kg:g} kg?” for the finite-element check."))


def _strap_for_load(recipe_id: str, p: dict, stated: set, hints: dict, section: Callable[[dict, dict], dict], follow: Callable[[], Any]) -> list[str]:
    """A stated load sizes the strap: thicker, then wider, where the request did not give those, until the beam estimate
    reaches SF_AIM or the recipe's largest strap. `follow` lets the lengths that depend on the bend radius follow."""
    load = hints.get("load_n")
    if not load:
        return []
    strength, was = MATERIALS[hints.get("material", "pla")]["tensile_mpa"], (p["thickness"], p["width"])
    for name, step in (("thickness", 0.5), ("width", 1.0)):
        while name not in stated and p[name] + step <= RECIPES[recipe_id].size(name).hi and strength / (_sigma(p, section(p, hints)) * load / G) < SF_AIM:
            p[name] += step
            follow()
    now = [f"{p[k]:g} mm {word}" for k, word, old in (("thickness", "thick", was[0]), ("width", "wide", was[1])) if p[k] != old]
    return [f"Strap made {' and '.join(now)} for the {load / G:.3g} kg (FORGE aims for a safety factor of {SF_AIM:g} in its beam estimate)."] if now else []


def _hook_overload(p: dict, sec: dict, hints: dict) -> list[str]:
    load = hints.get("load_n")
    if not load:
        return []
    m = MATERIALS[hints.get("material", "pla")]
    sigma, hole = _sigma(p, sec) * load / G, sec["hole"]
    return [f"By the beam estimate {load / G:.3g} kg {_position(hints)} bends this strap ({p['width']:g} × {p['thickness']:g} mm"
            + (f", {p['width'] - hole:g} mm of it beside the screw hole" if hole else "") + f") to {sigma:.0f} MPa, a safety factor of "
            f"{m['tensile_mpa'] / sigma:.1f} on {m['name']}'s listed {m['tensile_mpa']:g} MPa. FORGE does not build a hook for a load with less than "
            f"{SF_LEAST:g}: say a smaller load, a thicker or wider strap, a shorter reach or a stronger material."
            ] if m["tensile_mpa"] / sigma < SF_LEAST else []


def _for_4mm(hole: float, screws: str = "4 mm screws") -> str:
    """The screw a hole is for, said only of a hole that clears it: ISO 273 gives 4.3 to 4.8 mm for a 4 mm screw."""
    return f" for {screws}" if 4.3 <= hole <= 4.8 else ""


def desk_arm(p: dict, hints: dict | None = None) -> float:
    """From the load to the first screw, where the plate is held."""
    return _hook_x(p, hints) - _desk_frame(p)["x1"]


def _desk_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    return [f"Two {p['hole']:g} mm holes{_for_4mm(p['hole'], '4 mm wood screws')} up into the desk top; the hook is {p['reach'] - p['thickness']:g} mm wide inside "
            f"and hangs {p['drop']:g} mm below the desk.",
            _hook_bending(p, desk_section(p, hints), material, hints)]


DESK_HOOK = Recipe(
    "desk_hook", "Under-desk hook",
    r"\b(?:(?:headphones?|headset|earphones?|bag|backpack|rucksack|purse|handbag|under[\s-]?desk|desk|table|under[\s-]?table|under[\s-]?shelf)\s+(?:hook|hanger|holder)|"
    r"(?:hook|hanger)\b[^.;]*\b(?:under|on|to|from|beneath|below|at|for)\s+(?:my\s+|the\s+|an?\s+)?(?:desk|table|workbench|bench|shelf|counter)|"
    r"(?:hook|hanger)\s+(?:for|to\s+hang|to\s+hold)\s+(?:my\s+|the\s+|an?\s+)?(?:headphones?|headset|earphones?|bag|backpack|rucksack|purse|handbag))\b",
    (Size("width", "width", 25, 14, 60, **WIDTH),
     Size("thickness", "thickness", 5, 3, 12, **THICK),
     Size("drop", "drop", 45, 20, 200, ("drop", "below the desk"), ("lower", "deeper"), ()),
     Size("reach", "reach", 45, 20, 200, ("reach", "opening", "deep", "depth", "long", "length"), ("longer", "deeper"), ("shorter", "shallower"),
          why="a headband up to 40 mm wide lies in it"),
     Size("tip", "tip", 18, 12, 80, ("tip", "tip height")),
     Size("plate", "plate", 60, 30, 200, ("plate", "plate length", "tab")),
     Size("hole", "screw holes", 4.5, 2.5, 8, ("holes", "hole", "screw holes", "screw hole"), (), (),
          (r"{M}\s*(?:wood\s+|pan[\s-]head\s+)?(?:screws?|screw\s+holes?|holes?)\b",), why="4 mm wood screws")),
    _desk_build, _desk_read,
    own="hook hooks hanger holder headphone headphones headset earphones bag backpack rucksack purse handbag desk table workbench bench shelf counter "
        "under underneath beneath below under-desk under-table under-shelf hang hanging hung screw screws screwed plate strap tip end drop reach edge side",
    limits=_desk_limits, fit=_desk_fit, notes=_desk_notes, loads=True,
    example="a hook to hang my headphones on my desk", printing="Print it on its side, no supports (the layers then run along the strap).")


def _wall_frame(p: dict) -> dict:
    top = p["height"] - 10.0
    return {"r": _bend(p["width"], p["thickness"]), "z1": top, "z2": top - 25.0}


def _wall_build(p: dict) -> list[dict]:
    f, t = _wall_frame(p), p["thickness"]
    path = [(0, 0, p["height"]), (0, 0, 0), (p["reach"], 0, 0), (p["reach"], 0, p["tip"])]
    return [_strap(path, p["width"], t, f["r"]),
            _drill((-t / 2 - 1, 0, f["z1"]), (t / 2 + 1, 0, f["z1"]), p["hole"]), _drill((-t / 2 - 1, 0, f["z2"]), (t / 2 + 1, 0, f["z2"]), p["hole"])]


def _wall_read(f: list[dict]) -> dict:
    s, path = f[0], f[0]["path"]
    return {"width": s["width"], "thickness": s["height"], "height": path[0][2], "reach": path[2][0], "tip": path[3][2], "hole": f[1]["diameter"]}


def _wall_limits(p: dict) -> list[str]:
    e = _strap_limits(p, {"reach": "reach"}, {"tip": "tip"})
    need = p["tip"] + p["thickness"] / 2 + 8 + p["hole"] / 2 + 25 + 10
    if p["height"] < need:
        e.append(f"The back must be at least {math.ceil(need)} mm tall: both screws sit above the tip, where a screwdriver reaches them "
                 f"(it is {p['height']:g} mm).")
    return e


def _wall_fit(p: dict, stated: set, hints: dict) -> list[str]:
    def follow() -> list[str]:
        r = _bend(p["width"], p["thickness"])
        notes = _grow(p, stated, {"reach": 2 * r + STRAIGHT, "tip": r + STRAIGHT}, {"reach": "reach", "tip": "tip"})
        need = math.ceil(p["tip"] + p["thickness"] / 2 + 8 + p["hole"] / 2 + 25 + 10)
        if "height" not in stated and p["height"] < need:
            p["height"] = float(need)
            notes.append(f"Back made {need} mm tall so that both screws sit above the tip.")
        return notes
    start = dict(p)
    sized = _strap_for_load("wall_hook", p, stated, hints, wall_section, follow)
    p.update({k: start[k] for k in ("reach", "tip", "height")})
    return sized + follow()


def _wall_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    return [f"Two {p['hole']:g} mm holes{_for_4mm(p['hole'])}, 25 mm apart, above the tip; the hook is {p['reach'] - p['thickness']:g} mm wide inside.",
            _hook_bending(p, wall_section(p, hints), material, hints)]


WALL_HOOK = Recipe(
    "wall_hook", "Wall hook",
    r"\b(?:(?:wall|coat|towel|key|keys|robe|hat|jacket|door|utility|garage|kitchen|bathroom|j)[\s-]+(?:hook|hanger|peg)|"
    r"(?:hook|peg)\s+(?:for|to\s+hang|to\s+hold)\s+(?:my\s+|the\s+|an?\s+)?(?:\w+\s+)?(?:coats?|towels?|keys?|robes?|hats?|jackets?|wall|door|tools?|brooms?|aprons?|umbrellas?)|"
    r"(?:hook|peg)\b[^.;]*\b(?:on|to|for)\s+(?:my\s+|the\s+|an?\s+)?(?:\w+\s+)?(?:wall|door)|hooks?)\b",
    (Size("width", "width", 25, 14, 60, **WIDTH),
     Size("thickness", "thickness", 5, 3, 12, **THICK),
     Size("height", "height", 85, 50, 300, **HEIGHT),
     Size("reach", "reach", 38, 20, 200, ("reach", "opening", "deep", "depth", "long", "length"), ("longer", "deeper"), ("shorter", "shallower")),
     Size("tip", "tip", 28, 8, 120, ("tip", "tip height")),
     Size("hole", "screw holes", 4.5, 2.5, 8, ("holes", "hole", "screw holes", "screw hole"), (), (),
          (r"{M}\s*(?:wood\s+|pan[\s-]head\s+)?(?:screws?|screw\s+holes?|holes?)\b",), why="4 mm screws")),
    _wall_build, _wall_read,
    own="hook hooks hanger peg wall coat coats towel towels key keys robe robes hat hats jacket jackets door utility garage kitchen bathroom j j-hook "
        "tool tools broom brooms apron aprons umbrella umbrellas hang hangs hanging hung load weight carry carries screw screws screwed strap tip end reach back mount mounted mounting two",
    limits=_wall_limits, fit=_wall_fit, notes=_wall_notes, loads=True,
    example="a wall hook for my coat", printing="Print it on its side, no supports (the layers then run along the strap).")


# ---- knob
SCALLOPS = 8


def _knob_frame(p: dict) -> dict:
    d = p["diameter"]
    bore = p["shaft"] + SNUG
    stem_d = min(max(p["shaft"] + 8.0, 14.0), d - 6.0)
    total = p["height"] + p["stem"]
    return {"bore": bore, "stem_d": stem_d, "total": total, "scallop_d": 0.26 * d, "scallop_r": 0.54 * d,
            "flat_at": p["shaft"] / 2 - p["flat"] + SNUG / 2}


def _knob_build(p: dict) -> list[dict]:
    f, d, h = _knob_frame(p), p["diameter"], p["height"]
    c = 1.5
    feats = [_turn([(0, 0), (d / 2 - c, 0), (d / 2, c), (d / 2, h - c), (d / 2 - c, h), (f["stem_d"] / 2, h), (f["stem_d"] / 2, f["total"]), (0, f["total"])]),
             _hole(0, 0, f["bore"], p["bore_depth"])]
    for k in range(SCALLOPS):
        a = math.radians(360 / SCALLOPS * (k + 0.5))
        feats.append(_hole(f["scallop_r"] * math.cos(a), f["scallop_r"] * math.sin(a), f["scallop_d"]))
    if p["flat"] > 0:   # the D: a round bore with its flat side filled in
        half = math.sqrt(max((f["bore"] / 2) ** 2 - f["flat_at"] ** 2, 0.0)) + 0.4
        feats.append(_box(-half, half, f["flat_at"], f["bore"] / 2 + 0.6, f["total"] - p["bore_depth"], f["total"]))
    else:               # a round shaft: a hole for a set screw through the stem
        z = f["total"] - min(p["stem"], p["bore_depth"]) / 2   # in the stem and in the part of it the shaft is in
        feats.append(_drill((0, 0, z), (0, f["stem_d"] / 2 + 1, z), METRIC_TAP["m3"]))
    feats.append(_groove((0, d * 0.22, 0), (0, d / 2 + 1, 0), 1.6, 1.6))   # the pointer, 0.8 mm deep, on the flat's side
    return feats


def _knob_read(f: list[dict]) -> dict:
    prof = f[0]["profile"]
    total, h = prof[-1][1], prof[4][1]
    shaft = f[1]["diameter"] - SNUG
    extra = f[2 + SCALLOPS]
    flat = shaft / 2 + SNUG / 2 - extra["sections"][0]["y"] + extra["sections"][0]["width"] / 2 if extra["op"] == "loft" else 0.0
    return {"diameter": 2 * prof[2][0], "height": h, "shaft": shaft, "flat": flat, "stem": total - h, "bore_depth": f[1]["depth"]}


def _knob_limits(p: dict) -> list[str]:
    f, e = _knob_frame(p), []
    if f["stem_d"] < p["shaft"] + 5:
        e.append(f"A {p['shaft']:g} mm shaft needs a knob at least {p['shaft'] + 11:g} mm across: its stem keeps 2.5 mm of wall around the shaft "
                 f"and stands 3 mm inside the grip (the knob is {p['diameter']:g} mm).")
    if p["bore_depth"] > f["total"] - 3:
        e.append(f"The shaft hole, {p['bore_depth']:g} mm deep, must stop 3 mm short of the knob's face: the knob is {f['total']:g} mm in all.")
    if p["flat"] >= p["shaft"] / 2:
        e.append(f"The flat on a {p['shaft']:g} mm shaft must be shallower than its radius, {p['shaft'] / 2:g} mm (it is {p['flat']:g} mm).")
    least = SNUG / 2 + FDM_TOLERANCE_MM
    if 0 < p["flat"] < least:
        e.append(f"A flat {p['flat']:g} mm deep is too shallow to turn the knob: with the {SNUG:g} mm fit and a printer's ±{FDM_TOLERANCE_MM:g} mm "
                 f"it needs {least:g} mm or more. Say “round shaft” for a set screw.")
    if p["flat"] == 0 and p["stem"] < 6:
        e.append("A round shaft needs a stem at least 6 mm long for its set screw.")
    if p["flat"] == 0 and p["bore_depth"] < 6:
        e.append(f"A round shaft needs a shaft hole at least 6 mm deep: the set screw must meet the shaft inside it (it is {p['bore_depth']:g} mm).")
    return e


def _knob_fit(p: dict, stated: set, hints: dict) -> list[str]:
    notes = []
    if "flat" not in stated and p["flat"] > 0:
        p["flat"] = round(p["shaft"] / 4, 3)
    if "diameter" not in stated and p["diameter"] < p["shaft"] + 26:
        p["diameter"] = float(math.ceil(p["shaft"] + 26))
        notes.append(f"Knob made {p['diameter']:g} mm across for the {p['shaft']:g} mm shaft.")
    if "bore_depth" not in stated:
        p["bore_depth"] = float(min(p["bore_depth"], p["height"] + p["stem"] - 4))
    return notes


def _knob_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    f = _knob_frame(p)
    fit = (f"Hole {f['bore']:g} mm, the shaft plus {SNUG:g} mm (FORGE's snug printed fit; a printer holds about ±{FDM_TOLERANCE_MM:g} mm), "
           f"{p['bore_depth']:g} mm deep")
    if p["flat"] > 0:
        return [f"Assumed a D-shaped shaft with a flat {p['flat']:g} mm deep ({p['shaft'] - p['flat']:g} mm across it): measure yours; say "
                "“flat 1 mm deep”, or “round shaft” for a set screw.", fit + "; the pointer line is on the flat's side."]
    return [f"Round shaft. {fit}, with a {METRIC_TAP['m3']:g} mm hole across the stem for an M3 set screw (tap it, or let the screw cut its thread)."]


def _knob_material(t: str) -> tuple[str, str] | None:
    if re.search(r"\b(?:stove|oven|cooker|hob|range|grill|bbq|barbecue|cooktop)\b", t):
        return "abs", (f"Made in ABS, not PLA: a cooker's knob gets warm (ABS about {MATERIALS['abs']['max_temp_c']:g} °C, PLA "
                       f"{MATERIALS['pla']['max_temp_c']:g} °C in FORGE's table). Not for a knob that touches a hot surface or a flame.")
    return None


KNOB = Recipe(
    "knob", "Knob",
    r"(?<!door )(?<!cabinet )(?<!drawer )(?<!cupboard )(?<!gear )\b(?:knobs?|dial)\b",
    (Size("diameter", "diameter", 40, 16, 120, **DIAMETER),
     Size("height", "grip height", 16, 8, 60, **HEIGHT),
     Size("shaft", "shaft", 6, 2, 25, ("shaft", "spindle", "shaft hole", "bore", "shaft diameter"), (), (),
          (r"{N}\s*(?:d[\s-]?(?:shaped\s+|type\s+)?|round\s+|diameter\s+)?(?:shafts?|spindles?|posts?)\b", r"(?:shafts?|spindles?|posts?)\s+(?:of\s+|is\s+|that\s+is\s+)?{N}"),
          why="a common size for appliance and potentiometer shafts; measure yours"),
     Size("flat", "flat depth", 1.5, 0, 12, ("flat", "flat depth", "deep flat"), (), (), (r"flat\s+(?:is\s+|of\s+)?{N}(?:\s*deep)?", r"{N}\s*(?:deep\s+)?flat\b")),
     Size("stem", "stem", 8, 4, 40, ("stem", "stem length", "long stem")),
     Size("bore_depth", "shaft hole depth", 14, 4, 60, ("deep", "depth", "hole depth", "deep hole"), ("deeper",), ("shallower",))),
    _knob_build, _knob_read,
    own="knob knobs dial replacement spare stove oven cooker hob range grill bbq barbecue cooktop appliance potentiometer pot volume amplifier amp radio "
        "guitar washing machine dryer heater fan timer control shaft spindle stem post d d-shaft d-shaped round flat pointer grip fluted push fits push-fit "
        "set screw broken lost old",
    limits=_knob_limits, fit=_knob_fit, notes=_knob_notes, material=_knob_material,
    example="a replacement knob for my stove, 6 mm shaft",
    printing="Print it face down, as drawn, no supports.")


# ---- drawer handle
def _handle_depth(p: dict) -> float:
    # Keep main's 40 mm drilling limit. The leg must also have 2 mm left below the bar.
    return min(40, p["height"] - p["thickness"] - 2) if p else 40


def _handle_build(p: dict) -> list[dict]:
    c, hc = p["spacing"] / 2, p["height"] - p["thickness"] / 2
    d, depth = p["hole"], p["hole_depth"]
    pilot = [(0, -1), (d / 2, -1), (d / 2, depth), (0, depth)]   # flat-bottomed: a drill point's apex left an open seam in the STL
    return [_strap([(-c, 0, 0), (-c, 0, hc), (c, 0, hc), (c, 0, 0)], p["width"], p["thickness"], _bend(p["width"], p["thickness"])),
            _turn(pilot, "cut", -c), _turn(pilot, "cut", c)]


def _handle_read(f: list[dict]) -> dict:
    s, hole = f[0], f[1]["profile"]
    return {"spacing": 2 * s["path"][3][0], "height": s["path"][1][2] + s["height"] / 2, "width": s["width"], "thickness": s["height"],
            "hole": 2 * hole[1][0], "hole_depth": hole[2][1]}


def _handle_limits(p: dict) -> list[str]:
    r, e = _bend(p["width"], p["thickness"]), []
    if p["spacing"] < 2 * r + STRAIGHT:
        e.append(f"The screws must be at least {2 * r + STRAIGHT:g} mm apart for a bar {p['width']:g} × {p['thickness']:g} mm: its two bends need that much.")
    if p["height"] - p["thickness"] / 2 < r + STRAIGHT:
        e.append(f"The handle must stand at least {r + STRAIGHT + p['thickness'] / 2:g} mm high for its bends (it is {p['height']:g} mm).")
    if p["height"] - p["thickness"] < 20:
        e.append(f"That leaves {p['height'] - p['thickness']:g} mm for fingers under the bar; FORGE keeps at least 20 mm.")
    if p["hole"] > min(p["width"], p["thickness"]) - 5:
        e.append(f"A {p['hole']:g} mm hole leaves under 2.5 mm of wall in a leg {p['width']:g} × {p['thickness']:g} mm.")
    if p["hole_depth"] > _handle_depth(p):
        e.append(f"The screw holes must end inside the legs. At this height and thickness they can be at most {_handle_depth(p):g} mm deep.")
    return e


def _handle_fit(p: dict, stated: set, hints: dict) -> list[str]:
    notes = []
    if "hole" in stated:
        for key in ("width", "thickness"):
            if key not in stated and p[key] < p["hole"] + 5:
                p[key] = p["hole"] + 5
                notes.append(f"Increased the {key} to leave 2.5 mm around the screw holes.")
    r = _bend(p["width"], p["thickness"])
    return notes + _grow(p, stated, {"spacing": 2 * r + STRAIGHT, "height": max(r + STRAIGHT + p["thickness"] / 2, p["thickness"] + 20)},
                 {"spacing": "screw spacing", "height": "height"})


def _handle_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    tap = next((k.upper() for k, v in METRIC_TAP.items() if abs(v - p["hole"]) < 0.05), "")
    return [f"Two screws {p['spacing']:g} mm apart come from behind the drawer front into {p['hole']:g} mm holes {p['hole_depth']:g} mm deep"
            + (f" ({tap} tap-drill size: the screws cut their thread)" if tap else " (not a tap-drill size FORGE lists: choose screws that bite in them)")
            + f". Measure your drawer's spacing. {p['height'] - p['thickness']:g} mm is left for fingers."]


DRAWER_HANDLE = Recipe(
    "drawer_handle", "Drawer handle",
    r"(?<!door )\b(?:(?:drawer|cabinet|cupboard|wardrobe|furniture|kitchen|dresser)\s+(?:handles?|pulls?)|handles?)\b",
    (Size("spacing", "screw spacing", 96, 30, 320, ("hole spacing", "spacing", "centres", "centers", "apart", "between the holes", "between holes",
                                                    "between the screws", "hole distance", "screw spacing", "hole centres", "hole centers"),
          ("longer",), ("shorter",), (r"{N}\s*(?:hole|screw)\s+(?:spacing|centres|centers|distance)", r"holes?\s+{N}\s+apart", r"screws?\s+{N}\s+apart"),
          why="a spacing many drawer pulls are sold with; measure yours"),
     Size("height", "height", 32, 20, 80, ("tall", "high", "height", "stands", "projection"), ("taller", "higher"), ("lower",)),
     Size("width", "bar width", 12, 8, 30, **WIDTH),
     Size("thickness", "bar thickness", 10, 8, 30, **THICK),
     Size("hole", "screw holes", METRIC_TAP["m4"], 2, 6, ("holes", "hole", "screw holes", "pilot holes"), (), (), (r"{M}\s*(?:pilot\s+|screw\s+)?holes?\b",)),
     Size("hole_depth", "hole depth", 12, 5, _handle_depth({"height": 32, "thickness": 10}), ("deep", "depth", "hole depth"), ("deeper",), ("shallower",), upper=_handle_depth)),
    _handle_build, _handle_read,
    own="drawer drawers cabinet cupboard wardrobe furniture kitchen dresser handle handles pull pulls bar grip screw screws hole holes spacing centres centers "
        "apart replacement two",
    limits=_handle_limits, fit=_handle_fit, notes=_handle_notes,
    example="a drawer handle with 96 mm hole spacing", printing="Print it on its side, no supports.")


# ---- hose adapter
BARBS = 3
LAND = 0.8   # mm of flat crest on each barb, so that no edge is thinner than a printed line


def _hose_frame(p: dict) -> dict:
    end = lambda d: min(max(1.2 * d, 15.0), 32.0)  # noqa: E731
    big, small = max(p["a"], p["b"]), min(p["a"], p["b"])
    rise = 1.2 * 2.5                                   # the collar's underside is a cone 40° from the vertical, not a ledge
    return {"big": big, "small": small, "la": end(big), "lb": end(small), "collar_d": big + 5.0, "rise": rise,
            "collar": max(6.0, 1.2 * (big - small) / 2 - rise), "barb": lambda d: min(0.6, 0.04 * d)}


def _barbs(r: float, h: float, start: float, pitch: float, up: bool) -> list[tuple[float, float]]:
    """Three barbs on a spigot of radius r: each widens away from the end the hose goes over, has a flat crest and
    falls back at 40° from the spigot's axis, so that neither end has a ledge to print over."""
    back = 1.2 * h
    pts: list[tuple[float, float]] = []
    for k in range(BARBS):
        z = start + (k * pitch if up else -k * pitch)
        s = 1 if up else -1
        pts += [(r, z), (r + h, z + s * (pitch - LAND - back - 0.3)), (r + h, z + s * (pitch - back - 0.3)), (r, z + s * (pitch - 0.3))]
    return pts


def _hose_build(p: dict) -> list[dict]:
    f, w = _hose_frame(p), p["wall"]
    ra, rb = f["big"] / 2, f["small"] / 2
    za = f["la"]
    zc = za + f["rise"] + f["collar"]
    top = zc + f["lb"]
    pts = [(ra - 0.5, 0), *_barbs(ra, f["barb"](f["big"]), 0.5, 0.25 * f["la"], True),
           (ra, za), (f["collar_d"] / 2, za + f["rise"]), (f["collar_d"] / 2, zc), (rb, zc),
           *reversed(_barbs(rb, f["barb"](f["small"]), top - 0.5, 0.25 * f["lb"], False)),
           (rb - 0.5, top), (rb - w, top), (rb - w, zc), (ra - w, za), (ra - w, 0)]
    return [_turn(pts)]


def _hose_read(f: list[dict]) -> dict:
    prof = f[0]["profile"]
    b = 2 * (prof[-5][0] + 0.5)
    return {"a": 2 * prof[1][0], "b": b, "wall": b / 2 - prof[-4][0]}


def _hose_limits(p: dict) -> list[str]:
    small = min(p["a"], p["b"])
    max_wall = (small - 3) / 2
    if small - 2 * p["wall"] < 3:
        return [f"A {small:g} mm end with {p['wall']:g} mm walls leaves a {max(small - 2 * p['wall'], 0):g} mm bore; FORGE keeps at least 3 mm. "
                f"The smallest end it makes with this wall is {3 + 2 * p['wall']:g} mm."
                + (f" The maximum wall for a {small:g} mm end is {max_wall:g} mm." if max_wall >= HOSE_ADAPTER.size("wall").lo else "")]
    return []


def _hose_fit(p: dict, stated: set, hints: dict) -> list[str]:
    if p["a"] < p["b"]:
        p["a"], p["b"] = p["b"], p["a"]   # drawn standing on its larger end
    return []


def _hose_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    return [f"{p['a']:g} and {p['b']:g} mm are read as the hoses' inside diameters: each end pushes into its hose, with {BARBS} barbs. The bore is "
            f"{p['a'] - 2 * p['wall']:g} mm narrowing to {p['b'] - 2 * p['wall']:g} mm. Use hose clamps; tightness under pressure is not checked."]


HOSE_ADAPTER = Recipe(
    "hose_adapter", "Hose adapter",
    r"\b(?:(?:hose|tube|tubing|pipe|vacuum|barb|barbed|garden[\s-]hose|air[\s-]?line)\s+(?:adapt[eo]rs?|connectors?|reducers?|joiners?|couplings?|fittings?|splices?|menders?)|"
    r"(?:adapt[eo]rs?|connectors?|reducers?|joiners?)\b[^.;]*\b(?:hoses?|tubes?|tubing|pipes?)|hose\s+barbs?)\b",
    (Size("a", "larger end", 19, 4, 120, (), (), (),
          (r"(?:from|between)\s+(?:an?\s+)?{N}\s*(?:hose|tube|pipe|id|inside|inner)?", r"{N}(?=\s*(?:hose|tube|pipe)?\s*(?:to|and|x|onto|into|-)\s*(?:an?\s+)?\d)",
           r"{N}\s*(?:id\s+|inside\s+|inner\s+)?(?:hoses?|tubes?|tubing|pipes?)\b"),
          why="19 mm (3/4 inch) hose"),
     Size("b", "smaller end", 13, 4, 120, (), (), (),
          (r"(?:to|and|x|onto|into|-)\s*(?:an?\s+)?{N}\s*(?:hose|tube|pipe|id|inside|inner)?", r"{N}\s*(?:id\s+|inside\s+|inner\s+)?(?:hoses?|tubes?|tubing|pipes?)\b"),
          why="13 mm (1/2 inch) hose"),
     Size("wall", "wall", 2, 1.2, 8, **WALL)),
    _hose_build, _hose_read,
    own="hose hoses tube tubes tubing pipe pipes vacuum barb barbs barbed garden air line airline adapter adaptor adapters connector connectors reducer joiner "
        "coupling fitting splice mender water aquarium pump shop vac inside inner id diameter from between straight end ends reducing",
    limits=_hose_limits, fit=_hose_fit, notes=_hose_notes,
    example="a hose adapter from 19 mm to 13 mm", printing="Print it standing on its larger end, no supports; a brim helps a tube this narrow stay on the bed.")


# ---- funnel
CONE = math.radians(40)   # the cone's wall from the vertical: under the 45° a printer bridges without supports


def _funnel_frame(p: dict) -> dict:
    return {"cone_h": (p["top"] - p["spout"]) / 2 / math.tan(CONE), "rim": 4.0}


def _funnel_build(p: dict) -> list[dict]:
    f, w = _funnel_frame(p), p["wall"]
    rt, rs, ls = p["top"] / 2, p["spout"] / 2, p["spout_length"]
    z1 = ls + f["cone_h"]
    k = w * math.sin(CONE) - w * (1 - math.cos(CONE)) * math.cos(CONE) / math.sin(CONE)   # how much higher the inside of the cone starts
    return [_turn([(rs - w, 0), (rs, 0), (rs, ls), (rt, z1), (rt, z1 + f["rim"]), (rt - w, z1 + f["rim"]), (rt - w, z1 + k), (rs - w, ls + k)])]


def _funnel_read(f: list[dict]) -> dict:
    prof = f[0]["profile"]
    return {"top": 2 * prof[3][0], "spout": 2 * prof[1][0], "spout_length": prof[2][1], "wall": prof[1][0] - prof[0][0]}


def _funnel_limits(p: dict) -> list[str]:
    e = []
    if p["spout"] - 2 * p["wall"] < 4:
        e.append(f"A {p['spout']:g} mm spout with {p['wall']:g} mm walls leaves a {max(p['spout'] - 2 * p['wall'], 0):g} mm opening; FORGE keeps at least 4 mm.")
    if p["top"] < p["spout"] + 20:
        e.append(f"The top must be at least 20 mm wider than the spout (they are {p['top']:g} and {p['spout']:g} mm).")
    return e


def _funnel_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    return [f"Spout {p['spout']:g} mm outside, {p['spout'] - 2 * p['wall']:g} mm inside, {p['spout_length']:g} mm long; the cone's wall is 40° from "
            "the vertical so that it prints without supports. Printed plastic is not rated for food or for hot or aggressive liquids."]


FUNNEL = Recipe(
    "funnel", "Funnel",
    r"\bfunnels?\b",
    (Size("top", "top diameter", 80, 30, 300, ("top", "top diameter", "mouth", "diameter", "dia", "across", "wide", "width"), ("bigger", "larger", "wider"), ("smaller", "narrower")),
     Size("spout", "spout diameter", 12, 6, 80, ("spout", "spout diameter", "outlet", "neck", "nozzle"), (), (),
          (r"{N}\s*(?:spout|outlet|neck|nozzle|stem)\b", r"(?:spout|outlet|neck|nozzle|stem)\s+(?:diameter\s+)?(?:of\s+|is\s+)?{N}(?!\s*long)"),
          why="goes into most bottle necks"),
     Size("spout_length", "spout length", 30, 5, 150, ("long spout", "spout length"), (), (),
          (r"(?:spout|outlet|neck|nozzle|stem)\s+{N}\s*long", r"{N}\s*long\s+(?:spout|outlet|neck|nozzle|stem)")),
     Size("wall", "wall", 2, 1.2, 6, **WALL)),
    _funnel_build, _funnel_read,
    own="funnel funnels spout outlet neck nozzle stem top mouth bottle bottles jar oil fuel petrol water liquid powder filling fill pour pouring kitchen garage "
        "small large mini",
    limits=_funnel_limits, notes=_funnel_notes,
    example="a funnel 80 mm across with a 12 mm spout", printing="Print it turned over, wide end down, no supports.")


# ---- coaster
def _coaster_build(p: dict) -> list[dict]:
    r, h, c = p["diameter"] / 2, p["height"], 0.4
    ri, floor = r - p["rim"], p["height"] - p["recess"]
    return [_turn([(0, 0), (r - c, 0), (r, c), (r, h - c), (r - c, h), (ri + c, h), (ri, h - c), (ri, floor), (0, floor)])]


def _coaster_read(f: list[dict]) -> dict:
    prof = f[0]["profile"]
    return {"diameter": 2 * prof[2][0], "height": prof[4][1], "rim": prof[2][0] - prof[6][0], "recess": prof[4][1] - prof[7][1]}


def _coaster_limits(p: dict) -> list[str]:
    e = []
    if p["height"] - p["recess"] < 1.6:
        e.append(f"A {p['recess']:g} mm recess in a coaster {p['height']:g} mm thick leaves a floor under 1.6 mm.")
    if p["rim"] > p["diameter"] / 4:
        e.append("The rim must be narrower than a quarter of the diameter.")
    return e


def _coaster_fit(p: dict, stated: set, hints: dict) -> list[str]:
    if "height" in stated and "recess" not in stated and p["height"] - p["recess"] < 2.5:
        p["recess"] = round(max(p["height"] - 2.5, 0.8), 3)
    return []


COASTER = Recipe(
    "coaster", "Coaster",
    r"\b(?:drinks?\s+|cup\s+|mug\s+|glass\s+|beer\s+)?coasters?\b",
    (Size("diameter", "diameter", 100, 50, 200, **DIAMETER,
          why="a mug up to 92 mm across stands inside the rim"),
     Size("height", "thickness", 6, 3, 20, ("thick", "thickness", "tall", "high", "height"), ("thicker", "taller", "higher"), ("thinner", "lower")),
     Size("rim", "rim", 3, 1.6, 20, ("rim", "rim width", "wide rim", "lip")),
     Size("recess", "recess", 2, 0.8, 10, ("recess", "recess depth", "deep recess", "deep", "depth"), ("deeper",), ("shallower",))),
    _coaster_build, _coaster_read,
    own="coaster coasters drink drinks cup mug glass beer coffee tea can bottle table desk round rim recess lip raised edge",
    limits=_coaster_limits, fit=_coaster_fit,
    notes=lambda p, m, h=None: [f"A raised rim {p['rim']:g} mm wide keeps a spill in; the recess is {p['diameter'] - 2 * p['rim']:g} mm across and {p['recess']:g} mm deep. "
                        "PLA softens under a very hot mug: say “in PETG” for those."],
    example="a coaster 100 mm across", printing="Print it flat, as drawn, no supports.")
# "for a 90 mm mug": the recess takes it with 4 mm to spare on each side
_MUG_ROOM = 8.0


# ---- pen holder
def _pen_build(p: dict) -> list[dict]:
    r, h, w, c = p["diameter"] / 2, p["height"], p["wall"], 1.0
    floor = max(3.0, w)
    return [_turn([(0, 0), (r - c, 0), (r, c), (r, h), (r - w, h), (r - w, floor), (0, floor)])]


def _pen_read(f: list[dict]) -> dict:
    prof = f[0]["profile"]
    return {"diameter": 2 * prof[2][0], "height": prof[3][1], "wall": prof[3][0] - prof[4][0]}


PEN_HOLDER = Recipe(
    "pen_holder", "Pen holder",
    r"\b(?:(?:pen|pens|pencil|pencils|brush|brushes|marker|markers|toothbrush|utensil|tool)\s+(?:holder|cup|pot|tub|jar|caddy|organi[sz]er)|"
    r"(?:holder|cup|pot)\s+for\s+(?:my\s+|the\s+)?(?:pens?|pencils?|brushes|markers?|toothbrush(?:es)?)|desk\s+tidy)\b",
    (Size("diameter", "diameter", 80, 40, 200, **DIAMETER),
     Size("height", "height", 100, 40, 250, **HEIGHT, why="a pen 140 mm long stands a third out of it"),
     Size("wall", "wall", 2.4, 1.2, 8, **WALL)),
    _pen_build, _pen_read,
    own="pen pens pencil pencils brush brushes marker markers toothbrush toothbrushes utensil utensils tool tools holder cup pot tub jar caddy organizer organiser "
        "desk tidy round office",
    limits=lambda p: [f"A wall of {p['wall']:g} mm is too thick for a holder {p['diameter']:g} mm across."] if p["wall"] > p["diameter"] / 4 else [],
    notes=lambda p, m, h=None: [f"A round cup {p['diameter'] - 2 * p['wall']:g} mm across inside and {p['height'] - max(3.0, p['wall']):g} mm deep, with a "
                        f"{max(3.0, p['wall']):g} mm floor."],
    example="a pen holder", printing="Print it as drawn, open end up, no supports.")


# ---- headphone stand
HEADPHONES_G = 300.0   # the headphones the statics are worked for (FORGE's choice)
_HS = {"base_t": 6.0, "lip": 3.0, "lip_h": 4.0, "cap": 4.0, "flare": 40.0}   # mm, mm, mm, mm, degrees from the vertical


def _hs_frame(p: dict) -> dict:
    top_w = p["band"] + 2 * _HS["lip"]
    over = max(p["top"], top_w) - p["post"]
    return {"top_w": top_w, "neck": p["height"] - _HS["cap"] - max(over, 0.0) / 2 / math.tan(math.radians(_HS["flare"]))}


def _hs_build(p: dict) -> list[dict]:
    f, b, q, h, L = _hs_frame(p), p["base"] / 2, p["post"] / 2, p["height"], p["top"] / 2
    w = f["top_w"] / 2
    return [
        _box(-b, b, -b, b, 0, _HS["base_t"], min(12.0, b / 3)),
        _box(-q, q, -q, q, _HS["base_t"], f["neck"], 3.0),
        _prism([_rect(f["neck"], -q, q, -q, q, 3.0), _rect(h - _HS["cap"], -L, L, -w, w, 3.0), _rect(h, -L, L, -w, w, 3.0)]),
        _box(-L, L, w - _HS["lip"], w, h, h + _HS["lip_h"]),       # two low rails keep the headband on the top
        _box(-L, L, -w, -w + _HS["lip"], h, h + _HS["lip_h"]),
    ]


def _hs_read(f: list[dict]) -> dict:
    base, post, head = (x["sections"] for x in f[:3])
    return {"height": head[2]["z"], "base": base[0]["length"], "post": post[0]["length"], "top": head[2]["length"],
            "band": head[2]["width"] - 2 * _HS["lip"]}


def headphone_statics(p: dict, material: str, mass_g: float = HEADPHONES_G) -> dict:
    """Mass of the stand by closed form (three prisms, a frustum-like head and two rails) and the sideways push at the top
    that tips it with headphones of `mass_g` hanging centred: F·H = (m_stand + m_phones)·g·(base / 2)."""
    f, rho = _hs_frame(p), MATERIALS[material]["density"] / 1000.0
    area = lambda a, b, r: a * b - (4 - math.pi) * r * r   # noqa: E731  a rectangle with rounded corners
    a0, a1 = area(p["post"], p["post"], 3.0), area(p["top"], f["top_w"], 3.0)
    mid = area((p["post"] + p["top"]) / 2, (p["post"] + f["top_w"]) / 2, 3.0)
    vol = (area(p["base"], p["base"], min(12.0, p["base"] / 6)) * _HS["base_t"] + a0 * (f["neck"] - _HS["base_t"])
           + (p["height"] - _HS["cap"] - f["neck"]) / 6 * (a0 + 4 * mid + a1) + a1 * _HS["cap"] + 2 * p["top"] * _HS["lip"] * _HS["lip_h"])
    mass = vol * rho
    return {"mass_g": mass, "tip_n": (mass + mass_g) / 1000 * G * (p["base"] / 2) / p["height"]}


def _hs_limits(p: dict) -> list[str]:
    e = []
    if p["base"] < p["post"] + 30:
        e.append(f"The base must be at least {p['post'] + 30:g} mm, 30 mm more than the post (it is {p['base']:g} mm).")
    if p["top"] < p["post"]:
        e.append(f"The top must be at least as long as the post is thick, {p['post']:g} mm (it is {p['top']:g} mm).")
    if not e and _hs_frame(p)["neck"] < _HS["base_t"] + 20:
        e.append("The stand is too low for a top that wide: its underside slopes at 40° to print without supports.")
    if not e and headphone_statics(p, "pla")["tip_n"] < 1.0:
        e.append(f"A sideways push of less than 1 N at the top would tip it with {HEADPHONES_G:g} g headphones on: make the base wider or the stand lower.")
    return e


def _hs_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    load = (hints or {}).get("load_n")
    grams = round(load / G * 1000) if load and load <= DEVICE_MAX_N else HEADPHONES_G
    s = headphone_statics(p, material, grams)
    return [f"The headband lies on a top {p['top']:g} mm long between two rails {p['band']:g} mm apart; {p['height'] - _HS['base_t']:g} mm of room "
            "hangs below it.",
            f"Tipping, by statics (calculated for a solid print, not tested): with {grams:g} g headphones on it, a sideways push over {s['tip_n']:.1f} N at the top tips it, unless it slides first (friction is not calculated)."]


HEADPHONE_STAND = Recipe(
    "headphone_stand", "Headphone stand",
    r"\b(?:(?:headphones?|headset|earphones?)\s+(?:stand|holder|rest|tree|dock)|(?:stand|rest)\s+(?:for|to\s+hold)\s+(?:my\s+|an?\s+|the\s+)?(?:\w+\s+)?"
    r"(?:headphones?|headset|earphones?))\b",
    (Size("height", "height", 240, 150, 300, **HEIGHT, why="over-ear headphones hang about 200 mm"),
     Size("base", "base", 140, 80, 220, ("base", "base width", "wide", "width", "foot"), ("wider",), ("narrower",)),
     Size("post", "post", 24, 16, 50, ("post", "column", "pole", "thick", "thickness"), ("thicker",), ("thinner",)),
     Size("top", "top length", 70, 30, 140, ("top", "top length", "long", "length"), ("longer",), ("shorter",)),
     Size("band", "headband width", 40, 15, 90, ("headband", "band", "headband width", "band width"), (), (),
          (r"{N}\s*(?:wide\s+)?(?:head)?band\b",), why="most headbands are narrower")),
    _hs_build, _hs_read,
    own="headphone headphones headset earphones stand holder rest tree dock desk table gaming over-ear base post column pole top headband band rail rails "
        "hang hangs hanging heavy weigh weighs weight",
    limits=_hs_limits, notes=_hs_notes, loads=True,
    example="a headphone stand", printing="Print it standing, as drawn, no supports; it needs its full height on the printer.")


# ---- cup holder (screwed to a wall or the side of a desk)
_CH = {"plate": 5.0, "tab": 32.0, "slot": 24.0, "floor": 3.0}
_CUP_ROOM = 3.0   # "for a 66 mm can": the cup is made this much wider inside


def _ch_frame(p: dict) -> dict:
    ro = p["inside"] / 2 + p["wall"]
    return {"ro": ro, "cx": ro + _CH["plate"] - p["wall"], "plate_w": min(70.0, 2 * ro - 16), "hole_z": p["height"] + _CH["tab"] / 2,
            "hole_y": min(70.0, 2 * ro - 16) / 4, "slot_z": p["height"] - round(0.6 * p["height"])}


def _ch_build(p: dict) -> list[dict]:
    f, h, w = _ch_frame(p), p["height"], p["wall"]
    ro, cx, c = f["ro"], f["cx"], 1.0
    # Cut each side of the handle slot radially, giving the full gap at the inner wall.
    sine = _CH["slot"] / p["inside"]
    cosine = math.sqrt(1 - sine**2)
    z = (h + 1 + f["slot_z"]) / 2

    def slot_side(sign):
        # Overlap the two rectangular cutters across the centreline.
        def point(r):
            return (cx + r*cosine + 9*sine, sign*(r*sine - 9*cosine), z)
        return _groove(point(ro - w - 6), point(ro + 2), 18, h + 1 - f["slot_z"])

    return [
        _box(0, _CH["plate"], -f["plate_w"] / 2, f["plate_w"] / 2, 0, h + _CH["tab"], 2.0),
        _turn([(0, 0), (ro - c, 0), (ro, c), (ro, h), (ro - w, h), (ro - w, _CH["floor"]), (0, _CH["floor"])], cx=cx),
        _drill((-1, -f["hole_y"], f["hole_z"]), (_CH["plate"] + 1, -f["hole_y"], f["hole_z"]), p["hole"]),
        _drill((-1, f["hole_y"], f["hole_z"]), (_CH["plate"] + 1, f["hole_y"], f["hole_z"]), p["hole"]),
        slot_side(-1), slot_side(1),
    ]


def _ch_read(f: list[dict]) -> dict:
    prof = f[1]["profile"]
    wall = prof[3][0] - prof[4][0]
    return {"inside": 2 * (prof[3][0] - wall), "height": prof[3][1], "wall": wall, "hole": f[2]["diameter"]}


def _ch_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    f = _ch_frame(p)
    return [f"It screws to a wall or to the side of a desk with two {p['hole']:g} mm holes{_for_4mm(p['hole'])} above the rim; the cup is {p['inside']:g} mm "
            f"across inside and {p['height'] - _CH['floor']:g} mm deep, with a {_CH['slot']:g} mm gap at the front for a mug's handle. "
            "What the screws and the wall hold is not checked." + ("" if f["plate_w"] >= 40 else " The screws sit close together on a cup this narrow.")]


CUP_HOLDER = Recipe(
    "cup_holder", "Cup holder",
    r"\b(?:cup|mug|can|bottle|drink|drinks|beverage|glass|tumbler)[\s-]holders?\b",
    (Size("inside", "inside diameter", 85, 50, 130, ("inside", "inside diameter", "inner diameter", "diameter", "dia", "across", "wide", "width"),
          ("bigger", "larger", "wider"), ("smaller", "narrower"), why="a mug or can up to 82 mm across"),
     Size("height", "height", 70, 30, 150, ("tall", "high", "height", "deep", "depth"), ("taller", "higher", "deeper"), ("shorter", "lower", "shallower")),
     Size("wall", "wall", 3, 2, 6, **WALL),
     Size("hole", "screw holes", 4.5, 3, 6, ("holes", "hole", "screw holes", "screw hole"), (), (),
          (r"{M}\s*(?:wood\s+|pan[\s-]head\s+)?(?:screws?|screw\s+holes?|holes?)\b",))),
    _ch_build, _ch_read,
    own="cup cups mug mugs can cans bottle bottles drink drinks beverage glass tumbler coffee tea water holder holders wall desk table shelf side bedside "
        "screw screws screwed mount mounted mounting handle gap slot two car",
    limits=lambda p: ([f"A cup {p['inside']:g} mm across needs to be at least 30 mm deep inside."] if p["height"] - _CH["floor"] < 30 else []),
    notes=_ch_notes,
    example="a cup holder", printing="Print it as drawn, open end up, no supports.")


# ---- furniture foot
def _foot_frame(p: dict) -> dict:
    return {"bottom": 0.8 * p["diameter"], "cb": max(2 * p["hole"], p["hole"] + 4.5), "seat": 6.0}


def _foot_build(p: dict) -> list[dict]:
    f, r, h = _foot_frame(p), p["diameter"] / 2, p["height"]
    rb, c = f["bottom"] / 2, 1.0
    return [_turn([(p["hole"] / 2, h), (r, h), (r, h - 3), (rb, c), (rb - c, 0), (f["cb"] / 2, 0), (f["cb"] / 2, h - f["seat"]), (p["hole"] / 2, h - f["seat"])])]


def _foot_read(f: list[dict]) -> dict:
    prof = f[0]["profile"]
    return {"diameter": 2 * prof[1][0], "height": prof[0][1], "hole": 2 * prof[0][0]}


def _foot_limits(p: dict) -> list[str]:
    f, e = _foot_frame(p), []
    if f["bottom"] / 2 - f["cb"] / 2 < 4:
        e.append(f"A foot {p['diameter']:g} mm across leaves under 4 mm around the {f['cb']:g} mm recess for the screw's head: "
                 f"make it at least {math.ceil((f['cb'] + 8) / 0.8)} mm.")
    if p["height"] < f["seat"] + 4:
        e.append(f"The foot must be at least {f['seat'] + 4:g} mm high: {f['seat']:g} mm stay under the screw's head and the head sits 4 mm above the floor.")
    return e


def _foot_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    f = _foot_frame(p)
    return [f"One screw goes up through the {p['hole']:g} mm hole, its head in a {f['cb']:g} mm recess {p['height'] - f['seat']:g} mm above the floor. "
            f"{p['diameter']:g} mm across at the furniture, {f['bottom']:g} mm at the floor."]


FURNITURE_FOOT = Recipe(
    "furniture_foot", "Furniture foot",
    r"\b(?:(?:furniture|table|chair|sofa|couch|cabinet|bed|desk|dresser|shelf|bench|stool|cupboard|wardrobe|appliance)\s+(?:legs?\s+)?(?:foot|feet|riser|risers)|"
    r"(?:foot|feet|riser|risers)\s+(?:for|under)\s+(?:my\s+|the\s+|an?\s+)?(?:\w+\s+)?(?:furniture|table|chair|sofa|couch|cabinet|bed|desk|dresser|shelf|bench|stool|cupboard|wardrobe))\b",
    (Size("diameter", "diameter", 40, 20, 150, **DIAMETER),
     Size("height", "height", 20, 10, 150, **HEIGHT),
     Size("hole", "screw hole", 4.5, 3, 8, ("hole", "screw hole", "screw"), (), (), (r"{M}\s*(?:wood\s+|pan[\s-]head\s+)?(?:screws?|screw\s+holes?|holes?)\b",), why="a 4 mm wood screw")),
    _foot_build, _foot_read,
    own="furniture table chair sofa couch cabinet bed desk dresser shelf bench stool cupboard wardrobe appliance foot feet riser risers leg legs screw screws hole "
        "round tapered replacement four set",
    limits=_foot_limits, notes=_foot_notes,
    example="a furniture foot 40 mm across and 20 mm high", printing="Print it wide end down (turned over), no supports.")


# ---- leg cap
def _cap_build(p: dict) -> list[dict]:
    ri = (p["leg"] + FREE) / 2
    ro, floor, c = ri + p["wall"], p["floor"], 1.0
    return [_turn([(0, 0), (ro - c, 0), (ro, c), (ro, floor + p["depth"]), (ri, floor + p["depth"]), (ri, floor), (0, floor)])]


def _cap_read(f: list[dict]) -> dict:
    prof = f[0]["profile"]
    return {"leg": 2 * prof[4][0] - FREE, "depth": prof[3][1] - prof[5][1], "wall": prof[3][0] - prof[4][0], "floor": prof[5][1]}


LEG_CAP = Recipe(
    "leg_cap", "Leg cap",
    r"\b(?:(?:chair|table|stool|furniture|bed|desk|bench|ladder|walker|crutch|cane)?\s*legs?\s+(?:caps?|tips?|ends?|covers?|protectors?|boots?|socks?|glides?|ferrules?)|"
    r"(?:end\s+)?(?:caps?|tips?|ferrules?|glides?)\s+(?:for|on|over)\s+(?:my\s+|the\s+|an?\s+)?(?:[\w.]+\s+){0,3}?(?:legs?|tubes?|tubing|pipes?|poles?|rods?)|"
    r"(?:tube|pipe|pole)\s+(?:end\s+)?(?:caps?|plugs?)|ferrules?)\b",
    (Size("leg", "leg diameter", 25, 6, 120, ("leg", "leg diameter", "tube", "pipe", "pole", "diameter", "dia", "across"), ("bigger", "larger", "wider"), ("smaller", "narrower"),
          (r"{N}\s*(?:round\s+|diameter\s+|steel\s+|metal\s+|wooden\s+|chair\s+|table\s+)*(?:legs?|tubes?|tubing|pipes?|poles?|rods?)\b", r"(?:legs?|tubes?|pipes?|poles?|rods?)\s+(?:of\s+|is\s+|that\s+is\s+|are\s+)?{N}"),
          why="measure the leg"),
     Size("depth", "depth", 20, 8, 80, ("deep", "depth", "tall", "high", "height", "long", "length"), ("deeper", "taller", "longer"), ("shallower", "shorter")),
     Size("wall", "wall", 2.4, 1.2, 8, **WALL),
     Size("floor", "floor", 4, 2, 20, ("floor", "bottom", "base", "thick floor", "thick bottom"))),
    _cap_build, _cap_read,
    own="chair table stool furniture bed desk bench ladder walker crutch cane leg legs cap caps tip tips end ends cover covers protector protectors boot sock glide glides "
        "ferrule ferrules tube tubes tubing pipe pipes pole poles rod round floor scratch scratching protect steel metal wooden",
    limits=lambda p: [],
    notes=lambda p, m, h=None: [f"For a round leg {p['leg']:g} mm across: the cap is {p['leg'] + FREE:g} mm inside, the leg plus {FREE:g} mm (FORGE's free fit for a printed "
                        f"hole; a printer holds about ±{FDM_TOLERANCE_MM:g} mm), {p['depth']:g} mm deep, on a {p['floor']:g} mm floor. For grip and a quiet "
                        "floor say “in TPU”."],
    example="a chair leg cap for a 25 mm leg", printing="Print it as drawn, open end up, no supports.")


# ---- door stop
def _stop_frame(p: dict) -> dict:
    return {"nose": 2.0, "flat": 10.0, "r": 3.0,
            "slope": math.degrees(math.atan2(p["height"] - 2.0, p["length"] - 10.0))}


def _stop_build(p: dict) -> list[dict]:
    f, l, w = _stop_frame(p), p["length"], p["width"]
    return [_prism([_rect(0, 0, l, -w / 2, w / 2, f["r"]), _rect(f["nose"], 0, l, -w / 2, w / 2, f["r"]),
                    _rect(p["height"], l - f["flat"], l, -w / 2, w / 2, f["r"])])]


def _stop_read(f: list[dict]) -> dict:
    s = f[0]["sections"]
    return {"length": s[0]["length"], "width": s[0]["width"], "height": s[2]["z"]}


def _stop_fit(p: dict, stated: set, hints: dict) -> list[str]:
    if "length" not in stated and "height" in stated:
        p["length"] = float(min(max(math.ceil((p["height"] - 2) / math.tan(math.radians(12)) + 10), 60), 300))
        return [f"Made {p['length']:g} mm long to keep the slope near 12°."]
    return []


def _stop_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    s = _stop_frame(p)["slope"]
    return [f"A wedge rising from 2 mm to {p['height']:g} mm at {s:.0f}°: it stops a door whose gap to the floor is between 2 and {p['height'] - 5:g} mm."
            + (" A wedge steeper than about 15° tends to slide out; friction is not calculated." if s > 15 else
               " Whether it grips your floor is not calculated; a strip of rubber under it helps.")]


DOOR_STOP = Recipe(
    "door_stop", "Door stop",
    r"\b(?:door[\s-]?(?:stops?|stoppers?|wedges?|jambs?)|wedge\s+(?:for|to\s+hold|under)\s+(?:my\s+|the\s+|an?\s+)?doors?)\b",
    (Size("length", "length", 120, 60, 300, **LENGTH, patterns=(r"{N}(?=\s*by\s*\d+(?:\.\d+)?(?:\s*mm)?\s*by\s*\d)",)),
     Size("width", "width", 40, 20, 120, **WIDTH, patterns=(r"#\s*by\s*{N}(?=\s*by\s*\d)",)),
     Size("height", "height", 25, 8, 80, **HEIGHT, patterns=(r"#\s*by\s*#\s*by\s*{N}",))),
    _stop_build, _stop_read,
    own="door doors doorstop doorstops stop stops stopper stoppers wedge wedges jamb gap floor open hold holds keep clearance under",
    limits=lambda p: ["The wedge must be longer than it is high."] if p["length"] < p["height"] + 20 else [],
    fit=_stop_fit, notes=_stop_notes,
    example="a door stop", printing="Print it flat, as drawn, no supports.")
_GAP_ROOM = 10.0   # "for a 20 mm gap": the wedge is made this much higher than the gap


RECIPES: dict[str, Recipe] = {r.id: r for r in (PHONE_STAND, HEADPHONE_STAND, DESK_HOOK, WALL_HOOK, KNOB, DRAWER_HANDLE, HOSE_ADAPTER, FUNNEL, COASTER,
                                                PEN_HOLDER, FURNITURE_FOOT, LEG_CAP, DOOR_STOP, CUP_HOLDER)}

# what a recipe is called when only a bare word names it
BARE = {"wall_hook": (r"^hooks?$", "Read “hook” as a wall hook; for one that screws under a desk say “an under-desk hook”."),
        "drawer_handle": (r"^handles?$", "Read “handle” as a drawer handle held by two screws from behind."),
        "knob": (r"^dial$", "Read “dial” as a knob.")}
# the one size a lone number names ("a 90 mm coaster")
PRIMARY = {"cup_holder": "inside", "coaster": "diameter", "funnel": "top", "leg_cap": "leg", "door_stop": "length", "pen_holder": "diameter", "furniture_foot": "diameter"}
# sizes given through the thing the part is for: (recipe, key, pattern)
HINTS = (("phone_stand", "diag", r"{N}\s*(?:tablet|ipad|screen|display|phone|iphone|smartphone|kindle|e-?reader)\b"),
         ("phone_stand", "device", r"(?:phone|tablet|device|case|ipad|iphone)\s+(?:that\s+is\s+|is\s+|of\s+)?{N}\s*thick"),
         ("phone_stand", "device", r"{N}\s*thick\s+(?:phone|tablet|device|case|ipad|iphone)"),
         ("coaster", "mug", r"(?:for|fits?|holds?|under)\s+(?:an?\s+|my\s+)?{N}\s*(?:wide\s+|diameter\s+)?(?:mug|cup|glass|bottle|can)\b"),
         ("cup_holder", "cup", r"(?:for|fits?|holds?)\s+(?:an?\s+|my\s+)?{N}\s*(?:wide\s+|diameter\s+)?(?:mug|cup|glass|bottle|can|tumbler)\b"),
         ("drawer_handle", "overall", r"{N}\s*(?:long\b|in\s+length\b|overall\b)"),
         ("drawer_handle", "overall", r"\b(?:overall\s+)?length\s*(?:of|is|=|:|to)?\s*{N}"),
         ("door_stop", "gap", r"(?:for\s+|under\s+)?(?:an?\s+)?{N}\s*(?:door\s+)?(?:gap|clearance)\b"),
         ("door_stop", "gap", r"\bgap\s+(?:of\s+|is\s+)?{N}"),
         ("funnel", "neck", r"(?:for|fits?|into)\s+(?:an?\s+|my\s+)?{N}\s*(?:wide\s+)?(?:bottle\s+)?(?:neck|opening|hole|bottle)\b"))
# how many screws a recipe has: a request that says the same number is understood, another one is reported
SCREWS = {"cup_holder": 2, "desk_hook": 2, "wall_hook": 2, "drawer_handle": 2, "furniture_foot": 1}


def _hinted(recipe: Recipe, p: dict, stated: set, hints: dict) -> list[str]:
    """Sizes that follow from what the part is for. Each sets a size the request did not give by name."""
    notes = []
    if recipe.id == "phone_stand" and "device" in hints and "slot" not in stated:
        p["slot"] = round(hints["device"] + _SLOT_ROOM, 3)
        stated.add("slot")
    if recipe.id == "coaster" and "mug" in hints and "diameter" not in stated:
        p["diameter"] = round(hints["mug"] + _MUG_ROOM + 2 * p["rim"], 3)
        stated.add("diameter")
        notes.append(f"Made {p['diameter']:g} mm across: the {hints['mug']:g} mm mug, {_MUG_ROOM / 2:g} mm of room around it and the rim.")
    if recipe.id == "cup_holder" and "cup" in hints and "inside" not in stated:
        p["inside"] = round(hints["cup"] + _CUP_ROOM, 3)
        stated.add("inside")
        notes.append(f"Made {p['inside']:g} mm across inside: the {hints['cup']:g} mm cup and {_CUP_ROOM:g} mm of room.")
    if recipe.id == "door_stop" and "gap" in hints and "height" not in stated:
        p["height"] = round(hints["gap"] + _GAP_ROOM, 3)
        stated.add("height")
        notes.append(f"Made {p['height']:g} mm high, {_GAP_ROOM:g} mm more than the {hints['gap']:g} mm gap.")
    if recipe.id == "funnel" and "neck" in hints and "spout" not in stated:
        p["spout"] = round(hints["neck"] - 2.0, 3)
        stated.add("spout")
        notes.append(f"Spout made {p['spout']:g} mm, 2 mm less than the {hints['neck']:g} mm opening.")
    return notes


def _named(recipe: Recipe, p: dict, stated: dict, hints: dict) -> list[str]:
    """Sizes a request gives by another measure of the same part, turned into the recipe's own before anything is fitted:
    a handle's overall length is its screw spacing plus one bar thickness (the screws are on the legs' centre lines)."""
    if recipe.id == "drawer_handle" and "overall" in hints and "spacing" not in stated:
        t = stated.get("thickness", p["thickness"])
        stated["spacing"] = round(hints["overall"] - t, 3)
        return [f"Read {hints['overall']:g} mm long as the handle's overall length: the screws are {stated['spacing']:g} mm apart, one bar thickness "
                f"({t:g} mm) less. For the spacing itself say “{stated['spacing']:g} mm hole spacing”."]
    return []


def _clash(recipe: Recipe, p: dict, hints: dict) -> list[str]:
    """Reasons the part as sized can't do what the request says it is for. `_hinted` sizes the part for that where the
    request left the size open; a size the request names itself is kept, so the two can disagree."""
    h, e = hints, []
    if recipe.id == "saucer" and "pot" in h:
        floor = everyday_home._saucer_inside(p)
        need = h["pot"] + everyday_home._SAUCER_ROOM
        if floor < need:
            e.append(f"The saucer has {floor:g} mm of flat floor across. A {h['pot']:g} mm pot needs {need:g} mm with "
                     f"the {everyday_home._SAUCER_ROOM:g} mm allowance.")
    if recipe.id == "coaster" and "mug" in h and p["diameter"] - 2 * p["rim"] < h["mug"]:
        e.append(f"A {h['mug']:g} mm mug doesn't fit a coaster {p['diameter']:g} mm across: inside its {p['rim']:g} mm rim the recess is "
                 f"{p['diameter'] - 2 * p['rim']:g} mm across. Say one of the two, or a diameter of {h['mug'] + _MUG_ROOM + 2 * p['rim']:g} mm or more.")
    if recipe.id == "phone_stand" and "device" in h and p["slot"] < h["device"] + _SLOT_ROOM:
        e.append(f"A phone {h['device']:g} mm thick doesn't seat in a {p['slot']:g} mm slot (FORGE leaves {_SLOT_ROOM:g} mm of room): "
                 f"say one of the two, or a slot of {h['device'] + _SLOT_ROOM:g} mm or more.")
    if recipe.id == "cup_holder" and "cup" in h and p["inside"] < h["cup"]:
        e.append(f"A {h['cup']:g} mm cup doesn't go into a holder {p['inside']:g} mm across inside: say one of the two.")
    if recipe.id == "door_stop" and "gap" in h and p["height"] <= h["gap"]:
        e.append(f"A wedge {p['height']:g} mm high slides under a {h['gap']:g} mm gap without stopping the door: say one of the two.")
    if recipe.id == "funnel" and "neck" in h and p["spout"] >= h["neck"]:
        e.append(f"A {p['spout']:g} mm spout doesn't go into a {h['neck']:g} mm opening: say one of the two.")
    if recipe.id == "drawer_handle" and "overall" in h and abs(p["spacing"] + p["thickness"] - h["overall"]) > 0.01:
        e.append(f"Screws {p['spacing']:g} mm apart on a {p['thickness']:g} mm bar make a handle {p['spacing'] + p['thickness']:g} mm long, "
                 f"not {h['overall']:g} mm: say the spacing or the overall length, not both.")
    return e


# ----------------------------------------------------------------------------- reading a request
_NUM = r"(?<![\w.#])(\d+(?:\.\d+)?)"
_MM = r"(?:\s*(?:mm|millimet(?:er|re)s?)\b)"
N = _NUM + _MM + "?"
M = _NUM + _MM                # where a bare number would be a count ("2 screws"), the unit is needed
_COUNTS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
           "a pair of": 2, "a couple of": 2, "a set of": 0, "some": 0, "several": 0}
_COUNT = "|".join(sorted(map(re.escape, _COUNTS), key=len, reverse=True)) + r"|\d+"
_QUESTION = re.compile(r"^\s*(?:what|what's|how|why|which|who|when|where|is|are|does|do|did|will|would|can\s+it|could\s+it|tell\s+me|show\s+me)\b|\?\s*$")
_STRENGTH = re.compile(r"\b(?:hold|holds|support|carry|strong|strength|stress|load|fea|simulat\w*|kg|kilos?|newtons?|lbs?|pounds?|lightest|optimi[sz]e)\b")
_FEATURE = re.compile(r"\b(?:add|remove|delete|drill|cut|put|without|no|another|extra|more|fewer|less)\b[^.;]*\b(?:holes?|pockets?|slots?|fillets?|chamfers?|"
                      r"boss(?:es)?|threads?|grooves?|cut-?outs?)\b|\b(?:fillet|chamfer|countersink|counterbore|tapped|threaded)\b")
_OPEN_PART = re.compile(r"\b(?:it|its|it's|this|that|them|these|those|here|there|same|each|both|instead)\b")
_RELATIVE = re.compile(r"\b(?:that|which)\s+(?=(?:[a-z]+s|can|will|is|has|i|we|you|my)\b)")   # "a hook that holds …": not the open part


_LOCATION = re.compile(r"\b(?:on|to|onto|at|in|into|inside|through|under|underneath|below|above|over|beneath|behind|beside|against|along)\s+"
                       r"(?:(?:the\s+)?(?:top|bottom|side|front|back|edge)\s+of\s+)?")
_ON_IT = re.compile(r"(?:(?:the|its|my|our|this|that)\s+(?!wall\b|desk\b|table\b|door\b|floor\b)|(?:rim|edge|lid|side|top|bottom)\b)")


def _attaches(text: str, name: "re.Match", current: dict) -> bool:
    """"a hook under the rim", "a handle on top of the coaster": ask before replacing the open part."""
    opened = (current.get("name") or "").strip().lower()
    for m in _LOCATION.finditer(text, name.end()):
        place = text[m.end():]
        if _ON_IT.match(place) or (opened and re.match(re.escape(opened) + r"\b", place)):
            return True
    return False


def _points_at_open(text: str) -> bool:
    """The request speaks of the part on screen: it, this, that one, the same."""
    return bool(_OPEN_PART.search(_RELATIVE.sub(" ", text)))


_PLAIN = set("""a an the my our your some one new another and or with without for to of in on at by from into onto over under that which is are be it
    bit little touch slightly pls plz thx mom dad please thanks thank you hey hi hello ok okay now then next so just also i we i'd we'd i'll can could would may want need like have get give me us make made making
    design create build generate model draw produce print printed printable show let's lets do try about mm cm inch inches long wide thick tall high deep length width
    height depth thickness diameter radius dia across size sized small large big little short simple basic plain standard normal regular custom 3d plastic nice good
    sturdy strong solid quick easy something thing part piece object item kind type fit fits fitting hold holds holding go goes around side sides degree degrees
    should must has having each both all any up down out off as its this these those here there will than more less very too not no yes if when where so
    home house room kitchen office garage workshop bathroom bedroom living old broken lost replace replacement replacing spare mine
    plus including include includes featuring qty quantity pcs pieces piece copies times set them
    through onto inside outside behind beside above below near next between against along across beneath underneath
    way place somewhere anything prop props put keep keeps hang hangs hanging stop store rest duty heavy-duty tiny huge mini compact
    """.split())


_GROUPED = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?![\d,])")   # "15,000": fifteen thousand, or fifteen with a decimal comma
LOAD_N = (G / 1000, 1000 * G)                                      # a load a request may state: 1 g to 1000 kg


def _unclear_number(message: str) -> str:
    """Why a request can't be read: a number written like "15,000" is fifteen thousand in one country and fifteen in
    another, and the two differ a thousandfold. FORGE asks; it does not pick."""
    m = _GROUPED.search(message)
    if not m:
        return ""
    whole, dec = m.group(0).replace(",", ""), m.group(0).replace(",", ".", 1).replace(",", "")
    return (f"I can't tell whether “{m.group(0)}” means {whole} or {dec}: the comma is a thousands separator in some countries and a decimal comma "
            f"in others. Nothing was built or changed: write it as {whole} or as {dec}.")


def _norm(message: str) -> str:
    t = " " + message.lower() + " "
    for a, b in (("×", "x"), ("–", "-"), ("—", "-"), ("”", '"'), ("“", '"'), ("’", "'"), ("º", "°")):
        t = t.replace(a, b)
    t = re.sub(r"(?<![\w.,])\.(\d)", r"0.\1", t)                    # ".5 kg"
    t = re.sub(r"(\d),(\d)", r"\1.\2", _GROUPED.sub(lambda m: m.group(0).replace(",", "\x00"), t)).replace("\x00", ",")
    t = inches_to_mm(t)
    t = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)[\s-]*(?:cm|centimet(?:er|re)s?)\b", lambda m: f"{float(m.group(1)) * 10:g} mm", t)
    t = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)[\s-]*(?:m|met(?:er|re)s?)\b", lambda m: f"{float(m.group(1)) * 1000:g} mm", t)
    t = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)[\s-]*(?:ft|feet|foot)\b(?!\s+(?:for|under|of|on)\b)", lambda m: f"{float(m.group(1)) * 304.8:g} mm", t)
    t = re.sub(r"(\d)\s*-\s*(?=mm\b)", r"\1 ", t)                    # "6-mm"
    t = re.sub(r"(\d\s*mm|\d)-(?=[a-z])", r"\1 ", t)                 # "70mm-wide", "6 mm-shaft"
    t = re.sub(r"(\d)(mm\b)", r"\1 \2", t)
    if find(t):     # "80x120x90" are sizes: "x 120" is not a hundred and twenty of them, and a size nobody uses has to be said
        t = re.sub(r"(\d(?:\s*mm)?)\s*x\s*(?=\d)", r"\1 by ", t)
    return t


def _words(recipe: Recipe) -> set[str]:
    own = set(re.findall(r"[a-z][a-z-]*", recipe.own)) | set(re.findall(r"[a-z]+", recipe.name.lower()))
    for s in recipe.sizes:
        own |= set(re.findall(r"[a-z]+", " ".join([s.name, s.label, *s.words, *s.more, *s.less])))
    return own | {w.rstrip("s") for w in own if len(w) > 3}


# Recipes whose longer name wins when a shorter recipe's word starts at the same place ("dice tray" over "dice").
PREFERRED: set[str] = set()


def find(text: str) -> tuple[Recipe, re.Match] | None:
    """The recipe a request names, and where: the one whose own name for the thing comes first in the text ("a funnel
    with a handle" is a funnel); of two that start at the same word, the first in RECIPES."""
    found = [(m.start(), i, recipe, m) for i, recipe in enumerate(RECIPES.values()) for m in [re.search(recipe.subject, text)]
             if m and (recipe.id not in everyday_figures.FIGURES or _ONLY_ASKS.fullmatch(text[:m.start()]) and not _DOES.match(text[m.end():]))]
    # Prefer a specific hook, shaped keychain or belted ball over its shorter generic name.
    return min(found, key=lambda f: (f[0], f[2].id in ("wall_hook", "key_tag", "ball"), f[2].id not in PREFERRED, f[1]))[2:] if found else None


def _pattern(p: str) -> str:
    return p.replace("{N}", N).replace("{M}", M)


def _spent(text: str, m: re.Match, group: int = 1) -> str:
    """The text with the number a rule used (and its unit) struck out, so that no other rule reads it."""
    a, b = m.span(group)
    unit = re.match(_MM, text[b:])
    return text[:a] + "#" + text[b + (unit.end() if unit else 0):]


def _read(recipe: Recipe, text: str, absolute: bool = True) -> tuple[str, dict[str, float], dict[str, float]]:
    """(text with the numbers that were used struck out, sizes given by name, sizes given through what the part is for)."""
    stated: dict[str, float] = {}
    hints: dict[str, float] = {}
    for rid, key, pat in HINTS:
        m = re.search(_pattern(pat), text) if rid == recipe.id and key not in hints else None
        if m:
            hints[key] = float(m.group(1))
            text = _spent(text, m)
    # Reserve explicit wall dimensions before the hose pair's bare "to N" consumes them.
    if recipe.id == "hose_adapter":
        text = _read_named_sizes((recipe.size("wall"),), text, stated)
    for s in recipe.sizes:
        for pat in s.patterns:
            m = re.search(_pattern(pat), text)
            if m and s.name not in stated:
                stated[s.name] = float(m.group(1))
                text = _spent(text, m)
    text = _read_named_sizes(recipe.sizes, text, stated)
    return text, stated, hints


def _read_named_sizes(sizes: tuple[Size, ...], text: str, stated: dict[str, float]) -> str:
    pairs = sorted(((w, s) for s in sizes for w in (*s.words, s.label)), key=lambda x: -len(x[0]))
    for w, s in pairs:
        if s.name in stated:
            continue
        ww = re.escape(w).replace(r"\ ", r"\s+")
        # "70 mm wide", "70 mm in width"; "width 70", "width of 70 mm", "the width to 70"
        m = (re.search(rf"{N}\s*(?:in\s+|of\s+)?{ww}\b(?!\s*(?:of|is|=|:|to)?\s*\d)", text)
             or re.search(rf"\b{ww}\s*(?:of|is|=|:|to|at|be|are)?\s*{N}", text))
        if m:
            stated[s.name] = float(m.group(1))
            text = _spent(text, m)
    return text


def _leftover(text: str) -> list[str]:
    """Numbers no rule used, as they were written (already in mm where they were inches or cm)."""
    return [re.sub(r"\s+", " ", m.group(0)).strip() for m in re.finditer(
        r"(?<![\w.#])\d+(?:\.\d+)?(?:\s*(?:mm\b|%|°|deg(?:rees?)?\b|kg\b|g\b|n\b|lbs?\b))?(?![\w]*d\b)(?!\w)", text)]


def _material(text: str, recipe: Recipe, at: int | None) -> tuple[str, str | None]:
    """("petg", None) when the request names what the part is made of ("in PETG", "a PETG coaster"); a steel leg is not
    the cap's material. Else the recipe's own choice with its reason, else PLA."""
    from .ai import MATERIAL_WORDS

    for w, mid in MATERIAL_WORDS.items():
        if not mid:
            continue
        said = re.search(rf"\b(?:in|of|from|out\s+of|using|make\s+it|made\s+it)\s+(?:\w+\s+)?{re.escape(w)}\b", text)
        named = at is not None and re.search(rf"\b{re.escape(w)}\s+(?:\w+\s+)?$", text[:at])
        if said or named or (at is None and re.search(rf"\b{re.escape(w)}\b", text)):
            return mid, None
    return recipe.material(text) or ("pla", None)


def _in_range(recipe: Recipe, given: dict[str, float]) -> list[str]:
    e = []
    for name, v in given.items():
        s = recipe.size(name)
        # The leg depth is checked by _handle_limits after fitting the full set of sizes.
        hi = s.maximum({})
        if not s.lo <= v <= hi:
            e.append(f"The {s.label} of {_article(recipe.name)} can be {s.lo:g} to {hi:g} {s.unit}; {v:g} {s.unit} was asked for.")
    return e


def _sizes_text(recipe: Recipe, p: dict) -> str:
    return ", ".join(f"{s.label} {p[s.name]:g}{'' if s.unit == '°' else ' '}{s.unit}" for s in recipe.sizes
                     if not (s.name == "flat" and p[s.name] == 0))


def _article(name: str) -> str:
    return ("an " if name[0].lower() in "aeiou" else "a ") + name.lower()


def _spec(recipe: Recipe, p: dict, material: str, tail: list[dict] = ()) -> tuple[list[dict], dict]:
    feats = recipe.build(p) + everyday_words.refit(recipe, p, tail)
    return feats, {"template": "custom", "name": recipe.name, "material": material, "params": {"base_shape": feats[0]["op"]}, "features": feats}


def _unknown(message: str, recipe: Recipe) -> list[str]:
    from .ai import unknown_words

    own = _words(recipe) | {w for m in re.finditer(recipe.subject, message.lower()) for w in re.findall(r"[a-z]+", m[0])}      # "keyring" chose the charm: understood
    return [w for w in unknown_words(message) if w not in own and w.rstrip("s") not in own and w not in _PLAIN
            and not all(part in own or part in _PLAIN for part in w.split("-"))]


_HOW_MANY = (rf"\b({_COUNT})\s+of\s+(?:them|these|those|it)\b", r"\bx\s?(\d+)\b(?!\s*mm)", r"(?<![\w.#])(\d+)\s?x\b(?!\s*\d)", rf"\bset\s+of\s+({_COUNT})\b",
             rf"\b({_COUNT})\s+(?:pieces|pcs|copies|times|off)\b", r"\b(?:qty|quantity)\s*:?\s*(\d+)\b")


def _counts(recipe: Recipe, text: str, at: re.Match | None) -> tuple[str, list[str]]:
    """Numbers that count things: how many are wanted ("four coasters", "4 of them") and how many screws."""
    notes = []
    many: list[int | None] = []
    if at is not None:
        m = re.search(rf"\b({_COUNT})\s+(?:[a-z-]+\s+){{0,2}}$", text[:at.start()])
        n = (_COUNTS.get(m.group(1)) if not m.group(1).isdigit() else int(m.group(1))) if m else None
        if m and (n is None or n != 1) and not re.match(_MM, text[m.end(1):]):
            many.append(n or None)
            text = text[:m.start(1)] + " " + text[m.end(1):]
        for pat in _HOW_MANY:
            m = re.search(pat, text)
            if m:
                many.append(_COUNTS.get(m.group(1)) or (int(m.group(1)) if m.group(1).isdigit() else None))
                text = text[:m.start()] + " " + text[m.end():]
    if many:
        n = next((x for x in many if x), None)
        notes.append(f"This is one {recipe.name.lower()}: FORGE builds one part per request. Print it " + (f"{n} times." if n else "as often as you need."))
    m = re.search(rf"\b({_COUNT})\s+(?:mounting\s+|screw\s+|pilot\s+)?(?:holes?|screws?)\b", text)
    if m and not re.match(_MM, text[m.end(1):]):
        n = _COUNTS.get(m.group(1)) if not m.group(1).isdigit() else int(m.group(1))
        have = SCREWS.get(recipe.id)
        string_holes = recipe.id in ("mask", "mask_charm") and n == 2 and re.fullmatch(r"\w+\s+holes", m[0])
        if n and n != have and not string_holes:
            notes.append(f"Not used: {m.group(1)} screws — " + (f"this {recipe.name.lower()} is made with {have}." if have else
                                                                  f"a {recipe.name.lower()} has no screws."))
        text = text[:m.start(1)] + " " + text[m.end(1):]
    return text, notes


_LOAD_UNIT = re.compile(r"(?<![a-z])(?:kgs?|kilos?|kilograms?|lbs?|pounds?|newtons?|n|g|grams?)\b")
_LOAD_NUMBER = re.compile(_NUM + r"\s*$")
_NEWTONS = {"k": G, "l": 0.45359237 * G, "p": 0.45359237 * G, "n": 1.0, "g": G / 1000}   # a pound is a mass here, like a kilogram


_MANY = {w: n for n, w in enumerate("two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), 2)} | {
    "a dozen": 12, "dozen": 12, "a couple of": 2, "a couple": 2, "a pair of": 2, "both": 2}
_MANY_WORDS = "|".join(sorted(_MANY, key=len, reverse=True))
_HANGERS = r"(?:hooks?|pegs?|hangers?|shelves|brackets?|screws?|holes?|arms?|slots?)"          # of the part itself: their number says nothing about the load
_ONE_TOTAL = "Please give the total weight as one number, for example 12 kg."


_ABOUT = r"(?:\s+(?:about|around|approximately|approx\.?|roughly|nearly|almost|over|under|only|just|maybe|at most|at least|up to|some))?"
_ROUGHLY = r"(?:(?:about|around|approximately|approx\.?|roughly|nearly|almost|over|under|only|just|maybe|at most|at least|up to)\s+)?"
_NUMBER_WORD = rf"(?:{_MANY_WORDS}|thirty|forty|fifty|sixty|seventy|eighty|ninety|a hundred|hundred|a thousand|thousand|dozens|[2-9]|[1-9]\d+)"
_SOME = r"(?:a few|few|several|many|multiple|some|a bunch of|a lot of|lots of|all (?:the|my|of my)|various|different)"


_JOINS = "with|and|on|at|in|for|from|to|using|that|of|or|if|when|while|plus|without|by|near|over|under|attached|held|mounted|hung|hanging|it|is|which|screwed|but|then|against|off|via|per|each|worth"


_AS_SIZE = re.compile(rf"\b(?:[\w-]+\s+){{0,2}}{_HANGERS}\b|(?<![\w.])\d+(?:\.\d+)?\s*(?:mm|cm|in|inch(?:es)?|%|°|degrees|x\s*\d+(?:\.\d+)?\s*mm)(?![a-z])|\b(?:safety factor|factor of safety)(?: of)?\s*\d+(?:\.\d+)?")
_MORE = rf"(?<![\w.]){_NUMBER_WORD}\b|\b{_SOME}\s|\b(?:plus|another|more|extra|multiplied|times|twice|sets?|packs?|groups?|piles?|rows?)\b|[x×*]\s*\d"


def times(text: str, a: int, b: int) -> tuple[int, int]:
    """How many things of that weight a request names, and where the count starts: "two 5 kg bags" and "7 bags of 5 kg each".
    The weight stands at text[a:b]. ValueError when the request has several and their number or their total is not plain."""
    before, after = text[:a], text[b:]
    if (re.match(r"[\s,]*(?:in )?(?:total|altogether|(?:all )?together|combined|collectively|jointly|as a (?:group|set|whole)|in aggregate|in sum|all told|all up|overall|in all|between (?:them|the)|for (?:all|both|the lot))\b", after)
            or re.search(r"\b(?:total(?:ling)?|combined|together|altogether|overall)(?: weight)?(?: of| is| at)?" + _ABOUT + r"\s+$", before)):
        return 1, a
    each = re.match(r"\s*(?:each|apiece|per (?:bag|item|piece|box|one)|a piece)\b", after) or re.search(r"\beach(?:\s+(?:of|weighing|at|is|are))?" + _ABOUT + r"\s+$", before)
    m = re.search(rf"(?<![\w-])({_MANY_WORDS})" + _ABOUT + r"\s+$", before)
    if not (m and re.match(r"\s*(?:[a-z-]+\s+){0,3}[a-z]+s\b", after)):
        link = r"\s+(?:of|weighing|at|that weigh|which weigh|that are|with|is|are)\b"
        link = rf"(?:,|\s+each\b|{link})*" if each else rf"(?:{link})+"
        m = re.search(rf"(?<![\w.-])({_MANY_WORDS}|[2-9]|[1-9]\d)\s+(?!(?:[a-z-]+\s+)?{_HANGERS}\b)(?:[a-z-]+\s+){{0,2}}[a-z]+s{link}{_ABOUT}\s*$", before)
    if m and not re.search(rf"(?<!\w)(?:{_NUMBER_WORD}|{_SOME})(?:[\s-]+|\s+and\s+)$", before[:m.start()]):      # not the "one" of "twenty-one" or the "dozen" of "two dozen"
        if re.search(_MORE, _AS_SIZE.sub(" ; ", before[:m.start()] + " ; " + after)):
            raise ValueError(_ONE_TOTAL)                    # "two bags each weighing 3 kg plus one more", "three sets of two 4 kg bags"
        if re.search(rf"\b(?:split|shared|spread|divided|across|between)\b[^.;]*\b(?:both|{_NUMBER_WORD})\s+(?:[a-z]+\s+)?(?:hooks|brackets|shelves|pegs|arms|racks)\b", after):
            raise ValueError(_ONE_TOTAL)                    # "four 4 kg bags split across two hooks": this one's share isn't said
        return (_MANY.get(m[1]) or int(m[1])), m.start()
    # What is left may still mean several: a count that wasn't read, "each", or things in the plural that weigh that much.
    part = rf"\b(?:[\w-]+\s+){{0,2}}{_HANGERS}\b"
    rest, behind = re.sub(part, " ; ", before), re.sub(part, " ; ", after)
    if re.match(r"\s*(?:[a-z-]+\s*){0,3}[\s,(]*(?:[x×*]\s*\d|multiplied|times\b|doubled|tripled|plus\b|and (?:another|one more|two more)|(?:and\s+)?" + _NUMBER_WORD + r"\s+(?:of (?:them|those|these)|more|times)\b)", after):
        raise ValueError(_ONE_TOTAL)
    things = rf"(?<![\w.]){_NUMBER_WORD}\s+(?:[a-z-]+\s+){{0,2}}[a-z]+s\b|\b{_SOME}\s"
    if (re.search(rf"(?:(?<![\w.])(?:{_SOME}|{_NUMBER_WORD}|[a-z]+teen|[a-z]+ty(?:[\s-]+one)?)\s+(?:[a-z]+\s+){{0,2}}|\d\s*[x×*]\s*|\btimes\s+){_ROUGHLY}$", rest)
            or re.search(r"\b(?!(?:is|was|this|its|as|holds|supports|carries|takes|weighs|needs|lets|kilos|pounds|clothes|glass|always|headphones|earphones|glasses|scissors|pliers|goggles|binoculars)\b)[a-z]+s(?:\s+(?:of|weighing|at|that weigh|which weigh|that are))+" + _ABOUT + r"\s+$", rest)
            or re.match(r"\s*(?:(?!(?:%s)\b)[a-z-]+\s+){0,2}(?!(?:%s|is|as|its|this|plus|across|always|holds|less|units|lbs|kgs|headphones|earphones|glasses|scissors|pliers|goggles|binoculars|clothes)\b|%s\b)(?![a-z]*(?:ways|wards|doors|times)\b)[a-z-]+s\b" % (_JOINS, _JOINS, _HANGERS), after)      # "a stack of 4 kg bags", not "5 kg of books"
            or re.match(rf"[\s,]*(?:[a-z-]+\s+){{0,3}}?(?:[x×*]\s*\d|(?:times\s+)?{_NUMBER_WORD}\s+(?:of (?:them|those|these)|times)\b)", after)        # "4 kg bags x 3", "…, three of them"
            or re.search(rf"(?:{things})[^.;]*,\s*{_ROUGHLY}$", rest)
            or re.search(r"\b(?:each|apiece|per (?:bag|item|piece|box|one))\b", text) and (re.search(things + r"|\b(?!(?:this|its|is|as|holds|supports|these|those|kgs|lbs|grams|newtons|kilos|pounds|mounts)\b)[a-z]{3,}s\b", rest + " | " + behind))):
        raise ValueError(_ONE_TOTAL)
    return 1, a


def one_load(text: str, a: int, b: int) -> tuple[int, int]:
    """`times`, for a question about the open part: ValueError also when it names more than one weight."""
    units = [u for u in _LOAD_UNIT.finditer(text) if re.search(r"\d\s*$", text[:u.start()])]
    if len(units) > 1 or _TWO_LOADS.search(text):
        raise ValueError(_ONE_TOTAL)
    places = r"(?:side|end|arm|leg|half|corner|edge|tip|face|hand|hook|peg|prong|slot|pocket|shelf|hole|spot|one)s?\b"
    # "6 kg total across both sides", "a total of 6 kg"; "5 hooks total" counts hooks
    for_all = (re.match(r"\s*,?\s*(?:in\s+)?(?:total|altogether|all together|all|combined|overall)\b", text[b:]) or re.search(r"\b(?:total|combined|overall)\b(?:\s+(?:load|weight))?(?:\s+of)?\s*$", text[:a]))
    shared = for_all or re.search(r"\b(?:spread|shared|split|evenly|together|between|across)\b", text)       # "4 kg spread over both arms", but not "2 kg per side, evenly"
    if not for_all and re.match(r"\s*an?\s+" + places, text[b:]):
        raise ValueError(_ONE_TOTAL)                             # "2 kg a hook"
    for share, which in ((for_all, "per|each|every|either"), (shared, "both")):
        if not share and (re.match(rf"\s*(?:[a-z]+\s+){{0,4}}?(?:(?:on|at|in|from|off|to|for|over|per)\s+)?(?:{which})(?:\s+(?:one\s+)?of)?(?:\s+(?:the|its|my))?\s+(?:[a-z0-9]+\s+){{0,2}}?" + places, text[b:])
                          or re.search(rf"\b(?:{which})\s+(?:[a-z]+\s+)?" + places + r"[^.;]{0,20}$", text[:a])):
            raise ValueError(_ONE_TOTAL)                         # "3 kg on each side"
    if not for_all and re.match(r"\s*(?:,|and|plus|\+|,\s*and)\s+(?:also\s+)?(?:an?|my|some)\s+(?!safety|factor|half|bit|little|few)[a-z]+", text[b:]):
        raise ValueError(_ONE_TOTAL)                             # "three bags weighing 2 kg and a coat"
    counted = r"(?:\s+(?:each|apiece|in all|in sum|all told|per (?:bag|item|piece|box|one)|(?:in\s+)?(?:total|altogether|combined|overall)|(?:all )?together))?"
    things = r"(?:\s+(?:of\s+)?(?:[a-z-]+\s+)?(?!(?:this|is|as|its|always|across|units|plus|and|with|without|for|on|at|in|to)\b)[a-z-]+)?"
    if not re.match(r"\s+of\b", text[b:]) and re.match(things + counted + r"\s*(?:,\s*and|and|plus|\+)\s+(?:groceries|books|clothes|shoes|towels|coats|bags|tools|plants|jackets|boxes|keys|toys|dishes|pans|pots)\b", text[b:]):
        raise ValueError(_ONE_TOTAL)                             # "two 3 kg bags and groceries"
    if re.match(things + counted + r"\s*(?:,|and|plus|\+|,\s*and|as well as|along with|together with)\s+(?:also\s+)?(?:an?|my|some|another|the|one|two|three|four)\s+(?!safety|factor|half|bit|little|few|more\b|of\b|on\b|in\b|at\b|per\b|for\b|(?:load|force|weight|result|answer|material)\b)[a-z]+", text[b:]):
        raise ValueError(_ONE_TOTAL)                             # "two bags weighing 3 kg each and a coat", "4 kg in total plus a coat"
    n, at = times(text, a, b)
    if n == 1 and not for_all and re.search(r"\b(?:each|apiece)\b", text[b:]):
        raise ValueError(_ONE_TOTAL)                             # "will it hold 2 kg each?": how many?
    return n, at


def _load(text: str) -> tuple[str, float | None, str]:
    """(text with the load struck out, the load in newtons, the load as it was written)."""
    units = [u for u in _LOAD_UNIT.finditer(text) if re.search(r"[\d¼-¾⅐-⅞]\s*$", text[:u.start()])]   # not "a few kilos" or "rock n roll"
    if not units:
        return text, None, ""
    unit = units[0]
    number = _LOAD_NUMBER.search(text, 0, unit.start())
    # A decimal after a fraction bar, sign or another digit is only part of the quantity.
    if len(units) != 1 or not number or re.search(r"(?:[\d./⁄+−–\-×*^¼-¾⅐-⅞]|\d\s*(?:by|x|to|or|and))\s*$", text[:number.start()]):
        raise ValueError("Please give one load as a decimal number with its unit, for example 2.5 kg.")
    a, b = number.start(), unit.end()
    value, said = float(number.group(1)), re.sub(r"\s+", " ", text[a:b])
    n, a = times(text, a, b)
    if n != 1:                                                       # "two 5 kg bags" weigh 10 kg
        value *= n
        said = f"{value:g} {unit.group()}"
    return text[:a] + "#" + text[b:], value * _NEWTONS[unit.group()[0]], said


# ---- a word that makes it another thing
_DESCRIBES = set("""red blue green black white grey gray yellow orange pink purple brown gold silver clear transparent cute pretty cool modern minimalist
    minimal sleek tiny huge mini cheap fancy round square flat rectangular curved heavy light slim narrow low thin double single extra spare second
    printed printable parametric adjustable removable desktop""".split())
_ADJECTIVE = re.compile(r"\w(?:y|ed|ful|able|ible|ous|ive|less|proof)$")


# things hung on a hook or kept in a holder at home, light enough for one: named before the thing ("plant hook") they say what
# it is for and change nothing. Heavy or unknown things (a bike, a TV) are not here, so those requests ask.
HELD = set("""plant plants planter flower flowers basket baskets mug mugs cup cups broom brooms mop mops tool tools bag bags coat coats towel towels key keys
    hat hats cap caps umbrella umbrellas apron aprons belt belts scarf scarves tie ties necklace necklaces jewelry jewellery lantern lamp light lights pan pans
    utensil utensils ladle spatula cable cables cord cords charger headphone headphones headset mask masks leash lead calendar clothes shirt shirts jacket jackets
    robe robes hanger hangers helmet helmets glasses sunglasses remote controller watch purse handbag backpack rucksack hose garden kitchen bathroom closet wardrobe
    entryway hallway shed makeup paintbrush brush brushes pencil pen pens marker crayon scissors toothbrush cutlery spoon spoons""".split())
# makers and lines of phones, tablets and headphones: one before the device says whose it is, and no recipe is fitted to a model
MAKERS = set("""samsung galaxy apple google pixel xiaomi redmi huawei honor oneplus nokia motorola moto sony lg oppo realme vivo lenovo asus amazon fire kobo
    fairphone nothing microsoft surface android ios bose sennheiser beats jbl akg audio-technica steelseries logitech razer hyperx corsair jabra anker""".split())
DEVICE_RECIPES = ("phone_stand", "headphone_stand", "desk_hook")


def _named_for(text: str, recipe: Recipe, at: re.Match) -> tuple[list[str], str]:
    """Words right before the thing's name that say what it is for or whose device it is ("plant hook", "samsung galaxy
    phone stand"), and the text without them. They are not used, and the reply says so."""
    own, got, head = _words(recipe), [], text[:at.start()]
    for _ in range(3):
        m = re.search(r"([a-z][a-z'-]*)\s+$", head)
        w = m.group(1) if m else ""
        if not m or w in own or w.rstrip("s") in own or not (w in HELD or (recipe.id in DEVICE_RECIPES and w in MAKERS)):
            break
        got.insert(0, w)
        head = head[:m.start()] + " "
    return got, head + text[at.start():]


def _fine(w: str, own: set[str]) -> bool:
    from .ai import MATERIAL_WORDS

    return (w in own or w.rstrip("s") in own or w in _PLAIN or w in _DESCRIBES or w in _SHAPES or w in MATERIAL_WORDS or w in _COUNTS
            or bool(_ADJECTIVE.search(w)) or len(w) < 2)


def _other_thing(text: str, recipe: Recipe, at: re.Match) -> str | None:
    """The phrase that names something else than the recipe's thing, when a word right beside the thing's name is one no
    rule here knows as describing it: "fish hook", "crochet hook", "hook rack", "hook and loop tape". An adjective
    ("sturdy", "rounded") and the recipe's own words ("coat", "wall") describe; an unknown noun names another thing."""
    own = _words(recipe)
    name = at.group(0).strip()
    before = re.search(r"([a-z][a-z'-]*)\s+$", text[:at.start()])
    if before and not _fine(before.group(1), own):
        return f"{before.group(1)} {name}"
    rest = text[at.end():]
    both = re.match(r"\s*(?:and|&|\+|or|n)\s+(?:an?\s+|the\s+|my\s+|some\s+)?([a-z][a-z'-]*)(?:\s+([a-z][a-z'-]*))?", rest)
    sizes = {w for s in recipe.sizes for w in " ".join((*s.words, *s.more, *s.less, s.label)).split()}
    if both and both.group(1) not in sizes and not _fine(both.group(1), own):
        return (name + " " + re.sub(r"\s+", " ", both.group(0).strip())).strip()
    after = re.match(r"\s+([a-z][a-z'-]*)\b(?!\s*\d)", rest)
    if after and not _fine(after.group(1), own):
        return f"{name} {after.group(1)}"
    return None


# things a request may name that FORGE has no recipe for, each with what it has instead
NOT_MADE_YET = (
    (r"\blaptop\s+(?:stand|riser|holder|dock)|\b(?:stand|riser)\s+for\s+(?:my\s+|an?\s+|the\s+)?(?:[\w.#\"-]+\s+){0,3}?(?:laptop|notebook|macbook)\b",
     "A laptop stand has to carry 1 to 3 kg on two side frames joined by bars: several parts, larger than most print beds. FORGE has no recipe "
     "for one. Its one-piece stand holds a phone or a tablet: say “a tablet stand”."),
    (r"\bmonitor\s+(?:stand|riser|arm)|\b(?:stand|riser)\s+for\s+(?:my\s+|an?\s+|the\s+)?(?:[\w.#\"-]+\s+){0,3}?(?:monitor|screen|tv|television)\b",
     "A monitor stand is wider than most print beds and carries several kilograms: FORGE has no recipe for one. For a shelf under it, "
     "say “a mounting plate 300 x 200 x 5 mm” or “a shelf L-bracket”."),
    (r"\bdoor[\s-]?(?:knobs?|handles?|levers?)\b",
     "A door knob or handle turns a latch through a square spindle and is clamped through the door: FORGE has no recipe for one. "
     "Its knob pushes onto a round or D-shaped shaft (a cooker, an amplifier): say “a knob for a 6 mm shaft”."),
    (r"\b(?:cabinet|cupboard|drawer)\s+knobs?\b",
     "A cabinet knob is held by a screw from behind the door: FORGE's knob fits a shaft instead and has no recipe for that one. "
     "A handle held by two screws from behind is made: say “a drawer handle with 96 mm hole spacing”."),
)


def declined(text: str) -> str | None:
    return next((why for pat, why in NOT_MADE_YET if re.search(pat, text)), None)


_CLAUSE = re.compile(r"\b(without|with|plus|including|includes?|has|having|featuring|and(?=\s+(?:an?|some|two|three|four|five|six|\d+)\s+[a-z]))\b")
_CLAUSE_END = re.compile(r"[,.;:()]|\s(?:for|to|that|which|so|on|in|at|under|from|because|when|if)\s")


# what a recipe has besides its sizes, as a request may ask for it: (pattern, what to say; "" when the notes already say it)
HAS = {"phone_stand": ((r"\b(?:cable|charg\w*|cord|wire)\b", f"the lip has a {NOTCH:g} mm gap for a charging cable; no other opening is made"),),
       "cup_holder": ((r"\bhandle\b", f"the cup has a {_CH['slot']:g} mm gap at the front for a mug's handle"),),
       "knob": ((r"\b(?:set[\s-]?screw|round|d[\s-]?shap\w*|flat|pointer|grips?|scallop\w*)\b", ""),),
       "coaster": ((r"\b(?:raised|rim|lip|edge|recess)\b", ""),),
       "hose_adapter": ((r"\bbarb\w*\b", ""),),
       "leg_cap": ((r"\b(?:ribs?|grip)\b", ""),)}
_SCREWED = re.compile(r"^(?:with|has|having|plus|including|and)\s+(?:an?\s+|some\s+)?(?:(?:mounting|screw|pilot|fixing)\s+)?(?:holes?|screws?)\s*$")
_VAGUE_SIZE = {"small": -1, "smaller": -1, "tiny": -1, "mini": -1, "little": -1, "compact": -1, "narrow": -1, "short": -1, "low": -1, "thin": -1, "slim": -1,
               "shallow": -1, "large": 1, "larger": 1, "big": 1, "bigger": 1, "huge": 1, "giant": 1, "oversized": 1, "wide": 1, "tall": 1, "high": 1, "thick": 1,
               "long": 1, "deep": 1, "chunky": 1, "xl": 1}
_VAGUE_LOAD = ("heavy-duty", "heavy duty", "strong", "sturdy", "robust", "tough", "rugged", "beefy", "solid", "stiff", "reinforced")


def _vague(recipe: Recipe, text: str, stated: set, loaded: bool) -> tuple[list[str], bool]:
    """"a small phone stand", "a strong hook": a word for a size or a strength with no number changes nothing, and the
    reply says so in one line. `text` is the request after reading, with every number a rule used struck out as "#"."""
    def said(words) -> list[str]:
        return [w for w in words if re.search(rf"(?<!#)(?<!# )\b{re.escape(w)}\b(?!\s*(?:of\s+|is\s+|to\s+|=\s*|:\s*)?#)", text)]

    out, sizes = [], said(_VAGUE_SIZE)
    if sizes:
        w = sizes[0]
        s = next((s for s in recipe.sizes if w in (*s.words, *s.more, *s.less) and s.name not in stated), None) \
            or next((s for s in recipe.sizes if s.name == PRIMARY.get(recipe.id) and s.name not in stated), None) \
            or next((s for s in recipe.sizes if s.name not in stated), recipe.sizes[0])
        eg = min(s.hi, max(s.lo, float(f"{s.default * (1.25 if _VAGUE_SIZE[w] > 0 else 0.8):.2g}")))
        out.append("No size given for " + ", ".join(f"“{x}”" for x in sizes) + ": " + ("the sizes you did not give are" if stated else "every size is")
                   + f" FORGE's default. Say a number, e.g. “{s.label} {eg:g} {s.unit}”.")
    strong = [w for w in said(_VAGUE_LOAD) if not (w == "heavy duty" and "heavy-duty" in text)]
    if strong and not loaded:
        words = ", ".join(f"“{x}”" for x in strong)
        out.append(f"No load given for {words}: nothing was made stronger. Say what it must carry, e.g. “for 5 kg”."
                   if recipe.id in ("desk_hook", "wall_hook") else f"Not used: {words} — nothing about it was made stronger.")
    return out, bool(sizes)


_SHAPES = set("square squared rectangular rectangle oval elliptical hexagonal hex hexagon triangular triangle octagonal octagon star heart round circular "
              "cylindrical conical tapered spherical ball".split())
ROUND = ("coaster", "pen_holder", "cup_holder", "funnel", "furniture_foot", "leg_cap", "hose_adapter", "knob")   # turned shapes
_ROUND_WORDS = {"round", "circular", "cylindrical"}


def _shapes(recipe: Recipe, text: str) -> list[str]:
    """Shape words a request says of the part that the recipe's one shape is not: "a square coaster", "a heart-shaped
    knob". A shape said of something the recipe knows ("round shaft") or its own shape ("a round coaster") is fine."""
    own, out = _words(recipe), []
    for m in re.finditer(r"\b([a-z]+)(?:[\s-]shaped)?\b", text):
        w, shaped = m.group(1), m.group(0) != m.group(1)
        if not (w in _SHAPES or (shaped and w not in own and len(w) > 1)) or (w in _ROUND_WORDS and recipe.id in ROUND):
            continue
        after = re.match(r"\s+([a-z]+)", text[m.end():])
        if w in own and not shaped or (after and w in own and after.group(1) in own):
            continue
        if recipe.id == "funnel" and w in ("conical", "tapered"):
            continue
        out.append(m.group(0))
    return out


def _not_made(recipe: Recipe, text: str) -> tuple[list[str], set[str]]:
    """What the request says the part has ("with a lid", "with two hooks") or lacks ("without a rim") that the recipe
    does not do, each as it was written, and the words in them. `text` is the request after reading: a clause whose
    number was used for a size ("with 3 mm walls") has a "#" in it and is not one of these."""
    from .ai import MATERIAL_WORDS

    own, said, words = _words(recipe), [], set()
    plain = {w for s in recipe.sizes for w in re.findall(r"[a-z]+", " ".join((s.name, s.label, *s.words)))} | set(_VAGUE_SIZE) | set(_VAGUE_LOAD)
    marks = list(_CLAUSE.finditer(text))
    for i, m in enumerate(marks):
        whole = text[m.start():marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        clause = _CLAUSE_END.split(whole)[0].strip()
        got = re.findall(r"[a-z][a-z'-]*", clause)[1:]
        content = [w for w in got if w not in _PLAIN and w not in _COUNTS]
        if m.group(1) == "without" or all(w in MATERIAL_WORDS for w in content):   # else "with a rubber tip": the material is part of the feature
            content = [w for w in content if w not in MATERIAL_WORDS]
        if "#" in clause or not content:
            continue
        foreign = [w for w in content if not (w in own or w.rstrip("s") in own)]
        if m.group(1) != "without":
            has = next((what for pat, what in HAS.get(recipe.id, ()) if re.search(pat, whole)), None)
            if has is not None and not foreign:
                if has:
                    said.append(re.sub(r"\s+", " ", clause) + "\x00" + has)
                continue
            if recipe.id in SCREWS and _SCREWED.match(re.sub(r"\s+", " ", clause)):
                continue
            if not foreign and any(not (w in plain or w.rstrip("s") in plain) for w in content):
                foreign = content   # the recipe's own words, but neither a size nor something it has: "with cable slot"
        several = any((_COUNTS.get(w) or 0) >= 2 for w in got) or re.search(r"(?<![\w.#])(?:[2-9]|\d\d+)\b(?!\s*(?:mm|°|%))", clause)
        if (m.group(1) == "without") != bool(foreign) or several:
            said.append(re.sub(r"\s+", " ", clause))
            words |= set(got)
    return said, words


_NEED = re.compile(
    r"^\s*(?:please\s+)?(?:(?:i|we)\s+(?:need|want|would\s+like)\s+|i'd\s+like\s+|(?:can|could)\s+(?:i|you)\s+(?:have|get|make|give)\s+(?:me\s+)?|"
    r"(?:make|build|design|create|print|give)\s+(?:me\s+)?)?(?:something|some\s+thing|a\s+thing|a\s+(?:good\s+|simple\s+)?way|some\s+way|somewhere|a\s+place|"
    r"anything)\s+(?:(?:for|to|that\s+(?:can\s+|will\s+|lets\s+me\s+)?)\s*)?"
    r"(hold|holds|holding|hang|hangs|hanging|prop|props|propping|put|keep|keeps|keeping|stand|rest|store|stop|stops|stopping)\s+(?:up\s+)?")
_NO_PART_FOR = "FORGE's rules don't know a part for “{what}”. Would a hook or a stand work?"


def _need(text: str) -> tuple[str, str, str]:
    """"something to hang my coat", "a way to prop up my phone": the request names no part, only what it has to hold.
    (the request with a part's name in its place, what was read as what, why not) — the name only where the thing held
    is one a recipe's own words for a request already know; any other thing (a TV, a bike) gets the reason instead."""
    m = _NEED.search(text)
    if not m or declined(text):
        return text, "", ""
    verb, rest = m.group(1), text[m.end():]
    if re.fullmatch(r"(?:my |some )?(?:things?|stuff|something|whatever)[?.! ]*", rest):
        return text, "", "What should it hold, and where? For example, try “a hook for my coat”."
    what = re.sub(r"\s+", " ", text[m.start(1):]).strip(" .!")
    door = re.match(r"(?:my|the|an?|our)\s+(?:[a-z]+\s+)?doors?\b", rest)
    if door:
        opened = re.search(r"\bopen\b", rest)
        if verb.startswith("stop") or (opened and not verb.startswith(("hang", "stand", "rest", "store", "put"))):
            tail = rest[door.end():]
            tail = re.sub(r"\b(?:open|from\s+(?:closing|slamming|shutting))\b", " ", tail)
            return " a door stop " + tail, f"Read “{what}” as a door stop.", ""
        return text, "", _NO_PART_FOR.format(what=what)
    heads = []
    if verb.startswith("hang"):
        heads.append((" a hook to hang ", rest))
    else:
        heads += [(" a stand for ", rest), (" a holder for ", rest)]
        thing = re.match(r"(?:my|the|an?|our|some|your)?\s*((?:[a-z-]+\s+){0,2}[a-z-]+)", rest)
        words = thing.group(1).split() if thing else []
        heads += [(f" a {' '.join(words[:k])} holder ", rest[thing.end(1):] if k == len(words) else " " + " ".join(words[k:]) + rest[thing.end(1):])
                  for k in range(1, len(words) + 1)]
    for head, tail in heads:
        new = head + tail
        if declined(new):
            return new, "", ""
        got = find(new)
        if not got:
            continue
        recipe, at = got
        bare = BARE.get(recipe.id)
        bare = bool(bare and re.search(bare[0], at.group(0).strip())) and not set(re.findall(r"[a-z]+", tail)[:3]) & HELD   # "a hook", for a thing no rule knows
        inside = at.end() <= len(head) + 1 if head.endswith(" holder ") else at.start() <= 4
        if inside and not bare and not _other_thing(new, recipe, at):
            return new, f"Read “{what}” as {_article(recipe.name)}.", ""
    return text, "", _NO_PART_FOR.format(what=what)


def _refusal(current: dict | None, reason: str) -> Any:
    from . import ai

    return ai._refuse("clarify", current, reason)


_SAYS = re.compile(r"\b(?:says?|saying|reads|engraved with|labell?ed)\s+[\"“”']*([^,;\"“”]{1,60})", re.I)


def _wording(message: str) -> str:
    """The words a request wants written on a part that takes none: "a mug that says dad"."""
    quoted = re.search(r"\b(?:says?|saying|reads|engraved with|labell?ed)\s*:?\s+(?:\"([^\"]+)\"|“([^”]+)”|'([^']+)')", message, re.I)
    if quoted:
        return next(g for g in quoted.groups() if g).strip()
    m = _SAYS.search(message)
    return re.split(r"\s+(?:in (?:pla|petg|abs|nylon|tpu)\b|\d|and (?:is|has|with)\b|on (?:it|the)\b)", m[1], maxsplit=1, flags=re.I)[0].strip(" .!?'") if m else ""


def _problems(recipe: Recipe, message: str, text: str, rest: list[str], lost: tuple[list[str], set[str]], load: str) -> list[str]:
    """What the request said that was not done, in the reader's words for it. Said first in the reply."""
    out = []
    gone = [c for c in lost[0] if "\x00" not in c]
    if gone:
        out.append("Not made: " + ", ".join(f"“{c}”" for c in gone) + f" — FORGE's {recipe.name.lower()} is one fixed shape, "
                   "built here as it always is.")
    out += [f"“{c}”: {has}." for c, has in (x.split("\x00") for x in lost[0] if "\x00" in x)]
    if load:
        out.append(f"Not used: {load} — FORGE has no estimate of what a {recipe.name.lower()} carries. "
                   f"Ask “will it hold {load}?” for the finite-element check.")
    if rest:
        out.append("Not used: " + ", ".join(rest) + f" — I couldn't tell which size of the {recipe.name.lower()} "
                   + ("that is" if len(rest) == 1 else "those are") + ". Say it with its name: " + ", ".join(s.label for s in recipe.sizes) + ".")
    words = _wording(message)
    if words:
        out.insert(0, f"The words “{words}” are not on it: FORGE puts raised letters on flat things like a sign, a name tag, a coaster or a heart. Say e.g. “a sign that says {words}”.")
    ignored = [w for w in _unknown(message, recipe) if w not in lost[1] and w not in words.lower().split()]
    if ignored:
        out.append("Not understood, so ignored: " + ", ".join(ignored[:8]) + ("…" if len(ignored) > 8 else "") + ".")
    return out


def make(message: str, current: dict | None = None) -> "Any | None":
    """The request as a new everyday object: an Interpretation with the part's spec, or with the reasons it can't be
    made as asked, or the question when a word beside the thing's name makes it something else. None when the request
    names none of them."""
    from . import ai, refusals

    unsafe = _unsafe_use(message, current)
    if unsafe:
        return unsafe
    lettering = everyday_text.request(message, current)
    if lettering is not None:
        return lettering
    words = _wording(message)
    text, need, no_part = _need(_norm(re.sub(rf"([\"“']){re.escape(words)}(?=[\"”'])", r"\1 ", message) if words else message))     # the number in “Class of 2026” is no size
    why_not = declined(text) or no_part
    if why_not:
        return _refusal(current, why_not)
    found = find(text)
    if found is None:
        return None
    if _unclear_number(message):
        return _refusal(current, _unclear_number(message))
    recipe, at = found
    recipe = _called(recipe, at.group(0))
    if recipe.id == "jar_lid" and "jar" not in text and (current is not None or re.search(r"\blid\s+(?:for|on|to)\b.*\b(?:enclosure|box|case|bin|project|housing|container|electronics|pi|arduino)\b", text)):
        return None      # the lid of what is open, or of a box: not a round one
    if recipe.id in everyday_text.TEXT:
        # Only the literal reader above may supply the wording, never an example.
        return None
    named_for, text = _named_for(text, recipe, at)
    at = re.search(recipe.subject, text)
    second = next((r for r in RECIPES.values() if r.id != recipe.id for m in [re.search(r.subject, text)]
                   if m and (m.start() >= at.end() or m.end() <= at.start())
                   and re.search(r"\b(?:and|plus)\b|[,&+]", text[min(at.end(), m.end()):max(at.start(), m.start())])), None)
    if second:
        return _refusal(current, f"That names two things, {_article(recipe.name)} and {_article(second.name)}: nothing was built. FORGE builds one part "
                                 "per request: ask for them one after the other.")
    other = _other_thing(text, recipe, at)
    if other:
        return _refusal(current, f"FORGE's rules don't know “{other}”: nothing was built. They know {_article(recipe.name)}: "
                                 f"say “{recipe.example}” if that is what you want.")
    assumptions: list[str] = [need] if need else []
    if recipe.id == "key_tag" and re.search(r"\b(?:shaped like|in the shape of)\b", text):
        assumptions.append("The requested shape was not made. This is a plain tag.")
    if named_for:
        said = " ".join(named_for)
        assumptions.append(f"Not used: “{said}” — this is FORGE's general {recipe.name.lower()}, " + (
            "not fitted to any model: check its sizes against yours." if any(w in MAKERS and w not in HELD for w in named_for) else
            "not sized for that" + (": say the load, e.g. “for 3 kg”." if recipe.id in ("desk_hook", "wall_hook") else ".")))
    p = recipe.defaults()
    for pattern, other_sizes, note in recipe.variants:
        if re.search(pattern, text):
            p.update({k: float(v) for k, v in other_sizes.items()})
            assumptions.append(note)
    bare = BARE.get(recipe.id)
    if bare and re.search(bare[0], at.group(0).strip()):
        assumptions.append(bare[1])
    try:
        text, load_n, load = _load(text)
    except ValueError as exc:
        return _refusal(current, str(exc))
    text, counted = _counts(recipe, text, re.search(recipe.subject, text))
    if recipe.id == "pen_holder":           # "for 4 toothbrushes" counts what goes in it: not a size
        held = re.search(rf"\bfor\s+(?:my\s+|the\s+|our\s+)?({_COUNT})\s+((?:[a-z]+\s+)?(?:toothbrushes|brushes|pens|pencils|markers|utensils|tools))\b", text)
        if held:
            text = text[:held.start(1)] + " " + text[held.end(1):]
            counted.append(f"It is one open cup for all {held[1]} {held[2]}, without a slot for each. FORGE did not check that they fit.")
    load_said = load if len(load) <= 24 else load[:12] + "…" + load[-8:]
    at_tip = recipe.id in ("desk_hook", "wall_hook", "adhesive_hook") and re.search(
        r"\b(?:(?:at|on|from|off|near|by|to|towards?)\s+(?:(?:the|its)\s+)?(?:[\w'’-]+\s+){0,3}(?:tip|end|nose)|(?:tip|end)[ -]load|(?:outer|front|far)\s+edge)\b", text)
    if recipe.id == "bridge":
        try:
            text, said = everyday_bridge.overall(text)
        except ValueError as exc:
            return _refusal(current, str(exc))
        assumptions += said
    text, stated, hints = _read(recipe, text)
    assumptions += _named(recipe, p, stated, hints)
    rest = _leftover(text)
    prim = PRIMARY.get(recipe.id)
    if prim and prim not in stated and len(rest) == 1 and re.fullmatch(r"\d+(?:\.\d+)? mm", rest[0]) and not hints \
            and not re.search(_NUM + r"\s*(?:mm\s*)?(?:[a-z-]+\s+)?(?:holes?|screws?|bolts?|slots?|corners?|fillets?|chamfers?|rims?|edges?)\b", text):
        stated[prim] = float(rest[0].split()[0])
        assumptions.append(f"Read {rest[0]} as the {recipe.size(prim).label}.")
        rest = []
    if recipe.id == "knob" and re.search(r"\bround\s+(?:shaft|spindle|bore|hole)|\bset[\s-]?screw\b", text) and "flat" not in stated:
        stated["flat"] = 0.0
    given = {k: round(v, 3) for k, v in stated.items()}
    p.update(given)
    names = set(given)
    material, why = _material(text, recipe, at.start())
    hints["material"] = material
    if at_tip:
        hints["at_tip"] = True
    if load_n and recipe.loads and not (recipe.id in ("phone_stand", "headphone_stand") and load_n > DEVICE_MAX_N):
        hints["load_n"], load = load_n, ""
    errors = _in_range(recipe, given)
    if load_n is not None and not (math.isfinite(load_n) and LOAD_N[0] <= load_n <= LOAD_N[1]):   # 10: nothing is sized or estimated for it
        errors.append(f"“{load_said}” is not a load FORGE can work with: it reads loads from 1 g to 1000 kg.")
        hints.pop("load_n", None)
        hints["no_load"] = 1.0
    if "diag" in hints and not 76 <= hints["diag"] <= 356:
        errors.append(f"A screen of {hints['diag']:g} mm ({hints['diag'] / 25.4:.3g} inches) across its diagonal is outside what the stand is made "
                      "for: 3 to 14 inches.")
    fitted = [] if errors else _hinted(recipe, p, names, hints) + recipe.fit(p, names, hints)
    errors = errors or _in_range(recipe, {k: p[k] for k in names}) or _in_range(recipe, p) or recipe.limits(p) or _clash(recipe, p, hints) or _unsafe(recipe, p, hints)
    act = ai.DesignAction(action="create", template="custom", name=recipe.name, material=material)
    if errors:
        act.explanation = f"{recipe.name} not built: " + ("the load that was asked for can't be read." if hints.get("no_load") else
                                                          "the load that was asked for can't be met." if hints.get("load_n") and not _in_range(recipe, given)
                                                          and not recipe.limits(p) else "a size that was asked for can't be met.")
        act.assumptions = [BY_RULES]
        return ai.Interpretation(act, None, errors, "rules")
    feats, spec = _spec(recipe, p, material)
    act.param_updates = [ai.ParamUpdate(name="base_shape", value=feats[0]["op"])]
    act.features_json = json.dumps(feats)
    unstated = [s for s in recipe.sizes if s.name not in names]
    lost = _not_made(recipe, text)
    figured = next((c for c in lost[0] if re.search(r"\b(?:shaped like|in the shape of)\b", c)), None)
    if figured:                                                  # "a comb with the handle shaped like a mermaid tail": the shape is what was asked for
        return _refusal(current, f"FORGE's {recipe.name.lower()} is one fixed shape: it can't be made “{figured}”. Say “{_article(recipe.name)}” for the plain one.")
    shapes = [w for w in _shapes(recipe, text) if not any(w in c for c in lost[0])]
    lost = (lost[0] + shapes, lost[1] | {x for w in shapes for x in re.findall(r"[a-z]+", w)})
    vague, defaults_said = _vague(recipe, text, set(given), bool(hints.get("load_n")))
    assumptions = (_problems(recipe, message, text, rest, (lost[0], lost[1] | set(named_for)), load) + vague + counted + assumptions + fitted
                   + ([why] if why else []) + recipe.notes(p, material, hints))
    if load_said and re.search(r"\bwill it hold", " ".join(vague + assumptions[:-len(recipe.notes(p, material, hints)) or None])):      # its own load is in that question already
        assumptions = [re.sub(r": ask “will it hold 1 kg” next\.", ".", a) for a in assumptions]
    if unstated and not defaults_said:
        assumptions.append("The sizes you did not give are FORGE's defaults." if names else "No size was given: every size is FORGE's default."
                           if not fitted else "No size was given: the other sizes are FORGE's defaults.")
    assumptions.append(f"{recipe.printing} Read by fixed rules, not AI. Its sizes are in the Sizes tab; or say e.g. “{_example_edit(recipe)}”.")
    if current is not None:
        from .templates import TEMPLATES

        open_name = (recipe_of(current) or [None])[0]
        assumptions.append(refusals.started_another(open_name.name.lower() if open_name else TEMPLATES[current["template"]].name))
    act.assumptions = assumptions
    spec, errors = ai.apply_action(act, None)
    act.explanation = (f"Created {_article(recipe.name)}: {_sizes_text(recipe, p)}." if not errors else
                       "That part can't be built as asked.")
    return ai.Interpretation(act, spec if not errors else None, errors, "rules", None, 1,
                             ai.diff_specs(current, spec) if not errors else [])


def _unsafe(recipe: Recipe, p: dict, hints: dict) -> list[str]:
    """Reasons a part is not built that depend on what the request said besides sizes: a load the estimate says breaks it,
    a device that would tip the stand."""
    if recipe.id == "desk_hook":
        return _hook_overload(p, desk_section(p, hints), hints)
    if recipe.id in ("wall_hook", "adhesive_hook"):
        return _hook_overload(p, wall_section(p, hints), hints)
    if recipe.id == "phone_stand" and (hints.get("diag") or hints.get("load_n")):
        dev, what = _device(p, hints)
        if stand_statics(p, hints.get("material", "pla"), dev)["margin_rear"] < 10:
            return [f"With a {dev['tall']:g} mm, {dev['mass_g']:g} g {what} on it the weight would act less than 10 mm inside the rear edge: "
                    "say a deeper base."]
    return []


def _example_edit(recipe: Recipe) -> str:
    s = next((s for s in recipe.sizes if s.more), recipe.sizes[0])
    return f"make it 5 mm {s.more[0]}" if s.more else f"{s.label} {s.default:g} mm"


# ----------------------------------------------------------------------------- reading a made part back
def _same(a: Any, b: Any) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(a - b) <= 2e-4
    return a == b


def recipe_of(spec: dict | None) -> tuple[Recipe, dict, list[dict]] | None:
    """(recipe, its sizes, features added afterwards) when a recipe here made this Custom Part: the sizes read back from
    the features build exactly those features again and are all within the recipe's ranges. A part whose own features
    were edited by hand is no longer one; nor is a shape two recipes share once it is renamed (a DesignSpec has no field
    for the recipe's name, and one added now would be dropped by saved projects' validation and by older versions)."""
    match = _identify(spec)
    return match[:3] if match else None


def _called(recipe: Recipe, said: str) -> Recipe:
    """The pen holder under the name it was asked for: a toothbrush holder is the same cup."""
    m = re.match(r"\s*(toothbrush|utensil|pencil|marker|brush|tool)(?:e?s)?\s+(holder|cup|pot|caddy|organi[sz]er)\b", said.lower()) if recipe.id == "pen_holder" else None
    return dataclasses.replace(recipe, name=f"{m[1].capitalize()} {m[2]}") if m else recipe


def _identify(spec):
    """Also report whether the stored features need rebuilding before a new cut."""
    from .templates.custom import FeatureList

    if not spec or spec.get("template") != "custom" or not spec.get("features"):
        return None
    try:
        feats = [f.model_dump() for f in FeatureList.validate_python(spec["features"])]
    except Exception:  # noqa: BLE001
        return None
    found = _matching_drawings(spec, feats, RECIPES.values())
    legacy = not found
    if legacy:
        from .everyday_legacy import DRAWINGS
        found = _matching_drawings(spec, feats, DRAWINGS)
    if len(found) > 1:
        found = [f for f in found if f[0].name == spec.get("name")]
    return (_called(found[0][0], str(spec.get("name") or "")), *found[0][1:], legacy) if len(found) == 1 else None


def _matching_drawings(spec, feats, drawings):
    from .templates.custom import FeatureList

    found = []
    for drawing in drawings:
        recipe = RECIPES[drawing.id]
        try:
            if recipe.id in everyday_text.TEXT:
                drawing = recipe = everyday_text.from_features(recipe, feats)
            # These animals measure their final feature, which precedes any user cuts.
            body = feats[:len(drawing.build(recipe.defaults()))] if recipe.id in ("snake", "unicorn") else feats
            p = {k: round(float(v), 3) + 0.0 for k, v in drawing.read(body).items()}
            if set(p) != {s.name for s in recipe.sizes} or any(not s.lo - 1e-6 <= p[s.name] <= s.maximum(p) + 1e-6 for s in recipe.sizes):
                continue   # a size outside the recipe's range: a shape the recipe never makes, so not its part (Codex R5, 11)
            if recipe.limits(p):
                continue
            built = [f.model_dump() for f in FeatureList.validate_python(drawing.build(p))]
        except Exception:  # noqa: BLE001
            continue
        if len(built) <= len(feats) and _same(built, feats[:len(built)]) and (spec.get("params") or {}).get("base_shape") == built[0]["op"]:
            found.append((recipe, p, list(spec["features"][len(built):])))
    return found


# ----------------------------------------------------------------------------- changing a made part
_DIMENSION = re.compile(r"\b(?:wider|narrower|thicker|thinner|taller|higher|shorter|lower|longer|deeper|shallower|bigger|larger|smaller|steeper|flatter|"
                        r"width|wide|height|tall|high|length|long|thick|thickness|depth|deep|diameter|size|angle|widen|narrow|lengthen|shorten|thicken|"
                        r"enlarge|shrink|scale|double|twice|half|halve)\b")
_UP = r"(?:increase|raise|grow|extend|enlarge)"
_DOWN = r"(?:decrease|reduce|shrink|lower|cut)"
_AMOUNT = rf"(?:{_NUM}\s*(%|percent)|{N})"


def _amount(m: re.Match, first: int) -> tuple[float, bool]:
    return (float(m.group(first)), True) if m.group(first) else (float(m.group(first + 2)), False)


_FACTOR = r"(?:(?P<two>doubled?|twice)|(?P<three>tripled?|three\s+times)|(?P<four>quadrupled?|four\s+times)|(?P<half>half|halved?)|(?P<n>\d+(?:\.\d+)?)\s*(?:times|x))"
_OF = r"\s+(?:(?:as|the|its|of|in)\s+)*"
_A_BIT = re.compile(r"\b(?:just\s+)?(?:a\s+(?:little\s+)?(?:bit|touch|little)|slightly)\b")
# the sizes that make a thing bigger as a whole; wall thicknesses, slots and screw holes stay as they are
_OVERALL = ("width", "height", "length", "depth", "diameter", "span", "reach", "base", "top", "size", "edge")


def _times(recipe: Recipe, text: str, p: dict) -> tuple[str, dict[str, float], list[str]]:
    """Changes by a factor: "twice as wide", "half the height", "3 times longer", "double it", "20% bigger", "bigger"."""
    def factor(m: re.Match) -> float:
        g = m.groupdict()
        return 2 if g["two"] else 3 if g["three"] else 4 if g["four"] else 0.5 if g["half"] else float(g["n"])

    out: dict[str, float] = {}
    for w, z in sorted(((w, z) for z in recipe.sizes for w in (*z.words, z.label, *z.more)), key=lambda x: -len(x[0])):
        if w in ("bigger", "larger", "size"):
            continue
        m = re.search(rf"\b{_FACTOR}{_OF}" + re.escape(w).replace(r"\ ", r"\s+") + r"\b", text)
        if m and z.name not in out:
            out[z.name] = round(p[z.name] * factor(m), 3)
            text = text[:m.start()] + " # " + text[m.end():]
    if out:
        return text, out, []
    m = re.search(rf"\b{_FACTOR}(?:{_OF}(?P<how>big|large|size|bigger|larger|small|smaller)|\s+(?:it|this))\b", text)
    if m:
        f = factor(m)
        f = 1 / f if (m["how"] or "").startswith("small") and f > 1 else f
    else:
        known = {w for z in recipe.sizes for w in (*z.more, *z.less)}
        m = re.search(rf"(?:{_NUM}\s*(?:%|percent)\s*)?\b(?P<how>bigger|larger|smaller)\b", text)
        if not m or m["how"] in known or (m[1] is None and re.search(r"\d", text)):
            return text, {}, []
        pct = float(m[1]) if m[1] else 10 if _A_BIT.search(text) else 25
        f = 1 + (-pct if m["how"] == "smaller" else pct) / 100
    if f <= 0:
        return text, {}, []
    whole = [z for z in recipe.sizes if z.unit == "mm" and (z.name in _OVERALL or z.name == PRIMARY.get(recipe.id))]
    clamped = {z.name: round(min(max(p[z.name] * f, z.lo), z.hi), 3) for z in whole}
    if not whole or all(abs(clamped[z.name] - p[z.name]) < 1e-6 for z in whole) or _resized(recipe, p, clamped)[2]:
        return text, {}, []
    short = [z.label for z in whole if abs(clamped[z.name] - p[z.name] * f) > 0.01]
    kept = [z.label for z in recipe.sizes if z not in whole]
    notes = [f"Read as {f:g} times the size: changed the {', '.join(z.label for z in whole)}." + (f" Not changed: {', '.join(kept)}." if kept else "")]
    if short:
        notes.append(f"The {' and the '.join(short)} stopped at the limit for {_article(recipe.name)}.")
    return _A_BIT.sub(" ", text[:m.start()] + " # " + text[m.end():]), clamped, notes


def _changes(recipe: Recipe, text: str, p: dict) -> tuple[str, dict[str, float], list[str]]:
    """Changes by an amount: "10 mm wider", "20% taller", "thicker", "increase the reach by 10 mm"."""
    text, out, notes = _times(recipe, text, p)
    if out:
        return text, out, notes
    vague = 10 if _A_BIT.search(text) or re.search(r"\b(?:steeper|flatter)\b", text) else 25      # "a bit taller" is less than "taller"
    text = _A_BIT.sub(" ", text)

    def apply(s: Size, sign: int, amount: float | None, percent: bool, word: str) -> None:
        cur = p[s.name]
        if amount is None:
            new = cur * (1 + sign * vague / 100)
            notes.append(f"No amount given for “{word}” — changed the {s.label} by {vague} %.")
        else:
            new = cur * (1 + sign * amount / 100) if percent else cur + sign * amount
        out[s.name] = round(new, 3)

    for s in recipe.sizes:   # "increase the reach by 10 mm", "add 5 mm to the width"
        for w in sorted((*s.words, s.label), key=len, reverse=True):
            ww = re.escape(w).replace(r"\ ", r"\s+")
            m = re.search(rf"\b({_UP}|{_DOWN})\s+(?:the\s+|its\s+)?{ww}\s+by\s+{_AMOUNT}", text)
            if m and s.name not in out:
                apply(s, 1 if re.fullmatch(_UP, m.group(1)) else -1, *_amount(m, 2), w)
                text = text[:m.start()] + " # " + text[m.end():]
            m = re.search(rf"\badd\s+{_AMOUNT}\s+(?:more\s+)?(?:to|onto)\s+(?:the\s+|its\s+)?{ww}\b", text)
            if m and s.name not in out:
                apply(s, 1, *_amount(m, 1), w)
                text = text[:m.start()] + " # " + text[m.end():]
    words = sorted(((w, s, sign) for s in recipe.sizes for sign, ws in ((1, s.more), (-1, s.less)) for w in ws), key=lambda x: -len(x[0]))
    for w, s, sign in words:
        if s.name in out:
            continue
        ww = re.escape(w).replace(r"\ ", r"\s+")
        m = re.search(rf"{_AMOUNT}\s*{ww}\b", text) or re.search(rf"\b{ww}\s+by\s+{_AMOUNT}", text)
        if m:
            apply(s, sign, *_amount(m, 1), w)
        else:
            m = re.search(rf"\b{ww}\b", text)
            if not m:
                continue
            apply(s, sign, None, False, w)
        text = text[:m.start()] + " # " + text[m.end():]
    return text, out, notes


_SUBJECT = re.compile(r"^\s*(?:please\s+)?(?:(?:can|could)\s+you\s+)?(?:(?:make|build|design|create|print|generate|draw|model|change|set|use|give|add|"
                      r"increase|decrease|reduce|raise|lower|extend|shrink)\s+(?:me\s+)?|i\s+(?:need|want|would\s+like)\s+|i'd\s+like\s+)?"
                      r"(the|an?|another|some)\s+(.*)$", re.S)
_DIMENSION_WORDS = ("wider narrower thicker thinner taller higher shorter lower longer deeper shallower bigger larger smaller steeper flatter width wide height "
                    "tall high length long thick thickness depth deep diameter size angle").split()
_SUBJECT_END = set("to by for with in on at of from that which and is be so but than into onto under over".split())


def _of_another(text: str, recipe: Recipe) -> bool:
    """The request is about a thing the open part neither is nor has: "make the hub bigger", "a 40 mm screw to fix
    timber", "design a washer 20 mm across" with a phone stand open. Its numbers are not sizes of the open part."""
    m = _SUBJECT.match(text)
    if not m:
        return False
    words = []
    for w in re.findall(r"[a-z][a-z'-]*|[\d#.]+", m.group(2)):
        if not w[0].isalpha():
            if words:
                break
            continue
        if w in _SUBJECT_END:
            break
        if w not in ("mm", "x", "deg", "degrees", "degree"):
            words.append(w)
    if not words:
        return False
    own = _words(recipe)
    known = lambda w: w in own or w.rstrip("s") in own   # noqa: E731
    if any(not (known(w) or w in _PLAIN or w in _DESCRIBES or w in _DIMENSION_WORDS or w in ("bit", "lot", "touch", "whole", "little")) for w in words):
        return True
    if m.group(1) == "the":
        return False
    heads = {x.split()[-1] for sz in recipe.sizes for x in (sz.label, *sz.words, *sz.more, *sz.less)} | set(re.findall(r"[a-z]+", recipe.name.lower()))
    heads |= {"bit", "lot", "touch", "little", "one", "size"} | set(_DIMENSION_WORDS)
    return words[-1] not in heads and words[-1].rstrip("s") not in heads


def _edit_units(text: str) -> str:
    text = re.sub(r"\b(half|(?:a )?quarter)(?: an?)? (?=inch)", lambda m: "0.5 " if m[1] == "half" else "0.25 ", text)
    text = re.sub(r"\bby half\b", "by 50%", text)
    text = re.sub(r"\b([a-z]+)(?=\s+(?:mm|cm|inch(?:es)?|degrees?|percent|millimet(?:er|re)s?)\b)",
                  lambda m: str(_COUNTS.get(m[1]) or m[1]), text)
    return _norm(text)


def _unchanged(reason: str):
    return everyday_text.ask("Nothing was changed. " + reason)


# Resolve a named size before "bigger" can scale the whole object.
_DECREASE = ("narrower", "shorter", "shallower", "lower", "smaller", "thinner")
_INCREASE = ("wider", "longer", "deeper", "taller", "higher", "bigger", "larger", "thicker")
_NAMED_EDIT = re.compile(rf"\b(?:the|its) (?P<noun>[a-z]+(?: [a-z]+)?) (?:(?P<amount>{_AMOUNT})\s*)?"
                         rf"(?P<how>{'|'.join(_DECREASE + _INCREASE)})\b|\b(?P<verb>lower|raise) (?:the |its )?(?:back )?angle\b")
_COLOUR = re.compile(r"\b(?:blue|red|green|orange|yellow|black|white|pink|purple|grey|gray|brown|colou?rs?)\b")
_REPLACE_BASE = re.compile(r"\b(?:make (?:it|this) (?:into )?a (?:box|cylinder)|a (?:box|cylinder) instead)\b", re.I)


POLITE = set("please pls plz thanks thank you thx ty ok okay now then also just so yes yeah yep hey hi hello maybe bro dude lol cheers great cool nice perfect awesome good".split())


def _missed(text: str, material: str) -> str:
    """Used sizes have a # in their clause. Keep the wording of other requests."""
    from .ai import MATERIAL_WORDS

    notes = []
    colours = _COLOUR.findall(text)
    if colours:
        notes.append(f"I couldn't apply {', '.join(colours)}. The filament decides the colour.")
    clauses = re.split(r",|\b(?:and|but|plus)\b|(?=\bwith(?:out)?\b)", text)
    for clause in clauses:
        clause = re.sub(r"\s+", " ", clause).strip(" .!")
        if not clause or "#" in clause or _COLOUR.search(clause) or not set(re.findall(r"[\w'-]+", clause)) - POLITE:
            continue
        if material and any(MATERIAL_WORDS.get(w) == material for w in clause.split()):
            continue
        if len(clauses) > 1 and ("#" in text or _DIMENSION.search(text)):
            notes.append(f"I couldn't do “{clause}”.")
    return " ".join(notes)


def change(message: str, current: dict) -> "Any | None":
    """A size change to a part one of these recipes made: the Interpretation, or None when the message is about
    something else (a hole, a material, a strength check, another part), which the parser's own rules then read."""
    from . import ai

    made = recipe_of(current)
    if made is None:
        return None
    recipe, p, tail = made
    text = _edit_units(message.lower())
    if _QUESTION.search(text):
        return None
    again = find(text)
    if again and _asks_for(text, again[1]) and not _points_at_open(text) and not _attaches(text, again[1], current):
        return make(message, current)   # "a wall hook 30 mm wide" with a coaster open: another part, not a change
    has = ", ".join(s.label for s in recipe.sizes)
    if _REPLACE_BASE.search(text):
        return _unchanged("Press New Design to start a new part.")
    if re.search(r"\bhole\b", text) and re.search(r"\bcorner\b", text):
        return _unchanged("What position should the hole have? Give x and y in mm from the centre.")
    if re.search(r"(?<!\w)[-−]\s*\d", text) and _DIMENSION.search(text):
        return _unchanged("Use a positive amount and say which way to change the size.")
    if re.search(r"\b(?:the|its) (?:screw )?holes?\b", text) and not _FEATURE.search(text) and "hole" not in p:
        return _unchanged(f"There is no adjustable hole diameter. Its sizes are {has}.")
    if re.search(r"\bsteep(?:er)?\b", text):
        if "angle" not in p or not re.search(r"\b(?:steeper|less steep|more steep)\b", text):
            return _unchanged(f"Please name a size and amount. Its sizes are {has}.")
        text = re.sub(r"\bless steep\b", "flatter", text.replace("more steep", "steeper"))
        text = re.sub(r"(?<=\d)\s*(?:degrees?\b|deg\b|°)", " ", text)
    named = _NAMED_EDIT.search(text)
    if named:
        noun = named["noun"] or "angle"
        how = named["how"] or named["verb"]
        # "pegs longer" names peg length, even when peg spacing and diameter are also sizes.
        size = next((s for s in recipe.sizes if how in (*s.more, *s.less)
                     and any(w.startswith(noun.removesuffix("s") + " ") for w in (*s.words, s.label))), None)
        if not size:
            size = next((s for s in recipe.sizes if noun in (*s.words, s.label)), None)
        if size:
            verb = "reduce" if how in _DECREASE else "increase"
            after = text[named.end():]
            amount = named["amount"] or ("10%" if _A_BIT.search(text) else "25%")
            by = "" if re.match(r"\s+by\s+\d", after) else f" by {amount}"
            text = text[:named.start()] + f"{verb} the {size.label}{by}" + after
        elif noun not in (recipe.name.lower(), "whole thing", "part", "object") and noun not in recipe.name.lower().split():
            return _unchanged(f"I can't adjust the {noun}. Its sizes are {has}.")
    if _STRENGTH.search(text) or _FEATURE.search(text) or _of_another(text, recipe):
        return None
    text, counted = _counts(recipe, text, None)
    text, delta, notes = _changes(recipe, text, p)
    text, stated, hints = _read(recipe, text)
    if (delta or stated or hints) and _unclear_number(message):
        return _unchanged(_unclear_number(message))
    notes = notes + _named(recipe, p, stated, hints)
    if recipe.id == "knob" and re.search(r"\bround\s+(?:shaft|spindle|bore|hole)|\bset[\s-]?screw\b", text):
        stated["flat"] = 0.0
    if recipe.id == "knob" and re.search(r"\bd[\s-]?(?:shaped\s+)?(?:shaft|spindle|bore|hole)\b", text) and p["flat"] == 0 and "flat" not in stated:
        stated["flat"] = round(p["shaft"] / 4, 3)
    material, _ = _material(text, recipe, None)
    material = material if re.search(r"\b(?:" + "|".join(k for k, v in ai.MATERIAL_WORDS.items() if v) + r")\b", text) else ""
    missed = _missed(text, material)
    if not (delta or stated or hints):
        if not material and missed:
            return _unchanged(missed)
        if material or not _DIMENSION.search(text):
            return None
        say = list(dict.fromkeys([f"“{_example_edit(recipe)}”", f"“{recipe.sizes[0].label} {recipe.sizes[0].default:g} {recipe.sizes[0].unit}”"]))
        return ai.Interpretation(ai.DesignAction(action="clarify", explanation=(
            f"Nothing was changed: I couldn't tell which size of the {recipe.name.lower()} to change, or by how much. It has: {has}. "
            f"Say e.g. {' or '.join(say)}. (Offline rule-based parser.)")), None, engine="rules")
    given = {**delta, **{k: round(v, 3) for k, v in stated.items()}}
    new, fitted, errors = _resized(recipe, p, given, hints)
    act = ai.DesignAction(action="modify", template="custom", material=material)
    if errors:
        act.explanation = "Nothing was changed. Those sizes would make the design invalid." + (" " + missed if missed else "")
        act.assumptions = [BY_RULES]
        return ai.Interpretation(act, None, errors, "rules")
    changed = [s for s in recipe.sizes if abs(new[s.name] - p[s.name]) > 1e-9]
    if not changed and (not material or material == current.get("material")):
        reason = f"The sizes already match. Its sizes are {has}." if given else "I couldn't resize it for that request."
        return _unchanged(reason + (" " + missed if missed else ""))
    from .engine import DesignError

    try:
        feats, _ = _spec(recipe, new, material or current.get("material", "pla"), tail)
    except DesignError as exc:         # the letters on it would no longer fit
        return _unchanged(str(exc))
    act.features_json = json.dumps(feats)
    rest = _leftover(text)
    assumptions = _problems(recipe, message, text, rest, _not_made(recipe, text), "") + notes + fitted + counted
    if changed:
        assumptions += recipe.notes(new, material or current.get("material", "pla"), hints)
        if recipe.loads and not hints.get("load_n"):
            assumptions.append("If it was sized for a load, that was at its old sizes. Ask “will it hold 5 kg?”, with your own load, to check it again.")
    act.assumptions = assumptions
    spec, errors = ai.apply_action(act, current)
    unit = lambda s: ("" if s.unit == "°" else " ") + s.unit  # noqa: E731
    act.explanation = ("Nothing was changed. Those sizes would make the design invalid." if errors else
                       "Updated " + "; ".join(f"{s.label} {p[s.name]:g} → {new[s.name]:g}{unit(s)}" for s in changed) + "." if changed else
                       f"Updated the material to {material}.")
    if missed:
        act.explanation += " " + missed
    changes = [{"param": s.name, "label": s.label.capitalize(), "from": p[s.name], "to": new[s.name], "unit": s.unit} for s in changed]
    if material and material != current.get("material"):
        changes.append({"param": "material", "label": "Material", "from": current.get("material"), "to": material})
    return ai.Interpretation(act, spec if not errors else None, errors, "rules", None, 1, changes if not errors else [])


def _resized(recipe: Recipe, p: dict, given: dict[str, float], hints: dict | None = None) -> tuple[dict, list[str], list[str]]:
    """(the sizes after a change, what followed it, the reasons it can't be made). The sizes the part has are kept as
    they are; only when the change can't be made with them do the ones that depend on it follow."""
    hints = hints if hints is not None else {}
    errors = _in_range(recipe, given)
    new, fitted, wrong = dict(p), [], errors
    for keep in (set(p), set()):
        new = {**p, **given}
        names = set(given) | keep
        fitted = [] if errors else _hinted(recipe, new, names, hints) + recipe.fit(new, names, hints)
        wrong = errors or _in_range(recipe, new) or recipe.limits(new) or _clash(recipe, new, hints)   # every final size, not only the changed ones
        if not wrong:
            break
    return new, fitted, wrong


# ----------------------------------------------------------------------------- the Sizes panel
# where the first view looks from, for an object drawn with its front away from the usual corner (+X, −Y)
FRONT = {"phone_stand": [-1, -1, 0.85], "wall_shelf": [1, 1, 0.85]}


def panel(spec: dict | None) -> dict | None:
    """A made part's own sizes for the Sizes panel, in the shape of a part type's parameters (name, label, unit, range)
    with their values read from the part. None for every other design."""
    made = recipe_of(spec)
    if made is None:
        return None
    recipe, p, tail = made
    return {"id": recipe.id, "name": recipe.name, "values": p, "try": suggestions(spec, recipe, p, tail),
            "view": FRONT.get(recipe.id),
            "params": [{"name": s.name, "label": s.label[0].upper() + s.label[1:], "kind": "int" if s.unit == "pcs" else "float",
                        "default": s.default, "min": s.lo, "max": s.maximum(p),
                        "unit": s.unit, "group": f"{recipe.name}: sizes", "options": [],
                        "description": f"{s.label[0].upper() + s.label[1:]} of the {recipe.name.lower()}" + (f" (FORGE's default: {s.why})" if s.why else "")}
                       for s in recipe.sizes]}


_HOLDS = {"desk_hook", "wall_hook", "adhesive_hook", "key_rack", "wall_shelf", "bridge", "curtain_hook"}
_PLAIN_SIZES = {"length", "width", "height", "thickness", "diameter", "edge"}


def suggestions(spec: dict, recipe: Recipe, p: dict, tail: list[dict]) -> list[str]:
    """Up to four things to say next that fit this object: its own sizes within their limits, words on a flat face, the
    other common material, and a strength question for what carries something."""
    out = ["Will it hold 2 kg?"] if recipe.id in _HOLDS else []
    first = PRIMARY.get(recipe.id)
    for s in sorted(recipe.sizes, key=lambda s: s.name != first):
        if len(out) >= 2 or s.unit not in ("mm", ""):
            continue
        v = p[s.name]
        step = 20 if v >= 100 else 10 if v >= 40 else 5 if v >= 15 else 1
        for to, word in ((v + step, s.more), (v - step, s.less)):
            if word and s.lo <= to <= s.hi and not recipe.limits({**p, s.name: to}):
                out.append(f"Make it {step} mm {word[0]}" if s.label in _PLAIN_SIZES else f"{s.label[0].upper() + s.label[1:]} {to:g} mm")      # "longer" of a key rack is its pegs
                break
    if recipe.id in everyday_words.FACES and not any(f.get("op") == "text" for f in tail):
        out.append("Make it say HI")
    if not out:                                            # a domino: its sizes are counts
        out += [f"{s.label[0].upper() + s.label[1:]} {p[s.name] + 1:g}" for s in recipe.sizes if s.unit == "pcs" and p[s.name] + 1 <= s.hi][:2]
    out.append("Make it in PLA" if spec.get("material") == "petg" else "Make it in PETG")
    return list(dict.fromkeys(out))[:4]


def resize(spec: dict, sizes: dict[str, float]) -> tuple[dict, list[str]]:
    """The made part with some of its sizes set to new values, rebuilt by its recipe: (spec, what followed the change).
    Features added to it afterwards and its material are kept. DesignError with the reasons when a value is out of its
    range or the recipe's limits refuse it, as a chat request for the same size would be."""
    from .engine import DesignError

    made = recipe_of(spec)
    if made is None:
        raise DesignError("This design has no sizes of its own to set: it was not made by one of FORGE's everyday-object recipes, or its features were edited.")
    recipe, p, tail = made
    unknown = [k for k in sizes if k not in p]
    if unknown:
        raise DesignError(f"{_article(recipe.name).capitalize()} has no size called {', '.join(unknown)}.")
    try:
        given = {k: round(float(v), 3) for k, v in sizes.items()}
    except (TypeError, ValueError):
        raise DesignError("A size must be a number.") from None
    if any(not math.isfinite(v) for v in given.values()):
        raise DesignError("A size must be a number.")
    new, fitted, errors = _resized(recipe, p, given)
    if errors:
        raise DesignError("That change would make the design invalid.", errors)
    feats, _ = _spec(recipe, new, spec.get("material", "pla"), tail)
    return {**spec, "features": feats}, fitted


# ----------------------------------------------------------------------------- the hook in the parser
def _slip(answered: Any) -> bool:
    """The parser made its part by reading a word that names a thing here as a typing slip ("coaster" as "caster")."""
    slips = [m.group(1) for a in answered.action.assumptions for m in [re.match(r"Read “([^”]+)” as “", a)] if m]
    return any(re.search(r.subject, f" {w} ") for w in slips for r in RECIPES.values())


def _bare(answered: Any) -> bool:
    """The parser's plain block, cylinder or tube with nothing on it: never better than an object this file has by name ("a tray")."""
    spec = answered.spec or {}
    return spec.get("template") == "custom" and not spec.get("features")


def _only_a_block(message: str, current: dict | None, res: Any) -> "Any | None":
    """"a tray table", "an anvil block": the parser knew one word, ignored the word that says what it is, and has no size
    either. The default block it would make is not what was asked for."""
    from . import refusals
    from .templates import get_template

    if current is not None or res.action.action != "create" or not _bare(res) or \
            not any(a.startswith("Not understood, so ignored") for a in res.action.assumptions):
        return None
    usual = {p.name: p.default for p in get_template("custom").params}
    if any(v != usual.get(k) for k, v in res.spec["params"].items() if k != "base_shape"):
        return None
    name = refusals.named_thing(message)
    return refusals.unavailable(f"FORGE can't make “{name}”." if name else "FORGE can't make that design.")


def instead_of(message: str, current: dict | None, refused: Any) -> "Any | None":
    """A request the parser has just answered with its question "What does your part need to do?" (or built as another
    part after reading the thing's name as a typing slip), as an everyday object when it names one. None leaves the
    parser's own answer as it is."""
    text = _norm(message)
    if _QUESTION.search(text):
        return None
    if refused.spec is None and refused.help is not None and (declined(text) or _need(text) != (text, "", "")) and not (current is not None and _points_at_open(text)):
        return make(message, current)
    found = find(text)
    if found is None:
        return None
    recipe = found[0]
    if _asked_for_something_else(message, found[1].group(0)):
        return None       # "a working bench vise ... with a little handle": the handle is a part of a machine, not the request
    if refused.spec is None and refused.help is not None:
        reason = refused.help.get("reason") or ""
        m = re.search(r"The word “([^”]+)” later in the request", reason)
        if m and m.group(1) not in _words(recipe):
            return None   # "a phone stand with a plate": the plate is a part of its own, so the parser's answer stands
    elif refused.action.action == "create":
        if not _slip(refused) and recipe.id not in ("ring", "dinner_plate") and not _bare(refused):
            return None   # only "coaster" read as "caster": a word that is a thing here was taken for a typing slip
    else:
        return None
    if current is not None and (_points_at_open(text) or _attaches(text, found[1], current) or not _asks_for(text, found[1])):
        return None       # may be about the open part ("make the knob hole 6 mm"): its own answer stands, and nothing is replaced
    return make(message, current)


def _asked_for_something_else(message: str, name: str) -> bool:
    """The size-and-object reader (forge/objects.py) names what a request asks for from its head noun. True when that
    is a machine of several parts, a kind of part FORGE does not make (an eye bolt), or another thing than the one
    found here ("a comb with a handle" is a comb). True too when the phrase rules name a shape word in the request
    that is not the recipe's own name."""
    from . import objects, refusals
    shape = refusals.unsupported_shape(" " + message.lower() + " ")
    if shape and set(shape[0].split()) - set(_norm(name).lower().split()):
        return True         # "a scalloped knob", "a forked wall hook", "an S hook": a shape the recipe does not make
    try:
        r = objects.read(message)
    except Exception:       # the reader has no opinion: the recipe's own reading stands
        return False
    if not r.unmade:
        return False
    if r.why == "machine" and re.fullmatch(r"yo[ -]?yos?|(?:608\s+)?fidget[ -](?:spinner|toy)s?", name.lower().strip()) and not re.search(
            r"\b(?:motor\w*|electric\w*|batter(?:y|ies)|powered|leds?|lights? up|light-up|remote[ -]control\w*)\b", message.lower()):
        return False        # made in one piece (the spinner's body, for a bought 608 bearing)
    if r.why in ("machine", "kind"):
        return True
    said, mine = set(r.head.lower().split()), set(_norm(name).lower().split())
    if {w.rstrip("s") for w in said} & {w.rstrip("s") for w in mine}:
        return False
    low = message.lower()
    at, here = low.find(r.head.lower()), low.find(name.lower().strip())
    return 0 <= at < here       # the other thing comes first and this one is a detail of it; "a hook rack" is asked about below


_ASKS_FOR = re.compile(r"^\s*(?:please\s+)?(?:(?:make|build|design|create|print|generate|draw|model|give)\s+(?:me\s+)?|i\s+(?:need|want|would\s+like)\s+|"
                       r"i'd\s+like\s+|(?:can|could)\s+(?:i|you)\s+(?:have|get|make)\s+(?:me\s+)?)?(?:an?|another|one|some)\s+(?:new\s+)?(?:[\w.#\"-]+\s+){0,3}?$")


_NOT_THE_HEAD = re.compile(r"\b(?:with|and|plus|for|on|of|to|in|that|which|has|having|or)\b")


def _asks_for(text: str, name: "re.Match") -> bool:
    """The request opens with the thing itself ("a wall hook …", "make me a knob …"), not with something else that
    has one ("a clip with a hook")."""
    before = text[:name.start()] + " "
    return bool(_ASKS_FOR.search(before)) and not _NOT_THE_HEAD.search(before)


def _not_a_change(message: str, current: dict | None, answered: Any) -> "Any | None":
    """With another part open, "a wall hook 30 mm wide" is a request for a hook: the parser, which has no hook, read it as
    a change to the open part (its width became 30 mm) or found no change in it. A request that opens with the thing
    ("a …", "make me a …") and points at nothing of the open part is made as that thing instead."""
    if current is None or answered.help is not None or answered.action.action not in ("modify", "clarify"):
        return None
    text = _norm(message)
    found = find(text)
    if found is None or _QUESTION.search(text) or _points_at_open(text) or not _asks_for(text, found[1]):
        return None
    if _attaches(text, found[1], current):
        return None   # "a hook on the lid": about the open part
    return make(message, current)


def _their_part(parser: Any, message: str, current: dict) -> bool:
    """The request names a part the parser has a part type for ("a new gear 20 mm thick", "a longer bolt"), in words
    that are not the open part's own ("screw holes" of a hook is not a screw). Whatever the parser answers such a
    request, a new part or its question, is the answer: it is not a size of the part that is open."""
    made = recipe_of(current)
    if made and _REPLACE_BASE.search(message):
        return False
    own = _words(made[0]) if made else set()
    t = " " + " ".join(w for w in re.findall(r"[a-z0-9./'-]+", message.lower()) if w not in own and w.rstrip("s") not in own) + " "
    return parser._pick_template(t) not in (None, "custom")


# Convert just measurements. Normalising the entire request would also change
# counts and object names such as "six-sided die".
_MEASURE = re.compile(r"\b(?:(?:half (?:an? )?|(?:an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)[ -])"
                      r"(?:inch(?:es)?|cm|mm|(?:centi|milli)met(?:er|re)s?))(?: and a half)?\b", re.I)
_SPELLINGS = {"driedel": "dreidel", "dreidle": "dreidel", "dradel": "dreidel", "coster": "coaster",
              "vaze": "vase", "hedphone": "headphone", "headfone": "headphone"}
_SLIP = re.compile(r"\b(" + "|".join(_SPELLINGS) + r")(?=s?\b)", re.I)


def _read_words(message, current):
    from .sizes import normalise
    notes = []

    def correct(m):
        word = _SPELLINGS[m[0].lower()]
        notes.append(f"Read “{m[0]}” as “{word}”.")
        return word

    message = re.sub(r"\bbullet[ -]journal (?=(?:pen|pencil|marker) holder\b)", "", message, flags=re.I)
    text = _SLIP.sub(correct, message)
    if (notes or _MEASURE.search(text)) and (find(text.lower()) or recipe_of(current)):
        text = _MEASURE.sub(lambda m: normalise(m[0].replace("-", " ")).strip(), text)
        return text, notes
    return message, []


_WEIGHT = r"\s*(?:kgs?|kilos?|kilograms?|lbs?|pounds?|newtons?|n|g|grams?)\b"
_SECOND = r"(?:,\s*)?\s+(?:or\s+(?:[a-z]+\s+){0,4}|to\s+(?:[a-z]+\s+){0,4})\d+(?:\.\d+)?"
_TWO_LOADS = re.compile(rf"(?<![\w.])\d+(?:\.\d+)?(?:{_WEIGHT}{_SECOND}(?!\s*(?:mm|cm|in\b|inch|x\b|(?:(?!kgs?\b|kilos?\b|lbs?\b|pounds?\b|g\b|n\b)[a-z]+\s+)?(?!kgs\b|kilos\b|kilograms\b|lbs\b|pounds\b|newtons\b|grams\b)[a-z]+s\b)|[\d.])|{_SECOND}{_WEIGHT})", re.I)


def _load_not_used(message: str, result) -> list[str]:
    """"a shelf bracket that holds 10 kg": the parser makes a part of one of FORGE's types without reading the load, so say so."""
    act = result.action
    if act.action != "create" or not result.spec or result.errors or result.spec["template"] == "custom":
        return []
    try:
        said = _load(_norm(message))[2]
    except ValueError:
        return ["No single load could be read. Ask e.g. “will it hold 5 kg?” to check the strength."]
    if not said or any(said in a for a in (act.explanation.split(" Not done: ")[0], *act.assumptions)):
        return []
    act.assumptions = [a for a in act.assumptions if not a.startswith(f"Not used: {said.split()[0]} — ")]     # its number is the load's, not a size's
    said = re.sub(r"\bn$", "N", said)
    return [f"The sizes were not chosen for {said}. Ask “will it hold {said}?” and FORGE runs a strength check."]


def _say_load_is_open(result, notes: list[str]) -> None:
    """The same in the reply itself: the sizes the part has now, that the load is not checked, and what to ask next."""
    from .fea import SIZING
    from .templates import TEMPLATES

    m = re.match(r"The sizes were not chosen for (.+?)\. Ask ", notes[0]) if notes else None
    if not m:
        return
    spec, act = result.spec, result.action
    tpl = TEMPLATES[spec["template"]]
    sizing = SIZING.get(spec["template"])
    main = [p for p in tpl.params if p.kind == "float" and float(spec["params"][p.name]) > 0
            and re.search(r"^(?!lip|slot|bend|clamp|chamfer|corner|circle|.*hole)\w*(?:length|width|height|thickness|diameter|wall)$", p.name)][:4]
    if sizing and sizing not in [p.name for p in main]:
        main = main[:3] + [tpl.param(sizing)]
    sizes = ", ".join(f"{p.label[0].lower()}{p.label[1:]} {float(spec['params'][p.name]):g} mm" for p in main)
    act.explanation += (f" Its sizes now: {sizes}. The load of {m[1]} has not been checked yet. "
                        + (f"To choose the {tpl.param(sizing).label.lower()} for it, say “Size it for {m[1]}”." if sizing else
                           f"To check it, ask “will it hold {m[1]}?”"))


def _alternatives(message: str) -> list[str]:
    if re.search(r"\bor\b", " ".join(m[0] for m in everyday_text.QUOTED.finditer(message)), re.I):
        return []                        # "a heart that says "A OR B"": one line of text
    parts = re.split(r"\s+or\s+", message, flags=re.I)
    if len(parts) < 2:
        return []
    if re.search(r"\beither\b", parts[0], re.I):
        parts[0] = re.sub(r"\beither\s+", "", parts[0], flags=re.I)
        parts = [item for part in parts for item in re.split(r",\s*(?=[a-zA-Z])", part)]
    parts = [p.strip(" ,") for p in parts if p.strip(" ,")]
    # Leave alternative dimensions, materials and filler to the existing reader.
    detail = r"(?:\d+(?:\.\d+)?(?:\s*(?:mm|cm|inches?))?|pla|abs|petg|smth.*|something.*|whatever)"
    loads = [u for u in _LOAD_UNIT.finditer(message.lower()) if re.search(r"\d\s*$", message[:u.start()])]
    if len(parts) < 2 or len(loads) > 1 or any(re.fullmatch(detail, p, re.I) or re.match(r"(?:for\s+)?\d+(?:\.\d+)?\s*" + _LOAD_UNIT.pattern, p, re.I) for p in parts):
        return []
    return parts


SURPRISE = re.compile(r"\W*(?:please\s+)?(?:surprise me|(?:(?:make|build|print|show)(?: me)?|i want)\s+(?:something|anything)(?: (?:cool|fun|funny|random|nice|awesome))?|"
                      r"something (?:cool|fun|funny|random|nice|awesome)|(?:you|forge) (?:choose|decide|pick)|your choice|a random (?:thing|object|part)|random)(?:\s+please)?\W*", re.I)
FUN = "castle rocket robot_figure duck penguin elephant train_engine toy_car boat plane tower trophy crown snowflake chess_king cactus burger fidget_spinner snowman owl turtle".split()


# what may stand before the name of a whole model: "can you make me a small red car", not "a leash for my rabbit" or "shape it as a car"
_ONLY_ASKS = re.compile(r"\W*(?:(?:please|can|could|would|will|you|make|print|build|create|design|draw|model|generate|give|get|i|i'd|i'm|we|want|need|like|love|to|have|me|us|let'?s|hey|hi|hello|ok|just|"
                        r"a|an|the|my|our|some|one|two|three|four|five|six|\d{1,3}|small|big|little|tiny|mini|large|huge|cute|cool|simple|nice|fun|funny|basic|plain|solid|new|red|blue|green|black|white|yellow|"
                        r"orange|pink|purple|grey|gray|brown|gold|silver|3d|printed|printable|plastic|desk|desktop|pair|set|couple|of|for|kids?|"
                        r"\d+(?:\.\d+)?\s*(?:mm|cm|in|inch(?:es)?)|tall|wide|long|high|thick)[\s,]+)*", re.I)
_DOES = re.compile(r"\s+(?:that|which|who|to)\s+(?!says?\b|reads?\b|is\b|has\b|stands?\b)[a-z]+|"
                   r".*\b(?:motors?|motori[sz]ed|engines?|batter(?:y|ies)|powered|driven|electric|servos?|remote[ -]controlled|controlled|working|functional|moves|moving|walks|walking|drives|flies|rolls)\b", re.I)
# "make the car 20 mm longer" with a toy car open: a change to it
_EDIT = re.compile(r"\b(?:longer|shorter|taller|wider|narrower|bigger|smaller|larger|thicker|thinner|higher|lower|twice|double|half)\b", re.I)


_NAMED = {"bracket": ("bracket", "sheet_metal_bracket", "motor_mount"), "wheel": ("wheel", "caster"), "enclosure": ("enclosure",), "gear": ("spur_gear", "gear_pair"),
          "pulley": ("timing_pulley", "belt_drive"), "coupler": ("shaft_coupler",), "hinge": ("hinge",)}


def _other_part_named(message: str, current: dict | None):
    """"make the bracket 10 mm wider" with a wheel open: the edit names another part than the open one."""
    from .templates import TEMPLATES

    m = re.match(rf"\W*(?:(?:please|can you|could you|would you|now|ok|then)\s+)*make\s+(?:the|my|this|that)\s+(?:[a-z-]+\s+)?({'|'.join(_NAMED)})\s+(?:\d|twice|half|double|much|a bit|a little|slightly|as\s|wider|narrower|longer|shorter|taller|thicker|thinner|bigger|smaller|larger)", message, re.I)
    if not m or current is None:
        return None
    word, own = m[1].lower(), current["template"]
    made = recipe_of(current)
    name = made[0].name if made else current.get("name") or TEMPLATES[own].name
    if own in _NAMED[word] or word in name.lower() or word in TEMPLATES[own].name.lower() or own == "custom" and not made:
        return None
    return _unchanged(f"The open part is a {name.lower()}, not a {word}. To change it, say “make it …”; for another part, say “a new {word}”.")


_PERSON_SUPPORT = re.compile(
    r"\b(?:climb(?:s|ing|er|ers)?(?! (?:plants?|vines?|roses?|ivy))|mountaineer\w*|boulder(?:ing)?|belay\w*|rappel\w*|abseil\w*|"
    r"(?:climbing|safety|full[ -]body|my|a) harness|harness(?:es)? for (?:me|climbing|people)|"
    r"fall[ -]?(?:arrest|protection|restraint|prevention)|life[ -]?(?:line|safety|support)|via ferrata|zip[ -]?line|skydiv\w*|"
    r"(?:my|your|his|her|our|their|body|human)[ -]weight|(?:hold|support|carry|lift|suspend|hang|catch)\w* "
    r"(?:(?:up|a|an|the|my|our|full|grown) )*(?:me|us|someone|people|person|human|child|kid|adult|climber|body))\b")
# A real flame in or under the shade: named as a use, not a look ("flame-shaped cut-outs") and not denied ("no real flame").
_FLAME = re.compile(
    r"\b(?:(?:real|open|naked|live|actual|burning|lit) (?:flames?|fire)|candle ?flames?|wicks?|"
    r"(?:real|actual|open|traditional|ordinary|regular|normal|wax|beeswax|lit|burning|non[ -]?led)[ -]"
    r"(?:(?:tea[ -]?light|votive|pillar|taper) )?(?:candles?|tea[ -]?lights?|votives?)|(?<!tea )light (?:a|the) candle|candles? (?:that|which) (?:is|are) (?:lit|burning))\b")
_DENIED = re.compile(r"\b(?:no|not|never|without|instead of|rather than|non)\b[\w -]{0,12}$")
_PERSON_REPLY = ("FORGE won't make a clip to hold a person: climbing and fall-protection gear has to be rated and certified, and a "
                 "printed clip is neither. It can make a carabiner-style clip for keys or a bag: say “a carabiner for my keys”.")


def _unsafe_use(message, current):
    """Check before parsing can drop use words, including on edits to an open clip or shade."""

    text = " ".join(message.lower().split())

    def requested(key):
        return re.search(RECIPES[key].subject, text) or (current and (recipe_of(current) or [None])[0] is RECIPES[key])

    if _PERSON_SUPPORT.search(text) and (re.search(r"\b(?:carabiners?|backpack clips?)\b", text) or requested("carabiner_clip")):
        from . import ai
        return ai._refuse("unsupported", current, _PERSON_REPLY)
    flame = next((m for m in _FLAME.finditer(text) if not _DENIED.search(text[:m.start()])), None)
    if flame and (requested("lamp_shade") or re.search(r"\blamp ?shades?\b", text)):
        return _refusal(current, "Plastic can burn. Use LED tea lights only.")
    return None


def around(interpret: Callable) -> Callable:
    """Wraps RuleInterpreter.interpret: a size change to a part made here is read first, unless the parser makes a part
    of its own from the same words; a request the parser refuses is tried as an everyday object afterwards. Every other
    request gets the parser's own answer, unchanged."""
    @functools.wraps(interpret)
    def wrapped(self, message: str, current: dict | None, history: list[dict] | None = None):
        from . import refusals
        unsafe = _unsafe_use(message, current)
        if unsafe:
            return unsafe
        plain = re.sub(r"[?\s]*\?\s*$", "", message)       # "a plane?" and "make it longer?" ask for it politely
        if plain != message and not _QUESTION.search(plain.lower()) and not _STRENGTH.search(plain.lower()) and (
                find(_norm(plain)) or current is not None and re.match(r"\W*(?:please\s+)?(?:make|add|put|set|change|remove|delete|resize|write|engrave)\b", plain, re.I)):
            message = plain
        message, plainer_notes = phrasing.plainer(message, current)
        if plainer_notes:
            res = wrapped(self, message, current, history)
            res.action.assumptions[:0] = plainer_notes if res.spec is not None else []
            return res
        other = _other_part_named(message, current)
        if other:
            return other
        worded = None if current is None and _alternatives(message) else everyday_words.request(message, current, lambda m: wrapped(self, m, None, history))
        if worded is not None:
            return worded
        lettering = everyday_text.request(message, current)      # first: the words on a sign are nobody's alternatives
        if lettering is not None and (current is not None or lettering.spec or not _alternatives(message)):
            return lettering
        stop = refusals.opening_reply(message, current)
        if stop:
            return stop
        if _TWO_LOADS.search(message) and not _QUESTION.search(message.lower()) and find(_norm(message)):
            return _refusal(current, "Please give one load as a decimal number with its unit, for example 2.5 kg.")
        if current is None:
            options = _alternatives(message)
            for option in options:
                choice = wrapped(self, option, None, history)
                if choice.spec and not choice.errors and choice.action.action == "create":
                    choice.action.explanation = (f"I chose {choice.spec['name']}. You can ask for the other options next. "
                                                 + choice.action.explanation)
                    return choice
            if options:
                return refusals.no_choice()
            stop = refusals.unavailable_subject(message)
            if stop:
                return stop
        message, notes = _read_words(message, current)
        result = single(self, message, current, history)
        load_notes = _load_not_used(message, result)
        _say_load_is_open(result, load_notes)
        result.action.assumptions[:0] = load_notes + notes
        return result

    def single(self, message, current, history):
        # A complete model name can also name a machine or a fastener.
        text = message.lower()
        if SURPRISE.fullmatch(text):
            made = make(RECIPES[random.choice(FUN)].example, current)
            made.action.assumptions.insert(0, "You left the choice to FORGE: this one was picked at random. Ask again for another.")
            return made
        from . import everyday_vague
        wish = everyday_vague.idea(message) if current is None else None
        if wish:                                                 # "something for my desk", "a toy for my little brother"
            made = make(RECIPES[random.choice(wish[1])].example, None)
            made.action.assumptions.insert(0, everyday_vague.note(wish[0]))
            return made
        found = find(text)
        same = current is not None and (recipe_of(current) or [None])[0] is not None and found and recipe_of(current)[0].id == found[0].id
        if found and found[0].id in everyday_figures.FIGURES and not _QUESTION.search(text) and not (same and (_EDIT.search(text) or re.search(r"\b(?:the|this|my)\b", text[:found[1].end()]))):
            made = make(message, current)
            if made is not None:
                return made
        own = change(message, current) if current is not None else None
        if own is not None and own.action.action == "create":
            return own       # the request names another everyday object
        # A hole goes through the custom-part parser, outside change(). Validate the
        # cut on the current drawing too, keeping any features already appended.
        if current and re.search(r"\bholes?\b", text):
            match = _identify(current)
            if match and match[3]:
                recipe, sizes, tail, _ = match
                current = {**current, "features": recipe.build(sizes) + tail}
        res = interpret(self, message, current, history)
        if res.spec is not None and _slip(res):                # "a plane with a motor" is no mounting plate
            figure = next((RECIPES[i] for i in everyday_figures.FIGURES for said in res.action.assumptions for m in [re.match(r"Read “([^”]+)” as “", said)]
                           if m and re.search(RECIPES[i].subject, f" {m[1].lower()} ")), None)
            if figure is not None:
                return _refusal(current, f"FORGE makes {_article(figure.name)} only as one solid model in which nothing moves: say “{figure.example}” if that is what you want.")
        if own is not None and not (res.action.action == "create" and res.spec is not None and not _slip(res)) and not _their_part(self, message, current):
            return own       # a size of the open part. But "make a wheel 60 mm in diameter" is the parser's wheel, not the coaster's diameter
        return instead_of(message, current, res) or _not_a_change(message, current, res) or _no_effect(current, res) or _unsized(current, res) or _only_a_block(message, current, res) or res
    return wrapped


def _unsized(current: dict | None, res: Any) -> "Any | None":
    """The sizing run works on boxes, cylinders and tubes (fea.optimize), never on an object made here: say so instead of
    starting one that can only fail. And "I couldn't identify a supported change", with examples from this object."""
    from . import ai

    made = recipe_of(current) if current is not None else None
    if made is None or res.spec is not None or res.help is not None:
        return None
    recipe = made[0]
    name = recipe.name.lower()
    if res.action.action == "optimize":
        kg = f"{(res.action.load_n or 49.05) / G:.3g}"
        text = (f"Nothing was changed: FORGE can't size an open {name} for a load by itself. Ask “will it hold {kg} kg?” to check this one"
                + (f", or ask for a new one: “{_article(recipe.name)} for {kg} kg”." if recipe.loads else ", then make it thicker if it doesn't." if any(
                    "thicker" in z.more for z in recipe.sizes) else "."))
    elif res.action.action == "clarify" and res.action.explanation.startswith(ai.NO_CHANGE[:45]):
        text = (f"Nothing was changed: I couldn't read that as a change to the {name}. Its sizes: {', '.join(z.label for z in recipe.sizes)}. "
                f"Say e.g. “{_example_edit(recipe)}” or “make it in PETG”. To make something else, press New design first.")
    else:
        return None
    return ai.Interpretation(ai.DesignAction(action="clarify", explanation=text), None, engine="rules")


def check_features(current: dict, spec: dict, errors: list[str]) -> "Any | None":
    """Check the edited solid before the custom-part parser describes a new cut or edge treatment. In a CAD worker, as
    every build: a chamfer on all the edges of a turned shape can crash the CAD kernel itself."""
    from .engine import DesignError
    from .worker import POOL, CadBusy, CadTimeout

    added = spec.get("features", [])[len(current.get("features") or []):]
    if not any(f.get("op") in ("hole", "fillet", "chamfer") for f in added) or not recipe_of(current):
        return None
    if not errors:
        try:
            hole = len(added) == 1 and added[0]["op"] == "hole"
            sizes = POOL.run_blocking("volumes", spec, *([current] if hole else []))
            if hole and sizes[0] >= sizes[1] - 1e-6:
                return _unchanged("The hole would remove no material there.")
            return None
        except CadBusy as exc:
            return _unchanged(str(exc))
        except (DesignError, CadTimeout):
            pass
    return _unchanged("I couldn't build the part with that change. Try a smaller size.")


def _no_effect(current: dict | None, res: Any) -> "Any | None":
    """A body drawn by its first feature (a loft, a revolve, a sweep) takes nothing from the base's own length, width,
    height and diameters. An edit of only those would be reported as "Updated" while the part stays exactly as it was."""
    from . import ai
    from .templates.custom import BASE_OPS

    if current is None or res.action.action != "modify" or not res.spec or current.get("template") != "custom":
        return None
    a, b = current.get("params") or {}, res.spec.get("params") or {}
    if a == b or a.get("base_shape") not in BASE_OPS or b.get("base_shape") != a.get("base_shape") or \
            any(current.get(k) != res.spec.get(k) for k in ("features", "material", "name", "template")):
        return None
    made = recipe_of(current)
    if made:
        recipe = made[0]
        text = (f"Nothing was changed: I couldn't tell which size of the {recipe.name.lower()} you mean. It has: "
                f"{', '.join(x.label for x in recipe.sizes)}. Say e.g. “{_example_edit(recipe)}”.")
    else:
        text = ("Nothing was changed: this part's shape comes from its first feature, not from a length, width or height. "
                "Change that feature in the Steps tab.")
    return ai.Interpretation(ai.DesignAction(action="clarify", explanation=text), None, engine="rules")


# ----------------------------------------------------------------------------- how a made part is held and loaded
def supports(spec: dict, faces: list[dict]) -> tuple[list[dict], list[dict], list[float], str] | None:
    """(fixed faces, loaded faces, direction, sentence) for the strength check of a part made here, as it is used:
    a hook hangs from its screwed face and carries on its arm. `faces` are fea._faces_info's. None for the parts
    that simply stand on their bottom face, and for any other Custom Part."""
    made = recipe_of(spec)
    if made is None:
        return None
    recipe, p, _ = made
    planes = [f for f in faces if f["type"] == "PLANE" and "normal" in f]

    def facing(n: tuple[float, float, float], axis: int, at: float, tol: float = 0.05) -> list[dict]:
        return [f for f in planes if sum(a * b for a, b in zip(f["normal"], n)) > 0.999 and abs(f["center"][axis] - at) < tol]

    t = p.get("thickness", 0.0)
    if recipe.id == "desk_hook":
        # by its screw holes, not the whole top of the plate: the load pulls the plate off the desk between the bend and the first screw
        fix = [f for f in faces if f.get("hole") and abs(f["radius"] - p["hole"] / 2) < 1e-3 and abs(f["axis"][2]) > 0.99]
        load = facing((0, 0, 1), 2, -p["drop"] + t / 2)
        return (fix, load, [0.0, 0.0, -1.0], "screwed under the desk, held at its two screw holes; the load hangs on the hook's arm") if fix and load else None
    if recipe.id == "wall_hook":
        fix, load = facing((-1, 0, 0), 0, -t / 2), facing((0, 0, 1), 2, t / 2)
        return (fix, load, [0.0, 0.0, -1.0], "screwed to the wall by its back face; the load hangs on the hook's arm") if fix and load else None
    if recipe.id == "cup_holder":
        fix, load = facing((-1, 0, 0), 0, 0.0), facing((0, 0, 1), 2, _CH["floor"])
        return (fix, load, [0.0, 0.0, -1.0], "screwed to the wall by its back face; the load stands on the cup's floor") if fix and load else None
    if recipe.id == "drawer_handle":
        fix, load = facing((0, 0, -1), 2, 0.0), facing((0, 0, -1), 2, p["height"] - t)
        return (fix, load, [0.0, 0.0, 1.0], "held at its two feet; the pull acts on the underside of the bar") if fix and load else None
    if recipe.id == "phone_stand":
        a = math.radians(p["angle"])
        n = (-math.sin(a), 0.0, math.cos(a))
        fix = facing((0, 0, -1), 2, 0.0)
        load = [f for f in planes if sum(x * y for x, y in zip(f["normal"], n)) > 0.999]
        return (fix, load[:1], [math.sin(a), 0.0, -math.cos(a)], "standing on its base; the load presses square on the front of the back") if fix and load else None
    return None


# said by the modules below; kept here so that any of them can be imported first
NO_FOOD = "Printed plastic is not rated for food or for hot or aggressive liquids."
SMALL = "Keep small parts away from young children."
FLAT = "Print flat on a broad face."

# A later module that changes an earlier one waits until that one has finished loading: when everyday_fun or everyday_text
# is imported first, it is only half there while the modules below load.
LATE: list = []


def when_loaded(module, name: str, change) -> None:
    """Run `change` now if `module` already has `name`, else as soon as that module has finished loading (`run_late`)."""
    if hasattr(module, name):
        change()
    else:
        LATE.append((module, name, change))


def run_late() -> None:
    for item in [x for x in LATE if hasattr(x[0], x[1])]:
        LATE.remove(item)
        item[2]()


# more everyday objects, each in its own module: importing it registers them in RECIPES
from . import everyday_home, everyday_fun, everyday_text, everyday_bridge, everyday_shapes, everyday_more, everyday_figures, everyday_toys, everyday_toys2, everyday_toys3, everyday_models4, everyday_useful4, everyday_useful5, everyday_models5, everyday_words  # noqa: E402
MORE = tuple(m.__name__ for m in (everyday_home, everyday_fun, everyday_text, everyday_bridge, everyday_shapes, everyday_more, everyday_figures, everyday_toys, everyday_toys2, everyday_toys3, everyday_models4, everyday_useful4, everyday_useful5, everyday_models5, everyday_words))
