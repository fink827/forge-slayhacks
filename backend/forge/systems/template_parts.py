"""What a made part's template needs bought with it, which is no part of the system of its own: the page's parts list
(view.bom) and the build package (package.py) both list it from here.

- Purchased solids the template models with the part: a motor mount's NEMA 17 motor and its four motor screws, a hinge's pin.
- A solid the template models that is bought, not made: a belt drive's closed-loop belt (`bought_solids` marks it purchased,
  so it gets no print file and no made line).
- What the holes the template cuts are for: the four screws of an enclosure's lid, the set screws of a shaft coupler, of a
  timing pulley's hub, of a belt drive's two pulleys and of a motor mount's coupler, the ball bearing a bearing housing's
  seat is cut for, and the tyre a wheel's tyre groove is cut for.

What a joint of the system adds (its screws, its set screws) is a part of the system and is listed as one; what the template
leaves to whatever the part is fixed to (a motor mount's foot screws, a bearing housing's bolts, a wheel's mounting-hole
screws, the shafts of a gear pair, the belt of a lone timing pulley) is not listed, because its size depends on that.

Each row has ids of its own: "<part>/<what><n>", and "screw_<part>/<what><n>" for a screw (the page groups screws by that
prefix). They name no part of the system; `of` names the part the row belongs to."""
from __future__ import annotations

import dataclasses
from typing import Any

from .. import engine, fasteners
from ..materials import MATERIALS
from ..templates.base import Component
from .library import LIBRARY

SCREW_SOURCE = "ISO 4762 (socket head cap screws); length series ISO 888"
LID_GAP = 0.7          # enclosure.py cuts each lid hole this much larger than the boss's pilot hole


def bought_solids(template: str, comps: list[Component]) -> list[Component]:
    """A belt drive's belt is a bought belt (its template says so, and a single part's BOM lists it as bought): marked
    purchased, so it is no made part of the system."""
    if template != "belt_drive":
        return comps
    return [dataclasses.replace(c, purchased=True) if c.name == "Belt" else c for c in comps]


def _metric(tap_drill: float, sizes: dict) -> str | None:
    """The coarse metric size whose tap drill (d − P) is this hole, among `sizes`."""
    return next((k for k, t in fasteners.ISO_COARSE.items() if k in sizes and abs(t["d"] - t["P"] - tap_drill) <= 0.15), None)


def _set_screws(tap_drill: float, rooms: list[float]) -> list[str]:
    """The ISO 4026 set screw for each tapped hole, by the rule a set screw joint uses (joints.py): the longest that does not
    stand out of a wall `room` deep, from the outside to the shaft under it."""
    size = _metric(tap_drill, fasteners.SET_SCREW)
    out = []
    for room in rooms:
        L = fasteners.set_screw_length(size, room) if size else None
        out.append(f"ISO 4026 {size}×{L:g}" if L else f"{size} set screw, shorter than the {room:g} mm wall (no ISO 4026 length is)" if size
                   else f"Set screw for the Ø{tap_drill:g} mm tapped hole")
    return out


def lid_screws(built) -> list[dict]:
    """The screws an enclosure's lid takes. The template models the lid's four holes over four pilot holes in the bosses,
    but no screw (it is not a joint of the system): the metric size whose tap drill is the pilot and that passes through the
    lid's hole, in the shortest ISO 888 length that clears the lid and goes 1.5 × d into the pilot (the rule systems/joints.py
    asks of a tap-drill hole in plastic), or the longest that fits the pilot when none is that short.
    [{part, label, size, length_mm, engagement_mm, meets_minimum, printed, pilot_mm, hole_mm, qty, row}]"""
    from .view import PRINTED

    out = []
    for p in built.parts.values():
        sp = built.resolved.spec.part(p.id) if p.kind == "made" and not p.bought else None
        if getattr(sp, "template", None) != "enclosure":     # a part with no template has no template parts
            continue
        v = built.resolved.values[p.id]
        if not (v["bosses"] and v["lid"]):
            continue
        pilot, lid = float(v["screw_hole_diameter"]), float(v["lid_thickness"])
        hole, depth = pilot + LID_GAP, float(v["height"]) - float(v["floor"]) - 0.8      # the pilot starts 0.8 mm above the floor
        size = next((k for k, t in fasteners.ISO_COARSE.items() if k in fasteners.SOCKET_HEAD and abs(t["d"] - t["P"] - pilot) <= 0.15
                     and t["d"] < hole), None)
        if size is None:
            continue
        try:
            sc = fasteners.select_screw(size, lid, None, 1.5)
            if sc["engagement_mm"] > depth - 0.5:
                sc = fasteners.select_screw(size, lid, depth, 1.5, 0.5)
        except ValueError:
            continue
        out.append({"part": p.id, "label": p.label, "size": size, "length_mm": sc["length_mm"], "engagement_mm": sc["engagement_mm"],
                    "meets_minimum": sc["meets_minimum"], "printed": p.material in PRINTED, "pilot_mm": pilot, "hole_mm": hole, "qty": 4,
                    "row": _row(p.id, "lid", sc["designation"], 4, SCREW_SOURCE, screw=True)})
    return out


def _row(pid: str, what: str, name: str, qty: int, source: str | None, screw: bool = False, material: str = "purchased",
         volume: float | None = None, mass: float | None = None) -> dict:
    return {"part": name, "qty": qty, "ids": [f"{'screw_' if screw else ''}{pid}/{what}{k + 1}" for k in range(qty)],
            "material": material, "volume_cm3": volume, "mass_g": mass, "process": "Purchased", "source": source, "of": pid}


