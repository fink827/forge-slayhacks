"""Check the fifth batch of everyday objects as requested, built, exported and read back."""
import json
import math
import random
from pathlib import Path

import pytest

from forge import everyday as ev
from forge.ai import RuleInterpreter
from forge.engine import build_components, build_design, export_bytes
from forge.everyday_home import TEALIGHT
from forge.everyday_models5 import _MIRROR, _WALLET, FIGS5, ID1, MODELS5, SPAN, USEFUL5, WAY, _can_level, _frame_sizes, _shade_wall, can_holds_ml

READER = RuleInterpreter()
OWN = dict(MODELS5)

# Which side of the box each size is measured along (x, y or z).
SIDE = dict(height="z", length="x", width="x", diameter="x")
AXIS = {r.id: {r.sizes[0].name: SIDE[r.sizes[0].name]} for r in FIGS5}
AXIS.update(watering_can=dict(height="z"), lamp_shade=dict(diameter="x"), clock=dict(diameter="x"))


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


def _faces(shape, kind):
    return [f for f in shape.Faces() if f.geomType() == kind]


def _cylinders(shape):
    return [f.BoundingBox() for f in _faces(shape, "CYLINDER")]


def _level(shape):
    """The heights of the flat faces that face straight up or down."""
    return sorted({round(f.Center().z, 3) for f in _faces(shape, "PLANE") if abs(f.normalAt().z) > .999})


def exact(spec):
    """The built solid without a mesh: a face's box is then that of the face itself, not of its triangles."""
    return build_components(spec)[1][0].shape.copy(mesh=False)


def measure(key, shape):
    """The sizes of the object as the solid really has them."""
    shape = shape.copy(mesh=False)
    b = shape.copy(mesh=False).BoundingBox()
    box = dict(x=b.xlen, y=b.ylen, z=b.zlen)
    out = {name: box[axis] for name, axis in AXIS.get(key, {}).items()}
    if key == "clock":
        out["hole"] = min(c.xlen for c in _cylinders(shape) if abs(c.zlen - 4) < .01)         # the bore through the 4 mm face
    if key == "mirror_frame":
        levels = _level(shape)                                                                 # the bed, the recess's floor, the back
        assert len(levels) == 3 and levels[1] == pytest.approx(_MIRROR["front"])
        out["depth"] = levels[2] - levels[1]
        recess = [c for c in _cylinders(shape) if abs(c.zmin - levels[1]) < .01 and abs(c.zmax - levels[2]) < .01 and abs(c.xmin + c.xmax) < .01 and abs(c.ymin + c.ymax) < .01]
        out["mirror"] = min(c.xlen for c in recess) - _MIRROR["room"]                          # the recess is the mirror and the room round it
    if key == "wallet":
        levels = _level(shape)                                                                 # the bed, the pocket's floor and ceiling, the top
        assert len(levels) == 4 and levels[1] == pytest.approx(_WALLET["face"]) and levels[3] - levels[2] == pytest.approx(_WALLET["face"])
        out["pocket"] = levels[2] - levels[1]
    return out


@pytest.mark.parametrize("key", OWN)
def test_object(key):
    recipe = OWN[key]
    assert ev.recipe_of(ask(recipe.example)) == (recipe, recipe.defaults(), [])
    for p in samples(recipe):
        _, spec = ev._spec(recipe, p, "pla")
        assert len(spec["features"]) <= 23                                         # one feature stays free, so that "add a 5 mm hole" works
        assert ev.recipe_of(spec) == (recipe, p, [])
        shape = build_components(spec)[1][0].shape
        assert shape.isValid() and len(shape.Solids()) == 1, p
        assert shape.copy(mesh=False).BoundingBox().zmin == pytest.approx(0, abs=.001), p          # it stands on the bed
        measured = measure(key, shape)
        assert set(measured) == set(p), (key, measured)
        assert measured == pytest.approx(p, abs=.001), key
        report = export_bytes(spec, "stl")[1]
        assert report["ok"] and report["watertight"], (p, report)


@pytest.mark.parametrize("key", OWN)
def test_walls_at_the_smallest_and_the_largest_of_every_size(key):
    recipe = OWN[key]
    for size in recipe.sizes:
        for value in (size.lo, size.hi):
            analysis = build_design(ev._spec(recipe, {**recipe.defaults(), size.name: value}, "pla")[1])["analysis"]
            wall = analysis["wall_thickness"]
            assert wall["min"] >= 1.2 and wall["p05"] >= 1.2, (key, size.name, value, wall["min"], wall["p05"])
            status = {c["id"]: c["status"] for c in analysis["checks"]}
            assert "fail" not in status.values() and {k for k, v in status.items() if v == "warn"} <= {"orientation"}, (key, size.name, value, status)


