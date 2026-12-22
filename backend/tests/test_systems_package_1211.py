"""The build package's wording and order, after a review of 2026-12-11:
a buildable assembly order, an interference sentence that says what the check covered, torque wording
that agrees with the drive check, and the STL unit and part frames stated in PRINTING.md."""
import pytest

from forge.systems import examples, package, printing
from forge.systems.build import assemble
from forge.systems.view import bom


@pytest.fixture(scope="module")
def robot():
    return assemble(examples.robot_chassis())


@pytest.fixture(scope="module")
def gearbox():
    return assemble(examples.gear_reduction())


@pytest.fixture(scope="module")
def gripper():
    return assemble(examples.gripper())


def _step_of(st, pid):
    return next(s["n"] for s in st if f"({pid}) " in s["text"])


def _screw_step(st, title):
    return next(s["n"] for s in st if any(b["title"] == title for b in s["screws"]))


def test_the_gearbox_closes_the_frame_after_the_shaft_the_gear_and_the_spacers(gearbox):
    st = package.steps(gearbox)
    front = _step_of(st, "front")
    for pid in ("shaft", "gear", "pinion", "spacer_1", "spacer_2", "spacer_3", "spacer_4"):
        assert _step_of(st, pid) < front, pid
    # the front bearing is pressed into the plate before the plate goes on, and the step says so
    fb = next(s for s in st if "(bearing_front) " in s["text"])
    assert fb["n"] < front and "before Front plate goes on" in fb["text"]
    # the front screws into the spacers come with the plate
    assert all(_screw_step(st, f"Spacer {i}, screw from the front") == front for i in (1, 2, 3, 4))
    assert len(st) == len([p for p in gearbox.parts.values() if p.placed_by is not None])


def test_the_gripper_fingers_are_screwed_on_before_the_front_plate(gripper):
    st = package.steps(gripper)
    front = _step_of(st, "front")
    for w in "AB":
        for i in (1, 2):
            assert _screw_step(st, f"Finger {w}, screw {i}") < front
    assert package.build_order(gripper)[2] == ["front"]


def test_the_robot_keeps_its_placement_order(robot):
    order, into, closing = package.build_order(robot)
    assert not into and not closing
    assert [p.id for p in order] == [p.id for p in sorted((p for p in robot.parts.values() if p.placed_by is not None),
                                                          key=lambda p: p.order)]


def test_the_assembly_guide_says_what_the_interference_check_covered(robot):
    text = package._assembly_md(robot, bom(robot))
    assert "between any two parts" not in text
    k = robot.interference["threaded"]
    assert k > 0
    assert f"{robot.interference['pairs_checked']} pairs of solids it checked" in text
    # wording corrected after the branch review (finding 4): the exemption is per screw–hole pair
    assert f"the {k} pairs of a screw and the part its thread cuts into are left out of that check" in text


def test_the_robot_validation_does_not_deny_the_running_torque_it_compares(robot, gearbox):
    d = robot.duty["drive"]
    drive = next(c for c in robot.checks if c["id"] == "drive")
    quoted = f"{d['running_torque_nm'] * 100:.1f} N·cm"
    assert quoted in drive["detail"] and "maker's curve" in drive["detail"]
    v = package._validation_md(robot)
    assert "only holding torque is compared" not in v
    nc = v[v.index("## Not checked by FORGE"):]
    assert quoted in nc and "maker's curve" in nc
    # the gearbox compares only holding torque, and says so
    assert "only holding torque is compared" in package._validation_md(gearbox)


def test_the_printing_guide_states_the_unit_and_the_frames(gearbox):
    text = printing.markdown(gearbox, [])
    assert "design position" not in text
    assert "import the STL files in `print/` and `parts/` as millimetres" in text
    assert "own coordinate frame" in text and "`assembly.step` has every part where it sits" in text


# ---- after a branch review of 2026-12-11

