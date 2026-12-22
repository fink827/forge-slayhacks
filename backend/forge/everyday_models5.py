"""A fifth batch of everyday objects, each asked for by name and refused until now: a rose, a watering can, a tea-light shade, a wall clock,
a sunburst frame for a round mirror, a hanging ornament, a big model pencil and a card wallet. Every object is one solid made of Custom Part features,
and every one is FORGE's own design. A recipe's notes say what the object is not."""
from __future__ import annotations

import math
from dataclasses import replace

from . import everyday as ev
from . import everyday_home           # read when a note is written: it may be only half loaded now, when it is imported first
from .everyday import DIAMETER, FLAT, HEIGHT, LENGTH, SMALL, WIDTH, Recipe, Size, _box, _hole, _turn
from .everyday_figures import FIGURES, Drawing
from .everyday_models4 import _arc, _meter, _rod, _slice, _spin
from .everyday_parts import END

_UP = "Print upright with supports."

# What each drawing measures along its size's axis, in its own units, where that is not 100 (measured on the built solid).
SPAN: dict[str, float] = {}
# How each object prints best, as the engine's own measure of the built solid finds it.
WAY: dict[str, str] = {
    "rose": "Print upright with supports under the petals.", "ornament": "Print upright with supports under the ball.", "pencil": "Print upright, point up: no supports.",
    "watering_can": "Print upright with supports under the spout and the handle.",
    "lamp_shade": "Print upright: the tops of the slots bridge without supports.", "clock": FLAT, "mirror_frame": "Print flat, front face down: no supports.",
    "wallet": "Print it on its side, standing on a long edge: the pocket's roof then bridges only the pocket's own thickness, with no supports."}


def _fig(key, name, subject, draw, *, note, printing="", axis="height", default=80, lo=50, hi=160, own="", example=None, kind=None, prefix=True, small=True):
    """`span` is what the drawing measures along the size's axis, in its own units."""
    first = draw(Drawing(100))
    unit, span = _meter(first), SPAN.get(key, 100.0)
    assert unit >= .15*span and len(first) <= 23, (key, len(first))      # a Custom Part takes 24 features: one stays free for an added hole
    kind = kind or dict(height=HEIGHT, length=LENGTH, width=WIDTH, diameter=DIAMETER)[axis]
    return Recipe(key, name, (r"\b(?:(?:toy|model) )?(?:" + subject + r")\b" if prefix else r"\b(?:" + subject + r")\b") + END, (Size(axis, axis, default, lo, hi, **kind),),
                  lambda p: draw(Drawing(p[axis]*100/span)), lambda f: {axis: _meter(f)*span/unit}, own=("toy model " if prefix else "") + own,
                  notes=lambda *_: [note + (" " + SMALL if small else "")], example=example or ("an " if name[0] in "AEIOU" else "a ") + name.lower(), printing=WAY.get(key) or printing or _UP)


# ---------------------------------------------------------------------------- a rose
def _leaf(d, a, b, widths=(5.6, 9.2, 12.6, 16), thick=5.0):
    """A leaf: straps along one slanting line, each shorter and wider than the one before, so the outline swells in the middle. A strap ends square to its length,
    so no edge of the leaf is a knife edge (a slanting slab cut off by a level plane would end in one)."""
    out = []
    for i, w in enumerate(widths):
        t0, t1 = .13*i, 1 - .13*i
        p = [(a[0] + (b[0] - a[0])*t, 0, a[1] + (b[1] - a[1])*t) for t in (t0, t1)]
        out.append(ev._strap([tuple(v*d.s for v in q) for q in p], w*d.s, (thick - .3*i)*d.s, 0.0))
    return out