@pytest.mark.parametrize("text,key", [
    ("a rose", "rose"), ("a red rose", "rose"), ("a rose flower", "rose"), ("make me a rose", "rose"), ("a model rose", "rose"), ("a rose with a stem", "rose"),
    ("a watering can", "watering_can"), ("a small watering can", "watering_can"), ("a desk plant watering can", "watering_can"), ("a watering can with a spout", "watering_can"),
    ("a tea light shade", "lamp_shade"), ("a tea light cover", "lamp_shade"), ("a tealight lamp shade", "lamp_shade"), ("a candle cover", "lamp_shade"), ("a lantern", "lamp_shade"),
    ("a clock", "clock"), ("a wall clock", "clock"), ("a kitchen clock", "clock"),
    ("a mirror frame", "mirror_frame"), ("a round mirror frame", "mirror_frame"), ("a sunburst mirror frame", "mirror_frame"), ("a frame for a round mirror", "mirror_frame"),
    ("a frame for my mirror", "mirror_frame"),
    ("an ornament", "ornament"), ("a teardrop ornament", "ornament"), ("a drop ornament", "ornament"),
    ("a pencil", "pencil"), ("a big pencil", "pencil"), ("a giant pencil", "pencil"), ("a model pencil", "pencil"),
    ("a wallet", "wallet"), ("a card wallet", "wallet"), ("a slim wallet", "wallet"), ("a slim card wallet", "wallet"), ("a card sleeve", "wallet"),
    # names FORGE had already: each still gives what it gave
    ("a lamp shade", "lampshade"), ("a lampshade", "lampshade"), ("a clock face", "clock_face"), ("a clock dial", "clock_face"), ("a christmas ornament", "bauble"),
    ("a hanging ornament", "bauble"), ("a tree ornament", "bauble"), ("a bauble", "bauble"), ("a hammer ornament", "hammer_charm"), ("a flower", "flower"),
    ("a pencil holder", "pen_holder"), ("a pencil cup", "pen_holder"), ("a card holder", "card_holder"), ("a credit card holder", "card_holder"),
    ("a picture frame", "photo_frame"), ("a tea light holder", "tea_light_holder"), ("a jack o lantern", "pumpkin"), ("a money clip", "money_clip"),
])
def test_alias(text, key):
    assert ev.recipe_of(ask(text))[0].id == key


def test_typed_sizes():
    assert ev.recipe_of(ask("a rose 120 mm tall"))[1] == dict(height=120)
    assert ev.recipe_of(ask("a watering can 90 mm tall"))[1] == dict(height=90)
    assert ev.recipe_of(ask("a tea light shade 100 mm wide"))[1] == dict(diameter=100)
    assert ev.recipe_of(ask("a wall clock 180 mm across with an 8 mm centre hole"))[1] == dict(diameter=180, hole=8)
    assert ev.recipe_of(ask("a clock for a 10 mm shaft"))[1] == dict(diameter=200, hole=10)
    assert ev.recipe_of(ask("a frame for a 100 mm mirror"))[1] == dict(mirror=100, depth=4)
    assert ev.recipe_of(ask("a mirror frame for a 60 mm mirror with a 3 mm deep recess"))[1] == dict(mirror=60, depth=3)
    assert ev.recipe_of(ask("an ornament 100 mm tall"))[1] == dict(height=100)
    assert ev.recipe_of(ask("a giant pencil 200 mm tall"))[1] == dict(height=200)
    assert ev.recipe_of(ask("a wallet with a 6 mm pocket"))[1] == dict(pocket=6)
    assert ask("a pencil 7 mm tall") is None and ask("a watering can 400 mm tall") is None           # a real pencil, a garden can: outside the range


# What each phrase gave before the fifth batch of figures: none of these may change.
UNCHANGED = json.loads((Path(__file__).parent / "data/models5_unchanged.json").read_text())


@pytest.mark.parametrize("text,answer", UNCHANGED)
def test_other_phrases_unchanged(text, answer):
    spec = ask(text)
    assert (None if spec is None else [spec["template"], spec["name"]]) == answer


