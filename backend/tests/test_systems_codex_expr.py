"""Expression discovery and evaluation must report user-facing arithmetic errors."""

import pytest

from forge.systems import expr


def test_modulo_finds_both_references_and_evaluates_signed_input():
    text = "mod(-gear.teeth, pair.pitch)"
    assert expr.refs(text) == {"gear.teeth", "pair.pitch"}
    # With a positive divisor, -19 = (-10)*2 + 1, so the remainder is 1.
    assert expr.evaluate(text, {"gear.teeth": 19, "pair.pitch": 2}.__getitem__) == 1


def test_modulo_by_zero_is_an_expression_error():
    with pytest.raises(expr.ExprError, match="zero"):
        expr.evaluate("mod(19, pair.pitch)", {"pair.pitch": 0}.__getitem__)


@pytest.mark.parametrize("text", ["mod(19)", "mod(19, 2, 1)"])
def test_modulo_rejects_the_wrong_arity_during_reference_discovery(text):
    with pytest.raises(expr.ExprError, match="wrong number"):
        expr.refs(text)
