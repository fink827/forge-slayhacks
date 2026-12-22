"""A third batch of everyday objects: small useful things for the desk, the table and the home, simple models, and flat outlines.
Every object is one solid made of Custom Part features. A recipe's notes say what the object is not."""
from __future__ import annotations

import math
from dataclasses import replace

from . import everyday as ev
from .everyday import DIAMETER, FLAT, HEIGHT, LENGTH, NO_FOOD, SMALL, WIDTH, Recipe, Size, _box, _hole, _prism, _rect, _turn
from .everyday_figures import FIGURES, Drawing
from .everyday_toys import _blob
from .everyday_toys2 import _food, _ornament
from .everyday_parts import END, UPRIGHT, _ball, _bar, _flat_sizes, _pair

DEEP = dict(words=("deep", "depth"), more=("deeper",), less=("shallower",))


def _part(key, name, subject, sizes, build, read, note, *, printing=UPRIGHT, own="", example=None, limits=None):
    kw = {"limits": limits} if limits else {}
    return Recipe(key, name, subject, sizes, build, read, own=own, notes=lambda *_: [note], example=example or ("an " if name[0] in "AEIO" else "a ") + name.lower(),
                  printing=printing, **kw)


def _s(f, i=0, k=0):
    return f[i]["sections"][k]


def _cap(r, h_bottom, h_top, start=-84, n=10, at=None):
    """A bowl cut: the points on a ball of radius r whose lowest point is at h_bottom, up to height h_top (r and heights in mm).
    The profile starts on the axis a little above the lowest point, so the revolve ends in a small flat."""
    zc = h_bottom + r
    a1 = math.degrees(math.asin(min(1.0, (h_top - zc) / r)))
    angles = [start + (a1 - start) * i / n for i in range(n + 1)]
    if at is not None:                        # a point exactly at height `at`, so the width there is exact
        angles = sorted(angles + [math.degrees(math.asin((at - zc) / r))])
    pts = [(r * math.cos(math.radians(a)), zc + r * math.sin(math.radians(a))) for a in angles]
    return [(0, pts[0][1]), *pts, (0, pts[-1][1])]


# ---------------------------------------------------------------------------- useful things
def _controller(p):
    w, d, g = p["width"], p["depth"], p["gap"]
    return [_box(-w/2, w/2, -d/2, d/2, 0, 6, 5),
            *[_box(*sorted((s*g/2, s*(g/2+10))), -d/2+2, d/2-4, 3, 60, 3) for s in (-1, 1)],
            _box(-g/2-9, g/2+9, d/2-14, d/2-6, 3, 36, 2)]


CONTROLLER = _part(
    "controller_stand", "Controller stand",
    r"\b(?:(?:game|gaming|video game|ps ?[2-5]|playstation ?[2-5]?|xbox(?: (?:one|360|series [xs]))?|wireless|pro)\s+)*(?:controller|gamepad|joypad)\s+(?:stand|holder|dock|rest|cradle)s?\b" + END,
    (Size("width", "width", 120, 100, 200, **WIDTH), Size("depth", "depth", 90, 60, 140, **DEEP),
     Size("gap", "cradle gap", 60, 40, 70, words=("gap", "cradle gap", "slot", "cradle width", "opening"))),
    _controller, lambda f: dict(width=_s(f)["length"], depth=_s(f)["width"], gap=2*abs(_s(f, 1)["x"])-10),
    "Two arms and a low back stop on a base. The gap is the clear distance between the arms: measure your controller where it will sit "
    "and add some room. Fit is not checked.", own="ps xbox ps4 ps5 playstation game gaming video wireless pro gamepad joypad dock rest cradle")

CHOPSTICK_REST = _part(
    "chopstick_rest", "Chopstick rest", r"\bchop ?sticks? (?:rest|holder|stand)s?\b" + END,
    (Size("length", "length", 55, 40, 90, **LENGTH),),
    lambda p: [_box(-p["length"]/2, p["length"]/2, -9, 9, 0, 14, 6),
               *[ev._drill((x, -12, 15.5), (x, 12, 15.5), 11) for x in (-p["length"]*.2, p["length"]*.2)]],
    lambda f: dict(length=_s(f)["length"]), "A low block with two round notches, one for each chopstick. " + NO_FOOD,
    own="chop stick sticks pair holder stand")


def _spoon_rest(p):
    n = p["length"]
    w, h = .42*n, 16.0
    return [_box(-n/2, n/2, -w/2, w/2, 0, h, .45*w),
            _turn(_cap(((.17*n)**2 + 64)/16, h-8, h+1), "cut", cx=-.22*n),
            _box(-.22*n, .4*n, -6, 6, h-4, h+1, 5.5, "cut")]


def _spoon_rest_read(f):
    return dict(length=_s(f)["length"])


SPOON_REST = _part(
    "spoon_rest", "Spoon rest", r"\b(?:spoon|ladle|utensil) rests?\b" + END,
    (Size("length", "length", 140, 90, 200, **LENGTH),), _spoon_rest, _spoon_rest_read,
    "A shallow dish for the bowl of a spoon and a channel for its handle. It has no drain. " + NO_FOOD, own="ladle utensil")


def _clip(p):
    d = p["cable"]
    a = d + 4
    z0 = 3 + a/2 - 1
    return [_box(-(a/2+5), a/2+5, -6, 15, 0, 3, 2),
            {"op": "sweep", "path": [[0, -5, ev._r(z0)], [0, 5, ev._r(z0)]], "path_type": "polyline", "bend_radius": 0.0,
             "profile": "circle", "diameter": ev._r(a), "inner_diameter": ev._r(d), "mode": "add"},
            ev._prism([ev._rect(z0 + .2, -.27, .27, -8, 8), ev._rect(z0 + a/2 + 1, -(a/2 + .8)*4/3, (a/2 + .8)*4/3, -8, 8)], "cut"), _hole(0, 10, 3.4)]


CABLE_CLIP = _part(
    "cable_clip", "Cable clip", r"\b(?:cable|wire|cord) clips?\b(?!\s+for\b)" + END,
    (Size("cable", "cable diameter", 6, 3, 15, words=("cable diameter", "cable", "diameter", "wire"), patterns=(r"{N}\s+(?:cable|wire|cord)\b",), more=("bigger", "larger"), less=("smaller",)),),
    _clip, lambda f: dict(cable=f[1]["inner_diameter"]),
    "An open C on a flat base with one 3.4 mm screw hole; glue works too. The top gap is about 0.8 times the cable's diameter. "
    "Printed plastic flexes little, so try one clip first. Fit on your cable is not tested.", own="wire cord diameter screw")


