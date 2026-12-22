"""The buttons under an open everyday object: each is a sentence FORGE reads, and what it makes is valid."""
import pytest

from forge import everyday as E
from forge.ai import RuleInterpreter
from forge.engine import build_components

R = RuleInterpreter()


@pytest.mark.parametrize("rid", list(E.RECIPES))
def test_every_suggestion_does_what_it_says(rid):
    spec = R.interpret(E.RECIPES[rid].example, None).spec
    tries = E.panel(spec)["try"]
    assert 2 <= len(tries) <= 4 and len(set(tries)) == len(tries), tries
    for text in tries:
        r = R.interpret(text, spec)
        if text.startswith("Will it hold"):
            assert r.action.action == "simulate" and r.action.load_n == pytest.approx(19.62), (text, r.action.explanation)
            continue
        assert r.action.action == "modify" and r.spec and r.spec != spec, (text, r.action.explanation)
        new = E.recipe_of(r.spec)
        assert new and new[0].id == rid, text
        if text.startswith("Make it in"):
            assert r.spec["material"] == text.split()[-1].lower()
        elif text == "Make it say HI":
            assert any(f.get("text") == "HI" for f in r.spec["features"])
        elif rid in ("domino", "ice_cube_tray"):
            assert new[1] == {**E.panel(spec)["values"], text.split()[0].lower(): float(text.split()[-1])}
        elif not text.startswith("Make it"):                # "Peg length 30 mm": the size by its own name
            key = next(q["name"] for q in E.panel(spec)["params"] if text.startswith(q["label"]))
            assert new[1][key] == float(text.split()[-2]) != E.panel(spec)["values"][key]
        else:
            step = float(text.split()[2])
            assert any(abs(abs(new[1][k] - v) - step) < 1e-6 for k, v in E.panel(spec)["values"].items()), (text, new[1])
        assert build_components(r.spec)[1][0].shape.isValid(), text


def test_a_drawn_custom_part_keeps_the_usual_suggestions():
    assert E.panel(R.interpret("a 40 x 20 x 10 mm block", None).spec) is None


def test_an_object_drawn_facing_away_is_first_seen_from_its_front():
    from forge.everyday import FRONT, RECIPES, _spec, panel
    for key, recipe in RECIPES.items():
        assert panel(_spec(recipe, recipe.defaults(), "pla")[1])["view"] == FRONT.get(key)
    assert FRONT["phone_stand"][0] < 0        # its lip and screen are at −X
