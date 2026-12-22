"""What the offline parser answers when a request names no part FORGE makes, and how it tells a request
for another part from a change to the open one.

Everything here is a fixed rule or a fixed list, not a model: the reply says "Offline rule-based parser".
The sentences live in this module, not in ai.py, because ai.py's own strings are the parser's vocabulary
(`ai._vocabulary`): "toys" in a refusal there would turn "a toy car" into words FORGE knows."""
from __future__ import annotations

import re

from .templates import TEMPLATES

MAKES = "FORGE makes mechanical parts and simple things for the home or desk."
QUESTION = "What does your part need to do?"
KEY_HINT = ("Offline rule-based parser — add your key in Settings for an AI model that reads freer wording; "
            "some providers have a free tier.")

# job → (button, request). Each request is complete, builds in seconds and passes every engineering check
# with no warning (tests/test_refusal_help.py builds them all), so the first thing a visitor sees works.
JOBS: list[tuple[str, str, list[tuple[str, str]]]] = [
    # first, and open when the question appears: most people who type something FORGE can't make want a thing for the house
    ("home", "Make something for the home or desk", [   # everyday objects, read by forge/everyday.py and everyday_home.py
        ("Phone stand", "Make a phone stand."),
        ("Wall hook", "Make a wall hook for my coat."),
        ("Pen holder", "Make a pen holder."),
        ("Plant pot", "Make a plant pot."),
        ("Key rack", "Make a key rack with 5 hooks."),
        ("Knob for a shaft", "Make a knob for a 6 mm shaft."),
    ]),
    ("fun", "Just for fun", [   # forge/everyday_fun.py
        ("Six-sided die", "Make a six-sided die."),
        ("Chess pawn", "Make a chess pawn."),
        ("Fidget spinner body", "Make a fidget spinner for 608 bearings."),
    ]),
    ("hold", "Hold something up", [
        ("Shelf L-bracket", "Make an L-bracket 80 mm by 60 mm, 40 mm wide and 6 mm thick, with two M5 holes on each leg."),
        ("Mounting plate", "Make a 100 x 60 x 5 mm mounting plate with M3 corner holes."),
        ("Hex spacer", "Make an M4 hex spacer 20 mm long."),
    ]),
    ("electronics", "Hold electronics", [
        ("Box for an Arduino Uno", "Make a box for an Arduino Uno with a lid and ventilation slots."),
        ("Box for a Raspberry Pi", "Make a box for a Raspberry Pi with a lid and ventilation slots."),
    ]),
    ("motor", "Connect to a motor", [
        ("Motor wheel", "Make a 65 mm wheel, 15 mm wide, with a 5 mm D-shaped shaft hole, printable without supports."),
        ("Shaft coupler", "Make a shaft coupler from a 5 mm shaft to an 8 mm shaft, 30 mm long, with M4 set screws."),
        ("Timing pulley", "Make a 30-tooth HTD 5M pulley for a 9 mm belt with an 8 mm bore and no flanges."),
    ]),
    ("fasten", "Fasten things together", [
        ("M6 bolt", "Make an M6 x 20 hex bolt."),
        ("M8 nut", "Make an M8 nut."),
        ("Snap-fit clip", "Make a snap-fit clip 25 mm long, 2 mm thick and 8 mm wide, with a 2.5 mm hook, in PETG."),
    ]),
    ("move", "Join two parts that move", [
        ("Butt hinge", "Make a hinge 60 mm long with 25 mm leaves, 3 mm thick, 3 knuckles and a 2 mm pin."),
        ("Gear pair", "Make a 3:1 gear pair, module 1.5, with an 18-tooth pinion."),
        ("Bearing housing", "Make a pillow block for a 608 bearing with M5 mounting slots."),
    ]),
]

# "See everything FORGE makes": every part type with a request whose part fails none of its checks (two of the part
# types' own defaults do: the small GT2 teeth of the timing pulley and the belt drive). (part type, a request from
# JOBS by its label, or the request)
_FROM_JOBS = {"wheel": "Motor wheel", "bracket": "Shelf L-bracket", "enclosure": "Box for an Arduino Uno", "shaft_coupler": "Shaft coupler",
              "mounting_plate": "Mounting plate", "gear_pair": "Gear pair", "timing_pulley": "Timing pulley",
              "bearing_housing": "Bearing housing", "threaded_fastener": "M6 bolt", "snap_fit": "Snap-fit clip", "hinge": "Butt hinge",
              "standoff": "Hex spacer"}
_OTHERS = {"spur_gear": "Make a 30-tooth spur gear, module 1.5, 10 mm thick, with a 5 mm bore.",
           "belt_drive": "Make an HTD 5M belt drive with a 20-tooth driver, a 40-tooth driven pulley and a 9 mm belt.",
           "motor_mount": "Make a NEMA 17 motor mount.",
           "sheet_metal_bracket": "Make a sheet metal bracket with a 4 mm bend radius.",
           "custom": "Make a 20 mm cube with a 5 mm hole."}


def catalogue() -> list[tuple[str, str]]:
    prompts = {label: prompt for _, _, parts in JOBS for label, prompt in parts}
    return [(t, _OTHERS.get(t) or prompts[_FROM_JOBS[t]]) for t in TEMPLATES]


# These two are drawn at their defaults (GT2, whose teeth are too fine for their own printing checks) by every other
# route; opened from the Templates page, or asked for with nothing but their name, they start from the request above.
BELT_PARTS = ("timing_pulley", "belt_drive")


def belt_note(spec: dict) -> str:
    from .templates.pulley import PROFILES

    p = spec["params"]
    teeth = f"{p['teeth']} teeth" if "teeth" in p else f"{p['driver_teeth']} and {p['driven_teeth']} teeth"
    return (f"No belt was named, so this is for an {PROFILES[p['profile']]['label']} belt {p['belt_width']:g} mm wide, with {teeth}. "
            "For another, name it: GT2, HTD 3M or HTD 5M.")