def _ring(p):
    r = p["inside"]/2
    return [_turn([(r, 1.2), (r+1.2, 0), (r+3.8, 0), (r+5, 1.2), (r+5, 3.8), (r+3.8, 5), (r+1.2, 5), (r, 3.8)])]


CURTAIN_RING = _part(
    "curtain_ring", "Curtain ring", r"\b(?:shower |drape(?:ry)? )?curtain rings?\b" + END,
    (Size("inside", "inside diameter", 40, 25, 90, words=("inside diameter", "inside", "diameter", "dia"), more=("bigger", "larger"), less=("smaller",)),),
    _ring, lambda f: dict(inside=2*f[0]["profile"][0][0]),
    "A plain closed ring, 5 mm thick: it cannot be opened to go on a rod that is already hung. The inside diameter must be larger than your rod. "
    "Strength is unknown.", printing=FLAT, own="shower drape drapery")


def _napkin(p):
    r = p["inside"]/2
    return [_turn([(r, 0), (r+5, 0), (r+5, 4), (r+3, 5), (r+3, 25), (r+5, 26), (r+5, 30), (r, 30)])]


NAPKIN_RING = _part(
    "napkin_ring", "Napkin ring", r"\b(?:napkin|serviette) rings?\b" + END,
    (Size("inside", "inside diameter", 42, 30, 60, words=("inside diameter", "inside", "diameter", "dia"), more=("bigger", "larger"), less=("smaller",)),),
    _napkin, lambda f: dict(inside=2*f[0]["profile"][0][0]),
    "A band 30 mm wide with a thicker bead at each edge. Not a holder: it holds a rolled napkin only. " + NO_FOOD, own="serviette")


