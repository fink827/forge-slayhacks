"""Whether an arm's motors can hold it (forge/systems/arm.py): answers worked by hand."""
import copy
import math

import numpy as np
import pytest
from pydantic import ValidationError

from forge.systems import arm, examples, own_change, own_edit, plain_edit, shorthand
from forge.systems.build import assemble, check_for_change
from forge.systems.graph import apply_change, resolve
from forge.systems.kind import Machine
from forge.systems.spec import ArmDutySpec, SystemSpec

G = 9.80665
STEPPER = "stepperonline_17hs19_2004s1"      # 59 N·cm holding torque and 390 g on its datasheet
GENERIC = "nema17"                           # the frame size alone: no torque and no mass on record
HOLD = 59.0

# A plate on the bench, a motor under it with its shaft up, and a PETG bar 100 × 20 × 10 mm on the shaft, the shaft 10 mm from
# one end. PETG is 1.27 g/cm³, so the solid bar is 20 cm³ × 1.27 = 25.4 g with its centre 50 − 10 = 40 mm from the shaft. The
# hole for the shaft is on the axis: what it removes has no lever arm, so the bar's first moment is 25.4 g × 40 mm exactly.
LEVER = """name Lever
plate: plate steel1018 length=100 width=80 thickness=6 corner_holes=no
motor: @{motor}
arm: box petg length=100 width=20 height=10
plate.bottom > motor.face
motor.shaft > arm.bottom +plate.thickness+4 dx=arm.length/2-10
pass motor.pilot thru plate c=0.3
bolt motor.mount_* thru plate
pass motor.shaft thru arm c=0.1
{duty}"""
BAR_KG, BAR_ARM = 0.0254, 40.0
BAR_NCM = G * BAR_KG * BAR_ARM / 10          # 0.99636 N·cm with the shaft lying level

# The two-joint arm FORGE's lessons draw: a second motor rides on the end of the bar and turns a small disc.
TWO = """name Arm with two joints
plate: plate steel1018 length=115 width=80 thickness=6 corner_holes=no
motor: @{shoulder}
bar: box petg length=190 width=46 height=10
elbow_motor: @{elbow}
turntable: cylinder petg diameter=50 height=10
plate.bottom > motor.face
motor.shaft > bar.bottom +plate.thickness+4 dx=bar.length/2-23
bar.bottom > elbow_motor.face dx=bar.length/2-23
elbow_motor.shaft > turntable.bottom +bar.height+4
pass motor.pilot thru plate c=0.3
bolt motor.mount_* thru plate
pass motor.shaft thru bar c=0.1
pass elbow_motor.pilot thru bar c=0.3
bolt elbow_motor.mount_* thru bar
pass elbow_motor.shaft thru turntable c=0.1
{duty}"""

_built: dict = {}


def lever(duty: str = "", motor: str = STEPPER) -> dict:
    return shorthand.read(LEVER.format(motor=motor, duty=duty))


def two(duty: str = "", shoulder: str = STEPPER, elbow: str = STEPPER) -> dict:
    return shorthand.read(TWO.format(shoulder=shoulder, elbow=elbow, duty=duty))


def geared_arm(duty: dict | None) -> dict:
    """The gear reduction (18 : 45 teeth) with a bar 100 × 14 × 6 mm on its output shaft, the shaft 12 mm from one end."""
    s = copy.deepcopy(examples.gear_reduction())
    s["parts"].append({"id": "arm", "template": "custom", "name": "Arm", "material": "petg",
                       "params": {"base_shape": "box", "length": 100, "width": 14, "height": 6}})
    s["mates"].append({"a": "shaft.axis", "b": "arm.bottom", "kind": "against", "offset": "shaft.height - 8", "dx": "arm.length / 2 - 12"})
    s["joints"].append({"kind": "pass", "at": "shaft.axis", "through": ["arm"], "clearance": 0.1})
    s["duty"] = duty
    return s


def build(key: str, spec):
    if key not in _built:
        _built[key] = assemble(resolve(spec() if callable(spec) else spec))
    return _built[key]


def row(built) -> dict | None:
    return next((c for c in built.checks if c["id"] == "arm_hold"), None)


def joint(r: dict, motor: str = "motor") -> dict:
    return next(j for j in r["numbers"]["joints"] if j["motor"] == motor)


