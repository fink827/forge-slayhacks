"""Games, accessories and kitchen shapes made from Custom Part features.
Sizes are FORGE's choices except for the bearing dimensions."""
from __future__ import annotations

import math
import re

from . import everyday as ev
from .everyday import FLAT, HEIGHT, LENGTH, NO_FOOD, SMALL, THICK, WIDTH, Recipe, Size, _box, _drill, _groove, _hole, _turn
from .templates.bearing_housing import BEARINGS



def _die(p):
    a = p["edge"] / 2
    features = [_box(-a, a, -a, a, 0, 2*a)]
    centre = [(0, 0)]
    two = [(-1, -1), (1, 1)]
    four = two + [(-1, 1), (1, -1)]
    six = four + [(-1, 0), (1, 0)]
    for axis, faces in enumerate(((two, four + centre), (two + centre, four), (centre, six))):
        for sign, dots in zip((1, -1), faces):
            for u, v in dots:
                def point(radius):
                    xyz = [u*a/2, v*a/2]
                    xyz.insert(axis, sign*radius)
                    xyz[2] += a
                    return tuple(xyz)

                features.append(_drill(point(a+1), point(a-1), a/3))
    return features


DIE = Recipe("die", "Six-sided die", r"\b(?:(?:six|6)[ -]sided\s+(?:die|dice)|(?<!sided )(?:die|dice)|d6)\b",
             (Size("edge", "edge", 18, 14, 36, words=("side", "across", "wide"), more=("larger",), less=("smaller",)),),
             _die, lambda f: {"edge": f[0]["sections"][0]["length"]},
             notes=lambda *_: ["Opposite faces add to seven. Balance has not been checked. This is not a certified die. " + SMALL],
             own="six-sided dice pips", example="a six-sided die", printing="Print turned over, with the one down. Its pip needs a short bridge.")


BORE, OD, DEPTH = BEARINGS["608"]


def _spinner(p):
    a = p["length"] / 2
    return [_box(-a, a, -15, 15, 0, DEPTH, 14)] + [_hole(x, 0, OD + ev.SNUG) for x in (0, 15-a, a-15)]


SPINNER = Recipe("fidget_spinner", "Fidget spinner body", r"\b(?:608\s+)?fidget[ -](?:spinner|toy)\b",
                 (Size("length", "length", 90, 84, 110, **LENGTH),), _spinner,
                 lambda f: {"length": f[0]["sections"][0]["length"]},
                 notes=lambda *_: [f"Three through holes for 608 bearings ({BORE} × {OD} × {DEPTH} mm). "
                                   f"Snug fit allowance of {ev.SNUG:g} mm on the diameter gives {OD + ev.SNUG:g} mm holes. "
                                   "Check the fit and secure the bearings before use. " + SMALL],
                 own="bearing bearings", example="a fidget spinner", printing=FLAT)


TAG = Recipe("key_tag", "Key ring tag", r"\b(?:key[ -]?(?:chain|ring)(?:\s+tag)?|key\s+tag)\b",
             (Size("length", "length", 60, 35, 100, **LENGTH), Size("width", "width", 24, 16, 35, **WIDTH)),
             lambda p: [_box(0, p["length"], -p["width"]/2, p["width"]/2, 0, 3, 6), _hole(8, 0, 6)],
             lambda f: {k: f[0]["sections"][0][k] for k in ("length", "width")},
             notes=lambda *_: ["Blank tag with a 6 mm hole. No name or text is engraved. " + SMALL],
             own="keychain keyring", example="a key ring tag", printing=FLAT)


def _inside(default, lo, hi):
    return Size("inside", "inside diameter", default, lo, hi, words=("inner diameter", "diameter", "id", "inside"),
                more=("larger",), less=("smaller",))


def _band(p):
    r, w = p["inside"]/2, p["width"]
    return [_turn([(r, 0), (r+2, 0), (r+2, w), (r, w)])]


