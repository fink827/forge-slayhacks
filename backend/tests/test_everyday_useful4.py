"""Check the fourth batch of everyday objects as requested, built, exported and read back."""
import random

import pytest

from forge import everyday as ev
from forge.ai import RuleInterpreter
from forge.engine import build_components, export_bytes
from forge.everyday_useful4 import USEFUL4

READER = RuleInterpreter()
OWN = dict(USEFUL4)

# Which side of the box each size is measured along (x, y or z) for the objects whose sizes are overall measures.
AXIS = dict(
    ramp_wedge=dict(length="x", width="y", height="z"), plant_stand=dict(diameter="x"), sand_mold=dict(diameter="x", height="z"),
    luggage_tag=dict(width="x", height="y"), ice_scraper=dict(width="x", thickness="z"), shoe_horn=dict(length="z"),
    back_scratcher=dict(length="x", thickness="z"), paper_clip=dict(length="x"),
    console_stand=dict(width="x"), star_stencil=dict(thickness="z"),
)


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


def _cylinders(shape):
    return [f.BoundingBox() for f in shape.Faces() if f.geomType() == "CYLINDER"]


def _top(shape, z=None):
    faces = [f for f in shape.Faces() if f.geomType() == "PLANE" and f.normalAt().z > .99]
    return [f for f in faces if z is None or abs(f.Center().z - z) < .01]


def measure(key, shape, p):
    """The sizes of the object as the solid really has them."""
    b = shape.copy(mesh=False).BoundingBox()
    box = dict(x=b.xlen, y=b.ylen, z=b.zlen)
    out = {name: box[axis] for name, axis in AXIS.get(key, {}).items()}
    if key == "glasses_holder":
        inner = [f for f in shape.Faces() if f.geomType() == "PLANE" and abs(f.normalAt().x) > .99 and 6 < f.Center().z < 30 and abs(f.Center().x) < b.xlen/2 - 1]
        out["width"] = max(f.Center().x for f in inner) - min(f.Center().x for f in inner)
        back = next(f for f in shape.Faces() if f.geomType() == "PLANE" and f.normalAt().y < -.99 and f.Center().z > 20)
        lip = next(f for f in shape.Faces() if f.geomType() == "PLANE" and f.normalAt().y > .99 and 5 < f.Center().z < 16)
        out["depth"] = back.Center().y - lip.Center().y
    elif key == "console_stand":
        lip = next(f for f in shape.Faces() if f.normalAt().y > .99 and f.Center().z < 10 and f.Center().z > 5)
        lean = next(f for f in shape.Faces() if f.geomType() == "PLANE" and f.normalAt().z > .1 and f.normalAt().y < -.1)
        out["slot"] = lean.BoundingBox().ymin - lip.Center().y
    elif key == "earbud_holder":
        floor = _top(shape, 3)[0]
        fb = floor.BoundingBox()
        out.update(length=fb.xlen, width=fb.ylen, depth=b.zlen - 3)
    elif key == "flashlight_holder":
        out["diameter"] = min(c.xlen for c in _cylinders(shape) if c.zlen > 30)
    elif key == "coin_holder":
        pockets = [c for c in _cylinders(shape) if abs(c.zlen - 40) < .01]
        out.update(diameter=min(c.xlen for c in pockets), pockets=float(len(pockets)))
    elif key == "sd_card_holder":
        floors = _top(shape, 5)
        out.update(slots=float(len(floors)), width=floors[0].BoundingBox().ylen, thickness=floors[0].BoundingBox().xlen)
    elif key == "soap_mold":
        top = max(_top(shape), key=lambda f: f.Center().z)
        inner = top.innerWires()[0].BoundingBox()
        out.update(length=inner.xlen, width=inner.ylen)
    elif key == "bottle_cap":
        out["neck"] = min(c.xlen for c in _cylinders(shape)) - ev.FREE
    elif key == "bubble_wand":
        out.update(ring=b.ylen, handle=b.xlen - b.ylen)
    elif key == "paper_clip":
        out["wire"] = b.zlen/.8
    elif key == "star_stencil":
        hole = max(_top(shape), key=lambda f: f.Center().z).innerWires()[0].BoundingBox()
        out["width"] = hole.xlen
    return out