# ------------------------------------------------------------------------------------------ the lever, by hand
def test_lever_on_a_wall_needs_g_times_mass_times_lever_arm():
    r = row(build("lever90", lambda: lever("duty arm tilt_deg=90")))
    j = joint(r)
    assert j["first_moment_kg_mm"] == pytest.approx(BAR_KG * BAR_ARM, rel=1e-4)
    assert j["needed_ncm"] == pytest.approx(BAR_NCM, rel=1e-4) == pytest.approx(0.99636, rel=1e-4)
    assert j["available_ncm"] == HOLD and j["torque_gain"] == 1.0
    assert j["margin"] == pytest.approx(HOLD / BAR_NCM, rel=1e-4)
    assert r["numbers"]["margin"] == j["margin"] and r["numbers"]["margin_asked"] == arm.MARGIN == 1.5
    assert r["gate"] is True and r["basis"] == "calculated"
    assert "sin β" in r["formula"] and "T_have / T_need" in r["formula"]
    said = " ".join(r["assumptions"])
    for word in ("standing still", "reaches furthest", "density", "datasheet", "not a standard"):
        assert word in said or word in r["formula"], word
    assert "59.2 times" in r["detail"] and "1.0 N·cm" in r["detail"]


def test_a_bar_on_a_round_shaft_is_a_warning_however_much_torque_there_is():
    """59 times the torque is not a pass while nothing fixes the bar to the shaft: the row says what is missing."""
    r = row(build("lever90", lambda: lever("duty arm tilt_deg=90")))
    assert joint(r)["not_fixed"] == ["arm"]
    assert r["status"] == "warn" and r["parts"] == ["motor"]
    assert "nothing in the design fixes Arm" in r["plain"]
    assert "set screw" in r["detail"]


def test_as_drawn_an_upright_shaft_is_asked_nothing_and_the_level_case_is_still_said():
    b = build("lever", lever)
    r = row(b)
    j = joint(r)
    assert r["status"] == "pass" and not b.failing
    assert j["needed_ncm"] == 0 and j["margin"] is None and j["axis_from_upright_deg"] == pytest.approx(0, abs=1e-6)
    assert j["level_needed_ncm"] == pytest.approx(BAR_NCM, rel=1e-4)
    assert j["level_margin"] == pytest.approx(HOLD / BAR_NCM, rel=1e-4)
    assert "upright" in r["plain"] and "Lying level" in r["detail"]
    assert r["numbers"]["payload_kg"] == 0 and r["numbers"]["tilt_deg"] == 0


def test_tipped_thirty_degrees_takes_half_the_level_torque():
    r = row(build("lever30", lambda: lever("duty arm tilt_deg=30")))
    assert joint(r)["needed_ncm"] == pytest.approx(BAR_NCM * math.sin(math.radians(30)), rel=1e-4)
    assert joint(r)["level_needed_ncm"] == pytest.approx(BAR_NCM, rel=1e-4)


# ------------------------------------------------------------------------------------------ a load at the tool end
def payload_ncm(kg: float) -> float:
    """The load hangs at the bar's corner furthest from the shaft: 90 mm along and 10 mm across. The two first moments add as
    vectors: (25.4 g × 40 + kg × 90) along and kg × 10 across."""
    return G * math.hypot(BAR_KG * BAR_ARM + kg * 90, kg * 10) / 10


def test_half_a_kilo_at_the_tip_is_a_thin_margin():
    r = row(build("lever90+500", lambda: lever("duty arm payload_kg=0.5 tilt_deg=90")))
    j = joint(r)
    assert payload_ncm(0.5) == pytest.approx(45.392, abs=1e-3)
    assert j["needed_ncm"] == pytest.approx(payload_ncm(0.5), rel=1e-4)
    assert j["margin"] == pytest.approx(HOLD / payload_ncm(0.5), rel=1e-4) == pytest.approx(1.2998, abs=1e-3)
    assert r["status"] == "warn" and j["margin"] < arm.MARGIN
    assert "500 g load" in r["detail"] and "1.5 times the need" in r["detail"]
    assert any("point mass" in a and "90.6 mm" in a for a in r["assumptions"])


