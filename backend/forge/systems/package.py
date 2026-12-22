"""The build package: one zip with everything needed to make and check the system.

  assembly.step            the whole system, every solid in place
  parts/<id>.stl, .step    each made part in its own coordinate frame, with its holes (mm)
  print/PRINT_<n>x_<id>.stl  each different printed part, turned the way up it should be printed
  PRINTING.md              how to print each one and what to do to it afterwards (printing.py)
  bom.csv                  what to make and what to buy, with the source of each purchased item
  ASSEMBLY.md              the steps, in an order a person can build in (package.build_order)
  VALIDATION.md            every check with what it rests on, and what was not checked; with the
                           `strength` option, a finite-element check of each made part too
  drawing.pdf              assembly drawing: views with overall size, exploded view with numbered parts
                           (left out, with the reason in REPORT.pdf, when the views take too long);
                           then a dimensioned sheet with a hole table per made part (part_sheets.py)
  REPORT.pdf               the assembly drawing, ASSEMBLY.md and VALIDATION.md as one printable file (sheets.py)
  system.json              the specification, so the system can be opened and changed again
  drive/                   for a machine with motors: the Arduino program that runs it, and its wiring (drive.py)

Every CAD file and PDF is read back before it goes in; the zip is read back before it is returned. All
the text is generated from the build: the steps from the mates and joints, the numbers from the
checks. Nothing in it is written by a language model.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import time
import zipfile
from typing import Any

import numpy as np

from ..report import csv_cell
from . import drive, paint, printing, template_parts, words
from .build import Assembled
from .export import _safe, assembly_step, part_files
from .sheets import sheets
from .validate import running_torque
from .view import bom

BASIS = {"measured": "measured on the CAD solids", "calculated": "calculated (formula below)",
         "estimate": "an estimate", "assumption": "an assumption", "not checked": "NOT CHECKED"}
MARK = {"pass": "PASS", "warn": "WARNING", "fail": "FAIL", "unknown": "NOT CHECKED"}
NOT_COVERED = [
    "Fatigue, vibration, impact and wear.",
    "Whether a part held along its axis only by a printed lip, collar or sleeve stays held under load: the \"Held along the axis\" check finds what stops it, not how strong the stop is.",
    "Tolerances of your printer or machine: holes are drawn at nominal size.",
    "How hard a set screw grips its shaft, and whether it stays tight in plastic: the checks measure where its tip rests.",
    "Whether a tap-drill hole in plastic holds a screw as well as the rule of thumb assumes.",
]


def _motors(built: Assembled) -> int:
    """How many motors the design has: its purchased parts that give a torque curve, or the duty's one motor."""
    n = len(_curves(built))
    return n if n else 1


def _motor_line(built: Assembled) -> str:
    """What is not checked about the motors. When the drive check compared the running torque from the maker's
    curve (validate._judge_drive), it says so with the same numbers; otherwise only holding torque was compared.
    One motor is "the motor's torque ... it turns ... its driver"; several are "the motors' torque ... they turn"."""
    many = _motors(built) > 1
    own, they, extras = (("motors'", "they turn", "their drivers, wiring and power") if many
                         else ("motor's", "it turns", "its driver, wiring and power"))
    held = next((c for c in built.checks if c["id"] == "arm_hold"), None)
    if held is not None and (held.get("numbers") or {}).get("level_margin") is not None:     # arm.py compared it, standing still
        return f"The {own} torque once {they} (only holding torque is compared, under Holding torque), {extras}."
    if built.resolved.spec.duty is None:
        return (f"The {own} torque: no duty is given for this design, so FORGE compared no torque, holding or "
                f"running, with what the design asks of {'its motors' if many else 'its motor'}. Also {extras}.")
    d = (built.duty or {}).get("drive") or {}
    if d.get("running_torque_nm") is not None and d.get("wheel_rpm") is not None:
        rpm = d["wheel_rpm"]
        # the curve validate._judge_drive read: the one that gives the quoted torque at that speed
        firsts = [c["points"][0][0] for c in _curves(built)
                  if (t := running_torque(c, rpm)) is not None and abs(t / 100 - d["running_torque_nm"]) < 1e-9]
        below = (f"; the curve's first sample is at {firsts[0]:g} rev/min; its value there is used below that speed"
                 if firsts and rpm < firsts[0] else "")
        return (f"The {own} torque once {they}, except at the one speed compared under Drive torque: "
                f"{d['running_torque_nm'] * 100:.1f} N·cm at {words.rpm(rpm)} rev/min, from the maker's curve "
                f"under its stated test conditions (another driver, supply or current setting gives another curve){below}. "
                f"Also {extras}.")
    return f"The {own} torque once {they} (only holding torque is compared), {extras}."


