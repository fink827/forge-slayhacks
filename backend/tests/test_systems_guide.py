"""The step-by-step guide (forge/systems/guide.py, way.py): distances against closed forms, the three example machines
against exact booleans, a screw that is blocked on purpose, an order that has to be changed, and one that does not exist."""
import copy
import json

import cadquery as cq
import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge import api, worker
from forge import assembly as asm
from forge.systems import build_cache, examples, guide, package, way
from forge.systems.build import assemble
from forge.systems.spec import SystemSpec

Z = np.array([0.0, 0.0, 1.0])
client = TestClient(api.app)


@pytest.fixture(scope="module")
def robot():
    return assemble(examples.robot_chassis())


@pytest.fixture(scope="module")
def gearbox():
    return assemble(examples.gear_reduction())


@pytest.fixture(scope="module")
def gripper():
    return assemble(examples.gripper())


@pytest.fixture(scope="module")
def plans(robot, gearbox, gripper):
    return {"robot": guide.plan(robot), "gearbox": guide.plan(gearbox), "gripper": guide.plan(gripper)}


def body(shape, name="x"):
    return way.Body(name, shape.val() if isinstance(shape, cq.Workplane) else shape)


# ---- the measurements
@pytest.mark.parametrize("apart", [0.5, 7.0, 31.25])
def test_the_distance_between_two_blocks_is_the_one_they_were_put_at(apart):
    a, b = body(cq.Workplane().box(10, 10, 4)), body(cq.Workplane().box(6, 6, 2).translate((0, 0, 3 + apart)))
    assert way.gap(a, b, Z) == pytest.approx(apart, abs=1e-6)
    assert way.gap(a, b, -Z) == way.INF                  # the other way there is nothing


def test_blocks_that_touch_have_no_way_and_blocks_side_by_side_have_one():
    a = body(cq.Workplane().box(10, 10, 4))
    assert way.gap(a, body(cq.Workplane().box(6, 6, 2).translate((0, 0, 3))), Z) == pytest.approx(0, abs=1e-6)
    assert way.gap(a, body(cq.Workplane().box(10, 10, 4).translate((10, 0, 0))), Z) == way.INF     # faces that slide on each other


def test_a_pin_leaves_its_hole_along_the_axis_and_not_across():
    plate = body(cq.Workplane().box(30, 30, 10).faces(">Z").workplane().hole(6.2))
    pin = body(cq.Workplane().circle(3).extrude(20).translate((0, 0, -5)))
    assert way.gap(pin, plate, Z) == way.INF
    assert way.gap(pin, plate, np.array([1.0, 0, 0])) < 0.3


def test_the_key_is_as_wide_as_its_socket_and_stops_at_the_first_solid():
    roof = body(cq.Workplane().box(40, 40, 3).translate((0, 0, 41.5)), "roof")
    assert way.rod(1.5, 0, 100, np.eye(4), [roof]) == (pytest.approx(40, abs=0.02), ["roof"])
    holed = body(cq.Workplane().box(40, 40, 3).faces(">Z").workplane().hole(3.1).translate((0, 0, 41.5)), "roof")
    assert way.rod(1.5, 0, 100, np.eye(4), [holed])[1] == []
    assert way.rod(1.6, 0, 100, np.eye(4), [holed])[1] == ["roof"]


# ---- the three machines
def test_every_part_and_every_screw_is_put_on_once_and_after_what_it_goes_on(plans, robot, gearbox, gripper):
    for name, built in (("robot", robot), ("gearbox", gearbox), ("gripper", gripper)):
        g = plans[name]
        assert g["found"], g["why"]
        parts = [i for s in g["steps"] for i in s["parts"]]
        screws = [i for s in g["steps"] for r in s["screws"] for i in r["ids"]]
        assert sorted([*parts, *screws, g["ground"]]) == sorted(built.parts)
        there = {g["ground"]}
        for s in g["steps"]:
            for i in s["here"]:
                assert i in there or i in {p for t in g["steps"] if t["n"] > s["n"] for p in t["parts"]}, i    # built on, or the part in the hand
            there |= {*s["parts"], *(i for r in s["screws"] for i in r["ids"])}


def test_a_straight_key_reaches_every_screw_of_the_three_machines(plans):
    assert {k: g["reach"] for k, g in plans.items()} == {
        "robot": {"screws": 16, "straight": 16, "short": 0, "blocked": 0},
        "gearbox": {"screws": 12, "straight": 12, "short": 0, "blocked": 0},
        "gripper": {"screws": 16, "straight": 16, "short": 0, "blocked": 0}}


def test_the_key_sizes_are_the_standards(plans):
    for g in plans.values():
        for r in (r for s in g["steps"] for r in s["screws"]):
            assert r["key_mm"] == {("M3", "socket"): 2.5, ("M3", "set"): 1.5}[r["size"], r["kind"]]
        assert "Nm" not in json.dumps(g) and "N·m" not in json.dumps(g)          # no torque: none is known