def test_the_phrases_next_to_the_new_names_are_all_checked():
    asked = {t for t, _ in UNCHANGED}
    for text in ("a rose gear", "a compass rose", "a watering can holder", "a can", "a lamp shade", "a lamp", "a tea light holder", "a jack o lantern", "a clock face",
                 "a clock gear", "a clock hand", "a working clock", "a picture frame", "a mirror bracket", "a mirror", "a christmas ornament", "a hammer ornament",
                 "a garden ornament", "a pencil holder", "a pencil case", "a pencil sharpener", "a card holder", "a wallet holder", "a leather wallet", "a money clip"):
        assert text in asked, text


@pytest.mark.parametrize("text", ["a mirror", "a lamp", "a working clock", "a cuckoo clock", "a clock hand", "a garden ornament", "a pencil case", "a pencil sharpener",
                                  "a leather wallet", "a wallet chain", "a compass rose", "a rose that blooms", "a paper lantern"])
def test_what_is_still_not_made(text):
    result = READER.interpret(text, None, [])
    assert result.spec is None and result.action.action in ("unsupported", "clarify")


def test_a_lantern_is_said_to_be_read_as_the_shade():
    result = READER.interpret("a lantern", None, [])
    assert ev.recipe_of(result.spec)[0].id == "lamp_shade" and "shade that stands over an LED tea light" in " ".join(result.action.assumptions)
    plain = READER.interpret("a tea light shade", None, [])
    assert "Read it as a shade" not in " ".join(plain.action.assumptions)


def _built(text):
    return exact(ask(text))


def test_the_wallet_takes_an_id_1_card():
    """ISO/IEC 7810 ID-1 is 85.60 mm by 53.98 mm: the pocket is that and a little room, open at one end, inside walls no thinner than 1.6 mm."""
    assert ID1 == (85.60, 53.98)
    for pocket in (2.0, 4.0, 10.0):
        shape = exact(ev._spec(OWN["wallet"], dict(pocket=pocket), "pla")[1])
        b = shape.copy(mesh=False).BoundingBox()
        floor = [f for f in _faces(shape, "PLANE") if f.normalAt().z > .999 and abs(f.Center().z - _WALLET["face"]) < .001]
        assert len(floor) == 1
        inside = floor[0].BoundingBox()
        assert inside.ylen == pytest.approx(ID1[1] + _WALLET["room_w"]) and .3 <= inside.ylen - ID1[1] <= 1                  # the card's width and a little room
        assert inside.xmax == pytest.approx(b.xmax) and inside.xlen == pytest.approx(ID1[0] + _WALLET["room_l"])              # open at one end; the card goes in whole
        assert inside.xmin - b.xmin == pytest.approx(_WALLET["end"]) and (b.ylen - inside.ylen)/2 == pytest.approx(_WALLET["side"])
        assert b.zlen == pytest.approx(pocket + 2*_WALLET["face"]) and min(_WALLET["face"], _WALLET["side"], _WALLET["end"]) >= 1.6
    notes = " ".join(OWN["wallet"].notes(OWN["wallet"].defaults(), "pla"))
    assert "85.60 × 53.98 mm" in notes and "ISO/IEC 7810" in notes and "measure your stack" in notes and "does not shield" in notes


def test_the_watering_can_is_hollow_open_and_holds_what_it_says():
    recipe = OWN["watering_can"]
    for height in (70.0, 100.0, 120.0):
        p = dict(height=height)
        spec = ev._spec(recipe, p, "pla")[1]
        shape = exact(spec)
        b = shape.copy(mesh=False).BoundingBox()
        floor = [f for f in _faces(shape, "PLANE") if f.normalAt().z > .999 and abs(f.Center().z - 2.4) < .001]
        assert len(floor) == 1                                                                             # a floor inside, 2.4 mm up
        rim = [f for f in _faces(shape, "PLANE") if f.normalAt().z > .999 and abs(f.Center().z - height) < .001]
        assert len(rim) == 1 and len(rim[0].innerWires()) == 1                                             # the top is a ring: open
        mouth = [f for f in _faces(shape, "PLANE") if f.normalAt().z > .999 and abs(f.Center().z - _can_level(height)) < .001]
        assert len(mouth) == 1 and len(mouth[0].innerWires()) == 1 and mouth[0].Center().x > .8*height     # the spout's mouth is a level ring, out in front
        assert b.xmax > .9*height and b.xmin < -.6*height                                                  # the spout in front, the handle behind
        # the water it holds to the spout's mouth: what the hollowing takes out of the solid, less the part above the mouth, against the figure in the notes
        cavity = build_components({**spec, "features": spec["features"][:4]})[1][0].shape.Volume() - build_components({**spec, "features": spec["features"][:5]})[1][0].shape.Volume()
        at_mouth, at_top = .36*height - .08*_can_level(height) - 2.4, .36*height - .08*height - 2.4
        above = math.pi*(height - _can_level(height))*(at_mouth**2 + at_mouth*at_top + at_top**2)/3
        assert (cavity - above)/1000 == pytest.approx(can_holds_ml(p), rel=.005)
    notes = " ".join(recipe.notes(recipe.defaults(), "pla"))
    assert "about 250 ml" in notes and "not measured" in notes and "has not tested" in notes and "No sprinkler" in notes


