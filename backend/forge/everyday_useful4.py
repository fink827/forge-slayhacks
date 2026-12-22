"""A fourth batch of everyday objects: holders and stands for the desk and the home, a wedge, a few flat tools and plain moulds.
Every object is one solid made of Custom Part features. A recipe's notes say what the object is not."""
from __future__ import annotations

import math
import re

from . import everyday as ev
from . import everyday_text
from .everyday import DIAMETER, FLAT, FREE, HEIGHT, LENGTH, SMALL, THICK, WIDTH, Size, _box, _hole, _prism, _rect, _turn
from .everyday_figures import Drawing
from .everyday_parts import END, _disc
from .everyday_toys3 import _part

DEEP = dict(words=("deep", "depth"), more=("deeper",), less=("shallower",))
ACROSS = dict(words=("across", "wide", "width", "diameter", "dia"), more=("wider", "bigger", "larger"), less=("narrower", "smaller"))


def _at(f, y):
    """A copy of a feature moved to y (revolves only)."""
    return {**f, "cy": ev._r(y)}


# ---------------------------------------------------------------------------- holders and stands
def _glasses(p):
    w, d = p["width"], p["depth"]
    L, D = w + 8, d + 8
    return [_box(-L/2, L/2, -D/2, D/2, 0, 5),
            _box(-L/2, L/2, D/2-4, D/2, 0, 55),
            _box(-L/2, L/2, -D/2, -D/2+4, 0, 16),
            *[_box(*sorted((s*L/2, s*(L/2-4))), -D/2, D/2, 0, 32) for s in (-1, 1)]]


def _glasses_read(f):
    L, D = f[0]["sections"][0]["length"], f[0]["sections"][0]["width"]
    return dict(width=L - 8, depth=D - 8)


GLASSES_HOLDER = _part(
    "glasses_holder", "Glasses holder", r"\b(?:eye ?glass(?:es)?|spectacles?|glasses|sun ?glasses|reading glasses)\s+(?:holders?|stands?|cradles?|rests?|trays?)\b" + END,
    (Size("width", "inside width", 150, 120, 200, words=("wide", "width", "inside width", "long", "length")),
     Size("depth", "inside depth", 60, 40, 90, **DEEP)),
    _glasses, _glasses_read,
    "An open cradle: a base, a high back, a low front lip and a low wall at each end. Folded glasses lie in it. "
    "Measure your glasses folded and add some room: fit is not checked.", own="eyeglass spectacle sunglass reading cradle rest tray inside")


LEAN = 65*math.tan(math.radians(14))      # how far the back leans over its 65 mm above the base


def _console(p):
    w, s = p["width"], p["slot"]
    lip0 = -(10 + s/2)
    lip1 = lip0 + 5                                    # the lip's rear face
    back0 = lip1 + s                                   # foot of the back's front face, at the base's top
    return [_box(-w/2, w/2, lip0, back0 + 5 + LEAN + 6, 0, 5),
            _box(-w/2, w/2, lip0, lip1, 0, 14),
            _prism([_rect(4, -w/2, w/2, back0 - LEAN/65, back0 + 5 - LEAN/65), _rect(70, -w/2, w/2, back0 + LEAN, back0 + 5 + LEAN)])]


def _console_read(f):
    b = f[2]["sections"][0]
    lip = f[1]["sections"][0]
    return dict(width=b["length"], slot=(b["y"] - b["width"]/2 + LEAN/65) - (lip["y"] + lip["width"]/2))


CONSOLE_STAND = _part(
    "console_stand", "Console stand", r"\b(?:(?:hand ?held|portable|video|game|gaming|switch|nintendo switch|retro|mini)\s+)*(?:game\s+)?(?:console|handheld|gaming device)\s+(?:stands?|holders?|cradles?|rests?)\b"
    r"|\bnintendo switch\s+(?:stands?|holders?|cradles?)\b" + END,
    (Size("width", "width", 110, 70, 180, **WIDTH),
     Size("slot", "slot width", 20, 8, 40, words=("slot", "slot width", "gap", "thick", "thickness", "opening"), more=("thicker",), less=("thinner",))),
    _console, _console_read,
    "A base with a low lip in front and a back that leans 14 degrees. The device stands in the slot between them. It fits by the slot width "
    "alone: measure the thickness of your device with its case and add some room. Not a licensed or fitted dock, and it was not tested for tipping.",
    own="game gaming handheld hand held portable video retro mini switch nintendo dock cradle rest slot")


