"""Small animals made of balls, and a few more things people ask for: a pendant, a fridge magnet, a candlestick, a birdhouse."""
from __future__ import annotations

import math
from dataclasses import replace

from . import everyday as ev
from .everyday import DIAMETER, FLAT, HEIGHT, LENGTH, SMALL, THICK, WIDTH, Recipe, Size, _box, _hole, _turn
from .everyday_figures import FIGURES, Drawing, _flat, _turned
from .everyday_parts import END, UPRIGHT, _ball, _figure, _flat_top


# ---- animals. Every ball ends in small flat faces on its axis, and no two balls touch at the same point.
def _blob(d, x, y, z, r, start=-72, end=72, n=9):
    """A ball of radius r with its middle at (x, y, z), in hundredths of the height."""
    ring = [(d.s * a, d.s * b) for a, b in _ball(r, z, start, end, n)]
    return dict(_turn([(0, ring[0][1]), *ring, (0, ring[-1][1])], cx=d.s * x), cy=ev._r(d.s * y))


def _stands(r, angle):
    """How high the middle of a ball is when its flat, `angle` degrees down, lies on the ground."""
    return r * math.sin(math.radians(angle))


def _ear(d, x, y, z0, z1, r0, r1):
    return ev._prism([ev._rect(z * d.s, (x - r) * d.s, (x + r) * d.s, (y - 3.5) * d.s, (y + 3.5) * d.s) for z, r in ((z0, r0), (z1, r1))])


def _sitting(d):
    """Body, head, four paws: the animals differ in ears, nose and tail. The body's ball stands on a flat face."""
    return [_blob(d, 0, 0, _stands(29, 68.6), 29, -68.6, 70), _blob(d, 4, 0, 63, 20.3)] + [_blob(d, x, y, 7.1, 8, -62.5, 70, 6) for x in (21,) for y in (-13, 13)]


def _bear(d):
    return _sitting(d) + [_blob(d, 2, y, 82, 8.3, -60, 72, 7) for y in (-14, 14)] + [_blob(d, 21.5, 0, 59, 8, -70, 70, 7)]


def _bunny(d):
    return _sitting(d) + [_ear(d, 1, y, 74, 100, 4.5, 3) for y in (-9, 9)] + [_blob(d, 23, 0, 60, 5, -65, 65, 6), _blob(d, -28, 0, 20, 8, -70, 70, 7)]


def _dog(d):
    return _sitting(d) + [d.box(-3, 8, *sorted((s * 15.3, s * 24)), 47.3, 76.4) for s in (-1, 1)] + [
        d.box(13, 34, -7.4, 7.4, 52.7, 64.6, 3), _blob(d, 33, 0, 65.3, 4.6, -65, 65, 6), d.box(-39, -19, -3, 3, 14.6, 22.3)]


def _pig(d):
    return _sitting(d) + [_ear(d, 3, y, 76, 88, 5.5, 2) for y in (-12, 12)] + [dict(ev._drill(d.scale(18, 0, 60), d.scale(31, 0, 60), 15 * d.s), mode="add"), d.box(-34, -24, -2.5, 2.5, 24, 30)]


def _duck(d):
    return [_blob(d, 0, 0, _stands(33, 46), 33, -46, 62, 10), _blob(d, 17, 0, 70, 22), _turn([(0, 62.3*d.s), (12*d.s, 62.3*d.s), (12*d.s, 65.8*d.s), (0, 65.8*d.s)], cx=38*d.s),
            d.taper((20, -40, -20, -13, 13), (49, -49, -40, -8, 8))]


def _owl(d):
    return [_blob(d, 0, 0, _stands(35, 62), 35, -62, 72, 11), _blob(d, 2, 0, 66, 26)] + [_ear(d, 2, y, 84, 100, 7, 2) for y in (-15, 15)] + [
        dict(ev._drill(d.scale(12, y, 70), d.scale(29, y, 70), 15 * d.s), mode="add") for y in (-10.3, 10.3)] + [d.taper((56, 16, 31, -2, 2), (65, 16, 28, -5, 5))]


