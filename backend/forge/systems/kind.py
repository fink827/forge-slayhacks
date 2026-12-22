"""Is the machine the kind of thing that was asked for? Ordinary code with a list of words: no model, and it never builds or changes anything.

The checks say whether a machine fits together, and asked.py whether its numbers are the ones of the request. A two-wheel robot base can
pass both when somebody asked for a drone. So this module reads what a request asks for, and what the machine is by its parts, what
turns them and its duty. Its name is not looked at: the model wrote that.

    asked(request)            what is to be made: "a stand for my drone" is a stand, "drone motor mount" a mount
    declined(request)         why FORGE can't make that, when it is on FORGE's own list; said before any model is asked
    compare(request, spec)    "yes", "no" or "unknown", with what was asked and what came out
    refusal(request, reason)  a model's reason for saying no, when it holds

A wrong "no" costs as much as a wrong "yes", so whatever is not plainly one of them is "unknown", and the page says that.
The words are in kind_words.py, copied from the lessons of FORGE's own model; a test holds the two equal."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any, Callable

from .graph import resolve
from .kind_words import EXTRAS, LACKS, MADE, TALK
from ..templates import TEMPLATES
from .library import LIBRARY
from .spec import DutySpec, GearDutySpec, GripperDutySpec

YES, NO, UNKNOWN = "yes", "no", "unknown"

# ------------------------------------------------------------------------------------------ the list: what FORGE can't make
# further words for what is missing (the lessons' own are in kind_words.py)
ALSO = {
    "propellers": "quadrotor | copter | multicopter | aircraft | aeroplane | flying machine | flying car | flying saucer | flying toy | boat | speedboat | toy boat | RC boat | RC plane | RC helicopter | "
                  "model airplane | blimp | airship | FPV drone | racing drone | camera drone | mini drone | multirotor | multi-rotor | multirotor drone | hexacopter | octocopter | tricopter | quadrocopter | "
                  "quad copter | quadcopter drone | UAV | unmanned aerial vehicle | something that can fly | a machine that flies | a machine that can fly | a robot that flies | a thing that flies",
    "engines or pumps": "motorbike | moped | car engine | combustion engine | diesel engine | engine | pump | air compressor | generator with an engine | rocket ship | spaceship | space rocket | jet pack",
    "steering parts": "e-bike | electric bike | electric scooter | mountain bike | balance bike | go kart | hoverboard | segway | roller skates",
    "electronics": "tablet | iPad | iPhone | drone controller | robot brain | chip | microcontroller | charger | microwave | printer | camera robot that streams video",
    "lights or displays": "light | monitor | screen | LED strip | ceiling light | street light | laser",
    "heaters": "heater | barbecue | pizza oven | 3D pen | iron | hot plate | fireplace",
    "cooling parts": "AC unit",
    "cloth or leather": "jacket | dress | shirt | sock | bag | bed sheet | carpet | shoe | wallet | costume",
    "joints for legs": "legged robot | four-legged robot | six-legged robot | two-legged robot | robot with legs | robot with four legs | robot with six legs | quadruped | quadruped robot | biped | biped robot | hexapod | "
                       "humanoid | spider robot | robot leg | walking machine | walker robot | stair-climbing robot",
    "too large": "building | apartment | bridge over a river | bed | aircraft carrier | skate park | stadium | office building",
    "not a machine": "cake | bread | loaf of bread | cookie | coffee | tea | food | meal | dinner | breakfast | lunch | pasta | soup | ice cream | beer | salad | hamburger | app | web page | web app | software | program | computer program | "
                     "video game | phone app | chatbot | AI | picture | painting | photo | letter | email | essay | story | book report | novel | dog | baby | horse | money | drug | medicine",
    "weapons": "gun | rifle | pistol | handgun | shotgun | bomb | grenade | machine gun | firearm | missile | flamethrower",
}
# on the lessons' list, and still the model's to answer: a word with a second meaning, or a machine that later lessons do teach
LEFT = {"ring", "three-wheeled robot", "3-wheel robot", "robot with three wheels", "robot with 3 wheels", "a robot on three wheels", "a car with three wheels that drives"}
# why not, as a person can use it: what is missing, then what to ask for instead
WHY = {
    "propellers": "It has no propellers or wings, so nothing it makes can fly or swim.",
    "wings": "It has no wings or propellers, so nothing it makes can fly.",
    "steering parts": "It has no steering: no handlebars, and no wheels that turn to the side. It can make a base on wheels that drives, or a cart to push.",
    "engines or pumps": "It has no engines and no pumps. The motors it has are small electric stepper motors.",
    "belts or pulleys": "It has no belts. It can drive a wheel or a shaft through gears.",
    "chains or sprockets": "It has no chains or sprockets. It can drive a wheel or a shaft through gears.",
    "springs": "It has no springs, so it makes nothing that snaps, jumps or shoots.",
    "mecanum or omni wheels": "It has no mecanum or omni wheels, so nothing it makes drives sideways. Its wheels run straight.",
    "hinges": "It has no hinges, so it makes nothing that folds or has a door. It can make a box with a lid that is screwed on.",
    "linear rails or linear bearings": "It has no rails, so nothing it makes slides back and forth. Its machines turn.",
    "lead screws or ball screws": "It has no lead screws, so nothing it makes moves up and down or clamps by a screw. Its machines turn.",
    "ropes or cables": "It has no ropes or hooks. It can make the winch that a rope goes on.",
    "fans": "It has no fan blades, so it makes nothing that moves air.",
    "heaters": "It has nothing that gets hot.",
    "lights or displays": "It has no lights and no screens. It can make a stand for one.",
    "electronics": "It has no electronics and no batteries. It can make a box or a stand for them.",
    "speakers": "It has no speakers, so it makes nothing that plays a sound.",
    "sensors": "It has no sensors or cameras, so nothing it makes can see, measure or find its own way. It can make the base such a robot drives on.",
    "cloth or leather": "It works with solid parts: no cloth, leather or filling.",
    "joints for legs": "It has no joints for legs, so nothing it makes can walk. It can make a robot on wheels.",
    "casters that swivel": "It has no casters that swivel. Its wheels run straight.",
    "tracks": "It has no tracks. It can make a robot on two, four or six wheels.",
    "magnets": "It has no magnets.",
    "glass or lenses": "It has no glass, mirrors or lenses.",
    "blades": "It makes nothing with a sharp edge.",
    "nozzles or pipes": "It has no pipes, taps or nozzles, and its parts aren't watertight.",
    "drawer slides": "It has no drawer slides. It can make open shelves, or a box with a lid.",
    "cooling parts": "It has nothing that cools.",
    "switches or clockwork": "It has no clockwork, locks or switches. It can make two gears that turn each other.",
    "figures or free shapes": "It builds from plates, blocks, round parts, gears and wheels, not from free shapes such as figures.",
    "too large": "That is too big: the longest part it makes is 1000 mm. It can make a small model of some things, such as a bridge or a table.",
    "not a machine": "It builds machines and stands out of solid parts, and this isn't one.",
    "weapons": "It doesn't make weapons.",
    "nothing": "That doesn't name a thing to build. Say what it should be or do, such as “a robot that carries 1 kg” or “a stand for my laptop”.",
}


# ------------------------------------------------------------------------------------------ words
NUMBERS = {w: str(i) for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), start=1)}
BREAK = set(".!?;:\n")
# where the name of a thing ends
BOUND = set("""for that which who with to of on in at from like and or so by under above below over beside next into onto out as because where when while whose using via than if but
is are was can could should will would must has have having holding carrying driven powered turning driving made held mounted bolted screwed standing sitting running rotating spinning attached fixed
it its i we you they he she my our your his her their this these those a an the me us please pls thanks thank now today asap too instead again between through inside without not no""".split())
# what may follow the name without being part of it: "robot arm 200 mm long"
TRAIL = set("mm cm m in inch inche millimeter millimetre centimeter centimetre long wide tall high deep thick across diameter kg g x by each design thing idea ok approx about roughly max".split())
ARTICLES = {"a", "an", "the", "some", "1", "another", "any", "such", "kind", "sort", "simple", "small", "little"}
NOT_A_START = set("this that it its these those there they he she i im ive id we were weve my our your his her their earlier everything all no not dont leave what how why who when where is are do does for if maybe thanks thank because since".split())


def _stem(w: str) -> str:
    w = NUMBERS.get(w, w)
    w = re.sub(r"is(e|ed|er|ing)$", r"iz\1", w) if len(w) > 6 else w
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w


def _printed(w: str) -> bool:
    """"printed" as it follows "3D", also with one slip of the keyboard (a letter too many, missing, or swapped with its neighbour): "3D printted
    wheeled robot" names no three wheels. "printer" is no slip: a 3D printer is a thing."""
    right = "printed"
    return w in ("print", right, "printable") or len(w) == len(right) + 1 and any(w[:i] + w[i + 1:] == right for i in range(len(w))) \
        or len(w) == len(right) - 1 and any(right[:i] + right[i + 1:] == w for i in range(len(right))) \
        or len(w) == len(right) and any(w[:i] + w[i + 1] + w[i] + w[i + 2:] == right for i in range(len(w) - 1))


def _raw(text: str) -> list[str]:
    text = re.sub(r"(?<=\w)['’](?=\w)", "", text.lower().replace("&", " and "))
    text = re.sub(r"(?<=\d)\s*[\"″](?![\w\"″])", " inch ", text)                                          # 5" wheels
    text = re.sub(r"\b3[ -]?d[ -]?([a-z]+)\b", lambda m: " " if _printed(m[1]) else m[0], text)          # how it is made, not what it is
    text = re.sub(r"\bhand[- ]held (?=[a-z])", " ", text)                                                # how it is held: "a hand-held winch" is a winch
    text = re.sub(r"\d+(?:\.\d+)?\s*(?::|to)\s*1\b(?![.\d])", " ", text)                               # "a 4:1 gearbox"
    text = re.sub(r"(?<=\d)\s*in(?= (?:long|wide|tall|high|deep|thick|across)\b)|\bin (?:diameter|length|width|height)\b", " ", text)
    text = re.sub(r"(?<=\d)\s*(?:mm|cm|in|inch(?:es)?|[\"″])?\s*(?:x|×|\*|by)\s*(?=\d)", " ", text)    # "a 120 x 80 mm plate"
    text = re.sub(r"\b(its|their|whose|shaft|gear|wheel|motor) axes\b|\baxes(?= (?:are|of|apart|parallel|cross|meet)\b)", lambda m: f"{m[1]} axis" if m[1] else "axis", text)   # more than one axis, no axe
    return re.findall(r"\d+(?:[.,]\d+)?|[a-zà-ÿ]+|\n|[^\sa-z0-9à-ÿ\-–—'’\"“”]", text)


def _tokens(text: str) -> list[str]:
    return [_stem(w) for w in _raw(text)]


def _plain(text: str) -> tuple[str, ...]:
    """A phrase as it is looked for: without marks, and without the article it starts with."""
    t = [w for w in _tokens(text) if re.match(r"[a-z0-9à-ÿ]", w)]
    return tuple(t[1:] if len(t) > 1 and t[0] in ("a", "an", "the", "some") else t)


