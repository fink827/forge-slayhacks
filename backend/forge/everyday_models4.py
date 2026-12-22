"""A fourth batch of everyday objects: little sculpted figures and models that look like the thing asked for, a few flat signs,
and three useful things. Every object is one solid made of Custom Part features, and every figure is FORGE's own design.
A recipe's notes say what the object is not."""
from __future__ import annotations

import math
from dataclasses import replace

from . import everyday as ev
from .everyday import DIAMETER, FLAT, HEIGHT, LENGTH, NO_FOOD, SMALL, WIDTH, Recipe, Size, _box, _hole, _turn
from .everyday_figures import FIGURES, Drawing
from .everyday_parts import END, UPRIGHT
from .everyday_toys2 import _silhouette

_UP = "Print upright with supports."

# ---------------------------------------------------------------------------- drawing
# A model is drawn in hundredths of its size. x is forward (the front faces +X), y to the left, z up.
SIN72 = math.sin(math.radians(72))


def _b(d, x0, x1, y0, y1, z0, z1, r=0, cut=False):
    return _box(*d.scale(x0, x1, y0, y1, z0, z1), r*d.s, "cut" if cut else "add")


def _egg(d, x, y, z, rx, rz=None, a0=-72, a1=72, n=9):
    """A ball, or a ball stretched upward, with its middle at (x, y, z): rx across, rz up. It ends in a small flat above and below."""
    rz = rz or rx
    ring = [(rx*math.cos(math.radians(a)), z + rz*math.sin(math.radians(a))) for a in (a0 + (a1 - a0)*i/n for i in range(n + 1))]
    ring = [(d.s*a, d.s*b) for a, b in ring]
    return dict(_turn([(0, ring[0][1]), *ring, (0, ring[-1][1])], cx=d.s*x), cy=ev._r(d.s*y))


def _top(z, r, a=72):
    """Where the middle of a ball of radius r is when its upper flat is at height z."""
    return z - r*math.sin(math.radians(a))


def _spin(d, pts, x=0, y=0, cut=False):
    """A turned shape about the upright axis through (x, y): points (radius, height)."""
    return dict(_turn([d.scale(r, z) for r, z in pts], "cut" if cut else "add", cx=d.s*x), cy=ev._r(d.s*y))


def _rod(d, p0, p1, dia, cut=False):
    return dict(ev._drill(d.scale(*p0), d.scale(*p1), dia*d.s), mode="cut" if cut else "add")


def _tube(d, pts, dia, bend=0.0, cut=False, spline=False):
    return {"op": "sweep", "path": [[ev._r(v) for v in d.scale(*p)] for p in pts], "path_type": "spline" if spline else "polyline",
            "bend_radius": ev._r(bend*d.s), "profile": "circle", "diameter": ev._r(dia*d.s), "mode": "cut" if cut else "add"}


def _bar(d, p0, p1, wide, high, cut=False):
    """A straight bar of rectangular section: `wide` across, `high` up (for a bar that runs level)."""
    return {"op": "sweep", "path": [[ev._r(v) for v in d.scale(*p0)], [ev._r(v) for v in d.scale(*p1)]], "path_type": "polyline", "bend_radius": 0.0,
            "profile": "rect", "width": ev._r(wide*d.s), "height": ev._r(high*d.s), "mode": "cut" if cut else "add"}


def _cone(d, p0, d0, p1, d1, cut=False):
    """A round taper between two level circles: (x, y, z) and diameter at the bottom, then at the top."""
    secs = [{"z": ev._r(p[2]*d.s), "shape": "circle", "diameter": ev._r(dia*d.s), "x": ev._r(p[0]*d.s), "y": ev._r(p[1]*d.s), "corner_radius": 0.0}
            for p, dia in ((p0, d0), (p1, d1))]
    return {"op": "loft", "sections": secs, "ruled": True, "mode": "cut" if cut else "add"}


def _loft(d, rows, smooth=False, cut=False):
    """Through level rectangles (z, x0, x1, y0, y1, corner radius), straight or smooth between them."""
    return {"op": "loft", "sections": [ev._rect(*d.scale(*row[:5]), (row[5] if len(row) > 5 else 0)*d.s) for row in rows],
            "ruled": not smooth, "mode": "cut" if cut else "add"}


def _rounds(d, rows, smooth=True, cut=False):
    """Through level circles (z, x, y, diameter)."""
    secs = [{"z": ev._r(z*d.s), "shape": "circle", "diameter": ev._r(dia*d.s), "x": ev._r(x*d.s), "y": ev._r(y*d.s), "corner_radius": 0.0} for z, x, y, dia in rows]
    return {"op": "loft", "sections": secs, "ruled": not smooth, "mode": "cut" if cut else "add"}


def _slice(d, x, y, u, v, z0, z1):
    """Cut away what lies to the left of the line from (x, y) to (u, v), between two heights."""
    n = math.hypot(u - x, v - y)
    a, b = (u - x)/n, (v - y)/n
    start = d.scale(x - 30*a - 60*b, y - 30*b + 60*a, (z0 + z1)/2)
    end = d.scale(u + 30*a - 60*b, v + 30*b + 60*a, (z0 + z1)/2)
    return ev._groove(start, end, 120*d.s, (z1 - z0)*d.s)


def _arc(d, middle, across, up, r, a0, a1, dia, n=4, cut=False):
    """Part of a round ring as a tube: its middle, two directions at right angles in its plane, its radius, and from which angle to which (degrees)."""
    step = math.radians(a1 - a0)/n
    def at(a, k=1.0):
        return tuple(c + k*r*(math.cos(a)*e + math.sin(a)*f) for c, e, f in zip(middle, across, up))
    pts = [at(math.radians(a0)), *[at(math.radians(a0) + (k + .5)*step, 1/math.cos(step/2)) for k in range(n)], at(math.radians(a1))]
    return _tube(d, pts, dia, bend=.9*r, cut=cut)


def _quarter(features, way=1):
    """The same features a quarter turn about the upright axis: way 1 takes +X to +Y, way -1 takes +X to -Y."""
    def turn(x, y):
        return (ev._r(-way*y) + 0.0, ev._r(way*x) + 0.0)
    out = []
    for f in features:
        g = dict(f)
        if f["op"] == "loft":
            g["sections"] = []
            for sec in f["sections"]:
                t = dict(sec)
                t["x"], t["y"] = turn(sec.get("x", 0.0), sec.get("y", 0.0))
                if sec["shape"] == "rect":
                    t["length"], t["width"] = sec["width"], sec["length"]
                g["sections"].append(t)
        elif f["op"] == "revolve":
            g["cx"], g["cy"] = turn(f.get("cx", 0.0), f.get("cy", 0.0))
        elif f["op"] == "sweep":
            g["path"] = [[*turn(q[0], q[1]), q[2]] for q in f["path"]]
        elif f["op"] == "hole":
            g["x"], g["y"] = turn(f["x"], f["y"])
        out.append(g)
    return out


def _meter(f):
    """One large measure of the first feature: it grows in step with the whole drawing."""
    g = f[0]
    if g["op"] == "loft":
        return max(max(abs(s.get(k) or 0) for k in ("length", "width", "diameter", "z")) for s in g["sections"])
    if g["op"] == "revolve":
        return max(max(abs(r), abs(z)) for r, z in g["profile"])
    return max(g.get("diameter") or 0, g.get("width") or 0, max(abs(v) for p in g["path"] for v in p))


# What each drawing measures along its size's axis, in its own units, where that is not 100 (measured on the built solid).
SPAN: dict[str, float] = {"bird": 72.7414, "reindeer": 100.6537, "pirate_ship": 97.879, "submarine": 99.3453, "bed": 101.1, "drum": 83.2,
                          "treasure_chest": 113.8, "avocado": 86.4189, "atom": 95.9}
# How each object prints best, as the engine's own measure of the built solid finds it.
WAY: dict[str, str] = {
    "bird": "Print on its side with supports.",
    "reindeer": "Print upright with supports and a brim.", "chair": "Print on its side with supports and a brim.", "table": "Print turned over, on the table top.",
    "bed": "Print on its side, standing on the headboard, with supports.", "couch": "Print on its side, lying on its back, with supports.",
    "piano": "Print turned over, on its top, with supports.", "volcano": UPRIGHT, "bird_feeder": UPRIGHT}


