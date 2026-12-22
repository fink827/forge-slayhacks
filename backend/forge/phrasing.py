"""Ordinary wordings put into the words FORGE's rules read ("a pot for my succulent" → "a plant pot"), before any rule reads them.
Fixed rewriting rules, not AI. Kept apart from the parser, whose own vocabulary is read from its source."""
from __future__ import annotations

import math
import re

_MY = r"(?:(?:my|the|a|an|your|our|some|his|her)\s+)?(?:(?:little|small|tiny|new|old|big)\s+)?"
_N = r"(\d+(?:\.\d+)?)\s*-?\s*mm"
_COUNT = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "a": 1, "a single": 1, "no": 0, "none": 0, "zero": 0}
_COUNTS = "|".join(sorted(_COUNT, key=len, reverse=True))
_HOLES = r"(?:(?:screw|bolt|mounting)\s+)?holes?"
_PLANT = r"(?:succulents?|cact(?:us|i)|plants?|herbs?|flowers?|basil|mint|ferns?|aloe(?: vera)?|seedlings?|orchids?|ivy|bonsai|tomato(?:es)?)"
_JEWELS = r"(?:ear ?rings?|rings|jewell?e?ry|trinkets?|necklaces?|bracelets?|cuff ?links?)"

# (pattern, what FORGE's rules call it), for a request that makes something
_THINGS = [(re.compile(p, re.I), to) for p, to in (
    (r"\b(stand|holder|dock|rest)\s+(?:to|that (?:can|will)|which (?:can|will)|that|which)\s+(?:rest|put|holds?|keeps?|props?(?: up)?|place|charge|set|stand|display)\s+(?:up\s+)?(" + _MY + r")(phone|iphone|smartphone|tablet|ipad|kindle)\b(?:\s+(?:on|in|up|upright)\b(?!\s+(?:my|the|a)\b))?", r"\1 for \2\3"),
    (r"\bthingy\b(?= (?:to|that|for)\b)", "thing"),
    (r"\b(?:stand|holder|dock|rest) for " + _MY + r"(?:apple |smart ?)?watch\b", "watch stand"),
    (r"\b(?:apple |smart ?)watch (?:stand|holder|dock)\b", "watch stand"),
    (r"\b(?:stand|holder|rest|easel) for " + _MY + r"(?:(?:cook ?|recipe )?book|magazine)\b", "book stand"),
    (r"\bpots? for " + _MY + _PLANT + r"\b", "plant pot"),
    (r"\b(?:little |small |tiny )?box (?:for|to (?:keep|put|store|hold)) " + _MY + _JEWELS + r"\b(?:\s+in\b)?", "jewelry box"),
    (r"\b(?:tiny |little |small )?houses? for (?:the |my |some |small |little |wild )*birds?\b", "birdhouse"),
    (r"\bring (?:to fit|that fits|which fits|for) " + _MY + _N + r" finger\b", r"finger ring inside diameter \1 mm"),
    (r"\b" + _N + r" knob\b", r"knob \1 mm diameter"),
    (r"\btag for " + _MY + r"puppy\b", "dog tag"),
    (r"\btag for " + _MY + r"kitten\b", "cat tag"),
    (r"\b(?:dish|tray|holder|rest) for " + _MY + r"(?:bars? of )?soap\b", "soap dish"),
    (r"\btag for " + _MY + r"keys?\b", "key tag"),
    (r"\btag for " + _MY + r"(dog|cat|pet|bag|luggage|suitcase)\b", r"\1 tag"),
    (r"\b(?:holder|cup|pot|stand) for " + _MY + r"(?:(?:\d+|two|three|four|five|six|eight|ten|twelve) )?(?:pens?|pencils?|markers?|crayons)\b", "pen holder"),
    (r"\b(?:paint ?brush|make ?up brush|brush|chopsticks?|knitting needle) (?:holder|cup|stand)\b", "pen holder"),
    (r"\b(?:holder|cup|stand) for " + _MY + r"(?:(?:paint|make ?up) ?)?(?:brushes|toothbrush(?:es)?(?: and (?:my |the )?tooth ?paste)?)\b", "pen holder"),
    (r"\b(?:something|anything|a thing) (?:to |that (?:can |will )?)(?:hold|holds|keep|keeps|prop|props) " + _MY + r"(?:(?:cook ?|recipe )?book|magazine) (?:open|up|upright)\b", "a book stand"),
    (r"\b(?:something|anything|a thing) (?:to |that (?:can |will )?)organi[sz]es? " + _MY + r"(?:(?:desk|kitchen|junk) )?drawers?\b|(?<!\w)(?:a )?(?:desk )?drawer (?:organi[sz]er|divider|dividers|tray)\b", "a storage bin with 3 dividers"),
    (r"\b(?:stand|holder|rest) for " + _MY + r"(?:vinyl records?|vinyls?|records?|albums?)\b|\b(?:record|vinyl) (?:stand|holder)\b", "bookend"),
    (r"\b(?:candle ?holder|candle ?stick|holder) for " + _MY + _N + r" candle\b", r"candlestick with a \1 mm candle diameter"),
    (r"\b(phone|tablet|book|watch|headphone) stand,? (?:but|only|just) (bigger|larger|smaller)\b", r"\2 \1 stand"),
    (r"\b(?:stand|holder|dock|cradle) for " + _MY + r"(?:nintendo switch|(?:handheld |portable )?(?:game )?console|handheld)\b(?! (?:plate|cover|box|panel))", "console stand"),
    (r"\b(?:holder|stand|rest|cradle) for " + _MY + r"(?:(?:reading |eye ?|sun ?)?glasses|sunglasses|eyeglasses|spectacles)\b", "glasses holder"),
    (r"\bmou?lds? for " + _MY + r"(?:bars? of )?soaps?\b", "soap mold"),
    (r"\bstencil (?:of|with|for) (?:a |the )?star\b", "star stencil"),
    (r"\b(?:bigger|larger) (?=(?:phone|tablet|book|watch|headphone) stand\b)", "large "),
    (r"\bsmaller (?=(?:phone|tablet|book|watch|headphone) stand\b)", "small "),
)]
# household things: their box is an open bin, not the screwed electronics enclosure that "a box" means to the parser
_STUFF = (r"(?:crayons?|markers?|pencils?|pens?|legos?|lego bricks|toys?|marbles?|beads?|buttons?|coins?|change|candy|sweets|snacks?|keys?|make ?up|lipsticks?|brushes|hair ?(?:ties|clips|pins)|"
          r"(?:sewing|knitting)? ?(?:needles?|supplies|stuff|things|kit)|yarn|thread|tea ?bags?|spices?|receipts?|letters|mail|cards|dice|game pieces|craft supplies|art supplies|paper ?clips|rubber bands|stickers?|"
          r"erasers?|chargers|socks|batteries|screws|nails|tools|odds and ends|junk|treats|seeds|photos|souvenirs|shells|rocks)")
