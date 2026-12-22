"""Check the fifth batch of everyday objects as requested, built, exported and read back."""
import random

import pytest

from forge import everyday as ev
from forge.ai import RuleInterpreter
from forge.engine import build_components, build_design, export_bytes
from forge.everyday_useful5 import USEFUL5

READER = RuleInterpreter()
OWN = dict(USEFUL5)

def ask(text):
    return READER.interpret(text, None, []).spec


def samples(recipe):
    yield recipe.defaults()
    for size in recipe.sizes:
        for value in (size.lo, size.hi):
            yield {**recipe.defaults(), size.name: value}
    rng = random.Random(recipe.id)
    for _ in range(2):
        yield {s.name: round(rng.uniform(s.lo, s.hi), 3) if s.unit != "pcs" else float(rng.randint(int(s.lo), int(s.hi)))
               for s in recipe.sizes}


def measure(key, shape):
    b = shape.copy(mesh=False).BoundingBox()
    if key == "tube_squeezer":
        top = next(f for f in shape.Faces() if f.geomType() == "PLANE" and f.normalAt().z > .99)
        return dict(width=top.innerWires()[0].BoundingBox().xlen)
    if key == "guitar_hanger":
        arms = [f for f in shape.Faces() if f.geomType() == "PLANE" and abs(f.normalAt().x) > .99 and f.Center().z > 20]
        return dict(gap=2*min(abs(f.Center().x) for f in arms))
    if key == "hat_stand":
        return dict(height=b.zlen)
    if key == "router_mount":
        floor = next(f for f in shape.Faces() if f.geomType() == "PLANE" and abs(f.Center().z-6) < .01)
        return dict(width=floor.BoundingBox().xlen-4, depth=floor.BoundingBox().ylen-4)
    if key == "cat_toy":
        return dict(diameter=b.xlen)
    return dict(length=b.xlen)


@pytest.mark.parametrize("key", OWN)
def test_object(key):
    recipe = OWN[key]
    assert ev.recipe_of(ask(recipe.example)) == (recipe, recipe.defaults(), [])
    for p in samples(recipe):
        _, spec = ev._spec(recipe, p, "pla")
        assert len(spec["features"]) <= 24
        assert ev.recipe_of(spec) == (recipe, p, [])
        shape = build_components(spec)[1][0].shape
        assert shape.isValid() and len(shape.Solids()) == 1, p
        assert measure(key, shape) == pytest.approx(p, abs=.001), (key, p)
        wall = build_design(spec)["analysis"]["wall_thickness"]
        assert wall["min"] >= 1.2 and wall["p05"] >= 1.2, (p, wall)
        report = export_bytes(spec, "stl")[1]
        assert report["ok"] and report["watertight"], (p, report)


@pytest.mark.parametrize("text,key", [
    ("a clip to keep a bag of chips closed", "chip_clip"), ("a chip clip", "chip_clip"), ("a bag clip", "chip_clip"),
    ("a tube squeezer", "tube_squeezer"), ("a toothpaste squeezer", "tube_squeezer"),
    ("a hanger for my guitar", "guitar_hanger"), ("a guitar hanger", "guitar_hanger"), ("a guitar wall mount", "guitar_hanger"),
    ("a hat stand", "hat_stand"), ("a wall mount for my router", "router_mount"), ("a router wall mount", "router_mount"),
    ("a carabiner", "carabiner_clip"), ("a backpack clip", "carabiner_clip"), ("a bottle opener", "bottle_opener"), ("a cat toy", "cat_toy"),
])
def test_alias(text, key):
    assert ev.recipe_of(ask(text))[0].id == key


def test_typed_sizes():
    assert ev.recipe_of(ask("a router wall mount 180 mm wide and 95 mm deep"))[1] == dict(width=180, depth=95)
    assert ev.recipe_of(ask("a chip clip 125 mm long"))[1] == dict(length=125)
    assert ev.recipe_of(ask("a guitar hanger with a 55 mm gap"))[1] == dict(gap=55)
    assert ev.recipe_of(ask("a hat stand 200 mm tall"))[1] == dict(height=200)


@pytest.mark.parametrize("text,key", [
    ("a guitar", "guitar"), ("a guitar pick", "guitar_pick"), ("a hat", "hat"), ("a hat hook", "wall_hook"),
    ("a paper clip", "paper_clip"), ("a cable clip", "cable_clip"), ("a bottle cap", "bottle_cap"), ("a cat face", "cat_face"),
])
def test_mechanical_phrases_unchanged(text, key):
    assert ev.recipe_of(ask(text))[0].id == key


def test_every_new_object_is_listed():
    from forge.routes.everyday import GROUPS
    listed = {i for _, ids in GROUPS for i in ids.split()}
    assert set(OWN) <= listed


def test_printing_notes_and_not_claims():
    notes = {k: " ".join(r.notes(r.defaults())).lower() for k, r in OWN.items()}
    assert "not for climbing or any load bearing a person" in notes["carabiner_clip"]
    assert "plastic alone does not open caps" in notes["bottle_opener"]
    assert "#8 wood screws" in notes["guitar_hanger"] and "wall anchors" in notes["guitar_hanger"]
    assert all(r.printing and notes[k] for k, r in OWN.items())