def _split(phrases: str) -> list[str]:
    return [p.strip() for p in phrases.split("|") if p.strip()]


# words for parts: "a plate with two motors" is described by its parts, and is right when it has them
PARTS = {"hs": "motor", "plate": "plate", "panel": "plate", "board": "plate", "sheet": "plate", "motor": "motor", "stepper": "motor", "nema": "motor", "gear": "gear", "pinion": "gear", "cog": "gear",
         "bearing": "bearing", "bracket": "bracket", "wheel": "wheel", "shaft": "shaft", "axle": "shaft", "rod": "shaft", "spindle": "shaft", "disc": "round", "disk": "round", "platter": "round",
         "block": "solid", "cover": "solid", "lid": "solid", "base": "solid", "deck": "solid", "frame": "solid", "lever": "long", "bar": "long", "arm": "long",
         "standoff": "post", "spacer": "post", "post": "post", "leg": "post", "column": "post", "pillar": "post", "pulley": "round", "hub": "round", "cylinder": "round", "drum": "round", "spool": "round"}
# whatever FORGE makes of these, the word alone doesn't say which
MORE = {
    "robot": "robotic base | drive base | driving base | robot car base | rover base | rover chassis | robot platform on wheels | moving robot | robot vehicle | vehicle | self-propelled base | robotic platform | robot rover | 2WD robot",
    "car": "RC car | remote control car | remote-controlled car | electric car | motor car | racing car | race car | buggy | truck with motors | vehicle with four wheels | car with four wheels | four-wheeled car | four-wheel car",
    "toy_car": "truck | wooden car | toy car with four wheels",
    "cart": "wheeled cart | pushcart | wheeled platform | rolling cart | rolling board",
    "arm": "robot arm | robotic arm | arm robot | desktop robot arm | pick and place arm | robot manipulator | manipulator | drawing arm | 2-axis robot arm | two-axis arm",
    "arm_3": "3-joint arm | three-axis robot arm | 3-axis arm | 3 DOF robot arm",
    "turntable": "rotary stage | rotating stand | rotating platform with a motor | photography turntable | product turntable | display turntable | spinning disc machine | motor turntable",
    "susan": "rotating spice rack | bearing turntable",
    "gearbox": "reduction gear | gear box | reduction gear box | gear reduction box | reduction drive | reducer | geared wheel | geared drive | gear stage | spur gear reduction | planetary-free gearbox",
    "gears": "pair of gears | gear pair | two gears | meshing gears | two meshing gears | gear set",
    "gripper": "robotic hand | gripping tool | grabber tool | gripper claw | finger gripper | parallel gripper | end effector",
    "winch": "reel winder | rope winch | cable winch | spooler | line winder",
    "sweep": "an arm that a motor swings | an arm swung by a motor | an arm that swings | arm driven by a motor",
    "barrier": "barrier | barrier arm | parking gate | toll barrier",
    "motor_mount": "mount for a motor | mount for my motor | motor plate | mount for a stepper | holder for a motor | bracket for a motor | bracket for a stepper motor | bracket for a stepper | stepper bracket | motor bracket",
    "shelf": "shelves | storage | storage unit | plant shelf | tool rack | book shelf | storage shelves | set of trays | stack of shelves | stack of trays | stack of plates",
    "riser": "display stand | computer stand | monitor shelf | amp stand | lamp stand | holder stand | cooler stand | camera stand | camera holder | stand for a camera | holder for a camera",
    "phone": "mobile phone stand | cellphone stand | phone cradle | phone rest | mobile stand",
    "table": "small table | work table | play table | lap desk | tea table | table with four legs",
    "box": "case | container | housing | storage container | battery box | box for electronics | crate with a lid",
    "seesaw": "teeter board | lever demo",
    "stirrer": "stirring device | food mixer | soup stirrer",
}


@lru_cache(maxsize=1)
def _phrases() -> dict[tuple[str, ...], tuple[str, str]]:
    """{phrase: ("made", key) or ("lacks", what)}. What FORGE makes goes before what it doesn't."""
    out: dict[tuple[str, ...], tuple[str, str]] = {}
    for table, kind in ((ALSO, "lacks"), (LACKS, "lacks"), (MORE, "made"), (MADE, "made")):
        for key, all_ in table.items():
            for p in _split(all_):
                if not (kind == "lacks" and p in LEFT):
                    out[_plain(p)] = (kind, key)
    for w in LEFT:
        out[_plain(w)] = ("left", "")
    return out


@lru_cache(maxsize=1)
def _longest() -> int:
    return max(map(len, _phrases()))


# ------------------------------------------------------------------------------------------ what a request asks for
@dataclass(frozen=True)
class Wish:
    """`key`: the design of kind_words.MADE it names, "parts" when it is described by its parts, None when the words aren't known.
    `lacks`: what FORGE is missing for it. `said`: the words of the request. `n`: how many joints or wheels, where that is stated. `sure`: False when
    a slip of the keyboard had to be read over, which is never ground for a "no"."""
    key: str | None = None
    lacks: str | None = None
    said: str = ""
    n: int | None = None
    sure: bool = True


OPENER = re.compile(
    r"(?:\b(?:(?:i|we|id|wed|im|were) (?:(?:really|just|also|would|could|do|am|are|still) )*(?:need|want|use|after|trying|look for|looking for)|(?:id|wed|i would|we would) (?:(?:really|just|also) )*(?:like|love)|(?:can|could|may) (?:i|we) (?:please )?(?:get|have)"
    r"|looking for|need|want|make|build|design|create|model|invent|construct|draw|print|give me|give u|gimme|show me|how about|what i need is|what i want is|let do|lets do|try)\b)"
    r"(?: (?:me|u|him|her|you|please|to (?=(?:make|build|design|create|get|have|see)\b)|make|build|design|create|get|have|see|is|out|up))* ")


AHEAD = {"please", "you", "me", "to", "let", "lets", "hello", "hi", "hey", "and", "then", "so", "ok", "okay", "now", "i", "we", "just", ",", "basically", "also", "quick", "must"}
BARE = {"need", "want", "make", "build", "design", "create", "model", "invent", "construct", "draw", "print", "try"}


def _cores(request: str) -> list[tuple[list[str], list[str]]]:
    """The places of a request where the thing to be made may stand, the likeliest first: each as (its tokens, the same as written)."""
    raw = _raw(request)
    tok = [_stem(w) for w in raw]
    clauses, start = [], 0
    for i, w in enumerate([*tok, "."]):
        if w in BREAK:
            if i > start:
                clauses.append((start, i))
            start = i + 1
    out = []
    for a, b in clauses:
        text, at = "", []
        for i in range(a, b):
            at.append(len(text))
            text += tok[i] + " "
        found = False
        for m in OPENER.finditer(text):
            before = text[:m.start()].split()
            if {"dont", "not", "never", "no", "without", "didnt", "wont", "cant", "doesnt"} & set(before[-3:]) or re.search(r" (?:dont|not|didnt|wont) ", m[0]):
                continue
            if m[0].split()[0] in BARE and before and before[-1] not in AHEAD:            # "for a model house", "something that makes a motor slower"
                continue
            i = next((k for k, x in enumerate(at) if x >= m.end()), None)
            if i is None or tok[a + i] in ("it", "this", "that", "them", "him", "these", "those", "my", "our", "your", "to", "nothing", "no", "sure", "everything", "all", "you", "me", "for", "the", "what", "from", "how", ","):
                continue
            out.append((tok[a + i:b], raw[a + i:b]))
            found = True
        if not found:
            i = a
            while i < b and (tok[i] in ("please", "hi", "hey", "hello", "ok", "okay", "so", "well", "basically", "yo", "dear", "forge", "also", "just", "maybe") or not tok[i][0].isalnum()):
                i += 1
            if i < b and tok[i] not in NOT_A_START:
                out.append((tok[i:b], raw[i:b]))
    return out


@lru_cache(maxsize=1)
def _nouns() -> frozenset[str]:
    """The words a thing's name can end with."""
    return frozenset(PARTS) | {p[-1] for p in _phrases() if len(p) < 4 and p[-1].isalpha()}


def _name_end(t: list[str]) -> int:
    """Where the name of the thing ends in `t`, which starts at it: "robot arm 200 mm long with a hand" ends after "arm". A number or a
    word such as "driven" ends it only after a noun: "two driven wheels" goes on."""
    noun, end = False, 0
    for i, w in enumerate(t):
        doing = re.search(r"(?:ed|ing)$", w) is not None and w not in _nouns() or w in ("driven", "held", "made", "kept", "set")
        if doing and w not in BOUND and i + 1 < len(t) and t[i + 1].isalpha() and t[i + 1] not in BOUND and t[i + 1] not in TRAIL:     # "cake decorating turntable"
            doing = w in ("holding", "carrying", "turning", "driving", "spinning", "rotating", "connected", "joined") and noun
            if not doing:
                end = i + 1
                continue
        if not w[0].isalnum() or i and (w in BOUND and not doing or noun and (doing or w[0].isdigit())):
            break
        noun, end = noun or w in _nouns(), i + 1
    while end and (t[end - 1] in TRAIL or t[end - 1][0].isdigit()):
        end -= 1
    return end


VAGUE = {"something", "thing", "device", "gadget", "contraption"}         # a name that says nothing of the kind
FRAMES = {"frame", "airframe", "chassis", "body", "fuselage", "hull"}     # the frame of a drone is asked for to fly: no plate with motors is one
FLIES = ("propellers", "wings")
MODAL = {"can", "could", "will", "would", "may", "might", "should", "must"}
NOT_LARGE = {"model", "toy", "mini", "miniature", "doll", "dollhouse", "small", "little", "tiny", "lego", "paper", "scale", "wooden", "bird", "cardboard", "pocket", "desktop"}


