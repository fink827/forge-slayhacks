"""Simple shapes people ask for by name: a heart, a star, a snowflake, a small tree, a cup, a tray for keys.
Every size is FORGE's choice. They are made from Custom Part features, so each one stays editable."""
from __future__ import annotations

import math

from . import everyday as ev
from .everyday import DIAMETER, FLAT, HEIGHT, LENGTH, NO_FOOD, SMALL, THICK, WALL, WIDTH, Recipe, Size, _box, _hole, _r, _turn
from .everyday_parts import END, UPRIGHT, _HEART, _ball, _bar, _disc, _figure, _flat_sizes, _flat_top, _pair

_OVER = 0.05                       # the rounds are this much larger than the side they stand on: met exactly at its corners, rounded sizes left hairline gaps


def _heart(p):
    a, t = (p["width"] - 2 * _OVER) / _HEART, p["thickness"]
    h = a / math.sqrt(2)           # half the square's diagonal: its corners are (0, 0), (±h, h), (0, 2h)
    return [_bar((-h / 2, h / 2, t / 2), (h / 2, 1.5 * h, t / 2), a, t), _disc(-h / 2, 1.5 * h, a / 2 + _OVER, t), _disc(h / 2, 1.5 * h, a / 2 + _OVER, t)]


def _heart_read(f):
    return {"width": f[0]["width"] * _HEART + 2 * _OVER, "thickness": f[0]["height"]}


HEARTS = _pair("heart", "Heart", "hearts?", _heart, _heart_read,
               lambda p: (-p["width"] / _HEART / math.sqrt(2) / 2, 1.5 * p["width"] / _HEART / math.sqrt(2)),
               (_flat_sizes(60, 25, 180, 5), _flat_sizes(40, 25, 120, 3)))


# ---- star: a disc with two straight cuts in each of the five gaps between its points
BLUNT = 0.94       # the disc is this much smaller than the circle through the sharp points: each point ends 1 mm wide or more
INNER = 0.5        # the radius where two points meet, over the radius of the points (a sharp pentagram is 0.38)


def _star_span() -> float:
    """The star's width over its disc's radius: twice the x of the lower corner of the point that stands at 18°."""
    slope = INNER * math.sin(math.radians(36)) / (1 - INNER * math.cos(math.radians(36)))   # of a point's edge against its middle line
    tip, q = 1 / BLUNT, 1 + slope ** 2
    back = (tip - math.sqrt(tip ** 2 - q * (tip ** 2 - 1))) / q                             # from the sharp tip to where the disc cuts it
    return 2 * math.cos(math.radians(18) - math.atan2(slope * back, tip - back))


STAR_SPAN = _star_span()


def _star(p):
    big, t = p["width"] / STAR_SPAN, p["thickness"]
    small = INNER * big / BLUNT
    features = [_turn([(0, 0), (big, 0), (big, t), (0, t)])]
    big /= BLUNT                                              # the points themselves: the disc cuts them off at `width`
    reach, wide = big, 0.8 * big
    for k in range(5):
        gap = math.radians(90 + 36 + 72 * k)
        ix, iy = small * math.cos(gap), small * math.sin(gap)
        for side in (-1, 1):
            tip = gap + side * math.radians(36)
            dx, dy = big * math.cos(tip) - ix, big * math.sin(tip) - iy
            n = math.hypot(dx, dy)
            dx, dy = dx / n, dy / n
            nx, ny = -dy, dx                                  # square to the edge, turned into the gap
            if nx * math.cos(gap) + ny * math.sin(gap) < 0:
                nx, ny = -nx, -ny
            x0, y0 = ix + nx * wide / 2 - dx * 0.03, iy + ny * wide / 2 - dy * 0.03     # the two cuts of a gap cross by 0.03 mm: rounded, their edges would nearly meet
            features.append(_bar((x0, y0, t / 2), (x0 + dx * reach, y0 + dy * reach, t / 2), wide, t + 2, "cut"))
    return features


def _disc_read(f):
    return {"width": 2 * f[0]["profile"][1][0], "thickness": f[0]["profile"][2][1]}


STARS = _pair("star", "Star", "stars?", _star, lambda f: {**_disc_read(f), "width": STAR_SPAN * f[0]["profile"][1][0]}, lambda p: (0, 0.28 * p["width"]),
              (_flat_sizes(70, 30, 180, 5), _flat_sizes(50, 36, 120, 3)), "Five points.")


