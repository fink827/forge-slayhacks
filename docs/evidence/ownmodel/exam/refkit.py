"""Building blocks for the exam's reference systems: plain functions that return SystemSpec fragments.

Every reference of the PRACTICE set is made from these, and then built by FORGE and graded by backend/forge/bench/ownmodel_exam.py.
They are the examiner's own way of putting FORGE's parts together, written from architect.RULES and examples.py only.
A part's id is its role here; a model is free to choose others.
"""
from __future__ import annotations

import copy
from typing import Any

from forge.systems import examples

SO = "stepperonline_17hs19_2004s1"


def empty(name: str, ground: str) -> dict:
    return {"kind": "system", "name": name, "ground": ground, "parts": [], "links": [], "mates": [], "joints": []}


def add(spec: dict, parts=(), links=(), mates=(), joints=(), duty=None) -> dict:
    spec["parts"] += list(parts)
    spec["links"] += list(links)
    spec["mates"] += list(mates)
    spec["joints"] += list(joints)
    if duty:
        spec["duty"] = duty
    return spec


def plate(pid: str, length: float, width: float, thickness: float, material="petg", name=None, **extra) -> dict:
    return {"id": pid, "template": "mounting_plate", "name": name or pid.replace("_", " ").title(), "material": material,
            "params": {"length": length, "width": width, "thickness": thickness, "corner_holes": False, **extra}}


def box(pid: str, length: float, width: float, height: float, material="petg", name=None) -> dict:
    return {"id": pid, "template": "custom", "name": name or pid.replace("_", " ").title(), "material": material,
            "params": {"base_shape": "box", "length": length, "width": width, "height": height}}


def cyl(pid: str, diameter: float, height: float, material="petg", name=None, shape="cylinder") -> dict:
    return {"id": pid, "template": "custom", "name": name or pid.replace("_", " ").title(), "material": material,
            "params": {"base_shape": shape, "diameter": diameter, "height": height}}


def mate(a: str, b: str, kind="against", **kw) -> dict:
    return {"a": a, "b": b, "kind": kind, **kw}


def bolt(at: str, through: list[str], into: str | None = None, size="M3", **kw) -> dict:
    j = {"kind": "bolt", "at": at, "size": size, "through": through, **kw}
    if into:
        j["into"] = into
    return j


def spacer_pair(spec: dict, lower: str, upper: str, gap: float, spots: list[tuple[Any, Any]], tag: str, d: float = 9,
                first: bool = True) -> None:
    """Spacers of height `gap` between plate `lower` and plate `upper`, a screw into each end. `spots` are (dx, dy) on lower.top."""
    for i, (dx, dy) in enumerate(spots, 1):
        s = f"{tag}_{i}"
        spec["parts"].append(cyl(s, d, gap, name=f"Standoff {tag} {i}"))
        if i > 1:
            spec["links"].append({"set": f"{s}.height", "to": f"{tag}_1.height", "why": "equal standoffs"})
        spec["mates"].append(mate(f"{lower}.top", f"{s}.bottom", dx=dx, dy=dy))
        spec["joints"] += [bolt(f"{s}.bottom", [lower], s), bolt(f"{s}.top", [upper], s)]
    spec["mates"].append(mate(f"{lower}.top", f"{upper}.bottom", offset=f"{tag}_1.height"))


def corners(l: str | float, w: str | float, inset: float = 7, kx: float = 1, ky: float = 1):
    """Four spots near the corners of a plate (expressions in its own length and width)."""
    return [(f"{sx} * ({l} / 2 - {inset}) * {kx}", f"{sy} * ({w} / 2 - {inset}) * {ky}") for sx, sy in ((1, 1), (-1, 1), (-1, -1), (1, -1))]