def _rose(d):
    """A rose in bloom on its stem. Each petal is a cup with a raised lip, set off the middle: five outside, three higher inside them, one round the bud.
    Where the cups overlap, one petal's lip runs behind the next one's. Two leaves, and a foot to stand on."""
    def cup(turn, off, pts):
        a = math.radians(turn)
        return _spin(d, pts, x=off*math.cos(a), y=off*math.sin(a))
    outer = [cup(72*k + 18, 9.5, [(0, 57), (4, 57), (11.5, 62), (15.6, 70), (16, 78), (14, 88), (10.6, 88), (10.6, 80.5), (0, 80.5)]) for k in range(5)]
    middle = [cup(120*k + 54, 6.4, [(0, 76), (8, 76), (11.4, 83), (11.4, 88), (10, 94), (6.8, 94), (6.8, 88), (0, 88)]) for k in range(3)]
    return [_spin(d, [(0, 0), (15, 0), (17, 2), (17, 3.4), (7, 6), (4, 10), (4, 50), (12, 61), (0, 61)]),                      # the foot, the stem and the cup under the bloom
            *_leaf(d, (1, 18), (23.8, 43)), *_leaf(d, (-1, 27), (-23.8, 52)),                                                  # two leaves
            *outer, *middle,
            _spin(d, [(0, 84), (6, 84), (8, 90), (7, 97.5), (4, 97.5), (4, 93.5), (0, 93.5)]), _spin(d, [(0, 91), (2.4, 91), (2.4, 100), (0, 100)], x=.6)]


# ---------------------------------------------------------------------------- a hanging ornament
def _ornament(d):
    """A drop: a round body that narrows upward in one curve to a cap, eight ribs down the body under a thin raised band, and a ring to hang it by."""
    r, low, high = 34, 66, 40
    zc = r*math.sin(math.radians(low))                                  # it stands on a flat
    def on(a):
        return r*math.cos(math.radians(a)), zc + r*math.sin(math.radians(a))
    ball = [on(-low + (high + low)*i/12) for i in range(13)]
    p0, p3 = on(high), (7.4, 74)                                        # from the ball to the neck: one curve that leaves the ball along its slope
    p1, p2 = (p0[0] - 9*math.sin(math.radians(high)), p0[1] + 9*math.cos(math.radians(high))), (p3[0], p3[1] - 9)
    neck = [tuple((1 - t)**3*a + 3*(1 - t)**2*t*b + 3*(1 - t)*t*t*c + t**3*e for a, b, c, e in zip(p0, p1, p2, p3)) for t in (i/8 for i in range(1, 9))]
    ribs = [_arc(d, (0, 0, zc), (math.cos(math.radians(45*k)), math.sin(math.radians(45*k)), 0), (0, 0, 1), r, -58, high - 3, 4) for k in range(8)]
    return [_spin(d, [(0, 0), *ball, *neck, (10, 74), (10, 77.4), (9.2, 78.2), (10, 79), (10, 84), (0, 84)]),
            *ribs, _spin(d, [(p0[0] - 4, p0[1] - 2.2), (p0[0] + 1.6, p0[1] - 2.2), (p0[0] + 2.3, p0[1] - .4), (p0[0] + .6, p0[1] + 2.4), (p0[0] - 4, p0[1] + 2.4)]),
            _rod(d, (0, -2.4, 91), (0, 2.4, 91), 18), _rod(d, (0, -4, 91), (0, 4, 91), 8.4, True)]


# ---------------------------------------------------------------------------- a big pencil
def _pencil(d):
    """A pencil standing on its eraser, point up: an eraser, a ferrule with two rings, six flats, a sharpened cone and the lead."""
    r = 8.0
    flat = r*math.cos(math.radians(30)) + .5                            # the six flats leave a little of the round at each corner
    def side(k):
        a = math.radians(60*k)
        x, y, tx, ty = flat*math.cos(a), flat*math.sin(a), -math.sin(a), math.cos(a)
        return _slice(d, x + 20*tx, y + 20*ty, x - 20*tx, y - 20*ty, 19.6, 92)
    return [_spin(d, [(0, 0), (7, 0), (7.6, .8), (7.6, 9), (8.6, 9), (8.6, 11.4), (8.1, 12), (8.6, 12.6), (8.6, 14.6), (8.1, 15.2), (8.6, 15.8), (8.6, 18.4),
                      (r, 19), (r, 74), (2.6, 93.4), (2.2, 93.4), (1.3, 100), (0, 100)]),
            *[side(k) for k in range(6)]]


