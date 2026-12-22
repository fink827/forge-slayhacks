"""Evidence for the features built on 2026-11-10: every number the docs quote, recomputed.

    .venv/bin/python scripts/feature_evidence.py                  # everything (about 6 minutes)
    .venv/bin/python scripts/feature_evidence.py --only fits snap_fit

Writes docs/evidence/features/results.json and a README.md table generated from it. Each group
calls the real code (the same set-ups as the tests) and stores the closed-form value next to
FORGE's, so a reader can see both. The numbers quoted in README.md and the other docs
for these features must come from this file's output.

Groups: vibration, vibration_bracket, vibration_timing, load_cases, supports, assembly, overlap_timing, sheet_metal, snap_fit,
fits, threads, step_import, standoff, hinge. `threads` takes about a minute and
`vibration_bracket` most of another; tests/test_feature_evidence.py imports the cheap ones.
Run times are wall-clock on whatever machine ran the script (recorded under "machine").
"""
from __future__ import annotations

import argparse
import json
import math
import os
import platform
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import cadquery as cq  # noqa: E402

from forge import assembly, dxf, fasteners, fits, importer  # noqa: E402
from forge.engine import build_components, build_design, export_bytes  # noqa: E402
from forge.materials import get_material  # noqa: E402
from forge.spec import default_spec, resolve  # noqa: E402

OUT = os.path.join(os.path.dirname(ROOT), "docs", "evidence", "features")


def _err(got: float, want: float) -> float:
    """Relative error in per cent, rounded for reading."""
    return round((got - want) / want * 100, 3)


def _box(L: float, W: float, H: float, mat: str = "pla") -> dict:
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=L, width=W, height=H)
    s["features"] = []
    s["material"] = mat
    return s


def _faces(spec: dict, pred) -> list[int]:
    _, (c, *_) = build_components(spec)
    return [i for i, f in enumerate(c.shape.Faces()) if pred(f.Center(), f)]


def _ends(spec: dict, L: float) -> tuple[list[int], list[int]]:
    return (_faces(spec, lambda c, f: abs(c.x + L / 2) < 1e-6), _faces(spec, lambda c, f: abs(c.x - L / 2) < 1e-6))


def _bending_hz(beta_l_sq: float, L: float, h: float, mat: str = "pla") -> float:
    """Euler–Bernoulli: f = (βL)² / (2π L²) · √(E I / (ρ A)), I/A = h²/12 for a rectangle."""
    m = get_material(mat)
    E, rho = float(m["e_mpa"]), float(m["density"]) * 1e-9
    return beta_l_sq / (2 * math.pi * L ** 2) * math.sqrt(E * h ** 2 / (12 * rho))


# ----------------------------------------------------------------------------- vibration
def vibration() -> dict:
    """120 × 6 × 4 mm PLA beam: clamped–free and free–free against beam theory."""
    from forge.fea import modal

    L, W, H = 120.0, 6.0, 4.0
    s = _box(L, W, H)
    fix, _ = _ends(s, L)
    canti = modal(s, {"fixtures": fix, "modes": 6})
    f = [m["frequency_hz"] for m in canti["modes"]]
    rows = []
    for name, got, beta, h in (("Clamped–free, 1st bending (thin direction)", f[0], 3.5160, H),
                               ("Clamped–free, 1st bending (wide direction)", f[1], 3.5160, W),
                               ("Clamped–free, 2nd bending (thin direction)", f[2], 22.0345, H)):
        want = _bending_hz(beta, L, h)
        rows.append({"case": name, "forge_hz": round(got, 2), "theory_hz": round(want, 2), "error_pct": _err(got, want),
                     "quality": "normal"})
    free = modal(s, {"fixtures": [], "modes": 4, "quality": "coarse"})
    ff = [m["frequency_hz"] for m in free["modes"]]
    for name, got, h in (("Free–free, 1st bending (thin direction)", ff[0], H), ("Free–free, 1st bending (wide direction)", ff[1], W)):
        want = _bending_hz(22.3733, L, h)
        rows.append({"case": name, "forge_hz": round(got, 2), "theory_hz": round(want, 2), "error_pct": _err(got, want),
                     "quality": "coarse"})
    levels = {}
    for q in ("coarse", "normal", "fine"):
        fq = modal(s, {"fixtures": fix, "modes": 1, "quality": q})["modes"][0]["frequency_hz"]
        levels[q] = {"first_hz": round(fq, 2), "error_pct": _err(fq, _bending_hz(3.5160, L, H))}
    m1, m3 = canti["modes"][0], canti["modes"][2]
    # aluminium against PLA on a shorter cantilever: the ratio should be √((E/ρ)_Al / (E/ρ)_PLA)
    s60 = _box(60, 6, 4)
    fix60, _ = _ends(s60, 60)
    f_pla = modal(s60, {"fixtures": fix60, "modes": 1, "quality": "coarse"})["modes"][0]["frequency_hz"]
    s60["material"] = "al6061"
    f_al = modal(s60, {"fixtures": fix60, "modes": 1, "quality": "coarse"})["modes"][0]["frequency_hz"]
    al, pla = get_material("al6061"), get_material("pla")
    ratio_want = math.sqrt((al["e_mpa"] / al["density"]) / (pla["e_mpa"] / pla["density"]))
    return {
        "beam_mm": [L, W, H], "material": "pla", "modes": rows,
        "effective_mass_pct": {"first_bending": round(m1["effective_mass_fraction"][2] * 100, 2),
                               "second_bending": round(m3["effective_mass_fraction"][2] * 100, 2),
                               "closed_form_first": 61.3, "closed_form_second": 18.8},
        "free_free_max_effective_mass": max(abs(v) for m in free["modes"] for v in m["effective_mass_fraction"]),
        "free_free_rigid_body_modes": free["rigid_body_modes"],
        "material_ratio": {"al_over_pla": round(f_al / f_pla, 4), "sqrt_E_over_rho": round(ratio_want, 4),
                           "error_pct": _err(f_al / f_pla, ratio_want)},
        "mesh_dofs": canti["mesh"]["dofs"], "cantilever_first_by_level": levels,
    }


