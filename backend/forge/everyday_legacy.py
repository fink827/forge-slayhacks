"""Pre-release-4 drawings from release rc27, only for identifying saved Custom Parts.

Keep the old construction order and rounding. Only build/read are used, so
all edits, size constraints and printing notes come from the current recipe.
"""
import math
from dataclasses import replace

from . import everyday as ev
from .everyday import _box, _turn, _drill, _CH, _ch_frame, _hole
from .everyday_home import _bin_frame
from .everyday_figures import Drawing, _flat
from .everyday_parts import _figure, _flat_top, _ball, _bar
from .everyday_shapes import _STEM
from .everyday_toys import _animal, _blob, _ear
from .everyday_toys3 import _silhouette3, _cutstrip, _outside, _poly, _vein
from .everyday_models4 import _fig, _arc, _b, _egg, _loft, _rod, _rounds, _spin, _stander


def _ch_build(p: dict) -> list[dict]:
    f, h, w = _ch_frame(p), p["height"], p["wall"]
    ro, cx, c = f["ro"], f["cx"], 1.0
    return [
        _box(0, _CH["plate"], -f["plate_w"] / 2, f["plate_w"] / 2, 0, h + _CH["tab"], 2.0),
        _turn([(0, 0), (ro - c, 0), (ro, c), (ro, h), (ro - w, h), (ro - w, _CH["floor"]), (0, _CH["floor"])], cx=cx),
        _drill((-1, -f["hole_y"], f["hole_z"]), (_CH["plate"] + 1, -f["hole_y"], f["hole_z"]), p["hole"]),
        _drill((-1, f["hole_y"], f["hole_z"]), (_CH["plate"] + 1, f["hole_y"], f["hole_z"]), p["hole"]),
        _box(cx + ro - w - 3, cx + ro + 1, -_CH["slot"] / 2, _CH["slot"] / 2, f["slot_z"], h + 1, mode="cut"),   # for a mug's handle
    ]


def _bin_build(p: dict) -> list[dict]:
    f, L, W, w = _bin_frame(p), p["length"], p["width"], p["wall"]
    feats = [_box(-L / 2, L / 2, -W / 2, W / 2, 0, p["height"], f["r"])]
    for i in range(f["n"] + 1):
        x0 = -L / 2 + w + i * (f["cell"] + w)
        feats.append(_box(x0, x0 + f["cell"], -W / 2 + w, W / 2 - w, f["floor"], p["height"] + 1, 1.0, mode="cut"))
    return feats


def _pyramid(p):
    a = p["width"] / 2
    return [ev._prism([ev._rect(0, -a, a, -a, a), ev._rect(p["height"], -0.5, 0.5, -0.5, 0.5)])]


def _eyes(p):
    s = p["height"] / 60
    return [ev._drill((x * s, -24 * s, 41 * s), (x * s, -11 * s, 41 * s), 5 * s) for x in (-5, 5)]


def _puzzle(d):
    return [d.slab(-40, 40, -40, 40, 4), d.circle(0, 46, 14), d.circle(46, 0, 14),
            _hole(*d.scale(-34, 0, 27)), _hole(*d.scale(0, -34, 27))]


def _boat(d):
    return [d.taper((0, -39, 34, -13, 13), (21, -50, 50, -20, 20)),
            d.box(-32, 22, -15, 15, 18, 37, 3), d.box(-35, 25, -17, 17, 35, 40, 2),
            d.box(-22, -10, -6, 6, 38, 55, 2),
            *[ev._drill(d.scale(x, -17, 29), d.scale(x, 17, 29), 6*d.s) for x in (-22, -8, 6)]]


def _dinosaur(d):
    # A long-necked sauropod with a tapering tail and four feet.
    return [d.box(-32, 29, -17, 17, 21, 53, 15),
            d.taper((41, 8, 27, -10, 10), (88, 29, 43, -7, 7)),
            d.box(25, 58, -10, 10, 82, 100, 8),
            ev._drill(d.scale(39, -12, 93), d.scale(39, 12, 93), 5*d.s),
            d.taper((9, -78, -72, -3, 3), (45, -28, -18, -11, 11)),
            *[d.box(x-7, x+7, y-6, y+6, 0, 32, 4) for x in (-19, 16) for y in (-10, 10)]]