def test_a_kilo_at_the_tip_fails_and_gates():
    b = build("lever90+1000", lambda: lever("duty arm payload_kg=1 tilt_deg=90"))
    r = row(b)
    assert joint(r)["needed_ncm"] == pytest.approx(payload_ncm(1.0), rel=1e-4) == pytest.approx(89.79, abs=0.01)
    assert joint(r)["margin"] == pytest.approx(0.657, abs=1e-3)
    assert r["status"] == "fail" and r["gate"] is True
    assert [c["id"] for c in b.failing] == ["arm_hold"]
    assert "not enough" in r["plain"] and "stronger motor" in r["detail"]


def test_a_change_to_a_load_the_motor_cannot_hold_is_refused():
    base = lever("duty arm payload_kg=0.5 tilt_deg=90")
    ok = apply_change(base, [{"part": "duty", "param": "payload_kg", "value": 0.6}], check_for_change)
    assert ok.ok and ok.spec["duty"]["payload_kg"] == 0.6
    no = apply_change(base, [{"part": "duty", "param": "payload_kg", "value": 1.0}], check_for_change)
    assert not no.ok and no.spec["duty"]["payload_kg"] == 0.5
    assert no.errors[0].startswith("Holding torque:") and "89.8 N·cm" in no.errors[0]


def test_the_load_can_be_put_on_a_named_face():
    """On the middle of the bar's top face the load is 40 mm from the shaft, like the bar's own centre."""
    r = row(build("lever90+on", lambda: lever("duty arm payload_kg=0.5 payload_on=arm.top tilt_deg=90")))
    assert joint(r)["needed_ncm"] == pytest.approx(G * (BAR_KG + 0.5) * 40 / 10, rel=1e-4)
    assert any("at arm.top" in a for a in r["assumptions"])


# ------------------------------------------------------------------------------------------ what is not on record
def test_no_torque_on_record_is_not_checked_never_a_pass():
    r = row(build("generic90", lambda: lever("duty arm tilt_deg=90", GENERIC)))
    j = joint(r)
    assert r["status"] == "unknown" and r["basis"] == "not checked"
    assert j["status"] == "unknown" and j["available_ncm"] is None and j["margin"] is None
    assert j["needed_ncm"] == pytest.approx(BAR_NCM, rel=1e-4)            # what it would have to hold is still said
    assert "no holding torque is on record for Motor" in r["plain"]
    assert "datasheet" in r["detail"]


def test_no_torque_on_record_and_nothing_asked_passes_but_the_level_case_stays_unknown():
    """The one case with no number behind a pass: an upright shaft is asked no torque at all."""
    r = row(build("generic+500", lambda: lever("duty arm payload_kg=0.5", GENERIC)))
    j = joint(r)
    assert r["status"] == "pass" and j["needed_ncm"] == 0
    assert j["level_status"] == "unknown" and j["level_margin"] is None
    assert "no holding torque is on record for Motor to compare" in r["detail"]


def test_a_carried_motor_with_no_mass_on_record_leaves_its_carrier_not_checked():
    r = row(build("two90-generic-elbow", lambda: two("duty arm tilt_deg=90", elbow=GENERIC)))
    j = joint(r)
    assert j["missing_mass"] == ["elbow_motor"]
    assert j["status"] == "unknown" and r["status"] == "unknown"
    assert "mass of Elbow motor is not on record" in r["detail"]
    assert j["margin"] > 1                                                # the known part alone is held, which is not a pass


# ------------------------------------------------------------------------------------------ two joints
def test_the_lesson_arm_passes_as_drawn_and_fails_on_a_wall():
    """The shoulder carries the bar, the 390 g elbow motor 144 mm out and the disc: more than 390 g × 144 mm alone, less than
    that with a solid bar (111 g at 72 mm), the disc (25 g) and four screws at the elbow. 59 N·cm does not hold it level."""
    least = G * 0.390 * 144 / 10                                          # 55.07 N·cm
    most = G * (0.390 * 144 + 0.111 * 72 + 0.035 * 144) / 10              # 67.85 N·cm
    flat = row(build("two", two))
    j = joint(flat)
    assert flat["status"] == "pass" and j["needed_ncm"] == 0
    assert least < j["level_needed_ncm"] < most
    assert j["level_status"] == "fail" and "not enough" in flat["plain"]
    b = build("two90", lambda: two("duty arm tilt_deg=90"))
    wall = row(b)
    assert wall["status"] == "fail" and [c["id"] for c in b.failing] == ["arm_hold"]
    assert least < joint(wall)["needed_ncm"] < most
    assert joint(wall)["needed_ncm"] == pytest.approx(j["level_needed_ncm"], rel=1e-9)
    assert [x["motor"] for x in wall["numbers"]["joints"]] == ["motor"]   # the disc is balanced on the elbow: it asks nothing
    assert "Elbow motor" in wall["detail"] and "Turntable" in wall["detail"]