def vibration_bracket() -> dict:
    """The default bracket's first frequency at the three frequency-mesh levels, and on the
    static analysis's fine mesh (for the comparison the notes make). Slow: about a minute."""
    from forge import fea
    from forge.fea import modal, suggest

    s = default_spec("bracket")
    g = suggest(s)
    out = {}
    for q in ("coarse", "normal", "fine"):
        t = time.time()
        r = modal(s, {"fixtures": g["fixtures"], "quality": q, "modes": 4})
        out[q] = {"first_hz": round(r["modes"][0]["frequency_hz"], 1), "dofs": r["mesh"]["dofs"], "seconds": round(time.time() - t, 1)}
    # the static analysis's fine mesh, used for the frequency analysis only here, for comparison
    saved, saved_limit = fea.MODAL_QUALITY, fea.MODAL_DOF_LIMIT
    try:
        # the app refuses this mesh (over its interactive limit); here the limit is lifted, once
        fea.MODAL_QUALITY = {**saved, "static_fine": fea.QUALITY["fine"]}
        fea.MODAL_DOF_LIMIT = 400_000
        t = time.time()
        r = modal(s, {"fixtures": g["fixtures"], "quality": "static_fine", "modes": 4})
        out["static_fine"] = {"first_hz": round(r["modes"][0]["frequency_hz"], 1), "dofs": r["mesh"]["dofs"],
                              "seconds": round(time.time() - t, 1)}
    except Exception as e:  # noqa: BLE001 — record why, don't invent a number
        out["static_fine"] = {"error": f"{type(e).__name__}: {e}"}
    finally:
        fea.MODAL_QUALITY, fea.MODAL_DOF_LIMIT = saved, saved_limit
    fine = out["fine"]["first_hz"]
    out["normal_above_fine_pct"] = _err(out["normal"]["first_hz"], fine)
    out["coarse_above_fine_pct"] = _err(out["coarse"]["first_hz"], fine)
    if "first_hz" in out["static_fine"]:
        out["normal_above_static_fine_pct"] = _err(out["normal"]["first_hz"], out["static_fine"]["first_hz"])
    out["setup"] = g["description"]
    return out


def vibration_timing() -> dict:
    """Frequency analysis at the normal level, default parts, suggested supports (mesh + solve,
    wall-clock on this machine). The spur gear takes about 40 s."""
    from forge.fea import modal, suggest

    out = {}
    for tid in ("bracket", "mounting_plate", "bearing_housing", "enclosure", "wheel", "timing_pulley", "shaft_coupler", "spur_gear"):
        s = default_spec(tid)
        try:
            g = suggest(s)
            t = time.time()
            r = modal(s, {"fixtures": g["fixtures"], "modes": 6})
            out[tid] = {"seconds": round(time.time() - t, 1), "dofs": r["mesh"]["dofs"], "first_hz": round(r["modes"][0]["frequency_hz"], 1)}
        except Exception as e:  # noqa: BLE001 — record why, don't invent a number
            out[tid] = {"error": f"{type(e).__name__}: {e}"}
    return out


