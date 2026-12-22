"""FORGE Systems: the on-demand strength check of one part under the system's loads
(forge/systems/strength.py). Loads are worked out here by hand, independently of the code under
test; the finite-element result is bounded by a closed-form beam estimate."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge.api import app
from forge.systems import examples, strength
from forge.systems.build import assemble
from forge.systems.spec import SystemSpec

G = 9.80665
FACTOR = 2.0


@pytest.fixture(scope="module")
def chassis():
    return assemble(SystemSpec.model_validate(examples.robot_chassis()))


@pytest.fixture(scope="module")
def derived(chassis):
    return strength.derive(chassis, "bracket_l", FACTOR)


@pytest.fixture(scope="module")
def checked(chassis):
    return strength.check(chassis, "bracket_l", FACTOR, quality="coarse")


def _mass(built, pid):
    return next(r["mass_g"] for r in built.mass["parts"] if r["id"] == pid) / 1000


def _centre(built, pid):
    c = built.parts[pid].world[0].shape.Center()
    return np.array([c.x, c.y, c.z])


# ----------------------------------------------------------------------------- pure statics
def test_two_wheels_alone_balance_both_moments_or_nothing_is_claimed():
    wheels = [np.array([0.0, 0.0, 0.0]), np.array([100.0, 0.0, 0.0])]
    stand = lambda cg, w=wheels: strength.standing_reactions(10.0, np.array(cg), w, [], UP)  # noqa: E731
    # a quarter of the way from wheel 1: it carries three quarters. Moments about wheel 1: 100 × 2.5 = 10 × 25
    rw, rs, _ = stand([25.0, 0.0, 40.0])
    assert rw == pytest.approx([7.5, 2.5]) and rs == {}
    # off the wheels' line two pushes on that line cannot balance the weight (10 N × 30 mm is left over)
    for cg, words in (([50.0, 30.0, 0.0], "no support is there"), ([25.0, -4.0, 0.0], "no support is there"),
                      ([120.0, 0.0, 0.0], "falls over")):
        with pytest.raises(strength.NotDerivable, match=words):
            stand(cg)
    with pytest.raises(strength.NotDerivable, match="derived for two"):
        stand([10.0, 0.0, 0.0], [*wheels, np.array([0.0, 50.0, 0.0])])


def test_bolt_group_is_statically_equivalent():
    s = 31.0
    pts = np.array([[s / 2, 0, -s / 2], [-s / 2, 0, -s / 2], [-s / 2, 0, s / 2], [s / 2, 0, s / 2]])
    F, M = np.array([0.0, 0.0, 12.0]), np.array([480.0, 0.0, 0.0])
    f = strength.bolt_group(pts, F, M)
    assert f.sum(axis=0) == pytest.approx(F)
    assert np.cross(pts, f).sum(axis=0) == pytest.approx(M)
    # by hand: F / 4 each; the moment about x as two pairs of screws s apart, M / (2 s) each
    assert f[:, 2] == pytest.approx([3.0] * 4)
    assert np.abs(f[:, 1]) == pytest.approx([480.0 / (2 * s)] * 4)
    assert f[0, 1] > 0 > f[2, 1]          # r × f = M: the lower pair pushes +y, the upper pair −y
    # two screws: a moment across their line is a couple M / d; one about their line can't be carried
    two = np.array([[0.0, 0, 0], [20.0, 0, 0]])
    g = strength.bolt_group(two, np.zeros(3), np.array([0.0, 0.0, 100.0]))
    assert g[:, 1] == pytest.approx([-5.0, 5.0])
    assert strength.bolt_group(two, np.zeros(3), np.array([100.0, 0.0, 0.0])) is None
    assert strength.bolt_group(two[:1], np.array([1.0, 0, 0]), np.array([0.0, 0.0, 1.0])) is None


# ----------------------------------------------------------------------------- derived loads
def test_bracket_carries_its_motor_and_wheel_and_nothing_else(chassis):
    groups = strength.carried_groups(chassis, "bracket_l")
    assert len(groups) == 1
    made_or_bought = {p for p in groups[0] if not p.startswith("screw_")}
    assert made_or_bought == {"motor_l", "wheel_l"}
    assert len(groups[0]) == 7            # and the four motor screws and the wheel's set screw, not the two that hold the bracket down
    assert strength.carried_groups(chassis, "skid_front") == []


def test_derived_loads_match_hand_statics(chassis, derived):
    g = derived["groups"][0]
    forces = {f["part"]: np.array(f["force_n"]) for f in g["forces"]}
    up = np.array([0.0, 0.0, 1.0])
    assert derived["up"] == pytest.approx(up)
    # weights: mass × g × factor, downward. The motor's mass is its datasheet's 390 g.
    assert forces["motor_l"] == pytest.approx(-0.390 * G * FACTOR * up)
    wheel = [np.array(f["force_n"]) for f in g["forces"] if f["part"] == "wheel_l"]
    weight = next(f for f in wheel if f[2] < 0)
    react = next(f for f in wheel if f[2] > 0)
    assert weight == pytest.approx(-_mass(chassis, "wheel_l") * G * FACTOR * up)
    # ground reaction: the base is symmetric, so each wheel carries half of (system + 1 kg payload)
    total_kg = chassis.mass["made_g"] / 1000 + 1.0
    assert react == pytest.approx(total_kg * G / 2 * FACTOR * up, rel=1e-6)
    # resultant on the bracket = reaction − weight of motor, wheel, the four M3×8 screws and the set screw
    screws = [p for p in g["parts"] if p.startswith("screw_")]
    carried_kg = 0.390 + _mass(chassis, "wheel_l") + sum(_mass(chassis, s) for s in screws)
    net = (total_kg / 2 - carried_kg) * G * FACTOR
    assert g["resultant_n"] == pytest.approx([0.0, 0.0, net], abs=1e-9)
    # where the reaction acts: under the wheel's centre, on the ground the wheel stands on
    at = next(np.array(f["at_mm"]) for f in g["forces"] if f["kind"] == "reaction")
    # by hand: the middle of the 15 mm tread, whose outer face is at the end of the 24 mm shaft from the motor's face at
    # y = 60 − 4: 56 + 24 − 7.5 = 72.5 (the set screw's hole puts the wheel's centre of volume 0.003 mm inside that). The axle is at the middle of the motor, (upright 56.3 + 4) / 2 = 30.15 mm above the 6 mm deck,
    # and the ground a wheel radius (45 mm) below it: 36.15 − 45 = −8.85
    assert at == pytest.approx([0.0, 72.5, -8.85], abs=1e-9)


def test_the_ground_pushes_under_the_tread_not_under_the_wheels_centre_of_volume():
    s = examples.robot_chassis()
    for p in s["parts"]:
        if p["id"].startswith("wheel"):
            p["params"]["web_position"] = "flush"       # the web at one face: the centre of volume leaves the middle
    built = assemble(SystemSpec.model_validate(s))
    assert abs(_centre(built, "wheel_l")[1] - 72.5) > 0.5
    bracket = [f["at_mm"] for f in strength.derive(built, "bracket_l", FACTOR)["groups"][0]["forces"] if f["kind"] == "reaction"]
    deck = [f["at_mm"] for f in strength.base_case(built, "deck", FACTOR)["cases"][0]["reactions"]]
    assert bracket[0] == pytest.approx([0, 72.5, -8.85], abs=1e-9) and deck[0] == pytest.approx(bracket[0], abs=1e-9)


def test_screw_loads_carry_the_resultant_and_its_moment(chassis, derived):
    g = derived["groups"][0]
    f = np.array([s["force_n"] for s in g["screws"]])
    p = np.array([s["at_mm"] for s in g["screws"]])
    assert len(f) == 4
    # the screws are the motor's: a 31 mm square (NEMA 17) in the mid-plane of the 4 mm upright
    assert sorted(np.ptp(p, axis=0)) == pytest.approx([0.0, 31.0, 31.0], abs=1e-6)
    y_mid = 120 / 2 - 4 / 2
    assert p[:, 1] == pytest.approx([y_mid] * 4, abs=1e-6)
    # by hand: the moment about the upright's mid-plane (an axis along x) of the vertical forces
    M = sum(f_["force_n"][2] * (f_["at_mm"][1] - y_mid) for f_ in g["forces"])
    # and about the axle (y): every force acts in the plane x = 0. The kernel's centre of the wheel, with a set
    # screw's hole in its hub, is 6e-7 mm off it, and 20 N on that arm is 1e-5 N·mm, so the arm is written out
    assert [f_["at_mm"][0] for f_ in g["forces"] if f_["part"] in ("motor_l", "wheel_l")] == pytest.approx([0.0] * 3, abs=1e-6)
    My = -sum(f_["force_n"][2] * f_["at_mm"][0] for f_ in g["forces"])
    assert g["moment_nmm"] == pytest.approx([M, My, 0.0], abs=1e-6)
    assert f.sum(axis=0) == pytest.approx(g["resultant_n"], abs=1e-9)
    assert np.cross(p - p.mean(axis=0), f).sum(axis=0) == pytest.approx(g["moment_nmm"], abs=1e-6)
    assert np.abs(f[:, 1]) == pytest.approx([abs(M) / (2 * 31.0)] * 4)
    assert f[:, 2] == pytest.approx([g["resultant_n"][2] / 4] * 4)


def test_supports_are_the_deck_screws_and_the_seat(chassis, derived):
    from forge import fea

    info = {f["id"]: f for f in fea._faces_info(chassis.parts["bracket_l"].world[0].shape)}
    fixed = [info[i] for i in derived["fixed_faces"]]
    holes = [f for f in fixed if f["type"] == "CYLINDER"]
    seat = [f for f in fixed if f["type"] == "PLANE"]
    assert len(holes) == 2 and all(f["radius"] == pytest.approx(1.7) for f in holes)   # ISO 273 medium, M3
    assert len(seat) == 1 and seat[0]["center"][2] == pytest.approx(6.0)               # on the 6 mm deck
    assert seat[0]["normal"] == pytest.approx([0, 0, -1])
    loaded = {i for ld in derived["loads"] for i in ld["faces"]}
    assert len(loaded) == 4 and not loaded & set(derived["fixed_faces"])


# ----------------------------------------------------------------------------- the analysis
def test_bracket_result_states_what_it_rests_on(checked):
    assert checked["status"] == "pass" and checked["basis"] == "calculated" and checked["gate"] is False
    r = checked["results"]
    assert r["safety_factor_p99"] == pytest.approx(r["strength_mpa"] / r["p99_von_mises_mpa"])
    assert r["safety_factor"] == pytest.approx(r["strength_mpa"] / r["max_von_mises_mpa"])
    assert r["safety_factor"] <= r["safety_factor_p99"]
    text = " ".join(checked["assumptions"])
    for word in ("load factor 2", "datasheet mass", "ground reaction", "linear static", "isotropic",
                 "weaker across its layers", "held rigidly", "99th-percentile"):
        assert word in text, word
    assert "finite elements" in checked["formula"]
    # the supports' reactions balance what was applied, and that is the derived load plus own weight
    g = checked["loads"][0]
    applied = np.array(g["resultant_n"]) + np.array([0, 0, -r["own_weight_n"]])
    assert r["applied_n"] == pytest.approx(applied, abs=1e-6)
    assert np.array(r["reaction_n"]) == pytest.approx(-applied, abs=1e-5)
    assert r["equilibrium_error"] < 1e-6


def test_fea_stress_is_bounded_by_the_beam_estimate(chassis, checked):
    """The upright is a cantilever plate b × t bent by the moment M of the vertical forces about
    its mid-plane: σ = 6 M / (b t²), plus the small direct stress F / (b t).

    Tolerance: the 99th-percentile von Mises stress must lie within 0.6 to 1.5 times that. It is
    not tighter because the estimate is the surface stress of the solid strip below the motor,
    while the percentile is taken over the whole part (most of the base is nearly unstressed, the
    holes and the 22 mm opening raise it locally). The highest point must be at least the beam
    figure (it sits at a stress raiser) and within 5 times it (the raisers here are round holes
    and a filleted bend, theoretical factors about 3)."""
    v = chassis.resolved.values["bracket_l"]
    b, t = v["width"], v["thickness"]
    g = checked["loads"][0]
    y_mid = 120 / 2 - t / 2
    M = abs(sum(f["force_n"][2] * (f["at_mm"][1] - y_mid) for f in g["forces"]))
    sigma = 6 * M / (b * t ** 2) + abs(g["resultant_n"][2]) / (b * t)
    assert 3.0 < sigma < 5.0     # a few MPa: the hand numbers are of the size expected (M ≈ 480 N·mm)
    r = checked["results"]
    assert 0.6 * sigma <= r["p99_von_mises_mpa"] <= 1.5 * sigma
    assert sigma <= r["max_von_mises_mpa"] <= 5 * sigma


def test_stress_scales_with_the_load_factor_and_the_target_decides_the_status(chassis, checked):
    twice = strength.check(chassis, "bracket_l", 2 * FACTOR, target_sf=1000.0, quality="coarse")
    assert twice["results"]["p99_von_mises_mpa"] == pytest.approx(2 * checked["results"]["p99_von_mises_mpa"], rel=1e-3)
    assert twice["status"] == "warn"      # above 1 but below what was asked: never a pass


# ----------------------------------------------------------------------------- no derivable load
@pytest.mark.parametrize("part, reason", [
    ("skid_front", "No part hangs on"),
    ("wheel_l", "acts directly on"),
    ("motor_l", "purchased"),
    ("nothing_here", "no part"),
])
def test_a_part_without_a_derivable_load_is_unknown(chassis, part, reason):
    c = strength.check(chassis, part, quality="coarse")
    assert c["status"] == "unknown" and c["basis"] == "not checked" and reason in c["detail"]
    assert "results" not in c


def test_a_carried_part_without_a_mass_is_unknown():
    bare = assemble(SystemSpec.model_validate(examples.robot_chassis("nema17")))    # no mass on record
    c = strength.check(bare, "bracket_l", quality="coarse")
    assert c["status"] == "unknown" and "motor_l" in c["detail"] and "mass is not on record" in c["detail"]
    c = strength.check(bare, "deck", quality="coarse")
    assert c["status"] == "unknown" and "the mass of motor_l" in c["detail"] and "results" not in c


@pytest.fixture(scope="module")
def box():
    return assemble(SystemSpec.model_validate(examples.gear_reduction()))


@pytest.fixture(scope="module")
def front(box):
    return strength.check(box, "front", FACTOR, quality="coarse")


def test_gearbox_parts_without_a_derivable_load_are_reported_as_not_derivable(box):
    c = strength.check(box, "shaft", quality="coarse")
    assert c["status"] == "unknown" and "which way is down" in c["detail"]
    for part in ("back", "spacer_1", "shaft", "gear"):
        c = strength.check(box, part, quality="coarse", up="back.top")
        assert c["status"] == "unknown" and c["basis"] == "not checked", part
    # the grounded plate: the reason is the missing mounting, and the loads it would take are named
    c = strength.check(box, "back", quality="coarse")
    assert "how the system is mounted is not in the model" in c["detail"] and "Back bearing: 23.3 N" in c["detail"]
    assert "698 N·mm" in c["detail"] and "results" not in c
    # a spacer: it shares the front plate's push with the other three, and the split is not derived
    c = strength.check(box, "spacer_3", quality="coarse")
    assert "one of 4 parts" in c["detail"] and "statically indeterminate" in c["detail"] and "23.3 N" in c["detail"]


# ----------------------------------------------------------------------------- the tooth force
def test_tooth_force_and_beam_shares_by_hand():
    # 590 N·mm on a pinion of 13.5 mm pitch radius, 20°: F_t = 590 / 13.5, F_r = F_t tan 20°
    f_t, f_r = strength.tooth_force(590.0, 13.5, 20.0)
    assert f_t == pytest.approx(43.7037, abs=1e-4) and f_r == pytest.approx(15.9068, abs=1e-4)
    # a beam on supports at 0 and 100 with the force at 25: three quarters on the near support
    assert strength.beam_shares(25.0, 0.0, 100.0) == pytest.approx((0.75, 0.25))
    assert strength.beam_shares(15.0, 2.5, 27.5) == pytest.approx((0.5, 0.5))
    # an overhung gear, 20 beyond the second support: R_b = 120 / 100, R_a = −20 / 100
    ra, rb = strength.beam_shares(120.0, 0.0, 100.0)
    assert (ra, rb) == pytest.approx((-0.2, 1.2))
    # both: forces sum to the load, and moments about the first support balance
    assert ra + rb == pytest.approx(1.0) and rb * 100.0 == pytest.approx(120.0)


def test_gearbox_bearing_reactions_match_hand_statics(box):
    ms = strength.mesh_statics(box)
    # the motor: 59 N·cm; the pinion: module 1.5 × 18 teeth / 2 = 13.5 mm
    assert ms["torque_nmm"] == pytest.approx(590.0) and ms["pitch_radius_mm"] == pytest.approx(13.5)
    f_t = 590.0 / 13.5
    f_r = f_t * np.tan(np.radians(20.0))
    assert ms["f_t"] == pytest.approx(f_t) and ms["f_r"] == pytest.approx(f_r)
    assert ms["force"] == pytest.approx(46.5085, abs=1e-4)                      # √(43.7037² + 15.9068²)
    # axes along z, the gear at +x of the pinion: the gear is pushed away (+x) and sideways (±y)
    assert ms["on_gear"][1] == pytest.approx([f_r, f_t, 0.0]) and ms["on_gear"][-1] == pytest.approx([f_r, -f_t, 0.0])
    # plates 5 mm thick, spacers 24 − 5 + 1 = 20 mm: each bearing 1 mm inward of its plate's
    # outer face (the lip), so centred at z = 3.5 and 26.5; the 8 mm gear face
    # centred between the plates at z = 5 + 10 = 15; the pitch point 13.5 mm from the motor's axis
    v = box.resolved.values
    assert v["back"]["height"] == 5 and v["spacer_1"]["height"] == 20
    motor_x = -(1.5 * (18 + 45) / 2) / 2 - 8
    assert ms["point_mm"] == pytest.approx([motor_x + 13.5, 0.0, 15.0])
    back, frnt = ms["bearings"]
    assert (back["id"], back["plate"], frnt["id"], frnt["plate"]) == ("bearing_back", "back", "bearing_front", "front")
    assert back["at_mm"][2] == pytest.approx(3.5) and frnt["at_mm"][2] == pytest.approx(26.5)
    assert frnt["share"] == pytest.approx((15.0 - 3.5) / 23.0) and back["share"] == pytest.approx((26.5 - 15.0) / 23.0)
    # the motor's shaft: the same force the other way, 15 mm out from the motor's face (z = 0)
    assert ms["motor"]["overhang_mm"] == pytest.approx(15.0) and ms["motor"]["held_by"] == ["back"]
    assert ms["motor"]["moment_nmm"] == pytest.approx(46.5085 * 15.0, abs=1e-2)


def test_front_plate_carries_its_bearing_share_at_the_seat_held_at_the_spacer_screws(box):
    mc = strength.mesh_case(box, "front", FACTOR)
    (seat,) = mc["seats"]
    f_t = 590.0 / 13.5
    f_r = f_t * np.tan(np.radians(20.0))
    # half the tooth force, times the load factor of 2
    assert seat["bearing"] == "bearing_front" and seat["force_n"][1] == pytest.approx([f_r, f_t, 0.0])
    assert seat["force_n"][-1] == pytest.approx([f_r, -f_t, 0.0])
    info = {f["id"]: f for f in strength.fea._faces_info(box.parts["front"].world[0].shape)}
    # the seat is the Ø16 bore on the shaft's axis; the held faces are the four Ø3.4 screw holes
    assert all(info[i]["radius"] == pytest.approx(8.0) and info[i]["hole"] for i in seat["faces"])
    shaft_x = (1.5 * (18 + 45) / 2) / 2 - 8
    assert strength._centroid([info[i] for i in seat["faces"]])[:2] == pytest.approx([shaft_x, 0.0], abs=1e-6)
    held = [info[i] for i in mc["fixed_faces"]]
    assert all(f["radius"] == pytest.approx(1.7) and f["hole"] for f in held)
    assert sorted({(round(float(f["origin"][0])), round(float(f["origin"][1]))) for f in held}) == [
        (-53, -35), (-53, 35), (53, -35), (53, 35)]
    # weights left out are shown to be small: plate, shaft, gear and a solid steel ring for the bearing
    assert 0 < mc["left_out_n"] < 0.05 * 0.5 * 46.5085
    # parts the tooth force does not reach keep the usual derivation
    assert strength.mesh_case(box, "pinion") is None


def test_front_plate_result_balances_and_is_of_the_size_of_the_bearing_pressure(front):
    assert front["status"] == "pass" and front["basis"] == "calculated"
    r = front["results"]
    assert r["equilibrium_error"] < 1e-6 and r["own_weight_n"] == 0.0
    assert np.linalg.norm(r["applied_n"]) == pytest.approx(46.5085, rel=1e-6)   # 2 × half of 46.5 N
    assert np.array(r["reaction_n"]) == pytest.approx(-np.array(r["applied_n"]), abs=1e-6)
    # hand estimate: the push over the seat's projected area, F / (D t) = 46.5 / (16 × 4) = 0.73 MPa
    # (the seat is 4 mm deep in the 5 mm plate).
    # The force is spread over the whole wall and the plate around it is wide, so the highest stress
    # is of that size: within a third to three times it. The 99th percentile is below the highest.
    est = 46.5085 / (16.0 * 4.0)
    assert est == pytest.approx(0.727, abs=1e-3)
    assert est / 3 < r["max_von_mises_mpa"] < 3 * est
    assert r["p99_von_mises_mpa"] < r["max_von_mises_mpa"]
    assert r["safety_factor_p99"] == pytest.approx(50.0 / r["p99_von_mises_mpa"])
    # both directions of the torque were analysed; the plate is symmetric about the line through the
    # two axes, so they agree to within the mesh, and the worse one is the one reported
    one, other = r["cases"]
    assert one["p99_von_mises_mpa"] == pytest.approx(other["p99_von_mises_mpa"], rel=0.1)
    assert r["p99_von_mises_mpa"] == max(one["p99_von_mises_mpa"], other["p99_von_mises_mpa"])
    text = " ".join(front["assumptions"])
    for words in ("holding torque", "two simple supports", "pure torque", "closed frame", "weights are left out",
                  "spread evenly over the wall"):
        assert words in text, words


def test_tooth_force_case_is_linear_in_the_load_factor(box, front):
    twice = strength.check(box, "front", 2 * FACTOR, target_sf=1e6, quality="coarse")
    assert twice["status"] == "warn"       # above 1 but under an impossible target: the status follows the factor
    assert twice["results"]["p99_von_mises_mpa"] == pytest.approx(2 * front["results"]["p99_von_mises_mpa"], rel=1e-6)


def test_tooth_force_is_not_derived_without_a_holding_torque_on_record():
    s = examples.gear_reduction("nema17")      # the generic motor has no holding torque on record
    c = strength.check(assemble(SystemSpec.model_validate(s)), "front", quality="coarse")
    assert c["status"] == "unknown" and "holding torque" in c["detail"]


# ----------------------------------------------------------------------------- the deck: the grounded part of a wheeled base
# The statics, by hand. The deck (170 × 120 × 6, x fore and aft, y from wheel to wheel) is a free body:
#   down: its own weight at (0, 0); the payload at (0, 0);
#   at each bracket (y = ±): the wheel's ground reaction W/2 up at y = 72.5, less the weights of wheel (72.5), motor
#     (32.4), bracket (45.7) and their screws. Through the bracket's two screws, at y = 21.5 and 44.5 (23 mm apart), that is
#     F/2 ± M/23 with M about their middle, y = 33;
#   at each skid (x = ±71): the skid's weight, and no reaction while the centre of gravity is over the wheels' line.
# Forces and moments then sum to zero without any support.
UP = np.array([0.0, 0.0, 1.0])


@pytest.fixture(scope="module")
def deck_case(chassis):
    return strength.base_case(chassis, "deck", FACTOR)


@pytest.fixture(scope="module")
def deck(chassis):
    return strength.check(chassis, "deck", FACTOR, quality="coarse")


def test_standing_reactions_by_hand():
    wheels = [np.array([0.0, -70.0, 0.0]), np.array([0.0, 70.0, 0.0])]
    front, rear = ({"id": i, "at": np.array([x, 0.0, 0.0]), "gap": 0.5} for i, x in (("front", 70.0), ("rear", -70.0)))
    at = lambda x, y: np.array([x, y, 40.0])  # noqa: E731
    stand = lambda cg, s, w=wheels: strength.standing_reactions(20.0, cg, w, s, UP)  # noqa: E731
    # over the wheels' line: half each, nothing on the skids; 35 mm toward wheel 2: a quarter and three quarters
    rw, rs, _ = stand(at(0, 0), [front, rear])
    assert rw == pytest.approx([10.0, 10.0]) and rs == {"front": 0.0, "rear": 0.0}
    assert stand(at(0, 35), [front, rear])[0] == pytest.approx([5.0, 15.0])
    # 7 mm forward: the front skid takes 20 × 7 / 70 = 2 N, the wheels 9 N each; backward, the rear one
    rw, rs, how = stand(at(7, 0), [front, rear])
    assert rw == pytest.approx([9.0, 9.0]) and rs == pytest.approx({"front": 2.0, "rear": 0.0}) and "front" in how
    assert stand(at(-7, 0), [front, rear])[1] == pytest.approx({"front": 0.0, "rear": 2.0})
    # a skid at y = 35 and the centre of gravity at (7, 14): all three moments balance
    side = {"id": "side", "at": np.array([70.0, 35.0, 0.0]), "gap": 0.0}
    rw, rs, _ = stand(at(7, 14), [side])
    assert sum(rw) + rs["side"] == pytest.approx(20.0)
    assert 70 * (rw[1] - rw[0]) + 35 * rs["side"] == pytest.approx(20.0 * 14) and 70 * rs["side"] == pytest.approx(20.0 * 7)
    # not determinate, or not standing: said, not guessed
    flat = [{**front, "gap": 0.0}, {**rear, "gap": 0.0}]
    for args, words in [((at(0, 0), flat), "statically indeterminate"), ((at(7, 0), flat), "statically indeterminate"),
                        ((at(7, 0), [front, side]), "statically indeterminate"), ((at(7, 0), [rear]), "no support is there"),
                        ((at(75, 0), [front]), "falls over"), ((at(0, 90), [front]), "falls over"),
                        ((at(0, 0), [], wheels[:1]), "derived for two")]:
        with pytest.raises(strength.NotDerivable, match=words):
            stand(*args)


def test_deck_is_in_equilibrium_under_hand_statics(chassis, deck_case):
    own, total = _mass(chassis, "deck"), chassis.mass["made_g"] / 1000
    cases = deck_case["cases"]
    assert [(c["own"], c["pay"]) for c in cases] == [(2, 2), (2, 2), (1, 2)]
    for c in cases:
        # the ground pushes with mass × g × factor, half under each wheel, and not under the skids
        w = (total * c["own"] + 1.0 * c["pay"]) * G
        assert [f["part"] for f in c["reactions"]] == ["wheel_l", "wheel_r"]
        for f in c["reactions"]:
            assert f["force_n"] == pytest.approx([0, 0, w / 2], abs=1e-9)
        # the deck's own free body: forces to 1e-9 N, moments to 1e-6 N·mm
        acting = [(np.array(ld["at_mm"]), np.array(ld["force_n"])) for ld in [*c["loads"], c["own_weight"]]]
        assert sum(f for _, f in acting) == pytest.approx(np.zeros(3), abs=1e-9)
        assert sum(np.cross(p, f) for p, f in acting) == pytest.approx(np.zeros(3), abs=1e-6)
        assert c["own_weight"]["force_n"] == pytest.approx([0, 0, -own * c["own"] * G])
        # the left bracket's screws: F / 2 ± M / 23, M about the middle between them (y = 33)
        g = next(g for g in c["groups"] if "bracket_l" in g["parts"])
        parts = [(w / 2, 72.5)] + [(-_mass(chassis, p) * c["own"] * G, _centre(chassis, p)[1]) for p in g["parts"] if p != "motor_l"]
        at = np.average([s.shape.Center().y for s in chassis.parts["motor_l"].world],
                        weights=[s.shape.Volume() for s in chassis.parts["motor_l"].world])
        parts.append((-0.390 * c["own"] * G, at))
        F, M = sum(f for f, _ in parts), sum(f * (y - 33.0) for f, y in parts)
        got = {round(s["at_mm"][1], 3): s["force_n"] for s in g["screws"]}
        assert got[44.5] == pytest.approx([0, 0, F / 2 + M / 23], abs=1e-6)
        assert got[21.5] == pytest.approx([0, 0, F / 2 - M / 23], abs=1e-6)
    # where the payload presses: one disc at the centre; two, clear of the skid screws' Ø3.4 holes at x = ±71
    discs = [[ld["at_mm"] for ld in c["loads"][-n:]] for c, n in zip(cases, (1, 2, 1))]
    assert discs[0] == discs[2] == [pytest.approx([0, 0, 6], abs=1e-9)]
    assert sorted(p[0] for p in discs[1]) == pytest.approx([-59, 59]) and 59 + 10 < 71 - 1.7 < 60 + 10


def test_deck_of_a_base_that_rocks_onto_a_skid_includes_its_reaction():
    s = examples.robot_chassis()
    for m in s["mates"]:
        if m["b"].startswith("bracket"):
            m["dx"] = 10          # wheels 10 mm forward of the middle: the weight falls behind them
    built = assemble(SystemSpec.model_validate(s))
    (full, _, light) = strength.base_case(built, "deck", FACTOR)["cases"]
    for c in (full, light):
        # about the wheels' line (x = 10): deck and payload 10 mm behind it, each skid with its screw at ±71; motors,
        # brackets and wheels on it. The rear skid is 81 mm behind it
        skid = (_mass(built, "skid_rear") + _mass(built, "screw_1")) * c["own"]
        # (the deck's own centre is 0.0097 mm further back: its four Ø2.5 × 6 screw holes moved 10 mm forward)
        back = 10 + 4 * np.pi * 1.25 ** 2 * 6 * 10 / built.parts["deck"].world[0].shape.Volume()
        behind = _mass(built, "deck") * c["own"] * back + 1.0 * c["pay"] * 10 + skid * 81 - skid * 61
        got = {f["part"]: f["force_n"][2] for f in c["reactions"]}
        assert set(got) == {"wheel_l", "wheel_r", "skid_rear"}
        assert got["skid_rear"] == pytest.approx(behind * G / 81, rel=1e-6)
        assert sum(got.values()) == pytest.approx((built.mass["made_g"] / 1000 * c["own"] + c["pay"]) * G)
        acting = [(np.array(ld["at_mm"]), np.array(ld["force_n"])) for ld in [*c["loads"], c["own_weight"]]]
        assert sum(f for _, f in acting) == pytest.approx(np.zeros(3), abs=1e-9)
        assert sum(np.cross(p, f) for p, f in acting) == pytest.approx(np.zeros(3), abs=1e-6)


def test_deck_is_unknown_when_its_load_case_is_not_determinate(chassis):
    s = examples.robot_chassis()
    for ln in s["links"]:
        if ln["set"] == "skid_front.height":
            ln["to"] = ln["to"].replace(" - 0.5", "")        # skids down to the ground: four contacts
    c = strength.check(assemble(SystemSpec.model_validate(s)), "deck", quality="coarse")
    assert c["status"] == "unknown" and "statically indeterminate" in c["detail"] and "results" not in c
    s = examples.robot_chassis()
    s["duty"].pop("payload_on")
    c = strength.check(assemble(SystemSpec.model_validate(s)), "deck", quality="coarse")
    assert c["status"] == "unknown" and "does not say where on Deck the payload rests" in c["detail"]
    # a payload centred over a screw hole or the edge has no disc to press on
    shape = chassis.parts["deck"].world[0].shape
    assert strength._imprint(shape, np.array([71.0, 0, 6]), UP, 20.0) is None
    assert strength._imprint(shape, np.array([80.0, 0, 6]), UP, 20.0) is None
    # a grounded part that is not a wheeled base's: nothing in the model holds it
    c = strength.check(assemble(SystemSpec.model_validate(examples.motor_stand())), "base", quality="coarse")
    assert c["status"] == "unknown" and "nothing in the model holds it" in c["detail"]


def test_deck_result_states_its_load_case_and_balances(chassis, deck):
    assert deck["status"] == "pass" and deck["basis"] == "calculated" and deck["gate"] is False
    r = deck["results"]
    assert r["p99_von_mises_mpa"] == max(c["p99_von_mises_mpa"] for c in r["cases"])
    assert r["max_von_mises_mpa"] == max(c["max_von_mises_mpa"] for c in r["cases"])
    assert r["max_displacement_mm"] == max(c["max_displacement_mm"] for c in r["cases"])
    assert r["safety_factor"] == pytest.approx(r["strength_mpa"] / r["max_von_mises_mpa"])
    # nothing holds it: the held triangle carries under 0.1 % of the weight, as force and as moment
    assert r["equilibrium_error"] < 1e-3
    total = (chassis.mass["made_g"] / 1000 + 1.0) * G * FACTOR
    assert all(c["net_force_n"] < 1e-3 * total and c["net_moment_nmm"] < 1e-3 * total * 170 for c in r["cases"])
    assert f"{total:.2f} N (Left wheel {total / 2:.2f} N; Right wheel {total / 2:.2f} N)" in deck["detail"]
    text = " ".join(deck["assumptions"])
    for words in ("load factor 2", "payload (1 kg): 19.61 N", "ground reaction under Left wheel", "datasheet mass", "body force",
                  "standing still on level ground", "not its footprint", "skid_front clears the ground by 0.50 mm",
                  "screw threads", "weaker across its layers", "isotropic"):
        assert words in text, words


def test_deck_stress_is_bounded_by_the_beam_estimate(chassis, deck_case, deck):
    """The payload at the centre. Cut the deck at y = 0: the half on one side has the bracket's two screw
    forces, half the deck's weight at y = 30 (less what the holes and corners take), and half the payload
    and skids at y = 0, so the section carries M = Σ f y.

    Below: spread evenly over the full 170 mm that is σ = 6 M / (b t²); some point of the section has
    at least the average, and the von Mises stress is never under √3/2 of a normal stress on a free
    surface, so the highest point can't be lower than 0.866 σ (equilibrium, not a guess; 5 % is left
    for the mesh). Above: if only a strip as wide as the bracket worked, σ' = 6 M / (b' t²), and a
    round hole in a bent plate raises it by at most 3, so the highest point should be under 3 σ'."""
    v = chassis.resolved.values
    g = next(g for g in deck_case["cases"][0]["groups"] if "bracket_l" in g["parts"])
    M = sum(s["force_n"][2] * s["at_mm"][1] for s in g["screws"]) - _mass(chassis, "deck") * FACTOR * G / 2 * 30
    assert M == pytest.approx(1100, rel=0.02)          # N·mm
    wide, strip = (6 * M / (b * 6.0 ** 2) for b in (170.0, v["bracket_l"]["width"]))
    assert wide == pytest.approx(1.08, abs=0.03) and strip == pytest.approx(3.96, abs=0.1)
    c = deck["results"]["cases"][0]
    assert 0.95 * 0.866 * wide <= c["max_von_mises_mpa"] <= 3 * strip
    assert 0.25 * wide <= c["p99_von_mises_mpa"] <= strip
    # bending: a strip under a constant M over the 120 mm width sags M L² / (8 E I). With the full width working
    # that is the stiffest it could be, but the moment only acts between the screws (89 mm): within a factor of 3
    sag = M * 120 ** 2 / (8 * strength.get_material("petg")["e_mpa"] * 170 * 6.0 ** 3 / 12)
    assert sag / 3 < c["max_displacement_mm"] < 3 * sag


