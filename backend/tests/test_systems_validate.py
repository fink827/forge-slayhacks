"""FORGE Systems: checks against the duty (validate.py) and the build package (package.py).
Closed-form values are worked out here independently of the code under test."""
import copy
import io
import json
import math
import zipfile

import numpy as np
import pytest

from forge.systems import examples, package, validate, view
from forge.systems.build import assemble
from forge.systems.spec import SystemSpec

MOTORS = [{"part": m, "param": k, "value": v} for m in ("motor_l", "motor_r")
          for k, v in (("mass_g", 280.0), ("holding_torque_ncm", 40.0))]


def _check(built, cid):
    return next(c for c in built["checks"] if c["id"] == cid)


@pytest.fixture(scope="module")
def bare():
    return view.build_view(examples.robot_chassis("nema17"))


@pytest.fixture(scope="module")
def loaded():
    ch = view.change_view(examples.robot_chassis("nema17"), MOTORS)
    assert ch["ok"], ch["errors"]
    return ch


# ------------------------------------------------------------------ closed forms
def test_tip_margin_is_the_distance_to_the_nearest_edge():
    sq = validate._hull([(0, 0), (2, 0), (2, 2), (0, 2), (1, 1)])
    assert len(sq) == 4                                   # the inside point is not a corner
    assert validate.tip_margin(sq, (1, 1)) == pytest.approx(1.0)
    assert validate.tip_margin(sq, (0.25, 1)) == pytest.approx(0.25)
    assert validate.tip_margin(sq, (3, 1)) == pytest.approx(-1.0)   # outside: negative


def test_wheel_torque_closed_form():
    # flat, no friction: F = m a
    assert validate.wheel_torque(2.0, 0.05, 2, 0, 0, 1.0) == pytest.approx(2.0 * 1.0 * 0.05 / 2)
    # 30° slope, nothing else: F = m g / 2
    assert validate.wheel_torque(4.0, 0.1, 1, 30, 0, 0) == pytest.approx(4.0 * 9.80665 * 0.5 * 0.1)
    # rolling resistance only, flat: F = Crr m g
    assert validate.wheel_torque(10.0, 0.04, 4, 0, 0.05, 0) == pytest.approx(0.05 * 10 * 9.80665 * 0.04 / 4)


# ------------------------------------------------------------------ the robot base
def test_ground_contact_is_measured_and_passes(bare):
    g = _check(bare, "ground")
    assert (g["status"], g["basis"], g["gate"]) == ("pass", "measured", True)
    w = bare["duty"]["ground"]["wheels"]
    assert [x["radius_mm"] for x in w] == pytest.approx([45.0, 45.0], abs=1e-6)   # Ø90 wheels
    assert [s["gap_mm"] for s in bare["duty"]["ground"]["supports"]] == pytest.approx([0.5, 0.5], abs=1e-6)


def test_without_the_motors_mass_nothing_is_made_up(bare):
    for cid in ("stability", "drive"):
        c = _check(bare, cid)
        assert c["status"] == "unknown" and c["basis"] == "not checked"
        assert "motor_l" in c["detail"] and "datasheet" in c["detail"]
    assert bare["duty"]["missing_mass"] == ["motor_l", "motor_r"]
    assert "torque_needed_nm" not in bare["duty"]["drive"]


def test_a_datasheet_mass_enters_the_total_and_moves_the_centre_of_gravity(bare, loaded):
    m0, m1 = bare["mass"], loaded["build"]["mass"]
    assert m1["made_g"] == pytest.approx(m0["made_g"] + 560.0)
    assert m1["without_mass"] == []
    assert next(p for p in m1["parts"] if p["id"] == "motor_l")["basis"] == "datasheet"
    assert m1["center_of_gravity"][2] > m0["center_of_gravity"][2]       # the motors sit above the deck


