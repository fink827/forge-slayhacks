"""Silhouettes, one-piece models and everyday objects. Drawing coordinates are in hundredths of the chosen span."""
from __future__ import annotations

import math
from dataclasses import replace

from . import everyday as ev
from .everyday import DIAMETER, FLAT, HEIGHT, LENGTH, NO_FOOD, SMALL, WIDTH, Recipe, Size, _box, _hole, _turn
from .everyday_parts import END, UPRIGHT, _ball, _bar, _disc, _flat_sizes, _pair


class Drawing:
    def __init__(self, span, thickness=None):
        self.s = span / 100
        self.t = thickness

    def scale(self, *coords):
        return [v * self.s for v in coords]

    def box(self, *coords, cut=False):
        return _box(*self.scale(*coords), mode="cut" if cut else "add")

    def taper(self, bottom, top):
        return ev._prism([ev._rect(*self.scale(*row)) for row in (bottom, top)])

    def axle(self, x, y0, y1, z, diameter):
        return dict(ev._drill(self.scale(x, y0, z), self.scale(x, y1, z), diameter * self.s), mode="add")

    def slab(self, x0, x1, y0, y1, r=0, cut=False):
        return _box(*self.scale(x0, x1, y0, y1), -1 if cut else 0, self.t + int(cut), r * self.s, "cut" if cut else "add")

    def circle(self, x, y, r):
        return _disc(*self.scale(x, y, r), self.t)

    def bore(self, x, y, diameter):
        a, b, size = self.scale(x, y, diameter)
        return ev._drill((a, b, -1), (a, b, self.t + 1), size)

    def strip(self, x, y, u, v, width):
        return _bar((*self.scale(x, y), self.t / 2), (*self.scale(u, v), self.t / 2), width * self.s, self.t)

    def trim(self, x, y, u, v):
        """Cut to the left of the directed line, extending beyond both endpoints."""
        n = math.hypot(u - x, v - y)
        a, b = (u - x) / n, (v - y) / n
        start = self.scale(x - 10*a - 60*b, y - 10*b + 60*a)
        end = self.scale(u + 10*a - 60*b, v + 10*b + 60*a)
        return ev._groove((*start, self.t / 2), (*end, self.t / 2), 120*self.s, self.t + 2)


def _flat(key, label, word, draw, hole, span=100, minimum=48):
    # The first feature is the blank. Its original span survives every subsequent cut.
    def read(f):
        if f[0]["op"] == "loft":
            a, b = f[0]["sections"]
            return dict(width=a["length"] * 100 / span, thickness=b["z"])
        q = f[0]["profile"]
        return dict(width=200 * q[1][0] / span, thickness=q[2][1])

    pair = _pair(key, label, "(?:" + word + ")", lambda p: draw(Drawing(p["width"], p["thickness"])), read,
                 lambda p: [v * p["width"] / 100 for v in hole],
                 (_flat_sizes(75, minimum, 180, 5), _flat_sizes(55, minimum, 120, 3)))
    aliases = {"peace_symbol": "sign", "cat_face": "kitty", "puzzle_piece": "jigsaw"}
    return tuple(replace(r, own=r.own + " " + aliases.get(key, ""), example=r.example.replace("a arrow", "an arrow")) for r in pair)


def _moon(d):
    return [d.circle(62, 0, 62), _hole(*d.scale(97, 0, 88)), d.slab(100, 140, -70, 70, cut=True)]


def _bolt(d):
    # Two opposing notches cut into a sloping band.
    return [d.slab(-50, 50, -78, 78), d.trim(-50, -8, 2, 78), d.trim(50, 8, -2, -78),
            d.slab(10, 55, 12, 82, cut=True), d.slab(-55, -10, -82, -12, cut=True)]


