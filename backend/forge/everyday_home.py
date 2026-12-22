"""More everyday objects for the offline rule-based parser, on the same footing as forge/everyday.py: a storage bin,
a cable holder, a key rack, a toilet roll holder, a soap dish, a plant pot and its saucer, a bowl, a bookend, a
battery holder, a tea light holder and a napkin holder.

Each is a Recipe of everyday.py (fixed rules that turn a few sizes into Custom Part features; nothing here is AI).
This module only adds recipes: it is imported at the end of everyday.py and registers itself there (`_register`).
Three of everyday.py's functions are wrapped, not edited, so that its reading code stays as it is:
`_norm` (for a request that names one of these objects: "five hooks" is read as "5 hooks"),
`_unsafe` (a load the peg estimate says breaks it) and `supports` (how the two wall-mounted ones are held and loaded).

Defaults are FORGE's own choices unless a line names a source."""
from __future__ import annotations

import math
import re

from . import everyday as ev
from .everyday import G, HEIGHT, LENGTH, NO_FOOD, THICK, WALL, WIDTH, Recipe, Size, _box, _drill, _hole, _prism, _r, _rect
from .materials import MATERIALS

C = ev._NUM + r"(?![\d.])(?!\s*(?:mm|millimet))"     # a number that counts things: never one with a unit
SCREW = (r"{M}\s*(?:wood\s+|pan[\s-]head\s+)?(?:screws?|screw\s+holes?|holes?)\b",)


def _turn(profile: list[tuple[float, float]], mode: str = "add", cx: float = 0.0, cy: float = 0.0) -> dict:
    return {"op": "revolve", "profile": [[_r(a), _r(b)] for a, b in profile], "mode": mode, "angle": 360, "cx": _r(cx), "cy": _r(cy)}


def _whole(p: dict, name: str, what: str) -> list[str]:
    return [] if abs(p[name] - round(p[name])) < 1e-6 else [f"The number of {what} must be a whole number ({p[name]:g} was asked for)."]


def _count(name: str, label: str, default: int, lo: int, hi: int, things: str, why: str = "") -> Size:
    """A size that counts things ("5 hooks", "hooks: 5")."""
    return Size(name, label, default, lo, hi, (), (), (), (C + rf"[\s-]*(?:{things})\b", rf"\b(?:{things})\s*(?::|=|of)?\s*" + C), unit="pcs", why=why)


# ---- storage bin
def _bin_frame(p: dict) -> dict:
    w, n = p["wall"], int(round(p["dividers"]))
    return {"n": n, "floor": max(2.0, w), "cell": (p["length"] - 2 * w - n * w) / (n + 1), "r": 4.0}


def _bin_build(p: dict) -> list[dict]:
    f, L, W, w = _bin_frame(p), p["length"], p["width"], p["wall"]
    feats = [_box(-L / 2, L / 2, -W / 2, W / 2, 0, p["height"], f["r"])]
    for i in range(f["n"] + 1):
        x0 = -L / 2 + w + i * (f["cell"] + w)
        feats.append(_box(x0, x0 + f["cell"], -W / 2 + w, W / 2 - w, f["floor"], p["height"] + 1, max(1.0, f["r"] - w), mode="cut"))
    return feats


def _bin_read(f: list[dict]) -> dict:
    out, cell = f[0]["sections"], f[1]["sections"][0]
    w = (out[0]["width"] - cell["width"]) / 2
    return {"length": out[0]["length"], "width": out[0]["width"], "height": out[1]["z"], "wall": w,
            "dividers": round((out[0]["length"] - w) / (cell["length"] + w)) - 1}


def _bin_limits(p: dict) -> list[str]:
    e = _whole(p, "dividers", "dividers")
    if e:
        return e
    f = _bin_frame(p)
    if f["cell"] < 12:
        e.append(f"With {f['n']} dividers each compartment of a bin {p['length']:g} mm long would be {max(f['cell'], 0):.1f} mm long; FORGE keeps at least 12 mm.")
    if p["width"] - 2 * p["wall"] < 12:
        e.append(f"Walls of {p['wall']:g} mm leave under 12 mm inside a bin {p['width']:g} mm wide.")
    if p["height"] < f["floor"] + 8:
        e.append(f"The bin must be at least {f['floor'] + 8:g} mm high: its floor is {f['floor']:g} mm and FORGE keeps 8 mm of depth.")
    return e


def _bin_fit(p: dict, stated: set, hints: dict) -> list[str]:
    if "cells" in hints and "dividers" not in stated:
        p["dividers"] = float(hints["cells"] - 1)
        stated.add("dividers")
        return [f"{hints['cells']:g} compartments: {p['dividers']:g} dividers across its length."]
    return []


def _bin_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    f = _bin_frame(p)
    inside = f"{f['cell']:.4g} × {p['width'] - 2 * p['wall']:g} mm inside and {p['height'] - f['floor']:g} mm deep"
    return [(f"An open bin, {inside}, " if f["n"] == 0 else f"{f['n'] + 1} compartments, each {inside}, ") +
            f"on a {f['floor']:g} mm floor. No lid. {NO_FOOD}"]


STORAGE_BIN = Recipe(
    "storage_bin", "Storage bin",
    r"\b(?:\d+[\s-]*(?:compartments?|sections?)\s+)?(?:(?:storage|parts|screw|drawer|desk|small\s+parts|sorting)\s+(?:bins?|organi[sz]ers?|dividers?|inserts?|containers?|caddy)|"
    r"organi[sz]ers?|containers?|bins?)\b",
    (Size("length", "length", 150, 40, 300, ("long", "length"), ("longer",), ("shorter",), (r"{N}(?=\s*by\s*\d)",)),
     Size("width", "width", 100, 40, 300, ("wide", "width"), ("wider",), ("narrower",), (r"#\s*by\s*{N}",)),
     Size("height", "height", 50, 15, 200, ("tall", "high", "height", "deep", "depth"), ("taller", "higher", "deeper"), ("lower", "shallower"),
          (r"#\s*by\s*#\s*by\s*{N}",)),
     Size("wall", "wall", 2, 1.2, 6, **WALL),
     _count("dividers", "dividers", 0, 0, 5, "dividers?|partitions?|separators?")),
    _bin_build, _bin_read,
    own="storage parts screw screws drawer desk small sorting bin bins organizer organiser organizers container containers caddy insert inserts divider dividers "
        "partition partitions separator separators compartment compartments section sections open stackable workshop garage tidy bits nuts bolts things stuff "
        "rectangular x",
    limits=_bin_limits, fit=_bin_fit, notes=_bin_notes,
    example="a storage bin", printing="Print it as drawn, open side up, no supports.")