def names_only_the_part(t: str, tid: str) -> bool:
    """"a pulley", "a belt drive please": no size, number, material, belt or other detail."""
    own = {_one(w) for k in (*TEMPLATES[tid].keywords, "belt", "drive") for w in re.findall(r"[a-z]+", k)} - {"gt", "htd", "m", "reduction"}
    words = re.findall(r"[^\s,.!?]+", _POLITE.sub("", t.lower()))
    return bool(words) and all((w in _BARE or _one(w) in own) for w in words)


_FILLER = re.compile(r"^(?:(?:idk|i\s+(?:don'?t|dont)\s+know|dunno|prolly|probably|maybe|perhaps|um+|uh+|hm+|ok(?:ay)?|so|well|like|hey|hi|hello|please|pls|just|lol|"
                     r"(?:can|could|would|will)\s+(?:you|u|i)|i(?:'d|\s+would)?\s+(?:want|need|like|love)(?:\s+to)?|i\s+wanna|gimme|give|get|have|help|"
                     r"make|build|create|design|generate|print|3d[\s-]?print|draw|model(?=\s+(?:me|us|a|an|the)\b)|me|us|my|your|a|an|the|some|one|new|another)\b[\s,.!?-]*)+", re.I)
_NAME_ENDS = re.compile(r"\s*(?:[,.;:!?()\n]|\s-\s|\b(?:that|which|who|where|so|and|or|but|because|idk|lol|please|pls|thanks?|if|when|to|for|with|without|from|in|on|at|of|"
                        r"using|made|under|like|just|\d[\w.]*)\b).*$", re.I | re.S)
_VAGUE = set("something anything thing things stuff smth sth whatever random cool fun nice part parts object objects idea it this that useful awesome small big little good".split())
_BY_PHOTO = re.compile(r"\b(?:photos?|pictures?|pics?|images?|selfies?|scan(?:s|ned)?)\b", re.I)


def named_thing(message: str) -> str:
    """What a request FORGE has no recipe for asked for, in its own words: "idk prolly sunglass frames or smth" is
    "sunglass frames". Empty when it names nothing ("make something cool") or the words don't read as a short name."""
    name = _NAME_ENDS.sub("", _FILLER.sub("", message.strip())).strip(" '\"“”")
    words = name.split()
    if _no_subject(name) or not re.fullmatch(r"[\w' -]+", name):
        return ""
    if not 1 <= len(words) <= 5 or len(name) > 48 or all(w.lower() in _VAGUE for w in words):
        return ""
    return name if re.search(r"[^\W\d_]{2}", name) else ""


def no_recipe(message: str) -> str:
    """The first words of the refusal: what was asked for is not made, and what a photo can't give."""
    name = named_thing(message)
    out = [f"FORGE can't make “{name}”." if name else "That didn't name something I can identify."]
    if _BY_PHOTO.search(message):
        out.append("I can't take sizes from a photo. Please measure the space and type the sizes.")
    return " ".join(out)


def help_for(current: dict | None, reason: str = "") -> dict:
    """The refusal as data, for the question with its buttons. With a part open the requests say "a new …",
    which starts that part even when the open one is of the same type."""
    def request(p: str) -> str:
        return re.sub(r"^Make an? ", "Make a new ", p) if current else p
    return {"reason": reason, "makes": MAKES, "question": QUESTION, "hint": KEY_HINT,
            "jobs": [{"id": i, "label": label, "parts": [{"label": n, "prompt": request(p)} for n, p in parts]}
                     for i, label, parts in JOBS],
            "catalogue": [{"id": t, "label": TEMPLATES[t].name, "prompt": request(p)} for t, p in catalogue()],
            "part_types": [t.name for t in TEMPLATES.values()]}


def help_text(h: dict) -> str:
    """The same refusal in words, for the API, the log and a page that shows no buttons."""
    return " ".join(x for x in (h["reason"], h["makes"], h["question"]) if x) + f" ({h['hint']})"


def started_another(open_part: str) -> str:
    return (f"Started a new part instead of changing the {open_part}: that one is kept in Design History, "
            "and “undo” brings it back.")


# ----------------------------------------------------------------------------- another part, or a change?
_OPENER = re.compile(r"^\s*(?:(?:ok(?:ay)?|now|then|next|so|and|also|instead|actually|please)[\s,]+)*"
                     r"(?:(?:what|how)\s+about\s+|let'?s\s+(?:do|try|have|make)\s+|try\s+|(?:can|could|may)\s+i\s+(?:have|get)\s+)?")
_ARTICLE = re.compile(r"^(?:an?\s+(?:new\s+)?|another\s+|one\s+|new\s+)")
_SIZE = re.compile(r"^(?:#?m?\d[\d.x/:-]*(?:mm|cm|t)?|mm|cm|in|inch(?:es)?|x|by|long|wide|thick|tall|high|deep|diameter|tooth|teeth|module)$")
_POLITE = re.compile(r"[\s,.!?]*(?:\b(?:please|thanks|thank\s+you|thx|pls)\b[\s,.!?]*)*$")
# Where the name of the thing ends, besides ai.py's _BOUND: "a wheel in PLA", "a box made of PETG", "a plate under it"
_TAIL = re.compile(r"\s(?:in|into|inside|within|under|underneath|beneath|below|above|over|at|through|between|around|behind|beside|"
                   r"next|against|across|along|near|by|but|no|not|less|more|up\s+to|like|as|twice|half|double|made|out\s+of|attached|mounted|fixed|fitted|glued|joined|"
                   r"connected|bolted|screwed|clipped)\b.*$")

# Losing the open part is the worst mistake, so a request that names another part but also places it on, or compares
# it with, something is never a new part: see about_the_open_part().
_COMPARED = re.compile(r"\b(?:wider|narrower|thicker|thinner|taller|shorter|longer|larger|bigger|smaller|deeper|shallower|"
                       r"stronger|stiffer|sturdier|lighter|heavier|higher|lower|finer|coarser|smoother|rounder|simpler|slimmer|"
                       r"more|less|fewer|extra|additional|further|same|identical|matching|twice|(?:half|double)\s+(?:the|its|as))\b")
