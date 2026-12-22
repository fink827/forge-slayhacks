"""Bearing housing for standard deep-groove ball bearings: round or square flange mount, or a
pillow block. The pocket is sized from the bearing's ISO boundary dimensions (d × D × B) plus a
fit allowance, with a retaining lip that bears on the outer race only."""
from __future__ import annotations

import math
from typing import Any

import cadquery as cq

from .base import Check, Component, FeatureNode, History, Param, Template

# ISO 15 boundary dimensions, mm: bore d, outside D, width B
BEARINGS: dict[str, tuple[float, float, float]] = {
    "625": (5, 16, 5), "626": (6, 19, 6), "688": (8, 16, 5), "608": (8, 22, 7),
    "6000": (10, 26, 8), "6001": (12, 28, 8), "6002": (15, 32, 9),
    "6200": (10, 30, 9), "6201": (12, 32, 10), "6202": (15, 35, 11), "6204": (20, 47, 14),
}


class BearingHousingTemplate(Template):
    id = "bearing_housing"
    name = "Bearing Housing"
    category = "Motion"
    description = (
        "Housing for a standard deep-groove ball bearing (625 … 6204). Styles: round flange with "
        "a bolt circle, square flange with four corner bolts, or a pillow block with a base and "
        "two bolt holes/slots. Pocket = bearing OD + fit allowance, depth = bearing width; a lip "
        "retains the outer race without touching the inner race."
    )
    keywords = ("bearing housing", "bearing holder", "bearing block", "pillow block", "flange bearing",
                "bearing mount", "608", "625", "6000", "6001", "6200", "6201", "6202", "6204")
    default_material = "petg"
    example_prompt = "Design a pillow block for a 608 bearing with M5 mounting slots."
    params = (
        Param("bearing", "Bearing", "enum", "608", group="Bearing",
              description="Standard bearing size (d × D × B)", options=tuple(BEARINGS)),
        Param("fit_allowance", "Pocket fit allowance", "float", 0.15, -0.1, 1.0, "mm", "Bearing",
              "Diametral allowance added to the bearing OD (≈ 0.1–0.2 mm for a printed press fit; "
              "negative = interference for machined parts)"),
        Param("lip_thickness", "Lip thickness", "float", 1.5, 0, 20, "mm", "Bearing",
              "Axial thickness of the retaining lip behind the bearing (0 = through pocket)"),
        Param("lip_diameter", "Lip opening Ø", "float", 0.0, 0, 200, "mm", "Bearing",
              "Opening through the lip (0 = auto: midway between bore and OD, clears the inner race)"),
        Param("style", "Style", "enum", "flange_round", group="Housing",
              description="Mounting style", options=("flange_round", "flange_square", "pillow_block")),
        Param("wall", "Radial wall", "float", 4.0, 1, 50, "mm", "Housing",
              "Minimum wall around the bearing pocket", aliases=("wall",)),
        Param("flange_size", "Flange size", "float", 0.0, 0, 400, "mm", "Housing",
              "Flange diameter (round) or side (square); 0 = auto from bolts and wall"),
        Param("bolt_count", "Flange bolts", "int", 3, 2, 8, "", "Bolts",
              "Bolts on the round flange's bolt circle (square flanges always use 4)"),
        Param("bolt_diameter", "Bolt hole Ø", "float", 3.4, 1.5, 20, "mm", "Bolts",
              "Clearance hole (3.4 = M3, 4.5 = M4, 5.5 = M5)"),
        Param("base_thickness", "Base thickness", "float", 6.0, 2, 50, "mm", "Pillow block",
              "Pillow-block base thickness"),
        Param("bolt_spacing", "Bolt spacing", "float", 0.0, 0, 400, "mm", "Pillow block",
              "Pillow-block bolt centre distance (0 = auto)"),
        Param("slotted", "Slotted base holes", "bool", True, group="Pillow block",
              description="Slots allow belt/chain tensioning"),
        Param("slot_length", "Slot travel", "float", 4.0, 0.5, 50, "mm", "Pillow block",
              "Extra length of each base slot"),
    )

    # ------------------------------------------------------------------ geometry helpers
    def _g(self, p: dict[str, Any]) -> dict[str, float]:
        d, D, B = BEARINGS[p["bearing"]]
        pocket = D + p["fit_allowance"]
        lip_d = p["lip_diameter"] or round((d + (D - d) * 0.5) * 2) / 2
        T = B + p["lip_thickness"]  # housing axial length
        R = pocket / 2 + p["wall"]
        bd = p["bolt_diameter"]
        g = {"d": d, "D": D, "B": B, "pocket": pocket, "lip_d": lip_d, "T": T, "R": R, "bd": bd}
        if p["style"] == "flange_round":
            pcd = 2 * R + bd + 2.0
            fs = p["flange_size"] or pcd + 2 * bd + 2
            g.update(pcd=pcd, fs=fs)
        elif p["style"] == "flange_square":
            fs = p["flange_size"] or 2 * R + 2 * (bd + 4)
            g.update(fs=fs, bolt_off=fs / 2 - max(bd, 3) * 1.1)
        else:
            ch = R  # axis height above the base bottom: bearing boss sits on the base
            span = p["bolt_spacing"] or 2 * R + 2 * bd + 4 + (p["slot_length"] if p["slotted"] else 0)
            L = span + 2 * bd + 6 + (p["slot_length"] if p["slotted"] else 0)
            g.update(ch=ch, span=span, L=L, bw=max(T, 3 * bd + 2))
        return g

    def validate(self, p: dict[str, Any]) -> list[str]:
        e: list[str] = []
        g = self._g(p)
        d, D = g["d"], g["D"]
        inner_race = d + 0.35 * (D - d)
        if p["lip_thickness"] > 0:
            if g["lip_d"] <= inner_race:
                e.append(f"Lip opening Ø{g['lip_d']:g} would rub the inner race — make it > Ø{inner_race:.1f} mm.")
            if g["lip_d"] >= g["pocket"] - 1.0:
                e.append(f"Lip opening Ø{g['lip_d']:g} leaves no lip — make it < Ø{g['pocket'] - 1:.1f} mm.")
        st = p["style"]
        if st == "flange_round":
            if p["flange_size"] and p["flange_size"] < g["pcd"] + g["bd"] + 2:
                e.append(f"Flange Ø{p['flange_size']:g} is too small for bolts on Ø{g['pcd']:.1f} PCD — "
                         f"needs ≥ Ø{g['pcd'] + g['bd'] + 2:.1f} mm.")
            pitch = g["pcd"] * math.sin(math.pi / p["bolt_count"])
            if pitch <= g["bd"] + 1:
                e.append("Flange bolts overlap — reduce their count or diameter.")
        elif st == "flange_square":
            if g["bolt_off"] * math.sqrt(2) - g["bd"] / 2 < g["pocket"] / 2 + 1.5:
                e.append("Square flange is too small: corner bolts would break into the bearing pocket.")
            if p["flange_size"] and p["flange_size"] < 2 * g["R"]:
                e.append(f"Square flange must be ≥ {2 * g['R']:.1f} mm to contain the bearing boss.")
        else:
            if g["span"] / 2 - g["bd"] / 2 - (p["slot_length"] / 2 if p["slotted"] else 0) < g["R"] + 1:
                e.append(f"Bolt spacing {g['span']:g} mm puts the base holes under the bearing boss — "
                         f"use ≥ {2 * (g['R'] + 1 + g['bd'] / 2 + (p['slot_length'] / 2 if p['slotted'] else 0)):.1f} mm.")
            if p["base_thickness"] >= g["ch"]:
                e.append("Base thickness must be less than the shaft centre height.")
        return e

    def build(self, p: dict[str, Any]) -> list[Component]:
        g = self._g(p)
        h = History()
        T, B = g["T"], g["B"]
        st = p["style"]
        if st in ("flange_round", "flange_square"):
            # axis along Z; flange plate is the full housing length T; bearing enters from +Z
            if st == "flange_round":
                body = cq.Workplane("XY").circle(g["fs"] / 2).extrude(T)
            else:
                body = (cq.Workplane("XY").rect(g["fs"], g["fs"]).extrude(T)
                        .edges("|Z").fillet(min(g["fs"] * 0.12, 6)))
            h("Housing body", body)
            body = h("Bearing pocket", body.cut(cq.Workplane("XY").workplane(offset=T - B)
                                                .circle(g["pocket"] / 2).extrude(B + 1)))
            if p["lip_thickness"] > 0:
                body = h("Retaining lip", body.cut(cq.Workplane("XY").workplane(offset=-1)
                                                   .circle(g["lip_d"] / 2).extrude(T)))
            if st == "flange_round":
                pts = [(g["pcd"] / 2 * math.cos(2 * math.pi * k / p["bolt_count"] + math.pi / 2),
                        g["pcd"] / 2 * math.sin(2 * math.pi * k / p["bolt_count"] + math.pi / 2))
                       for k in range(p["bolt_count"])]
            else:
                o = g["bolt_off"]
                pts = [(o, o), (-o, o), (-o, -o), (o, -o)]
            body = h("Bolt holes", body.cut(cq.Workplane("XY").workplane(offset=-1).pushPoints(pts)
                                           .circle(g["bd"] / 2).extrude(T + 2)))
        else:
            # pillow block: shaft axis along Y at height ch; base on z = 0
            ch, R, L, tb = g["ch"], g["R"], g["L"], p["base_thickness"]
            boss = (cq.Workplane("XZ").center(0, ch).circle(R).extrude(-T))
            pedestal = cq.Workplane("XY").center(0, T / 2).rect(2 * R, T).extrude(ch)
            base = cq.Workplane("XY").center(0, T / 2).rect(L, g["bw"]).extrude(tb)
            body = h("Housing body", boss.union(pedestal).union(base))
            body = h("Bearing pocket", body.cut(cq.Workplane("XZ").workplane(offset=-(T - B))
                                                .center(0, ch).circle(g["pocket"] / 2).extrude(-(B + 1))))
            if p["lip_thickness"] > 0:
                body = h("Retaining lip", body.cut(cq.Workplane("XZ").workplane(offset=1)
                                                   .center(0, ch).circle(g["lip_d"] / 2).extrude(-(T + 2))))
            pts = [(-g["span"] / 2, T / 2), (g["span"] / 2, T / 2)]
            tool = cq.Workplane("XY").workplane(offset=-1).pushPoints(pts)
            if p["slotted"]:
                tool = tool.slot2D(g["bd"] + p["slot_length"], g["bd"], 0).extrude(tb + 2)
            else:
                tool = tool.circle(g["bd"] / 2).extrude(tb + 2)
            body = h("Base " + ("slots" if p["slotted"] else "holes"), body.cut(tool))
        return [Component("Housing", body.val().clean(), history=h.steps)]

    # ------------------------------------------------------------------ metadata
    def feature_tree(self, p: dict[str, Any]) -> list[FeatureNode]:
        g = self._g(p)
        st = p["style"]
        body_detail = {"flange_round": f"round flange Ø{g.get('fs', 0):.1f} × {g['T']:g} mm",
                       "flange_square": f"square flange {g.get('fs', 0):.1f} mm × {g['T']:g} mm",
                       "pillow_block": f"pillow block {g.get('L', 0):.1f} mm long, axis at {g.get('ch', 0):.1f} mm"}[st]
        nodes = [
            FeatureNode("Housing body", "extrude", body_detail, ["style", "wall", "flange_size", "base_thickness"]),
            FeatureNode("Bearing pocket", "cut", f"{p['bearing']}: Ø{g['pocket']:.2f} × {g['B']:g} mm",
                        ["bearing", "fit_allowance"]),
            FeatureNode("Retaining lip", "cut", f"Ø{g['lip_d']:g} opening, {p['lip_thickness']:g} mm thick",
                        ["lip_thickness", "lip_diameter"], p["lip_thickness"] > 0),
        ]
        if st == "pillow_block":
            nodes.append(FeatureNode("Base " + ("slots" if p["slotted"] else "holes"), "pattern",
                                     f"2 × Ø{g['bd']:g} at {g['span']:.1f} mm" +
                                     (f", {p['slot_length']:g} mm travel" if p["slotted"] else ""),
                                     ["bolt_diameter", "bolt_spacing", "slotted", "slot_length"]))
        else:
            n = p["bolt_count"] if st == "flange_round" else 4
            where = f"on Ø{g['pcd']:.1f} PCD" if st == "flange_round" else "at the corners"
            nodes.append(FeatureNode("Bolt holes", "pattern", f"{n} × Ø{g['bd']:g} {where}",
                                     ["bolt_count", "bolt_diameter"]))
        return nodes

    def checks(self, p: dict[str, Any]) -> list[Check]:
        g = self._g(p)
        d, D, B = g["d"], g["D"], g["B"]
        out = [
            Check("bearing", "Bearing envelope", "info",
                  f"{p['bearing']}: d {d:g} × D {D:g} × B {B:g} mm (ISO 15 boundary dimensions); "
                  f"pocket Ø{g['pocket']:.2f} × {B:g} mm", "pocket = D + allowance", "geometric"),
            Check("wall", "Radial wall around bearing",
                  "pass" if p["wall"] >= 3 else "warn" if p["wall"] >= 1.6 else "fail",
                  f"{p['wall']:.2f} mm (≥ 3 mm recommended for printed press fits)", "(D_boss − D_pocket)/2",
                  "geometric"),
            Check("fit", "Pocket fit", "info",
                  f"{p['fit_allowance']:+.2f} mm diametral allowance. Printed holes typically come out "
                  "0.1–0.2 mm undersize, so a small positive allowance gives a light press fit; machined "
                  "housings use a slight interference (e.g. K7/M7 per the bearing maker).",
                  "", "rule"),
        ]
        if p["lip_thickness"] > 0:
            out.append(Check("lip", "Lip bears on the outer race only", "pass",
                             f"opening Ø{g['lip_d']:g} > inner-race clearance Ø{d + 0.35 * (D - d):.1f} mm, "
                             f"< pocket Ø{g['pocket']:.2f} mm", "d + 0.35(D − d) < D_lip < D", "rule"))
        else:
            out.append(Check("lip", "No retaining lip", "warn",
                             "The bearing is held only by the press fit; add a lip or a retaining ring.",
                             "", "rule"))
        if p["style"] == "pillow_block":
            out.append(Check("centre_height", "Shaft centre height", "info",
                             f"{g['ch']:.2f} mm above the mounting surface", "h = D_pocket/2 + wall",
                             "geometric"))
        return out

    def derived(self, p: dict[str, Any]) -> dict[str, Any]:
        g = self._g(p)
        out = {"Bearing": f"{p['bearing']} ({g['d']:g} × {g['D']:g} × {g['B']:g})",
               "Pocket": f"Ø{g['pocket']:.2f} × {g['B']:g} mm", "Housing length": f"{g['T']:g} mm"}
        if p["style"] == "pillow_block":
            out["Shaft centre height"] = f"{g['ch']:.2f} mm"
            out["Bolt spacing"] = f"{g['span']:.1f} mm"
        elif p["style"] == "flange_round":
            out["Bolt circle"] = f"Ø{g['pcd']:.1f} mm"
        return out
