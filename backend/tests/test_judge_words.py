"""Every clause of a request is applied, or named in the reply as not done; a load that sized nothing is said in the
reply; a 3MF file numbers its objects from 1. Found by judges, 2026-12-21."""
import io
import re
import zipfile

import pytest

from forge import everyday
from forge.ai import RuleInterpreter
from forge.engine import export_bytes
from forge.templates import TEMPLATES
from forge.topopt.reconstruct import read_threemf

R = RuleInterpreter()
BOLT, GEAR, BRACKET = "M8 bolt 40 mm long", "a gear with 24 teeth", "an L bracket"


def spec(tid):
    t = TEMPLATES[tid]
    return {"spec_version": 1, "template": tid, "name": t.name, "material": "pla", "units": "mm", "params": t.defaults(), "features": []}


def changed(start, message):
    """(what changed, the reply) for a change to a part."""
    r = R.interpret(message, spec(start) if start in TEMPLATES else R.interpret(start, None).spec)
    assert not r.errors, r.errors
    return {c["param"]: c["to"] for c in r.changes}, r.action.explanation


# ---- a number never lands on a size that was not named
@pytest.mark.parametrize("message,want", [
    ("make it 50 mm long with a 20 mm thread", {"length": 50, "thread_length": 20}),
    ("make it M10 with a 30 mm thread", {"size": "m10", "thread_length": 30}),
    ("make the thread 20 mm", {"thread_length": 20}),
    ("make it 50 mm long, thread length 20 mm", {"length": 50, "thread_length": 20}),
    ("make it M10", {"size": "m10"}),
    ("make it an 8 mm thread, 50 mm long nut", {"length": 50, "kind": "hex_nut"})])
def test_the_thread_beside_a_length_is_a_length(message, want):
    assert changed(BOLT, message)[0] == want


def test_a_new_bolt_with_its_size_named_keeps_it():
    p = R.interpret("M8 bolt 50 mm long with a 20 mm thread", None).spec["params"]
    assert (p["size"], p["length"], p["thread_length"]) == ("m8", 50, 20)
    assert R.interpret("bolt with 8mm thread 50mm long", None).spec["params"]["size"] == "m8"     # no other size: the thread's


@pytest.mark.parametrize("start", ["spur_gear", "timing_pulley"])
@pytest.mark.parametrize("clause", ["add 4 holes", "add two 4 mm holes", "add a 4 mm hole"])
def test_new_holes_are_not_the_bore(start, clause):
    got, reply = changed(start, f"use 30 teeth and {clause}")
    assert got == {"teeth": 30} and f"Not done: “{clause}”" in reply


def test_the_bore_is_still_read():
    assert changed(GEAR, "30 teeth, 6 mm bore")[0] == {"teeth": 30, "bore_diameter": 6}
    assert changed(GEAR, "make the hole 6 mm")[0] == {"bore_diameter": 6}


@pytest.mark.parametrize("start,message,want", [
    ("standoff", "add 6 mm feet", {}), ("threaded_fastener", "add a 5 mm hook", {}), ("sheet_metal_bracket", "add a 3 mm groove", {}),
    ("enclosure", "add a 4 mm hole", {}), ("bracket", "add two 4 mm holes", {}), ("standoff", "make the thread 20 mm", {}),
    ("bearing_housing", "add 2 set screws", {}),
    ("shaft_coupler", "make it 30 mm long and 2 set screws", {"length": 30, "set_screws": 2}),
    ("mounting_plate", "add two 4 mm holes", {"pattern": "circular", "circle_count": 2, "pattern_hole_diameter": 4})])
def test_the_size_of_a_thing_to_add_is_not_a_size_of_the_part(start, message, want):
    assert changed(start, message)[0] == want


# ---- what was not done is named
@pytest.mark.parametrize("start,change", [(GEAR, "use 30 teeth"), (BRACKET, "make it 5 mm thick"), (BOLT, "make it 50 mm long")])
@pytest.mark.parametrize("clause", ["add a keyway", "add a logo", "add a washer"])
def test_a_clause_that_was_not_done_is_named(start, change, clause):
    alone, together = changed(start, change), changed(start, f"{change} and {clause}")
    assert together[0] == alone[0] and alone[0]
    assert together[1].startswith(alone[1]) and f"Not done: “{clause}”" in together[1] and "Not done" not in alone[1]