def _arrow(d):
    return [d.slab(-50, 50, -40, 40), d.trim(9, 40, 50, 3), d.trim(50, -3, 9, -40),
            d.slab(-55, 5, 12, 45, cut=True), d.slab(-55, 5, -45, -12, cut=True)]


def _flower(d):
    return [d.circle(0, 0, 26), *[d.circle(30*math.cos(i*math.pi/4), 30*math.sin(i*math.pi/4), 20) for i in range(8)]]


def _fish(d):
    return [d.slab(-50, -19, -24, 24), d.trim(-50, 21, -20, 5), d.trim(-20, -5, -50, -21),
            d.slab(-30, 50, -25, 25, 23), _hole(*d.scale(33, 6, 8))]


def _cat(d):
    return [d.slab(-50, 50, -36, 32, 29), d.slab(-46, 46, 4, 55),
            ev._groove((*d.scale(-30, 50), d.t/2), (*d.scale(30, 110), d.t/2), 60*math.sqrt(2)*d.s, d.t+2),
            *[_hole(*d.scale(x, 0, 10)) for x in (-21, 21)], _hole(*d.scale(0, -12, 7))]


def _bone(d):
    return [d.slab(-34, 34, -11, 11), *[d.circle(x, y, 14) for x in (-36, 36) for y in (-11, 11)]]


def _peace(d):
    return [d.circle(0, 0, 50), _hole(0, 0, 80*d.s), d.slab(-6, 6, -46, 46),
            *[d.strip(0, 0, x, -32, 10) for x in (-32, 32)]]


def _puzzle(d):
    return [d.slab(-40, 40, -40, 40, 4), d.circle(0, 46, 14), d.circle(46, 0, 14),
            _hole(*d.scale(-40, 0, 27)), _hole(*d.scale(0, -40, 27))]


def _butterfly(d):
    return [d.slab(-11, 11, -40, 39, 9), *[d.circle(x, 19, 25) for x in (-25, 25)],
            *[d.circle(x, -16, 20) for x in (-20, 20)],
            *[d.strip(0, 30, x, 48, 4) for x in (-13, 13)]]


def _bow(d):
    return [d.slab(-50, 50, -21, 21, 6), *[d.bore(0, y, 200) for y in (-110, 110)],
            d.slab(-12, 12, -17, 17, 4)]


FLATS = (
    *_flat("crescent_moon", "Crescent moon", "(?:crescent|half) moon|crescent|moon", _moon, (36, 38), 124),
    *_flat("lightning_bolt", "Lightning bolt", "lightning bolt", _bolt, (-6, 39)),
    *_flat("arrow", "Arrow", "arrow", _arrow, (-39, 0)),
    *_flat("cross", "Cross", "cross", lambda d: [d.slab(-50, 50, 6, 32), d.slab(-13, 13, -74, 62)], (0, 29)),
    *_flat("flower", "Flower", "flower", _flower, (0, 24), 52),
    *_flat("fish", "Fish", "fish", _fish, (-39, 0), 31),
    *_flat("cat_face", "Cat face", "cat(?: face)?|kitty", _cat, (0, 10)),
    *_flat("dog_bone", "Dog bone", "(?:dog )?bone", _bone, (-32, 9), 68),
    *_flat("peace_symbol", "Peace symbol", "peace (?:symbol|sign)", _peace, (0, 43)),
    *_flat("puzzle_piece", "Puzzle piece", "(?:jigsaw )?puzzle piece", _puzzle, (0, 38), 80),
    *_flat("butterfly", "Butterfly", "butterfly", _butterfly, (0, 27), 22),
    *_flat("bow_tie", "Bow tie", "bow[ -]?tie", _bow, (-39, 0)),
)


