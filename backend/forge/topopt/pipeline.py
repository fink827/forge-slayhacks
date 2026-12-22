"""The generative-design run end to end: part → problem → optimise → mesh → verify.

`run` is what the worker process executes. It reports progress as events (dicts), so the UI can
show the phases and watch the shape form:

    {"type": "phase", "phase": "voxelise" | "optimise" | "reconstruct" | "verify"}
    {"type": "voxelise", …problem summary}
    {"type": "start", …}            the optimiser's own start event
    {"type": "iter", i, compliance, volume_fraction, change, beta, seconds}   (many)
    {"type": "shape", i, positions, indices, …}   the current design as a small iso-surface mesh
    {"type": "reconstruct", checks, report, triangles}
    {"type": "verify", method, results, comparison}

and returns the full result (see `run`). Every number in it is computed here, in this run.
"""
from __future__ import annotations

import base64
import math
import time
import warnings
from typing import Callable

import numpy as np

from ..engine import DesignError, mesh_signed_volume
from .problem import problem_from_part
from .reconstruct import BORE_TOL_MM, PAD, clean_density, mesh_payload, mounting_flange, reconstruct
from .solver import HEX, Cancelled, TopoptError, node_id, optimize

STRESS_OFF = ("The optimiser maximises stiffness for a given mass. Unless \"Limit stress\" is on it does not "
              "constrain stress: check the verified safety factor, and turn the limit on, raise the mass target or "
              "raise the minimum member size if it is too low.")
STRESS_ON = ("\"Limit stress\" is on: besides maximising stiffness for the given mass, the optimiser holds down the "
             "99th-percentile von Mises stress of its own voxel model, through a smooth aggregate (a p-norm) of the "
             "voxel stresses. That is an approximation, not a guarantee: the peak stress at sharp corners and supports "
             "is not limited, the voxel model is not the finished part, and a target can be out of reach at a low mass "
             "(removing lightly stressed material raises the percentile by itself). The verified safety factor is the "
             "number that counts, and the result says whether it reached the target.")
LIMITS = [
    "Linear-elastic, isotropic material and small deflections — the same assumptions as the Strength tab.",
    STRESS_OFF,
    "The result is a triangle mesh, not B-rep, and it can't be edited by parameters. STL and 3MF carry that mesh; "
    "the STEP download is a faceted solid made from it: planar faces approximating the generated surface, not "
    "smooth NURBS.",
    "Surfaces shared with the original part and its round bores are exact; new free-form surfaces follow the "
    "voxels to about half a voxel.",
    "Walls: every triangle of the mesh is measured, and walls under 0.8 mm (two 0.4 mm nozzle lines) are reported "
    "with their area and thinnest reading. Where the optimiser leaves a single voxel layer, the mesh gives it the "
    "thickness of its voxels and no more. On a part whose own walls are only one or two voxels thick the design "
    "stays crude: use a higher resolution.",
    "Print orientation is only considered if you set a print direction (the 45° overhang rule on the voxel "
    "grid; kept regions are exempt). Layer direction is never modelled: FDM parts are weaker across layers.",
    "Supports are ideal (fully fixed faces): a bolt hole the load doesn't need may be dropped, and is then reported.",
]


def available() -> bool:
    """Generative design needs the FEA stack (gmsh, pyamg) and scikit-image."""
    from .. import fea

    if not fea.available():
        return False
    import importlib

    try:
        importlib.import_module("pyamg")
        importlib.import_module("skimage.measure")
        return True
    except Exception:
        return False


