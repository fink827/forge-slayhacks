"""Check each new object as requested, built and exported."""
import random

import pytest

from forge import everyday as ev
from forge.ai import RuleInterpreter
from forge.engine import build_components, export_bytes
from forge.everyday_toys2 import TOYS2

READER = RuleInterpreter()


def ask(text):
    return READER.interpret(text, None, []).spec


def samples(recipe):
    yield recipe.defaults()
    for size in recipe.sizes:
        for value in (size.lo, size.hi):
            yield {**recipe.defaults(), size.name: value}
    rng = random.Random(recipe.id)
    for _ in range(2):
        yield {s.name: round(rng.uniform(s.lo, s.hi), 3) for s in recipe.sizes}


@pytest.mark.parametrize("key", TOYS2)
def test_object(key):
    recipe = TOYS2[key]
    assert ev.recipe_of(ask(recipe.example)) == (recipe, recipe.defaults(), [])
    for p in samples(recipe):
        _, spec = ev._spec(recipe, p, "pla")
        assert ev.recipe_of(spec) == (recipe, p, [])
        shape = build_components(spec)[1][0].shape
        assert shape.isValid() and len(shape.Solids()) == 1, p
        b = shape.copy(mesh=False).BoundingBox()
        measured = dict(width=b.xlen, thickness=b.zlen, height=b.zlen, length=b.xlen, diameter=b.xlen)
        if key == "glasses_frame":
            top = max(shape.Faces(), key=lambda face: face.Center().z)
            left, right = sorted((wire.BoundingBox() for wire in top.innerWires()), key=lambda box: box.xmin)
            measured.update(lens_width=left.xlen, lens_height=left.ylen, bridge=right.xmin-left.xmax)
            assert (right.xlen, right.ylen) == pytest.approx((p["lens_width"], p["lens_height"]), abs=.001)
        if key == "paper_towel_holder":
            post = max((face.BoundingBox() for face in shape.Faces() if face.geomType() == "CYLINDER"),
                       key=lambda box: box.zlen)
            measured.update(post_height=b.zmax-post.zmin, post_diameter=post.xlen)
        assert {k: measured[k] for k in p} == pytest.approx(p, abs=.001)
        report = export_bytes(spec, "stl")[1]
        assert report["ok"] and report["watertight"], (p, report)


@pytest.mark.parametrize("text,key", [
    ("glasses frames", "glasses_frame"), ("sunglass frames", "glasses_frame"), ("sunglasses", "glasses_frame"),
    ("paper towel stand", "paper_towel_holder"), ("trinket box", "jewelry_box"), ("jewellery box", "jewelry_box"),
    ("lamp shade", "lampshade"), ("a present", "gift_box"), ("gift box model", "gift_box"),
    ("a slice of pizza", "pizza_slice"), ("a pony", "horse"), ("a bumblebee", "bee"),
    ("pawprint", "paw_print"), ("jack o lantern", "pumpkin"), ("jack-o'-lantern", "pumpkin"),
    ("moustache", "mustache"), ("mask", "mask"), ("a keychain shaped like a guitar", "guitar_charm"),
    ("a four leaf clover", "clover"), ("a musical note", "music_note"), ("a bone", "dog_bone"), ("a fidget toy", "fidget_spinner"),
])
def test_alias(text, key):
    assert ev.recipe_of(ask(text))[0].id == key


@pytest.mark.parametrize("text", [
    "horseshoe", "bell crank", "frog tape", "flag terminal", "banana plug", "snake cam",
    "lion battery", "guitar hook", "anchor bolt", "wall anchor", "web", "shark bite fitting",
    "monkey wrench", "horse power",
])
def test_unsupported_on_parent(text):
    assert ask(text) is None


def test_parent_templates():
    assert ask("bell housing")["template"] == "enclosure"
    assert ask("gear tooth")["template"] == "spur_gear"
    assert ask("20 tooth gear")["params"]["teeth"] == 20


def test_typed_sizes():
    frames = ask("glasses frames with lens width 55 mm lens height 32 mm bridge 19 mm thickness 3 mm")
    assert ev.recipe_of(frames)[1] == dict(lens_width=55, lens_height=32, bridge=19, thickness=3)
    stand = ask("paper towel stand with post height 210 mm and post diameter 24 mm")
    assert ev.recipe_of(stand)[1] == dict(post_height=210, post_diameter=24)


@pytest.mark.parametrize("text,key", [
    ("a mask with two holes for a string", "mask"),
    ("a school bus with wheels", "school_bus"),
    ("a gift box with a bow", "gift_box"),
    ("a pair of sunglasses", "glasses_frame"),
    ("a flat jack-o-lantern", "pumpkin"),
    ("a flat paw print", "paw_print"),
])
def test_included_details(text, key):
    result = READER.interpret(text, None, [])
    assert ev.recipe_of(result.spec)[0].id == key
    notes = " ".join(result.action.assumptions)
    assert all(w not in notes for w in ("Not made", "Not used", "Print it 2 times"))
