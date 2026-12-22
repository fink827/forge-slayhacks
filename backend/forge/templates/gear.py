from __future__ import annotations

import math
from typing import Any

import cadquery as cq

from .base import Check, Component, FeatureNode, History, Param, Template, bore_profile, bore_reach


def inv(a: float) -> float:
    return math.tan(a) - a


def involute_gear_wire(m: float, z: int, alpha_deg: float, backlash: float = 0.0,
                       samples: int = 12, addendum: float | None = None,
                       dedendum: float | None = None) -> cq.Wire:
    """Involute gear outline (standard full-depth, addendum m, dedendum 1.25 m).

    For a helical gear this is the transverse section: pass the transverse module and pressure
    angle, with addendum/dedendum taken from the normal module.

    Each flank is a B-spline interpolated through points computed analytically from the
    involute equation (about 1 µm off between them at module 2); tips and roots are true circular arcs.
    """
    alpha = math.radians(alpha_deg)
    r = m * z / 2
    rb = r * math.cos(alpha)
    ra = r + (m if addendum is None else addendum)
    rf = r - (1.25 * m if dedendum is None else dedendum)
    # half tooth angle at the pitch circle (minus backlash split on both flanks)
    psi = math.pi / (2 * z) - backlash / (2 * r)
    theta0 = psi + inv(alpha)  # half-angle of tooth at the base circle

    r_start = max(rb, rf)

    def flank_pts(sign: int, centre: float) -> list[cq.Vector]:
        pts = []
        for i in range(samples + 1):
            rho = r_start + (ra - r_start) * (i / samples)
            phi = inv(math.acos(min(rb / rho, 1.0)))
            ang = centre + sign * (theta0 - phi)
            pts.append(cq.Vector(rho * math.cos(ang), rho * math.sin(ang), 0))
        return pts

    def polar(rad, ang):
        return cq.Vector(rad * math.cos(ang), rad * math.sin(ang), 0)

    pitch = 2 * math.pi / z
    edges: list[cq.Edge] = []
    for k in range(z):
        c = k * pitch
        # right flank (sign -1) goes from root up to tip, on the clockwise side of the tooth
        right = flank_pts(-1, c)
        left = flank_pts(+1, c)
        tip_r_ang = c - (theta0 - inv(math.acos(rb / ra)))
        tip_l_ang = c + (theta0 - inv(math.acos(rb / ra)))
        base_r_ang = c - theta0 if rf < rb else c - (theta0 - inv(math.acos(rb / r_start)))
        base_l_ang = c + theta0 if rf < rb else c + (theta0 - inv(math.acos(rb / r_start)))

        # radial line from root circle up to base circle (only when root is below base)
        if rf < rb:
            edges.append(cq.Edge.makeLine(polar(rf, base_r_ang), polar(rb, base_r_ang)))
        edges.append(cq.Edge.makeSpline(right))
        edges.append(cq.Edge.makeThreePointArc(polar(ra, tip_r_ang), polar(ra, c),
                                               polar(ra, tip_l_ang)))
        edges.append(cq.Edge.makeSpline(list(reversed(left))))
        if rf < rb:
            edges.append(cq.Edge.makeLine(polar(rb, base_l_ang), polar(rf, base_l_ang)))
        # root arc to next tooth
        next_r_ang = (c + pitch) - (theta0 if rf < rb else (theta0 - inv(math.acos(rb / r_start))))
        start_ang = base_l_ang
        mid = (start_ang + next_r_ang) / 2
        edges.append(cq.Edge.makeThreePointArc(polar(rf if rf < rb else r_start, start_ang),
                                               polar(rf if rf < rb else r_start, mid),
                                               polar(rf if rf < rb else r_start, next_r_ang)))
    return cq.Wire.assembleEdges(edges)


