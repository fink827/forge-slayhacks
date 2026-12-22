"""Butt hinge: two leaves with interleaved knuckles and a pin.

The pin axis runs along Y at height t (the leaf thickness) above the leaves' underside, and
each knuckle's outer radius equals t, so the leaves lie flat when open and fold exactly onto
each other when closed. Leaf A is fixed; leaf B turns about the pin by the opening angle
(180° = lying flat, 0° = folded shut).

Strength (the usual pin-joint estimates, with the pin as the weak link in shear):

    pin shear      V   = F / a,   a = (knuckles + 1) / 2, the knuckles of leaf A
    pin capacity   F   = a · (π/4 · d²) · τ,       τ = 0.577 · yield strength (von Mises)

Each leaf's load is taken as shared evenly by its knuckles. Cutting the pin after the first one
leaves F / a on that cut, the most any cut carries: the n − 1 planes do not share the load equally.

    bearing stress σ_b = F / (d · shortest total knuckle length of a leaf)
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import cadquery as cq

from ..materials import get_material
from .base import Check, Component, FeatureNode, History, Mate, Param, Template

if TYPE_CHECKING:
    from ..parsing import ParseContext

PIN_MATERIAL = "steel1018"


class HingeTemplate(Template):
    id = "hinge"
    name = "Butt Hinge (assembly)"
    category = "Assemblies"
    description = (
        "Two leaves with interleaved knuckles turning on a steel pin. The knuckle gaps and the pin "
        "clearance are measured on the built parts, the leaves are checked for overlap at the "
        "opening angle you set, and the pin's shear capacity is reported."
    )
    keywords = ("hinge", "butt hinge", "door hinge", "lid hinge", "pin hinge", "hinges")
    primary_length = "length"
    default_material = "petg"
    check_interference = True
    example_prompt = "Make a hinge 40 mm long with 25 mm leaves, 3 mm thick, 5 knuckles and a 3 mm pin."
    params = (
        Param("length", "Length", "float", 40.0, 10, 400, "mm", "Leaves", "Length along the pin", aliases=("length", "long")),
        Param("leaf_width", "Leaf width", "float", 25.0, 8, 300, "mm", "Leaves", "From the pin axis to each leaf's outer edge",
              aliases=("leaf width", "leaves", "leaf")),
        Param("thickness", "Leaf thickness", "float", 3.0, 1.5, 20, "mm", "Leaves", "Thickness of both leaves",
              aliases=("thickness", "thick")),
        Param("knuckles", "Knuckles", "int", 5, 3, 15, "", "Knuckles", "Total number of knuckles (odd)", aliases=("knuckles", "knuckle")),
        Param("knuckle_gap", "Knuckle gap", "float", 0.3, 0.1, 2, "mm", "Knuckles", "Gap between neighbouring knuckles, and behind them"),
        Param("pin_diameter", "Pin Ø", "float", 3.0, 1, 12, "mm", "Pin", "Diameter of the steel pin", aliases=("pin diameter", "pin")),
        Param("pin_clearance", "Pin clearance", "float", 0.3, 0.05, 1.5, "mm", "Pin", "Diametral clearance of the pin in the knuckles"),
        Param("holes", "Screw holes per leaf", "int", 2, 0, 6, "", "Mounting", "Screw holes along each leaf"),
        Param("hole_diameter", "Hole Ø", "float", 3.4, 1.5, 12, "mm", "Mounting", "3.4 clears M3", aliases=("hole diameter", "hole")),
        Param("open_angle", "Opening angle", "float", 180.0, 0, 270, "°", "Position",
              "180° lies flat, 90° is a right angle, 0° is folded shut", aliases=("opening angle", "open angle", "angle")),
    )

    def parse_text(self, ctx: ParseContext) -> str:
        m = ctx.find(r"(\d+(?:\.\d+)?)\s*mm\s+wide\s+lea(?:f|ves)\b|(?:leaves|leaf)\s+(\d+(?:\.\d+)?)\s*mm\s+wide")
        if m:  # "30mm wide leaves" (generic matching reads "30mm leaves" already)
            ctx.set("leaf_width", float(m.group(1) or m.group(2)))
            ctx.consume(m)
        m = ctx.find(r"(\d+)[\s-]+knuckles?")
        if m:
            ctx.set("knuckles", int(m.group(1)))
            ctx.consume(m)
        m = ctx.find(r"(\d+)\s+(?:screw\s+|mounting\s+)?holes?\s+(?:in|on|per)\s+(?:each\s+|every\s+)?(?:leaf|leaves)\b")
        if m:
            ctx.set("holes", int(m.group(1)))
            ctx.consume(m)
        m = ctx.find(r"(?:open(?:ed)?|opening)\s+(?:at\s+|to\s+|by\s+)?(\d+(?:\.\d+)?)\s*(?:°|deg(?:rees?)?)")
        if m:
            ctx.set("open_angle", float(m.group(1)))
            ctx.consume(m)
        if ctx.find(r"\b(?:closed|folded|shut)\b"):
            ctx.set("open_angle", 0.0)
        return ctx.text

    def _g(self, p) -> dict[str, Any]:
        n, L, g = p["knuckles"], p["length"], p["knuckle_gap"]
        seg = (L - (n - 1) * g) / n
        spans = [(-L / 2 + i * (seg + g), -L / 2 + i * (seg + g) + seg) for i in range(n)]
        return {"seg": seg, "spans": spans, "a": spans[0::2], "b": spans[1::2], "R": p["thickness"],
                "bore": p["pin_diameter"] + p["pin_clearance"]}

    def fit_unstated(self, p, stated):
        if "pin_diameter" in stated:
            return []
        # knuckle wall = thickness − (pin + clearance)/2 must stay ≥ 0.8 mm (validate)
        most = 2 * (p["thickness"] - 0.8) - p["pin_clearance"]
        if p["pin_diameter"] <= most:
            return []
        pin = int(most * 2) / 2  # 0.5 mm steps, rounded down
        if pin < 1.0:
            return []
        return [("pin_diameter", pin, f"Pin Ø{pin:g} mm, so {p['thickness']:g} mm leaves keep a 0.8 mm wall around it.")]

    def validate(self, p):
        e = []
        g = self._g(p)
        if p["knuckles"] % 2 == 0:
            e.append("Use an odd number of knuckles, so the fixed leaf holds both ends of the pin.")
        if g["seg"] < 2.0:
            e.append(f"Each knuckle would be {g['seg']:.2f} mm long; fewer knuckles or a longer hinge gives at least 2 mm.")
        wall = p["thickness"] - g["bore"] / 2
        if wall < 0.8:
            e.append((f"The knuckle wall around the pin would be {wall:.2f} mm" if wall >= 0 else
                      f"The pin's bore (Ø{g['bore']:g}) is wider than the knuckles (Ø{2 * p['thickness']:g}), so there is no knuckle wall")
                     + ": use a thinner pin or thicker leaves "
                     f"(knuckle radius = leaf thickness = {p['thickness']:g} mm).")
        if p["leaf_width"] < g["R"] + p["knuckle_gap"] + 4:
            e.append("The leaves are too narrow for their knuckles.")
        if p["holes"]:
            d = p["hole_diameter"]
            x = self._hole_x(p)
            if x - d / 2 < g["R"] + p["knuckle_gap"] + 1 or x + d / 2 > p["leaf_width"] - 1:
                e.append("The screw holes don't fit between the knuckles and the leaf's edge.")
            if p["length"] / p["holes"] < d + 2:
                e.append(f"{p['holes']} holes of Ø{d:g} don't fit along a {p['length']:g} mm leaf.")
        return e

    def _hole_x(self, p) -> float:
        inner = self._g(p)["R"] + p["knuckle_gap"]
        return (inner + p["leaf_width"]) / 2

    def _leaf(self, p, g, mine, theirs, label) -> tuple[cq.Workplane, History]:
        """A leaf on the −X side of the pin, lying flat (leaf B is mirrored and turned later)."""
        t, W, L, R, gap = p["thickness"], p["leaf_width"], p["length"], g["R"], p["knuckle_gap"]
        h = History()
        body = h(f"{label} plate", cq.Workplane("XY").box(W, L, t, centered=(False, True, False)).translate((-W, 0, 0)))
        for y0, y1 in theirs:  # clear the other leaf's knuckles
            cut = cq.Workplane("XY").box(R + gap, (y1 - y0) + 2 * gap, t + 2, centered=(False, False, False))
            body = body.cut(cut.translate((-(R + gap), y0 - gap, -1)))
        h(f"{label} plate", body)
        for y0, y1 in mine:
            k = cq.Workplane("XZ").center(0, R).circle(R).extrude(-(y1 - y0)).translate((0, y0, 0))
            body = body.union(k)
        h(f"{label} knuckles", body)
        bore = cq.Workplane("XZ").center(0, R).circle(g["bore"] / 2).extrude(-(L + 2)).translate((0, -L / 2 - 1, 0))
        body = h(f"{label} knuckles", body.cut(bore))
        if p["holes"]:
            n = p["holes"]
            pts = [(-self._hole_x(p), L * (i + 0.5) / n - L / 2) for i in range(n)]
            body = h(f"{label} holes", body.cut(cq.Workplane("XY").workplane(offset=-1).pushPoints(pts)
                                                 .circle(p["hole_diameter"] / 2).extrude(t + 2)))
        return body, h

    def build(self, p: dict[str, Any]) -> list[Component]:
        g = self._g(p)
        R = g["R"]
        a, ha = self._leaf(p, g, g["a"], g["b"], "Leaf A")
        b, hb = self._leaf(p, g, g["b"], g["a"], "Leaf B")
        # leaf B: mirror to the +X side (a half turn about the vertical through the pin keeps
        # its knuckle spans, because the hinge is symmetric along Y only for the plate — so
        # mirror in X instead), then turn about the pin by 180° − opening angle
        turn = 180.0 - p["open_angle"]

        def place(shape: cq.Shape) -> cq.Shape:
            m = shape.mirror("YZ")
            return m.rotate(cq.Vector(0, 0, R), cq.Vector(0, 1, R), -turn) if abs(turn) > 1e-12 else m

        comp_b = Component("Leaf B", place(b.val().clean()), history=[(n, place(s)) for n, s in hb.steps])
        pin = cq.Workplane("XZ").center(0, R).circle(p["pin_diameter"] / 2).extrude(-p["length"]).translate((0, -p["length"] / 2, 0))
        return [Component("Leaf A", a.val().clean(), history=ha.steps), comp_b,
                Component("Pin", pin.val().clean(), material=PIN_MATERIAL, feature="Pin", purchased=True,
                          bom_name=f"Steel pin Ø{p['pin_diameter']:g} × {p['length']:g} mm")]

    def mates(self, p) -> list[Mate]:
        g = self._g(p)
        r, rb = p["pin_diameter"] / 2, g["bore"] / 2
        out = [Mate("fit", "Pin", "Leaf A", "Pin in leaf A's knuckles", r, rb, p["pin_clearance"]),
               Mate("fit", "Pin", "Leaf B", "Pin in leaf B's knuckles", r, rb, p["pin_clearance"])]
        if p["open_angle"] >= 30:  # closer to shut, the plates approach each other and the gap is no longer the knuckle gap
            out.append(Mate("clearance", "Leaf A", "Leaf B", "Gap between the two leaves' knuckles", expect=p["knuckle_gap"]))
        return out

    def explode(self, p):
        return [{"component": "Pin", "direction": [0.0, 1.0, 0.0], "distance": p["length"] * 1.2},
                {"component": "Leaf B", "direction": [1.0, 0.0, 0.0], "distance": p["thickness"] * 3}]

    def capacity(self, p) -> dict[str, float]:
        """Pin shear capacity and the bearing stress it puts on the weaker leaf."""
        g = self._g(p)
        pin = get_material(PIN_MATERIAL)
        tau = 0.577 * float(pin.get("yield_mpa") or pin["tensile_mpa"])
        planes = p["knuckles"] - 1
        a = (p["knuckles"] + 1) // 2  # the end knuckles' cuts carry 1/a of the load, the others less
        F = a * math.pi / 4 * p["pin_diameter"] ** 2 * tau
        short = min(len(g["a"]), len(g["b"])) * g["seg"]
        return {"shear_planes": planes, "tau_mpa": tau, "pin_capacity_n": F, "worst_plane_share": 1 / a, "bearing_length_mm": short,
                "bearing_stress_mpa": F / (p["pin_diameter"] * short)}

    def feature_tree(self, p):
        g = self._g(p)
        out = []
        for label, mine in (("Leaf A", g["a"]), ("Leaf B", g["b"])):
            out += [FeatureNode(f"{label} plate", "extrude", f"{p['leaf_width']:g} × {p['length']:g} × {p['thickness']:g} mm",
                                ["leaf_width", "length", "thickness"]),
                    FeatureNode(f"{label} knuckles", "pattern", f"{len(mine)} × {g['seg']:.2f} mm, bore Ø{g['bore']:g}",
                                ["knuckles", "knuckle_gap", "pin_diameter", "pin_clearance"]),
                    FeatureNode(f"{label} holes", "pattern", f"{p['holes']} × Ø{p['hole_diameter']:g}", ["holes", "hole_diameter"],
                                p["holes"] > 0)]
        out += [FeatureNode("Pin", "component", f"Ø{p['pin_diameter']:g} × {p['length']:g} mm steel (purchased)", ["pin_diameter", "length"]),
                FeatureNode("Mate: leaf B on the pin", "constraint", f"opened {p['open_angle']:g}°", ["open_angle"])]
        return out

    def checks_for(self, p, material: str) -> list[Check]:
        c = self.capacity(p)
        mat = get_material(material)
        strength = float(mat.get("yield_mpa") or mat["tensile_mpa"])
        ok = c["bearing_stress_mpa"] <= strength
        leaf_limit = strength * p["pin_diameter"] * c["bearing_length_mm"]
        return [
            Check("pin_shear", "Pin shear capacity", "info",
                  f"{c['pin_capacity_n']:.0f} N before the steel pin starts to yield in shear. Of its {c['shear_planes']} shear "
                  f"planes the outer two carry the most, 1/{round(1 / c['worst_plane_share'])} of the load each (knuckles of a leaf "
                  f"loaded evenly): {round(1 / c['worst_plane_share'])} × π/4 × {p['pin_diameter']:g}² mm² × {c['tau_mpa']:.0f} MPa. "
                  "Bending of the pin is not included.",
                  "F = (n + 1)/2 · π/4 · d² · 0.577·σ_y", "estimate"),
            Check("knuckle_bearing", "Knuckles against the pin", "pass" if ok else "warn",
                  (f"At the pin's capacity the knuckles would see {c['bearing_stress_mpa']:.0f} MPa of bearing stress against "
                   f"{mat['name']}'s {strength:g} MPa: the knuckles give way first, at about {leaf_limit:.0f} N."
                   if not ok else
                   f"Bearing stress {c['bearing_stress_mpa']:.0f} MPa at the pin's capacity, within {mat['name']}'s {strength:g} MPa."),
                  "σ_b = F / (d · total knuckle length of the weaker leaf)", "estimate"),
        ]

    def checks(self, p):
        return self.checks_for(p, self.default_material)

    def derived(self, p):
        g = self._g(p)
        c = self.capacity(p)
        return {"Knuckle length": f"{g['seg']:.2f} mm", "Knuckle bore": f"Ø{g['bore']:g} mm",
                "Pin shear capacity": f"{c['pin_capacity_n']:.0f} N", "Open width": f"{2 * p['leaf_width']:g} mm"}
