"""More things people ask for by name: a spoon, a comb, a small shelf, a ruler, a yo-yo.
Every size is FORGE's choice unless a note says otherwise. They are made from Custom Part features, so each one stays editable."""
from __future__ import annotations

from . import everyday as ev
from .everyday import DIAMETER, FLAT, HEIGHT, LENGTH, NO_FOOD, SMALL, THICK, WALL, WIDTH, Recipe, Size, _box, _hole, _turn
from .everyday_parts import END, UPRIGHT, _figure


# ---- kitchen
def _spoon(p):
    n = p["length"]
    cup = _turn([(0, 0), (7, 0), (14, 3), (19, 7.5), (19, 9.5), (16.6, 9.5), (12.6, 5), (6.4, 2.4), (0, 2.4)], cx=n - 19)
    return [cup, _box(0, n - 36.3, -6, 6, 5.5, 9, 4)]


SPOON = Recipe("spoon", "Spoon", r"\b(?:(?:table|tea|soup|plastic|dessert)\s?)?spoons?\b" + END, (Size("length", "length", 150, 100, 220, **LENGTH),), _spoon,
               lambda f: {"length": f[0]["cx"] + 19}, own="table tea soup plastic dessert", notes=lambda *_: ["A round bowl 38 mm across on a flat handle. " + NO_FOOD],
               example="a spoon", printing="Print turned over, with the open side of the bowl down, with supports.")

EGG_CUP = _figure("egg_cup", "Egg cup", r"\begg (?:cup|holder|stand)s?\b" + END,
                  [(0, 0), (22, 0), (22, 4), (9, 9), (7, 18), (12, 24), (24, 34), (26, 48), (23.5, 48), (21.6, 35), (11, 26.5), (0, 26.5)], 48, 40, 70, own="boiled breakfast",
                  note="A cup on a foot. At 48 mm tall it is 47 mm wide inside at the top, and it grows with the height. " + NO_FOOD, printing="Print upright. The underside of the cup may need supports.")

PLATE = Recipe("dinner_plate", "Plate", r"\b(?:dinner|dessert|serving|food|salad|paper|kitchen) plates?\b|\bplates? (?:for food|to eat (?:off|from|on))\b" + END,
               (Size("diameter", "diameter", 180, 90, 240, **DIAMETER),),
               lambda p: [_turn([(0, 0), (0.62 * p["diameter"] / 2, 0), (p["diameter"] / 2, 14.5), (p["diameter"] / 2, 16.5), (p["diameter"] / 2 - 4, 16.5), (0.62 * p["diameter"] / 2 - 2, 3), (0, 3)])],
               lambda f: {"diameter": 2 * f[0]["profile"][2][0]}, own="dinner dessert serving food salad kitchen",
               notes=lambda *_: ["16.5 mm high with a sloping rim. " + NO_FOOD], example="a dinner plate", printing="Print upright. The sloping rim may need supports.")


def _open_cup(id_, name, subject, d, h, own, note, example):
    """A round cup of constant wall: a toothpick holder."""
    return Recipe(id_, name, subject, (Size("diameter", "diameter", d, 20, 120, **DIAMETER), Size("height", "height", h, 20, 160, **HEIGHT), Size("wall", "wall", 2, 1.6, 5, **WALL)),
                  lambda p: [_turn([(0, 0), (p["diameter"] / 2, 0), (p["diameter"] / 2, p["height"]), (p["diameter"] / 2 - p["wall"], p["height"]),
                                    (p["diameter"] / 2 - p["wall"], 3), (0, 3)])],
                  lambda f: {"diameter": 2 * f[0]["profile"][1][0], "height": f[0]["profile"][2][1], "wall": f[0]["profile"][2][0] - f[0]["profile"][3][0]},
                  own=own, notes=lambda *_: [note], example=example, printing=UPRIGHT)


TOOTHPICKS = _open_cup("toothpick_holder", "Toothpick holder", r"\btooth ?picks? (?:holder|cup|stand|box)s?\b|\b(?:holder|cup) for (?:my |the )?tooth ?picks\b", 38, 45, "toothpicks tooth picks table",
                       "An open cup. " + NO_FOOD, "a toothpick holder")


# ---- desk and home
def _comb(p):
    n, t = p["length"], p["thickness"]
    gaps = [(-n / 2 + 10 + (n - 20) * i / 20) for i in range(21)]
    return [_box(-n / 2, n / 2, -20, 20, 0, t, 4), *[_box(x - 1.1, x + 1.1, -21, 6, -1, t + 1, mode="cut") for x in gaps]]


