from __future__ import annotations

import math
from typing import Any

import cadquery as cq

from .base import Check, Component, FeatureNode, History, Param, Template, bore_profile, bore_reach

BORE_NAMES = {"d_shaft": "D-shaft bore", "double_d": "Double-D bore",
              "round": "Round bore", "hex": "Hex bore"}
MIN_WALL = 1.2  # mm – conservative FDM minimum (3 perimeters @ 0.4 mm nozzle)

LEAD_IN_RISE = math.sqrt(3)    # bore lead-in: a cone 30° off the axis, so it prints without supports either way up


class WheelTemplate(Template):
    id = "wheel"
    name = "Motor Wheel"
    category = "Motion"
    description = (
        "Robot/motor wheel with a hub, web and rim. Supports D-shaft, double-D, hex or round "
        "bores, a recessed tire groove for an O-ring or rubber tire, transverse traction "
        "grooves, lightening holes, a mounting-hole bolt circle and edge rounding."
    )
    primary_length = "diameter"  # "make it 75 mm": a wheel is known by its diameter
    keywords = ("wheel", "tire", "tyre", "roller", "pulley wheel", "caster")
    default_material = "pla"
    example_prompt = (
        "Design a 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a "
        "recessed groove for a rubber tire."
    )
    params = (
        Param("diameter", "Outer diameter", "float", 65.0, 10, 500, "mm", "Body",
              "Outer diameter of the wheel rim", aliases=("diameter", "outer diameter", "size")),
        Param("width", "Width", "float", 15.0, 3, 200, "mm", "Body",
              "Axial width of the wheel", aliases=("width", "wide", "thickness of wheel")),
        Param("rim_thickness", "Rim thickness", "float", 5.0, 1, 50, "mm", "Body",
              "Radial thickness of the outer rim", aliases=("rim",)),
        Param("web_thickness", "Web thickness", "float", 4.0, 1, 100, "mm", "Body",
              "Axial thickness of the disc joining hub and rim", aliases=("web", "disc")),
        Param("web_position", "Web position", "enum", "center", group="Body",
              description="Centre the web, or make it flush with one face so the wheel prints "
                          "flat without supports", options=("center", "flush")),
        Param("hub_diameter", "Hub diameter", "float", 14.0, 4, 200, "mm", "Hub",
              "Outer diameter of the central hub", aliases=("hub",)),
        Param("hub_extension", "Hub extension", "float", 0.0, 0, 50, "mm", "Hub",
              "How far the hub protrudes beyond the wheel face (one side)"),
        Param("bore_type", "Bore type", "enum", "d_shaft", unit="", group="Shaft interface",
              description="Shaft interface profile",
              options=("d_shaft", "double_d", "round", "hex")),
        Param("bore_diameter", "Bore diameter", "float", 4.0, 1, 100, "mm", "Shaft interface",
              "Shaft diameter (across flats for hex)", aliases=("shaft", "bore", "shaft hole", "axle")),
        Param("flat_depth", "D-flat depth", "float", 0.5, 0.1, 20, "mm", "Shaft interface",
              "Depth of the D flat measured from the round surface", aliases=("flat",)),
        Param("bore_clearance", "Bore clearance", "float", 0.1, 0, 1, "mm", "Shaft interface",
              "Diametral clearance added to the bore for fit"),
        Param("bore_lead_in", "Bore lead-in", "float", 0.0, 0, 10, "mm", "Shaft interface",
              "How much wider (on the radius) the bore opens on the back face, as a cone 30° off the axis: guides "
              "the shaft in, and keeps a D-shaped bore clear of the round part of the shaft"),
        Param("tire_groove", "Tire groove", "bool", True, group="Tread",
              description="Recessed channel around the rim to seat a rubber tire / O-ring"),
        Param("tire_groove_width", "Tire groove width", "float", 9.0, 0.5, 190, "mm", "Tread",
              "Axial width of the tire channel", aliases=("groove width",)),
        Param("tire_groove_depth", "Tire groove depth", "float", 2.0, 0.2, 40, "mm", "Tread",
              "Radial depth of the tire channel", aliases=("groove depth",)),
        Param("traction_grooves", "Traction grooves", "int", 0, 0, 120, "", "Tread",
              "Number of transverse traction grooves around the tread", aliases=("traction", "treads")),
        Param("traction_groove_width", "Traction groove width", "float", 1.5, 0.3, 20, "mm", "Tread",
              "Circumferential width of each traction groove"),
        Param("traction_groove_depth", "Traction groove depth", "float", 1.0, 0.2, 20, "mm", "Tread",
              "Radial depth of each traction groove"),
        Param("lightening_holes", "Lightening holes", "int", 0, 0, 24, "", "Web",
              "Number of weight-reduction holes in the web", aliases=("lightening", "cutouts", "spokes")),
        Param("lightening_hole_diameter", "Lightening hole Ø", "float", 10.0, 1, 200, "mm", "Web",
              "Diameter of each lightening hole"),
        Param("mounting_holes", "Mounting holes", "int", 0, 0, 24, "", "Web",
              "Number of mounting holes on a bolt circle", aliases=("mounting holes", "bolt holes", "screw holes")),
        Param("mounting_hole_diameter", "Mounting hole Ø", "float", 3.2, 0.5, 30, "mm", "Web",
              "Mounting hole diameter (3.2 mm = M3 clearance)"),
        Param("mounting_hole_pcd", "Mounting bolt circle Ø", "float", 22.0, 2, 480, "mm", "Web",
              "Pitch circle diameter of the mounting holes"),
        Param("edge_fillet", "Rim edge fillet", "float", 0.0, 0, 20, "mm", "Finishing",
              "Radius applied to the outer rim edges", aliases=("fillet", "round", "rounded")),
        Param("edge_chamfer", "Rim edge chamfer", "float", 0.0, 0, 20, "mm", "Finishing",
              "Chamfer on the outer rim edges", aliases=("chamfer",)),
        Param("include_tire", "Include tire part", "bool", False, group="Assembly",
              description="Add a separate TPU tire seated in the tire groove (assembly)"),
        Param("tire_thickness", "Tire thickness", "float", 3.0, 0.5, 40, "mm", "Assembly",
              "Radial thickness of the tire above the rim"),
    )

    # ------------------------------------------------------------------ helpers
    def _radii(self, p: dict[str, Any]) -> dict[str, float]:
        R = p["diameter"] / 2
        tread_r = R - (p["tire_groove_depth"] if p["tire_groove"] else 0.0)
        return {
            "R": R,
            "rim_inner": R - p["rim_thickness"],
            "hub_r": p["hub_diameter"] / 2,
            "bore_r": bore_reach(p["bore_type"], p["bore_diameter"] + p["bore_clearance"]),  # a hex: its corners
            "tread_r": tread_r,
        }

    def validate(self, p: dict[str, Any]) -> list[str]:
        e: list[str] = []
        r = self._radii(p)
        # to a hex's flats, as when saved designs were accepted; the checks measure to its corners
        r["bore_r"] = (p["bore_diameter"] + p["bore_clearance"]) / 2
        if p["hub_diameter"] >= p["diameter"] - 2 * p["rim_thickness"]:
            e.append("Hub diameter must be smaller than the rim's inner diameter "
                     f"({p['diameter'] - 2 * p['rim_thickness']:.1f} mm).")
        if r["hub_r"] - r["bore_r"] < 1.0:
            e.append("Hub wall around the bore would be under 1 mm — increase hub diameter "
                     "or reduce the bore.")
        if p["web_thickness"] > p["width"]:
            e.append("Web thickness cannot exceed wheel width.")
        if p["bore_type"] in ("d_shaft", "double_d") and p["flat_depth"] >= p["bore_diameter"] / 2:
            e.append("D-flat depth must be less than the bore radius.")
        if p["bore_lead_in"] and r["hub_r"] - r["bore_r"] - p["bore_lead_in"] < 1.0:
            e.append("The bore lead-in would leave under 1 mm of hub around it — reduce it or increase the hub diameter.")
        if p["bore_lead_in"] and p["bore_lead_in"] * LEAD_IN_RISE >= p["width"] / 2:
            e.append("The bore lead-in must be shallower than half the wheel's width — reduce it.")
        if p["tire_groove"]:
            if p["tire_groove_width"] >= p["width"]:
                e.append("Tire groove must be narrower than the wheel width.")
            if p["tire_groove_depth"] >= p["rim_thickness"]:
                e.append(f"Tire groove depth ({p['tire_groove_depth']} mm) must be less than the "
                         f"rim thickness ({p['rim_thickness']} mm).")
        if p["traction_grooves"]:
            floor = r["tread_r"] - p["traction_groove_depth"]
            if floor <= r["rim_inner"]:
                e.append("Traction grooves would cut through the rim — reduce their depth or "
                         "increase rim thickness.")
            circ = 2 * math.pi * r["tread_r"]
            if p["traction_grooves"] * p["traction_groove_width"] >= circ * 0.8:
                e.append("Too many / too wide traction grooves for this circumference.")
        if p["lightening_holes"]:
            span = r["rim_inner"] - r["hub_r"]
            if p["lightening_hole_diameter"] >= span - 1.0:
                e.append(f"Lightening holes must be < {span - 1.0:.1f} mm to fit between hub and rim." if span > 1.0 else
                         "There is no room for lightening holes between the hub and the rim: set lightening holes to 0.")
            else:
                pcd_r = (r["rim_inner"] + r["hub_r"]) / 2
                pitch = 2 * pcd_r * math.sin(math.pi / p["lightening_holes"])
                if p["lightening_holes"] > 1 and pitch <= p["lightening_hole_diameter"] + 1.0:
                    e.append("Lightening holes overlap — reduce count or diameter.")
        if p["mounting_holes"]:
            pcd_r = p["mounting_hole_pcd"] / 2
            hr = p["mounting_hole_diameter"] / 2
            if pcd_r - hr < r["bore_r"] + 0.8:
                e.append("Mounting bolt circle is too close to the bore.")
            if pcd_r + hr > r["rim_inner"] - 0.5:
                e.append("Mounting holes would cut into the rim — reduce the bolt circle.")
            if p["mounting_holes"] > 1:
                pitch = 2 * pcd_r * math.sin(math.pi / p["mounting_holes"])
                if pitch <= p["mounting_hole_diameter"] + 0.8:
                    e.append("Mounting holes overlap — reduce count or diameter.")
            if p["lightening_holes"]:
                lr = (r["rim_inner"] + r["hub_r"]) / 2
                if abs(lr - pcd_r) < (p["lightening_hole_diameter"] / 2 + hr + 0.8):
                    e.append("Mounting holes collide with lightening holes — change the bolt circle.")
        edge = max(p["edge_fillet"], p["edge_chamfer"])
        if edge:
            limit = min(p["rim_thickness"], p["width"]) / 2
            if p["tire_groove"]:
                limit = min(limit, (p["width"] - p["tire_groove_width"]) / 2 - 0.2,
                            p["tire_groove_depth"] - 0.1)
            if edge >= limit:
                e.append(f"Rim edge rounding must be < {limit:.2f} mm with the current rim / groove geometry."
                         if limit > 0 else "There is no room for rim edge rounding with the current rim / groove "
                         "geometry: set the rim fillet and chamfer to 0.")
        if p["edge_fillet"] and p["edge_chamfer"]:
            e.append("Choose either a rim fillet or a rim chamfer, not both.")
        return e

    # ------------------------------------------------------------------ geometry
    def build(self, p: dict[str, Any]) -> list[Component]:
        r = self._radii(p)
        W, web = p["width"], p["web_thickness"]
        hub_len = W + p["hub_extension"]
        h = History()

        rim = (cq.Workplane("XY").circle(r["R"]).circle(r["rim_inner"])
               .extrude(W).translate((0, 0, -W / 2)))
        web_z = -web / 2 if p["web_position"] == "center" else -W / 2
        disc = (cq.Workplane("XY").circle(r["rim_inner"] + 0.01).circle(r["hub_r"] - 0.01)
                .extrude(web).translate((0, 0, web_z)))
        hub = cq.Workplane("XY").circle(r["hub_r"]).extrude(hub_len).translate((0, 0, -W / 2))
        h("Rim", rim)
        body = h("Web", rim.union(disc))
        body = h("Hub", body.union(hub))

        # Outer rim edge rounding (before cutting grooves so the tread stays crisp)
        outer_sel = cq.selectors.BoxSelector(
            (-r["R"] - 1, -r["R"] - 1, -W / 2 - 0.01), (r["R"] + 1, r["R"] + 1, W / 2 + 0.01)
        )
        if p["edge_fillet"] or p["edge_chamfer"]:
            # the two circles of the largest radius: the rim's outer edges. (`directionMax=True`
            # is CadQuery's default and picks the SMALLEST radius, which here is the hub.)
            body = body.edges(cq.selectors.RadiusNthSelector(0, directionMax=False)).edges(
                outer_sel)
            body = (body.fillet(p["edge_fillet"]) if p["edge_fillet"]
                    else body.chamfer(p["edge_chamfer"]))
            h("Rim edge " + ("chamfer" if p["edge_chamfer"] else "fillet"), body)

        if p["tire_groove"]:
            gw, gd = p["tire_groove_width"], p["tire_groove_depth"]
            groove = (cq.Workplane("XY").circle(r["R"] + 1).circle(r["R"] - gd)
                      .extrude(gw).translate((0, 0, -gw / 2)))
            body = h("Tire groove", body.cut(groove))

        if p["traction_grooves"]:
            n, tw, td = p["traction_grooves"], p["traction_groove_width"], p["traction_groove_depth"]
            floor = r["tread_r"] - td
            radial = r["R"] - floor + 1.0
            cutter = (cq.Workplane("XY").box(radial, tw, W + 2)
                      .translate((floor + radial / 2, 0, 0)))
            cutters = None
            for i in range(n):
                c = cutter.rotate((0, 0, 0), (0, 0, 1), 360.0 * i / n)
                cutters = c if cutters is None else cutters.union(c)
            body = h("Traction grooves", body.cut(cutters))

        if p["lightening_holes"]:
            pcd_r = (r["rim_inner"] + r["hub_r"]) / 2
            holes = (cq.Workplane("XY").workplane(offset=-hub_len)
                     .polarArray(pcd_r, 0, 360, p["lightening_holes"])
                     .circle(p["lightening_hole_diameter"] / 2).extrude(hub_len * 3))
            body = h("Lightening holes", body.cut(holes))

        if p["mounting_holes"]:
            start = 180.0 / p["lightening_holes"] if p["lightening_holes"] else 0.0
            holes = (cq.Workplane("XY").workplane(offset=-hub_len)
                     .polarArray(p["mounting_hole_pcd"] / 2, start, 360, p["mounting_holes"])
                     .circle(p["mounting_hole_diameter"] / 2).extrude(hub_len * 3))
            body = h("Mounting holes", body.cut(holes))

        bore = bore_profile(cq.Workplane("XY").workplane(offset=-W), p["bore_type"],
                            p["bore_diameter"] + p["bore_clearance"], p["flat_depth"])
        body = h(BORE_NAMES[p["bore_type"]], body.cut(bore.extrude(hub_len + 2 * W)))
        if p["bore_lead_in"]:
            # down to the axis: the bore has already taken its middle, and a D's flat meets it further in
            wide = r["bore_r"] + p["bore_lead_in"]
            body = h("Bore lead-in", body.cut(cq.Workplane(cq.Solid.makeCone(wide, 0, wide * LEAD_IN_RISE, cq.Vector(0, 0, -W / 2)))))

        comps = [Component("Wheel", body.val().clean(), history=h.steps)]
        if p["include_tire"] and p["tire_groove"]:
            gw = p["tire_groove_width"]
            tire = (cq.Workplane("XY").circle(r["R"] + p["tire_thickness"])
                    .circle(r["R"] - p["tire_groove_depth"]).extrude(gw)
                    .translate((0, 0, -gw / 2)))
            if p["tire_thickness"] > 1.0:
                tire = tire.faces(">Z or <Z").edges(  # its outer edges (largest radius)
                    cq.selectors.RadiusNthSelector(0, directionMax=False)).fillet(
                    min(p["tire_thickness"], gw) * 0.3)
            comps.append(Component("Tire", tire.val().clean(), material="tpu", feature="Tire (TPU)"))
        return comps

    # ------------------------------------------------------------------ metadata
    def feature_tree(self, p: dict[str, Any]) -> list[FeatureNode]:
        bore_names = BORE_NAMES
        t = [
            FeatureNode("Rim", "revolve", f"Ø{p['diameter']:g} × {p['width']:g} mm, "
                        f"{p['rim_thickness']:g} mm thick", ["diameter", "width", "rim_thickness"]),
            FeatureNode("Web", "extrude", f"{p['web_thickness']:g} mm disc, {p['web_position']}",
                        ["web_thickness", "web_position"]),
            FeatureNode("Hub", "extrude", f"Ø{p['hub_diameter']:g} mm",
                        ["hub_diameter", "hub_extension"]),
            FeatureNode(bore_names[p["bore_type"]], "cut",
                        f"Ø{p['bore_diameter']:g} mm" + (f", flat {p['flat_depth']:g} mm"
                        if p["bore_type"] in ("d_shaft", "double_d") else "")
                        + (f", {p['bore_lead_in']:g} mm lead-in" if p["bore_lead_in"] else ""),
                        ["bore_type", "bore_diameter", "flat_depth", "bore_clearance", "bore_lead_in"]),
            FeatureNode("Tire groove", "revolve-cut",
                        f"{p['tire_groove_width']:g} × {p['tire_groove_depth']:g} mm",
                        ["tire_groove", "tire_groove_width", "tire_groove_depth"], p["tire_groove"]),
            FeatureNode("Traction grooves", "circular pattern",
                        f"{p['traction_grooves']} × {p['traction_groove_width']:g} mm",
                        ["traction_grooves", "traction_groove_width", "traction_groove_depth"],
                        p["traction_grooves"] > 0),
            FeatureNode("Lightening holes", "circular pattern",
                        f"{p['lightening_holes']} × Ø{p['lightening_hole_diameter']:g}",
                        ["lightening_holes", "lightening_hole_diameter"], p["lightening_holes"] > 0),
            FeatureNode("Mounting holes", "circular pattern",
                        f"{p['mounting_holes']} × Ø{p['mounting_hole_diameter']:g} on "
                        f"Ø{p['mounting_hole_pcd']:g} PCD",
                        ["mounting_holes", "mounting_hole_diameter", "mounting_hole_pcd"],
                        p["mounting_holes"] > 0),
            FeatureNode("Rim edge " + ("chamfer" if p["edge_chamfer"] else "fillet"), "edge",
                        f"{max(p['edge_fillet'], p['edge_chamfer']):g} mm",
                        ["edge_fillet", "edge_chamfer"], bool(p["edge_fillet"] or p["edge_chamfer"])),
            FeatureNode("Tire (TPU)", "component", f"{p['tire_thickness']:g} mm thick",
                        ["include_tire", "tire_thickness"], p["include_tire"] and p["tire_groove"]),
        ]
        return t

    def checks(self, p: dict[str, Any]) -> list[Check]:
        r = self._radii(p)
        out: list[Check] = []
        hub_wall = r["hub_r"] - r["bore_r"]
        # the lead-in's cone starts where the cut does, at the bore's reach (a hex: its corners): the end faces' wall
        entrance = hub_wall - p["bore_lead_in"]
        out.append(Check("hub_wall", "Hub wall around bore",
                         "fail" if p["bore_lead_in"] and entrance < 1.0
                         else "pass" if hub_wall >= 2 else "warn" if hub_wall >= MIN_WALL else "fail",
                         f"{hub_wall:.2f} mm" + (" at the hex's corners" if p["bore_type"] == "hex" else "") + " (recommend ≥ 2 mm for torque transmission)"
                         + (f"; {entrance:.2f} mm at the lead-in's entrance (at least 1 mm)" if p["bore_lead_in"] else ""),
                         "t = (D_hub − D_bore − c) / 2", "geometric"))
        rim_floor = r["tread_r"] - (p["traction_groove_depth"] if p["traction_grooves"] else 0) - r["rim_inner"]
        out.append(Check("rim_wall", "Minimum rim wall",
                         "pass" if rim_floor >= 2 else "warn" if rim_floor >= MIN_WALL else "fail",
                         f"{rim_floor:.2f} mm under the deepest groove",
                         "t = R − d_groove − d_traction − R_rim,inner", "geometric"))
        out.append(Check("web", "Web thickness",
                         "pass" if p["web_thickness"] >= 2 else "warn",
                         f"{p['web_thickness']:.2f} mm", "t_web", "geometric"))
        if p["web_position"] == "center" and p["web_thickness"] < p["width"]:
            out.append(Check("web_print", "Centred web needs support", "info",
                             "A centred web leaves its underside unsupported when printed flat. "
                             "Set web position to 'flush' to print support-free.", "", "rule"))
        if p["bore_type"] in ("d_shaft", "double_d"):
            out.append(Check("dflat", "D-flat engagement", "info",
                             f"Flat sits {r['bore_r'] - p['flat_depth']:.2f} mm from centre; "
                             f"{p['bore_clearance']:.2f} mm diametral clearance. Printed bores "
                             "typically shrink 0.1–0.2 mm — test-fit before production.",
                             "c = r_bore − depth_flat", "rule"))
        if p["tire_groove"]:
            shoulder = (p["width"] - p["tire_groove_width"]) / 2
            out.append(Check("shoulder", "Tire groove shoulders",
                             "pass" if shoulder >= 1.5 else "warn" if shoulder >= MIN_WALL else "fail",
                             f"{shoulder:.2f} mm each side retains the tire",
                             "s = (W − w_groove) / 2", "geometric"))
        if p["mounting_holes"]:
            edge = (p["mounting_hole_pcd"] - p["mounting_hole_diameter"]) / 2 - r["bore_r"]
            out.append(Check("hole_edge", "Mounting hole to bore clearance",
                             "pass" if edge >= 1.5 * p["mounting_hole_diameter"] / 2 else "warn",
                             f"{edge:.2f} mm ligament between bore and mounting holes",
                             "e = (PCD − d_hole)/2 − r_bore", "geometric"))
        return out

    def derived(self, p: dict[str, Any]) -> dict[str, Any]:
        circ = math.pi * p["diameter"]
        return {
            "Circumference": f"{circ:.1f} mm",
            "Travel per rev": f"{circ / 1000:.3f} m",
            "Speed @ 100 rpm": f"{circ * 100 / 60000:.3f} m/s",
        }

    def kinematics(self, p):
        return [{"component": c, "origin": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0], "ratio": 1.0}
                for c in ("Wheel", "Tire")]
