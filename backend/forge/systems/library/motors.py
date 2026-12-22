"""Stepper motors. Frame of reference: the mounting face is z = 0, the shaft runs along +z,
the body is below it."""
from __future__ import annotations

from typing import Any

import cadquery as cq

from ...templates.base import Component, Param
from ...templates.motor_mount import NEMA17
from ..frames import Interface


def _nema17_build(v: dict[str, Any]) -> list[Component]:
    f, L, ph = v["flange"], v["body_length"], v["pilot_height"]
    half = v["bolt_square"] / 2
    body = cq.Workplane("XY").box(f, f, L, centered=(True, True, False)).translate((0, 0, -L))
    body = body.union(cq.Workplane("XY").circle(v["pilot_diameter"] / 2).extrude(ph))
    taps = (cq.Workplane("XY").pushPoints([(sx * half, sy * half) for sx in (1, -1) for sy in (1, -1)])
            .circle(v["mount_thread_diameter"] / 2).extrude(-v["mount_thread_depth"]))
    body = body.cut(taps)
    shaft = (cq.Workplane("XY").workplane(offset=ph).circle(v["shaft_diameter"] / 2)
             .extrude(v["shaft_length"] - ph))
    if v.get("shaft_flat_across"):
        # D-cut: a flat on the +y side over the last `shaft_flat_length` of the shaft
        d, c, n = v["shaft_diameter"], v["shaft_flat_across"] - v["shaft_diameter"] / 2, v["shaft_flat_length"]
        shaft = shaft.cut(cq.Workplane("XY").box(d, d, n, centered=(True, False, False))
                          .translate((0, c, v["shaft_length"] - n)))
    name = v.get("designation") or (
        "NEMA 17 stepper motor (body %g mm, shaft Ø%g × %g mm)" % (L, v["shaft_diameter"], v["shaft_length"]))
    return [Component("Motor", body.val().clean(), material="al6061", feature="Motor", purchased=True,
                      reference=True, bom_name=name),
            Component("Shaft", shaft.val().clean(), material="steel1018", feature="Motor", purchased=True,
                      reference=True, bom_name="")]


def _nema17_interfaces(v: dict[str, Any]) -> list[Interface]:
    half = v["bolt_square"] / 2
    out = [
        Interface("shaft", "shaft", (0, 0, 0), diameter=v["shaft_diameter"], length=v["shaft_length"],
                  component="Shaft", note="origin on the mounting face; the shaft ends at z = shaft_length"),
        Interface("face", "face", (0, 0, 0), component="Motor", probe=(half, 0.0),
                  note="the mounting face, origin on the shaft axis"),
        Interface("pilot", "shaft", (0, 0, 0), diameter=v["pilot_diameter"], length=v["pilot_height"],
                  component="Motor"),
        Interface("back", "face", (0, 0, -v["body_length"]), z=(0, 0, -1), component="Motor"),
    ]
    for i, (sx, sy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1)), start=1):
        out.append(Interface(f"mount_{i}", "hole", (sx * half, sy * half, 0), diameter=v["mount_thread_diameter"],
                             length=v["mount_thread_depth"], component="Motor",
                             meta={"thread": NEMA17["screw"], "tapped": True}))
    return out


def _items():
    from . import Item

    return [Item(
        id="nema17", name="NEMA 17 stepper motor", category="Motors",
        source="NEMA ICS 16, frame size 17 (mounting dimensions). The M3 thread and its 4.5 mm depth are common practice, "
               "not read from the standard: check your motor's drawing",
        props={"flange": NEMA17["flange"], "bolt_square": NEMA17["bolt_square"],
               "pilot_diameter": NEMA17["pilot_d"], "pilot_height": NEMA17["pilot_h"],
               "shaft_diameter": NEMA17["shaft_d"], "mount_thread_diameter": 3.0,
               "mount_thread_depth": NEMA17["thread_depth"]},
        options=(
            Param("body_length", "Body length", "float", 40.0, 20, 80, "mm", "Motor",
                  "Differs by model: read it from your motor's datasheet"),
            Param("shaft_length", "Shaft length", "float", 24.0, 12, 40, "mm", "Motor",
                  "From the mounting face. Differs by model: read it from your motor's datasheet"),
            Param("mass_g", "Mass", "float", 0.0, 0, 2000, "g", "From the datasheet",
                  "Your motor's mass, from its datasheet. 0 = not known: checks that need it are not run"),
            Param("holding_torque_ncm", "Holding torque", "float", 0.0, 0, 500, "N·cm", "From the datasheet",
                  "Your motor's holding torque, from its datasheet. 0 = not known"),
        ),
        build=_nema17_build, interfaces=_nema17_interfaces,
        note="Mounting envelope only. Torque, current and mass differ by model and are not recorded.",
    )]


def _sourced():
    """Named models: every number is the maker's, read from the documents in `source`."""
    from . import Item

    mount = {"flange": 42.3, "bolt_square": 31.0, "pilot_diameter": 22.0, "pilot_height": 2.0,
             "mount_thread_diameter": 3.0, "mount_thread_depth": 4.5}
    return [Item(
        id="stepperonline_17hs19_2004s1", name="StepperOnline 17HS19-2004S1 stepper motor (NEMA 17, 59 N·cm)",
        category="Motors",
        source="StepperOnline 17HS19-2004S1: dimensional drawing DWG A0842 rev 0 (FORGE's label: the drawing number "
               "was not found on the drawing that was read), and the maker's product page "
               "(omc-stepperonline.com), both read 2026-12-07",
        props=mount | {"body_length": 48.0, "shaft_diameter": 5.0, "shaft_length": 24.0,
                       "shaft_flat_across": 4.5, "shaft_flat_length": 15.0,
                       "mass_g": 390.0, "holding_torque_ncm": 59.0, "rated_current_a": 2.0, "step_angle_deg": 1.8,
                       "designation": "StepperOnline 17HS19-2004S1 stepper motor"},
        build=_nema17_build, interfaces=_nema17_interfaces,
        note="Dimensions are the drawing's nominal values (body 48 max, flange 42.3 max, shaft 24 ± 1, flat 4.5 ± 0.1 "
             "across over the last 15 ± 0.25 mm). Mass and holding torque are from the product page. Its torque once "
             "it turns is the maker's speed-torque curve (typical values; another driver or supply gives others).",
        torque_curve={
            "points": ((100, 41.2), (200, 40.6), (300, 40.6), (400, 42.2), (500, 40.2), (600, 36.2), (700, 32.4),
                       (800, 28.6), (900, 25.4), (1000, 23.2), (1100, 20.0), (1200, 17.2)),
            "conditions": "DM542T driver, 24 V, 2.2 A peak, 1600 microsteps per turn",
            "source": "the Speed-torque curve on the maker's product page (omc-stepperonline.com), read 2026-12-08"},
    )]


ITEMS = _items() + _sourced()