_BIN = re.compile(rf"\b(?:(?:storage|open|toy|sewing|craft) )?box (?:for|to (?:keep|put|store|hold)) {_MY}{_STUFF}\b(?:\s+in\b)?|\b(?:storage|toy|sewing|craft) box\b", re.I)
_ROCKING = re.compile(r"\b(?:tiny|little|small|mini|miniature|toy|doll(?:'?s)?(?: ?house)?)(?: (?:tiny|little|small|toy))* rocking chair\b", re.I)
_LITERAL = re.compile(r"[\"“”‘]|(?<!\w)'|\b(?:says?|saying|reads?|reading|text|words?|called|named?|write|engrave)\b", re.I)
_TAG = re.compile(r"\b((?:dog|cat|pet|name|key|luggage|bag) ?tag|key ?(?:chain|ring)|sign|plaque|name ?plate)\s+with\s+(?:the\s+(?:name|word|words|text)\s+)?([\"“]?)([A-Z][\w'’ &-]*?)[\"”]?\s+on\s+(?:it|top)\s*[.!]?\s*$")
_DOMINO = re.compile(rf"\bdomino(?: tile| piece)?\s+with\s+(\d|{_COUNTS})\s+(?:pips?\s+|dots?\s+)?(?:on|at)\s+(?:both|each)\s+(?:ends?|sides?|half|halves)\b", re.I)
_DOUBLE_DOMINO = re.compile(r"\bdouble (one|two|three|four|five|six) domino\b", re.I)