def _earbud(p):
    L, W, h = p["length"], p["width"], p["depth"]
    return [_box(-L/2-3, L/2+3, -W/2-3, W/2+3, 0, h+3, 10),
            _box(-L/2, L/2, -W/2, W/2, 3, h+4, 8, "cut"),
            _box(-12, 12, -W/2-4, -W/2+1, 3 + .5*h, h+4, 0, "cut")]


def _earbud_read(f):
    c = f[1]["sections"][0]
    return dict(length=c["length"], width=c["width"], depth=f[0]["sections"][1]["z"] - 3)


EARBUD_HOLDER = _part(
    "earbud_holder", "Earbud case holder", r"\b(?:(?:wireless |bluetooth )?(?:ear ?buds?|ear ?phones?|airpods?)(?: charging)?(?: case)?)\s+(?:case |dish |cup |tray )?(?:holders?|stands?|dish|cup|tray|catchall|rests?)\b" + END,
    (Size("length", "inside length", 65, 40, 110, words=("long", "length", "inside length")),
     Size("width", "inside width", 55, 30, 90, words=("wide", "width", "inside width")),
     Size("depth", "inside depth", 25, 12, 50, **DEEP)),
    _earbud, _earbud_read,
    "A small open dish with a notch in the front to lift the case out. Measure your case and add some room: the sizes are the room inside. "
    "No lid, no charging, no brand or model is assumed.", own="ear earbud earphone airpod wireless bluetooth case charging dish cup tray catchall inside")


def _flash(p):
    d = p["diameter"]
    R, H = d/2 + 3, 45.0
    cy = 2 - R
    return [_box(-(R+7), R+7, 0, 4, 0, 90),
            _at(_turn([(0, 0), (R, 0), (R, H), (d/2, H), (d/2, 3), (0, 3)]), cy),
            ev._drill((0, -1, 60), (0, 5, 60), 4.5), ev._drill((0, -1, 78), (0, 5, 78), 4.5)]


def _flash_read(f):
    return dict(diameter=2*f[1]["profile"][3][0])


FLASHLIGHT_HOLDER = _part(
    "flashlight_holder", "Flashlight holder", r"\b(?:flash ?lights?|torch(?:es)?|pocket (?:light|torch))\s+(?:holders?|stands?|cups?|brackets? cup|racks?|wall holders?)\b" + END,
    (Size("diameter", "inside diameter", 32, 20, 60, words=("inside diameter", "diameter", "dia", "across", "wide", "width"), more=("bigger", "larger", "wider"), less=("smaller", "narrower")),),
    _flash, _flash_read,
    "A cup 42 mm deep inside on a wall plate with two 4.5 mm screw holes. The flashlight stands in the cup against the plate. Measure the barrel of your "
    "flashlight and add some room. Wall fixing and screws are yours: strength and fit are not checked.", own="torch pocket cup wall plate screw inside")


def _coins(p):
    d, n = p["diameter"], int(p["pockets"])
    pitch = d + 6
    L, W = n*pitch + 4, d + 12
    return [_box(-L/2, L/2, -W/2, W/2, 0, 48, 4),
            *[_hole((i - (n-1)/2)*pitch, 0, d, 40) for i in range(n)]]


def _coins_read(f):
    n = len(f) - 1
    return dict(diameter=f[1]["diameter"], pockets=float(n))


COIN_HOLDER = _part(
    "coin_holder", "Coin holder", r"\b(?:coins?|change|token|tokens)\s+(?:holders?|racks?|stands?|tubes?|sorters?|stackers?|organi[sz]ers?|storage|trays?)\b" + END,
    (Size("diameter", "pocket diameter", 26, 14, 40, words=("pocket diameter", "pocket", "diameter", "dia", "across"), more=("bigger", "larger", "wider"), less=("smaller", "narrower"),
          patterns=(r"{M}\s+(?:coin\s+)?pockets?\b", r"{N}\s+(?:coins?|tokens?)\b")),
     Size("pockets", "pockets", 5, 2, 8, words=("pockets", "tubes", "slots", "rows"), unit="pcs")),
    _coins, _coins_read,
    "A block with round pockets 40 mm deep, each the stated diameter, so that round coins or tokens stack in them. Nothing says which coin fits: "
    "measure the ones you keep and set the pocket diameter a little larger.", own="coin token change tube pocket pockets stacker stack rack",
    limits=lambda p: ["Use a whole number of pockets."] if p["pockets"] != int(p["pockets"]) else [])