def _penguin(d):
    return [_blob(d, 0, 0, 33, 34, -74, 72, 11), _blob(d, 0, 0, 77, 22), d.box(14, 33, -4.6, 4.6, 73, 79)] + [
        d.box(-8, 8, *sorted((s * 29, s * 38)), 18, 50) for s in (-1, 1)] + [d.box(8, 38, *sorted((s * 5, s * 21)), 0, 7, 2) for s in (-1, 1)]


def _turtle(d):
    dome = [(d.s * a, d.s * b) for a, b in _ball(72, 10, 0, 74, 9)]
    return [_turn([(0, 10 * d.s), *dome, (0, dome[-1][1])]), d.box(52, 92, -11, 11, 12, 31, 4), _blob(d, 96, 0, 34, 20, -65, 70, 8), d.box(-92, -60, -5, 5, 11, 20)] + [
        d.box(x - 12, x + 12, y - 12, y + 12, 0, 27, 4) for x in (-42, 42) for y in (-46, 46)]


def _elephant(d):
    return [d.box(-42, 24, -23, 23, 30, 84, 14), _blob(d, 35, 0, 78, 23.4), d.box(50, 62, -6.3, 6.3, 18, 76, 3), d.box(-47, -38, -2.6, 2.6, 46, 72)] + [
        d.box(22, 31, *sorted((s * 17, s * 43)), 62, 94, 3) for s in (-1, 1)] + [d.box(x - 8.4, x + 8.4, y - 8.2, y + 8.2, 0, 39, 3) for x in (-29, 11) for y in (-13, 13)]


def _giraffe(d):
    return [d.box(-22, 15, -10, 10, 33, 56, 5), d.taper((46, 2, 13.5, -5.4, 5.4), (89, 13, 22, -4.2, 4.2)), d.box(11, 36, -6, 6, 83, 94.4, 3), d.box(-25, -20, -1.6, 1.6, 30, 52)] + [
        d.box(14, 17.6, *sorted((s * 2, s * 5.2)), 92, 100) for s in (-1, 1)] + [d.box(x - 3.4, x + 3.4, y - 3.2, y + 3.2, 0, 38) for x in (-17, 10) for y in (-6, 6)]


def _animal(key, name, subject, draw, highest, own="", printing="Print upright with supports."):
    """`highest` is the feature that reaches the top: its top is the animal's height."""
    def top(f):
        f = f[highest]
        return f["sections"][-1]["z"] if f["op"] == "loft" else max(z for _, z in f["profile"])
    whole = top(draw(Drawing(100000))) / 1000       # drawn large: the features round to a thousandth
    return Recipe(key, name, r"\b(?:(?:toy|model|rubber|teddy|baby|little|cute) )?(?:" + subject + r")\b" + END,
                  (Size("height", "height", 60, 40, 140, **HEIGHT),), lambda p: draw(Drawing(p["height"] * 100 / whole)), lambda f: {"height": top(f)},
                  own="toy model rubber teddy baby little cute " + own, notes=lambda *_: ["One solid, simple model without eyes. Not a bath toy. " + SMALL if key == "duck" else "One solid, simple model without eyes. " + SMALL],
                  example="a " + name.lower(), printing=printing)


ANIMALS = (
    _animal("duck", "Duck", r"duck(?:y|ie)?|duckling", _duck, 1),
    _animal("bear", "Bear", "bear", _bear, 5),
    _animal("bunny", "Bunny", "bunny|bunny rabbit|rabbit", _bunny, 5),
    _animal("dog", "Dog", "dog|puppy", _dog, 1),
    _animal("owl", "Owl", "owl", _owl, 2),
    _animal("penguin", "Penguin", "penguin", _penguin, 1),
    _animal("turtle", "Turtle", "turtle|tortoise", _turtle, 0, printing="Print turned over, on the shell, with supports."),
    _animal("elephant", "Elephant", "elephant", _elephant, 1),
    _animal("giraffe", "Giraffe", "giraffe", _giraffe, 4, printing="Print on its side with supports."),
    _animal("pig", "Pig", "pig|piglet", _pig, 5),
)


# ---- an ankh, flat like the other symbols
ANKH = _flat("ankh", "Ankh", "ankh", lambda d: [d.circle(0, 44, 32), _hole(0, 44 * d.s, 38 * d.s), d.slab(-9, 9, -80, 22), d.slab(-50, 50, -10, 10)], (0, 2), span=64, minimum=45)