def _order(built):
    return [p.id for p in package.build_order(built)[0]]


def test_how_many_screws_hold_the_front_plate_does_not_change_what_it_encloses(gearbox):
    # review finding 1: with one front screw instead of four the plate went on before the shaft and the gear
    spec = examples.gear_reduction()
    spec["joints"] = [j for j in spec["joints"]
                      if j.get("title") not in {f"Spacer {n}, screw from the front" for n in (2, 3, 4)}]
    one = assemble(spec)
    assert _order(one) == _order(gearbox)
    st = package.steps(one)
    front = _step_of(st, "front")
    for pid in ("shaft", "gear", "pinion", "bearing_front", "spacer_1", "spacer_2", "spacer_3", "spacer_4"):
        assert _step_of(st, pid) < front, pid


def _box(pid, length, width, height):
    return {"id": pid, "template": "custom", "name": pid.capitalize(), "material": "petg",
            "params": {"base_shape": "box", "length": length, "width": width, "height": height}}


@pytest.fixture(scope="module")
def nested():
    """A base; an inner cover 20 mm over it, shutting in a widget on the base; an outer cover 20 mm over the
    inner one, shutting in a second widget on the inner cover; a foot on the outer cover. The mates are listed
    so that placement order puts each cover on before what it shuts in."""
    parts = [_box("base", 100, 100, 5), _box("inner", 100, 100, 5), _box("outer", 60, 60, 5), _box("foot", 10, 10, 5),
             _box("widget", 20, 20, 10), _box("gadget", 20, 20, 10)]
    mates = [{"a": "base.top", "b": "inner.bottom", "kind": "against", "offset": 20},
             {"a": "inner.top", "b": "outer.bottom", "kind": "against", "offset": 20},
             {"a": "outer.top", "b": "foot.bottom", "kind": "against"},
             {"a": "inner.top", "b": "gadget.bottom", "kind": "against"},
             {"a": "base.top", "b": "widget.bottom", "kind": "against"}]
    return assemble({"kind": "system", "name": "Nested covers", "ground": "base", "parts": parts, "mates": mates,
                     "links": [], "joints": []})


def test_nested_closures_send_each_part_into_the_cover_it_is_placed_on(nested):
    # review finding 2: the foot went "into" the inner cover, the first closure found above it
    order, into, closing = package.build_order(nested)
    ids = [p.id for p in order]
    assert set(closing) == {"inner", "outer"}
    assert into["foot"] == "outer" and into["outer"] == "inner" and into["gadget"] == "inner"
    assert ids.index("widget") < ids.index("inner")          # what a cover shuts in goes on first
    assert ids.index("gadget") < ids.index("outer")
    assert ids.index("foot") < ids.index("outer") < ids.index("inner")
    st = package.steps(nested)
    foot = next(s for s in st if "(foot) " in s["text"])
    assert "before Outer goes on" in foot["text"]


def test_a_plate_held_off_its_parent_is_put_on_what_it_touches(gearbox, gripper):
    # review finding 3: "put Front plate against Back plate" while the mate holds it a spacer's length off
    for built in (gearbox, gripper):
        st = package.steps(built)
        text = next(s["text"] for s in st if "(front) " in s["text"])
        assert "against Back plate" not in text, text
        assert all(f"(spacer_{i})" in text for i in (1, 2, 3, 4)), text


def test_the_interference_sentence_names_screw_and_hole_pairs(robot):
    # review finding 4: the exemption is per screw–hole pair, not per screw
    text = package._assembly_md(robot, bom(robot))
    k = robot.interference["threaded"]
    assert f"the {k} pairs of a screw and the part its thread cuts into are left out of that check" in text
    assert "screws that thread into a tap-drill hole are left out" not in text