def _fig(key, name, subject, draw, *, note, printing="", axis="height", default=80, lo=50, hi=160, own="", example=None, kind=None, prefix=True, small=True):
    """`span` is what the drawing measures along the size's axis, in its own units."""
    first = draw(Drawing(100))
    unit, span = _meter(first), SPAN.get(key, 100.0)
    assert unit >= .15*span and len(first) <= 24, (key, len(first))      # a Custom Part takes 24 features
    kind = kind or dict(height=HEIGHT, length=LENGTH, width=WIDTH, diameter=DIAMETER)[axis]
    return Recipe(key, name, (r"\b(?:(?:toy|model) )?(?:" + subject + r")\b" if prefix else r"\b(?:toy )?(?:" + subject + r")\b") + END, (Size(axis, axis, default, lo, hi, **kind),),
                  lambda p: draw(Drawing(p[axis]*100/span)), lambda f: {axis: _meter(f)*span/unit}, own=("toy model " if prefix else "toy ") + own,
                  notes=lambda *_: [note + (" " + SMALL if small else "")], example=example or ("an " if name[0] in "AEIOU" else "a ") + name.lower(), printing=WAY.get(key) or printing or _UP)


# ---------------------------------------------------------------------------- figures
def _stander(d, head=True, square_shoulders=False):
    """A plain standing figure, 100 high: two feet, two legs, a body, two arms, and a round head."""
    torso = [(38, -8, 8, -14.5, 14.5, 5), (70, -9.5, 9.5, -18, 18, 6)]
    if square_shoulders:
        # Finish the flare below the shoulder so the top meets a vertical side.
        torso.insert(1, (64, -9.5, 9.5, -18, 18, 6))
    parts = [_loft(d, torso)]
    for s in (-1, 1):
        parts += [_b(d, -7, 13, *sorted((s*2.5, s*13.5)), 0, 7, 3), _b(d, -6.5, 6.5, *sorted((s*3, s*13)), 3, 42, 2),
                  _rod(d, (0, s*19.5, 65), (2, s*24, 41), 9), _egg(d, 2.5, s*24.5, 38, 5.6, a0=-65, a1=65, n=6)]
    parts.append(_rod(d, (0, 0, 67), (0, 0, 77), 9))
    if head:
        parts.append(_egg(d, 0, 0, _top(100, 15), 15))
    return parts


def _person(d):
    return _stander(d, square_shoulders=True) + [_rod(d, (11, s*5.5, 87.5), (16, s*5.5, 87.5), 3.6) for s in (-1, 1)]


def _knight(d):
    helmet = _spin(d, [(0, 71), (13.5, 71), (14.8, 73), (14.8, 86), (12, 91.5), (6, 94.6), (0, 94.6)])
    return _stander(d, head=False) + [
        helmet, _rod(d, (-2.5, -2.2, 88.5), (-2.5, 2.2, 88.5), 23),                           # the helmet and its crest
        _b(d, 9, 17, -9, 9, 82, 85.6, cut=True), _b(d, 9, 17, -1.7, 1.7, 74.5, 83, cut=True),   # the visor's slits
        _spin(d, [(11, 44), (19.6, 44), (19.6, 49), (11, 49)]),                                  # a belt
        *[_egg(d, 0, s*19.5, 66, 8, a0=-60, a1=70, n=6) for s in (-1, 1)],                       # shoulder plates
        _loft(d, [(30, 1, 4, -30.5, -27), (44, -9, 14, -30.5, -27), (68, -9, 14, -30.5, -27)]),  # a shield on the arm at the viewer's side
        _rod(d, (2.5, -32.6, 54), (2.5, -27.5, 54), 9),
    ]


def _ninja(d):
    return _stander(d) + [
        _spin(d, [(9, 88), (18, 88), (18, 93), (9, 93)]),                              # the headband
        _rod(d, (16.6, -20, 84), (16.6, 20, 84), 7, True),                                         # the gap in the hood, over the eyes
        *[_loft(d, [(72, -27, -23, s*7 - 2, s*7 + 2), (76, -27, -23, s*7 - 2, s*7 + 2), (91.5, -19, -12, s*3 - 2, s*3 + 2)]) for s in (-1, 1)],   # the band's two ends
        _spin(d, [(11, 41), (19.2, 41), (19.2, 46.5), (11, 46.5)]),                             # a belt
        _b(d, 5, 12.6, -17.4, -8, 30, 45),                                                     # and its end, hanging
    ]


def _santa(d):
    hat = _rounds(d, [(76.5, 1.5, 0, 28), (88, -2, 0, 17), (95.5, -8, 0, 8.5)])
    return [_egg(d, 0, 0, 33, 28, a0=-72, a1=68, n=10),
            *[_b(d, -8, 19, *sorted((s*3.5, s*16.5)), 0, 9, 4) for s in (-1, 1)], *[_rod(d, (0, s*9.5, 5), (0, s*9.5, 22), 13) for s in (-1, 1)],
            _spin(d, [(24, 29.5), (30.2, 29.5), (30.2, 37), (24, 37)]), _b(d, 26, 32.4, -5.5, 5.5, 27.6, 38.9, 1.3),      # belt and buckle
            _egg(d, 1.5, 0, 65.5, 15), _spin(d, [(11, 73), (17.6, 73), (18.6, 75.5), (17.6, 79.4), (11, 79.4)], x=1.5),  # head, the hat's fur band
            hat, _egg(d, -11, 0, _top(100, 6.6), 6.6, n=7),                                                              # the hat and its bobble
            _loft(d, [(42.5, 12, 18, -4, 4, 1.5), (63, 6, 20.5, -13.5, 13.5, 3)]), _egg(d, 17.5, 0, 67.5, 3.8, n=6),      # beard and nose
            *[_rod(d, (0, s*21.5, 53), (9, s*27.5, 37), 10.5) for s in (-1, 1)], *[_egg(d, 10, s*28, 34.5, 6.4, n=6) for s in (-1, 1)]]


def _gnome(d):
    return [_egg(d, 0, 0, 25, 20, 22.5, a0=-66, a1=66, n=9),
            *[_b(d, -6, 20, *sorted((s*3, s*15)), 0, 8, 4) for s in (-1, 1)],
            _egg(d, 1, 0, 49, 13.2, n=8), _egg(d, 14.5, 0, 50.5, 5, n=6),
            _loft(d, [(18, 10, 15, -3, 3, 1), (44, 5, 15.6, -11, 11, 3), (50, 5, 15.6, -11, 11, 3)]),
            _rounds(d, [(52, 0, 0, 33), (55.6, 0, 0, 33), (76, -1.5, 0, 17.5), (100, -4, 0, 4.4)], smooth=False),
            *[_rod(d, (0, s*15.5, 40), (6, s*21.5, 24), 8.6) for s in (-1, 1)], *[_egg(d, 6.8, s*22, 21.5, 5.4, n=6) for s in (-1, 1)]]


def _monster(d):
    eyes = [(9, -17, 85, 7.4), (10, 0, _top(100, 8.4), 8.4), (9, 17, 85, 7.4)]
    return [_egg(d, 0, 0, 39, 31, 36, a0=-74, a1=70, n=11),
            *[_b(d, -8, 24, *sorted((s*6, s*24)), 0, 8, 4) for s in (-1, 1)],
            _rod(d, (30.7, -30, 34), (30.7, 30, 34), 13, True),                                                # a wide mouth
            *[_loft(d, [(32.5, 23.5, 26, y - 1.6, y + 1.6), (42.6, 21, 29.4, y - 4, y + 4)]) for y in (-9, 9)],   # two teeth from above
            _loft(d, [(25.6, 21, 29, -4, 4), (33.6, 23.2, 25.8, -1.6, 1.6)]),                              # one from below
            *[_rod(d, (5, y*.62, 66), (x, y, z), 6) for x, y, z, _ in eyes], *[_egg(d, x, y, z, r, n=7) for x, y, z, r in eyes],
            *[_rod(d, (x + r - 2.6, y, z), (x + r + 1.4, y, z), r*.8) for x, y, z, r in eyes],       # pupils that stand out
            *[_rod(d, (2, s*26, 43), (8, s*41, 59), 7) for s in (-1, 1)], *[_egg(d, 8.6, s*42.4, 60.5, 5.6, n=6) for s in (-1, 1)],
            _tube(d, [(-20, 0, 12), (-44, 0, 12), (-48, 0, 30)], 7, bend=6), _egg(d, -48.4, 0, 31.5, 4.8, n=6)]                                   # a tail