# ---- useful things
def _candlestick(p):
    d, h = p["diameter"], p["height"]
    return [_turn([(0, 0), (36, 0), (36, 5), (12, 12), (9, h / 2), (d / 2 + 4, h - 22), (d / 2 + 4, h), (d / 2, h), (d / 2, h - 18), (0, h - 18)])]


CANDLESTICK = Recipe("candlestick", "Candlestick", r"\b(?:candle ?sticks?(?: holder)?|(?:taper|dinner|stick) candle holder)\b" + END,
                     (Size("diameter", "candle diameter", 22.5, 12, 30, patterns=(r"{N}\s+candle\b",), **DIAMETER), Size("height", "height", 90, 60, 160, **HEIGHT)),
                     _candlestick, lambda f: {"diameter": 2 * f[0]["profile"][7][0], "height": f[0]["profile"][6][1]}, own="candle stick taper dinner holder",
                     notes=lambda *_: ["An 18 mm deep socket on a 72 mm foot. Measure your candle. Use an LED candle: printed plastic melts and can burn near a flame."],
                     example="a candlestick", printing=UPRIGHT)


def _magnet(p):
    w, h = p["width"], p["height"]
    return [_box(-w / 2, w / 2, -h / 2, h / 2, 0, 5, 4), ev._drill((0, 0, -1), (0, 0, 3.2), p["magnet"])]


MAGNET = Recipe("fridge_magnet", "Fridge magnet", r"\b(?:fridge|refrigerator|locker) magnet\b" + END,
                (Size("width", "width", 70, 30, 140, **WIDTH), Size("height", "height", 35, 20, 90, **HEIGHT), Size("magnet", "pocket diameter", 10.4, 5, 16, words=("pocket", "magnet"), more=("bigger pocket",), less=("smaller pocket",))),
                _magnet, lambda f: {"width": f[0]["sections"][0]["length"], "height": f[0]["sections"][0]["width"], "magnet": f[1]["diameter"]}, own="fridge refrigerator locker",
                notes=lambda p, *_: [f"A plate 5 mm thick with a pocket {p['magnet']:g} mm across and 3.2 mm deep at the back for a magnet you buy and glue in: measure yours first. Keep loose magnets away from children."],
                example="a fridge magnet", printing="Print turned over, with the pocket up. With raised letters, print it upright.")

PENDANT = Recipe("pendant", "Pendant", r"\b(?:round )?(?:pendant|necklace)\b" + END, (Size("diameter", "diameter", 32, 20, 70, **DIAMETER), Size("thickness", "thickness", 3, 2, 8, **THICK)),
                 lambda p: [_turn([(0, 0), (p["diameter"] / 2, 0), (p["diameter"] / 2, p["thickness"]), (0, p["thickness"])]), _hole(0, p["diameter"] / 2 - 4.5, 4)],
                 lambda f: {"diameter": 2 * f[0]["profile"][1][0], "thickness": f[0]["profile"][2][1]}, own="round necklace",
                 notes=lambda *_: ["A round pendant with a 4 mm hole. The chain or string is yours to add. " + SMALL], example="a pendant", printing=FLAT)


def _buckle(p):
    s = p["strap"]
    return [_box(-25, 25, -s / 2 - 6, s / 2 + 6, 0, 5, 5), _box(-19, 6, -s / 2, s / 2, -1, 6, mode="cut"), _box(11, 19, -s / 2, s / 2, -1, 6, mode="cut")]


BUCKLE = Recipe("belt_buckle", "Belt buckle", r"\b(?:(?:belt|strap|slide) )?buckles?\b" + END, (Size("strap", "strap width", 35, 15, 60, words=("strap", "belt", "wide", "width"), more=("wider", "bigger"), less=("narrower", "smaller")),),
                _buckle, lambda f: {"strap": f[0]["sections"][0]["width"] - 12}, own="belt strap slide",
                notes=lambda *_: ["A slide buckle 50 mm long and 5 mm thick with two slots and no pin. Strength is unknown: not for climbing, lifting or safety straps."], example="a belt buckle", printing=FLAT)


