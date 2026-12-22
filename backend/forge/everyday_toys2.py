"""More silhouettes, small one-piece models and useful household shapes."""
from __future__ import annotations

from dataclasses import replace

from . import everyday as ev
from .everyday import DIAMETER, FLAT, HEIGHT, SMALL, THICK, WIDTH, Recipe, Size, _box, _turn
from .everyday_figures import FIGURES, Drawing, _flat, _model, _turned
from .everyday_parts import END, UPRIGHT
from .everyday_toys import _animal, _blob, _ear


def _paw(d):
    return [d.slab(-26, 26, -32, 17, 23), *[d.circle(x, -22, 18) for x in (-16, 16)],
            *[d.slab(x-12, x+12, 11, 44, 11) for x in (-14, 14)],
            *[d.slab(x-12, x+12, -12, 16, 11) for x in (-38, 38)],
            d.slab(-34, 34, -9, 4, 6)]


def _clover(d):
    return [d.circle(x, y, 22) for x, y in ((0, 38), (-28, 10), (28, 10), (0, -18))] + [
        d.circle(0, 10, 16), d.strip(-3, -23, 17, -61, 9)]


def _anchor(d):
    return [d.circle(0, 5, 50), d.bore(0, 5, 76), d.slab(-56, 56, -8, 60, cut=True),
            d.slab(-6, 6, -41, 48), d.slab(-32, 32, 19, 29, 4), d.circle(0, 53, 14),
            d.bore(0, 53, 14), *[d.slab(s*40-10, s*40+10, -15, -4, 3) for s in (-1, 1)]]


def _note(d):
    return [d.circle(-34, -31, 16), d.circle(34, -16, 16),
            d.slab(-28, -18, -30, 46), d.slab(40, 50, -15, 60),
            d.strip(-26, 39, 47, 54, 15)]


def _pumpkin(d):
    return [d.slab(-50, 50, -34, 34, 32), d.slab(-22, 22, -39, 38, 21),
            d.strip(0, 29, 7, 52, 12), *[d.bore(x, 9, 14) for x in (-19, 19)],
            d.slab(-27, 27, -23, -10, 6, cut=True), d.slab(-8, 1, -16, -6)]


def _gingerbread(d):
    return [d.circle(0, 49, 22), d.slab(-21, 21, -25, 34, 15), d.slab(-50, 50, 4, 26, 10),
            *[a for s in (-1, 1) for a in (d.strip(s*8, -14, s*25, -48, 24), d.circle(s*25, -48, 12.5))],
            *[d.bore(0, y, 7) for y in (-10, 6, 22)], *[d.bore(x, 52, 6) for x in (-8, 8)]]


def _cane(d):
    return [d.circle(0, 0, 50), d.bore(0, 0, 48), d.slab(-55, 55, -55, 0, cut=True),
            d.slab(-49, -25, -148, 8, 12)]


def _tooth(d):
    return [d.slab(-50, 50, -28, 41, 32), d.bore(0, 78, 86),
            *[d.slab(x-15, x+15, -73, 1, 14) for x in (-24, 24)], d.circle(0, -11, 23)]


def _mustache(d):
    return [d.slab(-50, 50, -15, 9, 8), *[d.bore(x, 31, 52) for x in (-38, 38)],
            *[d.circle(x, 0, 18) for x in (-13, 13)], d.bore(0, -27, 33)]


def _guitar(d):
    return [d.circle(-31, 0, 19), d.circle(-10, 0, 14), d.slab(-6, 44, -4, 4),
            d.slab(35, 50, -7, 7, 3), d.bore(-18, 0, 12)]


def _mask(d):
    return [d.slab(-50, 50, -18, 18, 17), d.bore(0, -23, 31),
            *[d.slab(x-12, x+12, -7, 7, 6, cut=True) for x in (-22, 22)],
            *[d.bore(x, 0, 5) for x in (-43, 43)]]


def _silhouette(key, label, word, draw, hole, span=100, own=""):
    pair = _flat(key, label, f"(?:flat )?(?:{word})", draw, hole, span)
    return tuple(replace(r, own=r.own + " flat " + own,
                         example=r.example.replace("a anchor", "an anchor").replace("a eye", "an eye"))
                 for r in pair)


