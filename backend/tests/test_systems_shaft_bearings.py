"""The calculated "Shaft and bearings" checks of the gearbox and the gripper (systems/shaft.py).
Hand-worked numbers are written out here from the formulas, not read back from the code."""
import math

import numpy as np

import pytest

from forge.systems import examples, shaft
from forge.systems.build import assemble, check_for_change
from forge.systems.graph import apply_change
from forge.systems.library import LIBRARY


def _c(built, cid):
    return next(c for c in built.checks if c["id"] == cid)


def _thin(example, gear, d, material=None):
    """The example with its shaft not tied to the bearing's bore: a plain d mm shaft (the gear's hub kept at 8 mm)."""
    s = example()
    s["links"] = [l for l in s["links"] if l["set"] not in ("shaft.diameter", f"{gear}.hub_diameter")]
    for p in s["parts"]:
        if p["id"] == "shaft":
            p["params"]["diameter"] = d
            if material:
                p["material"] = material
        if p["id"] == gear:
            p["params"]["hub_diameter"] = 8.0
            if p["params"].get("flat_depth") == 1.0:     # the bought shaft's 1 mm flat on a 3 mm shaft is 0.33 radii from the axis, outside
                p["params"]["flat_depth"] = 0.5          # the solver's range (0.5 to 0.98): a 0.5 mm flat keeps it inside, at 0.67
    return assemble(s)


@pytest.fixture(scope="module")
def gearbox():
    return assemble(examples.gear_reduction())


@pytest.fixture(scope="module")
def gripper():
    return assemble(examples.gripper())


def test_von_mises_by_hand():
    # M = 1000 N·mm, T = 300 N·mm, d = 5 mm: d³ = 125
    sb, tau, vm = shaft.von_mises(1000.0, 300.0, 5.0)
    assert sb == pytest.approx(32 * 1000 / (math.pi * 125))      # 81.49 MPa
    assert tau == pytest.approx(16 * 300 / (math.pi * 125))      # 12.22 MPa
    assert vm == pytest.approx(math.sqrt(81.4873 ** 2 + 3 * 12.2231 ** 2), rel=1e-4)    # 84.2 MPa
    assert shaft.von_mises(0.0, 0.0, 5.0)[2] == 0.0


def test_bearing_625_rating_is_recorded_with_its_source():
    item = LIBRARY["bearing_625"]
    assert item.props["static_load_rating_n"] == 380.0           # SKF 625-2Z: 0.38 kN
    assert "https://www.skf.com/group/products/rolling-bearings/ball-bearings/deep-groove-ball-bearings/productid-625-2Z" in item.source
    assert "static_load_rating_n" not in LIBRARY["bearing_626"].props       # no page read for the others


def test_gearbox_shaft_check_against_a_hand_calculation(gearbox):
    c = _c(gearbox, "shaft_stress")
    assert c["basis"] == "calculated" and c["gate"] is False and "π d³" in c["formula"] and c["assumptions"]
    n = c["numbers"]
    hold = float(gearbox.resolved.values["motor"]["holding_torque_ncm"])
    module, z1, z2, lf = 1.5, 18, 45, 2.0
    f_t = hold * 10 / (module * z1 / 2)                          # N, at the pinion's pitch radius
    f = f_t / math.cos(math.radians(20))                         # √(F_t² + F_r²) with F_r = F_t tan 20°
    assert n["torque_nmm"] == pytest.approx(lf * f_t * module * z2 / 2)             # F_t at the gear's pitch radius
    # the lever rule on the two bearings, with the distances the build measured; the worst section is the gear's
    from forge.systems import strength as st
    ms = st.mesh_statics(gearbox)
    sa, sb_ = (b["s_mm"] for b in ms["bearings"])
    fr = st._frame(gearbox, "shaft.axis")
    s_load = float((ms["point_mm"] - fr[:3, 3]) @ fr[:3, 2])
    assert n["s_mm"] == pytest.approx(s_load, abs=0.02)
    assert n["moment_nmm"] == pytest.approx(lf * f * (s_load - sa) * (sb_ - s_load) / (sb_ - sa), rel=1e-6)
    # the bought 5 mm D-shaft, flat 1 mm deep (1.5 mm from the axis): the flat takes material from one side, so the centroid moves
    # and the far fibre sits 2.18 mm from it. An independent integration of that D-section (4000 strips) gives I = 18.62 mm⁴ and
    # σ = M c / I = 62.71 MPa for a moment about the flat's own axis, the worst direction; the gear's load falls a little off it
    assert n["sigma_b_mpa"] > 32 * n["moment_nmm"] / (math.pi * 5 ** 3)
    assert n["sigma_b_mpa"] <= n["moment_nmm"] * 2.183282 / 18.6223 * (1 + 1e-6)
    assert n["sigma_b_mpa"] == pytest.approx(n["moment_nmm"] * 2.183282 / 18.6223, rel=0.02)
    # shear: the flat's solved peak, two-sided. Independent reference: a method-of-fundamental-solutions solution of Prandtl's
    # ∇²φ = −2 (φ = −r²/2 + 70 harmonic terms fitted to φ = 0 on the boundary, 8000 points, boundary residual 1.6e-3 mm²),
    # τ_max / T = max |∇φ| / 2∫φ dA = 0.06904 MPa per N·mm for the flat 1.5 mm from the axis of the Ø5 shaft. The same method
    # gives 0.05590 for the 2.0 mm flat (the other script's 0.0559) and 0.040744 for the round (exact 16/(π d³)), so it is
    # trusted to 0.1 %; the tolerance is 0.5 %, a row-only coefficient of 0.2 or a shifted flat does not pass
    assert n["tau_mpa"] == pytest.approx(0.06904 * n["torque_nmm"], rel=0.005)
    assert n["tau_mpa"] > 16 * n["torque_nmm"] / (math.pi * 5 ** 3)               # above the full round's
    # the transverse force through the gear's section adds its own shear (2V/A for the round with a flat; both maxima added)
    shears = [ms["force"] * lf * (sb_ - s_load) / (sb_ - sa), ms["force"] * lf * (s_load - sa) / (sb_ - sa)]     # the two bearings' reactions
    assert min(abs(n["transverse_force_n"] - v) for v in shears) < 1e-6 * shears[0]
    assert n["tau_transverse_mpa"] == pytest.approx(2 * n["transverse_force_n"] / n["area_mm2"])
    # eng-fix 2026-12-14: the worst stretch has the flat, so the combined stress carries the assumed factor of 2
    assert n["stress_concentration"] == shaft.KT_FLAT == 2.0
    assert n["von_mises_mpa"] == pytest.approx(2.0 * math.sqrt(n["sigma_b_mpa"] ** 2 + 3 * (n["tau_mpa"] + n["tau_transverse_mpa"]) ** 2))
    assert n["safety_factor"] == pytest.approx(1700 / n["von_mises_mpa"])           # steel100cr6 yield from the materials table
    assert c["status"] == ("pass" if n["safety_factor"] >= 2 else "warn" if n["safety_factor"] >= 1 else "fail")
    assert "Elastic yield screening" in c["detail"]


def test_flat_torsion_solver_converges_for_the_bought_shafts_flat():
    """The bought shaft's flat is 1.5 mm from the axis (0.6 of the radius): its peak shear per N·mm settles with the cells."""
    k = {n: shaft.flat_torsion_k(0.6, n) / 2.5 ** 3 for n in (80, 160, 320)}
    assert abs(k[320] - k[160]) < abs(k[160] - k[80])
    assert abs(k[320] - k[160]) / k[320] < 0.005
    assert k[320] == pytest.approx(0.06904, rel=0.005)                # the independent fundamental-solutions value (see the hand test)