def stack(n: int, l: float, w: float, t: float, gaps: list[float], d: float = 9, material="petg", six: bool = False) -> dict:
    """n plates one above the other on standoffs; `gaps[k]` between plate k+1 and k+2. Layers alternate their screw spots,
    so the screws of one layer don't meet those of the next in the plate between."""
    spec = empty(f"{n}-plate stack", "p1")
    for k in range(1, n + 1):
        spec["parts"].append(plate(f"p{k}", l, w, t, material))
        if k > 1:
            spec["links"] += [{"set": f"p{k}.length", "to": "p1.length"}, {"set": f"p{k}.width", "to": "p1.width"}]
    for k in range(1, n):
        spots = (six_spots("p1.length", "p1.width", 7) if six else corners("p1.length", "p1.width", 7)) if k % 2 else [
            (f"{sx} * (p1.length / 2 - 7 - 18)", f"{sy} * (p1.width / 2 - 7)") for sx, sy in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
        spacer_pair(spec, f"p{k}", f"p{k + 1}", gaps[k - 1], spots, f"standoff{k}", d)
    return spec


def motor_under(spec: dict, plate_id: str, motor="m1", hw="nema17", dx: Any = 0, dy: Any = 0, options: dict | None = None,
                angle: float = 0) -> None:
    """A motor behind (under) a plate, its shaft up through the plate, four screws, the pilot through."""
    spec["parts"].append({"id": motor, "hardware": hw, "name": "Motor " + motor, **({"params": options} if options else {})})
    spec["mates"].append(mate(f"{plate_id}.bottom", f"{motor}.face", dx=dx, dy=dy, **({"angle": angle} if angle else {})))
    spec["joints"] += [{"kind": "pass", "at": f"{motor}.pilot", "through": [plate_id], "clearance": 0.3}]
    spec["joints"] += [bolt(f"{motor}.mount_{i}", [plate_id], size=None) for i in (1, 2, 3, 4)]
    for j in spec["joints"][-4:]:
        j.pop("size", None)


def stand(motor_hw="nema17", body_length=40, plate_l=90, plate_w=70, plate_t=6, wheel_d=60, wheel_w=15, shaft_length=None,
          material="petg") -> dict:
    s = examples.motor_stand(motor_hw)
    P = {p["id"]: p for p in s["parts"]}
    P["base"]["params"].update(length=plate_l, width=plate_w, thickness=plate_t)
    P["wheel"]["params"].update(diameter=wheel_d, width=wheel_w)
    opts = {"body_length": body_length}
    if shaft_length:
        opts["shaft_length"] = shaft_length
    P["motor"]["params"] = opts
    for p in s["parts"]:
        if "material" in p:
            p["material"] = material
    for m in s["mates"]:
        if m["a"] == "base.top":      # the upright flush with the plate's end, so the wheel stands clear of the plate
            m["dx"] = "-(base.length / 2 - bracket.base_length / 2)"
    return s


def set_material(spec: dict, material: str) -> dict:
    for p in spec["parts"]:
        if p.get("template") and "bought_from" not in p:
            p["material"] = material
    return spec


def legs_under(spec: dict, plate_id: str, n_dxdy: list, d: float, h: float, mat="petg", tag="leg") -> None:
    """Round legs under a plate, a screw up through each into the plate."""
    for i, (dx, dy) in enumerate(n_dxdy, 1):
        spec["parts"].append(cyl(f"{tag}_{i}", d, h, mat, name=f"Leg {i}"))
        if i > 1:
            spec["links"].append({"set": f"{tag}_{i}.height", "to": f"{tag}_1.height"})
        spec["mates"].append(mate(f"{plate_id}.bottom", f"{tag}_{i}.top", dx=dx, dy=dy))
        spec["joints"].append(bolt(f"{tag}_{i}.top", [plate_id], f"{tag}_{i}"))


def six_spots(l, w, inset=7):
    return corners(l, w, inset) + [(0, f"{sy} * ({w} / 2 - {inset})") for sy in (1, -1)]


# ---------------------------------------------------------------------------------------------- more families
LIP = 1


def seat(bearing: str, part: str, thick: str, inside_up: bool) -> dict:
    """A bearing pressed into `part` (as thick as the bearing is wide), a 1 mm lip behind it: see architect.RULES."""
    return {"kind": "pass", "at": f"{bearing}.outer", "through": [part], "clearance": 0.0, "reverse": not inside_up,
            "depth": f"{part}.{thick} - {LIP}", "opening": f"{bearing}.outer_diameter - 2.6"}


def output_on_shaft(spec: dict, kind: str, host: str, offset: str, mat="petg", **kw) -> None:
    """A disc / arm / drum / wheel / gear on the shaft `host` (a motor.shaft or shaft.axis interface)."""
    if kind == "disc":
        spec["parts"].append(cyl("disc", kw.get("d", 60), kw.get("h", 6), mat, name="Disc"))
        spec["mates"].append(mate(host, "disc.bottom", offset=offset))
        spec["joints"].append({"kind": "pass", "at": host, "through": ["disc"], "clearance": 0.1})
    elif kind == "drum":
        spec["parts"].append(cyl("drum", kw.get("d", 25), kw.get("h", 30), mat, name="Drum"))
        spec["mates"].append(mate(host, "drum.bottom", offset=offset))
        spec["joints"].append({"kind": "pass", "at": host, "through": ["drum"], "clearance": 0.1})
    elif kind == "arm":
        L, W, T = kw.get("arm", (100, 14, 6))
        pid = kw.get("pid", "arm")
        spec["parts"].append(box(pid, L, W, T, mat, name=pid.title()))
        spec["mates"].append(mate(host, f"{pid}.bottom", offset=offset, dx=f"{kw.get('sign', 1)} * ({pid}.length / 2 - 12)"))
        spec["joints"].append({"kind": "pass", "at": host, "through": [pid], "clearance": 0.1})
    elif kind == "wheel":
        spec["parts"].append({"id": kw.get("pid", "wheel"), "template": "wheel", "name": "Wheel", "material": mat,
                              "params": {"diameter": kw.get("d", 60), "width": kw.get("w", 12), "bore_type": "round", "tire_groove": False}})
        pid = kw.get("pid", "wheel")
        spec["links"].append({"set": f"{pid}.bore_diameter", "to": kw["bore"]})
        spec["mates"].append(mate(host, f"{pid}.bore", "align", offset=offset))
    elif kind == "gear":
        spec["parts"].append({"id": "gear", "template": "spur_gear", "name": "Gear", "material": mat,
                              "params": {"module": kw.get("m", 2), "teeth": kw.get("z", 24), "face_width": kw.get("w", 8),
                                         "bore_type": "round", "hub_diameter": 0}})
        spec["links"].append({"set": "gear.bore_diameter", "to": kw["bore"]})
        spec["mates"].append(mate(host, "gear.bore", "align", offset=offset))


def topside(l=100, w=100, t=6, hw="nema17", body=None, shaft_len=None, out="disc", dx=0, dy=0, mat="petg", **kw) -> dict:
    """A motor hung under a plate, its shaft up through the plate with a disc / drum / arm on it above."""
    s = empty("Motor under a plate", "plate")
    add(s, [plate("plate", l, w, t, mat)])
    opts = {k: v for k, v in (("body_length", body), ("shaft_length", shaft_len)) if v}
    motor_under(s, "plate", "motor", hw, dx=dx, dy=dy, options=opts or None)
    output_on_shaft(s, out, "motor.shaft", "plate.thickness + 4", mat, **kw)
    return s


def drop_wheel(s: dict) -> None:
    s["parts"] = [p for p in s["parts"] if p["id"] != "wheel"]
    s["links"] = [x for x in s["links"] if not x["set"].startswith("wheel.")]
    s["mates"] = [x for x in s["mates"] if x["b"] != "wheel.bore"]


def stand_with(out: str, mat="petg", **kw) -> dict:
    """The motor stand with an arm / gear / disc on the shaft in place of the wheel (the wheel when out == 'wheel')."""
    sk = {k: kw.pop(k) for k in list(kw) if k in ("arm", "m", "z", "d", "h", "w", "sign")}
    s = stand(material=mat, **kw)
    if out != "wheel":
        drop_wheel(s)
        output_on_shaft(s, out, "motor.shaft", "bracket.thickness + 4", mat, bore="motor.shaft_diameter", **sk)
    return s


def table(l=150, w=100, t=6, leg_d=14, leg_h=80, mat="petg", inset=12) -> dict:
    """A plate on four round legs, a screw up through each leg into the plate."""
    s = empty("Table", "top")
    add(s, [plate("top", l, w, t, mat)])
    for i, (dx, dy) in enumerate(corners("top.length", "top.width", inset), 1):
        s["parts"].append(cyl(f"leg_{i}", leg_d, leg_h, mat, name=f"Leg {i}"))
        if i > 1:
            s["links"].append({"set": f"leg_{i}.height", "to": "leg_1.height"})
        s["mates"].append(mate("top.bottom", f"leg_{i}.top", dx=dx, dy=dy))
        s["joints"].append(bolt(f"leg_{i}.top", ["top"], f"leg_{i}"))
    return s


def two_plate_bearing_shaft(bearing="bearing_608", l=100, w=60, gap=40, d_corner=7, shaft_extra=20, wheel=None, mat="petg", shaft_len=None) -> dict:
    """Two plates as thick as the bearings are wide on four standoffs; a shaft in a bearing in each plate."""
    s = empty("Shaft in two plates", "back")
    s["parts"] += [box("back", l, w, 7, mat), box("front", l, w, 7, mat),
                   {"id": "b1", "hardware": bearing, "name": "Back bearing"}, {"id": "b2", "hardware": bearing, "name": "Front bearing"},
                   cyl("shaft", 8, 10, "al6061", name="Shaft")]
    s["links"] += [{"set": "back.height", "to": "b1.width"}, {"set": "front.height", "to": "b2.width"},
                   {"set": "front.length", "to": "back.length"}, {"set": "front.width", "to": "back.width"},
                   {"set": "shaft.diameter", "to": "b1.bore_diameter"},
                   {"set": "shaft.height", "to": shaft_len if shaft_len else f"back.height + standoff_1.height + front.height + {shaft_extra}"}]
    s["mates"] += [mate("back.top", "b1.side_b", offset=f"{LIP} - back.height"),
                   mate("back.top", "front.bottom", offset="standoff_1.height"),
                   mate("front.top", "b2.side_b", offset=f"-{LIP} - b2.width"),
                   mate("b1.bore", "shaft.axis", "align", offset=f"-b1.width / 2 - {LIP}")]
    s["joints"] += [seat("b1", "back", "height", True), seat("b2", "front", "height", False)]
    for i, (dx, dy) in enumerate(corners("back.length", "back.width", d_corner), 1):
        sid = f"standoff_{i}"
        s["parts"].append(cyl(sid, 9, gap, mat, name=f"Standoff {i}"))
        if i > 1:
            s["links"].append({"set": f"{sid}.height", "to": "standoff_1.height"})
        s["mates"].append(mate("back.top", f"{sid}.bottom", dx=dx, dy=dy))
        s["joints"] += [bolt(f"{sid}.bottom", ["back"], sid), bolt(f"{sid}.top", ["front"], sid)]
    if wheel:
        output_on_shaft(s, "wheel", "shaft.axis", "back.height + standoff_1.height / 2 - 3", mat, d=wheel[0], w=wheel[1], bore="shaft.diameter")
    return s


def cantilever(bearing="bearing_625", plate_l=80, plate_w=50, plate_t=5, rod_len=60, mat="petg") -> dict:
    """An L-bracket on a plate with a bearing in its upright and a rod running in the bearing."""
    s = empty("Bracket with a bearing and a rod", "base")
    s["parts"] += [plate("base", plate_l, plate_w, plate_t, mat),
                   {"id": "bracket", "template": "bracket", "name": "Bracket", "material": mat,
                    "params": {"base_length": 40, "upright_height": 40, "width": 30, "thickness": 5, "base_holes": 2, "upright_holes": 0}},
                   {"id": "bearing", "hardware": bearing, "name": "Bearing"}, cyl("rod", 5, rod_len, "al6061", name="Rod")]
    s["links"] += [{"set": "bracket.thickness", "to": "bearing.width"}, {"set": "rod.diameter", "to": "bearing.bore_diameter"},
                   {"set": "bracket.hole_diameter", "to": 3.4}]
    s["mates"] += [mate("base.top", "bracket.base_bottom", dx="-(base.length / 2 - bracket.base_length / 2 - 10)"),
                   mate("bracket.upright_inner", "bearing.side_b", offset=f"{LIP} - bearing.width"),
                   mate("bearing.bore", "rod.axis", "align", offset=f"-bearing.width / 2 - {LIP}")]
    s["joints"] += [seat("bearing", "bracket", "thickness", True)]
    s["joints"] += [bolt(f"bracket.base_hole_{i}", ["bracket"], "base") for i in (1, 2)]
    return s


def P(spec: dict) -> dict:
    return {p["id"]: p for p in spec["parts"]}


def base(deck_l=170, deck_w=120, wheel_d=90, payload=None, slope=None, motor=SO, upper: tuple | None = None, mat=None) -> dict:
    """The robot base example with its sizes changed; `upper` = (gap, thickness): a second deck on four posts above the first."""
    s = examples.robot_chassis(motor)
    p = P(s)
    p["deck"]["params"].update(length=deck_l, width=deck_w)
    p["wheel_l"]["params"]["diameter"] = wheel_d
    if payload is not None:
        s["duty"]["payload_kg"] = payload
    if slope is not None:
        s["duty"]["slope_deg"] = slope
    if upper:
        gap, t = upper
        s["parts"].append(plate("upper", deck_l, deck_w, t, "petg", name="Upper deck"))
        s["links"] += [{"set": "upper.length", "to": "deck.length"}, {"set": "upper.width", "to": "deck.width"}]
        spots = [(f"{sx} * (deck.length / 2 - 10)", f"{sy} * (deck.width / 2 - 10)") for sx, sy in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
        spacer_pair(s, "deck", "upper", gap, spots, "post")
    return s


def two_motors_plate(l=200, w=60, t=6, apart=150, hw="nema17", out="disc", mat="petg", **kw) -> dict:
    s = empty("Two motors on a plate", "plate")
    add(s, [plate("plate", l, w, t, mat)])
    for i, sign in ((1, -1), (2, 1)):
        motor_under(s, "plate", f"m{i}", hw, dx=f"{sign * apart / 2}")
        if out == "disc":
            s["parts"].append(cyl(f"disc_{i}", kw.get("d", 30), kw.get("h", 5), mat, name=f"Disc {i}"))
            s["mates"].append(mate(f"m{i}.shaft", f"disc_{i}.bottom", offset="plate.thickness + 4"))
            s["joints"].append({"kind": "pass", "at": f"m{i}.shaft", "through": [f"disc_{i}"], "clearance": 0.1})
        elif out == "arm":
            output_on_shaft(s, "arm", f"m{i}.shaft", "plate.thickness + 4", mat, pid=f"arm_{i}", sign=sign, arm=kw.get("arm", (80, 12, 5)))
    return s


def two_stands(plate_l=200, plate_w=80, plate_t=6, wheel_d=50, wheel_w=15, body=40, mat="petg") -> dict:
    """Two motor stands facing outward at the two ends of one plate."""
    s = stand(body_length=body, plate_l=plate_l, plate_w=plate_w, plate_t=plate_t, wheel_d=wheel_d, wheel_w=wheel_w, material=mat)
    s["name"] = "Two motor stands on one plate"
    first = copy.deepcopy(s)
    for m in s["mates"]:
        if m["a"] == "base.top":
            m["dx"] = "-(base.length / 2 - bracket.base_length / 2)"
    second = copy.deepcopy(first)
    ren = {"bracket": "bracket_2", "motor": "motor_2", "wheel": "wheel_2"}

    def r(text):
        if not isinstance(text, str):
            return text
        for a, b in ren.items():
            text = text.replace(a + ".", b + ".")
        return text
    for p in second["parts"]:
        if p["id"] in ren:
            p["id"] = ren[p["id"]]
    for l in second["links"]:
        l["set"], l["to"] = r(l["set"]), r(l["to"])
    for m in second["mates"]:
        m["a"], m["b"] = r(m["a"]), r(m["b"])
        for k in ("offset", "dx"):
            if k in m:
                m[k] = r(m[k])
    for j in second["joints"]:
        j["at"] = r(j["at"])
        j["through"] = [ren.get(x, x) for x in j.get("through", [])]
        if j.get("into") in ren:
            j["into"] = ren[j["into"]]
    for m in second["mates"]:
        if m["a"] == "base.top":
            m["dx"] = "base.length / 2 - bracket_2.base_length / 2"
            m["angle"] = 180
    s["parts"] += [p for p in second["parts"] if p["id"] in ren.values()]
    s["links"] += second["links"]
    s["mates"] += [m for m in second["mates"] if m["b"].split(".")[0] in ren.values()]
    s["joints"] += second["joints"]
    return s


def plate_with_holes(l=120, w=70, t=5, hole_d=6, inset=10, hw="nema17", mat="petg") -> dict:
    s = empty("Plate with holes and a motor", "plate")
    pl = box("plate", l, w, t, mat, name="Plate")
    pl["features"] = [{"op": "hole", "x": sx * (l / 2 - inset), "y": sy * (w / 2 - inset), "diameter": hole_d} for sx in (1, -1) for sy in (1, -1)]
    add(s, [pl])
    motor_under(s, "plate", "motor", hw)
    return s


def reduction(z1=18, z2=45, m=1.5, torque=50, motor=SO, out: str | None = None, out_kw: dict | None = None, bearing: str | None = None) -> dict:
    """The gear reduction example with its tooth counts changed (the plate grows with the gears), optionally a wheel or arm on the
    output shaft."""
    s = examples.gear_reduction(motor)
    p = P(s)
    p["pinion"]["params"].update(teeth=z1, module=m)
    p["gear"]["params"]["teeth"] = z2
    s["duty"]["load_torque_ncm"] = torque
    p["back"]["params"].pop("length", None)
    p["back"]["params"].pop("width", None)
    s["links"] += [{"set": "back.width", "to": "max(84, pinion.module * (gear.teeth + 2) + 26)"},
                   {"set": "back.length", "to": "max(120, pinion.module * (pinion.teeth + gear.teeth) / 2 + pinion.module * (gear.teeth + 2) + 30)"}]
    if bearing:
        for pid in ("bearing_back", "bearing_front"):
            p[pid]["hardware"] = bearing
    if out:
        kw = out_kw or {}
        if out == "wheel":
            output_on_shaft(s, "wheel", "shaft.axis", f"shaft.height - 1 - {kw.get('w', 12)} / 2", "petg", d=kw.get("d", 60), w=kw.get("w", 12), bore="shaft.diameter")
        elif out == "arm":
            output_on_shaft(s, "arm", "shaft.axis", "shaft.height - 8", "petg", arm=kw.get("arm", (100, 14, 6)))
    return s


def gripper(finger_l=80, finger_w=12, obj=40, payload=0.1, motor=SO) -> dict:
    s = examples.gripper(motor)
    p = P(s)
    p["finger_a"]["params"].update(length=finger_l, width=finger_w)
    s["duty"].update(object_width=obj, payload_kg=payload)
    return s