def _curves(built: Assembled) -> list[dict]:
    """The makers' torque-speed curves of the purchased parts in the design."""
    from .library import LIBRARY
    return [LIBRARY[q.hardware].torque_curve for q in built.resolved.spec.parts
            if getattr(q, "hardware", None) in LIBRARY and getattr(LIBRARY[q.hardware], "torque_curve", None)]


def _label(built: Assembled, pid: str) -> str:
    return built.parts[pid].label if pid in built.parts else pid


def _touched(j: dict) -> set[str]:
    """The parts a bolt joint's screw goes through or into (or presses on)."""
    t = {s["part"] for s in j.get("stack", [])} | ({j["into"]} if j.get("into") else set()) | {j["at"].split(".")[0]}
    return t | ({j["press_on"]} if j.get("press_on") else set())


def _placed_on(built: Assembled, p) -> str:
    m = built.mates[p.placed_by]
    return m["a"].split(".")[0] if m["b"].split(".")[0] == p.id else m["b"].split(".")[0]


GAP_TOL_MM = 0.5     # how far a part must reach into the space under a plate, along it and across it, to count as in it
TOUCH_TOL_MM = 0.05  # how near a part's end must be to a plate's face for the plate to rest on it (a hub 0.5 mm short does not)


def _corners(p) -> np.ndarray:
    """The corners of the bounding boxes of a part's solids where they sit, one row each."""
    out = []
    for c in p.world:
        b = c.shape.BoundingBox()
        out += [(x, y, z) for x in (b.xmin, b.xmax) for y in (b.ymin, b.ymax) for z in (b.zmin, b.zmax)]
    return np.array(out)


def _span(pts: np.ndarray, d: np.ndarray) -> tuple[float, float]:
    s = pts @ d
    return float(s.min()), float(s.max())


def _overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    return min(a[1], b[1]) - max(a[0], b[0])


def _gap(built: Assembled, p) -> dict | None:
    """For a part placed face to face but held a distance off the part it is placed on (a front plate on spacers,
    placed against the back plate): {n: that face's normal, toward the part; u, v: across it; plane: where the
    part's own face is along n; offset}. None for a part that sits on what it is placed on, or goes on an axis."""
    m = built.mates[p.placed_by]
    if m["kind"] != "against" or float(m.get("offset") or 0) <= GAP_TOL_MM:
        return None
    parent = _placed_on(built, p)
    ref = m["a"] if m["a"].split(".")[0] == parent and m["b"].split(".")[0] == p.id else m["b"]
    q = built.parts[parent]
    f = q.transform @ q.interfaces[ref.split(".", 1)[1]].matrix()
    return {"n": f[:3, 2], "u": f[:3, 0], "v": f[:3, 1], "plane": float(f[:3, 3] @ f[:3, 2]) + float(m["offset"]),
            "offset": float(m["offset"])}


def _shut_in(built: Assembled, c, placing: list, lineage: dict, sub: set[str]) -> tuple[list[str], list[str]]:
    """(the placed parts plate `c` shuts in, the placed parts it rests on), measured on the solids where they sit.
    The space it shuts in runs from its face back to the first part under it in the placement tree that covers
    at least half of it across (the back plate under a front plate on spacers). A part is in that space when its
    box overlaps it by more than GAP_TOL_MM along the normal and across the plate, and the plate rests on it when
    its box ends within TOUCH_TOL_MM of the plate's face. Parts on the plate (`sub`) and under it in the tree are left out. Only
    bounding boxes are compared: a lid on a deep housing, whose box reaches the lid, shuts nothing in here."""
    g = _gap(built, c)
    if g is None:
        return [], []
    cu, cv = _span(_corners(c), g["u"]), _span(_corners(c), g["v"])
    area = (cu[1] - cu[0]) * (cv[1] - cv[0])
    floor = g["plane"] - g["offset"]
    for a in sorted(lineage[c.id] - {c.id}, key=lambda a: -built.parts[a].order):     # nearest first
        pts = _corners(built.parts[a])
        cover = max(0.0, _overlap(_span(pts, g["u"]), cu)) * max(0.0, _overlap(_span(pts, g["v"]), cv))
        if area > 0 and cover >= 0.5 * area:
            floor = _span(pts, g["n"])[1]
            break
    inside, rests = [], []
    for p in placing:
        if p.id in sub or p.id in lineage[c.id]:
            continue
        pts = _corners(p)
        if min(_overlap(_span(pts, g["u"]), cu), _overlap(_span(pts, g["v"]), cv)) <= GAP_TOL_MM:
            continue
        along = _span(pts, g["n"])
        if _overlap(along, (floor, g["plane"])) > GAP_TOL_MM:
            inside.append(p.id)
        if abs(along[1] - g["plane"]) <= TOUCH_TOL_MM:
            rests.append(p.id)
    return inside, rests