def _band_read(f):
    return {"inside": 2*f[0]["profile"][0][0], "width": f[0]["profile"][2][1]}


def _ring_fit(p, stated, hints):
    """US sizes: inner circumference in mm = 2.55 × size + 36.5 (en.wikipedia.org/wiki/Ring_size, against ISO 8653:2016; read 17 December 2026)."""
    size = hints.get("us")
    if not size or "inside" in stated:
        return []
    p["inside"] = round((2.55 * size + 36.5) / math.pi, 1)
    return [f"US ring size {size:g} is {p['inside']:g} mm across the inside. Ring sizes differ between countries."]


RING = Recipe("ring", "Finger ring", r"\b(?:wedding|finger)\s+(?:band|ring)\b|\b(?:us )?(?:ring size|size \d+(?:\.\d+)? (?:finger |wedding )?ring)\b|\bring(?= for (?:my |a |the )?(?:girlfriend|boyfriend|wife|husband|fianc[eé]e?|partner|finger|mom|mother|sister|daughter)\b)",
              (_inside(19, 12, 28), Size("width", "width", 8, 4, 12, **WIDTH)), _band, _band_read,
              notes=lambda *_: ["Measure the inside of a ring that fits. " + SMALL],
              own="wedding band us size", fit=_ring_fit, example="a wedding band", printing="Print on a circular edge with the hole upright.")

BRACELET = Recipe("bracelet", "Bracelet", r"\b(?:bracelet|bangle)\b",
                  (_inside(65, 45, 90), Size("width", "width", 12, 5, 30, **WIDTH)), _band, _band_read,
                  notes=lambda *_: ["Closed band with no clasp. Check that it can pass over your hand."],
                  own="bangle", example="a bracelet", printing=RING.printing)


def _pick(p):
    # Two sloping cuts from the shoulder to a 4 mm tip.
    t = p["thickness"]
    features = [_box(-14, 14, 0, 34, 0, t, 10)]
    for s in (-1, 1):
        features.append(_groove((6*s, -3, t/2), (30*s, 29, t/2), 10, t+2))
    return features


PICK = Recipe("guitar_pick", "Guitar pick", r"\b(?:guitar\s+pick|plectrum)\b",
              (Size("thickness", "thickness", 2, 1.2, 4, words=THICK["words"]),), _pick,
              lambda f: {"thickness": f[0]["sections"][1]["z"]},
              notes=lambda *_: ["Smooth the edges before playing. " + SMALL], own="plectrum", example="a guitar pick", printing=FLAT)


def _height(f):
    return {"height": max(z for r, z in f[0]["profile"])}


def _top(p):
    h = p["height"]
    return [_turn([(0, 0), (1, 0), (20, 13), (20, 17), (7, 31), (7, h), (0, h)])]


TOP = Recipe("spinning_top", "Spinning top", r"\b(?:spinning|spin)\s+top\b",
             (Size("height", "height", 45, 40, 65, **HEIGHT),), _top, _height,
             notes=lambda *_: ["The tip has a 2 mm flat. Spin time has not been tested. " + SMALL],
             example="a spinning top", printing="Print turned over, on the flat end of the handle with the tip up.")


def _pawn(p):
    h = p["height"]
    return [_turn([(r*h, z*h) for r, z in [(0, 0), (.32, 0), (.32, .1), (.25, .18), (.14, .5),
                                            (.21, .57), (.21, .61), (.12, .65), (.18, .72), (.2, .8),
                                            (.18, .89), (.11, .97), (.04, 1), (0, 1)]])]


PAWN = Recipe("chess_pawn", "Chess pawn", r"\b(?:chess\s+)?pawn\b",
              (Size("height", "height", 40, 25, 80, **HEIGHT),), _pawn, _height,
              notes=lambda *_: [SMALL], example="a chess pawn", printing="Print upright on the base.")


def _vase(p):
    h = p["height"]
    return [_turn([(0, 0), (26, 0), (35, .35*h), (16, .85*h), (19, h),
                   (16, h), (13, .85*h), (32, .35*h), (23, 3), (0, 3)])]