def _dragon(d):
    wings = []
    for s in (-1, 1):
        wings += [_loft(d, [(40, -13, -8, *sorted((s*5, s*10))), (62, -20, -15, *sorted((s*7, s*31))), (91, -28, -23.4, *sorted((s*11, s*52)))]),
                  _rod(d, (-30, s*28, 50.5), (-4, s*28, 50.5), 15, True), _rod(d, (-36, s*45, 69), (-10, s*45, 69), 15, True)]
    return [_egg(d, 0, 0, 26.2, 22, 27, a0=-72, a1=70, n=10),
            *[_b(d, 2, 27, *sorted((s*9, s*22)), 0, 7, 3) for s in (-1, 1)], *[_egg(d, 3, s*16.5, 14, 12.6, a0=-66, a1=70, n=7) for s in (-1, 1)],
            _loft(d, [(40, -8, 14, -11, 11, 8), (62, 5, 22, -7.5, 7.5, 6), (81, 13, 28, -6.5, 6.5, 5)], smooth=True),          # chest and neck
            _b(d, 11, 41, -8.6, 8.6, 76, 91, 5), _b(d, 30, 51, -6.2, 6.2, 76.6, 86.4, 3),        # no mouth line: the dragon keeps one feature free for an added hole
            *[_egg(d, 23, s*7.6, 89.5, 3.6, n=6) for s in (-1, 1)],
            *[_rounds(d, [(87, 14, s*5, 7.4), (100, 10, s*6, 5)], smooth=False) for s in (-1, 1)],                             # horns
            *wings,
            _loft(d, [(.6, -63, -46, -4.2, 4.2), (24, -30, -11, -9, 9)]), _loft(d, [(0, -74, -56, -7.5, 7.5), (3.2, -74, -56, -7.5, 7.5), (11, -65, -57, -2.6, 2.6)]),   # tail and its tip
            *[_loft(d, [(z, x - 4.4, x + 4, -2.2, 2.2), (z + 9, x - 5.6, x - 2.4, -1.7, 1.7)]) for x, z in ((-4, 46), (3, 58), (10, 71))]]   # back plates


def _bird(d):
    return [_rod(d, (-12, 0, 25), (8, 0, 31), 40), _egg(d, -12.6, 0, 25, 21.6, n=8), _egg(d, 8.6, 0, 31, 22.4, n=9),
            _egg(d, 19, 0, 58, 15.5, n=8),
            _loft(d, [(53, 30, 45, -4.6, 4.6), (55.4, 30, 45, -4.6, 4.6), (61, 30, 35, -3, 3)]),                                                    # beak
            *[_rod(d, (25, s*9, 62.5), (25, s*15.6, 62.5), 4.6) for s in (-1, 1)],                                                 # eyes
            *[_loft(d, [(z, x0, x1, *sorted((s*17, s*24))) for z, x0, x1 in ((17, -28, -6), (21, -28, -6), (41, -21, 12), (45, -21, 12))]) for s in (-1, 1)],    # wings
            _loft(d, [(25, -34, -13, -8, 8), (41, -57, -40, -10.5, 10.5), (45, -57, -40, -10.5, 10.5)]),                                                      # tail
            *[_rod(d, (2, s*8, 1), (0, s*8, 15), 6.4) for s in (-1, 1)], *[_b(d, -5, 16, *sorted((s*3.6, s*12.4)), 0, 4, 2.4) for s in (-1, 1)]]


def _reindeer(d):
    antlers = []
    for s in (-1, 1):
        antlers += [_rod(d, (23, s*4, 77), (18, s*13, 90), 4.4), _rod(d, (18.4, s*12.4, 89), (12, s*18, 99), 4),
                    _rod(d, (20.4, s*8.6, 84), (30, s*12, 94), 3.8), _rod(d, (16, s*15, 93.4), (23, s*22, 99), 3.8)]
    legs = [part for x in (-22, 12) for y in (-7, 7) for part in (_b(d, x - 3.5, x + 3.5, y - 3.2, y + 3.2, 0, 38),)]
    return [_b(d, -28, 18, -11, 11, 33, 56, 10), *legs,
            _loft(d, [(50, 7, 22, -6, 6, 3), (75, 19, 31, -5, 5, 2.5)]), _b(d, 17, 38, -6.6, 6.6, 68, 80.4, 4), _b(d, 31, 48, -5, 5, 66, 75.4, 3),
            _egg(d, 48.4, 0, 72.6, 3.8, n=6),
            *[_loft(d, [(75, 19, 24.6, *sorted((s*4, s*7.4))), (81, 17.6, 23, *sorted((s*9, s*14))), (84.5, 17.6, 23, *sorted((s*9, s*14)))]) for s in (-1, 1)],        # ears
            *antlers, _b(d, -33, -27, -2.6, 2.6, 45, 57)]


# ---------------------------------------------------------------------------- things
# "a bed for my gecko", "a hat for my cat", "a bike for my kid" ask for the real thing, which a small model is not; a doll's is.
_REAL = r"(?!\s+(?:for|to)\b(?!\s+(?:(?:my|a|an|the|our)\s+)?(?:doll|toy|model|diorama|miniature)))"


def _ship(d):
    def sail(x, half, z0, z1):
        return _loft(d, [(z0, x, x + 3.6, -half, half), (z0 + 2.6, x, x + 3.6, -half, half), ((z0 + z1)/2, x + 2.6, x + 6.2, -half, half),
                         (z1 - 2.6, x, x + 3.6, -half*.86, half*.86), (z1, x, x + 3.6, -half*.86, half*.86)])     # bellied, and square at both ends
    return [_loft(d, [(0, -36, 30, -8, 8, 4), (17, -46, 41, -14, 14, 5), (21, -46, 41, -14, 14, 5)]),
            _b(d, -45, -21, -12.4, 12.4, 15, 33, 2), _b(d, 19, 39, -10, 10, 15, 26, 2),
            _slice(d, 23, 15.5, 43, 1.2, -1, 30), _slice(d, 43, -1.2, 23, -15.5, -1, 30),          # the bow comes to a point
            _rod(d, (-5, 0, 15), (-5, 0, 100), 4.6), _rod(d, (13, 0, 15), (13, 0, 80), 4.2),       # two masts
            sail(-4.2, 18, 38, 64), sail(-4.2, 13.5, 67.5, 86), sail(13.6, 15, 34, 56), sail(13.6, 11, 59.5, 74),
            _b(d, -16, -4.6, -1.7, 1.7, 90, 99.2),                                                # a plain flag
            _rod(d, (28, 0, 23), (51, 0, 33.6), 4.2),                                             # the spar at the bow
            _spin(d, [(0, 84), (6.4, 84), (6.4, 89), (0, 89)], x=-5),                             # a lookout
            *[_rod(d, (x, -20, 11), (x, 20, 11), 4.6, True) for x in (-28, -12, 4)]]              # round windows


def _submarine(d):
    return [_rod(d, (-30, 0, 23), (26, 0, 23), 30), _egg(d, 26.6, 0, 23, 15.9, n=9), _egg(d, -30.6, 0, 23, 15.7, n=8),
            _rod(d, (-54, 0, 23), (-30, 0, 23), 9),
            _b(d, -57, -52.4, -1.9, 1.9, 9, 37), _b(d, -56.6, -52.8, -14, 14, 21, 25),            # the screw
            _b(d, -44, -31, -2, 2, 5, 41.6, 1.5), _b(d, -43.6, -31.4, -22, 22, 21.4, 24.6, 1.5),    # tail fins
            _b(d, -6, 17, -5.4, 5.4, 30, 52, 5), _b(d, 0, 9, -14, 14, 42, 45.4, 1.5),              # the tower and its planes
            _tube(d, [(7, 0, 48), (7, 0, 64), (15, 0, 64)], 3.8, bend=3.4),                       # a periscope
            *[_rod(d, (x, -16.8, 24.4), (x, 16.8, 24.4), 8.4) for x in (-18, -2, 14)],            # round windows
            _b(d, -22, 22, -5.4, 5.4, 0, 12, 2)]                                                  # a keel to stand on


def _planet(d):
    r, zc = 36, _top(100, 36)
    def crater(az, el, size):
        a, e = math.radians(az), math.radians(el)
        k = r + .5*size
        return dict(_egg(d, k*math.cos(e)*math.cos(a), k*math.cos(e)*math.sin(a), zc + k*math.sin(e), size, n=6), mode="cut")
    return [_egg(d, 0, 0, zc, r, n=14), _spin(d, [(0, 0), (22, 0), (22, 3.4), (9, 7), (6.4, zc - 31), (0, zc - 31)]),
            crater(-20, 20, 11), crater(-75, -8, 7.5), crater(28, 48, 6.4), crater(48, -4, 9), crater(-50, 52, 5), crater(-115, 30, 8.4), crater(110, 18, 10)]