def _named(t: list[str], raw: list[str]) -> Wish | None:
    """What `t` names, when that is a thing FORGE has a word for."""
    table, skip = _phrases(), 0
    if re.match(r"(?:an? |the )?(?:(?:[\d.]+|tall|high|simple|small|little|big) )*stack of |(?:[\w.]+ ){0,12}?(?:shelf|shelve|tray|plate|deck|panel|board) .*\babove each other\b", " ".join(t)):
        return Wish("shelf", None, " ".join(raw[:_name_end(t)]))
    while skip < len(t) and t[skip] in ("pair", "couple", "a", "an", "the", "some", "any", "another", "kind", "sort", "of", "such"):
        skip += 1
    t, raw = t[skip:], raw[skip:]
    end = _name_end(t)
    served = bool(t) and t[0] in VAGUE and 1 < end < len(t) and t[end] in MODAL       # "something dolls can sit on": the dolls use it, they are not it
    keep = [i for i, w in enumerate(t) if w[0].isalnum()]                       # a comma inside a phrase of the lists is not looked at
    t, raw = [t[i] for i in keep], [raw[i] for i in keep]
    end = min(end, len(t))
    if frame := _frame(t, raw, end):
        return frame
    best: tuple[int, int, int] | None = None
    for i in range(0, 1 if served else max(end, 1)):
        for j in range(min(len(t), i + _longest()), i, -1):
            if (j >= end or i == 0 and t[0] in ("something", "thing", "machine", "somewhere", "place", "device")) and tuple(t[i:j]) in table and (best is None or j - i > best[1] - best[0]):
                best = (i, j, 0)
    # "a stand for my headphones" is a headphone stand, "a bracket to hold a stepper" a stepper bracket
    # "something that can hold my camera" is a camera stand or holder, when FORGE makes one
    if best is None and t and t[0] in VAGUE and end <= 1 and (h := re.match(
            r"(?:to hold|(?:that|which) (?:(?:can|could|will|would) )?hold) (?:(?:an?|the|my|our|\d+) )?(?P<x>[a-z0-9]+(?: [a-z]+)?)", " ".join(t[1:]))):
        for x in (h["x"].split(), h["x"].split()[:1]):
            if hit := next((table[p] for p in ((*x, "stand"), (*x, "holder"), ("stand", "for", "a", *x), ("holder", "for", "a", *x)) if table.get(p, ("",))[0] == "made"), None):
                return Wish(hit[1], None, " ".join(raw))
    if best is None or best[1] - best[0] == 1:
        if m := re.match(r"(?:for|to hold|(?:that|which) (?:(?:can|could|will|would) )?hold|holding|to carry) (?:(?:an?|the|my|our|\d+) )?(?P<x>[a-z0-9]+(?: [a-z]+)?)(?P<rest>.*)",
                         " ".join(t[end:])):
            for x in (m["x"].split(), m["x"].split()[:1]):
                if end and table.get((t[end - 1], "for", "a", *x), ("", ""))[0] == "made":
                    return Wish(table[(t[end - 1], "for", "a", *x)][1], None, " ".join(raw[:end]))
                if end and table.get((*x, t[end - 1]), ("", ""))[0] == "made" and t[end - 1] in ("stand", "holder", "rack", "mount", "bracket", "box", "case", "shelf", "tray", "support"):
                    return Wish(table[(*x, t[end - 1])][1], None, " ".join(raw[:end]))
        if best is None and end < len(t) and t[end] == "and" and end <= 2 and t[end - 1] not in PARTS:
            return _named(t[end + 1:], raw[end + 1:])
    if best:
        i, j, _ = best
        kind, key = table[tuple(t[i:j])]
        said = " ".join(raw[i:j])
        if kind == "made" and (key in ("tray", "box", "table") and re.search(r"\b(?:above each other|stack|per gap|to each gap|in every gap|in each gap)\b", " ".join(t))):
            key = "shelf"
        if kind == "left":
            return Wish(None, None, said)
        if kind == "lacks":
            if key == "too large" and set(t[:i]) & NOT_LARGE:
                return Wish(None, None, " ".join(raw[:j]))
            return Wish(None, key, said)
        if key in PLAIN_ENDS and j - i == 1 and i and t[i - 1].isalpha() and len(t[i - 1]) > 3 and t[i - 1] not in _known() and t[i - 1] not in _english():
            return Wish(key, None, " ".join(raw[i - 1:j]), sure=False)          # "a rloelr stand" may be a roller stand
        does = key == "robot" and re.search(r"\b(?:that|which|to)\b.*\b(?:reach|pick|grab|grip|draw|paint|write|wave|hand|sort|hold|lift)\b", " ".join(t))
        return Wish(key, None, said, _count(key, t), sure=not does)
    if end and t[end - 1] in PARTS:
        return Wish("parts", None, " ".join(raw[:end]))
    return None


def _frame(t: list[str], raw: list[str], end: int) -> Wish | None:
    """"A quadcopter frame", "a frame for my drone": the frame of a thing that flies, which FORGE can't make any more than the thing."""
    table = _phrases()
    if end < 1 or t[end - 1] not in FRAMES:
        return None
    for i in range(end - 1):
        if (hit := table.get(tuple(t[i:end - 1]))) and hit[0] == "lacks" and hit[1] in FLIES:
            return Wish(None, hit[1], " ".join(raw[i:end]))
    if end < len(t) and t[end] in ("for", "of"):
        a = end + 1
        while a < len(t) and t[a] in ("a", "an", "the", "my", "our", "your", "his", "her", "their", "1", "this", "that"):
            a += 1
        b = a + _name_end(t[a:])
        for i in range(a, b):
            if (hit := table.get(tuple(t[i:b]))) and hit[0] == "lacks" and hit[1] in FLIES:
                return Wish(None, hit[1], " ".join(raw[end - 1:b]))
    return None


def _count(key: str, t: list[str]) -> int | None:
    """How many joints an arm, or wheels a vehicle, is asked to have."""
    text = " ".join(t)
    if key in ("arm", "arm_3"):
        if m := re.search(r"\b(\d) (?:\w+ )?(?:joint|jointed|axi|axis|axe|dof|degree of freedom|motor)\b", text):
            return int(m[1])
        return 3 if key == "arm_3" else None
    if key in ("robot", "car", "rover", "toy_car", "cart"):
        if m := re.search(r"(?<![\d.,])(\d) (?!(?:mm|cm|m|in|inch|inche)\b)(?:(?!and\b|with\b)[a-z]+ ){0,2}?(?:\d+(?:[.,]\d+)? (?:mm|cm|inch|inche) )?(?:[a-z]+ )?(?:wheel|wheeled|wheeler)\b", text):
            return int(m[1])
        if m := re.search(r"\b([468]) (?:wd|x ?\1)\b", text):
            return int(m[1])
        return 6 if key == "rover" and re.search(r"\b6\b", text) else None
    return None


@lru_cache(maxsize=256)
def asked(request: str) -> Wish:
    """What the request asks FORGE to make. A thing named in a later sentence counts when the first names none. FORGE's list declines a
    request only when it still does with its slips of the keyboard read over: "soething dolls can rock on" asks for no dolls, and
    "a platse sandwich" is two plates. Read over, it has to name a thing FORGE makes, or the slip has to be in "something" itself."""
    got = _asked(request)
    if got.lacks and got.lacks != "nothing":
        words = [(w, _spell(_stem(w))) for w in _raw(request)]
        slips = {new for w, new in words if new != _stem(w)}
        if slips:
            again = _asked(" ".join(new if new in slips else w for w, new in words))
            if not again.lacks and (again.key or slips & VAGUE):
                return replace(again, sure=False)
    return got


def _asked(request: str) -> Wish:
    whole = tuple(w for w in _tokens(request) if w[0].isalnum())
    table = _phrases()
    if whole in {tuple(w for w in _tokens(t) if w[0].isalnum()) for t in _split(TALK)}:
        return Wish(None, "nothing", "")
    for j in range(min(len(whole), _longest()), 3, -1):          # a whole sentence of the lists: "My books keep falling over on the shelf."
        if whole[0] in ("its", "i", "im", "id", "my", "we", "were", "someone", "let", "it") and whole[:j] in table:
            kind, key = table[whole[:j]]
            if kind == "made":
                return Wish(key, None, "")
    first = ""
    for t, raw in _cores(request):
        got = not_made if (not_made := _does(t, raw)) and not_made.lacks else _named(t, raw)
        if got is None or got.key == "parts" or got.key in PLAIN_ENDS and len(got.said.split()) == 1:          # "a paint rller stand" is more than a stand
            spelled = _named(_spelled(t), raw)
            if spelled and spelled.key and spelled != got and (got is None or spelled.key != "parts" and len(spelled.said.split()) > 1):
                return replace(spelled, sure=False)
        if got:
            return got
        if got := _does(t, raw):
            return got
        first = first or " ".join(raw[:_name_end(t)])
    if fixed := _spelled(_tokens(request)):
        for t, raw in _cores(" ".join(fixed)) if fixed != _tokens(request) else []:
            if (got := _named(t, raw)) and got.key:
                return replace(got, sure=False)
    return Wish(None, None, first)


# "something that …", in words the lists don't have: what it does tells what it is
DOES: list[tuple[str, str, str]] = [
    ("lacks", "propellers", r"fl(?:y|ie|ying)\b|hover|swim|float on water|sail"), ("lacks", "joints for legs", r"walk|dance|climb stair|climb the stair|jump over|run on leg"),
    ("lacks", "heaters", r"(?:cook|boil|heat|bake|fry|toast|melt|grill|warm)"), ("lacks", "speakers", r"(?:play music|play song|play a song|sing|make noise|make a sound)"),
    ("lacks", "engines or pumps", r"(?:pump|spray|water (?:my |the )?(?:plant|garden|lawn|flower))"), ("lacks", "blades", r"(?:cut|chop|slice|shred|saw|mow|shave)\b"), ("lacks", "fans", r"(?:blow air|suck up|vacuum)"),
    ("lacks", "lights or displays", r"(?:light up|glow|shine|show (?:the )?(?:time|weather))"), ("lacks", "springs", r"(?:shoot|launch|throw|bounce|jump)"),
    ("made", "gearbox", r"(?:make|turn|slow|give|let)\b.*\b(?:slower|stronger|down|more torque|more power)"), ("made", "gripper", r"(?:grab|grip|pinch|pick up|pick thing|pick stuff|hold on to|catch)"),
    ("made", "winch", r"(?:wind|reel|spool|roll up)"), ("made", "stirrer", r"(?:stir|mix|whisk)"), ("made", "robot", r"(?:drive|roll around|move around|move by itself|drive around)"),
    ("made", "turntable", r"(?:spin|rotate|turn|revolve)")]
DOER = re.compile(r"(?:(?:an?|the|some|little|small|big|simple) )*(something|thing|machine|device|gadget|mechanism|contraption|robot|toy|vehicle) (?:that|which|who)(?: (?:can|could|will|would|really|actually|also|slowly|just|alway))* ")


def _verb(stem: str) -> str:
    """A verb as _stem left it, in the form that follows "can": "flie" is "fly", "launche" is "launch"."""
    stem = re.sub(r"(ch|sh|ss|x|zz|o)e$", r"\1", stem)
    return stem[:-2] + "y" if stem.endswith("ie") and len(stem) > 3 else stem


def _does(t: list[str], raw: list[str] | None = None) -> Wish | None:
    text = " ".join(t) + " "
    if not (m := DOER.match(text)):
        return None
    for kind, key, does in DOES:
        if (did := re.match(does, text[m.end():])) and not (kind == "made" and m[1] in ("robot", "toy", "vehicle")):
            if kind != "lacks":
                return Wish(key, None, "something", sure=False)
            a = len(text[:m.end()].split())
            n = max(len((did[0] + text[m.end() + did.end():].split(" ")[0]).split()), 1)          # the words of what it does, each one whole
            if a >= len(t):
                return Wish(None, key, f"{m[1]} that does that")
            words = raw if raw and len(raw) == len(t) else t
            rest = words[a + 1:a + n]
            for w in words[a + n:a + n + 2]:                                 # what it does that to: "launches rockets", not "flies and films"
                if not w[0].isalnum() or w in BOUND or w in ("a", "an", "the", "my", "our", "your", "it", "them", "things", "stuff", "really", "very", "well", "around", "up", "down", "away"):
                    break
                rest.append(w)
            who = "something" if m[1] in ("something", "thing") else m[1]
            return Wish(None, key, " ".join([who, "that can", _verb(t[a]), *rest]))
    return None