# ---- snowflake: three bars across a small disc, with a pair of branches on each arm
def _flake(p):
    r, t = p["width"] / 2, p["thickness"]
    w = max(3.0, 0.07 * p["width"])
    features = [_turn([(0, 0), (0.2 * r, 0), (0.2 * r, t), (0, t)])]
    for k in range(3):
        a = math.radians(90 + 60 * k)
        features.append(_bar((-r * math.cos(a), -r * math.sin(a), t / 2), (r * math.cos(a), r * math.sin(a), t / 2), w, t))
    for k in range(6):
        a = math.radians(90 + 60 * k)
        x, y = 0.55 * r * math.cos(a), 0.55 * r * math.sin(a)
        for b in (a - math.radians(60), a + math.radians(60)):
            features.append(_bar((x, y, t / 2), (x + 0.36 * r * math.cos(b), y + 0.36 * r * math.sin(b), t / 2), w, t))
    return features


def _flake_read(f):
    (x0, y0, _), (x1, y1, _) = f[1]["path"]
    return {"width": math.hypot(x1 - x0, y1 - y0), "thickness": f[0]["profile"][2][1]}


def _flake_charm(p):
    features = _flake(p)
    features[0] = _turn([(0, 0), (6, 0), (6, p["thickness"]), (0, p["thickness"])]) if 0.1 * p["width"] < 6 else features[0]
    return features


FLAKES = _pair("snowflake", "Snowflake", "snow ?flakes?", _flake_charm, _flake_read, lambda p: (0, 0),
               (_flat_sizes(80, 50, 180, 3), _flat_sizes(70, 50, 150, 3)), "Six arms.")


# ---- turned figures: one outline scaled to the height
TREE = _figure("christmas_tree", "Christmas tree", r"\b(?:christmas|xmas|holiday|pine|fir)[ -]trees?\b" + END,
               [(0, 0), (16, 0), (16, 4), (7, 4), (7, 16), (28, 20), (14, 42), (22, 44), (10, 64), (16, 66), (2, 92), (0, 92)], 90, 60, 180,
               own="holiday", note="A round tree with three tiers.", printing="Print upright. The undersides of the tiers may need supports.")

SNOWMAN = _figure("snowman", "Snowman", r"\bsnow ?m[ae]n\b" + END,
                  _flat_top([(0, 0), (11, 0), *_ball(20, 17, -50, 52, 9), *_ball(15, 44, -50, 46, 8), *_ball(11, 64.5, -44, 85, 9)]), 75, 40, 150,
                  note="Three balls on a flat base, without a face or arms.", printing="Print upright. The undersides of the balls may need supports.")


def _fins(p):
    s = p["height"] / 100
    return [ev._prism([ev._rect(0, -24 * s, 24 * s, -1.6 * s, 1.6 * s), ev._rect(30 * s, -11 * s, 11 * s, -1.6 * s, 1.6 * s)]),
            ev._prism([ev._rect(0, -1.6 * s, 1.6 * s, -24 * s, 24 * s), ev._rect(30 * s, -1.6 * s, 1.6 * s, -11 * s, 11 * s)])]


ROCKET = _figure("rocket", "Model rocket", r"\b(?:(?:(?:toy|model|space) ?)?rocket(?:[ -]?ships?)?|space ?ships?)\b" + END,
                 [(0, 0), (9, 0), (13, 25), (14, 45), (12, 68), (7, 86), (1, 100), (0, 100)], 100, 60, 180,
                 own="toy model space ship spaceship rocketship", note="A solid display model with four fins. It does not fly.", extra=_fins)

TROPHY = _figure("trophy", "Trophy", r"\b(?:trophy|trophies)\b" + END,
                 [(0, 0), (24, 0), (24, 12), (9, 18), (5, 30), (5, 42), (14, 50), (24, 68), (26, 92), (23.5, 92), (21.5, 69), (12.5, 53.5), (0, 53.5)],
                 110, 70, 200, own="award winner cup", note="A cup on a base, with no handles and no lettering.",
                 printing="Print upright. The underside of the cup may need supports.")
