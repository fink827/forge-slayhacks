"""Timing-belt drive assembly: two real timing pulleys and a closed-loop belt.

Closed-loop belts are sold in whole tooth counts, so FORGE picks the belt with the tooth
count nearest the requested centre distance and solves the exact centre distance for it from
the open-belt pitch length

    L = 2·C·cos β + π·(D + d)/2 + β·(D − d),   β = asin((D − d) / 2C)

(D, d pitch diameters). The belt is modelled as its back band riding on the pulleys' outside
diameters (the teeth themselves are not modelled); it is a purchased part in the BOM.
"""
from __future__ import annotations

import math
from typing import Any

import cadquery as cq

from .base import Check, Component, FeatureNode, Param, Template
from .pulley import PROFILES, TimingPulleyTemplate

# total belt thickness − tooth height = back band above the land (nominal catalogue values)
BACK = {"gt2": 1.38 - 0.75, "htd3m": 2.4 - 1.17, "htd5m": 3.8 - 2.06}
_PULLEY = TimingPulleyTemplate()


def belt_length(C: float, D: float, d: float) -> float:
    b = math.asin((D - d) / (2 * C))
    return 2 * C * math.cos(b) + math.pi * (D + d) / 2 + b * (D - d)


def centre_for_length(L: float, D: float, d: float) -> float:
    """Exact centre distance for pitch length L (bisection; L is monotonic in C)."""
    lo, hi = (D - d) / 2 + 1e-9, L
    for _ in range(200):
        mid = (lo + hi) / 2
        if belt_length(mid, D, d) < L:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