def test_the_robots_second_motor_has_to_be_tipped_in_and_the_way_shown_touches_nothing(plans, robot):
    odd = [s for s in plans["robot"]["steps"] if s["way"] != "straight"]
    assert [s["parts"] for s in odd] == [["motor_r"]] and odd[0]["way"] == "turned"
    assert "only 16 mm" in odd[0]["hints"][-1] and "It is tight" in odd[0]["hints"][-1]
    for g in (plans["gearbox"], plans["gripper"]):
        assert all(s["way"] == "straight" for s in g["steps"])
    # the positions between those the page is given, with exact booleans of its own
    keys, c = odd[0]["path"]["keys"], np.array(odd[0]["path"]["centre"])
    still = [x.shape for i in odd[0]["here"] for x in robot.parts[i].world]
    for a, b in zip(keys, keys[1:]):
        for k in (0.25, 0.5, 0.75):
            q = np.array(a["turn"]) * (1 - k) + np.array(b["turn"]) * k            # near enough to a slerp for turns this small
            x, y, z, w = q / np.linalg.norm(q)
            R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                          [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                          [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
            m = np.eye(4)
            m[:3, :3], m[:3, 3] = R, c + np.array(a["move"]) * (1 - k) + np.array(b["move"]) * k - R @ c
            for part in robot.parts["motor_r"].world:
                moved = part.shape.moved(way.location(m))
                assert all((asm._overlap(moved, s) or 0) < 0.01 for s in still)


# ---- when it does not work out
def test_a_screw_under_a_gear_is_found_and_the_order_is_changed(gearbox):
    late = copy.copy(gearbox)
    late.parts = {i: copy.copy(p) for i, p in gearbox.parts.items()}
    late.parts["motor"].order = 99                # the output gear would now be put on before the motor, over two of its screws
    ids = [p.id for p in package.build_order(late)[0]]
    assert ids.index("gear") < ids.index("motor")
    g = guide.plan(late)
    at = {p: s["n"] for s in g["steps"] for p in s["parts"]}
    assert at["motor"] < at["gear"]
    assert g["reach"]["blocked"] == 0 and len(g["moved"]) == 1 and "output gear" in g["moved"][0].lower()


def test_a_screw_nothing_can_be_done_about_is_said_to_be_out_of_reach(gearbox, monkeypatch):
    real = package.needs

    def forced(built):                            # as if the motor could only go on after the gear
        before, into, closing = real(built)
        return {**before, "motor": before["motor"] | {"gear"}, "pinion": before["pinion"]}, into, closing
    monkeypatch.setattr(package, "needs", forced)
    monkeypatch.setattr(guide, "needs", forced)
    g = guide.plan(gearbox)
    assert g["found"] and g["reach"]["blocked"] == 2
    rows = [r for s in g["steps"] for r in s["screws"] if r["reach"] == "blocked"]
    assert [len(r["ids"]) for r in rows] == [2]
    assert rows[0]["by"] == ["Output gear"] and "can't reach them here: the output gear is in the way" in " ".join(rows[0]["hints"])


def test_a_machine_without_an_order_says_so(gearbox, monkeypatch):
    monkeypatch.setattr(guide, "needs", lambda built: ({"gear": {"pinion"}, "pinion": {"gear"}, "motor": set()}, {}, []))
    g = guide.plan(gearbox)
    assert not g["found"] and g["steps"] == [] and "can't find an order" in g["why"]


def test_parts_in_the_same_place_are_named_and_no_steps_are_given(gearbox):
    bad = copy.copy(gearbox)
    bad.interference = {**gearbox.interference, "clashes": [{"a": gearbox.parts["gear"].world[0].name, "b": gearbox.parts["pinion"].world[0].name, "volume_mm3": 12.0}]}
    g = guide.plan(bad)
    assert not g["found"] and g["steps"] == [] and "output gear and the pinion are in the same place" in g["why"]


def test_one_part_is_nothing_to_put_together():
    built = assemble(SystemSpec.model_validate({"kind": "system", "name": "Plate", "ground": "plate", "links": [], "mates": [], "joints": [],
                                                "parts": [{"id": "plate", "name": "Plate", "template": "mounting_plate", "hardware": None, "material": None}]}))
    g = guide.plan(built)
    assert not g["found"] and "one part" in g["why"]


# ---- the route
def test_the_route_answers_from_the_solids_once_for_the_same_machine(monkeypatch):
    spec = json.loads(examples.motor_stand().model_dump_json()) if hasattr(examples.motor_stand(), "model_dump_json") else examples.motor_stand()
    runs = []
    real = worker.POOL.run

    async def counted(kind, *a, **k):
        runs.append(kind)
        return await real(kind, *a, **k)
    monkeypatch.setattr(build_cache.POOL, "run", counted)
    a = client.post("/api/systems/guide", json={"spec": spec})
    assert a.status_code == 200 and a.json()["found"] and a.json()["reach"]["blocked"] == 0
    # the page sends back what JavaScript made of it: 40.0 is 40
    again = json.loads(json.dumps(spec), parse_float=lambda s: int(float(s)) if float(s).is_integer() else float(s))
    assert client.post("/api/systems/guide", json={"spec": again}).content == a.content
    assert runs.count("system_guide") == 1


def test_the_route_refuses_what_the_build_refuses():
    r = client.post("/api/systems/guide", json={"spec": {"kind": "system", "name": "x", "ground": "a", "parts": []}})
    assert 400 <= r.status_code < 500
