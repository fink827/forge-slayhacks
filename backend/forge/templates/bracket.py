from __future__ import annotations

from typing import Any

import cadquery as cq

from .base import Check, Component, FeatureNode, History, Param, Template, plain_thickness


class BracketTemplate(Template):
    id = "bracket"
    name = "L-Bracket"
    category = "Structure"
    description = (
        "L-shaped mounting bracket with an inner bend radius, hole patterns on both legs, an "
        "optional triangular gusset and edge fillets/chamfers."
    )
    keywords = ("bracket", "l-bracket", "angle bracket", "corner bracket", "angle")
    default_material = "petg"
    example_prompt = ("Create an L-shaped mounting bracket 40 mm by 50 mm, 30 mm wide and 4 mm "
                      "thick with two M4 holes on each leg and a gusset.")
    params = (
        Param("base_length", "Base leg length", "float", 40.0, 5, 500, "mm", "Body",
              "Length of the horizontal leg (outside)", aliases=("base", "horizontal leg", "length")),
        Param("upright_height", "Upright leg height", "float", 40.0, 5, 500, "mm", "Body",
              "Height of the vertical leg (outside)", aliases=("height", "vertical leg", "upright")),
        Param("width", "Width", "float", 30.0, 3, 500, "mm", "Body", "Bracket width",
              aliases=("width", "wide")),
        Param("thickness", "Thickness", "float", 4.0, 0.8, 50, "mm", "Body", "Plate thickness",
              aliases=("thickness", "thick", "thicker", "thinner")),
        Param("bend_radius", "Inner bend radius", "float", 3.0, 0, 50, "mm", "Body",
              "Fillet on the inside corner (stress relief)", aliases=("bend", "inner radius")),
        Param("base_holes", "Holes in base", "int", 2, 0, 20, "", "Holes",
              "Number of holes along the base leg"),
        Param("upright_holes", "Holes in upright", "int", 2, 0, 20, "", "Holes",
              "Number of holes along the upright leg"),
        Param("hole_diameter", "Hole Ø", "float", 4.3, 0.5, 40, "mm", "Holes",
              "Hole diameter (4.3 mm = M4 clearance)", aliases=("hole", "holes")),
        Param("slotted_holes", "Slotted holes", "bool", False, group="Holes",
              description="Make upright holes vertical slots for adjustment"),
        Param("slot_length", "Slot length", "float", 6.0, 0.5, 100, "mm", "Holes",
              "Extra travel of each slot"),
        Param("gusset", "Gusset", "bool", False, group="Reinforcement",
              description="Triangular stiffening rib in the corner"),
        Param("gusset_thickness", "Gusset thickness", "float", 4.0, 0.8, 50, "mm", "Reinforcement",
              "Thickness of the gusset rib"),
        Param("gusset_size", "Gusset leg size", "float", 20.0, 2, 400, "mm", "Reinforcement",
              "Length of the gusset legs along each plate"),
        Param("edge_fillet", "Outer corner fillet", "float", 2.0, 0, 50, "mm", "Finishing",
              "Radius on the free corners of the legs", aliases=("fillet", "round", "rounded")),
        Param("edge_chamfer", "Edge chamfer", "float", 0.0, 0, 10, "mm", "Finishing",
              "Chamfer on the outer bend edge", aliases=("chamfer",)),
    )

    def _hole_positions(self, length: float, t: float, n: int) -> list[float]:
        """Hole centres along a leg measured from the outer corner, spaced over the free span."""
        if n <= 0:
            return []
        start, end = t, length
        span = end - start
        return [start + span * (i + 0.5) / n for i in range(n)]

    def validate(self, p: dict[str, Any]) -> list[str]:
        e: list[str] = []
        t = p["thickness"]
        if t * 2 >= min(p["base_length"], p["upright_height"]):
            e.append("Legs must be longer than twice the thickness.")
        if p["bend_radius"] > min(p["base_length"], p["upright_height"]) - t - 1:
            e.append("Inner bend radius too large for the leg lengths.")
        d = p["hole_diameter"]
        if (p["base_holes"] or p["upright_holes"]) and d >= p["width"] - 2.0:
            e.append(f"Holes (Ø{d:g}) must be at least 1 mm from the side edges "
                     f"(width {p['width']:g} mm).")
        for leg, n, L in (("base", p["base_holes"], p["base_length"]),
                          ("upright", p["upright_holes"], p["upright_height"])):
            if n:
                free = L - t - p["bend_radius"]
                pos = self._hole_positions(L, t, n)
                extra = p["slot_length"] if (leg == "upright" and p["slotted_holes"]) else 0
                if pos[0] - (d + extra) / 2 < t + p["bend_radius"] + 0.5:
                    e.append(f"{leg.capitalize()} holes collide with the bend — use fewer holes "
                             "or a longer leg.")
                if n > 1 and (pos[1] - pos[0]) <= d + extra + 1:
                    e.append(f"{leg.capitalize()} holes overlap.")
                if free < d + 1:
                    e.append(f"{leg.capitalize()} leg too short for Ø{d:g} holes.")
                if L - pos[-1] - (d + extra) / 2 < 1.0:
                    e.append(f"{leg.capitalize()} holes too close to the leg end.")
        if p["gusset"]:
            if p["gusset_size"] >= min(p["base_length"], p["upright_height"]) - t:
                e.append("Gusset is longer than the legs.")
            if p["gusset_thickness"] >= p["width"]:
                e.append("Gusset thicker than the bracket width.")
            if (p["base_holes"] % 2 == 1 or p["upright_holes"] % 2 == 1):
                gs = t + p["gusset_size"]
                for n, L in ((p["base_holes"], p["base_length"]),
                             (p["upright_holes"], p["upright_height"])):
                    if n % 2 == 1:
                        mid = self._hole_positions(L, t, n)
                        if any(x - d / 2 < gs for x in mid):
                            e.append("A centred hole collides with the gusset — use an even "
                                     "number of holes or a smaller gusset.")
                            break
        free_edge = min(p["width"], p["base_length"], p["upright_height"]) / 2 - 0.5
        if p["edge_fillet"] >= free_edge:
            e.append(f"Corner fillet must be < {free_edge:.1f} mm.")
        if p["edge_chamfer"] >= t:
            e.append("Chamfer must be smaller than the thickness.")
        return e

    def _gusset_access(self, p: dict[str, Any]) -> Check:
        """Holes and gusset share the bracket's centre line, so the rib stands over every hole nearer the
        corner than its end. `validate` refuses that for odd hole counts only; designs with two holes a
        leg, FORGE's own example among them, were always built this way, so they are reported, not refused."""
        t, d, end = p["thickness"], p["hole_diameter"], p["thickness"] + p["gusset_size"]
        said, lost, tight = [], False, 0
        for leg, n, L in (("base", p["base_holes"], p["base_length"]), ("upright", p["upright_holes"], p["upright_height"])):
            half = d / 2 + (p["slot_length"] / 2 if leg == "upright" and p["slotted_holes"] else 0)
            pos = self._hole_positions(L, t, n)
            covered = sum(x - half < end - 1e-9 for x in pos)
            # a socket head is up to 0.81 × its clearance hole in radius (ISO 4762 heads, ISO 273 medium holes)
            tight += sum(x - half < end + 0.31 * d and x - half >= end - 1e-9 for x in pos)
            if covered:
                said.append(f"{covered} of {n} {leg} holes")
                lost |= covered == n
        detail = (" and ".join(said) + f" {'is' if len(said) == 1 and said[0].startswith('1 ') else 'are'} under the gusset, "
                  f"which reaches {end:g} mm from the corner: no screw goes in there. Use a smaller gusset, or no gusset."
                  if said else f"{tight} hole{'s' if tight != 1 else ''} next to the gusset's end with no room for a screw head."
                  if tight else f"The gusset ends {end:g} mm from the corner, clear of every hole and its screw head.")
        return Check("gusset_access", "Holes clear of the gusset", "fail" if lost else "warn" if said or tight else "pass",
                     detail, "x − d/2 ≥ t + gusset leg (+ 0.31·d for the head)", "geometric")

    def build(self, p: dict[str, Any]) -> list[Component]:
        L, H, W, t = p["base_length"], p["upright_height"], p["width"], p["thickness"]
        # Profile in XZ plane, extruded along Y (width). Outer corner at origin.
        prof = (cq.Workplane("XZ").polyline([(0, 0), (L, 0), (L, t), (t, t), (t, H), (0, H)])
                .close().extrude(-W))
        h = History()
        body = h("L profile", prof)
        if p["bend_radius"] > 0:
            body = body.edges("|Y").edges(cq.selectors.NearestToPointSelector((t, W / 2, t))) \
                .fillet(p["bend_radius"])
            h("Inner bend fillet", body)
        if p["edge_chamfer"] > 0:
            body = body.edges("|Y").edges(cq.selectors.NearestToPointSelector((0, W / 2, 0))) \
                .chamfer(p["edge_chamfer"])
            h("Outer chamfer", body)
        if p["edge_fillet"] > 0:
            r = p["edge_fillet"]
            body = body.edges("|Z").edges(">X").fillet(r)
            body = h("Corner fillets", body.edges("|X").edges(">Z").fillet(r))

        d = p["hole_diameter"]
        for x in self._hole_positions(L, t, p["base_holes"]):
            cyl = cq.Workplane("XY").center(x, W / 2).circle(d / 2).extrude(t * 3).translate((0, 0, -t))
            body = h("Base holes", body.cut(cyl))
        for z in self._hole_positions(H, t, p["upright_holes"]):
            wp = cq.Workplane("YZ").workplane(offset=-t)
            if p["slotted_holes"]:
                cutter = wp.center(W / 2, z).slot2D(d + p["slot_length"], d, 90).extrude(t * 3)
            else:
                cutter = wp.center(W / 2, z).circle(d / 2).extrude(t * 3)
            body = h("Upright " + ("slots" if p["slotted_holes"] else "holes"), body.cut(cutter))

        if p["gusset"]:
            g, gt = p["gusset_size"], p["gusset_thickness"]
            rib = (cq.Workplane("XZ").polyline([(t - 0.01, t - 0.01), (t + g, t - 0.01),
                                                (t - 0.01, t + g)]).close()
                   .extrude(-gt).translate((0, W / 2 - gt / 2, 0)))
            body = h("Gusset", body.union(rib))
        return [Component("Bracket", body.val().clean(), history=h.steps)]

    def feature_tree(self, p: dict[str, Any]) -> list[FeatureNode]:
        return [
            FeatureNode("L profile", "extrude",
                        f"{p['base_length']:g} × {p['upright_height']:g} × {p['width']:g} mm, "
                        f"t={p['thickness']:g}", ["base_length", "upright_height", "width", "thickness"]),
            FeatureNode("Inner bend fillet", "fillet", f"R{p['bend_radius']:g}", ["bend_radius"],
                        p["bend_radius"] > 0),
            FeatureNode("Base holes", "linear pattern",
                        f"{p['base_holes']} × Ø{p['hole_diameter']:g}", ["base_holes", "hole_diameter"],
                        p["base_holes"] > 0),
            FeatureNode("Upright " + ("slots" if p["slotted_holes"] else "holes"), "linear pattern",
                        f"{p['upright_holes']} × Ø{p['hole_diameter']:g}",
                        ["upright_holes", "slotted_holes", "slot_length"], p["upright_holes"] > 0),
            FeatureNode("Gusset", "extrude", f"{p['gusset_size']:g} mm, t={p['gusset_thickness']:g}",
                        ["gusset", "gusset_size", "gusset_thickness"], p["gusset"]),
            FeatureNode("Corner fillets", "fillet", f"R{p['edge_fillet']:g}", ["edge_fillet"],
                        p["edge_fillet"] > 0),
            FeatureNode("Outer chamfer", "chamfer", f"{p['edge_chamfer']:g} mm", ["edge_chamfer"],
                        p["edge_chamfer"] > 0),
        ]

    def checks(self, p: dict[str, Any]) -> list[Check]:
        t, d, W = p["thickness"], p["hole_diameter"], p["width"]
        side = (W - d) / 2
        out = [
            Check("thickness", "Plate thickness", "pass" if t >= 2 else "warn" if t >= 1.2 else "fail",
                  f"{t:.2f} mm", "t", "geometric", plain_thickness("The plate", t, 2, 1.2)),
        ]
        if p["base_holes"] or p["upright_holes"]:
            out.append(Check("edge_dist", "Hole-to-side-edge distance",
                             "pass" if side >= d - 1e-9 else "warn",
                             f"{side:.2f} mm (rule of thumb ≥ 1.5·d from centre = "
                             f"{1.5 * d:.2f} mm → edge {1.5 * d - d / 2:.2f} mm)",
                             "e = (W − d) / 2 ≥ d", "rule",
                             f"The holes leave {side:.2f} mm to the side edge; the rule of thumb is one hole diameter, {d:.2f} mm, or more."))
        if p["gusset"] and (p["base_holes"] or p["upright_holes"]):
            out.append(self._gusset_access(p))
        ratio = p["bend_radius"] / t if t else 0
        out.append(Check("bend", "Inner corner stress relief",
                         "pass" if ratio >= 0.5 else "warn",
                         f"R/t = {ratio:.2f} (≥ 0.5 reduces stress concentration at the corner)",
                         "R_bend / t", "rule",
                         f"The inner corner's radius is {ratio:.2f} times the thickness; 0.5 or more eases the stress at the corner."))
        # Simple cantilever estimate for the upright, load F at the tip, bending about width axis.
        I = W * t ** 3 / 12.0
        out.append(Check("stiffness", "Upright section modulus", "info",
                         f"I = {I:.1f} mm⁴, Z = {I / (t / 2):.1f} mm³ (per leg, ignoring holes "
                         "and gusset). Simplified beam estimate — not FEA.",
                         "I = W·t³/12, Z = I/(t/2)", "estimate"))
        return out

    def derived(self, p: dict[str, Any]) -> dict[str, Any]:
        return {"Inside clear height": f"{p['upright_height'] - p['thickness']:.1f} mm",
                "Inside clear length": f"{p['base_length'] - p['thickness']:.1f} mm"}