def test_the_shade_goes_over_a_tea_light_and_says_what_it_is_not():
    recipe = OWN["lamp_shade"]
    for size in (recipe.sizes[0].lo, recipe.sizes[0].default, recipe.sizes[0].hi):
        shape = exact(ev._spec(recipe, dict(diameter=size), "pla")[1])
        b = shape.copy(mesh=False).BoundingBox()
        assert 2*_shade_wall(size)[2] > TEALIGHT["d"] + 10 and 2*_shade_wall(size)[3] > TEALIGHT["d"]*.5 and b.zlen > 2*TEALIGHT["h"]     # it goes over the light with room
        base = [f for f in _faces(shape, "PLANE") if f.normalAt().z < -.999 and abs(f.Center().z) < .001]
        assert len(base) == 1 and len(base[0].innerWires()) == 1                                    # open underneath: it stands on a ring
        assert base[0].Area() == pytest.approx(math.pi*((size/2)**2 - _shade_wall(size)[2]**2), rel=1e-4)
        sides = sum(1 for f in _faces(shape, "PLANE") if abs(f.normalAt().z) < .5)
        ends = sum(1 for f in _faces(shape, "PLANE") if .5 < abs(f.normalAt().z) < .999)
        assert (sides, ends) == (24, 24)                                                            # twelve slots, each with two flat sides and two ends square to the wall
    notes = " ".join(recipe.notes(recipe.defaults(), "pla"))
    assert "LED tea light" in notes and "never a flame" in notes and "no fitter" in notes and "Wikipedia" in notes and "38 mm" in notes


def test_the_clock_has_twelve_marks_and_a_hole_you_choose():
    shape = _built("a wall clock")
    top = max(round(f.Center().z, 3) for f in _faces(shape, "PLANE") if f.normalAt().z > .999)
    assert top == 8                                                                                # the rim stands highest
    marks = [f for f in _faces(shape, "PLANE") if f.normalAt().z > .999 and abs(f.Center().z - 6.2) < .001]
    assert len(marks) == 12
    long_ = sorted(marks, key=lambda f: -f.Area())[:4]
    assert sorted(round(math.degrees(math.atan2(f.Center().y, f.Center().x))) % 360 for f in long_) == [0, 90, 180, 270]      # the long ones at 12, 3, 6 and 9
    assert min(c.xlen for c in _cylinders(_built("a clock with a 12 mm centre hole")) if abs(c.zlen - 4) < .01) == pytest.approx(12, abs=.01)
    notes = " ".join(OWN["clock"].notes(OWN["clock"].defaults(), "pla"))
    assert "measure your movement's shaft" in notes and "no standard size" in notes and "Not a working clock" in notes
    assert "not a standard" in OWN["clock"].size("hole").why


def test_the_mirror_frame_has_a_recess_a_lip_rays_and_a_hole():
    recipe = OWN["mirror_frame"]
    for mirror in (40.0, 80.0, 110.0):
        shape = exact(ev._spec(recipe, dict(mirror=mirror, depth=4), "pla")[1])
        b = shape.copy(mesh=False).BoundingBox()
        front = [f for f in _faces(shape, "PLANE") if f.normalAt().z < -.999 and abs(f.Center().z) < .001]
        assert len(front) == 1 and len(front[0].innerWires()) == 2                                   # the opening, and the hanging hole that comes through the front
        through = sorted(c.xlen for c in _cylinders(shape) if abs(c.zmin) < .02 and abs(c.zmax - 7) < .02 and c.xlen < 5)       # a face's box may be that of its mesh
        assert through == pytest.approx([4], abs=.01)                                                       # a 4 mm hole through the ring
        opening = [c.xlen for c in _cylinders(shape) if abs(c.zmin) < .02 and abs(c.zmax - _MIRROR["front"]) < .02 and abs(c.xmin + c.xmax) < .05]
        assert opening == pytest.approx([mirror - 2*_MIRROR["lip"]], abs=.01)                               # the front covers 3 mm of the mirror's edge: it cannot fall through
        assert b.xlen > 2*_frame_sizes(dict(mirror=mirror))[1] + 20 and b.xlen <= 220                # the rays stand well out of the ring, and it fits a 220 mm bed
        ends = [f for f in _faces(shape, "PLANE") if abs(f.normalAt().z) < .001 and math.hypot(f.Center().x, f.Center().y) > _frame_sizes(dict(mirror=mirror))[1] + 5
                and abs(f.normalAt().x*f.Center().x + f.normalAt().y*f.Center().y) > .999*math.hypot(f.Center().x, f.Center().y)]
        assert len(ends) == 20                                                                       # twenty rays, each with a flat end
    notes = " ".join(recipe.notes(recipe.defaults(), "pla"))
    assert "not included" in notes and "glue or mounting tape" in notes and "Measure your mirror" in notes and "has not checked" in notes


