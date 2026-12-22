"""The lettering is solid geometry in the saved design, including dots and counters."""
import json

import pytest
from fastapi.testclient import TestClient

from forge import ai, everyday
from forge.ai import RuleInterpreter
from forge.api import app
from forge.engine import DesignError, build_components, build_design, export_bytes
from forge.lettering import ROWS
from forge.routes.common import _validate_spec, check_spec_size
from forge.routes.mcp import _feature_text
from forge.spec import default_spec, resolve

reader = RuleInterpreter()


def plate(words, **kwargs):
    spec = default_spec("custom")
    spec["params"].update(length=210, width=20, height=3)
    spec["features"] = [dict(dict(op="text", text=words, height=7, depth=1, z=3), **kwargs)]
    return spec


@pytest.mark.parametrize("words", ["abcdefghijklmnopqrstuvwxyz", "0123456789 .,! ?&-'#+/:♥", "8" * 32])
@pytest.mark.parametrize("mode", ["add", "cut"])
def test_kernel_alphabet(words, mode):
    shape = build_components(plate(words, mode=mode))[1][0].shape
    area = sum(int(row, 32).bit_count() for c in words.upper() for row in ROWS[c])
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(210 * 20 * 3 + (area if mode == "add" else -area), rel=1e-9)
    box = shape.BoundingBox()
    assert (box.xlen, box.ylen, box.zmin, box.zmax) == pytest.approx((210, 20, 0, 4 if mode == "add" else 3))


def test_placement_and_detached_strokes():
    shape = build_components(plate("H", centered=False, x=2, y=-4))[1][0].shape
    top = max(shape.Faces(), key=lambda face: face.Center().z)
    b = top.BoundingBox()
    assert (b.xmin, b.xmax, b.ymin, b.ymax, top.Area()) == pytest.approx((2, 7, -4, 3, 17))
    for spec in (plate("AB", z=4), plate("AB", x=105), plate("AB", mode="cut", z=6),
                 plate("A", x=104), plate("AB", mode="cut", z=2)):
        with pytest.raises(DesignError):
            build_components(spec)


@pytest.mark.parametrize("value", ["", "  ", "A" * 100000, "ß", "é", "😀", "\n", "a\tb"])
def test_bad_text(value):
    assert not resolve(plate(value)).ok


def test_bounds_and_schema():
    assert "op:'text'" in _feature_text()
    for kwargs in (dict(height=5.599), dict(height=101), dict(depth=0), dict(mode="paint"), dict(x=1001)):
        assert not resolve(plate("OK", **kwargs)).ok
    spec = plate("OK", height=5.6)
    assert resolve(spec).ok
    spec["features"] *= 2
    assert not resolve(spec).ok
    spec["features"] *= 13
    assert not resolve(spec).ok
    with pytest.raises(DesignError):
        check_spec_size(plate("x" * 200001))


@pytest.mark.parametrize("message,words", [
    ('a door sign “Lab 42!”', "Lab 42!"), ("a sign that says Open", "Open"),
    ("a sign saying A+B", "A+B"), ("a sign that reads 3 mm", "3 mm"),
    ("a keychain with the name O'Neil", "O'Neil"), ("a keychain with my name Ana", "Ana"),
    ("a name tag ‘Jo’", "Jo"), ("a name tag 'Bob'", "Bob"), ('a keychain "♥"', "♥"),
])
def test_read(message, words):
    result = reader.interpret(message, None)
    assert words in result.action.explanation and "capitals" in result.action.explanation
    spec = result.spec
    assert spec["features"][-1]["text"] == words
    assert _validate_spec(json.loads(json.dumps(spec)))["features"] == spec["features"]
    if "keychain" in message or "tag" in message:
        assert spec["features"][1]["diameter"] == 6


@pytest.mark.parametrize("message,reason", [
    ("a sign", "say"), ("a keychain with my name", "name"), ("a name tag", "name"),
    ('a sign "Hi😀"', "grinning face"), ('a sign "Zoë"', "diaeresis"),
    ('a sign 40 mm wide "ABCDEFGHIJKLMNOPQRSTUVWXYZ"', "too small"),
    ('a sign "' + "W" * 33 + '"', "32"),
])
def test_questions(message, reason):
    r = reader.interpret(message, None)
    assert r.spec is None and reason in r.action.explanation