# Vehicles share a chassis. The wheels run through the body in pairs.
def _vehicle(d, kind):
    parts = [d.box(-50, 50, -19, 19, 9, 24, 4)]
    if kind == "car":
        parts += [d.taper((20, -39, 28, -18, 18), (40, -24, 10, -15, 15)),
                  *[d.box(x, x+12, -22, 22, 26, 36, cut=True) for x in (-21, -5)]]
    elif kind == "truck":
        parts += [d.box(-49, 5, -21, 21, 20, 47, 2), d.box(9, 47, -18, 18, 19, 54, 4),
                  d.box(17, 50, -20, 20, 33, 47, cut=True), d.box(19, 45, -14, 14, 31, 49)]
    else:
        parts += [d.box(-46, -10, -18, 18, 20, 58), d.box(-49, -7, -21, 21, 55, 62, 2),
                  d.box(-39, -17, -21, 21, 33, 51, cut=True),
                  dict(ev._drill(d.scale(-14, 0, 32), d.scale(46, 0, 32), 30*d.s), mode="add"),
                  _turn([d.scale(r, z) for r, z in [(0, 40), (7, 40), (7, 54), (11, 60), (11, 65), (0, 65)]], cx=30*d.s)]
    for x in ((-34, 0, 34) if kind == "train" else (-31, 31)):
        parts += [d.axle(x, -23, 23, 11, 22), d.axle(x, -25, 25, 11, 11)]
    return parts


def _boat(d):
    return [ev._prism([ev._rect(*d.scale(*row)) for row in (
                (0, -39, 34, -13, 13), (17, -50, 50, -20, 20), (21, -50, 50, -20, 20))]),
            d.box(-32, 22, -15, 15, 18, 37, 3), d.box(-35, 25, -17, 17, 35, 40, 2),
            d.box(-22, -10, -6, 6, 38, 55, 2),
            *[ev._drill(d.scale(x, -17, 29), d.scale(x, 17, 29), 6*d.s) for x in (-22, -8, 6)]]


def _robot(d):
    return [d.box(-20, 20, -12, 12, 29, 65, 3), d.box(-9, 9, -7, 7, 61.7, 74.3),
            d.box(-24, 24, -15, 15, 70, 100, 4), d.box(-11, 11, -17, -12, 75, 79, cut=True),
            *[d.axle(x, -18, -13, 89, 10) for x in (-11, 11)],
            *[d.box(x-6.6, x+6.6, -9.6, 9.6, 0, 33.6) for x in (-11, 11)],
            *[d.box(*sorted((s*15.5, s*31)), -8, 8, 23, 60.4) for s in (-1, 1)]]


def _furniture(d, chair):
    w, z = (30, 51) if chair else (75, 100)
    parts = [d.box(-w, w, -30, 30, z-9, z, 3)]
    for x in (9-w, w-9):
        for y in (-21, 21):
            parts.append(d.box(x-5, x+5, y-5, y+5, 0, z-5))
    if chair:
        parts += [d.box(-28, 28, 19, 28, 48, 100, 2), d.box(-20, 20, 17, 31, 60, 83, cut=True)]
    return parts


def _shield(d):
    return [ev._prism([ev._rect(*d.scale(z, -r, r, -5, 5)) for z, r in ((0, 3), (35, 40), (100, 40))]), d.axle(0, -10, 0, 60, 40)]


def _dinosaur(d):
    # A long-necked sauropod with a tapering tail and four feet.
    return [d.box(-32, 29, -17, 17, 21, 53, 15),
            d.taper((41, 8, 27, -10, 10), (88, 29, 43, -7, 7)),
            d.box(25, 58, -10, 10, 82, 100, 8),
            ev._drill(d.scale(39, -12, 93), d.scale(39, 12, 93), 5*d.s),
            ev._prism([ev._rect(*d.scale(*row)) for row in (
                (9, -78, -68, -5, 5), (14, -78, -68, -5, 5), (45, -28, -18, -11, 11))]),
            *[d.box(x-7, x+7, y-6, y+6, 0, 32, 4) for x in (-19, 16) for y in (-10, 10)]]