def test_tipping_matches_a_hand_calculation(loaded):
    b = loaded["build"]
    s = _check(b, "stability")
    assert s["status"] == "pass" and s["basis"] == "calculated" and s["gate"] is False
    own, cg0 = b["mass"]["made_g"] / 1000, np.array(b["mass"]["center_of_gravity"])
    top = 6.0                                                # deck.top; the payload's centre is 40 mm above it
    cg = (own * cg0 + 1.0 * np.array([0, 0, top + 40.0])) / (own + 1.0)
    ground = b["bbox"]["min"][2]                             # the wheels are the lowest thing
    h = cg[2] - ground
    # footprint: wheel centres at y = ±y_w, skids at x = ±71; the centre of gravity is on the middle
    yw = abs(next(p for p in b["parts"] if p["id"] == "wheel_l")["transform"][1][3])
    d = 71.0 * yw / math.hypot(71.0, yw)                     # centre to an edge of that rhombus
    got = b["duty"]["stability"]
    assert got["cg_height_mm"] == pytest.approx(h, abs=1e-6)
    assert got["edge_distance_mm"] == pytest.approx(d, abs=0.05)
    assert got["tip_angle_deg"] == pytest.approx(math.degrees(math.atan2(d, h)), abs=0.05)


def test_drive_torque_matches_the_formula_and_compares_with_the_datasheet(loaded):
    b = loaded["build"]
    d = b["duty"]["drive"]
    m = b["mass"]["made_g"] / 1000 + 1.0
    want = m * (9.80665 * (math.sin(math.radians(5)) + 0.03 * math.cos(math.radians(5))) + 0.5) * 0.045 / 2
    assert d["torque_needed_nm"] == pytest.approx(want, rel=1e-9)
    assert d["wheel_rpm"] == pytest.approx(0.3 / (2 * math.pi * 0.045) * 60)
    assert d["margin"] == pytest.approx(0.40 / want)
    c = _check(b, "drive")
    # 5.7 times at standstill, and this motor has no torque-speed curve on record: no pass on that alone
    assert c["status"] == "unknown" and "holding torque" in c["detail"] and "curve" in c["detail"] and c["assumptions"]


def test_a_payload_the_motors_cannot_move_fails_the_check_but_the_change_goes_through(loaded):
    ch = view.change_view(loaded["spec"], [{"part": "duty", "param": "payload_kg", "value": 20}])
    assert ch["ok"]                                          # the geometry is still sound
    assert ch["changed"] == [{"ref": "duty.payload_kg", "before": 1.0, "after": 20.0, "via": None}]
    assert _check(ch["build"], "drive")["status"] == "fail"
    assert _check(ch["build"], "ground")["status"] == "pass"


def test_a_bad_duty_edit_is_refused_in_a_sentence(loaded):
    ch = view.change_view(loaded["spec"], [{"part": "duty", "param": "payload_kg", "value": -2}])
    assert not ch["ok"] and ch["spec"] == loaded["spec"]
    assert "duty.payload_kg" in ch["errors"][0] and "pydantic" not in ch["errors"][0]
    ch = view.change_view(loaded["spec"], [{"part": "duty", "param": "drives", "value": 1}])
    assert not ch["ok"]


def test_a_skid_longer_than_the_wheels_reach_fails_ground_contact_and_refuses_the_change():
    s = examples.robot_chassis("nema17")
    ln = next(x for x in s["links"] if x["set"] == "skid_front.height")
    ln["to"] = ln["to"].replace("- 0.5", "+ 2")
    built = assemble(SystemSpec.model_validate(s))
    g = next(c for c in built.checks if c["id"] == "ground")
    assert g["status"] == "fail" and "skid_front reaches 2.00 mm below" in g["detail"]
    assert g in built.failing
    assert next(c for c in built.checks if c["id"] == "stability")["status"] == "unknown"