MUSHROOM = _figure("mushroom", "Mushroom", r"\b(?:mushrooms?|toadstools?)\b" + END,
                   [(0, 0), (12, 0), (9, 12), (8, 34), (27, 38), (28, 42), (24, 52), (15, 60), (6, 64), (0, 64)], 60, 35, 120,
                   own="toadstool", printing="Print upright. The underside of the cap may need supports.")


# ---- cup and mug
def _cup(p):
    r, w, h = p["diameter"] / 2, p["wall"], p["height"]
    return [_turn([(0, 0), (0.82 * r, 0), (r, h), (r - w, h), (0.82 * r - w, 3), (0, 3)])]


def _cup_read(f):
    q = f[0]["profile"]
    return {"diameter": 2 * q[2][0], "height": q[2][1], "wall": q[2][0] - q[3][0]}


def _cup_sizes(d, h):
    return (Size("diameter", "rim diameter", d, 35, 110, **DIAMETER), Size("height", "height", h, 40, 160, **HEIGHT),
            Size("wall", "wall", 2.4, 1.6, 5, **WALL))


def _holds(f, *_):
    q = _cup(f)[0]["profile"]
    a, b, h = q[4][0], q[3][0], q[3][1] - q[4][1]
    return f"To the rim it holds about {math.pi * h * (a * a + a * b + b * b) / 3000:.0f} ml. Watertightness has not been tested. " + NO_FOOD


CUP = Recipe("cup", "Cup", r"(?<!tea )(?<!egg )(?<!suction )(?<!measuring )(?<!world )(?<!sippy )(?<!solo )(?<!paper )\b(?:(?:(?:drinking|tooth ?brush|bathroom|coffee|tea|water) )?cups?|tumblers?|(?:drinking|water) glass|shot ?glass(?:es)?)\b" + END,
             _cup_sizes(80, 95), _cup, _cup_read, notes=lambda p, *_: [_holds(p)], own="drinking coffee tea water shot glass tumbler",
             variants=((r"\bshot ?glass", {"diameter": 46, "height": 58}, "Shot glass sizes: 46 mm across the rim and 58 mm tall."),),
             example="a cup", printing="Print upright with the opening up.")


def _mug(p):
    r, h = p["diameter"] / 2, p["height"]
    side = lambda z: r * (0.82 + 0.18 * z / h)  # noqa: E731
    z0, z1, out = 0.22 * h, 0.8 * h, r + 26
    body = [(0, 0), (0.82 * r, 0), (r, h)]
    return [_turn(body + [(0, h)]),
            {"op": "sweep", "path": [[_r(side(z0) - 4), 0.0, _r(z0)], [_r(out), 0.0, _r(z0)], [_r(out), 0.0, _r(z1)], [_r(side(z1) - 4), 0.0, _r(z1)]],
             "path_type": "polyline", "bend_radius": 11.0, "profile": "rect", "width": 14.0, "height": 6.0, "mode": "add"},
            _turn([(0, 3), (0.82 * r - p["wall"], 3), (r - p["wall"], h), (r - p["wall"], h + 1), (0, h + 1)], "cut")]


def _mug_read(f):
    q, cut = f[0]["profile"], f[2]["profile"]
    return {"diameter": 2 * q[2][0], "height": q[2][1], "wall": q[2][0] - cut[2][0]}


MUG = Recipe("mug", "Mug", r"\b(?:(?:coffee|tea|beer) )?mugs?\b" + END + r"|\bcups? with (?:a )?handle\b",
             (Size("diameter", "rim diameter", 84, 60, 110, **DIAMETER), Size("height", "height", 95, 65, 140, **HEIGHT), Size("wall", "wall", 3, 2, 5, **WALL)),
             _mug, _mug_read, notes=lambda p, *_: [_holds(p) + " PLA softens in hot drinks."], own="coffee tea beer handle cup with", example="a mug",
             printing="Print upright with the opening up. The handle may need supports.")


# ---- flat things for a desk or a hallway
def _tray(p):
    a, b, h, w = p["length"] / 2, p["width"] / 2, p["height"], 2.4
    return [_box(-a, a, -b, b, 0, h, 12), _box(-a + w, a - w, -b + w, b - w, 2.4, h + 1, 12 - w, "cut")]


