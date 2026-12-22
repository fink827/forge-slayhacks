"""A small, fixed-seed version of scripts/sweep_templates.py, plus the exact parameter sets the
full sweep found broken (brief B1, 2026-11-10).

The committed sweep draws 12 random parameter sets per template for the motor mount, the
sheet-metal bracket, the snap-fit clip, the hinge and the standoff, and asserts zero failures.
Parts with real helical threads are left out (the threaded fastener, and standoffs drawn with
helical threads): each takes 2 to 20 s to build, which would put this file far over its
90-second budget. `scripts/sweep_templates.py` covers them (docs/evidence/features/sweep.md)."""
import importlib.util
import os

import pytest

from forge.engine import build_components
from forge.spec import default_spec, resolve
from forge.threads import MAX_TURNS, iso

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "sweep_templates.py")
_spec = importlib.util.spec_from_file_location("sweep_templates", _PATH)
sw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sw)


@pytest.mark.parametrize("tid", ["motor_mount", "sheet_metal_bracket", "snap_fit", "hinge", "standoff"])
def test_random_parameter_sets_build_or_are_refused_clearly(tid):
    jobs = [p for p in sw.cases(tid, 12, seed=1110) if p.get("threads") != "helical"]
    res = [sw.check((tid, p, False)) for p in jobs]
    failed = [(r["reason"], r["params"]) for r in res if r["status"] == "failed"]
    assert not failed, failed
    assert any(r["status"] in ("ok", "flagged") for r in res)       # the sweep does reach the build


@pytest.mark.parametrize("tid", ["wheel", "bracket", "shaft_coupler"])
def test_sets_near_the_defaults_build_or_are_refused_clearly(tid):
    """The full-range sweep of the older part types (2026-11-11) built 0 wheels, 1 bracket and 1
    coupler out of 30 each: random full-range draws are almost always refused. Near the defaults
    (half to twice each number) the build path is exercised; docs/evidence/features/sweep-near.md."""
    res = [sw.check((tid, p, False)) for p in sw.cases(tid, 10, seed=1111, near=True)]
    failed = [(r["reason"], r["params"]) for r in res if r["status"] == "failed"]
    assert not failed, failed
    assert sum(r["status"] == "ok" for r in res) >= 2, [r.get("messages") for r in res]


def spec(tid, **params):
    s = default_spec(tid)
    s["params"].update(params)
    return s


# ----------------------------------------------------------------------------- regressions
@pytest.mark.parametrize("params", [
    # the kernel's helical sweep failed (BRepOffsetAPI_MakePipeShell::MakeSolid) on these
    {"kind": "hex_bolt", "size": "m24", "length": 500.0},
    {"kind": "threaded_rod", "size": "m2", "length": 34.89, "thread_length": 205.11, "clearance": 0.1, "lead_chamfer": False},
    {"kind": "threaded_rod", "size": "1/4_28_unf", "length": 246.08, "thread_length": 262.83, "clearance": 0.02, "lead_chamfer": True},
    # these built, but slower than the app's 45 s CAD timeout
    {"kind": "hex_bolt", "size": "m12x1.25", "length": 173.04, "thread_length": 68.29, "clearance": 0.37, "lead_chamfer": False},
    {"kind": "hex_bolt", "size": "m3", "length": 30.0},             # timed out in the running app: 504 after 45 s
])
def test_fastener_threads_over_the_turn_limit_are_refused_with_a_reason(params):
    errs = resolve(spec("threaded_fastener", **params)).errors
    assert len(errs) == 1 and f"at most {MAX_TURNS} per part" in errs[0] and "can't sweep" in errs[0], errs
    assert "Set a thread length of at most" in errs[0] or "Make it at most" in errs[0]


def test_the_suggested_length_is_accepted():
    P = iso("m3")["P"]
    bolt = spec("threaded_fastener", kind="hex_bolt", size="m3", length=30.0)
    assert any(f"at most {MAX_TURNS * P:g} mm" in e for e in resolve(bolt).errors)
    bolt["params"]["thread_length"] = MAX_TURNS * P                  # the rest of the shank stays plain
    assert resolve(bolt).ok
    assert resolve(spec("threaded_fastener", kind="threaded_rod", size="1/2_13_unc", length=100.0)).ok   # 51.2 turns
    # 51 turns: the first sweep timed it at 49 s only because a 19-minute test run shared the CPU
    assert resolve(spec("threaded_fastener", kind="threaded_rod", size="m5", length=40.84, thread_length=407.71)).ok


@pytest.mark.parametrize("params", [
    {"kind": "female_female", "shape": "round", "size": "m6", "length": 67.71, "across": 57.81, "thread_depth": 86.47,
     "stud_length": 4.49, "threads": "helical", "clearance": 0.13},
    {"kind": "male_female", "shape": "hex", "size": "m2.5", "length": 130.49, "across": 56.45, "thread_depth": 5.62,
     "stud_length": 20.25, "threads": "helical", "clearance": 0.47},
    {"kind": "female_female", "shape": "round", "size": "m3", "length": 175.72, "across": 29.68, "thread_depth": 28.93,
     "stud_length": 43.05, "threads": "helical", "clearance": 0.41},
])
def test_slow_helical_standoffs_are_refused_with_a_way_out(params):
    errs = resolve(spec("standoff", **params)).errors
    assert any("real threads are too long" in e and "Use pilot holes" in e for e in errs), errs
    # the same standoff with pilot holes is fine (unless something else is wrong with it)
    assert not any("real threads" in e for e in resolve(spec("standoff", **{**params, "threads": "pilot"})).errors)


