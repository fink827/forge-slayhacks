"""Check the fourth batch of everyday objects as requested, built, exported and read back."""
import json
import random
from pathlib import Path

import pytest

from forge import everyday as ev
from forge.ai import RuleInterpreter
from forge.engine import build_components, export_bytes
from forge.everyday_models4 import FIGS, FLATS4, MODELS4, SPAN, THINGS, WAY

READER = RuleInterpreter()
OWN = dict(MODELS4)

# Which side of the box each size is measured along (x, y or z).
SIDE = dict(height="z", length="x", width="x", diameter="x")
AXIS = {r.id: {r.sizes[0].name: SIDE[r.sizes[0].name]} for r in (*FIGS, *THINGS)}
AXIS.update(question_mark=dict(length="x"), exclamation_mark=dict(length="x"), earring=dict(length="x", thickness="z"),     # their height lies along X
           
            trivet=dict(diameter="x"), spatula=dict(length="x"), bird_feeder=dict(width="x"))
AXIS.update({r.id: dict(width="x", thickness="z") for r in FLATS4})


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


def _cylinders(shape):
    return [f.BoundingBox() for f in shape.Faces() if f.geomType() == "CYLINDER"]


def measure(key, shape):
    """The sizes of the object as the solid really has them."""
    b = shape.copy(mesh=False).BoundingBox()
    box = dict(x=b.xlen, y=b.ylen, z=b.zlen)
    out = {name: box[axis] for name, axis in AXIS.get(key, {}).items()}
    if key == "menorah":
        out["candle"] = min(c.xlen for c in _cylinders(shape) if abs(c.zlen - 14) < .01)
    return out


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
        assert shape.BoundingBox().zmin == pytest.approx(0, abs=.001), p          # it stands on the bed
        measured = measure(key, shape)
        assert set(measured) == set(p), (key, measured)
        assert measured == pytest.approx(p, abs=.001), key
        report = export_bytes(spec, "stl")[1]
        assert report["ok"] and report["watertight"], (p, report)


@pytest.mark.parametrize("text,key", [
    ("a dragon", "dragon"), ("a toy dragon", "dragon"), ("can you make me a little dragon", "dragon"), ("a bird", "bird"), ("a robin", "bird"),
    ("a monster", "monster"), ("a silly monster", "monster"), ("a person", "person"), ("a little guy", "person"), ("a knight", "knight"),
    ("a knight in armour", "knight"), ("a ninja", "ninja"), ("a reindeer", "reindeer"), ("a deer", "reindeer"), ("santa", "santa"),
    ("a santa claus", "santa"), ("father christmas", "santa"), ("a garden gnome", "garden_gnome"), ("a gnome", "garden_gnome"),
    ("a pirate ship", "pirate_ship"), ("a sailing ship", "pirate_ship"), ("a submarine", "submarine"), ("a planet", "planet"), ("a moon", "crescent_moon"),
    ("a chair", "chair"), ("a table", "table"), ("a bed", "bed"), ("a couch", "couch"), ("a sofa", "couch"), ("a piano", "piano"),
    ("a drum", "drum"), ("a snare drum", "drum"), ("a trumpet", "trumpet"), ("a hat", "hat"), ("a brimmed hat", "hat"), ("a shoe", "shoe"),
    ("a sneaker", "shoe"), ("a toilet", "toilet"), ("a volcano", "volcano"), ("a lighthouse", "lighthouse"), ("a treasure chest", "treasure_chest"),
    ("a pineapple", "pineapple"), ("an avocado", "avocado"), ("half an avocado", "avocado"), ("an atom", "atom"),
    ("a dna helix", "dna_helix"), ("dna", "dna_helix"), ("a double helix", "dna_helix"), ("poop", "poop_swirl"), ("a poop emoji", "poop_swirl"),
    ("a bike", "bike"), ("a bicycle", "bike"), ("a foot", "foot"), ("a footprint", "foot"), ("a foot keychain", "foot_charm"),
    ("a thumbs up", "thumbs_up"), ("a thumbs up keychain", "thumbs_up_charm"), ("a hammer", "hammer"), ("a claw hammer", "hammer"),
    ("a hammer ornament", "hammer_charm"), ("a question mark", "question_mark"), ("an exclamation mark", "exclamation_mark"),
    ("an exclamation point", "exclamation_mark"), ("an earring", "earring"), ("earrings", "earring"), ("a pair of earrings", "earring"),
    ("a menorah", "menorah"), ("a hanukkah menorah", "menorah"), ("a hanukkiah", "menorah"), ("a trivet", "trivet"), ("a spatula", "spatula"),
    ("a bird feeder", "bird_feeder"), ("a bird feeder tray", "bird_feeder"),
    # names FORGE had already, and names it now also reads as those
    ("a toy chair", "toy_chair"), ("a doll's table", "toy_table"), ("a top hat", "top_hat"), ("a witch hat", "witch_hat"), ("a ship", "boat"),
    ("a planet with a ring", "saturn"), ("a christmas ornament", "bauble"), ("a puzzle piece", "puzzle_piece"), ("a puzzle", "puzzle_piece"),
    ("a jigsaw puzzle", "puzzle_piece"), ("a chess pawn", "chess_pawn"), ("a pawn", "chess_pawn"), ("a chess piece", "chess_pawn"),
    ("a chess king", "chess_king"), ("a king chess piece", "chess_king"), ("a bird house", "birdhouse"), ("a golf tee", "golf_tee"),
    ("a monster truck", "truck"), ("a furniture foot", "furniture_foot"), ("a foot for my desk", "furniture_foot"),
])
def test_alias(text, key):
    assert ev.recipe_of(ask(text))[0].id == key