def test_save_resize_share_undo_export():
    with TestClient(app) as client:
        path = "/api/projects/" + client.post("/api/projects", json={}).json()["project"]["id"]
        message = 'a 100 mm wide engraved door sign with two screw holes saying “Ana ♥”'
        original = client.post(path + "/chat", json={"message": message}).json()["build"]
        assert original["recipe"]["values"]["width"] == 100
        spec = original["spec"]
        assert [f["op"] for f in spec["features"]] == ["loft", "hole", "hole", "text"]
        assert spec["features"][-1]["mode"] == "cut"
        assert "Ana ♥" in original["feature_tree"][-1]["detail"]
        new = client.post("/api/everyday/resize", json={"spec": spec, "sizes": {"width": 80}}).json()["spec"]
        assert new["features"][-1]["height"] < spec["features"][-1]["height"]
        assert client.post(path + "/versions", json={"spec": new, "message": "Resize"}).status_code == 200
        saved = client.get(path + "/build").json()["build"]["spec"]
        token = client.post(path + "/share", json={}).json()["token"]
        shared = client.get("/api/share/" + token).json()["spec"]
        assert saved == shared and shared["features"] == new["features"]
        assert shared["features"][-1]["text"] == "Ana ♥"
        assert build_design(shared)["recipe"]["values"]["width"] == 80
        for fmt in ("step", "stl"):
            data, report = export_bytes(shared, fmt)
            assert data and report["ok"]
        assert client.post(path + "/chat", json={"message": "undo"}).json()["build"]["spec"] == spec


def test_tag_resize_keeps_name_and_hole():
    spec = reader.interpret("a keychain with my name Alice", None).spec
    new, _ = everyday.resize(spec, {"width": 50})
    assert new["features"][-1]["text"] == "Alice"
    assert new["features"][1]["x"] == -18
    assert build_components(new)[1][0].shape.isValid()
    with pytest.raises(DesignError):
        everyday.resize(spec, {"width": 35})


@pytest.mark.parametrize("message,width,holes", [
    ('a name tag "Ana" with a 6 mm hole', 70, [6]),
    ('a 90 mm sign "A" with two 4 mm screw holes', 90, [4, 4]),
    ('a sign "A" without screw holes', 160, []),
    ('a sign that says A with two screw holes', 160, [4, 4]),
])
def test_mounting_dimensions_are_not_plate_sizes(message, width, holes):
    spec = reader.interpret(message, None).spec
    assert everyday.panel(spec)["values"]["width"] == width
    assert [f["diameter"] for f in spec["features"] if f["op"] == "hole"] == holes


# ------------------------------------------------------------------ review of 16 December: words, sizes and follow-ups
def _ask(message, current=None):
    return ai.RuleInterpreter().interpret(message, current, [])


def _plate(spec):
    s, t = spec["features"][0]["sections"][0], next(f for f in spec["features"] if f["op"] == "text")
    return t["text"], t["mode"], s["length"], s["width"], spec["material"], sum(f["op"] == "hole" for f in spec["features"])


@pytest.mark.parametrize("message,plate", [
    ("a sign that says OPEN 200 mm wide", ("OPEN", "add", 200, 45, "pla", 0)),
    ("a sign that says OPEN, 200 mm wide and 60 mm tall", ("OPEN", "add", 200, 60, "pla", 0)),
    ("a sign that says OPEN in PETG", ("OPEN", "add", 160, 45, "petg", 0)),
    ("a sign that says HELLO engraved", ("HELLO", "cut", 160, 45, "pla", 0)),
    ("a sign that says OPEN with two screw holes", ("OPEN", "add", 160, 45, "pla", 2)),
    ("a sign that says KEEP OUT for my bedroom door", ("KEEP OUT", "add", 160, 45, "pla", 0)),
    ('a sign "OPEN" 100x30 mm', ("OPEN", "add", 100, 30, "pla", 0)),
    ('a sign "A" 100 mm wide 30 mm tall', ("A", "add", 100, 30, "pla", 0)),
    ("the 'best' sign that says OPEN", ("OPEN", "add", 160, 45, "pla", 0)),
    ('a sign "OPEN "', ("OPEN", "add", 160, 45, "pla", 0)),
    ("a sign “Joe’s”", ("Joe's", "add", 160, 45, "pla", 0)),
    ("i would like a sign that says no shoes, please", ("no shoes, please", "add", 160, 45, "pla", 0)),
    ("a sign that says ROOM 12", ("ROOM 12", "add", 160, 45, "pla", 0)),
    ("a sign that says 50 mm", ("50 mm", "add", 160, 45, "pla", 0)),
    ("a keychain that says I love you mom", ("I love you mom", "add", 86, 24, "pla", 1)),
])
def test_words_and_instructions(message, plate):
    r = _ask(message)
    assert r.spec and not r.errors, r.action.explanation
    assert _plate(r.spec) == plate