def test_flat_torsion_solver_matches_the_independent_reference_and_converges():
    """A round of radius 2.5 mm with a flat 2.0 mm from its axis (the stock gearbox shaft): the boundary-fitted solution
    of another script gave 0.05566, 0.05581, 0.05587, 0.05589 MPa per N·mm at 80, 160, 320 and 480 cells."""
    k = {n: shaft.flat_torsion_k(0.8, n) / 2.5 ** 3 for n in (80, 160, 320)}
    for n, ref in ((80, 0.05566), (160, 0.05581), (320, 0.05587)):
        assert k[n] == pytest.approx(ref, rel=2e-3), n
    assert abs(k[320] - k[160]) < abs(k[160] - k[80])                 # the steps shrink
    assert abs(k[320] - k[160]) / k[320] < 0.003                      # and the last one is under 0.3 %


def test_flat_torsion_solver_gives_the_round_when_there_is_no_flat():
    for n in (160, 320):
        assert shaft.flat_torsion_k(1.0, n) == pytest.approx(2 / math.pi, rel=1e-3)      # 16 / (π d³) with r = 1


def test_closed_forms_by_hand():
    round_ = {"family": "round", "geo": {"r": 2.5}}
    assert shaft.torsion_tau(round_, 1000.0)[0] == pytest.approx(16 * 1000 / (math.pi * 5 ** 3))          # 40.74 MPa
    ring = {"family": "hollow", "geo": {"ro": 2.0, "ri": 1.9}}      # outer radius 2, inner radius 1.9: J = π (2⁴ − 1.9⁴) / 2
    assert shaft.torsion_tau(ring, 600.0)[0] == pytest.approx(600 * 2.0 / (math.pi * (2 ** 4 - 1.9 ** 4) / 2))   # 257.4 MPa
    assert shaft.torsion_tau(ring, 600.0)[0] > 3 * shaft.torsion_tau({"family": "round", "geo": {"r": 2.0}}, 600.0)[0] * 0.9
    assert shaft.torsion_tau({"family": None, "geo": "its outline is a square"}, 600.0) == (None, "its outline is a square")
    shallow = {"family": "flat", "geo": {"r": 2.5, "flat": 1.0}}     # a flat 0.4 radii from the axis: outside the solved range
    assert shaft.torsion_tau(shallow, 600.0)[0] is None


def test_outlines_are_classified_from_the_solid_s_own_edges():
    import cadquery as cq

    def top(wp):
        return max((f for f in wp.val().Faces() if abs(f.normalAt().z) > 0.99), key=lambda f: f.Center().z)
    assert shaft._classify(top(cq.Workplane("XY").circle(2.5).extrude(3)))[0] == "round"
    fam, geo = shaft._classify(top(cq.Workplane("XY").circle(2).circle(1.9).extrude(3)))
    assert fam == "hollow" and geo == {"ro": pytest.approx(2.0), "ri": pytest.approx(1.9)}
    d = cq.Workplane("XY").circle(2.5).extrude(3).cut(cq.Workplane("XY").box(10, 1, 10).translate((0, 2.5, 0)))
    fam, geo = shaft._classify(top(d))                                   # box covers y from 2.0 up: the flat is 2.0 from the axis
    assert fam == "flat" and geo["flat"] == pytest.approx(2.0) and geo["r"] == pytest.approx(2.5)
    assert shaft._classify(top(cq.Workplane("XY").rect(5, 5).extrude(3)))[0] is None


def test_bending_on_the_real_section_is_not_the_round_one():
    t = np.linspace(0, 2 * np.pi, 400, endpoint=False)
    e = np.stack([4 * np.cos(t), 1 * np.sin(t)], axis=1)       # 8 × 2 ellipse: I about u = π a b³ / 4, about v = π a³ b / 4
    sec = {"boundary": e, "iten": np.array([[math.pi * 4 * 1 / 4, 0], [0, math.pi * 64 / 4]])}
    assert shaft.bending_stress(sec, np.array([100.0, 0.0])) == pytest.approx(100 * 1 / (math.pi * 4 / 4), rel=1e-3)
    assert shaft.bending_stress(sec, np.array([0.0, 100.0])) == pytest.approx(100 * 4 / (math.pi * 64 / 4), rel=1e-3)


def test_gearbox_bearing_check_uses_c0_and_the_larger_load(gearbox):
    c = _c(gearbox, "bearing_load")
    assert c["basis"] == "calculated" and c["gate"] is False and c["formula"]
    n = c["numbers"]
    assert n["c0_n"] == 380.0
    assert n["static_safety_factor"] == pytest.approx(380.0 / n["radial_n"])
    assert "skf.com" in " ".join(c["assumptions"])
    assert c["status"] == "pass"


def test_gripper_shaft_carries_no_torque_and_both_checks_pass(gripper):
    c = _c(gripper, "shaft_stress")
    assert c["numbers"]["torque_nmm"] == 0.0 and c["numbers"]["tau_mpa"] == 0.0
    n = c["numbers"]
    sigma = 32 * n["moment_nmm"] / (math.pi * 5 ** 3)                                # round, 5 mm
    tau_v = 1.5 * n["transverse_force_n"] / (math.pi * 2.5 ** 2)                   # 3V/2A of the same round (the peak, not Jourawski's average)
    assert n["tau_transverse_mpa"] == pytest.approx(tau_v, rel=1e-6)
    assert n["von_mises_mpa"] == pytest.approx(math.sqrt(sigma ** 2 + 3 * tau_v ** 2), rel=1e-3)
    assert c["basis"] == "calculated" and c["gate"] is False
    assert _c(gripper, "bearing_load")["status"] == "pass" and c["status"] == "pass"


def test_a_thin_shaft_fails(gearbox):
    # eng-fix 2026-12-14: in the hardened bearing steel a 3 mm shaft was a warning (1 to 2); with the factor of 2 assumed at
    # its flat it is under 1 and fails (half of what it was); the same shaft in 1018 steel (370 MPa) fails as before
    hard = _c(_thin(examples.gear_reduction, "gear", 3.0), "shaft_stress")
    assert hard["status"] == "fail" and 0.5 < hard["numbers"]["safety_factor"] < 1.0 and hard["numbers"]["stress_concentration"] == 2.0
    thin = _thin(examples.gear_reduction, "gear", 3.0, material="steel1018")
    c = _c(thin, "shaft_stress")
    assert c["status"] == "fail" and c["numbers"]["safety_factor"] < 1
    assert c["numbers"]["area_mm2"] < math.pi * 1.5 ** 2 + 1e-6    # measured on the 3 mm shaft's section
    assert c["numbers"]["von_mises_mpa"] > _c(gearbox, "shaft_stress")["numbers"]["von_mises_mpa"] * 4
    assert c["gate"] is False                                      # it reports; it does not refuse the build


def test_a_thin_gripper_shaft_fails_too():
    c = _c(_thin(examples.gripper, "gear_b", 2.0), "shaft_stress")
    assert c["status"] == "fail"


def test_change_system_moves_the_result(gearbox):
    swap = [{"part": "bearing_back", "hardware": "bearing_626"}, {"part": "bearing_front", "hardware": "bearing_626"}]
    ch = apply_change(gearbox.resolved.canonical(), swap, check_for_change)
    assert ch.ok, ch.errors
    after = _c(ch.result, "shaft_stress")["numbers"]                # a 6 mm shaft in 6 mm bearings
    assert after["area_mm2"] > _c(gearbox, "shaft_stress")["numbers"]["area_mm2"]
    assert after["safety_factor"] > _c(gearbox, "shaft_stress")["numbers"]["safety_factor"]
    # and the bearing check, for a bearing no maker's page was read for, is not checked
    b = _c(ch.result, "bearing_load")
    assert b["status"] == "unknown" and b["basis"] == "not checked" and "bearing_626" in b["detail"]