def _sd(p):
    n, w, t = int(p["slots"]), p["width"], p["thickness"]
    pitch = t + 4
    L, W = n*pitch + 4, w + 8
    return [_box(-L/2, L/2, -W/2, W/2, 0, 30, 3),
            *[_box(-L/2 + 4 + i*pitch - 0.0, -L/2 + 4 + i*pitch + t, -w/2, w/2, 5, 31, 0, "cut") for i in range(n)]]


def _sd_read(f):
    c = f[1]["sections"][0]
    return dict(slots=float(len(f) - 1), width=c["width"], thickness=c["length"])


SD_HOLDER = _part(
    "sd_card_holder", "SD card holder", r"\b(?:sd|micro ?sd|memory|flash|camera)[ -]?(?:cards?|storage)\s+(?:holders?|racks?|stands?|organi[sz]ers?|slots?|blocks?)\b" + END,
    (Size("slots", "slots", 6, 3, 12, words=("slots", "cards", "pockets"), unit="pcs"),
     Size("width", "slot width", 26, 15, 45, words=("slot width", "wide", "width", "across"), more=("wider",), less=("narrower",)),
     Size("thickness", "slot thickness", 3, 1.5, 6, words=("slot thickness", "thick", "thickness", "slot"), more=("thicker",), less=("thinner",))),
    _sd, _sd_read,
    "A block with upright slots, 25 mm deep. The slot width is the card's wide side plus room, and the slot thickness its thickness plus room. "
    "Measure your cards: the defaults are a guess, not a standard, and FORGE found no size for them in its own library.",
    own="sd micro memory flash camera card cards slot slots", limits=lambda p: ["Use a whole number of slots."] if p["slots"] != int(p["slots"]) else [])


def _wedge(p):
    L, W, H = p["length"], p["width"], p["height"]
    tip = 2.0
    return [_prism([_rect(0, 0, L, -W/2, W/2), _rect(tip, 0, L, -W/2, W/2), _rect(H, 0, 1.5, -W/2, W/2)])]


WEDGE = _part(
    "ramp_wedge", "Ramp wedge", r"\b(?:small |little |plain |plastic |printed )?(?:ramps?|wedges?)\b(?!\s*\d+(?:\.\d+)?\s*(?:mm|cm)?\s*(?:x|×|by)\s*\d)"
    r"(?!\s+(?:generator|bracket|spring|washer|coupling|nut|bolt|wrench|angle|plate))(?!.*\bto\s+(?:nothing|zero|a point|a thin edge)\b)"
    r"(?!.*\b(?:wheel ?chairs?|walkers?|scooters?|mobility|disab\w*|accessib\w*|stairs?|steps?|cars?|trucks?|vans?|trailers?|vehicles?|loading|tractors?|mowers?|wheelbarrows?)\b)" + END,
    (Size("length", "length", 150, 60, 300, **LENGTH), Size("width", "width", 60, 20, 200, **WIDTH),
     Size("height", "height at the thick end", 30, 10, 80, words=("thick end", "thick", "high", "tall", "height"), more=("taller", "higher"), less=("shorter", "lower"))),
    _wedge, lambda f: dict(length=f[0]["sections"][0]["length"], width=f[0]["sections"][0]["width"], height=f[0]["sections"][2]["z"]),
    "A solid wedge: a flat base, a vertical thick end and a sloping top that ends 2 mm thick. It can be a small ramp for a threshold or a wheel, "
    "or a wedge to prop a door. Its strength is not calculated and it is not rated for a person or a wheelchair.",
    printing=FLAT, example="a ramp", own="small little plain plastic printed door threshold wheel prop thick end")


