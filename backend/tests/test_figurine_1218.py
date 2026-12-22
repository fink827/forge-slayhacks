"""A figurine, figure, statue or statuette of something FORGE makes is that thing; other uses of the words are left alone."""
import pytest

from forge import ai
from forge.everyday import recipe_of

R = ai.RuleInterpreter()


@pytest.mark.parametrize("text,key", [
    ("a person figure", "person"), ("a person figurine", "person"), ("a figurine of a person", "person"),
    ("a figure of a person", "person"), ("a stick figure", "person"), ("a dog figurine", "dog"), ("a dog figure", "dog"),
    ("a figurine of a dog", "dog"), ("a bear statuette", "bear"), ("a small elephant figurine", "elephant"),
    ("a snowman figurine", "snowman"), ("a 60 mm dog figurine", "dog"),
])
def test_a_figurine_of_an_object_is_the_object(text, key):
    res = R.interpret(text, None)
    assert res.spec and res.action.action == "create", text
    assert recipe_of(res.spec)[0].id == key


@pytest.mark.parametrize("text", ["an action figure", "a figure 8 knot", "a figure eight", "a statue of liberty"])
def test_other_figures_are_not_read_as_an_object(text):
    res = R.interpret(text, None)
    assert res.spec is None


def test_figure_out_is_not_a_figurine():
    res = R.interpret("help me figure out a bracket", None)
    assert res.spec and res.spec["template"] == "bracket"


def test_size_is_kept():
    res = R.interpret("a 60 mm dog figurine", None)
    assert recipe_of(res.spec)[1]["height"] == pytest.approx(60, abs=.01)


@pytest.mark.parametrize("text", ["a small fidget spinner", "a fidget spinner please", "a simple fidget spinner", "3d print a fidget spinner",
                                  "can you make a fidget spinner", "a fidget spinner for my desk", "a cute fidget spinner"])
def test_a_fidget_spinner_in_other_words_is_still_the_spinner_body(text):
    res = R.interpret(text, None)
    assert res.spec and recipe_of(res.spec)[0].id == "fidget_spinner", text


@pytest.mark.parametrize("text", ["a fidget spinner with a motor", "a yo-yo with a motor", "a fidget spinner with LEDs", "a light-up yo-yo"])
def test_a_powered_spinner_or_yoyo_is_not_built_without_its_power(text):
    assert R.interpret(text, None).spec is None, text