def _chair(d):
    return [_b(d, -22, 22, -22, 22, 42, 49.6, 3),
            *[_b(d, 14.6, 21, *sorted((s*14.6, s*21)), 0, 45) for s in (-1, 1)], *[_b(d, -21, -14.6, *sorted((s*14.6, s*21)), 0, 100) for s in (-1, 1)],
            *[_b(d, -19.6, -16, -17, 17, z, z + 9) for z in (59, 73.5, 88)],
            _b(d, 16, 19.6, -17, 17, 17, 21.4), *[_b(d, -17, 17, *sorted((s*16, s*19.6)), 15, 19.4) for s in (-1, 1)]]


def _table(d):
    legs = [_loft(d, [(0, x - 2.6, x + 2.6, y - 2.6, y + 2.6), (46, x - 4, x + 4, y - 4, y + 4)]) for x in (-41, 41) for y in (-23, 23)]
    return [_b(d, -50, 50, -31, 31, 45, 51.6, 2.4), *legs,
            *[_b(d, -40, 40, *sorted((s*21, s*24.4)), 36, 46.4) for s in (-1, 1)], *[_b(d, *sorted((s*39, s*42.4)), -22, 22, 36.6, 46.2) for s in (-1, 1)]]


def _bed(d):
    return [_b(d, -50, 50, -25, 25, 9, 20, 1.5),
            _b(d, -49.4, -44, -27, 27, 0, 52, 2.4), _b(d, 44, 49.4, -27, 27, 0, 30, 2.4),   # head and foot
            _b(d, -46.6, 46.6, -23, 23, 17, 28.6, 4),                                             # mattress
            *[_b(d, -42, -25, y - 9.6, y + 9.6, 26, 33.4, 4.5) for y in (-11.4, 11.4)],             # two pillows
            _b(d, -15, 47.4, -24.2, 24.2, 16, 30.4, 3.4), _b(d, -20, -11, -23.8, 23.8, 27.6, 32.6, 2),   # a blanket and its fold
            *[_egg(d, -46.7, s*24, 54.6, 4.4, n=6) for s in (-1, 1)]]


def _couch(d):
    return [_b(d, -19, 20, -47, 47, 6, 24, 3), _b(d, -24, -8, -48, 48, 9, 58, 4),
            *[_b(d, -21.6, 21.6, *sorted((s*37, s*50)), 7, 39, 5.6) for s in (-1, 1)],
            *[_b(d, -10, 23, *sorted((s*1.2, s*36.4)), 21, 31.4, 4.4) for s in (-1, 1)],             # seat cushions
            *[_b(d, -13, -2.4, *sorted((s*1.6, s*36)), 29, 53, 3) for s in (-1, 1)],                 # back cushions
            *[_b(d, x - 3.2, x + 3.2, y - 3.2, y + 3.2, 0, 8) for x in (-17, 15) for y in (-42, 42)]]


def _piano(d):
    white = 86/14
    blacks = [-43 + white*(k + 7*o) for o in (0, 1) for k in (1, 2, 4, 5, 6)]
    return [_b(d, -17, 5, -48, 48, 0, 79, 1.5), _b(d, -19, 7.4, -50, 50, 77, 82.4, 1.5),
            _b(d, 3, 23, -46.4, 46.4, 39, 46.4, 1.2), _b(d, 6.4, 22, -43.6, 43.6, 45, 49),         # the key bed and the white keys
            *[_b(d, 6.8, 16, y - 1.7, y + 1.7, 47.6, 52.4) for y in blacks],
            *[_b(d, 16, 21.4, *sorted((s*39.6, s*45)), 0, 40.4) for s in (-1, 1)],                  # legs
            _b(d, 3, 7.4, -21, 21, 55, 68),                                                         # a music desk
            *[_b(d, 3, 11.4, y - 2.2, y + 2.2, 1.4, 4.2) for y in (-5, 5)]]                         # pedals


def _drum(d):
    ropes = []
    for k in range(12):
        a0, a1 = math.radians(30*k), math.radians(30*k + 30)
        z0, z1 = (8.4, 41.6) if k % 2 == 0 else (41.6, 8.4)
        ropes.append(_rod(d, (39*math.cos(a0), 39*math.sin(a0), z0), (39*math.cos(a1), 39*math.sin(a1), z1), 3.8))
    return [_spin(d, [(0, 0), (40, 0), (41.6, 1.6), (41.6, 7), (38, 8), (38, 42), (41.6, 43), (41.6, 48.4), (40, 50), (38.4, 50), (37.6, 48), (0, 48)]),
            *ropes,
            _rod(d, (-35.5, -19.5, 51.2), (36, -5, 51.2), 4.6), _egg(d, 37, -4.8, 51.2, 3.7, n=5),      # two sticks across the rim
            _rod(d, (-32, 24.8, 51.6), (33, 9, 51.6), 4.6), _egg(d, 34, 8.8, 51.6, 3.7, n=5)]


def _trumpet(d):
    valves = []
    for z in (58, 67.5, 77):
        valves += [_rod(d, (-14.5, 0, z), (12.5, 0, z), 7.6), _rod(d, (-21, 0, z), (-13, 0, z), 3.4), _rod(d, (-23.6, 0, z), (-20, 0, z), 7)]
    return [_spin(d, [(0, 0), (22, 0), (22, 2.4), (15.5, 5), (10.5, 10), (7.2, 17), (5, 26), (3.6, 38), (0, 38)], x=8),
            _tube(d, [(-10, 0, 97), (-10, 0, 46), (-1, 0, 46), (-1, 0, 90), (8, 0, 90), (8, 0, 34)], 4.6, bend=4.4),
            *valves, _rounds(d, [(92.6, -10, 0, 5.4), (97, -10, 0, 9.4), (100, -10, 0, 9.4)], smooth=False)]


def _hat(d):
    return [_spin(d, [(0, 0), (44, 0), (50, 4), (50, 8), (47.4, 8), (43, 4.4), (29.6, 4.4), (29.6, 11.4), (26.6, 11.4), (24.4, 33), (21, 37.4), (12, 35.4), (4, 33.6), (0, 33.6)]),
            *[dict(_egg(d, 23, s*12, 35.6, 8.4, n=6), mode="cut") for s in (-1, 1)]]


def _shoe(d):
    """A low sneaker: one thick sole, a long toe, an opening low at the ankle, a tongue and four laces."""
    laces = [_rod(d, (x, -9, z), (x, 9, z), 3.4) for x, z in ((28, 21.5), (20, 24.6), (12, 27.8), (4, 30.9))]
    return [_b(d, -50, 50, -17, 17, 0, 8.4, 15),                                                                                # the sole
            _loft(d, [(7, -47.4, 47.4, -15.4, 15.4, 14), (19, -46.6, 38, -14.4, 14.4, 12.5)]),                                  # the toe
            _loft(d, [(18, -46.2, 36, -13.8, 13.8, 12), (33, -45.4, -2, -12.6, 12.6, 10)]),                                     # the sides, sloping up under the laces
            _b(d, -40, -9, -8, 8, 22, 44, 7, cut=True),                                                                         # the opening
            _b(d, -11.5, -4.6, -7.2, 7.2, 25, 39.6, 2), *laces,                                                                 # the tongue
            *[_b(d, x, x + 2.6, -19, 19, -1, 3.2, cut=True) for x in (-38, -24, -10, 4, 18, 32)]]


def _toilet(d):
    return [_loft(d, [(0, -23, 14, -13, 13, 10), (5, -23, 14, -13, 13, 10), (18, -21, 12, -10, 10, 8),
                      (30, -23, 20, -14, 14, 12), (44, -24, 39, -20, 20, 19)]),
            _b(d, -41, -10, -20, 20, 35, 44.6, 3), _b(d, -40, -18, -22, 22, 40, 92, 3), _b(d, -42, -16, -24, 24, 90, 96.6, 3),
            _rod(d, (-29, 0, 95), (-29, 0, 100), 8.4),
            _b(d, -25.6, 42, -23, 23, 43, 48.4, 21), _b(d, -8, 25, -12, 12, 40, 49.4, 11.5, cut=True),
            _b(d, -21, -14.6, -21.4, 21.4, 46, 86, 2.4)]


