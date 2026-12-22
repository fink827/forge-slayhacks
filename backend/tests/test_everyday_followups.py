"""What people type after the first part: "bigger", "twice as big", "make it hold 5 kg" (review of 16 December 2026)."""
import pytest

from forge import ai
from forge import everyday as E

R = ai.RuleInterpreter()


def sizes(spec):
    return E.recipe_of(spec)[1]


def opened(text):
    return R.interpret(text, None).spec


@pytest.mark.parametrize("message,want", [
    ("bigger", dict(width=87.5, height=112.5)), ("make it twice as big", dict(width=140, height=180)), ("double it", dict(width=140, height=180)),
    ("make it 20% bigger", dict(width=84, height=108)), ("double the height", dict(width=70, height=180)), ("twice as wide", dict(width=140, height=90)),
    ("a bit taller", dict(width=70, height=99)), ("taller", dict(width=70, height=112.5)),
])
def test_a_phone_stand_grows_as_asked(message, want):
    stand = opened("a phone stand")
    before = sizes(stand)
    r = R.interpret(message, stand)
    assert r.spec and not r.errors, r.action.explanation
    now = sizes(r.spec)
    assert {k: now[k] for k in want} == want
    assert now["slot"] == before["slot"] and now["thickness"] == before["thickness"]
    for name, v in now.items():          # every size that changed is in the reply
        if abs(v - before[name]) > 1e-6:
            assert f"{before[name]:g} → {v:g}" in r.action.explanation


def test_a_factor_is_not_read_as_a_quarter():
    r = R.interpret("make it 3 times longer", opened("a wall hook"))
    assert sizes(r.spec)["reach"] == 114
    r = R.interpret("make it 3 times longer", opened("a phone stand"))      # 360 mm is past the limit: nothing is built in its place
    assert r.spec is None and r.errors


def test_a_limit_that_stops_the_change_is_said():
    r = R.interpret("make it twice as big", opened("a vase"))
    assert sizes(r.spec)["height"] == 200 and any("stopped at the limit" in a for a in r.action.assumptions)


@pytest.mark.parametrize("rid", sorted(E.RECIPES))
def test_every_object_answers_the_ordinary_changes_truthfully(rid):
    recipe = E.RECIPES[rid]
    spec = opened({"sign": 'a sign "OPEN"', "name_tag": 'a name tag "Ana"'}.get(rid, recipe.example))
    before = sizes(spec)
    for message in ("bigger", "smaller", "make it twice as big", "half the size", "a bit taller", "make it 3 times longer", "make it hold 5 kg",
                    "make it stronger", "for a tablet", "add my name"):
        r = R.interpret(message, spec)
        assert r.action.action != "optimize", "a sizing run cannot work on this object"
        if r.spec:
            now = sizes(r.spec)
            assert now != before or r.spec["material"] != spec["material"], (message, r.action.explanation)
            for name, v in now.items():
                if abs(v - before[name]) > 1e-6:
                    assert f"{v:g}" in r.action.explanation, (message, name, r.action.explanation)
        else:
            assert r.errors or r.help or len(r.action.explanation) > 20


def test_a_load_is_answered_with_what_can_be_done():
    r = R.interpret("make it hold 5 kg", opened("a wall hook"))
    assert r.spec is None and "will it hold 5 kg?" in r.action.explanation and "a wall hook for 5 kg" in r.action.explanation
    thin = R.interpret("make it thinner", opened("a wall hook that holds 8 kg"))
    assert thin.spec and any("sized for a load" in a for a in thin.action.assumptions)


@pytest.mark.parametrize("message", ["can that hold 5 kg", "would that hold 5 kg?", "will that hold 5 kg", "can this hold 5 kg?", "will it hold 5 kg?"])
@pytest.mark.parametrize("part", ["a wall hook for my coat", "a bracket 60 mm wide"])
def test_a_strength_question_may_say_that(part, message):
    r = R.interpret(message, opened(part))
    assert r.action.action == "simulate" and r.spec is None and r.action.load_n == pytest.approx(49.05, abs=0.01)


@pytest.fixture(scope="module", params=sorted(E.RECIPES))
def part(request):
    rid = request.param
    recipe = E.RECIPES[rid]
    spec = opened({"sign": 'a sign "OPEN"', "name_tag": 'a name tag "Ana"'}.get(rid, recipe.example))
    assert E.recipe_of(spec)[0].id == rid
    return spec


def unchanged(reply):
    assert reply.spec is None and reply.action.explanation.startswith("Nothing was changed"), reply.action.explanation
    return reply.action.explanation.lower()