def _tree(built: Assembled) -> tuple[list, dict[str, str], dict[str, set[str]]]:
    """(the placed parts in placement order, {part: the part it is placed on}, {part: it and every part under it})."""
    placing = sorted((p for p in built.parts.values() if p.placed_by is not None), key=lambda p: p.order)
    parent = {p.id: _placed_on(built, p) for p in placing}

    def line(pid: str) -> set[str]:                 # pid and every part it stands on, down to the grounded one
        out = {pid}
        while pid in parent:
            pid = parent[pid]
            out.add(pid)
        return out

    return placing, parent, {p.id: line(p.id) for p in placing}


def needs(built: Assembled) -> tuple[dict[str, set[str]], dict[str, str], list[str]]:
    """({placed part: the parts that have to be on before it}, {part id: the closing part it goes into first}, the
    closing parts). Placement order follows the mates, and it is not always buildable: a front
    plate placed on the back plate early would shut in the shaft, the gears and the spacers behind it. What a
    plate shuts in is measured on the solids (_shut_in), not read from how many screws hold it. A plate that
    shuts in a part placed after it is a closing part: it goes on after everything it shuts in, and the parts
    placed on it (a bearing pressed into it, a plate on it and what is on that) go into it just before, off the
    machine; each such part goes into the nearest closing part under it in the placement tree. Everything else
    keeps placement order, which already puts each part after the part it goes on."""
    placing, parent, lineage = _tree(built)
    ids = [p.id for p in placing]
    sub = {c: {p for p in ids if c in lineage[p]} for c in ids}             # c and every part placed on it
    inside = {p.id: _shut_in(built, p, placing, lineage, sub[p.id])[0] for p in placing}
    closing = [p.id for p in placing if any(built.parts[e].order > p.order for e in inside[p.id])]
    into: dict[str, str] = {}
    for pid in ids:
        k = next((a for a in sorted(lineage[pid] - {pid}, key=lambda a: -built.parts[a].order) if a in closing), None)
        if k is not None:
            into[pid] = k
    before: dict[str, set[str]] = {p: set() for p in ids}                  # what has to be in before each part
    for pid in ids:
        if parent[pid] in before and parent[pid] not in closing:            # on a closing part: fitted to it in the hand
            before[pid].add(parent[pid])
        if pid in into:
            before[into[pid]].add(pid)
    for c in closing:
        for e in inside[c]:
            for d in sub[c]:
                before[d].add(e)
    return before, into, closing


def build_order(built: Assembled, extra: dict[str, set[str]] | None = None) -> tuple[list, dict[str, str], list[str]]:
    """(the placed parts in the order a person can put them together, {part id: the closing part it goes
    into first}, the closing parts): placement order as far as `needs` allows it. `extra`: more parts that have
    to be on before a part, when guide.py found that a screw or a part could not get in otherwise."""
    before, into, closing = needs(built)
    before = {p: b | (extra or {}).get(p, set()) for p, b in before.items()}
    rank = {p: built.parts[p].order for p in before}
    left, order = set(before), []
    while left:
        ready = [p for p in left if not (before[p] & left)]
        pid = min(ready or left, key=rank.get)          # a loop (two plates each shutting in what is on the other): placement order
        left.discard(pid)
        order.append(built.parts[pid])
    return order, into, [p.id for p in order if p.id in closing]