# a size that is the whole of what is said about the thing before it: not "5 mm from the edge", "8 mm deep", "5 mm bigger"
_END = r"(?=\s*(?:$|[,.?!)]|(?:and|with|for|on|please)\b|in\b(?!\s+from\b)))"
# "don't take the lid off", "what happens if I double the teeth?", "does it have rounded corners?" are no wishes for a change
_NO_WISH = re.compile(r"n['’]t\b(?!\s+(?:want|need)\b)|\b(?:dont|do not|not|never|unless|instead|what happens|what would|if|should i|why|how|does|did|is it|is this|is there|has it|are the|are there|undo)\b", re.I)
_BORE = rf"(?:\s+(?:with|and|for)\s+(?:an?\s+)?{_N}\s+(?:bore|shaft|hole))?"
_PULLEY = re.compile(rf"((?:(?:please|can you|could you|i want|i need|i'd like|make|build|create|design|me)\s+)*(?:(?:a|an|one)\s+)?)(?:(?:gt2|timing|belt)\s+)*(?:pulley,?\s+(?:that is\s+|that's\s+|about\s+|with an?\s+|with a diameter of\s+)?{_N}(?:\s+(?:in\s+)?(?:diameter|across))"
                     rf"|{_N}\s+(?:(?:diameter|across)\s+)?(?:(?:gt2|timing|belt)\s+)*pulley)(?P<bore>{_BORE})\s*(?:please)?\W*", re.I)


def _n(word: str) -> int:
    return int(word) if word.isdigit() else _COUNT[word.lower()]


def _bracket(t: str, new: bool) -> str:
    """The holes of a bracket, leg by leg: "3 holes in the wall and none in the base"."""
    base, wall = r"(?:base|bottom|shelf|horizontal)(?:\s+(?:leg|plate|part|side))?", r"(?:upright|wall|vertical|back)(?:\s+(?:leg|plate|part|side))?"
    t = re.sub(rf"\b(?:remove|delete|get rid of|take out|fill(?: in)?|no|without)\s+(?:(?:all|any|the|both)\s+)*{_HOLES}\s+(?:in|on|from|at)\s+the\s+({base}|{wall})\b", r"0 holes in the \1", t, flags=re.I)
    t = re.sub(rf"\b(?:none|no holes|zero)\s+(?:in|on|at)\s+the\s+({base}|{wall})\b", r"0 holes in the \1", t, flags=re.I)
    t = re.sub(rf"\bonly\s+(?:(?:want|have|need|put|keep|with)\s+)?(?:the\s+)?{_HOLES}\s+(?:in|on|at)\s+the\s+{wall}\b", "0 holes in the base", t, flags=re.I)
    t = re.sub(rf"\bonly\s+(?:(?:want|have|need|put|keep|with)\s+)?(?:the\s+)?{_HOLES}\s+(?:in|on|at)\s+the\s+{base}\b", "0 holes in the upright", t, flags=re.I)
    if new and re.search(rf"\b(?:bottom|horizontal|other|{base})\b", t, re.I):
        t = re.sub(rf"\b({_HOLES})\s+for\s+(?:the\s+)?wall(?:\s+(?:screws?|plugs?|anchors?|bolts?))?\b", r"\1 in the upright", t, flags=re.I)
    elif new and not re.search(r"\b(?:each|both)\b", t, re.I):
        t = re.sub(rf"\b(\d+|{_COUNTS})\s+({_HOLES})\s+(?:for|to take)\s+(?:the\s+)?wall(?:\s+(?:screws?|plugs?|anchors?|bolts?|mounting))?\b", lambda m: f"{_n(m[1])} holes in the upright and 0 holes in the base", t, flags=re.I)
    t = re.sub(rf"\b(\d+|{_COUNTS})\s+{_HOLES}\s*[,:(]?\s*(\d+|{_COUNTS})\s+(?:on|in|per)\s+each\s+(leg|side|arm)\b\)?", lambda m: f"{m[2]} holes on each {m[3]}" if _n(m[1]) == 2 * _n(m[2]) else m[0], t, flags=re.I)
    if new:
        t = re.sub(rf"\b(\d+|{_COUNTS})\s+({_HOLES})\s+(?:on|at|in)\s+(?:the\s+)?top\s+and\s+(\d+|{_COUNTS})\s+(?:holes?\s+)?(?:on|at|in)\s+(?:the\s+)?bottom\b",
                   r"\1 \2 in the upright and \3 \2 in the base", t, flags=re.I)
        t = re.sub(rf"\b({_HOLES}),?\s+(?:of\s+)?each\s+{_N}(?:\s+(?:wide|across))?{_END}|\b({_HOLES})\s+{_N}\s+each\b", lambda m: f"{m[2] or m[4]} mm {m[1] or m[3]}", t, flags=re.I)
    if new and not re.search(r"\b(?:each|both|every|other|either)\b", t, re.I):
        t = re.sub(r"\b(?:with|and)\s+a\s+(?=(?:\d+(?:\.\d+)?\s*mm\s+|m\d+\s+)?(?:screw |bolt |mounting )?hole\b)", lambda m: m[0].split()[0] + " one ", t, flags=re.I)
    return re.sub(rf"\b(?:the\s+)?(?:wall|upright|vertical|back)\s+(?:side|part|leg|plate)\s+(?:to\s+|be\s+)?{_N}\s+(?:tall|high|long)\b", r"it \1 mm tall", t, flags=re.I)