def test_typed_sizes():
    assert ev.recipe_of(ask("a dragon 120 mm tall"))[1] == dict(height=120)
    assert ev.recipe_of(ask("a pirate ship 150 mm long"))[1] == dict(length=150)
    assert ev.recipe_of(ask("a couch 120 mm wide"))[1] == dict(width=120)
    assert ev.recipe_of(ask("a menorah for 12 mm candles"))[1] == dict(candle=12)
    assert ev.recipe_of(ask("a menorah with candle diameter 9 mm"))[1] == dict(candle=9)
    assert ev.recipe_of(ask("a trivet 180 mm across"))[1] == dict(diameter=180)
    assert ev.recipe_of(ask("an earring 50 mm tall and 2 mm thick"))[1] == dict(length=50, thickness=2)                # its height, lying along X
    assert ev.recipe_of(ask("a bird feeder 160 mm wide"))[1] == dict(width=160)
    assert ask("a table 600 mm wide") is None                 # a model, and the request is for furniture: outside its range


# What each phrase gave before the fourth batch of figures: the fifth useful set adds three formerly unsupported requests.
UNCHANGED = json.loads((Path(__file__).parent / "data/models4_unchanged.json").read_text())


@pytest.mark.parametrize("text,answer", UNCHANGED)
def test_mechanical_phrases_unchanged(text, answer):
    spec = ask(text)
    assert (None if spec is None else [spec["template"], spec["name"]]) == answer


@pytest.mark.parametrize("text,name", [("a rose", "Rose"), ("an ornament", "Drop ornament"), ("a wallet", "Card wallet")])
def test_three_refusals_of_that_list_are_built_since_the_fifth_batch(text, name):
    """Changed on purpose (forge/everyday_models5.py, tests/test_everyday_models5.py): "a rose", "an ornament" and "a wallet" were in
    data/models4_unchanged.json as refused, and people asked for them. They are no longer in that file; this says what they give now."""
    assert text not in {t for t, _ in UNCHANGED} and ask(text)["name"] == name


def test_the_briefs_mechanical_phrases_are_all_checked():
    asked = {t for t, _ in UNCHANGED}
    # "a hat rail" was on the brief's list; the release made it a key rack on purpose (test_a_hat_rail_is_the_key_rack below)
    for text in ("a tank bracket", "a water tank", "a shoe rack", "a table leg", "table top bracket", "a bed frame bracket", "a piano hinge",
                 "brake drum", "cable drum", "drum pulley", "hammer drill stand", "hammer holder", "a golf club holder", "anchor plate", "a planet gear",
                 "planetary gear", "planet carrier", "a trumpet stand", "a chair leg cap", "a foot for my desk", "adjustable foot", "a rubber foot",
                 "bike mount", "bike hook", "bird spikes", "a chess board", "a person counter", "skeleton gear", "a treasure chest hinge", "an atom mount",
                 "toilet paper holder", "toilet roll holder", "axe handle", "spatula holder"):
        assert text in asked, text


@pytest.mark.parametrize("text", ["a tank", "an army tank", "a skeleton", "an axe", "a golf club", "a leather wallet", "a locking carabiner mechanism", "a wind chime", "a can lid opener",
                                  "a can opener", "a key", "a stamp", "a volcano that erupts", "a chess knight", "a dragon that flies", "a working piano"])
def test_what_is_still_not_made(text):
    result = READER.interpret(text, None, [])
    assert result.spec is None and result.action.action in ("unsupported", "clarify")


def test_a_chess_set_names_the_pieces_there_are():
    result = READER.interpret("a chess set", None, [])
    assert result.spec is None and result.action.action == "clarify"
    said = result.action.explanation
    assert all(w in said for w in ("pawn", "rook", "bishop", "queen", "king", "no knight"))


def test_another_name_is_said():
    for text, key, word in (("a puzzle", "puzzle_piece", "one puzzle piece"), ("a chess piece", "chess_pawn", "as a pawn")):
        result = READER.interpret(text, None, [])
        assert ev.recipe_of(result.spec)[0].id == key
        assert word in " ".join(result.action.assumptions)
    plain = READER.interpret("a puzzle piece", None, [])
    assert "Read “puzzle”" not in " ".join(plain.action.assumptions)