def test_a_change_of_the_gear_moves_the_load(gearbox):
    ch = apply_change(gearbox.resolved.canonical(), [{"part": "pinion", "param": "module", "value": 1.25}], check_for_change)
    assert ch.ok, ch.errors
    assert _c(ch.result, "shaft_stress")["numbers"]["moment_nmm"] != _c(gearbox, "shaft_stress")["numbers"]["moment_nmm"]


def test_no_rating_on_record_is_unknown_never_pass(monkeypatch):
    monkeypatch.setitem(LIBRARY["bearing_625"].props, "static_load_rating_n", None)
    built = assemble(examples.gear_reduction())
    b = _c(built, "bearing_load")
    assert b["status"] == "unknown" and b["basis"] == "not checked" and b["gate"] is False
    assert "C0" in b["detail"] and "nothing is assumed" in b["detail"]
    assert _c(built, "shaft_stress")["status"] in ("pass", "warn", "fail")      # the shaft does not depend on it


def test_a_groove_off_the_gear_is_found_and_fails():
    """A 2.5 mm groove outside the bearings, on the way the torque goes: the gear's own section is the same as ever."""
    raw = examples.gear_reduction()
    shaft_part = next(p for p in raw["parts"] if p["id"] == "shaft")
    shaft_part["material"] = "steel1018"     # in the hardened 100Cr6 (1700 MPa) this neck is a warning; the groove test wants the 370 MPa steel
    shaft_part["features"].append(
        {"op": "revolve", "mode": "cut", "profile": [[1.25, 32], [3, 32], [3, 33], [1.25, 33]]})
    built = assemble(raw)
    c = _c(built, "shaft_stress")
    assert c["status"] == "fail" and 31 < c["numbers"]["s_mm"] < 34
    assert c["numbers"]["area_mm2"] == pytest.approx(math.pi * 1.25 ** 2, rel=0.01)
    assert c["numbers"]["safety_factor"] < 0.3
    assert c["gate"] is False and built.failing == []


def test_a_groove_a_micron_wide_is_measured_not_the_stock_beside_it():
    raw = examples.gear_reduction()
    shaft_part = next(p for p in raw["parts"] if p["id"] == "shaft")
    shaft_part["material"] = "steel1018"     # in the hardened 100Cr6 (1700 MPa) this neck is a warning; the groove test wants the 370 MPa steel
    shaft_part["features"].append(
        {"op": "revolve", "mode": "cut", "profile": [[1.25, 32], [3, 32], [3, 32.001], [1.25, 32.001]]})
    c = _c(assemble(raw), "shaft_stress")
    assert c["status"] == "fail" and c["numbers"]["area_mm2"] == pytest.approx(math.pi * 1.25 ** 2, rel=0.01)
    assert c["numbers"]["safety_factor"] < 0.3


def test_a_shape_with_no_torsion_solution_that_carries_torque_is_unknown_not_pass(monkeypatch):
    monkeypatch.setattr(shaft, "torsion_tau", lambda sec, t: (None, "its outline is a square") if sec["family"] != "round" else (2 * t / (math.pi * sec["geo"]["r"] ** 3), "round"))
    c = _c(assemble(examples.gear_reduction()), "shaft_stress")
    assert c["status"] == "unknown" and c["basis"] == "not checked" and "no torsion solution" in c["detail"]
    assert "square" in c["detail"]


def test_a_gripper_shaft_section_change_under_load_is_found():
    s = examples.gripper()
    s["links"] = [l for l in s["links"] if l["set"] not in ("shaft.diameter", "gear_b.hub_diameter")]
    for p in s["parts"]:
        if p["id"] == "shaft":
            p["params"]["diameter"] = 5.0
            p["features"].append({"op": "revolve", "mode": "cut", "profile": [[1.0, 13], [3, 13], [3, 15], [1.0, 15]]})
        if p["id"] == "gear_b":
            p["params"]["hub_diameter"] = 8.0
    c = _c(assemble(s), "shaft_stress")
    assert 12.9 < c["numbers"]["s_mm"] < 15.1 and c["numbers"]["area_mm2"] < math.pi * 1.01 ** 2
    assert c["status"] == "fail"


def test_a_mixed_pair_with_one_unrated_bearing_is_unknown_not_pass():
    raw = examples.gear_reduction()
    next(p for p in raw["parts"] if p["id"] == "bearing_front")["hardware"] = "bearing_626"
    b = _c(assemble(raw), "bearing_load")
    assert b["status"] == "unknown" and b["basis"] == "not checked" and "bearing_626" in b["detail"]
    assert "Back bearing" in b["detail"] and "8.0" in b["detail"]           # what is known is still said


def test_a_known_bearing_failure_is_kept_when_the_other_is_unrated(monkeypatch):
    monkeypatch.setitem(LIBRARY["bearing_625"].props, "static_load_rating_n", 30.0)       # below the 46.5 N load
    raw = examples.gear_reduction()
    next(p for p in raw["parts"] if p["id"] == "bearing_front")["hardware"] = "bearing_626"
    b = _c(assemble(raw), "bearing_load")
    assert b["status"] == "fail" and b["numbers"]["static_safety_factor"] < 1


def test_the_bearing_text_says_what_the_rating_belongs_to(gearbox):
    b = _c(gearbox, "bearing_load")
    assert "SKF 625-2Z" in b["detail"] and any("SKF 625-2Z" in a for a in b["assumptions"])


def test_a_tilted_shaft_s_thin_groove_still_cuts_the_stretches():
    """The extents are measured along the shaft's own axis: a 1 µm groove at 32 mm, the whole shaft turned 30° about x."""
    import cadquery as cq
    shaft_ = cq.Workplane("XY").circle(2.5).extrude(40)
    groove = cq.Workplane("XY").workplane(offset=32).circle(2.5).circle(1.25).extrude(0.001)
    solid = shaft_.cut(groove).rotate((0, 0, 0), (1, 0, 0), 30).val()
    z = np.array([0.0, -math.sin(math.radians(30)), math.cos(math.radians(30))])
    cuts = sorted(shaft.face_cuts(solid, np.zeros(3), z))
    assert any(abs(c - 32.0) < 1e-3 for c in cuts) and any(abs(c - 32.001) < 1e-3 for c in cuts)
    assert not any(30.5 < c < 31.5 for c in cuts)              # no cut the world's boxes would have invented


def test_a_small_cap_is_not_solved_as_the_large_segment():
    import cadquery as cq
    disk = cq.Workplane("XY").circle(2.5).extrude(3)
    cap = disk.intersect(cq.Workplane("XY").box(10, 10, 10).translate((0, 2.0 + 5, 0)))           # y >= 2.0
    big = disk.cut(cq.Workplane("XY").box(10, 10, 10).translate((0, 2.0 + 5, 0)))
    top = lambda wp: max((f for f in wp.val().Faces() if abs(f.normalAt().z) > 0.99), key=lambda f: f.Center().z)
    fam, why = shaft._classify(top(cap))
    assert fam is None and "cap" in why
    assert shaft._classify(top(big))[0] == "flat"


def test_a_flat_too_shallow_to_resolve_is_unknown_not_an_exception():
    sec = {"family": "flat", "geo": {"r": 2.5, "flat": 2.49975}}
    tau, why = shaft.torsion_tau(sec, 100.0)
    assert tau is None and "solved range" in why
    near = shaft.torsion_tau({"family": "flat", "geo": {"r": 2.5, "flat": 2.4}}, 100.0)[0]       # 0.96 radii: inside the range
    assert 2 * 100 / (math.pi * 2.5 ** 3) < near < 1.4 * 2 * 100 / (math.pi * 2.5 ** 3)          # above the round, near it