# ---- cable holder (open slots in a block on the desk)
_CB = {"room": 0.6, "web": 5.4, "end": 5.0, "floor": 3.0}


def _cable_frame(p: dict) -> dict:
    d, n = p["cable"] + _CB["room"], int(round(p["slots"]))
    pitch = d + _CB["web"]
    return {"d": d, "n": n, "pitch": pitch, "length": (n - 1) * pitch + d + 2 * _CB["end"], "zc": _CB["floor"] + d / 2, "height": _CB["floor"] + 1.5 * d}


def _cable_build(p: dict) -> list[dict]:
    f, W = _cable_frame(p), p["depth"]
    feats = [_box(-f["length"] / 2, f["length"] / 2, -W / 2, W / 2, 0, f["height"], 2.0)]
    for i in range(f["n"]):
        x = (i - (f["n"] - 1) / 2) * f["pitch"]
        feats += [_drill((x, -W / 2 - 1, f["zc"]), (x, W / 2 + 1, f["zc"]), f["d"]),
                  _box(x - f["d"] / 2, x + f["d"] / 2, -W / 2 - 1, W / 2 + 1, f["zc"], f["height"] + 1, mode="cut")]
    return feats


def _cable_read(f: list[dict]) -> dict:
    base, d = f[0]["sections"][0], f[1]["diameter"]
    return {"cable": d - _CB["room"], "depth": base["width"], "slots": round((base["length"] - d - 2 * _CB["end"]) / (d + _CB["web"])) + 1}


def _cable_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    f = _cable_frame(p)
    return [f"A block {f['length']:g} mm long and {f['height']:g} mm high with {f['n']} open slots {f['d']:g} mm wide ({_CB['room']:g} mm more than the cable). "
            "The cables lie in the slots; nothing clips them in. It has no screw holes: stick it to the desk with double-sided tape."]


CABLE_HOLDER = Recipe(
    "cable_holder", "Cable holder",
    r"\b(?:(?:cables?|cords?|charger|wires?)\s+(?:holders?|organi[sz]ers?|combs?|tidy|tidies|managers?|management|racks?|docks?|guides?)|"
    r"(?:holder|organi[sz]er|comb)\s+for\s+(?:my\s+|the\s+)?(?:\w+\s+)?(?:cables|cords|wires))\b",
    (Size("cable", "cable diameter", 5, 2, 12, ("cable", "cable diameter", "cord", "wire", "diameter", "dia"), ("bigger", "larger"), ("smaller",),
          (r"{M}\s*(?:thick\s+|diameter\s+|wide\s+)?(?:cables?|cords?|wires?)\b",), why="most USB and charger cables are thinner; measure yours"),
     Size("depth", "depth", 20, 12, 50, ("deep", "depth", "wide", "width"), ("deeper", "wider"), ("shallower", "narrower")),
     _count("slots", "slots", 5, 1, 6, "(?:#\\s*)?(?:slots?|cables|cords|wires|channels?|grooves?)")),
    _cable_build, _cable_read,
    own="cable cables cord cords charger chargers wire wires usb holder holders organizer organiser comb tidy manager management rack dock guide desk table "
        "edge bedside nightstand slot slots channel channels groove grooves tape stick",
    limits=lambda p: _whole(p, "slots", "slots"), notes=_cable_notes,
    example="a cable holder for my desk", printing="Print it as drawn, slots up, no supports.")


# ---- pegs that carry a load: the key rack's and the toilet roll holder's arm
def peg_stress(d: float, length: float) -> float:
    """Bending stress in MPa at the root of a round peg for 1 kg at its end: σ = 32·F·L / (π·d³)."""
    return 32 * G * length / (math.pi * d ** 3)


def _peg_length(p: dict) -> float:
    """From the plate face to the outer face of the head or stop."""
    return p["reach"] + (_KR["cap"] if "hooks" in p else _RH["cap"])


def _peg_text(p: dict, what: str, material: str, hints: dict | None) -> str:
    m, per_kg = MATERIALS[material], peg_stress(p["diameter"], _peg_length(p))
    load = (hints or {}).get("load_n")
    if not load:
        return (f"Beam estimate: {per_kg:.1f} MPa of bending at the root of {what} per kilogram at its end (σ = 32·F·L / (π·d³)); {m['name']} is listed at "
                f"{m['tensile_mpa']:g} MPa. It prints upright, its layers across it: the weakest way. Ask “will it hold 2 kg?” for a finite-element check.")
    kg, sigma = float(f"{load / G:.3g}"), per_kg * load / G
    sf = m["tensile_mpa"] / sigma
    return (f"For {kg:g} kg at the end of {what} the beam estimate (σ = 32·F·L / (π·d³)) gives {sigma:.1f} MPa: a safety factor of {sf:.1f} on {m['name']}'s "
            f"listed {m['tensile_mpa']:g} MPa" + ("" if sf >= ev.SF_AIM else f", under the {ev.SF_AIM:g} FORGE aims for") +
            ". An estimate, not a promise: it prints with its layers across it, the weakest way; the screws and the wall are not checked.")


def _peg_fit(recipe_id: str, what: str):
    def fit(p: dict, stated: set, hints: dict) -> list[str]:
        load = hints.get("load_n")
        if not load or "diameter" in stated:
            return []
        strength, was, hi = MATERIALS[hints.get("material", "pla")]["tensile_mpa"], p["diameter"], ev.RECIPES[recipe_id].size("diameter").hi
        while p["diameter"] + 0.5 <= hi and strength / (peg_stress(p["diameter"], _peg_length(p)) * load / G) < ev.SF_AIM:
            p["diameter"] += 0.5
        return [f"{what.capitalize()} made {p['diameter']:g} mm across for the {load / G:.3g} kg (FORGE aims for a safety factor of {ev.SF_AIM:g} in its beam "
                "estimate)."] if p["diameter"] != was else []
    return fit