# ----------------------------------------------------------------------------- load cases
def load_cases() -> dict:
    """Default bracket, suggested supports: 50 N down and 25 N sideways (along +Y)."""
    from forge.fea import run_fea, suggest

    s = default_spec("bracket")
    g = suggest(s)
    down = {"faces": g["load_faces"], "force_n": 50, "direction": [0, 0, -1]}
    side = {"faces": g["load_faces"], "force_n": 25, "direction": [0, 1, 0]}
    t = time.time()
    one = run_fea(s, {"fixtures": g["fixtures"], "loads": [down]})
    t_one = time.time() - t
    t = time.time()
    r = run_fea(s, {"fixtures": g["fixtures"], "cases": [{"name": "Down", "loads": [down]}, {"name": "Sideways", "loads": [side]}]})
    t_two = time.time() - t
    cases = [{"name": c["name"], "safety_factor_p99": round(c["results"]["safety_factor_p99"], 3),
              "p99_von_mises_mpa": round(c["results"]["p99_von_mises_mpa"], 3),
              "max_displacement_mm": round(c["results"]["max_displacement_mm"], 4)} for c in r["cases"]]
    return {"setup": g["description"], "cases": cases, "governing": r["envelope"]["governing"],
            "envelope_safety_factor_p99": round(r["envelope"]["safety_factor_p99"], 3),
            "envelope_not_above_any_case": r["envelope"]["safety_factor_p99"] <= min(c["results"]["safety_factor_p99"] for c in r["cases"]) + 1e-12,
            "single_down_equals_case": abs(one["results"]["safety_factor_p99"] - r["cases"][0]["results"]["safety_factor_p99"])
            <= 1e-6 * one["results"]["safety_factor_p99"],
            "seconds_one_case": round(t_one, 1), "seconds_two_cases": round(t_two, 1),
            "solve_seconds_one_case": round(one["timing_ms"]["solve"] / 1000, 1),
            "solve_seconds_two_cases": round(r["timing_ms"]["solve"] / 1000, 1)}


# ----------------------------------------------------------------------------- sliding supports
def supports() -> dict:
    from forge.fea import modal, run_fea

    pla = get_material("pla")
    E, NU, RHO = float(pla["e_mpa"]), float(pla["nu"]), float(pla["density"]) * 1e-9
    out = {}
    # confined bar: uniaxial strain
    L, W, H, F = 40.0, 10.0, 10.0, 1000.0
    s = _box(L, W, H)
    pushed = _faces(s, lambda c, f: abs(c.x - L / 2) < 1e-6)
    rest = _faces(s, lambda c, f: abs(c.x - L / 2) > 1e-6)
    r = run_fea(s, {"sliders": rest, "loads": [{"faces": pushed, "force_n": F, "direction": "normal"}]})
    M = E * (1 - NU) / ((1 + NU) * (1 - 2 * NU))
    want = F * L / (W * H * M)
    got = r["results"]["max_displacement_mm"]
    out["confined_bar"] = {"bar_mm": [L, W, H], "force_n": F, "shortening_mm": round(got, 6), "closed_form_mm": round(want, 6),
                           "error_pct": _err(got, want)}
    # fixed–guided beam under its own weight (200 g), and as a cantilever
    L, b, h, gm = 100.0, 10.0, 10.0, 200.0
    s = _box(L, b, h)
    left, right = _ends(s, L)
    grav = {"g": gm, "direction": [0, 0, -1]}
    guided = run_fea(s, {"fixtures": left, "sliders": right, "gravity": grav})["results"]["max_displacement_mm"]
    canti = run_fea(s, {"fixtures": left, "gravity": grav})["results"]["max_displacement_mm"]
    w = float(pla["density"]) * 1e-6 * 9.80665 * gm * b * h
    I, A, G = b * h ** 3 / 12, b * h, E / (2 * (1 + NU))
    shear = w * L ** 2 / (2 * (5 / 6) * G * A)
    wg, wc = w * L ** 4 / (24 * E * I) + shear, w * L ** 4 / (8 * E * I) + shear
    out["fixed_guided_static"] = {"beam_mm": [L, b, h], "gravity_g": gm, "guided_mm": round(guided, 6), "closed_form_mm": round(wg, 6),
                                  "error_pct": _err(guided, wg), "cantilever_mm": round(canti, 6),
                                  "cantilever_closed_form_mm": round(wc, 6), "cantilever_error_pct": _err(canti, wc)}
    # fixed–guided beam: first natural frequency, (βL)² = 5.5933
    L, W, H = 120.0, 6.0, 4.0
    s = _box(L, W, H)
    left, right = _ends(s, L)
    f1 = modal(s, {"fixtures": left, "sliders": right, "modes": 2})["modes"][0]["frequency_hz"]
    want = 5.5933 / (2 * math.pi * L ** 2) * math.sqrt(E * H ** 2 / (12 * RHO))
    out["fixed_guided_frequency"] = {"beam_mm": [L, W, H], "forge_hz": round(f1, 2), "theory_hz": round(want, 2), "error_pct": _err(f1, want)}
    return out


