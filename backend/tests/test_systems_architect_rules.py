"""What the Systems Architect's rules say about joints and mates, checked on the CAD kernel, and the repair
advice for a set screw that misses."""

import pytest

from forge.systems import examples, repair
from forge.systems.build import SystemError_, assemble


def checks(built):
    return {c["id"]: c["status"] for c in built.checks}


def wheel_on_motor():
    """The motor stand with the robot base's wheel: D bore, flush web, a set screw over the flat."""
    spec = examples.motor_stand("stepperonline_17hs19_2004s1")
    spec["parts"][-1]["params"].update(bore_type="d_shaft", hub_diameter=16, web_position="flush", bore_clearance=0.3,
                                       bore_lead_in=0.5)
    spec["links"].append({"set": "wheel.flat_depth", "to": "motor.shaft_diameter - motor.shaft_flat_across"})
    spec["joints"].append({"kind": "set_screw", "at": "wheel.bore", "into": "wheel", "onto": "motor",
                           "size": "M3", "along": "wheel.web_thickness / 2", "access": True})
    return spec


def test_mates_may_come_in_any_order():
    spec = examples.motor_stand()
    built = assemble(spec)
    spec["mates"] = spec["mates"][::-1]          # the wheel's mate first, before its motor is placed
    again = assemble(spec)
    assert "fail" not in checks(again).values()
    for pid, p in built.parts.items():
        assert again.parts[pid].transform == pytest.approx(p.transform)


def test_the_wheel_set_screw_clamps_on_the_flat():
    built = assemble(wheel_on_motor())
    assert "fail" not in checks(built).values()
    (screw,) = [j for j in built.joints if j.get("press_on")]
    assert screw["pressed"] and screw["tip_on_flat_mm2"] > 0 and screw["engagement_d"] >= 1.5
    assert checks(built)["retention"] == "pass"


def test_repair_names_the_missing_shaft_part_alongside_other_mistakes():
    spec = wheel_on_motor()
    spec["joints"][-1].update(onto="missing_shaft", into="missing_hub")
    lines = repair.precheck(spec)
    assert any("cuts 'missing_hub'" in line for line in lines)
    assert any("presses on 'missing_shaft'" in line for line in lines)


def test_repair_explains_a_set_screw_that_misses_the_shaft():
    spec = wheel_on_motor()
    spec["joints"][-1]["along"] = 30
    with pytest.raises(SystemError_) as error:
        assemble(spec)
    assert any("wheel.bore" in line and "`along`" in line for line in repair.explain(error.value.errors))


def test_repair_explains_a_set_screw_that_misses_the_hub():
    spec = wheel_on_motor()
    spec["joints"][-1]["into"] = "bracket"
    with pytest.raises(SystemError_) as error:
        assemble(spec)
    assert any("wheel.bore" in line and "`into`" in line for line in repair.explain(error.value.errors))


def test_reverse_bolts_share_a_face_with_dx():
    """`reverse` on the underside of the part under the head; `dx` moves each screw along the interface's x."""
    spec = {"parts": [
        {"id": "base", "template": "custom", "params": {"base_shape": "box", "height": 12}},
        {"id": "lid", "template": "custom", "params": {"base_shape": "box", "length": 40, "height": 4}}],
        "mates": [{"a": "base.top", "b": "lid.bottom", "kind": "against"}],
        "joints": [{"kind": "bolt", "at": "lid.bottom", "through": ["lid"], "into": "base", "size": "M3", "reverse": True, "dx": x}
                   for x in ("-lid.length / 4", "lid.length / 4")]}
    built = assemble(spec)
    assert checks(built)["fasteners"] == checks(built)["interference"] == "pass"
    assert [j["frame"][0][3] for j in built.joints] == pytest.approx([-10, 10])


def test_a_pass_joint_opens_0_4_mm_on_the_diameter_by_default():
    spec = examples.motor_stand()
    pilot = next(j for j in spec["joints"] if j["kind"] == "pass")
    del pilot["clearance"]
    (row,) = [j for j in assemble(spec).joints if j["kind"] == "pass"]
    assert row["opening_mm"] == pytest.approx(22 + 0.4)


def test_the_bearing_seat_stops_it_one_way_only():
    spec = {"parts": [
        {"id": "plate", "template": "custom", "params": {"base_shape": "box"}},
        {"id": "bearing", "hardware": "bearing_625"},
        {"id": "shaft", "template": "custom", "params": {"base_shape": "cylinder", "height": 30}}],
        "links": [{"set": "plate.height", "to": "bearing.width"},
                  {"set": "shaft.diameter", "to": "bearing.bore_diameter"}],
        "mates": [{"a": "plate.top", "b": "bearing.side_b", "kind": "against", "offset": "1 - bearing.width"},
                  {"a": "bearing.bore", "b": "shaft.axis", "kind": "align", "offset": -15}],
        "joints": [{"kind": "pass", "at": "bearing.outer", "through": ["plate"], "clearance": 0,
                    "depth": "bearing.width - 1", "opening": "bearing.outer_diameter - 2.6"}]}
    built = assemble(spec)
    assert checks(built)["mates"] == checks(built)["interference"] == "pass"
    (seat,) = built.joints
    assert seat["through"][0]["lip_mm"] == pytest.approx(1)
    bearing = next(r for r in built.retention if r["part"] == "bearing")
    (held,) = [w for w in bearing["ways"] if w["held"]]
    assert held["by"] == ["plate"] and held["travel_mm"] == pytest.approx(0)
    assert checks(built)["retention"] == "warn"