TRAY = Recipe("tray", "Tray", r"\b(?:(?:key|catch[ -]?all|valet|desk|change|coin|jewell?ery|ring|entryway|serving) )?trays?\b" + END + r"|\b(?:ring|jewell?ery) dish\b",
              (Size("length", "length", 160, 60, 240, **LENGTH), Size("width", "width", 110, 50, 200, **WIDTH), Size("height", "height", 22, 10, 60, **HEIGHT)),
              _tray, lambda f: {"length": f[0]["sections"][0]["length"], "width": f[0]["sections"][0]["width"], "height": f[0]["sections"][1]["z"]},
              notes=lambda *_: ["An open tray with rounded corners and 2.4 mm walls. Measure what goes in it."],
              own="key keys catchall catch all valet desk change coins coin jewelry jewellery rings ring entryway wallet dish trinket", example="a tray for my keys", printing=FLAT)

BOOKMARK = Recipe("bookmark", "Bookmark", r"\bbook ?marks?\b" + END,
                  (Size("length", "length", 150, 80, 200, **LENGTH), Size("width", "width", 32, 18, 60, **WIDTH), Size("thickness", "thickness", 1.6, 1.2, 2.4, **THICK)),
                  lambda p: [_box(0, p["length"], -p["width"] / 2, p["width"] / 2, 0, p["thickness"], 5), _hole(p["length"] - 9, 0, 5)],
                  lambda f: {"length": f[0]["sections"][0]["length"], "width": f[0]["sections"][0]["width"], "thickness": f[0]["sections"][1]["z"]},
                  own="reading book tassel", notes=lambda *_: ["A thin strip with a 5 mm hole for a ribbon. No text or picture."], example="a bookmark", printing=FLAT)



# ---- plain solids
def _solid(id_, name, subject, profile, sizes, build=None, read=None, **more):
    return Recipe(id_, name, subject + END, sizes, build or (lambda p: [_turn(profile(p))]), read, example=f"a {name.lower()}", **more)


def _flats(points):
    return [(0, points[0][1]), *points, (0, points[-1][1])]


BALL = _solid("ball", "Ball", r"(?<!soccer )(?<!basket )(?<!golf )(?<!tennis )(?<!disco )\b(?:balls?|spheres?|marbles?)\b", None,
              (Size("diameter", "diameter", 50, 12, 180, **DIAMETER),),
              lambda p: [_turn(_flats(_ball(p["diameter"] / 2, p["diameter"] / 2 * math.sin(math.radians(72)), -72, 72, 18)))],
              lambda f: {"diameter": 2 * max(r for r, _ in f[0]["profile"])}, own="sphere marble round",
              notes=lambda *_: ["A solid ball made of flat bands, with a flat at the top and the bottom to stand on. " + SMALL], printing="Print with supports, or in two halves.")

CONE = _solid("cone", "Cone", r"(?<!ice cream )(?<!traffic )\bcones?\b", lambda p: [(0, 0), (p["diameter"] / 2, 0), (p["diameter"] / 2, 1.2), (1, p["height"]), (0, p["height"])],
              (Size("diameter", "diameter", 50, 20, 200, **DIAMETER), Size("height", "height", 70, 15, 200, **HEIGHT)), None,
              lambda f: {"diameter": 2 * f[0]["profile"][1][0], "height": max(z for _, z in f[0]["profile"])}, own="pointed round",
              notes=lambda *_: ["A solid cone with a 1.2 mm rim at the bottom and a 2 mm flat at the tip."], printing=UPRIGHT)


def _pyramid(p):
    a = p["width"] / 2
    return [ev._prism([ev._rect(0, -a, a, -a, a), ev._rect(1.6, -a, a, -a, a), ev._rect(p["height"], -0.5, 0.5, -0.5, 0.5)])]


PYRAMID = _solid("pyramid", "Pyramid", r"\bpyramids?\b", None, (Size("width", "base width", 70, 15, 200, **WIDTH), Size("height", "height", 50, 10, 200, **HEIGHT)),
                 _pyramid, lambda f: {"width": f[0]["sections"][0]["length"], "height": f[0]["sections"][-1]["z"]}, own="square base",
                 notes=lambda *_: ["A solid pyramid on a square base, with a 1 mm flat at the tip."], printing=UPRIGHT)

