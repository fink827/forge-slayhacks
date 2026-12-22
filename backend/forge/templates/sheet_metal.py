"""Bent sheet-metal bracket with its flat pattern.

One bend joins two flanges. The flanges are dimensioned the way a drawing does it: from the
outside of the sheet to the outside corner where the two outer faces would meet (the outside
mould line). The flat blank a shop cuts is shorter than the two flange lengths added together,
by the bend deduction:

    bend allowance   BA   = θ · (R + K·T)          length of the neutral axis through the bend
    outside setback  OSSB = (R + T) · tan(θ / 2)
    bend deduction   BD   = 2 · OSSB − BA
    flat length      L    = A + B − BD

with θ the bend angle (the angle the flange is turned through), R the inside radius, T the
thickness and K the K-factor: where the neutral axis sits through the thickness (0.5 = the
middle; real values are 0.3 to 0.5 and depend on the material, the tooling and R/T — ask the
shop for theirs).

Two bends (`form` = "u_channel", both bends the same way, or "z_bracket", the second bend the
other way) use the same angle and radius for both. Each flange is dimensioned to the outside
mould lines of the bends it touches, so the middle flange loses two setbacks:

    flat parts  A − OSSB,  B − 2·OSSB,  C − OSSB        flat length  L = A + B + C − 2·BD
"""
from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING, Any

import cadquery as cq

from ..materials import get_material
from ..parsing import METRIC_CLEARANCE, inches_to_mm
from .base import Check, Component, FeatureNode, History, Param, Template

if TYPE_CHECKING:
    from ..parsing import ParseContext


# Smallest inside radius in sheet thicknesses, where it is not 1: the low end of the 2 to 3 × T the
# check states for 6061-T6. A rule of thumb; the radius a shop needs also depends on thickness and grain.
MIN_BEND_T = {"al6061": 2.0}


def bend_math(T: float, R: float, K: float, angle_deg: float, A: float, B: float) -> dict[str, float]:
    th = math.radians(angle_deg)
    BA = th * (R + K * T)
    OSSB = (R + T) * math.tan(th / 2)
    BD = 2 * OSSB - BA
    return {"theta": th, "BA": BA, "OSSB": OSSB, "BD": BD, "flat_a": A - OSSB, "flat_b": B - OSSB,
            "L": A + B - BD}