def _volcano(d):
    hill = [(50, 2.4), (41, 11), (31, 29), (23, 47), (17, 63), (13, 74)]
    def flow(a, bends, n):
        pts = []
        for (r, z), b in zip(([(10.6, 75.4)] + hill[::-1])[:n], bends):
            w = math.radians(a + b)
            pts.append((r*math.cos(w), r*math.sin(w), z + .6))
        return pts
    flows = [(flow(-35, (0, 0, 9, -7, 8, 0), 6), 7.4), (flow(50, (0, 0, -10, 8, 0), 5), 6.6), (flow(-125, (0, 0, 8, -9), 4), 6.2)]
    return [_spin(d, [(0, 0), (50, 0), *hill, (9.5, 74.6), (7, 68), (3, 63), (0, 63)]),
            _egg(d, 0, 0, 66, 9.4, 5.6, n=6),                                                        # lava in the crater
            *[_tube(d, pts, dia, bend=dia*.7) for pts, dia in flows], *[_egg(d, pts[-1][0], pts[-1][1], pts[-1][2] + 1.3, dia*.74, n=7) for pts, dia in flows]]


def _lighthouse(d):
    return [_spin(d, [(0, 0), (30, 0), (30, 3.6), (24, 9), (15, 9), (10.4, 62), (15.4, 62), (15.4, 65.4), (8.6, 65.4), (8.6, 80), (11.6, 80), (11.6, 82.4), (2.4, 93),
                      (1.8, 93), (1.8, 95.6), (3.2, 96.8), (3.2, 98.8), (1.6, 100), (0, 100)]),
            _spin(d, [(9, 22), (15.2, 22), (14.2, 33), (9, 33)]), _spin(d, [(7, 44), (13.2, 44), (12.3, 55), (7, 55)]),      # two raised bands
            _b(d, -10.2, 10.2, -1.6, 1.6, 64, 81), _b(d, -1.6, 1.6, -10.2, 10.2, 64.4, 80.6),                                    # the lamp room's four bars
            _b(d, 10, 16.4, -3.4, 3.4, 8, 21),                                                                                   # a door that stands out
            _rod(d, (9, 0, 38.6), (13.8, 0, 38.6), 4.4), _rod(d, (0, -13.8, 38.6), (0, -9, 38.6), 4.4)]                          # two round windows, standing out


def _chest(d):
    straps = [part for y in (-27, 27) for part in (_rod(d, (0, y - 3.6, 36), (0, y + 3.6, 36), 62), _b(d, -30.6, 30.6, y - 3.2, y + 3.2, 0, 36.4))]
    return [_b(d, -30, 30, -48.6, 48.6, 0, 36, 2), _rod(d, (0, -48, 36), (0, 48, 36), 59),
            _b(d, -31.6, 31.6, -50, 50, 32.6, 38, 2.6), *straps,
            _b(d, 29, 34.6, -5.4, 5.4, 23, 41, 1.4), _rod(d, (32, 0, 30), (36, 0, 30), 3.4, True),
            *[_tube(d, [(-9, s*48, 19), (-9, s*55, 19), (9, s*55, 19), (9, s*48, 19)], 3.8, bend=3.2) for s in (-1, 1)]]


def _pineapple(d):
    r, zc = 27, 27*math.sin(math.radians(66))
    top = 2*zc
    cuts = []
    for lean in (-55, 55):                              # two families of leaning rings cross on the ball
        t = math.radians(lean)
        normal, up = (0, -math.sin(t), math.cos(t)), (0, math.cos(t), math.sin(t))
        for h in (-9, 0, 9):                             # each ring stops short of closing, at the back
            middle, ring = tuple(h*v + c for v, c in zip(normal, (0, 0, zc))), math.sqrt(r*r - h*h)
            cuts.append(_arc(d, middle, (1, 0, 0), up, ring, -175, 175, 3.8 if lean > 0 else 3.1, n=8, cut=True))     # two widths: equal tubes that cross are a knife edge
    leaves = [_rounds(d, [(top - 3, 0, 0, 15), (top + 22, 0, 0, 9), (100, 0, 0, 3)], smooth=False)]
    for k in range(5):
        a = math.radians(72*k + 20)
        c, n = math.cos(a), math.sin(a)
        leaves.append(_rounds(d, [(top - 4, 6*c, 6*n, 10), (top + 10, 12*c, 12*n, 9), (top + 24, 15*c, 15*n, 6)], smooth=False))
    return [_egg(d, 0, 0, zc, r, a0=-66, a1=66, n=11), *cuts, *leaves]


def _pear(grow=0.0):
    """Half the outline of an avocado standing on its broad end: a big round below, a small one above and straight sides between. `grow` moves it outward."""
    big, small, low, high = 30 + grow, 15 + grow, 27, 72
    lean, foot = math.degrees(math.asin(15/(high - low))), -math.degrees(math.asin(low/big))        # it stands on a flat at height 0
    under = [(big*math.cos(math.radians(a)), low + big*math.sin(math.radians(a))) for a in (foot + (lean - foot)*i/9 for i in range(10))]
    over = [(small*math.cos(math.radians(a)), high + small*math.sin(math.radians(a))) for a in (lean + (74 - lean)*i/6 for i in range(7))]
    return under + over


def _avocado(d):
    """Half an avocado standing on its broad end, the cut face to the front: one smooth outline, a groove where the skin meets the flesh, and the stone."""
    outline = _pear()
    lean, face, inset = math.degrees(math.asin(15/45)), -1.0, 4.4
    def on(middle, r, a):
        return (r*math.cos(math.radians(a)), face, middle + r*math.sin(math.radians(a)))
    rim = [_arc(d, (0, face, 27), (1, 0, 0), (0, 0, 1), 30 - inset, 177 - lean, 232, 3.0, n=3, cut=True),               # round the broad end, on both sides:
           _arc(d, (0, face, 27), (1, 0, 0), (0, 0, 1), 30 - inset, 308, 363 + lean, 3.0, n=3, cut=True),               # it stops short of the flat it stands on
           _arc(d, (0, face, 72), (1, 0, 0), (0, 0, 1), 15 - inset, lean - 3, 183 - lean, 3.0, n=4, cut=True),        # round the narrow end
           *[_rod(d, on(27, 30 - inset, a), on(72, 15 - inset, a), 2.5, cut=True) for a in (lean, 180 - lean)]]         # and the two straight sides
    return [_spin(d, [(0, outline[0][1]), *outline, (0, outline[-1][1])]),
            _b(d, -45, 45, -45, face, -5, 95, cut=True),                                            # cut in half: the face is flat
            *rim,                                                                                   # a groove where the skin meets the flesh
            _egg(d, 0, 2.8, 27, 12.6, n=8)]                                                           # the stone


def _atom(d):
    zc, r = 56, 38
    def half(tilt, up):
        t = math.radians(tilt)
        return _arc(d, (0, 0, zc), (1, 0, 0), (0, up*math.cos(t), up*math.sin(t)), r, 5, 175, 3.8)
    def on(tilt, deg):
        t, a = math.radians(tilt), math.radians(deg)
        return r*math.cos(a), r*math.sin(a)*math.cos(t), zc + r*math.sin(a)*math.sin(t)
    return [_spin(d, [(0, 0), (24, 0), (24, 3.6), (9, 7.4), (0, 7.4)]), _rod(d, (0, 0, 6), (0, 0, zc), 5.4),
            _egg(d, 0, 0, zc, 10, n=8), *[_egg(d, x, y, zc + z, 6.4, n=6) for x, y, z in ((6, 5, 5), (-6, 4, -5), (2, -7, 3))],
            *[half(tilt, up) for tilt in (90, 30, 150) for up in (-1, 1)],
            *[_egg(d, s*r, 0, zc, 5.6, n=6) for s in (-1, 1)],
            *[_egg(d, *on(tilt, deg), 5.2, n=6) for tilt, deg in ((90, 58), (30, 118), (150, -112))]]


def _dna(d):
    r, z0, z1, turns = 15, 6, 97, 1.5
    def at(i, n, shift):
        a = 2*math.pi*turns*i/n + shift
        return r*math.cos(a), r*math.sin(a), z0 + (z1 - z0)*i/n
    strands = [_tube(d, [at(i, 18, shift) for i in range(19)], 6.4, spline=True) for shift in (0, math.pi)]
    rungs = [_rod(d, at(i + .5, 10, 0), at(i + .5, 10, math.pi), 3.8) for i in range(10)]
    return [_spin(d, [(0, 0), (25, 0), (25, 4), (21, 8.4), (0, 8.4)]), *strands, *rungs, _spin(d, [(0, 95), (19.6, 95), (19.6, 100), (0, 100)])]