def test_an_unloaded_rated_bearing_with_an_unrated_one_is_unknown_not_a_crash(monkeypatch):
    from types import SimpleNamespace as NS
    spec = NS(part=lambda i: NS(hardware={"a": "bearing_625", "b": "bearing_626"}[i]))
    built = NS(resolved=NS(spec=spec), parts={"a": NS(label="Back bearing"), "b": NS(label="Front bearing")})
    d = {"bearings": [{"id": "a", "radial_n": 0.0}, {"id": "b", "radial_n": 45.5}], "load": "test"}
    c = shaft._bearing(built, d, 2.0, "bearing_load", "Bearing load")
    assert c["status"] == "unknown" and "bearing_626" in c["detail"] and "no load" in c["detail"]
    d["bearings"][1]["radial_n"] = 0.0
    c = shaft._bearing(built, {**d, "bearings": [d["bearings"][0]]}, 2.0, "bearing_load", "Bearing load")
    assert c["status"] == "pass" and c["numbers"]["static_safety_factor"] is None


def _fixture_check(shape, d_override=None, torque=1100.0, toward=1):
    """The shaft check on a bare 40 mm shaft solid with a supplied load case: torque only, from 15 mm toward `toward`."""
    from types import SimpleNamespace as NS
    from unittest.mock import patch
    p = NS(world=[NS(shape=shape)], transform=np.eye(4), label="Fixture shaft",
           interfaces={"axis": NS(length=40, matrix=lambda: np.eye(4))})
    spec = NS(duty=NS(kind="gear_drive"), part=lambda _: NS(made_of="steel1018", hardware="bearing_625"))
    built = NS(parts={"shaft": p}, resolved=NS(spec=spec))
    d = d_override or {"shaft": "shaft", "extra_s": [15], "cases": [
        {"items": [], "torque": torque, "from": 15, "toward": toward, "name": "pure torque"}],
        "bearings": [{"id": "shaft", "radial_n": 0}], "load": "fixture", "torque_words": "fixture"}
    with patch.object(shaft, "_gearbox", return_value=d):
        return shaft.checks(built)[0]


def _stock():
    import cadquery as cq
    return cq.Workplane("XY").circle(2.5).extrude(40).val()


def _fails(c, sf=None, rel=0.02):
    """A calculated fail (never a pass), with the safety factor if given."""
    assert c["status"] == "fail" and c["basis"] == "calculated", c["detail"]
    if sf is not None:
        assert c["numbers"]["safety_factor"] == pytest.approx(sf, rel=rel)


def _not_a_number(c, *words):
    assert not c.get("numbers"), "no safety factor is given"
    assert c["status"] == "unknown" and c["basis"] == "not checked"
    assert all(w in c["detail"] for w in words), c["detail"]


def test_a_rounded_groove_is_outside_the_supported_family_and_not_checked():
    """A torus groove (waist radius 1.25 mm at 32 mm). The old nearest-approach search found it (0.596); the rule now
    is that a torus face in a loaded stretch has no number, and the check says which face and where."""
    import cadquery as cq
    c = _fixture_check(_stock().cut(cq.Solid.makeTorus(3.25, 2, (0, 0, 32), (0, 0, 1))))
    _not_a_number(c, "torus", "30.145950 to 33.854050 mm")


def test_a_nanometre_wide_groove_is_not_checked_never_a_pass():
    import cadquery as cq
    for w in (1e-6, 2e-6, 3e-7, 6e-7):
        g = cq.Workplane("XY").workplane(offset=32).circle(3).circle(1.25).extrude(w).val()
        shape = _stock().cut(g)
        # this kernel splits the shaft in two solids at 3e-7 to 6e-7 mm (the solid rule); at 1e-6 and 2e-6 it is the width rule
        c = _fixture_check(shape)
        if len(shape.Solids()) > 1:
            _not_a_number(c, "shell")
        else:
            _fails(c, 0.596)                      # the neck's own faces say it is the 1.25 mm round: nothing is skipped


def test_a_spherical_bulge_in_a_bore_is_not_checked_never_a_pass():
    """Codex's fixture: a 1 mm bore into a 2.45 mm sphere at 32 mm, in a 2.5 mm shaft (minimum wall 0.05 mm: 0.37)."""
    import cadquery as cq
    stock = _stock()
    bore = cq.Solid.makeCylinder(1, 40, (0, 0, 0)).fuse(cq.Solid.makeSphere(2.45, (0, 0, 32), angleDegrees1=-90))
    _not_a_number(_fixture_check(stock.cut(bore)), "sphere", "29.763373 to 34.236627 mm")


def test_a_cone_taper_under_bending_is_not_checked_never_a_pass():
    """Codex's fixture: a cone from radius 1 to 4 mm over 10 to 30 mm, balanced radial forces (exact SF 0.92)."""
    import cadquery as cq
    cyl = lambda r, ln, z: cq.Solid.makeCylinder(r, ln, (0, 0, z))
    taper = cyl(2.5, 10, 0).fuse(cq.Solid.makeCone(1, 4, 20, (0, 0, 10))).fuse(cyl(4, 10, 30))
    items = [(s_, np.array([f, 0, 0])) for s_, f in [(10, 320), (30, -320 * 29 / 9), (39, 320 * 20 / 9)]]
    d = {"shaft": "shaft", "extra_s": [0, 10, 30, 39], "cases": [{"items": items, "torque": 0, "from": 0, "toward": 1, "name": "bend"}],
         "bearings": [{"id": "shaft", "radial_n": 0}], "load": "fixture", "torque_words": "fixture"}
    _not_a_number(_fixture_check(taper, d_override=d), "cone", "10.000000 to 30.000000 mm")


def test_a_cross_hole_and_a_tilted_solid_are_not_checked():
    import cadquery as cq
    _not_a_number(_fixture_check(_stock().cut(cq.Solid.makeCylinder(1.3, 8, (-4, 0, 32), (1, 0, 0)))), "not coaxial")
    tilted = cq.Workplane("XY").circle(2.5).extrude(40).rotate((0, 0, 0), (1, 0, 0), 30).val()   # the solid is not on the frame's axis
    _not_a_number(_fixture_check(tilted), "not coaxial")


def test_a_chamfer_or_a_fillet_in_a_loaded_stretch_is_not_checked():
    import cadquery as cq
    chamfered = cq.Workplane("XY").circle(2.5).extrude(40).faces(">Z").chamfer(0.3).val()     # the end carries the torque (toward the front)
    _not_a_number(_fixture_check(chamfered), "cone", "39.700000 to 40.000000 mm")
    filleted = cq.Workplane("XY").circle(2.5).extrude(40).faces(">Z").fillet(0.3).val()
    _not_a_number(_fixture_check(filleted), "torus", "39.700000 to 40.000000 mm")


def test_a_cap_side_flat_that_carries_torque_is_not_checked():
    import cadquery as cq
    cap = cq.Workplane("XY").circle(2.5).extrude(40).intersect(cq.Workplane("XY").box(10, 10, 60).translate((0, 2.0 + 5, 20))).val()
    _not_a_number(_fixture_check(cap), "cap")


def _bend_d(items, extra, torque=0.0, start=0.0, toward=1):
    return {"shaft": "shaft", "extra_s": [start, *extra], "cases": [{"items": items, "torque": torque, "from": start, "toward": toward, "name": "bend"}],
            "bearings": [{"id": "shaft", "radial_n": 0}], "load": "fixture", "torque_words": "fixture"}