def _birdhouse(p):
    w, d = p["width"], p["hole"]
    tall = 1.5 * w
    return [_box(-w / 2, w / 2, -w / 2, w / 2, 0, tall, 3), _box(-w / 2 + 4, w / 2 - 4, -w / 2 + 4, w / 2 - 4, -1, tall - 5, mode="cut"),
            ev._prism([ev._rect(tall - 3, -w / 2 - 12, w / 2 + 12, -w / 2 - 12, w / 2 + 12), ev._rect(tall + 0.45 * w, -6, 6, -w / 2 - 12, w / 2 + 12)]),
            ev._drill((0, -w / 2 - 1, 0.95 * w), (0, -w / 2 + 6, 0.95 * w), d)]


BIRDHOUSE = Recipe("birdhouse", "Birdhouse", r"\b(?:bird ?house|nest(?:ing)? box|bird box)(?:e?s)?\b" + END,
                   (Size("width", "width", 110, 80, 160, **WIDTH), Size("hole", "entrance hole", 32, 25, 50, words=("hole", "entrance"), more=("bigger hole", "larger hole"), less=("smaller hole",))),
                   _birdhouse, lambda f: {"width": f[0]["sections"][0]["length"], "hole": f[3]["diameter"]}, own="bird nest nesting box entrance",
                   notes=lambda p, *_: [f"The width is the box's: the roof is {p['width'] + 24:g} mm across. A box with a roof, open below, so that it can be cleaned. It has no floor: stand it on a board. Which birds a hole suits hasn't been checked."],
                   example="a birdhouse", printing="Print on its side, on the wall behind the entrance, with supports.")


# ---- food and plants to look at, turned on one axis
_LOOK = "A solid model to look at, not food. "


def _ring_of(r, t):
    """Outline of a doughnut: a round of radius t whose middle runs at r from the axis, standing on a flat."""
    low = t * math.sin(math.radians(72))
    return [(r + t * math.cos(a), low + t * math.sin(a)) for a in (math.radians(-72 + 18 * i) for i in range(19))]


DONUT = _turned("donut", "Donut", "(?:doughnut|donut)s?", Size("diameter", "diameter", 80, 40, 140, **DIAMETER),
                lambda d: _ring_of(0.32 * d, 0.18 * d), lambda q: max(r for r, _ in q) * 2, "A ring with a round section. " + _LOOK + SMALL, printing="Print flat. The underside may need supports.")
APPLE = _figure("apple", "Apple", r"\b(?:red |green )?apple\b" + END,
                [(0, 0), (12, 0), (25, 8), (36, 26), (41, 46), (38, 64), (28, 76), (15, 79), (5, 73), (3.4, 100), (0, 100)], 80, 50, 150, own="red green fruit", note=_LOOK.strip(), printing="Print upright. The underside may need supports.")
ICE_CREAM = _figure("ice_cream", "Ice cream cone", r"\bice[ -]?creams?(?: cones?)?\b" + END,
                    [(0, 0), (5, 0), (21, 56), (26, 57), (26, 62), (28, 70), (25, 82), (18, 91), (8, 96.5), (3, 97), (0, 97)], 110, 70, 180, own="ice cream cone", note=_LOOK.strip(), printing="Print upright with a wide brim, because the foot is small, and supports under the scoop.")
BURGER = _figure("burger", "Burger", r"\b(?:ham|cheese)?burgers?\b" + END,
                 [(0, 0), (43, 0), (47, 5), (47, 16), (44, 19), (51, 21), (51, 30), (45, 32), (54, 35), (54, 39), (46, 41), (47, 50), (40, 62), (27, 70), (12, 73.5), (0, 73.5)], 50, 35, 110, own="ham cheese hamburger cheeseburger", note=_LOOK.strip(), printing="Print upright. The rims may need supports.")
PUCK = _turned("puck", "Puck", "(?:ice )?(?:hockey )?puck(?!.*\\bholes?\\b)", Size("diameter", "diameter", 76, 40, 120, **DIAMETER),
               lambda d: [(0, 0), (d / 2 - 1, 0), (d / 2, 1), (d / 2, d / 3 - 1), (d / 2 - 1, d / 3), (0, d / 3)], lambda q: 2 * q[2][0], "Three times as wide as it is high. Much lighter than a rubber puck: not for a game.", own="hockey ice")