class BeltDriveTemplate(Template):
    id = "belt_drive"
    name = "Belt Drive (assembly)"
    category = "Power transmission"
    description = (
        "Two timing pulleys (GT2 / HTD 3M / HTD 5M) and a closed-loop belt with a whole number of "
        "teeth; the centre distance is solved exactly from the open-belt pitch length. Reports "
        "ratio, wrap angle, teeth in mesh and belt length; optional base plate locating both shafts."
    )
    keywords = ("belt drive", "belt reduction", "pulley pair", "two pulleys", "timing belt drive",
                "belt and pulleys", "belt transmission", "pulleys and a belt")
    default_material = "petg"
    check_interference = True
    # the belt wraps both pulleys surface to surface: an exact overlap test there takes seconds
    # and can only report numerical noise, so those two pairs are left out
    interference_skip = (("Driver pulley", "Belt"), ("Driven pulley", "Belt"))
    example_prompt = "Make a GT2 belt drive with a 20-tooth driver and a 60-tooth driven pulley about 80 mm apart."
    params = (
        Param("profile", "Belt profile", "enum", "gt2", group="Belt", description="Belt standard",
              options=tuple(PROFILES)),
        Param("driver_teeth", "Driver teeth", "int", 20, 10, 200, "", "Belt", "Teeth on the driving pulley"),
        Param("driven_teeth", "Driven teeth", "int", 40, 10, 300, "", "Belt", "Teeth on the driven pulley"),
        Param("belt_width", "Belt width", "float", 6.0, 2, 100, "mm", "Belt", "Nominal belt width",
              aliases=("belt width",)),
        Param("centre_distance", "Centre distance (target)", "float", 80.0, 10, 2000, "mm", "Layout",
              "Requested shaft spacing; snapped to the nearest whole-tooth belt",
              aliases=("centre distance", "center distance", "spacing", "apart")),
        Param("driver_bore", "Driver bore Ø", "float", 5.0, 1, 100, "mm", "Shafts", "Driver shaft (D-shaft)"),
        Param("driven_bore", "Driven bore Ø", "float", 8.0, 1, 100, "mm", "Shafts", "Driven shaft (round)"),
        Param("base_plate", "Base plate", "bool", False, group="Assembly",
              description="Plate locating both shafts at the solved centre distance"),
        Param("plate_thickness", "Plate thickness", "float", 5.0, 1, 50, "mm", "Assembly", "Base plate thickness"),
    )

    # ------------------------------------------------------------------ geometry
    def _pulley_params(self, p: dict, teeth: int, bore: float, d_shaft: bool) -> dict:
        q = _PULLEY.defaults()
        pr = PROFILES[p["profile"]]
        od = teeth * pr["p"] / math.pi - 2 * pr["pld"]
        root = od - 2 * pr["depth"]
        del od, root  # the hub sits below the flange, so it may exceed the toothed diameter
        hub = max(bore + 7.0, 10.0)
        q.update(profile=p["profile"], teeth=teeth, belt_width=p["belt_width"], bore_diameter=bore,
                 bore_type="d_shaft" if d_shaft else "round", hub_diameter=round(hub, 1),
                 flat_depth=min(0.5, bore / 4), set_screws=2)
        return q

    def _g(self, p: dict) -> dict:
        pr = PROFILES[p["profile"]]
        d = p["driver_teeth"] * pr["p"] / math.pi
        D = p["driven_teeth"] * pr["p"] / math.pi
        small, big = min(d, D), max(d, D)
        Lt = belt_length(max(p["centre_distance"], (big - small) / 2 + 1), big, small)
        n = max(round(Lt / pr["p"]), 1)
        C = centre_for_length(n * pr["p"], big, small)
        beta = math.asin((big - small) / (2 * C))
        wrap_small = math.pi - 2 * beta
        zs = min(p["driver_teeth"], p["driven_teeth"])
        return {"pr": pr, "d": d, "D": D, "belt_teeth": n, "L": n * pr["p"], "C": C, "beta": beta,
                "wrap_small": wrap_small, "teeth_in_mesh": zs * wrap_small / (2 * math.pi),
                "span": 2 * C * math.cos(beta) / 2}

    def validate(self, p):
        e = []
        for label, z, bore, ds in (("Driver", p["driver_teeth"], p["driver_bore"], True),
                                   ("Driven", p["driven_teeth"], p["driven_bore"], False)):
            for msg in _PULLEY.validate(self._pulley_params(p, z, bore, ds)):
                e.append(f"{label} pulley: {msg}")
        if e:
            return e
        g = self._g(p)
        r1 = p["driver_teeth"] * g["pr"]["p"] / math.pi / 2
        r2 = p["driven_teeth"] * g["pr"]["p"] / math.pi / 2
        clear = g["C"] - (r1 + r2) - 2 * 2.5  # flanges overhang the OD by ~1.9 mm each
        if clear < 2:
            e.append(f"Pulleys collide: the solved centre distance {g['C']:.1f} mm leaves no room between "
                     "the flanges — increase the centre distance.")
        return e

    def build(self, p: dict[str, Any]) -> list[Component]:
        g = self._g(p)
        q1 = self._pulley_params(p, p["driver_teeth"], p["driver_bore"], True)
        q2 = self._pulley_params(p, p["driven_teeth"], p["driven_bore"], False)
        driver = _PULLEY.build(q1)[0].shape
        driven = _PULLEY.build(q2)[0].shape.translate(cq.Vector(g["C"], 0, 0))
        g1, g2 = _PULLEY._g(q1), _PULLEY._g(q2)
        gt2 = p["profile"] == "gt2"  # spline grooves: see Component.adaptive_volume
        comps = [Component("Driver pulley", driver, feature="Driver pulley", adaptive_volume=gt2),
                 Component("Driven pulley", driven, feature="Driven pulley", adaptive_volume=gt2)]

        # belt back band on the outside diameters
        z0 = g1["hub"] + g1["ft"] + q1["width_clearance"] / 2
        t = BACK[p["profile"]]

        def loop(r1: float, r2: float) -> cq.Wire:
            C = g["C"]
            nx = (r1 - r2) / C
            ny = math.sqrt(max(1 - nx * nx, 0.0))
            up1, lo1 = cq.Vector(r1 * nx, r1 * ny, 0), cq.Vector(r1 * nx, -r1 * ny, 0)
            up2, lo2 = cq.Vector(C + r2 * nx, r2 * ny, 0), cq.Vector(C + r2 * nx, -r2 * ny, 0)
            return cq.Wire.assembleEdges([
                cq.Edge.makeThreePointArc(up1, cq.Vector(-r1, 0, 0), lo1),
                cq.Edge.makeLine(lo1, lo2),
                cq.Edge.makeThreePointArc(lo2, cq.Vector(C + r2, 0, 0), up2),
                cq.Edge.makeLine(up2, up1),
            ])
        ri1, ri2 = g1["od"] / 2, g2["od"] / 2
        face = cq.Face.makeFromWires(loop(ri1 + t, ri2 + t), [loop(ri1, ri2)])
        belt = cq.Solid.extrudeLinear(face, cq.Vector(0, 0, p["belt_width"])).translate(cq.Vector(0, 0, z0))
        comps.append(Component("Belt", belt, material="tpu", feature="Belt"))

        if p["base_plate"]:
            m = 8.0
            r1, r2 = g1["fd"] / 2, g2["fd"] / 2
            x0, x1 = -r1 - m, g["C"] + r2 + m
            hgt = 2 * max(r1, r2) + 2 * m
            tp = p["plate_thickness"]
            plate = (cq.Workplane("XY").workplane(offset=-2 - tp).center((x0 + x1) / 2, 0)
                     .rect(x1 - x0, hgt).extrude(tp).edges("|Z").fillet(6))
            for cx, bore in ((0.0, p["driver_bore"]), (g["C"], p["driven_bore"])):
                plate = plate.cut(cq.Workplane("XY").workplane(offset=-3 - tp).center(cx, 0)
                                  .circle((bore + 0.2) / 2).extrude(tp + 2))
            comps.append(Component("Base plate", plate.val().clean(), feature="Base plate"))
        return comps

    def kinematics(self, p):
        g = self._g(p)
        return [{"component": "Driver pulley", "origin": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0], "ratio": 1.0},
                {"component": "Driven pulley", "origin": [g["C"], 0.0, 0.0], "axis": [0.0, 0.0, 1.0],
                 "ratio": p["driver_teeth"] / p["driven_teeth"]}]

    # ------------------------------------------------------------------ metadata
    def feature_tree(self, p):
        g = self._g(p)
        return [
            FeatureNode("Driver pulley", "component", f"{g['pr']['label']} z={p['driver_teeth']}, D-shaft Ø{p['driver_bore']:g}",
                        ["profile", "driver_teeth", "driver_bore", "belt_width"]),
            FeatureNode("Driven pulley", "component", f"z={p['driven_teeth']}, Ø{p['driven_bore']:g} bore",
                        ["driven_teeth", "driven_bore"]),
            FeatureNode("Belt", "purchased", f"closed loop, {g['belt_teeth']} teeth, {g['L']:g} mm pitch length",
                        ["profile", "belt_width"]),
            FeatureNode("Mate: centre distance", "constraint",
                        f"C = {g['C']:.3f} mm solved for a {g['belt_teeth']}-tooth belt (requested {p['centre_distance']:g})",
                        ["centre_distance"]),
            FeatureNode("Base plate", "component", f"t={p['plate_thickness']:g}, shaft holes at C",
                        ["base_plate", "plate_thickness"], p["base_plate"]),
        ]

    def checks(self, p):
        g = self._g(p)
        tim = g["teeth_in_mesh"]
        zmin = g["pr"]["z_min"]
        zs = min(p["driver_teeth"], p["driven_teeth"])
        return [
            Check("belt", "Belt length", "info",
                  f"{g['belt_teeth']} teeth × {g['pr']['p']:g} mm = {g['L']:g} mm pitch length (closed loops come in "
                  f"whole teeth); centre distance solved to {g['C']:.3f} mm "
                  f"({g['C'] - p['centre_distance']:+.2f} mm from the request)",
                  "L = 2C·cos β + π(D+d)/2 + β(D−d)", "geometric"),
            Check("teeth_mesh", "Teeth in mesh (small pulley)", "pass" if tim >= 6 else "warn",
                  f"{tim:.1f} teeth engaged over a {math.degrees(g['wrap_small']):.1f}° wrap (≥ 6 recommended; "
                  "fewer risks ratcheting under load)", "z·(π − 2β)/2π", "geometric"),
            Check("small", "Small pulley size", "pass" if zs >= zmin else "warn",
                  f"{zs} teeth (rule of thumb ≥ {zmin:g} for {g['pr']['label']} belt life)", "z ≥ z_min", "rule"),
            Check("ratio", "Speed ratio", "info",
                  f"i = {p['driven_teeth']}/{p['driver_teeth']} = {p['driven_teeth'] / p['driver_teeth']:.4f} : 1 "
                  "(timing belts don't slip, so this is exact)", "i = z₂ / z₁", "geometric"),
            Check("tension", "Belt tension", "info",
                  "Provide a way to tension the belt (slotted motor mount or an idler); the model shows the "
                  "nominal pitch-length position.", "", "rule"),
        ]

    def derived(self, p):
        g = self._g(p)
        return {
            "Ratio": f"{p['driven_teeth'] / p['driver_teeth']:.4f} : 1",
            "Centre distance": f"{g['C']:.3f} mm",
            "Belt": f"{g['belt_teeth']} teeth, {g['L']:g} mm",
            "Wrap on small pulley": f"{math.degrees(g['wrap_small']):.1f}°",
            "Teeth in mesh": f"{g['teeth_in_mesh']:.1f}",
            "Driver / driven pitch Ø": f"{g['d']:.3f} / {g['D']:.3f} mm",
        }