def gear_geom(m_n: float, z: int, alpha_n_deg: float, beta_deg: float = 0.0) -> dict[str, float]:
    """Spur (β = 0) or helical gear geometry from normal module / pressure angle (ISO 21771)."""
    beta = math.radians(beta_deg)
    m_t = m_n / math.cos(beta)
    alpha_t = math.atan(math.tan(math.radians(alpha_n_deg)) / math.cos(beta))
    r = m_t * z / 2
    return {"m_n": m_n, "m_t": m_t, "beta": beta, "alpha_t": alpha_t, "r": r,
            "rb": r * math.cos(alpha_t), "ra": r + m_n, "rf": r - 1.25 * m_n,
            "lead": (2 * math.pi * r / math.tan(beta)) if beta else math.inf}


def z_min_undercut(alpha_n_deg: float, beta_deg: float = 0.0) -> float:
    """Fewest teeth without undercut for a standard rack cutter: 2·cos β / sin² α_t."""
    g = gear_geom(1.0, 20, alpha_n_deg, beta_deg)
    return 2 * math.cos(g["beta"]) / math.sin(g["alpha_t"]) ** 2


def gear_solid(m_n: float, z: int, alpha_n_deg: float, backlash: float, face_width: float,
               beta_deg: float = 0.0, hand: int = 1) -> cq.Solid:
    """Gear body. Helical gears sweep the transverse involute section along a true helix
    (screw motion: the section turns b·tan β / r radians over the face width); hand +1 = right."""
    g = gear_geom(m_n, z, alpha_n_deg, beta_deg)
    # backlash is specified in the normal plane; the transverse section needs j_t = j_n / cos β
    wire = involute_gear_wire(g["m_t"], z, math.degrees(g["alpha_t"]), backlash / math.cos(g["beta"]),
                              addendum=m_n, dedendum=1.25 * m_n)
    if not beta_deg:
        return cq.Solid.extrudeLinear(cq.Face.makeFromWires(wire), cq.Vector(0, 0, face_width))
    twist = hand * math.degrees(face_width * math.tan(g["beta"]) / g["r"])
    return cq.Solid.extrudeLinearWithRotation(wire, [], cq.Vector(0, 0, 0), cq.Vector(0, 0, face_width), twist)