def test_deck_result_does_not_depend_on_where_the_mesh_is_pinned(chassis, deck_case, deck):
    one = {**deck_case, "cases": deck_case["cases"][:1]}
    other = strength._check_base(chassis, chassis.parts["deck"], "", one, 100.0, "coarse", False, hold=60)
    a, b = deck["results"]["cases"][0], other["results"]["cases"][0]
    for k in ("p99_von_mises_mpa", "max_von_mises_mpa", "max_displacement_mm"):
        assert b[k] == pytest.approx(a[k], rel=2e-3), k
    # asked for 100: the highest point does not reach it, so it is no pass
    assert other["status"] == "warn"


# ----------------------------------------------------------------------------- in the build package
def _validation(data: bytes) -> str:
    import io
    import zipfile

    return zipfile.ZipFile(io.BytesIO(data)).read("VALIDATION.md").decode()


def test_package_without_the_option_says_strength_was_not_run(chassis):
    from forge.systems import package

    data, report, _ = package.build_package(chassis)
    md = _validation(data)
    assert report["strength"] is None and report["ok"]
    assert "## Strength under load" in md and "Strength was not run for this package" in md
    assert "Strength of the parts under load: not run for this package" in md.split("## Not checked by FORGE")[1]
    assert "### Strength of" not in md and "safety factor" not in md.split("## Strength under load")[1].lower()