FIGS5 = (
    _fig("rose", "Rose", "rose(?: flower| bloom)?|rosebud", _rose, default=100, lo=70, hi=180, own="flower bloom rosebud stem leaf leaves petals foot",
         note="FORGE's own rose, in bloom on a straight stem: five outer petals, three inner ones and one round the bud, two leaves and a round foot. "
              "No thorns. The stem is thin: print it large or handle it gently. One solid: not a real flower."),
    _fig("ornament", "Drop ornament", "(?<!snowflake )(?<!snow flake )(?:(?:tear ?drop|drop|ribbed) )?ornament(?![^.]*\\bsnow ?flakes?\\b)", _ornament, default=80, lo=50, hi=140, own="teardrop tear drop ribbed loop ring band ribs cap",
         example="an ornament",
         note="FORGE's own hanging ornament: a round body that narrows to a cap, eight ribs under a raised band, and a ring on top for a ribbon or a hook. "
              "Solid inside, so not light: print it with little infill for a thin branch. For a plain ball say “a bauble”."),
    _fig("pencil", "Big pencil", "(?:(?:big|giant|large|jumbo|huge|oversized?) )?pencil", _pencil, default=150, lo=90, hi=220, own="big giant large jumbo huge oversize oversized eraser ferrule lead point tip",
         example="a pencil",
         small=False,
         note="A big model pencil standing on its eraser, point up: six flats, a ferrule with two rings, a sharpened cone and the lead, all one solid of one material. "
              "A model to look at: there is no lead in it and it does not write. Tall on a small foot, it tips over easily."),
)


# ---------------------------------------------------------------------------- a watering can
_CAN = dict(wall=2.4, spout=2.4)  # mm, measured normal to each wall


def _can_level(h):
    """The height of the spout's mouth: water above it runs out."""
    return .9*h


def _can_radius(h, z):
    """The body's outer radius at a height: it is wider at the bottom."""
    return .36*h - .08*z


def _can(p):
    h = p["height"]
    t = _CAN["wall"]
    high = _can_level(h)
    # Enter normal to the tapered body and turn upright before the level mouth.
    # Both sweeps follow the same rounded bends to keep a constant wall.
    path = [(.26*h, 0, .2*h), (.42*h, 0, .2128*h), (.94*h, 0, .84*h)]
    diameter = .11*h + 2
    rim = _can_radius(h, h - 3) - t  # Turn the last 3 mm of the inner wall vertical.

    def tube(points, dia, bend):
        return {"op": "sweep", "path": [[ev._r(v) for v in q] for q in points], "path_type": "polyline", "bend_radius": ev._r(bend), "profile": "circle", "diameter": ev._r(dia), "mode": "add"}
    back = -_can_radius(h, .5*h) - .36*h
    handle = tube(((-_can_radius(h, .86*h) + 1.2, 0, .86*h), (back, 0, .86*h), (back, 0, .2*h), (-_can_radius(h, .2*h) + 1.2, 0, .2*h)), .08*h + 1, .14*h)
    brace = tube(((_can_radius(h, .78*h) - 1.2, 0, .78*h), (.89*h, 0, .78*h)), .05*h + 1, 0)       # a bar from the body to the spout
    return [_turn([(0, 0), (_can_radius(h, 0) - 2, 0), (_can_radius(h, 2), 2), (_can_radius(h, h), h), (0, h)]),
            tube([*path, (.94*h, 0, high)], diameter, .1*h), handle, brace,
            _turn([(0, t), (_can_radius(h, t) - t, t), (rim, h - 3), (rim, h + 1), (0, h + 1)], "cut"),      # hollow, open at the top
            dict(tube([*path, (.94*h, 0, high + 1)], diameter - 2*_CAN["spout"], .1*h), mode="cut")]     # the way through the spout