def test_change_an_existing_hole(part):
    recipe, before, _ = E.recipe_of(part)
    reply = R.interpret("make the hole 6 mm", part)
    size = next((z for z in recipe.sizes if z.name == "hole"), None)
    if size and not size.lo <= 6 <= size.hi:                     # a birdhouse's entrance: 25 to 50 mm
        assert reply.spec is None and f"can be {size.lo:g} to {size.hi:g} mm" in " ".join(reply.errors)
    elif "hole" in before and before["hole"] != 6:
        assert sizes(reply.spec)["hole"] == 6
    else:
        text = unchanged(reply)
        assert all(s.label.lower() in text for s in recipe.sizes)


def test_add_a_hole(part):
    import cadquery as cq

    from forge.engine import build_components, volume

    assert "position" in unchanged(R.interpret("add a 5 mm hole in the corner", part))
    reply = R.interpret("add a 5 mm hole", part)
    solid = build_components(part)[1][0].shape
    drill = cq.Workplane("XY").circle(2.5).extrude(1000, both=True).val()
    if volume(solid.intersect(drill)) < 1e-3:                    # measured: nothing of the part stands there (a funnel, a frame, a belt buckle)
        assert "no material" in unchanged(reply)
    elif len(solid.cut(drill).Solids()) != 1:                    # it would cut a piece loose: the arms of the king's cross, the curtain hook
        assert "couldn't build" in unchanged(reply)
    else:
        hole = reply.spec["features"][-1]
        assert (hole["op"], hole["x"], hole["y"], hole["diameter"]) == ("hole", 0, 0, 5)
        assert volume(build_components(reply.spec)[1][0].shape) < volume(build_components(part)[1][0].shape)


def test_steepness(part):
    before = sizes(part)
    for message in ("steep", "steeper", "less steep", "less steep by 10 degrees", "10 degrees steeper"):
        reply = R.interpret(message, part)
        if "angle" not in before or message == "steep":
            unchanged(reply)
        else:
            assert reply.spec["material"] == part["material"]
            delta = sizes(reply.spec)["angle"] - before["angle"]
            assert delta < 0 if "less" in message else delta > 0
            if "10" in message:
                assert abs(delta) == 10


def test_unfinished_requests(part):
    for message, words in [("bigger and blue", ("blue", "filament", "colour")),
                           ("bigger and add my name", ("name",)), ("wider, lighter and with a logo", ("lighter", "logo"))]:
        reply = R.interpret(message, part)
        if not reply.spec:
            unchanged(reply)
        assert all(w in reply.action.explanation.lower() for w in words), reply.action.explanation
        simple = R.interpret(message.split()[0].strip(","), part)
        assert reply.spec == simple.spec


def test_new_base(part):
    for message in ("make it a cylinder", "a box instead"):
        assert "new design" in unchanged(R.interpret(message, part))


def test_edge_edits(part):
    from forge.engine import build_components

    for message, op in [("add a 1 mm chamfer", "chamfer"), ("round the edges", "fillet")]:
        reply = R.interpret(message, part)
        if reply.spec:
            assert reply.spec["features"][-1]["op"] == op
            assert build_components(reply.spec)[1][0].shape.isValid()
        else:
            text = unchanged(reply)
            assert "build" in text and "kernel" not in text and "brep" not in text


def test_word_amounts(part):
    for words, digits in [("five mm wider", "5 mm wider"), ("half an inch taller", "12.7 mm taller"), ("wider by half", "50% wider")]:
        reply = R.interpret(words, part)
        assert reply.spec == R.interpret(digits, part).spec
        if not reply.spec:
            unchanged(reply)


def test_named_sizes(part):
    before = sizes(part)
    for message, key in [("make the slot wider", "slot"), ("lower the angle", "angle"),
                         ("make the plate longer", "plate"), ("make the tip longer", "tip"), ("make the widget bigger", "widget")]:
        reply = R.interpret(message, part)
        # These name their slot's width "width" (the SD holder also has a slot thickness and count).
        if key == "slot" and E.recipe_of(part)[0].id in {"sd_card_holder", "tube_squeezer"}:
            key = "width"
        if key == "plate" and E.recipe_of(part)[0].id in {"sign", "name_tag"}:
            assert sizes(reply.spec)["width"] > before["width"]
        elif key in before:
            after = sizes(reply.spec)
            assert after[key] < before[key] if key == "angle" else after[key] > before[key]
            assert {k for k in before if before[k] != after[k]} == {key}
        else:
            unchanged(reply)


def test_no_empty_answer_or_reversed_sign(part):
    for message in ("for a 7 inch tablet", "make it -5 mm wider"):
        assert "nothing to change: ." not in unchanged(R.interpret(message, part))