def _faces(shape, kind):
    return [f for f in shape.Faces() if f.geomType() == kind]


def test_the_menorah_has_nine_cups_and_the_middle_one_is_higher():
    recipe = OWN["menorah"]
    for candle in (8.0, 10.0, 14.0):
        shape = build_components(ev._spec(recipe, dict(candle=candle), "pla")[1])[1][0].shape
        sockets = [f.BoundingBox() for f in _faces(shape, "CYLINDER") if abs(f.BoundingBox().zlen - 14) < .01 and abs(f.BoundingBox().xlen - candle) < .01]
        assert len(sockets) == 9
        tops = sorted(round(b.zmax, 3) for b in sockets)
        assert tops[:8] == [tops[0]]*8 and tops[8] == pytest.approx(tops[0] + 1.3*(candle + 9))                 # eight level, the ninth higher
        assert tops[8] - tops[0] >= .12*shape.BoundingBox().zlen                                         # clearly: at least 12 % of the whole height
        middle = max(sockets, key=lambda b: b.zmax)
        assert (middle.xmin + middle.xmax)/2 == pytest.approx(0, abs=.001)
        xs = sorted(round((b.xmin + b.xmax)/2, 3) for b in sockets)
        assert xs == pytest.approx([(candle + 9)*k for k in range(-4, 5)])
    notes = " ".join(recipe.notes(recipe.defaults(), "pla"))
    assert "LED candles" in notes and "burn" in notes and "168 mm wide" in notes


def test_what_the_useful_things_say_they_have():
    trivet = build_components(ask("a trivet"))[1][0].shape
    top = max(_faces(trivet, "PLANE"), key=lambda f: f.Center().z)
    assert len(top.innerWires()) == 5                                   # five slots
    notes = " ".join(OWN["trivet"].notes(OWN["trivet"].defaults(), "pla"))
    assert "Warning" in notes and "60 °C" in notes and "checked no temperature" in notes
    feeder = build_components(ask("a bird feeder"))[1][0].shape
    floor = [f for f in _faces(feeder, "PLANE") if abs(f.normalAt().z) > .99 and abs(f.Center().z - 3) < .01 and f.Area() > 1000]
    assert len(floor) == 1 and len(floor[0].innerWires()) == 5          # five drain holes in the floor
    posts = [c for c in _cylinders(feeder) if abs(c.ylen - 4) < .01 and abs(c.zlen - 4) < .01]
    assert len(posts) == 4                                              # a cord hole through each corner post
    earring = build_components(ask("an earring"))[1][0].shape
    assert min(c.xlen for c in _cylinders(earring)) == pytest.approx(2.0)
    assert "print two" in " ".join(OWN["earring"].notes(OWN["earring"].defaults(), "pla"))
    spatula = " ".join(OWN["spatula"].notes(OWN["spatula"].defaults(), "pla"))
    assert "Not for hot pans or hot food" in spatula


def test_the_dragon_has_wings_and_a_tail_and_stands():
    shape = build_components(ask("a dragon"))[1][0].shape
    b = shape.BoundingBox()
    assert b.ylen > .9*b.zlen and b.xmin < -.55*b.zlen                  # the wings spread; the tail lies behind
    feet = [f for f in _faces(shape, "PLANE") if abs(f.normalAt().z) > .99 and f.Center().z < .01]
    assert len(feet) >= 3


def test_every_new_object_is_listed():
    from forge.routes.everyday import GROUPS
    listed = [i for _, ids in GROUPS for i in ids.split()]
    assert set(OWN) <= set(listed) and len(listed) == len(set(listed))


def test_notes_say_what_it_is_not_and_claim_nothing():
    for key, r in OWN.items():
        notes = " ".join(r.notes(r.defaults(), "pla"))
        low = notes.lower()
        assert any(w in low for w in (" not ", " no ", "nothing", "does not", "cannot", "nobody")), key
        assert not any(w in low for w in ("food safe", "strong enough", "guaranteed", "safe for", "will hold", "fits any")), key
        assert r.printing and r.example.split()[0] in ("a", "an"), key


def test_the_tables_name_only_objects_of_this_batch():
    assert set(SPAN) <= {r.id for r in (*FIGS, *THINGS)} and set(WAY) <= set(OWN)


@pytest.mark.parametrize("text", ["a dragon", "a model dragon", "a toy dragon", "make me a model dragon"])
def test_a_model_dragon_is_the_dragon(text):
    r = RuleInterpreter().interpret(text, None)
    assert r.spec and r.spec["name"] == "Dragon", r.action.explanation


def test_a_hat_rail_is_the_key_rack():
    """Changed on purpose in the second release of Dec 17 (forge/phrasing.py): FORGE declined it before."""
    assert RuleInterpreter().interpret("a hat rail", None).spec["name"] == "Key rack"