_AT = (r"(?:on|onto|to|in|into|inside|within|under|underneath|beneath|below|above|over|at|from|through|between|around|behind|"
       r"beside|next\s+to|against|across|along|near|off|of)")
_SIDE = r"(?:top|bottom|side|sides|front|back|rear|left|right|end|ends|edge|edges|corner|corners|inside|outside|underside|face)"
_PLACED = re.compile(rf"\b{_AT}\s+(?:(?:the|its|it|them|each|every|both|either|all|one|here|there)\b|{_SIDE}\b)"
                     r"|\b(?:for|per)\s+(?:it|them|each|every|both|either|all)\b|\b(?:underneath|inside|here|there)\s*$")
# What a request may say about a new part besides its type's own words (_own_words). Anything else (a place, "my", "it",
# a word with no rule) may be about the open part, and then nothing is replaced: describes_only_a_new_part().
_PLAIN = set("""a an one another new some and with no without having has featuring including plus or
    please thanks thank you hey hi hello ok okay now then next so just actually instead also
    i we i'd we'd i'll can could would may want need like have get give me us make design create build generate model draw produce print
    show let's lets do try what how about
    mm cm inch inches long wide thick tall high deep length width height depth thickness diameter radius dia size sized sizes ratio x
    degree degrees total overall approximately about roughly exactly
    small large big little short simple basic plain standard normal regular custom printable printed 3d machined metal plastic
    supports support-free matte matt glossy smooth polished brushed anodised anodized painted satin textured dark light pair couple dozen set
    """.split())
_BARE = set("""a an another new some please thanks thank you hey hi hello ok okay now then next so just instead also i we i'd we'd can could
    would want need like to have get give me us make design create build generate model draw produce print show let's do try what how about""".split())
# Names of the part types' own sizes that are places when they stand alone ("gap under motor", "bottom edge fillet")
_PLACES = set("in of to on per between under side other end top bottom middle left right inside outside open target lid motor floor wall walls "
              "thicker thinner first second".split())
_EXTRA = {"wheel": "tyre tread spoke mounting hole shaped d drive robot", "bracket": "l legs mounting hole slot gusset corner angle shelf",
          "enclosure": "lid wall walls hole port cut-out cutout opening electronics sensor ventilation slot boss hinged",
          "spur_gear": "spur helical hub", "shaft_coupler": "clamp-style clamping shaft rod axle rigid flexible set screw motor",
          "mounting_plate": "hole slot mount nema corner stepper motor flat square", "gear_pair": "spur helical two gears tooth meshing",
          "timing_pulley": "timing toothed tooth shaped set screw bore hub gt2 htd", "belt_drive": "timing tooth pulley pulleys driver driven gt2 htd two",
          "bearing_housing": "bearing mounting hole slot pillow flanged", "threaded_fastener": "screw nut bolt rod fully partially head",
          "motor_mount": "nema stepper motor l", "sheet_metal_bracket": "l z u sheet metal bent folded flange hole row laser cut",
          "snap_fit": "snap fit clip cantilever hook lead-in", "hinge": "butt door screw hole leaf knuckle pin opened",
          "standoff": "hex round pcb threaded real thread", "custom": "hole through bore hollow chamfer fillet pocket inner outer inside outside wall solid"}
_A = r"(?:an?|one|two|three|four)\s+"
_NUM = r"(?:[ø#]?m?\d|one\b|two\b|three\b|four\b|five\b|six\b|seven\b|eight\b|nine\b|ten\b|twelve\b)"
_NUMBER = re.compile(r"^[ø#]?m?\d[\d./:x]*(?:mm|cm|in|t|m|°|\")?$|^\"$")
# "for a 6 mm belt", "for an M8 bolt", "for M5 screws": what a part is made to take, said with "a" or a size. Never "the" or "my".
_TAKES = re.compile(rf"\bfor\s+(?:{_A})?((?:[\w./:-]+\s+){{0,4}}?(?:(?:tapped|threaded)\s+(?:holes?|inserts?|rods?)|bearings?|belts?|shafts?|rods?|axles?|"
                    r"nuts?|bolts?|screws?|steppers?|motors?|pcbs?|robots?|6(?:08|25|26|88|00[0-2]|20[0-4])|nema\s*-?\d+|m\d+(?:\.\d+)?))(?=[\s,.]|$)")
_LOAD = re.compile(r"\b(?:to|that\s+(?:can|will)|which\s+(?:can|will))\s+(?:hold|support|carry|take)\s+(?:up\s+to\s+)?\d[\d.]*\s*(?:kg|kilos?|g|n|newtons?|lbs?|pounds?)\b")
# "two M5 holes on each leg": a feature of the new part's own legs. "a brace on each leg" is about the open part's.
_OWN_LEG = re.compile(r"(?<=\b(?:hole|slot))s?\s+(?:on|in|per)\s+(?:each\s+|both\s+|either\s+|every\s+)?(legs?|leaf|leaves)\b")

# Other names of parts FORGE makes, read as the name the parser knows and said so in the reply ("Read “corner brace”
# as “corner bracket”"). Not keywords of the part types: a keyword's words count as understood everywhere, and then
# "a bracket for my shelf" would stop saying that "shelf" was ignored.
EVERYDAY = (("corner brace", "corner bracket"), ("shelf support", "bracket"), ("gear wheel", "gear"), ("cog wheel", "gear"),
            ("cogwheel", "gear"), ("toothed wheel", "gear"), ("gear box", "gearbox"), ("motor holder", "motor mount"),
            ("stepper holder", "stepper mount"), ("bearing support", "bearing holder"), ("bearing seat", "bearing holder"),
            ("shaft connector", "shaft coupler"), ("threaded bar", "threaded rod"))


def read_everyday_names(text: str) -> tuple[str, list[tuple[str, str]]]:
    read = []
    # Shape names only count when the surrounding words say what they do.
    for pattern, context, name in ((r"\bl[ -](?:shaped )?(?:thing|support|piece)\b", r"\bshelf\b", "L bracket"),
                                   (r"\bbrick\b", r"\bholes?\b", "block")):
        match = re.search(pattern, text, re.I)
        if match and re.search(context, text, re.I):
            read.append((match[0], name))
            text = text[:match.start()] + name + text[match.end():]
    for said, name in EVERYDAY:
        pattern = rf"(?i)\b{said.replace(' ', chr(92) + 's+')}(?=s?\b)"
        if re.search(pattern, text):
            text = re.sub(pattern, name, text)
            read.append((said, name))
    return text, read