COMB = Recipe("comb", "Comb", r"\b(?:(?:hair|beard|pocket|moustache|mustache) )?combs?\b" + END, (Size("length", "length", 130, 100, 200, **LENGTH), Size("thickness", "thickness", 3, 2, 5, **THICK)), _comb,
              lambda f: {"length": f[0]["sections"][0]["length"], "thickness": f[0]["sections"][1]["z"]}, own="hair beard pocket moustache mustache",
              notes=lambda *_: ["A wide-toothed comb: 22 teeth, 26 mm long, with gaps of 2.2 mm. Sand the tips before use."], example="a comb", printing=FLAT)


def _shelf(p):
    n, d, t = p["length"], p["depth"], p["thickness"]
    out = [_box(-n / 2, n / 2, 0, d, 0, t), _box(-n / 2, n / 2, 0, t, 0, 60)]
    for x in (-n / 2 + t / 2, n / 2 - t / 2):
        out.append(ev._prism([ev._rect(t - 0.2, x - t / 2, x + t / 2, 0, d), ev._rect(60, x - t / 2, x + t / 2, 0, t)]))
    x = n / 2 - 22
    return out + [ev._drill((a, -1, 42), (a, t + 1, 42), 4.5) for a in (-x, x)]


SHELF = Recipe("wall_shelf", "Small wall shelf", r"\b(?:(?:wall|floating|mini|small|little|tiny|book|display) ?)*shel(?:f|ves)\b" + END,
               (Size("length", "length", 180, 90, 250, **LENGTH), Size("depth", "depth", 90, 50, 160, ("deep", "depth"), ("deeper",), ("shallower",)), Size("thickness", "thickness", 4, 3, 8, **THICK)), _shelf,
               lambda f: {"length": f[0]["sections"][0]["length"], "depth": f[0]["sections"][0]["width"], "thickness": f[0]["sections"][1]["z"]},
               own="wall floating mini small little tiny book display", notes=lambda *_: ["A shelf with a 60 mm back, a rib at each end and two 4.5 mm screw holes. This reply doesn't work out the load it holds: ask “will it hold 1 kg” next."],
               example="a wall shelf", printing="Print on its side, standing on its back, so that the layers run along the ribs.")

CARD = Recipe("card_holder", "Card holder", r"\b(?:(?:business|visiting|name|credit|playing|index)[ -])cards? (?:holder|stand|tray|box|display)s?\b|\bcard holder\b",
              (Size("width", "inside width", 94, 50, 160, ("wide", "width", "inside width"), ("wider",), ("narrower",)), Size("depth", "inside depth", 30, 12, 100, ("deep", "depth", "inside depth"), ("deeper",), ("shallower",)),
               Size("height", "height", 40, 20, 90, **HEIGHT)),
              lambda p: [_box(-p["width"] / 2 - 2.4, p["width"] / 2 + 2.4, -p["depth"] / 2 - 2.4, p["depth"] / 2 + 2.4, 0, p["height"], 4),
                         _box(-p["width"] / 2, p["width"] / 2, -p["depth"] / 2, p["depth"] / 2, 2.4, p["height"] + 1, mode="cut"),
                         _box(-0.28 * p["width"], 0.28 * p["width"], -p["depth"] / 2 - 4, 0, 0.45 * p["height"], p["height"] + 1, mode="cut")],
              lambda f: {"width": f[1]["sections"][0]["length"], "depth": f[1]["sections"][0]["width"], "height": f[0]["sections"][1]["z"]},
              own="business visiting name credit playing index cards card", notes=lambda *_: ["Open at the top with a gap in the front to take a card. Measure your cards and set the inside width to fit them."],
              example="a business card holder", printing=UPRIGHT)