CUBE = _solid("cube", "Cube", r"\b(?:solid )?cubes?\b", None,
              (Size("edge", "edge", 40, 8, 180, words=("wide", "across", "long", "tall", "high", "thick", "side", "edge"), more=("bigger", "larger", "wider", "taller"), less=("smaller", "narrower", "shorter")),),
              lambda p: [_box(-p["edge"] / 2, p["edge"] / 2, -p["edge"] / 2, p["edge"] / 2, 0, p["edge"])],
              lambda f: {"edge": f[0]["sections"][0]["length"]}, own="solid plain", notes=lambda *_: ["A solid cube."], printing=FLAT)


def _hexagon(p):
    w, t = p["width"], p["thickness"]                          # `width` is across the flats: a long plate with its four corners cut off
    side = w / math.sqrt(3)
    out = [_box(-1.2 * side, 1.2 * side, -w / 2, w / 2, 0, t)]
    for a in (30, 150, 210, 330):
        c, n = math.cos(math.radians(a)), math.sin(math.radians(a))
        x, y = c * w, n * w                                    # the cutter's middle: its near side is w / 2 from the centre
        out.append(_bar((x + n * w, y - c * w, t / 2), (x - n * w, y + c * w, t / 2), w, t + 2, "cut"))
    return out


HEXAGON = _solid("hexagon", "Hexagon", r"\bhexagons?(?: (?:tile|plate|coaster))?\b", None, _flat_sizes(60, 25, 200, 5), _hexagon,
                 lambda f: {"width": f[0]["sections"][0]["width"], "thickness": f[0]["sections"][1]["z"]}, own="tile plate six sided",
                 notes=lambda *_: ["The width is measured across the flat sides."], printing=FLAT)

EGG = _figure("egg", "Egg", r"\b(?:easter )?eggs?\b" + END,
              _flat_top([(0, 0), (9.5, 0), *[(21.5 * math.cos(math.radians(a)), 20 + 21.5 * math.sin(math.radians(a))) for a in range(-52, 1, 13)],
               *[(21.5 * math.cos(math.radians(a)), 20 + 36 * math.sin(math.radians(a))) for a in range(12, 85, 12)]]), 60, 30, 150,
              own="easter", note="A solid egg with a flat at the bottom to stand on.", printing="Print upright. The underside may need supports.")


def _bauble(p):
    r = p["diameter"] / 2
    low, top = r * math.sin(math.radians(72)), r * (math.sin(math.radians(72)) + math.sin(math.radians(80)))
    return [_turn([(0, 0), *_ball(r, low, -72, 80, 19), (5, top), (5, top + 9), (0, top + 9)]), ev._drill((-8, 0, top + 5), (8, 0, top + 5), 4)]


BAUBLE = Recipe("bauble", "Ball ornament", r"\b(?:baubles?|(?:christmas|xmas|holiday) (?:ball|bulb)s?(?: ornament)?|(?:(?:christmas|xmas|holiday)(?: tree)?|tree|hanging|ball|round) (?:ornament|decoration)s?)\b" + END,
                (Size("diameter", "diameter", 50, 30, 100, **DIAMETER),), _bauble, lambda f: {"diameter": 2 * max(r for r, _ in f[0]["profile"])},
                own="christmas xmas holiday tree hanging ball bulb ornament decoration round", notes=lambda *_: ["A solid ball with a loop on top: the 4 mm hole takes a string. " + SMALL],
                example="a christmas ornament", printing="Print upright with supports under the ball.")


# ---- small models
def _house(p):
    s = p["height"] / 60
    q = lambda *v: [a * s for a in v]  # noqa: E731
    return [_box(*q(-32, 32, -24, 24, 0, 34)),
            ev._prism([ev._rect(32 * s, *q(-36, 36, -28, 28)), ev._rect(34 * s, *q(-36, 36, -28, 28)), ev._rect(60 * s, *q(-36, 36, -1.5, 1.5))]),
            _box(*q(14, 23, 5, 14, 34, 60)),
            _box(*q(-6, 6, -25, -21, -1, 20), mode="cut"),
            *[_box(*q(x - 5, x + 5, -25, -21, 12, 23), mode="cut") for x in (-20, 20)]]


