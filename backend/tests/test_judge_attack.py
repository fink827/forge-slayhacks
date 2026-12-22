"""What an engineer trying the three example systems hits in ten minutes (2026-12-09): each test is an
edit the page offers, with the answer worked out here by hand."""
import copy

import pytest

from forge.systems import examples, words
from forge.systems.build import assemble, check_for_change
from forge.systems.graph import apply_change


def _check(built, cid):
    return next(c for c in built.checks if c["id"] == cid)


def _after(ch):
    return {c["ref"]: (c["before"], c["after"]) for c in ch.changed}


# ----------------------------------------------------------------------------- a factor in words
def test_a_factor_under_its_mark_never_reads_as_the_mark():
    assert words.factor(1.992, 1.0, 2.0) == "1.99"          # "2.0 times the load", and a fail, contradict each other
    assert words.factor(1.9996, 1.0, 2.0) == "1.9996"
    assert words.factor(1.99999999, 1.0, 2.0) == "1.9999"   # cut, not rounded, when rounding never gets under
    assert words.factor(0.96, 1.0, 2.0) == "0.96"
    assert words.factor(0.9951, 1.0, 2.0, places=2) == "0.995"


def test_a_factor_that_is_not_near_a_mark_reads_as_before():
    assert words.factor(2.0, 1.0, 2.0) == "2.0"
    assert words.factor(2.04, 1.0, 2.0) == "2.0"            # over the mark: rounding down to it is no contradiction
    assert words.factor(5.27, 1.0, 2.0) == "5.3"
    assert words.factor(1.25, 1.0, 2.0, places=2) == "1.25"
    assert words.factor(0.0, 1.0, 2.0) == "0.0"


def test_speed_in_words_is_never_zero_for_a_wheel_that_turns():
    assert words.rpm(63.66) == "64"
    assert words.rpm(1200.0) == "1200"
    assert words.rpm(0.2122) == "0.21"
    assert words.rpm(0.0) == "0"


# ----------------------------------------------------------------------------- the gear reduction
def test_a_drive_just_short_of_twice_the_load_does_not_read_as_twice():
    """Pinion 18 → 24 teeth: 59 N·cm × 45 / 24 × 0.9 = 99.5625 N·cm against 50, a factor of 1.99. Since the review of
    2026-12-14 that is a warning (the motor holds the load, with less than the 2× asked); under 1 it fails. Never a pass."""
    ch = apply_change(examples.gear_reduction(), [{"part": "pinion", "param": "teeth", "value": 24}], check_for_change)
    assert ch.ok, ch.errors
    drive = _check(ch.result, "drive")
    assert drive["status"] == "warn"
    assert "99.6 N·cm, 1.99 times the load" in drive["detail"]
    assert "2.0 times the load" not in drive["detail"]


# ----------------------------------------------------------------------------- the robot base
def test_a_thicker_motor_bracket_is_made_on_both_sides():
    """Both wheels stand on the ground only if both brackets are the same, so the right one follows the
    left one, as the right wheel follows the left wheel. 1 mm more under each motor lifts both axles by
    1 mm: the deck rises with them and the skids grow by the same 1 mm."""
    ch = apply_change(examples.robot_chassis(), [{"part": "bracket_l", "param": "thickness", "value": 5}], check_for_change)
    assert ch.ok, ch.errors
    a = _after(ch)
    assert a["bracket_l.thickness"] == (4.0, 5.0) and a["bracket_r.thickness"] == (4.0, 5.0)
    assert a["bracket_l.upright_height"][1] - a["bracket_l.upright_height"][0] == pytest.approx(1.0)
    assert a["bracket_r.upright_height"] == a["bracket_l.upright_height"]
    assert _check(ch.result, "ground")["status"] == "pass"
    assert ch.result.failing == []


def test_the_right_bracket_alone_is_still_refused_with_the_reason():
    """The link can be taken out of a system: then one thicker bracket leaves a wheel in the air, and that is said."""
    spec = examples.robot_chassis()
    spec["links"] = [k for k in spec["links"] if k["set"] != "bracket_r.thickness"]
    ch = apply_change(spec, [{"part": "bracket_l", "param": "thickness", "value": 5}], check_for_change)
    assert not ch.ok and "wheel_l is 1.00 mm higher" in ch.errors[0]


def test_a_crawling_robot_is_not_said_to_stand_still():
    spec = examples.robot_chassis()
    spec["duty"]["speed_m_s"] = 0.001                       # 0.001 / (2π × 0.045) × 60 = 0.2122 rev/min
    drive = _check(assemble(spec), "drive")
    assert "turns at 0.21 rev/min" in drive["detail"] and " 0 rev/min" not in drive["detail"]


# ----------------------------------------------------------------------------- the gripper
@pytest.mark.parametrize("back", [0.0, 0.2])
def test_a_grip_point_at_the_fingertips_is_measured_not_a_kernel_error(back):
    """`contact_from_tip` may be 0 (the page's "Grip point, from the fingertip"): the strip the gap is
    measured on then ends at the tip. The example's faces are 2 mm short of the midline at the tips and
    fall back 1 in 4 behind them, so closed the nearest points of the two strips are the tips themselves,
    2 × 2 = 4 mm apart (10 mm back the strip's near edge is 9.5 mm back: 4 + 2 × 9.5 / 4 = 8.75 mm)."""
    spec = copy.deepcopy(examples.gripper())
    spec["duty"]["contact_from_tip"] = back
    built = assemble(spec)
    jaw = _check(built, "jaw")
    assert jaw["status"] in ("pass", "fail")
    assert f"{back:g} mm back from their tips" in jaw["detail"]
    assert built.duty["jaw"]["closed_mm"] == pytest.approx(4.0, abs=1e-6)
    assert _check(built, "grip")["status"] != "pass" or built.duty["grip"]["margin"] >= 2   # judged or said not to be: no crash