def _modelled(pid: str, what: str, c: Component, qty: int, name: str, source: str | None) -> dict:
    """A purchased solid the template models: its measured mass, unless the solid is only an envelope (a motor)."""
    if c.reference:
        return _row(pid, what, name, qty, source)
    vol = engine.volume(c.shape, c.adaptive_volume)
    return _row(pid, what, name, qty, source, material=MATERIALS[c.material]["name"], volume=round(vol / 1000, 3),
                mass=round(vol / 1000 * MATERIALS[c.material]["density"], 2))


def rows(built) -> list[dict]:
    """The rows of what every made part's template needs bought with it (see the module's words), in the parts' order."""
    from ..templates.belt_drive import BeltDriveTemplate
    from ..templates.bearing_housing import BEARINGS
    from ..templates.pulley import PROFILES

    lids = {ls["part"]: ls["row"] for ls in lid_screws(built)}
    out: list[dict] = []
    for p in built.parts.values():
        sp = built.resolved.spec.part(p.id) if p.kind == "made" and not p.bought else None
        t = getattr(sp, "template", None)                  # None for a library part, or a part with no template
        if t is None:
            continue
        v, pid = built.resolved.values[p.id], p.id
        comps = {c.name: w for c, w in zip(p.components, p.world)}     # the placed solid, by the template's name for it
        if t == "motor_mount":
            motor = comps["Motor"]
            out.append(_modelled(pid, "motor", motor, 1, motor.bom_name, LIBRARY["nema17"].source))
            screws = [w for c, w in zip(p.components, p.world) if c.purchased and c.name.startswith("Screw")]
            out.append(_row(pid, "motor", screws[0].bom_name.removesuffix(" socket head cap screw"), len(screws), SCREW_SOURCE, screw=True))
            # the coupler's two Ø2.5 holes, one over the motor's Ø5 shaft and one over the output shaft
            D = float(v["coupler_diameter"])
            for k, name in enumerate(_set_screws(2.5, [(D - 5.0) / 2, (D - float(v["shaft_diameter"])) / 2])):
                out.append(_row(pid, f"coupler{'ab'[k]}", name, 1, fasteners.SET_SCREW_SOURCE, screw=True))
        elif t == "hinge":
            pin = comps["Pin"]
            out.append(_modelled(pid, "pin", pin, 1, pin.bom_name, None))
        elif t == "belt_drive":
            tpl = BeltDriveTemplate()
            g = tpl._g(v)
            pr = PROFILES[v["profile"]]
            out.append(_row(pid, "belt", f"{pr['label']} closed-loop timing belt, {g['belt_teeth']} teeth ({g['L']:g} mm), "
                                         f"{float(v['belt_width']):g} mm wide", 1,
                            f"{g['belt_teeth']} teeth × the {pr['label']} pitch of {pr['p']:g} mm: the belt drive's centre distance "
                            f"is solved for this whole number of teeth ({g['C']:.1f} mm)"))
            for side, teeth, bore, ds in (("driver", v["driver_teeth"], v["driver_bore"], True), ("driven", v["driven_teeth"], v["driven_bore"], False)):
                q = tpl._pulley_params(v, int(teeth), float(bore), ds)
                out += _hub_set_screws(pid, side, q)
        elif t == "enclosure" and pid in lids:
            out.append(lids[pid])
        elif t == "shaft_coupler" and v["set_screws"]:
            n, D = int(v["set_screws"]), float(v["outer_diameter"])
            names = _set_screws(float(v["set_screw_diameter"]), [(D - float(v["bore_a_diameter"])) / 2] * n
                                + [(D - float(v["bore_b_diameter"])) / 2] * n)
            out += _grouped(pid, "set", names, fasteners.SET_SCREW_SOURCE)
        elif t == "timing_pulley":
            out += _hub_set_screws(pid, "set", v)
        elif t == "bearing_housing":
            code = str(v["bearing"])
            d, D, B = BEARINGS[code]
            item = LIBRARY.get(f"bearing_{code}")
            out.append(_row(pid, "bearing", "Ball bearing %s (%g × %g × %g mm)" % (code, d, D, B), 1,
                            item.source if item else "ISO 15 boundary dimensions (radial bearings)"))
        elif t == "wheel" and v["tire_groove"] and not v["include_tire"]:
            gd, gw = float(v["tire_groove_depth"]), float(v["tire_groove_width"])
            out.append(_row(pid, "tyre", "Rubber tire / O-ring, ID ≈ %.1f mm, cross-section ≈ %.1f mm" % (float(v["diameter"]) - 2 * gd, gw), 1,
                            f"The wheel's tyre groove, {gw:g} mm wide and {gd:g} mm deep: the inside diameter is the groove's bottom "
                            "(the wheel's Ø less twice the depth), the cross-section its width. A tyre or O-ring of about that size is stretched into it"))
    return out


def _hub_set_screws(pid: str, what: str, q: dict[str, Any]) -> list[dict]:
    """A timing pulley's hub set screws (pulley.py cuts set_screws holes of set_screw_diameter in a hub_diameter hub)."""
    n, hub = int(q["set_screws"]), float(q["hub_diameter"])
    if not n or hub <= 0:
        return []
    return _grouped(pid, what, _set_screws(float(q["set_screw_diameter"]), [(hub - float(q["bore_diameter"])) / 2] * n),
                    fasteners.SET_SCREW_SOURCE)


def _grouped(pid: str, what: str, names: list[str], source: str) -> list[dict]:
    """One row for each name, counted: a coupler's two bores of one size take one set screw."""
    out: list[dict] = []
    for name in dict.fromkeys(names):
        out.append(_row(pid, f"{what}{len(out) + 1}." if len(set(names)) > 1 else what, name, names.count(name), source, screw=True))
    return out