DUMBBELL = _turned("dumbbell", "Dumbbell", "dumb ?bells?", Size("length", "length", 110, 70, 220, **LENGTH),
                   lambda n: [(0, 0), (.16 * n, 0), (.2 * n, .04 * n), (.2 * n, .2 * n), (.16 * n, .24 * n), (.07 * n, .25 * n), (.07 * n, .75 * n), (.16 * n, .76 * n), (.2 * n, .8 * n), (.2 * n, .96 * n), (.16 * n, n), (0, n)],
                   lambda q: q[-1][1], "A model, not a weight to train with. " + SMALL, printing="Print standing on one end, with supports under the other.")
ROUND_TREE = _figure("tree", "Tree", r"\b(?:(?:apple|oak|round|toy|model) )?trees?\b" + END,
                     _flat_top([(0, 0), (16, 0), (16, 3), (7, 6), (6, 36), (14, 38), *_ball(28, 68, -58, 80, 12)]), 90, 60, 180, own="apple oak round toy model", note="A round crown on a trunk with a foot.", printing="Print upright. The underside of the crown needs supports.")


def _cactus(d):
    return [_turn([(v[0] * d.s, v[1] * d.s) for v in [(0, 0), (19, 0), (24, 24), (24, 28), (12, 28), (12, 88), (9, 95), (4, 98.5), (0, 98.5)]])] + [
        dict(ev._drill(d.scale(0, 0, z), d.scale(x, 0, z), 11 * d.s), mode="add") for x, z in ((-27, 48), (27, 58))] + [
        _blob(d, x, 0, z, 7.1, -68, 70, 6) for x, z in ((-27, 48), (27, 58))] + [
        dict(ev._drill(d.scale(x, 0, z), d.scale(x, 0, z + 18), 11 * d.s), mode="add") for x, z in ((-27, 48), (27, 58))]


CACTUS = Recipe("cactus", "Cactus", r"\b(?:cactus|cacti)\b" + END, (Size("height", "height", 90, 60, 160, **HEIGHT),), lambda p: _cactus(Drawing(p["height"] * 100 / 98.5)),
                lambda f: {"height": f[0]["profile"][-1][1]}, notes=lambda *_: ["A cactus with two arms in a pot, all one solid. " + SMALL], example="a cactus", printing="Print upright with supports under the arms.")


# ---- more flat symbols
def _cloud(d):
    return [d.slab(-34, 34, -22, 0), d.circle(-33, -6, 17), d.circle(34, -7, 16), d.circle(-12, 8, 24), d.circle(17, 4, 20)]


def _sun(d):
    ends = [(50 * math.cos(math.radians(45 * i)), 50 * math.sin(math.radians(45 * i))) for i in range(4)]
    return [d.circle(0, 0, 33), *[d.strip(x, y, -x, -y, 11) for x, y in ends]]


def _smiley(d):
    return [d.circle(0, 0, 50), *[_hole(*d.scale(x, 15, 13)) for x in (-17, 17)],
            *[ev._groove((*d.scale(*a), d.t / 2), (*d.scale(*b), d.t / 2), 7 * d.s, d.t + 2) for a, b in (((-28, -11), (-13, -27)), ((-16, -24.6), (16, -24.6)), ((13, -27), (28, -11)))]]


def _rainbow(d):
    return [d.circle(0, 0, 50), _hole(0, 0, 52 * d.s), d.slab(-60, 60, -60, 0, cut=True)]


SYMBOLS = (
    *_flat("cloud", "Cloud", "cloud", _cloud, (-9.3, 20.7), span=68),
    *_flat("sun", "Sun", "sun", _sun, (0, 22), span=66),
    *_flat("smiley", "Smiley face", "smiley(?: face)?|smiling face|happy face|emoji", _smiley, (0, 41)),
    *_flat("rainbow", "Rainbow", "rainbow", _rainbow, (0, 38)),
)