def _model(key, name, subject, draw, top=None, printing="Print upright with supports."):
    axis = "height" if top is not None else "length"

    def read(f):
        if top is not None:
            return {axis: f[top]["sections"][-1]["z"]}
        return {axis: f[0]["sections"][-1]["length"]}
    note = ("One solid model: a plain truck, with no ladder, tipper or trailer. The wheels don't turn. " if key == "truck"
            else "One solid model. The wheels don't turn. " if key in ("toy_car", "truck", "train_engine")
            else "One solid model. Nothing moves. For a machine that does, open the two-wheel robot base from the start page. " if key == "robot_figure"
            else "One solid model. Nothing moves. ") + SMALL
    return Recipe(key, name, r"\b(?:(?:toy|model) )?(?:" + subject + r")\b" + END,
                  (Size(axis, axis, 90, 55, 160, **(HEIGHT if top is not None else LENGTH)),),
                  lambda p: draw(Drawing(p[axis])), read, own="toy model wheels race racecar ship doll locomotive",
                  notes=lambda *_: [note], example="a " + name.lower(), printing=printing)


MODELS = (
    _model("toy_car", "Toy car", "car|race ?car", lambda d: _vehicle(d, "car"), printing="Print on its side, standing on one end, with supports."),
    _model("truck", "Truck", "truck|fire ?(?:engine|truck)|(?:dump|garbage|bin|delivery|pick ?up|monster|tow|cement|army|mail|ice cream) truck", lambda d: _vehicle(d, "truck"), printing="Print turned over, on the roof, with supports."),
    _model("boat", "Boat", "boat|(?<!rocket )(?<!wars )ship", _boat),
    _model("train_engine", "Train engine", "(?:steam )?train(?: engine)?|locomotive", lambda d: _vehicle(d, "train"), printing="Print on its side, standing on the cab, with supports and a brim."),
    _model("dinosaur", "Dinosaur", "dinosaur", _dinosaur, 2),
    _model("robot_figure", "Robot figure", "(?:robot|android)(?: (?:figure|figurine|toy|statue|model))?", _robot, 2, printing="Print turned over, on the head, with supports."),
    _model("toy_table", "Toy table", "(?:toy|doll(?:'?s)?(?: ?house)?|mini|miniature) table", lambda d: _furniture(d, False), 0, printing="Print turned over, on the table top."),
    _model("toy_chair", "Toy chair", "(?:toy|doll(?:'?s)?(?: ?house)?|mini|miniature) chair", lambda d: _furniture(d, True), 5, printing="Print on its side with supports."),
    _model("shield", "Shield", "shield", _shield, 0, printing="Print on its side, flat on the back."),
)


def _part(key, name, subject, size, build, read, note, *, printing=FLAT, own="", example=None):
    return Recipe(key, name, r"\b(?:" + subject + r")\b" + END, (size,),
                  lambda p: build(p[size.name]), lambda f: {size.name: read(f)}, own=own,
                  notes=lambda *_: [note], example=example or "a " + name.lower(), printing=printing)


def _turned(key, name, subject, size, outline, read, note, **kwargs):
    return _part(key, name, subject, size, lambda n: [_turn(outline(n))],
                 lambda f: read(f[0]["profile"]), note, **kwargs)


def _belt(d):
    r = .48*d
    z = r*math.sin(math.radians(75))
    return [(0, 0), *_ball(r, z, -75, -7, 9), (.5*d, z-.05*d), (.5*d, z+.05*d),
            *_ball(r, z, 7, 75, 9), (0, 2*z)]


def _length(f):
    return f[0]["sections"][0]["length"]


def _marker(n):
    return [_box(-40, 40, n-28, n, 0, 3, 5), _box(-6, 6, 0, n-23, 0, 3),
            *[Drawing(100, 3).trim(*edge) for edge in [(-1, 0, -6, 17), (6, 17, 1, 0)]]]