_ROUNDER = re.compile(r"\W*(?:(?:can|could|would) you\s+|please\s+|now\s+)*(?:(?:give|make) (?:it|this|the (?:box|case|enclosure))\s+(?:have\s+)?(?:more\s+)?(?:rounded|rounder|round)\s+corners?|"
                      r"make (?:the|its) corners?\s+(?:rounder|more (?:rounded|round)|softer|round)|round(?: off)? (?:the|its) corners?(?: more)?)(?:\s+please)?\W*", re.I)


_MANY = r"(?<![\w.×/-])(\d+|two|three|four|five|six|seven|eight)"
_BOX = re.compile(r"\b(?:box|enclosure|case|housing)\b", re.I)


def _counted(t: str, notes: list[str]) -> str:
    """A number of posts or openings in a box is a count, never their size: "4 screw posts" are no 4 mm holes."""
    if re.search(r"\b(?:no|without|remove|delete)\s+(?:the\s+|any\s+)?(?:screw\s+)?(?:boss(?:es)?|posts)\b", t, re.I):
        notes = []                                           # nothing to say about posts that are not there

    def posts(m):
        if not _n(m[1]):
            return "no bosses"
        if _n(m[1]) != 4:
            notes.append(f"The lid is held by four screw posts, one in each corner: not {_n(m[1])}.")
        return "screw bosses"

    def ports(m):
        if not _n(m[1]):
            return " "                                       # "0 cable holes": none
        if _n(m[1]) > 1:
            notes.append(f"FORGE's box has one round cable opening: not {_n(m[1])}.")
        size = m[3] or m[5]
        return f"{size} mm {m[4]} hole" if size else f"{m[4]} hole"

    t = re.sub(rf"{_MANY}\s+(?:screw|lid|mounting)\s+(?:posts|standoffs|bosses|pillars|holes)\b", posts, t, flags=re.I)
    return re.sub(rf"{_MANY}\s+({_N}\s+)?(cable|usb|wire)\s+(?:holes?|ports?|openings?)\b(?:\s+(?:of\s+)?{_N}(?:\s+(?:wide|across|each|in diameter))?{_END})?", ports, t, flags=re.I)