# ---- things that go, and a tower
def _plane(d):
    return [dict(ev._drill(d.scale(-46, 0, 14), d.scale(40, 0, 14), 17 * d.s), mode="add"), _blob(d, 38.6, 0, 14, 11.4, -70, 70, 8),
            d.box(-9, 13, -48, 48, 8.6, 13.2, 3), d.box(-44.6, -33, -19, 19, 12.4, 16.2, 2), ev._prism([ev._rect(*d.scale(17.3, -44, -28, -1.8, 1.8)), ev._rect(*d.scale(38, -45.3, -37, -1.8, 1.8))]),
            *[dict(ev._drill(d.scale(-3, y, 7), d.scale(15, y, 7), 8 * d.s), mode="add") for y in (-25, 25)]]


PLANE = Recipe("plane", "Toy plane", r"\b(?:(?:toy|model|paper|fighter|jet) )?(?:air)?planes?\b(?! (?:ticket|seat))" + END, (Size("length", "length", 100, 60, 180, **LENGTH),), lambda p: _plane(Drawing(p["length"] * 100 / _PLANE_SPAN)),
               lambda f: {"length": (f[0]["path"][1][0] - f[0]["path"][0][0]) / 86 * _PLANE_SPAN}, own="toy model paper fighter jet airplane", notes=lambda *_: ["One solid model. Nothing moves and it does not fly. " + SMALL],
               example="a toy plane", printing="Print on its side, standing on the tail, with supports and a brim.")
_PLANE_SPAN = 96.0


def _tower(d):
    w = [(0, 22), (30, 12), (62, 6), (92, 2.2)]
    return [ev._prism([ev._rect(*d.scale(z, -r, r, -r, r)) for z, r in w]), d.box(-1.4, 1.4, -1.4, 1.4, 90, 100), d.box(-16, 16, -16, 16, 27.4, 31), d.box(-9, 9, -9, 9, 58.6, 62.5),
            d.box(-30, 30, -9.3, 9.3, -1, 17, cut=True), d.box(-9.3, 9.3, -30, 30, -1, 17, cut=True)]


TOWER = Recipe("tower", "Tower", r"\b(?:the )?(?:eiffel |radio |toy |model )?towers?\b(?! (?:block|defen[cs]e))" + END, (Size("height", "height", 130, 80, 230, **HEIGHT),), lambda p: _tower(Drawing(p["height"])),
               lambda f: {"height": f[1]["sections"][-1]["z"]}, own="eiffel radio toy model", notes=lambda *_: ["A simple tapering tower with four legs: not a copy of a real one. " + SMALL], example="a tower", printing="Print upright on its base. The arches and the platforms may need supports.")


def _smooth(d):
    ring = _ball(d / 2, d / 2 * math.sin(math.radians(72)), -72, 72, 18)
    return [(0, ring[0][1]), *ring, (0, ring[-1][1])]


PLAIN_BALL = _turned("sports_ball", "Plain ball", r"(?:soccer|foot|basket|base|tennis|volley|beach|bowling|ping[ -]?pong|golf) ?balls?\b(?! (?:stand|holder|marker|bat|hoop|goal))", Size("diameter", "diameter", 70, 30, 180, **DIAMETER),
                     _smooth, lambda q: 2 * max(r for r, _ in q), "A smooth, solid ball with a small flat at the top and bottom. No panels, seams or dimples, and not for playing. " + SMALL,
                     own="soccer foot basket base tennis volley beach bowling ping pong golf football basketball baseball volleyball", example="a soccer ball", printing="Print with supports.")
TOPPER = replace(FIGURES["garden_marker"], id="cake_topper", name="Cake topper", subject=r"\b(?:cup)?cake (?:topper|sign|pick)s?\b" + END, own="cupcake topper sign pick",
                 notes=lambda *_: ["A flat stake with an 80 by 28 mm head. " + ev.NO_FOOD], example="a cake topper")


TOYS = {r.id: r for r in (*ANIMALS, PLAIN_BALL, TOPPER, *ANKH, DONUT, APPLE, ICE_CREAM, BURGER, PUCK, DUMBBELL, ROUND_TREE, CACTUS, *SYMBOLS, PLANE, TOWER, MAGNET, PENDANT, CANDLESTICK, BUCKLE, BIRDHOUSE)}
FIGURES.update(TOYS)          # read before the general rules, like the other whole models
for _recipe in TOYS.values():
    ev.RECIPES[_recipe.id] = _recipe
    ev.PRIMARY[_recipe.id] = _recipe.sizes[0].name
