"""Meshing spur- or helical-gear pair assembly with an optional base plate that locates both shafts at the
exact operating centre distance."""
from __future__ import annotations

import math
from typing import Any

import cadquery as cq

from .base import Check, Component, FeatureNode, Param, Template, bore_profile, bore_reach
from .gear import gear_geom, gear_solid, z_min_undercut


def hunting(z1: int, z2: int, lo: int = 8, hi: int = 400) -> str:
    """What the two tooth counts' common factor means, said for these counts. A pinion tooth meets gear tooth
    k·z₁ mod z₂ on its k-th turn: z₂ / gcd different teeth, so all of them only when the counts are coprime, and the
    pairings repeat every z₂ / gcd turns of the pinion. Which teeth meet is all it says: how they wear is not
    calculated. The example count is one the gear may have (`lo`..`hi`, the template's range)."""
    g = math.gcd(z1, z2)
    if g == 1:
        return (f"gcd(z₁, z₂) = 1: {z1} and {z2} have no common factor greater than one, so every pinion tooth meets "
                f"every gear tooth in turn; the full set of tooth pairings repeats every {z2} turns of the pinion")
    near = next((z for d in range(1, hi) for z in (z2 + d, z2 - d) if lo <= z <= hi and math.gcd(z1, z) == 1), None)
    return (f"gcd(z₁, z₂) = {g}: {z1} and {z2} have a common factor greater than one, so each pinion tooth only ever "
            f"meets {z2 // g} of the gear's {z2} teeth (z₂ / gcd), the same ones every {z2 // g} turns of the pinion"
            + (f". With a count that has no common factor with {z1}, such as {near} ({near / z1:.3f} : 1), every pinion "
               "tooth meets every gear tooth (an example of tooth pairing only: the ratio and the centre distance change "
               "with it)" if near else ""))