def can_holds_ml(p):
    """What the body holds up to the spout's mouth, in millilitres: a cone's frustum, from the drawing (the spout's own volume is left out)."""
    h, t = p["height"], _CAN["wall"]
    a, b = _can_radius(h, t) - t, _can_radius(h, _can_level(h)) - t
    return math.pi*(_can_level(h) - t)*(a*a + a*b + b*b)/3/1000


WATERING_CAN = Recipe(
    "watering_can", "Watering can", r"\b(?:(?:desk|plant|house ?plant|indoor|mini) )*watering[ -]?cans?\b" + END,
    (Size("height", "height", 100, 70, 120, **HEIGHT),), _can, lambda f: {"height": f[0]["profile"][3][1]},
    own="desk plant plants houseplant house indoor mini water spout handle hollow open top",
    notes=lambda p, *_: [f"A small watering can for desk plants: a round body {.72*p['height']:g} mm across at the bottom, open at the top, a spout rising to a level mouth "
                         f"{_can_level(p['height']):g} mm up, a bar that steadies the spout, and a handle at the back. About {1.73*p['height'] + 2:.0f} mm long from handle to spout.",
                         f"Hollow, with {_CAN['wall']:g} mm walls: it holds about {round(can_holds_ml(p), -1):g} ml up to the spout's mouth (worked out from the drawing, not measured). "
                         "No sprinkler head on the spout.",
                         "Whether a print holds water depends on how it is printed: FORGE has not tested it. Try it over a sink first, and use more walls or a sealer if it seeps. "
                         "Cold water only: printed plastic softens with heat."],
    example="a watering can", printing=WAY["watering_can"])


# ---------------------------------------------------------------------------- a shade over a tea light
def _shade_wall(dia):
    """The cone's wall: its outer radius at the bottom rim and at the top rim, and the inner radius at the very bottom and the very top (the wall is a twentieth of the diameter thick, measured square to it: a thinner one meshes too coarsely)."""
    r, h, band = dia/2, .85*dia, 1.2
    low, high = r - band, .55*r
    k = (high - low)/(h - 8.4)                                           # how much the wall leans in per mm of height
    t = .05*dia*math.hypot(1, k)
    return low, high, low - 4.2*k - t, high + 4.2*k - t


def _shade(p):
    dia = p["diameter"]
    r, h, band = dia/2, .85*dia, 1.2
    low, high, inside, inside_top = _shade_wall(dia)
    lean = (high - low)/(h - 8.4)
    out, up = 1/math.hypot(1, lean), -lean/math.hypot(1, lean)        # square to the wall, pointing out of it
    mid = (low + high)/2 - 1
    slots = []
    for k in range(12):                                                 # each slot is cut square to the wall, so its ends are square too
        a = math.radians(30*k + 15)
        c, s = math.cos(a), math.sin(a)
        slots.append(ev._groove(((mid - 7*out)*c, (mid - 7*out)*s, .5*h - 7*up), ((mid + 7*out)*c, (mid + 7*out)*s, .5*h + 7*up), .065*dia, .56*h))
    # The body starts 1 mm up, the slots are cut and every edge is rounded; a foot ring is added after, so that the bottom face
    # stays flat and whole. The ring's inside is straight up: the body's inside cone leans in above it, so no face of the ring
    # lies on a face of the body (a ring sharing the body's inside cone left a seam that broke the STL mesh at some sizes).
    return [_turn([(inside - (inside - inside_top)/h, 1), (r, 1), (r, 3), (low, 4.2), (high, h - 4.2), (high + band, h - 3), (high + band, h), (inside_top, h)]),
            *slots, {"op": "fillet", "edges": "all", "size": 1.0},     # rounded slot edges: a ray from the face beside a sharp edge would meet the slot's side within a hair
            _turn([(inside, 0), (r, 0), (r, 2.5), (inside, 2.5)])]


