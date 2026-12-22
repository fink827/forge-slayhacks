"""Standoffs and spacers: hex or round, with a clearance hole, pilot holes or real threads.

This is also the reference example of a template that parses its own phrases
(`parse_text`): "M3 standoff 10 mm", "hex spacer 6 mm long for M4", "male-female M3 standoff".
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import cadquery as cq

from ..parsing import METRIC_CLEARANCE, METRIC_TAP
from ..threads import MAX_TURNS, SIMPLIFIED_NOTE, max_thread_mm, chamfered_rod, iso, mesh_splits, simplified_rod, tap_cutter, thread_dims, turns_error
from .base import Check, Component, FeatureNode, History, Param, Template

if TYPE_CHECKING:
    from ..parsing import ParseContext

SIZES = ("m2", "m2.5", "m3", "m4", "m5", "m6", "m8")
# common across-flats size of hex standoffs for each thread (the hex key or spanner they take)
HEX_AF = {"m2": 4.0, "m2.5": 5.0, "m3": 5.5, "m4": 7.0, "m5": 8.0, "m6": 10.0, "m8": 13.0}


class StandoffTemplate(Template):
    id = "standoff"
    name = "Standoff / Spacer"
    category = "Hardware"
    description = (
        "A hex or round standoff: a plain spacer with a clearance hole, a female-female standoff "
        "with a hole in each end, or a male-female one with a threaded stud. Holes can be pilot "
        "holes (for self-tapping screws, a tap or heat-set inserts) or real helical threads."
    )
    keywords = ("standoff", "stand-off", "stand off", "spacer", "hex spacer", "pcb standoff", "pillar", "distance piece")
    primary_length = "length"
    default_material = "petg"
    example_prompt = "Make an M3 hex standoff 10 mm long."
    params = (
        Param("kind", "Kind", "enum", "female_female", group="Type",
              description="Spacer (clearance hole right through), female-female, or male-female (stud on one end)",
              options=("spacer", "female_female", "male_female")),
        Param("shape", "Body", "enum", "hex", group="Body", description="Hex or round body", options=("hex", "round")),
        Param("size", "Screw size", "enum", "m3", group="Thread", description="Metric screw the standoff takes", options=SIZES),
        Param("length", "Length", "float", 10.0, 2, 200, "mm", "Body", "Body length (the stud is extra)",
              aliases=("length", "long", "tall", "height")),
        Param("across", "Across flats / Ø", "float", 5.5, 3, 60, "mm", "Body",
              "Hex: width across flats; round: outer diameter", aliases=("across flats", "outer diameter", "diameter")),
        Param("thread_depth", "Hole depth", "float", 4.0, 1, 100, "mm", "Thread",
              "Depth of each blind hole (female ends); capped so the holes don't meet"),
        Param("stud_length", "Stud length", "float", 6.0, 2, 60, "mm", "Thread", "Length of the male stud (male-female only)"),
        Param("threads", "Threads", "enum", "pilot", group="Thread",
              description="Pilot: tap-drill holes and a plain stud. Helical: real printable threads (M5 and up print well)",
              options=("pilot", "helical")),
        Param("clearance", "Print clearance", "float", 0.15, 0, 0.6, "mm", "Thread",
              "Radial clearance on helical threads"),
    )

    # ---- offline request parsing -------------------------------------------------
    def parse_text(self, ctx: ParseContext) -> str:
        if ctx.fastener and ctx.fastener in SIZES:
            ctx.set("size", ctx.fastener)
            if ctx.action == "create":
                ctx.set("across", HEX_AF[ctx.fastener])
            elif ctx.current and float(ctx.current["params"].get("across", 0)) < HEX_AF[ctx.fastener]:
                ctx.set("across", HEX_AF[ctx.fastener],
                        f"Body made {HEX_AF[ctx.fastener]:g} mm across to fit {ctx.fastener.upper()} (its standard hex).")
        m = ctx.find(r"\bmale[\s-]*(?:to[\s-]*)?female\b|\bm[\s/-]*f\b")
        if m:
            ctx.set("kind", "male_female")
            ctx.consume(m)
        m = ctx.find(r"\bfemale[\s-]*(?:to[\s-]*)?female\b|\bf[\s/-]*f\b")
        if m:
            ctx.set("kind", "female_female")
            ctx.consume(m)
        m = ctx.find(r"\bspacers?\b")
        if m and not ctx.find(r"\bstand[\s-]?offs?\b") and "kind" not in ctx.updates:
            ctx.set("kind", "spacer")
        m = ctx.find(r"\bround\b|\bcylindrical\b")
        if m:
            ctx.set("shape", "round")
            ctx.consume(m)
        m = ctx.find(r"\bhex(?:agonal)?\b")
        if m:
            ctx.set("shape", "hex")
            ctx.consume(m)
        m = ctx.find(r"\b(?:real|helical|printed|printable)\s+threads?\b|\bthreaded\b")
        if m:
            ctx.set("threads", "helical")
            ctx.consume(m)
        num = r"(\d+(?:\.\d+)?)"
        # "8 mm diameter", "7 mm across flats"
        m = ctx.find(rf"{num}\s*mm\s+(?:in\s+)?(?:outer\s+|outside\s+)?(dia(?:meter)?|across(?:\s+flats)?|a/?f)\b")
        if m:
            ctx.set("across", float(m.group(1)))
            if m.group(2).startswith("dia") and "shape" not in ctx.updates:
                ctx.set("shape", "round")
            ctx.consume(m)
        # "a 3 mm hole": the metric screw of that diameter, as a clearance hole right through
        m = ctx.find(rf"{num}\s*mm\s+(?:through[\s-]?)?hole")
        if m:
            size = f"m{float(m.group(1)):g}"
            if size in SIZES:
                ctx.set("size", size)
                if "kind" not in ctx.updates:
                    ctx.set("kind", "spacer", f"A {m.group(1)} mm hole: made as a clearance hole for {size.upper()} "
                                              f"(Ø{METRIC_CLEARANCE[size]:g}), right through.")
                ctx.consume(m)
        # "m3 standoff 10 mm", "standoff 10 mm long", "10 mm standoff", "20 mm tall", "m3 x 10"
        m = (ctx.find(rf"{num}\s*mm\s+(?:long|tall|high)\b")
             or ctx.find(rf"\bm\d+(?:\.\d+)?\s*x\s*{num}(?:\s*mm)?\b")
             or ctx.find(rf"(?:stand[\s-]?offs?|spacers?|pillars?)\s+{num}\s*mm\b(?!\s*(?:dia|across|wide|hole))")
             or ctx.find(rf"{num}\s*mm\s+(?:hex\s+|round\s+)?(?:stand[\s-]?offs?|spacers?|pillars?)"))
        if m:
            ctx.set("length", float(m.group(1)))
            ctx.consume(m, " standoff ")
        return ctx.text

    # ---- geometry ---------------------------------------------------------------
    def _d(self, p) -> dict[str, float]:
        t = iso(p["size"])
        blind = min(p["thread_depth"], (p["length"] - 1.0) / (2 if p["kind"] == "female_female" else 1))
        return {"d": t["d"], "P": t["P"], "tap": METRIC_TAP[p["size"]], "clear": METRIC_CLEARANCE[p["size"]],
                "depth": blind, "hole": METRIC_CLEARANCE[p["size"]] if p["kind"] == "spacer" else
                (t["d"] + 2 * p["clearance"] if p["threads"] == "helical" else METRIC_TAP[p["size"]])}

    def section_area(self, p) -> float:
        a = p["across"]
        return math.sqrt(3) / 2 * a * a if p["shape"] == "hex" else math.pi / 4 * a * a

    def fit_unstated(self, p, stated):
        """"a spacer with a 5 mm hole": the default 5.5 mm body has no wall left around it."""
        hole = METRIC_CLEARANCE[p["size"]]
        if p["kind"] != "spacer" or "across" in stated or p["across"] >= hole + 1.6:
            return []
        across = math.ceil(hole + 4)
        return [("across", float(across), f"Body made {across} mm across: {(across - hole) / 2:g} mm of wall around the Ø{hole:g} hole.")]

    def validate(self, p):
        e = []
        d = self._d(p)
        wall = (p["across"] - d["hole"]) / 2
        if wall < 0.8:
            e.append((f"The wall around the Ø{d['hole']:g} hole would be {wall:.2f} mm" if wall >= 0 else
                      f"The Ø{d['hole']:g} hole is wider than the {p['across']:g} mm body") + "; make the body at least "
                     f"{d['hole'] + 1.6:.1f} mm across.")
        if p["kind"] != "spacer" and d["depth"] < 1.5:
            e.append("The standoff is too short for its holes: lengthen it or use a spacer.")
        if p["kind"] == "male_female" and p["across"] < d["d"] + 1.0:
            e.append("The body must be wider than the stud.")
        if p["threads"] == "helical" and p["kind"] != "spacer" and d["depth"] < 3 * d["P"]:
            e.append(f"A helical thread needs at least three pitches ({3 * d['P']:g} mm) of depth.")
        if p["threads"] == "helical" and p["kind"] != "spacer":
            # the tap tool runs one pitch past each hole; holes and stud share the part's budget
            P, holes = d["P"], (2 if p["kind"] == "female_female" else 1)
            turns = holes * (d["depth"] + P) / P + (p["stud_length"] / P if p["kind"] == "male_female" else 0)
            if why := turns_error(0, P, turns):
                half = MAX_TURNS / (holes + (1 if p["kind"] == "male_female" else 0))
                e.append(f"The real threads are too long: {why}. Use pilot holes, or a thread depth of at most "
                         f"{max_thread_mm(P, half - 1):g} mm" + (f" and a stud of at most {max_thread_mm(P, half):g} mm"
                                                                  if p["kind"] == "male_female" else "") + ".")
        return e

    def build(self, p: dict[str, Any]) -> list[Component]:
        d = self._d(p)
        L, a = p["length"], p["across"]
        helical = p["threads"] == "helical" and p["kind"] != "spacer"
        h = History()
        wp = cq.Workplane("XY")
        body = h("Body", (wp.polygon(6, a / math.cos(math.pi / 6)) if p["shape"] == "hex" else wp.circle(a / 2)).extrude(L))
        display = body
        extra: dict[str, Any] = {}
        if p["kind"] == "spacer":
            body = h("Hole", body.cut(cq.Workplane("XY").workplane(offset=-1).circle(d["clear"] / 2).extrude(L + 2)))
            return [Component("Standoff", body.val().clean(), history=h.steps)]
        ends = [L] if p["kind"] == "male_female" else [L, 0.0]  # the stud replaces the bottom hole
        for z_open in ends:
            z0, z1 = (z_open - d["depth"], z_open) if z_open > 0 else (0.0, d["depth"])
            plain = cq.Workplane("XY").workplane(offset=z0 - (1 if z_open == 0 else 0)).circle((d["d"] / 2 + p["clearance"]) if helical else d["tap"] / 2).extrude(d["depth"] + 1)
            if helical:
                if z_open > 0:
                    tool = tap_cutter(d["d"], d["P"], z0, z1, p["clearance"], countersink=False)
                else:  # a tap entering from below: the same tool, turned over
                    tool = tap_cutter(d["d"], d["P"], -d["depth"], 0.0, p["clearance"], countersink=False).mirror("XY")
                body = h("Holes", cq.Workplane("XY").add(body.val().cut(tool)))
                display = display.cut(plain)
            else:
                body = h("Holes", body.cut(plain))
        if p["kind"] == "male_female":
            sl = p["stud_length"]
            if helical:
                stud = chamfered_rod(d["d"], d["P"], sl, -sl, p["clearance"], True, False)
                display = display.union(cq.Workplane("XY").add(simplified_rod(d["d"], d["P"], sl, -sl, p["clearance"], True, False)))
                body = h("Stud", cq.Workplane("XY").add(body.val().fuse(stud)))
            else:
                body = h("Stud", body.union(cq.Workplane("XY").workplane(offset=-sl).circle(d["d"] / 2).extrude(sl)))
        if helical:
            longest = max((d["depth"] + d["P"]) / d["P"], p["stud_length"] / d["P"] if p["kind"] == "male_female" else 0)
            extra = dict(drawing_note=SIMPLIFIED_NOTE, mesh_scale=3.0, wall_exclude=("Holes", "Stud"),
                         display_shape=display.val().clean(), mesh_splits=mesh_splits(longest))
        return [Component("Standoff", body.val().clean(), history=h.steps, **extra)]

    def feature_tree(self, p):
        d = self._d(p)
        what = "real thread" if p["threads"] == "helical" else f"Ø{d['tap']:g} pilot (tap drill)"
        return [
            FeatureNode("Body", "extrude", (f"hex {p['across']:g} mm A/F" if p["shape"] == "hex" else f"Ø{p['across']:g}")
                        + f" × {p['length']:g} mm", ["shape", "across", "length"]),
            FeatureNode("Hole", "cut", f"Ø{d['clear']:g} clearance for {p['size'].upper()}", ["size"], p["kind"] == "spacer"),
            FeatureNode("Holes", "cut", f"{p['size'].upper()} {what}, {d['depth']:g} mm deep, "
                        + ("both ends" if p["kind"] == "female_female" else "top end"),
                        ["size", "thread_depth", "threads", "clearance"], p["kind"] != "spacer"),
            FeatureNode("Stud", "extrude", f"{p['size'].upper()} × {p['stud_length']:g} mm"
                        + (" real thread" if p["threads"] == "helical" else " plain, to be threaded with a die"),
                        ["stud_length", "size", "threads"], p["kind"] == "male_female"),
        ]

    def checks(self, p):
        d = self._d(p)
        wall = (p["across"] - d["hole"]) / 2
        out = [Check("wall", "Wall around the hole", "pass" if wall >= 1.2 else "warn", f"{wall:.2f} mm", "(across − hole Ø) / 2", "geometric"),
               Check("slender", "Slenderness", "pass" if p["length"] / p["across"] <= 8 else "warn",
                     f"length / width = {p['length'] / p['across']:.1f}; above about 8 a printed standoff buckles or snaps sideways easily.",
                     "L / across", "rule")]
        if p["kind"] != "spacer":
            td = thread_dims(d["d"], d["P"])
            if p["threads"] == "helical":
                out.append(Check("pitch", "Printability of the thread", "pass" if d["P"] >= 1.0 else "warn" if d["P"] >= 0.7 else "fail",
                                 f"{d['P']:g} mm pitch, {td['depth']:.2f} mm tooth depth: FDM threads finer than about 1 mm pitch "
                                 "print poorly with a 0.4 mm nozzle. Use pilot holes with a tap or heat-set inserts for these.",
                                 "P, h = 5H/8", "rule"))
            else:
                out.append(Check("pilot", "Pilot holes", "info",
                                 f"Ø{d['tap']:g} is the tap-drill size for {p['size'].upper()}×{d['P']:g}: cut the thread with a tap, "
                                 "drive a self-tapping screw, or open the hole up for a heat-set insert.", "tap drill ≈ d − P", "rule"))
            out.append(Check("engagement", "Thread engagement", "pass" if d["depth"] >= 1.5 * d["d"] else "warn",
                             f"{d['depth']:g} mm = {d['depth'] / d['d']:.2f} × d; plastic threads want 1.5 × d or more.",
                             "depth / d", "rule"))
        return out

    def derived(self, p):
        d = self._d(p)
        return {"Hole": f"Ø{d['hole']:g} mm", "Section area": f"{self.section_area(p):.2f} mm²",
                **({"Hole depth": f"{d['depth']:g} mm"} if p["kind"] != "spacer" else {})}