def _stand(p):
    D = p["diameter"]
    a = .34*D
    return [_turn([(0, 12), (D/2, 12), (D/2, 18), (0, 18)]),
            *[_disc(x, y, 8, 13) for x in (-a, a) for y in (-a, a)]]


PLANT_STAND = _part(
    "plant_stand", "Plant stand", r"\b(?:(?:low|small|round|indoor|plant|flower) )*(?:plant|flower|pot|planter)\s+(?:stands?|risers?|trivets?|feet)\b" + END,
    (Size("diameter", "diameter", 150, 60, 300, **DIAMETER),),
    _stand, lambda f: dict(diameter=2*f[0]["profile"][1][0]),
    "A flat round top on four feet 12 mm high, so that water can run out underneath. A pot may slide on it: it has no rim or pad. "
    "Strength is not calculated: do not put a heavy pot on it.", printing="Print turned over, with the flat top on the bed.", own="small low round indoor plant flower pot planter riser trivet feet")


def _soap(p):
    L, W = p["length"], p["width"]
    return [_box(-L/2-6, L/2+6, -W/2-6, W/2+6, 0, 36, 8),
            _prism([_rect(6, -(L-6)/2, (L-6)/2, -(W-6)/2, (W-6)/2, 6), _rect(36, -L/2, L/2, -W/2, W/2, 8), _rect(37, -L/2, L/2, -W/2, W/2, 8)], "cut")]


SOAP_MOLD = _part(
    "soap_mold", "Soap mold", r"\bsoap\s+(?:mou?lds?|forms?|casts?)\b" + END,
    (Size("length", "length at the top", 95, 50, 160, **LENGTH), Size("width", "width at the top", 65, 35, 110, **WIDTH)),
    _soap, lambda f: dict(length=f[1]["sections"][1]["length"], width=f[1]["sections"][1]["width"]),
    "An open tray with sloping sides, 30 mm deep, that makes one bar. It is not known whether soap releases from printed plastic (a lining or a mould "
    "release may be needed), and printed plastic is not food safe or known safe for soap or heat. Fit of a particular recipe is not checked.",
    own="soap mould form cast bar top")


def _sand(p):
    D, H = p["diameter"], p["height"]
    r0 = .72*(D/2)
    r = D/2
    ri3 = r0 + (r - r0)*3/H - 3
    return [_turn([(0, 0), (r0, 0), (r, H), (r-3, H), (ri3, 3), (0, 3)])]


SAND_MOLD = _part(
    "sand_mold", "Sand mold", r"\b(?:sand\s+(?:mou?lds?|castle|bucket|pail|forms?)|(?:beach|sand\s+castle)\s+(?:mou?lds?|bucket))\b" + END,
    (Size("diameter", "diameter at the top", 90, 40, 160, **DIAMETER), Size("height", "height", 80, 40, 150, **HEIGHT)),
    _sand, lambda f: dict(diameter=2*f[0]["profile"][2][0], height=f[0]["profile"][2][1]),
    "A plain open cup that is wider at the top, with walls 3 mm thick measured level and a 3 mm floor: fill it with damp sand and turn it over. No handle and no pattern. "
    "Printed plastic is not rated for a child's play and has small edges: " + SMALL, own="sand beach castle bucket pail form top")


def _bottle_cap(p):
    ri = (p["neck"] + FREE)/2
    ro, floor, h = ri + 2.4, 3.0, 15.0
    return [_turn([(0, 0), (ro-1, 0), (ro, 1), (ro, h), (ri, h), (ri, floor), (0, floor)])]


BOTTLE_CAP = _part(
    "bottle_cap", "Bottle cap", r"\b(?:(?:plastic|water|drink|soda|wine|glass|small|plain) )*(?:bottle|jug)\s+(?:caps?|stoppers?|plugs?|covers?|lids?)\b" + END,
    (Size("neck", "neck outside diameter", 28, 10, 70, words=("neck", "neck diameter", "outside diameter", "diameter", "dia", "across"),
          patterns=(r"{N}\s*(?:neck|bottles?|jug)\b", r"(?:neck|bottles?|jug)\s+(?:of\s+|is\s+)?{N}"), more=("bigger", "larger", "wider"), less=("smaller", "narrower")),),
    _bottle_cap, lambda f: dict(neck=2*f[0]["profile"][4][0] - FREE),
    f"A plain push-on cap, 12 mm deep inside: the hole inside is the neck plus {FREE:g} mm. It has no screw thread and it does not seal, so it will not hold "
    "a liquid or pressure in. Measure the outside of your bottle's neck.", own="plastic water drink soda wine glass jug plain stopper plug cover neck")


