"""Judge pass rc21 (13 December 2026), the lower findings with a code root: one motor is not "the motors",
four identical spacers are one parts-list line, a purchased part has no material column."""
import pytest

from forge.systems import examples, package, view
from forge.systems.build import assemble


@pytest.fixture(scope="module")
def gearbox():
    return assemble(examples.gear_reduction())


def test_one_motor_is_not_the_motors(gearbox):
    line = package._motor_line(gearbox)
    assert "motors" not in line and "they" not in line and "their" not in line
    assert line.startswith("The motor's torque")


def test_several_motors_keep_the_plural():
    robot = assemble(examples.robot_chassis())
    assert package._motors(robot) == 2
    assert package._motor_line(robot).startswith("The motors' torque")


def test_identical_numbered_parts_are_one_line(gearbox):
    rows = view.bom(gearbox)
    spacers = [r for r in rows if r["part"] == "Spacer"]      # not "Spacer sleeve": the gearbox has that part too (dshaft)
    assert len(spacers) == 1 and spacers[0]["qty"] == 4 and spacers[0]["part"] == "Spacer"
    assert len(spacers[0]["ids"]) == 4
    assert [(r["part"], r["qty"]) for r in rows if r["part"].startswith("Spacer ")] == [("Spacer sleeve", 1)]


def test_a_single_numbered_part_keeps_its_number():
    assert view._NUMBERED.sub("", "Spacer 1") == "Spacer" and view._NUMBERED.sub("", "Finger A") == "Finger A"


def test_the_csv_has_no_material_for_a_purchased_part(gearbox):
    lines = package._bom_csv(view.bom(gearbox)).splitlines()
    bought = [ln.split(",") for ln in lines[1:] if ",Purchased," in ln]
    assert bought and all(cols[4] == "" for cols in bought)
    assert any(",3D print,PETG" in ln or ",3D print," in ln for ln in lines)


def test_a_change_lists_the_purchased_parts_it_swapped():
    """Judge pass rc21, finding 13: a wheel edit changes the skid screws from M3×12 to M3×16, and the summary said nothing."""
    spec = examples.robot_chassis()
    previous = view.purchased_names(assemble(view._checked(spec)))     # what the caller (the page) keeps of the build it edits
    out = view.change_view(spec, [{"part": "wheel_l", "param": "diameter", "value": 100}], previous)
    assert out["ok"]
    bought = {c["ref"]: c for c in out["changed"] if c["via"] and c["via"].startswith("a purchased part")}
    assert set(bought) == {"screw_1", "screw_2"}
    assert all(c["before"] == "ISO 4762 M3×12" and c["after"] == "ISO 4762 M3×16" for c in bought.values())
    # an edit that changes no purchased part lists none, and the new build is the next edit's old one
    now = {c["ref"]: c["after"] for c in bought.values()}
    again = view.change_view(out["spec"], [{"part": "wheel_l", "param": "diameter", "value": 100.5}], {**previous, **now})
    assert again["ok"] and not [c for c in again["changed"] if c["via"] and c["via"].startswith("a purchased part")]


def _spacers(a, b):
    box = lambda i, d: {"id": f"s{i}", "template": "custom", "name": f"Spacer {i}", "material": "petg",
                        "params": {"base_shape": "box", "length": d[0], "width": d[1], "height": d[2]}}
    return {"kind": "system", "name": "Spacers", "ground": "base",
            "parts": [{"id": "base", "template": "mounting_plate", "material": "petg",
                       "params": {"length": 80, "width": 40, "thickness": 5, "corner_holes": False}}, box(1, a), box(2, b)],
            "links": [], "joints": [],
            "mates": [{"a": "base.top", "b": "s1.bottom", "kind": "against", "dx": -20},
                      {"a": "base.top", "b": "s2.bottom", "kind": "against", "dx": 20}]}


def test_numbered_parts_of_equal_volume_but_other_shape_stay_separate():
    """Codex, 13 December: 10×10×10 and 5×10×20 mm have the same rounded volume; they are not '2 × Spacer'."""
    rows = [r for r in view.bom(assemble(view._checked(_spacers((10, 10, 10), (5, 10, 20))))) if r["part"].startswith("Spacer")]
    assert sorted(r["part"] for r in rows) == ["Spacer 1", "Spacer 2"] and all(r["qty"] == 1 for r in rows)


def test_numbered_parts_that_are_the_same_solid_are_one_line_even_turned():
    rows = [r for r in view.bom(assemble(view._checked(_spacers((10, 10, 20), (10, 20, 10))))) if r["part"].startswith("Spacer")]
    assert [(r["part"], r["qty"]) for r in rows] == [("Spacer", 2)]