# what a template needs bought with a made part, an enclosure lid's screws among it, is listed by template_parts, the parts
# list (view.bom) included: these names stay here for what reads them from the package
SCREW_SOURCE, LID_GAP, lid_screws = template_parts.SCREW_SOURCE, template_parts.LID_GAP, template_parts.lid_screws


def rows_with_lid_screws(built: Assembled, rows: list[dict]) -> list[dict]:
    """The bill of materials with the screws enclosure lids take (lid_screws): on the line of the same screw when there is one.
    view.bom lists them itself now; rows that hold them already are only numbered again."""
    rows = [dict(r) for r in rows]
    for ls in lid_screws(built):
        r = ls["row"]
        if any(r["ids"][0] in x["ids"] for x in rows):
            continue
        have = next((x for x in rows if x["process"] == "Purchased" and x["part"] == r["part"] and x["source"] == r["source"]), None)
        if have is None:
            rows.append(dict(r))
        else:
            have["qty"] += r["qty"]
    for i, r in enumerate(rows, 1):
        r["item"] = i
    return rows


def steps(built: Assembled) -> list[dict]:
    """Assembly steps in build order (build_order). Each mate that placed a part is a step; the screws
    and openings that belong to the placed part follow it, once every part they pass through is in.
    Returns [{n, text, screws: [...]}]."""
    out: list[dict] = []
    done = {next(p.id for p in built.parts.values() if p.placed_by is None)}
    used: set[int] = set()
    order, into, _ = build_order(built)
    placing, _, lineage = _tree(built)
    for p in order:
        m = built.mates[p.placed_by]
        other = _placed_on(built, p)
        how = "against" if m["kind"] == "against" else "onto"
        put = f"put {p.label} ({p.id}) {how} {_label(built, other)} ({other})"
        if (g := _gap(built, p)) is not None:
            # held off the part it is placed on: say what it really sits on (the spacers), and how far off that part it is
            rests = _shut_in(built, p, placing, lineage, {q for q in lineage if p.id in lineage[q]})[1]
            names = [f"{_label(built, r)} ({r})" for r in rests]
            on = (", ".join(names[:-1]) + " and " + names[-1]) if len(names) > 1 else "".join(names)
            put = (f"put {p.label} ({p.id}) on {on}, {g['offset']:g} mm off {_label(built, other)} ({other})" if rests
                   else f"put {p.label} ({p.id}) {g['offset']:g} mm off {_label(built, other)} ({other}), facing it")
        text = f"{m['title'] or 'Place ' + p.label}: {put}."
        if p.id in into:
            text += f" Do this before {_label(built, into[p.id])} goes on."
        done.add(p.id)
        screws = []
        for i, j in enumerate(built.joints):
            if i in used or j["kind"] != "bolt" or not j.get("screw"):
                continue
            if _touched(j) <= done:
                used.add(i)
                screws.append({"title": j["title"], "screw": j["screw"],
                               "into": _label(built, j["into"]) if j.get("into") else _label(built, j["at"].split(".")[0]),
                               "press_on": _label(built, j["press_on"]) if j.get("press_on") else None,
                               "key_mm": j.get("key_mm"), "key_reach_mm": j.get("key_reach_mm"), "key_blocked_by": j.get("key_blocked_by") or [], "former_blocked_by": j.get("former_blocked_by") or [], "self_tapping_hole_mm": j.get("tap_drill_mm") if j.get("into") else None})
        out.append({"n": len(out) + 1, "text": text, "screws": screws})
    for ls in lid_screws(built):                     # last: what goes into the box goes in before its lid
        out.append({"n": len(out) + 1, "screws": [], "text":
                    f"Put the lid on {ls['label']} ({ls['part']}), its lip inside the walls, and drive the {ls['qty']} {ls['row']['part']} screws "
                    f"through the lid's Ø{ls['hole_mm']:g} mm holes into the Ø{ls['pilot_mm']:g} mm pilot holes in the bosses, "
                    f"{ls['engagement_mm']:g} mm deep into each. "
                    + (f"Drive them in slowly so they cut their own thread ({ls['size']} self-tapping screws for plastics of the same length do "
                       f"too), and stop as soon as the lid is snug: the thread in plastic strips." if ls["printed"] else
                       f"Tap the pilot holes {ls['size']} first: Ø{ls['pilot_mm']:g} mm is the {ls['size']} tap drill.")
                    + ("" if ls["meets_minimum"] else f" The bosses are too short for 1.5 × {ls['size'][1:]} mm of thread: "
                       "this is the longest screw that fits, and it holds less.")})
    return out