REMOTE = Recipe("remote_holder", "Remote holder", r"\b(?:(?:tv|apple tv|roku) )?remote(?: controls?)?s? (?:holder|stand|caddy|box)s?\b|\bholder for (?:my |the |a )?(?:tv )?remote(?: control)?s?\b",
                (Size("width", "inside width", 60, 30, 160, ("wide", "width", "inside width"), ("wider",), ("narrower",)), Size("depth", "inside depth", 35, 20, 100, ("deep", "depth", "inside depth"), ("deeper",), ("shallower",)),
                 Size("height", "height", 90, 40, 160, **HEIGHT)),
                lambda p: [_box(-p["width"] / 2 - 2.4, p["width"] / 2 + 2.4, -p["depth"] / 2 - 2.4, p["depth"] / 2 + 2.4, 0, p["height"], 4),
                           _box(-p["width"] / 2, p["width"] / 2, -p["depth"] / 2, p["depth"] / 2, 3, p["height"] + 1, mode="cut")],
                lambda f: {"width": f[1]["sections"][0]["length"], "depth": f[1]["sections"][0]["width"], "height": f[0]["sections"][1]["z"]},
                own="tv remote remotes control controls apple roku caddy sofa couch", notes=lambda *_: ["An open box that stands on a table. Measure your remote and say its width."],
                example="a remote holder", printing=UPRIGHT)

RING = Recipe("ring_holder", "Ring holder", r"\b(?:ring|jewel(?:lery|ry)) (?:holder|stand|cone|tree|display)s?\b|\b(?:holder|stand) for (?:my |a )?(?:rings?|jewel(?:lery|ry))\b", (Size("height", "height", 70, 45, 120, **HEIGHT),),
              lambda p: [_turn([(0, 0), (42, 0), (45, 7), (45, 10), (42.6, 10), (40, 3), (12, 3), (3.5, p["height"] - 3), (3.5, p["height"]), (0, p["height"])])], lambda f: {"height": f[0]["profile"][-1][1]},
              own="rings ring jewelry jewellery wedding finger", notes=lambda *_: ["A cone in a dish 90 mm across: rings drop over the cone."], example="a ring holder", printing=UPRIGHT)


def _ruler(p):
    n = p["length"]
    out = [_box(0, n, -14, 14, 0, 2.4)]
    return out + [_box(10 * k - 0.4, 10 * k + 0.4, 4 if k % 5 else -2, 15, 1.8, 3, mode="cut") for k in range(1, 20) if 10 * k + 0.4 <= n - 0.4]


RULER = Recipe("ruler", "Ruler", r"\brulers?\b" + END, (Size("length", "length", 150, 50, 200, **LENGTH),), _ruler, lambda f: {"length": f[0]["sections"][0]["length"]},
               own="straight edge straightedge", notes=lambda *_: ["A groove at every centimetre and a longer one at every 5 cm, with no numbers. Printing can shrink it slightly: check it against a real ruler."], example="a ruler", printing=FLAT)


# ---- fun
YOYO = Recipe("yoyo", "Yo-yo", r"\byo[ -]?yos?\b" + END, (Size("diameter", "diameter", 56, 40, 80, **DIAMETER),),
              lambda p: [_turn([(0, 0), (0.6 * p["diameter"] / 2, 0), (p["diameter"] / 2, 6), (p["diameter"] / 2, 14), (6, 15.5), (6, 18.5), (p["diameter"] / 2, 20), (p["diameter"] / 2, 28), (0.6 * p["diameter"] / 2, 34), (0, 34)])],
              lambda f: {"diameter": 2 * f[0]["profile"][3][0]}, own="string toy", notes=lambda *_: ["One solid piece: tie the string to the 12 mm axle. The string is not included. " + SMALL], example="a yo-yo",
              printing="Print upright with supports in the gap.")

DISC = Recipe("flying_disc", "Flying disc", r"\b(?:frisbees?|fris?bees?|flying dis[ck]s?)\b" + END, (Size("diameter", "diameter", 180, 90, 240, **DIAMETER),),
              lambda p: [_turn([(0, 18), (0, 20), (p["diameter"] / 2 - 14, 20), (p["diameter"] / 2, 8), (p["diameter"] / 2, 0), (p["diameter"] / 2 - 2.8, 0), (p["diameter"] / 2 - 2.8, 7), (p["diameter"] / 2 - 15, 18)])],
              lambda f: {"diameter": 2 * f[0]["profile"][3][0]}, own="frisbee disc disk flying throw dog park", notes=lambda *_: ["A disc with a turned-down rim. FORGE does not check how it flies. It is hard plastic: throw it with care."], example="a frisbee",
              printing="Print turned over, with the rim up and supports under the sloping edge.")

