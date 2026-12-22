"""One-piece everyday clips, mounts and accessories made from Custom Part features."""
from __future__ import annotations

import math

from . import everyday as ev
from .everyday import DIAMETER, FLAT, HEIGHT, LENGTH, WIDTH, Size, _box, _drill, _turn
from .everyday_parts import END
from .everyday_toys3 import _part, _s


def _chip(p):
    L = p["length"]
    return [_box(0, L, .5, 5.5, 0, 12, 2),
            _box(0, 8, -5.5, 5.5, 0, 12, 2),
            _box(0, L, -5.5, -.5, 0, 12, 2)]


CHIP_CLIP = _part(
    "chip_clip", "Chip clip", r"\b(?:(?:chip|bag) clips?|clip to keep a bag of chips closed)\b" + END,
    (Size("length", "length", 100, 65, 160, **LENGTH),),
    _chip, lambda f: dict(length=_s(f)["length"]),
    "Push the folded bag into the flared end of the 1 mm slot. The two legs flex slightly. PLA can crack or relax if forced open. "
    "Adjust the fold for grip. No airtight seal.", printing=FLAT, own="bag keep chips closed fold slot")


def _tube(p):
    w = p["width"]
    return [_box(-w/2-8, w/2+8, -12, 12, 0, 5, 6),
            _box(-w/2, w/2, -1, 1, -1, 6, 0, "cut")]


TUBE_SQUEEZER = _part(
    "tube_squeezer", "Tube squeezer", r"\b(?:toothpaste(?: tube)?|tube) squeezers?\b" + END,
    (Size("width", "slot width", 65, 35, 100, **WIDTH),),
    _tube, lambda f: dict(width=_s(f, 1)["length"]),
    "Thread the flat tail through the 2 mm gap and slide the key toward the nozzle. Allow extra width for the seam. "
    "A thick crimp may not pass. Smooth the edges before use to avoid tearing the tube.", printing=FLAT, own="toothpaste slot key")


def _guitar(p):
    a = p["gap"]/2
    # The wall plate lies on the bed. Positive y points up the wall.
    parts = [_box(-a-26, a+26, -30, 50, 0, 9, 8)]
    for x in (-a-10, a+10):
        parts.extend([_box(x-10, x+10, -16, 6, 7, 90, 9),
                      _box(x-10, x+10, -16, 19, 76, 92, 9),
                      _drill((x, 32, -1), (x, 32, 10), 5)])
    return parts


GUITAR_HANGER = _part(
    "guitar_hanger", "Guitar hanger", r"\b(?:guitar (?:hangers?|wall mounts?)|hanger for (?:my |a )?guitar)\b" + END,
    (Size("gap", "arm gap", 50, 35, 70, words=("gap", "arm gap", "wide", "width"), more=("wider",), less=("narrower",)),),
    _guitar, lambda f: dict(gap=_s(f, 0)["length"]-52),
    "Rest the headstock on the rounded arms. Add soft pads and check the neck clears but the headstock cannot slip through. "
    "Two #8 wood screws and suitable wall anchors carry the load. No load rating. PLA can creep or break. Test with a safe weight first.",
    printing="Print plate down with supports under the raised tips.", own="wall mount arms neck headstock")


def _hat(p):
    h = p["height"]
    dome = [(50*math.cos(math.radians(a)), h-35+35*math.sin(math.radians(a))) for a in range(0, 81, 10)]
    return [_turn([(0, 0), (75, 0), (75, 8), (15, 8), (15, h-72), *dome, (4, h), (0, h)])]


HAT_STAND = _part(
    "hat_stand", "Hat stand", r"\bhat stands?\b" + END,
    (Size("height", "height", 180, 120, 220, **HEIGHT),),
    _hat, lambda f: dict(height=f[0]["profile"][-1][1]),
    "A 100 mm dome on a post with a 150 mm base for one light hat. Keep it on a level desk. A heavy or off-centre hat may tip it.",
    printing="Print upright on the base. Add support under the dome if needed.", own="desk dome post base")


def _router(p):
    a, d = p["width"]/2+2, p["depth"]+4
    parts = [_box(-a-4, a+4, -d-4, 6, 0, 6),
             _box(-a-4, a+4, 0, 6, 0, 80),
             _box(-a-4, a+4, -d-4, -d, 0, 16)]
    for x in (-a-2, a+2):
        parts.extend([_box(x-2, x+2, -d, 1, 0, 24),
                      _drill((.75*x, -1, 62), (.75*x, 7, 62), 5)])
    return parts