def _bend30():
    return _bend_d([(s_, np.array([f, 0.0, 0.0])) for s_, f in [(10, 30), (20, -60), (30, 30)]], (10, 20, 30))


def test_an_enclosed_sphere_is_not_checked_whatever_side_its_seam_is_on():
    """Codex review 6, high 1: the face's extent is its whole surface (12.05 to 16.95 mm), not its seam's edge (to 14.5)."""
    import cadquery as cq
    sphere = cq.Solid.makeSphere(2.45, (0, 0, 0), angleDegrees1=-90).rotate((0, 0, 0), (0, 1, 0), 90).translate((0, 0, 14.5))
    shape = _stock().cut(sphere)
    sp = [f for f in shaft.unsupported_faces(shape, np.zeros(3), np.array([0.0, 0, 1])) if f["type"] == "sphere"]
    assert sp and sp[0]["s_lo"] == pytest.approx(12.05, abs=1e-3) and sp[0]["s_hi"] == pytest.approx(16.95, abs=1e-3)
    _not_a_number(_fixture_check(shape, torque=300), "shell")


def test_a_sphere_face_on_an_open_cavity_is_judged_by_its_whole_surface():
    """The same extents with the sphere open to the bore (one shell): the torque path from 15 mm meets its 16.95 mm end."""
    import cadquery as cq
    bore = cq.Solid.makeCylinder(1, 40, (0, 0, 0)).fuse(
        cq.Solid.makeSphere(2.45, (0, 0, 0), angleDegrees1=-90).rotate((0, 0, 0), (0, 1, 0), 90).translate((0, 0, 14.5)))
    _not_a_number(_fixture_check(_stock().cut(bore), torque=300), "sphere", "12.263373 to 16.736627")


def test_an_enclosed_void_is_not_checked_round_or_annular():
    """Review 6, high 2: a shaft with two shells is not checked (an annular void used to pass as its 2 mm core)."""
    import cadquery as cq
    ring = cq.Solid.makeCylinder(2.4, 2, (0, 0, 31)).cut(cq.Solid.makeCylinder(2.0, 2, (0, 0, 31)))
    shape = _stock().cut(ring)
    assert len(shape.Shells()) == 2
    _not_a_number(_fixture_check(shape), "shell")
    _not_a_number(_fixture_check(_stock().cut(cq.Solid.makeCylinder(2.4, 2, (0, 0, 31)))), "shell")


def test_a_slice_in_two_regions_is_not_one_supported_section():
    import cadquery as cq
    ring = cq.Solid.makeCylinder(2.4, 2, (0, 0, 31)).cut(cq.Solid.makeCylinder(2.0, 2, (0, 0, 31)))
    p_shape = _stock().cut(ring)
    from types import SimpleNamespace as NS
    p = NS(world=[NS(shape=p_shape)], transform=np.eye(4), interfaces={"axis": NS(length=40, matrix=lambda: np.eye(4))})
    sec = shaft.section(NS(parts={"shaft": p}), "shaft", 32.0, 0.005)
    assert sec["family"] is None and "separate regions" in sec["geo"]


def test_bending_alone_needs_the_same_outline_family_as_torsion():
    """Review 6, medium 1: two flats, a flat plus a bore, a flat at 0.4 r or at 0.99 r are not checked under bending."""
    import cadquery as cq
    box = lambda y: cq.Solid.makeBox(8, 3, 40, (-4, y, 0))
    flat = _stock().cut(box(2))
    shapes = {"two flats": flat.cut(box(-5)), "flat plus bore": flat.cut(cq.Solid.makeCylinder(1, 40)),
              "flat at 0.4 r": _stock().cut(box(1)), "flat at 0.99 r": _stock().cut(box(2.475))}
    for name, shape in shapes.items():
        c = _fixture_check(shape, d_override=_bend30())
        assert c["status"] == "unknown" and c["basis"] == "not checked", name
    ok = _fixture_check(flat, d_override=_bend30())                         # a flat at 0.8 r: inside the family
    assert ok["status"] == "pass" and ok["basis"] == "calculated"


def test_a_chamfer_wholly_on_the_unloaded_side_of_the_torque_entry_is_not_swept_in():
    """Review 6, medium 2: torque entering at 39.999999 mm toward the back; the 1e-6 mm chamfer at the +Z end is not on its path."""
    import cadquery as cq
    for side, at, toward in ((">Z", 39.999999, -1), ("<Z", 0.000001, 1)):
        shape = cq.Workplane(obj=_stock()).faces(side).chamfer(0.000001).val()
        c = _fixture_check(shape, d_override=_bend_d([], (), torque=1100.0, start=at, toward=toward))
        assert c["status"] in ("pass", "warn") and c["basis"] == "calculated", (side, c["detail"])


def test_roundoff_does_not_put_bending_on_a_free_end():
    """Review 6, medium 3: forces +0.1, -0.2, +0.1 N balance; the overhang beyond 30 mm (with a 0.3 mm chamfer) carries none."""
    import cadquery as cq
    shape = cq.Workplane(obj=_stock()).faces(">Z").chamfer(0.3).val()
    items = [(s_, np.array([k * 0.1, 0.0, 0.0])) for s_, k in [(10, 1), (20, -2), (30, 1)]]
    c = _fixture_check(shape, d_override=_bend_d(items, (10, 20, 30)))
    assert c["status"] in ("pass", "warn") and c["basis"] == "calculated", c["detail"]


def test_a_flat_a_hair_off_parallel_is_not_a_flat():
    """Review 6, low 1: the flat's cutter turned by 0.00005 degrees: not parallel to the axis."""
    import cadquery as cq
    tool = cq.Solid.makeBox(8, 3, 60, (-4, 2, -10)).rotate((0, 2, 0), (1, 2, 0), 0.00005)
    faces = shaft.unsupported_faces(_stock().cut(tool), np.zeros(3), np.array([0.0, 0, 1]))
    assert any(f["why"] == "a plane tilted to the axis" for f in faces)


def test_the_range_of_what_is_rejected_is_given_to_the_micron():
    import cadquery as cq
    shape = cq.Workplane(obj=_stock()).faces(">Z").chamfer(0.3).val()
    _not_a_number(_fixture_check(shape), "39.700000 to 40.000000 mm")
    g = cq.Workplane("XY").workplane(offset=32).circle(3).circle(1.25).extrude(0.0004999).val()
    _fails(_fixture_check(_stock().cut(g)), 0.596)                       # 0.5 µm narrower than the sliceable width: from its faces


def test_a_thin_neck_under_an_almost_zero_moment_is_still_measured():
    """Review 7, high 1: a 0.001 mm radius neck at 20 to 21 mm; forces that balance to 1e-7 N leave 1.5e-6 N·mm there,
    which is 1910 MPa on that neck. No moment is skipped for being small: the stress is taken."""
    import cadquery as cq
    cyl = lambda r, ln, z: cq.Solid.makeCylinder(r, ln, (0, 0, z))
    micro = cyl(2.5, 20, 0).fuse(cyl(0.001, 1, 20)).fuse(cyl(2.5, 19, 21))
    eps = 1e-7
    items = [(s_, np.array([f, 0.0, 0.0])) for s_, f in [(5, 100), (10, -200 - 4 * eps), (15, 100 + 5 * eps), (35, -eps)]]
    c = _fixture_check(micro, d_override=_bend_d(items, (5, 10, 15, 35)))
    exact = 4 * 15 * eps / (math.pi * 0.001 ** 3)                   # 32 M / (π d³), M = 1.5e-6 N·mm: 1910 MPa
    assert c["status"] == "fail" and c["numbers"]["safety_factor"] == pytest.approx(370 / exact, rel=0.05)
    assert 20 < c["numbers"]["s_mm"] < 21