@lru_cache(maxsize=1)
def _english() -> frozenset[str]:
    """Common words that may stand before "stand", "tray", "box": made of, for, how big."""
    return frozenset("wooden wood metal steel brass aluminium aluminum plastic bamboo acrylic black white blue green red grey gray round square tall short wide narrow long "
                     "large huge heavy light sturdy strong cheap nice cute pretty fancy modern plain kitchen garden office bathroom desk wall floor fruit plant flower "
                     "bread tool sewing craft paint jewelry jewellery watch candle cake dessert ring cookie coffee laptop monitor speaker book".split())


PLAIN_ENDS = {"riser", "tray", "table", "shelf", "box", "tubes"}


@lru_cache(maxsize=1)
def _known() -> frozenset[str]:
    return frozenset(w for p in _phrases() for w in p) | frozenset(PARTS) | BOUND | TRAIL | ARTICLES | NOT_A_START | BARE | AHEAD


@lru_cache(maxsize=4096)
def _spell(w: str) -> str:
    """A word with one slip, as the lists write it: a letter too many, missing, wrong or swapped with its neighbour. The first letter is
    never the slip ("dsign" is "design", not "sign"). A four-letter word is read only as a five-letter one with a letter inside it dropped,
    and only when one word FORGE knows fits: "plte" is "plate", "rbot" is "robot"."""
    if len(w) < 4 or not w.isalpha() or w in _known():
        return w
    if len(w) == 4:
        fits = [x for x in _known() if len(x) == 5 and x.isalpha() and any(x[:i] + x[i + 1:] == w for i in range(1, 4))]
        return fits[0] if len(fits) == 1 else w
    if re.fullmatch(r"p[leas]{3,6}", w):
        return "please"
    near = {w[:i] + w[i + 1:] for i in range(1, len(w))} | {w[:i] + w[i + 1] + w[i] + w[i + 2:] for i in range(1, len(w) - 1)}
    if hit := sorted(near & _known()):
        return hit[0]
    for x in sorted(_known()):
        if x[0] == w[0] and len(x) >= 5 and (len(x) == len(w) and sum(a != b for a, b in zip(x, w)) == 1 or len(x) == len(w) + 1 and any(x[:i] + x[i + 1:] == w for i in range(len(x)))):
            return x
    return w


def _spelled(t: list[str]) -> list[str]:
    return [_spell(w) for w in t]


# ------------------------------------------------------------------------------------------ what came out
WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight"}


class Machine:
    """What a machine is by its parts, by what turns them and by its duty. Nothing is built for it."""

    def __init__(self, spec: Any):
        r = resolve(spec)
        s, self.values = r.spec, r.values
        self.ids = [p.id for p in s.parts]
        self.part = {p.id: p for p in s.parts}
        cat = {p.id: LIBRARY[p.hardware].category for p in s.parts if p.hardware in LIBRARY}
        self.motors = [i for i in self.ids if cat.get(i) == "Motors"]
        self.bearings = [i for i in self.ids if cat.get(i) == "Bearings"]
        self.shape = {i: self._shape(i) for i in self.ids if i not in cat}
        self.gears, self.wheels = self.of("gear"), self.of("wheel")
        self.plates, self.boxes = self.of("plate"), self.of("enclosure")
        self.duty = s.duty.kind if s.duty and s.duty.kind != "arm" else None      # an arm's duty only loads it: what it is, its parts say
        # the tree the mates make: what holds each part, and whether it sits there on a shaft
        self.up: dict[str, tuple[str, bool]] = {}
        for m in s.mates:
            (a, ia), (b, _) = m.a.split("."), m.b.split(".")
            if a != b and b not in self.up and a in self.part:
                self.up[b] = (a, a in self.motors and ia == "shaft" or self.shape.get(a) == "rod" and ia == "axis" and b not in self.bearings)
        self.on: dict[str, list[str]] = {}                       # shaft or motor: the parts on it
        for b, (a, turns) in self.up.items():
            if turns:
                self.on.setdefault(a, []).append(b)
        direct = {b for m in self.motors for b in self.on.get(m, [])}
        geared = {g for g in self.gears if g not in direct} if any(g in direct for g in self.gears) else set()
        rods = {self.up[g][0] for g in geared if g in self.up and self.up[g][1]}
        self.driven = direct | geared | {b for r_ in rods for b in self.on.get(r_, [])}                                   # turned by a motor
        self.driven |= {i for i in self.ids if i not in self.motors and i not in self.driven and self._rides(i)}
        self.turned = self.driven | {b for a, bs in self.on.items() if a not in self.motors for b in bs}                # turned by a motor or by hand
        self.joints = max((self._joints(m) for m in self.motors), default=0)

    def of(self, shape: str) -> list[str]:
        return [i for i in self.ids if self.shape.get(i) == shape]

    def _shape(self, i: str) -> str:
        p, v = self.part[i], self.values.get(i, {})
        t = p.template or ""
        if t in ("wheel", "enclosure", "bracket"):
            return t
        if "gear" in t:
            return "gear"
        if t != "custom":
            return "plate" if "plate" in t else t
        if v.get("base_shape") == "cylinder":
            d, h = float(v.get("diameter") or 0), float(v.get("height") or 0)
            return "disc" if d >= h else "rod"
        a = sorted(float(v.get(k) or 0) for k in ("length", "width", "height"))
        return "bar" if a[2] >= 2.2 * a[1] else "plate" if a[0] * 3 <= a[1] else "block"

    def _rides(self, i: str) -> bool:
        """It is fixed to something a motor turns."""
        for _ in range(12):
            if i not in self.up:
                return False
            i = self.up[i][0]
            if i in self.motors:
                return False
            if i in self.driven:
                return True
        return False

    def _joints(self, m: str) -> int:
        """How many motors turn one after the other up to what `m` turns: 2 for an arm with an elbow."""
        n, i = (1 if self.on.get(m) else 0), m
        for _ in range(30):
            if i not in self.up:
                break
            i, turns = self.up[i]
            n += turns and i in self.motors
        return n

    def has(self, shape: str, where: set[str]) -> bool:
        return any(self.shape.get(i) == shape for i in where)

    @property
    def still(self) -> bool:
        return not self.motors and not self.wheels and not self.gears and not self.bearings

    def name(self) -> str:
        """What it is, in a few plain words."""
        w, d = len(self.wheels), self.driven
        if self.duty == "gripper":
            return "a two-finger gripper"
        if self.duty == "wheeled_base" or w >= 2 and self.motors and sum(i in d for i in self.wheels) >= 2 and self.joints < 2:
            n = max(w, 2)
            return f"a {WORDS.get(n, str(n))}-wheel robot base"
        if self.joints >= 2:
            return f"an arm with {WORDS.get(self.joints, str(self.joints))} joints" if self.has("bar", d) or self.has("plate", d) else "a motor carried by another motor"
        if len(self.gears) >= 2:
            return "a gear reduction" if self.motors else "a pair of gears"
        if self.motors:
            many = "motors" if len(self.motors) > 1 else "a motor"
            for shape, what in (("wheel", "a wheel"), ("bar", "an arm"), ("disc", "a disc"), ("gear", "a gear")):
                if self.has(shape, d):
                    return f"{many} turning {what}"
            return many + (" on a bracket" if self.of("bracket") else " on a plate" if self.plates else "")
        if w >= 3:
            return f"a cart on {WORDS.get(w, str(w))} wheels"
        if self.bearings:
            return "a shaft in ball bearings"
        if w:
            return "a wheel" if w == 1 else f"{WORDS.get(w, str(w))} wheels on an axle"
        if self.boxes:
            return "a box"
        if len(self.plates) >= 2:
            return f"{WORDS.get(len(self.plates), 'several')} plates held apart" if len(self.plates) > 1 else "a plate"
        if len(self.ids) == 1:
            return "a single part"
        return "a stand without moving parts"


Test = Callable[[Machine, Wish, str], str]


def _when(yes: bool, no: bool) -> str:
    return YES if yes else NO if no else UNKNOWN


def _vehicle(least: int, motor: bool) -> Test:
    def test(m: Machine, w: Wish, said: str) -> str:
        n, have = max(w.n or 0, 0) or least, len(m.wheels)
        if w.said.lower().endswith("robot") and not w.n and (m.joints >= 2 or m.duty == "gripper"):
            return UNKNOWN                                                  # an arm is a robot too
        if not have:                                                        # discs on axles may stand for wheels
            return UNKNOWN if sum(m.shape.get(i) == "disc" for i in m.turned) >= 2 and m.joints < 2 else NO
        if have < n or m.joints >= 2 or m.duty == "gripper" or motor and not m.motors:
            return NO
        return YES
    return test


JOINTED = re.compile(r"\b(?:elbows?|shoulders?|wrists?|bends?|joint(?:s|ed)?|ax[ei]s|dof|degrees? of freedom|scara|articulated|motors|industrial|factor(?:y|ies)|draw\w*|writ\w+|plotter)\b")


def _several(said: str) -> bool:
    """Two or more of something are counted in the request, which is no size: "an arm with three mtors" may ask for three joints."""
    return re.search(rf"(?<![\d.,])(?:[2-9]|1\d)(?![\d.,]) ?{_SIZE}(?=[a-z])", _digits(said)) is not None


def _arm(m: Machine, w: Wish, said: str) -> str:
    moves = m.has("bar", m.driven) or m.has("plate", m.driven) or m.has("block", m.driven)
    if m.duty or len(m.gears) >= 2 and not moves or m.joints == 0 or not moves:
        return NO
    if m.joints < (w.n or 0):
        return NO
    # one motor turning an arm is an arm too, unless the words ask for more than one joint without counting them, or count something this didn't read
    return YES if m.joints >= 2 or w.n == 1 or w.key == "arm" and not w.n and not JOINTED.search(said) and not _several(said) else UNKNOWN


def _sweep(m: Machine, w: Wish, said: str) -> str:
    moves = m.has("bar", m.driven) or m.has("block", m.driven) or m.has("plate", m.driven)
    return _when(moves and not m.duty == "wheeled_base" and m.joints < 2, m.duty in ("wheeled_base", "gripper") or not m.motors or not moves)


def _powered(said: str) -> bool:
    return re.search(r"\b(?:motori[sz]ed|motor|electric|automatic)", said) is not None and not re.search(r"\b(?:no|without(?: a)?|not) motor", said)


def _by_hand_said(said: str) -> bool:
    # "hand-cranked", "a hand winch": turned by hand. "Hand-sized", "hand-held", "fits in my hand and …" say how big it is
    return re.search(r"\bby hand\b|\bhand[- ]?(?:crank|turn|w[io]und|wind|operat|power|driven|drive\b|spun|spin|rotat|roll|push|pull|mov|winch|reel|spool|wheel)|freely|\bmanual|\bcrank|(?:no|without(?: a)?|not) motor|\bi (?:can )?(?:spin|push|turn)\b", said) is not None