def _tag(p):
    W, H = p["width"], p["height"]
    return [_box(-W/2, W/2, -H/2, H/2, 0, 3, 8), _box(-11, 11, H/2-12, H/2-8, -1, 4, 2, "cut")]


LUGGAGE_TAG = _part(
    "luggage_tag", "Luggage tag blank", r"\b(?:(?:luggage|bag|suitcase|baggage)[ -]?tag[ -]?blanks?|blank (?:luggage|bag|suitcase|baggage)[ -]?tags?|"
    r"(?:luggage|bag|suitcase|baggage)[ -]?tags? (?:with(?:out)? (?:a |any )?(?:name|text|lettering|words)|blanks?))\b" + END,
    (Size("width", "width", 85, 50, 130, **WIDTH), Size("height", "height", 55, 35, 100, **HEIGHT)),
    _tag, lambda f: dict(width=f[0]["sections"][0]["length"], height=f[0]["sections"][0]["width"]),
    "A blank plate 3 mm thick with a slot for a strap. It has no name: write one on it, or ask for a tag with a name. Nothing is engraved.",
    printing=FLAT, own="bag suitcase baggage blank strap slot")

# ---------------------------------------------------------------------------- flat tools
def _scraper(p):
    W, t = p["width"], p["thickness"]
    hw = .45*W
    return [_prism([_rect(0, -W/2, W/2, -70, 0), _rect(1.2, -W/2, W/2, -70, 0), _rect(t, -W/2, W/2, -58, 0)]),
            _box(-hw/2, hw/2, -1, 95, 0, t, 12),
            _box(-hw/4, hw/4, 22, 62, -1, t + 1, 8, "cut")]


ICE_SCRAPER = _part(
    "ice_scraper", "Ice scraper", r"\b(?:(?:car|windshield|windscreen|window|freezer|hand)\s+)*(?:ice|frost|snow)\s+scrapers?\b" + END,
    (Size("width", "blade width", 110, 70, 180, words=("wide", "width", "blade width", "across"), more=("wider",), less=("narrower",)),
     Size("thickness", "thickness", 4, 3, 8, **THICK)),
    _scraper, lambda f: dict(width=f[0]["sections"][0]["length"], thickness=f[0]["sections"][2]["z"]),
    "A flat blade with a bevelled edge and a handle with a finger slot. The edge dulls and printed plastic can "
    "break: use it on frost and thin ice only. Strength is unknown and it is not made for glass or paint it could scratch.",
    printing=FLAT, own="car windshield windscreen window freezer hand ice frost snow blade handle finger")


def _horn(p):
    L = p["length"]
    r0, r1, wall = 34.0, 20.0, 3.2
    def edge(z):
        return r0 + (r1 - r0)*z/L
    prof = [(edge(0), 0), (edge(0) + wall, 0), (edge(L) + wall, L), (edge(L), L)]
    a = math.radians(55)
    rr = edge(L - 16) + wall/2
    return [_turn(prof) | {"angle": 110},
            ev._drill(((rr - 6)*math.cos(a), (rr - 6)*math.sin(a), L - 16), ((rr + 6)*math.cos(a), (rr + 6)*math.sin(a), L - 16), 8)]


SHOE_HORN = _part(
    "shoe_horn", "Shoe horn", r"\bshoe\s*horns?\b" + END,
    (Size("length", "length", 160, 100, 210, **LENGTH),),
    _horn, lambda f: dict(length=f[0]["profile"][3][1]),
    "A curved blade, 3.2 mm thick and about 61 mm across at the heel end, narrower towards a hanging hole. It is drawn standing on its heel end. "
    "Strength is not calculated: a stiff heel may break a thin printed blade.", printing="Print on its side, with supports.", own="horn blade heel hanging")