def _assembly_md(built: Assembled, rows: list[dict]) -> str:
    closing = build_order(built)[2]
    L = [f"# {built.resolved.spec.name}: assembly", "",
         "Generated by FORGE from the system's mates and joints, in the order the parts are placed"
         + (", except that a part that shuts others in (" + ", ".join(_label(built, c) for c in closing)
            + ") goes on after everything it shuts in, with what goes into it." if closing else "."), "",
         "## Before you start", ""]
    for r in rows:
        L.append(f"- {r['qty']} × {r['part']}" + (f" (buy; dimensions per {r['source']})" if r["process"] == "Purchased"
                                                   else f" ({r['process']}, {r['material']}; "
                                                        f"{'files in print/, see PRINTING.md' if r['process'] == '3D print' else 'files in parts/'})"))
    tap = sorted({j["tap_drill_mm"] for j in built.joints if j.get("into") and j.get("tap_drill_mm")})
    if tap:
        L += ["", "Screws that go into a made part thread into a plain hole of Ø"
              + ", Ø".join(f"{t:g}" for t in tap) + " mm: drive them in slowly so they cut their own thread, "
              "or tap the hole first."
              + (" A set screw does not cut its own: cut that thread before the shaft goes in (see PRINTING.md for printed parts)."
                 if any(j.get("press_on") for j in built.joints) else "")]
    L += ["", "## Steps", ""]
    for s in steps(built):
        L.append(f"{s['n']}. {s['text']}")
        for b in s["screws"]:
            L.append(f"   - {b['title']}: one {b['screw']} into {b['into']}" + (
                f", tightened with a {b['key_mm']:g} mm hex key "
                + ("(" + (f"fit {' and '.join(b['former_blocked_by'])} only after the thread is cut; " if b["former_blocked_by"] else "")
                   + (f"take off {' and '.join(b['key_blocked_by'])} first, since {'it is' if len(b['key_blocked_by']) == 1 else 'they are'} in the way, "
                          "and put it back afterwards; " if b["key_blocked_by"] else "")
                   + f"put it in straight through the hole in the rim; its long arm must be longer than "
                     f"{math.ceil(b['key_reach_mm'] * 10 - 1e-6) / 10:.1f} mm) " if b["key_reach_mm"] else "")
                + f"until its tip presses on the shaft of {b['press_on']}. "
                "Plastic gives way under a screw over time: tighten it again after the first run." if b["press_on"] else "."))
    L += ["", "## Check when it is together", ""]
    for c in built.checks:
        if c["id"] == "ground" and c["status"] == "pass":
            L.append("- Stand it on a flat surface: " + c["detail"])
    if any(c["id"] == "interference" and c["status"] == "pass" for c in built.checks):
        inter, k = built.interference, built.interference.get("threaded", 0)
        L.append(f"- Turn the moving parts by hand: nothing should rub. FORGE's interference check found no overlap among the "
                 f"{inter['pairs_checked']} pair{'s' if inter['pairs_checked'] != 1 else ''} of solids it checked"
                 + (f"; the {k} pair{'s' if k != 1 else ''} of a screw and the part its thread cuts into "
                    f"{'are' if k != 1 else 'is'} left out of that check, since the thread cuts into the tap-drill hole's wall "
                    "by design (see Fasteners in VALIDATION.md). Each of those screws is still checked against every other part."
                    if k else "."))
    else:
        L.append("- Turn the moving parts by hand: nothing should rub.")
    return "\n".join(L) + "\n"


STRENGTH_BUDGET_S = 120.0   # most time the strength checks of one package may take; parts left over are listed


