"""Hearts, stars, cups and other simple shapes asked for by name (night of 17 December 2026)."""
import itertools
import math

import pytest

from forge import ai
from forge import everyday as E
from forge import everyday_more, everyday_shapes
from forge.engine import build_components, build_design, export_bytes

R = ai.RuleInterpreter()
SHAPES = {**everyday_shapes.SHAPES, **everyday_more.THINGS}


def ask(text, current=None):
    return R.interpret(text, current, [])


def made(text, current=None):
    r = ask(text, current)
    assert r.spec and not r.errors and r.action.action == ("modify" if current else "create"), (text, r.action.explanation, r.errors)
    got = E.recipe_of(r.spec)
    assert got, (text, r.spec["name"])
    return r, got[0].id, got[1]


@pytest.mark.parametrize("id_", SHAPES)
def test_each_shape_builds_clean_from_its_own_example(id_):
    recipe = SHAPES[id_]
    r, got, sizes = made(recipe.example)
    assert got == id_ and sizes == pytest.approx(recipe.defaults(), abs=0.01)
    checks = build_design(r.spec)["analysis"]["checks"]
    assert len(checks) >= 3 and not [c for c in checks if c["status"] == "fail"], (id_, checks)
    warned = {c["id"] for c in checks if c["status"] == "warn"}
    assert warned <= ({"orientation"} if id_ in ("christmas_tree", "mushroom", "ball", "bauble", "egg", "house", "chess_bishop", "chess_queen", "chess_king", "spoon", "egg_cup", "dinner_plate", "yoyo", "flying_disc", "golf_tee", "chopstick") else set()), (id_, checks)      # an overhang, said in the part's own words too


@pytest.mark.parametrize("id_", SHAPES)
def test_each_shape_builds_at_its_smallest_and_largest_sizes(id_):
    recipe = SHAPES[id_]
    for corner in [tuple(s.default for s in recipe.sizes), *itertools.product(*((s.lo, s.hi) for s in recipe.sizes))]:
        p = dict(zip((s.name for s in recipe.sizes), corner))
        if recipe.limits(p):
            continue
        features = recipe.build(p)
        assert recipe.read(features) == pytest.approx(p, abs=0.02), (id_, p)
        spec = {**ask(recipe.example).spec, "features": features}
        d = build_design(spec)["analysis"]
        shape = build_components(spec)[1][0].shape
        assert shape.isValid() and len(shape.Solids()) == 1, (id_, p)
        for kind in ("step", "stl"):
            report = export_bytes(spec, kind)[1]
            assert report["ok"], (id_, p, report)              # the files people print: read back, closed, the same volume
        assert d["totals"]["volume_mm3"] > 0 and not [c for c in d["checks"] if c["status"] == "fail"], (id_, p, d["checks"])


@pytest.mark.parametrize("text,id_,sizes", [
    ("a heart", "heart", {}), ("make me a heart 80 mm wide", "heart", dict(width=80)), ("heart keychain", "heart_charm", {}),
    ("a star shaped ornament", "star_charm", {}), ("a star", "star", {}), ("a snowflake ornament", "snowflake_charm", {}), ("a snowman 10 cm tall", "snowman", dict(height=100)),
    ("a christmas tree for my desk", "christmas_tree", {}), ("a rocket ship", "rocket", {}), ("a trophy", "trophy", {}), ("a coffee mug", "mug", {}),
    ("a cup with a handle", "mug", {}), ("a cup", "cup", {}), ("shot glass", "cup", dict(diameter=46, height=58)), ("a tray for my keys", "tray", {}),
    ("a jewelry tray 200 mm long", "tray", dict(length=200)), ("a bookmark", "bookmark", {}), ("a ball 30 mm", "ball", dict(diameter=30)), ("a cone", "cone", {}),
    ("a plastic spoon", "spoon", {}), ("a beard comb", "comb", {}), ("a floating shelf 200 mm long", "wall_shelf", dict(length=200)), ("a 20 cm ruler", "ruler", dict(length=200)),
    ("a yo-yo", "yoyo", {}), ("a yo yo", "yoyo", {}), ("a frisbee for my dog", "flying_disc", {}), ("a medal", "medal", {}), ("gold medal", "medal", {}), ("a coin", "coin", {}),
    ("a button for my shirt", "button", {}), ("a wine glass", "goblet", {}), ("a golf tee", "golf_tee", {}), ("a golf ball marker", "coin", {}), ("an earbud wrap", "cord_winder", {}), ("a pair of chopsticks", "chopstick", {}), ("a solid cube", "cube", {}), ("tic tac toe", "game_board", {}), ("a jewelry stand", "ring_holder", {}), ("an egg cup", "egg_cup", {}), ("a plate for food", "dinner_plate", {}),
    ("a tv remote holder", "remote_holder", {}), ("a business card holder", "card_holder", {}), ("harry potter wand", "wand", {}), ("a toothpick holder", "toothpick_holder", {}),
    ("a pyramid", "pyramid", {}), ("a cube 30 mm", "cube", dict(edge=30)), ("cube", "cube", {}), ("an easter egg", "egg", {}), ("a christmas ornament", "bauble", {}),
    ("tree ornament", "bauble", {}), ("a house", "house", {}), ("a castle 100 mm tall", "castle", dict(height=100)), ("a crown", "crown", {}), ("a ghost", "ghost", {}),
    ("a chess king", "chess_king", {}), ("a rook", "chess_rook", {}), ("a chess queen", "chess_queen", {}), ("a checkers piece", "checker", {}), ("a hexagon", "hexagon", {}),
    ("a picture frame", "photo_frame", {}), ("a 5x7 picture frame", "photo_frame", dict(length=177.8, width=127)), ("a ring dish", "tray", {}), ("a mushroom", "mushroom", {}), ("a hook that sticks to the wall with tape", "adhesive_hook", {}), ("a sticky hook", "adhesive_hook", {}),
])
def test_what_people_type_makes_it(text, id_, sizes):
    _, got, p = made(text)
    assert got == id_ and all(p[k] == pytest.approx(v, abs=0.1) for k, v in sizes.items()), (got, p)