FLATS = (
    *_silhouette("paw_print", "Paw print", "(?:(?:dog|cat) )?paw(?:[ -]?print)?", _paw, (14, 28), 52, "dog cat pawprint"),
    *_silhouette("clover", "Clover", "(?:(?:four|4)[ -]leaf )?clover", _clover, (0, 48), 44, "four leaf"),
    *_silhouette("anchor", "Anchor", "(?:ship |boat )?anchor", _anchor, (0, 25), own="ship boat"),
    *_silhouette("music_note", "Music note", "music(?:al)? notes?", _note, (-33, -28), 32, "musical"),
    *_silhouette("pumpkin", "Pumpkin", "pumpkin|jack[ -]?o[' -]*lantern", _pumpkin, (0, 28), own="jack o lantern"),
    *_silhouette("gingerbread_man", "Gingerbread man", "ginger ?bread (?:man|person)", _gingerbread, (0, 62), 44),
    *_silhouette("candy_cane", "Candy cane", "candy ?cane", _cane, (0, 37)),
    *_silhouette("tooth", "Tooth", "tooth", _tooth, (23, 29)),
    *_silhouette("mustache", "Mustache", "mo?ustache", _mustache, (-13, 6), own="moustache"),
    *_silhouette("guitar", "Guitar", "(?:acoustic )?guitar", _guitar, (-38, 0), 38, "acoustic"),
    *_silhouette("mask", "Eye mask", "(?:eye |masquerade )?mask", _mask, (0, 10), own="masquerade string holes"),
)


def _horse(d, horn=False):
    parts = [d.box(-37, 28, -16, 16, 32, 64, 13),
             d.taper((48, 3, 25, -11, 11), (87, 22, 38, -8, 8)),
             d.box(18, 48, -12, 12, 72, 93, 8), d.box(36, 58, -9, 9, 66, 81, 6),
             _ear(d, 25, -6, 88, 100, 5, 1.5), _ear(d, 25, 6, 88, 100, 5, 1.5),
             d.taper((16, -53, -45, -4, 4), (57, -36, -27, -6, 6)),
             d.taper((57, 1, 14, -5, 5), (89, 15, 26, -4, 4)),
             *[d.box(x-6, x+6, y-5, y+5, 0, 42, 3) for x in (-25, 17) for y in (-9, 9)]]
    if horn:
        parts.append(d.taper((88, 34, 44, -5, 5), (118, 44, 50, -3, 3)))
    return parts


def _frog(d):
    return [_blob(d, -5, 0, 24, 32, -48.59038, 61, 8), _blob(d, 12, 0, 44, 34, -60, 62, 10),
            *[_blob(d, 20, y, 69, 14, -58, 71, 7) for y in (-21, 21)],
            *[_blob(d, -15, y, 19, 21, -61, 65, 8) for y in (-30, 30)],
            *[d.box(-13, 42, y-9, y+9, 0, 9, 8) for y in (-27, 27)],
            *[d.box(14, 27, y-6, y+6, 6, 39, 5) for y in (-23, 23)]]


def _monkey(d):
    return [_blob(d, 0, 0, 25, 27, -67.80839, 64), _blob(d, 5, 0, 68, 29),
            *[d.axle(0, y-7, y+7, 68, 25) for y in (-29, 29)],
            _blob(d, 27, 0, 61, 14, -62, 65, 6),
            *[d.box(-8, 27, y-7, y+7, 0, 13, 6) for y in (-15, 15)],
            *[d.box(-4, 10, y-6, y+6, 9, 40, 5) for y in (-24, 24)]]


def _chicken(d):
    return [_blob(d, -4, 0, 35, 32, -67, 68, 10), _blob(d, 17, 0, 73, 19),
            d.taper((66, 28, 43, -5, 5), (76, 26, 41, -5, 5)),
            *[d.box(x-4, x+4, -3, 3, 84, z, 2) for x, z in ((8, 97), (17, 102), (26, 96))],
            d.taper((26, -31, -17, -7, 7), (66, -49, -35, -12, 12)),
            *[d.box(-11, 21, y-6, y+6, 0, 12, 5) for y in (-10, 10)]]


def _lion(d):
    return [d.box(-46, 13, -20, 20, 23, 59, 16),
            dict(ev._drill(d.scale(-2, 0, 62), d.scale(20, 0, 62), 76*d.s), mode="add"),
            _blob(d, 23, 0, 64, 26), d.box(39, 54, -13, 13, 48, 63, 7),
            *[_ear(d, 25, y, 77, 103, 6, 3) for y in (-16, 16)],
            *[d.box(x-7, x+7, y-6, y+6, 0, 34, 4) for x in (-33, 7) for y in (-12, 12)],
            d.taper((32, -46, -37, -3, 3), (71, -59, -54, -2, 2)),
            _blob(d, -56, 0, 72, 7, -60, 68, 6)]