def _scratcher(p):
    d = Drawing(p["length"], p["thickness"])
    return [d.slab(-50, 36, -3, 3, 2), d.slab(26, 40, -15, 15, 5), *[d.slab(38, 50, y - 1.9, y + 1.9, 1.9) for y in (-12, -4, 4, 12)],
            d.circle(-45, 0, 5)]


BACK_SCRATCHER = _part(
    "back_scratcher", "Back scratcher", r"\b(?:back|itch|body)\s+scratchers?\b" + END,
    (Size("length", "length", 200, 150, 215, **LENGTH), Size("thickness", "thickness", 5, 3, 10, **THICK)),
    _scratcher, lambda f: dict(length=f[0]["sections"][0]["length"]/.86, thickness=f[0]["sections"][1]["z"]),
    "A flat handle with a round end and four blunt fingers. It fits a bed 220 mm long when lying flat. A printed handle can snap if bent: "
    "use a thickness of 5 mm or more and do not lean on it.", printing=FLAT, own="back itch body handle fingers scratch")


def _wand(p):
    R, Lh, t = p["ring"]/2, p["handle"], 4.0
    return [_box(0, Lh + 2, -5, 5, 0, t, 3), _disc(Lh + R, 0, R, t), ev._drill((Lh + R, 0, -1), (Lh + R, 0, t + 1), 2*R - 10)]


BUBBLE_WAND = _part(
    "bubble_wand", "Bubble wand", r"\bbubble\s+(?:wands?|blowers?|rings?|makers?)\b" + END,
    (Size("ring", "ring diameter", 50, 30, 90, **DIAMETER),
     Size("handle", "handle length", 110, 60, 160, words=("handle", "handle length", "long", "length"), more=("longer",), less=("shorter",))),
    _wand, lambda f: dict(ring=2*f[1]["profile"][1][0], handle=f[0]["sections"][0]["length"] - 2),
    "A flat ring, 5 mm wide, on a handle, 4 mm thick. It holds a film of bubble liquid; the liquid is not included, and printed plastic is not "
    "tested with any soap. " + SMALL, printing=FLAT, own="blower maker ring handle liquid")


def _clip(p):
    L, w = p["length"], p["wire"]
    k, h = 2*w, 5*w
    a, b = -L/2 + w/2, L/2 - w/2
    pts = [(b - 2*k, h), (a, h), (a, -h), (b, -h), (b, h - k), (a + k, h - k), (a + k, -h + k), (b - k, -h + k), (b - k, h - 2*k), (a + 2*k, h - 2*k)]
    return [{"op": "sweep", "path": [[ev._r(x), ev._r(y), .8*w/2] for x, y in pts], "path_type": "polyline", "bend_radius": ev._bend(w, .8*w),
             "profile": "rect", "width": ev._r(w), "height": ev._r(.8*w), "mode": "add"}]


PAPER_CLIP = _part(
    "paper_clip", "Paper clip", r"\bpaper\s*clips?\b" + END,
    (Size("length", "length", 60, 40, 100, **LENGTH),
     Size("wire", "wire width", 2.5, 1.5, 3, words=("wire", "wire width", "thick", "thickness"), more=("thicker",), less=("thinner",))),
    _clip, lambda f: dict(length=f[0]["path"][3][0] - f[0]["path"][1][0] + f[0]["width"], wire=f[0]["width"]),
    "One flat bent strip with four U-bends, one inside the other. A printed clip is stiff and may crack if opened wide: it holds a few sheets lightly. "
    "It is not a spring and will not grip like a steel one.", printing=FLAT, own="paperclip wire loops sheets")


def _stencil(p):
    from .everyday_shapes import _star

    t = p["thickness"]
    star = _star({"width": p["width"], "thickness": t})
    bars = [dict(f, height=ev._r(t), mode="add") for f in star[1:]]
    r = star[0]["profile"][1][0]
    edge = math.ceil(r + 12)                   # the plate is round, this far out
    m = edge + 3
    return [_box(-m, m, -m, m, 0, t, 3), ev._drill((0, 0, -1), (0, 0, t + 1), 2*r), *bars,
            _turn([(edge, -1), (3*m, -1), (3*m, t + 1), (edge, t + 1)], "cut")]


def _stencil_read(f):
    from .everyday_shapes import STAR_SPAN
    return dict(width=STAR_SPAN*f[1]["diameter"]/2, thickness=f[0]["sections"][1]["z"])