@pytest.mark.parametrize("text", ["a star wars ship", "rocket league", "a cup holder", "a cup lid", "a mug rack", "a heart rate monitor", "a tree house", "a tray table",
                                  "a star cookie cutter", "a heart shaped box", "a push button", "a shelf bracket", "a license plate", "a coin sorter", "a plane", "airpod case", "iphone 15 pro case", "a bird house", "a chess knight", "a tooth crown", "a castle nut", "a knife block", "a hair clip", "a glasses case", "a soccer ball", "a suction cup",
                                  "a christmas tree stand", "a ball bearing", "a ball joint", "an ice cream cone holder"])
def test_a_longer_name_is_not_one_of_these(text):
    r = ask(text)
    got = E.recipe_of(r.spec) if r.spec and r.spec["template"] == "custom" else None
    assert not got or got[0].id not in SHAPES, (text, got[0].id)
    assert r.spec is None or r.spec["template"] != "custom" or r.spec["features"], text      # and never a plain block


@pytest.mark.parametrize("size,inside", [(5, 15.7), (7.5, 17.7), (8, 18.1), (10, 19.7)])
@pytest.mark.parametrize("text", ["a ring size {}", "a size {} ring"])
def test_a_us_ring_size(text, size, inside):
    r, got, p = made(text.format(size))
    assert got == "ring" and p["inside"] == pytest.approx(inside, abs=0.05) == pytest.approx((2.55 * size + 36.5) / math.pi, abs=0.06)
    assert any(f"US ring size {size:g} is" in a for a in r.action.assumptions)
    assert "Not used" not in " ".join(r.action.assumptions)


def test_a_star_has_five_points_of_the_same_size():
    spec = made("a star 100 mm wide")[0].spec
    big = 100 / everyday_shapes.STAR_SPAN / everyday_shapes.BLUNT
    sharp = 5 * big * (everyday_shapes.INNER * big) * math.sin(math.radians(36))        # ten triangles
    volume = build_design(spec)["analysis"]["totals"]["volume_mm3"]
    cut = 5 * (big * (1 - everyday_shapes.BLUNT)) ** 2 * math.sin(math.radians(36)) / 2 / (1 - math.cos(math.radians(36)) / 2)   # five blunted ends, as triangles
    assert volume / 5 == pytest.approx(sharp - cut, rel=0.004) and volume < sharp * 5


@pytest.mark.parametrize("id_", SHAPES)
def test_each_shape_can_be_made_bigger(id_):
    first = made(SHAPES[id_].example)[0].spec
    r, got, p = made("make it bigger", first)
    assert got == id_ and any(v > SHAPES[id_].defaults()[k] for k, v in p.items())
    assert any(c in r.action.explanation for c in ("→", "from"))


def test_a_dog_tag_asks_for_the_name_and_takes_it():
    assert ask("a dog tag for my dog").spec is None and "name" in ask("a dog tag for my dog").action.explanation
    assert made("a dog tag for max")[1] == "name_tag"
    assert made('a dog tag that says MAX')[1] == "name_tag"


@pytest.mark.parametrize("text,words", [("the letter M", "M"), ("my initials MF", "MF"), ("make me a letter a", "A")])
def test_initials_stand_on_a_plate(text, words):
    r = ask(text)
    assert r.action.action == "create" and [f["text"] for f in r.spec["features"] if f["op"] == "text"] == [words]
    assert "The letters stand on a plate" in r.action.assumptions[0]