def test_a_repair_is_accepted_when_the_old_system_can_not_be_built():
    """Codex, 13 December: the purchased-part comparison is optional; a change that repairs a system that does not
    build must still be accepted."""
    from forge.systems.build import SystemError_

    broken = examples.robot_chassis()
    next(p for p in broken["parts"] if p["id"] == "bracket_l")["params"]["base_holes"] = 0
    with pytest.raises((SystemError_, Exception)):
        assemble(view._checked(broken))
    out = view.change_view(broken, [{"part": "bracket_l", "param": "base_holes", "value": 2}])
    assert out["ok"] and out["build"] is not None
    assert not [c for c in out["changed"] if c["via"] and c["via"].startswith("a purchased part")]


def test_two_parts_with_one_label_are_not_one_line_unless_they_are_the_same_solid():
    spec = _spacers((10, 10, 10), (5, 10, 20))
    spec["parts"][2]["name"] = "Spacer 1"
    rows = [r for r in view.bom(assemble(view._checked(spec))) if r["part"].startswith("Spacer")]
    assert [(r["part"], r["qty"]) for r in rows] == [("Spacer 1", 1), ("Spacer 1", 1)]


def test_an_edit_builds_once_and_never_rebuilds_the_old_system(monkeypatch):
    """An edit of the gripper's object width built the old system a second time (to compare purchased parts) when the
    worker had not cached it: the edit took twice as long and hit the 45 s limit. It builds the new system only, and
    what it says does not depend on which worker's cache holds what."""
    from forge.systems import build

    calls = []
    real_build, real_view = build.assemble, view._assemble
    monkeypatch.setattr(build, "assemble", lambda *a, **k: (calls.append("build.assemble"), real_build(*a, **k))[1])
    monkeypatch.setattr(view, "_assemble", lambda *a, **k: (calls.append("view._assemble"), real_view(*a, **k))[1])
    view._BUILT.clear()
    out = view.change_view(examples.gripper(), [{"part": "duty", "param": "object_width", "value": 90}])
    assert out["ok"] and len(calls) == 1, calls
    # without `previous` there are no purchased-part rows; with it they are the same whichever cache is warm
    assert not [c for c in out["changed"] if c["via"] and c["via"].startswith("a purchased part")]


def test_a_forged_previous_cannot_write_a_row_of_the_summary():
    """The page's `previous` is a claim: an id the system does not have, or a designation that is not plain text, is dropped."""
    spec = examples.gear_reduction()
    edit = [{"part": "gear", "param": "flat_depth", "value": 0.95}]
    out = view.change_view(spec, edit, {"invented": "Certified by QA", "bad id!": "x", "shaft": "x‮\nforged", "gear": ""})
    assert out["ok"]
    assert not [c for c in out["changed"] if c["ref"] in ("invented", "bad id!")], out["changed"]
    assert not [c for c in out["changed"] if "forged" in str(c["before"]) or c["before"] == ""], out["changed"]
    assert view.clean_previous({"a": "ok", "b": "\ud800", "c": "x" * 201, "d" * 65: "x"}, {"a", "b", "c", "d" * 65}) == {"a": "ok"}


def test_rows_from_the_page_say_so():
    spec = examples.gear_reduction()
    now = view.purchased_names(assemble(view._checked(spec)))
    some = next(iter(now))
    out = view.change_view(spec, [{"part": "gear", "param": "flat_depth", "value": 0.95}], {**now, some: "Something else"})
    row = next(c for c in out["changed"] if c["ref"] == some)
    assert row["before"] == "Something else" and "as your page showed it" in row["via"]


def test_a_bought_shaft_that_becomes_a_machining_job_is_in_the_summary():
    """gear.flat_depth 0.95 makes the shaft differ from the catalogue D-shaft: it is made then, and the summary says why."""
    spec = examples.gear_reduction()
    old = view.bom(view._assemble(spec))
    assert next(r["process"] for r in old if "shaft" in r["ids"]) == "Purchased"
    previous = view.purchased_from_bom(old)
    assert previous["shaft"]
    out = view.change_view(spec, [{"part": "gear", "param": "flat_depth", "value": 0.95}], previous)
    assert next(r["process"] for r in out["build"]["bom"] if "shaft" in r["ids"]) != "Purchased"
    row = next(c for c in out["changed"] if c["ref"] == "shaft")
    assert row["before"] == previous["shaft"] and "purchase option is lost" in row["via"] and len(row["via"]) > 40
    # the MCP's way: both BOMs and the build's own reasons
    mcp = view.purchased_diff(previous, view.purchased_from_bom(out["build"]["bom"]),
                              {q["id"]: q["bought_dropped"] for q in out["build"]["parts"] if q.get("bought_dropped")})
    assert [r["ref"] for r in mcp] == ["shaft"] and "purchase option is lost" in mcp[0]["via"]