def _swirl(d):
    return [_spin(d, [(0, 0), (31, 0), (38, 5), (40, 12), (37, 19), (30.6, 22.4), (30, 26), (32, 32), (29.6, 39), (22.6, 42.6), (22, 46.4), (23.6, 52), (20.4, 58),
                      (14.4, 61), (13.8, 64.6), (14.6, 69), (11, 75), (0, 75)]),
            _rounds(d, [(71, 0, 0, 20), (87, 2.6, 0, 11.4), (100, 7, 0, 7)])]


_SOLID = "One solid, simple model: nothing moves."
FIGS = (
    _fig("person", "Person", "person|human|man|woman|stick ?man|little guy", _person, lo=65, own="human man woman stickman guy figure",
         note="A plain standing figure with two dots for eyes, of nobody in particular. " + _SOLID, printing="Print upright with supports."),
    _fig("knight", "Knight", "knight(?: in armou?r)?", _knight, own="armor armour",
         note="FORGE's own knight: a helmet with a crest and a shield on one arm. No sword or other weapon. " + _SOLID, printing="Print upright with supports."),
    _fig("ninja", "Ninja", "ninja", _ninja,
         note="FORGE's own ninja: a hood open over the eyes, a headband and a belt. No weapons. " + _SOLID, printing="Print upright with supports."),
    _fig("santa", "Santa", "santa(?: claus)?|father christmas", _santa, own="claus father christmas", example="a santa",
         note="FORGE's own Santa: a round figure with a beard, a belt and a hat with a bobble. " + _SOLID, printing="Print upright with supports."),
    _fig("garden_gnome", "Garden gnome", "(?:garden )?gnome", _gnome, own="garden",
         note="FORGE's own gnome under a tall pointed hat. It is a small model, not a garden statue made for the weather. " + _SOLID, printing="Print upright with supports."),
    _fig("monster", "Monster", "(?:friendly |silly |little )?monster", _monster, own="friendly silly little",
         note="FORGE's own monster: three eyes on stalks, a wide mouth with three teeth, two arms and a tail. " + _SOLID, printing="Print upright with supports."),
    _fig("dragon", "Dragon", r"dragon", _dragon, prefix=False, lo=65,
         note="FORGE's own dragon, sitting up: two wings, two horns, plates down its back and a tail with a pointed tip. " + _SOLID, printing="Print upright with supports."),
    _fig("bird", "Bird", "(?:song ?)?bird|birdie|sparrow|robin", _bird, lo=55, own="song songbird birdie sparrow robin",
         note="A small perching bird with a beak, two wings and a tail, of no particular kind. " + _SOLID, printing="Print upright with supports."),
    _fig("reindeer", "Reindeer", "reindeer|deer|stag", _reindeer, own="deer stag antlers",
         note="A standing reindeer with branching antlers. The antlers are thin: print it large or handle it gently. " + _SOLID, printing="Print upright with supports."),
)

THINGS = (
    _fig("pirate_ship", "Pirate ship", "pirate ship|sailing ship|galleon", _ship, axis="length", default=100, lo=60, hi=180, own="sailing galleon sails masts",
         note="A solid sailing ship: two masts, four sails, a plain flag and round windows. No cannons, no crew and no skull on the flag. It does not float upright. " + _SOLID, printing=_UP),
    _fig("submarine", "Submarine", "submarine|sub", _submarine, axis="length", default=100, lo=60, hi=180,
         note="A solid submarine on a keel: a tower with a periscope, round windows, tail fins and a screw that does not turn. Not a bath toy: it does not dive. " + _SOLID, printing=_UP),
    _fig("planet", "Planet", "planet|moon|globe", _planet, own="moon globe craters", note="A ball with seven craters on a stand, like no planet in particular. Not to scale. " + _SOLID, printing=_UP),
    _fig("chair", "Chair", "chair" + _REAL, _chair, note="A model of a wooden chair with three slats in its back. A model to look at: far too small and too weak to sit on. " + _SOLID, printing=_UP),
    _fig("table", "Table", "table" + _REAL, _table, axis="length", default=100, lo=60, hi=180, note="A model of a table with four tapered legs. A model to look at, not furniture: nothing about its strength is known. " + _SOLID, printing=_UP),
    _fig("bed", "Bed", "bed" + _REAL, _bed, axis="length", default=100, lo=60, hi=180, note="A model of a bed with two pillows and a blanket, all one solid. A model to look at, not furniture. " + _SOLID, printing=_UP),
    _fig("couch", "Couch", "(?:couch|sofa|settee)" + _REAL, lambda d: _quarter(_couch(d), -1), axis="width", default=100, lo=60, hi=180, own="sofa settee",
         note="A model of a couch with two seat cushions. The width is from arm to arm. A model to look at, not furniture. " + _SOLID, printing=_UP),
    _fig("piano", "Piano", "(?:upright )?piano" + _REAL, lambda d: _quarter(_piano(d), -1), axis="width", default=100, lo=60, hi=180, own="upright keys",
         note="A model of an upright piano with ten black keys on a plain white strip. The keys do not move and it makes no sound. " + _SOLID, printing=_UP),
    _fig("drum", "Drum", "(?:toy |snare |marching )?drum", _drum, axis="diameter", default=80, lo=50, hi=160, own="snare marching sticks",
         note="A model of a drum with a zigzag cord and two sticks lying on it, all one solid. It is solid inside and makes no sound. " + _SOLID, printing=_UP),
    _fig("trumpet", "Trumpet", "trumpet|bugle|cornet", _trumpet, default=110, lo=70, hi=200, own="bugle cornet horn",
         note="A model of a trumpet standing on its bell, with three valves that do not move. It is solid and cannot be played. " + _SOLID, printing=_UP),
    _fig("hat", "Hat", "(?:(?:brimmed )?hat|fedora)" + _REAL, _hat, axis="diameter", default=90, lo=50, hi=180, own="brimmed fedora brim band",
         note="A solid model of a brimmed hat with a band and a pinched crown. It is solid inside: not a hat to wear. " + _SOLID, printing=_UP),
    _fig("shoe", "Shoe", "(?:shoe|sneaker|trainer)" + _REAL, _shoe, axis="length", default=100, lo=60, hi=180, own="sneaker trainer laces low",
         note="A model of a low sneaker with a thick sole, a tongue and four laces, and no maker's marks. Not footwear: it is rigid and far too small. " + _SOLID, printing=_UP),
    _fig("toilet", "Toilet", "(?:toilet|loo)" + _REAL, _toilet, own="loo", note="A model of a toilet with its lid up. The bowl is a shallow recess: it has no drain and nothing flushes. " + _SOLID, printing=_UP),
    _fig("volcano", "Volcano", "volcano", _volcano, axis="diameter", default=100, lo=60, hi=180, own="crater lava",
         note="A solid cone with a crater and three streams of lava down its sides. Nothing erupts: no chamber for baking soda. " + _SOLID, printing=_UP),
    _fig("lighthouse", "Lighthouse", "lighthouse", _lighthouse, default=110, lo=60, hi=200,
         note="A solid tower on a rock with two bands, a gallery, a lamp room with four bars, and a door and two round windows that stand out. No light inside and no room for one. " + _SOLID, printing=_UP),
    _fig("treasure_chest", "Treasure chest", "(?:treasure|pirate) chest", lambda d: _quarter(_chest(d), -1), axis="width", default=90, lo=55, hi=180, own="pirate lock straps",
         note="A closed chest with a rounded lid, two straps, a lock plate and two handles, all one solid: the lid does not open and nothing fits inside. " + _SOLID, printing=_UP),
    _fig("pineapple", "Pineapple", "pineapple", _pineapple, default=90, lo=60, hi=180, own="fruit leaves",
         note="A solid pineapple: crossing grooves on the body and a crown of six leaves. A model to look at, not food. " + _SOLID, printing=_UP),
    _fig("avocado", "Avocado half", "(?:half (?:of )?an? )?avocado(?: half)?", _avocado, own="half stone pit", example="an avocado",
         note="Half an avocado standing on its broad end, the cut face to the front with the stone in it, all one solid: the stone does not come out. A model to look at, not food. " + _SOLID, printing=_UP),
    _fig("atom", "Atom", "atom(?: model)?", _atom, default=100, lo=70, hi=180, own="nucleus electrons orbits",
         note="The picture-book atom on a stand: a nucleus of four balls, three rings and five electrons, all one solid. Real atoms do not look like this. " + _SOLID, printing=_UP),
    _fig("dna_helix", "DNA helix", "dna(?: (?:double )?helix| strand| model)?|double helix", _dna, default=110, lo=70, hi=200, own="double strand", example="a dna helix",
         note="A double helix of one and a half turns between two discs, with ten straight rungs. Not to scale and no sequence. " + _SOLID, printing=_UP),
    _fig("poop_swirl", "Poop swirl", "(?:pile of )?(?:poop|poo|turd)(?: swirl| emoji)?", _swirl, default=60, lo=45, hi=140, own="poo turd pile emoji swirl", example="a poop swirl",
         note="A swirled pile in three tiers with a curled tip. No face, and not a copy of anybody's emoji. " + _SOLID, printing=_UP),
)