# ----------------------------------------------------------------------------- assembly
def assembly_group() -> dict:
    s = default_spec("motor_mount")
    t = time.time()
    b = build_design(s)
    t_build = time.time() - t
    asm = b["assembly"]
    mates = asm["mates"]
    by = {m["title"]: m["measured"] for m in mates}
    _, comps = build_components(s)
    t = time.time()
    assembly.interference(comps)
    t_overlap = time.time() - t
    clash = build_design({**s, "params": {**s["params"], "screw_length": 12}})
    want = math.pi / 4 * 2.98 ** 2 * 3.5
    screws = {}
    for plate in (3.2, 4.0, 6.0):
        sel = fasteners.select_screw("M3", plate, hole_depth_mm=4.5)
        screws[f"{plate:g}"] = {"designation": sel["designation"], "engagement_mm": round(sel["engagement_mm"], 3),
                                "meets_minimum": sel["meets_minimum"]}
    _, gears = build_components(default_spec("gear_pair"))
    gap = assembly.min_distance(gears[0].shape, gears[1].shape)
    return {
        "parts": len(b["components"]), "pairs_checked": asm["pairs_checked"], "overlaps": len(asm["clashes"]),
        "mates": len(mates), "mates_holding": sum(1 for m in mates if m["ok"]),
        "selected_screw": b["analysis"]["derived"]["Motor screws"],
        "screw_selection_by_plate_mm": screws,
        "measured": {"pilot_clearance_mm": round(by["Motor pilot in the plate's pilot hole"]["diametral_clearance_mm"], 4),
                     "motor_shaft_in_coupler_clearance_mm": round(by["Motor shaft in the coupler"]["diametral_clearance_mm"], 4),
                     "shaft_end_gap_mm": round(by["Gap between the two shaft ends"]["distance_mm"], 4)},
        "screw_length_12": {"overlaps": [{"a": c["a"], "b": c["b"], "volume_mm3": round(c["volume_mm3"], 6)} for c in clash["assembly"]["clashes"]],
                            "closed_form_mm3": round(want, 6),
                            "max_error_pct": max(abs(_err(c["volume_mm3"], want)) for c in clash["assembly"]["clashes"]),
                            "screw_check": next(c["status"] for c in clash["analysis"]["checks"] if c["id"] == "screw")},
        "gear_pair_flank_gap_mm": round(gap, 4), "gear_pair_closed_form_mm": round(0.1 * math.cos(math.radians(20)), 4),
        "seconds_build": round(t_build, 2), "seconds_overlap_check": round(t_overlap, 2),
    }


def overlap_timing() -> dict:
    """What the overlap check adds to a build: total build time and the check on its own.
    Wall-clock, so machine-dependent; each part is built once first so imports are warm."""
    out = {}
    for name, tid, over in (("motor_mount", "motor_mount", {}), ("spur_gear_pair", "gear_pair", {}),
                            ("helical_gear_pair_20deg", "gear_pair", {"helix_angle": 20.0})):
        s = default_spec(tid)
        s["params"].update(over)
        build_design(s)
        t = time.time()
        build_design(s)
        total = time.time() - t
        _, comps = build_components(s)
        t = time.time()
        assembly.interference(comps)
        out[name] = {"seconds_build": round(total, 2), "seconds_overlap_check": round(time.time() - t, 2)}
    return out


# ----------------------------------------------------------------------------- sheet metal
def sheet_metal() -> dict:
    from forge.templates.sheet_metal import bend_math

    s = default_spec("sheet_metal_bracket")
    p = resolve(s).params
    m = bend_math(p["thickness"], p["bend_radius"], p["k_factor"], p["bend_angle"], p["flange_a"], p["flange_b"])
    data, report = export_bytes(s, "dxf")
    su = dxf.summary(dxf.read(data.decode()))
    # with K = 0.5 bending conserves volume: the bent solid equals flat length × width × thickness
    v = {**s, "params": {**s["params"], "k_factor": 0.5, "holes_a": 0, "holes_b": 0}}
    _, (c,) = build_components(v)
    mv = bend_math(p["thickness"], p["bend_radius"], 0.5, p["bend_angle"], p["flange_a"], p["flange_b"])
    vol_want = mv["L"] * p["width"] * p["thickness"]
    return {
        "inputs": {k: p[k] for k in ("thickness", "bend_radius", "k_factor", "bend_angle", "flange_a", "flange_b", "width")},
        "bend_allowance_mm": round(m["BA"], 4), "outside_setback_mm": round(m["OSSB"], 4),
        "bend_deduction_mm": round(m["BD"], 4), "flat_length_mm": round(m["L"], 4),
        "dxf_read_back": {"width_mm": round(su["width"], 4), "height_mm": round(su["height"], 4), "holes": su["holes"],
                          "bend_lines": su["bend_lines"], "bend_x_mm": [round(x, 4) for x in su["bend_x"]],
                          "cut_length_mm": round(su["cut_length"], 4), "export_ok": report["ok"]},
        "k05_volume": {"solid_mm3": round(c.shape.Volume(), 6), "flat_mm3": round(vol_want, 6),
                       "rel_diff": abs(c.shape.Volume() - vol_want) / vol_want},
    }