VASE = Recipe("flower_vase", "Flower vase", r"\b(?:(?:flower|bud)\s+)?vases?\b",
              (Size("height", "height", 130, 80, 200, **HEIGHT),), _vase, _height,
              notes=lambda *_: ["The bottom is closed. Watertightness has not been tested."],
              own="bud flowers", example="a flower vase", printing="Print upright with the opening up.")


def _cutter(p):
    r = p["inside"]/2
    return [_turn([(r, 0), (r+6, 0), (r+6, 3), (r+2, 3), (r+2, 16), (r+1.2, 20), (r, 20)])]


CUTTER = Recipe("cookie_cutter", "Round cookie cutter", r"\b(?:(?:round|circular)\s+)?(?:cookie|biscuit)\s+cutter\b",
                (_inside(65, 30, 120),), _cutter, lambda f: {"inside": 2*f[0]["profile"][0][0]},
                notes=lambda *_: ["Round is the only cutter shape FORGE makes. " + NO_FOOD], own="biscuit circular", example="a round cookie cutter", printing="Print on the wide rim with the cutting edge up.")


def _scoop(p):
    h = 3 + 1000*p["volume"]/(math.pi*15**2)
    return [_turn([(0, 0), (18, 0), (18, h), (15, h), (15, 3), (0, 3)]),
            _box(16, 18+p["handle"], -7, 7, 0, 3, 5)]


def _scoop_read(f):
    r, top = f[0]["profile"][3]
    depth = top - f[0]["profile"][4][1]
    return {"volume": math.pi*r*r*depth/1000, "handle": f[1]["sections"][0]["length"]-2}


SCOOP = Recipe("measuring_scoop", "Measuring scoop", r"\b(?:\d+(?:\.\d+)?\s*(?:ml|milliliters?|millilitres?)\s+)?(?:measuring\s+)?scoop\b",
               (Size("handle", "handle length", 60, 35, 100, **LENGTH),
                Size("volume", "volume", 15, 5, 50, patterns=(ev._NUM + r"\s*(?:ml|millilit(?:er|re)s?)\b",), unit="ml")),
               _scoop, _scoop_read, own="ml milliliters millilitres",
               notes=lambda p, *_: [f"To the rim, the cylindrical cavity holds about {_scoop_read(_scoop(p))['volume']:.3f} ml. "
                                     "The print is not calibrated. " + NO_FOOD],
               example="a measuring scoop", printing="Print with the opening up and the handle on the bed.")


def _dreidel(p):
    h = p["height"]
    a = h / 4
    # A small flat at the point keeps the loft printable.
    return [ev._prism([ev._rect(0, -.6, .6, -.6, .6),
                       ev._rect(h/5, -a, a, -a, a), ev._rect(3*a, -a, a, -a, a)]),
            _turn([(0, 3*a), (a/3, 3*a), (a/3, h), (0, h)])]


DREIDEL = Recipe("dreidel", "Dreidel", r"\bdreidels?\b",
                 (Size("height", "height", 40, 20, 80, **HEIGHT),), _dreidel,
                 lambda f: {"height": f[1]["profile"][2][1]},
                 notes=lambda *_: ["The sides are blank. No letters are made. The tip has a 1.2 mm flat. " + SMALL],
                 example="a dreidel", printing="Print on its side, on a square face, with support under the handle.")


def _fork(p):
    length = p["length"]
    shoulder = length - 40
    return [_box(0, shoulder, -7, 7, 0, 3, 5),
            _box(shoulder-6, shoulder+10, -13, 13, 0, 3, 3),
            *[_box(shoulder+6, length, y-2, y+2, 0, 3, 1.8) for y in (-10.5, -3.5, 3.5, 10.5)]]