def _ice(p):
    n = int(p["pockets"])
    cols = -(-n//2)
    xs = [(i - (cols-1)/2)*30 for i in range(cols)]
    spots = [(x, y) for x in xs for y in (-15, 15)][:n]
    return [_box(-cols*15-2, cols*15+2, -32, 32, 0, 20, 5),
            *[_prism([_rect(3, x-9, x+9, y-9, y+9, 2), _rect(21, x-13, x+13, y-13, y+13, 3)], "cut") for x, y in spots]]


def _ice_pockets(f):
    return {"pockets": float(sum(1 for g in f[1:] if g["op"] == "loft"))}


ICE_TRAY = _part(
    "ice_cube_tray", "Ice cube tray", r"\bice[ -]?cube (?:tray|mou?ld)s?\b" + END,
    (Size("pockets", "pockets", 6, 4, 8, words=("pockets", "cubes", "compartments", "cells", "ice cubes"), unit="pcs"),),
    _ice, _ice_pockets, "Open pockets with sloping walls, each about 26 mm across at the top. Not food safe as printed: printed walls are rough "
    "and ice may stick.", limits=lambda p: ["Use a whole number of pockets."] if p["pockets"] != int(p["pockets"]) else [],
    own="cubes pockets compartments mould mold")


def _caddy_cols(w):
    return max(2, int((w-20)//30))


def _caddy(p):
    w, d, h = p["width"], 80.0, 55.0
    cols = _caddy_cols(w)
    xs = [(i - (cols-1)/2)*30 for i in range(cols)]
    return [_box(-w/2, w/2, -d/2, d/2, 0, h, 6),
            _box(-w/2+3, w/2-3, -d/2+3, d/2-3, 3, h+1, 4, "cut"),
            *[_hole(x, y, 6) for x in xs for y in (-12, 12)],
            _box(-w/2, w/2, d/2-3.0, d/2, h-10, h+25, 2),
            ev._drill((0, d/2+1, h+14), (0, d/2-5, h+14), 9)]


SHOWER_CADDY = _part(
    "shower_caddy", "Shower caddy", r"\bshower (?:caddy|caddies|basket|organi[sz]er)s?\b" + END,
    (Size("width", "width", 180, 120, 250, **WIDTH),), _caddy, lambda f: dict(width=_s(f)["length"]),
    "An open bin, 80 mm from front to back on the outside and 52 mm deep inside, with drain holes in the floor and a 9 mm hole high in the back plate to hang it. "
    "Strength is unknown: do not load it with heavy bottles. Plastic can soften and warp in hot water.",
    own="caddies basket organiser organizer hang")


def _eggs(p):
    dia = p["pocket"]
    pitch = dia + 6
    h = 22.0
    r = (dia**2/4 + 15**2)/(2*15)
    pts = _cap(r, h-15, h+1, at=h)
    return [_box(-1.5*pitch-2, 1.5*pitch+2, -pitch-2, pitch+2, 0, h, 8),
            *[dict(_turn(pts, "cut", cx=x*pitch), cy=ev._r(y*pitch/2)) for x in (-1, 0, 1) for y in (-1, 1)]]


EGG_TRAY = _part(
    "egg_tray", "Egg tray", r"\begg (?:tray|carton|rack|crate)s?\b" + END,
    (Size("pocket", "pocket diameter", 46, 32, 60, words=("pocket diameter", "pocket", "diameter", "egg size"), more=("bigger", "larger"), less=("smaller",)),),
    _eggs, lambda f: dict(pocket=(_s(f)["length"]-4)/3-6),
    "Six round dishes in two rows of three, 15 mm deep. The pocket size is its width at the rim: eggs vary, so check yours. " + NO_FOOD,
    own="carton rack crate pocket")


def _dice(p):
    w = p["width"]
    d = .75*w
    return [_box(-w/2, w/2, -d/2, d/2, 0, 22, 14), _box(-w/2+6, w/2-6, -d/2+6, d/2-6, 3, 23, 9, "cut")]


DICE_TRAY = _part(
    "dice_tray", "Dice tray", r"\bdice (?:tray|rolling tray|rolling box)s?\b" + END,
    (Size("width", "width", 200, 120, 300, **WIDTH),), _dice, lambda f: dict(width=_s(f)["length"]),
    "A shallow open tray, 22 mm high, with 6 mm walls and rounded corners. No felt and no lid.", own="rolling")


def _brush(p):
    n = p["length"]
    xs = [(i - 1.5)*n*.22 for i in range(4)]
    return [_box(-n/2, n/2, -16, 16, 0, 22, 6), *[ev._drill((x, -19, 27), (x, 19, 22), 12) for x in xs]]


BRUSH_REST = _part(
    "brush_rest", "Paintbrush rest", r"\b(?:paint ?)?brush (?:rest|holder|stand)s?\b" + END,
    (Size("length", "length", 160, 100, 250, **LENGTH),), _brush, lambda f: dict(length=_s(f)["length"]),
    "A low block with four slanted notches that each take one brush handle. Brush sizes vary, so check yours.", own="paint brush paintbrush holder stand")


def _page(p):
    r = p["thumb"]/2
    return [_turn([(r, 0), (r+3, 0), (r+3, 9), (r, 9)]),
            *[_box(*sorted((s*(r+1.5), s*(r+27))), -8, 8, 1, 3, 4) for s in (-1, 1)]]


PAGE_HOLDER = _part(
    "page_holder", "Page holder", r"\b(?:book |reading )?page (?:holder|spreader|keeper|ring)s?\b|\bthumb (?:book |page )?(?:holder|ring)\b" + END,
    (Size("thumb", "thumb ring diameter", 19, 15, 26, words=("thumb ring diameter", "thumb", "diameter", "inside diameter"), patterns=(r"{N}\s+thumb\b",), more=("bigger", "larger"), less=("smaller",)),),
    _page, lambda f: dict(thumb=2*f[0]["profile"][0][0]),
    "A thumb ring with a flat wing on each side that rests on the page. Check the ring against your thumb: it is rigid and not adjustable.",
    printing="Print upright on its base with supports.", own="book reading thumb ring wing wings")


def _clock(p):
    d, h = p["diameter"], p["hole"]
    r = d/2
    marks = []
    for k in range(12):
        a = math.radians(30*k)
        long_ = k % 3 == 0
        r0, r1 = (r-.26*r, r-.08*r) if long_ else (r-.18*r, r-.08*r)
        marks.append(_bar((r0*math.cos(a), r0*math.sin(a), 4.5), (r1*math.cos(a), r1*math.sin(a), 4.5), 2.4 if long_ else 1.8, 2))
    return [_prism([{"z": 0, "shape": "circle", "diameter": d, "x": 0, "y": 0, "corner_radius": 0},
                    {"z": 4, "shape": "circle", "diameter": d, "x": 0, "y": 0, "corner_radius": 0}]), *marks, _hole(0, 0, h)]


CLOCK_FACE = _part(
    "clock_face", "Clock face blank", r"\b(?:clock face|clock dial|blank clock|clock blank)(?: blank)?s?\b" + END,
    (Size("diameter", "diameter", 160, 100, 250, **DIAMETER),
     Size("hole", "centre hole", 9, 6, 16, words=("hole", "centre hole", "center hole", "shaft hole"), patterns=(r"{N}\s+(?:centre|center|shaft) hole\b",))),
    _clock, lambda f: dict(diameter=_s(f)["diameter"], hole=f[-1]["diameter"]),
    "A blank clock face: a disc with twelve raised hour marks and a centre hole. No movement and no hands. "
    "Measure your clock movement's shaft before choosing the hole.", printing=FLAT, own="dial blank centre center shaft hands movement")


# ---------------------------------------------------------------------------- models
# A model is drawn in hundredths of its size: the size is the overall length (or height) that the drawing makes 100 of.
def _b(d, x0, x1, y0, y1, z0, z1, r=0, cut=False):
    return _box(*d.scale(x0, x1, y0, y1, z0, z1), r*d.s, "cut" if cut else "add")


def _rod(d, p0, p1, dia, cut=False):
    return dict(ev._drill(d.scale(*p0), d.scale(*p1), dia*d.s), mode="cut" if cut else "add")


def _leg(d, pts, dia, bend):
    return {"op": "sweep", "path": [[ev._r(v) for v in d.scale(*p)] for p in pts], "path_type": "polyline",
            "bend_radius": ev._r(bend*d.s), "profile": "circle", "diameter": ev._r(dia*d.s), "mode": "add"}


def _quarter(features):
    """The same features turned a quarter turn about the vertical axis, (x, y) to (y, -x): what faced +X faces -Y, and what lay
    along Y lies along X. Only the kinds of feature drawn in these models (boxes and tapers, revolves, round sweeps)."""
    out = []
    for f in features:
        g = dict(f)
        if f["op"] == "loft":
            secs = []
            for q in f["sections"]:
                q = dict(q)
                q["x"], q["y"] = q.get("y", 0.0), -q.get("x", 0.0)
                if q["shape"] == "rect":
                    q["length"], q["width"] = q["width"], q["length"]
                secs.append(q)
            g["sections"] = secs
        elif f["op"] == "revolve":
            g["cx"], g["cy"] = f.get("cy", 0.0), -f.get("cx", 0.0)
        elif f["op"] == "sweep" and f["profile"] == "circle":
            g["path"] = [[ev._r(p[1]), ev._r(-p[0]), p[2]] for p in f["path"]]
        else:
            raise ValueError(f["op"])
        out.append(g)
    return out


def _model3(key, name, subject, draw, meter, *, axis="length", kind=LENGTH, default=90, lo=55, hi=160, note="", printing=UPRIGHT, own="", example=None, turn=False):
    """`meter` reads one large dimension (in the drawing's units) off the features: at size 100 it gives `unit`."""
    if turn:
        draw = (lambda f: lambda d: _quarter(f(d)))(draw)
    unit = meter(draw(Drawing(100)))
    return Recipe(key, name, r"\b(?:(?:toy|model) )?(?:" + subject + r")\b" + END, (Size(axis, axis, default, lo, hi, **kind),),
                  lambda p: draw(Drawing(p[axis])), lambda f: {axis: meter(f)*100/unit}, own="toy model " + own,
                  notes=lambda *_: [note + " " + SMALL], example=example or ("an " if name[0] in "AEIO" else "a ") + name.lower(), printing=printing)


def _len0(f):
    return f[0]["sections"][0]["length"]


def _top(i):
    return lambda f: f[i]["sections"][-1]["z"]


def _helicopter(d):
    skids = [_b(d, -30, 38, -23.5, -20.5, 0, 3), _b(d, -30, 38, 20.5, 23.5, 0, 3)]
    struts = [d.taper((2, x, x+4, *sorted((s*20.5, s*23.5))), (19, x, x+4, *sorted((s*15, s*18.5)))) for x in (-18, 24) for s in (-1, 1)]
    windows = [_b(d, 8, 36, *sorted((s*14.5, s*19)), 30, 44, cut=True) for s in (-1, 1)]
    return [_b(d, -14, 50, -18, 18, 18, 52, 14), _b(d, -50, -10, -4.5, 4.5, 36, 46), _b(d, -48, -38, -2, 2, 38, 66),
            _b(d, -3, 3, -3, 3, 50, 63), _b(d, -40, 40, -2.5, 2.5, 62, 64), _b(d, -2.5, 2.5, -40, 40, 63.5, 65.5),
            *skids, *struts, *windows]


def _skate(d):
    wheels = [d.axle(x, a, b, 6, 12) for x in (-27, 27) for a, b in ((-15.5, -10), (10, 15.5))]
    return [_b(d, -34, 34, -12, 12, 13, 17.8, 3), d.taper((13, 24, 33.4, -12, 12), (22.6, 40, 50, -12, 12)),
            d.taper((13, -33.4, -24, -12, 12), (22.6, -50, -40, -12, 12)),
            _b(d, 38.7, 50, -12, 12, 15.7, 22.6), _b(d, -50, -38.7, -12, 12, 15.7, 22.6),
            *[_b(d, x-4, x+4, -11, 11, 8, 14) for x in (-27, 27)], *wheels]


def _church(d):
    side = [_b(d, x, x+6, *sorted((s*19, s*23.5)), 12, 26, cut=True) for x in (-42, -28, -14) for s in (-1, 1)]
    return [_b(d, -50, 20, -22, 22, 0, 34), d.taper((34, -50, 20, -22, 22), (54, -50, 20, -2, 2)),
            _b(d, 16, 50, -14, 14, 0, 62), d.taper((62, 16, 50, -14, 14), (100, 31, 35, -2, 2)),
            _b(d, 44, 52, -5, 5, -1, 18, cut=True), _b(d, 44, 52, -3, 3, 40, 54, cut=True), *side]


def _taco(d):
    balls = [(-12, 30, 35), (12, 27, 36.5), (0, 25, 34.2)]
    return [_rod(d, (-28, 0, 50), (28, 0, 50), 100), _rod(d, (-30, 0, 50), (30, 0, 50), 84, True), _b(d, -40, 40, -60, 60, 50, 110, cut=True),
            _b(d, -40, 40, -60, 60, -10, 4, cut=True), *[_blob(d, x, 0, z, r, -72, 72, 9) for x, r, z in balls]]


def _wedge(d):
    w = Drawing(100*d.s, 36*d.s)
    return [w.slab(-50, 50, -34, 34), w.trim(-50, 34, 50, 0), w.trim(50, 0, -50, -34),
            _rod(d, (-18, -40, 20), (-18, 40, 20), 15, True), _rod(d, (8, -40, 12), (8, 40, 12), 11, True),
            _rod(d, (-26, -40, 8), (-26, 40, 8), 8, True)]


def _ufo_profile(h):
    dome = _ball(18, 24, 10, 72, 7)
    pts = [(0, 3), (5, 3), (18, 0), (28, 0), (40, 5), (50, 12), (50, 15), (40, 21), (24, 24), *dome, (0, dome[-1][1])]
    return [(r*h/100, z*h/100) for r, z in pts]


def _saturn(p):
    s = p["diameter"]/100
    ball = _ball(30*s, 33*s, -75, 75, 12)
    return [_turn([(0, ball[0][1]), *ball, (0, ball[-1][1])]), _turn([(27*s, 31.75*s), (50*s, 31.75*s), (50*s, 34.25*s), (27*s, 34.25*s)])]


def _spider(d):
    legs = []
    for s in (-1, 1):
        for a in (22, 58, 98, 130):
            c, n = math.cos(math.radians(a)), math.sin(math.radians(a))
            legs.append(_leg(d, [(8, 0, 50), (8+46*c, s*46*n, 66), (8+46*c, s*46*n, 0)], 5, 9))
    return [_blob(d, -14, 0, 100-30*math.sin(math.radians(72)), 30, -72, 72, 10), _blob(d, 14, 0, 46, 16), *legs]


def _crab(d):
    claws = [_b(d, 26, 46, *sorted((s*27, s*50)), 12, 32, 6) for s in (-1, 1)]
    arms = [_b(d, 10, 28, *sorted((s*24, s*32)), 14, 28) for s in (-1, 1)]
    notch = [_b(d, 38, 52, *sorted((s*37, s*40)), 0, 40, cut=True) for s in (-1, 1)]
    legs = [_leg(d, [(x, s*24, 20), (x, s*44, 28), (x, s*44, 0)], 5, 5) for x in (-16, -4, 8) for s in (-1, 1)]
    return [_b(d, -20, 16, -28, 28, 10, 32, 12), *[_rod(d, (14, s*10, 28), (14, s*10, 41), 5) for s in (-1, 1)], *arms, *claws, *notch, *legs]


def _octopus(d):
    legs = []
    for k in range(8):
        a = math.radians(22.5 + 45*k)
        c, n = math.cos(a), math.sin(a)
        legs.append(_leg(d, [(7*c, 7*n, 44), (24*c, 24*n, 30), (42*c, 42*n, 3), (48*c, 48*n, 3)], 6, 10))
    return [_blob(d, 0, 0, 100-33*math.sin(math.radians(72)), 33), *legs]


def _snail(d):
    return [_b(d, -50, 38, -9, 9, 0, 10, 5), d.taper((8, 26, 42, -8, 8), (36, 40, 50, -6, 6)),
            *[_rod(d, (44, s*4.5, 34), (46, s*4.5, 50), 3) for s in (-1, 1)],
            d.axle(-12, -12, 12, 36, 62), d.axle(-12, -15, 15, 36, 44), d.axle(-12, -18, 18, 36, 26), d.axle(-12, -21, 21, 36, 10)]


def _trex(d):
    legs = [part for sd in (-1, 1) for part in (_b(d, -8, 26, *sorted((sd*8, sd*17)), 0, 7, 3),
                                                 d.taper((6, -6, 12, *sorted((sd*8, sd*17))), (46, -16, 6, *sorted((sd*8, sd*17)))))]
    return [d.taper((36, -26, 18, -15, 15), (68, -18, 26, -12, 12)), d.taper((64, 14, 30, -9, 9), (84, 26, 44, -7, 7)), _b(d, 28, 62, -9, 9, 80, 100, 5),
            _b(d, 44, 64, -12, 12, 88.2, 89.8, cut=True),
            d.taper((0, -76, -62, -4, 4), (46, -26, -8, -12, 12)), *legs,
            *[_rod(d, (20, s*13, 58), (30, s*16, 48), 5) for s in (-1, 1)]]


def _ladybug(p):
    d = Drawing(p["length"])
    cx, rad = -8, 42                                     # the wing covers: a flat rim, then a dome
    dome = [(rad*math.cos(math.radians(a)), 5 + 29*math.sin(math.radians(a))) for a in range(0, 85, 12)]
    spots = [dict(_blob(d, cx + x, y, 5 + 29*math.sqrt(1-(math.hypot(x, y)/rad)**2), 4.6, -84, 84, 8), mode="cut")
             for x, y in ((-20, 14), (-20, -14), (0, 26), (0, -26), (22, 12), (22, -12))]
    feelers = [_rod(d, (43, s*3, 15), (48, s*8, 25), 3.2) for s in (-1, 1)]
    legs = [_b(d, x-2.5, x+2.5, *sorted((s*33, s*47)), 0, 4) for x in (-24, -6, 12) for s in (-1, 1)]
    return [dict(_turn([(r*d.s, z*d.s) for r, z in [(0, 0), (rad, 0), *dome, (0, dome[-1][1])]]), cx=ev._r(cx*d.s)),
            _blob(d, 39, 0, 9.526, 11, -60, 60, 8), *feelers, *legs, *spots, _b(d, -52, 30, -0.9, 0.9, 8, 40, cut=True)]


def _teapot(p):
    s = p["height"]/100
    knob = _ball(8, 100-8*math.sin(math.radians(72)), -60, 72, 8)
    prof = [(0, 0), (28, 0), (38, 8), (46, 26), (47, 42), (42, 56), (32, 64), (28, 66), (24, 70), (15, 76), (10, 79), *knob, (0, knob[-1][1])]
    pts = [(r*s, z*s) for r, z in prof]
    d = Drawing(p["height"])
    return [_turn(pts), _rod(d, (34, 0, 20), (68, 0, 60), 12),
            ev._strap([tuple(v*s for v in q) for q in ((-36, 0, 56), (-62, 0, 56), (-62, 0, 22), (-38, 0, 22))], 10*s, 8*s, ev._bend(10*s, 8*s))]


def _candle_profile():
    return [(0, 0), (32, 0), (32, 4), (15, 8), (15, 78), (6, 80), (3, 82), (4, 88), (7, 92), (4, 97), (1.5, 100), (0, 100)]


def _cupcake_profile():
    ball = _ball(9, 100-9*math.sin(math.radians(72)), -50, 72, 8)
    return [(0, 0), (24, 0), (33, 34), (36, 37), (40, 40), (41, 47), (34, 52), (36, 56), (28, 59), (29, 64), (21, 67), (22, 72), (14, 75), (9, 80), *ball, (0, ball[-1][1])]


def _cake_profile():
    ball = _ball(7, 100-7*math.sin(math.radians(72)), -50, 72, 8)
    return [(0, 0), (54, 0), (54, 4), (48, 4), (48, 36), (51, 37), (51, 41), (48, 42), (34, 42), (34, 62), (37, 63), (37, 67), (34, 68),
            (21, 68), (21, 82), (24, 83), (24, 86), (21, 87), (8, 87), *ball, (0, ball[-1][1])]


def _sushi_profile():
    return [(0, 0), (62, 0), (62, 88), (56, 88), (56, 94), (22, 94), (22, 100), (0, 100)]


def _read_height(f):
    return dict(height=max(z for _, z in f[0]["profile"]))


MODELS = (
    _model3("helicopter", "Helicopter", "helicopter|copter", _helicopter, _len0, note="A solid model: the rotor does not turn and nothing flies.",
            printing="Print upright with supports."),
    _model3("skateboard", "Skateboard", "skate ?board", _skate, _len0, note="A solid model: the four wheels do not turn.",
            printing="Print on its side with supports.", own="wheels deck"),
    _model3("church", "Church", "church|chapel", _church, _top(3), axis="height", kind=HEIGHT, note="A solid house with a tower and spire. Nothing opens.",
            own="tower spire steeple"),
    _model3("taco", "Taco", "tacos?", _taco, lambda f: f[0]["diameter"], axis="width", kind=WIDTH, default=90, lo=55, hi=160, note="One solid model. " + NO_FOOD, own="filling shell", turn=True, printing="Print upright on its base with supports."),
    _model3("cheese_wedge", "Cheese wedge", "(?:swiss |yellow )?cheese(?: wedge)?|wedge of cheese|piece of cheese", _wedge, _len0,
            note="A solid wedge with three holes through it. " + NO_FOOD, printing="Print on its side.", own="swiss yellow piece"),
    _model3("spider", "Spider", "spider", _spider, lambda f: max(z for _, z in f[0]["profile"]), axis="height", kind=HEIGHT, default=60, lo=40, hi=140,
            note="A solid spider with eight legs. Nothing moves.", printing="Print turned over with supports and a brim."),
    _model3("crab", "Crab", "crab", _crab, lambda f: f[0]["sections"][0]["length"], axis="width", kind=WIDTH, default=70, lo=45, hi=140,
            note="A solid crab with two claws and six legs. Nothing moves.", printing="Print on its side with supports.", turn=True),
    _model3("octopus", "Octopus", "octopus", _octopus, lambda f: max(z for _, z in f[0]["profile"]), axis="height", kind=HEIGHT, default=60, lo=40, hi=140,
            note="A solid octopus with eight arms. Nothing moves.", printing="Print turned over with supports and a brim."),
    _model3("snail", "Snail", "snail", _snail, _len0, note="A solid snail with a stepped shell. Nothing moves.", printing="Print upright on its base with supports."),
    _model3("t_rex", "T rex", "t[ -]?rex|tyrannosaurus(?: rex)?", _trex, _top(2), axis="height", kind=HEIGHT, default=80, lo=50, hi=160,
            note="A solid dinosaur standing on two legs, with its tail on the ground. Nothing moves.", own="tyrannosaurus rex trex dinosaur", printing="Print upright on its base with supports."),
)

UFO = _part("ufo", "Flying saucer", r"\b(?:ufo|flying saucer|alien (?:ship|spaceship))\b" + END,
            (Size("diameter", "diameter", 90, 50, 160, **DIAMETER),), lambda p: [_turn(_ufo_profile(p["diameter"]))],
            lambda f: dict(diameter=2*max(r for r, _ in f[0]["profile"])), "A solid saucer with a dome. Nothing lights up and nothing flies. " + SMALL,
            own="ufo saucer alien spaceship", example="a ufo", printing="Print upright on its base with supports.")

SATURN = _part("saturn", "Planet with a ring", r"\b(?:saturn|ringed planet|planet with (?:a )?rings?)\b" + END,
               (Size("diameter", "ring diameter", 90, 50, 160, **DIAMETER),), _saturn, lambda f: dict(diameter=2*f[1]["profile"][1][0]),
               "A ball with a flat ring through its middle, one solid. Not to scale. " + SMALL, printing="Print on its side with supports under the ring and a brim.",
               own="saturn ringed planet ring", example="a saturn")

LADYBUG = _part("ladybug", "Ladybug", r"\b(?:(?:toy|model) )?(?:lady ?bug|lady ?bird)\b" + END,
                (Size("length", "length", 70, 40, 140, **LENGTH),), _ladybug, lambda f: dict(length=f[0]["profile"][1][0]*100/42),
                "A solid ladybug: a head with two feelers, six legs, six spots pressed in and a seam between the wings. Nothing moves. " + SMALL, printing="Print upright on its flat underside.", own="ladybird toy model")

TEAPOT = _part("teapot", "Teapot", r"\b(?:(?:toy|model) )?tea ?pot\b" + END,
               (Size("height", "height", 90, 50, 160, **HEIGHT),), _teapot, _read_height,
               "A solid model of a teapot: it holds nothing and it has no opening. " + SMALL, printing="Print upright with supports under the spout and handle.",
               own="toy model")

CANDLE = _ornament("candle", "Candle", "(?:(?:toy|model) )?candle", _candle_profile(), "A model of a candle with a flame, not wax.")
CUPCAKE = replace(_food(_ornament("cupcake", "Cupcake", "cup ?cakes?|muffin|fairy cake", _cupcake_profile(), "A solid cupcake with swirled icing and a cherry.")), own="muffin fairy", printing="Print upright on its base with supports.")
CAKE = _food(_ornament("cake", "Cake", "(?:(?:birthday|layer|tiered|wedding) )?cake", _cake_profile(), "A solid three-tier cake with a cherry on top."))

SUSHI = _food(_ornament("sushi", "Sushi roll", "sushi(?: roll)?|maki(?: roll)?", _sushi_profile(), "One solid piece of a sushi roll: a band, rice and a filling."))
MODELS = (*MODELS, SUSHI, UFO, SATURN, LADYBUG, TEAPOT, CANDLE, CUPCAKE, CAKE)


# ---------------------------------------------------------------------------- flat outlines
def _poly(d, pts):
    """A convex outline (counter-clockwise points): a blank slab over it, then each edge cuts off what lies outside."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    cuts = [d.trim(*pts[(i+1) % len(pts)], *pts[i]) for i in range(len(pts))]
    return [d.slab(min(xs) - 2, max(xs) + 2, min(ys) - 2, max(ys) + 2), *cuts]


def _cutstrip(d, p0, p1, w):
    """A rectangle cut right through the plate along a line: its corners are right angles, which cut a valley between two peaks."""
    return ev._groove((*d.scale(*p0), d.t/2), (*d.scale(*p1), d.t/2), w*d.s, d.t + 2)


def _outside(d, x, y, r):
    """Everything farther than r from the point is cut away: with a disc added first, the part left is a disc."""
    big = r + 400
    return dict(_turn([(r*d.s, -1), (big*d.s, -1), (big*d.s, d.t+1), (r*d.s, d.t+1)], "cut", cx=x*d.s), cy=ev._r(y*d.s))


def _band(d, pts, w, bend=0):
    """A flat band of constant width along a line of points, bent smoothly where it turns (never tighter than the band's own size allows)."""
    radius = max(bend * d.s, math.hypot(w * d.s, d.t) / 2 + .6) if bend else 0
    return {"op": "sweep", "path": [[ev._r(v) for v in (*d.scale(*q), d.t/2)] for q in pts], "path_type": "polyline",
            "bend_radius": ev._r(radius), "profile": "rect", "width": ev._r(w*d.s), "height": ev._r(d.t), "mode": "add"}


def _vein(d, x0, y0, x1, y1, w=2.4):
    """A groove 45 % of the thickness deep, along a straight line."""
    return ev._groove((*d.scale(x0, y0), d.t), (*d.scale(x1, y1), d.t), w*d.s, .9*d.t)


def _ring_cut(d, x, y, r0, r1):
    return dict(_turn([(r0*d.s, d.t-.45*d.t), (r1*d.s, d.t-.45*d.t), (r1*d.s, d.t+1), (r0*d.s, d.t+1)], "cut", cx=x*d.s), cy=ev._r(y*d.s))


def _dimple(d, x, y, r):
    return _ring_cut(d, x, y, 0, r)


def _leaf(d):
    """Two arcs of a circle make the pointed outline (a disc, with all that lies farther than its radius from the other centre cut away)."""
    # Separate the branches from the midrib and leave a solid floor even on thin charms.
    def vein(x, y, end_x, end_y):
        return ev._groove((*d.scale(x, y), d.t), (*d.scale(end_x, end_y), d.t), 2.2*d.s, min(.9*d.t, 2*(d.t - 1.3)))

    midrib = vein(-22, 0, 40, 0)
    veins = [vein(x, s*5, x+7, s*11) for x in (4, 19) for s in (-1, 1)]
    return [d.circle(13, -30, 50), _outside(d, 13, 30, 50), _cutstrip(d, (54, -12), (54, 12), 8), d.slab(-50, -24, -2.2, 2.2), midrib, *veins]


def _gem(d):
    return [*_poly(d, [(0, -44), (50, 8), (26, 34), (-26, 34), (-50, 8)]), _vein(d, -44, 8, 44, 8),
            _vein(d, -24, 30, -14, 8), _vein(d, 24, 30, 14, 8), _vein(d, -14, 8, -2, -36), _vein(d, 14, 8, 2, -36)]


def _kite(d):
    tail = [(0, -52), (0, -80), (-6, -98), (8, -116)]
    return [*_poly(d, [(0, -62), (50, 10), (0, 66), (-50, 10)]), _vein(d, 0, 58, 0, -48), _vein(d, -42, 10, 42, 10),
            *[d.strip(*a, *b, 5) for a, b in zip(tail, tail[1:])], *[d.circle(x, y, 7) for x, y in tail[1:3]]]


def _boomerang(d):
    return [d.circle(-40, 22, 10), d.circle(40, 22, 10), d.strip(0, 0, -40, 22, 20), d.strip(0, 0, 40, 22, 20), d.circle(0, 0, 10)]


def _hand(d):
    tips = (58, 74, 80, 70)
    return [d.slab(-40, 36, -48, 8, 12), *[d.slab(-40+19.67*k, -23+19.67*k, 0, h, 8.5) for k, h in enumerate(tips)],
            d.strip(28, -26, 51, 18, 18), d.circle(51, 18, 9)]


def _eye(d):
    """An almond of two circular arcs; the iris and the pupil stand up from it."""
    t = d.t
    base = max(.46*t, 1)
    plate = dict(_turn([(0, 0), (62.5*d.s, 0), (62.5*d.s, base), (0, base)], cx=0), cy=ev._r(-37.5*d.s))
    def raised(r, z1):
        return _turn([(0, .3*t), (r*d.s, .3*t), (r*d.s, z1*t), (0, z1*t)])
    return [plate, _outside(d, 0, 37.5, 62.5), raised(22, .7), raised(10, 1.0)]


def _mountain(d):
    """Two peaks, cut as one block with a valley between them: the valley is a right angle, cut by a rectangle turned on its corner."""
    hull = [(-50, -30), (50, -30), (50, -12), (24, 14), (-20, 30), (-50, 0)]
    caps = [(-27, 18), (-22, 13), (-17, 18), (-12, 14), (19, 1), (23, -3), (27, 1), (31, -2)]
    zig = [_vein(d, *caps[i], *caps[i+1], 2) for i in (0, 1, 2, 4, 5, 6)]
    r2 = math.sqrt(2) / 2
    w = 70.0
    p0 = (10 - w/2*r2, .5 + w/2*r2)
    return [*_poly(d, hull), _cutstrip(d, p0, (p0[0] + w*r2, p0[1] + w*r2), w), *zig]


def _wave(d):
    """One crest: a big disc with a smaller one bitten out of its right side, standing on a solid base. The upper tip is cut off square
    (so it is not a knife edge) and the base is added last, so the bite leaves it whole."""
    return [d.slab(-50, 50, -30, -12, 4), d.circle(-12, 10, 34), d.bore(0, 4, 52), _cutstrip(d, (12, 10), (12, 45), 24), d.slab(-50, 50, -30, -12, 4)]


def _palm(d):
    """A bent trunk on a small island and six drooping leaves. Each leaf is a wide band that bends downward, a narrower band that carries on
    to the tip and a small round end: wide in the middle, narrow at the end."""
    crown = (10, 30)
    parts = [d.slab(-50, 50, -66, -50, 5), _band(d, [(-2, -58), (-5, -30), (0, -6), (7, 14), crown], 8, 12), d.circle(*crown, 7)]
    def at(p, side, deg, length):
        return (p[0] + side * length * math.cos(math.radians(deg)), p[1] + length * math.sin(math.radians(deg)))
    for side in (1, -1):
        for start in (60, 28, -2):
            p1 = at(crown, side, start, 19)
            p2 = at(p1, side, start - 36, 13)
            p3 = at(p2, side, start - 70, 8)
            parts += [_band(d, [crown, p1, p2], 10, 8), _band(d, [p2, p3], 5), d.circle(*p3, 3)]
    return parts


def _moto(d):
    return [d.slab(-16, 12, 2, 22, 4), d.slab(-24, 20, 20, 34, 7), d.slab(-42, -14, 20, 28, 4), d.strip(-4, 12, -32, 0, 8),
            d.circle(-32, 0, 18), d.bore(-32, 0, 24), d.strip(-10, 6, -44, 8, 5),
            d.strip(32, 0, 18, 36, 7), d.strip(18, 36, 6, 42, 5), d.circle(27, 24, 6), d.circle(32, 0, 18), d.bore(32, 0, 24)]


def _highest(features):
    """The height of the highest thing added: a flat outline whose iris stands up from its plate is as thick as the iris."""
    top = 0.0
    for f in features:
        if f.get("mode", "add") != "add":
            continue
        if f["op"] == "loft":
            top = max(top, *[q["z"] for q in f["sections"]])
        elif f["op"] == "revolve":
            top = max(top, *[z for _, z in f["profile"]])
        elif f["op"] == "sweep":
            top = max(top, max(q[2] for q in f["path"]) + (f["diameter"] if f["profile"] == "circle" else f["height"]) / 2)
    return top


def _silhouette3(key, label, word, draw, hole, span=100, own="", raised=False, minimum=48):
    """Like the flat outlines of everyday_toys2, with the option that parts of the drawing stand up from the plate."""
    def read(f):
        if f[0]["op"] == "loft":
            a, b = f[0]["sections"]
            return dict(width=a["length"] * 100 / span, thickness=_highest(f) if raised else b["z"])
        q = f[0]["profile"]
        return dict(width=200 * q[1][0] / span, thickness=_highest(f) if raised else q[2][1])

    pair = _pair(key, label, "(?:(?:flat )?(?:" + word + "))", lambda p: draw(Drawing(p["width"], p["thickness"])), read,
                 lambda p: [v * p["width"] / 100 for v in hole],
                 (_flat_sizes(75, minimum, 180, 5), _flat_sizes(55, minimum, 120, 3)))
    return tuple(replace(r, own=r.own + " flat " + own, example=r.example.replace("a anchor", "an anchor").replace("a eye", "an eye")) for r in pair)


FLATS3 = (
    *_silhouette3("leaf", "Leaf", r"(?:green |autumn |tree )?(?:leaf|leaves(?!\s+(?:\d|by\b|a\s+(?:bit|little)\b|(?:much\s+|a\s+lot\s+)?(?:thick|thin|wid|narrow|long|short|big|small|larg|tall|deep))))", _leaf, (-3, -9), 100, "autumn tree green"),
    *_silhouette3("gem", "Gem", "(?:diamond|gem(?:stone)?|jewel)", _gem, (0, 21), 104, "diamond gemstone jewel"),
    *_silhouette3("kite", "Kite", "kite", _kite, (14, 26), 104),
    *_silhouette3("boomerang", "Boomerang", "boomerang", _boomerang, (0, 4), 20),
    *_silhouette3("hand", "Hand", "(?:open )?hand", _hand, (-2, -30), 76, "open fingers"),
    *_silhouette3("eye", "Eye", "eye", _eye, (-36, 0), 125, raised=True),
    *_silhouette3("mountain", "Mountain", "mountains?", _mountain, (-36, -12), 104, "peaks"),
    *_silhouette3("wave", "Wave", "waves?|ocean wave|sea wave", _wave, (-38, -21), 100, "ocean sea"),
    *_silhouette3("palm_tree", "Palm tree", "palm(?: tree)?", _palm, (-36, -58), 100, "palm"),
    *_silhouette3("motorcycle", "Motorcycle", "motor ?(?:cycle|bike)", _moto, (-2, 12), 28, "motorbike"),
)

# ---------------------------------------------------------------------------- a maze
# A 7 by 7 maze, one fixed layout: the passages are channels cut down into a solid plate, so the walls between them stand 5 mm above
# a 2 mm floor. MAZE_TRAILS lists the passages as paths of cells (row, column; row 0 on the far side): together they join all 49 cells
# without a loop, so there is exactly one way between any two cells. The way in is the left of cell (0, 0), the way out the
# right of cell (6, 6); the plate's border is closed everywhere else.
MAZE_N = 7
MAZE_IN, MAZE_OUT = (0, 0), (6, 6)
MAZE_TRAILS = (
    ((6, 5), (6, 6), (5, 6), (4, 6), (4, 5), (5, 5), (5, 4), (6, 4), (6, 3), (6, 2), (6, 1), (5, 1), (4, 1), (4, 2), (4, 3), (3, 3), (3, 4), (3, 5),
     (2, 5), (2, 6), (1, 6), (1, 5), (0, 5), (0, 4), (1, 4), (1, 3), (2, 3), (2, 2), (2, 1), (1, 1), (1, 0), (0, 0)),
    ((6, 1), (6, 0), (5, 0), (4, 0), (3, 0), (3, 1), (3, 2)), ((0, 1), (0, 2), (0, 3), (0, 4)), ((5, 4), (5, 3), (5, 2)), ((4, 4), (4, 5)),
    ((2, 4), (3, 4)), ((1, 2), (0, 2)), ((4, 6), (3, 6)), ((1, 6), (0, 6)), ((2, 0), (3, 0)),
)
MAZE_BASE, MAZE_FLOOR, MAZE_TOP, MAZE_EDGE = 7.0, 2.0, 7.0, 3.0      # mm: the plate's height, the floor under a passage, the border


def maze_passages() -> set[frozenset]:
    """The pairs of neighbouring cells that are joined by a passage."""
    out = set()
    for trail in MAZE_TRAILS:
        for a, b in zip(trail, trail[1:]):
            assert abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1
            out.add(frozenset((a, b)))
    return out


def maze_route() -> list[tuple[int, int]] | None:
    """The cells from the way in to the way out, found by a search through the passages only; None when there is no way."""
    joined = maze_passages()
    seen, todo = {MAZE_IN: None}, [MAZE_IN]
    for r, c in todo:
        for n in ((r-1, c), (r+1, c), (r, c-1), (r, c+1)):
            if frozenset(((r, c), n)) in joined and n not in seen:
                seen[n] = (r, c)
                todo.append(n)
    if MAZE_OUT not in seen:
        return None
    path, at = [], MAZE_OUT
    while at:
        path.append(at)
        at = seen[at]
    return path[::-1]


def maze_cell(w: float, r: int, c: int) -> tuple[float, float]:
    """The middle of cell (row, column) on a plate w mm wide."""
    cell = (w - 2*MAZE_EDGE) / MAZE_N
    return -w/2 + MAZE_EDGE + (c + .5)*cell, w/2 - MAZE_EDGE - (r + .5)*cell


def _maze(p):
    w = p["width"]
    cell = (w - 2*MAZE_EDGE) / MAZE_N
    gap = cell - .22*cell                                # the passage is what the walls leave of a cell
    z, h = (MAZE_FLOOR + MAZE_TOP + 1) / 2, MAZE_TOP + 1 - MAZE_FLOOR
    def channel(points):
        return {"op": "sweep", "path": [[ev._r(x), ev._r(y), z] for x, y in points], "path_type": "polyline", "bend_radius": 0.0,
                "profile": "rect", "width": ev._r(gap), "height": ev._r(h), "mode": "cut"}
    cuts = []
    for trail in MAZE_TRAILS:
        pts = [maze_cell(w, *q) for q in trail]
        for end, nxt in ((0, 1), (-1, -2)):               # a passage runs on to the far side of its end cell, so a dead end is whole
            (ex, ey), (nx, ny) = pts[end], pts[nxt]
            length = math.hypot(ex - nx, ey - ny)
            pts[end] = (ex + (ex - nx) / length * gap / 2, ey + (ey - ny) / length * gap / 2)
        for k in range(0, len(pts) - 1, 10):             # a sweep takes at most 32 points: long passages go in pieces that overlap
            cuts.append(channel(pts[k:k + 12]))
    (x0, y0), (x1, y1) = maze_cell(w, *MAZE_IN), maze_cell(w, *MAZE_OUT)
    return [_box(-w/2, w/2, -w/2, w/2, 0, MAZE_BASE, 3), *cuts, channel([(-w/2 - 1, y0), (x0, y0)]), channel([(x1, y1), (w/2 + 1, y1)])]


MAZE = _part(
    "maze", "Maze", r"\b(?:maze|labyrinth)s?\b" + END,
    (Size("width", "width", 90, 60, 120, **WIDTH),), _maze, lambda f: dict(width=_s(f)["length"]),
    "A square plate with a 7 by 7 maze cut into it, always the same one: a way in on the left, a way out on the right and exactly one route "
    "between them, between walls 5 mm high. Nothing is tested with a ball or a marble.", printing=FLAT, own="labyrinth")


USEFUL = (CONTROLLER, CHOPSTICK_REST, SPOON_REST, CABLE_CLIP, CURTAIN_RING, NAPKIN_RING, ICE_TRAY, SHOWER_CADDY, EGG_TRAY, DICE_TRAY,
          BRUSH_REST, PAGE_HOLDER, CLOCK_FACE)


TOYS3 = {r.id: r for r in (*USEFUL, MAZE, *MODELS, *FLATS3)}
FIGURES.update(TOYS3)
ev.PREFERRED.update(('dice_tray', 'brush_rest'))
for _recipe in TOYS3.values():
    ev.RECIPES[_recipe.id] = _recipe
    ev.PRIMARY[_recipe.id] = _recipe.sizes[0].name
