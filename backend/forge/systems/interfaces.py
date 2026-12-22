"""Where other parts attach to a part made from a template: named frames computed from its
parameters. tests/test_systems_interfaces.py builds each part and checks every frame against the
solid, so a frame can't drift from the geometry without a test failing.

A template not listed here can be in a system but nothing can be mated to it yet.
"""
from __future__ import annotations

from typing import Any, Callable

from .frames import Interface


def _wheel(p: dict[str, Any]) -> list[Interface]:
    W = p["width"]
    hub_r = p["hub_diameter"] / 2
    bore_r = (p["bore_diameter"] + p["bore_clearance"]) / 2
    probe = ((hub_r + bore_r) / 2 if p["bore_type"] != "hex" else hub_r - 0.2, 0.0)
    return [
        Interface("bore", "bore", (0, 0, 0), diameter=p["bore_diameter"] + p["bore_clearance"],
                  length=W + p["hub_extension"], note="origin at the middle of the wheel's width"),
        Interface("hub_back", "face", (0, 0, -W / 2), z=(0, 0, -1), probe=probe, meta={"one_face": True}),
        Interface("hub_front", "face", (0, 0, W / 2 + p["hub_extension"]), probe=probe, meta={"one_face": True}),
    ]


def _plate(p: dict[str, Any]) -> list[Interface]:
    from ..templates import TEMPLATES

    t = p["thickness"]
    # a point of the faces that no hole can reach: just inside the middle of a long edge
    edge = (0.0, p["width"] / 2 - 0.4 - p["edge_chamfer"])
    out = [Interface("top", "face", (0, 0, t), probe=edge),
           Interface("bottom", "face", (0, 0, 0), z=(0, 0, -1), probe=(edge[0], -edge[1]))]
    tpl = TEMPLATES["mounting_plate"]
    for i, (x, y) in enumerate(tpl._corner_pts(p), start=1):
        out.append(Interface(f"corner_{i}", "hole", (x, y, t), diameter=p["corner_hole_diameter"], length=t))
    for i, (x, y) in enumerate(tpl._pattern_pts(p), start=1):
        out.append(Interface(f"hole_{i}", "hole", (x, y, t), diameter=p["pattern_hole_diameter"], length=t))
    if p["center_hole_diameter"] > 0:
        out.append(Interface("center", "bore", (0, 0, t), diameter=p["center_hole_diameter"], length=t))
    return out


def _bracket(p: dict[str, Any]) -> list[Interface]:
    """Outer corner at the origin; the base runs along +x, the upright along +z, the width along +y."""
    from ..templates import TEMPLATES

    L, H, W, t = p["base_length"], p["upright_height"], p["width"], p["thickness"]
    side = W / 2 - 0.4  # holes stay 1 mm from the side edges, so this strip is always solid
    y = (0.0, 1.0, 0.0)
    out = [
        Interface("base_bottom", "face", (L / 2, W / 2, 0), z=(0, 0, -1), probe=(0.0, side)),
        Interface("base_top", "face", ((L + t) / 2, W / 2, t), probe=(0.0, side)),
        Interface("upright_outer", "face", (0, W / 2, (H + t) / 2), z=(-1, 0, 0), x=y, probe=(side, 0.0),
                  note="origin at the middle of the upright's free height"),
        Interface("upright_inner", "face", (t, W / 2, (H + t) / 2), z=(1, 0, 0), x=y, probe=(side, 0.0),
                  note="origin at the middle of the upright's free height"),
    ]
    tpl = TEMPLATES["bracket"]
    for i, x in enumerate(tpl._hole_positions(L, t, p["base_holes"]), start=1):
        out.append(Interface(f"base_hole_{i}", "hole", (x, W / 2, 0), diameter=p["hole_diameter"], length=t,
                             note="origin on the underside, z up through the base"))
    if not p["slotted_holes"]:
        for i, z in enumerate(tpl._hole_positions(H, t, p["upright_holes"]), start=1):
            out.append(Interface(f"upright_hole_{i}", "hole", (t, W / 2, z), z=(-1, 0, 0), x=y,
                                 diameter=p["hole_diameter"], length=t,
                                 note="origin on the inner face, z out through the upright"))
    return out


def _custom(p: dict[str, Any]) -> list[Interface]:
    """Box, cylinder and tube bases only: the top and the underside. Features may cut them
    anywhere, so the probe point is not guaranteed and these two are not checked for every part."""
    if p["base_shape"] not in ("box", "cylinder", "tube"):
        return []
    h = p["height"]
    edge = (p["length"] / 2 if p["base_shape"] == "box" else p["diameter"] / 2) - 0.3
    out = [Interface("top", "face", (0, 0, h), probe=(edge, 0.0)),
           Interface("bottom", "face", (0, 0, 0), z=(0, 0, -1), probe=(edge, 0.0))]
    if p["base_shape"] == "cylinder":
        out.append(Interface("axis", "shaft", (0, 0, 0), diameter=p["diameter"], length=h,
                             note="the cylinder as a shaft: origin at its underside, z along it"))
    return out


def _gear(p: dict[str, Any]) -> list[Interface]:
    """The gear lies on z = 0 with its teeth up to the face width; a tooth is centred on +x."""
    from ..templates.gear import gear_geom

    g = gear_geom(p["module"], p["teeth"], p["pressure_angle"], p["helix_angle"])
    fw = p["face_width"]
    rim = (g["rf"] - 0.7 * p["module"], 0.0)   # between the tooth roots and any lightening hole
    return [
        Interface("bore", "bore", (0, 0, 0), diameter=p["bore_diameter"], length=fw + (p["hub_length"] if p["hub_diameter"] else 0),
                  note="origin on the back face; a tooth is centred on x"),
        Interface("back", "face", (0, 0, 0), z=(0, 0, -1), probe=rim),
        Interface("front", "face", (0, 0, fw), probe=rim, note="the tooth face; a hub stands beyond it"),
    ]


TEMPLATE_INTERFACES: dict[str, Callable[[dict[str, Any]], list[Interface]]] = {
    "wheel": _wheel,
    "mounting_plate": _plate,
    "bracket": _bracket,
    "custom": _custom,
    "spur_gear": _gear,
}


def template_interfaces(template_id: str, params: dict[str, Any]) -> list[Interface]:
    fn = TEMPLATE_INTERFACES.get(template_id)
    return fn(params) if fn else []
