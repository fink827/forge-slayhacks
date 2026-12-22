"""Cantilever snap-fit hook, sized by the classic beam formulas.

A straight beam of constant rectangular section (thickness h, width b, length L to the hook)
is bent sideways by the hook's undercut y while the parts are pushed together. From
Euler–Bernoulli beam theory (the form used in snap-fit design guides, e.g. Bayer's "Snap-Fit
Joints for Plastics"):

    strain at the root     ε = 3·h·y / (2·L²)
    deflection force       P = E·b·h³·y / (4·L³)        (= b·h²·E·ε / (6·L))
    mating force           W = P·(μ + tan α) / (1 − μ·tan α)

with α the lead-in angle and μ the friction coefficient. The same expression with the return
angle β gives the pull-apart force; when μ·tan β ≥ 1 the hook cannot be pulled apart at all.

The allowable strain is taken as the material's strength divided by its modulus, the strain
where the material table's linear model ends. Snap-fit guides allow more for a joint that is
assembled once (plastics yield before they break), so this is the cautious end.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import cadquery as cq

from ..materials import get_material
from .base import Check, Component, FeatureNode, History, Param, Template

if TYPE_CHECKING:
    from ..parsing import ParseContext


def snap_math(h: float, b: float, L: float, y: float, E: float, mu: float, lead_deg: float, return_deg: float) -> dict:
    eps = 1.5 * h * y / L ** 2
    P = E * b * h ** 3 * y / (4 * L ** 3)

    def push(angle_deg: float) -> float:
        t = math.tan(math.radians(angle_deg))
        return math.inf if mu * t >= 1 - 1e-9 else P * (mu + t) / (1 - mu * t)

    return {"strain": eps, "deflection_force_n": P, "mating_force_n": push(lead_deg),
            "separation_force_n": push(return_deg) if return_deg < 90 else math.inf}


class SnapFitTemplate(Template):
    id = "snap_fit"
    name = "Snap-Fit Clip"
    category = "Fastening"
    description = (
        "A cantilever snap hook on a base block. FORGE reports the strain the hook sees while it "
        "is pushed home, and the push-in and pull-out forces, from beam theory — so you can see "
        "whether it will survive assembly in the chosen plastic before printing it."
    )
    keywords = ("snap fit", "snap-fit", "snapfit", "snap hook", "snap clip", "cantilever clip", "snap latch",
                "clip hook", "snap joint", "clip", "latch", "snap")
    default_material = "petg"
    example_prompt = "Make a snap-fit clip 20 mm long, 2 mm thick and 8 mm wide with a 1.5 mm hook in PETG."
    params = (
        Param("length", "Beam length", "float", 20.0, 3, 200, "mm", "Beam", "From the root to the hook's catch face",
              aliases=("beam length", "length", "long")),
        Param("thickness", "Beam thickness", "float", 2.0, 0.6, 20, "mm", "Beam", "Thickness in the bending direction",
              aliases=("beam thickness", "thickness", "thick")),
        Param("width", "Beam width", "float", 8.0, 1, 100, "mm", "Beam", "Width of the beam", aliases=("beam width", "width", "wide")),
        Param("undercut", "Hook undercut", "float", 1.5, 0.2, 20, "mm", "Hook",
              "How far the hook sticks out: the beam bends this far during assembly",
              aliases=("undercut", "hook", "overhang", "catch")),
        Param("lead_angle", "Lead-in angle", "float", 30.0, 10, 60, "°", "Hook",
              "Angle of the ramp that pushes the hook aside (shallower = easier to push in)", aliases=("lead angle", "lead-in")),
        Param("return_angle", "Return angle", "float", 90.0, 20, 90, "°", "Hook",
              "Angle of the catch face: 90° locks for good, about 45° lets it pull apart", aliases=("return angle",)),
        Param("friction", "Friction coefficient", "float", 0.3, 0.05, 1.0, "", "Hook",
              "Between the hook and the part it snaps over (0.2 to 0.4 for most plastics on plastic)"),
        Param("root_fillet", "Root fillet", "float", 1.0, 0, 10, "mm", "Beam",
              "Fillet where the beam meets the base (a sharp root concentrates stress)", aliases=("root fillet", "fillet")),
        Param("base_length", "Base length", "float", 16.0, 3, 300, "mm", "Base", "Base block size along the hook direction"),
        Param("base_height", "Base height", "float", 4.0, 1, 100, "mm", "Base", "Thickness of the base block"),
    )

    def parse_text(self, ctx: ParseContext) -> str:
        """Angles: "a 45 degree lead-in", "lead angle of 20°", "a 60° return angle"."""
        num = r"(\d+(?:\.\d+)?)"
        deg = r"\s*(?:°|deg(?:rees?)?)"
        for name, word in (("lead_angle", r"(?:lead[\s-]?in|lead\s+angle|ramp)"), ("return_angle", r"(?:return|catch|retention)(?:\s+(?:angle|face))?")):
            m = ctx.find(rf"{num}{deg}\s+{word}|{word}\s+(?:angle\s+)?(?:of\s+)?{num}{deg}")
            if m:
                ctx.set(name, float(m.group(1) or m.group(2)))
                ctx.consume(m)
        return ctx.text

    def validate(self, p):
        e = []
        if p["undercut"] >= p["length"] / 2:
            e.append("The undercut is more than half the beam length; the beam theory behind the numbers doesn't hold.")
        if p["root_fillet"] > 0 and p["root_fillet"] >= min(p["thickness"], p["base_height"], (p["base_length"] - p["thickness"]) / 2) - 0.05:
            e.append("The root fillet is too large for the beam thickness and base.")
        if p["base_length"] < p["thickness"] + 2:
            e.append("The base must be at least 2 mm longer than the beam is thick.")
        return e

    def _hook(self, p) -> dict[str, float]:
        y = p["undercut"]
        land = 0.4 * y
        rise = y / math.tan(math.radians(p["lead_angle"]))
        drop = 0.0 if p["return_angle"] >= 90 else y / math.tan(math.radians(p["return_angle"]))
        return {"land": land, "rise": rise, "drop": min(drop, p["length"] * 0.5), "top": p["length"] + land + rise}

    def build(self, p: dict[str, Any]) -> list[Component]:
        h_, b, L, y = p["thickness"], p["width"], p["length"], p["undercut"]
        k = self._hook(p)
        Lb, Hb = p["base_length"], p["base_height"]
        hist = History()
        x0 = -(Lb - h_) / 2  # the beam stands in the middle of the base
        body = hist("Base", cq.Workplane("XY").box(Lb, b, Hb, centered=(False, True, False)).translate((x0, 0, -Hb)))
        beam = cq.Workplane("XZ").polyline([(0, 0), (h_, 0), (h_, k["top"]), (0, k["top"])]).close().extrude(b / 2, both=True)
        body = hist("Beam", body.union(beam))
        if p["root_fillet"] > 0:
            sel = cq.selectors.BoxSelector((-0.01, -b, -0.01), (h_ + 0.01, b, 0.01))
            body = hist("Root fillet", body.edges(sel).edges("|Y").fillet(p["root_fillet"]))
        hook = (cq.Workplane("XZ").polyline([(h_, L - k["drop"]), (h_ + y, L), (h_ + y, L + k["land"]), (h_, k["top"])]).close()
                .extrude(b / 2, both=True))
        body = hist("Hook", body.union(hook))
        return [Component("Clip", body.val().clean(), history=hist.steps)]

    def math(self, p, material: str | None = None) -> dict:
        mat = get_material(material or self.default_material)
        m = snap_math(p["thickness"], p["width"], p["length"], p["undercut"], float(mat["e_mpa"]), p["friction"],
                      p["lead_angle"], p["return_angle"])
        strength = float(mat.get("yield_mpa") or mat["tensile_mpa"])
        m["allowable_strain"] = strength / float(mat["e_mpa"])
        m["material"] = mat["name"]
        return m

    def feature_tree(self, p):
        return [
            FeatureNode("Base", "extrude", f"{p['base_length']:g} × {p['width']:g} × {p['base_height']:g} mm",
                        ["base_length", "base_height", "width"]),
            FeatureNode("Beam", "extrude", f"{p['length']:g} long, {p['thickness']:g} thick, {p['width']:g} wide",
                        ["length", "thickness", "width"]),
            FeatureNode("Root fillet", "fillet", f"R{p['root_fillet']:g}", ["root_fillet"], p["root_fillet"] > 0),
            FeatureNode("Hook", "extrude", f"{p['undercut']:g} mm undercut, {p['lead_angle']:g}° lead-in, {p['return_angle']:g}° return",
                        ["undercut", "lead_angle", "return_angle"]),
        ]

    def checks_for(self, p, material: str) -> list[Check]:
        m = self.math(p, material)
        eps, allow = m["strain"], m["allowable_strain"]
        status = "pass" if eps <= allow else "warn" if eps <= 1.5 * allow else "fail"
        verdict = ("within" if status == "pass" else "above")
        sep = m["separation_force_n"]
        r, h = p["root_fillet"], p["thickness"]
        root = Check("root_fillet", "Root fillet", "pass" if r >= 0.5 * h else "warn",
                     (f"R{r:g} = {r / h:.2f} × the beam thickness. " if r > 0 else "The root is sharp. ")
                     + "Snap-fit guides ask for at least 0.5 × the thickness: a sharper root multiplies the stress there, "
                       "which the strain formula above does not include.",
                     "R ≥ 0.5·h", "rule")
        return [
            root,
            Check("snap_strain", "Strain during assembly", status,
                  f"ε = 1.5 × {p['thickness']:g} × {p['undercut']:g} / {p['length']:g}² = {100 * eps:.2f} %, {verdict} "
                  f"{m['material']}'s {100 * allow:.2f} % (strength ÷ modulus; guides allow more for a joint assembled once). "
                  + ("" if status == "pass" else "Make the beam longer or thinner, or the undercut smaller."),
                  "ε = 3·h·y / (2·L²)", "estimate"),
            Check("snap_force", "Push-in force", "fail", f"The hook jams: with μ = {p['friction']:g} on a {p['lead_angle']:g}° ramp, "
                  f"μ·tan α = {p['friction'] * math.tan(math.radians(p['lead_angle'])):.2f}. From 1 up, friction holds the ramp however "
                  "hard it is pushed. Use a shallower lead-in angle.",
                  "jams when μ·tan α ≥ 1", "estimate") if math.isinf(m["mating_force_n"]) else
            Check("snap_force", "Push-in force", "info",
                  f"Bending the hook aside takes P = {m['deflection_force_n']:.2f} N; pushing it over the {p['lead_angle']:g}° ramp "
                  f"with μ = {p['friction']:g} takes W = {m['mating_force_n']:.2f} N.",
                  "P = E·b·h³·y / (4·L³);  W = P·(μ + tan α) / (1 − μ·tan α)", "estimate"),
            Check("snap_release", "Pull-out", "info",
                  ("The catch face locks: it can't be pulled apart without bending the hook back by hand."
                   if math.isinf(sep) else f"Pulls apart at about {sep:.2f} N (return angle {p['return_angle']:g}°)."),
                  "W′ = P·(μ + tan β) / (1 − μ·tan β); locked when μ·tan β ≥ 1", "estimate"),
        ]

    def checks(self, p):
        return self.checks_for(p, self.default_material)

    def derived(self, p):
        m = self.math(p)
        return {"Assembly strain": f"{100 * m['strain']:.2f} %", "Hook height": f"{self._hook(p)['top']:.2f} mm"}