def strength_checks(built: Assembled, options: dict | None, budget_s: float = STRENGTH_BUDGET_S) -> dict | None:
    """The strength check (strength.check) of each made part asked for, for the package. None when
    the option is off. `options`: {parts: "all" | [part ids], load_factor, target_sf, quality}.
    A part that is not reached inside `budget_s` is listed as not checked, with that reason: the
    package is never held back and never reports a part it did not analyse as checked."""
    from . import strength

    if not options:
        return None
    made = [p.id for p in built.parts.values() if p.kind == "made"]
    asked = options.get("parts") or "all"
    ids = made if asked == "all" else [str(i) for i in asked]
    # the grounded part costs several solves (strength.base_case): it goes last, so it never uses up the
    # budget before the cheaper parts have had their turn
    spec = built.resolved.spec
    ground = spec.ground or spec.parts[0].id
    ids = [i for i in ids if i != ground] + [i for i in ids if i == ground]
    lf = float(options.get("load_factor") or strength.LOAD_FACTOR)
    sf = float(options.get("target_sf") or strength.TARGET_SF)
    quality = str(options.get("quality") or "normal")
    t0, rows = time.monotonic(), []
    for pid in ids:
        if time.monotonic() - t0 > budget_s:
            part = built.parts.get(pid)
            rows.append({"id": f"strength:{pid}", "title": f"Strength of {part.label if part else pid}", "part": pid,
                         "status": "unknown", "basis": "not checked", "gate": False,
                         "detail": f"Not checked: the {budget_s:.0f} s allowed for the strength checks of one package "
                                   "ran out before this part's turn. Check it by itself."})
            continue
        rows.append(strength.check(built, pid, lf, sf, quality))
    return {"load_factor": lf, "target_sf": sf, "quality": quality, "seconds": round(time.monotonic() - t0, 1),
            "checks": rows, "not_asked": [built.parts[i].label for i in made if i not in ids]}


def _strength_md(st: dict | None) -> tuple[list[str], list[str]]:
    """(the "Strength under load" section, the lines it adds to "Not checked by FORGE")."""
    head = ["## Strength under load", ""]
    if st is None:
        return (head + ["Strength was not run for this package. FORGE can analyse each made part with finite elements "
                        "under the loads the system puts on it; this package was exported without that option, so "
                        "nothing here says whether any part is strong enough.", ""],
                ["Strength of the parts under load: not run for this package (see Strength under load)."])
    done = [c for c in st["checks"] if c["status"] != "unknown"]
    left = [c for c in st["checks"] if c["status"] == "unknown"]
    L = head + [f"A finite-element check of {len(st['checks'])} made part{'s' if len(st['checks']) != 1 else ''}, each "
                f"by itself, under loads derived from the system at {st['load_factor']:g} × the static loads; a safety "
                f"factor of {st['target_sf']:g} is asked. {len(done)} analysed, {len(left)} not checked. "
                f"Mesh quality: {st['quality']}.", ""]
    from .strength import governing

    def rests(r: dict, which: str) -> str:   # marks the stress the status rests on
        return " (the status rests on this)" if (which == "peak") == governing(r, "pass")[1].startswith("peak") else ""

    for c in done:
        r = c["results"]
        gov, gm = governing(r, c["status"])
        L += [f"### {c['title']}: {MARK.get(c['status'], c['status'])}", "", f"Basis: {BASIS.get(c['basis'], c['basis'])}.", "",
              c["detail"], "",
              f"- Stress, 99th percentile von Mises{rests(r, 'p99')}: {r['p99_von_mises_mpa']:.2f} MPa",
              f"- Stress at the single highest point{rests(r, 'peak')}: {r['max_von_mises_mpa']:.2f} MPa",
              f"- Strength ({r['strength_kind']}, {r['material']}): {r['strength_mpa']:g} MPa",
              f"- Safety factor the status rests on: {gov:.1f}, the {gm}; {r['target_sf']:g} asked",
              f"- Safety factor, 99th percentile: {r['safety_factor_p99']:.1f}; at the single highest point: {r['safety_factor']:.1f}",
              f"- Largest movement: {r['max_displacement_mm']:.3f} mm",
              f"- Mesh: {r['mesh'].get('elements', '?')} elements of about {r['mesh']['size_mm']:g} mm; reactions "
              f"balance the loads to {100 * r['equilibrium_error']:.2f} %", "",
              f"Method: `{c['formula']}`", "", "Assumptions:"] + [f"- {a}" for a in c.get("assumptions", [])] + [""]
    if left:
        L += ["### Not checked", "", "No strength result exists for these parts. The reason is given for each; none of "
              "them is a pass.", ""] + [f"- {c['title'].removeprefix('Strength of ')} ({c['part']}): "
                                        f"{c['detail'].removeprefix('Not checked: ')}" for c in left] + [""]
    not_covered = ["Strength under driving, braking, impact and repeated loads: the strength checks are for static "
                   "loads times a load factor."]
    if left:
        not_covered.insert(0, f"Strength of {len(left)} of the {len(st['checks'])} parts the strength check was asked "
                              "for (listed under Strength under load, Not checked), and of every purchased part and screw.")
    else:
        not_covered.insert(0, "Strength of the purchased parts and the screws.")
    if st["not_asked"]:
        not_covered.insert(0, "Strength of the made parts the strength check was not asked for: "
                              + ", ".join(st["not_asked"]) + ".")
    return L, not_covered


