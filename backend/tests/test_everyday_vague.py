"""Requests that name no object, only a place, a purpose or a person, get one fitting object and are told FORGE chose it."""
import pytest

from forge import everyday as E, everyday_vague as V
from forge.ai import RuleInterpreter

R = RuleInterpreter()


@pytest.mark.parametrize("text,one_of", [
    ("something for my desk", "phone_stand"), ("make me something cool for my desk", "phone_stand"), ("a desk accessory", "phone_stand"), ("something useful for the kitchen", "coaster"),
    ("a gift for my mom", "heart"), ("a birthday present for my best friend", "heart"), ("something for my girlfriend", "heart"), ("a toy for my little brother", "toy_car"), ("a toy", "toy_car"),
    ("can you make me a cute toy please", "toy_car"), ("a decoration", "owl"), ("an animal", "duck"), ("something for my room", "wall_hook"), ("something for my plants", "plant_pot"), ("I'm bored", "castle"),
    ("anything you want", "castle"), ("whatever you like", "castle"), ("something for the wall", "wall_hook"), ("something to play with", "toy_car"), ("a cool thing for my desk", "phone_stand"), ("a gift", "heart"),
])
def test_one_fitting_object_is_made_and_said_to_be_chosen(text, one_of):
    r = R.interpret(text, None)
    what, ids = V.idea(text)
    assert one_of in ids and r.action.action == "create" and not r.errors
    assert E.recipe_of(r.spec)[0].id in ids and "picked at random" in r.action.assumptions[0]


@pytest.mark.parametrize("text", [
    "something for my desk that holds 5 kg", "a toy with wheels", "a toy box", "a gift box", "a present", "something to hold my phone", "something for my bike", "hello", "hi", "test", "a gear for a toy",
    "a thing for my desk with two hooks", "a bracket for my desk", "something for my 20 mm pipe", "a game controller stand", "an animal cage", "a desk", "a kitchen hook", "something strong", "a part", "what is a toy?",
    "a toy car", "a figure skate", "a decoration hook", "a coupling for my motor", "something for my car", "a machine part for my dad", "something", "idk", "I don't know", "anything",
])
def test_a_request_that_says_more_keeps_its_answer(text):
    assert V.idea(text) is None


def test_every_object_that_may_be_picked_exists_and_builds():
    from forge.engine import build_components
    for _, _, _, ids in V.IDEAS:
        for i in ids.split():
            made = R.interpret(E.RECIPES[i].example, None)
            assert E.recipe_of(made.spec)[0].id == i, i
    assert build_components(R.interpret("a gift for my dad", None).spec)[1][0].shape.isValid()


def test_with_a_part_open_nothing_is_replaced():
    spec = R.interpret("a coaster", None).spec
    for text in ("whatever you like", "something for my desk", "a toy"):
        r = R.interpret(text, spec)
        assert r.spec is None or E.recipe_of(r.spec)[0].id == "coaster", text