def preview_mesh(shape, step: int, data: str, h: float, origin, max_triangles: int = 24_000) -> dict | None:
    """A quick iso-surface (ρ = 0.5) of a density snapshot, for the live view. Not the final
    mesh: no clean-up, no exact surfaces, no smoothing beyond a light blur."""
    from scipy import ndimage
    from skimage.measure import marching_cubes

    rho = np.frombuffer(base64.b64decode(data), np.uint8).reshape(shape).astype(np.float32) / 255.0
    cell = h * step
    field = ndimage.gaussian_filter(np.pad(rho, 1), sigma=0.6, mode="constant")
    if field.max() <= 0.5 or field.min() >= 0.5:
        return None
    stride = 1
    for stride in (1, 2, 3):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            v, t, _, _ = marching_cubes(field, level=0.5, spacing=(cell,) * 3, step_size=stride, allow_degenerate=False)
        if len(t) <= max_triangles:
            break
    P = v + (np.asarray(origin, float) - cell + 0.5 * cell)  # samples at cell centres, one padding layer
    if mesh_signed_volume(P, t) < 0:  # outward-facing triangles for the viewer's lighting
        t = t[:, ::-1]
    return {"positions": base64.b64encode(np.ascontiguousarray(P, np.float32).tobytes()).decode(),
            "indices": base64.b64encode(np.ascontiguousarray(t, np.uint32).tobytes()).decode(),
            "vertex_count": int(len(P)), "triangle_count": int(len(t))}


def mesh_overhang(P: np.ndarray, I: np.ndarray, direction: str, limit_deg: float = 40.0) -> dict:
    """Area of the mesh that faces down more steeply than a printer bridges: triangles whose
    normal is within `limit_deg` of straight down (5° stricter than the 45° rule, so faces that
    sit exactly on the rule's limit don't flicker in and out), excluding the build-plate face."""
    from . import amfilter

    axis, sign = amfilter.DIRECTIONS[direction]
    up = np.zeros(3)
    up[axis] = sign
    v0, v1, v2 = P[I[:, 0]], P[I[:, 1]], P[I[:, 2]]
    cr = np.cross(v1 - v0, v2 - v0)
    a2 = np.linalg.norm(cr, axis=1)
    n = cr / np.maximum(a2, 1e-20)[:, None]
    area = a2 / 2
    height = ((v0 + v1 + v2) / 3) @ up
    base = float((P @ up).min())
    down = -(n @ up)
    on_plate = (down > 0.999) & (height - base < 0.05)
    over = (down > math.cos(math.radians(limit_deg))) & ~on_plate
    return {"overhang_area_mm2": float(area[over].sum()), "surface_area_mm2": float(area.sum()),
            "plate_contact_mm2": float(area[on_plate].sum()), "limit_deg": limit_deg}


WALL_NOTE_MM2 = 1.0  # thin walls smaller than this in all are a speck (a few triangles): in the checks, not in a note


def bore_notes(checks: dict, report: dict, domain: str = "part") -> list[str]:
    """What the result says about its bores: round faces less than a full circle (not cut to an exact cylinder,
    not checked against one) and the full bores' exact check on the delivered mesh (`reconstruct`)."""
    out = []
    partial = report.get("partial_holes") or []
    if partial:
        n = len(partial)
        out.append(f"{n} of the part's round {'faces are' if n != 1 else 'face is'} less than a full circle: "
                   + ("limited by the original part's own surface" if domain == "part"
                      else "kept clear only by the design space's voxels") + ", not cut to an exact cylinder and not "
                   "checked against one, as the full bores are.")
    if checks.get("bore_oversize_mm", 0) > 0 or checks.get("bore_intrusion_unsnapped_mm", 0) > 0:
        # "full": a partial round face is not in this check (Codex review r22k)
        text = (f"Full bore walls were put up to {checks['bore_oversize_mm'] * 1000:.0f} µm outside their exact radius, so "
                "the flat facets between their vertices stay outside the bore. Every full bore was then checked on the "
                f"delivered mesh: the deepest facet reaches {checks['bore_intrusion_mm'] * 1000:.1f} µm inside (limit "
                f"{BORE_TOL_MM * 1000:.0f} µm)")
        if checks.get("bore_intrusion_unsnapped_mm", 0) > 0:  # the separate allowance for vertices put back (Codex r22i)
            text += (f", except facets at the {checks.get('unsnapped_hole_vertices', 0):,} bore-wall vertices left where "
                     f"marching cubes put them, which reach {checks['bore_intrusion_unsnapped_mm'] * 1000:.0f} µm inside "
                     f"(their limit is half a cell, {0.5 * checks['cell_mm']:.2f} mm)")
        out.append(text + ".")
    return out