def _turntable(m: Machine, w: Wish, said: str) -> str:
    flat = m.has("disc", m.turned) or m.has("plate", m.turned)
    if m.duty in ("wheeled_base", "gripper") or not m.turned or len(m.wheels) >= 2 or m.joints >= 2 or _powered(said) and not m.motors:
        return NO
    return _when(flat and not (m.motors and (_by_hand_said(said) or w.key == "prize")), not flat and not m.wheels)


def _gears(motor: bool) -> Test:
    def test(m: Machine, w: Wish, said: str) -> str:
        return _when(len(m.gears) >= 2 and m.duty != "gripper" and (bool(m.motors) or not motor), len(m.gears) < 2 or m.duty == "gripper")
    return test


def _gripper(m: Machine, w: Wish, said: str) -> str:
    return _when(m.duty == "gripper", m.duty is not None or not m.motors or len(m.ids) < 4 or not m.gears and m.joints < 2)


def _spool(m: Machine, w: Wish, said: str) -> str:
    def drum(i: str) -> bool:
        v = m.values.get(i, {})
        return m.shape.get(i) in ("disc", "rod") and float(v.get("height") or 0) >= 0.2 * float(v.get("diameter") or 1)
    if m.duty in ("wheeled_base", "gripper") or not m.turned or len(m.wheels) >= 2 or m.joints >= 2 or _powered(said) and not m.motors:
        return NO
    return _when(any(map(drum, m.turned)) and not (m.motors and _by_hand_said(said)), False)


def _motor(*on: str) -> Test:
    def test(m: Machine, w: Wish, said: str) -> str:
        if not m.motors or m.duty in ("wheeled_base", "gripper") or m.joints >= 2:
            return NO
        return _when(any(m.has(s, m.driven) for s in on) if on else bool(m.of("bracket")) or not m.driven, False)
    return test


def _by_hand(*on: str) -> Test:
    """Something on a shaft that turns freely."""
    def test(m: Machine, w: Wish, said: str) -> str:
        if m.duty in ("wheeled_base", "gripper") or not m.bearings or len(m.wheels) >= 3:
            return NO
        return _when(bool(m.bearings) and (not on or any(m.has(s, m.turned) for s in on)), False)
    return test


def _stirrer(m: Machine, w: Wish, said: str) -> str:
    return _when(bool(m.motors) and (m.has("bar", m.driven) or m.has("block", m.driven) or m.has("plate", m.driven)) and m.duty is None, not m.motors or m.duty in ("wheeled_base", "gripper") or m.joints >= 2)


def _wheelset(m: Machine, w: Wish, said: str) -> str:
    return _when(len(m.wheels) >= 2 and m.duty is None, not m.wheels and not m.has("disc", m.turned) or m.duty is not None)


MOVES = re.compile(r"\b(?:motor|stepper|nema|turn|rotat|spin|revolv|driv|wheel|gear|shaft|axle|bearing|roll|moves?\b|moving|mobile|swing|swivel|electric|spindle|pinion|arm|caster|robot|crank)", re.I)


def _still(fits: Callable[[Machine], bool], wrong: Callable[[Machine], bool] = lambda m: False) -> Test:
    """A thing that stands still. With moving parts it is another thing, unless the request speaks of them."""
    def test(m: Machine, w: Wish, said: str) -> str:
        if m.still:
            return _when(fits(m), wrong(m))
        if not MOVES.search(said):
            return NO
        return NO if m.duty in ("wheeled_base", "gripper") and not re.search(r"wheel|robot|drive|grip|claw|rover|cart|mobile", said) else YES if fits(m) and m.duty is None else UNKNOWN
    return test


def _flat(m: Machine) -> list[str]:
    return m.plates + m.of("disc")


_carried = _still(lambda m: bool(_flat(m)) and len(m.ids) >= 3, lambda m: len(m.ids) == 1 and bool(m.boxes))
_levels = _still(lambda m: len(_flat(m)) >= 2 and len(m.ids) >= 4, lambda m: len(_flat(m)) + len(m.of("block")) + len(m.of("bar")) < 2)
_leaning = _still(lambda m: len(m.ids) >= 2 and not m.boxes, lambda m: bool(m.boxes) and len(m.ids) == 1)
_hollow = _still(lambda m: bool(m.boxes) or len(m.ids) == 1 and any(p.features for p in m.part.values()), lambda m: len(m.plates) >= 3)

# the design of kind_words.MADE, what it is called, and how to tell it
KINDS: dict[str, tuple[str, Test]] = {
    **{k: (n, _carried) for k, n in (("table", "a table"), ("riser", "a stand"), ("plant", "a stand"), ("stool", "a stool"), ("bench", "a bench"), ("pedestal", "a stand"), ("bridge", "a bridge"))},
    "shelf": ("a set of shelves", _levels), "sandwich": ("two plates held apart", _levels), "tubes": ("a rack with holes", _carried),
    **{k: (n, _leaning) for k, n in (("phone", "a phone stand"), ("book", "a stand to lean something on"), ("bookend", "a bookend"), ("napkin", "a holder"), ("dividers", "a rack"),
                                     ("headphones", "a stand"), ("roll", "a post on a base"))},
    "box": ("a box", _hollow), "tray": ("an open box", _hollow), "cup": ("a round container", _hollow),
    "turntable": ("a turntable", _turntable), "susan": ("a turntable", _turntable), "carousel": ("a carousel", _turntable),
    "robot": ("a robot that drives", _vehicle(2, True)), "car": ("a car", _vehicle(3, False)), "rover": ("a rover", _vehicle(4, False)),
    "toy_car": ("a car", _vehicle(3, False)), "cart": ("a cart", _vehicle(3, False)), "wheelset": ("wheels on an axle", _wheelset),
    "arm": ("a robot arm", _arm), "arm_3": ("a robot arm with three joints", _arm), "sweep": ("an arm turned by a motor", _sweep), "barrier": ("a barrier", _sweep),
    "gearbox": ("a gearbox", _gears(False)), "gears": ("a pair of gears", _gears(False)), "gripper": ("a gripper", _gripper),
    "motor_stand": ("a motor turning a wheel", _motor("wheel")), "motor_mount": ("a mount for a motor", _motor()),
    "motor_wheel": ("a motor with a wheel", _motor("wheel")), "motor_disc": ("a motor with a disc", _motor("disc")),
    "winch": ("a winch", _spool), "crank": ("a reel", _spool), "roller": ("a roller", _by_hand("disc", "rod")), "shaft": ("a shaft in bearings", _by_hand()),
    "prize": ("a wheel to spin", _turntable), "seesaw": ("a seesaw", _by_hand("bar", "block", "plate")), "stirrer": ("a stirrer", _stirrer),
}


def _by_parts(m: Machine, request: str) -> str:
    """A request that lists parts is met when each sort it names is there. Missing ones are the numbers' business (asked.py): no "no"."""
    named = {PARTS[t] for t in _tokens(_without_asides(request)) if t in PARTS}
    flat = bool(m.plates or m.of("block") or m.of("disc") or m.boxes)
    there = {"plate": flat or bool(m.of("bar")), "solid": flat or bool(m.of("bar")), "motor": bool(m.motors), "gear": bool(m.gears), "bearing": bool(m.bearings), "bracket": bool(m.of("bracket")),
             "wheel": bool(m.wheels or m.of("disc")), "shaft": bool(m.motors or m.of("rod")), "round": bool(m.of("disc") or m.of("rod") or m.wheels),
             "long": bool(m.of("bar") or m.plates or m.of("block") or m.of("rod")), "post": len(m.ids) > 1}
    words = {t for t in _tokens(request) if t in PARTS}
    vague = len(named) == 1 and named <= {"solid", "long", "post", "round"} and (len(words) < 2 or len(m.ids) < 2)
    if not named or not all(there[k] for k in named) or vague:
        return UNKNOWN
    vehicle = m.duty == "wheeled_base" and not re.search(r"wheels|robot|rover|drive|vehicle|cart?\b", request, re.I)
    return UNKNOWN if vehicle or m.duty == "gripper" else YES


def _is_the_part(m: Machine, w: Wish, said: str) -> bool:
    """"A spool", "a hoist drum", "an arm": one part's name, and the machine is the kind FORGE makes around that part. Only ever a yes."""
    last = _stem(w.said.split()[-1]) if w.said else ""
    if last in ("spool", "drum", "bobbin"):
        return _spool(m, w, said) == YES
    n = _count("arm", _tokens(said))                    # "an alu arm with six joints" is no arm with three, and "three mtors" may be three joints
    return last == "arm" and (n is not None or not _several(said)) and _arm(m, replace(w, key="arm", n=n), said) == YES


# ------------------------------------------------------------------------------------------ the answers
ASIDE = re.compile(r"[^.!?;\n]*\b(?:no|not|without|don'?t|doesn'?t|isn'?t|leave (?:out|them)|earlier|already have|overkill|myself|later|never|instead of)\b[^.!?;,\n]*", re.I)


def _without_asides(request: str) -> str:
    """The request without what it says is not wanted: "No springs please", "I already have a driver"."""
    return ASIDE.sub(" ", request)


# where the name of a thing ends and what is said about it begins: "a robot | that walks", "a chest | of drawers"
_ABOUT = r"(?:that|which|who|whose|with|without|for|of|on|in|to|at|from|by|like|as|i|you|we|people|kids|under|over|above)"
_DETERMINED = r"(?:an?|the|some|any|my|your|our|his|her|their|this|that|these|those|more|less|enough|something|someone|somewhere|anything|everything|nothing|no|several|many)\b"
_AMOUNT = r"(?:hundred|thousand|million|billion|dozen|couple|few|lot|pair|bunch|set|handful|number|stack|pile|box|bag)\b"
# names that end in s and are one thing, and things there is no "a" of
ONE_IN_S = {"lens", "gas", "atlas", "canvas", "christmas", "series", "species", "bias", "alias", "pancreas", "mars", "gps", "sms", "ups", "os", "ios", "plus", "yes", "texas", "paris", "physics"}
NO_COUNT = set("""money food bread pasta music software furniture clothing electricity water fire ice air time love happiness luck homework jewelry jewellery toast rice coffee tea beer wine juice
    milk medicine soup cheese butter sand glue paint ink cereal spaghetti sushi weather rain snow wifi internet information advice art fun peace magic gold silver oil petrol steam smoke sleep energy
    power heat noise lightning thunder wind grass hair fur leather cloth fabric wool cotton wood metal plastic concrete cement dinner lunch breakfast lasagna lasagne salad physics chocolate
    plumbing wiring luggage equipment machinery traffic""".split())
# said letter by letter: "an LED", "an FPV drone", "a USB stick"
SPELT = set("fpv led lcd rc mp3 nfc rfid sd ssd hdmi mri sms html ac atm fm hd hp xl rgb sla stl fdm usb uv ufo tv pc cnc cd dvd gps diy ai uav ir rpm dc pcb nes vr ar".split())
SHOWN = {"ipad": "iPad", "iphone": "iPhone", "3d": "3D", "wifi": "Wi-Fi", "lego": "Lego", "nerf": "Nerf"}