# ----------------------------------------------------------------------------- snap-fit
def snap_fit() -> dict:
    from forge.templates.snap_fit import snap_math

    out = {}
    for mat in ("petg", "pla"):
        s = default_spec("snap_fit")
        s["material"] = mat
        p = resolve(s).params
        md = get_material(mat)
        E = float(md["e_mpa"])
        m = snap_math(p["thickness"], p["width"], p["length"], p["undercut"], E, p["friction"], p["lead_angle"], p["return_angle"])
        allow = float(md.get("yield_mpa") or md["tensile_mpa"]) / E
        chk = {c["id"]: c["status"] for c in build_design(s)["analysis"]["checks"] if c["id"].startswith("snap_")}
        out[mat] = {"e_mpa": E, "strain_pct": round(m["strain"] * 100, 4), "allowable_strain_pct": round(allow * 100, 3),
                    "deflection_force_n": round(m["deflection_force_n"], 3), "mating_force_n": round(m["mating_force_n"], 3),
                    "separation_force_n": "locked" if math.isinf(m["separation_force_n"]) else round(m["separation_force_n"], 3),
                    "checks": chk}
    s = default_spec("snap_fit")
    out["inputs"] = {k: resolve(s).params[k] for k in ("length", "thickness", "width", "undercut", "friction", "lead_angle", "return_angle")}
    return out


# ----------------------------------------------------------------------------- fits
FITS = ("25 H7/g6", "25 H7/h6", "10 H7/k6", "40 H7/p6", "50 H8/f7", "30 H7/n6", "60 H9/d9", "8 H7/js6", "20 H11/d11", "6 H7/m6")


def fits_group() -> list[dict]:
    def um(x: float) -> float:
        return round(x * 1000, 1)

    rows = []
    for text in FITS:
        f = fits.fit(*fits.parse(text))
        rows.append({"fit": text, "hole_um": [um(f["hole"]["lower_mm"]), um(f["hole"]["upper_mm"])],
                     "shaft_um": [um(f["shaft"]["lower_mm"]), um(f["shaft"]["upper_mm"])],
                     "clearance_um": [um(f["min_clearance_mm"]), um(f["max_clearance_mm"])], "kind": f["kind"]})
    return rows


# ----------------------------------------------------------------------------- threads
def threads() -> dict:
    """Bolt and nut, nut placed by a screw motion (turn plus advance). About a minute."""
    from forge.threads import iso, thread_dims

    def fs(**params):
        s = default_spec("threaded_fastener")
        s["params"].update(params)
        return s

    def overlap(a, b):
        r = a.intersect(b)
        return r.Volume() if r.Solids() else 0.0

    def screwed_on(nut, P, turns, angle=90.0, off=0.0):
        return nut.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), angle).translate(cq.Vector(0, 0, (turns + angle / 360 + off) * P))

    out = {}
    for size, other in (("m8x1", "m8"), ("1/4_20_unc", "1/4_28_unf")):
        t = iso(size)
        P = t["P"]
        _, (bolt,) = build_components(fs(kind="hex_bolt", size=size, length=24 * P, lead_chamfer=False))
        _, (nut,) = build_components(fs(kind="hex_nut", size=size, lead_chamfer=False))
        _, (wrong,) = build_components(fs(kind="hex_nut", size=other, lead_chamfer=False))
        out[t["label"]] = {
            "in_phase_mm3": {f"{a:g}°": round(overlap(bolt.shape, screwed_on(nut.shape, P, 8, a)), 6) for a in (37.0, 90.0, 120.0)},
            "half_pitch_off_mm3": round(overlap(bolt.shape, screwed_on(nut.shape, P, 8, off=0.5)), 3),
            "other_pitch_nut": iso(other)["label"],
            "other_pitch_nut_mm3": round(overlap(bolt.shape, screwed_on(wrong.shape, P, 8)), 3),
        }
    # the kernel artefact: a pure translation by whole pitches
    _, (bolt,) = build_components(fs(kind="hex_bolt", size="m8x1", length=24, lead_chamfer=False))
    _, (nut,) = build_components(fs(kind="hex_nut", size="m8x1", lead_chamfer=False))
    raw = overlap(bolt.shape, nut.shape.translate(cq.Vector(0, 0, 8.0)))
    out["translation_artefact_m8x1"] = {"raw_boolean_mm3": round(raw, 2), "nut_volume_mm3": round(nut.shape.Volume(), 2)}
    out["tensile_stress_area_mm2"] = {"M8×1": round(thread_dims(8.0, 1.0)["As"], 2), "M8": round(thread_dims(8.0, 1.25)["As"], 2)}
    return out


# ----------------------------------------------------------------------------- STEP import
def step_import() -> dict:
    data = export_bytes(default_spec("motor_mount"), "step", "Motor")[0]
    r = importer.import_step(data)
    part, a = r["part"], r["adapter"]
    (pat,) = part["patterns"]
    c = a["checks"]
    return {
        "holes": len(part["holes"]), "hole_diameters_mm": sorted({round(h["diameter"], 3) for h in part["holes"]}),
        "hole_depths_mm": sorted({round(h["depth"], 3) for h in part["holes"]}),
        "bosses_mm": [round(bo["diameter"], 3) for bo in part["bosses"]],
        "pattern": pat["description"], "screw": a["screw"], "clearance_hole_mm": a["hole_diameter"], "plate_mm": a["plate"],
        "checks": {"overlap_mm3": c["overlap_mm3"], "gap_mm": round(c["gap_mm"], 9), "touching": c["touching"],
                   "worst_axis_offset_mm": c["worst_axis_offset_mm"], "holes_checked": c["holes_checked"], "ok": c["ok"]},
    }