COIN = Recipe("coin", "Coin", r"\b(?:(?:challenge|toy|game|play|fake|custom|arcade) )?(?:coins?|tokens?)\b" + END + r"|\bgolf ball markers?\b", (Size("diameter", "diameter", 30, 15, 80, **DIAMETER), Size("thickness", "thickness", 3, 2, 8, **THICK)),
              lambda p: [_turn([(0, 0), (p["diameter"] / 2, 0), (p["diameter"] / 2, p["thickness"]), (p["diameter"] / 2 - 1.6, p["thickness"]), (p["diameter"] / 2 - 1.6, p["thickness"] - 0.6), (0, p["thickness"] - 0.6)])],
              lambda f: {"diameter": 2 * f[0]["profile"][1][0], "thickness": f[0]["profile"][2][1]}, own="golf ball marker coin token challenge toy game play fake custom arcade", notes=lambda *_: ["A blank with a raised rim. It is not the size of any real coin. " + SMALL], example="a coin", printing=FLAT)

MEDAL = Recipe("medal", "Medal", r"\b(?:(?:gold|silver|bronze|winner'?s?|award|participation) )?(?:medals?|medallions?)\b" + END, (Size("diameter", "diameter", 50, 30, 90, **DIAMETER), Size("thickness", "thickness", 4, 3, 8, **THICK)),
               lambda p: [_turn([(0, 0), (p["diameter"] / 2, 0), (p["diameter"] / 2, p["thickness"]), (p["diameter"] / 2 - 2, p["thickness"]), (p["diameter"] / 2 - 2, p["thickness"] - 1), (0, p["thickness"] - 1)]),
                          _box(-9, 9, p["diameter"] / 2 - 2, p["diameter"] / 2 + 9, 0, p["thickness"], 2), _box(-6, 6, p["diameter"] / 2 + 2.6, p["diameter"] / 2 + 6, -1, p["thickness"] + 1, mode="cut")],
               lambda f: {"diameter": 2 * f[0]["profile"][1][0], "thickness": f[0]["profile"][2][1]}, own="gold silver bronze winner winners award participation ribbon", notes=lambda *_: ["A blank face with a raised rim and a slot for a ribbon up to 12 mm wide. No text or picture."],
               example="a medal", printing=FLAT)

BUTTON = Recipe("button", "Button", r"\b(?:(?:shirt|coat|jacket|sewing|clothes|clothing|pants|jeans) )?buttons?\b" + END, (Size("diameter", "diameter", 20, 12, 45, **DIAMETER),),
                lambda p: [_turn([(0, 0), (p["diameter"] / 2, 0), (p["diameter"] / 2, 3.2), (p["diameter"] / 2 - 1.6, 3.2), (p["diameter"] / 2 - 1.6, 2.2), (0, 2.2)]), *[_hole(x, y, 2) for x in (-2, 2) for y in (-2, 2)]],
                lambda f: {"diameter": 2 * f[0]["profile"][1][0]}, own="shirt coat jacket sewing clothes clothing pants jeans sew", notes=lambda *_: ["A sewing button with four 2 mm holes and a raised rim. " + SMALL], example="a shirt button", printing=FLAT)

BOARD = Recipe("game_board", "Tic-tac-toe board", r"\b(?:tic[ -]?tac[ -]?toe|noughts and crosses)(?: (?:board|game|set))?\b" + END, (Size("width", "width", 100, 60, 220, **WIDTH),),
               lambda p: [_box(-p["width"] / 2, p["width"] / 2, -p["width"] / 2, p["width"] / 2, 0, 5, 5),
                          *[_box(s * p["width"] / 6 - 1.2, s * p["width"] / 6 + 1.2, -0.44 * p["width"], 0.44 * p["width"], 3.5, 6, mode="cut") for s in (-1, 1)],
                          *[_box(-0.44 * p["width"], 0.44 * p["width"], s * p["width"] / 6 - 1.2, s * p["width"] / 6 + 1.2, 3.5, 6, mode="cut") for s in (-1, 1)]],
               lambda f: {"width": f[0]["sections"][0]["length"]}, own="tic tac toe noughts crosses board game set", notes=lambda *_: ["The board alone, with grooves 1.5 mm deep. The pieces are not made: ask for a checkers piece."], example="a tic tac toe board", printing=FLAT)

BAT = _figure("toy_bat", "Mini baseball bat", r"\b(?:(?:mini|toy|small) )?baseball bats?\b" + END, [(0, 0), (10, 0), (10, 5), (6, 9), (6, 60), (9, 100), (14, 140), (14.5, 172), (10, 179), (3, 180), (0, 180)], 180, 120, 240,
              own="mini toy small", note="A model to look at, not for hitting a ball.", printing="Print upright.")