def test_the_running_torque_line_carries_the_curve_boundary(robot):
    # review finding 5: the robot's wheel speed is below the curve's first sample
    d = robot.duty["drive"]
    line = package._motor_line(robot)
    assert d["wheel_rpm"] < 100
    assert "the curve's first sample is at 100 rev/min; its value there is used below that speed" in line


def test_a_design_without_duty_says_no_torque_was_compared():
    stand = assemble(examples.motor_stand())
    assert stand.duty is None
    line = package._motor_line(stand)
    assert "only holding torque is compared" not in line
    assert "no duty is given" in line and "compared no torque" in line


# ------------------------------------------------------------------------------------------ the screws an enclosure's lid takes (2026-12-20)
def _enclosure(text):
    from forge.systems import shorthand
    built = assemble(shorthand.read(text))
    rows = package.rows_with_lid_screws(built, bom(built))
    return built, rows, package._assembly_md(built, rows), package._bom_csv(rows)


def test_an_enclosure_lid_takes_four_screws_listed_with_a_step_to_drive_them():
    built, rows, md, csv = _enclosure("name Box with a screwed-on lid\nbox: enclosure petg")
    screw = next(r for r in rows if r["process"] == "Purchased")
    # an M3 (tap drill 3 - 0.5 = 2.5 mm, the pilot) through the lid's 2.5 + 0.7 = 3.2 mm holes: the shortest ISO 888 length that clears
    # the 2 mm lid and goes 1.5 × 3 = 4.5 mm into the pilot is 8 mm, 6 mm of it in the boss, inside the 35 - 2 - 0.8 = 32.2 mm pilot
    assert (screw["part"], screw["qty"], screw["source"]) == ("ISO 4762 M3×8", 4, package.SCREW_SOURCE)
    assert [r["item"] for r in rows] == list(range(1, len(rows) + 1))
    assert "4 × ISO 4762 M3×8 (buy;" in md and "4,ISO 4762 M3×8,Purchased" in csv
    last = package.steps(built)[-1]["text"]
    assert last.startswith("Put the lid on Box (box)") and "Ø3.2 mm holes into the Ø2.5 mm pilot holes" in last and "6 mm deep" in last
    assert "cut their own thread" in last
    ls = package.lid_screws(built)[0]
    assert ls["engagement_mm"] == ls["length_mm"] - 2.0 <= 35 - 2 - 0.8 and ls["meets_minimum"]


def test_lid_screws_follow_the_lid_and_the_box():
    _, rows, md, _ = _enclosure("box: enclosure petg lid_thickness=4")
    assert next(r for r in rows if r["process"] == "Purchased")["part"] == "ISO 4762 M3×10"     # 4 + 4.5 mm: 10 is the next length
    _, rows, md, _ = _enclosure("box: enclosure al6061")
    assert "Tap the pilot holes M3 first: Ø2.5 mm is the M3 tap drill." in md and "self-tapping" not in md
    _, rows, md, _ = _enclosure("box: enclosure petg height=10 floor=2")                               # a 7.2 mm pilot: the 8 mm screw fits
    assert next(r for r in rows if r["process"] == "Purchased")["part"] == "ISO 4762 M3×8"
    built, rows, md, _ = _enclosure("box: enclosure petg height=8 floor=2")                         # a 5.2 mm pilot: 6 mm, 4 mm in, is all that fits
    assert next(r for r in rows if r["process"] == "Purchased")["part"] == "ISO 4762 M3×6" and not package.lid_screws(built)[0]["meets_minimum"]
    assert "this is the longest screw that fits, and it holds less" in md
    for text in ("box: enclosure petg lid=no", "box: enclosure petg bosses=no", "box: enclosure petg screw_hole_diameter=4"):
        built, rows, md, _ = _enclosure(text)
        assert not package.lid_screws(built) and all(r["process"] != "Purchased" for r in rows), text


def test_one_pair_of_solids_is_one_pair():
    _, _, md, _ = _enclosure("box: enclosure petg")
    assert "among the 1 pair of solids it checked" in md
