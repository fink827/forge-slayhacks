from __future__ import annotations

from typing import Any

import cadquery as cq

from .base import Check, Component, FeatureNode, History, Param, Template, rounded_rect_inside


class EnclosureTemplate(Template):
    id = "enclosure"
    name = "Electronics Enclosure"
    category = "Housing"
    description = (
        "Rounded electronics box with uniform walls, internal screw bosses, a separate lid with "
        "a locating lip and countersunk-free screw holes, ventilation slots and a cable port."
    )
    keywords = ("enclosure", "box", "case", "housing", "project box", "electronics")
    default_material = "petg"
    check_interference = True  # lid against base
    example_prompt = ("Make an electronics enclosure 100 x 60 x 35 mm with 2 mm walls, "
                      "four M3 screw bosses, a lid and ventilation slots.")
    params = (
        Param("length", "Length", "float", 90.0, 15, 600, "mm", "Body", "Outer length (X)",
              aliases=("length", "long")),
        Param("width", "Width", "float", 60.0, 15, 600, "mm", "Body", "Outer width (Y)",
              aliases=("width", "wide")),
        Param("height", "Height", "float", 35.0, 8, 400, "mm", "Body",
              "Outer height of the base (without lid)", aliases=("height", "tall", "deep")),
        Param("wall", "Wall thickness", "float", 2.0, 0.8, 10, "mm", "Body",
              "Side wall thickness", aliases=("wall", "walls", "thicker", "thinner")),
        Param("floor", "Floor thickness", "float", 2.0, 0.8, 10, "mm", "Body", "Floor thickness"),
        Param("corner_radius", "Corner radius", "float", 4.0, 0, 60, "mm", "Body",
              "Outer vertical corner radius", aliases=("corner", "rounded", "round")),
        Param("bosses", "Screw bosses", "bool", True, group="Fastening",
              description="Internal corner screw bosses for the lid"),
        Param("boss_diameter", "Boss Ø", "float", 6.5, 3, 30, "mm", "Fastening", "Outer boss diameter"),
        Param("screw_hole_diameter", "Pilot hole Ø", "float", 2.5, 1, 10, "mm", "Fastening",
              "Pilot hole for self-tapping screws (2.5 mm for M3)", aliases=("screw", "pilot")),
        Param("lid", "Lid", "bool", True, group="Lid", description="Generate a matching lid part"),
        Param("lid_thickness", "Lid thickness", "float", 2.0, 0.8, 10, "mm", "Lid", "Lid plate thickness"),
        Param("lid_lip", "Lid lip height", "float", 2.0, 0, 10, "mm", "Lid",
              "Height of the locating lip that drops inside the walls"),
        Param("fit_clearance", "Lid fit clearance", "float", 0.2, 0, 1, "mm", "Lid",
              "Gap between the lid lip and the inner wall"),
        Param("vent_slots", "Vent slots", "int", 0, 0, 40, "", "Features",
              "Number of ventilation slots in the lid", aliases=("vent", "vents", "ventilation")),
        Param("vent_slot_width", "Vent slot width", "float", 2.0, 0.5, 10, "mm", "Features",
              "Width of each vent slot"),
        Param("cable_hole_diameter", "Cable port Ø", "float", 0.0, 0, 50, "mm", "Features",
              "Round cable port in the +X wall (0 = none)", aliases=("cable", "port", "usb")),
        Param("edge_fillet", "Bottom edge fillet", "float", 0.0, 0, 10, "mm", "Finishing",
              "Rounds the bottom outer edges", aliases=("fillet",)),
    )

    def _boss_centres(self, p):
        w = p["wall"]
        off = w + p["boss_diameter"] / 2 - 0.3
        cx, cy = p["length"] / 2 - off, p["width"] / 2 - off
        return [(sx * cx, sy * cy) for sx in (-1, 1) for sy in (-1, 1)]

    def _boss_to_corner(self, p) -> float:
        """From a boss's centre to the rounded outline of the box; negative outside it."""
        x, y = self._boss_centres(p)[3]
        return rounded_rect_inside(x, y, p["length"], p["width"], p["corner_radius"])

    def validate(self, p: dict[str, Any]) -> list[str]:
        e = []
        L, W, H, w = p["length"], p["width"], p["height"], p["wall"]
        if p["corner_radius"] >= min(L, W) / 2:
            e.append("Corner radius must be less than half the smallest side.")
        if p["corner_radius"] and p["corner_radius"] <= w:
            pass  # inner corner becomes sharp — fine
        if p["floor"] >= H - 2:
            e.append("Floor thickness leaves no internal height.")
        if 2 * w >= min(L, W) - 4:
            e.append("Walls too thick for the box size.")
        if p["bosses"]:
            if p["screw_hole_diameter"] >= p["boss_diameter"] - 1.6:
                e.append("Boss wall around the pilot hole would be under 0.8 mm.")
            if p["boss_diameter"] * 2 + 2 * w >= min(L, W):
                e.append("Bosses do not fit inside the box.")
            if self._boss_to_corner(p) < -p["boss_diameter"] / 2:  # no boss at all: this never built
                e.append(f"A {p['corner_radius']:g} mm corner radius cuts the screw bosses off: use a smaller radius or turn the bosses off.")
        if p["lid"] and p["lid_lip"] >= H - p["floor"] - 1:
            e.append("Lid lip is deeper than the box interior.")
        if p["cable_hole_diameter"]:
            if p["cable_hole_diameter"] >= H - p["floor"] - 2:
                e.append("Cable port is taller than the wall.")
            if p["cable_hole_diameter"] >= W - 2 * w - 2 * p["corner_radius"]:
                e.append("Cable port is wider than the flat wall.")
        if p["vent_slots"]:
            if not p["lid"]:
                e.append("Vent slots are placed in the lid — enable the lid.")
            span = L - 2 * w - (2 * p["boss_diameter"] + 6 if p["bosses"] else 6)
            if p["vent_slots"] * p["vent_slot_width"] * 2 > span:
                e.append("Too many vent slots for the lid length.")
        if p["edge_fillet"] >= min(p["floor"], p["height"] / 2):
            e.append("Bottom fillet must be smaller than the floor thickness.")
        return e

    def build(self, p: dict[str, Any]) -> list[Component]:
        L, W, H = p["length"], p["width"], p["height"]
        w, f, cr = p["wall"], p["floor"], p["corner_radius"]

        def rrect(wp, l, wd, r, h):
            s = wp.rect(l, wd).extrude(h)
            if r > 0:
                s = s.edges("|Z").fillet(r)
            return s

        h = History()
        outer = h("Shell", rrect(cq.Workplane("XY"), L, W, cr, H))
        inner_r = max(cr - w, 0)
        cavity = rrect(cq.Workplane("XY").workplane(offset=f), L - 2 * w, W - 2 * w, inner_r, H)
        base = h("Cavity", outer.cut(cavity))
        if p["edge_fillet"] > 0:
            base = h("Bottom edge fillet", base.faces("<Z").edges().fillet(p["edge_fillet"]))

        if p["bosses"]:
            bd, hd = p["boss_diameter"], p["screw_hole_diameter"]
            pts = self._boss_centres(p)
            bosses = (cq.Workplane("XY").workplane(offset=f - 0.01).pushPoints(pts)
                      .circle(bd / 2).extrude(H - f + 0.01))
            # clip bosses to the outer shell so nothing sticks out at rounded corners
            bosses = bosses.intersect(rrect(cq.Workplane("XY"), L, W, cr, H))
            base = base.union(bosses)
            pilots = (cq.Workplane("XY").workplane(offset=f + 0.8).pushPoints(pts)
                      .circle(hd / 2).extrude(H))
            base = h("Screw bosses", base.cut(pilots))

        if p["cable_hole_diameter"] > 0:
            zc = f + (H - f) / 2
            port = (cq.Workplane("YZ").workplane(offset=L / 2 - w - 1).center(0, zc)
                    .circle(p["cable_hole_diameter"] / 2).extrude(w + 2))
            base = h("Cable port", base.cut(port))

        comps = [Component("Base", base.val().clean(), history=h.steps)]

        if p["lid"]:
            lt, lip, c = p["lid_thickness"], p["lid_lip"], p["fit_clearance"]
            gap = 1.0  # separate lid in the viewer
            z0 = H + gap
            hl = History()
            lid = hl("Lid", rrect(cq.Workplane("XY").workplane(offset=z0), L, W, cr, lt))
            if lip > 0:
                li = 1.2  # lip wall thickness
                lw_out_l, lw_out_w = L - 2 * w - 2 * c, W - 2 * w - 2 * c
                lip_outer = rrect(cq.Workplane("XY").workplane(offset=z0 - lip), lw_out_l,
                                  lw_out_w, max(inner_r - c, 0), lip + 0.01)
                lip_inner = rrect(cq.Workplane("XY").workplane(offset=z0 - lip - 1),
                                  lw_out_l - 2 * li, lw_out_w - 2 * li,
                                  max(inner_r - c - li, 0), lip + 2)
                lid = lid.union(lip_outer.cut(lip_inner))
                if p["bosses"]:
                    clear = (cq.Workplane("XY").workplane(offset=z0 - lip - 1)
                             .pushPoints(self._boss_centres(p))
                             .circle(p["boss_diameter"] / 2 + c + 0.2).extrude(lip + 1))
                    lid = lid.cut(clear)
            if p["bosses"]:
                sh = p["screw_hole_diameter"] + 0.7  # clearance for screw shank
                holes = (cq.Workplane("XY").workplane(offset=z0 - 1)
                         .pushPoints(self._boss_centres(p)).circle(sh / 2).extrude(lt + 2))
                lid = hl("Lid", lid.cut(holes))
            if p["vent_slots"]:
                n, sw = p["vent_slots"], p["vent_slot_width"]
                span = L - 2 * w - (2 * p["boss_diameter"] + 6 if p["bosses"] else 6)
                pitch = span / n
                slot_len = W - 2 * w - (2 * p["boss_diameter"] + 4 if p["bosses"] else 8)
                slot_len = max(slot_len, sw * 2)
                xs = [(-span / 2 + pitch * (i + 0.5), 0) for i in range(n)]
                vents = (cq.Workplane("XY").workplane(offset=z0 - 1).pushPoints(xs)
                         .slot2D(slot_len, sw, 90).extrude(lt + 2))
                lid = hl("Vent slots", lid.cut(vents))
            comps.append(Component("Lid", lid.val().clean(), history=hl.steps))
        return comps

    def feature_tree(self, p: dict[str, Any]) -> list[FeatureNode]:
        return [
            FeatureNode("Shell", "extrude", f"{p['length']:g} × {p['width']:g} × {p['height']:g} mm, "
                        f"R{p['corner_radius']:g}", ["length", "width", "height", "corner_radius"]),
            FeatureNode("Cavity", "shell", f"wall {p['wall']:g} mm, floor {p['floor']:g} mm",
                        ["wall", "floor"]),
            FeatureNode("Bottom edge fillet", "fillet", f"R{p['edge_fillet']:g}", ["edge_fillet"],
                        p["edge_fillet"] > 0),
            FeatureNode("Screw bosses", "pattern", f"4 × Ø{p['boss_diameter']:g}, pilot "
                        f"Ø{p['screw_hole_diameter']:g}", ["bosses", "boss_diameter",
                                                           "screw_hole_diameter"], p["bosses"]),
            FeatureNode("Cable port", "cut", f"Ø{p['cable_hole_diameter']:g}",
                        ["cable_hole_diameter"], p["cable_hole_diameter"] > 0),
            FeatureNode("Lid", "component", f"{p['lid_thickness']:g} mm + {p['lid_lip']:g} mm lip",
                        ["lid", "lid_thickness", "lid_lip", "fit_clearance"], p["lid"]),
            FeatureNode("Vent slots", "linear pattern", f"{p['vent_slots']} × {p['vent_slot_width']:g} mm",
                        ["vent_slots", "vent_slot_width"], p["vent_slots"] > 0 and p["lid"]),
        ]

    def checks(self, p: dict[str, Any]) -> list[Check]:
        w = p["wall"]
        out = [
            Check("wall", "Wall thickness", "pass" if w >= 1.6 else "warn" if w >= 1.2 else "fail",
                  f"{w:.2f} mm (≥ 1.6 mm = 4 perimeters @ 0.4 mm)", "t_wall", "geometric"),
            Check("floor", "Floor thickness", "pass" if p["floor"] >= 1.2 else "warn",
                  f"{p['floor']:.2f} mm", "t_floor", "geometric"),
        ]
        if p["bosses"]:
            bw = (p["boss_diameter"] - p["screw_hole_diameter"]) / 2
            # a rounded corner is cut off in front of the boss: what is left outside the pilot and the lid's screw hole
            out_c = self._boss_to_corner(p) - (p["screw_hole_diameter"] + (0.7 if p["lid"] else 0)) / 2
            cut = out_c < 0.8 - 1e-9
            out.append(Check("boss", "Boss wall", "fail" if cut else "pass" if bw >= 1.5 else "warn",
                             f"{bw:.2f} mm around pilot hole" + ((f"; only {out_c:.2f} mm left" if out_c > 0 else "; nothing left")
                             + f" between a screw hole and the R{p['corner_radius']:g} corner (≥ 0.8 mm)" if cut else ""),
                             "(D_boss − d_pilot)/2", "geometric"))
        if p["lid"]:
            out.append(Check("fit", "Lid lip fit", "pass" if 0.1 <= p["fit_clearance"] <= 0.4 else "warn",
                             f"{p['fit_clearance']:.2f} mm per side — 0.15–0.3 mm is typical for FDM "
                             "slip fits", "c", "rule"))
        vol_in = (p["length"] - 2 * w) * (p["width"] - 2 * w) * (p["height"] - p["floor"])
        out.append(Check("internal", "Internal volume", "info",
                         f"≈ {vol_in / 1000:.1f} cm³ usable (bounding box of cavity, before bosses)",
                         "(L−2t)(W−2t)(H−t_f)", "estimate"))
        return out

    def derived(self, p):
        w = p["wall"]
        return {"Internal L × W × H": f"{p['length'] - 2 * w:.1f} × {p['width'] - 2 * w:.1f} × "
                                       f"{p['height'] - p['floor']:.1f} mm"}