# ----------------------------------------------------------------------------- standoff, hinge
def standoff() -> dict:
    s = default_spec("standoff")
    s["params"].update(kind="spacer", shape="hex", size="m3", length=10.0)
    _, (c,) = build_components(s)
    a = 5.5
    hexa = 3 * math.sqrt(3) / 2 * (a / math.sqrt(3)) ** 2
    want = hexa * 10 - math.pi / 4 * 3.4 ** 2 * 10
    return {"m3_hex_spacer_10mm": {"volume_mm3": round(c.shape.Volume(), 3), "hand_calculation_mm3": round(want, 3)}}


def hinge() -> dict:
    s = default_spec("hinge")
    s["params"].update(open_angle=120)
    b = build_design(s)
    by = {m["title"]: m["measured"] for m in b["assembly"]["mates"]}
    overlaps = {}
    for ang in (0, 45, 90, 135, 180, 270):
        v = default_spec("hinge")
        v["params"].update(open_angle=ang)
        _, comps = build_components(v)
        overlaps[f"{ang}°"] = len(assembly.interference(comps)["clashes"])
    return {"pin_clearance_mm": round(by["Pin in leaf A's knuckles"]["diametral_clearance_mm"], 4),
            "knuckle_gap_mm": round(by["Gap between the two leaves' knuckles"]["distance_mm"], 4),
            "overlaps_by_angle": overlaps}


GROUPS = {"vibration": vibration, "vibration_bracket": vibration_bracket, "vibration_timing": vibration_timing, "load_cases": load_cases, "supports": supports,
          "assembly": assembly_group, "overlap_timing": overlap_timing, "sheet_metal": sheet_metal, "snap_fit": snap_fit, "fits": fits_group,
          "threads": threads, "step_import": step_import, "standoff": standoff, "hinge": hinge}