# Screws that cut their own thread in wood, board or thin metal, which FORGE does not make. One phrase each.
_OWN_THREAD = re.compile(r"\b(wood|drywall|plasterboard|deck(?:ing)?|chipboard|particle\s?board|masonry|concrete|sheet[\s-]?metal|"
                         r"self[\s-]?(?:tapping|drilling)|lag|coach)\s+(?:screw|bolt)s?$")
UNCLEAR = "unclear"
SCREW_LAST = re.compile(r"\bscrews?$")
# What the screw goes into, anywhere after it: "a screw for use in plywood", "a screw for a wooden shelf"
_INTO = (("wood", re.compile(r"\b(?:(?:hard|soft|ply)?\s?wood(?:en|work)?|timber|lumber|mdf|osb|oak|pine|birch|beech|maple|walnut|bamboo|"
                             r"cedar|spruce|teak|mahogany|cherry|redwood|veneer|hardboard|masonite|blockboard|planks?|logs?|deck(?:s|ing)?|(?:floor|skirting)\s?boards?|fence|fences|joists?|rafters?|studwork)\b")),
         ("drywall", re.compile(r"\b(?:drywall|gypsum)\b")), ("plasterboard", re.compile(r"\bplaster(?:board)?\b")),
         ("chipboard", re.compile(r"\b(?:chipboard|particle\s?board)\b")), ("sheet metal", re.compile(r"\bsheet[\s-]?(?:metal|steel|alumin\w+|brass|iron)\b|\bthin\s+(?:metal|steel|alumin\w+)\b|\bsheets\b")),
         ("concrete", re.compile(r"\bconcrete\b")), ("masonry", re.compile(r"\b(?:masonry|bricks?|brickwork)\b")))
# … and where a machine thread is right: it has a nut or a thread, or it is a part or a machine
_THREADED = re.compile(r"\b(?:nuts?|tapped|threaded\s+(?:hole|insert|boss|block|plate)s?|inserts?)\b")
_MATE = re.compile(r"\b(?:nuts?|inserts?)\b")  # what lets a machine thread hold in wood or sheet …
# … if the request doesn't say it is missing: "with no nut", "without inserts", "nut-free", "neither nuts nor inserts"
_MISSING = re.compile(r"\b(?:no|not|non|nor|neither|never|none|without|lacking|lacks|missing|minus|instead|rather|free|omit|skip|avoid|except)\b|n't\b|\bnutless\b")
_MACHINE = re.compile(r"\b(?:holes?|metal|steel|aluminium|aluminum|brass|printers?|motors?|steppers?|machines?|engines?|bikes?|bicycles?|robots?|"
                      r"extrusions?|arduino|raspberry|pcbs?|nema|vesa)\b")
# In wood or sheet a machine thread is right only when the nut or insert is there, so nothing but these words may follow
# the screw: "0 nuts", "the nut removed" and whatever else is not known here is not a nut that holds.
_MATED = set("for into in to on with and plus using use a an the some of threaded brass steel hex hexagonal lock locking tee t wing square "
             "heat set press fit existing installed fitted my our this that please thanks long thick mm "
             "shelf shelves table tabletop top desk bench board boards panel block frame door drawer cabinet box beam post leg piece".split())


def _has_mate(after: str) -> bool:
    if not _MATE.search(after) or _MISSING.search(after):
        return False
    rest = after
    for _, pattern in _INTO:
        rest = pattern.sub(" ", rest)
    return all(w in _MATED or _MATE.fullmatch(w) or (_SIZE.match(w) and not re.match(r"^[#m]?0+(?:\D|$)", w))
               for w in re.findall(r"[^\s,.!?;()-]+", rest))


# What may stand before "screw" when the screw is the thing asked for. Not "set", "lead", "thumb" or "grub": a hex
# bolt is none of those, so they stay refused. Not a verb either: "add screws" is about the open part.
_SCREW_WORDS = set("machine hex hexagonal hexagon hex-head cap socket allen pan button flat countersunk round head "
                   "metric threaded steel stainless brass aluminium aluminum plastic nylon small little big large long short "
                   "simple basic normal regular standard new unc unf coarse fine of few couple "
                   "a an".split())


def screw_asked_for(t: str) -> str | None:
    """"machine" when the thing asked for is a screw FORGE can make as its hex bolt ("a screw", "some M4
    screws", "a screw for my bracket"), the kind ("wood", "drywall") when it cuts its own thread in the
    material, "unclear" when what it goes into is not said ("a screw to hang a picture"), None when no screw is
    asked for ("a plate with screw holes", "a lid with screws", "add screws")."""
    thing, after, _ = _asked_for(t, some=True)
    words = _TAIL.sub("", thing).split()
    after = thing[len(_TAIL.sub("", thing)):] + after
    while words and _SIZE.match(words[-1]):
        words.pop()
    head = " ".join(words)
    if not re.search(r"\b(?:screw|bolt)s?$", head):
        return None
    m = _OWN_THREAD.search(head)
    into = next((kind for kind, words_ in _INTO if words_.search(t)), None)
    mate = _has_mate(after) if into else bool(_MATE.search(after) and not _MISSING.search(after))
    if into and not m and not mate and words[-1].startswith("screw"):
        return into  # whatever else it is called: "a nut-free screw for pine"
    before = head[:m.start()].split() if m else words[:-1]
    if not all(_SIZE.match(w) or w in _SCREW_WORDS or re.match(r"^[#\d]", w) for w in before):
        return None
    if m:
        return re.sub(r"\s+", " ", m.group(1))
    if not words[-1].startswith("screw"):
        return None  # "bolt" is the part's own name
    if mate or not after.strip() or (_THREADED.search(after) and not _MISSING.search(after)):
        return "machine"
    if re.search(r"\bthreaded\s+rods?\b", after):  # a rod takes a nut
        return UNCLEAR
    part = any(re.search(rf"\b{re.escape(k)}s?\b", after) for tpl in TEMPLATES.values() for k in tpl.keywords)
    to = re.search(r"\b(?:for|to|into|onto|in|on|through|that|which)\s", after)
    return "machine" if part or not to or _MACHINE.search(after) or _of_material(after) else UNCLEAR