def _peg_overload(p: dict, what: str, hints: dict) -> list[str]:
    load = hints.get("load_n")
    if not load:
        return []
    m = MATERIALS[hints.get("material", "pla")]
    sigma = peg_stress(p["diameter"], _peg_length(p)) * load / G
    return [f"By the beam estimate {load / G:.3g} kg at the end of {what} ({p['diameter']:g} mm across, {_peg_length(p):g} mm long) bends it to {sigma:.0f} MPa, a "
            f"safety factor of {m['tensile_mpa'] / sigma:.1f} on {m['name']}'s listed {m['tensile_mpa']:g} MPa. FORGE does not build it for a load with less than "
            f"{ev.SF_LEAST:g}: say a smaller load, a thicker or shorter one, or a stronger material."] if m["tensile_mpa"] / sigma < ev.SF_LEAST else []


# ---- key rack (drawn lying on its back: the pegs point up)
_KR = {"plate": 40.0, "end": 20.0, "cap": 1.5, "peg_y": -8.0, "hole_y": 12.0}


def _rack_frame(p: dict) -> dict:
    n = int(round(p["hooks"]))
    return {"n": n, "length": (n - 1) * p["spacing"] + 2 * _KR["end"], "top": p["thickness"] + _peg_length(p)}


def _rack_build(p: dict) -> list[dict]:
    f, t, r, c = _rack_frame(p), p["thickness"], p["diameter"] / 2, _KR["cap"]
    L, W = f["length"], _KR["plate"]
    peg = [(0, 0), (r, 0), (r, t + p["reach"] - c), (r + c, t + p["reach"]), (r + c, f["top"]), (0, f["top"])]
    return ([_box(-L / 2, L / 2, -W / 2, W / 2, 0, t, 4.0), _hole(-L / 2 + 10, _KR["hole_y"], p["hole"]), _hole(L / 2 - 10, _KR["hole_y"], p["hole"])]
            + [_turn(peg, cx=(i - (f["n"] - 1) / 2) * p["spacing"], cy=_KR["peg_y"]) for i in range(f["n"])])


def _rack_read(f: list[dict]) -> dict:
    plate, prof = f[0]["sections"], f[3]["profile"]
    t, s = plate[1]["z"], f[4]["cx"] - f[3]["cx"]
    return {"spacing": s, "reach": prof[3][1] - t, "diameter": 2 * prof[1][0], "thickness": t, "hole": f[1]["diameter"],
            "hooks": round((plate[0]["length"] - 2 * _KR["end"]) / s) + 1}


def _rack_limits(p: dict) -> list[str]:
    e = _whole(p, "hooks", "hooks")
    if p["spacing"] < p["diameter"] + 12:
        e.append(f"Pegs {p['diameter']:g} mm across must be at least {p['diameter'] + 12:g} mm apart: their heads are 3 mm wider and a key ring needs "
                 f"9 mm between them (they are {p['spacing']:g} mm apart).")
    return e


def _rack_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    f = _rack_frame(p)
    return [f"A plate {f['length']:g} × {_KR['plate']:g} mm with {f['n']} round pegs {p['spacing']:g} mm apart, each with a wider head, and two {p['hole']:g} mm "
            f"holes{ev._for_4mm(p['hole'])}. It is drawn lying on its back, as it prints.",
            _peg_text(p, "a peg", material, hints)]


KEY_RACK = Recipe(
    "key_rack", "Key rack",
    r"\b(?:\d+[\s-]*(?:hooks?|pegs?|keys?)\s+)?(?:keys?\s+(?:racks?|holders?|organi[sz]ers?|boards?|hanger\s+racks?|rails?)|"
    r"(?:rack|holder|board|rail)\s+(?:for|to\s+hang|to\s+hold)\s+(?:my\s+|the\s+|our\s+)?(?:\w+\s+)?keys)\b",
    (Size("spacing", "peg spacing", 30, 20, 70, ("spacing", "peg spacing", "hook spacing", "apart"), (), ()),
     Size("reach", "peg length", 25, 10, 50, ("peg length", "hook length", "reach", "long", "length"), ("longer",), ("shorter",)),
     Size("diameter", "peg diameter", 8, 5, 14, ("peg diameter", "hook diameter", "diameter", "dia", "thick pegs")),
     Size("thickness", "plate thickness", 5, 3, 10, ("plate thickness", "thick", "thickness"), ("thicker",), ("thinner",)),
     Size("hole", "screw holes", 4.5, 2.5, 6, ("holes", "hole", "screw holes", "screw hole"), (), (), SCREW, why="4 mm screws"),
     _count("hooks", "hooks", 5, 2, 7, "hooks?|pegs?|keys?")),
    _rack_build, _rack_read,
    own="key keys rack racks holder holders organizer organiser board rail hanger hook hooks peg pegs wall door hallway entrance entryway hall hang hangs hanging "
        "hung screw screws screwed mount mounted mounting plate two head heads load weight carry carries ring rings",
    limits=_rack_limits, fit=_peg_fit("key_rack", "pegs"), notes=_rack_notes, loads=True,
    example="a key rack with 5 hooks", printing="Print it lying on its back, pegs up, no supports.")


# ---- toilet roll holder (drawn lying on its back: the arm points up)
_RH = {"w": 60.0, "h": 90.0, "hole_y": 33.0, "stop": 3.0, "cap": 2.0}


def _roll_build(p: dict) -> list[dict]:
    t, r, s = p["thickness"], p["diameter"] / 2, _RH["stop"]
    top = t + p["reach"]
    return [_box(-_RH["w"] / 2, _RH["w"] / 2, -_RH["h"] / 2, _RH["h"] / 2, 0, t, 6.0), _hole(0, -_RH["hole_y"], p["hole"]), _hole(0, _RH["hole_y"], p["hole"]),
            _turn([(0, 0), (r, 0), (r, top - s), (r + s, top), (r + s, t + _peg_length(p)), (0, t + _peg_length(p))])]


def _roll_read(f: list[dict]) -> dict:
    t, prof = f[0]["sections"][1]["z"], f[3]["profile"]
    return {"reach": prof[3][1] - t, "diameter": 2 * prof[1][0], "thickness": t, "hole": f[1]["diameter"]}


def _roll_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    return [f"A {_RH['w']:g} × {_RH['h']:g} mm plate with two {p['hole']:g} mm holes{ev._for_4mm(p['hole'])} and a round arm {p['reach']:g} mm long, {p['diameter']:g} mm "
            f"across, with a {p['diameter'] + 2 * _RH['stop']:g} mm end stop: your roll's core must be wider than that and the roll shorter than the arm. Measure them.",
            _peg_text(p, "the arm", material, hints)]