def wall_notes(checks: dict) -> list[str]:
    """What the result says about thin walls, from the measurement of every triangle of the delivered mesh
    (`reconstruct.thin_sheets`): walls of the design under the limit, with area and thinnest reading (from
    `WALL_NOTE_MM2` up; the exact figures are in `checks["thin_walls"]` and on the panel's checks line
    whatever their size); walls the original part already had under it; and a second reconstruction, if one
    was needed."""
    notes = []
    tw = checks.get("thin_walls")

    def mm2(a: float) -> str:
        return f"{a:.0f}" if a >= 10 else f"{a:.1f}"

    if tw and tw["triangles"] and tw["area_mm2"] >= WALL_NOTE_MM2:
        pct = 100 * tw["area_mm2"] / tw["surface_mm2"]
        share = f"{pct:.1f} %" if pct >= 0.95 else f"{pct:.2f} %" if pct >= 0.005 else "under 0.01 %"
        thinnest = f"{tw['min_mm']:.2f}" if tw["min_mm"] >= 0.095 else f"{tw['min_mm']:.3f}"
        notes.append(f"{mm2(tw['area_mm2'])} mm² of the surface ({share}) is wall thinner than {tw['limit_mm']:g} mm "
                     f"(two 0.4 mm nozzle lines); the thinnest is {thinnest} mm, measured on every triangle of "
                     "the mesh. A finer resolution or a larger minimum member size usually removes such walls.")
    elif tw is None and checks.get("min_wall_mm") is not None and checks["min_wall_mm"] < 0.8:
        notes.append(f"Thinnest measured wall: {checks['min_wall_mm']:.2f} mm — under two 0.4 mm nozzle lines. "
                     "Raise the minimum member size for FDM.")
    if tw and tw["own_area_mm2"] >= WALL_NOTE_MM2:
        notes.append(f"The original part is itself thinner than {tw['limit_mm']:g} mm in places ({mm2(tw['own_area_mm2'])} mm², "
                     f"thinnest {tw['own_min_mm']:.2f} mm); the design cannot be thicker there.")
    if checks.get("level_guard"):
        notes.append("The first reconstruction cut through itself where a detail of the part is thinner than a cell of the "
                     f"mesh grid. It was built again with no sample of the field closer than {checks['level_guard']:g} to the "
                     "surface level, and that mesh was tested again: no self-intersections.")
    return notes


TARGET_SF = 2.0