LAMP_SHADE = Recipe(
    "lamp_shade", "Tea-light shade", r"\b(?:(?:(?:led )?tea[ -]?light|candle|votive) (?:lamp ?shade|shade|cover|lantern|luminary)|lantern|luminary)s?\b" + END,
    (Size("diameter", "bottom diameter", 80, 60, 120, **DIAMETER),), _shade, lambda f: {"diameter": 2*f[0]["profile"][1][0]},
    own="led tea light tealight candle votive lamp shade lampshade cover lantern luminary slots decorative decoration table",
    notes=lambda p, *_: [f"A decorative shade that stands over an LED tea light: a cone open at both ends, {.85*p['diameter']:g} mm high, with twelve slots for the light, "
                         f"a rim at each end and a wall {.05*p['diameter']:g} mm thick. The opening underneath is {2*_shade_wall(p['diameter'])[2]:.1f} mm across; a tea light is about {everyday_home.TEALIGHT['d']:g} mm across and "
                         f"{everyday_home.TEALIGHT['h']:g} mm high (Wikipedia): measure yours.",
                         "Not a shade for a lamp with a bulb: it has no fitter ring, because FORGE has no measured size for one. For a plain large shade say “a lampshade”. "
                         "LED tea lights only, never a flame: printed plastic softens with heat and can burn."],
    example="a tea light shade", printing=WAY["lamp_shade"])


# ---------------------------------------------------------------------------- a wall clock
def _mark(r0, r1, turn, wide):
    """An hour mark that stands 2.2 mm above the face, from one radius to the other."""
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return {"op": "sweep", "path": [[ev._r(r0*c), ev._r(r0*s), 4.6], [ev._r(r1*c), ev._r(r1*s), 4.6]], "path_type": "polyline", "bend_radius": 0.0,
            "profile": "rect", "width": ev._r(wide), "height": 3.2, "mode": "add"}


def _clock(p):
    r = p["diameter"]/2
    marks = [_mark((.56 if k % 3 == 0 else .7)*r, .86*r - 1, 30*k, (.085 if k % 3 == 0 else .05)*r) for k in range(12)]
    return [_turn([(0, 0), (r - 1, 0), (r, 1), (r, 8), (r - 5, 8), (r - 8, 4), (0, 4)]), *marks, _hole(0, 0, p["hole"])]


CLOCK = Recipe(
    "clock", "Wall clock", r"\b(?:(?:wall|kitchen|round) )?clocks?\b" + END,
    (Size("diameter", "diameter", 200, 120, 250, **DIAMETER),
     Size("hole", "centre hole", 9, 6, 16, words=("hole", "centre hole", "center hole", "shaft hole"), patterns=(r"{N}\s+(?:centre|center|shaft) hole\b", r"{N}\s+shaft\b"),
          why="FORGE's choice and not a standard: measure your movement's shaft")),
    _clock, lambda f: {"diameter": 2*f[0]["profile"][3][0], "hole": f[13]["diameter"]},
    own="wall kitchen round face dial rim hour hours marks centre center shaft movement",
    notes=lambda p, *_: [f"A wall clock's body: a round face 4 mm thick in a raised rim, twelve raised hour marks (longer at 12, 3, 6 and 9) and a {p['hole']:g} mm centre hole "
                         "for a clock movement's shaft. Shafts differ and FORGE knows no standard size: measure your movement's shaft and say e.g. “with an 8 mm centre hole”.",
                         "Not a working clock: no movement, no hands and no numbers. A quartz movement with hands is bought, pushed through the hole from behind and held "
                         "by its own nut; it usually brings its own hanger. Check that its shaft is long enough for a 4 mm face."],
    example="a wall clock", printing=FLAT)


# ---------------------------------------------------------------------------- a frame for a round mirror
_MIRROR = dict(room=0.6, lip=3.0, front=3.0, rays=20)      # mm of room round the mirror, of frame over its edge, of frame in front of it; rays round the rim


def _frame_sizes(p):
    border = .08*p["mirror"] + 8
    recess = p["mirror"]/2 + _MIRROR["room"]/2
    return recess, recess + border, border             # the recess's radius, the ring's outer radius, the ring's width


