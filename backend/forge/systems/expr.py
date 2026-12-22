"""Arithmetic over references to other parts' values: `motor.shaft_diameter + 0.2`.

An expression is parsed with `ast` and walked by hand. Only numbers, references of the form
`part.name`, `+ - * /`, unary minus and `min`, `max`, `abs`, `mod` are accepted; anything else is refused
with a sentence. Nothing is ever passed to `eval`.
"""
from __future__ import annotations

import ast
import math
from typing import Any, Callable

FUNCS: dict[str, Callable[..., float]] = {"min": min, "max": max, "abs": abs, "mod": lambda a, b: a % b}
ARITY = {"abs": 1, "mod": 2}      # the others take one value or more
MAX_LEN = 200


class ExprError(ValueError):
    """The expression is not allowed or can't be evaluated; the message is for the user."""


def _parse(text: str) -> ast.expr:
    if not isinstance(text, str) or not text.strip():
        raise ExprError("The expression is empty.")
    if len(text) > MAX_LEN:
        raise ExprError(f"The expression is longer than {MAX_LEN} characters.")
    try:
        return ast.parse(text.strip(), mode="eval").body
    except SyntaxError:
        raise ExprError(f"'{text}' is not an expression FORGE can read.") from None


def _ref(node: ast.AST) -> str | None:
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f"{node.value.id}.{node.attr}"
    return None


def _walk(node: ast.AST, get: Callable[[str], Any] | None, found: set[str]) -> Any:
    ref = _ref(node)
    if ref is not None:
        found.add(ref)
        return get(ref) if get else 0.0
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float, str)):
            raise ExprError("Only numbers, text values and references like motor.shaft_diameter are allowed.")
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _num(_walk(node.operand, get, found))
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
        a, b = _num(_walk(node.left, get, found)), _num(_walk(node.right, get, found))
        if isinstance(node.op, ast.Add):
            return a + b
        if isinstance(node.op, ast.Sub):
            return a - b
        if isinstance(node.op, ast.Mult):
            return a * b
        if b == 0:
            if get is None:
                return 0.0
            raise ExprError("The expression divides by zero.")
        return a / b
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCS and not node.keywords:
        args = [_num(_walk(a, get, found)) for a in node.args]
        if not args or len(args) != ARITY.get(node.func.id, len(args)):
            raise ExprError(f"{node.func.id}() has the wrong number of values.")
        if get is None:          # only looking for references: the values are placeholders
            return 0.0
        if node.func.id == "mod" and args[1] == 0:
            raise ExprError("The expression divides by zero (mod).")
        return FUNCS[node.func.id](*args)
    if isinstance(node, ast.Name):
        raise ExprError(f"'{node.id}' is not a reference: write part.parameter, for example motor.shaft_diameter.")
    raise ExprError("Only numbers, references, + - * /, min, max, abs and mod are allowed.")


def _num(v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ExprError(f"'{v}' is not a number, so it can't be used in arithmetic.")
    return _finite(float(v))


def _finite(v: Any) -> Any:
    if isinstance(v, float) and not math.isfinite(v):
        raise ExprError("The expression's numbers are too large: the result is not a finite number.")
    return v


def refs(text: str) -> set[str]:
    """Every `part.name` the expression reads. Raises ExprError when it isn't allowed."""
    found: set[str] = set()
    _walk(_parse(text), None, found)
    return found


def evaluate(text: str, get: Callable[[str], Any]) -> Any:
    """The expression's value; `get("part.name")` supplies each reference. A lone reference or
    text constant passes its value through unchanged, so an enum can follow another part's."""
    return _finite(_walk(_parse(text), get, set()))