def _cane(d):
    return [d.circle(0, 0, 50), d.bore(0, 0, 48), d.slab(-55, 55, -55, -5, cut=True),
            d.slab(-49, -25, -137, 8, 2), d.circle(-37, -136, 12.8)]


def _mustache(d):
    return [d.slab(-50, 50, -15, 9, 8), *[d.bore(x, 28, 54) for x in (-38, 38)],
            *[d.circle(x, 0, 18) for x in (-13, 13)], d.bore(0, -27, 33)]


def _horse(d, horn=False):
    parts = [d.box(-37, 28, -16, 16, 32, 64, 13),
             d.taper((48, 3, 25, -11, 11), (87, 22, 38, -8, 8)),
             d.box(18, 48, -12, 12, 72, 93, 8), d.box(36, 58, -9, 9, 66, 81, 6),
             _ear(d, 25, -6, 88, 100, 5, 1.5), _ear(d, 25, 6, 88, 100, 5, 1.5),
             d.taper((16, -53, -45, -4, 4), (57, -36, -27, -6, 6)),
             d.taper((57, 1, 14, -5, 5), (89, 15, 26, -4, 4)),
             *[d.box(x-6, x+6, y-5, y+5, 0, 42, 3) for x in (-25, 17) for y in (-9, 9)]]
    if horn:
        parts.append(d.taper((88, 34, 44, -5, 5), (118, 51, 54, -1.5, 1.5)))
    return parts


def _chicken(d):
    return [_blob(d, -4, 0, 35, 32, -67, 68, 10), _blob(d, 17, 0, 73, 19),
            d.taper((66, 28, 48, -2, 2), (76, 26, 36, -7, 7)),
            *[d.box(x-4, x+4, -3, 3, 84, z, 2) for x, z in ((8, 97), (17, 102), (26, 96))],
            d.taper((26, -31, -17, -7, 7), (66, -52, -43, -12, 12)),
            *[d.box(-11, 21, y-6, y+6, 0, 12, 5) for y in (-10, 10)]]


def _skull(d):
    return [_blob(d, 0, 0, 58, 44, -62, 72, 12), d.box(-27, 27, -31, 9, 0, 38, 7),
            *[ev._drill(d.scale(x, -50, 57), d.scale(x, 50, 57), 21*d.s) for x in (-17, 17)],
            dict(d.taper((26, -7, 7, -46, -25), (42, -2, 2, -48, -24)), mode="cut"),
            *[d.box(x-1.5, x+1.5, -40, -26, -2, 13, cut=True) for x in (-15, -5, 5, 15)]]


def _swimmer(d, shark=False):
    body = [_blob(d, 30, 0, 31, 34, -65.75065, 74, 12),
            dict(ev._drill(d.scale(-40, 0, 31), d.scale(34, 0, 31), 60*d.s), mode="add"),
            d.taper((16, -47, -26, -15, 15), (64, -83, -60, -7, 7)),
            *[d.box(-22, 12, *sorted((s*17, s*53)), 13, 22, 12) for s in (-1, 1)]]
    if shark:
        return body + [d.taper((49, -27, 8, -7, 7), (93, -29, -20, -3, 3)),
                       ev._prism([ev._rect(*d.scale(*row)) for row in (
                           (24, -105, -90, -3, 3), (56, -90, -69, -5, 5), (99, -109, -92, -3, 3))])]
    return body + [d.taper((59, -88, -72, -6, 6), (84, -105, -84, *sorted((s*13, s*45)))) for s in (-1, 1)]


