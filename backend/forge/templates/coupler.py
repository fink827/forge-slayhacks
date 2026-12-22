from __future__ import annotations

import math
from typing import Any

import cadquery as cq

from .base import Check, Component, FeatureNode, History, Param, Template, bore_profile


class ShaftCouplerTemplate(Template):
    id = "shaft_coupler"
    name = "Shaft Coupler"
    category = "Power transmission"
    description = (
        "Rigid cylindrical shaft coupler joining two shafts of different sizes/profiles, with "
        "radial set-screw holes on each side and an optional clamp slot."
    )
    keywords = ("coupler", "coupling", "shaft coupler", "shaft adapter", "sleeve")
    default_material = "petg"
    example_prompt = "Design a rigid shaft coupler from a 5 mm motor shaft to an 8 mm lead screw, 25 mm long with M3 set screws."
    params = (
        Param("length", "Length", "float", 25.0, 6, 300, "mm", "Body", "Overall length",
              aliases=("length", "long")),
        Param("outer_diameter", "Outer Ø", "float", 19.0, 5, 200, "mm", "Body", "Outer diameter",
              aliases=("outer diameter", "diameter", "od")),
        Param("bore_a_type", "Bore A type", "enum", "d_shaft", group="Bore A",
              description="Profile of the first bore", options=("round", "d_shaft", "double_d", "hex")),
        Param("bore_a_diameter", "Bore A Ø", "float", 5.0, 1, 150, "mm", "Bore A",
              "First shaft diameter", aliases=("motor shaft", "first shaft", "first bore", "bore a", "input bore")),
        Param("bore_a_depth", "Bore A depth", "float", 12.0, 1, 300, "mm", "Bore A",
              "Depth of the first bore"),
        Param("bore_b_type", "Bore B type", "enum", "round", group="Bore B",
              description="Profile of the second bore", options=("round", "d_shaft", "double_d", "hex")),
        Param("bore_b_diameter", "Bore B Ø", "float", 8.0, 1, 150, "mm", "Bore B",
              "Second shaft diameter", aliases=("second shaft", "second bore", "other bore", "lead screw", "bore b", "output bore")),
        Param("bore_b_depth", "Bore B depth", "float", 12.0, 1, 300, "mm", "Bore B",
              "Depth of the second bore"),
        Param("flat_depth", "D-flat depth", "float", 0.5, 0.1, 20, "mm", "Bore A",
              "Depth of D flats on either bore"),
        Param("bore_clearance", "Bore clearance", "float", 0.15, 0, 1, "mm", "Bore A",
              "Diametral clearance added to both bores"),
        Param("set_screws", "Set screws per side", "int", 1, 0, 4, "", "Fastening",
              "Radial set-screw holes on each bore", aliases=("set screw", "set screws", "grub")),
        Param("set_screw_diameter", "Set-screw hole Ø", "float", 2.5, 1, 12, "mm", "Fastening",
              "Tap-drill size (2.5 mm for M3)"),
        Param("clamp_slot", "Clamp slot", "bool", False, group="Fastening",
              description="Axial slit along one side for a clamping fit"),
        Param("slot_width", "Clamp slot width", "float", 1.0, 0.3, 10, "mm", "Fastening",
              "Width of the clamp slit"),
        Param("chamfer", "End chamfer", "float", 0.5, 0, 5, "mm", "Finishing",
              "Chamfer on outer end edges", aliases=("chamfer",)),
    )

    @staticmethod
    def _bore(p, tag: str) -> float:
        """Widest diameter of a bore with its clearance: a hex bore is given across its flats, and its
        corners reach 1/cos 30° further."""
        d = p[f"bore_{tag}_diameter"] + p["bore_clearance"]
        return d / math.cos(math.pi / 6) if p[f"bore_{tag}_type"] == "hex" else d

    def validate(self, p):
        e = []
        R = p["outer_diameter"] / 2
        for tag in ("a", "b"):
            d = self._bore(p, tag)
            if R - d / 2 < 1.5:
                e.append(f"Wall around bore {tag.upper()} would be {R - d / 2:.2f} mm — need ≥ 1.5 mm." if R > d / 2 else
                         f"Bore {tag.upper()} (Ø{d:.2f} with clearance{', across its corners' if p[f'bore_{tag}_type'] == 'hex' else ''}) is wider than the coupler (Ø{2 * R:g}): "
                         f"make the coupler at least Ø{math.ceil(10 * (d + 3) - 1e-9) / 10:.1f} mm or the bore smaller.")
            if p[f"bore_{tag}_type"] in ("d_shaft", "double_d") and p["flat_depth"] >= d / 2:
                e.append(f"D-flat depth must be less than bore {tag.upper()} radius.")
        if p["bore_a_depth"] + p["bore_b_depth"] > p["length"] + 1e-6:
            e.append("Bore depths add up to more than the coupler length.")
        if p["set_screws"]:
            for tag in ("a", "b"):
                if p[f"bore_{tag}_depth"] < p["set_screw_diameter"] + 2:
                    e.append(f"Bore {tag.upper()} too shallow for a set screw.")
        if p["chamfer"] >= min(R - max(self._bore({**p, "bore_clearance": 0}, t) for t in "ab") / 2,
                               p["length"] / 4):
            e.append("End chamfer too large.")
        return e

    def build(self, p: dict[str, Any]) -> list[Component]:
        L, R, c = p["length"], p["outer_diameter"] / 2, p["bore_clearance"]
        h = History()
        body = h("Body", cq.Workplane("XY").circle(R).extrude(L))
        if p["chamfer"] > 0:
            body = h("End chamfers", body.faces("<Z or >Z").edges().chamfer(p["chamfer"]))
        a = bore_profile(cq.Workplane("XY").workplane(offset=-1), p["bore_a_type"],
                         p["bore_a_diameter"] + c, p["flat_depth"]).extrude(p["bore_a_depth"] + 1)
        b = bore_profile(cq.Workplane("XY").workplane(offset=L - p["bore_b_depth"]), p["bore_b_type"],
                         p["bore_b_diameter"] + c, p["flat_depth"]).extrude(p["bore_b_depth"] + 1)
        body = h("Bore A", body.cut(a))
        body = h("Bore B", body.cut(b))
        # through pilot connecting the bores if they don't meet (keeps it printable & light)
        n = p["set_screws"]
        if n:
            d = p["set_screw_diameter"]
            for z in (p["bore_a_depth"] / 2, L - p["bore_b_depth"] / 2):
                for i in range(n):
                    ang = 90.0 + 360.0 * i / n  # first screw on +Y → over the D flat
                    hole = (cq.Workplane("XZ").center(0, z).circle(d / 2).extrude(-(R + 1))
                            .rotate((0, 0, 0), (0, 0, 1), ang - 90.0))
                    body = h("Set-screw holes", body.cut(hole))
        if p["clamp_slot"]:
            slit = (cq.Workplane("XY").center(0, -R / 2 - 0.5).rect(p["slot_width"], R + 1)
                    .extrude(L + 2).translate((0, 0, -1)))
            body = h("Clamp slot", body.cut(slit))
        return [Component("Coupler", body.val().clean(), history=h.steps)]

    def feature_tree(self, p):
        return [
            FeatureNode("Body", "extrude", f"Ø{p['outer_diameter']:g} × {p['length']:g} mm",
                        ["outer_diameter", "length"]),
            FeatureNode("Bore A", "cut", f"{p['bore_a_type']} Ø{p['bore_a_diameter']:g} × {p['bore_a_depth']:g}",
                        ["bore_a_type", "bore_a_diameter", "bore_a_depth", "flat_depth"]),
            FeatureNode("Bore B", "cut", f"{p['bore_b_type']} Ø{p['bore_b_diameter']:g} × {p['bore_b_depth']:g}",
                        ["bore_b_type", "bore_b_diameter", "bore_b_depth"]),
            FeatureNode("Set-screw holes", "circular pattern",
                        f"{p['set_screws']} per side, Ø{p['set_screw_diameter']:g}",
                        ["set_screws", "set_screw_diameter"], p["set_screws"] > 0),
            FeatureNode("Clamp slot", "cut", f"{p['slot_width']:g} mm", ["clamp_slot", "slot_width"],
                        p["clamp_slot"]),
            FeatureNode("End chamfers", "chamfer", f"{p['chamfer']:g} mm", ["chamfer"], p["chamfer"] > 0),
        ]

    def checks(self, p):
        R = p["outer_diameter"] / 2
        out = []
        for tag in ("a", "b"):
            w = R - self._bore(p, tag) / 2
            hexed = p[f"bore_{tag}_type"] == "hex"
            out.append(Check(f"wall_{tag}", f"Wall around bore {tag.upper()}",
                             "pass" if w >= 3 else "warn" if w >= 1.5 else "fail",
                             f"{w:.2f} mm" + (" at the hex's corners" if hexed else ""),
                             "D/2 − (d + c)/√3" if hexed else "(D − d − c)/2", "geometric"))
        if p["clamp_slot"]:  # an open section: J falls from 2π r³ t to about 2π r t³ / 3
            out.append(Check("torsion", "Torsional section", "info",
                             "Not estimated: the clamp slit opens the tube, and an open section is far weaker in torsion than "
                             "the closed tube this estimate is for.", "closed tube only", "estimate"))
            return out
        # torque capacity estimate of a closed round tube (very simplified); a hex bore counts as the
        # circle round its corners, which leaves the smaller section
        d_max = max(self._bore(p, "a"), self._bore(p, "b"))
        D = p["outer_diameter"]
        J = math.pi * (D ** 4 - d_max ** 4) / 32
        out.append(Check("torsion", "Torsional section", "info",
                         f"J = {J:.0f} mm⁴, Z_p = {J / (D / 2):.0f} mm³. τ = T/Z_p — e.g. 1 N·m → "
                         f"{1000 / (J / (D / 2)):.2f} MPa (simplified; ignores set-screw holes, "
                         "layer adhesion).", "J = π(D⁴−d⁴)/32", "estimate"))
        return out

    def derived(self, p):
        return {"Shaft gap": f"{p['length'] - p['bore_a_depth'] - p['bore_b_depth']:.1f} mm"}

    def kinematics(self, p):
        return [{"component": c, "origin": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0], "ratio": 1.0}
                for c in ("Coupler",)]