def test_every_missed_clause_is_named_in_any_order():
    assert "Not done: “5 holes in the base”" in changed(GEAR, "30 teeth and 5 holes in the base")[1]
    assert "Not done: “add a logo”, “a keyway”" in changed(GEAR, "add a logo, use 30 teeth, and a keyway")[1]
    assert "Not done: “a logo”" in R.interpret("a gear with 24 teeth and a logo", None).action.explanation
    r = R.interpret("make it 5 mm thick and add 3 ribs", R.interpret(BRACKET, None).spec)
    assert any(a.startswith("Not done: 3 of them") for a in r.action.assumptions)


@pytest.mark.parametrize("start,message", [
    (BRACKET, "make it 5 mm thick, 60 mm wide and use PETG"), (BRACKET, "make the width 40 mm and thickness 6 mm"),
    (BOLT, "make it 50 mm long and 50 mm long"), (BOLT, "make it 45 mm long please, thanks"), (GEAR, "use 30 teeth and a 5 mm bore"),
    ("enclosure", "make the length and width 100 mm"), ("wheel", "make it 70 mm in diameter and add six mounting holes")])
def test_nothing_is_called_missed_when_all_of_it_was_read(start, message):
    assert "Not done" not in changed(start, message)[1]


def test_a_very_long_message_says_it_was_not_checked():
    assert "did not check that every part of it was done" in changed(GEAR, "use 30 teeth" + ", add a logo" * 30)[1]


# ---- a load
def test_a_load_that_sized_nothing_is_said_in_the_reply_with_what_to_ask():
    r = R.interpret("a shelf bracket for 5 kg", None)
    said = r.action.explanation
    assert "base leg length 40 mm, upright leg height 40 mm, width 30 mm, thickness 4 mm" in said
    assert "The load of 5 kg has not been checked yet." in said and "“Size it for 5 kg”" in said
    asked = R.interpret("Size it for 5 kg", r.spec).action
    assert asked.action == "optimize" and asked.load_n == pytest.approx(49.05)
    assert "Size it" not in R.interpret("a hinge for 3 kg", None).action.explanation        # no size of a hinge can be chosen for a load
    assert "load" not in R.interpret("a shelf bracket", None).action.explanation


# ---- a holder is called what was asked for
def test_a_toothbrush_holder_keeps_its_name_and_its_count_is_no_size():
    r = R.interpret("a toothbrush holder for 4 toothbrushes", None)
    assert r.spec["name"] == "Toothbrush holder" and "Created a toothbrush holder" in r.action.explanation
    assert not any("Not used" in a for a in r.action.assumptions)
    assert any("one open cup for all 4 toothbrushes" in a and "did not check" in a for a in r.action.assumptions)
    taller = R.interpret("make it 20 mm taller", r.spec)
    assert taller.spec["name"] == "Toothbrush holder" and everyday.recipe_of(taller.spec)[1]["height"] == 120
    assert R.interpret("a pen holder", None).spec["name"] == "Pen holder"


# ---- 3MF
@pytest.mark.parametrize("tid,solids", [("spur_gear", 1), ("hinge", 3)])
def test_3mf_ids_are_positive_and_every_reference_is_to_an_object(tid, solids, monkeypatch):
    new, report = export_bytes(spec(tid), "3mf")
    monkeypatch.setattr("forge.engine._number_3mf_from_one", lambda path: None)
    old, _ = export_bytes(spec(tid), "3mf")
    model = [zipfile.ZipFile(io.BytesIO(d)).read("3D/3dmodel.model").decode() for d in (old, new)]
    ids = [int(i) for i in re.findall(r'<object id="(\d+)"', model[1])]
    assert report["ok"] and ids == list(range(1, solids + 2))
    assert [int(i) for i in re.findall(r'<component objectid="(\d+)"', model[1])] == ids[:-1]
    assert [int(i) for i in re.findall(r'<item objectid="(\d+)"', model[1])] == ids[-1:]
    meshes = [re.findall(r"<mesh>.*?</mesh>", m, re.S) for m in model]
    assert meshes[0] == meshes[1] and len(meshes[1]) == solids
    assert len(read_threemf(new)[0]) == len(read_threemf(old)[0]) > 0
    assert zipfile.ZipFile(io.BytesIO(new)).namelist() == zipfile.ZipFile(io.BytesIO(old)).namelist()