# ---------------------------------------------------------------------------- flat outlines
def _bike(d):
    return [d.circle(-32, 0, 18), d.bore(-32, 0, 25), d.circle(32, 0, 18), d.bore(32, 0, 25), d.circle(-32, 0, 4.6), d.circle(32, 0, 4.6),
            d.strip(-32, 0, -6, -2, 4.6), d.strip(-32, 0, -12, 24, 4.6), d.strip(-6, -2, -12.6, 27, 5), d.strip(-12, 24, 19, 26, 5), d.strip(-6, -2, 20, 22, 5),
            d.strip(20.5, 30, 32, 0, 5), d.slab(-20, -5, 26.4, 31, 2), d.strip(20.5, 29, 17.5, 37, 4.6), d.strip(11, 37.4, 22, 36.4, 4.6),
            d.circle(-6, -2, 6.4), d.strip(-6, -2, 0, -11, 4.2), d.slab(-3.4, 5, -13.4, -9.6, 1.4)]


def _foot(d):
    toes = ((41.5, 11.5, 8.5), (42, -1.5, 5.8), (38, -11.5, 5.4), (32.5, -19.5, 5), (24.5, -23.5, 4.6))
    return [d.slab(-37, 16, -12, 12), d.circle(-37, 0, 13), d.circle(22, -2, 20), d.bore(-11, -26, 34), *[d.circle(*toe) for toe in toes]]


def _thumb(d):
    return [d.slab(-50, 20, -30, 14, 3), d.slab(-28, 30, -32, 16, 9), *[d.slab(10, 50, y, y + 12.4, 6) for y in (-31.2, -19.7, -8.2, 3.3)],
            d.strip(-10, 8, -4, 50, 17), d.circle(-4, 50, 8.6)]


def _hammer(d):
    return [d.slab(-50, 34, -5, 5, 4), d.slab(-50, -12, -8.5, 8.5, 6), d.slab(29, 47, -20, 12, 3), d.slab(26, 50, -27, -19, 2.5),
            d.strip(38, 8, 42, 24, 11), d.strip(42, 24, 34, 33, 6), d.circle(34, 33, 3.1)]


def _outline(pair, what):
    """The pair of a flat outline (with a ring hole, and plain) with a note that says what it is not."""
    charm, plain = pair
    return (replace(charm, notes=lambda *_: [what + " A 4 mm hole takes a split ring or a string. " + SMALL]), replace(plain, notes=lambda *_: [what + " " + SMALL]))


FLATS4 = (
    replace(_silhouette("bike", "Bike", "(?:bike|bicycle|push ?bike)" + _REAL, _bike, (-6, -2), 36, "bicycle pushbike")[1],
            notes=lambda *_: ["A flat outline of a bike, in one piece: two wheels as rings, a frame, a saddle and a pedal. Nothing turns and it is not a bike part. " + SMALL]),
    *_outline(_silhouette("foot", "Foot", r"(?:bare ?)?(?:foot|feet)(?:print)?(?!\s+(?:for|of|to|on|in)\b)", _foot, (-35, 0), 53, "bare feet footprint toes"),
              "A flat outline of a bare foot with five toes. Not a furniture foot: say “a furniture foot” for one."),
    *_outline(_silhouette("thumbs_up", "Thumbs up", "thumbs?[ -]?up(?: sign)?", _thumb, (-39, -8), 70, "thumb sign like"),
              "A flat outline of a hand with its thumb up, of FORGE's own drawing: not a copy of anybody's emoji or button."),
    *_outline(_silhouette("hammer", "Hammer", "(?:claw )?hammer", _hammer, (-42, 0), 84, "claw"),
              "A flat outline of a claw hammer to look at. Not a tool: do not hit anything with it."),
)


# ---------------------------------------------------------------------------- signs, an earring
def _sign(p, mark):
    u = p["length"]/100
    d = Drawing(p["length"])
    plate = _box(-30*u, 30*u, -50*u, 50*u, 0, 4*u, 8*u)
    if mark == "?":
        hook = {"op": "sweep", "path": [[ev._r(x*u), ev._r(y*u), ev._r(6*u)] for x, y in ((-14, 15), (-14, 31), (14, 31), (14, 9), (0, 1), (0, -13))], "path_type": "polyline",
                "bend_radius": ev._r(9*u), "profile": "rect", "width": ev._r(9*u), "height": ev._r(6*u), "mode": "add"}
        return _quarter([plate, hook, _spin(d, [(0, 3), (6, 3), (6, 9), (0, 9)], y=-28)])
    return _quarter([plate, _b(d, -5.4, 5.4, -11, 35, 3, 9, 4.6), _spin(d, [(0, 3), (6.6, 3), (6.6, 9), (0, 9)], y=-26)])


def _sign_recipe(key, name, subject, mark, own):
    return Recipe(key, name, subject + END, (Size("length", "height", 80, 40, 160, **HEIGHT),), lambda p: _sign(p, mark), lambda f: {"length": f[0]["sections"][0]["length"]}, own=own,
                  notes=lambda p, *_: [f"{name} raised on a plate {.6*p['length']:g} mm wide: by itself its dot would be a separate piece. The plate is {.04*p['length']:g} mm thick "
                                       f"and the mark stands {.05*p['length']:g} mm above it. Not a rubber stamp. " + SMALL],
                  example=("an " if name[0] in "AEIOU" else "a ") + name.lower(), printing=FLAT)


QUESTION = _sign_recipe("question_mark", "Question mark", r"\bquestion ?mark\b", "?", "sign symbol")
EXCLAMATION = _sign_recipe("exclamation_mark", "Exclamation mark", r"\bexclamation ?(?:mark|point)\b", "!", "point sign symbol")


def _earring(p):
    d = Drawing(p["length"], p["thickness"])
    return _quarter([d.circle(0, -62, 28), d.strip(0, -62, 0, 0, 16), d.circle(0, 0, 10), _hole(0, 0, 2.0)])


EARRING = Recipe("earring", "Earring drop", r"\b(?:(?:drop|dangle|dangly) )?ear ?rings?(?: drops?)?\b" + END,
                 (Size("length", "height", 40, 30, 70, **HEIGHT), Size("thickness", "thickness", 2.4, 1.6, 5, **ev.THICK)), _earring,
                 lambda f: {"length": f[0]["profile"][1][0]*100/28, "thickness": f[0]["profile"][2][1]}, own="drop dangle dangly pair earrings hook hole",
                 notes=lambda *_: ["One flat drop with a 2 mm hole at the top for an ear wire that you buy: print two for a pair. No ear wire is made, "
                                   "and nothing is known about how printed plastic suits your skin. " + SMALL], example="an earring", printing=FLAT)


# ---------------------------------------------------------------------------- useful things
def _menorah(p):
    c = p["candle"]
    pitch = c + 9
    top = 4*pitch + 26
    up = 1.3*pitch                                                                                   # how much higher the middle cup stands
    def cup(x, z):
        return _turn([(0, z), (c/2 + 3, z), (c/2 + 3, z + 19), (c/2, z + 19), (c/2, z + 5), (0, z + 5)], cx=x)
    # Leave at least 4 mm of straight arm above each bend so it meets the cup bottom (top - 2) vertically.
    arms = [{"op": "sweep", "path": [[ev._r(v) for v in q] for q in ((-k*pitch, 0, top + 1), (-k*pitch, 0, top - k*pitch), (k*pitch, 0, top - k*pitch), (k*pitch, 0, top + 1))],
             "path_type": "polyline", "bend_radius": ev._r(min(.9*k*pitch, k*pitch - 4)), "profile": "circle", "diameter": 7.0, "mode": "add"} for k in (1, 2, 3, 4)]
    return [_turn([(0, 0), (2*pitch, 0), (2*pitch, 4), (.8*pitch, 9), (6, 18), (0, 18)]),
            dict(ev._drill((0, 0, 2), (0, 0, top - 1 + up), 9), mode="add"), *arms,
            *[cup(k*pitch, top - 2) for k in (-4, -3, -2, -1, 1, 2, 3, 4)], cup(0, top - 2 + up)]


