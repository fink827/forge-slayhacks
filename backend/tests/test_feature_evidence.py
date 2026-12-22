"""The evidence script (scripts/feature_evidence.py) must keep computing what the docs quote.

Imports the script's cheap groups and checks each value against its closed form, so the script
can't rot unnoticed. The slow groups (threads, the bracket at three mesh levels) are left out;
their numbers are checked by tests/test_threads_fine_inch.py and tests/test_fea_depth.py."""
import importlib.util
import math
import os

import pytest

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "feature_evidence.py")
_spec = importlib.util.spec_from_file_location("feature_evidence", _PATH)
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)


def test_assembly_numbers():
    a = ev.assembly_group()
    assert (a["parts"], a["pairs_checked"], a["overlaps"]) == (9, 36, 0)
    assert a["mates"] == a["mates_holding"] == 17
    assert a["selected_screw"] == "4 × ISO 4762 M3×8"
    c = a["screw_length_12"]
    assert len(c["overlaps"]) == 4 and c["screw_check"] == "fail"
    want = math.pi / 4 * 2.98 ** 2 * 3.5
    assert c["closed_form_mm3"] == pytest.approx(want, abs=1e-6)
    for o in c["overlaps"]:
        assert o["volume_mm3"] == pytest.approx(want, rel=1e-6)
    sel = a["screw_selection_by_plate_mm"]
    assert sel["4"]["designation"] == "ISO 4762 M3×8" and sel["6"]["designation"] == "ISO 4762 M3×10"
    assert sel["3.2"]["engagement_mm"] == pytest.approx(2.8) and sel["3.2"]["meets_minimum"] is False
    assert a["gear_pair_flank_gap_mm"] == pytest.approx(0.1 * math.cos(math.radians(20)), rel=0.02)


def test_sheet_metal_numbers():
    s = ev.sheet_metal()
    th = math.pi / 2
    BA = th * (2 + 0.44 * 2)
    BD = 2 * (2 + 2) * math.tan(th / 2) - BA
    assert s["bend_allowance_mm"] == pytest.approx(BA, abs=1e-4)
    assert s["bend_deduction_mm"] == pytest.approx(BD, abs=1e-4)
    assert s["flat_length_mm"] == pytest.approx(40 + 30 - BD, abs=1e-4)
    d = s["dxf_read_back"]
    assert d["width_mm"] == pytest.approx(s["flat_length_mm"], abs=1e-4) and d["height_mm"] == pytest.approx(50)
    assert (d["holes"], d["bend_lines"]) == (4, 1) and d["bend_x_mm"] == [pytest.approx(36 + BA / 2, abs=1e-4)]
    assert s["k05_volume"]["rel_diff"] < 1e-9


def test_snap_fit_numbers():
    s = ev.snap_fit()
    for mat, E in (("petg", 2100.0), ("pla", 3500.0)):
        r = s[mat]
        assert r["e_mpa"] == E
        assert r["strain_pct"] == pytest.approx(1.5 * 2 * 1.5 / 20 ** 2 * 100)            # 3hy/(2L²)
        P = E * 8 * 2 ** 3 * 1.5 / (4 * 20 ** 3)
        t = math.tan(math.radians(30))
        assert r["deflection_force_n"] == pytest.approx(P, abs=1e-3)
        assert r["mating_force_n"] == pytest.approx(P * (0.3 + t) / (1 - 0.3 * t), abs=1e-3)
        assert r["separation_force_n"] == "locked"
    assert s["petg"]["checks"]["snap_strain"] == "pass"


def test_fits_numbers():
    rows = {r["fit"]: r for r in ev.fits_group()}
    assert len(rows) == 10
    assert rows["25 H7/g6"]["clearance_um"] == [7, 41] and rows["40 H7/p6"]["clearance_um"] == [-42, -1]
    assert rows["10 H7/k6"]["clearance_um"] == [-10, 14] and rows["10 H7/k6"]["kind"] == "transition"
    for r in rows.values():   # clearance = hole − shaft
        assert r["clearance_um"] == pytest.approx([r["hole_um"][0] - r["shaft_um"][1], r["hole_um"][1] - r["shaft_um"][0]], abs=0.11)


def test_step_import_numbers():
    s = ev.step_import()
    assert s["holes"] == 4 and s["hole_diameters_mm"] == [3.0] and s["hole_depths_mm"] == [4.5] and s["bosses_mm"] == [22.0]
    assert s["pattern"] == "4 × Ø3 holes on a 31 mm square"
    assert s["plate_mm"] == {"length": 44.6, "width": 44.6, "thickness": 5.0} and s["clearance_hole_mm"] == 3.4
    c = s["checks"]
    assert c["ok"] and c["overlap_mm3"] == 0 and c["touching"] and c["worst_axis_offset_mm"] < 1e-9


def test_standoff_and_hinge_numbers():
    v = ev.standoff()["m3_hex_spacer_10mm"]
    assert v["volume_mm3"] == pytest.approx(v["hand_calculation_mm3"], rel=1e-9) and v["volume_mm3"] == pytest.approx(171.2, abs=0.05)
    h = ev.hinge()
    assert h["pin_clearance_mm"] == pytest.approx(0.3) and h["knuckle_gap_mm"] == pytest.approx(0.3, abs=1e-6)
    assert set(h["overlaps_by_angle"].values()) == {0}


def test_sliding_support_numbers():
    s = ev.supports()
    assert abs(s["confined_bar"]["error_pct"]) < 0.2
    assert abs(s["fixed_guided_static"]["error_pct"]) < 3 and abs(s["fixed_guided_static"]["cantilever_error_pct"]) < 3
    assert abs(s["fixed_guided_frequency"]["error_pct"]) < 2


def test_beam_vibration_numbers():
    v = ev.vibration()
    assert [abs(r["error_pct"]) < 2 for r in v["modes"]] == [True] * 5        # the done-criterion: 2 % of beam theory
    assert v["modes"][0]["theory_hz"] == pytest.approx(75.39, abs=0.01)
    assert v["effective_mass_pct"]["first_bending"] == pytest.approx(61.3, abs=1)
    assert v["effective_mass_pct"]["second_bending"] == pytest.approx(18.8, abs=1)
    assert abs(v["material_ratio"]["error_pct"]) < 0.5
    assert all(abs(r["error_pct"]) < 2 for r in v["cantilever_first_by_level"].values())