def test_a_geometry_cut_is_not_merged_into_a_torque_entry_next_to_it():
    """Review 7, high 2: a 1.25 mm neck at 20 to 21 mm and torque entering at 20.9999999 mm toward +Z. The stretch
    from the entry to the shoulder is 0.1 µm wide and loaded: not checked, not a pass on the stock beside it."""
    import cadquery as cq
    cyl = lambda r, ln, z: cq.Solid.makeCylinder(r, ln, (0, 0, z))
    neck = cyl(2.5, 20, 0).fuse(cyl(1.25, 1, 20)).fuse(cyl(2.5, 19, 21))
    for at in (20.9999999, 20.999999):
        c = _fixture_check(neck, d_override=_bend_d([], (), torque=1100.0, start=at, toward=1))
        _fails(c, 0.596)
    stretches = shaft._intervals(SimpleNamespace_for(neck), "shaft", [20.9999999])
    assert (20.0, 20.9999999) in [(round(a_, 7), round(b_, 7)) for a_, b_ in stretches] and any(abs(a_ - 21.0) < 1e-9 for a_, _ in stretches)


def SimpleNamespace_for(shape):
    from types import SimpleNamespace as NS
    p = NS(world=[NS(shape=shape)], transform=np.eye(4), label="Fixture shaft", interfaces={"axis": NS(length=40, matrix=lambda: np.eye(4))})
    return NS(parts={"shaft": p})


def test_a_neck_too_narrow_to_slice_inside_the_load_span_is_not_checked_whatever_its_moment():
    """Review 8: a 4e-5 mm radius neck from 20.0 to 20.0004 mm carries about 3e-11 N·mm, under any rounding bound; it
    lies between the loads, so it is loaded by position and not checked (reference stress there: 543 MPa)."""
    import cadquery as cq
    cyl = lambda r, ln, z: cq.Solid.makeCylinder(r, ln, (0, 0, z))
    micro = cyl(2.5, 20, 0).fuse(cyl(4e-5, 0.0004, 20)).fuse(cyl(2.5, 19.9996, 20.0004))
    eps = 1e-7
    items = [(s_, np.array([f, 0.0, 0.0])) for s_, f in [(5, 100), (10, -200 - 4 * eps), (15, 100 + 5 * eps), (35, -eps)]]
    c = _fixture_check(micro, d_override=_bend_d(items, (5, 10, 15, 35)))
    assert c["status"] == "fail" and c["numbers"]["safety_factor"] < 0.01 and 20 < c["numbers"]["s_mm"] < 20.0004


def test_a_free_end_chamfer_beyond_the_last_station_is_still_unloaded():
    """Positionally: beyond the last load or support (and with no torque through it) a chamfer does not matter."""
    import cadquery as cq
    shape = cq.Workplane(obj=_stock()).faces(">Z").chamfer(0.3).val()
    items = [(s_, np.array([k * 0.1, 0.0, 0.0])) for s_, k in [(10, 1), (20, -2), (30, 1)]]
    c = _fixture_check(shape, d_override=_bend_d(items, (10, 20, 30)))
    assert c["status"] in ("pass", "warn") and c["basis"] == "calculated"


def test_a_shoulder_and_a_load_station_a_picometre_apart_are_two_stretches_not_one():
    """Review 9: a radius 4e-5 mm stub up to 10.0000000005 mm, a load at 10 mm: nothing is merged, and the 5e-10 mm
    stretch between them (loaded, bending 5e-11 N·mm on a 4e-5 mm neck: 995 MPa) is not checked."""
    import cadquery as cq
    shape = cq.Solid.makeCylinder(4e-5, 10.0000000005, (0, 0, 0)).fuse(cq.Solid.makeCylinder(2.5, 29.9999999995, (0, 0, 10.0000000005)))
    items = [(s_, np.array([f, 0.0, 0.0])) for s_, f in [(10, 0.1), (20, -0.2), (30, 0.1)]]
    c = _fixture_check(shape, d_override=_bend_d(items, (10, 20, 30)))
    assert c["status"] == "fail" and c["numbers"]["safety_factor"] < 0.01


def test_a_torque_entry_a_picometre_before_a_shoulder_is_not_merged_into_it():
    import cadquery as cq
    cyl = lambda r, ln, z: cq.Solid.makeCylinder(r, ln, (0, 0, z))
    neck = cyl(2.5, 20, 0).fuse(cyl(1.25, 1, 20)).fuse(cyl(2.5, 19, 21))
    for at in (20.9999999995, 20.99999999999):
        c = _fixture_check(neck, d_override=_bend_d([], (), torque=1100.0, start=at, toward=1))
        _fails(c, 0.596)


def test_a_groove_ending_a_picometre_past_the_stock_gripper_bearing_fails():
    """Review 9, on the stock gripper's own built shaft and load derivation: a radius 4e-5 mm groove ending 5e-10 mm
    past the first bearing station (36 N there: 358,000 MPa on that neck)."""
    from dataclasses import replace
    import cadquery as cq
    built = assemble(examples.gripper())
    d = shaft._gripper(built, shaft.st.LOAD_FACTOR)
    part = built.parts[d["shaft"]]
    fr = shaft.st._frame(built, f'{d["shaft"]}.axis')
    o, z = fr[:3, 3], fr[:3, 2]
    first = min(d["extra_s"])
    lo, hi = first - 1, first + 5e-10
    cyl = lambda r: cq.Solid.makeCylinder(r, hi - lo, tuple(o + lo * z), tuple(z))
    part.world[0] = replace(part.world[0], shape=part.world[0].shape.cut(cyl(10).cut(cyl(4e-5))))
    c = shaft.checks(built)[0]
    assert c["status"] == "fail" and c["basis"] == "calculated" and c["numbers"]["safety_factor"] < 0.01, c["detail"]


def test_transverse_shear_from_the_radial_force_is_in_the_stress():
    """Review 10, high: the stock gripper's shaft with a radius 0.22 mm groove from 3.5 to 3.51 mm, next to the
    bearing (36.0 N). Average shear alone is F/A = 237 MPa, von Mises at least 410 MPa against the 6061's yield in the materials table (240 MPa): a fail."""
    from dataclasses import replace
    import cadquery as cq
    built = assemble(examples.gripper())
    d = shaft._gripper(built, shaft.st.LOAD_FACTOR)
    part = built.parts[d["shaft"]]
    fr = shaft.st._frame(built, f'{d["shaft"]}.axis')
    o, z = fr[:3, 3], fr[:3, 2]
    cyl = lambda r: cq.Solid.makeCylinder(r, 0.01, tuple(o + 3.5 * z), tuple(z))
    part.world[0] = replace(part.world[0], shape=part.world[0].shape.cut(cyl(10).cut(cyl(0.22))))
    c = shaft.checks(built)[0]
    area = math.pi * 0.22 ** 2
    first = min(d["extra_s"])                                       # the first bearing's station: the groove sits just above it
    force = max(float(np.linalg.norm(f)) for case in d["cases"] for s_, f in case["items"] if s_ == first)   # from the production load function
    assert c["status"] == "fail" and c["basis"] == "calculated"
    assert c["numbers"]["transverse_force_n"] == pytest.approx(force, rel=1e-6)
    assert c["numbers"]["tau_transverse_mpa"] == pytest.approx(1.5 * force / area, rel=1e-3)        # the hand calculation: 3V/2A of the 0.22 mm round
    assert c["numbers"]["von_mises_mpa"] >= math.sqrt(3) * force / area         # the lower bound from F/A alone
    assert "conservative" in c["detail"] and "3V/2A" in c["detail"]