STAR_STENCIL = _part(
    "star_stencil", "Star stencil", r"\b(?:five[ -]point(?:ed)? |5[ -]point(?:ed)? )?star\s+(?:stencils?|templates?|cut[ -]?outs?)\b" + END,
    (Size("width", "star width", 60, 30, 130, words=("wide", "width", "star width", "across"), more=("wider", "bigger", "larger"), less=("narrower", "smaller")),
     Size("thickness", "thickness", 2, 1.2, 4, **THICK)),
    _stencil, _stencil_read,
    "A round plate with a five-pointed star cut through it, for tracing or sponging. A flat plate only: it does not keep the middle of any letter or ring.",
    printing=FLAT, own="five pointed point cutout template trace sponge")


HOLDERS = (GLASSES_HOLDER, CONSOLE_STAND, EARBUD_HOLDER, FLASHLIGHT_HOLDER, COIN_HOLDER, SD_HOLDER, WEDGE, PLANT_STAND, SOAP_MOLD, SAND_MOLD, BOTTLE_CAP, LUGGAGE_TAG,
           ICE_SCRAPER, SHOE_HORN, BACK_SCRATCHER, BUBBLE_WAND, PAPER_CLIP, STAR_STENCIL)


USEFUL4 = {r.id: r for r in HOLDERS}
for _recipe in USEFUL4.values():
    ev.RECIPES[_recipe.id] = _recipe
    ev.PRIMARY[_recipe.id] = _recipe.sizes[0].name
ev.PREFERRED.update(("luggage_tag",))
ev.FRONT["shoe_horn"] = [-1, -1, 0.85]        # the scoop faces the first view


# ---------------------------------------------------------------------------- flat letters and the blank tag
# "a letter A 50 mm tall" is a sign: the lettering feature can only put letters on a flat face that carries every stroke, so the
# letters stand on a thin plate. "luggage tag blank" asks for no name, so the sign reader's name question must not take it.
_N = r"(\d+(?:\.\d+)?)\s*(mm|cm)"
_KIND = r"(?:letters?|numbers?|digits?|initials?)"
_LEAD = r"\W*(?:(?:please\s+)?(?:make|print|design|create|build)(?:\s+me)?\s+|i\s+(?:want|need)\s+)?(?:(?:a|an|the|my)\s+)?"
_LETTER = [re.compile(_LEAD + rf"(?:{_N}\s+(?:tall|high)\s+)?(?:flat\s+)?(?:(?:capital|big|block|large|plain)\s+)?{_KIND}\s+([A-Za-z0-9]{{1,4}})(?:\s+(?:that\s+(?:is|stands)\s+)?{_N}\s*(?:tall|high))?[\s.!?]*", re.I)]
_original_request = None              # everyday_text.request as it was, set by _hook


def _letters(message):
    m = _LETTER[0].fullmatch(message)
    if not m:
        return None
    one = (m[1], m[2]) if m[1] else (m[4], m[5]) if m[4] else None
    if one is None or (m[1] and m[4]):
        return None
    chars = m[3]
    height = float(one[0]) * (10 if one[1].lower() == "cm" else 1)
    if not 8 <= height <= 100:
        return everyday_text.ask("Flat letters can be 8 to 100 mm tall. Which height do you want?")
    n = len(chars)
    wide = max(35, math.ceil(height*(6*n - 1)/7 + 9))
    res = _original_request(f"a sign {wide} mm wide and {height + 8:g} mm tall that says {chars.upper()}", None)
    if res is not None and res.spec:
        res.action.assumptions.insert(0, f"Read as flat letters {height:g} mm tall. They stand 1.2 mm high on a 3 mm plate {wide} mm wide and "
                                         f"{height + 8:g} mm tall, because FORGE's lettering needs a flat face under every stroke. Loose letters are not made.")
    return res


def _request(message, current):
    if re.search(LUGGAGE_TAG.subject, message, re.I):
        return None
    if current is None:
        made = _letters(message)
        if made is not None:
            return made
    return _original_request(message, current)


def _hook():
    global _original_request
    _original_request = everyday_text.request
    everyday_text.request = _request


ev.when_loaded(everyday_text, "request", _hook)