def stress_check(ver: dict, min_member_mm: float, target_sf: float = TARGET_SF, limited: bool = False) -> tuple[dict, list[str]]:
    """Report-only reading of the verification FEA: is the safety factor at the target (the usual
    2, or the one "Limit stress" aimed for: `limited`), how much of the surface is above the
    material's strength, and where the highest stress sits. Without the limit the optimiser only
    maximises stiffness, and with it it limits a percentile of its own voxel model, so this is
    where a stress concentration it left behind becomes visible. Returns (summary, notes)."""
    res = ver["results"]
    strength = float((ver.get("material") or {}).get("strength_mpa") or 0.0) or res["safety_factor_p99"] * res["p99_von_mises_mpa"]
    from ..fea import holds, verdict

    sf = float(res["safety_factor_p99"])
    gov = ver.get("verdict") or verdict([("", res)])  # over every load case checked
    out = {"target_sf": target_sf, "safety_factor_p99": sf, "ok": holds(gov["safety_factor"], target_sf), "strength_mpa": strength,
           "peak_over_strength": float(res["max_von_mises_mpa"] / strength) if strength else None,
           "hotspot": None, "surface_over_strength_pct": None}
    surf = ver.get("surface")
    if surf:
        P = np.frombuffer(base64.b64decode(surf["positions"]), np.float32).reshape(-1, 3)
        I = np.frombuffer(base64.b64decode(surf["indices"]), np.uint32).reshape(-1, 3)
        vm = np.frombuffer(base64.b64decode(surf["von_mises"]), np.float32)
        tri = P[I].astype(np.float64)
        area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
        # the share of each triangle above the strength, with the stress linear between its corners
        a, b, c = np.sort(vm[I].astype(np.float64), axis=1).T
        with np.errstate(divide="ignore", invalid="ignore"):
            over = np.select([c <= strength, a >= strength, b <= strength],
                             [0.0, 1.0, (c - strength) ** 2 / ((c - a) * (c - b))],
                             1 - (strength - a) ** 2 / ((b - a) * (c - a)))
        k = int(np.argmax(vm))
        out["hotspot"] = {"position": [float(c) for c in P[k]], "von_mises_mpa": float(vm[k])}
        out["surface_over_strength_pct"] = float(100 * (area * over).sum() / area.sum()) if area.sum() > 0 else 0.0
    notes = []
    bigger = max(round(1.5 * min_member_mm, 1), min_member_mm + 0.5)
    if limited:
        advice = ("Raise the mass target and generate again: the stress limit was on, and this is as far as it got "
                  "at this mass.")
    else:
        advice = (f"Turn on \"Limit stress\", raise the mass target or raise the minimum member size (try about "
                  f"{bigger:g} mm instead of {min_member_mm:g} mm) and generate again: without the limit the optimiser "
                  "maximises stiffness and does not constrain stress.")
    if sf < 1:
        notes.append(f"Predicted to fail: the verified safety factor is {sf:.2f}, so the 99th-percentile stress is above "
                     f"the material's {strength:.0f} MPa under this load. {advice}")
    elif sf < target_sf:
        what = "the target you set" if limited else "the usual target"
        notes.append(f"The verified safety factor ({sf:.2f}) is below {what} of {target_sf:g}. {advice}")
    if not out["ok"] and gov["reason"]:
        notes.append((f"In {gov['case']}, " if gov["case"] else "In the check, ") + gov["reason"] + "."
                     + (f" {advice}" if sf >= target_sf else ""))
    pct = out["surface_over_strength_pct"]
    if pct is not None and pct >= 0.5 and sf >= 1:
        notes.append(f"{pct:.1f} % of the surface is above the material's strength in the verification FEA (peak "
                     f"{res['max_von_mises_mpa']:.0f} MPa): a stress concentration, not only a sharp-corner artefact. "
                     "Look at it in the stress view before printing.")
    return out, notes


def simp_prediction(p, opt: dict) -> dict:
    """What the optimiser's own (voxel) model says about its final design (`p`: the problem it solved)."""
    i, j, k = np.nonzero(opt["density"] > 0.5)
    nodes = np.unique(node_id(p.shape, i, j, k)[:, None] + node_id(p.shape, HEX[:, 0], HEX[:, 1], HEX[:, 2])[None, :])
    return {"max_displacement_mm": [float(np.linalg.norm(u[nodes], axis=1).max()) for u in opt["displacement"]],
            "compliance_nmm": opt["compliances"]}


