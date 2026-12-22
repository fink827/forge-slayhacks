"""Timing-belt pulley (GT2 2 mm, HTD 3M, HTD 5M) with flanges, hub, bore and set screws.

Pitch geometry is exact for the belt standard: pitch diameter PD = z·p/π and outside diameter
OD = PD − 2·PLD, where PLD is the belt's pitch-line differential.

Grooves:
- GT2: the community-measured groove used by droftarts' parametric pulley generator
  (Thingiverse 16627; same points in paulius-zubavicius/pulleys-profile-generator,
  ProfileGT22.java): depth 0.764 mm, 1.494 mm wide at the OD, interpolated by a spline. Measured
  from real belts, widely printed — but not Gates' proprietary PowerGrip GT2 data.
- HTD 3M/5M: round-bottom groove with straight flanks opening at FLANK_DEG, sized from the belt's
  nominal tooth height and tip radius (5M: tooth height 2.08 mm, tip radius ≈ 1.5 mm, matching the
  SDP-SI belt data quoted in public CAD guides). ISO 13050 groove data wasn't available, so this
  is an approximation and the checks say so.
"""
from __future__ import annotations

import math
from typing import Any

import cadquery as cq

from .base import Check, Component, FeatureNode, History, Param, Template, bore_profile, bore_reach

# pitch p, pitch-line differential PLD, groove depth (≈ belt tooth height + clearance), groove
# bottom radius, typical minimum groove count for normal belt life (rule of thumb)
FLANK_DEG = 20.0  # half-angle of the groove flanks (belt teeth are tapered)

# GT2 groove half-profile (x across the groove, y depth below the OD, mm), from the measured
# polygon in droftarts' parametric pulley / ProfileGT22.java; mirrored about x = 0.
GT2_HALF = [(0.747183, 0.0), (0.647876, 0.037218), (0.598311, 0.130528), (0.578556, 0.238423),
            (0.547158, 0.343077), (0.504649, 0.443762), (0.451556, 0.53975), (0.358229, 0.636924),
            (0.2484, 0.707276), (0.127259, 0.750044), (0.0, 0.76447)]

PROFILES: dict[str, dict[str, float]] = {
    "gt2": {"label": "GT2 2 mm", "p": 2.0, "pld": 0.254, "depth": 0.764, "r": 0.555, "z_min": 12,
            "measured_w": 1.494},
    "htd3m": {"label": "HTD 3M", "p": 3.0, "pld": 0.381, "depth": 1.22, "r": 0.9, "z_min": 10},
    "htd5m": {"label": "HTD 5M", "p": 5.0, "pld": 0.5715, "depth": 2.08, "r": 1.5, "z_min": 14},
}