def _new_counts(t: str, notes: list[str]) -> str:
    """The same for a new plate, bracket or gear."""
    if re.search(r"\bplate\b", t, re.I):
        t = re.sub(rf"{_MANY}\s+rows\s+of\s+(\d+|{_COUNTS})\s+((?:m\d+(?:\.\d+)?|{_N})\s+)?{_HOLES}\b", lambda m: f"a {_n(m[1])}x{_n(m[2])} grid of {m[3] or ''}holes", t, flags=re.I)
    if re.search(r"\bbracket\b", t, re.I) and not re.search(r"\b(?:no|without|0|zero)\s+(?:gussets?|ribs?)\b", t, re.I) and (m := re.search(rf"{_MANY}\s+(ribs|gussets)\b", t, re.I)):
        notes.append(f"FORGE's bracket has one {m[2].lower()[:-1]} in the middle: not {_n(m[1])}.")
        t = t[:m.start()] + "a gusset" + t[m.end():]
    if re.search(r"\bgear\b", t, re.I) and (m := re.search(rf"{_MANY}\s+spokes\b", t, re.I)):
        notes.append("FORGE's gear has no spokes: these are round lightening holes in its web.")
        t = t[:m.start()] + f"{_n(m[1])} lightening holes" + t[m.end():]
    if (m := re.search(r"\b(coat|hat|jacket) (?:rack|rail)\b|(?<=\ba )rack (?=with (?:\d+|two|three|four|five|six|seven|eight) hooks\b)", t, re.I)) and not re.search(r"\b(?:free ?standing|standing|tree|floor)\b", t, re.I):
        t = t[:m.start()] + "key rack" + (" " if m[0].endswith(" ") else "") + re.sub(rf"\b({_COUNTS}) hooks\b", lambda k: f"{_n(k[1])} hooks", t[m.end():], flags=re.I)
        notes.append("Made as FORGE's wall plate with a row of pegs. The pegs are short, for keys, hats and light things: check a coat's weight with “will it hold 2 kg?”.")
    # "a key rack 300 mm long": the plate, which follows from the pegs' number and spacing
    if re.search(r"\bkey (?:rack|rail)\b", t, re.I) and not re.search(r"\b(?:spacing|spaced|apart)\b", t, re.I) and (
            m := re.search(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(mm|cm)\s+(?:long|wide)\b(?!\s+(?:hooks?|pegs?))", t, re.I)):
        want, n = float(m[1]) * (10 if m[2].lower() == "cm" else 1), re.search(rf"{_MANY}\s+(?:hooks?|pegs?)\b", t, re.I)
        count = _n(n[1]) if n else 5
        if count > 1 and 20 <= (step := round((want - 40) / (count - 1), 1)) <= 70:
            t = t[:m.start()] + f"peg spacing {step:g} mm" + t[m.end():]
            notes.append(f"{count} pegs {step:g} mm apart make the plate {40 + step * (count - 1):g} mm long.")
    return t


_TIMES = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "a dozen": 12, "a pair of": 2, "a couple of": 2, "a couple": 2, "some": 0, "a few": 0, "several": 0}
_SEVERAL = re.compile(r"(\W*(?:(?:please|can you|could you|i want|i need|i would like|i'd like|get|give|make|build|create|design|print|me|us)\s+)*)("
                      + "|".join(sorted(_TIMES, key=len, reverse=True)) + r"|[2-9]|[1-9]\d)\s+((?:[a-z0-9-]+\s+){0,3}?[a-z-]+s)\b", re.I)
_PART = re.compile(r"(?:(?:small|little|big|large|tiny|simple|identical|matching|strong|thin|thick|plain|spur|helical|motor|timing|gt2|shelf|wall|corner|mounting|m\d+)\s+)*"
                   r"(?:bracket|plate|wheel|hinge|knob|spacer|standoff|enclosure|box|washer|bolt|nut)", re.I)


_BELONG = re.compile(r"\d\s*:\s*\d|\b(?:ratios?|mesh\w*|together|connected|joined|stacked|linked|mating|matched|opposite|left and right|gear ?train|gear ?box|belt drive|pair of (?:\w+ )?gears|that (?:mate|turn|run|drive|fit|work|lock|snap|slide)|driv(?:e|en|ing)|reduction|to \d+)\b", re.I)


def _one_of(t: str, notes: list[str]) -> str:
    """"two phone stands" → "a phone stand", with the number said: a request builds one part."""
    from . import everyday

    m = _SEVERAL.match(t)
    if not m:
        return t
    words = m[3].split()
    if _BELONG.search(t):
        return t                                             # parts that work together are another request than one part made twice
    if "each" in t.lower().split() or any(re.fullmatch(r"(?:teeth|holes?|pairs?|sets?)", w, re.I) for w in words):
        return t
    for many, one in ((m[3], m[3][:-1]), (m[3], re.sub(r"(?:(?<=x)|(?<=ch)|(?<=sh)|(?<=ss))es$", "", m[3], flags=re.I))):
        objects = [r for r in everyday.RECIPES.values() if re.fullmatch(everyday._pattern(r.subject), one.lower())]
        taken = any(re.search(everyday._pattern(r.subject), many.lower()) for r in everyday.RECIPES.values())     # the recipe reads the plural itself
        if taken and _TIMES.get(m[2].lower()) == 0:
            return t[:m.start(2)] + t[m.start(3):]
        if one != many and not taken and (objects or _PART.fullmatch(one)):
            n = _TIMES.get(m[2].lower(), 0) if not m[2].isdigit() else int(m[2])
            notes.append(f"This is one {one}: FORGE builds one part per request. Print it " + (f"{n} times." if n else "as many times as you need."))
            return t[:m.start(2)] + f"a {one}" + re.sub(r"^(\s+(?:that|which)\s+)(say|read|hold|fit|have|carry)\b", lambda k: k[1] + {"have": "has", "carry": "carries"}.get(k[2].lower(), k[2] + "s"), t[m.end():], flags=re.I)
    return t


def _object(t: str, current: dict) -> str:
    """"tilt it back a little more" on a phone stand, "add two more hooks" on a key rack."""
    from . import everyday

    made = everyday.recipe_of(current)
    if made and made[0].id == "phone_stand" and (m := re.search(r"\b(?:tilt|lean) it\s+(back|forward|up)\b", t, re.I)) and not re.search(r"\d", t):
        return f"back angle {made[1]['angle'] + (-5 if m[1].lower() == 'back' else 5):g} degrees"
    count = next((z.name for z in made[0].sizes if z.unit == "pcs"), None) if made else None
    if count and made[0].id == "key_rack" and (m := re.search(rf"\badd (\d+|{_COUNTS}|another)\s+(?:more\s+)?(?:hooks?|pegs?)\b", t, re.I)):
        return f"{int(made[1][count]) + (1 if m[1].lower() == 'another' else _n(m[1]))} hooks"
    if made and made[0].id == "key_rack":
        return re.sub(rf"\b({_COUNTS}) (hooks|pegs)\b", lambda m: f"{_n(m[1])} {m[2]}", t, flags=re.I)
    return t


_STATUE = r"(?:figurines?|figures?|statues?|statuettes?|sculptures?)"


def _figurine(t: str) -> str:
    """"a dog figurine", "a dog statue", "a figurine of a dog" -> "a dog", and "a stick figure" -> "a stick man": only
    when the plain words name an everyday object and the request as written names none."""
    from .everyday import _norm, find
    plain = re.sub(r"\bstick ?figures?\b", "stick man", t, flags=re.I)
    plain = re.sub(rf"\b{_STATUE}\s+of\s+(?=(?:an?|the|my|some)\b)", "", plain, flags=re.I)
    plain = re.sub(rf"(?<=\w)\s+{_STATUE}\b", "", plain, flags=re.I)
    if plain != t and find(_norm(plain)) and not find(_norm(t)):
        return plain
    return t


_FOR_MY = re.compile(r"\b(an?\s+)(?:(small|little|big|large|simple|cute|cool|nice|plain|tiny)\s+)?(stand|holder|hook|clip|cap|stopper|tag|toy|case|tray|rack|mount|cover|dish|rest|organi[sz]er)"
                     r"\s+for\s+(?:my|a|an|the|your|our|his|her|their)\s+([a-z]+(?:\s+[a-z]+)?)\b", re.I)


def _singular(w: str) -> str:
    return w[:-3] + "y" if w.endswith("ies") else w[:-1] if w.endswith("s") and not w.endswith("ss") else w


def _for_my(t: str) -> str:
    """"a stand for my controller" -> "a controller stand", "a clip for my cables" -> "a cable clip": only when the
    turned-round words name an everyday object and the request as written names none."""
    from .everyday import _norm, find
    m = _FOR_MY.search(t)
    if not m or find(_norm(t)):
        return t
    words = m[4].split()
    for k in sorted({len(words), 1}, reverse=True):
        y, end = words[:k], m.start(4) + len(" ".join(m[4].split()[:k])) if k == 1 else m.end()
        for form in dict.fromkeys((" ".join(y[:-1] + [_singular(y[-1])]), " ".join(y))):
            said = f"{(m[2] + ' ') if m[2] else ''}{form} {m[3]}"
            plain = t[:m.start()] + ("an " if said[0] in "aeiou" else "a ") + said + t[end:]
            if find(_norm(plain)):
                return plain
    return t


def plainer(message: str, current: dict | None) -> tuple[str, list[str]]:
    """(the request in words the rules read, notes to show with the answer)."""
    t, notes = message, []
    tid, p = (current or {}).get("template"), (current or {}).get("params", {})
    if current is None:
        t = _one_of(t, notes)
        said = re.search(r"[\"“”‘]|(?<!\w)'|\b(?:says?|saying|reads?|reading)\b", t, re.I)
        own, words = (t[:said.start()], t[said.start():]) if said else (t, "")
        own = re.sub(rf"{_MANY}[\s-]+spoked?\s+(wheel|gear)s?\b", r"\2 with \1 spokes", own, flags=re.I)
        own = re.sub(r"\b(?:gift|present) tag\b(?=\s+(?:that|which|with|saying|for)\b|\s*$)", "name tag", own, flags=re.I)
        own = re.sub(r"\bring (?:that|which|to) (?:fits?|goes on) (?:my |a |the )?(?:(?:ring|index|middle|little) )?finger\b", "ring for my finger", own, flags=re.I)
        t = own + words
    literal = _LITERAL.search(t)
    head, rest = (t[:literal.start()], t[literal.start():]) if literal else (t, "")
    for pattern, to in _THINGS:
        head = pattern.sub(to, head)
    if current is None and re.search(r"\b(?:apple |smart ?)watch\b", t, re.I) and "watch stand" in head:
        notes.append("It holds the watch by its closed strap. It has no place for a charger.")
    if current is None and re.search(r"\b(?:records?|vinyls?|albums?)\b", t, re.I) and "bookend" in head:
        notes.append("Made as a bookend: one L that stops the row from falling. Print two, one for each end.")
    if current is None:
        head = re.sub(r"^\W*(?:can|could|would|will) you (?:please )?(?:do|draw|get|give)(?: me)? (?=(?:a|an|some)\b)", "make ", head, flags=re.I)
        if _BIN.search(head) and not re.search(r"\b(?:lids?|cover|closed|hinged?|bosses|enclosure|electronics?|vents?|ventilation|slots?|posts?|floor|top|snap|sliding|removable|screwed|walls?)\b", t, re.I):
            head = _BIN.sub("storage bin", head, count=1)
            notes.append("Made as an open storage bin. Say “an enclosure” for FORGE's closed box with a screwed lid.")
        if _ROCKING.search(head):
            head = _ROCKING.sub("toy chair", head)
            notes.append("A plain toy chair on four legs: FORGE has no rockers for it.")
        head = _figurine(head)
        head = _for_my(head)
        head = _new_counts(head, notes)
        if _BOX.search(head):
            head = _counted(head, notes)
    t = head + rest
    if (m := _TAG.search(t)) and (m[2] or m[3].isupper() or len(m[3].split()) == 1):
        t = t[:m.start()] + f"{m[1]} that says {m[3]}"
    t = _DOMINO.sub(lambda m: f"domino with {_n(m[1])} left pips and {_n(m[1])} right pips", t)
    t = _DOUBLE_DOMINO.sub(lambda m: f"domino with {_n(m[1])} left pips and {_n(m[1])} right pips", t)
    if current is None and re.search(r"\bbracket\b", t, re.I) and not re.search(r"\bsheet\b|\bflanges?\b|\bbent\b", t, re.I):
        t = _bracket(t, True)
    m = None if current else _PULLEY.fullmatch(t)
    if m:
        from .templates.pulley import PROFILES                   # GT2, the one FORGE uses when no belt is named
        pitch, inset = PROFILES["gt2"]["p"], 2 * PROFILES["gt2"]["pld"]
        size = float(m[2] or m[3])
        teeth = round(math.pi * (size + inset) / pitch)
        if PROFILES["gt2"]["z_min"] <= teeth <= 200:
            t = f"{m[1]}GT2 pulley with {teeth} teeth{m['bore']}"
            notes.append(f"{teeth} GT2 teeth make it {teeth * pitch / math.pi - inset:.1f} mm across the teeth, the nearest to {size:g} mm; the flanges are wider.")
    if current is not None:
        t = _edit(t, tid, p, current, notes)
    return t, notes


def _edit(t: str, tid: str | None, p: dict, current: dict, notes: list[str]) -> str:
    """A plain wish for one change to the open part, in the words the rules read; every other message stays as it is."""
    if tid == "enclosure" and not _LITERAL.search(t):
        t = _counted(t, notes)
    if _NO_WISH.search(t):
        return t
    one = not re.search(r"\b(?:and|but|then|also|plus|with)\b|[,;]", t, re.I)      # one change, not two of which half would be lost
    if tid == "bracket":
        if (m := re.fullmatch(r"\W*(?:(?:can|could) you\s+|please\s+)*make (?:both|the two)(?: of the)? (?:legs|sides|arms) (longer|shorter)(?:\s+please)?\W*", t, re.I)):
            by = 1.25 if m[1].lower() == "longer" else 0.8
            notes.append(f"No amount given: both legs made {25 if by > 1 else 20} % {m[1].lower()}.")
            return f"base {p['base_length'] * by:g} mm, upright {p['upright_height'] * by:g} mm"
        t = _bracket(t, False)
        for name, leg in (("base_holes", r"(?:base|bottom|shelf|horizontal(?: leg)?)"), ("upright_holes", r"(?:wall|upright|back|vertical(?: leg)?)")):
            t = re.sub(rf"\badd\s+(\d+|{_COUNTS}|another)\s+(?:more\s+|extra\s+)?{_HOLES}\s+(?:in|on|to|at)\s+the\s+({leg})\b",
                       lambda m: f"{int(p[name]) + (1 if m[1].lower() == 'another' else _n(m[1]))} holes in the {m[2]}", t, flags=re.I)
    if not one or _LITERAL.search(t):
        return t
    if tid in ("spur_gear", "wheel", "timing_pulley"):
        t = re.sub(rf"\b(?:the\s+)?(?:middle|center|centre|central)\s+hole\s+(?:to\s+|be\s+|into\s+)?{_N}(?:\s+(?:wide|across))?{_END}", r"the bore \1 mm", t, flags=re.I)
    if tid == "spur_gear" and "teeth" in p:
        t = re.sub(r"\b(double|halve)\s+(?:the\s+)?(?:tooth count|number of teeth|teeth|amount of teeth)\b", lambda m: f"use {int(p['teeth'] * 2 if m[1].lower() == 'double' else p['teeth'] // 2)} teeth", t, flags=re.I)
        t = re.sub(r"\b(?:twice|double) as many teeth\b", f"{int(p['teeth'] * 2)} teeth", t, flags=re.I)
    if tid == "enclosure":
        floor = r"(?:make|set|change|have)\s+the\s+(?:bottom|floor|base)(?:\s+thickness)?"
        if "floor" in p and (m := re.search(rf"\b{floor}\s+{_N}\s+(thicker|thinner)\b", t, re.I)):
            to = p["floor"] + float(m[1]) * (1 if m[2].lower() == "thicker" else -1)
            return f"use a {to:g} mm floor" if to > 0 else t
        t = re.sub(rf"\b{floor}\s+(?:to\s+|be\s+)?{_N}\s+thick\b", r"use a \1 mm floor", t, flags=re.I)
        t = re.sub(rf"\b(?:(?:make|set|change)\s+)?the\s+(?:bottom|floor)\s+thickness\s+(?:to\s+|be\s+)?{_N}(?!\s*[a-z])", r"use a \1 mm floor", t, flags=re.I)
        t = re.sub(r"\b(?:take|pull|leave) (?:off the lid|the lid (?:off|away|out))\b", "remove the lid", t, flags=re.I)
        if not re.search(r"\b(?:sides?|front|back|rear|walls?|bottom|base|floor)\b", t, re.I):       # the vents are in the lid
            t = re.sub(r"\b(?:some |a few )?(?:air|breathing|ventilation|cooling) holes\b", "ventilation slots", t, flags=re.I)
        if "wall" in p:
            t = re.sub(r"\b(?:the\s+)?walls?\s+(half|twice) as thick\b", lambda m: f"the wall thickness {p['wall'] * (0.5 if m[1].lower() == 'half' else 2):g} mm", t, flags=re.I)
        if "corner_radius" in p and _ROUNDER.fullmatch(t):
            t = f"corner radius {p['corner_radius'] + 2:g} mm"
            notes.append(f"The corners were rounded {p['corner_radius']:g} mm already: made 2 mm rounder." if p["corner_radius"] else "No size given for the round corners: 2 mm.")
    if tid == "custom" and re.search(r"\btilt\b|\blean\b|\bhooks?\b|\bpegs?\b", t, re.I):
        t = _object(t, current)
    return t
