"""One-piece figures, silhouettes, charms and everyday tools."""
import itertools
import random

import pytest

from forge import everyday as ev, everyday_words
from forge.ai import RuleInterpreter
from forge.engine import build_components, build_design, export_bytes
from forge.everyday_toys import FIGURES     # the figures, and the toys added to them

READER = RuleInterpreter()


def ask(text):
    return READER.interpret(text, None, [])


@pytest.mark.parametrize("key", FIGURES)
def test_example(key):
    recipe = FIGURES[key]
    result = ask(recipe.example)
    assert result.spec and not result.errors, (result.action.explanation, result.errors)
    got, sizes, tail = ev.recipe_of(result.spec)
    assert got == recipe and sizes == recipe.defaults() and not tail
    checks = build_design(result.spec)["analysis"]["checks"]
    assert checks and not [c for c in checks if c["status"] == "fail"]


def samples(recipe):
    rng = random.Random(recipe.id)
    yield recipe.defaults()
    for vals in itertools.product(*[(s.lo, s.hi) for s in recipe.sizes]):
        yield dict(zip((s.name for s in recipe.sizes), vals))
    for _ in range(5):
        yield {s.name: rng.randint(s.lo, s.hi) if s.unit == "pcs" else round(rng.uniform(s.lo, s.hi), 3)
               for s in recipe.sizes}


@pytest.mark.parametrize("key", FIGURES)
def test_solid_and_exports(key):
    recipe = FIGURES[key]
    for p in samples(recipe):
        features, spec = ev._spec(recipe, p, "pla")
        assert len(features) <= 24
        assert recipe.read(features) == pytest.approx(p, abs=.001)
        assert ev.recipe_of(spec) == (recipe, p, []), p
        shape = build_components(spec)[1][0].shape
        assert shape.isValid() and len(shape.Solids()) == 1, p
        b = shape.copy(mesh=False).BoundingBox()      # with a mesh already made, the box is the mesh's: a few µm larger
        dimensions = dict(width=b.xlen, thickness=b.zlen, height=b.zlen, length=b.xlen, diameter=b.xlen)
        if key in ("rolling_pin", "drinking_straw", "dumbbell"):
            dimensions["length"] = b.zlen
        if key in ("garden_marker", "cake_topper"):
            dimensions["length"] = b.ylen
        if key in ("fridge_magnet", "cup"):
            dimensions["height"] = b.ylen
        if key == "birdhouse":
            dimensions["width"] = b.xlen - 24
        if key == "candlestick":
            del dimensions["diameter"]          # the candle's
        if key == "jar_lid":
            dimensions["inside"] = b.xlen - 6
        if key == "hole_plug":
            dimensions["diameter"] = b.xlen - 8
        for field, value in p.items():
            if field in dimensions:
                assert dimensions[field] == pytest.approx(value, abs=.001), (field, p)
        for fmt in ("stl", "step"):
            report = export_bytes(spec, fmt)[1]
            assert report["ok"], (fmt, p, report)


@pytest.mark.parametrize("text,key", [
    ("a cat", "cat_face"), ("a kitty", "cat_face"), ("a peace sign", "peace_symbol"),
    ("a keychain shaped like a cat", "cat_face_charm"), ("a lightning bolt", "lightning_bolt"),
    ("a car", "toy_car"), ("a race car", "toy_car"), ("a ship", "boat"), ("a doll table", "toy_table"),
    ("a ball with a belt", "belt_ball"), ("a tower block", "tower_block"), ("a plate stand", "book_stand"),
    ("a popcorn bucket", "open_bin"), ("a trash can", "open_bin"), ("a moon", "crescent_moon"), ("a robot", "robot_figure"),
    ("a toy robot", "robot_figure"), ("a train", "train_engine"), ("a rubber duck", "duck"), ("a teddy bear", "bear"), ("a rabbit", "bunny"),
    ("a puppy", "dog"), ("a dollhouse table", "toy_table"), ("a plant label", "garden_marker"), ("a cookbook stand", "book_stand"),
    ("a soccer ball", "sports_ball"), ("a bucket", "open_bin"), ("a spaceship", "rocket"), ("an airplane", "plane"), ("the eiffel tower", "tower"),
    ("a ring for my girlfriend size 7", "ring"), ("a smiley", "smiley"), ("a tortoise", "turtle"), ("a cake topper that says hi", "cake_topper"), ("the number 7", "sign"),
    ("a candle stick", "candlestick"), ("a necklace", "pendant"), ("a bird house", "birdhouse"),
])
def test_aliases(text, key):
    assert ev.recipe_of(ask(text).spec)[0].id == key