class GearPairTemplate(Template):
    id = "gear_pair"
    name = "Gear Pair (assembly)"
    category = "Power transmission"
    description = (
        "Two meshing involute gears (pinion + gear), spur or helical with opposite hands, positioned "
        "at the standard centre distance a = m_t(z₁+z₂)/2 and phased so the teeth interlock, with an "
        "optional base plate whose shaft holes are located at that exact distance. Reports ratio, "
        "transverse and overlap contact ratios and axial thrust."
    )
    keywords = ("gear pair", "gear train", "gearbox", "pinion and gear", "reduction", "gear set",
                "meshing gears", "two gears", "pinion", "gear reduction", "speed reducer",
                "helical gear pair", "helical gears")
    default_material = "nylon"
    check_interference = True  # the teeth must mesh without overlapping (about 0.4 s)
    example_prompt = "Make a 3:1 gear reduction with module 1.5, an 18-tooth pinion on a 5 mm D-shaft and an 8 mm gear bore, on a base plate."
    params = (
        Param("module", "Module", "float", 1.5, 0.3, 10, "mm", "Tooth geometry",
              "Common module of both gears", aliases=("module", "mod")),
        Param("pinion_teeth", "Pinion teeth", "int", 18, 8, 200, "", "Tooth geometry",
              "Teeth on the driving pinion"),
        Param("gear_teeth", "Gear teeth", "int", 54, 8, 400, "", "Tooth geometry",
              "Teeth on the driven gear"),
        Param("pressure_angle", "Pressure angle", "float", 20.0, 14.5, 25, "°", "Tooth geometry",
              "Standard is 20°"),
        Param("backlash", "Backlash", "float", 0.1, 0, 1, "mm", "Tooth geometry",
              "Circular backlash removed from each gear's teeth"),
        Param("helix_angle", "Helix angle", "float", 0.0, 0, 45, "°", "Tooth geometry",
              "0 = spur; helical gears mesh with opposite hands (pinion right, gear left)",
              aliases=("helix angle", "helix")),
        Param("face_width", "Face width", "float", 8.0, 1, 200, "mm", "Body", "Face width of both gears",
              aliases=("face width", "width", "thick", "thickness", "face", "wide")),
        Param("pinion_bore_type", "Pinion bore", "enum", "d_shaft", group="Shafts",
              description="Pinion bore profile", options=("round", "d_shaft", "double_d", "hex")),
        Param("pinion_bore", "Pinion bore Ø", "float", 5.0, 1, 150, "mm", "Shafts", "Pinion shaft diameter"),
        Param("gear_bore_type", "Gear bore", "enum", "round", group="Shafts",
              description="Gear bore profile", options=("round", "d_shaft", "double_d", "hex")),
        Param("gear_bore", "Gear bore Ø", "float", 8.0, 1, 300, "mm", "Shafts", "Gear shaft diameter"),
        Param("flat_depth", "D-flat depth", "float", 0.5, 0.1, 20, "mm", "Shafts", "Depth of D flats"),
        Param("base_plate", "Base plate", "bool", True, group="Assembly",
              description="Plate locating both shafts at the centre distance"),
        Param("plate_thickness", "Plate thickness", "float", 5.0, 1, 50, "mm", "Assembly", "Base plate thickness"),
        Param("plate_margin", "Plate margin", "float", 6.0, 2, 100, "mm", "Assembly",
              "Plate extends this far beyond each gear's outside diameter"),
        Param("shaft_clearance", "Shaft hole clearance", "float", 0.2, 0, 2, "mm", "Assembly",
              "Diametral clearance of the plate's shaft holes"),
        Param("gap", "Gear-to-plate gap", "float", 2.0, 0.5, 50, "mm", "Assembly",
              "Axial gap between the plate and the gears"),
    )

    def _g(self, p):
        z1, z2 = p["pinion_teeth"], p["gear_teeth"]
        g1 = gear_geom(p["module"], z1, p["pressure_angle"], p["helix_angle"])
        g2 = gear_geom(p["module"], z2, p["pressure_angle"], p["helix_angle"])
        return {"m": p["module"], "m_t": g1["m_t"], "alpha": g1["alpha_t"], "beta": g1["beta"],
                "z1": z1, "z2": z2, "r1": g1["r"], "r2": g2["r"],
                "ra1": g1["ra"], "ra2": g2["ra"], "rf1": g1["rf"], "rf2": g2["rf"],
                "rb1": g1["rb"], "rb2": g2["rb"], "a": g1["r"] + g2["r"]}

    def contact_ratio(self, p) -> float:
        """Transverse contact ratio ε_α (equals the classic spur value when β = 0)."""
        g = self._g(p)
        num = (math.sqrt(g["ra1"] ** 2 - g["rb1"] ** 2) + math.sqrt(g["ra2"] ** 2 - g["rb2"] ** 2)
               - g["a"] * math.sin(g["alpha"]))
        return num / (math.pi * g["m_t"] * math.cos(g["alpha"]))

    def overlap_ratio(self, p) -> float:
        return p["face_width"] * math.sin(math.radians(p["helix_angle"])) / (math.pi * p["module"])

    def validate(self, p):
        e = []
        g = self._g(p)
        z_min = z_min_undercut(p["pressure_angle"], p["helix_angle"])
        for name, z in (("Pinion", g["z1"]), ("Gear", g["z2"])):
            if z < z_min:
                e.append(f"{name} with {z} teeth undercuts at {p['pressure_angle']:g}° "
                         f"(minimum ≈ {math.ceil(z_min)}).")
        if p["backlash"] >= math.pi * g["m"] / 4:
            e.append("Backlash is too large for this module.")
        for name, rf, bore in (("Pinion", g["rf1"], p["pinion_bore"]), ("Gear", g["rf2"], p["gear_bore"])):
            if rf - bore / 2 < 1.5 * g["m"]:
                most = math.floor(20 * (rf - 1.5 * g["m"]) + 1e-9) / 10   # rounded down, so the suggestion is accepted
                e.append(f"{name} bore too large: only {rf - bore / 2:.1f} mm of rim below the teeth; use a bore of "
                         f"at most Ø{most:.1f} mm." if rf - bore / 2 > 0 else
                         f"{name} bore too large: Ø{bore:g} is wider than its tooth root (Ø{2 * rf:.1f} mm); use a "
                         f"bore of at most Ø{most:.1f} mm.")
        for name, t, d in (("Pinion", p["pinion_bore_type"], p["pinion_bore"]), ("Gear", p["gear_bore_type"], p["gear_bore"])):
            if t in ("d_shaft", "double_d") and p["flat_depth"] >= d / 2:
                e.append(f"{name} D-flat depth must be less than its bore radius.")
        if not e and self.contact_ratio(p) + self.overlap_ratio(p) < 1.2:
            e.append(f"Contact ratio {self.contact_ratio(p) + self.overlap_ratio(p):.2f} < 1.2 — the mesh would be rough.")
        return e

    def _gear(self, z, p, bore_type, bore, hand):
        solid = gear_solid(p["module"], z, p["pressure_angle"], p["backlash"], p["face_width"],
                           p["helix_angle"], hand)
        body = cq.Workplane("XY").add(solid)
        cut = bore_profile(cq.Workplane("XY").workplane(offset=-1), bore_type, bore,
                           p["flat_depth"]).extrude(p["face_width"] + 2)
        return body.cut(cut)

    def build(self, p: dict[str, Any]) -> list[Component]:
        g = self._g(p)
        # Helical: pinion right-hand, gear left-hand. Both flanks advance by b·tan β along the
        # pitch line over the face width, so phasing at z = 0 holds through the whole face.
        pinion = self._gear(g["z1"], p, p["pinion_bore_type"], p["pinion_bore"], 1)
        gear = self._gear(g["z2"], p, p["gear_bore_type"], p["gear_bore"], -1)
        # Pinion has a tooth on +X; rotate the gear so a tooth gap faces the pinion (180° + half pitch).
        phase = 180.0 + 180.0 / g["z2"]
        gear = gear.rotate((0, 0, 0), (0, 0, 1), phase).translate((g["a"], 0, 0))
        comps = [Component("Pinion", pinion.val().clean(), feature="Pinion"),
                 Component("Gear", gear.val().clean(), feature="Gear")]
        if p["base_plate"]:
            t, mg, c = p["plate_thickness"], p["plate_margin"], p["shaft_clearance"]
            x0, x1 = -g["ra1"] - mg, g["a"] + g["ra2"] + mg
            h = 2 * max(g["ra1"], g["ra2"]) + 2 * mg
            z_top = -p["gap"]
            plate = (cq.Workplane("XY").workplane(offset=z_top - t).center((x0 + x1) / 2, 0)
                     .rect(x1 - x0, h).extrude(t).edges("|Z").fillet(min(mg, 8)))
            plate = plate.cut(cq.Workplane("XY").workplane(offset=z_top - t - 1).center(0, 0)
                              .circle(bore_reach(p["pinion_bore_type"], p["pinion_bore"]) + c / 2).extrude(t + 2))
            plate = plate.cut(cq.Workplane("XY").workplane(offset=z_top - t - 1).center(g["a"], 0)
                              .circle(bore_reach(p["gear_bore_type"], p["gear_bore"]) + c / 2).extrude(t + 2))
            comps.append(Component("Base plate", plate.val().clean(), material="petg", feature="Base plate"))
        return comps

    def feature_tree(self, p):
        g = self._g(p)
        return [
            FeatureNode("Pinion", "component", f"z={g['z1']}, Ø{2 * g['ra1']:.2f} OD, {p['pinion_bore_type']} Ø{p['pinion_bore']:g}",
                        ["pinion_teeth", "pinion_bore_type", "pinion_bore"]),
            FeatureNode("Gear", "component", f"z={g['z2']}, Ø{2 * g['ra2']:.2f} OD, {p['gear_bore_type']} Ø{p['gear_bore']:g}",
                        ["gear_teeth", "gear_bore_type", "gear_bore"]),
            FeatureNode("Mate: centre distance", "constraint",
                        (f"a = m_t(z₁+z₂)/2 = {g['a']:.3f} mm, β = {p['helix_angle']:g}° (pinion RH, gear LH)"
                         if p["helix_angle"] else f"a = m(z₁+z₂)/2 = {g['a']:.3f} mm"),
                        ["module", "pinion_teeth", "gear_teeth", "helix_angle"]),
            FeatureNode("Mate: tooth phasing", "constraint", f"gear rotated 180° + 180°/z₂ = {180 + 180 / g['z2']:.3f}°", []),
            FeatureNode("Base plate", "component", f"t={p['plate_thickness']:g}, holes at a={g['a']:.3f}",
                        ["base_plate", "plate_thickness", "plate_margin", "shaft_clearance", "gap"], p["base_plate"]),
        ]

    def checks(self, p):
        g = self._g(p)
        eps = self.contact_ratio(p)
        m = g["m"]
        tooth_t = math.pi * m / 2 - p["backlash"]
        hexed = [(rf - bore_reach("hex", p[f"{k}_bore"]), k) for k, rf in (("pinion", g["rf1"]), ("gear", g["rf2"])) if p[f"{k}_bore_type"] == "hex"]
        corners = []
        if hexed:  # validate() measures the rim to the hex's flats; saved designs rest on that, so its corners are reported here
            rim, k = min(hexed)
            corners = [Check("hex_bore", "Rim at the hex bore's corners", "pass" if rim >= 2.5 * m else "warn" if rim >= 1.5 * m - 1e-9 else "fail",
                             f"{rim:.2f} mm below the {k}'s teeth (guideline ≥ 2.5·m = {2.5 * m:.2f} mm)", "r_f − A/√3", "rule")]
        helical = []
        if p["helix_angle"]:
            eb = self.overlap_ratio(p)
            helical = [
                Check("overlap", "Overlap contact ratio", "pass" if eb >= 1 else "info",
                      f"ε_β = {eb:.3f}; total ε_γ = ε_α + ε_β = {eps + eb:.3f}",
                      "ε_β = b·sin β / (π·m_n)", "geometric"),
                Check("thrust", "Axial thrust", "info",
                      f"F_a = F_t·tan β = {math.tan(g['beta']):.3f}·F_t on each shaft — needs shoulders or "
                      "thrust-capable bearings", "F_a = F_t·tan β", "estimate"),
                Check("end_edges", "Acute tooth end edges", "info",
                      f"Helical flanks meet the end faces at 90° − β = {90 - p['helix_angle']:g}°, so the ray-cast wall "
                      "reads thin right at those edges (a real feather edge, not a modelling error); a small "
                      "end chamfer or deburr removes it", "θ = 90° − β", "geometric"),
            ]
        return [
            Check("contact_ratio", "Contact ratio" + (" (transverse)" if p["helix_angle"] else ""),
                  "pass" if eps >= 1.4 or (p["helix_angle"] and eps + self.overlap_ratio(p) >= 2) else "warn",
                  f"ε_α = {eps:.3f} (≥ 1.4 recommended; ≥ 1.2 minimum for smooth transmission)",
                  "ε_α = [√(ra₁²−rb₁²) + √(ra₂²−rb₂²) − a·sin α_t] / (π·m_t·cos α_t)", "geometric"),
            *helical,
            Check("ratio", "Speed ratio", "info",
                  f"i = z₂/z₁ = {g['z2']}/{g['z1']} = {g['z2'] / g['z1']:.4f} : 1 — output turns "
                  f"{g['z1'] / g['z2']:.4f}× input speed, torque × {g['z2'] / g['z1']:.3f} (ideal, lossless)",
                  "i = z₂ / z₁", "estimate"),
            Check("tooth", "Tooth thickness at pitch circle",
                  "pass" if tooth_t >= 1.2 else "warn" if tooth_t >= 0.8 else "fail",
                  f"{tooth_t:.2f} mm", "s = π·m/2 − j", "geometric"),
            *corners,
            Check("hunting", "Hunting tooth", "pass" if math.gcd(g["z1"], g["z2"]) == 1 else "info", hunting(g["z1"], g["z2"], int(self.param("gear_teeth").min), int(self.param("gear_teeth").max)),
                  "gcd(z₁, z₂) = 1", "rule"),
        ]

    def derived(self, p):
        g = self._g(p)
        return {
            "Ratio": f"{g['z2'] / g['z1']:.4f} : 1",
            "Centre distance": f"{g['a']:.3f} mm",
            "Pinion pitch Ø": f"{2 * g['r1']:.3f} mm",
            "Gear pitch Ø": f"{2 * g['r2']:.3f} mm",
            "Contact ratio": f"{self.contact_ratio(p):.3f}",
            **({"Overlap ratio": f"{self.overlap_ratio(p):.3f}", "Transverse module": f"{g['m_t']:.4f} mm"}
               if p["helix_angle"] else {}),
        }

    def kinematics(self, p):
        g = self._g(p)
        return [{"component": "Pinion", "origin": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0], "ratio": 1.0},
                {"component": "Gear", "origin": [g["a"], 0.0, 0.0], "axis": [0.0, 0.0, 1.0],
                 "ratio": -g["z1"] / g["z2"]}]