class TimingPulleyTemplate(Template):
    id = "timing_pulley"
    name = "Timing Belt Pulley"
    category = "Power transmission"
    description = (
        "Toothed pulley for GT2 (2 mm), HTD 3M or HTD 5M belts. Exact pitch and outside diameters "
        "from the belt standard (PD = z·p/π, OD = PD − 2·PLD), approximate U-shaped grooves, "
        "optional flanges, a hub with radial set screws and a round/D/hex bore."
    )
    keywords = ("timing pulley", "timing belt", "belt pulley", "gt2", "2gt", "htd", "3m belt",
                "5m belt", "pulley", "idler", "toothed pulley")
    default_material = "petg"
    example_prompt = "Make a 24-tooth HTD 5M pulley for a 15 mm belt with an 8 mm D-shaft bore and two M4 set screws."
    params = (
        Param("profile", "Belt profile", "enum", "gt2", group="Belt",
              description="Belt standard", options=tuple(PROFILES)),
        Param("teeth", "Teeth (grooves)", "int", 20, 8, 200, "", "Belt",
              "Number of belt grooves", aliases=("teeth", "tooth", "grooves")),
        Param("belt_width", "Belt width", "float", 6.0, 2, 100, "mm", "Belt",
              "Nominal belt width", aliases=("belt width", "belt")),
        Param("width_clearance", "Width clearance", "float", 1.0, 0, 10, "mm", "Belt",
              "Extra toothed width beyond the belt width (between flanges)"),
        Param("flanges", "Flanges", "bool", True, group="Flanges",
              description="Retaining flanges on both sides of the toothed section"),
        Param("flange_height", "Flange height", "float", 1.9, 0.5, 20, "mm", "Flanges",
              "Radial height of each flange above the outside diameter"),
        Param("flange_thickness", "Flange thickness", "float", 1.2, 0.6, 10, "mm", "Flanges",
              "Axial thickness of each flange"),
        Param("hub_diameter", "Hub diameter", "float", 16.0, 0, 200, "mm", "Hub",
              "Hub diameter (0 = no hub)", aliases=("hub",)),
        Param("hub_length", "Hub length", "float", 7.0, 0, 100, "mm", "Hub",
              "Axial length of the hub below the bottom flange"),
        Param("set_screws", "Set screws", "int", 2, 0, 4, "", "Hub",
              "Radial set screws through the hub (first one over the D flat)"),
        Param("set_screw_diameter", "Set screw hole Ø", "float", 2.5, 1, 10, "mm", "Hub",
              "Hole diameter (2.5 mm = M3 tap drill; 3.0 mm for a heat-set insert pilot)"),
        Param("bore_type", "Bore type", "enum", "d_shaft", group="Bore",
              description="Shaft interface", options=("round", "d_shaft", "double_d", "hex")),
        Param("bore_diameter", "Bore diameter", "float", 5.0, 1, 100, "mm", "Bore",
              "Shaft diameter (across flats for hex)", aliases=("bore", "shaft", "shaft hole", "axle")),
        Param("flat_depth", "D-flat depth", "float", 0.5, 0.1, 20, "mm", "Bore", "Depth of the D flat"),
        Param("bore_clearance", "Bore clearance", "float", 0.15, 0, 1, "mm", "Bore",
              "Diametral clearance added to the bore"),
    )

    # ------------------------------------------------------------------ geometry helpers
    def _g(self, p: dict[str, Any]) -> dict[str, float]:
        pr = PROFILES[p["profile"]]
        pd = p["teeth"] * pr["p"] / math.pi
        od = pd - 2 * pr["pld"]
        root = od - 2 * pr["depth"]
        tw = p["belt_width"] + p["width_clearance"]
        ft = p["flange_thickness"] if p["flanges"] else 0.0
        hub = p["hub_length"] if p["hub_diameter"] > 0 else 0.0
        gw = pr.get("measured_w") or (2 * pr["r"] + 2 * (pr["depth"] - pr["r"]) * math.tan(math.radians(FLANK_DEG)))
        return {**pr, "pd": pd, "od": od, "root": root, "tw": tw, "ft": ft, "hub": hub,
                "fd": od + 2 * p["flange_height"], "bore": p["bore_diameter"] + p["bore_clearance"],
                "wide": 2 * bore_reach(p["bore_type"], p["bore_diameter"] + p["bore_clearance"]),  # a hex: across its corners
                "groove_w": gw, "land": pr["p"] * od / pd - gw}

    def validate(self, p: dict[str, Any]) -> list[str]:
        e: list[str] = []
        g = self._g(p)
        if g["land"] < 0.3:
            e.append(f"{g['label']} with {p['teeth']} teeth leaves no land between grooves — use more teeth.")
        if (g["root"] - g["bore"]) / 2 < 1.0:
            e.append(f"Bore Ø{g['bore']:.2f} leaves under 1 mm of material below the groove root "
                     f"(root Ø{g['root']:.2f}) — use more teeth or a smaller bore.")
        if p["bore_type"] in ("d_shaft", "double_d") and p["flat_depth"] >= p["bore_diameter"] / 2:
            e.append("D-flat depth must be less than the bore radius.")
        if p["hub_diameter"] > 0:
            if p["hub_length"] <= 0:
                e.append("Hub length must be > 0 when a hub diameter is set (or set hub diameter to 0).")
            if (p["hub_diameter"] - g["bore"]) / 2 < 1.5:
                e.append("Hub wall around the bore would be under 1.5 mm — enlarge the hub.")
        if p["set_screws"]:
            if p["hub_diameter"] <= 0 or p["hub_length"] <= 0:
                e.append("Set screws need a hub — set a hub diameter and length.")
            elif p["hub_length"] < p["set_screw_diameter"] + 2:
                e.append(f"Hub length must be ≥ {p['set_screw_diameter'] + 2:g} mm to fit Ø"
                         f"{p['set_screw_diameter']:g} set-screw holes.")
        return e

    def build(self, p: dict[str, Any]) -> list[Component]:
        g = self._g(p)
        h = History()
        ft, tw, hub = g["ft"], g["tw"], g["hub"]
        z_teeth = hub + ft
        body = h("Toothed rim", cq.Workplane("XY").workplane(offset=z_teeth).circle(g["od"] / 2).extrude(tw))

        R = g["od"] / 2
        if p["profile"] == "gt2":
            # Measured profile wrapped onto the OD by arc length (angle = x/R, radius = R − depth):
            # the whole toothed outline is one wire of lands (arcs) and grooves (splines), extruded
            # once — no booleans, which took 8–16 s for 20–40 spline grooves.
            z = p["teeth"]
            half_w = GT2_HALF[0][0] / R  # angular half-width of a groove at the OD

            def pol(rad: float, ang: float) -> cq.Vector:
                return cq.Vector(rad * math.cos(ang), rad * math.sin(ang), z_teeth)
            edges = []
            for k in range(z):
                c = 2 * math.pi * (k + 0.5) / z  # lands centred on ±X, as for the HTD cutters
                pts = ([pol(R - y, c - x / R) for x, y in GT2_HALF]
                       + [pol(R - y, c + x / R) for x, y in reversed(GT2_HALF[:-1])])
                edges.append(cq.Edge.makeSpline(pts))
                nxt = 2 * math.pi * (k + 1.5) / z
                a0, a1 = c + half_w, nxt - half_w
                edges.append(cq.Edge.makeThreePointArc(pol(R, a0), pol(R, (a0 + a1) / 2), pol(R, a1)))
            rim = cq.Solid.extrudeLinear(cq.Face.makeFromWires(cq.Wire.assembleEdges(edges)), cq.Vector(0, 0, tw))
            body = h("Belt grooves", cq.Workplane("XY").add(rim))
        else:  # HTD approximation: semicircular bottom, straight flanks opening at FLANK_DEG
            wp = cq.Workplane("XY").workplane(offset=z_teeth - 0.5)
            r, depth = g["r"], g["depth"]
            rc = R - depth + r  # centre of the bottom radius
            x1 = R + 1
            w1 = r + (x1 - rc) * math.tan(math.radians(FLANK_DEG))
            cutter = (wp.center(rc, 0).circle(r).extrude(tw + 1)
                      .union(wp.polyline([(rc, -r), (x1, -w1), (x1, w1), (rc, r)]).close().extrude(tw + 1))).val()
            tools = [cutter.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 360.0 * (k + 0.5) / p["teeth"])
                     for k in range(p["teeth"])]  # lands centred on ±X
            body = h("Belt grooves", body.cut(cq.Workplane("XY").add(cq.Compound.makeCompound(tools))))

        # flanges and hub only touch the rim on planar faces: glue-mode fusion without the
        # per-step face merging (one clean at the end) — ~10× faster on the spline-grooved rim
        if p["flanges"]:
            fls = [cq.Solid.makeCylinder(g["fd"] / 2, ft, cq.Vector(0, 0, z0)) for z0 in (hub, z_teeth + tw)]
            body = h("Flanges", cq.Workplane("XY").add(body.val().fuse(*fls, glue=True)))
        if hub > 0:
            hb = cq.Solid.makeCylinder(p["hub_diameter"] / 2, hub, cq.Vector(0, 0, 0))
            body = h("Hub", cq.Workplane("XY").add(body.val().fuse(hb, glue=True)))

        total = hub + 2 * ft + tw
        bore = bore_profile(cq.Workplane("XY").workplane(offset=-1), p["bore_type"], g["bore"], p["flat_depth"])
        body = h("Bore", body.cut(bore.extrude(total + 2)))

        if p["set_screws"] and hub > 0:
            d = p["set_screw_diameter"]
            for i in range(p["set_screws"]):
                ang = 90.0 + 360.0 * i / p["set_screws"]  # first over the D flat (+Y)
                hole = (cq.Workplane("XZ").center(0, hub / 2).circle(d / 2)
                        .extrude(-(p["hub_diameter"] / 2 + 1)).rotate((0, 0, 0), (0, 0, 1), ang - 90.0))
                body = h("Set-screw holes", body.cut(hole))
        return [Component("Pulley", body.val().clean(), history=h.steps, adaptive_volume=p["profile"] == "gt2")]

    # ------------------------------------------------------------------ metadata
    def feature_tree(self, p: dict[str, Any]) -> list[FeatureNode]:
        g = self._g(p)
        return [
            FeatureNode("Toothed rim", "extrude", f"OD Ø{g['od']:.3f} × {g['tw']:g} mm",
                        ["profile", "teeth", "belt_width", "width_clearance"]),
            FeatureNode("Belt grooves", "circular pattern",
                        (f"{p['teeth']} × measured GT2 groove, depth {g['depth']:g}, {g['groove_w']:g} wide at OD"
                         if p["profile"] == "gt2" else
                         f"{p['teeth']} × {g['label']} groove, depth {g['depth']:g}, R{g['r']:g}, {FLANK_DEG:g}° flanks"),
                        ["profile", "teeth"]),
            FeatureNode("Flanges", "extrude", f"Ø{g['fd']:.2f} × {p['flange_thickness']:g} mm, both sides",
                        ["flanges", "flange_height", "flange_thickness"], p["flanges"]),
            FeatureNode("Hub", "extrude", f"Ø{p['hub_diameter']:g} × {p['hub_length']:g} mm",
                        ["hub_diameter", "hub_length"], p["hub_diameter"] > 0 and p["hub_length"] > 0),
            FeatureNode("Bore", "cut", f"{p['bore_type']} Ø{p['bore_diameter']:g} + {p['bore_clearance']:g}",
                        ["bore_type", "bore_diameter", "flat_depth", "bore_clearance"]),
            FeatureNode("Set-screw holes", "circular pattern",
                        f"{p['set_screws']} × Ø{p['set_screw_diameter']:g}",
                        ["set_screws", "set_screw_diameter"], p["set_screws"] > 0 and p["hub_diameter"] > 0),
        ]

    def checks(self, p: dict[str, Any]) -> list[Check]:
        g = self._g(p)
        at = " at the hex's corners" if p["bore_type"] == "hex" else ""
        out = [
            Check("pitch", "Pitch / outside diameter", "info",
                  f"PD Ø{g['pd']:.3f} mm, OD Ø{g['od']:.3f} mm for {p['teeth']} × {g['p']:g} mm pitch "
                  f"({g['label']}, PLD {g['pld']:g} mm)", "PD = z·p/π;  OD = PD − 2·PLD", "geometric"),
            (Check("profile", "Groove profile is community-measured", "info",
                   "GT2 groove from the measured profile used by droftarts' parametric pulley "
                   f"(depth {g['depth']:g} mm, {g['groove_w']:g} mm wide at the OD) — fitted to real belts, "
                   "not Gates' proprietary data. Pitch and OD are exact — print a test pulley and check "
                   "belt engagement before production.", "", "rule")
             if p["profile"] == "gt2" else
             Check("profile", "Groove profile is approximate", "info",
                   f"Round-bottom groove (R{g['r']:g}, depth {g['depth']:g} mm, {FLANK_DEG:g}° flanks) sized "
                   "from the belt's nominal tooth; "
                   "not the ISO 13050 curvilinear profile. Pitch and OD are exact — print a test "
                   "pulley and check belt engagement before production.", "", "rule")),
            Check("teeth", "Groove count",
                  "pass" if p["teeth"] >= g["z_min"] else "warn",
                  f"{p['teeth']} grooves (rule of thumb ≥ {g['z_min']:g} for {g['label']}; fewer increases "
                  "belt flex fatigue and reduces teeth in mesh — check your belt's datasheet)",
                  "z ≥ z_min", "rule"),
            Check("root_wall", "Material under groove root",
                  "pass" if (g["root"] - g["wide"]) / 2 >= 2 else "warn" if (g["root"] - g["wide"]) / 2 >= 1 else "fail",
                  f"{(g['root'] - g['wide']) / 2:.2f} mm between bore and groove root{at}",
                  "(D_root − D_bore)/2", "geometric"),
            Check("land", "Land between grooves",
                  "pass" if g["land"] >= 0.8 else "warn" if g["land"] >= 0.5 else "fail",
                  f"{g['land']:.2f} mm at the OD. FDM with a 0.4 mm nozzle needs ≥ 0.8 mm; small-pitch "
                  "pulleys print best with a 0.25 mm nozzle, resin or SLS — or use more teeth.",
                  "p·OD/PD − w_groove(OD)", "geometric"),
        ]
        if p["hub_diameter"] > 0:
            wall = (p["hub_diameter"] - g["wide"]) / 2
            out.append(Check("hub_wall", "Hub wall around bore",
                             "pass" if wall >= 3 else "warn" if wall >= 1.5 else "fail",
                             f"{wall:.2f} mm{at} (≥ 3 mm recommended for set-screw threads)",
                             "(D_hub − D_bore)/2", "geometric"))
        if p["flanges"]:
            low = p["flange_height"] < 1.0
            out.append(Check("flange", "Flange height", "warn" if low else "pass",
                             f"{p['flange_height']:g} mm " + ("may let the belt ride over the flange" if low else "above the teeth (rule of thumb ≥ 1 mm)"),
                             "", "rule"))
        return out

    def derived(self, p: dict[str, Any]) -> dict[str, Any]:
        g = self._g(p)
        return {
            "Pitch Ø": f"{g['pd']:.3f} mm",
            "Outside Ø": f"{g['od']:.3f} mm",
            "Belt travel per rev": f"{p['teeth'] * g['p']:g} mm",
            "Belt speed @ 1000 rpm": f"{math.pi * g['pd'] * 1000 / 60000:.3f} m/s",
        }

    def kinematics(self, p):
        return [{"component": c, "origin": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0], "ratio": 1.0}
                for c in ("Pulley",)]
