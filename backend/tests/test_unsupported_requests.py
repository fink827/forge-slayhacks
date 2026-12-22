"""Requests a part type can't carry out get a reply that says so (judge-pass log #67: "use a NEMA 23
motor", "remove the coupler", "add a gusset" on sheet metal got "I couldn't identify a supported
change"); "bend it 45 degrees" bends it; "undo the fillet" removes the fillet instead of adding one."""
import pytest

from forge.ai import RuleInterpreter
from forge.spec import default_spec

R = RuleInterpreter()


def ask(tid, msg, **params):
    s = default_spec(tid)
    s["params"].update(params)
    return R.interpret(msg, s, [])


@pytest.mark.parametrize("tid,msg,starts", [
    ("motor_mount", "use a NEMA 23 motor", "Only NEMA 17 motors are supported"),
    ("motor_mount", "make it NEMA 34", "Only NEMA 17 motors are supported"),
    ("motor_mount", "remove the coupler", "The motor mount always includes its coupler and output shaft"),
    ("motor_mount", "without the output shaft", "The motor mount always includes its coupler and output shaft"),
    ("sheet_metal_bracket", "add a gusset", "FORGE's sheet-metal part has no gussets"),
    # "a box for an Arduino Uno" starts that box since 2026-12-14 (tests/test_refusal_help.py)
    ("wheel", "make it fit an Arduino Uno", "Not used: the Arduino Uno"),
])
def test_what_a_part_type_cannot_do_is_said_and_nothing_changes(tid, msg, starts):
    r = ask(tid, msg)
    assert r.action.action == "clarify" and r.spec is None and not r.changes
    assert r.action.explanation.startswith(starts) and "No change made." in r.action.explanation
    assert "couldn't identify" not in r.action.explanation


def test_a_request_with_nothing_said_about_it_keeps_the_general_reply():
    r = ask("wheel", "make it red")
    assert r.action.action == "clarify" and r.action.explanation.startswith("I couldn't identify a supported change")


def test_a_note_does_not_stop_a_real_change_in_the_same_request():
    r = ask("motor_mount", "use a NEMA 23 motor and a 5 mm plate")
    assert [(c["param"], c["to"]) for c in r.changes] == [("plate_thickness", 5.0)]
    assert any(a.startswith("Only NEMA 17 motors are supported") for a in r.action.assumptions)


@pytest.mark.parametrize("msg,angle", [
    ("bend it 45 degrees", 45.0), ("bend the upright to 60°", 60.0), ("make the bend 45 degrees", 45.0),
    ("folded at 120 degrees", 120.0),
])
def test_bend_angle_phrases(msg, angle):
    r = ask("sheet_metal_bracket", msg)
    assert [(c["param"], c["to"]) for c in r.changes] == [("bend_angle", angle)]


def test_undo_the_named_feature_removes_it():
    r = ask("wheel", "undo the fillet", edge_fillet=1.0)
    assert [(c["param"], c["to"]) for c in r.changes] == [("edge_fillet", 0.0)]
    r = ask("wheel", "undo the traction grooves", traction_grooves=24)
    assert [(c["param"], c["to"]) for c in r.changes] == [("traction_grooves", 0)]
    # it used to add a 1 mm chamfer (and drop the fillet); with no chamfer there is nothing to undo
    r = ask("wheel", "undo the chamfer", edge_fillet=1.0)
    assert not r.changes and "already 0 mm" in r.action.explanation
