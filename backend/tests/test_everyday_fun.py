"""Check the recipe sizes against the printed shape as well as the feature list."""
import cadquery as cq
import pytest

from forge import everyday as E
from forge.ai import RuleInterpreter
from forge.engine import build_components, build_design

R = RuleInterpreter()
NAMES = ["a six-sided die", "a fidget spinner", "a key ring tag", "a wedding band", "a bracelet", "a guitar pick",
         "a spinning top", "a chess pawn", "a flower vase", "a round cookie cutter", "a measuring scoop",
         "a dreidel", "an adhesive hook", "a table fork", "a tool stand"]


@pytest.mark.parametrize("msg", NAMES)
def test_build(msg):
    r = R.interpret(msg, None)
    assert r.spec and E.recipe_of(r.spec), r.action.explanation
    recipe, sizes, tail = E.recipe_of(r.spec)
    assert sizes == recipe.defaults() and not tail
    cases = [sizes] + [{**sizes, s.name: v} for s in recipe.sizes for v in (s.lo, s.hi)]
    for p in cases:
        spec, _ = E.resize(r.spec, p)
        shape = build_components(spec)[1][0].shape
        assert shape.isValid() and len(shape.Solids()) == 1
        got, back, tail = E.recipe_of(spec)
        assert got == recipe and not tail and back == pytest.approx(p)
        measured = _measure(shape, recipe.id)
        for key, value in p.items():
            assert measured[key] == pytest.approx(value, abs=0.0001), (recipe.id, key)
        checks = build_design(spec)["analysis"]["checks"]
        assert not [c for c in checks if c["status"] == "fail"], (p, checks)


def _measure(shape, rid):
    vertices = shape.Vertices()
    top = max(v.Z for v in vertices)
    length = max(v.X for v in vertices) - min(v.X for v in vertices)
    width = max(v.Y for v in vertices) - min(v.Y for v in vertices)
    if rid == "adhesive_hook":
        thickness = -2 * min(v.X for v in vertices)
        return dict(height=top, width=width, thickness=thickness, reach=length-thickness,
                    tip=max(v.Z for v in vertices if v.X > length / 2))
    if rid == "tool_stand":
        return dict(width=length, height=top, slot=2 * min(abs(v.Y) for v in vertices if v.Z == top),
                    thickness=next(e.Length() for e in shape.Edges() if all(v.Z == top for v in e.Vertices())
                                   and e.Length() < length / 2))
    if rid in ("ring", "bracelet", "cookie_cutter"):
        return {"inside": 2 * min(e.radius() for e in shape.Edges() if e.geomType() == "CIRCLE"), "width": top}
    if rid == "measuring_scoop":
        return {"handle": max(v.X for v in vertices) - 18, "volume": cq.Solid.makeCylinder(18, top).cut(shape).Volume() / 1000}
    return {"edge": length, "length": length, "width": width, "height": top, "thickness": top}


def test_pips_on_the_six_faces():
    shape = build_components(R.interpret("a 20 mm die", None).spec)[1][0].shape
    for axis, expected in enumerate(((2, 5), (3, 4), (1, 6))):
        for sign, count in zip((1, -1), expected):
            holes = 0
            for x in (-5, 0, 5):
                for y in (-5, 0, 5):
                    point = [x, y]
                    point.insert(axis, sign*9.5)
                    point[2] += 10
                    holes += not shape.isInside(tuple(point))
            assert holes == count


@pytest.mark.parametrize("ml", [5, 15, 27.5, 50])
def test_scoop_capacity(ml):
    r = R.interpret(f"a {ml} ml measuring scoop", None)
    assert E.recipe_of(r.spec)[1]["volume"] == ml
    shape = build_components(r.spec)[1][0].shape
    # Fill the cup's outer cylinder, then remove the printed material.
    cylinder = cq.Solid.makeCylinder(18, max(v.Z for v in shape.Vertices()))
    assert cylinder.cut(shape).Volume()/1000 == pytest.approx(ml, abs=0.0001)
    assert "not rated for food" in " ".join(r.action.assumptions)


def test_bearing_fit():
    from forge.templates.bearing_housing import BEARINGS

    r = R.interpret("a fidget spinner for 608 bearings", None)
    shape = build_components(r.spec)[1][0].shape
    _, od, width = BEARINGS["608"]
    assert shape.BoundingBox().zlen == pytest.approx(width)
    for x in (-30, 0, 30):
        assert not shape.isInside((x, od/2 + 0.09, width/2))
        assert shape.isInside((x, od/2 + 0.11, width/2))
    assert "Snug fit" in " ".join(r.action.assumptions)


@pytest.mark.parametrize("msg", ["phone case", "a toy sword", "a gun", "an action figure", "a cartoon character", "a 20 sided die"])
def test_still_refused(msg):
    assert R.interpret(msg, None).spec is None


@pytest.mark.parametrize("msg,rid,key,value", [
    ("a 16 mm die", "die", "edge", 16), ("a 608 fidget spinner", "fidget_spinner", "length", 90),
    ("a keychain tag 45 mm long", "key_tag", "length", 45), ("a wedding band 21 mm inside diameter", "ring", "inside", 21),
    ("a bracelet 70 mm inside diameter", "bracelet", "inside", 70), ("a guitar pick 1.5 mm thick", "guitar_pick", "thickness", 1.5),
    ("a spinning top 55 mm tall", "spinning_top", "height", 55), ("a chess pawn 30 mm tall", "chess_pawn", "height", 30),
    ("a vase 90 mm tall", "flower_vase", "height", 90), ("a 75 mm cookie cutter", "cookie_cutter", "inside", 75),
    ("a 25ml scoop", "measuring_scoop", "volume", 25),
])
def test_sizes_in_chat(msg, rid, key, value):
    r = R.interpret(msg, None)
    recipe, p, tail = E.recipe_of(r.spec)
    assert recipe.id == rid and p[key] == value and not tail
    assert "Print it 608 times" not in " ".join(r.action.assumptions)


def test_notes():
    def notes(msg):
        return " ".join(R.interpret(msg, None).action.assumptions)

    assert "No name or text is engraved" in notes("a keychain tag")
    missing = R.interpret("a keychain tag with my name", None)
    assert missing.spec is None and "name" in missing.action.explanation
    assert "not rated for food" in notes("a cookie cutter")
    assert "not a certified die" in notes("a die")
    assert "young children" in notes("a chess pawn")


@pytest.mark.parametrize("msg", ["a ring", "a ring 19 mm inside diameter"])
def test_existing_answers(msg):
    before = RuleInterpreter.interpret.__wrapped__(R, msg, None)
    after = R.interpret(msg, None)
    assert (after.action, after.spec, after.errors, after.help) == (before.action, before.spec, before.errors, before.help)


def test_a_vase_alone_is_a_vase():
    assert RuleInterpreter().interpret("a vase", None, []).action.explanation.startswith("Created a flower vase")
