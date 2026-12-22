from __future__ import annotations

import math
from typing import Any

import cadquery as cq

from .base import Check, Component, FeatureNode, History, Param, Template, plain_thickness, rounded_rect_inside


class MountingPlateTemplate(Template):
    id = "mounting_plate"
    name = "Mounting Plate"
    category = "Structure"
    description = (
        "Flat mounting/adapter plate with rounded corners, corner holes, a rectangular grid or "
        "circular bolt pattern, an optional centre hole (e.g. NEMA motor pilot) and countersinks."
    )
    keywords = ("plate", "mounting plate", "adapter plate", "base plate", "panel", "nema", "motor mount plate",
                "motor plate")
    default_material = "pla"
    example_prompt = ("Make a 100 x 60 x 4 mm mounting plate with M3 corner holes and a 22 mm "
                      "centre hole with a 31 mm square NEMA 17 bolt pattern.")
    params = (
        Param("length", "Length", "float", 100.0, 5, 1000, "mm", "Body", "Plate length (X)",
              aliases=("length", "long")),
        Param("width", "Width", "float", 60.0, 5, 1000, "mm", "Body", "Plate width (Y)",
              aliases=("width", "wide")),
        Param("thickness", "Thickness", "float", 4.0, 0.8, 50, "mm", "Body", "Plate thickness",
              aliases=("thickness", "thick", "thicker", "thinner")),
        Param("corner_radius", "Corner radius", "float", 4.0, 0, 200, "mm", "Body",
              "Radius of the plate corners", aliases=("corner", "rounded")),
        Param("corner_holes", "Corner holes", "bool", True, group="Corner holes",
              description="Hole near each corner"),
        Param("corner_hole_diameter", "Corner hole Ø", "float", 3.4, 0.5, 40, "mm", "Corner holes",
              "Corner hole diameter (3.4 mm = M3 clearance)"),
        Param("corner_hole_inset", "Corner hole inset", "float", 6.0, 1, 200, "mm", "Corner holes",
              "Distance from each edge to the hole centre"),
        Param("pattern", "Hole pattern", "enum", "none", group="Pattern",
              description="Additional hole pattern", options=("none", "grid", "circular")),
        Param("grid_rows", "Grid rows", "int", 2, 1, 30, "", "Pattern", "Rows (Y) of the grid"),
        Param("grid_cols", "Grid columns", "int", 2, 1, 30, "", "Pattern", "Columns (X) of the grid"),
        Param("grid_spacing_x", "Grid spacing X", "float", 31.0, 1, 1000, "mm", "Pattern",
              "Centre spacing in X (31 mm = NEMA 17)"),
        Param("grid_spacing_y", "Grid spacing Y", "float", 31.0, 1, 1000, "mm", "Pattern",
              "Centre spacing in Y"),
        Param("circle_count", "Circular holes", "int", 6, 2, 72, "", "Pattern",
              "Number of holes on the bolt circle", aliases=("mounting holes", "holes")),
        Param("circle_pcd", "Bolt circle Ø", "float", 40.0, 2, 1000, "mm", "Pattern",
              "Pitch circle diameter"),
        Param("pattern_hole_diameter", "Pattern hole Ø", "float", 3.4, 0.5, 60, "mm", "Pattern",
              "Diameter of pattern holes"),
        Param("center_hole_diameter", "Centre hole Ø", "float", 0.0, 0, 800, "mm", "Pattern",
              "Central hole (0 = none)", aliases=("center hole", "centre hole", "pilot")),
        Param("countersink", "Countersink", "bool", False, group="Finishing",
              description="90° countersink on corner and pattern holes"),
        Param("countersink_diameter", "Countersink Ø", "float", 6.5, 1, 80, "mm", "Finishing",
              "Countersink outer diameter"),
        Param("edge_chamfer", "Top edge chamfer", "float", 0.0, 0, 10, "mm", "Finishing",
              "Chamfer on the top outline edges", aliases=("chamfer",)),
    )

    def _pattern_pts(self, p) -> list[tuple[float, float]]:
        if p["pattern"] == "grid":
            r, c = p["grid_rows"], p["grid_cols"]
            sx, sy = p["grid_spacing_x"], p["grid_spacing_y"]
            return [((i - (c - 1) / 2) * sx, (j - (r - 1) / 2) * sy) for i in range(c) for j in range(r)]
        if p["pattern"] == "circular":
            n, R = p["circle_count"], p["circle_pcd"] / 2
            return [(R * math.cos(2 * math.pi * k / n + math.pi / 2),
                     R * math.sin(2 * math.pi * k / n + math.pi / 2)) for k in range(n)]
        return []

    def fit_unstated(self, p, stated):
        """A plate stated too narrow for the default bolt circle ("an 80 x 40 mm plate with 3 M4 holes" was refused:
        "a hole runs off the plate edge"): a circle whose holes sit as far in from the edge as the corner holes do."""
        if p["pattern"] != "circular" or "circle_pcd" in stated or not any("hole at" in e for e in self.validate(p)):
            return []
        side = min(p["length"], p["width"])
        fit = side - 2 * p["corner_hole_inset"]
        if fit <= p["pattern_hole_diameter"] or self.validate({**p, "circle_pcd": fit}):
            return []           # no circle fits either: the refusal, with its reason, stands
        return [("circle_pcd", fit, f"Put the {p['circle_count']} holes evenly on a {fit:g} mm bolt circle, besides the corner holes "
                                    f"(the default {p['circle_pcd']:g} mm circle does not fit a plate {side:g} mm wide): their centres "
                                    f"are at least {p['corner_hole_inset']:g} mm in from the edge, as the corner holes' are. Say “grid” "
                                    "or set the pattern in the Sizes tab for another layout.")]

    def _corner_pts(self, p):
        if not p["corner_holes"]:
            return []
        ix, iy = p["length"] / 2 - p["corner_hole_inset"], p["width"] / 2 - p["corner_hole_inset"]
        return [(sx * ix, sy * iy) for sx in (-1, 1) for sy in (-1, 1)]

    def validate(self, p):
        e = []
        L, W, t = p["length"], p["width"], p["thickness"]
        if p["corner_radius"] >= min(L, W) / 2:
            e.append("Corner radius must be less than half the shortest side.")
        holes = [(x, y, p["corner_hole_diameter"]) for x, y in self._corner_pts(p)]
        holes += [(x, y, p["pattern_hole_diameter"]) for x, y in self._pattern_pts(p)]
        for x, y, d in holes:
            if abs(x) + d / 2 > L / 2 - 1.0 or abs(y) + d / 2 > W / 2 - 1.0:
                where = ("is outside the plate" if abs(x) - d / 2 >= L / 2 or abs(y) - d / 2 >= W / 2 else
                         "runs off the plate edge" if abs(x) + d / 2 > L / 2 or abs(y) + d / 2 > W / 2 else
                         "is within 1 mm of the plate edge")
                e.append(f"A Ø{d:g} hole at ({x:.1f}, {y:.1f}) {where} ({L:g} × {W:g} mm).")
                break
        ch = p["center_hole_diameter"]
        if ch:
            if ch >= min(L, W) - 2:
                e.append("Centre hole is larger than the plate.")
            for x, y, d in holes:
                if math.hypot(x, y) - d / 2 < ch / 2 + 1.0:
                    e.append("Centre hole collides with a mounting hole.")
                    break
        clash = False
        for i in range(len(holes)):
            for j in range(i + 1, len(holes)):
                xi, yi, di = holes[i]
                xj, yj, dj = holes[j]
                if math.hypot(xi - xj, yi - yj) < (di + dj) / 2 + 0.8:
                    clash = True
        if clash:
            e.append("Two holes overlap or are closer than 0.8 mm.")
        if p["countersink"]:
            if p["countersink_diameter"] <= max(p["corner_hole_diameter"], p["pattern_hole_diameter"]):
                e.append("Countersink diameter must exceed the hole diameter.")
            depth = (p["countersink_diameter"] - min(p["corner_hole_diameter"],
                                                     p["pattern_hole_diameter"])) / 2
            if depth >= t - 0.4:
                e.append("Countersink is deeper than the plate.")
        if p["edge_chamfer"] >= min(t, p["corner_radius"] or t):
            if p["edge_chamfer"] > 0:
                e.append("Edge chamfer must be smaller than the thickness and corner radius.")
        return e

    def build(self, p: dict[str, Any]) -> list[Component]:
        L, W, t = p["length"], p["width"], p["thickness"]
        h = History()
        body = h("Plate", cq.Workplane("XY").rect(L, W).extrude(t))
        if p["corner_radius"] > 0:
            body = h("Corner radius", body.edges("|Z").fillet(p["corner_radius"]))
        if p["edge_chamfer"] > 0:
            body = h("Top chamfer", body.faces(">Z").edges().chamfer(p["edge_chamfer"]))
        pattern_name = "Grid pattern" if p["pattern"] == "grid" else "Bolt circle"
        groups = [("Corner holes", self._corner_pts(p), p["corner_hole_diameter"]),
                  (pattern_name, self._pattern_pts(p), p["pattern_hole_diameter"])]
        for name, pts, d in groups:
            if pts:
                body = h(name, body.cut(cq.Workplane("XY").workplane(offset=-1).pushPoints(pts)
                                        .circle(d / 2).extrude(t + 2)))
        if p["countersink"]:
            cs_r = p["countersink_diameter"] / 2
            for _, pts, d in groups:
                depth = cs_r - d / 2  # 90° included angle → depth equals radial step
                for (x, y) in pts:
                    cone = cq.Solid.makeCone(d / 2, cs_r + 0.5, depth + 0.5,
                                             pnt=cq.Vector(x, y, t - depth),
                                             dir=cq.Vector(0, 0, 1))
                    body = h("Countersinks", body.cut(cq.Workplane("XY").add(cone)))
        if p["center_hole_diameter"] > 0:
            body = h("Centre hole", body.cut(cq.Workplane("XY").workplane(offset=-1)
                                             .circle(p["center_hole_diameter"] / 2).extrude(t + 2)))
        return [Component("Plate", body.val().clean(), history=h.steps)]

    def feature_tree(self, p):
        return [
            FeatureNode("Plate", "extrude", f"{p['length']:g} × {p['width']:g} × {p['thickness']:g} mm",
                        ["length", "width", "thickness"]),
            FeatureNode("Corner radius", "fillet", f"R{p['corner_radius']:g}", ["corner_radius"],
                        p["corner_radius"] > 0),
            FeatureNode("Corner holes", "pattern", f"4 × Ø{p['corner_hole_diameter']:g}, inset "
                        f"{p['corner_hole_inset']:g}", ["corner_holes", "corner_hole_diameter",
                                                        "corner_hole_inset"], p["corner_holes"]),
            FeatureNode("Grid pattern", "linear pattern",
                        f"{p['grid_cols']}×{p['grid_rows']} @ {p['grid_spacing_x']:g}×{p['grid_spacing_y']:g}",
                        ["grid_rows", "grid_cols", "grid_spacing_x", "grid_spacing_y", "pattern_hole_diameter"],
                        p["pattern"] == "grid"),
            FeatureNode("Bolt circle", "circular pattern",
                        f"{p['circle_count']} × Ø{p['pattern_hole_diameter']:g} on Ø{p['circle_pcd']:g}",
                        ["circle_count", "circle_pcd", "pattern_hole_diameter"], p["pattern"] == "circular"),
            FeatureNode("Centre hole", "cut", f"Ø{p['center_hole_diameter']:g}", ["center_hole_diameter"],
                        p["center_hole_diameter"] > 0),
            FeatureNode("Countersinks", "cut", f"Ø{p['countersink_diameter']:g} × 90°",
                        ["countersink", "countersink_diameter"], p["countersink"]),
            FeatureNode("Top chamfer", "chamfer", f"{p['edge_chamfer']:g} mm", ["edge_chamfer"],
                        p["edge_chamfer"] > 0),
        ]

    def checks(self, p):
        t = p["thickness"]
        out = [Check("thickness", "Plate thickness", "pass" if t >= 2 else "warn" if t >= 1.2 else "fail",
                     f"{t:.2f} mm", "t", "geometric", plain_thickness("The plate", t, 2, 1.2))]
        holes = [(x, y, p["corner_hole_diameter"]) for x, y in self._corner_pts(p)]
        holes += [(x, y, p["pattern_hole_diameter"]) for x, y in self._pattern_pts(p)]
        if holes:
            inside = [(rounded_rect_inside(x, y, p["length"], p["width"], p["corner_radius"]), d) for x, y, d in holes]
            edge = min(i - d / 2 for i, d in inside)
            dmax = max(d for *_, d in holes)
            status = 0 if edge >= dmax - 1e-9 else 1 if edge >= 1.2 else 2
            top = ""
            if p["countersink"] or p["edge_chamfer"] > 0:  # both narrow the strip at the top face
                at_top = min(i - (p["countersink_diameter"] if p["countersink"] else d) / 2 for i, d in inside) - p["edge_chamfer"]
                status = max(status, 0 if at_top >= 1.2 - 1e-9 else 1 if at_top > 1e-9 else 2)
                top = (f"; {at_top:.2f} mm at the top face, where the countersink or chamfer narrows it (≥ 1.2 mm)" if at_top > 1e-9 else
                       "; nothing is left at the top face, where the countersink or chamfer reaches the edge")
            out.append(Check("edge", "Minimum hole-to-edge ligament",
                             ("pass", "warn", "fail")[status],
                             (f"{edge:.2f} mm" if edge > 0 else "A hole runs off the rounded corner: no material left") + f" (guideline ≥ 1·d = {dmax:.2f} mm){top}",
                             "distance to the rounded outline − d/2", "geometric",
                             ("A hole runs off the rounded corner: no material is left." if edge <= 0 else
                              f"The closest hole leaves {edge:.2f} mm to the edge"
                              + ("" if not top else f", and {at_top:.2f} mm at the top face" if at_top > 1e-9 else ", and nothing at the top face")
                              + f"; the guideline is one hole diameter, {dmax:.2f} mm, or more.")))
        return out
