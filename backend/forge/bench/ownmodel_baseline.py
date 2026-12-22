"""The rules-only comparison for the go/no-go: "return the nearest example with the stated numbers put in", as plain code.

No model, no learning: a keyword choice of the nearest of the four worked examples (forge/systems/examples.py), then regular
expressions that find the sizes, counts and loads a request states and write them into that example's parameters. It never uses
FORGE's feedback (it answers the same every time) and it declines only a request that names none of the parts it knows.

    python -m forge.bench.ownmodel_exam run EXAM.json --out DIR --source-func forge.bench.ownmodel_baseline:answer
"""
from __future__ import annotations

import json
import re

from ..systems import examples

UNIT = r"(mm|cm|inches|inch|in|\")"
NUM = r"(\d+(?:\.\d+)?)"
SO = "stepperonline_17hs19_2004s1"
KNOWN = ("motor", "nema", "stepper", "plate", "wheel", "gear", "gripper", "finger", "bracket", "bearing", "shaft", "base", "deck",
         "robot", "rover", "standoff", "reduction", "arm", "chassis", "disc", "drum", "screw")


def mm(value: str, unit: str | None) -> float:
    v = float(value)
    return round(v * {"cm": 10, "in": 25.4, "inch": 25.4, "inches": 25.4, '"': 25.4}.get(unit or "mm", 1), 3)


def first(pattern: str, text: str, flags=re.I) -> tuple | None:
    m = re.search(pattern, text, flags)
    return m.groups() if m else None


def pair(text: str) -> tuple[float, float, float | None] | None:
    """A x B (x C) with the unit after any of them: the plate or deck."""
    g = first(NUM + r"\s*" + UNIT + r"?\s*(?:x|×|by)\s*" + NUM + r"\s*" + UNIT + r"?(?:\s*(?:x|×|by)\s*" + NUM + r"\s*" + UNIT + r"?)?", text)
    if g:
        unit = next((u for u in (g[5], g[3], g[1]) if u), None)
        a, b = mm(g[0], unit), mm(g[2], unit)
        return max(a, b), min(a, b), mm(g[4], unit) if g[4] else None
    g = first(NUM + r"\s*" + UNIT + r"?\s*(?:long|length)\W+(?:and|by)?\W*" + NUM + r"\s*" + UNIT + r"?\s*wide", text)
    if g:
        unit = g[3] or g[1]
        return mm(g[0], g[1] or unit), mm(g[2], unit), None
    return None


def wheel_size(text: str) -> tuple[float | None, float | None]:
    d = first(NUM + r"\s*" + UNIT + r"?\s*(?:wheels?)", text) or first(r"wheels?\W+(?:are|is)\W+" + NUM + r"\s*" + UNIT, text)
    w = first(r"wheels?[^.;]{0,40}?" + NUM + r"\s*" + UNIT + r"?\s*wide", text)
    return (mm(d[0], d[1]) if d else None), (mm(w[0], w[1]) if w else None)


def kind(text: str) -> str | None:
    t = text.lower()
    if not any(k in t for k in KNOWN):
        return None
    if any(k in t for k in ("gripper", "finger", "jaw")):
        return "gripper"
    if any(k in t for k in ("gear", "reduction", "pinion", "gearbox", "ratio")):
        return "gears"
    if any(k in t for k in ("robot", "rover", "chassis", "two wheel", "two-wheel", "mobile base", "2wd")) or "deck" in t:
        return "base"
    return "stand"


def parts(spec: dict) -> dict:
    return {p["id"]: p for p in spec["parts"]}


def motor_id(text: str) -> str:
    return SO if "stepperonline" in text.lower() or "17hs19" in text.lower() else "nema17"


def stand(text: str) -> dict:
    hw = motor_id(text)
    s = examples.motor_stand(hw)
    p = parts(s)
    dims = pair(text)
    if dims:
        p["base"]["params"].update(length=dims[0], width=dims[1], **({"thickness": dims[2]} if dims[2] else {}))
    if dims and dims[2] is None and (g := first(r"plate[^.;]{0,30}?" + NUM + r"\s*" + UNIT + r"?\s*thick|" + NUM + r"\s*" + UNIT + r"?\s*thick", text)):
        v = next((g[i:i + 2] for i in (0, 2) if g[i]), None)
        if v:
            p["base"]["params"]["thickness"] = mm(v[0], v[1])
    d, w = wheel_size(text)
    if d:
        p["wheel"]["params"]["diameter"] = d
    if w:
        p["wheel"]["params"]["width"] = w
    if hw == "nema17":
        opt = {}
        if (g := first(NUM + r"\s*mm\s*(?:long\s*)?body|body\W+(?:of\W+|is\W+)?" + NUM + r"\s*mm", text)):
            opt["body_length"] = float(g[0] or g[1])
        if (g := first(NUM + r"\s*mm\s*(?:long\s*)?shaft|shaft\W+(?:of\W+|is\W+)?" + NUM + r"\s*mm", text)):
            opt["shaft_length"] = float(g[0] or g[1])
        if opt:
            p["motor"]["params"] = opt
    if "arm" in text.lower() and "wheel" not in text.lower():
        pass
    return s