class SpurGearTemplate(Template):
    id = "spur_gear"
    name = "Spur / Helical Gear"
    category = "Power transmission"
    description = (
        "Involute spur or helical gear (ISO full-depth profile) defined by normal module, tooth "
        "count, pressure angle and helix angle, with bore options, an optional hub and lightening "
        "holes. Helical teeth are the transverse involute swept along a true helix."
    )
    keywords = ("gear", "spur gear", "helical gear", "pinion", "cog", "sprocket")
    default_material = "nylon"
    example_prompt = "Generate a module 1.5 spur gear with 24 teeth, 8 mm face width and a 5 mm D-shaft bore."
    params = (
        Param("module", "Module", "float", 1.5, 0.3, 10, "mm", "Tooth geometry",
              "Pitch diameter / tooth count", aliases=("module", "mod")),
        Param("teeth", "Teeth", "int", 24, 8, 200, "", "Tooth geometry", "Number of teeth",
              aliases=("teeth", "tooth")),
        Param("pressure_angle", "Pressure angle", "float", 20.0, 14.5, 25, "°", "Tooth geometry",
              "Standard is 20°"),
        Param("backlash", "Backlash", "float", 0.1, 0, 1, "mm", "Tooth geometry",
              "Circular backlash removed from tooth thickness"),
        Param("helix_angle", "Helix angle", "float", 0.0, 0, 45, "°", "Tooth geometry",
              "0 = spur gear; 15–30° = helical (smoother, quieter, adds axial thrust)",
              aliases=("helix angle", "helix")),
        Param("helix_hand", "Helix hand", "enum", "right", group="Tooth geometry",
              description="A meshing helical gear must have the opposite hand", options=("right", "left")),
        Param("face_width", "Face width", "float", 8.0, 1, 200, "mm", "Body",
              "Axial thickness of the gear", aliases=("face width", "thick", "width", "thickness", "face", "wide")),
        Param("bore_type", "Bore type", "enum", "round", group="Shaft interface",
              description="Bore profile", options=("round", "d_shaft", "double_d", "hex")),
        Param("bore_diameter", "Bore Ø", "float", 5.0, 1, 150, "mm", "Shaft interface",
              "Shaft diameter", aliases=("bore", "shaft", "shaft hole", "axle")),
        Param("flat_depth", "D-flat depth", "float", 0.5, 0.1, 20, "mm", "Shaft interface",
              "Depth of the D flat"),
        Param("hub_diameter", "Hub Ø", "float", 0.0, 0, 300, "mm", "Hub",
              "Raised hub diameter (0 = no hub)", aliases=("hub",)),
        Param("hub_length", "Hub length", "float", 5.0, 0.5, 100, "mm", "Hub",
              "Hub protrusion beyond the gear face"),
        Param("lightening_holes", "Lightening holes", "int", 0, 0, 12, "", "Web",
              "Weight-reduction holes in the gear body"),
        Param("lightening_hole_diameter", "Lightening hole Ø", "float", 6.0, 1, 200, "mm", "Web",
              "Diameter of each lightening hole"),
        Param("chamfer", "Tooth chamfer", "float", 0.0, 0, 3, "mm", "Finishing",
              "Chamfer on the bore edges", aliases=("chamfer",)),
    )

    def _geom(self, p):
        return gear_geom(p["module"], p["teeth"], p["pressure_angle"], p["helix_angle"])

    def validate(self, p):
        e = []
        g = self._geom(p)
        z_min = z_min_undercut(p["pressure_angle"], p["helix_angle"])
        if p["teeth"] < z_min:
            e.append(f"{p['teeth']} teeth will undercut at {p['pressure_angle']:g}° pressure angle"
                     + (f" and {p['helix_angle']:g}° helix" if p["helix_angle"] else "")
                     + f" (minimum ≈ {math.ceil(z_min)}) — not supported without profile shift.")
        if p["backlash"] >= math.pi * p["module"] / 4:
            e.append("Backlash is too large for this module.")
        rim = g["rf"] - (p["bore_diameter"] / 2)
        if rim < 1.5 * p["module"]:
            need, most = 1.5 * p["module"], math.floor(20 * (g["rf"] - 1.5 * p["module"]) + 1e-9) / 10   # rounded down
            e.append(f"Bore too large: only {rim:.1f} mm between bore and tooth root (need ≥ {need:.1f} mm); "
                     f"use a bore of at most Ø{most:.1f} mm." if rim > 0 else
                     f"Bore too large: Ø{p['bore_diameter']:g} is wider than the tooth root (Ø{2 * g['rf']:.1f} mm); "
                     f"use a bore of at most Ø{most:.1f} mm.")
        if p["hub_diameter"]:
            if p["hub_diameter"] <= p["bore_diameter"] + 2:
                e.append("Hub must be at least 2 mm larger than the bore.")
            if p["hub_diameter"] >= 2 * g["rf"]:
                e.append("Hub must be smaller than the root diameter.")
        if p["bore_type"] in ("d_shaft", "double_d") and p["flat_depth"] >= p["bore_diameter"] / 2:
            e.append("D-flat depth must be less than the bore radius.")
        if p["lightening_holes"]:
            inner = max(p["hub_diameter"], p["bore_diameter"] + 4) / 2
            outer = g["rf"] - 1.5 * p["module"]
            span = outer - inner
            if p["lightening_hole_diameter"] >= span:
                e.append(f"Lightening holes must be < {span:.1f} mm for this gear." if span > 0 else
                         "This gear has no room for lightening holes between the hub and the tooth root: "
                         "set lightening holes to 0.")
            elif p["lightening_holes"] > 1:
                pcd = (inner + outer) / 2
                if 2 * pcd * math.sin(math.pi / p["lightening_holes"]) <= p["lightening_hole_diameter"] + 1:
                    e.append("Lightening holes overlap.")
        if p["chamfer"] >= min(p["face_width"] / 3, p["bore_diameter"] / 4):
            e.append("Chamfer too large for the bore / face width.")
        return e

    def build(self, p: dict[str, Any]) -> list[Component]:
        g = self._geom(p)
        fw = p["face_width"]
        solid = gear_solid(p["module"], p["teeth"], p["pressure_angle"], p["backlash"], fw,
                           p["helix_angle"], 1 if p["helix_hand"] == "right" else -1)
        body = cq.Workplane("XY").add(solid)
        h = History()
        h("Gear body", body)
        total_h = fw
        if p["hub_diameter"]:
            hub = cq.Workplane("XY").workplane(offset=fw - 0.01).circle(
                p["hub_diameter"] / 2).extrude(p["hub_length"] + 0.01)
            body = h("Hub", body.union(hub))
            total_h += p["hub_length"]
        if p["lightening_holes"]:
            inner = max(p["hub_diameter"], p["bore_diameter"] + 4) / 2
            outer = g["rf"] - 1.5 * p["module"]
            holes = (cq.Workplane("XY").workplane(offset=-1)
                     .polarArray((inner + outer) / 2, 0, 360, p["lightening_holes"])
                     .circle(p["lightening_hole_diameter"] / 2).extrude(fw + 2))
            body = h("Lightening holes", body.cut(holes))
        bore = bore_profile(cq.Workplane("XY").workplane(offset=-1), p["bore_type"],
                            p["bore_diameter"], p["flat_depth"]).extrude(total_h + 2)
        body = h("Bore", body.cut(bore))
        if p["chamfer"] > 0 and p["bore_type"] == "round":
            body = body.faces("<Z or >Z").edges(
                cq.selectors.RadiusNthSelector(0)).chamfer(p["chamfer"])
            h("Bore chamfer", body)
        return [Component("Gear", body.val().clean(), history=h.steps)]

    def feature_tree(self, p):
        g = self._geom(p)
        return [
            FeatureNode("Involute profile", "sketch",
                        f"m{p['module']:g}, z={p['teeth']}, α={p['pressure_angle']:g}°"
                        + (f" (transverse m{g['m_t']:.4g}, α_t {math.degrees(g['alpha_t']):.2f}°)" if p["helix_angle"] else ""),
                        ["module", "teeth", "pressure_angle", "backlash"]),
            FeatureNode("Gear body", "helical sweep" if p["helix_angle"] else "extrude",
                        f"{p['face_width']:g} mm face, Ø{2 * g['ra']:.2f} OD"
                        + (f", β={p['helix_angle']:g}° {p['helix_hand']}-hand" if p["helix_angle"] else ""),
                        ["face_width", "helix_angle", "helix_hand"]),
            FeatureNode("Hub", "extrude", f"Ø{p['hub_diameter']:g} × {p['hub_length']:g}",
                        ["hub_diameter", "hub_length"], p["hub_diameter"] > 0),
            FeatureNode("Lightening holes", "circular pattern",
                        f"{p['lightening_holes']} × Ø{p['lightening_hole_diameter']:g}",
                        ["lightening_holes", "lightening_hole_diameter"], p["lightening_holes"] > 0),
            FeatureNode("Bore", "cut", f"{p['bore_type']} Ø{p['bore_diameter']:g}",
                        ["bore_type", "bore_diameter", "flat_depth"]),
            FeatureNode("Bore chamfer", "chamfer", f"{p['chamfer']:g} mm", ["chamfer"], p["chamfer"] > 0),
        ]

    def checks(self, p):
        g = self._geom(p)
        m = p["module"]
        tooth_t = math.pi * m / 2 - p["backlash"]
        rim = g["rf"] - bore_reach(p["bore_type"], p["bore_diameter"])
        at = " at the hex's corners" if p["bore_type"] == "hex" else ""
        ratio = p["face_width"] / m
        corners = []
        if p["bore_type"] == "hex" and (p["hub_diameter"] or p["lightening_holes"]):
            # validate() keeps these clear of the hex's flats; saved designs rest on that, so its corners are reported here
            reach, left = bore_reach("hex", p["bore_diameter"]), []
            if p["hub_diameter"]:
                left.append((p["hub_diameter"] / 2 - reach, "the hub"))
            if p["lightening_holes"]:
                inner = max(p["hub_diameter"], p["bore_diameter"] + 4) / 2
                left.append(((inner + g["rf"] - 1.5 * m - p["lightening_hole_diameter"]) / 2 - reach, "the lightening holes"))
            t, what = min(left)
            corners = [Check("hex_bore", "Material at the hex bore's corners", "pass" if t >= 2 else "warn" if t > 1 else "fail",
                             (f"{t:.2f} mm" if t > 0 else "Nothing left") + f" between the corners and the edge of {what} (≥ 2 mm)",
                             "r_edge − A/√3", "geometric")]
        helical = []
        if p["helix_angle"]:
            eps_b = p["face_width"] * math.sin(g["beta"]) / (math.pi * m)
            helical = [
                Check("overlap", "Overlap (face) contact ratio", "pass" if eps_b >= 1 else "info",
                      f"ε_β = {eps_b:.2f} — ≥ 1 means a tooth is always engaged along the face",
                      "ε_β = b·sin β / (π·m_n)", "geometric"),
                Check("thrust", "Axial thrust", "info",
                      f"F_a = F_t·tan β = {math.tan(g['beta']):.3f}·F_t — needs a thrust face, shoulder or "
                      "bearing; a mating gear must be the opposite hand", "F_a = F_t·tan β", "estimate"),
                Check("end_edges", "Acute tooth end edges", "info",
                      f"Helical flanks meet the end faces at 90° − β = {90 - p['helix_angle']:g}°, so the ray-cast wall "
                      "reads thin right at those edges (a real feather edge, not a modelling error); a small "
                      "end chamfer or deburr removes it", "θ = 90° − β", "geometric"),
            ]
        return helical + [
            Check("tooth", "Tooth thickness at pitch circle",
                  "pass" if tooth_t >= 1.2 else "warn" if tooth_t >= 0.8 else "fail",
                  f"{tooth_t:.2f} mm — FDM needs ≥ ~1.2 mm (module ≥ ~0.8)",
                  "s = π·m/2 − j", "geometric"),
            Check("rim", "Rim below tooth root", "pass" if rim >= 2.5 * m else "warn" if rim >= 1.5 * m - 1e-9 else "fail",
                  f"{rim:.2f} mm{at} (guideline ≥ 2.5·m = {2.5 * m:.2f} mm)", "r_f − r_bore", "rule"),
            *corners,
            Check("face", "Face width ratio", "pass" if 6 <= ratio <= 16 else "info",
                  f"b/m = {ratio:.1f} (typical 6–16)", "b / m", "rule"),
            Check("contact", "Profile", "info",
                  f"Base circle Ø{2 * g['rb']:.2f} mm; root Ø{2 * g['rf']:.2f} mm. Standard "
                  "full-depth teeth with no profile shift.", "d_b = d·cos α", "geometric"),
        ]

    def derived(self, p):
        g = self._geom(p)
        m = p["module"]
        return {
            "Pitch diameter": f"{2 * g['r']:.3f} mm",
            "Outside diameter": f"{2 * g['ra']:.3f} mm",
            "Root diameter": f"{2 * g['rf']:.3f} mm",
            "Base diameter": f"{2 * g['rb']:.3f} mm",
            **({"Normal circular pitch": f"{math.pi * m:.3f} mm", "Transverse circular pitch": f"{math.pi * g['m_t']:.3f} mm"}
               if p["helix_angle"] else {"Circular pitch": f"{math.pi * m:.3f} mm"}),
            ("Centre distance to an opposite-hand twin" if p["helix_angle"] else
             "Centre distance to identical gear"): f"{2 * g['r']:.3f} mm",
            **({"Transverse module": f"{g['m_t']:.4f} mm",
                "Transverse pressure angle": f"{math.degrees(g['alpha_t']):.3f}°",
                "Lead": f"{g['lead']:.1f} mm ({p['helix_hand']}-hand)"} if p["helix_angle"] else {}),
        }

    def kinematics(self, p):
        return [{"component": c, "origin": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0], "ratio": 1.0}
                for c in ("Gear",)]