ROUTER_MOUNT = _part(
    "router_mount", "Router wall mount", r"\b(?:router (?:wall )?mounts?|wall mount for (?:my |a )?router)\b" + END,
    (Size("width", "router width", 160, 80, 260, **WIDTH),
     Size("depth", "router depth", 110, 60, 190, words=("depth", "deep"), more=("deeper",), less=("shallower",))),
    _router, lambda f: dict(width=_s(f)["length"]-12, depth=_s(f)["width"]-14),
    "A lipped shelf with two 5 mm mounting holes. Measure the router including plugs. The shelf adds 4 mm each to width and depth. "
    "Keep vents clear and check cable access. Choose fixings for your wall. Load and heat resistance are untested.",
    printing="Print shelf down with support in the screw holes if needed.", own="wall wifi wi fi shelf")


def _carabiner(p):
    L = p["length"]
    # Offset the opening toward the gate so that the back stays thicker.
    return [_box(0, L, -17, 17, 0, 6, 16),
            _box(7, L-7, -10, 14, -1, 7, 11, "cut"),
            _box(L-21, L-20, 12, 18, -1, 7, 0, "cut")]


CARABINER_CLIP = _part(
    "carabiner_clip", "Carabiner clip", r"\b(?:carabiners?(?: clips?)?|backpack clips?)\b" + END,
    (Size("length", "length", 80, 70, 110, **LENGTH),),
    _carabiner, lambda f: dict(length=_s(f)["length"]),
    "For light keys only. Press the thin side inward just enough to slip a ring past the cut. The PLA gate can crack or stay bent. "
    "NOT for climbing or any load bearing a person.", printing=FLAT, example="a carabiner", own="backpack keys gate")


def _opener(p):
    L = p["length"]
    # The coin projects 4 mm into the window. The opposite edge bears on the cap.
    return [_box(0, 55, -21, 21, 0, 9, 9), _box(44, L, -12, 12, 0, 9, 9),
            _box(6, 32, -14, 14, -1, 10, 4, "cut"),
            _box(31, 52, -12, 12, 7, 10, 0, "cut")]


BOTTLE_OPENER = _part(
    "bottle_opener", "Bottle opener", r"\bbottle openers?\b" + END,
    (Size("length", "length", 120, 95, 170, **LENGTH),),
    _opener, lambda f: dict(length=_s(f, 1)["length"]+44),
    "Bond a 24 mm coin against the back of the 2 mm deep pocket. The metal edge hooks under the cap while the opposite rim rests on top. "
    "Printed plastic alone does not open caps. Check the bond and fit before use. Stop if the coin shifts or the lever cracks.",
    printing="Print flat with the coin pocket up.", own="coin pocket cap")


def _cat(p):
    r = p["diameter"]/2
    # Radial rims meet both shells nearly squarely. The outer openings are 14 mm across.
    limit = math.acos(7/r)

    def arc(radius):
        return [(radius*math.cos(limit*i/10), r+radius*math.sin(limit*i/10)) for i in range(-10, 11)]

    return [_turn(arc(r) + arc(r-3)[::-1])]


CAT_TOY = _part(
    "cat_toy", "Cat toy", r"\bcat toys?\b" + END,
    (Size("diameter", "diameter", 60, 48, 80, **DIAMETER),),
    _cat, lambda f: dict(diameter=2*f[0]["profile"][10][0]),
    "A hollow rolling ball with two opposite holes that taper inward from 14 mm. No bell included. Printed plastic is not rated for food contact. "
    "Smooth all edges and supervise play. Check for paw traps and discard if chewed or cracked.",
    printing="Print on a round opening with a brim and external supports. Avoid trapped support inside.", own="ball treat bell")


USEFUL5 = {r.id: r for r in (CHIP_CLIP, TUBE_SQUEEZER, GUITAR_HANGER, HAT_STAND, ROUTER_MOUNT, CARABINER_CLIP, BOTTLE_OPENER, CAT_TOY)}
for _recipe in USEFUL5.values():
    ev.RECIPES[_recipe.id] = _recipe
    ev.PRIMARY[_recipe.id] = _recipe.sizes[0].name