def _plain_md(md: str) -> str:
    """A .md file of the package in which names and titles stay text for a Markdown viewer: no HTML tag, no
    link behind other words, no heading inside a list item. FORGE's own text has none of these. (A name
    is one line, see spec.Line, and the PDFs are drawn from the text before this.)"""
    md = re.sub(r"(?<!\\)\]\(", "] (", re.sub(r"<(?=[A-Za-z/!?])", "&lt;", md))   # "\](" is no link already
    return re.sub(r"(?m)^(\s*(?:\d+\.|-) +)(?=#+ )", r"\1\\", md)


_MD_SPECIAL = re.compile(r"([\\`*_\[\]|~])|&(?=#?\w+;)")
_CODE_SPAN = r"`[^`\n]*`"   # FORGE's own `formula` and `file` spans: Markdown shows them as they are


def _escape_name(n: str) -> str:
    return _MD_SPECIAL.sub(lambda m: "\\" + m[0], n)


def _literal_names(md: str, built: Assembled) -> str:
    """The .md text with each name and title the spec supplies (system name, part names, mate and joint
    titles) backslash-escaped where Markdown would read it, so a viewer shows "*Sample*" as typed and not
    in italics, "A &amp; B" not as "A & B", and a "|" can't split a table cell (Codex injection review,
    2026-12-11). Only the characters Markdown reads are escaped, so the name reads the same. Text inside
    FORGE's own code spans is left as it is: a viewer shows a span literally, backslashes included, and
    a name that is a backtick must not escape the span's own delimiters (Codex branch review,
    2026-12-11). One pass, longest first, so an escaped name is never escaped again. The PDFs are drawn
    from the text before this, and system.json keeps the names as they are."""
    sp = built.resolved.spec
    names = {sp.name, *(p.label for p in built.parts.values()), *(p.name or "" for p in sp.parts),
             *(m.title for m in sp.mates), *(j.title for j in sp.joints)}
    names = sorted((n for n in names if n and _MD_SPECIAL.search(n)), key=len, reverse=True)
    if not names:
        return md
    rx = re.compile(f"({_CODE_SPAN})|" + "|".join(map(re.escape, names)))
    return rx.sub(lambda m: m[0] if m[1] else _escape_name(m[0]), md)


def _package_md(md: str, built: Assembled) -> str:
    """A .md file as it goes into the package: names literal (_literal_names), then _plain_md."""
    return _plain_md(_literal_names(md, built))


def _validation_md(built: Assembled, st: dict | None = None) -> str:
    L = [f"# {built.resolved.spec.name}: validation report", "",
         "Each result says what it rests on. Measured: read from the CAD solids. Calculated: a formula over measured "
         "values and the listed assumptions. Not checked: FORGE did not do it, and says why.", ""]
    for c in built.checks:
        L += [f"## {c['title']}: {MARK.get(c['status'], c['status'])}", "", f"Basis: {BASIS.get(c['basis'], c['basis'])}.", "",
              c["detail"].lstrip("# "), ""]      # it can begin with a joint's title
        if c.get("formula"):
            L += [f"Formula: `{c['formula']}`", ""]
        if c.get("assumptions"):
            L += ["Assumptions:"] + [f"- {a}" for a in c["assumptions"]] + [""]
    m = built.mass
    L += ["## Mass", "", f"{m['made_g']:.1f} g. {m['note']}", ""]
    if m["center_of_gravity"]:
        L += ["Centre of gravity (mm, system coordinates): " + ", ".join(f"{round(v, 1) + 0.0:.1f}" for v in m["center_of_gravity"]), ""]
    L += ["## Size", "", " × ".join(f"{v:.1f}" for v in built.bbox["size"]) + " mm (exact geometry).", "",
          ""]
    section, uncovered = _strength_md(st)
    L += section + ["## Not checked by FORGE", ""] + [f"- {t}" for t in uncovered + [_motor_line(built)] + NOT_COVERED]
    L += ["", "This design has not been built or tested physically."]
    return "\n".join(L) + "\n"