# ----------------------------------------------------------------------------- README
def _readme(res: dict) -> str:
    L = ["# Feature evidence (2026-11-10 features)", "",
         "Generated by `backend/scripts/feature_evidence.py` from [`results.json`](results.json); do not edit by hand.",
         "Regenerate: `cd backend && .venv/bin/python scripts/feature_evidence.py` (about 6 minutes).", ""]
    m = res.get("machine", {})
    L += [f"Run on {m.get('platform', '?')}, Python {m.get('python', '?')}, commit `{m.get('git_commit', '?')}`, "
          f"{m.get('date', '?')}, {m.get('seconds_total', '?')} s in all.", ""]
    g = res.get("groups", {})
    if "vibration" in g:
        v = g["vibration"]
        L += ["## Vibration: 120 × 6 × 4 mm PLA beam", "", "| Case | FORGE | Theory | Error | Mesh |", "|---|---|---|---|---|"]
        L += [f"| {r['case']} | {r['forge_hz']:.2f} Hz | {r['theory_hz']:.2f} Hz | {r['error_pct']:+.2f} % | {r['quality']} |" for r in v["modes"]]
        e = v["effective_mass_pct"]
        L += ["", f"Effective modal mass: first bending {e['first_bending']:.1f} % (closed form {e['closed_form_first']} %), "
              f"second {e['second_bending']:.1f} % ({e['closed_form_second']} %). Free–free largest effective mass "
              f"{v['free_free_max_effective_mass']:.1e}. Aluminium ÷ PLA frequency {v['material_ratio']['al_over_pla']} against "
              f"√(E/ρ) ratio {v['material_ratio']['sqrt_E_over_rho']} ({v['material_ratio']['error_pct']:+.2f} %). "
              "Cantilever first frequency by mesh level: " + ", ".join(f"{q} {r['first_hz']} Hz ({r['error_pct']:+.2f} %)"
                                                                       for q, r in v["cantilever_first_by_level"].items()) + ".", ""]
    if "vibration_bracket" in g:
        v = g["vibration_bracket"]
        L += ["## Vibration: default bracket, first frequency by mesh", "", "| Mesh | First frequency | Unknowns | Time |", "|---|---|---|---|"]
        for q in ("coarse", "normal", "fine", "static_fine"):
            r = v.get(q, {})
            if "first_hz" in r:
                L.append(f"| {q} | {r['first_hz']} Hz | {r['dofs']:,} | {r['seconds']} s |")
            elif r:
                L.append(f"| {q} | not computed: {r.get('error')} | | |")
        L += ["", f"Normal is {v['normal_above_fine_pct']:+.1f} % against fine"
              + (f" and {v['normal_above_static_fine_pct']:+.1f} % against the static analysis's fine mesh." if "normal_above_static_fine_pct" in v else "."), ""]
    if "vibration_timing" in g:
        L += ["## Vibration: run time at the normal level (default parts, wall-clock, this machine)", "",
              "| Part | Time | Unknowns | First frequency |", "|---|---|---|---|"]
        for k, r in g["vibration_timing"].items():
            L.append(f"| {k} | {r['seconds']} s | {r['dofs']:,} | {r['first_hz']} Hz |" if "seconds" in r else f"| {k} | {r['error']} | | |")
        L.append("")
    if "load_cases" in g:
        v = g["load_cases"]
        L += ["## Load cases: default bracket, suggested supports", "", f"Setup: {v['setup']}", "",
              "| Case | Safety factor (p99) | p99 stress | Max deflection |", "|---|---|---|---|"]
        L += [f"| {c['name']} | {c['safety_factor_p99']} | {c['p99_von_mises_mpa']} MPa | {c['max_displacement_mm']} mm |" for c in v["cases"]]
        L += ["", f"Governing: {v['governing']}. Envelope safety factor {v['envelope_safety_factor_p99']}. "
              f"Solving: one case {v['solve_seconds_one_case']} s, two cases {v['solve_seconds_two_cases']} s "
              f"(wall-clock with meshing: {v['seconds_one_case']} s and {v['seconds_two_cases']} s).", ""]
    if "supports" in g:
        v = g["supports"]
        cb, fg, ff = v["confined_bar"], v["fixed_guided_static"], v["fixed_guided_frequency"]
        L += ["## Sliding supports", "", "| Check | FORGE | Closed form | Error |", "|---|---|---|---|",
              f"| Confined bar shortening, F·L/(A·M) | {cb['shortening_mm']} mm | {cb['closed_form_mm']} mm | {cb['error_pct']:+.2f} % |",
              f"| Fixed–guided beam, own weight ×200 | {fg['guided_mm']} mm | {fg['closed_form_mm']} mm | {fg['error_pct']:+.2f} % |",
              f"| Same beam as a cantilever | {fg['cantilever_mm']} mm | {fg['cantilever_closed_form_mm']} mm | {fg['cantilever_error_pct']:+.2f} % |",
              f"| Fixed–guided first frequency, (βL)² = 5.5933 | {ff['forge_hz']} Hz | {ff['theory_hz']} Hz | {ff['error_pct']:+.2f} % |", ""]
    if "assembly" in g:
        v = g["assembly"]
        c12 = v["screw_length_12"]
        L += ["## Assembly: default motor mount", "",
              f"{v['parts']} parts, {v['pairs_checked']} pairs checked, {v['overlaps']} overlaps; {v['mates_holding']} of {v['mates']} mates hold. "
              f"Screws: {v['selected_screw']}. Pilot clearance {v['measured']['pilot_clearance_mm']} mm, motor shaft in coupler "
              f"{v['measured']['motor_shaft_in_coupler_clearance_mm']} mm, shaft-end gap {v['measured']['shaft_end_gap_mm']} mm.", "",
              "Screw selection for the motor's 4.5 mm tapped hole: " + "; ".join(
                  f"{k} mm plate → {s['designation']}, {s['engagement_mm']} mm engaged" + ("" if s["meets_minimum"] else " (below 1 × d, warned)")
                  for k, s in v["screw_selection_by_plate_mm"].items()) + ".", "",
              f"With `screw_length=12`: {len(c12['overlaps'])} overlaps of " + ", ".join(f"{o['volume_mm3']}" for o in c12["overlaps"])
              + f" mm³; closed form π/4·2.98²·3.5 = {c12['closed_form_mm3']} mm³ (largest difference {c12['max_error_pct']:.1e} %); "
              f"screw check: {c12['screw_check']}.", "",
              f"Gear pair flank gap {v['gear_pair_flank_gap_mm']} mm against backlash × cos 20° = {v['gear_pair_closed_form_mm']} mm. "
              f"Motor-mount build {v['seconds_build']} s; the overlap check on its own {v['seconds_overlap_check']} s.", ""]
    if "overlap_timing" in g:
        L += ["## What the overlap check costs (wall-clock, this machine)", "", "| Assembly | Build in all | Overlap check alone |", "|---|---|---|"]
        L += [f"| {k} | {r['seconds_build']} s | {r['seconds_overlap_check']} s |" for k, r in g["overlap_timing"].items()]
        L.append("")
    if "sheet_metal" in g:
        v = g["sheet_metal"]
        d = v["dxf_read_back"]
        L += ["## Sheet metal: default bracket", "", f"Inputs: {v['inputs']}", "",
              f"Bend allowance {v['bend_allowance_mm']} mm, outside setback {v['outside_setback_mm']} mm, bend deduction "
              f"{v['bend_deduction_mm']} mm, flat length {v['flat_length_mm']} mm.", "",
              f"DXF read back: blank {d['width_mm']} × {d['height_mm']} mm, {d['holes']} holes, {d['bend_lines']} bend line at x = "
              f"{d['bend_x_mm']}, cut length {d['cut_length_mm']} mm.", "",
              f"K = 0.5: bent solid {v['k05_volume']['solid_mm3']} mm³ against flat blank {v['k05_volume']['flat_mm3']} mm³ "
              f"(relative difference {v['k05_volume']['rel_diff']:.1e}).", ""]
    if "snap_fit" in g:
        v = g["snap_fit"]
        L += ["## Snap-fit: default clip", "", f"Inputs: {v['inputs']}", "",
              "| Material | Strain | Allowable | Deflection force P | Mating force W | Pull-out | Checks |", "|---|---|---|---|---|---|---|"]
        for mat in ("petg", "pla"):
            r = v[mat]
            L.append(f"| {mat.upper()} | {r['strain_pct']} % | {r['allowable_strain_pct']} % | {r['deflection_force_n']} N | "
                     f"{r['mating_force_n']} N | {r['separation_force_n']} | {', '.join(f'{k}: {s}' for k, s in r['checks'].items())} |")
        L.append("")
    if "fits" in g:
        L += ["## ISO 286 fits", "", "| Fit | Hole (µm) | Shaft (µm) | Clearance (µm) | Kind |", "|---|---|---|---|---|"]
        L += [f"| {r['fit']} | {r['hole_um'][0]:+g} / {r['hole_um'][1]:+g} | {r['shaft_um'][0]:+g} / {r['shaft_um'][1]:+g} | "
              f"{r['clearance_um'][0]:+g} to {r['clearance_um'][1]:+g} | {r['kind']} |" for r in g["fits"]]
        L.append("")
    if "threads" in g:
        v = g["threads"]
        L += ["## Threads: bolt and nut", "", "| Thread | In phase (37°, 90°, 120°) | Half a pitch off | Other-pitch nut |", "|---|---|---|---|"]
        for k, r in v.items():
            if isinstance(r, dict) and "in_phase_mm3" in r:
                L.append(f"| {k} | {', '.join(f'{x:g}' for x in r['in_phase_mm3'].values())} mm³ | {r['half_pitch_off_mm3']} mm³ | "
                         f"{r['other_pitch_nut']}: {r['other_pitch_nut_mm3']} mm³ |")
        a = v["translation_artefact_m8x1"]
        L += ["", f"Pure translation by whole pitches (M8×1): the kernel's boolean returns {a['raw_boolean_mm3']} mm³; the nut's own volume "
              f"is {a['nut_volume_mm3']} mm³. Tensile stress area: M8×1 {v['tensile_stress_area_mm2']['M8×1']} mm², "
              f"M8 {v['tensile_stress_area_mm2']['M8']} mm².", ""]
    if "step_import" in g:
        v = g["step_import"]
        c = v["checks"]
        L += ["## STEP import: the motor exported by FORGE", "",
              f"{v['holes']} holes Ø{v['hole_diameters_mm']} mm, {v['hole_depths_mm']} mm deep; bosses Ø{v['bosses_mm']} mm; "
              f"pattern \"{v['pattern']}\". Plate {v['plate_mm']['length']} × {v['plate_mm']['width']} × {v['plate_mm']['thickness']} mm "
              f"for {v['screw']} with Ø{v['clearance_hole_mm']} holes.", "",
              f"Measurements: overlap {c['overlap_mm3']} mm³, gap {c['gap_mm']} mm (touching: {c['touching']}), worst hole-axis offset "
              f"{c['worst_axis_offset_mm']:.1e} mm over {c['holes_checked']} holes; all pass: {c['ok']}.", ""]
    if "standoff" in g:
        v = g["standoff"]["m3_hex_spacer_10mm"]
        L += ["## Standoff", "", f"M3 hex spacer 10 mm: {v['volume_mm3']} mm³ built, {v['hand_calculation_mm3']} mm³ by hand.", ""]
    if "hinge" in g:
        v = g["hinge"]
        L += ["## Hinge (default, opened to 120°)", "", f"Pin clearance {v['pin_clearance_mm']} mm, knuckle gap {v['knuckle_gap_mm']} mm; "
              "overlaps by opening angle: " + ", ".join(f"{k} {n}" for k, n in v["overlaps_by_angle"].items()) + ".", ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", nargs="*", choices=sorted(GROUPS), help="run only these groups (merged into an existing results.json)")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "results.json")
    res = {"groups": {}}
    if a.only and os.path.exists(path):
        res = json.load(open(path))
    t0 = time.time()
    timings = res.setdefault("seconds", {})
    for name in a.only or GROUPS:
        t = time.time()
        print(f"{name} …", flush=True)
        res["groups"][name] = GROUPS[name]()
        timings[name] = round(time.time() - t, 1)
        print(f"  {timings[name]} s", flush=True)
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", "forge"], cwd=ROOT, capture_output=True, text=True).stdout.strip())
    except OSError:
        commit, dirty = "unknown", False
    res["machine"] = {"platform": platform.platform(), "processor": platform.processor() or platform.machine(),
                      "python": platform.python_version(), "git_commit": commit + ("+uncommitted backend changes" if dirty else ""),
                      "date": time.strftime("%Y-%m-%d %H:%M %Z"), "seconds_total": round(time.time() - t0, 1)}
    with open(path, "w") as f:
        json.dump(res, f, indent=2, ensure_ascii=False, default=lambda o: None if o != o else str(o))
        f.write("\n")
    with open(os.path.join(OUT, "README.md"), "w") as f:
        f.write(_readme(res))
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