def base(text: str) -> dict:
    s = examples.robot_chassis(motor_id(text) if motor_id(text) == SO else SO)
    p = parts(s)
    dims = pair(text)
    if dims:
        p["deck"]["params"].update(length=dims[0], width=dims[1])
    d, _ = wheel_size(text)
    if d:
        p["wheel_l"]["params"]["diameter"] = d
    if (g := first(NUM + r"\s*kg", text)):
        s["duty"]["payload_kg"] = float(g[0])
    if (g := first(NUM + r"\s*(?:degrees?|°|deg)", text)):
        s["duty"]["slope_deg"] = float(g[0])
    return s


def gears(text: str) -> dict:
    s = examples.gear_reduction(SO)
    p = parts(s)
    ratio = first(NUM + r"\s*(?::|to)\s*1\b", text)
    module = first(r"module\s*" + NUM, text)
    torque = first(NUM + r"\s*n\s*[·.\- ]?\s*cm", text)
    teeth = first(r"pinion[^.;]{0,30}?(\d+)\s*teeth|(\d+)\s*(?:teeth|tooth)", text)
    m = float(module[0]) if module else 1.5
    z1 = int(next(x for x in teeth if x)) if teeth else None
    if ratio:
        r = float(ratio[0])
        z1 = z1 or next((z for z in range(18, 41) if abs(round(r * z) / z / r - 1) < 1e-6), 18)
        z2 = round(r * z1)
    else:
        z1, z2 = z1 or 18, 45
    p["pinion"]["params"].update(teeth=z1, module=m)
    p["gear"]["params"]["teeth"] = z2
    if torque:
        s["duty"]["load_torque_ncm"] = float(torque[0])
    p["back"]["params"].pop("length", None)
    p["back"]["params"].pop("width", None)
    s["links"] += [{"set": "back.width", "to": "max(84, pinion.module * (gear.teeth + 2) + 26)"},
                   {"set": "back.length", "to": "max(120, pinion.module * (pinion.teeth + gear.teeth) / 2 + pinion.module * (gear.teeth + 2) + 30)"}]
    b = first(r"\b(6000|6200|625|608|688|626)\b", text)
    if b:
        for pid in ("bearing_back", "bearing_front"):
            p[pid]["hardware"] = f"bearing_{b[0]}"
    return s


def gripper(text: str) -> dict:
    s = examples.gripper(SO)
    p = parts(s)
    if (g := first(r"fingers?[^.;]{0,30}?" + NUM + r"\s*" + UNIT + r"?\s*long|" + NUM + r"\s*" + UNIT + r"?\s*(?:long\s*)?fingers?", text)):
        v = next((g[i:i + 2] for i in (0, 2) if g[i]), None)
        if v:
            p["finger_a"]["params"]["length"] = mm(v[0], v[1])
    if (g := first(r"fingers?[^.;]{0,60}?" + NUM + r"\s*" + UNIT + r"?\s*wide|(?:and|x)\s*" + NUM + r"\s*" + UNIT + r"?\s*wide", text)):
        v = next((g[i:i + 2] for i in (0, 2) if g[i]), None)
        if v:
            p["finger_a"]["params"]["width"] = mm(v[0], v[1])
    if (g := first(r"\b(?:pick|hold|grips?|opens?)\b[^.;]{0,40}?" + NUM + r"\s*" + UNIT + r"?\s*(?:wide|across)|" + NUM + r"\s*" + UNIT + r"?\s*wide\s*(?:object|part|thing)", text)):
        v = next((g[i:i + 2] for i in (0, 2) if g[i]), None)
        if v:
            s["duty"]["object_width"] = mm(v[0], v[1])
    if (g := first(NUM + r"\s*(?:g|grams?)\b", text)):
        s["duty"]["payload_kg"] = float(g[0]) / 1000
    elif (g := first(NUM + r"\s*kg", text)):
        s["duty"]["payload_kg"] = float(g[0])
    return s


def answer(request: str, history: list[dict] | None = None) -> str:
    """The baseline: a JSON answer for the exam runner."""
    k = kind(request)
    if k is None:
        return json.dumps({"cannot": "FORGE has no parts for that."})
    return json.dumps({"spec": {"stand": stand, "base": base, "gears": gears, "gripper": gripper}[k](request), "notes": []})