def _bom_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["item", "qty", "part", "make_or_buy", "material", "mass_each_g", "source_of_dimensions", "part_ids"])
    for r in rows:
        w.writerow([csv_cell(v) for v in (
            r["item"], r["qty"], r["part"], r["process"], "" if r["process"] == "Purchased" else paint.text(r["material"], r.get("color")),
            "" if r["mass_g"] is None else f"{r['mass_g']:.2f}", r["source"] or "", " ".join(r["ids"]))])
    return buf.getvalue()


def build_package(built: Assembled, strength: dict | None = None, bed: tuple | None = None) -> tuple[bytes, dict, str]:
    """(zip bytes, report, file name). The report lists every file with its read-back result;
    `ok` is false when any CAD file or PDF failed its read-back or the zip does not read back whole.

    `strength` (off by default: each analysed part takes seconds): {parts: "all" | [ids],
    load_factor, target_sf, quality}. VALIDATION.md then holds a strength result per part, and the
    report a `strength` entry. A strength result never changes `ok`: that is about the files.

    `bed`: the printer's bed and height in mm, for PRINTING.md (default printing.BED)."""
    rows = bom(built)
    st = strength_checks(built, strength)
    from .strength import governing as strength_governing
    files: list[tuple[str, bytes, dict | None]] = []
    data, rep = assembly_step(built)
    files.append(("assembly.step", data, rep))
    for fmt in ("stl", "step"):
        for f in part_files(built, fmt):
            files.append((f"parts/{f['filename']}", f["data"], f["report"]))
    assembly_md, validation_md = _assembly_md(built, rows), _validation_md(built, st)
    pdfs, sheets_report = sheets(built, rows, assembly_md, validation_md)
    files += pdfs
    print_files, print_report = printing.section(built, bed)
    files += print_files
    files += [("bom.csv", _bom_csv(rows).encode(), None),
              ("ASSEMBLY.md", assembly_md.encode(), None),
              ("VALIDATION.md", validation_md.encode(), None),
              ("system.json", json.dumps(built.resolved.canonical(), indent=1).encode(), None)]
    files = [(n, _package_md(b.decode(), built).encode() if n.endswith(".md") else b, r) for n, b, r in files]
    for n, b in drive.package_files(built):      # the text the page shows, in which a name is text for a Markdown viewer too
        files.append((n, _package_md(b.decode(), built).encode() if n.endswith(".md") else b, None))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, blob, _ in files:
            z.writestr(name, blob)
    out = buf.getvalue()
    with zipfile.ZipFile(io.BytesIO(out)) as z:   # read it back: every file present, whole and the same size
        whole = z.testzip() is None and {i.filename: i.file_size for i in z.infolist()} == {n: len(b) for n, b, _ in files}
    report = {"format": "zip", "bytes": len(out), "zip_reads_back": whole,
              "files": [{"name": n, "bytes": len(b), "verified": None if r is None else bool(r["ok"])} for n, b, r in files],
              "sheets": sheets_report, "print": print_report,
              "checks": {c["id"]: c["status"] for c in built.checks},
              "strength": None if st is None else {
                  "seconds": st["seconds"], "load_factor": st["load_factor"], "target_sf": st["target_sf"],
                  "quality": st["quality"], "parts": {c["part"]: c["status"] for c in st["checks"]},
                  # each part's verdict where the card can show it: the safety factor the status rests on (None
                  # for a part with no result) and, for one not checked, why
                  "results": {c["part"]: {
                      "label": c["title"].removeprefix("Strength of "), "status": c["status"],
                      "safety_factor": None if c["status"] == "unknown" else strength_governing(c["results"], c["status"])[0],
                      "target_sf": st["target_sf"],
                      "why": c["detail"].removeprefix("Not checked: ") if c["status"] == "unknown" else None}
                      for c in st["checks"]}},
              "ok": whole and all(r["ok"] for _, _, r in files if r is not None)}
    return out, report, _safe(built.resolved.spec.name).lower() + "_build_package.zip"


def package_file(raw: Any, strength: dict | None = None) -> tuple[bytes, dict, str]:
    """The worker job `system_package`: build the system, then its package with strength checks."""
    from .view import _assemble

    return build_package(_assemble(raw), strength)
