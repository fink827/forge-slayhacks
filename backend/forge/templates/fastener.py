"""Threaded fasteners: hex bolt, threaded rod / stud and hex nut, in ISO metric coarse and fine
pitches and Unified inch sizes (UNC / UNF). Head and nut proportions come from the tables in
forge.threads (ISO 4014 / 4017 / 4032, ISO 8765 / 8676 / 8673, ASME B18.2.1 / B18.2.2). Threads are real
helical B-rep geometry."""
from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING, Any

import cadquery as cq

from ..threads import (ISO_COARSE, ISO_FINE, SIMPLIFIED_NOTE, SIZES, chamfered_rod, countersink_cones, find_size, iso, simplified_rod, stress_area_k, tap_cutter,
                       max_thread_mm, mesh_splits, thread_dims, turns_error)
from .base import Check, Component, FeatureNode, History, Param, Template

if TYPE_CHECKING:
    from ..parsing import ParseContext


class ThreadedFastenerTemplate(Template):
    id = "threaded_fastener"
    name = "Threaded Fastener (bolt / rod / nut)"
    category = "Hardware"
    description = (
        "Hex bolt, threaded rod or hex nut with real helical threads (60° basic profile): ISO metric "
        "coarse and fine pitches (M8, M8×1) and Unified inch sizes (1/4-20 UNC, 1/4-28 UNF), sized "
        "from the ISO and ASME tables, with a radial print clearance so printed bolts and nuts mate."
    )
    keywords = ("bolt", "hex bolt", "threaded rod", "all-thread", "all thread", "stud", "nut", "hex nut",
                "machine screw", "fastener")
    primary_length = "length"  # bolts and rods; ignored for nuts
    default_material = "petg"
    example_prompt = "Make an M8 x 30 hex bolt with a matching nut-friendly 0.15 mm print clearance."
    params = (
        Param("kind", "Kind", "enum", "hex_bolt", group="Type",
              description="Hex bolt, fully threaded rod/stud, or hex nut",
              options=("hex_bolt", "threaded_rod", "hex_nut")),
        Param("size", "Thread size", "enum", "m8", group="Thread",
              description="ISO coarse (m8), ISO fine (m8x1) or Unified inch (1/4_20_unc)", options=SIZES),
        Param("length", "Length", "float", 30.0, 2, 500, "mm", "Body",
              "Bolt: under-head length; rod: overall length (ignored for nuts)",
              aliases=("length", "long")),
        Param("thread_length", "Thread length", "float", 0.0, 0, 500, "mm", "Thread",
              "Bolt only: threaded length from the tip (0 = fully threaded)"),
        Param("clearance", "Print clearance", "float", 0.15, 0, 0.6, "mm", "Thread",
              "Radial: bolts shrink, nuts grow by this much (0 = nominal size)",
              aliases=("clearance", "tolerance")),
        Param("lead_chamfer", "Lead-in chamfers", "bool", True, group="Thread",
              description="45° chamfer at thread starts (bolt tip / nut countersinks)"),
    )

    def parse_text(self, ctx: ParseContext) -> str:
        """Fine-pitch and inch sizes: 'M8x1 bolt', 'M10 x 1.25 nut', '1/4-20 bolt', '3/8-24 UNF'.
        Coarse metric sizes ('M8 x 30') are read by the generic fastener rule afterwards."""
        hit = find_size(ctx.text)
        # "an M10 x 1.25 inch long bolt": a pitch-sized number with an inch or cm unit is a length, not the fine pitch
        # (read below with its unit); "M10x1.25 mm" stays a pitch
        if hit and hit[0].startswith("m") and re.match(r"\s*(?:inch(?:es)?\b|in\b\.?(?=\s*(?:long\b|length\b|,|$))|\"|cm\b)",
                                                        ctx.text[hit[1].end():]):
            hit = None
        # "M8x1.25 bolt 40 mm long", "M6 x 1 nut", "M12x1.75x60": a coarse thread written with its pitch, as on a
        # drawing. The generic rule reads "M8 x N" as diameter × length, so the pitch became a length too short to
        # build; written without spaces the size was not read at all, and an M10x1.5 came out as the default M8.
        # A length equal to the pitch is never a bolt (the shortest is three pitches), so nothing is lost.
        # A second number with its own unit or "long" is a length ("an M8x1.25 inch long bolt" is 31.75 mm long).
        m = None if hit else re.search(r"\bm(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)(?![\d.])(?!\s*(?:mm\b|in\b|inch|\"|long\b|cm\b))", ctx.text)
        if m and ISO_COARSE.get(f"M{m.group(1)}", {}).get("P") == float(m.group(2)):
            ctx.text = ctx.text.replace(m.group(0), f"m{m.group(1)} ", 1)
        # ... and read here with its unit: the generic rule ends a size at a word boundary, so "an M10x1.5 inch long
        # bolt" kept the default M8, and "M10 x 1.5 inch" took 1.5 as millimetres ("in" only as a unit: "M8 x 30 in
        # stainless" is 30 mm)
        ln = None if hit else re.search(r"\bm(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)\s*(mm\b|cm\b|inch(?:es)?\b|in\b\.?(?=\s*(?:long\b|length\b|,|$))|\")", ctx.text)
        if ln and f"m{ln.group(1)}" in SIZES:
            unit = ln.group(3)
            ctx.set("size", f"m{ln.group(1)}")
            ctx.set("length", float(ln.group(2)) * (25.4 if unit.startswith("in") or unit == '"' else 10.0 if unit == "cm" else 1.0))
            # the size stays in the text, so "M10 x 2 inches long fine thread" still finds its fine pitch below
            ctx.text = ctx.text.replace(ln.group(0), f" m{ln.group(1)} ", 1)
        fine = re.search(r"\bm(\d+)\b(?:(?!\bm\d).){0,30}?\bfine(?:\s+(?:thread|pitch))?\b"
                         r"|\bfine(?:\s+(?:thread|pitch))?\s+m(\d+)\b", ctx.text)
        if not hit and fine:  # "M8 fine thread bolt": the size's usual ISO fine pitch (the first in ISO_FINE)
            n = fine.group(1) or fine.group(2)
            label = next((k for k in ISO_FINE if k.lower().startswith(f"m{n}x")), None)
            if label:
                ctx.set("size", label.lower(), f"“Fine” M{n}: used M{n}×{ISO_FINE[label]:g}, its usual ISO fine pitch.")
                ctx.text = re.sub(rf"\bm{n}\b", " ", ctx.text, count=1).replace("fine", " ", 1)
        if not hit and not re.search(r"\bm\d", ctx.text):
            # "1/4 inch bolt", "bolt 3/8 inch, 50 mm": an inch diameter without a thread count is the
            # coarse (UNC) thread of that size, or the fine one when the request says fine or UNF
            inch = {"0.25": "1/4", "0.3125": "5/16", "0.375": "3/8", "0.5": "1/2"}
            num = "(" + "|".join(re.escape(k) for k in inch) + r")\s*(?:inch(?:es)?|in\b|\")"
            noun = r"(?:hex\s+)?(?:bolt|nut|screw|stud|rod|thread)"
            m = (re.search(rf"(?<![\d.]){num}\s*(?:diameter\s+|dia\.?\s+)?(?:(?:unc|unf|coarse|fine|threaded)\s+)*{noun}", ctx.text)
                 or re.search(rf"{noun}s?\s*,?\s*(?:of\s+)?(?<![\d.]){num}(?!\s*(?:long|length|of\s+thread))", ctx.text))
            if m:
                d = inch[m.group(1)]
                fine_in = bool(re.search(r"\bunf\b|\bfine\b", ctx.text))
                key = next(k for k in self.param("size").options if k.startswith(d + "_") and k.endswith("unf" if fine_in else "unc"))
                tpi = key.split("_")[1]
                ctx.set("size", key, f"Read {d} inch as the thread size: {d}-{tpi} {'UNF (fine)' if fine_in else 'UNC (coarse)'}.")
                ctx.text = ctx.text.replace(m.group(0), re.sub(rf"{num}", " ", m.group(0), count=1), 1)
        if re.search(r"\bscrews?\b", ctx.text) and ctx.action == "create" and "kind" not in ctx.updates:
            ctx.assumptions.append("FORGE makes hex-head bolts; a socket or pan head isn't available, so this has a hex head.")
        if hit:
            key, m = hit
            ctx.set("size", key)
            rest = ctx.text[m.end():]
            ln = re.match(r"\s*x\s*(\d+(?:\.\d+)?)\s*(mm|in(?:ch(?:es)?)?\b|\")?", rest)  # "M8x1x30", "1/4-20 x 1 inch"
            ctx.consume(m)
            if ln:
                unit = ln.group(2) or ("in" if iso(key)["inch"] else "mm")
                ctx.set("length", float(ln.group(1)) * (25.4 if unit.startswith("in") or unit == '"' else 1.0))
                ctx.text = ctx.text.replace(ln.group(0), " ", 1)
            elif "length" not in ctx.updates:  # "M8x1 hex bolt, 25 mm", "M24x2 bolt 80mm", "M20x1.5 threaded rod 60 mm"
                ln = ctx.find(r"(?:bolt|rod|screw|stud)s?\s*,?\s*(\d+(?:\.\d+)?)\s*(mm|in(?:ch(?:es)?)?\b|\")(?!\s*(?:of\s+)?thread)")
                if ln:
                    ctx.set("length", float(ln.group(1)) * (25.4 if ln.group(2) != "mm" else 1.0))
                    ctx.text = ctx.text.replace(ln.group(0), ln.group(0).split()[0].rstrip(",") + " ", 1)
        return ctx.text

    @staticmethod
    def _t(p):
        t = iso(p["size"])
        return t, thread_dims(t["d"], t["P"], t["inch"])

    @staticmethod
    def _standard(p, t) -> str:
        """A bolt with a plain shank belongs to another standard than one threaded to its head (the head
        is the same; the thread length is the one asked for, not the standard's)."""
        shank = p["kind"] == "hex_bolt" and 0 < p["thread_length"] < p["length"]
        return t.get("standard_shank", t["standard"]) if shank else t["standard"]

    @staticmethod
    def clearance(p) -> float:
        """Requested radial clearance, capped at h/4 so a printed pair keeps ≥ 50 % engagement."""
        t = iso(p["size"])
        return min(p["clearance"], round(thread_dims(t["d"], t["P"])["depth"] / 4, 3))

    def validate(self, p):
        e = []
        t, _ = self._t(p)
        if p["kind"] == "hex_bolt":
            if p["thread_length"] > p["length"]:
                e.append("Thread length can't exceed the bolt length.")
            if p["thread_length"] and p["thread_length"] < 2 * t["P"]:
                e.append(f"Thread length must be at least two pitches ({2 * t['P']:g} mm).")
        if p["kind"] != "hex_nut" and p["length"] < 3 * t["P"]:
            e.append(f"Length must be at least three pitches ({3 * t['P']:g} mm).")
        if p["kind"] != "hex_nut" and p["length"] > 40 * t["d"]:
            e.append(f"Length over 40 × d ({40 * t['d']:g} mm) isn't supported.")
        elif p["kind"] == "hex_bolt" and (why := turns_error(p["thread_length"] or p["length"], t["P"])):
            e.append(f"The thread is too long: {why}. Set a thread length of at most {max_thread_mm(t['P']):g} mm; "
                     "the rest of the shank stays plain.")
        elif p["kind"] == "threaded_rod" and (why := turns_error(p["length"], t["P"])):
            e.append(f"The rod is too long: {why}. Make it at most {max_thread_mm(t['P']):g} mm long.")
        return e

    def build(self, p: dict[str, Any]) -> list[Component]:
        t, _ = self._t(p)
        d, P, s, c = t["d"], t["P"], t["s"], self.clearance(p)
        hex_d = s / math.cos(math.pi / 6)  # circumscribed diameter of the hex
        h = History()
        a30 = (hex_d / 2 + 0.01 - s / 2 * 0.95) * math.tan(math.radians(30))  # 30° hex corner chamfer rise
        simple = dict(drawing_note=SIMPLIFIED_NOTE, mesh_scale=3.0)
        if p["kind"] == "hex_nut":
            m = t["m"]
            body = cq.Workplane("XY").polygon(6, hex_d).extrude(m)
            ch = (cq.Workplane("XZ").polyline([(0, 0), (s / 2 * 0.95, 0), (hex_d / 2 + 0.01, a30),
                                               (hex_d / 2 + 0.01, m - a30), (s / 2 * 0.95, m), (0, m)]).close()
                  .revolve(360, (0, 0, 0), (0, 1, 0)))
            hexbody = h("Hex body", body.intersect(ch))
            R = d / 2 + c

            def countersink(b):
                if not p["lead_chamfer"]:
                    return b
                for cone in countersink_cones(d, P, c, m, 0.0):  # both faces, past the major Ø
                    b = b.cut(cq.Workplane().add(cone))
                return b

            body = countersink(cq.Workplane().add(hexbody.val().cut(tap_cutter(d, P, -P, m, c, countersink=False))))
            h("Internal thread", body)
            display = countersink(hexbody.cut(cq.Workplane().circle(R).extrude(m + 2).translate((0, 0, -1))))
            return [Component("Nut", body.val().clean(), history=h.steps, wall_exclude=("Internal thread",),
                              display_shape=display.val(), **simple)]

        L = p["length"]
        if p["kind"] == "threaded_rod":
            rod = cq.Workplane().add(chamfered_rod(d, P, L, 0, c, p["lead_chamfer"], p["lead_chamfer"]))
            h("Thread", rod)
            return [Component("Threaded rod", rod.val().clean(), history=h.steps, wall_exclude=("Thread",),
                              display_shape=simplified_rod(d, P, L, 0, c, p["lead_chamfer"], p["lead_chamfer"]),
                              mesh_splits=mesh_splits(L / P), **simple)]

        # hex bolt: head below z = 0 (30° chamfer on its top), shank up to z = L, thread from the tip
        k = t["k"]
        head = cq.Workplane("XY").workplane(offset=-k).polygon(6, hex_d).extrude(k)
        ch = (cq.Workplane("XZ").polyline([(0, -k), (s / 2 * 0.95, -k), (hex_d / 2 + 0.01, -k + a30),
                                           (hex_d / 2 + 0.01, 0), (0, 0)]).close()
              .revolve(360, (0, 0, 0), (0, 1, 0)))
        body = h("Hex head", head.intersect(ch))
        tl = p["thread_length"] or L
        if tl < L:
            shank = cq.Workplane("XY").circle(d / 2 - c).extrude(L - tl + 0.01)
            body = h("Shank", body.union(shank))
        display = body.union(cq.Workplane().add(simplified_rod(d, P, tl, L - tl, c, False, p["lead_chamfer"])))
        thread = chamfered_rod(d, P, tl, L - tl, c, False, p["lead_chamfer"])
        body = h("Thread", body.union(cq.Workplane().add(thread)))
        return [Component("Bolt", body.val().clean(), history=h.steps, wall_exclude=("Thread",),
                          display_shape=display.val().clean(), mesh_splits=mesh_splits(tl / P), **simple)]

    def feature_tree(self, p):
        t, td = self._t(p)
        thr = f"{t['label']}, clearance {self.clearance(p):g} mm"
        if p["kind"] == "hex_nut":
            return [FeatureNode("Hex body", "extrude", f"{t['s']:.4g} mm A/F × {t['m']:.4g} mm ({t['standard'].split(' / ')[-1]})", ["size"]),
                    FeatureNode("Internal thread", "helical cut", thr + (", countersunk both ends" if p["lead_chamfer"] else ""),
                                ["size", "clearance", "lead_chamfer"])]
        if p["kind"] == "threaded_rod":
            return [FeatureNode("Thread", "helical extrude", f"{thr}, {p['length']:g} mm long", ["size", "length", "clearance", "lead_chamfer"])]
        tl = p["thread_length"] or p["length"]
        return [FeatureNode("Hex head", "extrude", f"{t['s']:.4g} mm A/F × {t['k']:.4g} mm ({self._standard(p, t).split(' / ')[1]})", ["size"]),
                FeatureNode("Shank", "extrude", f"Ø{t['d'] - 2 * self.clearance(p):.4g} × {p['length'] - tl:g} mm",
                            ["length", "thread_length"], tl < p["length"]),
                FeatureNode("Thread", "helical extrude", f"{thr}, {tl:g} mm" + (", 45° lead-in" if p["lead_chamfer"] else ""),
                            ["size", "thread_length", "clearance", "lead_chamfer"])]

    def checks(self, p):
        t, td = self._t(p)
        P = t["P"]
        out = [
            Check("pitch", "Printability of the thread",
                  "pass" if P >= 1.0 else "warn" if P >= 0.7 else "fail",
                  f"{P:g} mm pitch, {td['depth']:.2f} mm tooth depth — FDM threads finer than ~1 mm pitch "
                  "print poorly with a 0.4 mm nozzle; use heat-set inserts, a tap/die, or resin/SLS for these",
                  "P, h = 5H/8", "rule"),
            Check("profile", "Thread profile", "info",
                  ("ASME B1.1 basic profile (the same 60° form as ISO 68-1) with a flat root; " if t["inch"] else
                   "ISO 68-1 basic profile with a flat root (real bolts have a rounded root, d₃ = d − 1.2269·P); ")
                  + f"radial clearance {self.clearance(p):g} mm applied"
                  + (f" (requested {p['clearance']:g} mm, capped at h/4 so the threads keep ≥ 50 % engagement)"
                     if self.clearance(p) < p["clearance"] else "")
                  + " — a printed bolt and nut of the same size mate",
                  "H = √3/2·P", "geometric"),
        ]
        if p["kind"] == "hex_nut":
            out.append(Check("engagement", "Thread engagement", "pass" if t["m"] / t["d"] >= 0.8 else "warn",
                             f"nut height m/d = {t['m'] / t['d']:.2f} (standard nuts are about 0.8 to 0.9); plastic nuts strip "
                             "before steel bolts — use ≥ 1.5·d engagement for load-bearing printed joints",
                             "m / d", "rule"))
        else:
            out.append(Check("stress_area", "Tensile stress area", "info",
                             f"A_s = {td['As']:.2f} mm² — tensile capacity ≈ σ_UTS·A_s for a steel bolt. A bolt "
                             "printed upright is pulled across its layers: use the material's layer-bond strength; printed lying "
                             "down the pull runs along them",
                             f"A_s = π/4·(d − {stress_area_k(t['inch'])}·P)²", "estimate"))
        return out

    def derived(self, p):
        t, td = self._t(p)
        return {
            "Thread": f"{t['label']} ({t['series']})",
            "Pitch": f"{t['P']:.4g} mm" + (f" ({t['tpi']} threads per inch)" if t["inch"] else ""),
            "Major Ø": f"{t['d']:.4g} mm (printed: {t['d'] + (2 if p['kind'] == 'hex_nut' else -2) * self.clearance(p):.4g} mm)",
            "Basic minor Ø": f"{td['d1']:.3f} mm",
            "Pitch Ø": f"{td['d2']:.3f} mm",
            "Tensile stress area": f"{td['As']:.2f} mm²",
            "Across flats": f"{t['s']:.4g} mm",
            "Standard": self._standard(p, t),
        }