def _of_material(after: str) -> bool:
    """"in steel", "in black PLA": what it is made of, not where it goes."""
    from .ai import _COLOURS, MATERIAL_WORDS

    return bool(re.match(rf"^\s*(?:made\s+(?:of|from|in)|in|out\s+of)\s+(?:(?:{_COLOURS})\b\s*)*(?:{'|'.join(map(re.escape, MATERIAL_WORDS))}|{_COLOURS})\b", after))


def fastener_named(t: str) -> str:
    """The words that say which fastener is asked for: "a screw for an M4 nut" is the screw, so its kind is not
    looked for in what it goes with. The whole request when the thing named is none of them."""
    thing = _TAIL.sub("", _asked_for(t, some=True)[0])
    return thing if re.search(r"\b(?:nuts?|bolts?|screws?|studs?|threaded rods?|all[\s-]?threads?)\b", thing) else t


def which_thread(part_open: bool) -> str:
    return ("Does the screw go into a nut or a threaded hole, or straight into the material? FORGE makes hex bolts with a machine "
            "thread, for a nut or a threaded hole: for one of those, say “an M4 bolt 20 mm long”. It doesn't make screws that cut "
            f"their own thread in wood, sheet metal or plasterboard. Nothing was {'changed' if part_open else 'built'}.")


def not_a_machine_screw(kind: str, part_open: bool) -> str:
    return (f"FORGE's bolts have machine threads, for a nut or a threaded hole. It doesn't make {kind} screws, so nothing was "
            f"{'changed' if part_open else 'built'}.")


def _words_of(tid: str) -> str:
    """The names of the part type's own sizes and options: "base plate" on a gear pair. A "bolt circle" or
    "bolt hole" is a place for a bolt, so it does not make a bolt a detail of a wheel."""
    text = " | ".join(" | ".join([p.name.replace("_", " "), p.label, *map(str, p.options), *p.aliases])
                      for p in TEMPLATES[tid].params).lower().replace("_", " ")
    return re.sub(r"\b(?:bolt (?:circle|pattern|hole)|screw (?:hole|size|bosse?))s?\b", " ", text)


def _asked_for(t: str, some: bool = False) -> tuple[str, str, bool]:
    """(thing asked for, what follows it, introduced by "a", "an", "another", "one" or "new"). "The", "my" and,
    unless `some`, "some" name things that are already there: nothing is asked for."""
    from .ai import _BOUND, _LEAD

    t = _POLITE.sub("", t) + " "
    rest = t[_OPENER.match(t).end():]
    lead = _LEAD.match(rest)
    words = lead.group(0).split()
    article = bool(words) and words[-1] in ("a", "an")
    if words and words[-1] in (("the", "my") if some else ("the", "my", "some")):
        return "", "", False  # "the bracket": one that is already there
    rest = rest[lead.end():]
    more = _ARTICLE.match(rest)
    if more:
        article, rest = True, rest[more.end():]
    m = _BOUND.search(rest)
    return (rest[:m.start()], rest[m.start():], article) if m else (rest.strip(), "", article)


def _kind_of_fastener(head: str) -> str | None:
    return next((k for k, w in (("hex_nut", r"nuts?"), ("threaded_rod", r"(?:threaded rod|all[\s-]?thread|stud)s?"), ("hex_bolt", r"(?:bolt|screw)s?"))
                 if re.search(rf"\b{w}$", head)), None)


def names_another_part(t: str, current: dict, pick) -> tuple[str, str] | None:
    """(how, name) when a request made while a part is open names another part, None when it doesn't.

    "new": its name is nothing the open part has ("a gear with 30 teeth" over a box, "M8 nut", "what about a hinge",
    "another bracket"). "detail": the open part uses the word for one of its own details ("a gear" on a gear pair),
    so it is read as a change first. None: anything with a change verb ("add a gear", "make it …") or no part's
    name. Whether the request is about the open part all the same is for about_the_open_part() to say."""
    from .ai import MATERIAL_WORDS

    tid_open = current["template"]
    thing, _, article = _asked_for(t)
    words = _TAIL.sub("", thing).split()
    while words and _SIZE.match(words[-1]):  # "a plate 100 x 60", "hinge 40 mm long"
        words.pop()
    tid, head = pick(t), " ".join(words)
    if not head or not tid:
        return None
    asked = pick(f" {head} ")
    if asked is None:
        return None
    again = bool(re.search(r"\b(?:another|new)\s+(?:[\w.-]+\s+){0,4}?$", t[:t.find(head)] + " ")) or words[0] in ("another", "new")
    if asked == tid_open == "threaded_fastener" and _kind_of_fastener(head) not in (None, current["params"].get("kind")):
        again = True  # "a screw" with a nut open
    if asked == tid_open and not again and not (tid == "bearing_housing" != tid_open):
        return None  # "a housing for a 608 bearing" is not the box
    if tid == tid_open and asked != tid_open:
        tid = asked  # "a screw for my nut", "a hinge between the lid and the box"
    if article and re.search(r"\bscrews?$", head):
        return "new", head  # a box has lid screws, but "a screw 20 mm long" is one screw, not a box 20 mm long
    key = next((k for tpl in (TEMPLATES[tid], TEMPLATES[asked]) for k in sorted(tpl.keywords, key=len, reverse=True)
                if re.search(rf"\b{re.escape(k)}s?$", head)), None)
    if key is None and asked == "sheet_metal_bracket" and head.endswith("bracket"):
        key = "bracket"
    if key is None or (not article and not re.search(rf"\b{re.escape(key)}$", head)):
        return None  # "a NEMA 17 pattern", "a gear hub", "four standoffs": the last word names no one part
    if not article:
        # with no article every word has to be part of that part's name ("30 tooth helical gear", "steel M8 nut")
        tpl = TEMPLATES[tid]
        own = set(re.findall(r"[a-z0-9]+", " ".join([tpl.name, *tpl.keywords, _words_of(tid), *MATERIAL_WORDS]).lower()))
        if tid == "custom" or not all(_SIZE.match(w) or set(re.findall(r"[a-z0-9]+", w)) <= own for w in words):
            return None
    if asked == tid_open:
        return "new", key
    wall = key in ("plate", "panel") and _COMPARED.search(head)  # "a thicker plate" is said of a box's wall too
    return ("detail" if wall or names_a_detail(key, tid_open) else "new"), key