def _bee(d):
    return [dict(ev._drill(d.scale(-40, 0, 25), d.scale(23, 0, 25), 48*d.s), mode="add"),
            _blob(d, 31, 0, 28, 23, -67, 72, 9),
            *[dict(ev._drill(d.scale(x, 0, 25), d.scale(x+9, 0, 25), 50*d.s), mode="add")
              for x in (-35, -15, 5)],
            *[d.taper((39, -15, 9, *sorted((s*5, s*12))), (72, -32, -12, *sorted((s*29, s*36)))) for s in (-1, 1)],
            *[d.taper((42, 32, 36, y-2, y+2), (61, 40, 43, y-1.5, y+1.5)) for y in (-8, 8)]]


def _hook(d):
    return [d.circle(0, 45, 50), d.bore(0, 45, 76), d.slab(3, 56, -9, 35, cut=True),
            d.circle(0, -45, 50), d.bore(0, -45, 76), d.slab(-56, -3, -35, 9, cut=True),
            d.strip(-34, 14, 34, -14, 13)]


def _snake(d):
    coil = _hook(Drawing(100*d.s, 14*d.s))
    return coil + [_blob(d, 44, 37, 18, 17, -60, 70, 8)]


def _leaf(d):
    """Two arcs of a circle make the pointed outline (a disc, with all that lies farther than its radius from the other centre cut away)."""
    veins = [_vein(d, x, 0, x+10, s*11, 2.2) for x in (2, 18) for s in (-1, 1)]
    return [d.circle(13, -30, 50), _outside(d, 13, 30, 50), _cutstrip(d, (54, -12), (54, 12), 8), d.slab(-50, -24, -2.2, 2.2), _vein(d, -22, 0, 38, 0, 2), *veins]


def _kite(d):
    tail = [(0, -58), (10, -80), (-6, -98), (8, -116)]
    return [*_poly(d, [(0, -62), (50, 10), (0, 66), (-50, 10)]), _vein(d, 0, 58, 0, -48), _vein(d, -42, 10, 42, 10),
            *[d.strip(*a, *b, 3) for a, b in zip(tail, tail[1:])], *[d.circle(x, y, 6) for x, y in tail[1:3]]]


def _eye(d):
    """An almond of two circular arcs; the iris and the pupil stand up from it."""
    t = d.t
    plate = dict(_turn([(0, 0), (62.5*d.s, 0), (62.5*d.s, .46*t), (0, .46*t)], cx=0), cy=ev._r(-37.5*d.s))
    def raised(r, z1):
        return _turn([(0, .3*t), (r*d.s, .3*t), (r*d.s, z1*t), (0, z1*t)])
    return [plate, _outside(d, 0, 37.5, 62.5), raised(22, .7), raised(10, 1.0)]


def _mountain(d):
    """Two peaks, cut as one block with a valley between them: the valley is a right angle, cut by a rectangle turned on its corner."""
    hull = [(-50, -30), (50, -30), (50, -12), (24, 14), (-20, 30), (-50, 0)]
    caps = [(-27, 18), (-22, 13), (-17, 18), (-12, 14), (19, 5), (23, 1), (27, 5), (31, 2)]
    zig = [_vein(d, *caps[i], *caps[i+1], 2) for i in (0, 1, 2, 4, 5, 6)]
    r2 = math.sqrt(2) / 2
    w = 70.0
    p0 = (10 - w/2*r2, .5 + w/2*r2)
    return [*_poly(d, hull), _cutstrip(d, p0, (p0[0] + w*r2, p0[1] + w*r2), w), *zig]


def _wave(d):
    """One crest: a big disc with a smaller one bitten out of its right side, standing on a solid base. The upper tip is cut off square
    (so it is not a knife edge) and the base is added last, so the bite leaves it whole."""
    return [d.slab(-50, 50, -30, -12, 4), d.circle(-12, 10, 34), d.bore(0, 4, 52), _cutstrip(d, (21, 10), (21, 40), 14), d.slab(-50, 50, -30, -12, 4)]


def _person(d):
    return _stander(d) + [_rod(d, (11, s*5.5, 87.5), (17, s*5.5, 87.5), 3.6, True) for s in (-1, 1)]