def _skull(d):
    return [_blob(d, 0, 0, 58, 44, -62, 72, 12), d.box(-27, 27, -31, 9, 0, 38, 7),
            *[ev._drill(d.scale(x, -50, 57), d.scale(x, -15, 57), 20*d.s) for x in (-15, 15)],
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
    return body + [d.taper((56, -84, -68, -8, 8), (84, -99, -75, *sorted((s*10, s*34)))) for s in (-1, 1)]


def _bee(d):
    return [dict(ev._drill(d.scale(-40, 0, 25), d.scale(23, 0, 25), 48*d.s), mode="add"),
            _blob(d, 31, 0, 28, 23, -67, 72, 9),
            *[dict(ev._drill(d.scale(x, 0, 25), d.scale(x+9, 0, 25), 50*d.s), mode="add")
              for x in (-35, -15, 5)],
            *[d.taper((39, -19, 9, *sorted((s*4, s*16))), (72, -23, 5, *sorted((s*10, s*22)))) for s in (-1, 1)],
            *[d.taper((42, 32, 36, y-2, y+2), (61, 39, 44, y-2.5, y+2.5)) for y in (-8, 8)]]


def _hook(d):
    return [d.circle(0, 45, 50), d.bore(0, 45, 76), d.slab(3, 56, -9, 45, cut=True),
            d.circle(0, -45, 50), d.bore(0, -45, 76), d.slab(-56, -3, -45, 9, cut=True),
            d.strip(-34, 14, 34, -14, 13)]


def _snake(d):
    coil = _hook(Drawing(100*d.s, 14*d.s))
    return coil + [_blob(d, 44, 37, 18, 17, -60, 70, 8)]


ANIMALS = (
    _animal("whale", "Whale", "whale", _swimmer, 5, printing="Print turned over with supports."),
    _animal("shark", "Shark", "shark", lambda d: _swimmer(d, True), 6, printing="Print on its side with supports and a brim."),
    _animal("bee", "Bee", "bee|bumble ?bee|honey ?bee", _bee, 5, printing="Print on its side with supports."),
    replace(_animal("snake", "Snake", "snake|serpent", _snake, -1, printing=FLAT),
            sizes=(Size("height", "height", 27, 20, 40, **HEIGHT),)),
    _animal("lion", "Lion", "lion", _lion, 5),
    _animal("frog", "Frog", "frog|froggy", _frog, 2),
    _animal("horse", "Horse", "horse|pony", _horse, 4),
    _animal("unicorn", "Unicorn", "unicorn", lambda d: _horse(d, True), -1),
    _animal("monkey", "Monkey", "monkey", _monkey, 1),
    _animal("chicken", "Chicken", "chicken|hen|rooster", _chicken, 4),
)


def _bus(d):
    return [d.box(-50, 50, -18, 18, 8, 23, 3), d.box(-49, 35, -17, 17, 18, 46, 2),
            d.box(-50, 36, -19, 19, 44, 48, 2),
            *[d.box(x, x+9, -20, 20, 29, 41, cut=True) for x in range(-45, 28, 12)],
            *[d.axle(x, -y, y, 10, diameter) for x in (-32, 32) for y, diameter in ((21, 20), (23, 10))]]


def _present(d):
    return [d.box(-47, 47, -47, 47, 0, 74, 4), d.box(-50, 50, -50, 50, 69, 83, 3),
            d.box(-8, 8, -52, 52, 72, 86), d.box(-52, 52, -8, 8, 73, 87),
            d.box(-7, 7, -49, 49, 1, 76), d.box(-49, 49, -7, 7, 1, 77),
            *[d.axle(x, -y, y, 90, 19) for x, y in ((-9, 6), (9, 7))],
            *[ev._drill(d.scale(x, -10, 92), d.scale(x, 10, 92), 9*d.s) for x in (-10, 10)], d.box(-5, 5, -8, 8, 84, 100, 3)]


def _flag(d):
    return [_turn([d.scale(r, z) for r, z in ((0, 0), (27, 0), (27, 5), (15, 8), (0, 8))]),
            d.box(-3, 3, -3, 3, 4, 100, 2), d.box(1, 67, -1.6, 1.6, 54, 96)]


def _pizza(d):
    base = Drawing(100*d.s, 7*d.s)
    return [base.slab(-50, 50, -48, 48), base.trim(-51, 45, 51, 4), base.trim(51, -4, -51, -45),
            d.box(-49, -38, -38, 38, 4, 14, 5),
            *[_turn([d.scale(r, z) for r, z in ((0, 5), (8, 5), (8, 9), (0, 9))], cx=x*d.s)
              | {"cy": ev._r(y*d.s)} for x, y in ((-24, -17), (-24, 17), (-6, 0), (15, 0))]]


def _banana(d):
    base = Drawing(100*d.s, 16*d.s)
    return [base.circle(0, 20, 50), base.bore(0, 80, 142), base.slab(-54, 54, 22, 75, cut=True),
            base.strip(45, 13, 42, 34, 7)]


def _hot_dog(d):
    return [d.box(-50, 50, -17, 17, 0, 12, 16),
            *[d.box(-41, 41, y-8, y+8, 6, 23, 7) for y in (-14, 14)],
            dict(ev._drill(d.scale(-49, 0, 20), d.scale(49, 0, 20), 22*d.s), mode="add")]


def _food(recipe):
    return replace(recipe, notes=lambda *_: ["One solid model. Nothing moves. " + ev.NO_FOOD + " " + SMALL])


def _ornament(key, label, word, profile, note):
    return _turned(key, label, word, Size("height", "height", 70, 40, 140, **HEIGHT),
                   lambda h: [(r*h/100, z*h/100) for r, z in profile], lambda q: q[-1][1],
                   note + " Nothing moves. " + SMALL, printing=UPRIGHT)


MODELS = (
    replace(_animal("skull", "Skull", "skull", _skull, 0), notes=lambda *_: ["A solid model with empty eye sockets and a fixed jaw. " + SMALL]),
    _model("school_bus", "School bus", "(?:school )?bus", _bus, printing="Print turned over on the roof with supports."),
    replace(_model("gift_box", "Gift box", "(?:wrapped )?(?:present(?: box)?|gift box)(?: model)?(?: (?:that|which) (?:opens?|can open|you can open))?", _present, 10),
            own="toy model present wrapped bow ribbon",
            notes=lambda *_: ["A solid model with a raised ribbon and bow. The lid does not open. " + SMALL]),
    _ornament("bell", "Bell", "(?:(?:tiny |little |small )?christmas |hand )?bell",
              [(0, 0), (52, 0), (52, 6), (44, 11), (37, 23), (32, 44), (30, 62), (25, 73),
               (17, 80), (8, 82), (7, 87), (11, 92), (9, 98), (5, 100), (0, 100)], "Solid bell without a clapper."),
    _ornament("witch_hat", "Witch hat", "witch(?:'s|es)? hat",
              [(0, 0), (84, 0), (84, 5), (46, 7), (46, 11), (46, 23), (39, 23),
               (23, 52), (11, 79), (2, 100), (0, 100)], "A solid hat model."),
    _food(_model("pizza_slice", "Pizza slice", "pizza(?: slice)?|slice of pizza", _pizza, printing=FLAT)),
    # The banana starts with a round blank. Its diameter is the full length.
    replace(_food(_model("banana", "Banana", "banana", _banana, printing=FLAT)),
            read=lambda f: {"length": 2*f[0]["profile"][1][0]}),
    _food(_model("hot_dog", "Hot dog", "hot ?dog", _hot_dog)),
    _model("flag", "Flag on a stand", "flag(?: on (?:a )?stand)?", _flag, 1),
)


def _glasses(p):
    w, h, gap, t = (p[k] for k in ("lens_width", "lens_height", "bridge", "thickness"))
    x = (gap+w)/2
    r = min(w, h)*.36
    return [_box(-gap/2-2, gap/2+2, 2, 8, 0, t),
            *[_box(c-w/2-4, c+w/2+4, -h/2-4, h/2+4, 0, t, r+4) for c in (-x, x)],
            *[_box(c-w/2, c+w/2, -h/2, h/2, -1, t+1, r, "cut") for c in (-x, x)]]


def _read_glasses(f):
    lens = f[4]["sections"][0]
    return dict(lens_width=lens["length"], lens_height=lens["width"],
                bridge=2*lens["x"]-lens["length"], thickness=f[0]["sections"][1]["z"])


GLASSES = Recipe("glasses_frame", "Glasses frame", r"\b(?:pair of )?(?:(?:sun ?|eye ?)?glass(?:es)? frames?|sunglasses|glasses|spectacle frames?)(?: front)?\b(?= (?:lens|bridge|thickness)\b|" + END + ")",
                 (Size("lens_width", "lens width", 50, 36, 68, words=("lens width", "wide")),
                  Size("lens_height", "lens height", 36, 24, 52, words=("lens height", "high")),
                  Size("bridge", "bridge", 18, 12, 30, words=("bridge", "bridge width")),
                  Size("thickness", "thickness", 4, 2, 8, **THICK)),
                 _glasses, _read_glasses, own="sun sunglasses sunglass eyeglass spectacle front frames",
                 notes=lambda *_: ["The front of a frame, no arms, hinges or lenses. Bridge measures the gap between openings. Fit is unknown."],
                 example="a glasses frame", printing=FLAT)


def _post(p):
    r, z = p["post_diameter"]/2, p["post_height"]+10
    return [_turn([(0, 0), (79, 0), (79, 7), (76, 10), (r, 10), (r, z-2), (r-2, z), (0, z)])]


TOWEL = Recipe("paper_towel_holder", "Paper towel holder", r"\b(?:paper[ -]?towel|kitchen roll)(?: roll)? (?:stand|holder)\b(?= post\b|" + END + ")",
               (Size("post_height", "post height", 220, 140, 300, **HEIGHT),
                Size("post_diameter", "post diameter", 28, 16, 40, **DIAMETER)),
               _post, lambda f: dict(post_height=f[0]["profile"][-1][1]-10, post_diameter=2*f[0]["profile"][4][0]),
               own="stand kitchen roll", notes=lambda *_: ["Check your roll against the post. It may tip when you pull a sheet: the base is 158 mm wide and can be weighted."],
               example="a paper towel holder", printing=UPRIGHT)


SHADE = _turned("lampshade", "Lampshade", "(?:led )?lamp ?shade", Size("diameter", "bottom diameter", 160, 90, 230, **DIAMETER),
                lambda d: [(d/2-2, 0), (d/2, 0), (.26*d, .7*d), (.26*d-2, .7*d)], lambda q: q[1][0]*2,
                "Open at both ends. LED bulbs only. Printed plastic softens near heat. Fitting to the lamp not included.",
                own="led lamp shade", printing="Print upright with a brim.")


def _trinket(p):
    x, y, h = p["width"]/2, p["width"]*.34, p["height"]
    return [_box(-x, x, -y, y, 0, h, 9), _box(3-x, x-3, 3-y, y-3, 3, h+1, 6, "cut")]


TRINKET = Recipe("jewelry_box", "Jewelry box", r"\b(?:jewel(?:le)?ry|trinket|jewel) box\b" + END,
                 (Size("width", "width", 100, 50, 180, **WIDTH), Size("height", "height", 38, 18, 90, **HEIGHT)),
                 _trinket, lambda f: dict(width=f[0]["sections"][0]["length"], height=f[0]["sections"][1]["z"]),
                 own="jewellery trinket jewel", notes=lambda *_: ["An open box without a lid. Walls and floor are 3 mm thick."],
                 example="a jewelry box", printing=UPRIGHT)


HOOK = Recipe("curtain_hook", "Curtain hook", r"\b(?:shower )?curtain hooks?\b" + END,
              (Size("width", "width", 38, 24, 70, **WIDTH),),
              lambda p: _hook(Drawing(p["width"], 5)), lambda f: dict(width=f[0]["profile"][1][0]*2),
              own="shower", notes=lambda *_: ["An S-shaped hook. Strength is unknown. " + SMALL], example="a curtain hook", printing=FLAT)


TOYS2 = {r.id: r for r in (*FLATS, *ANIMALS, *MODELS, GLASSES, TOWEL, SHADE, TRINKET, HOOK)}
FIGURES.update(TOYS2)
for _recipe in TOYS2.values():
    ev.RECIPES[_recipe.id] = _recipe
    ev.PRIMARY[_recipe.id] = _recipe.sizes[0].name

ev.HAS["school_bus"] = ((r"\bwheels?\b", ""),)
ev.HAS["gift_box"] = ((r"\b(?:bow|ribbon)\b", ""),)
for _key in ("mask", "mask_charm"):
    ev.HAS[_key] = ((r"\bholes?\b", "two holes take a string"),)