@pytest.mark.parametrize("key", OWN)
def test_object(key):
    recipe = OWN[key]
    assert ev.recipe_of(ask(recipe.example)) == (recipe, recipe.defaults(), [])
    for p in samples(recipe):
        _, spec = ev._spec(recipe, p, "pla")
        assert ev.recipe_of(spec) == (recipe, p, [])
        shape = build_components(spec)[1][0].shape
        assert shape.isValid() and len(shape.Solids()) == 1, p
        measured = measure(key, shape, p)
        assert measured, key
        assert measured == pytest.approx({k: p[k] for k in measured}, abs=.001), (key, p)
        report = export_bytes(spec, "stl")[1]
        assert report["ok"] and report["watertight"], (p, report)


@pytest.mark.parametrize("text,key", [
    ("a glasses holder", "glasses_holder"), ("glasses stand", "glasses_holder"), ("a sunglasses holder", "glasses_holder"),
    ("game console stand", "console_stand"), ("handheld console stand", "console_stand"), ("nintendo switch stand", "console_stand"),
    ("an earbud case holder", "earbud_holder"), ("airpods holder", "earbud_holder"), ("a flashlight holder", "flashlight_holder"), ("a torch holder", "flashlight_holder"),
    ("a coin holder", "coin_holder"), ("coin rack", "coin_holder"), ("an sd card holder", "sd_card_holder"), ("a memory card holder", "sd_card_holder"),
    ("a ramp", "ramp_wedge"), ("a wedge", "ramp_wedge"), ("a small ramp", "ramp_wedge"),
    ("a star stencil", "star_stencil"), ("a plant stand", "plant_stand"), ("a soap mold", "soap_mold"), ("an ice scraper", "ice_scraper"),
    ("a shoe horn", "shoe_horn"), ("a back scratcher", "back_scratcher"), ("a bubble wand", "bubble_wand"), ("a sand mold", "sand_mold"),
    ("a bottle cap", "bottle_cap"), ("a paper clip", "paper_clip"), ("a luggage tag blank", "luggage_tag"), ("a blank luggage tag", "luggage_tag"),
])
def test_alias(text, key):
    assert ev.recipe_of(ask(text))[0].id == key


def test_typed_sizes():
    assert ev.recipe_of(ask("game console stand with a 25 mm slot"))[1]["slot"] == 25
    assert ev.recipe_of(ask("a flashlight holder for a 40 mm flashlight"))[1] == dict(diameter=40)
    assert ev.recipe_of(ask("a coin holder with 28 mm pockets"))[1] == dict(diameter=28, pockets=5)
    assert ev.recipe_of(ask("an sd card holder with 8 slots"))[1]["slots"] == 8
    assert ev.recipe_of(ask("a bottle cap for a 30 mm bottle"))[1] == dict(neck=30)
    assert ev.recipe_of(ask("a ramp 200 mm long"))[1]["length"] == 200
    assert ev.recipe_of(ask("a star stencil 80 mm wide"))[1]["width"] == 80