def _an(word: str) -> bool:
    """Whether `word` starts with a vowel as it is spoken: "an hourglass", "an FPV drone", "a unicorn", "a one-wheeled cart"."""
    w = word.lower()
    if len(w) == 1 or w in SPELT or word.isupper() and len(w) <= 3:
        return w[0] in "aefhilmnorsx8"
    if re.match(r"hour|honest|heir|honou?r", w):
        return True
    if re.match(r"uni(?![nm])|use|usu|uti|uku|eu|ewe|one\b|once|ur[io]", w):
        return False
    return w[0] in "aeiou" or bool(re.match(r"8|1[18]\b", w))


def _a(words: str) -> str:
    """`words` as a thing is named in a sentence: with "a" or "an" where one belongs. "A robot that walks", "an LED strip", "scissors", "money"."""
    words = re.sub(r"\b3 ?d\b", "3D", words.strip(), flags=re.I)
    words = " ".join(SHOWN.get(w, w.upper() if w in SPELT else w) for w in words.split())
    if not words or re.match(_DETERMINED, words, re.I):
        return words
    t = words.split()
    stop = next((i for i, w in enumerate(t) if i and re.fullmatch(_ABOUT, w, re.I)), len(t))
    head = re.sub(r"\W", "", t[stop - 1].lower())
    many = head.endswith("s") and not head.endswith(("ss", "us", "is")) and head not in ONE_IN_S
    if words.lower() == "meaning of life":
        return "the " + words
    if re.match(_AMOUNT, t[0], re.I):                                  # "a million dollars", "a pair of scissors"
        return "a " + words
    if many or head in NO_COUNT:                                       # "scissors", "2 drones", "money"
        return words
    return ("an " if _an(re.split(r"[\W_]", t[0])[0] or t[0]) else "a ") + words


def _as_typed(request: str, said: str) -> str:
    """`said` in the capitals of the request: "a bust of Einstein", "an iPad". A first word of a sentence gives its capital up."""
    if not said or request.isupper():
        return said
    m = re.search(r"(?<![a-z0-9à-ÿ])" + r"[^a-z0-9à-ÿ\n.!?;:]*".join("['’]?".join(map(re.escape, w)) for w in said.split()) + r"(?![a-z0-9à-ÿ])", request, re.I)
    if not m:
        return said
    typed = re.sub(r"\s+", " ", m[0])
    first = not request[:m.start()].strip() or request[:m.start()].rstrip()[-1:] in ".!?:;\n"
    return typed[0].lower() + typed[1:] if first and typed[1:] == typed[1:].lower() and len(typed.split()[0]) > 1 else typed


def declined(request: str) -> dict | None:
    """Why FORGE can't make what is asked, when its list says so. `what`: the thing, as it was said; `lacks`: what is missing."""
    w = asked(request)
    return {"what": _a(_as_typed(request, w.said)), "lacks": w.lacks, "why": WHY[w.lacks]} if w.lacks else None


def compare(request: str, spec: Any) -> dict:
    """{"answer": yes | no | unknown, "asked": "a robot arm" or None, "got": "a two-wheel robot base"}."""
    w = asked(request)
    try:
        m = Machine(spec)
    except Exception:  # noqa: BLE001  a machine this can't be read from gets no verdict, and the page says so
        return {"answer": UNKNOWN, "asked": None, "got": None}
    if w.lacks and w.lacks != "nothing":
        return {"answer": NO, "asked": _a(_as_typed(request, w.said)), "got": m.name()}
    if w.key == "parts" or w.key in ("box", "tray") and re.search(r"\bplates?\b|\bpanel\b|\bcover\b|same outline", request, re.I) and not m.boxes:
        answer = _by_parts(m, request)
        if answer == UNKNOWN and w.key == "parts" and _is_the_part(m, w, request.lower()):
            return {"answer": YES, "asked": _a(w.said), "got": m.name()}
        return {"answer": answer, "asked": None, "got": m.name()}
    if w.key is None:
        return {"answer": UNKNOWN, "asked": None, "got": m.name()}
    name, test = KINDS[w.key]
    if w.n and w.key in ("arm", "arm_3"):
        name = f"a robot arm with {WORDS.get(w.n, str(w.n))} joint{'s' if w.n != 1 else ''}"
    elif w.n and w.key in ("robot", "car", "rover", "toy_car", "cart"):
        name += f" with {WORDS.get(w.n, str(w.n))} wheels" if w.key != "robot" else f" on {WORDS.get(w.n, str(w.n))} wheels"
    answer = test(m, w, request.lower())
    return {"answer": UNKNOWN if answer == NO and not w.sure else answer, "asked": name, "got": m.name()}


PROBLEM = "The request asks for "


def restated(request: str) -> str | None:
    """The request with its vague first word in the kind FORGE reads from it: "something that can hold my camera" is "a stand that can hold
    my camera". It is what the model is asked when it keeps proposing another kind of thing, and the page says so. None when the request
    names its kind itself, or FORGE isn't sure of the kind."""
    w = asked(request)
    if w.key not in KINDS or w.lacks or not w.sure or not (cores := _cores(request)):
        return None
    if next((x for x in cores[0][0] if x not in ("a", "an", "the", "some")), None) not in VAGUE:
        return None
    m = re.search(rf"\b(?:(?:an?|the|some) )?(?:{'|'.join(VAGUE)})\b", request, re.I)
    return request[:m.start()] + KINDS[w.key][0] + request[m.end():] if m else None


def problem(found: dict) -> str | None:
    """The same for the model, as one of FORGE's reasons for sending a proposal back."""
    return f"{PROBLEM}{found['asked']}, but this is {found['got']}." if found["answer"] == NO else None


# ------------------------------------------------------------------------------------------ a model's reasons
# a display is a screen when the machine is to have one: not what a display stand is called, and not what is done with a thing on it
_SCREEN = (r"(?<!spinning )(?<!rotating )(?<!turning )(?<!gear )display(?!s? (?:my|our|his|her|their|table|stand|pedestal|shelf|shelves|case|plinth|cabinet|rack|turntable|"
           r"base|riser|platform|unit|board|easel)\b)")
# parts FORGE has none of, and the words of a request that ask for them; the lists above add to these
NEEDS = {
    "belts or pulleys": "belt|pulley|conveyor|treadmill", "chains or sprockets": "chain|sprocket", "springs": "spring|sprung|suspension|shock|bounc|elastic|jump|hops?\\b", "hinges": "hinge|fold(?:s|ing|ed|able)?\\b|flip|door|lid that opens|tipping bed|bed that tips|tip to|dump",
    "linear rails or linear bearings": "rails?\\b|slide|sliding(?! (?:feet|foot|pads?|gliders?))|linear|gantry|carriage|extend|retract|telescop", "lead screws or ball screws": "lead ?screw|ball ?screw|threaded rod|actuator|(?<!swings )(?<!swing )(?<!tips )(?<!tip )(?<!tilts )(?<!rocks )(?<!barrier that goes )(?<!gate that goes )(?<!boom that goes )up and down|jack|lifting (?:column|platform)|(?:top|fork) that lifts|scissor lift|raises itself|raise and lower|rises? as it turns|screw (?:that|should)|on a screw|threaded spindle", "ropes or cables": "rope|cable|string|hoist|hook|crane|tendon",
    "propellers": "propell|fly\\b|flying|flies|drone|copter|turbine|hover|swim|on water", "wings": "wings?\\b|winged|fly\\b|flying|flies|planes?\\b|airplane|aeroplane", "steering parts": "steer|ackermann|handlebar", "engines or pumps": "engine|pump|petrol|diesel|gasoline|steam",
    "fans": "fans?\\b|blow|air", "heaters": "heat|hot|warm|boil|toast(?! rack)|(?<!\\bi )cooks?\\b|cooker", "lights or displays": "light|leds?\\b|lamp|screen|" + _SCREEN + "|glow|oled|lcd|touchscreen|laser|lit\\b", "electronics": "electronic|batter(?:y|ies)|wifi|wi-fi|bluetooth|circuit|raspberry|arduino|driver|phone|usb|charg|talk|esp32|relay|breadboard|18650|cells?\\b(?! ?phone)|lipo|power supply|controller|control board|wiring|microcontroller",
    "speakers": "speaker|music|sound|sing|talk|beep", "sensors": "sensor|camera|lidar|encoder|limit switch|load cell|measur(?:e|es|ing)\\b(?! (?:about |roughly |around |approximately |only |just |exactly )?\\d)|follow|avoid|detect|sees\\b|(?<!like to )(?<!want to )(?<!love to )(?<!need to )see\\b(?!-| it\\b| this\\b| how\\b)|gyro|feels?\\b|force feedback|weighs? what|knows? when|balances? on its|stops? (?:before|when)|finds? its way|counts?\\b|(?:opens?|closes?) when", "cloth or leather": "cloth|leather|canvas|fabric|cushion|velvet", "joints for legs": "walk|legged (?:robot|walker|machine)|legs that (?:walk|move|bend|step)|humanoid|hexapod|quadruped|biped|climbs? (?:stairs|steps|walls?|trees?|ladders?|ropes?|poles?|over)|stair[ -]climb",
    "casters that swivel": "caster|castor|swivel|(?:three|3)[ -]wheel(?:ed|er)?\\b|(?:three|3) wheels\\b(?! (?:\\(?\\d|with a diameter|of \\d|that (?:are|is) \\d))|tricycle|trike", "tracks": "track|tank|caterpillar", "magnets": "magnet|electromagnet", "glass or lenses": "glass|lens|mirror", "blades": "blade|(?<!straight-)(?<!straight )cut(?!ting board)|chop|slice|knife|(?<!see-)(?<!see )saw|shred", "nozzles or pipes": "nozzle|pipes? (?:for|that carr|to carry|carrying)|piping|plumbing|spray|valve|water|taps?\\b",
    "drawer slides": "drawer", "cooling parts": "cool|cold|ice|fridge", "switches or clockwork": "clock|lock|switch|timer|(?<!to )watch(?:es)?\\b", "figures or free shapes": "figure|statue|sculpt|(?<!\\b[a-z]-)shaped|model of",
    "servo motors": "servo", "DC motors": r"\bdc\b|brush(?!es\b)\w|drone|tt motor|\d+ ?v gear ?motor|hub motor|n20\b|775\b|bldc|hoverboard|wiper|fan motor|outrunner", "worm gears": "worm", "bevel gears": "bevel|right.angle|90 degree|(?:around|round|through) (?:a|the) corner|differential", "planetary gears": "planetary|epicyclic", "rack and pinion gears": "rack", "internal gears": "ring gear|inside|internal|cycloidal|harmonic",
    "pneumatic parts": "pneumatic|air|(?<!robot )vacuum|suction", "hydraulic parts": "hydraulic", "solenoids": "solenoid|electromagnet", "clutches or brakes": "clutch|brake|shift|gear lever|change speed", "shaft couplings": "coupling|universal joint|coupler", "ratchets": "ratchet|one way|only (?:turn|go|roll|spin|move|run)s? forwards|forwards only",
    "gas struts": "gas strut|gas spring", "seals": "seal|waterproof|oil|o-ring", "tapered roller bearings": "tapered|needle|roller bearing", "thrust bearings": "thrust|slewing", "freewheels": "freewheel|one.way", "tyres with air": "tyres?\\b|tires?\\b|inflat|pneumatic",
    "handles that fold": "fold", "slip rings": "slip ring", "linear actuators": "linear actuator", "mecanum or omni wheels": "mecanum|omni|sideways|strafe|any direction|holonomic"}