def test_a_two_joint_arm_stays_an_arm_with_its_duty():
    assert Machine(two()).duty is None and Machine(two("duty arm payload_kg=0.2")).duty is None
    assert Machine(two("duty arm payload_kg=0.2")).joints == Machine(two()).joints == 2


# ------------------------------------------------------------------------------------------ through gears
def test_gears_multiply_the_holding_torque_by_the_teeth_and_the_efficiency():
    """The bar is 100 × 14 × 6 mm of PETG: 10.668 g, its centre 38 mm from the output shaft. The gear and the shaft are round
    about that axis. 18 : 45 teeth and 0.9 for the mesh give 59 × 2.5 × 0.9 = 132.75 N·cm at the joint."""
    r = row(build("geared90", lambda: geared_arm({"kind": "arm", "tilt_deg": 90})))
    j = joint(r)
    need = G * 0.010668 * 38 / 10
    assert j["torque_gain"] == pytest.approx(2.5 * 0.9) and j["holding_torque_ncm"] == HOLD
    assert j["available_ncm"] == pytest.approx(132.75)
    assert j["needed_ncm"] == pytest.approx(need, rel=1e-3) == pytest.approx(0.3975, abs=1e-3)
    assert j["margin"] == pytest.approx(132.75 / need, rel=1e-3)
    assert "through the gears (2.5 : 1, efficiency 0.9 assumed) that is 132.8 N·cm at the joint" in r["detail"]
    assert any("mesh efficiency 0.9" in a for a in r["assumptions"])
    assert r["status"] == "warn" and j["not_fixed"] == ["arm"]            # the bar is on a round shaft there too


# ------------------------------------------------------------------------------------------ fixed to the shaft: a pass
def test_fingers_bolted_to_keyed_gears_pass_with_a_load():
    b = build("gripper90+500", lambda: examples.gripper() | {"duty": {"kind": "arm", "payload_kg": 0.5, "tilt_deg": 90}})
    r = row(b)
    j = joint(r)
    assert j["not_fixed"] == [] and j["missing_mass"] == []
    assert r["status"] == "pass" and j["margin"] >= arm.MARGIN and not b.failing
    assert "1.5 times is asked" in r["plain"]
    assert not {c["id"] for c in b.checks} & {"grip", "jaw", "open", "travel", "drive", "stability"}      # no other job's rows


# ------------------------------------------------------------------------------------------ the rule itself
def test_judge():
    assert arm.judge(0, 0) == "pass"                                      # asked nothing
    assert arm.judge(10, 0) == "unknown"                                  # no torque on record: never a pass
    assert arm.judge(10, 9.99) == "fail"
    assert arm.judge(10, 10) == "warn" and arm.judge(10, 14.99) == "warn"
    assert arm.judge(10, 15) == "pass"
    assert arm.judge(10, 500, loose=True) == "warn" and arm.judge(10, 9, loose=True) == "fail"
    assert arm.judge(10, 500, lower_bound=True) == "unknown"              # a mass is missing: it needs at least that
    assert arm.judge(10, 9, lower_bound=True) == "fail"                   # what is known is already too much
    assert arm.judge(0, 0, lower_bound=True) == "unknown"


def _link(origin, axis, masses, carrier=None) -> arm.Link:
    x = arm.Link("m", np.array(origin, float), np.array(axis, float), 1.0, 0, set())
    x.masses = [(kg, np.array(at, float), f"p{i}") for i, (kg, at) in enumerate(masses)]
    if carrier is not None:
        x.carrier = carrier
        carrier.carried.append(x)
    return x