WAND = _figure("wand", "Magic wand", r"\b(?:(?:magic|wizard|fairy)(?:'?s)? )?wands?\b" + END, [(0, 0), (8, 0), (9, 6), (6.5, 12), (8, 40), (9, 60), (6, 66), (5, 70), (2.5, 220), (0, 220)], 220, 150, 250,
               own="magic wizard wizards fairy fairys harry potter", note="A plain tapered wand.", printing="It prints upright without supports, but snaps easily across its layers; lying down with supports it is stronger.")

# ---- asked for in the second hundred random requests
GOBLET = _figure("goblet", "Goblet", r"\b(?:wine ?glass(?:es)?|goblets?|chalices?|champagne (?:glass|flute)(?:es|s)?)\b" + END,
                 [(0, 0), (32, 0), (32, 2.5), (10, 8), (5, 14), (5, 62), (12, 72), (30, 92), (34, 115), (31, 140), (28.6, 140), (31.5, 115), (27.8, 93.5), (10.5, 75), (0, 75)], 140, 100, 180,
                 own="wine champagne glass glasses flute", note=NO_FOOD, printing="Print upright. The underside of the cup needs supports.")

TEE = Recipe("golf_tee", "Golf tee", r"\bgolf tees?\b" + END, (Size("length", "length", 70, 50, 90, **LENGTH),),
             lambda p: [_turn([(0, 0), (1, 0), (2.6, 8), (2.6, p["length"] - 12), (6, p["length"] - 2), (6, p["length"]), (4.6, p["length"]), (1, p["length"] - 1.6), (0, p["length"] - 1.6)])],
             lambda f: {"length": f[0]["profile"][5][1]}, own="golf", notes=lambda *_: ["A cupped top 12 mm across on a 5.2 mm stem. " + SMALL], example="a golf tee",
             printing="Print turned over, with the cup down. Its shallow hollow needs no supports. The layers run across the stem, so it can snap.")

WINDER = Recipe("cord_winder", "Cord winder", r"\b(?:(?:cable|cord|earbuds?|headphones?|charger|string|yarn|thread) (?:winder|wrap(?:per)?)|(?:yarn|thread|kite) bobbin)s?\b" + END,
                (Size("length", "length", 80, 50, 140, **LENGTH), Size("width", "width", 40, 28, 80, **WIDTH), Size("thickness", "thickness", 4, 2.4, 8, **THICK)),
                lambda p: [_box(-p["length"] / 2, p["length"] / 2, -p["width"] / 2, p["width"] / 2, 0, p["thickness"], 5),
                           *[_box(-0.28 * p["length"], 0.28 * p["length"], *sorted((s * 0.25 * p["width"], s * (p["width"] / 2 + 5))), -1, p["thickness"] + 1, 3, "cut") for s in (-1, 1)]],
                lambda f: {"length": f[0]["sections"][0]["length"], "width": f[0]["sections"][0]["width"], "thickness": f[0]["sections"][1]["z"]},
                own="cable cord earbud earbuds headphone headphones charger string yarn thread wrap wrapper winder bobbin kite",
                notes=lambda *_: ["A flat H: wind the cord around its narrow middle."], example="a cord winder", printing=FLAT)

CHOPSTICK = Recipe("chopstick", "Chopstick", r"\bchop ?sticks?\b" + END, (Size("length", "length", 200, 140, 250, **LENGTH),),
                   lambda p: [_turn([(0, 0), (2, 0), (2.2, 20), (3.8, p["length"] - 1), (3, p["length"]), (0, p["length"])])], lambda f: {"length": f[0]["profile"][-1][1]},
                   own="chop stick sticks pair", notes=lambda *_: ["One chopstick: print it twice. " + NO_FOOD], example="a chopstick",
                   printing="Print upright with a brim. Lying down with supports it is stronger.")

THINGS = {r.id: r for r in (GOBLET, TEE, WINDER, CHOPSTICK, SPOON, EGG_CUP, PLATE, TOOTHPICKS, COMB, SHELF, CARD, REMOTE, RING, RULER, YOYO, DISC, COIN, MEDAL, BUTTON, BOARD, BAT, WAND)}

for _recipe in THINGS.values():
    ev.RECIPES[_recipe.id] = _recipe
    ev.PRIMARY[_recipe.id] = _recipe.sizes[0].name