def test_the_figures_have_what_makes_them_what_they_are():
    rose = _built("a rose")
    b = rose.copy(mesh=False).BoundingBox()
    lips = [f for f in _faces(rose, "PLANE") if f.normalAt().z > .999 and f.Center().z > 85]
    assert {88.0, 94.0, 97.5, 100.0} <= {round(f.Center().z, 2) for f in lips}    # the lips of the petals at three heights, round a bud that is higher still
    assert b.xlen > .5*b.zlen and b.ylen < b.xlen                                 # two leaves stand out to the sides, past the bloom
    foot = [f for f in _faces(rose, "PLANE") if f.normalAt().z < -.999 and abs(f.Center().z) < .001]
    assert len(foot) == 1 and foot[0].BoundingBox().xlen >= .28*b.zlen            # one round foot to stand on
    ornament = _built("an ornament")
    eye = [c for c in _cylinders(ornament) if c.zmin > .8*80 and abs(c.xlen - c.zlen) < .01]
    assert len(eye) == 1 and eye[0].xlen == pytest.approx(.084*80, abs=.01) and (eye[0].zmin + eye[0].zmax)/2 == pytest.approx(.91*80, abs=.01)     # a ring on top with a hole through it
    assert ornament.copy(mesh=False).BoundingBox().zmax == pytest.approx(80) and eye[0].zmax < 80 - 3                                # and the ring closes over the hole
    pencil = _built("a pencil")
    flats = [f for f in _faces(pencil, "PLANE") if abs(f.normalAt().z) < .001]
    assert len(flats) == 6                                                        # six flats
    tip = max(_faces(pencil, "PLANE"), key=lambda f: f.Center().z)
    assert tip.Center().z == pytest.approx(150) and tip.BoundingBox().xlen == pytest.approx(.026*150)      # a point, blunt enough to print


def test_every_new_object_is_listed():
    from forge.routes.everyday import GROUPS
    listed = [i for _, ids in GROUPS for i in ids.split()]
    assert set(OWN) <= set(listed) and len(listed) == len(set(listed))
    assert set(OWN) == {"rose", "watering_can", "lamp_shade", "clock", "mirror_frame", "ornament", "pencil", "wallet"}


def test_notes_say_what_it_is_not_and_claim_nothing():
    for key, r in OWN.items():
        notes = " ".join(r.notes(r.defaults(), "pla"))
        low = notes.lower()
        assert any(w in low for w in (" not ", " no ", "nothing", "does not", "cannot", "nobody")), key
        assert not any(w in low for w in ("food safe", "strong enough", "guaranteed", "safe for", "will hold", "fits any", "watertight", "waterproof")), key
        assert r.printing and r.example.split()[0] in ("a", "an"), key


def test_the_tables_name_only_objects_of_this_batch():
    assert set(SPAN) <= {r.id for r in FIGS5} and set(WAY) == set(OWN) and {r.id for r in (*FIGS5, *USEFUL5)} == set(OWN)


def test_an_added_hole_still_fits():
    """Each recipe leaves a feature free: “add a 5 mm hole” on the built part is taken, not refused for want of room.
    The shade, the mirror frame and the clock are already open in the middle, where the hole would go: there FORGE says so, which is not a refusal for want of room."""
    for key, recipe in OWN.items():
        spec = ask(recipe.example)
        assert len(spec["features"]) <= 23, key
        result = READER.interpret("add a 5 mm hole", spec, [])
        if key in ("lamp_shade", "mirror_frame", "clock"):
            assert result.spec is None and "would remove no material" in result.action.explanation, (key, result.action.explanation)
        else:
            assert result.spec is not None and len(result.spec["features"]) == len(spec["features"]) + 1, (key, result.action.explanation)