def run(spec: dict, setup: dict, options: dict | None = None, on_event: Callable[[dict], None] | None = None,
        cancel: Callable[[], bool] | None = None) -> dict:
    """Run the whole pipeline. `setup` as for `fea.run_fea`; `options` as for `problem_from_part`
    plus `verify_quality` (coarse | normal | fine; default normal, coarse for the draft
    resolution) and `snapshot_every`. With `target_sf` the result's `stress_limit` says what was
    aimed for, what the optimiser's voxel model reached and whether the verification reached it.

    Returns {problem, optimisation, prediction, mesh, checks, report, mass, verification, stress_limit, limits,
    notes, timing_s}. Raises `DesignError` with a user-facing message when the request is ill-posed
    or the optimised design can't be meshed or loaded."""
    options = dict(options or {})
    t0 = time.perf_counter()
    times: dict[str, float] = {}

    def emit(ev: dict) -> None:
        if on_event is not None:
            try:
                on_event(ev)
            except Exception:  # noqa: BLE001 — a lost progress message must never fail the run
                pass

    def check() -> None:
        if cancel is not None and cancel():
            raise Cancelled()

    if not available():
        raise DesignError("Generative design isn't available on this server (it needs the gmsh mesher, pyamg and "
                          "scikit-image, which have no build for this platform).")

    # ---- 1. the part becomes a design problem
    emit({"type": "phase", "phase": "voxelise"})
    t = time.perf_counter()
    pp = problem_from_part(spec, setup, options)
    p = pp.problem
    if options.get("snapshot_every"):
        p.snapshot_every = int(options["snapshot_every"])
    else:  # a preview every 2–3 iterations keeps the stream light
        p.snapshot_every = 2 if p.domain.sum() <= 40_000 else 3
    times["voxelise"] = time.perf_counter() - t
    emit({"type": "voxelise", **pp.summary(), "material": pp.material["name"], "component": pp.component,
          "seconds": round(times["voxelise"], 2)})
    check()

    # ---- 2. optimise
    emit({"type": "phase", "phase": "optimise"})
    t = time.perf_counter()

    def relay(ev: dict) -> None:
        if ev["type"] == "density":
            try:
                if pp.half is not None:  # show both halves
                    ax = "xyz".index(pp.symmetry)
                    g = np.frombuffer(base64.b64decode(ev["data"]), np.uint8).reshape(ev["shape"])
                    g = np.concatenate([g, np.flip(g, ax)], axis=ax)
                    ev = {**ev, "shape": list(g.shape), "data": base64.b64encode(np.ascontiguousarray(g).tobytes()).decode()}
                m = preview_mesh(ev["shape"], ev["step"], ev["data"], p.h, p.origin)
            except Exception:  # noqa: BLE001 — a preview is never worth failing the run for
                m = None
            if m is not None:
                emit({"type": "shape", "i": ev["i"], "final": bool(ev.get("final")), **m})
        elif ev["type"] == "iter" and pp.half is not None:
            emit({**ev, "compliance": 2 * ev["compliance"]})  # both halves
        else:
            emit(ev)

    solved = pp.half or p  # with mirror symmetry only the low half is optimised
    sym_axis = "xyz".index(pp.symmetry) if pp.half is not None else None
    if pp.half is not None:
        pp.half.snapshot_every = p.snapshot_every
    try:
        opt = optimize(solved, relay, cancel)
    except TopoptError as e:
        raise DesignError(str(e)) from e
    # A fully held face carries force and moment alone, so the optimiser may leave a second support joined
    # to nothing (judge pass rc21: the demo bracket's upper bolt hole). Keep the part's material between
    # that support and the nearest used one (the mounting flange) and optimise again: the optimiser then
    # joins it itself. If that can't be done, reconstruct's strut (`_reconnect`) is the fallback.
    reoptimised = None
    flange = mounting_flange(solved, opt["density"])
    if flange is not None:
        from dataclasses import replace

        kept = flange if solved.solid is None else (solved.solid | flange)
        dom = solved.domain.sum() if solved.domain is not None else flange.size
        if kept.sum() < 0.9 * solved.volfrac * dom:
            check()
            first = {"compliance": float(opt["compliance"]), "iterations": int(opt["iterations"])}
            offset = int(opt["iterations"])
            emit({"type": "phase", "phase": "optimise"})
            again = replace(solved, solid=kept)
            try:
                opt = optimize(again, lambda ev: relay({**ev, "i": ev["i"] + offset} if "i" in ev else ev), cancel)
            except TopoptError as e:
                raise DesignError(str(e)) from e
            solved = again
            if pp.half is None:
                p = again
            reoptimised = {"supports": 1, "flange_voxels": int(flange.sum() * (2 if pp.half is not None else 1)),
                           "first_run": first}
    prediction = simp_prediction(solved, opt)
    if sym_axis is not None:  # unfold: the other half is the mirror image
        for key in ("density", "filtered"):
            opt[key] = np.concatenate([opt[key], np.flip(opt[key], sym_axis)], axis=sym_axis)
        opt["compliance"] *= 2
        opt["compliances"] = [2 * c for c in opt["compliances"]]
        prediction["compliance_nmm"] = opt["compliances"]
        for row in opt["history"]:
            row["compliance"] *= 2
            row["moving"] *= 2
        opt["settle"]["voxels"] *= 2  # counts are for the whole part; the shares are unchanged
        if opt["settle"]["moving"] is not None:
            opt["settle"]["moving"] *= 2
    times["optimise"] = time.perf_counter() - t
    check()

    # How well the result obeys the print rule, counted on the voxels. `overhang_report` measures
    # a direction without enforcing it (for with/without comparisons).
    overhang = None
    print_dir = p.overhang or options.get("overhang_report")
    if print_dir:
        from . import amfilter

        solid_v = opt["density"] > 0.5
        kept = p.solid if p.solid is not None else np.zeros(p.shape, bool)
        overhang = {"direction": print_dir, "enforced": bool(p.overhang), "solid_voxels": int(solid_v.sum()),
                    "unsupported_voxels": int(amfilter.unsupported(solid_v, print_dir, exempt=kept).sum()),
                    "unsupported_kept_voxels": int((amfilter.unsupported(solid_v, print_dir) & kept).sum())}

    # ---- 3. density field → mesh
    emit({"type": "phase", "phase": "reconstruct"})
    t = time.perf_counter()
    mesh = reconstruct(p, opt["density"], pp.holes, pp.boundary())
    times["reconstruct"] = time.perf_counter() - t
    checks, report = mesh["checks"], mesh["report"]
    emit({"type": "reconstruct", "checks": checks, "report": report, "triangles": mesh["triangles"],
          "seconds": round(times["reconstruct"], 2)})
    if not checks["ok"]:
        bad = [k for k in ("watertight", "oriented", "positive_volume", "volume_ok", "inside_domain") if not checks[k]]
        if checks["shells"] != 1:
            bad.append("shells")
        if checks.get("self_intersections"):
            bad.append("self_intersections")
        if checks.get("keep_out_intrusions"):
            bad.append("keep_out_intrusions")
        if checks.get("bore_intrusion_mm", 0) > BORE_TOL_MM or checks.get("bore_intrusion_unsnapped_mm", 0) > 0.5 * checks["cell_mm"]:
            bad.append("bore_intrusion")
        raise DesignError("The generated shape failed its mesh checks (" + ", ".join(bad) + ") and was not "
                          "delivered. Try a larger minimum member size or a higher mass target.")
    check()

    # ---- 4. independent verification
    emit({"type": "phase", "phase": "verify"})
    t = time.perf_counter()
    from .verify import MeshingFailed, verify, verify_voxels

    notes = list(pp.notes)
    try:
        # a draft gets a coarse check unless asked otherwise
        quality = options.get("verify_quality") or ("coarse" if options.get("resolution") == "draft" else "normal")
        ver = verify(pp, mesh, quality=quality, case=None,  # every load case; the worst one is the headline
                     coarse_mesh=lambda k: reconstruct(p, opt["density"], pp.holes, pp.boundary(1), upsample=1,
                                                       coarsen=k, wall_samples=50))
    except MeshingFailed as e:
        from .. import fea

        cases = setup.get("load_cases") or [{"loads": setup.get("loads") or []}]
        ver = verify_voxels(pp, clean_density(p, opt["density"])[0])
        orig = fea.run_fea(pp.spec, {"component": pp.component, "fixtures": setup.get("fixtures"),
                                     "loads": cases[0]["loads"], "quality": "normal"})
        o, r = orig["results"], ver["results"]
        ver["original"] = {**{k: o[k] for k in ("mass_g", "volume_mm3", "max_von_mises_mpa", "p99_von_mises_mpa",
                                                "max_displacement_mm", "safety_factor", "safety_factor_p99")}, "quality": "normal"}
        ver["comparison"] = {"mass_saved_pct": 100 * (1 - r["mass_g"] / o["mass_g"]),
                             "stiffness_ratio": o["max_displacement_mm"] / r["max_displacement_mm"],
                             "deflection_ratio": r["max_displacement_mm"] / o["max_displacement_mm"],
                             "stress_ratio_p99": r["p99_von_mises_mpa"] / o["p99_von_mises_mpa"]}
        ver["fallback_reason"] = str(e)
        if len(cases) > 1:
            ver["notes"].append(f"Only the first of the {len(cases)} load cases was checked this way.")
    times["verify"] = time.perf_counter() - t
    target_sf = p.meta.get("target_sf")
    ver["stress_check"], stress_notes = stress_check(ver, pp.filter_radius_mm, target_sf or TARGET_SF,
                                                     limited=target_sf is not None)
    notes += stress_notes
    stress_limit = None
    if target_sf is not None:  # what was asked, what the optimiser's own model says, what the check says
        sf = float(ver["results"]["safety_factor_p99"])
        o = opt["stress"]
        stress_limit = {"target_sf": float(target_sf), "limit_mpa": o["limit_mpa"], "strength_mpa": p.meta["strength_mpa"],
                        "optimiser_mpa": o["measured_mpa"], "optimiser_sf": p.meta["strength_mpa"] / o["measured_mpa"],
                        "optimiser_met": o["met"], "verified_sf": sf, "reached": ver["stress_check"]["ok"],
                        "method": ver["method"], "from_iteration": o["from_iteration"], "quantile": o["quantile"],
                        "p": o["p"]}
        if o["from_iteration"] is None:
            notes.append("The stress limit never switched on: the run ended before the stage where it starts "
                         "(iteration cap too low). The result is a stiffness-only design.")
        elif stress_limit["reached"]:
            notes.append(f"Stress limit reached: the verified safety factor is {sf:.2f}, at or above the {target_sf:g} "
                         "you asked for.")
    emit({"type": "verify", "method": ver["method"], "results": ver["results"], "comparison": ver["comparison"],
          "seconds": round(times["verify"], 2)})

    if overhang is not None:
        overhang.update(mesh_overhang(mesh["P"], mesh["I"], print_dir))
    if overhang is not None and overhang["enforced"]:
        if overhang["unsupported_voxels"] == 0:
            notes.append(f"Designed to print along {p.overhang} without supports: every solid voxel of the optimised "
                         "design rests on material in the layer below (the 45° rule on the voxel grid).")
        else:
            notes.append(f"{overhang['unsupported_voxels']} of {overhang['solid_voxels']} solid voxels have nothing "
                         f"below them along {p.overhang}; the print rule was not fully met.")
        if overhang["unsupported_kept_voxels"]:
            notes.append(f"The material kept around supports, loads and holes is exempt from the print rule: "
                         f"{overhang['unsupported_kept_voxels']} of its voxels hang free and need supports "
                         "(or a different print direction).")

    # ---- result
    density = float(pp.material["density"])
    mass = checks["volume_mm3"] * density / 1000
    isl, holes = report["islands"], report["holes"]
    if reoptimised:
        notes.append("The first optimisation left a support you picked joined to nothing (a fully held face can carry "
                     "the load alone). The part's own material between it and the nearest used support (the mounting "
                     "flange) was kept, and the optimisation was run again, so the design uses every support.")
    rc = report.get("reconnected") or {}
    if rc.get("count"):
        what = {"support": "support", "load": "loaded area"}
        kinds = sorted(set(rc["kind"]), key=rc["kind"].index)
        notes.append(f"The optimiser left {rc['count']} of the {' and '.join(what[k] + 's' for k in kinds)} you picked joined "
                     f"to nothing (a fully held face can carry the load alone). A strut at least as wide as the minimum member "
                     f"was added along the cheapest path to the rest (+{rc['volume_mm3'] * density / 1000:.2f} g), so the "
                     "part is held the way you asked; the verification analyses it with the strut.")
    if isl["count"]:
        notes.append(f"{isl['count']} unconnected piece{'s' if isl['count'] != 1 else ''} of the optimised design "
                     f"({isl['volume_mm3'] * density / 1000:.2f} g) carried no load and "
                     f"{'were' if isl['count'] != 1 else 'was'} removed.")
    if rc.get("no_room") or rc.get("blocked"):
        notes.append("A support you picked was left joined to nothing, and no strut could join it: "
                     + ("there is no room in the design space for one as wide as the minimum member" if rc.get("no_room")
                        else "it would have sealed a keep-out region inside the part") + ".")
    notes += bore_notes(checks, report, p.meta.get("domain", "part"))
    if holes["lost"]:
        n = len(holes["lost"])
        notes.append(f"{n} of the part's {holes['total']} holes {'are' if n != 1 else 'is'} no longer in the design: "
                     "the optimiser left the material around "
                     f"{'them' if n != 1 else 'it'} unconnected. Raise the mass target if "
                     f"{'those holes are' if n != 1 else 'that hole is'} needed.")
    if report["cavities"]["count"]:
        notes.append(f"{report['cavities']['count']} sealed internal void(s) were filled "
                     f"(+{report['cavities']['filled_mm3'] * density / 1000:.2f} g).")
    notes += wall_notes(checks)
    if checks.get("unsmoothed_vertices") or checks.get("unsnapped_hole_vertices"):
        n, left = checks["self_intersections_before"], []
        if checks.get("unsmoothed_vertices"):
            left.append(f"{checks['unsmoothed_vertices']:,} of {mesh['vertices']:,} vertices were left unsmoothed")
        if checks.get("unsnapped_hole_vertices"):
            left.append(f"{checks['unsnapped_hole_vertices']:,} bore-wall vertices stay within half a cell "
                        f"({0.5 * checks['cell_mm']:.2f} mm) of their cylinder instead of exactly on it")
        notes.append(f"Finishing the surface would have pushed it through itself in {n} place{'s' if n != 1 else ''} "
                     "(features only a few voxels across): " + " and ".join(left) + " there, and the delivered mesh was "
                     "tested again: no self-intersections.")
    st = opt["settle"]
    if not opt["converged"] and st["settled"]:
        notes.append(f"The optimiser ran its full {opt['iterations']} iterations. The design had settled by then: over "
                     f"the last {st['window']} iterations the stiffness measure (compliance) changed by "
                     f"{100 * st['compliance_change']:.2f} % and at most {st['moving']:,} of {st['voxels']:,} voxels "
                     f"({100 * st['moving_share']:.2f} %) were still changing by more than {st['tol']:g} per iteration "
                     f"(largest change in the last one: {opt['change']:.3f}).")
    elif not opt["converged"]:
        notes.append(f"The optimiser stopped at its iteration cap ({opt['iterations']}); the design was still "
                     f"changing slightly (largest density change {opt['change']:.3f}).")
    times["total"] = time.perf_counter() - t0
    return {
        "problem": pp.summary(),
        "component": pp.component,
        "material": {"id": pp.material["id"], "name": pp.material["name"], "density": density},
        "optimisation": {**{k: opt[k] for k in ("iterations", "converged", "compliance", "volume_fraction", "gray_level",
                                                "history", "elements", "dofs", "solver", "timing", "beta", "change", "stress",
                                                "settle")}, "reoptimised": reoptimised},
        "prediction": prediction,
        "mesh": mesh_payload(mesh["P"], mesh["I"]),
        "bbox": mesh["bbox"],
        "checks": checks,
        "report": report,
        "mass": {"original_g": pp.original_mass_g, "target_g": pp.target_mass_g, "generated_g": mass,
                 "saved_pct": 100 * (1 - mass / pp.original_mass_g)},
        "verification": ver,
        "overhang": overhang,
        "stress_limit": stress_limit,
        "limits": [STRESS_ON if (t == STRESS_OFF and stress_limit is not None) else t for t in LIMITS],
        "notes": notes,
        "timing_s": {k: round(v, 2) for k, v in times.items()},
    }


__all__ = ["run", "available", "preview_mesh", "simp_prediction", "wall_notes", "LIMITS", "PAD"]