ROLL_HOLDER = Recipe(
    "roll_holder", "Toilet roll holder",
    r"\b(?:(?:toilet|loo|bathroom)[\s-]+(?:paper|roll|tissue)(?:\s+roll)?\s+(?:holders?|hangers?|dispensers?)|(?:holder|hanger)\s+for\s+(?:my\s+|the\s+|an?\s+)?"
    r"(?:toilet|loo)\s+(?:paper|rolls?))\b",
    (Size("reach", "arm length", 115, 60, 160, ("arm length", "arm", "long", "length", "reach"), ("longer",), ("shorter",),
          why="a roll up to about 110 mm wide; measure yours"),
     Size("diameter", "arm diameter", 25, 16, 36, ("arm diameter", "diameter", "dia", "thick arm")),
     Size("thickness", "plate thickness", 5, 4, 10, ("plate thickness", "thick", "thickness"), ("thicker",), ("thinner",)),
     Size("hole", "screw holes", 4.5, 3, 6, ("holes", "hole", "screw holes", "screw hole"), (), (), SCREW, why="4 mm screws")),
    _roll_build, _roll_read,
    own="toilet loo bathroom paper roll rolls tissue holder holders hanger dispenser wall arm stop plate screw screws screwed mount mounted mounting two "
        "hang hangs hanging load weight carry carries core",
    fit=_peg_fit("roll_holder", "arm"), notes=_roll_notes, loads=True,
    example="a toilet roll holder", printing="Print it lying on its back, arm up, no supports.")


# ---- soap dish
_SD = {"floor": 3.0, "slot": 4.0, "pitch": 12.0}