# What each phrase gave at the base commit: none of these may change.
UNCHANGED = [
    ('a ramp generator bracket', ('bracket', 'L-Bracket')), ('wedge 40 x 20 x 10', None),
    ('a wedge 40 long 20 thick to nothing', ('custom', 'Custom Part (feature-based)')),
    ('a flashlight mount bracket', ('bracket', 'L-Bracket')), ('a coin cell holder', None), ('a battery holder', ('custom', 'Battery holder')),
    ('an sd card slot cover', None), ('a plant pot', ('custom', 'Plant pot')), ('a plant pot stand bracket', ('bracket', 'L-Bracket')),
    ('a shoe rack', None), ('a mold plate', ('mounting_plate', 'Mounting Plate')), ('a cap for a 25 mm tube', ('custom', 'Leg cap')),
    ('end cap', None), ('tube cap 20 mm', ('custom', 'Leg cap')), ('a clip', None), ('a hose clip', None),
    ('sign that says A', ('custom', 'Sign')), ('a letter holder', ('custom', 'Napkin holder')), ('mail holder', ('custom', 'Napkin holder')),
    ('a luggage tag', None), ('a ramp for a wheelchair', None), ('a memory card case', ('enclosure', 'Electronics Enclosure')),
    ('a door wedge', ('custom', 'Door stop')), ('a glasses frame', ('custom', 'Glasses frame')), ('a hair clip', None), ('a binder clip', None),
]


@pytest.mark.parametrize("text,answer", UNCHANGED)
def test_mechanical_phrases_unchanged(text, answer):
    spec = ask(text)
    assert (None if spec is None else (spec["template"], spec["name"])) == answer


@pytest.mark.parametrize("text,words,tall", [("a letter A 50 mm tall", "A", 50), ("my initials MF 40 mm tall", "MF", 40), ("a 6 cm tall number 7", "7", 60)])
def test_flat_letters_take_their_height(text, words, tall):
    res = READER.interpret(text, None, [])
    texts = [f for f in res.spec["features"] if f["op"] == "text"]
    assert [f["text"] for f in texts] == [words] and texts[0]["height"] == tall
    assert "Loose letters are not made" in " ".join(res.action.assumptions)
    shape = build_components(res.spec)[1][0].shape
    assert shape.isValid() and len(shape.Solids()) == 1


def test_letters_out_of_range_are_asked_about():
    assert ask("a letter A 300 mm tall") is None


def test_the_plain_luggage_tag_still_asks_for_a_name():
    res = READER.interpret("a luggage tag", None, [])
    assert res.spec is None and "name" in res.action.explanation.lower()


def test_every_new_object_is_listed():
    from forge.routes.everyday import GROUPS
    listed = {i for _, ids in GROUPS for i in ids.split()}
    assert set(OWN) <= listed


def test_the_shoe_horn_faces_the_first_view():
    assert ev.panel(ev._spec(OWN["shoe_horn"], OWN["shoe_horn"].defaults(), "pla")[1])["view"] == ev.FRONT["shoe_horn"]


def test_printing_notes_and_not_claims():
    for key, r in OWN.items():
        notes = " ".join(r.notes(r.defaults())).lower()
        assert notes, key
        assert not any(w in notes for w in ("food safe.", "strong enough", "guaranteed")), key


def test_nothing_is_claimed_about_sizes_that_were_not_measured():
    notes = " ".join(OWN[k].notes(OWN[k].defaults())[0] for k in ("sd_card_holder", "coin_holder", "console_stand", "bottle_cap")).lower()
    assert "measure" in notes and "no screw thread" in notes and "not a licensed" in notes


def test_the_depths_in_the_notes_are_the_depths_of_the_solids():
    """Review of release 3: three notes gave the outside height as the depth."""
    for key, depth in (("flashlight_holder", 42), ("bottle_cap", 12)):
        _, spec = ev._spec(ev.RECIPES[key], ev.RECIPES[key].defaults(), "pla")
        prof = next(f for f in spec["features"] if "profile" in f)["profile"]
        assert max(z for _, z in prof) - 3 == depth and f"{depth} mm deep inside" in ev.RECIPES[key].notes(ev.RECIPES[key].defaults(), "pla")[0]
    first, cut = ev._spec(ev.RECIPES["bird_feeder"], ev.RECIPES["bird_feeder"].defaults(), "pla")[1]["features"][:2]
    assert first["sections"][-1]["z"] - cut["sections"][0]["z"] == 19 and "19 mm deep inside" in ev.RECIPES["bird_feeder"].notes({}, "pla")[0]