def test_package_with_the_option_holds_each_result_and_lists_the_rest_as_not_checked(chassis, checked):
    from forge.systems import package

    data, report, _ = package.build_package(chassis, {"parts": "all", "quality": "coarse", "load_factor": FACTOR})
    md = _validation(data)
    made = ["deck", "skid_front", "skid_rear", "bracket_l", "wheel_l", "bracket_r", "wheel_r"]
    assert report["ok"] and report["strength"]["parts"] == {
        p: ("pass" if p.startswith(("bracket", "deck")) else "unknown") for p in made}
    assert report["strength"]["quality"] == "coarse" and report["strength"]["seconds"] > 0
    assert "Strength was not run" not in md and "3 analysed, 4 not checked" in md
    section = md.split("## Strength under load")[1].split("## Not checked by FORGE")[0]
    # the numbers are the check's own, not recomputed
    r = checked["results"]
    left = section.split("### Strength of Left motor bracket: PASS")[1].split("### ")[0]
    assert f"- Stress, 99th percentile von Mises (the status rests on this): {r['p99_von_mises_mpa']:.2f} MPa" in left
    assert f"highest point: {r['max_von_mises_mpa']:.2f} MPa" in left
    assert f"- Safety factor the status rests on: {r['safety_factor_p99']:.1f}, the 99th percentile; 2 asked" in left
    assert f"- Safety factor, 99th percentile: {r['safety_factor_p99']:.1f}; at the single highest point: {r['safety_factor']:.1f}" in left
    assert checked["detail"] in left and "Method: `finite elements" in left
    assert all(f"- {a}" in left for a in checked["assumptions"])
    rest = section.split("### Not checked")[1]
    assert "none of them is a pass" in rest
    assert "### Strength of Deck: PASS" in section and "- Deck (deck):" not in rest
    for words in ("- Left wheel (wheel_l): A load acts directly", "- Front skid (skid_front):"):
        assert words in rest, words
    assert "PASS" not in rest
    tail = md.split("## Not checked by FORGE")[1]
    assert "Strength of 4 of the 7 parts" in tail and "not run for this package" not in tail