# ------------------------------------------------------------------------------------------ a model's reasons: limits, read from the code that enforces them
def _most(model: Any, field: str) -> float:
    """The largest value a duty's field takes, or the most items of its list (its pydantic limit in spec.py)."""
    return next(float(v) for m in model.model_fields[field].metadata for k in ("le", "max_length") if (v := getattr(m, k, None)) is not None)


_TEETH = next(p for p in TEMPLATES["spur_gear"].params if p.name == "teeth")
_WHEEL = next(p for p in TEMPLATES["wheel"].params if p.name == "diameter")
WHEELS = int(_most(DutySpec, "drives"))                         # driven wheels a wheeled base's duty takes
CARRIES = _most(DutySpec, "payload_kg")                         # kg
FINGERS = sum(k.startswith("finger_") for k in GripperDutySpec.model_fields)
RATIO = PAIR = _TEETH.max / _TEETH.min                          # one pair of gears: the only pair a gearbox's duty has
_ONES = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_SAY = {**{w: i for i, w in enumerate(_ONES, start=1)}, **{w: 10 * i for i, w in enumerate(_TENS, start=2)}, "a": 1, "an": 1, "double": 2, "triple": 3, "single": 1}
_SAYING = r"\b(?:(?P<h>[a-z]+|\d+)[ -])?(?P<k>hundred|thousand)\b|\b(?P<t>" + "|".join(_TENS) + r")(?:[ -](?P<o>" + "|".join(_ONES[:9]) + r"))?\b|\b(?P<w>" + "|".join(_ONES) + r"|double|triple|single)\b"
_BASES, _GRIPPERS, _GEARBOXES = {"robot", "car", "rover", "toy_car", "cart"}, {"gripper"}, {"gearbox", "gears"}


def _digits(text: str) -> str:
    """Numbers said in words written in digits: "twenty-four wheels" is "24 wheels", "a hundred kg" "100 kg"."""
    def one(m: re.Match) -> str:
        if m["k"]:
            h = m["h"] or ""
            n = int(h) if h.isdigit() else _SAY.get(h)
            return f"{(n or 1) * (100 if m['k'] == 'hundred' else 1000)}" if n or not h else f"{h} {100 if m['k'] == 'hundred' else 1000}"
        if m["t"]:
            return str(_SAY[m["t"]] + (_SAY[m["o"]] if m["o"] else 0))
        return str(_SAY[m["w"]])
    return re.sub(_SAYING, one, text)


def _figures(text: str) -> str:
    """A request in small letters with its numbers in digits, "1,000 kg" as "1000 kg"."""
    return _digits(re.sub(r"(?<=\d),(?=\d{3}\b)", "", text.lower()))


_LENGTHS = r"mm|cm|m|in|inch|inches|millimet(?:er|re)s?|centimet(?:er|re)s?|met(?:er|re)s?"
_SIZE = rf"(?!(?:{_LENGTHS}|kg|g|grams?|kilos?|n|nm|ncm|v|rpm|degrees?|deg|m/s|%)\b)"          # "12 mm wheels" are no count of wheels
_AT = r"(?<![\d.,])"                                                                  # a whole number: not the 5 of 4.5
_N = _AT + r"(\d+(?:\.\d+)?)"
_OF_WHEELS = r"(?:driven|powered|motori[sz]ed|drive|big|large|small|little|rubber|off-road|all-terrain)"
_EVERY_WHEEL = r"(?:a|1) motor (?:for|on|in|per|at) (?:every|each)(?: 1 of its)? wheel"
_KG = {"kg": 1, "kgs": 1, "kilo": 1, "kilos": 1, "kilogram": 1, "kilograms": 1, "kilogramme": 1, "kilogrammes": 1, "t": 1000, "tonne": 1000, "tonnes": 1000, "ton": 1000, "tons": 1000,
       "lb": 0.4536, "lbs": 0.4536, "pound": 0.4536, "pounds": 0.4536}
_M_S = {"m/s": 1, "meters per second": 1, "metres per second": 1, "km/h": 1 / 3.6, "kph": 1 / 3.6, "kmh": 1 / 3.6, "mph": 0.44704}
_MM = {"mm": 1, "millimetre": 1, "millimetres": 1, "millimeter": 1, "millimeters": 1, "cm": 10, "centimetre": 10, "centimetres": 10, "centimeter": 10, "centimeters": 10,
       "m": 1000, "metre": 1000, "metres": 1000, "meter": 1000, "meters": 1000}
_LENGTH = rf"{_N} ?({'|'.join(sorted(_MM, key=len, reverse=True))})\b"


def _top(found: list[float]) -> float:
    return max(found, default=0.0)


def _wheels(t: str) -> float:
    """The most driven wheels asked for: "sixteen wheels", "a 14WD robot", "18x18", "7 wheels on each side", "ten 100 mm wheels",
    "10 motors, a motor for every wheel". "40 wheel 12 wide" is a wheel's size and "140 x 140 x 4 mm" a plate's."""
    found = []
    for m in re.finditer(_AT + r"(\d+)([ -])" + _SIZE + rf"((?:{_OF_WHEELS}[ -]|\d+(?:\.\d+)? ?(?:{_LENGTHS})[ -]){{0,3}}?)wheel(s|ed|er)?\b", t):
        rest = t[m.end():]
        if m[4] or m[2] == "-" and not m[3] or re.match(r" (?:drive|robot|rover|car|base|chassis)\b", rest):
            found.append(float(m[1]) * (2 if re.match(r" (?:on|per|a|to) (?:each|either|every|a)? ?side", rest) else 1))
    found += [float(a or b) for a, b in re.findall(_AT + r"(\d+) ?wd\b|" + _AT + r"(\d+) ?x ?\2\b(?! ?(?:x|by|mm|cm|m|in|inch)\b)", t)]
    motors = [float(n) for n in re.findall(_AT + r"(\d+) (?:driven |powered |drive |wheel )?motors\b", t)]
    return _top(found + (motors if re.search(_EVERY_WHEEL, t) else []) + [float(n) for n in re.findall(_AT + r"(\d+) motors and wheels", t)])


def _fingers(t: str) -> float:
    return _top([float(n) for n in re.findall(_AT + r"(\d+)[ -]" + _SIZE + r"(?:[a-z]+[ -])?(?:finger|jaw|prong)(?:s|ed)?\b", t)])


def _stages(t: str) -> float:
    """How many pairs of gears, one after the other: "a three-stage gearbox", "double reduction", "3 times in a row"."""
    said = _top([float(n) for n in re.findall(_AT + r"(\d+)[ -](?:gear[ -])?(?:stages?|pairs of gears|gear pairs|reductions?|times in a row)\b", t)])
    return max(said, 2.0 if re.search(r"\b(?:compound|multi[ -]?stage)\b", t) else 0.0)


def _ratio(t: str) -> float:
    return _top([float(a or b or c or d) for a, b, c, d in re.findall(
        rf"{_N} ?(?::|to) ?1\b(?![.\d])|{_N} times (?:slower|as slow|the torque|more torque)|{_N} ?x (?:reduction|slower|the torque)|\bratio of {_N}", t)])


def _measured(t: str, units: dict[str, float]) -> float:
    names = "|".join(re.escape(u) for u in sorted(units, key=len, reverse=True))
    return _top([float(n) * units[u] for n, u in re.findall(rf"{_N} ?({names})(?![\w/-])", t)])


def _degrees(t: str, about: str) -> float:
    return _top([float(n) for n in re.findall(rf"{_N}[ -]?(?:degrees?\b|deg\b|°)", t)]) if re.search(about, t) else 0.0


def _wheel_mm(t: str) -> float:
    """The largest wheel asked for, in mm: "wheels 90 cm in diameter", "a wheel of 70 cm", "650 mm wheels"."""
    return _top([float(a or c) * _MM[b or d] for a, b, c, d in re.findall(rf"\bwheels? (?:of |that (?:is|are) )?{_LENGTH}|{_LENGTH} (?:wide |diameter )?wheels?\b", t)])


def _torque(t: str) -> float:
    """In N·m: "3000 Nm", "150000 Ncm", "250000 N·cm"."""
    return _top([float(n) / (100 if c else 1) for n, c in re.findall(rf"{_N} ?n[ ·.\-]?(c?)m\b", t)])


_MOST = r"(?:at most|up to|no more than)"
# how a model's reason says a limit, with the number the code has ("at most 6 driven wheels" is not FORGE's, and is not believed); that number;
# the kinds of machine it is said of; the most the request asks for; what is missing; what the page says
LIMITS: list[tuple[str, float, set[str], Callable[[str], float], str, str]] = [
    (rf"at most (?:{WHEELS}|{WORDS[WHEELS]}) (?:driven |powered |motori[sz]ed )?wheels|(?:{WHEELS}|{WORDS[WHEELS]}) (?:driven )?wheels at most",
     float(WHEELS), _BASES, _wheels, "more driven wheels", f"Its robot bases have at most {WHEELS} driven wheels."),
    (rf"grippers? (?:only |just )?(?:have|has|with) (?:only |just |exactly )?(?:{FINGERS}|{WORDS[FINGERS]})[ -](?:fingers|jaws)|(?:{FINGERS}|{WORDS[FINGERS]})[ -]finger(?:ed)? grippers? only",
     float(FINGERS), _GRIPPERS, _fingers, "more fingers", f"Its grippers have {WORDS[FINGERS]} fingers."),
    (rf"carr(?:y|ies) (?:a load of |loads of )?{_MOST} (?:{CARRIES:g}|a hundred) ?(?:kg|kilo)",
     CARRIES, _BASES, lambda t: _measured(t, _KG), "a larger load", f"Its robot bases carry at most {CARRIES:g} kg."),
    (rf"climbs? (?:slopes? of )?{_MOST} {_most(DutySpec, 'slope_deg'):g} ?(?:degrees?|deg|°)",
     _most(DutySpec, "slope_deg"), _BASES, lambda t: _degrees(t, r"slope|climb|ramp|incline|hill|steep|uphill"), "a steeper slope", f"Its robot bases climb slopes of at most {_most(DutySpec, 'slope_deg'):g} degrees."),
    (rf"drives? (?:at )?{_MOST} {_most(DutySpec, 'speed_m_s'):g} ?m/s",
     _most(DutySpec, "speed_m_s"), _BASES, lambda t: _measured(t, _M_S), "a higher speed", f"Its robot bases drive at most {_most(DutySpec, 'speed_m_s'):g} m/s."),
    (rf"grippers? (?:can )?(?:hold|lift|grip)s? {_MOST} {_most(GripperDutySpec, 'payload_kg'):g} ?(?:kg|kilo)",
     _most(GripperDutySpec, "payload_kg"), _GRIPPERS, lambda t: _measured(t, _KG), "a heavier object", f"Its grippers hold at most {_most(GripperDutySpec, 'payload_kg'):g} kg."),
    (rf"grippers? (?:can )?opens? {_MOST} {_most(GripperDutySpec, 'open_deg'):g} ?(?:degrees?|deg|°)",
     _most(GripperDutySpec, "open_deg"), _GRIPPERS, lambda t: _degrees(t, r"open|swing|wide|apart"), "a wider opening", f"A finger of its grippers opens at most {_most(GripperDutySpec, 'open_deg'):g} degrees."),
    (rf"gears have at most {_TEETH.max:g} teeth",
     float(_TEETH.max), _GEARBOXES, lambda t: _top([float(n) for n in re.findall(rf"{_N} teeth\b", t)]), "more teeth", f"Its gears have at most {_TEETH.max:g} teeth."),
    (rf"wheels are at most {_WHEEL.max:g} ?mm",
     float(_WHEEL.max), _BASES | {"wheelset", "motor_wheel", "motor_stand"}, _wheel_mm, "a larger wheel", f"Its wheels are at most {_WHEEL.max:g} mm in diameter."),
    (rf"gearboxes (?:can )?delivers? {_MOST} {_most(GearDutySpec, 'load_torque_ncm') / 100:g} ?n ?·?m",
     _most(GearDutySpec, "load_torque_ncm") / 100, _GEARBOXES, _torque, "more torque", f"Its gearboxes deliver at most {_most(GearDutySpec, 'load_torque_ncm') / 100:g} N·m."),
]
_ONE_PAIR = rf"(?:one|a single|1) (?:pair of gears|gear pair|gear stage|stage)|at most {RATIO:g} ?(?::|to) ?1"