MENORAH = Recipe("menorah", "Hanukkah menorah", r"\b(?:(?:c?han+uk+ah?|chanukah) )?(?:menorah|han+uk+iah?|chanukiah)\b" + END,
                 (Size("candle", "candle diameter", 10, 8, 14, words=("candle diameter", "candle", "candles", "diameter"), patterns=(r"{N}\s+candles?\b",), more=("bigger", "larger"), less=("smaller",)),),
                 _menorah, lambda f: {"candle": 2*f[6]["profile"][3][0]}, own="hanukkah chanukah hanukkiah chanukiah candles cups nine",
                 notes=lambda p, *_: [f"Nine cups in a row on four curved arms and a stem, the middle cup {1.3*(p['candle'] + 9):g} mm higher than the other eight, which are level. Each cup is {p['candle']:g} mm across and 14 mm deep: "
                                      f"measure your candles. It is {8*(p['candle'] + 9) + p['candle'] + 6:g} mm wide. Use it with LED candles, not with real ones: printed plastic melts and can burn near a flame."],
                 example="a menorah", printing="Print upright with supports.")


def _trivet(p):
    dia = p["diameter"]
    slots = []
    for k in (-2, -1, 0, 1, 2):
        y, w = .17*dia*k, .07*dia
        half = math.sqrt((.41*dia)**2 - y*y)
        slots.append(_box(-half, half, y - w/2, y + w/2, -1, 9, .45*w, "cut"))
    return [_turn([(0, 0), (dia/2 - 1, 0), (dia/2, 1), (dia/2, 7), (dia/2 - 1, 8), (0, 8)]), *slots]


TRIVET = Recipe("trivet", "Trivet", r"\btrivets?\b" + END, (Size("diameter", "diameter", 160, 100, 220, **DIAMETER),), _trivet, lambda f: {"diameter": 2*f[0]["profile"][2][0]},
                own="slotted slots disc",
                notes=lambda *_: ["A flat disc 8 mm thick with five slots. Warning: PLA softens near 60 °C, so this is not for hot pans or dishes unless it is printed in a material "
                                  "that takes their heat. FORGE has checked no temperature."], example="a trivet", printing=FLAT)


def _spatula(p):
    n = p["length"]
    return [_box(-n/2, n/2 - 78, -9, 9, 0, 4.4, 8), _box(n/2 - 92, n/2, -36, 36, 0, 3, 10),
            *[_box(n/2 - 74, n/2 - 20, y - 4, y + 4, -1, 4, 3.6, "cut") for y in (-18, 0, 18)], _hole(-n/2 + 11, 0, 6)]


SPATULA = Recipe("spatula", "Spatula", r"\b(?:spatula|turner|fish slice)s?\b" + END, (Size("length", "length", 220, 160, 245, **LENGTH),), _spatula,
                 lambda f: {"length": f[0]["sections"][0]["length"] + 78}, own="turner fish slice slots flat",
                 notes=lambda *_: ["A flat turner: a blade 72 mm wide and 3 mm thick with three slots, and a handle with a 6 mm hole to hang it. Not for hot pans or hot food: "
                                   "printed plastic softens with heat. " + NO_FOOD], example="a spatula", printing=FLAT)


def _feeder(p):
    w = p["width"]
    a = w/2
    posts = [_box(*sorted((sx*(a - 13.2), sx*(a - 1.2))), *sorted((sy*(a - 13.2), sy*(a - 1.2))), 1, 38, 3) for sx in (-1, 1) for sy in (-1, 1)]
    return [_box(-a, a, -a, a, 0, 22, 4), _box(-a + 3, a - 3, -a + 3, a - 3, 3, 23, 2.4, "cut"),
            *[_hole(x*w*.22, y*w*.22, 4) for x, y in ((0, 0), (-1, -1), (-1, 1), (1, -1), (1, 1))], *posts,
            *[ev._drill((-a - 1, y, 31), (a + 1, y, 31), 4) for y in (-(a - 7.2), a - 7.2)]]


FEEDER = Recipe("bird_feeder", "Bird feeder tray", r"\bbird ?(?:seed ?)?feeders?(?: trays?)?\b" + END, (Size("width", "width", 140, 100, 200, **WIDTH),), _feeder,
                lambda f: {"width": f[0]["sections"][0]["length"]}, own="seed tray hanging hang drain holes posts",
                notes=lambda *_: ["An open square tray 19 mm deep inside with five 4 mm drain holes and four corner posts, each with a 4 mm hole for a cord: hang it level by four cords. "
                                  "No roof and no perch. Strength is unknown: fill it lightly. Not tested with birds or outdoors, where sun and rain age printed plastic."],
                example="a bird feeder", printing=UPRIGHT)

USEFUL4 = (MENORAH, TRIVET, SPATULA, FEEDER)

MODELS4 = {r.id: replace(r, printing=WAY.get(r.id, r.printing)) for r in (*FIGS, *THINGS, *FLATS4, QUESTION, EXCLAMATION, EARRING, *USEFUL4)}
FIGURES.update(MODELS4)
for _recipe in MODELS4.values():
    ev.RECIPES[_recipe.id] = _recipe
    ev.PRIMARY[_recipe.id] = _recipe.sizes[0].name


# What a model has, as a request may name it ("a dragon with wings"): the notes already say so, and nothing is refused.
_HAS = dict(dragon="wings tail horns plates", bird="wings beak tail", monster="eyes teeth tail arms mouth", knight="helmet shield crest", ninja="headband belt hood",
            santa="beard hat belt bobble", garden_gnome="hat beard", reindeer="antlers", pirate_ship="sails masts flag windows", submarine="window windows periscope fins tower",
            planet="craters stand", bed="pillows blanket", couch="cushions arms", piano="keys pedals", drum="sticks", trumpet="valves bell", hat="brim band",
            shoe="laces", toilet="lid", volcano="crater lava", lighthouse="door windows bands", treasure_chest="lock straps handles lid", pineapple="leaves crown",
            avocado="stone pit", atom="rings electrons nucleus stand", dna_helix="rungs base", menorah="cups arms stem", trivet="slots", spatula="slots hole handle",
            bird_feeder="drain holes posts")
for _key, _words in _HAS.items():
    MODELS4[_key] = replace(MODELS4[_key], own=MODELS4[_key].own + " " + _words)
    ev.HAS[_key] = ((r"\b(?:" + "|".join(w if w.endswith("s") else w + "s?" for w in _words.split()) + r")\b", ""),)
for _key in ("chair", "table", "bed", "couch", "piano", "toilet", "hat", "shoe"):
    MODELS4[_key] = replace(MODELS4[_key], own=MODELS4[_key].own + " doll dolls dollhouse house miniature diorama")
FIGURES.update(MODELS4)
for _recipe in MODELS4.values():
    ev.RECIPES[_recipe.id] = _recipe

# ---------------------------------------------------------------------------- other names for what FORGE already makes
def _also(key, old, new, bare, said):
    """An existing object answers to one more name, and says so when that name was used."""
    from . import everyday_fun
    def change():
        recipe = ev.RECIPES[key]
        assert old in recipe.subject, key
        recipe = replace(recipe, subject=recipe.subject.replace(old, new))
        ev.RECIPES[key] = recipe
        for group in (FIGURES, everyday_fun.FUN):
            if key in group:
                group[key] = recipe
        ev.BARE[key] = (bare, said)
    ev.when_loaded(everyday_fun, "FUN", change)


_also("puzzle_piece", "puzzle piece", "puzzle(?: piece)?", r"^(?:jigsaw )?puzzles?$",
      "Read “puzzle” as one puzzle piece: a whole jigsaw is many pieces cut to fit each other, and FORGE makes one piece.")
_also("chess_pawn", r"(?:chess\s+)?pawn", r"(?:(?:chess\s+)?pawn|chess\s+(?:piece|man))", r"^chess\s+(?:piece|man)$",
      "Read “chess piece” as a pawn. FORGE also makes a rook, a bishop, a queen and a king, one at a time: say “a chess king”. It makes no knight.")
ev.NOT_MADE_YET += ((r"\bchess\s+set\b", "A chess set is 32 pieces and a board. FORGE makes chess pieces one at a time: a pawn, a rook, a bishop, a queen and a king. "
                     "It makes no knight, so it cannot make a full set. Say “a chess king” or “a chess pawn”."),)
