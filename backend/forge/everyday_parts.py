"""Pieces the modules of everyday objects share: straight bars, discs, balls, turned figures, flat shapes with or without a hole."""
from __future__ import annotations

import math

from .everyday import FLAT, HEIGHT, SMALL, THICK, Recipe, Size, _hole, _r, _turn

UPRIGHT = "Print upright on its base."
ACROSS = dict(words=("across", "wide", "width", "tall", "high", "height", "long", "big"), more=("wider", "taller", "larger"),
              less=("narrower", "shorter", "smaller"))


def _bar(p0, p1, width: float, height: float, mode: str = "add") -> dict:
    """A straight bar of rectangular section between two points: `width` in the plane, `height` up."""
    return {"op": "sweep", "path": [[_r(a) for a in p0], [_r(a) for a in p1]], "path_type": "polyline", "bend_radius": 0.0,
            "profile": "rect", "width": _r(width), "height": _r(height), "mode": mode}


def _disc(x: float, y: float, r: float, t: float) -> dict:
    d = _turn([(0, 0), (r, 0), (r, t), (0, t)], cx=x)
    d["cy"] = _r(y)
    return d


# ---- heart: a square standing on its corner and a half round on each of its upper sides
_HEART = 1 + 1 / math.sqrt(2)      # width of the heart over the side of that square

def _charm(build, at):
    """The same shape with a 4 mm hole for a ring or a string; `at` gives the hole's place from the sizes."""
    return lambda p: build(p) + [_hole(*at(p), 4)]


def _flat_sizes(default: float, lo: float, hi: float, thick: float):
    return (Size("width", "width", default, lo, hi, **ACROSS), Size("thickness", "thickness", thick, 1.6, 12, **THICK))


# What may follow the name: "a star for my desk", not "a star wars ship" or "a cup lid".
END = r"(?=\s*(?:$|[,.;:!?(]|\d|(?:with|without|that|which|for|about|around|in|of|and|made|to|on|from|like|as|please|pls|big|thick|wide|tall|long|i|my|so)\b))"
HANG = r"key[ -]?(?:chain|ring)s?|charm|pendant|necklace|ornament|decoration|medal"


def _pair(id_: str, name: str, word: str, build, read, at, sizes, note: str = ""):
    """The plain shape, and the one with a hole when the request says what it hangs on."""
    charm = Recipe(id_ + "_charm", name + " charm",
                   rf"\b(?:{word}[ -]?(?:shaped? |shaped )?(?:{HANG})|(?:{HANG}) (?:in the shape of|shaped like|of) (?:an? )?{word})\b",
                   sizes[1], _charm(build, at), read, own="keychain key chain ring charm pendant necklace ornament decoration shape shaped",
                   notes=lambda *_: [(note + " " if note else "") + "A 4 mm hole takes a split ring or a string. " + SMALL],
                   example=f"a {name.lower()} ornament", printing=FLAT)
    plain = Recipe(id_, name, rf"\b(?:{word})\b{END}", sizes[0], build, read, own="shape shaped flat",
                   notes=lambda *_: [(note + " " if note else "") + SMALL], example=f"a {name.lower()}", printing=FLAT)
    return charm, plain


def _figure(id_: str, name: str, subject: str, outline, default: float, lo: float, hi: float, *, own="", note="", printing=UPRIGHT, extra=None, top=0.0):
    """`top` is the whole figure's height in the outline's units, when something stands above the turned part."""
    body = max(z for _, z in outline)
    top = top or body
    return Recipe(id_, name, subject, (Size("height", "height", default, lo, hi, words=HEIGHT["words"], more=("taller", "larger"), less=("shorter", "smaller")),),
                  lambda p: [_turn([(r * p["height"] / top, z * p["height"] / top) for r, z in outline])] + (extra(p) if extra else []),
                  lambda f: {"height": max(z for _, z in f[0]["profile"]) * top / body}, own=own,
                  notes=lambda *_: [(note + " " if note else "") + SMALL], example=f"{'an' if name[0] in 'AEIOU' else 'a'} {name.lower()}", printing=printing)


def _flat_top(outline):
    """The outline closed with a flat top. Closed to a point on the axis, its mesh gets a triangle with no area there
    and the STL is not watertight."""
    return [*outline, (0, outline[-1][1])]


def _ball(r: float, z: float, start: float, end: float, n: int) -> list[tuple[float, float]]:
    """Points on a ball of radius r centred at height z, from angle `start` to `end` (degrees, −90 at the bottom)."""
    return [(r * math.cos(math.radians(a)), z + r * math.sin(math.radians(a))) for a in (start + (end - start) * i / n for i in range(n + 1))]