def _stand(w):
    return [_box(-w/2, w/2, -35, 45, 0, 6, 5), _box(-w/2+5, w/2-5, -32, -25, 3, 21, 2),
            ev._prism([ev._rect(3, -w/2+8, w/2-8, 4, 13), ev._rect(110, -w/2+8, w/2-8, 32, 41)])]


def _watch(h):
    return [_box(-48, 48, -32, 32, 0, 8, 8), _box(-35, -22, -9, 9, 5, h-9, 3),
            dict(ev._drill((-41, 0, h-16), (41, 0, h-16), 32), mode="add")]


PIPS = ((-1, -1), (1, 1), (-1, 1), (1, -1), (-1, 0), (1, 0))


def _domino(p):
    parts = [_box(-25, 25, -12.5, 12.5, 0, 8, 3), _box(-.7, .7, -13, 13, 6.5, 9, mode="cut")]
    for side, key in ((-1, "left"), (1, "right")):
        n = int(p[key])
        for x, y in PIPS[:n - n % 2] + ((0, 0),) * (n % 2):
            parts.append(_hole(side*12.5 + x*6, y*6, 3.6, 1.5))
    return parts


DOMINO = Recipe("domino", "Domino tile", r"\bdomino(?: tile)?\b" + END,
                tuple(Size(k, k + " pips", n, 0, 6, words=(k, k + " pips"), unit="pcs") for k, n in (("left", 3), ("right", 4))),
                _domino, lambda f: {k: sum(a["x"]*side > 0 for a in f[2:] if a["op"] == "hole")
                                     for k, side in (("left", -1), ("right", 1))},
                limits=lambda p: ["Use whole numbers of pips."] if any(n != int(n) for n in p.values()) else [],
                notes=lambda *_: ["One tile, 50 by 25 by 8 mm. " + SMALL], example="a domino tile", printing=FLAT)