def test_wheels_of_two_sizes_do_not_stand_on_one_plane():
    s = examples.robot_chassis("nema17")
    s["links"] = [x for x in s["links"] if x["set"] != "wheel_r.diameter"]
    next(p for p in s["parts"] if p["id"] == "wheel_r")["params"]["diameter"] = 80
    built = assemble(SystemSpec.model_validate(s))
    g = next(c for c in built.checks if c["id"] == "ground")
    assert g["status"] == "fail" and "wheel_r is 5.00 mm higher" in g["detail"]


def test_a_duty_that_names_a_missing_part_is_refused():
    s = examples.robot_chassis("nema17")
    s["duty"]["supports"] = ["skid_middle"]
    with pytest.raises(ValueError, match="skid_middle"):
        SystemSpec.model_validate(s)


def test_a_system_without_a_duty_gets_no_duty_checks():
    s = examples.robot_chassis("nema17")
    del s["duty"]
    built = assemble(SystemSpec.model_validate(s))
    assert [c["id"] for c in built.checks] == ["mates", "interference", "fasteners", "retention"] and built.duty is None


# ------------------------------------------------------------------ the build package
@pytest.fixture(scope="module")
def pack():
    data, report, name = view.export_file(examples.robot_chassis("nema17"), "package", "zip")
    return zipfile.ZipFile(io.BytesIO(data)), report, name


def test_the_package_holds_every_file_and_each_cad_file_was_read_back(pack):
    z, report, name = pack
    assert name == "two_wheel_robot_base_build_package.zip" and report["ok"] and report["zip_reads_back"]
    names = set(z.namelist())
    made = ["deck", "skid_front", "skid_rear", "bracket_l", "wheel_l", "bracket_r", "wheel_r"]
    assert names == {"assembly.step", "bom.csv", "ASSEMBLY.md", "VALIDATION.md", "system.json", "drawing.pdf", "REPORT.pdf",
                     "PRINTING.md", "drive/two_wheel_robot_base/two_wheel_robot_base.ino", "drive/WIRING.md"} | {f"parts/{p}.{e}" for p in made for e in ("stl", "step")} | {
        f"print/PRINT_{n}.stl" for n in ("1x_deck", "2x_skid_front", "2x_bracket_l", "2x_wheel_l")}
    cad = [f for f in report["files"] if f["name"].endswith((".stl", ".step"))]
    assert len(cad) == 15 + 4 and all(f["verified"] is True for f in cad)
    assert [f["verified"] for f in report["files"] if f["name"].endswith(".pdf")] == [True, True]


def test_the_spec_in_the_package_builds_the_same_system(pack, bare):
    spec = json.loads(pack[0].read("system.json"))
    again = view.build_view(copy.deepcopy(spec))
    assert again["spec"] == bare["spec"] and again["bbox"] == bare["bbox"]
    assert again["mass"]["made_g"] == pytest.approx(bare["mass"]["made_g"])


def test_the_steps_place_every_part_once_and_use_every_screw(pack, bare):
    built = assemble(SystemSpec.model_validate(examples.robot_chassis("nema17")))
    st = package.steps(built)
    assert len(st) == 8                                      # 9 placed parts, the deck is where it starts
    assert sum(len(s["screws"]) for s in st) == 14 + 2       # and the two set screws
    assert next(s for s in st if "wheel_l" in s["text"])["screws"][0]["screw"] == "ISO 4026 M3×5"
    text = pack[0].read("ASSEMBLY.md").decode()
    assert text.count("ISO 4762 M3×8 into") == 8 and text.count("with a 1.5 mm hex key (put it in straight through the hole in the rim; its long arm must be longer than 38.7 mm) until its tip presses") == 2 and "Ø2.5 mm" in text
    # a screw is only called for once everything it passes through is in place
    assert text.index("Left motor screw 1") > text.index("Left motor against its bracket")