def _ninja(d):
    return _stander(d) + [
        _spin(d, [(9, 88), (16.4, 88), (16.4, 93), (9, 93)]),                              # the headband
        _rod(d, (16.6, -20, 84), (16.6, 20, 84), 7, True),                                         # the gap in the hood, over the eyes
        *[_loft(d, [(72, -27, -23, s*7 - 2, s*7 + 2), (76, -27, -23, s*7 - 2, s*7 + 2), (91.5, -19, -12, s*3 - 2, s*3 + 2)]) for s in (-1, 1)],   # the band's two ends
        _spin(d, [(11, 41), (19.2, 41), (19.2, 46.5), (11, 46.5)]),                             # a belt
        _b(d, 5, 12.6, -17.4, -8, 30, 45),                                                     # and its end, hanging
    ]


def _toilet(d):
    return [_loft(d, [(0, -23, 14, -13, 13, 10), (18, -21, 12, -10, 10, 8), (44, -25, 40, -21, 21, 20)], smooth=True),
            _b(d, -41, -10, -20, 20, 35, 44.6, 3), _b(d, -40, -18, -22, 22, 40, 92, 3), _b(d, -42, -16, -24, 24, 90, 96.6, 3),
            _rod(d, (-29, 0, 95), (-29, 0, 100), 8.4),
            _b(d, -25.6, 42, -23, 23, 43, 48.4, 21), _b(d, -8, 25, -12, 12, 40, 49.4, 11.5, cut=True),
            _b(d, -21, -14.6, -21.4, 21.4, 46, 86, 2.4)]


def _pineapple(d):
    r, zc = 27, 27*math.sin(math.radians(66))
    top = 2*zc
    cuts = []
    for lean in (-38, 38):                              # two families of leaning rings cross on the ball
        t = math.radians(lean)
        normal, up = (0, -math.sin(t), math.cos(t)), (0, math.cos(t), math.sin(t))
        for h in (-12, 0, 12):                           # each ring stops short of closing, at the back
            middle, ring = tuple(h*v + c for v, c in zip(normal, (0, 0, zc))), math.sqrt(r*r - h*h)
            cuts.append(_arc(d, middle, (1, 0, 0), up, ring, -175, 175, 3.8 if lean > 0 else 3.1, n=8, cut=True))     # two widths: equal tubes that cross are a knife edge
    leaves = [_rounds(d, [(top - 3, 0, 0, 15), (top + 22, 0, 0, 9), (100, 0, 0, 3)], smooth=False)]
    for k in range(5):
        a = math.radians(72*k + 20)
        c, n = math.cos(a), math.sin(a)
        leaves.append(_rounds(d, [(top - 4, 6*c, 6*n, 10), (top + 10, 13*c, 13*n, 8), (top + 24, 23*c, 23*n, 2.8)], smooth=False))
    return [_egg(d, 0, 0, zc, r, a0=-66, a1=66, n=11), *cuts, *leaves]


def _swirl(d):
    return [_spin(d, [(0, 0), (31, 0), (38, 5), (40, 12), (37, 19), (30.6, 22.4), (30, 26), (32, 32), (29.6, 39), (22.6, 42.6), (22, 46.4), (23.6, 52), (20.4, 58),
                      (14.4, 61), (13.8, 64.6), (14.6, 69), (11, 75), (0, 75)]),
            _rounds(d, [(71, 0, 0, 20), (87, 2.6, 0, 11.4), (100, 9.4, 0, 4.6)])]