def _frame_reach(p, k=0):
    """How far a ray stands out from the ring: the even ones are long."""
    return (1.9 if k % 2 == 0 else 1.1)*_frame_sizes(p)[2]


def _frame(p):
    recess, out, border = _frame_sizes(p)
    front, high = _MIRROR["front"], _MIRROR["front"] + p["depth"]
    rays = []
    for k in range(_MIRROR["rays"]):                    # thin rays, long and short in turn
        a = math.pi/2 + 2*math.pi*(k + .5)/_MIRROR["rays"]
        c, s, far = math.cos(a), math.sin(a), out + _frame_reach(p, k)
        rays.append({"op": "sweep", "path": [[ev._r((out - 2)*c), ev._r((out - 2)*s), ev._r(high/2)], [ev._r(far*c), ev._r(far*s), ev._r(high/2)]], "path_type": "polyline",
                     "bend_radius": 0.0, "profile": "rect", "width": ev._r(.04*p["mirror"] + 2.4), "height": ev._r(high), "mode": "add"})
    hang = recess + border/2
    return [_turn([(p["mirror"]/2 - _MIRROR["lip"], 0), (out - 1.5, 0), (out, 1.5), (out, high), (recess, high), (recess, front), (p["mirror"]/2 - _MIRROR["lip"], front)]),
            *rays, ev._drill((0, hang, -1), (0, hang, high + 1), 4)]                # a hole in the ring at the top takes a nail or a cord


MIRROR_FRAME = Recipe(
    "mirror_frame", "Round mirror frame",
    r"\b(?:(?:(?:round|circular|sunburst) )?mirror (?:frame|surround)s?|frames? for (?:an? |my |the )?(?:[\w.#]+ ){0,3}mirrors?)\b",
    (Size("mirror", "mirror diameter", 80, 40, 110, words=("mirror diameter", "mirror", "diameter", "dia", "across", "wide"), more=("bigger", "larger", "wider"), less=("smaller", "narrower"),
          patterns=(r"{N}\s+(?:wide\s+|diameter\s+|round\s+|circular\s+)*mirror\b",)),
     Size("depth", "recess depth", 4, 2, 8, words=("recess depth", "recess", "deep", "depth", "thick", "thickness"), more=("deeper", "thicker"), less=("shallower", "thinner"))),
    _frame, lambda f: {"mirror": 2*f[0]["profile"][4][0] - _MIRROR["room"], "depth": f[0]["profile"][3][1] - f[0]["profile"][5][1]},
    own="round circular sunburst sun mirror frame surround recess back rays rim hang hole glass",
    notes=lambda p, *_: [f"A sunburst frame for a round mirror {p['mirror']:g} mm across: twenty thin rays round a ring, long and short in turn, about "
                         f"{2*(_frame_sizes(p)[1] + _frame_reach(p)):.0f} mm across in all. The ring has a 4 mm hole at the top to hang it.",
                         f"The mirror lies in a recess in the back, {p['mirror'] + _MIRROR['room']:g} mm across ({_MIRROR['room']:g} mm of room) and {p['depth']:g} mm deep, behind a front "
                         f"that covers {_MIRROR['lip']:g} mm of its edge. It is not included and nothing clips it in: fix it with glue or mounting tape that suits glass.",
                         "Measure your mirror, its thickness too, before printing. FORGE has not checked what weight the hanging hole carries."],
    example="a round mirror frame", printing=WAY["mirror_frame"])


# ---------------------------------------------------------------------------- a card wallet
# ISO/IEC 7810, ID-1: the size of bank cards and most identity cards, 85.60 mm by 53.98 mm.
ID1 = (85.60, 53.98)
_WALLET = dict(face=1.6, side=2.0, end=2.0, room_w=0.6, room_l=0.4)


def _wallet_box(p):
    return ID1[0] + _WALLET["room_l"] + _WALLET["end"], ID1[1] + _WALLET["room_w"] + 2*_WALLET["side"], p["pocket"] + 2*_WALLET["face"]


