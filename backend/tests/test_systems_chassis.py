"""The hand-written robot base (forge/systems/examples.py) through the general system code:
holes cut by joints where the hardware sits, screws chosen, checks measured, exports read back,
and changes that travel through the links or roll back."""
import dataclasses

import pytest

from forge import engine
from forge import assembly as asm
from forge.systems import export
from forge.systems.build import assemble, check_for_change
from forge.systems.examples import robot_chassis
from forge.systems.graph import apply_change
from forge.systems.library import LIBRARY
from forge.systems.spec import SystemSpec


@pytest.fixture(scope="module")
def built():
    return assemble(robot_chassis("nema17"))


def _holes(shape, radius):
    return [c for c in asm.cylinders(shape) if abs(c["radius"] - radius) <= 1e-6]


def test_it_builds_and_every_check_passes(built):
    assert [(c["id"], c["status"]) for c in built.checks[:4]] == [("mates", "pass"), ("interference", "pass"),
                                                                 ("fasteners", "pass"), ("ground", "pass")]
    assert all(c["basis"] == "measured" for c in built.checks[:4])
    # this generic motor has no flat on record and a round bore: only the set screw's tip drives the wheel
    c = next(c for c in built.checks if c["id"] == "coupling")
    assert c["status"] == "warn" and "only friction under that tip" in c["detail"]
    assert len(built.mates) == 8 and all(m["ok"] and m["solid"] for m in built.mates)
    made = [p for p in built.parts.values() if p.kind == "made"]
    assert len(made) == 7 and len(built.components) == 27   # 7 made, 2 motors of 2 solids, 14 + 2 screws
    SystemSpec.model_validate(built.summary()["spec"])


def test_the_wheels_stand_on_the_ground_and_the_skids_just_clear_it(built):
    low = {c.name: engine.exact_bbox(c.shape).zmin for c in built.components}
    assert low["wheel_l"] == pytest.approx(low["wheel_r"])
    assert low["skid_front"] - low["wheel_l"] == pytest.approx(0.5)
    assert min(low.values()) == pytest.approx(low["wheel_l"])
    cg = built.mass["center_of_gravity"]
    assert abs(cg[0]) < 1e-6 and abs(cg[1]) < 1e-6          # symmetric left to right and front to back
    assert set(built.mass["without_mass"]) == {"motor_l", "motor_r"}


def test_the_bracket_was_drilled_where_the_motor_is(built):
    """Nothing in the bracket's parameters places these holes: the joints cut them at the motor's
    tapped holes and pilot boss. Measured on the bracket in its own coordinates."""
    b = built.parts["bracket_l"]
    shape = b.components[0].shape
    t, H = 4.0, 56.3
    axis_z = (H + t) / 2
    pilot = _holes(shape, (22.0 + 0.3) / 2)
    assert len(pilot) == 1
    assert abs(pilot[0]["axis"][0]) == pytest.approx(1.0)
    assert pilot[0]["origin"][1] == pytest.approx(46.3 / 2) and pilot[0]["origin"][2] == pytest.approx(axis_z)
    in_upright = [c for c in _holes(shape, 3.4 / 2) if abs(abs(c["axis"][0]) - 1) < 1e-9]
    got = sorted((round(c["origin"][1] - 46.3 / 2, 6), round(c["origin"][2] - axis_z, 6)) for c in in_upright)
    assert got == sorted((sy * 15.5, sz * 15.5) for sy in (1, -1) for sz in (1, -1))
    assert len([c for c in _holes(shape, 3.4 / 2) if abs(abs(c["axis"][2]) - 1) < 1e-9]) == 2  # its own base holes
    # and the deck got a tap-drill hole under each bracket and skid screw: 4 + 2, Ø2.5 (M3: d − P)
    deck = built.parts["deck"].components[0].shape
    assert len(_holes(deck, 2.5 / 2)) == 4 and len(_holes(deck, 3.4 / 2)) == 2
    assert len(b.cuts) == 1 + 4 + 2


def test_screws_are_chosen_from_measured_material(built):
    by = {r["title"]: r for r in built.joints if r["kind"] == "bolt"}
    m = by["Left motor screw 1"]            # 4 mm of bracket, then a 4.5 mm tapped hole in the motor
    assert (m["clamp_mm"], m["screw"], m["engagement_mm"]) == (4.0, "ISO 4762 M3×8", 4.0)
    assert m["tap_drill_mm"] is None and m["meets_minimum"]
    d = by["Left bracket screw 1"]          # 4 mm of bracket base, then the 6 mm deck
    assert (d["clamp_mm"], d["screw"], d["thread_material_mm"]) == (4.0, "ISO 4762 M3×10", 6.0)
    assert d["thread_measured_mm"] == pytest.approx(6.0, abs=1e-6) and d["engagement_d"] == pytest.approx(2.0)
    s = by["Front skid screw"]              # 6 mm of deck, then an 8.35 mm skid: the screw must not come out below
    assert (s["clamp_mm"], s["screw"]) == (6.0, "ISO 4762 M3×12") and s["engagement_mm"] < s["thread_material_mm"]
    w = by["Left wheel set screw"]          # round shaft: 2.5 to the hub's 8.0 leaves 5.5 mm
    assert (w["seat_mm"], w["screw"]) == (2.5, "ISO 4026 M3×5")
    assert sum(1 for r in by.values() if r.get("screw")) == 14 + 2 == sum(1 for p in built.parts if p.startswith("screw_"))