def _limit(said: str, key: str | None, text: str) -> tuple[str, str] | None:
    """(what is missing, FORGE's limit in a sentence) when a model's reason states a limit the code has and the request asks for more.
    A limit with another number than the code's, or one said of another kind of machine than the request names, is not believed."""
    t = _figures(text)
    for says, most, kinds, read, lacks, why in LIMITS:
        if re.search(says, said) and (key not in KINDS or key in kinds) and read(t) > most:
            return lacks, why
    stated = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?) ?(?::|to) ?1\b(?![.\d])", said)]
    if re.search(_ONE_PAIR, said) and all(x == RATIO for x in stated) and (key not in KINDS or key in _GEARBOXES) and (_stages(t) > 1 or _ratio(t) > RATIO):
        return "more gears", f"Its gearboxes have one pair of gears, so at most {RATIO:g}:1."
    if re.search(r"\b(?:mecanum|omni)", said) and re.search(rf"\b(?:{NEEDS['mecanum or omni wheels']})", t):          # "FORGE has no mecanum wheels"
        return "mecanum or omni wheels", WHY["mecanum or omni wheels"]
    return None


# ------------------------------------------------------------------------------------------ a model's reasons: what a machine holds is no part of it
_OWNER = r"(?:my|our|your|his|her|their)"
_SOME = rf"(?:{_OWNER}|a|an|the|some|any|this|these|those|\d+|{'|'.join(_ONES)})"
_ENDS = (r"(?:that|which|who|with|without|and|or|but|so|to|for|in|on|at|of|by|from|while|when|if|using|up|upright|steady|level|still|cold|cool|warm|hot|dry|"
         r"please|pls|thanks|is|are|was|should|must|can|will|would|needs?|has|have)")
_NAMED = rf"(?!{_ENDS}\b)[\w'-]+(?: (?!{_ENDS}\b)[\w'-]+){{0,2}}"                  # up to three words that name a thing
_HOLD = r"(?:hold|carr(?:y|ie)|wind(?:s|ing)? up|unwind)(?:s|ing)?"                                  # a verb whatever follows it
_KEEP = r"(?:wind|support|prop|stor(?:e|ing)\b|hang|lean|grab|grip|mount|pick|protect|hous(?:e|ing)\b|enclos(?:e|ing)\b|shield|cover)(?:s|ing)?(?: up)?"      # a verb before "a", "my", "the"
_THINGS = (r"(?:camera|(?:cell ?|mobile |smart)?phone|tablet|laptop|arduino|raspberry pi|batter(?:y|ies)|speaker|music|lamp|light|screen|monitor|tv|string|cable|rope|door|mirror|"
           r"watch|clock|fan|statue|figure|drone|plane|tank|knife|saw|brush|magnet|pump|laser|cookbook|book|vacuum|electronics|circuit board|pcb|pipe|leds?)")
_HOLDERS = r"(?:stand|holder|mount|rack|dock|cradle|rest|pedestal|plinth|shelf|tray|caddy|organi[sz]er|hanger|winder|reel|spool|riser|easel|bracket|target|tripod|rig)"
_BOXED = r"(?:electronics|batter(?:y|ies)|arduino|raspberry pi|(?:cell ?|mobile |smart)?phone|camera|tablet|laptop|circuit board|pcb|watch|kni(?:fe|ves)|cable)"
_ASKING = "".join(rf"(?<!{w} )" for w in ("looking", "look", "searching", "asking", "ask", "hoping", "wish", "going", "go"))
_FURNITURE = {("joints for legs", "with legs")}                                   # a table has legs too: "with legs" is a reason for something that drives
_DRIVES = r"\b(?:robot|rover|car|vehicle|buggy|\d ?wd)\b"
LOADS = re.compile(
    rf"\b{_ASKING}(for|under|beneath) {_SOME} {_NAMED}"                             # "a robot for my Arduino", "a case for a Raspberry Pi"
    rf"|\b{_ASKING}(for) (?:[\w-]+ )?{_THINGS}s?\b"                                # "a hand reel for Christmas lights"
    rf"|\b(for) (?:fabric|cloth|leather|canvas|velvet|glass(?:es)?|water|ice|oil|air)\b"   # "an idler roller for fabric"
    rf"|\b({_HOLD}) (?:{_SOME} )?{_NAMED}"                                         # "holds a camera", "to carry water in", "winds up string"
    rf"|\b({_KEEP}) {_SOME} {_NAMED}"                                              # "to protect a circuit board from dust"
    rf"|\b()display(?:s|ing)? {_SOME} {_NAMED}(?= on\b)"                           # "something to display a trophy on"
    rf"|\b(){_BOXED}s? (?=(?:box|case|enclosure|housing|cover)(?:es|s)?\b)"         # "an electronics enclosure", "a battery box"
    rf"|\b()(?<!\bwith ){_OWNER} {_NAMED}"                                         # "my screen is too low": what the asker has
    rf"|\b(){_THINGS}s?(?: (?!motor)[\w-]+)? (?={_HOLDERS}s?\b)"                             # "a phone stand", "a paint brush holder", "a cable reel"
    rf"|\b()(?:\d[\d.]* ?[a-z]* )?of air\b"                                        # "50 mm of air between them" is a gap
    rf"|\b()steer\w* by (?:turning|driving|running|spinning) \w+ wheels at different speeds")


def _without_loads(text: str) -> str:
    """A request without the things the machine is to hold, carry, stand under or serve: a stand for a camera has no camera in it, and a
    robot for an Arduino no electronics. What it is to have ("with a camera") or do ("that sees the car") stays."""
    return LOADS.sub(lambda m: next((g for g in m.groups() if g), "") + " ", text)


def refusal(request: str, reason: str) -> dict:
    """What the page may say after a model's `cannot`: its reason when it names something FORGE has none of and the request asks for,
    or a limit the code has and the request asks past ({"holds": True, "lacks": …}), else that it gave none ({"holds": False}), with the
    kind of thing FORGE can make, if it was one. A missing part is a reason when the machine is to have it or do what needs it, not when
    it is what the machine holds, carries or is made for: "no sensors" is no reason to decline a stand for a camera."""
    w, text = asked(request), _without_asides(re.sub(r"\bwithout (?:turning|rotating|steering)\b", " ", request, flags=re.I)).lower()     # how it moves, not what it leaves out
    can = KINDS[w.key][0] if w.key in KINDS else None
    if w.lacks:
        return {"holds": True, "lacks": w.lacks, "why": WHY[w.lacks], "can": None}
    said = re.sub(r"^(?:forge'?s|the) (?:parts|library|list)\b[^.]*? (?:includes?|has|have) no |^(?:forge|it|there) (?:has|have|is|are|offers?) no |^no ", "", reason.strip().rstrip(".").replace("’", "'"), flags=re.I).strip().lower()
    wants = _without_loads(text)
    for label, words in NEEDS.items():
        if re.match(rf"{re.escape(label.lower())}(?![\w ])|{re.escape(label.lower())} (?:and|or|so|that|which|to|for)\b", said) and re.search(rf"\b(?:{words})", wants):
            return {"holds": True, "lacks": label, "why": WHY.get(label) or f"It has no {label}.", "can": can}
    for label, ways in EXTRAS.items():
        if re.match(rf"{re.escape(label.lower())}(?![\w ])", said) and any(p.lower() in wants for p in _split(ways) if (label, p) not in _FURNITURE or re.search(_DRIVES, wants)):
            return {"holds": True, "lacks": label, "why": WHY.get(label) or f"It has no {label}.", "can": can}
    if m := re.fullmatch(r"(nema) ?(\d+) motors?|(\d{3,5})(?:[ -]\w+)? (?:ball )?bearings?|ball bearings (?:for|with) an? (\d+(?:\.\d+)?) ?mm (?:shaft|bore)", said):
        number = m[2] or m[3] or m[4]
        have = {"17"} if m[2] else {i.removeprefix("bearing_") for i in LIBRARY} if m[3] else {f"{i.props.get('bore_diameter', 0):g}" for i in LIBRARY.values() if i.category == "Bearings"}
        n = rf"(?<![\d.]){re.escape(number)}(?![\d.])"                 # the number where it names the part: not any 8 in the request
        named = (rf"\bnema[ -]?{n}" if m[2] else rf"{n}(?:[ -]?(?:2rs|zz|rs|z))?(?: \w+){{0,2}}? (?:bea\w+|ball\b)|\bbearings? {n}" if m[3] else
                 rf"(?=.*\bbearing).*(?:{n} ?mm (?:shaft|axle|bore|rod|spindle)|\b(?:shaft|axle|bore|rod|spindle) (?:of |diameter (?:of )?|with a diameter of )?{n} ?mm(?! (?:long|tall|high|apart|above|from)\b))")
        if number not in have and re.search(named, text, re.S):
            return {"holds": True, "lacks": said, "why": f"It has no {said.replace('nema', 'NEMA')}." + (" The motor it has is a NEMA 17." if m[2] else ""), "can": can}
    if past := _limit(reason.strip().rstrip(".").replace("’", "'").lower(), w.key, text):
        return {"holds": True, "lacks": past[0], "why": past[1], "can": can}
    if said in ("at most 1000 mm long", "forge's parts are at most 1000 mm long") and any(float(a) * _MM[u] > 1000 for a, u in re.findall(_LENGTH, text)):
        return {"holds": True, "lacks": "too large", "why": WHY["too large"], "can": can}
    return {"holds": False, "lacks": None, "why": None, "can": can}