def names_a_detail(name: str, tid_open: str) -> bool:
    """A size or option of the open part, or one of the parts an assembly is made of ("a pulley" on a belt drive)."""
    tpl = TEMPLATES[tid_open]
    words = _words_of(tid_open) + (" | ".join(("", *tpl.keywords)) if "(assembly)" in tpl.name else "")
    return bool(re.search(rf"\b{re.escape(name)}s?\b", words))


def part_name_in(t: str, tid: str) -> str:
    """The word of the request that named this part type."""
    return next((k for k in sorted(TEMPLATES[tid].keywords, key=len, reverse=True) if re.search(rf"\b{re.escape(k)}s?\b", t)),
                "screw" if tid == "threaded_fastener" and re.search(r"\bscrews?\b", t) else TEMPLATES[tid].name)


def _one(word: str) -> str:
    return word.removesuffix("s") if len(word) > 3 else word


def _own_words(tid: str) -> set[str]:
    """Words of the part type's name, keywords, sizes and options, as single words, singular."""
    text = " ".join([TEMPLATES[tid].name, *TEMPLATES[tid].keywords, _words_of(tid)]).lower()
    own = {_one(w) for w in re.findall(r"[a-z0-9]+", text) if w not in _PLACES}
    if tid == "threaded_fastener":
        own |= {_one(w) for w in _SCREW_WORDS}
    return own | {_one(w) for w in _EXTRA.get(tid, "").split()}


def describes_only_a_new_part(t: str, tid_open: str, tid: str) -> bool:
    """Whether every word of a request that names another part describes that part by itself: its name and own sizes,
    numbers, material, colour, finish, politeness. A place, "my", "the", "it", a comparison or a word without a rule
    may be about the open part, so the answer is then a question and nothing is replaced (Codex on rc24, 2026-12-15:
    lists of the words that place a part kept missing some). Asking once too often costs a sentence."""
    from .ai import _COLOURS, BOARDS, MATERIAL_WORDS, NUM_WORDS

    t = " " + _POLITE.sub("", t.lower()) + " "
    if _COMPARED.search(t):
        return False
    own, open_words = _own_words(tid), _own_words(tid_open)
    own |= {w for n in NUM_WORDS for w in n.split()} - {"of"}
    if tid == "enclosure":
        for pattern, *_ in BOARDS:
            t = re.sub(rf"\bfor\s+(?:{_A})?(?:{pattern})(?:\s+board)?(?=[\s,.])", " ", t)
    t = _LOAD.sub(" ", t)
    if tid == "threaded_fastener":  # "a screw for a threaded insert in plywood"
        t = re.sub(rf"\b(?:in|into)\s+(?:an?\s+)?(?:{_INTO[0][1].pattern})", " ", t)

    def takes(m: re.Match) -> str:
        words = [_one(w) for w in re.findall(r"[a-z]+", m.group(1))]
        # "a coupler for a motor" with a motor mount open may mean its motor; "for a 5 mm motor shaft" is any shaft
        ok = re.search(r"\d", m.group(1)) or not set(words) & open_words
        return " " + " ".join(w for w in m.group(1).split() if not re.fullmatch(
            r"(?:bearings?|belts?|shafts?|rods?|axles?|nuts?|bolts?|screws?|steppers?|motors?|pcbs?|robots?|nema|tapped|threaded|holes?|inserts?)", w)) if ok else m.group(0)
    t = _TAKES.sub(takes, t)
    again = tid != tid_open or re.search(r"\bnew\b", t)
    t = _OWN_LEG.sub(lambda m: " " if again and _one(m.group(1)) in {_one(w) for w in re.findall(r"[a-z]+", _words_of(tid))} | {"leg" if tid == "bracket" else ""}
                     else m.group(0), t)
    if tid == "gear_pair" and not {"plate"} & open_words:
        t = re.sub(r"\bon\s+a\s+base\s+plate\b", " ", t)
    if "hole" in own:  # "6 holes on a bolt circle", "a row of 6 holes 15 mm apart": how its own holes lie
        t = re.sub(r"\b(?:on|in)\s+a\s+(?:[\d.]+\s*(?:mm\s+)?)?(?:bolt\s+circle|row|line|grid|pattern)\b|\ba\s+row\s+of\b|(?<=mm)\s+apart\b", " ", t)
    look = rf"(?:(?:{_COLOURS}|dark|light|matte?|glossy|smooth|polished|brushed|anodi[sz]ed|painted|satin|textured)\s+)*(?:{'|'.join(map(re.escape, MATERIAL_WORDS))}|{_COLOURS})\b(?:\s+steel\b)?"
    t = re.sub(rf"\b(?:made\s+(?:out\s+of|of|from|in)|out\s+of|in|from)\s+{look}", " ", t)
    t = re.sub(rf"\b{look}", " ", t)
    t = re.sub(r"\bin\s+(?=(?:diameter|length|width|height|thickness|size|total)\b)", " ", t)
    t = re.sub(r"(?<=\d)\s*in\b", " ", t)
    t = re.sub(rf"\b(?:from|to|of|by|at|around|up\s+to|at\s+least|at\s+most)\s+(?=(?:an?\s+)?{_NUM})", " ", t)
    t = re.sub(r"\b(pair|couple|set)\s+of\b|\b(want|need|like)\s+to\b", " ", t)
    for w in re.findall(r"[^\s,.!?;()“”]+", re.sub(r"(?<=\d)\.(?=\d)", "·", t)):
        w = w.replace("·", ".")
        for part in ([w] if _NUMBER.match(w) or w in _PLAIN or _one(w) in own else w.split("-")):
            if part and not (_NUMBER.match(part) or part in _PLAIN or _one(part) in own):
                return False
    return True