def test_exports_read_back(built):
    data, rep = export.assembly_step(built)
    assert rep["ok"] and rep["solids_read"] == 27 and data[:13] == b"ISO-10303-21;"
    stl = export.part_files(built, "stl")
    assert [f["part"] for f in stl] == ["deck", "skid_front", "skid_rear", "bracket_l", "wheel_l", "bracket_r", "wheel_r"]
    assert all(f["report"]["ok"] and f["report"]["watertight"] for f in stl)
    step = export.part_files(built, "step")
    assert all(f["report"]["ok"] for f in step)


# ------------------------------------------------------------------------------ changes
def _after(ch):
    return {c["ref"]: (c["before"], c["after"]) for c in ch.changed}


def test_bigger_wheels_lengthen_the_skids_and_their_screws():
    ch = apply_change(robot_chassis("nema17"), [{"part": "wheel_l", "param": "diameter", "value": 110}], check_for_change)
    assert ch.ok, ch.errors
    a = _after(ch)
    assert set(a) == {"wheel_l.diameter", "wheel_r.diameter", "skid_front.height", "skid_rear.height"}
    assert a["skid_front.height"] == (pytest.approx(8.35), pytest.approx(18.35))
    skid = next(r for r in ch.result.joints if r["title"] == "Front skid screw")
    assert skid["screw"] == "ISO 4762 M3×20"   # 6 mm of deck + the longest standard length inside 18.35 mm
    low = {c.name: engine.exact_bbox(c.shape).zmin for c in ch.result.components}
    assert low["skid_front"] - low["wheel_r"] == pytest.approx(0.5)


def test_a_motor_option_that_nothing_reads_changes_nothing_else():
    ch = apply_change(robot_chassis("nema17"), [{"part": "motor_l", "param": "body_length", "value": 34}], check_for_change)
    assert ch.ok and list(_after(ch)) == ["motor_l.body_length"]


def test_a_thinner_deck_is_allowed_but_the_short_threads_are_reported():
    ch = apply_change(robot_chassis("nema17"), [{"part": "deck", "param": "thickness", "value": 4}], check_for_change)
    assert ch.ok
    assert set(_after(ch)) == {"deck.thickness", "skid_front.height", "skid_rear.height"}
    f = next(c for c in ch.result.checks if c["id"] == "fasteners")
    assert f["status"] == "warn" and "bracket screw" in f["detail"] and "1.5 × d" in f["detail"]


def test_a_deck_too_narrow_for_two_motors_rolls_back():
    before = SystemSpec.model_validate(robot_chassis("nema17")).model_dump()
    ch = apply_change(robot_chassis("nema17"), [{"part": "deck", "param": "width", "value": 84}], check_for_change)
    assert not ch.ok and ch.spec == before
    assert "Interference" in ch.errors[0] and "motor_l/Motor and motor_r/Motor" in ch.errors[0]


def test_swapping_a_motor_moves_the_holes_and_resizes_what_depends_on_it(monkeypatch):
    """With a stand-in motor (a test fixture, not data about any real motor): a bigger frame and a
    thicker shaft on the left side only."""
    real = LIBRARY["nema17"]
    fake = dataclasses.replace(real, id="test_motor", name="Test motor", source="test fixture: not a real motor",
                               props={**real.props, "flange": 50.0, "bolt_square": 38.0, "pilot_diameter": 26.0,
                                      "shaft_diameter": 6.0})
    monkeypatch.setitem(LIBRARY, "test_motor", fake)
    # one side only: the axles end up at two heights, and the ground check refuses it
    one = apply_change(robot_chassis("nema17"), [{"part": "motor_l", "hardware": "test_motor"}], check_for_change)
    assert not one.ok and "wheel_l is 3.85 mm higher" in one.errors[0]
    ch = apply_change(robot_chassis("nema17"), [{"part": m, "hardware": "test_motor"} for m in ("motor_l", "motor_r")],
                      check_for_change)
    assert ch.ok, ch.errors
    a = _after(ch)
    assert a["wheel_l.bore_diameter"] == (5.0, 6.0)
    # the hub stays Ø16: from the thicker shaft, 3.0, to 8.0 is still 5 mm, so the same M3×5 ends level with it
    sets = [r for r in ch.result.joints if r.get("press_on")]
    assert [(r["seat_mm"], r["screw"], r["pressed"]) for r in sets] == [(3.0, "ISO 4026 M3×5", True)] * 2
    assert a["bracket_l.width"] == (pytest.approx(46.3), 54.0)
    assert a["bracket_l.upright_height"] == (pytest.approx(56.3), 64.0)
    assert a["bracket_r.width"] == a["bracket_l.width"] and not [r for r in a if r.split(".")[0] == "deck"]
    shape = ch.result.parts["bracket_l"].components[0].shape
    axis_z = (64.0 + 4.0) / 2
    in_upright = [c for c in _holes(shape, 3.4 / 2) if abs(abs(c["axis"][0]) - 1) < 1e-9]
    got = sorted((round(c["origin"][1] - 27.0, 6), round(c["origin"][2] - axis_z, 6)) for c in in_upright)
    assert got == sorted((sy * 19.0, sz * 19.0) for sy in (1, -1) for sz in (1, -1))
    assert len(_holes(shape, 26.3 / 2)) == 1
    fit = next(m for m in ch.result.mates if m["title"] == "Left wheel on the motor shaft")
    assert fit["solid"]["measured"]["diametral_clearance_mm"] == pytest.approx(0.3)
    right = ch.result.parts["bracket_r"].components[0].shape
    assert len(_holes(right, 26.3 / 2)) == 1