@pytest.mark.parametrize("message,name", [("stop sign post bracket", "L-Bracket"), ("a sign bracket", "L-Bracket"),
                                          ("a box with a name tag slot", "Electronics Enclosure"), ("a hook for my name tag", "Wall hook")])
def test_a_sign_in_passing_is_not_a_sign(message, name):
    assert _ask(message).spec["name"] == name


@pytest.mark.parametrize("message", ['a gear with a sign "OPEN"', 'a phone stand with a name plate "Ana"', 'a gear on a name tag "Ana"'])
def test_two_parts_are_not_silently_one(message):
    r = _ask(message)
    assert r.spec is None and "one part at a time" in r.action.explanation


@pytest.mark.parametrize("message,plate", [
    ("make the sign 200 mm wide", ("OPEN", "add", 200, 45, "pla", 0)),
    ("make the plate 100 mm wide", ("OPEN", "add", 100, 45, "pla", 0)),
    ("change it to say HELLO", ("HELLO", "add", 160, 45, "pla", 0)),
    ("change the text to BYE BYE", ("BYE BYE", "add", 160, 45, "pla", 0)),
    ("add two screw holes", ("OPEN", "add", 160, 45, "pla", 2)),
    ("engrave the letters", ("OPEN", "cut", 160, 45, "pla", 0)),
    ("make it in PETG", ("OPEN", "add", 160, 45, "petg", 0)),
    ("a sign that says BYE", ("BYE", "add", 160, 45, "pla", 0)),
])
def test_follow_ups(message, plate):
    r = _ask(message, _ask('a sign "OPEN"').spec)
    assert r.spec and not r.errors, r.action.explanation
    assert _plate(r.spec) == plate


def test_holes_come_and_go_and_another_object_is_another_object():
    sign = _ask('a sign "OPEN"').spec
    drilled = _ask("add two screw holes", sign).spec
    assert _ask("remove the holes", drilled).spec["features"] == sign["features"]
    assert _ask("a wall hook", sign).spec["name"] == "Wall hook"


@pytest.mark.parametrize("message,says", [("make the letters taller", "fill the sign"), ("make the letters 10 mm tall", "fill the sign"),
                                          ("make it 5 mm thick", "3 mm thick"), ("make it 30 mm wide", "35 to 400 mm")])
def test_what_cannot_change_is_said(message, says):
    r = _ask(message, _ask('a sign "OPEN"').spec)
    assert r.spec is None and "Nothing was changed" in r.action.explanation and says in r.action.explanation


@pytest.mark.parametrize("rid", sorted(everyday.RECIPES))
def test_no_false_updated(rid):
    """"Make the plate 100 mm wide" on a phone stand set the unused width of its base body and answered "Updated"."""
    recipe = everyday.RECIPES[rid]
    start = {"sign": 'a sign "OPEN"', "name_tag": 'a name tag "Ana"'}.get(rid, recipe.example or f"a {recipe.name.lower()}")
    spec = _ask(start).spec
    assert spec, start
    for message in ("make the plate 100 mm wide", "make the letters bigger", "make the base 77 mm wide", "make the bottom 12 mm taller", "make the top taller"):
        r = _ask(message, spec)
        if r.action.action == "modify" and r.spec:
            assert (r.spec["features"], r.spec["material"]) != (spec["features"], spec["material"]), (message, r.action.explanation)
        assert r.spec or r.action.explanation


@pytest.mark.parametrize("message,template", [("wheel 100mm diameter 25mm wide with 6 lightening holes", "wheel"), ("a spur gear with 20 teeth, 10 mm thick", "spur_gear")])
def test_a_part_asked_for_with_a_sign_open_is_made(message, template):
    r = _ask(message, _ask('a sign "OPEN"').spec)
    assert r.action.action == "create" and r.spec["template"] == template


@pytest.mark.parametrize("message,words", [("a mug that says dad", "dad"), ("shot glass that says party", "party"), ("a bowl that says love, 130 mm wide", "love"),
                                           ("a phone stand that says “Matt” in PETG", "Matt"), ("a spinning top that says JOE", "JOE")])
def test_words_a_part_cannot_carry_are_said_first(message, words):
    r = RuleInterpreter().interpret(message, None, [])
    assert r.spec and r.action.assumptions[0].startswith(f"The words “{words}” are not on it"), r.action.assumptions
    assert "ignored" not in " ".join(r.action.assumptions)