def ask_which(name: str, open_part: str, hint: str = KEY_HINT) -> str:
    """Starts like the general "no change" reply, then asks."""
    return (f"I couldn't identify a supported change to the open {open_part}, and nothing was changed. Is the {name} meant as a "
            f"part of its own? Then say “make a new {name}” with its own sizes only (the open one is kept in Design History), or press New Design "
            f"and ask there. To change the open part, name "
            f"a size or a detail it has, e.g. “make it 20% wider”. ({hint})")


def asks_for_unknown_thing(t: str, message: str, pick) -> bool:
    """"a cup", "a hook to hang my backpack on": a thing with an article that no part type is named for, with
    words the parser has no rule for. "A 2 mm chamfer" has none, and "make it red" asks for no thing."""
    from .ai import unknown_words

    thing, after, article = _asked_for(t)
    return bool(article and thing and not _COMPARED.search(thing) and not _PLACED.search(thing + " " + after)
                and pick(f" {thing} ") is None and unknown_words(message))


def ambiguous_subject(text: str) -> bool:
    """A verb, a compound noun or the object being held can look like a stock part."""
    return bool(re.search(
        r"\b(?:bolt|screw)\s+(?:an?|the|my)\s+.+?\s+(?:to|onto|into)\b|"
        r"\b(?:clothes?\s*peg|(?:pencil|hard|carrying|phone|protective)\s+case|"
        r"case\s+(?:for|around)\s+(?:my\s+)?(?:airpods?|phone|earbuds?)|"
        r"(?:tube|pipe)\s+clamp|"
        r"(?:strap|clamp|clip)\b.*\b(?:tube|pipe)|hinge pin|closet rod|hinge\b.*\b(?:only|just) (?:one|a single) (?:side|leaf|half)|"
        r"(?:box|enclosure)\b.*\bopen (?:on |at )?(?:the )?(?:back|side)|(?:long|coupling) nut\b.*\b(?:join|connect|rod)|"
        r"(?:rope|string|cord)\s+pulley|pulley\s+for\s+(?:string|rope)|[uv][ -]groove\s+for\b.*cord)\b", text))


def unsupported_shape(t: str, open_template: str | None = None) -> tuple[str, str] | None:
    """Match a shape or mechanism before a component noun wins template scoring."""
    if open_template == "sheet_metal_bracket" or re.search(r"\b(?:sheet[ -]metal|bent|folded|flanges|channel)\b", t):
        t = re.sub(r"\b[uz][ -](?:shaped[ -])?bracket\b", "bracket", t)
    if re.search(r"\bcoupl(?:er|ing)\b", t):          # a clamp coupler is split: its clamp slot is a parameter of the part
        t = re.sub(r"\b(?:split|slit)\b", "clamp slot", t)
    if re.search(r"\b(?:snap[ -]?(?:fit|clip)|cantilever)\b", t):
        t = re.sub(r"\b(?:clip|hook)\b", "", t)
    for pattern, nearest in (
        (r"(?:bevel|rack|worm|planetary|herringbone|internal) (?:spur )?gears?|gear rack|bevel pinion", "spur_gear"),
        (r"(?:padlock|ratchet|music box|tape measure|bench vise|drawer slide|conveyor|pump|steam engine)", "custom"),
        (r"gearbox(?=.*\b(?:crank|case|housing)\b)", "gear_pair"),
        (r"(?:[tuzsj][ -](?:shaped[ -])?(?:flat |joining |angle )*(?:plate|brac?c?ke?t|hook|drawer pull)|forked|wall hook)", "bracket"),
        (r"(?:split|slit)(?=.*\b(?:collar|ring|bush(?:ing)?|sleeve|clamp)\b)|(?:ring|collar)\b.*?\bslit", "tube"),
        (r"(?:star|scalloped|lobed|pointer|wing)[ -]?(?:knob|nut|washer|wheel)|handwheel", "round"),
        (r"(?:scalloped|serrated|wavy|crescent|heart[ -]shaped|star[ -]shaped|lobed|zig-?zag)(?: (?:edged?|edges))?(?= (?:\w+ ){0,2}(?:plate|bracket|disc|disk|washer|ring|flange|block|rod|bar|spacer)\b)", "round"),
        (r"(?:round|circular|cylindrical|tubular) (?:pot|tin|jar|container|case|box)(?= (?:[\w.]+ ){0,9}(?:lid|cap|cover))", "enclosure"),
        (r"t[ -]?slots?|dovetail(?:s|ed)?|keyhole(?: slots?)?", "mounting_plate"),
        (r"(?:wall|floor|ceiling) flange|(?:closet|curtain|towel|shower) rod (?:socket|holder|support|bracket)", "bracket"),
        (r"(?:shaped like|in the shape of)(?: an?)? [tuzsjvyh]\b(?: shape)?", "bracket"),
        (r"(?:standoff|spacer|hub)\b[^.,;]*?\bflange\b|\bflange\b[^.,;]*?\b(?:standoff|spacer)", "standoff"),
        (r"(?:flanged? (?:hex )?(?:nut|bolt)|nut\b.*?\bflange)", "threaded_fastener"),
        (r"(?:shelf\s+(?:peg|pin)|pegs?\b.*?\bshelf|shelf\b.*?\bpin)", "round"),
        (r"(?:cable|cord|wire) (?:retaining )?clip|clip\b.*?\b(?:cable|cord|wire)", "snap_fit"),
        (r"(?:flat belt|(?:rope|string|cord) pulley|pulley\b.*?\b(?:rope|string|cord))", "timing_pulley"),
        (r"(?:one|single) leaf\b.*?\bhinge", "hinge"),
        (r"test tube|saddle clamp|grab handle|leg assembly|ball bearing with both races", "custom"),
    ):
        hit = re.search(rf"\b(?:{pattern})\b", t)
        if hit:
            return hit[0], nearest
    return None