def _wallet(p):
    n, w, t = _wallet_box(p)
    f = _WALLET["face"]
    return [_box(-n/2, n/2, -w/2, w/2, 0, t, 4), _box(n/2 - 8, n/2, -w/2, w/2, 0, t),                                           # square at the open end, where the walls end
            _box(-n/2 + _WALLET["end"], n/2 + 2, -w/2 + _WALLET["side"], w/2 - _WALLET["side"], f, f + p["pocket"], 2, "cut"),      # the pocket, open at one end
            ev._drill((n/2, 0, -1), (n/2, 0, t + 1), 22),                                                                            # a notch to take hold of the cards
            _box(-26, 6, -5.5, 5.5, f + p["pocket"] - .5, t + 1, 5.5, "cut")]                                                       # a slot to push them out with a thumb


WALLET = Recipe(
    "wallet", "Card wallet", r"\b(?:(?:(?:slim|thin|minimal|minimalist|hard|rigid|simple|credit|bank|card) )*wallets?|(?:(?:credit|bank) )?card (?:holder )?sleeves?)\b" + END,
    (Size("pocket", "pocket thickness", 4, 2, 10, words=("pocket thickness", "pocket", "thick", "thickness", "deep", "depth"), more=("thicker", "deeper", "bigger", "larger"),
          less=("thinner", "shallower", "smaller", "slimmer"), patterns=(r"{N}\s+(?:thick\s+|deep\s+)?(?:pocket|stack)\b",)),),
    _wallet, lambda f: {"pocket": f[2]["sections"][1]["z"] - f[2]["sections"][0]["z"]},
    own="slim thin minimal minimalist hard rigid simple credit bank card cards holder sleeve pocket stack notch slot id",
    notes=lambda p, *_: [f"A slim, rigid card wallet: one pocket, open at one end, for ID-1 cards ({ID1[0]:.2f} × {ID1[1]:.2f} mm, ISO/IEC 7810: bank cards and most identity cards). "
                         f"Outside it is {_wallet_box(p)[0]:g} × {_wallet_box(p)[1]:g} × {_wallet_box(p)[2]:g} mm, with a notch to take hold of the cards and a slot to push them out.",
                         f"The pocket is {ID1[1] + _WALLET['room_w']:g} mm wide and {p['pocket']:g} mm thick: measure your stack of cards and say the pocket, e.g. “with a 5 mm pocket”. "
                         "Nothing holds the cards in but the fit: carry it opening up or put a band round it.",
                         "It does not fold, has no place for notes or coins and does not shield cards from being read."],
    example="a card wallet", printing=WAY["wallet"])

USEFUL5 = (WATERING_CAN, LAMP_SHADE, CLOCK, MIRROR_FRAME, WALLET)

MODELS5 = {r.id: replace(r, printing=WAY.get(r.id, r.printing)) for r in (*FIGS5, *USEFUL5)}

# What a model has, as a request may name it ("a rose with a stem"): the notes already say so, and nothing is refused.
_HAS = dict(rose="stem leaf leaves petals foot", ornament="loop ring band ribs cap", pencil="eraser ferrule lead point tip", watering_can="spout handle",
            lamp_shade="slots rim", clock="rim marks", mirror_frame="recess rays", wallet="notch slot")
for _key, _words in _HAS.items():
    ev.HAS[_key] = ((r"\b(?:" + "|".join(w if w.endswith("s") else w + "s?" for w in _words.split()) + r")\b", ""),)
FIGURES.update(MODELS5)
for _recipe in MODELS5.values():
    ev.RECIPES[_recipe.id] = _recipe
    ev.PRIMARY[_recipe.id] = _recipe.sizes[0].name
ev.BARE["lamp_shade"] = (r"^(?:lantern|luminary)s?$", "Read it as a shade that stands over an LED tea light: FORGE makes no lantern with a handle or a door.")

# "card holder sleeve" starts at the same word as the shorter desk holder.
ev.PREFERRED.add("wallet")