def test_a_custom_part_with_a_tapped_hole_too_deep_is_refused():
    s = default_spec("custom")
    s["params"].update(base_shape="box", length=40, width=40, height=60)
    s["features"] = [{"op": "threaded_hole", "x": 0, "y": 0, "size": "m3", "depth": 0}]          # 60 mm through: 122 turns
    errs = resolve(s).errors
    assert any("M3 thread is too deep" in e and "blind hole at most" in e for e in errs), errs
    s["features"][0]["depth"] = 20                                                            # 41 turns of tap
    assert resolve(s).ok


@pytest.mark.parametrize("tid, par, val, match, fix", [
    # the older-template sweep (2026-11-11) printed "only -27.8 mm of rim" and "Wall … would be -52.28 mm"
    ("spur_gear", "bore_diameter", 60, "Bore too large", "bore_diameter"),
    ("spur_gear", "bore_diameter", 30, "Bore too large", "bore_diameter"),
    ("gear_pair", "pinion_bore", 60, "Pinion bore too large", "pinion_bore"),
    ("gear_pair", "gear_bore", 150, "Gear bore too large", "gear_bore"),
    ("shaft_coupler", "bore_a_diameter", 60, "Bore A", "outer_diameter"),
])
def test_a_too_large_bore_gets_a_size_that_is_accepted(tid, par, val, match, fix):
    import re

    msg = next(e for e in resolve(spec(tid, **{par: val})).errors if match in e)
    assert not re.search(r"-\d", msg), msg
    size = float(re.search(r"at (?:most|least) Ø([\d.]+)", msg).group(1))
    assert not [e for e in resolve(spec(tid, **{par: val, fix: size})).errors if match in e]   # exactly as printed


@pytest.mark.parametrize("tid, params, expect", [
    # parameter sets the older-template sweep refused with "< 0.0 mm" or "within 1 mm of the plate edge"
    ("spur_gear", {"module": 0.6, "teeth": 133, "pressure_angle": 23.39, "backlash": 0.49, "face_width": 193.63,
                   "bore_type": "double_d", "bore_diameter": 111.17, "flat_depth": 14.09, "hub_diameter": 0.0,
                   "hub_length": 74.4, "lightening_holes": 9, "lightening_hole_diameter": 142.14},
     "no room for lightening holes between the hub and the tooth root"),
    ("wheel", {"diameter": 164.98, "width": 136.43, "rim_thickness": 16.47, "web_thickness": 62.69,
               "hub_diameter": 167.67, "hub_extension": 4.75, "bore_diameter": 58.44, "tire_groove": True,
               "tire_groove_width": 81.3, "tire_groove_depth": 24.53, "lightening_holes": 12,
               "lightening_hole_diameter": 37.32, "edge_fillet": 10.27},
     "no room for lightening holes between the hub and the rim"),
    ("wheel", {"diameter": 448.97, "width": 119.26, "rim_thickness": 24.36, "tire_groove": True,
               "tire_groove_width": 169.36, "tire_groove_depth": 11.64, "edge_fillet": 8.16},
     "no room for rim edge rounding"),
    ("mounting_plate", {"length": 763.96, "width": 128.18, "thickness": 27.56, "corner_radius": 78.52,
                        "corner_hole_diameter": 3.06, "corner_hole_inset": 77.3, "pattern": "circular",
                        "circle_count": 28, "circle_pcd": 797.5, "pattern_hole_diameter": 49.55},
     "is outside the plate"),
])
def test_impossible_limits_are_said_plainly(tid, params, expect):
    """No message asks for something "< 0.0 mm"; a hole far off the plate is "outside the plate"."""
    import re

    errs = resolve(spec(tid, **params)).errors
    assert any(expect in e for e in errs), errs
    assert not any("< 0.0" in e or re.search(r"(?<![\w.])-\d", re.sub(r"\([^)]*\)", "", e)) for e in errs), errs   # coordinates aside


BIG_BELT = {"profile": "gt2", "driver_teeth": 138, "driven_teeth": 280, "belt_width": 44.51, "centre_distance": 380.15,
            "driver_bore": 69.77, "driven_bore": 51.84, "base_plate": True, "plate_thickness": 3.04}


def test_a_big_gt2_pulley_keeps_its_cheap_mesh():
    """The older-template sweep (2026-11-11) found this belt drive taking 55 s, over the app's 45 s
    timeout. Volume() reads its driver pulley 0.38 % high (linear-extrusion groove faces), so the
    cheap mesh looked 0.28 % short and was replaced by a 4.3-million-triangle one."""
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.GProp import GProp_GProps

    from forge.engine import mesh_signed_volume, nurbs_volume, tessellate

    _, comps = build_components(spec("belt_drive", **BIG_BELT))
    pulley = comps[0].shape
    ref = nurbs_volume(pulley)
    # independent check of the reference: a mesh 8× finer than the app's (0.01 mm chord), no shortcuts
    BRepMesh_IncrementalMesh(pulley.wrapped, 0.01, False, 0.12, True)
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(pulley.wrapped, g, False, False, True)
    assert g.Mass() == pytest.approx(ref, rel=1e-3)
    assert abs(pulley.Volume() - ref) / ref > 0.0025          # why the old check failed
    BRepTools.Clean_s(pulley.wrapped)
    m = tessellate(pulley, pulley.BoundingBox().DiagonalLength)
    assert m["triangle_count"] < 500_000                      # was 4.3 million
    assert mesh_signed_volume(m["_P"], m["_I"]) == pytest.approx(ref, rel=2.5e-3)


def test_a_thread_at_the_limit_builds():
    """52 turns: under the kernel's sweep limit (64 to 80) and about 20 s to build in full."""
    P = iso("m6")["P"]
    _, (rod,) = build_components(spec("threaded_fastener", kind="threaded_rod", size="m6", length=MAX_TURNS * P,
                                      lead_chamfer=False))
    assert rod.shape.isValid() and len(rod.shape.Solids()) == 1