def test_the_bom_and_the_report_say_what_is_bought_and_what_was_not_checked(pack):
    z = pack[0]
    rows = z.read("bom.csv").decode().strip().split("\n")
    assert len(rows) == 11 and any("2,ISO 4026 M3×5" in r and "Aspen" in r for r in rows) and rows[0].startswith("item,qty,part")
    assert any("NEMA ICS 16" in r for r in rows) and any(r.startswith("9,8,ISO 4762 M3×8") for r in rows)
    rep = z.read("VALIDATION.md").decode()
    assert "## Ground contact: PASS" in rep and "## Tipping: NOT CHECKED" in rep
    assert "has not been built or tested physically" in rep and "Not checked by FORGE" in rep


# ------------------------------------------------------------------ a motor with a maker's datasheet
def test_the_sourced_motor_carries_its_makers_numbers_and_they_cannot_be_overridden():
    from forge.systems.library import LIBRARY

    it = LIBRARY["stepperonline_17hs19_2004s1"]
    assert "DWG A0842" in it.source and "omc-stepperonline.com" in it.source
    # the BOM and the page say what the Devpost text says: the drawing number is FORGE's label, not read off the drawing
    assert "was not found on the drawing that was read" in it.source
    assert (it.props["mass_g"], it.props["holding_torque_ncm"], it.props["body_length"]) == (390.0, 59.0, 48.0)
    assert (it.props["shaft_flat_across"], it.props["shaft_flat_length"]) == (4.5, 15.0)
    assert it.options == ()
    s = examples.robot_chassis()
    next(p for p in s["parts"] if p["id"] == "motor_l")["params"] = {"mass_g": 100}
    ch = view.change_view(examples.robot_chassis(), [{"part": "motor_l", "param": "mass_g", "value": 100}])
    assert not ch["ok"] and "fixed" in ch["errors"][0]


def test_the_shaft_of_the_sourced_motor_has_its_flat():
    from forge.systems.library import LIBRARY

    it = LIBRARY["stepperonline_17hs19_2004s1"]
    v, _ = it.resolve({})
    shaft = next(c for c in it.build(v) if c.name == "Shaft").shape
    r, c, n = 2.5, 4.5 - 2.5, 15.0
    seg = r * r * math.acos(c / r) - c * math.sqrt(r * r - c * c)        # area of the circular segment cut off
    assert shaft.Volume() == pytest.approx(math.pi * r * r * (24.0 - 2.0) - seg * n, rel=1e-9)


def test_with_the_sourced_motor_every_check_runs_and_passes():
    b = view.build_view(examples.robot_chassis())
    assert {c["id"]: c["status"] for c in b["checks"]} == {k: "pass" for k in (
        "mates", "interference", "fasteners", "ground", "coupling", "stability", "drive", "retention")} | {
        "flat_torque": "warn"}      # eng-fix 2026-12-14: the wheels' printed flats at twice the holding torque, safety factor 0.45
    assert b["mass"]["without_mass"] == [] and b["duty"]["drive"]["holding_torque_nm"] == pytest.approx(0.59)
    assert "0.15 mm between the bore's flat and the shaft's" in _check(b, "coupling")["detail"]


def test_a_wheel_turned_half_a_turn_on_the_flat_is_caught_as_an_overlap():
    s = examples.robot_chassis()
    next(m for m in s["mates"] if m["a"] == "motor_l.shaft")["angle"] = 180.0
    built = assemble(SystemSpec.model_validate(s))
    bad = next(c for c in built.checks if c["id"] == "interference")
    assert bad["status"] == "fail" and "wheel_l" in bad["detail"]


def test_a_round_bore_on_a_round_shaft_is_reported_as_slipping(bare):
    c = _check(bare, "coupling")                              # with the set screw: friction under its tip
    assert c["status"] == "warn" and "only friction under that tip" in c["detail"] and "may turn on its shaft" in c["detail"]
    s = examples.robot_chassis("nema17")
    s["joints"] = [j for j in s["joints"] if j["kind"] != "set_screw"]
    c = _check(view.build_view(s), "coupling")                # without it: nothing
    assert c["status"] == "fail" and c["gate"] is False and "would turn on its shaft" in c["detail"]
