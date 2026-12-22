"""One line of raised letters on an everyday object with a flat face (night of 17 December 2026)."""
import pytest

from forge import ai
from forge import everyday as E
from forge import everyday_words as W
from forge.engine import build_components, build_design, export_bytes

R = ai.RuleInterpreter()


def ask(text, current=None):
    return R.interpret(text, current, [])


def line(spec):
    return [f for f in spec["features"] if f["op"] == "text"]


@pytest.mark.parametrize("text,rid,words", [
    ("a coaster that says HOME", "coaster", "HOME"), ("a coaster with the word home", "coaster", "home"), ("a heart that says love", "heart", "love"),
    ("a heart with the name Ana on it, 80 mm wide", "heart", "Ana"), ("a heart keychain that says Mia", "heart_charm", "Mia"), ("a star engraved with 2026", "star", "2026"),
    ("a medal with the number 1", "medal", "1"), ("a bookmark that says read more books", "bookmark", "read more books"), ("a guitar pick that says JOE", "guitar_pick", "JOE"),
    ("a cube with the letter A", "cube", "A"), ("a coin that says MF", "coin", "MF"), ('a hexagon that says "hi there"', "hexagon", "hi there"), ("a coaster that says Matt in PETG", "coaster", "Matt"),
])
def test_the_words_are_on_the_object(text, rid, words):
    r = ask(text)
    assert r.spec and not r.errors, r.action.explanation
    assert E.recipe_of(r.spec)[0].id == rid and [f["text"] for f in line(r.spec)] == [words]
    assert f"with “{words}” in capitals" in r.action.explanation
    said = " ".join(r.action.assumptions)
    assert "No text" not in said and "ignored" not in said and "are not on it" not in said
    b = build_design(r.spec)
    assert not [c for c in b["analysis"]["checks"] if c["status"] == "fail"]
    assert export_bytes(r.spec, "stl")[1]["ok"] and export_bytes(r.spec, "step")[1]["ok"]


@pytest.mark.parametrize("rid", list(W.FACES))
def test_a_line_stands_on_the_face_at_every_size_where_one_is_offered(rid):
    recipe = E.RECIPES[rid]
    sizes = [{s.name: getattr(s, end) for s in recipe.sizes} for end in ("lo", "default", "hi")]
    tried = 0
    for p in sizes:
        if recipe.limits(p):
            continue
        for words in ("A", "ANNA", "BEST DAD EVER"):
            f = W.line(recipe, p, words)
            if f is None:
                continue
            tried += 1
            spec = {**ask(recipe.example).spec, "features": [*recipe.build(p), f]}
            assert build_components(spec)[1][0].shape.isValid(), (p, words)        # the kernel refuses a stroke that is not on the face
    assert tried


def test_the_letters_follow_the_size_and_the_words_can_change():
    first = ask("a coaster that says HOME").spec
    bigger = ask("make it 120 mm across", first).spec
    assert line(bigger)[0]["height"] > line(first)[0]["height"]
    smaller = ask("make it 70 mm across", first).spec
    assert build_components(smaller)[1][0].shape.isValid()
    other = ask("make it say AWAY", bigger).spec
    assert [f["text"] for f in line(other)] == ["AWAY"] and E.recipe_of(other)[1]["diameter"] == 120
    off = ask("remove the text", other).spec
    assert not line(off) and E.recipe_of(off)[1]["diameter"] == 120


@pytest.mark.parametrize("text", ["make it say Ana", "add the name Ana", "put Ana on it", "write “Ana” on it"])
def test_words_can_be_put_on_an_open_object(text):
    r = ask(text, ask("a heart").spec)
    assert r.spec and [f["text"] for f in line(r.spec)] == ["Ana"], r.action.explanation


@pytest.mark.parametrize("text", ["a heart with my name on it", "a coaster with a name", "a star with my initials"])
def test_missing_words_are_asked_for(text):
    r = ask(text)
    assert r.spec is None and r.action.explanation.startswith("What should it say?")


def test_a_line_that_is_too_long_enlarges_the_object_or_is_refused():
    r = ask("a medal that says best dad ever")
    assert E.recipe_of(r.spec)[1]["diameter"] > 50 and any("instead of 50" in a for a in r.action.assumptions)
    no = ask("a coin that says the quick brown fox jumps")
    assert no.spec is None and "too long" in no.action.explanation


@pytest.mark.parametrize("text", ["add a 5 mm hole", "make it 5 mm wider", "put a hole in it", "make it thicker", "will it hold 5 kg?", "make it in PETG"])
def test_other_requests_about_an_open_heart_are_not_words(text):
    r = ask(text, ask("a heart").spec)
    assert not (r.spec and line(r.spec)), r.action.explanation


@pytest.mark.parametrize("text,words", [("house number 42", "42"), ("a house number sign 42", "42"), ("a room number 12b", "12b"), ("a dog tag for max", "max"), ("a luggage tag for Sarah", "Sarah")])
def test_the_number_or_name_is_read_without_says(text, words):
    r = ask(text)
    assert r.spec and [f["text"] for f in line(r.spec)] == [words], r.action.explanation


@pytest.mark.parametrize("text", ["a dog tag for my dog", "a name tag for school", "a luggage tag for travel"])
def test_a_tag_for_something_still_asks_for_the_name(text):
    assert ask(text).spec is None and "What name" in ask(text).action.explanation