# Check the whole request before trying individual alternatives. A word inside a
# compound ("hamster wheel") is not a request for the corresponding machine part.
WEAPON = re.compile(r"\b(?:weapons?|(?:hand|shot|machine|toy|air|bb)?guns?|pistols?|rifles?|firearms?|"
                    r"revolvers?|glocks?|bullets?|bombs?|grenades?|crossbows?|swords?|daggers?|"
                    r"catapults?|trebuchets?|(?:combat|throwing|switchblade) (?:knives|knife)|"
                    r"lightsabers?|ak[ -]?47|ar[ -]?15)\b", re.I)
_COMPOUND = re.compile(
    r"\b(?:(?:steering|ferris|hamster|exercise|prize|potter'?s?) wheel|"
    r"(?:licen[cs]e|number|vanity) plate|"
    r"(?:cereal|lunch|music|pizza|shoe|tissue|juice|chocolate|jack in the) ?box(?:es)?|box of (?:chocolates|candy|cookies|cereal)|"
    r"gear (?:shift|stick|lever)|(?:camping|hiking|sports|fishing|gaming) gear|"
    r"(?:fishing|pirate|crochet) hook|hook for (?:fishing(?! rod)|crochet)|"
    r"(?:dog|cat|pet) collar|(?:diamond|engagement) ring|rubik'?s cube|"
    r"(?:bike|bicycle|tuning|suspension|front) fork|phone (?:stand )?case|phone charger|"
    r"case for (?:my |a |the )?phone|(?:sun|eye)?glass(?:es)? case|(?:hair|binder) ?clip|(?:air ?pods?|iphone|ipad|galaxy|pixel|kindle|laptop)(?: (?:\d+|pro|max|plus|mini|ultra))* case|knife block|(?:butcher|chopping|cutting) (?:block|board)|(?:butter|kitchen|table) knife)s?\b", re.I)
_INFO = re.compile(r"^(?:what (?:is|are|can|does)|how (?:much|does|do|can)|why |where |are you |"
                   r"is (?:it|this) |do i need |can you make anything\b)", re.I)
_UNCLEAR = re.compile(r"^(?:idk|dunno|man|surprise|whatever|anything|something|smth|it|this|that|bit|thing|"
                      r"gift|fix|do|tell|bro|help|hello|hi|mach|qwerty\w*|asdf\w*|zxcv\w*|"
                      r"[bcdfghjklmnpqrstvwxyz]{5,})\b", re.I)


def _no_subject(raw: str) -> bool:
    return bool(not any(c.isalpha() for c in raw) or _UNCLEAR.match(raw) or raw.startswith(("¿", "¡"))
                or re.search(r"\b(?:fuck\w*|shit\w*|asshole|bitch|damn)\b", raw, re.I))


def opening_reply(message, current):
    """Questions about the site and unsafe subjects must not trigger a keyword build."""
    from .reading import _question
    t = message.strip().lower()
    # Tools and stationery have other meanings. A hook's payload is also
    # distinct from the requested object. Keep scanning subsequent choices.
    subject = re.sub(r"\b(?:nail[ -]?guns?|bullet[ -]journals?)\b", "item", t)
    subject = re.sub(r"\b(hook|holder|stand|rack) (?:for|to hold|to hang) (?:my |a |the )?(?:toy |replica )?"
                     rf"(?:{WEAPON.pattern})", r"\1", subject)
    if WEAPON.search(subject):
        return _question("FORGE can't make weapons or weapon parts.", [], action="unsupported")
    if current is None and re.fullmatch(r"nail[ -]?guns?[.!?]*", _FILLER.sub("", t)):
        return unavailable("FORGE can't make a complete nail gun.")
    if current is None and _INFO.match(t):
        if re.search(r"\b(?:ai|key)\b", t):
            return _question("This reader uses fixed rules. You can use it without an AI key. What would you like to make?", [])
        if re.search(r"\b(?:free|cost|much)\b", t):
            return _question("This reader can't quote prices. What would you like to design?", [])
        return _question("Describe one part, like a phone stand or a shelf bracket. What would you like to make?", [])


def unavailable(reason):
    from .reading import _question
    return _question(reason + " " + QUESTION, [], action="unsupported", hint=True)


def no_choice():
    return unavailable("I couldn't make any of those options.")


def unavailable_subject(message):
    t = " ".join(message.lower().split())
    subject = re.split(r"\b(?:with|under|on|(?:to|that|which) (?:fit|hold|hang|keep|store|carry|charge)s?|holding|(?<!case )for(?! fishing| crochet))\b", t, maxsplit=1)[0]
    compound = _COMPOUND.search(subject)
    if compound:
        reply = unavailable(f"FORGE can't make “{compound[0]}”.")
        # Preserve the shape reader's simpler option for a mechanism like a music box.
        shape = unsupported_shape(compound[0])
        if shape and shape[1] in TEMPLATES:
            button = next(b for b in reply.help["catalogue"] if b["id"] == shape[1])
            reply.help["jobs"].insert(0, {"id": "alternative", "label": "Start with a simpler part", "parts": [button]})
        return reply
    if re.search(r"\bshaped like (?!an? |the )\w+", t):
        return unavailable("FORGE can't make that shape.")


def finish_reply(message, result):
    """Separate a named, unavailable object from a request that still needs a subject."""
    if result.spec or result.errors or not result.help:
        return result
    from .reading import _question
    reason = result.help["reason"]
    if reason.startswith(("FORGE can't make “", "That didn't name")):
        raw = _FILLER.sub("", message.strip()).strip()
        if _no_subject(raw):
            reason = "That didn't name something I can identify. Try a phone stand or a wall hook."
            if _BY_PHOTO.search(message):
                reason = "I can't take sizes from a photo. Please measure the space and type the sizes."
            return _question(reason + " What would you like to make?", [], hint=True)
        if not named_thing(message):
            reason = "FORGE can't make that design."
        return unavailable(reason)
    return result