def test_a_placed_shaft_has_one_coordinate_per_shoulder():
    """Review 10, medium: the same shaft turned 13 degrees about Y and moved: the shoulder's samples differ by
    roundoff, which is one station and not a stretch; the result equals the unplaced shaft's."""
    import cadquery as cq
    from types import SimpleNamespace as NS
    ra = lambda r, ln, z: cq.Solid.makeCylinder(r, ln, (0, 0, z))
    base = ra(2.5, 20, 0).fuse(ra(2, 20, 20))
    tol = math.radians(13)
    rot = np.array([[math.cos(tol), 0, math.sin(tol)], [0, 1, 0], [-math.sin(tol), 0, math.cos(tol)]])
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = rot, [7.3, -15.7, 3.1]
    placed = base.rotate((0, 0, 0), (0, 1, 0), 13).translate((7.3, -15.7, 3.1))
    d = {"shaft": "shaft", "extra_s": [10], "cases": [{"items": [], "torque": 100.0, "from": 10, "toward": 1, "name": "pure torque"}],
         "bearings": [{"id": "shaft", "radial_n": 0}], "load": "fixture", "torque_words": "fixture"}
    def run(shape, frame):
        from unittest.mock import patch
        p = NS(world=[NS(shape=shape)], transform=frame, label="Fixture shaft", interfaces={"axis": NS(length=40, matrix=lambda: np.eye(4))})
        spec = NS(duty=NS(kind="gear_drive"), part=lambda _: NS(made_of="steel1018", hardware="bearing_625"))
        built = NS(parts={"shaft": p}, resolved=NS(spec=spec))
        with patch.object(shaft, "_gearbox", return_value=d):
            return shaft.checks(built)[0]
    plain, moved = run(base, np.eye(4)), run(placed, m)
    assert plain["status"] == "pass" and moved["status"] == "pass", moved["detail"]
    assert moved["numbers"]["von_mises_mpa"] == pytest.approx(plain["numbers"]["von_mises_mpa"], rel=1e-9)
    assert moved["numbers"]["unsolved_stretches"] == 0


def test_a_load_5e_13_mm_off_a_shoulder_is_not_snapped_onto_it():
    """Review 11, high: the stock gripper's shaft with a radius 0.22 mm groove from 2.5 to 3.5000000000005 mm, the first
    bearing at 3.5 mm. The stretch between them is 5e-13 mm wide and carries the bearing's reaction (equilibrium
    bound: von Mises at least 410 MPa on that neck). It is taken from the faces over it, the 0.22 mm round: a fail."""
    from dataclasses import replace
    import cadquery as cq
    built = assemble(examples.gripper())
    d = shaft._gripper(built, shaft.st.LOAD_FACTOR)
    part = built.parts[d["shaft"]]
    fr = shaft.st._frame(built, f'{d["shaft"]}.axis')
    o, z = fr[:3, 3], fr[:3, 2]
    cyl = lambda r: cq.Solid.makeCylinder(r, 3.5000000000005 - 2.5, tuple(o + 2.5 * z), tuple(z))
    part.world[0] = replace(part.world[0], shape=part.world[0].shape.cut(cyl(10).cut(cyl(0.22))))
    c = shaft.checks(built)[0]
    assert c["status"] == "fail" and c["basis"] == "calculated", c["detail"]
    assert c["numbers"]["von_mises_mpa"] >= 410.0


def test_a_torque_entry_5e_13_mm_before_a_shoulder_is_not_snapped_onto_it():
    import cadquery as cq
    cyl = lambda r, ln, z: cq.Solid.makeCylinder(r, ln, (0, 0, z))
    neck = cyl(2.5, 20, 0).fuse(cyl(1.25, 1, 20)).fuse(cyl(2.5, 19, 21))
    _fails(_fixture_check(neck, d_override=_bend_d([], (), torque=1100.0, start=21 - 5e-13, toward=1)), 0.596)


def test_the_peak_transverse_shear_of_a_round_and_a_hollow_round_is_above_the_jourawski_average():
    """Review 11, medium: Saint-Venant gives the solid round's centre shear (3 - q)/2 V/A, at most 3/2, and the bore of a
    hollow round 2 + (1 - k^2)/((1 + nu)(1 + k^2)). Forces +V, -2V, +V at 10, 10.002, 10.004 mm sized so Jourawski's
    average (4/3 and the thin-wall 2) stays under yield and the peak does not."""
    import cadquery as cq
    for k, v in ((0.0, 3077.790796185), (0.9, 389.853500850)):
        shape = _stock() if k == 0 else _stock().cut(cq.Solid.makeCylinder(2.5 * k, 40))
        items = [(s_, np.array([f * v, 0.0, 0.0])) for s_, f in [(10, 1), (10.002, -2), (10.004, 1)]]
        c = _fixture_check(shape, d_override=_bend_d(items, (10, 10.002, 10.004)))
        assert c["status"] == "fail" and c["basis"] == "calculated", (k, c["detail"])
    sec = {"family": "round", "geo": {"r": 2.5}}
    assert shaft.shear_factor(sec) == 1.5 > 4 / 3
    hollow = {"family": "hollow", "geo": {"ro": 2.5, "ri": 2.25}}
    assert shaft.shear_factor(hollow) == pytest.approx(2 + (1 - 0.81) / (1 + 0.81)) and shaft.shear_factor(hollow) > 2


def test_a_narrow_d_shaped_neck_is_not_checked_and_its_round_control_fails():
    """Review 12: a 0.4 µm neck of radius 1.25 mm at 20 mm with a flat at 0.8 r, 1100 N·mm from 10 mm. A flat covers the
    stretch and the covering faces give no section, so the wider round neighbours may not stand in: not checked
    (the equilibrium bound alone puts it at 466 MPa against 370). The same neck without the flat fails at 0.596."""
    import cadquery as cq
    cyl = lambda r, ln, z: cq.Solid.makeCylinder(r, ln, (0, 0, z))
    round_neck = cyl(1.25, 0.0004, 20)
    d_neck = round_neck.cut(cq.Solid.makeBox(8, 3, 1, (-4, 1.0, 19.9995)))
    for neck, d_shaped in ((round_neck, False), (d_neck, True)):
        shape = _stock().cut(cyl(3, 0.0004, 20).cut(neck))
        assert shape.isValid() and len(shape.Solids()) == 1
        c = _fixture_check(shape, d_override=_bend_d([], (), torque=1100.0, start=10, toward=1))
        if d_shaped:
            _not_a_number(c, "do not give its section")
        else:
            _fails(c, 0.596)


def test_a_neck_made_of_two_half_cylinder_faces_is_one_round():
    """Review 13: two half-cylinder faces of one radius are one surface, not an annulus of zero area (which divided by zero)."""
    import cadquery as cq
    r, w = 1.25, 0.0004
    half = cq.Solid.makeCylinder(r, w, (0, 0, 20), (0, 0, 1), 180)
    neck = half.fuse(half.rotate((0, 0, 0), (0, 0, 1), 180))
    shape = cq.Solid.makeCylinder(2.5, 20).fuse(neck, cq.Solid.makeCylinder(2.5, 20 - w, (0, 0, 20 + w)))
    spans = shaft.lateral_spans(shape, np.zeros(3), np.array([0.0, 0, 1]))
    assert sum(1 for a_, b_, r_ in spans[0] if a_ == 20 and abs(r_ - r) < 1e-9) == 2     # two faces on the same surface
    sec = shaft.face_section(spans, 20, 20 + w)
    assert sec["family"] == "round" and sec["area"] == pytest.approx(math.pi * r * r)
    _fails(_fixture_check(shape, d_override=_bend_d([], (), torque=1100.0, start=10, toward=1)), 0.596)