def _soap_frame(p: dict) -> dict:
    inner = p["length"] - 2 * p["wall"]
    n = max(int((inner - 16 + (_SD["pitch"] - _SD["slot"])) // _SD["pitch"]), 1)
    return {"n": n, "r": min(10.0, p["width"] / 4), "slot_l": p["width"] - 2 * p["wall"] - 16}


def _soap_build(p: dict) -> list[dict]:
    f, L, W, w = _soap_frame(p), p["length"], p["width"], p["wall"]
    feats = [_box(-L / 2, L / 2, -W / 2, W / 2, 0, p["height"], f["r"]),
             _box(-L / 2 + w, L / 2 - w, -W / 2 + w, W / 2 - w, _SD["floor"], p["height"] + 1, max(f["r"] - w, 1.0), mode="cut")]
    for i in range(f["n"]):
        x = (i - (f["n"] - 1) / 2) * _SD["pitch"]
        feats.append(_box(x - _SD["slot"] / 2, x + _SD["slot"] / 2, -f["slot_l"] / 2, f["slot_l"] / 2, -1, _SD["floor"] + 1, mode="cut"))
    return feats


def _soap_read(f: list[dict]) -> dict:
    out, cut = f[0]["sections"], f[1]["sections"][0]
    return {"length": out[0]["length"], "width": out[0]["width"], "height": out[1]["z"], "wall": (out[0]["width"] - cut["width"]) / 2}


def _soap_limits(p: dict) -> list[str]:
    e = []
    if p["height"] < _SD["floor"] + 5:
        e.append(f"The dish must be at least {_SD['floor'] + 5:g} mm high: its floor is {_SD['floor']:g} mm.")
    return e


def _soap_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    f = _soap_frame(p)
    return [f"{f['n']} drain slots, {_SD['slot']:g} × {f['slot_l']:g} mm, go through the {_SD['floor']:g} mm floor: the water runs out underneath, so stand it "
            "where that does no harm. It has no feet and no separate tray."]


SOAP_DISH = Recipe(
    "soap_dish", "Soap dish",
    r"\b(?:soap\s+(?:dish(?:es)?|holders?|savers?|rests?|racks?)|sponge\s+(?:holders?|dish(?:es)?|rests?|racks?))\b",
    (Size("length", "length", 130, 80, 200, **LENGTH, patterns=(r"{N}(?=\s*by\s*\d)",)),
     Size("width", "width", 90, 60, 150, **WIDTH, patterns=(r"#\s*by\s*{N}",)),
     Size("height", "height", 25, 8, 60, ("tall", "high", "height", "deep", "depth"), ("taller", "higher", "deeper"), ("lower", "shallower"), (r"#\s*by\s*#\s*by\s*{N}",)),
     Size("wall", "wall", 2.4, 1.6, 5, **WALL)),
    _soap_build, _soap_read,
    own="soap sponge dish dishes holder holders saver rest rack bar bathroom shower sink kitchen drain drains draining drainage slot slots hole holes water wet x",
    limits=_soap_limits, notes=_soap_notes,
    example="a soap dish", printing="Print it as drawn, open side up, no supports.")


# ---- round open things with a flared wall: plant pot, saucer, bowl
def _flared(rt: float, rb: float, h: float, w: float, floor: float) -> list[tuple[float, float]]:
    """(r, z) of a round open vessel: outside radius rb at the foot and rt at the rim, its wall at least `w` thick square
    to itself. The last few millimetres below the rim stand upright, so that the rim's outer edge is square, not sharp."""
    c, rim = 1.0, min(3.0, h / 4)
    a = math.atan2(rt - rb, h - rim - c)
    wh = w / math.cos(a)
    return [(0, 0), (rb - c, 0), (rb, c), (rt, h - rim), (rt, h), (rt - wh, h), (rb + (rt - rb) * (floor - c) / (h - rim - c) - wh, floor), (0, floor)]


def _flared_read(prof: list) -> tuple[float, float, float]:
    """(rim diameter, height, wall) of `_flared`'s profile."""
    a = math.atan2(prof[3][0] - prof[2][0], prof[3][1] - prof[2][1])
    return 2 * prof[4][0], prof[4][1], (prof[4][0] - prof[5][0]) * math.cos(a)


_POT = {"floor": 3.0, "hole": 6.0, "foot": 0.75}


def _pot_build(p: dict) -> list[dict]:
    rt, n = p["top"] / 2, int(round(p["holes"]))
    rb = _POT["foot"] * rt
    feats = [_turn(_flared(rt, rb, p["height"], p["wall"], _POT["floor"]))]
    return feats + ([_hole(0, 0, _POT["hole"])] if n == 1 else
                    [{"op": "circular_holes", "count": n, "pcd": _r(rb), "diameter": _POT["hole"], "depth": 0.0, "start_angle": 0.0, "cx": 0.0, "cy": 0.0}])


def _pot_read(f: list[dict]) -> dict:
    top, h, w = _flared_read(f[0]["profile"])
    return {"top": top, "height": h, "wall": w, "holes": 1 if f[1]["op"] == "hole" else f[1]["count"]}


def _pot_limits(p: dict) -> list[str]:
    e = _whole(p, "holes", "drainage holes")
    if p["height"] < 0.3 * p["top"]:
        e.append(f"A pot {p['top']:g} mm across must be at least {math.ceil(0.3 * p['top'])} mm tall (it is {p['height']:g} mm); for something shallower say “a bowl”.")
    return e


def _pot_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    n, base = int(round(p["holes"])), _POT["foot"] * p["top"]
    return [f"{p['top']:g} mm across at the rim and {base:g} mm at its base, with {n} drainage hole{'s' if n > 1 else ''} of {_POT['hole']:g} mm in the "
            f"{_POT['floor']:g} mm floor: water runs out. For under it say “a saucer for a {base:g} mm pot”.",
            f"{MATERIALS[material]['name']} softens at about {MATERIALS[material]['max_temp_c']:g} °C in FORGE's table: a pot in strong sun behind glass can sag. "
            "Whether the print stays watertight between its layers is not checked."]


PLANT_POT = Recipe(
    "plant_pot", "Plant pot",
    r"\b(?:(?:plant|flower|herb|succulent|cactus|seedling|nursery|garden)\s*pots?|flowerpots?|planters?)\b",
    (Size("top", "top diameter", 120, 50, 250, ("top", "top diameter", "rim", "diameter", "dia", "across", "wide", "width"), ("bigger", "larger", "wider"), ("smaller", "narrower")),
     Size("height", "height", 100, 30, 250, **HEIGHT),
     Size("wall", "wall", 2.4, 1.6, 6, **WALL),
     _count("holes", "drainage holes", 4, 1, 6, "(?:drain(?:age)?\\s+)holes?")),
    _pot_build, _pot_read,
    own="plant plants flower flowers herb herbs succulent succulents cactus seedling seedlings nursery garden pot pots flowerpot planter planters round tapered "
        "drain drains drainage hole holes soil water watering balcony windowsill indoor outdoor rim base",
    limits=_pot_limits, notes=_pot_notes,
    example="a plant pot", printing="Print it as drawn, open end up, no supports.")

_SAUCER_ROOM = 20.0   # "a saucer for a 90 mm pot": this much wider inside, at its floor, than the pot's base


def _saucer_rb(p: dict) -> float:
    return max(p["diameter"] / 2 - p["height"] * math.tan(math.radians(30)), 0.6 * p["diameter"] / 2)


def _saucer_build(p: dict) -> list[dict]:
    return [_turn(_flared(p["diameter"] / 2, _saucer_rb(p), p["height"], p["wall"], max(2.0, p["wall"])))]


def _saucer_read(f: list[dict]) -> dict:
    d, h, w = _flared_read(f[0]["profile"])
    return {"diameter": d, "height": h, "wall": w}


def _saucer_inside(p: dict) -> float:
    return 2 * _saucer_build(p)[0]["profile"][6][0]


def _saucer_fit(p: dict, stated: set, hints: dict) -> list[str]:
    if "pot" not in hints:
        return []
    if "diameter" not in stated:
        size = SAUCER.size("diameter")
        for d in range(int(size.lo), int(size.hi) + 1):
            p["diameter"] = float(d)
            if _saucer_inside(p) >= hints["pot"] + _SAUCER_ROOM:
                break
        stated.add("diameter")
    floor = _saucer_inside(p)
    if floor < hints["pot"] + _SAUCER_ROOM:
        return []  # _clash explains the shortfall
    return [f"Read {hints['pot']:g} mm as the pot's diameter at its base. Made {p['diameter']:g} mm across: {floor:g} mm of flat floor inside, "
            f"{floor - hints['pot']:g} mm more than the pot."]


def _saucer_limits(p: dict) -> list[str]:
    need = max(2.0, p["wall"]) + 4
    return [f"The saucer must be at least {need:g} mm high: its floor is {need - 4:g} mm and FORGE keeps a 4 mm rim above it."] if p["height"] < need else []


SAUCER = Recipe(
    "saucer", "Saucer",
    r"\b(?:(?:(?:plant|flower)\s*pot\s+|flowerpot\s+|plant\s+|pot\s+|drip\s+)?saucers?)\b",
    (Size("diameter", "diameter", 120, 50, 300, **ev.DIAMETER),
     Size("height", "height", 15, 6, 40, ("tall", "high", "height", "deep", "depth"), ("taller", "higher", "deeper"), ("lower", "shallower")),
     Size("wall", "wall", 2.4, 1.6, 5, **WALL)),
    _saucer_build, _saucer_read,
    own="saucer saucers plant plants flower pot pots flowerpot planter drip drips water catch catches under round rim base",
    limits=_saucer_limits, fit=_saucer_fit,
    notes=lambda p, m, h=None: [f"A round saucer with {_saucer_inside(p):g} mm of flat floor inside and a rim {p['height'] - max(2.0, p['wall']):g} mm above it. "
                                "Whether the print stays watertight between its layers is not checked."],
    example="a saucer for a 90 mm pot", printing="Print it as drawn, open side up, no supports.")


def _bowl_rb(p: dict) -> float:
    return max(p["diameter"] / 2 - p["height"] * math.tan(math.radians(35)), 0.35 * p["diameter"] / 2)


def _bowl_build(p: dict) -> list[dict]:
    return [_turn(_flared(p["diameter"] / 2, _bowl_rb(p), p["height"], p["wall"], max(2.0, p["wall"])))]


def _bowl_read(f: list[dict]) -> dict:
    d, h, w = _flared_read(f[0]["profile"])
    return {"diameter": d, "height": h, "wall": w}


def _bowl_limits(p: dict) -> list[str]:
    prof = _flared(p["diameter"] / 2, _bowl_rb(p), p["height"], p["wall"], max(2.0, p["wall"]))
    e = []
    if p["height"] < max(2.0, p["wall"]) + 6:
        e.append(f"The bowl must be at least {max(2.0, p['wall']) + 6:g} mm high for a {max(2.0, p['wall']):g} mm floor.")
    elif prof[6][0] < 8:
        e.append(f"A bowl {p['diameter']:g} mm across with {p['wall']:g} mm walls has under 16 mm of floor inside: make it wider or its walls thinner.")
    return e


BOWL = Recipe(
    "bowl", "Bowl",
    r"\b(?:bowls?|dish(?:es)?)\b",
    (Size("diameter", "diameter", 120, 50, 250, **ev.DIAMETER),
     Size("height", "height", 45, 10, 120, ("tall", "high", "height", "deep", "depth"), ("taller", "higher", "deeper"), ("lower", "shallower")),
     Size("wall", "wall", 2.4, 1.6, 6, **WALL)),
    _bowl_build, _bowl_read,
    own="bowl bowls dish dishes trinket trinkets ring rings jewelry jewellery key keys catch-all catchall change coin coins snack snacks fruit pet dog cat candy "
        "sweets nut nuts round open hallway bedside entryway desk food water rim",
    limits=_bowl_limits,
    notes=lambda p, m, h=None: [f"A round bowl {2 * _bowl_rb(p):.0f} mm across at its foot and {p['height'] - max(2.0, p['wall']):g} mm deep inside; its wall leans out "
                                f"under 45° so that it prints without supports. {NO_FOOD} Fine for keys, coins and other dry things."],
    example="a bowl 120 mm across", printing="Print it as drawn, open side up, no supports.")


# ---- bookend
_BE = {"wedge": 12.0}


def _bookend_build(p: dict) -> list[dict]:
    t, w, k = p["thickness"], p["width"], _BE["wedge"]
    return [_box(0, p["depth"], -w / 2, w / 2, 0, t), _box(0, t, -w / 2, w / 2, 0, p["height"]),
            _prism([_rect(t, 0, t + k, -w / 2, w / 2), _rect(t + k, 0, t + 0.5, -w / 2, w / 2)])]


def _bookend_read(f: list[dict]) -> dict:
    base, up = f[0]["sections"], f[1]["sections"]
    return {"height": up[1]["z"], "width": base[0]["width"], "depth": base[0]["length"], "thickness": base[1]["z"]}


def _bookend_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    return [f"An L: the first books stand on its {p['depth']:g} mm base and their weight holds it; the upright is {p['height']:g} mm tall with a "
            f"{_BE['wedge']:g} mm wedge in the corner. What row of books it holds is not calculated: tall or leaning books can still bend or slide it."]


BOOKEND = Recipe(
    "bookend", "Bookend",
    r"\bbook[\s-]?ends?\b",
    (Size("height", "height", 150, 80, 220, **HEIGHT),
     Size("width", "width", 100, 60, 180, **WIDTH),
     Size("depth", "base length", 110, 60, 200, ("base length", "base", "deep", "depth", "long", "length"), ("deeper", "longer"), ("shallower", "shorter")),
     Size("thickness", "thickness", 4, 2.4, 8, **THICK)),
    _bookend_build, _bookend_read,
    own="bookend bookends book books shelf shelves upright base wedge l l-shaped pair",
    notes=_bookend_notes,
    example="a bookend", printing="Print it on its side, the L flat on the bed, no supports.")


# ---- battery holder (storage: pockets in a block, no contacts)
# Cell sizes as given in Wikipedia, read 2026-12-16: "AA battery" (citing IEC 60086-2): 13.7–14.5 mm in diameter, 49.5–50.5 mm
# long; "AAA battery": 10.5 mm in diameter, 44.5 mm long. The pocket is made for the largest diameter.
AA = {"d": 14.5, "l": 50.5}
AAA = {"d": 10.5, "l": 44.5}
_BH = {"room": 0.5, "web": 2.4, "floor": 2.0}


def _batt_frame(p: dict) -> dict:
    n = int(round(p["cells"]))
    rows = 1 if n <= 6 else 2
    d = p["cell"] + _BH["room"]
    return {"n": n, "rows": rows, "cols": math.ceil(n / rows), "d": d, "pitch": d + _BH["web"], "height": p["depth"] + _BH["floor"]}


def _batt_build(p: dict) -> list[dict]:
    f = _batt_frame(p)
    L, W = f["cols"] * f["pitch"] + _BH["web"], f["rows"] * f["pitch"] + _BH["web"]
    return ([_box(-L / 2, L / 2, -W / 2, W / 2, 0, f["height"], 2.0)] +
            [_hole((i - (f["cols"] - 1) / 2) * f["pitch"], (j - (f["rows"] - 1) / 2) * f["pitch"], f["d"], p["depth"])
             for j in range(f["rows"]) for i in range(f["cols"])])


def _batt_read(f: list[dict]) -> dict:
    base, d = f[0]["sections"][0], f[1]["diameter"]
    pitch = d + _BH["web"]
    return {"cell": d - _BH["room"], "depth": f[1]["depth"], "cells": round((base["length"] - _BH["web"]) / pitch) * round((base["width"] - _BH["web"]) / pitch)}


def _batt_limits(p: dict) -> list[str]:
    e = _whole(p, "cells", "cells")
    if not e and p["cells"] > 6 and int(round(p["cells"])) % 2:
        e.append(f"More than 6 cells stand in two rows, so their number must be even ({p['cells']:g} was asked for): say {p['cells'] - 1:g} or {p['cells'] + 1:g}.")
    return e


def _batt_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    f = _batt_frame(p)
    kind = next((f" An {k} cell is up to {c['d']:g} mm across and {c['l']:g} mm long (IEC 60086-2, as given in Wikipedia): it stands {c['l'] - p['depth']:g} mm out."
                 for k, c in (("AA", AA), ("AAA", AAA)) if abs(p["cell"] - c["d"]) < 1e-6 and p["depth"] < c["l"]), " Measure your cells.")
    return [f"For storage only: it has no contacts and powers nothing. {f['n']} pockets in {'one row' if f['rows'] == 1 else 'two rows'}, each {f['d']:g} mm across "
            f"({_BH['room']:g} mm more than the cell) and {p['depth']:g} mm deep.{kind}"]


BATTERY_HOLDER = Recipe(
    "battery_holder", "Battery holder",
    r"\b(?:(?:\d+\s*(?:x\s*)?)?(?:(?:aaa?|double[\s-]a|triple[\s-]a)\s+)?(?:batter(?:y|ies)|cells?)\s+(?:holders?|storage|organi[sz]ers?|caddy|caddies|racks?|dispensers?|stands?)|"
    r"(?:holder|storage|organi[sz]er|caddy|rack|stand)\s+for\s+(?:my\s+|the\s+|some\s+)?(?:\d+\s*(?:x\s*)?)?(?:(?:aaa?|double[\s-]a|triple[\s-]a|spare|old|rechargeable)\s+)*batter(?:y|ies))\b",
    (Size("cell", "cell diameter", AA["d"], 8, 35, ("cell diameter", "battery diameter", "cell", "diameter", "dia"), ("bigger", "larger"), ("smaller",),
          (r"{N}\s*(?:wide\s+|diameter\s+|thick\s+)?(?:cells?|batter(?:y|ies))\b",), why="an AA cell, IEC 60086-2 as given in Wikipedia"),
     Size("depth", "pocket depth", 25, 10, 70, ("pocket depth", "deep", "depth", "tall", "high", "height"), ("deeper", "taller"), ("shallower", "lower"),
          why="half an AA cell"),
     _count("cells", "cells", 4, 2, 12, "(?:x\\s*)?(?:(?:aaa?|double[\\s-]a|triple[\\s-]a|spare|rechargeable)\\s+)?(?:batter(?:y|ies)|cells?|pockets?)|(?:x\\s*)?aaa?")),
    _batt_build, _batt_read,
    own="battery batteries cell cells aa aaa double triple a holder holders storage organizer organiser caddy rack dispenser stand pocket pockets spare old "
        "rechargeable row rows block drawer x",
    limits=_batt_limits, notes=_batt_notes,
    variants=((r"\b(?:aaa|triple[\s-]a)\b", {"cell": AAA["d"], "depth": 22}, "Sized for AAA cells."),),
    example="a holder for 4 AA batteries", printing="Print it as drawn, pockets up, no supports.")


# ---- tea light holder
# "approximately 38 mm in diameter by 16 mm high": Wikipedia, "Tealight", read 2026-12-16.
TEALIGHT = {"d": 38.0, "h": 16.0}
_TL = {"room": 1.5, "floor": 4.0}


def _tea_build(p: dict) -> list[dict]:
    ri, c = (p["cup"] + _TL["room"]) / 2, 1.0
    ro, h = ri + p["wall"], _TL["floor"] + p["depth"]
    return [_turn([(0, 0), (ro - c, 0), (ro, c), (ro, h - c), (ro - c, h), (ri, h), (ri, _TL["floor"]), (0, _TL["floor"])])]


def _tea_read(f: list[dict]) -> dict:
    prof = f[0]["profile"]
    return {"cup": 2 * prof[5][0] - _TL["room"], "depth": prof[5][1] - prof[6][1], "wall": prof[2][0] - prof[5][0]}


def _tea_notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    m = MATERIALS[material]
    return [f"A round holder with a pocket {p['cup'] + _TL['room']:g} mm across and {p['depth']:g} mm deep. A tea light is about {TEALIGHT['d']:g} mm across and "
            f"{TEALIGHT['h']:g} mm high (Wikipedia); measure yours.",
            f"Heat: made for an LED tea light. It has not been checked with a flame: printed plastic softens with heat ({m['name']} at about {m['max_temp_c']:g} °C in "
            "FORGE's table) and can burn. Never leave a burning candle in it."]


TEA_LIGHT_HOLDER = Recipe(
    "tea_light_holder", "Tea light holder",
    r"\b(?:tea[\s-]?lights?(?:\s+candle)?\s+(?:holders?|stands?|cups?)|(?:holder|stand)\s+for\s+(?:an?\s+|my\s+|the\s+)?tea[\s-]?lights?|candle[\s-]?(?:holders?|stands?)|"
    r"votive\s+holders?)\b",
    (Size("cup", "tea light diameter", TEALIGHT["d"], 30, 80, ("tea light diameter", "tea light", "tealight", "candle diameter", "candle", "diameter", "dia"), (), (),
          (r"{N}\s*(?:wide\s+|diameter\s+)?(?:tea[\s-]?lights?|candles?)\b",), why="about 38 mm, as given in Wikipedia; measure yours"),
     Size("depth", "pocket depth", 12, 5, 40, ("pocket depth", "deep", "depth"), ("deeper",), ("shallower",)),
     Size("wall", "wall", 6, 2.4, 20, **WALL)),
    _tea_build, _tea_read,
    own="tea light lights tealight tealights candle candles votive holder holders stand cup led flame round table pocket decoration",
    notes=_tea_notes,
    example="a tea light holder", printing="Print it as drawn, pocket up, no supports.")


# ---- napkin holder
_NH = {"base": 4.0, "foot": 15.0}


def _napkin_build(p: dict) -> list[dict]:
    w, t, g = p["width"], p["thickness"], p["slot"]
    b = g / 2 + t + _NH["foot"]
    return [_box(-w / 2, w / 2, -b, b, 0, _NH["base"], 3.0),
            _box(-w / 2 + 3, w / 2 - 3, g / 2, g / 2 + t, 0, p["height"]), _box(-w / 2 + 3, w / 2 - 3, -g / 2 - t, -g / 2, 0, p["height"])]


def _napkin_read(f: list[dict]) -> dict:
    base, side = f[0]["sections"][0], f[1]["sections"]
    return {"width": base["length"], "height": side[1]["z"], "slot": 2 * (side[0]["y"] - side[0]["width"] / 2), "thickness": side[0]["width"]}


NAPKIN_HOLDER = Recipe(
    "napkin_holder", "Napkin holder",
    r"\b(?:(?:napkin|serviette|letter|mail|envelope|post)\s+(?:holders?|stands?|racks?)|(?:holder|stand|rack)\s+for\s+(?:my\s+|the\s+|our\s+)?(?:paper\s+)?"
    r"(?:napkins|serviettes|letters|mail|envelopes))\b",
    (Size("width", "width", 140, 80, 200, ("wide", "width", "long", "length"), ("wider", "longer"), ("narrower", "shorter")),
     Size("height", "height", 90, 40, 150, **HEIGHT),
     Size("slot", "slot", 30, 10, 60, ("slot", "slot width", "gap", "opening", "deep", "depth"), ("deeper",), ("shallower",)),
     Size("thickness", "wall thickness", 3, 2, 6, ("wall thickness", "thick", "thickness", "walls", "wall"), ("thicker",), ("thinner",))),
    _napkin_build, _napkin_read,
    own="napkin napkins serviette serviettes letter letters mail envelope envelopes post paper holder holders stand rack table kitchen dining desk upright slot gap "
        "side sides wall walls base",
    notes=lambda p, m, h=None: [f"Two upright sides {p['width'] - 6:g} mm wide and {p['height'] - _NH['base']:g} mm above the base, {p['slot']:g} mm apart, on a base "
                                f"{p['slot'] + 2 * p['thickness'] + 2 * _NH['foot']:g} mm deep. Napkins stand between them."],
    example="a napkin holder", printing="Print it as drawn, sides up, no supports.")


# A wider slot in the same two-sided stand, without assuming a tool fits.
TOOL_STAND = Recipe(
    "tool_stand", "Tool stand",
    r"\b(?:(?:nail[ -]?gun|tool) stand|stand for (?:my |a |the )?(?:nail[ -]?gun|tool))\b",
    (*NAPKIN_HOLDER.sizes[:2], Size("slot", "slot", 75, 61, 120, ("slot", "gap", "opening")), NAPKIN_HOLDER.sizes[3]),
    _napkin_build, _napkin_read, own="tool nail gun stand gap slot",
    notes=lambda p, *_: [f"Open stand with a {p['slot']:g} mm gap. Check the fit and stability with the tool disconnected and unloaded."],
    example="a tool stand", printing=NAPKIN_HOLDER.printing)


# ----------------------------------------------------------------------------- registration in everyday.py
HOME: dict[str, Recipe] = {r.id: r for r in (STORAGE_BIN, CABLE_HOLDER, KEY_RACK, ROLL_HOLDER, SOAP_DISH, SAUCER, PLANT_POT, BOWL, BOOKEND, BATTERY_HOLDER,
                                             TEA_LIGHT_HOLDER, NAPKIN_HOLDER)}
_PEGS = {"key_rack": "a peg", "roll_holder": "the arm"}
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12}
_COUNTED = (r"\d+(?:\.\d+)?\s*mm\s+(?:cables|cords|wires)|hooks?|pegs?|keys|dividers?|partitions?|separators?|compartments?|sections?|slots?|cables|cords|wires|channels?|grooves?|cells?|pockets?|"
            r"(?:aaa?\s+|spare\s+|rechargeable\s+)?batter(?:y|ies)|aaa?\b|drain(?:age)?\s+holes?")


def _norm(message: str, _plain=ev._norm) -> str:
    """everyday._norm, and for a request that names one of the objects here: a number word before something these recipes count as its digit, and a pot's or a dish's "4 holes" as drainage holes."""
    t = _plain(message)
    found = ev.find(t)
    if found is None or found[0].id not in HOME:
        return t
    t = re.sub(rf"\b({'|'.join(_WORDS)})(?=\s+(?:{_COUNTED}))", lambda m: str(_WORDS[m.group(1)]), t)
    if found[0].id == "key_rack":       # its pegs, in the request's word for them: a later "hooks" is not a second thing, a wall hook
        t = re.sub(r"\bhooks?\b", "pegs", t)
    if found[0].id == "plant_pot":
        t = re.sub(r"(\d)\s+holes?\b", r"\1 drainage holes", t)
    return t


def _unsafe(recipe: Recipe, p: dict, hints: dict, _plain=ev._unsafe) -> list[str]:
    return _peg_overload(p, _PEGS[recipe.id], hints) if recipe.id in _PEGS else _plain(recipe, p, hints)


def _supports(spec: dict, faces: list[dict], _plain=ev.supports):
    """The two wall-mounted ones are drawn lying on their backs: held by the back face (z = 0), the load on one end face,
    down the wall (−Y). Harsher than a load spread along a peg. Every other part: everyday.supports."""
    made = ev.recipe_of(spec)
    if made is None or made[0].id not in _PEGS:
        return _plain(spec, faces)
    recipe, p, _ = made
    top = p["thickness"] + _peg_length(p)
    planes = [f for f in faces if f["type"] == "PLANE" and "normal" in f]
    fix = [f for f in planes if f["normal"][2] < -0.999 and abs(f["center"][2]) < 0.05]
    load = [f for f in planes if f["normal"][2] > 0.999 and abs(f["center"][2] - top) < 0.05]
    what = "the load pulls down the wall on the end of its arm"
    if recipe.id == "key_rack" and load:
        load = [min(load, key=lambda f: f["center"][0])]
        what = "the load pulls down the wall on the end of the leftmost peg"
    return (fix, load, [0.0, -1.0, 0.0], f"screwed to the wall by its back face; {what}") if fix and load else None


def _register() -> None:
    ev.RECIPES.update(HOME)
    ev.RECIPES[TOOL_STAND.id] = TOOL_STAND
    ev.PRIMARY.update({"bowl": "diameter", "saucer": "diameter", "plant_pot": "top"})
    ev.HAS.update({      # what each one has anyway: "with drain slots" is not something left out
        "soap_dish": ((r"\bdrain(?:age|ing|s)?\b(?:\s+(?:slots?|holes?))?", ""),), "plant_pot": ((r"\bdrain(?:age|ing|s)?\b(?:\s+holes?)?|\bwith\s+holes\b", ""),),
        "key_rack": ((r"\b(?:hooks|pegs|screw\s+holes)\b", ""),), "cable_holder": ((r"\b(?:slots|channels|grooves)\b", ""),),
        "battery_holder": ((r"\b(?:pockets|cells)\b", ""),), "napkin_holder": ((r"\b(?:an?\s+)?(?:flat\s+)?base\b", ""),), "bookend": ((r"\bbase\b", ""),)})
    ev.SCREWS.update({"key_rack": 2, "roll_holder": 2})
    ev.BARE.update({"tea_light_holder": (r"^(?:candle|votive)", "Read it as a holder for a tea light; FORGE has no recipe for a taller candle."),
                    "bowl": (r"^dish", "Read “dish” as a shallow bowl.")})
    ev.HINTS += (("saucer", "pot", r"(?:for|under|fits?)\s+(?:an?\s+|my\s+)?{N}\s*(?:wide\s+|diameter\s+)?(?:plant\s*|flower\s*)?(?:pots?|planters?)\b"),
                 ("storage_bin", "cells", C + r"[\s-]*(?:compartments?|sections?|cells?|pockets?)\b"))
    ev._norm, ev._unsafe, ev.supports = _norm, _unsafe, _supports


_register()