class SheetMetalBracketTemplate(Template):
    id = "sheet_metal_bracket"
    name = "Sheet-Metal Bracket"
    category = "Sheet metal"
    description = (
        "A bracket bent from flat sheet: two flanges joined by one bend, with screw holes in each. "
        "FORGE unfolds it with the bend-allowance formula and exports the flat pattern as a DXF "
        "(cut outline, holes and the bend line) for laser or waterjet cutting."
    )
    keywords = ("sheet metal", "sheet-metal", "sheetmetal", "bent bracket", "folded bracket", "bent sheet",
                "flat pattern", "laser cut bracket", "press brake", "u channel", "u-channel", "z bracket", "z-bracket",
                "bent steel", "bent stainless", "bent aluminium", "bent aluminum", "bent brass", "bent metal")
    default_material = "al6061"
    has_flat_pattern = True
    example_prompt = "Make a sheet metal bracket from 2 mm aluminium, 40 mm and 30 mm flanges, 50 mm wide, with two M4 holes in each flange."
    params = (
        Param("thickness", "Sheet thickness", "float", 2.0, 0.5, 6, "mm", "Sheet", "Thickness of the sheet",
              aliases=("thickness", "thick", "gauge")),
        Param("width", "Width", "float", 50.0, 10, 500, "mm", "Sheet", "Width along the bend line",
              aliases=("width", "wide")),
        Param("flange_a", "Base flange", "float", 40.0, 5, 500, "mm", "Flanges",
              "Outside length of the flange lying flat, to the outside corner", aliases=("base flange", "flange a", "base")),
        Param("flange_b", "Second flange", "float", 30.0, 5, 500, "mm", "Flanges",
              "Outside length of the second flange (the upright of an L, the middle of a U or Z), to the outside "
              "corner(s)", aliases=("upright flange", "second flange", "middle flange", "web", "flange b", "upright")),
        Param("bend_angle", "Bend angle", "float", 90.0, 10, 150, "°", "Bend",
              "Angle the upright is turned through (90° makes an L)", aliases=("bend angle",)),
        Param("bend_radius", "Inside bend radius", "float", 2.0, 0.2, 30, "mm", "Bend",
              "Inside radius of the bend", aliases=("bend radius", "inside radius", "radius")),
        Param("k_factor", "K-factor", "float", 0.44, 0.25, 0.5, "", "Bend",
              "Position of the neutral axis through the thickness (0.5 = the middle)", aliases=("k factor", "k-factor")),
        Param("holes_a", "Holes in base", "int", 2, 0, 6, "", "Holes", "Screw holes across the base flange"),
        Param("holes_b", "Holes in upright", "int", 2, 0, 6, "", "Holes", "Screw holes across the upright flange"),
        Param("hole_diameter", "Hole Ø", "float", 4.5, 1, 30, "mm", "Holes", "Diameter of every hole (4.5 clears M4)",
              aliases=("hole diameter", "hole", "holes")),
        Param("hole_edge", "Hole to flange end", "float", 10.0, 2, 250, "mm", "Holes",
              "Distance from each hole's centre to the free end of its flange"),
        Param("form", "Form", "enum", "l_bracket", group="Flanges",
              description="L bracket: one bend. U channel: two bends the same way. Z bracket: the second bend the "
                          "other way. Both bends use the same angle and radius.", options=("l_bracket", "u_channel", "z_bracket")),
        Param("flange_c", "End flange", "float", 30.0, 5, 500, "mm", "Flanges",
              "U and Z only: outside length of the third flange, to the outside corner", aliases=("end flange", "flange c")),
        Param("holes_c", "Holes in end flange", "int", 2, 0, 6, "", "Holes", "U and Z only: screw holes across the end flange"),
    )

    # ---- offline request parsing ------------------------------------------------
    def parse_text(self, ctx: ParseContext) -> str:
        num = r"(\d+(?:\.\d+)?)"
        # the phrases below are looked for in millimetres: "0.063 inch aluminium, 1.5 inch and 1 inch flanges" lost
        # its thickness and both flanges ("Not used: …") until inch lengths were turned into mm first
        ctx.text = inches_to_mm(ctx.text)
        # "16 gauge steel" was read as a sheet 16 mm thick and refused ("must be ≤ 6 mm"). A gauge number is a
        # different thickness in each metal, and no gauge table is on record here: it is said, not guessed.
        m = ctx.find(rf"(?<![\d.]){num}[\s-]*(?:gauge|ga\b\.?|awg\b|swg\b)")
        if m:
            t0 = float((ctx.current or {}).get("params", {}).get("thickness", self.param("thickness").default))
            why = f"Gauge numbers are not read ({m.group(1)} gauge is a different thickness in steel, stainless steel and aluminium)"
            # the request may give the thickness too ("16 gauge steel, 1.5 mm thick"): then that is what is used
            stated = re.search(rf"{num}\s*mm\s+(?:thick\b|(?:sheet|steel|stainless|alumini?um|brass|metal|plate)\b)|thick(?:ness)?\s*(?:of|=|:)?\s*{num}\s*mm",
                               ctx.text[:m.start()] + ctx.text[m.end():])
            ctx.assumptions.append(f"{why}: the thickness you gave is used." if stated else
                                   f"{why}: the sheet is {t0:g} mm thick until you give its thickness in mm or inches.")
            ctx.consume(m)
        m = ctx.find(rf"{num}\s*mm\s+(?:thick\s+)?(?:sheet|steel|stainless|alumini?um|brass|metal|plate)\b")
        if m:
            ctx.set("thickness", float(m.group(1)))
            ctx.consume(m, " " + m.group(0).split()[-1] + " ")  # keep the material word for the material matcher
        m = ctx.find(r"\bu[\s-]?channel\b")
        if m:
            ctx.set("form", "u_channel")
            ctx.consume(m)
        m = ctx.find(r"\bz[\s-]?(?:bracket|bend|shape|profile)\b")
        if m:
            ctx.set("form", "z_bracket")
            ctx.consume(m)
        # "20/40/20 flanges", "30/40/30": flange lengths in order (three of them mean two bends)
        m = ctx.find(rf"(?<![\d.]){num}\s*/\s*{num}(?:\s*/\s*{num})?\s*(?:mm)?(?:\s+flanges?)?")
        if m:
            ctx.set("flange_a", float(m.group(1)))
            ctx.set("flange_b", float(m.group(2)))
            if m.group(3):
                ctx.set("flange_c", float(m.group(3)))
                if "form" not in ctx.updates:
                    ctx.set("form", "u_channel", "Three flange lengths mean two bends: made a U-channel (say “Z bracket” "
                                                 "for opposite bends).")
            ctx.consume(m)
        m = ctx.find(rf"{num}\s*(?:mm)?\s*,\s*{num}\s*(?:mm)?\s*,?\s*and\s*{num}\s*mm\s+flanges?")
        if m:
            ctx.set("flange_a", float(m.group(1)))
            ctx.set("flange_b", float(m.group(2)))
            ctx.set("flange_c", float(m.group(3)))
            ctx.consume(m)
        # "flanges 50 and 50", "flanges of 40, 60 and 40 mm"
        m = ctx.find(rf"flanges?\s*(?:of\s+|are\s+)?{num}\s*(?:mm)?\s*(?:,|and|x|by)\s*{num}(?![\d.])"
                     rf"(?:\s*(?:mm)?\s*,?\s*(?:and\s+)?{num}(?![\d.])(?!\s*(?:mm)?\s*(?:wide|width|long|length|thick|tall|high|deg|°)))?"
                     rf"\s*(?:mm)?")
        if m and "flange_a" not in ctx.updates:
            ctx.set("flange_a", float(m.group(1)))
            ctx.set("flange_b", float(m.group(2)))
            if m.group(3):
                ctx.set("flange_c", float(m.group(3)))
                if "form" not in ctx.updates:
                    ctx.set("form", "u_channel", "Three flange lengths mean two bends: made a U-channel (say “Z bracket” "
                                                 "for opposite bends).")
            ctx.consume(m)
        m = ctx.find(rf"{num}\s*(?:mm)?\s*(?:and|x|by|,)\s*{num}\s*mm\s+flanges?")
        if m:
            ctx.set("flange_a", float(m.group(1)))
            ctx.set("flange_b", float(m.group(2)))
            ctx.consume(m)
        m = ctx.find(rf"{num}\s*mm\s+(?:inside\s+)?(?:bend\s+)?radius|(?:bend\s+)?radius\s+(?:of\s+|to\s+|=\s*|:\s*)?{num}\s*mm")
        if m:
            ctx.set("bend_radius", float(m.group(1) or m.group(2)))
            ctx.consume(m)
        m = ctx.find(rf"(?:bent|bend|folded|fold)\s+(?:it\s+|the\s+(?:upright|flange|sheet)\s+)?(?:at\s+|to\s+|by\s+)?{num}\s*(?:°|deg(?:rees?)?)"
                     rf"|{num}\s*(?:°|deg(?:rees?)?)\s+bend")
        if m:
            ctx.set("bend_angle", float(m.group(1) or m.group(2)))
            ctx.consume(m)
        m = ctx.find(r"\bgussets?\b")  # judge-pass log #67: said instead of "I couldn't identify a supported change"
        if m:
            ctx.assumptions.append("FORGE's sheet-metal part has no gussets; a thicker sheet or a shorter upright "
                                   "makes it stiffer.")
            ctx.consume(m)
        m = ctx.find(rf"k[\s-]?factor\s+(?:of\s+)?{num}")
        if m:
            ctx.set("k_factor", float(m.group(1)))
            ctx.consume(m)
        words = {"no": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
        m = ctx.find(r"(\d+|no|one|two|three|four|five|six)\s+(?:m\d+(?:\.\d+)?\s+)?(?:screw\s+|bolt\s+|mounting\s+)?holes?\s+(?:in|on|per)\s+(?:each|every|both)\s+flanges?")
        if m:
            n = int(m.group(1)) if m.group(1).isdigit() else words[m.group(1)]
            ctx.set("holes_a", n)
            ctx.set("holes_b", n)
            ctx.set("holes_c", n)
            ctx.consume(m)
        m = ctx.find(r"\b(?:no|without)\s+(?:screw\s+|bolt\s+|mounting\s+)?holes\b")
        if m:
            ctx.set("holes_a", 0)
            ctx.set("holes_b", 0)
            ctx.set("holes_c", 0)
            ctx.consume(m)
        if ctx.fastener and ctx.fastener in METRIC_CLEARANCE:
            ctx.set("hole_diameter", METRIC_CLEARANCE[ctx.fastener])
        # "u channel 2mm, …": a lone thin size with no other word is the sheet thickness
        if "thickness" not in ctx.updates:
            m = ctx.find(rf"(?<![\d.x]){num}\s*mm\b(?!\s*(?:x|wide|width|long|length|flange|radius|bend|hole|tall|high|deep|,?\s*\d))")
            if m and float(m.group(1)) <= 6:
                ctx.set("thickness", float(m.group(1)), f"Read {float(m.group(1)):g} mm as the sheet thickness.")
                ctx.consume(m)
        return ctx.text

    def fit_unstated(self, p, stated):
        """Flanges stated too short for the default holes: leave those flanges without holes."""
        names = {"base": "holes_a", "upright": "holes_b", "middle": "holes_b", "end": "holes_c"}
        out = []
        q = dict(p)
        for name, key in names.items():
            if key in stated or not q.get(key):
                continue
            if any(f"in the {name} flange" in e for e in self.validate(q)):
                q[key] = 0
                out.append((key, 0, f"The {name} flange is too short for the default holes, so it has none "
                                     "(ask for holes, or make the flange longer)."))
        return out

    def _m(self, p) -> dict[str, float]:
        m = bend_math(p["thickness"], p["bend_radius"], p["k_factor"], p["bend_angle"], p["flange_a"], p["flange_b"])
        if p.get("form", "l_bracket") != "l_bracket":  # the middle flange touches two bends; a third flange and a second bend
            m.update(flat_b=p["flange_b"] - 2 * m["OSSB"], flat_c=p["flange_c"] - m["OSSB"],
                     L=p["flange_a"] + p["flange_b"] + p["flange_c"] - 2 * m["BD"])
        return m

    @staticmethod
    def _two(p) -> bool:
        return p.get("form", "l_bracket") != "l_bracket"

    def _hole_ys(self, p, n: int) -> list[float]:
        W = p["width"]
        return [W * (i + 1) / (n + 1) - W / 2 for i in range(n)]

    def validate(self, p):
        if self._two(p):
            return self._validate_two(p)
        e = []
        m = self._m(p)
        d = p["hole_diameter"]
        for name, flat, n in (("base", m["flat_a"], p["holes_a"]), ("upright", m["flat_b"], p["holes_b"])):
            if flat < 1.0:
                e.append(f"The {name} flange is too short for this bend: only {flat:.1f} mm of it would stay flat. "
                         f"It needs more than {m['OSSB'] + 1:.1f} mm.")
            elif n:
                if p["hole_edge"] - d / 2 < 1.0:
                    e.append("Holes are closer than 1 mm to the end of their flange.")
                if p["hole_edge"] + d / 2 > flat - 0.5:
                    e.append(f"The holes in the {name} flange run into the bend: move them towards the flange end "
                             f"or lengthen the flange (flat part {flat:.1f} mm).")
                pitch = p["width"] / (n + 1)
                if pitch < d + 1.0 or pitch - d / 2 < 1.0:
                    e.append(f"{n} hole{'s' if n != 1 else ''} of Ø{d:g} {'don' if n != 1 else 'doesn'}'t fit across a {p['width']:g} mm width.")
        return e

    def _validate_two(self, p) -> list[str]:
        e = []
        m = self._m(p)
        d = p["hole_diameter"]
        if p["form"] == "u_channel" and p["bend_angle"] > 90 + 1e-9:
            e.append(f"A U-channel needs bends of at most 90° (got {p['bend_angle']:g}°): beyond that its two outer "
                     "flanges turn towards each other. Use 90° or less, or a Z.")
        need = {"base": m["OSSB"], "middle": 2 * m["OSSB"], "end": m["OSSB"]}
        for name, flat, n, edge in (("base", m["flat_a"], p["holes_a"], True), ("middle", m["flat_b"], p["holes_b"], False),
                                    ("end", m["flat_c"], p["holes_c"], True)):
            if flat < 1.0:
                e.append(f"The {name} flange is too short for {'its two bends' if name == 'middle' else 'this bend'}: only "
                         f"{flat:.1f} mm of it would stay flat. It needs more than {need[name] + 1:.1f} mm.")
                continue
            if not n:
                continue
            if edge:
                if p["hole_edge"] - d / 2 < 1.0:
                    e.append("Holes are closer than 1 mm to the end of their flange.")
                if p["hole_edge"] + d / 2 > flat - 0.5:
                    e.append(f"The holes in the {name} flange run into the bend: move them towards the flange end "
                             f"or lengthen the flange (flat part {flat:.1f} mm).")
            elif d + 1.0 > flat:  # middle-flange holes are centred between the bends
                e.append(f"Holes of Ø{d:g} need at least {d + 1:.1f} mm of flat middle flange between the bends; it has "
                         f"{flat:.1f} mm. Lengthen the middle flange or use smaller holes.")
            pitch = p["width"] / (n + 1)
            if pitch < d + 1.0 or pitch - d / 2 < 1.0:
                e.append(f"{n} hole{'s' if n != 1 else ''} of Ø{d:g} {'don' if n != 1 else 'doesn'}'t fit across a {p['width']:g} mm width.")
        return e

    def _build_two(self, p: dict[str, Any]) -> list[Component]:
        """U or Z: the sheet's reference surface (the base's underside) is walked as lines and
        arcs; the other surface is its offset by T to the left of the direction of travel. A left
        turn bends around a centre R + T away on the left (the reference surface is the outside of
        the bend); a right turn around a centre R away on the right (it is the inside)."""
        m = self._m(p)
        T, R, W, th = p["thickness"], p["bend_radius"], p["width"], m["theta"]
        turns = (1, 1 if p["form"] == "u_channel" else -1)

        def rot(pt, c, a):
            x, y = pt[0] - c[0], pt[1] - c[1]
            return (c[0] + x * math.cos(a) - y * math.sin(a), c[1] + x * math.sin(a) + y * math.cos(a))

        pos, head = (0.0, 0.0), 0.0
        bottom, top, flanges = [], [], []  # segments: ("line", a, b) or ("arc", a, mid, b)

        def straight(length):
            nonlocal pos
            d, nl = (math.cos(head), math.sin(head)), (-math.sin(head), math.cos(head))
            end = (pos[0] + length * d[0], pos[1] + length * d[1])
            bottom.append(("line", pos, end))
            top.append(("line", (pos[0] + T * nl[0], pos[1] + T * nl[1]), (end[0] + T * nl[0], end[1] + T * nl[1])))
            flanges.append((pos, d, nl, length))
            pos = end

        def bend(s):
            nonlocal pos, head
            nl = (-math.sin(head), math.cos(head))
            rb = R + T if s > 0 else R
            c = (pos[0] + s * rb * nl[0], pos[1] + s * rb * nl[1])
            tpos = (pos[0] + T * nl[0], pos[1] + T * nl[1])
            bottom.append(("arc", pos, rot(pos, c, s * th / 2), rot(pos, c, s * th)))
            top.append(("arc", tpos, rot(tpos, c, s * th / 2), rot(tpos, c, s * th)))
            pos, head = rot(pos, c, s * th), head + s * th

        straight(m["flat_a"])
        bend(turns[0])
        straight(m["flat_b"])
        bend(turns[1])
        straight(m["flat_c"])
        wp = cq.Workplane("XZ").moveTo(0, 0)
        for seg in bottom:
            wp = wp.lineTo(*seg[2]) if seg[0] == "line" else wp.threePointArc(seg[2], seg[3])
        wp = wp.lineTo(*top[-1][-1])
        for seg in reversed(top):
            wp = wp.lineTo(*seg[1]) if seg[0] == "line" else wp.threePointArc(seg[2], seg[1])
        h = History()
        body = h("Sheet", wp.close().extrude(W / 2, both=True))
        d0 = p["hole_diameter"]
        for (start, d, nl, length), n, name, at in zip(
                flanges, (p["holes_a"], p["holes_b"], p["holes_c"]), ("Base holes", "Middle holes", "End holes"),
                (p["hole_edge"], m["flat_b"] / 2, m["flat_c"] - p["hole_edge"])):
            if not n:
                continue
            for y in self._hole_ys(p, n):
                base = (start[0] + at * d[0] - nl[0], start[1] + at * d[1] - nl[1])
                cyl = cq.Solid.makeCylinder(d0 / 2, T + 2, cq.Vector(base[0], y, base[1]), cq.Vector(nl[0], 0, nl[1]))
                body = h(name, body.cut(cq.Workplane("XY").add(cyl)))
        return [Component("Bracket", body.val().clean(), history=h.steps)]

    def build(self, p: dict[str, Any]) -> list[Component]:
        if self._two(p):
            return self._build_two(p)
        m = self._m(p)
        T, R, W, th = p["thickness"], p["bend_radius"], p["width"], m["theta"]
        a, b = m["flat_a"], m["flat_b"]
        cx, cz = a, R + T                      # centre of the bend, in the x–z section
        s, c = math.sin(th), math.cos(th)
        sh, ch = math.sin(th / 2), math.cos(th / 2)
        d = (c, s)                             # direction of the upright
        n = (-s, c)                            # its inward normal (towards the bend centre side)
        p2 = (cx + (R + T) * s, cz - (R + T) * c)
        p3 = (p2[0] + b * d[0], p2[1] + b * d[1])
        p4 = (p3[0] + T * n[0], p3[1] + T * n[1])
        p5 = (cx + R * s, cz - R * c)
        h = History()
        prof = (cq.Workplane("XZ").moveTo(0, 0).lineTo(a, 0)
                .threePointArc((cx + (R + T) * sh, cz - (R + T) * ch), p2)
                .lineTo(*p3).lineTo(*p4).lineTo(*p5)
                .threePointArc((cx + R * sh, cz - R * ch), (a, T))
                .lineTo(0, T).close())
        body = h("Sheet", prof.extrude(W / 2, both=True))
        d0 = p["hole_diameter"]
        if p["holes_a"]:
            pts = [(p["hole_edge"], y) for y in self._hole_ys(p, p["holes_a"])]
            body = h("Base holes", body.cut(cq.Workplane("XY").workplane(offset=-1).pushPoints(pts).circle(d0 / 2).extrude(T + 2)))
        if p["holes_b"]:
            # hole axes along the upright's normal, at hole_edge from its free end
            dist = b - p["hole_edge"]
            for y in self._hole_ys(p, p["holes_b"]):
                base = (p2[0] + dist * d[0] - n[0], p2[1] + dist * d[1] - n[1])
                cyl = cq.Solid.makeCylinder(d0 / 2, T + 2, cq.Vector(base[0], y, base[1]), cq.Vector(n[0], 0, n[1]))
                body = h("Upright holes", body.cut(cq.Workplane("XY").add(cyl)))
        return [Component("Bracket", body.val().clean(), history=h.steps)]

    # ---- flat pattern -----------------------------------------------------------
    def flat_pattern(self, p) -> dict:
        """The blank before bending, in the x–y plane: x along the flanges (the base flange's
        free end at x = 0), y across the width. Returns the DXF entities plus the numbers a
        shop asks for."""
        m = self._m(p)
        L, W = m["L"], p["width"]
        ents = [{"type": "line", "a": a, "b": b, "layer": "CUT"}
                for a, b in (((0, -W / 2), (L, -W / 2)), ((L, -W / 2), (L, W / 2)), ((L, W / 2), (0, W / 2)), ((0, W / 2), (0, -W / 2)))]
        r = p["hole_diameter"] / 2
        holes = [(p["hole_edge"], y) for y in self._hole_ys(p, p["holes_a"])]
        bend_x = m["flat_a"] + m["BA"] / 2
        bend_xs = [bend_x]
        if self._two(p):
            holes += [(m["flat_a"] + m["BA"] + m["flat_b"] / 2, y) for y in self._hole_ys(p, p["holes_b"])]
            holes += [(L - p["hole_edge"], y) for y in self._hole_ys(p, p["holes_c"])]
            bend_xs.append(m["flat_a"] + 1.5 * m["BA"] + m["flat_b"])
        else:
            holes += [(L - p["hole_edge"], y) for y in self._hole_ys(p, p["holes_b"])]
        ents += [{"type": "circle", "c": c, "r": r, "layer": "CUT"} for c in holes]
        ents += [{"type": "line", "a": (x, -W / 2), "b": (x, W / 2), "layer": "BEND"} for x in bend_xs]
        two = self._two(p)
        return {"entities": ents, "length": L, "width": W, "bend_x": bend_x, "bend_xs": bend_xs, "holes": holes,
                "bend_zone": [m["flat_a"], m["flat_a"] + m["BA"]],
                "bend_allowance": m["BA"], "bend_deduction": m["BD"], "outside_setback": m["OSSB"],
                "angle_deg": p["bend_angle"], "inside_radius": p["bend_radius"], "k_factor": p["k_factor"],
                "thickness": p["thickness"], "hole_diameter": p["hole_diameter"],
                "cut_length": 2 * (L + W) + len(holes) * 2 * math.pi * r,
                "note": (f"Two bends of {p['bend_angle']:g}°, " + ("both up" if p["form"] == "u_channel" else "up, then down")
                         if two else f"Bend {p['bend_angle']:g}° up") + f", inside radius {p['bend_radius']:g} mm, K = {p['k_factor']:g}"}

    def feature_tree(self, p):
        m = self._m(p)
        if self._two(p):
            kind = "U-channel" if p["form"] == "u_channel" else "Z"
            return [
                FeatureNode("Sheet", "bend", f"{kind}: {p['thickness']:g} mm sheet, {p['flange_a']:g} + {p['flange_b']:g} + "
                            f"{p['flange_c']:g} mm flanges, two {p['bend_angle']:g}° bends at R{p['bend_radius']:g}",
                            ["thickness", "width", "flange_a", "flange_b", "flange_c", "bend_angle", "bend_radius", "form"]),
                FeatureNode("Base holes", "pattern", f"{p['holes_a']} × Ø{p['hole_diameter']:g}", ["holes_a", "hole_diameter", "hole_edge"],
                            p["holes_a"] > 0),
                FeatureNode("Middle holes", "pattern", f"{p['holes_b']} × Ø{p['hole_diameter']:g}, centred between the bends",
                            ["holes_b", "hole_diameter"], p["holes_b"] > 0),
                FeatureNode("End holes", "pattern", f"{p['holes_c']} × Ø{p['hole_diameter']:g}", ["holes_c", "hole_diameter", "hole_edge"],
                            p["holes_c"] > 0),
                FeatureNode("Flat pattern", "constraint", f"blank {m['L']:.2f} × {p['width']:g} mm, 2 × bend deduction {m['BD']:.2f} mm",
                            ["k_factor", "bend_radius", "thickness", "bend_angle"]),
            ]
        return [
            FeatureNode("Sheet", "bend", f"{p['thickness']:g} mm sheet, {p['flange_a']:g} + {p['flange_b']:g} mm flanges, "
                        f"{p['bend_angle']:g}° at R{p['bend_radius']:g}",
                        ["thickness", "width", "flange_a", "flange_b", "bend_angle", "bend_radius"]),
            FeatureNode("Base holes", "pattern", f"{p['holes_a']} × Ø{p['hole_diameter']:g}", ["holes_a", "hole_diameter", "hole_edge"],
                        p["holes_a"] > 0),
            FeatureNode("Upright holes", "pattern", f"{p['holes_b']} × Ø{p['hole_diameter']:g}", ["holes_b", "hole_diameter", "hole_edge"],
                        p["holes_b"] > 0),
            FeatureNode("Flat pattern", "constraint", f"blank {m['L']:.2f} × {p['width']:g} mm, bend deduction {m['BD']:.2f} mm",
                        ["k_factor", "bend_radius", "thickness", "bend_angle"]),
        ]

    def checks(self, p):
        return self.checks_for(p, self.default_material)

    def checks_for(self, p, material: str) -> list[Check]:
        m = self._m(p)
        need = MIN_BEND_T.get(material, 1.0)
        T, R, d = p["thickness"], p["bend_radius"], p["hole_diameter"]
        two = self._two(p)
        out = [
            Check("flat_length", "Flat length", "info",
                  (f"2 bends: L = {p['flange_a']:g} + {p['flange_b']:g} + {p['flange_c']:g} − 2 × {m['BD']:.3f} = {m['L']:.3f} mm "
                   if two else f"L = {p['flange_a']:g} + {p['flange_b']:g} − {m['BD']:.3f} = {m['L']:.3f} mm ")
                  + f"(bend allowance {m['BA']:.3f} mm per bend, outside setback {m['OSSB']:.3f} mm). "
                  f"This rests on K = {p['k_factor']:g}: 0.05 more or less changes it by {(2 if two else 1) * m['theta'] * T * 0.05:.2f} mm. "
                  "Ask the shop for its K-factor, or bend a test strip.",
                  ("L = A + B + C − 2·BD" if two else "L = A + B − BD") + ";  BD = 2(R+T)·tan(θ/2) − θ(R + K·T)", "estimate"),
            Check("bend_radius", "Inside bend radius", "pass" if R >= need * T - 1e-9 else "warn",
                  f"R = {R:g} mm = {R / T:.2f} × thickness. A radius of at least the thickness is the usual minimum for "
                  "mild steel and soft aluminium; hard tempers such as 6061-T6 crack unless R is 2 to 3 × T."
                  + (f" This part is {get_material(material)['name']}, so {need:g} × T is asked." if need != 1 else ""),
                  f"R ≥ {need:g}·T" if need != 1 else "R ≥ T", "rule"),
        ]
        flanges = ((("base", m["flat_a"], p["holes_a"]), ("middle", m["flat_b"], p["holes_b"]), ("end", m["flat_c"], p["holes_c"]))
                   if two else (("base", m["flat_a"], p["holes_a"]), ("upright", m["flat_b"], p["holes_b"])))
        for name, flat, n in flanges:
            out.append(Check(f"flange_{name}", f"{name.capitalize()} flange length", "pass" if flat >= 4 * T else "warn",
                             f"{flat:.1f} mm stays flat = {flat / T:.1f} × thickness; press-brake tooling usually needs "
                             "at least 4 × thickness to grip.", "flat part ≥ 4·T", "rule"))
            if n:
                # hole edge to the start of the (nearest) bend; middle-flange holes are centred
                gap = flat / 2 - d / 2 if name == "middle" else flat - p["hole_edge"] - d / 2
                out.append(Check(f"hole_bend_{name}", f"{name.capitalize()} holes to the bend",
                                 "pass" if gap >= 2.5 * T else "warn",
                                 f"{gap:.1f} mm from the hole edge to where the bend starts; holes closer than about "
                                 f"2.5 × thickness ({2.5 * T:g} mm) get pulled oval by the bend.",
                                 "gap ≥ 2.5·T", "rule"))
        return out

    def derived(self, p):
        m = self._m(p)
        out = {"Flat blank": f"{m['L']:.2f} × {p['width']:g} mm", "Bend allowance": f"{m['BA']:.3f} mm",
               "Bend deduction": f"{m['BD']:.3f} mm", "Outside setback": f"{m['OSSB']:.3f} mm",
               "Bend line at": f"{m['flat_a'] + m['BA'] / 2:.2f} mm from the base flange's end"}
        if self._two(p):
            out["Bend lines at"] = ", ".join(f"{x:.2f}" for x in self.flat_pattern(p)["bend_xs"]) + " mm from the base flange's end"
            del out["Bend line at"]
        return out