def test_package_names_the_parts_not_asked_for_and_the_ones_out_of_time(chassis):
    from forge.systems import package

    st = package.strength_checks(chassis, {"parts": ["bracket_r", "nothing"], "quality": "coarse"})
    assert [c["status"] for c in st["checks"]] == ["pass", "unknown"] and "no part 'nothing'" in st["checks"][1]["detail"]
    assert st["not_asked"] == ["Deck", "Front skid", "Rear skid", "Left motor bracket", "Left wheel", "Right wheel"]
    section, tail = package._strength_md(st)
    assert any("not asked for: Deck, Front skid" in t for t in tail)
    # no time left: nothing is analysed, and nothing is called checked
    st = package.strength_checks(chassis, {"parts": "all", "quality": "coarse"}, budget_s=-1.0)
    assert all(c["status"] == "unknown" and "ran out" in c["detail"] for c in st["checks"]) and len(st["checks"]) == 7
    assert package.strength_checks(chassis, None) is None


def test_gearbox_package_holds_the_front_plate_and_says_why_not_the_back(box):
    from forge.systems import package

    data, report, _ = package.build_package(box, {"parts": ["front", "back"], "quality": "coarse"})
    md = _validation(data)
    assert report["strength"]["parts"] == {"front": "pass", "back": "unknown"}
    assert "### Strength of Front plate: PASS" in md and "F_t = T / r" in md
    assert "- Back plate (back): Back plate is the part the model takes as fixed" in md