def test_fit_dimensions_and_missing_shape():
    assert ev.recipe_of(ask("a lid for a jar 70 mm wide").spec)[1]["inside"] == 70
    assert ev.recipe_of(ask("a lid for a jar 85 mm wide").spec)[1]["inside"] == 85
    assert ev.recipe_of(ask("a plug for a 20 mm hole").spec)[1]["diameter"] == 20
    assert ev.recipe_of(ask("a plug for a 23 mm hole").spec)[1]["diameter"] == 23
    assert "shape was not made" in " ".join(ask("a keychain shaped like a violin").action.assumptions)


@pytest.mark.parametrize("text,previous", [
    ("a car phone holder", None), ("a boat hook", None), ("a train track", None), ("a cat collar", None),
    ("a fish tank", None), ("a table leg", None), ("a chair foot", "furniture_foot"), ("a book end", "bookend"),
    ("a watch strap", None), ("a cross dowel", "custom"), ("an arrow key", None), ("a flower pot", "plant_pot"),
    ("lid of my box", "enclosure"), ("a sword", None), ("a dog collar", None), ("a dog bowl", "bowl"), ("a dog tag", None), ("a dog bone", "dog_bone"),
    ("a bear trap", None), ("a robot arm", None), ("a robot wheel", "wheel"), ("a train track piece", None), ("a moon lamp", None), ("a magnet", None),
    ("a robot vacuum", None), ("a candle holder", "tea_light_holder"), ("a chair leg cap 25 mm", "leg_cap"), ("a robot base", None),
    ("a leash for my rabbit", None), ("a robot that does homework", None), ("a heart shaped locket", None), ("a saddle for a horse and a car", None), ("a football stand", None), ("a golf ball marker", "coin"), ("a tower fan", None), ("a tree stand", None), ("a sun hat", None), ("an apple watch stand", "watch_stand"), ("a pokeball", None), ("a jenga block", None),
])
def test_other_subjects(text, previous):
    spec = ask(text).spec
    made = ev.recipe_of(spec)
    assert (made[0].id if made else spec and spec["template"]) == previous


@pytest.mark.parametrize("key", sorted(FIGURES.keys() & everyday_words.FACES.keys()))
def test_raised_letters(key):
    words = "basil" if key == "garden_marker" else "HI"
    result = ask(FIGURES[key].example + " that says " + words)
    recipe, _, tail = ev.recipe_of(result.spec)
    assert recipe.id == key and tail[0]["text"] == words
    shape = build_components(result.spec)[1][0].shape
    assert shape.isValid() and len(shape.Solids()) == 1


def test_a_surprise_is_one_of_the_fun_things_and_says_so():
    for text in ("surprise me", "make me something cool", "your choice"):
        r = ask(text)
        assert ev.recipe_of(r.spec)[0].id in ev.FUN and "picked at random" in r.action.assumptions[0]
    assert all(key in ev.RECIPES for key in ev.FUN)
    assert ask("idk").spec is None
    desk = ask("something for my desk")              # a purpose without an object: one fitting object, picked at random, and it says so
    assert ev.recipe_of(desk.spec)[0].id not in ev.FUN and "picked at random" in desk.action.assumptions[0]