FORK = Recipe("table_fork", "Table fork", r"\b(?:(?:table|dinner|plastic|chipotle)\s+)?forks?\b",
              (Size("length", "length", 160, 100, 220, **LENGTH),), _fork,
              lambda f: {"length": f[2]["sections"][0]["x"] + f[2]["sections"][0]["length"]/2},
              notes=lambda *_: ["A generic model with four blunt tines. " + NO_FOOD],
              variants=((r"\bchipotle\b", {}, "The shape and size of the restaurant's fork haven't been matched."),),
              own="dinner plastic chipotle tines", example="a table fork", printing=FLAT)


def _adhesive(p):
    path = [(0, 0, p["height"]), (0, 0, 0), (p["reach"], 0, 0), (p["reach"], 0, p["tip"])]
    return [ev._strap(path, p["width"], p["thickness"], ev._bend(p["width"], p["thickness"]))]


def _adhesive_read(f):
    strap = f[0]
    path = strap["path"]
    return dict(height=path[0][2], width=strap["width"], thickness=strap["height"], reach=path[2][0], tip=path[3][2])


def _adhesive_notes(p, material, hints=None):
    estimate = ev._hook_bending(p, ev.wall_section(p, hints), material, hints, adhesive=True)
    return ["Flat back with no screw holes. FORGE doesn't know how much the adhesive strip will hold. "
            "Check the strip's instructions for your surface.",
            "Strap only. " + estimate]


ADHESIVE = Recipe("adhesive_hook", "Adhesive hook",
                  r"\b(?:(?:command|adhesive|stick[ -]on|self[ -]adhesive)(?:[ -]strip)?(?: wall)?[ -]hooks?|"
                  r"(?:wall )?hooks? (?:for|with|using) (?:an? )?(?:adhesive|command) strips?|(?:wall )?hooks? (?:(?:that|which) )?sticks? (?:to|on)\b|sticky (?:wall )?hooks?|"
                  r"(?:wall )?hooks? with (?:double[ -]sided )?(?:tape|adhesive|glue))\b",
                  (Size("height", "back height", 70, 45, 150, **HEIGHT),
                   Size("width", "width", 20, 14, 26, **WIDTH),
                   Size("thickness", "thickness", 5, 3, 8, **THICK),
                   Size("reach", "reach", 38, 34, 80, ("depth", "deep")),
                   Size("tip", "tip", 23, 19, 35, ("tip height",))),
                  _adhesive, _adhesive_read, loads=True, notes=_adhesive_notes,
                  fit=lambda p, stated, hints: ev._strap_for_load("adhesive_hook", p, stated, hints, ev.wall_section, lambda: None),
                  own="command self stick on strips strip wall coat load weight hang back", example="an adhesive hook",
                  printing="Print on its side so the layers follow the hook.")


FUN = {r.id: r for r in (DIE, SPINNER, TAG, RING, BRACELET, PICK, TOP, PAWN, VASE, CUTTER, SCOOP, DREIDEL, FORK, ADHESIVE)}


def _register():
    ev.RECIPES.update(FUN)
    ev.instead_of = _instead_of
    ev.PRIMARY.update({r.id: r.sizes[0].name for r in FUN.values() if r != SCOOP})
    ev.HINTS += (("die", "sides", r"\b(6) sided\b"), ("ring", "us", r"\bsize\s*{N}\b"), ("fidget_spinner", "bearing", r"\b(608)\b"))


def _instead_of(message, current, refused, _plain=ev.instead_of):
    # The machine reader declines a whole spinner. Only offer its one-piece body.
    if refused.spec is None and refused.help and "spinner" in message.lower() and re.fullmatch(
            r"\s*(?:(?:make|build|design|create|print)(?: me)? |i want |i need )?(?:a )?(?:new )?(?:608 )?fidget[ -]spinner"
            r"(?: body)?(?: for (?:a )?608(?: bearings?)?)?(?: \d+(?:\.\d+)? mm(?: long)?)?[.!]?\s*", ev._norm(message)):
        return ev.make(message, current)
    return _plain(message, current, refused)



_register()
ev.run_late()