# ----------------------------------------------------------------------------- the route
def test_route_checks_a_part_and_reports_unknown_for_another():
    client = TestClient(app)
    spec = examples.robot_chassis()
    r = client.post("/api/systems/strength", json={"spec": spec, "part": "bracket_r", "quality": "coarse", "field": True})
    assert r.status_code == 200, r.text
    c = r.json()["check"]
    assert r.json()["part"] == "bracket_r" and c["id"] == "strength:bracket_r"
    assert c["status"] == "pass" and c["basis"] == "calculated" and c["results"]["safety_factor_p99"] > 2
    assert c["field"]["surface"]["count"] > 100
    r = client.post("/api/systems/strength", json={"spec": spec, "part": "wheel_l"})
    assert r.status_code == 200 and r.json()["check"]["status"] == "unknown"
    # the deck, the grounded part: a result with its load case, and JSON all the way down
    r = client.post("/api/systems/strength", json={"spec": spec, "part": "deck", "quality": "coarse", "field": True})
    assert r.status_code == 200, r.text
    c = r.json()["check"]
    assert c["status"] == "pass" and c["basis"] == "calculated" and len(c["results"]["cases"]) == 3
    assert c["field"]["surface"]["count"] > 100 and c["loads"] and c["assumptions"]
    assert client.post("/api/systems/strength", json={"spec": spec, "part": "deck", "quality": "best"}).status_code == 422
    assert client.post("/api/systems/strength", json={"spec": spec, "part": "deck", "load_factor": 0}).status_code == 422


def test_route_puts_strength_into_the_package_only_when_asked():
    import json

    client = TestClient(app)
    spec = examples.robot_chassis()
    r = client.post("/api/systems/export/package/zip", json={"spec": spec})
    assert r.status_code == 200 and json.loads(r.headers["x-forge-verification"])["strength"] is None
    assert "Strength was not run for this package" in _validation(r.content)
    r = client.post("/api/systems/export/package/zip",
                    json={"spec": spec, "strength": {"parts": ["bracket_r", "wheel_r"], "quality": "coarse"}})
    assert r.status_code == 200, r.text
    assert json.loads(r.headers["x-forge-verification"])["strength"]["parts"] == {"bracket_r": "pass", "wheel_r": "unknown"}
    md = _validation(r.content)
    assert "### Strength of Right motor bracket: PASS" in md and "- Right wheel (wheel_r):" in md
    # the option belongs to the package; a bad quality is refused
    assert client.post("/api/systems/export/assembly/step", json={"spec": spec, "strength": True}).status_code == 422
    assert client.post("/api/systems/export/package/zip",
                       json={"spec": spec, "strength": {"quality": "best"}}).status_code == 422