def test_an_unexpected_exception_is_not_checked_and_never_a_crash(monkeypatch):
    def boom(built, d):
        raise ZeroDivisionError("division by zero")
    monkeypatch.setattr(shaft, "worst_section", boom)
    built = assemble(examples.gripper())
    out = [c for c in built.checks if c["id"] in ("shaft_stress", "bearing_load")]
    s_ = next(c for c in out if c["id"] == "shaft_stress")
    assert s_["status"] == "unknown" and s_["basis"] == "not checked" and "logged on the server" in s_["detail"] and "ZeroDivisionError" not in s_["detail"]
    assert next(c for c in out if c["id"] == "bearing_load")["status"] in ("pass", "warn", "fail")


def test_a_failure_in_the_load_derivation_leaves_both_rows_not_checked(monkeypatch):
    built = assemble(examples.gripper())
    monkeypatch.setattr(shaft, "_gripper", lambda b, lf: (_ for _ in ()).throw(RuntimeError("injected failure")))
    rows = shaft.checks(built)
    assert [r["id"] for r in rows] == ["shaft_stress", "bearing_load"]
    assert all(r["status"] == "unknown" and r["basis"] == "not checked" and "logged on the server" in r["detail"] and "RuntimeError" not in r["detail"] for r in rows)


def test_a_failure_in_the_bearing_rating_leaves_the_shaft_row_alone(monkeypatch):
    built = assemble(examples.gripper())
    monkeypatch.setattr(shaft, "static_rating_n", lambda hw: (_ for _ in ()).throw(RuntimeError("injected failure")))
    shaft_row, bearing_row = shaft.checks(built)
    assert shaft_row["status"] in ("pass", "warn") and shaft_row["basis"] == "calculated"
    assert bearing_row["status"] == "unknown" and bearing_row["basis"] == "not checked" and "logged on the server" in bearing_row["detail"] and "RuntimeError" not in bearing_row["detail"]


def test_a_failure_in_the_shaft_evaluation_leaves_the_bearing_row_alone(monkeypatch):
    built = assemble(examples.gripper())
    monkeypatch.setattr(shaft, "_shaft_row", lambda b, d, lf: (_ for _ in ()).throw(RuntimeError("injected failure")))
    shaft_row, bearing_row = shaft.checks(built)
    assert shaft_row["status"] == "unknown" and "logged on the server" in shaft_row["detail"] and "RuntimeError" not in shaft_row["detail"]
    assert bearing_row["status"] in ("pass", "warn") and bearing_row["basis"] == "calculated"


def test_the_bending_stress_of_a_round_is_the_closed_form_not_a_sample():
    """Review 14, low: the extreme of a circular edge is found exactly (M c / I), also for hollow rounds and the arc of a D."""
    import cadquery as cq
    sec = lambda shape: shaft.section(SimpleNamespace_for(shape), "shaft", 10, 0.01)
    m = np.array([100.0, 50.0])
    r = 1.25
    assert shaft.bending_stress(sec(cq.Workplane("XY").circle(r).extrude(40).val()), m) == pytest.approx(4 * math.hypot(100, 50) / (math.pi * r ** 3), rel=1e-12)
    ro, ri = 2.5, 1.5
    hollow = cq.Workplane("XY").circle(ro).circle(ri).extrude(40).val()
    assert shaft.bending_stress(sec(hollow), m) == pytest.approx(4 * math.hypot(100, 50) * ro / (math.pi * (ro ** 4 - ri ** 4)), rel=1e-12)
    d = cq.Workplane("XY").circle(2.5).extrude(40).val().cut(cq.Solid.makeBox(8, 3, 40, (-4, 2, 0)))
    sd = sec(d)
    k = np.linalg.solve(sd["iten"], m)
    dense = 0.0
    for cu, cv, r_, a0, sw in sd["arcs"]:
        t = a0 + np.linspace(0, sw, 400001)
        dense = max(dense, float(np.abs(k[0] * (cv + r_ * np.sin(t)) - k[1] * (cu + r_ * np.cos(t))).max()))
    assert shaft.bending_stress(sd, m) >= dense * (1 - 1e-12)


def test_the_stock_shafts_have_no_face_outside_the_supported_family(gearbox, gripper):
    for built in (gearbox, gripper):
        sh = built.parts["shaft"].world[0].shape
        fr = shaft.st._frame(built, "shaft.axis")
        assert shaft.unsupported_faces(sh, fr[:3, 3], fr[:3, 2]) == []
        c = _c(built, "shaft_stress")
        assert c["basis"] == "calculated" and c["status"] in ("pass", "warn")


def test_the_torque_is_screened_toward_both_ends_and_the_worse_decides():
    """A neck at 37 mm, beyond the front bearing, and a longer overhang at the back: guessing the output end by the
    longer overhang sent the torque away from the neck. Both ends are taken now."""
    import cadquery as cq
    from types import SimpleNamespace as NS
    from unittest.mock import patch
    stock = cq.Workplane("XY").circle(2.5).extrude(40).val()
    neck = cq.Workplane("XY").workplane(offset=37).circle(3).circle(1.25).extrude(0.5).val()
    shape = stock.cut(neck)
    parts = {"shaft": NS(world=[NS(shape=shape)], transform=np.eye(4), label="Fixture shaft",
                         interfaces={"axis": NS(length=40, matrix=lambda: np.eye(4))}),
             "a": NS(label="Back"), "b": NS(label="Front")}
    spec = NS(duty=NS(kind="gear_drive", pinion="pinion", gear="gear"),
              part=lambda i: NS(made_of="steel1018") if i == "shaft" else NS(hardware="bearing_625"))
    built = NS(parts=parts, resolved=NS(spec=spec, values={"pinion": {"teeth": 18}, "gear": {"teeth": 45}}))
    ft = 1100 / (2 * 33.75)
    fr = ft * math.tan(math.radians(20))
    statics = {"shaft": "shaft", "bearings": [{"id": "a", "s_mm": 10, "share": .8}, {"id": "b", "s_mm": 35, "share": .2}],
               "point_mm": np.array([0, 0, 15]), "pitch_radius_mm": 13.5, "f_t": ft, "f_r": fr,
               "on_gear": {sense: np.array([ft * sense, fr, 0]) for sense in (1, -1)},
               "force": math.hypot(ft, fr), "pressure_angle_deg": 20, "torque_nmm": ft * 13.5}
    with patch.object(shaft.st, "mesh_statics", return_value=statics):
        c = shaft.checks(built)[0]
    assert c["status"] == "fail" and c["numbers"]["safety_factor"] < 0.7 and 36.9 < c["numbers"]["s_mm"] < 37.6
    assert "either end" in " ".join(c["assumptions"])


def test_an_unexpected_fault_is_logged_and_not_echoed_to_the_client(monkeypatch, caplog):
    """Codex's low: raw exception text (paths, internals) must not reach the rows; domain errors still do (NotDerivable)."""
    secret = "/srv/private/internal.py line 42 KeyError('x')"
    for name in ("_gearbox", "_shaft_row", "_bearing"):
        with monkeypatch.context() as m:
            def boom(*a, **k):
                raise RuntimeError(secret)
            m.setattr(shaft, name, boom)
            with caplog.at_level("ERROR"):
                rows = shaft.checks(assemble(examples.gear_reduction()))
            texts = " ".join(r["detail"] for r in rows)
            assert secret not in texts and "RuntimeError" not in texts and "logged on the server" in texts, name
            assert all(r["status"] == "unknown" for r in rows) or name != "_gearbox"
            assert secret in caplog.text                                           # the detail is in the server's log
            caplog.clear()