HOUSE = Recipe("house", "Model house", r"\b(?:(?:model|toy|little|small|tiny|mini) )?house\b" + END,
               (Size("height", "height", 60, 45, 150, **HEIGHT),), _house, lambda f: {"height": f[1]["sections"][-1]["z"]}, own="model toy little tiny mini home",
               notes=lambda *_: ["A solid display model: a door and two windows are recessed in the front. " + SMALL], example="a model house", printing="Print upright. The edges of the roof may need supports.")


def _castle(p):
    s = p["height"] / 70
    tower = [(0, 0), (9, 0), (9, 48), (11, 50), (0.8, 70), (0, 70)]
    out = [_box(-29 * s, 29 * s, -29 * s, 29 * s, 0, 34 * s), _box(-24.5 * s, 24.5 * s, -24.5 * s, 24.5 * s, 4 * s, 35 * s, mode="cut")]      # 1 inside the towers' middles: a wall in line with a tower's seam leaves a gap in the mesh
    for x in (-30, 30):
        for y in (-30, 30):
            t = _turn([(r * s, z * s) for r, z in tower], cx=x * s)
            t["cy"] = _r(y * s)
            out.append(t)
    out.append(_box(-7 * s, 7 * s, -31 * s, -23 * s, 4 * s, 22 * s, mode="cut"))
    out += [_box(x * s - 3 * s, x * s + 3 * s, -31 * s, 31 * s, 29 * s, 35 * s, mode="cut") for x in (-12, 0, 12)]
    return out


CASTLE = Recipe("castle", "Model castle", r"\b(?:(?:model|toy|little|small|tiny|mini|sand) ?)?castle\b" + END,
                (Size("height", "height", 70, 50, 160, **HEIGHT),), _castle, lambda f: {"height": f[2]["profile"][-1][1]}, own="model toy little tiny mini sand",
                notes=lambda *_: ["Four towers, an open yard and a gate. " + SMALL], example="a castle", printing=UPRIGHT)


def _crown(p):
    r, h = p["inside"] / 2, p["height"]
    out = [_turn([(r, 0), (r + 3, 0), (r + 3, h), (r, h)])]
    for k in range(4):
        a = math.radians(22.5 + 45 * k)
        x, y, w = (r + 6) * math.cos(a), (r + 6) * math.sin(a), 0.42 * (r + 3)
        out.append(_bar((-x, -y, 0.45 * h + h / 2), (x, y, 0.45 * h + h / 2), w, h, "cut"))
    return out


CROWN = Recipe("crown", "Crown", r"\b(?:(?:king|queen|paper|birthday|party)(?:'?s)? )?crown\b" + END,
               (Size("inside", "inside diameter", 80, 60, 200, words=("inner diameter", "inside", "diameter", "wide", "across"), more=("wider", "larger"), less=("narrower", "smaller")),
                Size("height", "height", 40, 20, 90, **HEIGHT)), _crown, lambda f: {"inside": 2 * f[0]["profile"][0][0], "height": f[0]["profile"][2][1]},
               own="king queen kings queens birthday party", notes=lambda *_: ["A plain band with eight points. Measure the head before you print one to wear: 80 mm is a small model."],
               example="a crown", printing="Print upright with the points up.")


def _eyes(p):
    s = p["height"] / 60
    return [dict(ev._drill((x * s, -18 * s, 41 * s), (x * s, -11 * s, 41 * s), 5 * s), mode="add") for x in (-5, 5)]


GHOST = _figure("ghost", "Ghost", r"\b(?:halloween )?ghosts?\b" + END,
                _flat_top([(0, 0), (20, 0), (20, 3), (18, 9), (16.5, 24), (16.5, 43), *_ball(16.5, 43.5, 10, 85, 8)]), 60, 35, 150, own="halloween spooky",
                note="A round ghost with two eyes.", extra=_eyes)