THINGS = (
    DOMINO,
    _turned("top_hat", "Top hat", "top hat", Size("height", "height", 65, 40, 120, **HEIGHT),
            lambda h: [(r*h, z*h) for r, z in [(0, 0), (.88, 0), (.88, .08), (.62, .08), (.62, .29), (.57, .29), (.57, 1), (0, 1)]],
            lambda q: q[-1][1], "A solid model. Nothing moves. " + SMALL),
    _turned("belt_ball", "Ball with a belt", "ball with a belt", Size("diameter", "belt diameter", 65, 40, 130, **DIAMETER),
            _belt, lambda q: 2*max(r for r, z in q), "A solid model with a raised belt. Nothing moves. " + SMALL,
            printing="Print on its side with supports and a brim.", own="belt"),
    _turned("paperweight", "Paperweight", "paper ?weight", Size("diameter", "diameter", 80, 40, 150, **DIAMETER),
            lambda d: [(r*d, z*d) for r, z in [(0, 0), (.5, 0), (.5, .05), (.48, .12), (.43, .18), (.34, .22), (.28, .23), (0, .23)]],
            lambda q: 2*q[1][0], "A low dome with a flat top. Printed weight depends on infill."),
    _part("tower_block", "Tower block", "tower block", Size("length", "length", 75, 45, 150, **LENGTH),
          lambda n: [_box(-n/2, n/2, -n/6, n/6, 0, n/5)], _length,
          "FORGE chose a 3:1 length to width ratio and a thickness of one fifth the length. " + SMALL),
    _turned("jar_lid", "Lid", r"(?:jar )?lid(?!\s+(?:of|with (?:\w+ )?(?:screws?|holes?))\b)", Size("inside", "inside diameter", 70, 20, 160, **DIAMETER),
            lambda d: [(0, 0), (d/2+3, 0), (d/2+3, 16), (d/2, 16), (d/2, 3), (0, 3)],
            lambda q: 2*q[3][0], "No thread or seal. Allow clearance in the inside diameter. " + NO_FOOD + " " + SMALL,
            printing="Print with the opening up.", own="jar inside", example="a jar lid"),
    _turned("hole_plug", "Hole plug", r"hole plug|plug(?= for (?:a )?[\d.]+\s*mm hole)",
            Size("diameter", "stem diameter", 20, 6, 80, patterns=(r"{N}\s+hole\b",), **DIAMETER),
            lambda d: [(0, 0), (d/2+4, 0), (d/2+4, 3), (d/2, 3), (d/2, 13), (0, 13)],
            lambda q: 2*q[3][0], "A straight stem with no clearance added. Check the hole size. " + SMALL, own="hole"),
    _part("money_clip", "Money clip", "money clip", Size("length", "length", 65, 45, 100, **LENGTH),
          lambda n: [_box(0, n, -12, 12, 0, 10, 4), _box(5, n+1, -13, 13, 3, 7, mode="cut"),
                     _box(n-11, n-6, -10, 10, 4.5, 8, 2)], _length,
          "A folded clip with a 1.5 mm gap at the grip. Spring force is unknown.", printing="Print on its side."),
    _part("book_stand", "Book stand", "(?:(?:cook|recipe )?book|plate) (?:stand|easel)", Size("width", "width", 120, 70, 200, **WIDTH),
          _stand, _length, "A sloping back and a front lip. Check the balance with your book or plate.", printing=UPRIGHT),
    _part("watch_stand", "Watch stand", "watch stand", Size("height", "height", 100, 65, 170, **HEIGHT),
          _watch, lambda f: f[2]["path"][0][2]+16, "Slide the strap over the free end of the 32 mm bar.", printing="Support the bar."),
    _part("garden_marker", "Garden marker", "(?:garden|plant|herb|seed) (?:marker|label|tag|stake)", Size("length", "length", 145, 85, 225, **LENGTH),
          _marker, lambda f: f[0]["sections"][0]["y"]+14, "A flat stake with an 80 by 28 mm head."),
    _turned("open_bin", "Open bin", "open bin|(?:popcorn )?bucket|(?:round )?basket|(?:trash|waste|garbage|rubbish) (?:can|bin|basket)|waste ?basket", Size("diameter", "rim diameter", 110, 55, 180, **DIAMETER),
            lambda d: [(0, 0), (.36*d, 0), (.5*d, d), (.5*d-3, d), (.36*d-3, 3), (0, 3)],
            lambda q: 2*q[2][0], "An open tapered bin as tall as its rim is wide. " + NO_FOOD,
            printing=UPRIGHT, own="popcorn bucket trash waste garbage rubbish can basket wastebasket round", example="an open bin"),
    _turned("rolling_pin", "Rolling pin", "rolling pin", Size("length", "length", 210, 140, 245, **LENGTH),
            lambda n: [(0, 0), (9, 0), (11, 6), (9, 34), (18, 37), (18, n-37), (9, n-34), (11, n-6), (9, n), (0, n)],
            lambda q: q[-1][1], "The handles are fixed. " + NO_FOOD, printing="Print upright with a brim and supports."),
    _turned("drinking_straw", "Drinking straw", "(?:drinking )?straw", Size("length", "length", 180, 60, 230, **LENGTH),
            lambda n: [(3, 0), (5, 0), (5, n), (3, n)], lambda q: q[2][1],
            "A straight tube with a 6 mm bore. " + NO_FOOD, printing="Print upright with a brim."),
)

FIGURES = {r.id: r for r in (*FLATS, *MODELS, *THINGS)}
for _recipe in FIGURES.values():
    ev.RECIPES[_recipe.id] = _recipe
    ev.PRIMARY[_recipe.id] = _recipe.sizes[0].name

for _key in ("toy_car", "truck", "train_engine"):
    ev.HAS[_key] = ((r"\bwheels?\b", ""),)
ev.HAS["belt_ball"] = ((r"\bbelt\b", ""),)