def test_the_stretched_out_moment_adds_parallel_joints_and_bounds_the_others():
    # 1 kg at 100 mm on the first link; the second joint is 200 mm out and holds 2 kg 50 mm from its own axis
    a = _link((0, 0, 0), (0, 0, 1), [(1.0, (100, 0, 7))])
    b = _link((200, 0, 0), (0, 0, 1), [(2.0, (200, 50, -3))], a)
    arm._moments(a)
    assert b.first == pytest.approx(100) and b.kg == 2
    assert a.first == pytest.approx(1 * 100 + 2 * 200 + 2 * 50) and a.kg == 3 and a.exact     # 2 kg turned to reach 250 mm
    assert a.beyond == ["p0", "p0"] and not a.beyond_unknown
    # the same with the second axis square to the first: the most it could be, and said to be a bound
    a = _link((0, 0, 0), (0, 0, 1), [(1.0, (100, 0, 0))])
    b = _link((200, 0, 0), (1, 0, 0), [(2.0, (230, 40, 0))], a)
    arm._moments(a)
    assert b.first == pytest.approx(2 * 40) and b.far == pytest.approx(2 * 50)
    assert a.first == pytest.approx(1 * 100 + 2 * 200 + 2 * 50) and not a.exact


# ------------------------------------------------------------------------------------------ the duty, written and asked for
def test_the_duty_has_limits():
    d = ArmDutySpec(kind="arm")
    assert d.payload_kg == 0 and d.tilt_deg == 0 and d.payload_on is None and d.part_ids() == []
    assert ArmDutySpec(kind="arm", payload_on="arm.top").part_ids() == ["arm"]
    for bad in ({"payload_kg": -1}, {"payload_kg": 101}, {"tilt_deg": 91}, {"tilt_deg": -1}, {"payload_on": "arm"}):
        with pytest.raises(ValidationError):
            ArmDutySpec(kind="arm", **bad)
    with pytest.raises(ValidationError):
        SystemSpec.model_validate(lever() | {"duty": {"kind": "arm", "payload_on": "nothing.top"}})


def test_shorthand_reads_and_writes_the_duty():
    line = "duty arm payload_kg=0.5 payload_on=arm.top tilt_deg=90"
    s = lever(line)
    assert s["duty"] == {"kind": "arm", "payload_kg": 0.5, "payload_on": "arm.top", "tilt_deg": 90}
    text = shorthand._Writer(resolve(s).spec).full()
    assert line in text.split("\n")
    assert resolve(shorthand.read(text)).spec.duty == resolve(s).spec.duty
    assert lever("duty arm")["duty"] == {"kind": "arm"}


def test_the_change_box_gives_an_arm_a_load_and_changes_it():
    bare = lever()
    assert arm.like(bare) and not arm.like(examples.motor_stand()) and not arm.like(examples.gripper())
    for said, line in (("carry 200 g", "duty arm payload_kg=0.2"), ("Hold 1 kg", "duty arm payload_kg=1"),
                       ("make it lift 0.3 kg", "duty arm payload_kg=0.3"), ("tilt it by 90 degrees", "duty arm tilt_deg=90"),
                       ("set the tilt to 30 degrees", "duty arm tilt_deg=30")):
        got = plain_edit.read(bare, said)
        assert (got.status, got.answer) == ("sure", line), said
    after = own_edit.apply(bare, "duty arm payload_kg=0.2")
    assert after["duty"] == {"kind": "arm", "payload_kg": 0.2}
    assert [(r["what"], r["before"], r["after"]) for r in own_change.rows(bare, after)] == [("job", "none", "arm"), ("load it carries", "none", "0.2 kg")]
    assert "Hold 200 g" in plain_edit.suggest(bare)

    loaded = lever("duty arm payload_kg=0.5 tilt_deg=90")
    for said, line in (("hold 300 g", "duty payload_kg=0.3"), ("carry 1 kg", "duty payload_kg=1"), ("tip it 45°", "duty tilt_deg=45")):
        got = plain_edit.read(loaded, said)
        assert (got.status, got.answer) == ("sure", line), said
    assert plain_edit.read(loaded, "hold 500 g").status == "same"
    assert "Hold 1 kg" in plain_edit.suggest(loaded)
    # a machine that is no arm is given no arm's load
    assert plain_edit.read(examples.motor_stand(), "carry 200 g").status != "sure"


# ------------------------------------------------------------------------------------------ the examples are as they were
@pytest.mark.parametrize("name", ["robot_chassis", "gear_reduction", "gripper", "motor_stand"])
def test_the_example_systems_still_build_with_nothing_failing_and_no_new_row(name):
    b = build("example:" + name, getattr(examples, name))
    assert not [c["id"] for c in b.checks if c["status"] == "fail"]
    assert not b.failing
    assert row(b) is None       # three have another job; the stand's wheel is balanced on its shaft, so nothing hangs there