# ---- chess: the pawn is in everyday_fun; the knight is not a turned shape
_STEM = [(0, 0), (15, 0), (15, 5), (12, 8), (7, 22)]
_CHESS = {
    "rook": ([*_STEM, (7, 34), (11, 38), (11, 45), (0, 45)], 50,
             lambda p: [_box(*[v * p["height"] / 50 for v in (x-2.5, x+2.5, y-2.5, y+2.5, 43, 50)])
                        for x in (-5, 5) for y in (-5, 5)]),
    "bishop": ([*_STEM, (5, 39), (9, 42.5), (9, 44.5), (6, 46.5), (9, 53), (7.5, 59), (3, 65), (3, 67), (2, 69), (0, 69)], 69, None),
    "queen": ([*_STEM, (5.5, 46), (10, 50), (10, 51.5), (7, 53.5), (11.5, 67), (11.5, 69), (6, 69), (4, 73), (1.5, 75), (0, 75)], 75, None),
    "king": ([*_STEM, (6, 48), (10.5, 52), (10.5, 53.5), (7, 55.5), (11, 67), (11, 69), (8, 71), (0, 72)], 84,
             lambda p: [_box(*[v * p["height"] / 84 for v in (-1.6, 1.6, -1.6, 1.6, 70, 84)]), _box(*[v * p["height"] / 84 for v in (-5, 5, -1.6, 1.6, 76, 79.2)])]),
}
CHESS = tuple(_figure("chess_" + n, "Chess " + n, (r"\bchess (?:%s)\b|\b%s chess piece\b" % (n if n != "rook" else "rook|castle", n)) + (r"|\brooks?\b" + END if n == "rook" else ""),
                      outline, h, 36 if n == "king" else 30, 120, top={"king": 84, "rook": 50}.get(n, 0), own="chess piece castle", extra=extra, printing="Print upright on the base. The collar and the head may need supports.")
              for n, (outline, h, extra) in _CHESS.items())

CHECKER = Recipe("checker", "Checkers piece", r"\b(?:checkers?|draughts?) (?:piece|disc|disk|man)s?\b|\bpoker chips?\b", (Size("diameter", "diameter", 32, 18, 60, **DIAMETER),),
                 lambda p: [_turn([(0, 0), (p["diameter"] / 2, 0), (p["diameter"] / 2, 6), (0.75 * p["diameter"] / 2, 6), (0.75 * p["diameter"] / 2, 4.8), (0, 4.8)])],
                 lambda f: {"diameter": 2 * f[0]["profile"][1][0]}, own="checker draughts poker chip disc piece", notes=lambda *_: ["6 mm thick, with a raised rim so that they stack. " + SMALL],
                 example="a checkers piece", printing=FLAT)


# ---- a frame for a photo
def _frame(p):
    a, b = p["length"] / 2, p["width"] / 2
    return [_box(-a - 12, a + 12, -b - 12, b + 12, 0, 8, 3), _box(-a + 4, a - 4, -b + 4, b - 4, -1, 9, mode="cut"),
            _box(-a - 0.5, a + 0.5, -b - 0.5, b + 0.5, 3, 9, mode="cut")]


FRAME = Recipe("photo_frame", "Photo frame", r"\b(?:(?:picture|photo|polaroid)(?:graph)? frame)s?\b|\bframe for (?:a |my )?(?:\S+ ){0,3}(?:picture|photo)\b",
               (Size("length", "photo length", 152.4, 50, 250, **LENGTH), Size("width", "photo width", 101.6, 40, 200, **WIDTH)), _frame,
               lambda f: {"length": f[2]["sections"][0]["length"] - 1, "width": f[2]["sections"][0]["width"] - 1},
               variants=((r"\b5\s*(?:x|by|×)\s*7\b", {"length": 177.8, "width": 127}, "Made for a 5 × 7 inch photo."),
                         (r"\b4\s*(?:x|by|×)\s*6\b", {}, "Made for a 4 × 6 inch photo.")),
               own="picture photo photograph x by inch inches 4 5 6 7", notes=lambda *_: ["The photo lies in a 5 mm deep recess at the back, held by a 4 mm lip. There is no glass, stand or back plate."],
               example="a picture frame", printing="Print with the front face down.")

SHAPES = {r.id: r for r in (*HEARTS, *STARS, *FLAKES, TREE, SNOWMAN, ROCKET, TROPHY, MUSHROOM, MUG, CUP, TRAY, BOOKMARK, BAUBLE, BALL, CONE, PYRAMID, CUBE, HEXAGON, EGG, HOUSE, CASTLE, CROWN, GHOST, *CHESS, CHECKER, FRAME)}


def _register():
    for r in SHAPES.values():
        ev.RECIPES[r.id] = r
        ev.PRIMARY[r.id] = r.sizes[0].name


_register()