def _menorah(p):
    c = p["candle"]
    pitch = c + 9
    top = 4*pitch + 26
    up = 1.3*pitch                                                                                   # how much higher the middle cup stands
    def cup(x, z):
        return _turn([(0, z), (c/2 + 3, z), (c/2 + 3, z + 19), (c/2, z + 19), (c/2, z + 5), (0, z + 5)], cx=x)
    arms = [{"op": "sweep", "path": [[ev._r(v) for v in q] for q in ((-k*pitch, 0, top + 1), (-k*pitch, 0, top - k*pitch), (k*pitch, 0, top - k*pitch), (k*pitch, 0, top + 1))],
             "path_type": "polyline", "bend_radius": ev._r(.9*k*pitch), "profile": "circle", "diameter": 7.0, "mode": "add"} for k in (1, 2, 3, 4)]
    return [_turn([(0, 0), (2*pitch, 0), (2*pitch, 4), (.8*pitch, 9), (6, 18), (0, 18)]),
            dict(ev._drill((0, 0, 2), (0, 0, top - 1 + up), 9), mode="add"), *arms,
            *[cup(k*pitch, top - 2) for k in (-4, -3, -2, -1, 1, 2, 3, 4)], cup(0, top - 2 + up)]


def _old(key, build):
    return replace(ev.RECIPES[key], build=build)


def _rook_top(p):
    h = p["height"]
    return [_bar((-14*h/50*math.cos(a), -14*h/50*math.sin(a), h),
                 (14*h/50*math.cos(a), 14*h/50*math.sin(a), h), 4.5*h/50, .16*h, "cut") for a in (0, math.pi/2)]


DRAWINGS = (
    _old("cup_holder", _ch_build),
    _old("storage_bin", _bin_build),
    _old("pyramid", _pyramid),
    _old("ring_holder", lambda p: [_turn([(0, 0), (42, 0), (45, 10), (42.6, 10), (40, 3), (12, 3), (3.5, p["height"] - 3), (3.5, p["height"]), (0, p["height"])])]),
    _figure("ghost", "ghost", "", _flat_top([(0, 0), (20, 0), (20, 2), (18, 9), (16.5, 24), (16.5, 43), *_ball(16.5, 43.5, 10, 85, 8)]), 60, 35, 150, extra=_eyes),
    _figure("chess_rook", "chess_rook", "", [*_STEM, (7, 34), (11, 38), (11, 50), (7, 50), (7, 45), (0, 45)], 50, 30, 120, extra=_rook_top),
    *_flat("puzzle_piece", "Puzzle", "", _puzzle, (0, 38), 80),
    _old("boat", lambda p: _boat(Drawing(p["length"]))),
    _old("dinosaur", lambda p: _dinosaur(Drawing(p["height"]))),
    *_flat("candy_cane", "Cane", "", _cane, (0, 37)),
    *_flat("mustache", "Mustache", "", _mustache, (-13, 6)),
    _animal("whale", "whale", "", _swimmer, 5),
    _animal("bee", "bee", "", _bee, 5),
    _animal("snake", "snake", "", _snake, -1),
    _animal("unicorn", "unicorn", "", lambda d: _horse(d, True), -1),
    _animal("chicken", "chicken", "", _chicken, 4),
    _animal("skull", "skull", "", _skull, 0),
    _old("witch_hat", lambda p: [_turn([(r*p["height"]/100, z*p["height"]/100) for r, z in
         [(0, 0), (84, 0), (84, 5), (46, 7), (46, 11), (48, 11), (43, 23), (39, 23), (23, 52), (11, 79), (2, 100), (0, 100)]])]),
    _old("curtain_hook", lambda p: _hook(Drawing(p["width"], 5))),
    *_silhouette3("leaf", "Leaf", "", _leaf, (-2, -11)),
    *_silhouette3("kite", "Kite", "", _kite, (14, 26), 104),
    *_silhouette3("eye", "Eye", "", _eye, (-36, 0), 125, raised=True),
    *_silhouette3("mountain", "Mountain", "", _mountain, (-36, -12), 104),
    *_silhouette3("wave", "Wave", "", _wave, (-38, -21)),
    *(_fig(key, key, "", draw, note="") for key, draw in (
        ("person", _person), ("ninja", _ninja), ("toilet", _toilet), ("pineapple", _pineapple), ("poop_swirl", _swirl))),
    _old("menorah", _menorah),
)
