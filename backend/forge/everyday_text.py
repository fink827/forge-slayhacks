"""One-line signs and name tags. Keep lettering out of the dimension reader."""
import json
import math
import re

from . import everyday as ev
from .lettering import MIN_HEIGHT, check_text
from .parsing import NUM, UNIT, to_mm

SIGN = r"(?<!peace )\b(?:(?:door|desk)[ -])?(?:sign|name[ -]?plate)\b"
TAG = r"\b(?:name|dog|cat|pet|luggage|bag)[ -]?tag\b"
KEY = r"\bkey[ -]?(?:chain|ring|tag)\b"
CUE = r"\b(?:(?:that\s+|which\s+)?(?:says|reads|reading)|saying|with\s+(?:(?:the|my|a)\s+)?(?:name|words?|text))\b:?"
# a compound that only mentions one: "a sign bracket", "a box with a name tag slot", "sign up"
NOT_ONE = r"\s*-?(?:up|in|off|out|me|holders?|brackets?|posts?|slots?|stands?|mounts?|frames?|hooks?|clips?|stakes?|poles?|templates?)\b"
PLACE = r"(?:(?:bed|bath|class|work)?room|door|desk|house|wall|office|kitchen|bathroom|garage|locker|gate|yard|garden|shop|store|shelf|window|fence)"
# what follows unquoted wording and is an instruction, not part of it
TAIL = re.compile(r"(?<![\s,.;])[\s,.;]+(?:and\s+|but\s+)?(?:"
                  r"(?:(?:also\s+|please\s+)*make\s+(?:it|the))\b.*|"
                  r"(?:(?:it(?:'s|\s+is)?|about|around)\s+)?\d+(?:\.\d+)?\s*(?:mm|cm|in(?:ch(?:es)?)?|\")?\s*(?:x|×|by)\s*\d+(?:\.\d+)?\s*(?:mm|cm|in(?:ch(?:es)?)?|\")?|"
                  r"(?:(?:it(?:'s|\s+is)?|about|around)\s+)?\d+(?:\.\d+)?\s*(?:mm|cm|in(?:ch(?:es)?)?|\")?\s+(?:wide|long|tall|high|in\s+(?:width|height|length))|"
                  r"in\s+(?:pla|petg|abs|asa|nylon|tpu|resin)|"
                  r"(?:engraved|raised|recessed)|"
                  r"(?:add|with(?:out)?)\s+(?:(?:an?|no|one|two|four|\d+)\s+)?(?:\d+(?:\.\d+)?\s*mm\s+)?(?:(?:screw|mounting)\s+)?holes?|"
                  r"(?:for|on)\s+(?:my|the|our|his|her|their|a)\s+(?:\w+(?:'s)?\s+)?" + PLACE + r")[\s.]*$", re.I)
FILLER = set("a an the i i'd id we we'd would like want need please make me my us can could you get have got looking for design create build print give to just "
             "something thing that is it kind of sort small little big large cool sick nice new another one some custom 3d printed funny simple basic hi hello hey "
             "really so how about maybe also and or ok okay yes short long wide tall plastic wood wooden metal".split())
INITIALS = re.compile(r"\s*(?:(?:please\s+)?(?:(?:make|print|design|create|build)(?:\s+me)?|i\s+want|i\s+need)\s+)?(?:(?:a|an|the|my|our|some)\s+)?(?:(?:big|small|3d)\s+)?"
                      r"(?:(?:letters?|initials?)\s+([A-Za-z]{1,4})|(?:numbers?|digits?)\s+(\d{1,4}))[\s.!?]*", re.I)
HOUSE_NUMBER = re.compile(r"\W*(?:(?:please\s+)?(?:make|print|i\s+(?:want|need))(?:\s+me)?\s+)?(?:(?:a|an|the|my)\s+)?(?:house|apartment|room|door|address)\s+numbers?"
                          r"(?:\s+(?:sign|plate|plaque))?\s+#?(\d{1,5}[a-z]?)\W*", re.I)
TAG_FOR = re.compile(r"\W*(?:(?:please\s+)?(?:make|print|i\s+(?:want|need))(?:\s+me)?\s+)?(?:a\s+|an\s+)?((?:name|dog|pet|luggage|bag)[ -]?tag)\s+for\s+([a-z]{2,16})\W*", re.I)
NOT_A_NAME = set("my me him her us them you it that this dog dogs cat cat's cats pet pets luggage bag bags school work kids kid travel suitcase suitcases backpack people events staff nurses nurse doctors doctor waiters cooks drivers coaches players campers kids adults parents teens interns visitors visitor guests guest volunteers volunteer members member students student teachers teacher children child baby babies puppies puppy kittens kitten everyone everybody employees employee workers class team party wedding conference office home church camp soccer sale free christmas birthday luggage keys gift gifts".split())
# "a name tag for nurses" asks for a tag for anybody; these are names all the same
NAMES_IN_S = set("james lucas chris thomas alexis carlos marcus nicholas nicolas jess tess bess silas miles iris luis francis dennis agnes lois ellis atlas zeus hercules boris doris "
                 "travis curtis morris otis amos moses jonas elias andreas matthias tobias mars venus artemis achilles brutus rufus socks boots gus max's charles lewis louis davis angus".split())
QUOTED = re.compile(r'''"([^"]*)"|“([^”]*)”|‘(.*?)’(?!\w)|(?<!\w)'(.*?)'(?!\w)''', re.S)


def recipe_for(tag, words, mode="add", holes=False):
    def height(p):
        available = p["width"] - (18 if tag else 24 if holes else 8)
        return math.floor(1000 * min(100, p["height"] - 8, available * 7 / (6 * len(words) - 1))) / 1000

    def limits(p):
        return [] if height(p) >= MIN_HEIGHT else [
            f"“{words}” would be too small to print. Make the plate wider or use fewer letters."]

    def build(p):
        a, b = p["width"] / 2, p["height"] / 2
        features = [ev._box(-a, a, -b, b, 0, 3, 4)]
        if tag:
            features.append(ev._hole(7-a, 0, 6))
        elif holes:
            features.extend(ev._hole(x, 0, 4) for x in (7-a, a-7))
        features.append(dict(op="text", text=words, x=5 if tag else 0, y=0, z=3,
                             height=height(p), depth=1.2, mode=mode, centered=True))
        return features

    def read(features):
        section = features[0]["sections"][0]
        return {"width": section["length"], "height": section["width"]}

    return ev.Recipe("name_tag" if tag else "sign", "Name tag" if tag else "Sign", TAG if tag else SIGN,
                     (ev.Size("width", "width", 70 if tag else 160, 35, 160 if tag else 400,
                              words=("wide", "long", "length"), more=("wider", "longer"), less=("narrower", "shorter")),
                      ev.Size("height", "height", 24 if tag else 45, 16, 60 if tag else 150, **ev.HEIGHT)),
                     build, read, limits=limits, example='a name tag "Ana"' if tag else 'a sign "Open"',
                     own="screw mounting hole holes letter letters lettering text plate board engrave engraved raise raised",
                     printing="Print flat, letters up.")


def roomy(recipe, p, tag, words, holes):
    """The width that the line needs at the smallest letters that print, when the plate's own is too short for it."""
    need = math.ceil(MIN_HEIGHT * (6 * len(words) - 1) / 7 + (18 if tag else 24 if holes else 8) + 1)
    return need if p["width"] < need <= recipe.size("width").hi else None


TEXT = {r.id: r for r in (recipe_for(False, "Open"), recipe_for(True, "Ana"))}
ev.RECIPES.update(TEXT)
ev.PRIMARY.update(dict.fromkeys(TEXT, "width"))


def from_features(recipe, features):
    tag = recipe.id == "name_tag"
    index = 2 if tag else 3 if features[1]["op"] == "hole" else 1
    f = features[index]
    return recipe_for(tag, f["text"], f["mode"], index == 3)


def ask(reason):
    from . import ai
    return ai.Interpretation(ai.DesignAction(action="clarify", explanation=reason), None, engine="rules")


def split(text):
    """(the wording, the instructions after it) of a line that was not quoted."""
    words, after = re.sub(r"\s+", " ", text), ""
    while (m := TAIL.search(words)) and words[:m.start()].strip(" ,.;:"):
        words, after = words[:m.start()], m[0] + " " + after
    return words, after


def clean(words):
    return re.sub(r"\s+", " ", words.replace("’", "'").replace("‘", "'")).strip()


def wording(tail, prefix):
    """(the wording or None, the prefix and tail without it, what was read as an instruction)."""
    cue = re.search(CUE, QUOTED.sub(lambda m: " " * len(m[0]), tail), re.I)
    if cue:
        rest = tail[cue.end():]
        q = QUOTED.match(rest.lstrip(" :"))
        if q:
            return next(g for g in q.groups() if g is not None), prefix, tail[:cue.start()] + " " + rest.lstrip(" :")[q.end():], ""
        words, after = split(rest)
        return re.sub(r"(?<=\w)\.$", "", words.strip()), prefix, tail[:cue.start()] + " " + after, after
    q = QUOTED.search(tail) or QUOTED.search(prefix)
    if q:
        return next(g for g in q.groups() if g is not None), QUOTED.sub("", prefix), QUOTED.sub("", tail), ""
    return None, prefix, tail, ""


_SAY = re.compile(r"\b(?:(?:to|it|sign|tag|plate)\s+)?(?:say|says|read|reads)\b:?\s+(.+)$", re.I | re.S)
_RENAME = re.compile(r"(?:^\W*|\band\s+)(?:please\s+)?(?:rename\s+(?:it|this)\s+(?:to|as)|(?:change|set|switch|replace|update)\s+(?:the\s+)?"
                     r"(?:text|name|words?|wording|letters|lettering|message|writing)(?:\s+on\s+it)?\s+(?:to|with)\s)\s*(.+)$", re.I | re.S)


def follow(message, current):
    """A change to the open sign or tag: its wording, its holes, raised or cut, and its plate's sizes."""
    from . import ai

    made = ev.recipe_of(current)
    if made is None or made[0].id not in TEXT:
        return None
    old, p, more = made
    tag = old.id == "name_tag"
    noun = "tag" if tag else "sign"
    text = ev._edit_units(QUOTED.sub(" ", message).lower())
    if ev._QUESTION.search(text):
        return None
    # "a sign that says …" is another one, not a change to this one
    if re.search(rf"\b(?:an?|another|new)\s+(?:[\w-]+\s+){{0,3}}?(?:{SIGN}|{TAG}|{KEY})".replace(r"(?:\b", r"(?:"), text):
        return None
    other = ev.find(text)
    if other and other[0].id not in TEXT and ev._asks_for(text, other[1]) and not ev._points_at_open(text):
        return None     # "a wall hook": another part, which the caller makes
    feats = current["features"][:len(current["features"]) - len(more)]
    f = next(x for x in feats if x["op"] == "text")
    words, mode, holes = f["text"], f["mode"], not tag and any(x["op"] == "hole" for x in feats)
    new = _RENAME.search(message) or _SAY.search(message)
    notes = []
    plain = re.sub(rf"\b(?:the|this|my)\s+(?:{SIGN}|{TAG}|{KEY}|plate|board)".replace(r"(?:\b", "(?:"), "it", message, flags=re.I)
    if new:
        q = QUOTED.match(new[1].strip())
        if q:
            said = next(g for g in q.groups() if g is not None)
            after = new[1].strip()[q.end():]
        else:
            said, after = split(new[1])
            said = re.sub(r"(?<=\w)\.$|\s+instead\W*$", "", said.strip(), flags=re.I)
        said = clean(said)
        text = ev._edit_units((message[:new.start()] + " " + after).lower())
        try:
            check_text(said)
        except ValueError as exc:
            return ask(str(exc))
        notes.append(f"Changed the text “{words}” → “{said}”.")
        words = said
    elif ev._their_part(ai.RuleInterpreter(), plain, current):
        return None     # "wheel 100 mm diameter 25 mm wide": a new part, not a size of this plate
    if not new and any(re.search(r"\b(?:letters?|lettering|text|words?|font)\b", c) and re.search(r"\d", c) for c in re.split(r",|\band\b", text)):
        return ask(f"Nothing was changed: the letters are sized to fill the {noun}, and stand 1.2 mm. Change the plate instead, e.g. “make it {p['height'] + 15:g} mm tall”"
                   " or “make it wider”.")
    treatment = re.search(r"\b(engrave|recess|carve|cut|engraved|recessed|raise|raised|emboss|embossed)\b"
                          r"(?:\s+(?:the\s+)?(?:letters|text|words?|name|it)\b)?", text)
    if treatment:
        mode = "add" if treatment[1].startswith(("rais", "emboss")) else "cut"
        notes.append("The letters are now raised 1.2 mm." if mode == "add" else "The letters are now cut 1.2 mm into the plate.")
        text = text[:treatment.start()] + " " + text[treatment.end():]
    mounting = re.search(r"\b(add|with|remove|delete|without|no|take out|get rid of)\s+(?:the\s+)?"
                         r"(?:(?:two|2)\s+)?(?:4\s*mm\s+)?(?:(?:screw|mounting)\s+)?holes\b", text)
    if mounting:
        if tag:
            return ev._unchanged("A name tag needs its one 6 mm hole. Would a sign work instead?")
        holes = mounting[1] in ("add", "with")
        notes.append("Two 4 mm screw holes." if holes else "No screw holes.")
        text = text[:mounting.start()] + " " + text[mounting.end():]
    if notes:
        rest, delta, _ = ev._changes(old, text, p)
        rest, stated, _ = ev._read(old, rest)
        given = {**delta, **stated}
        material = next((ai.MATERIAL_WORDS[w] for w in rest.split() if ai.MATERIAL_WORDS.get(w)), "")
        unknown = [w for w in re.findall(r"[\w'-]+", rest) if w not in
                   ev.POLITE | {"make", "it", "and", "change", "the", "to", "in", "instead", "set",
                                "width", "height", "wide", "long", "tall", "high", "sign", "plate", "tag", "with", "of"}
                   and not (material and ai.MATERIAL_WORDS.get(w) == material)]
        if unknown or delta.keys() & stated.keys():
            return ev._unchanged(f"I couldn't apply “{text.strip()}”.")
        errors = ev._in_range(old, given)
        if errors:
            return ev._unchanged(" ".join(errors))
        p = {**p, **given}
        if given:
            notes.append("The plate is now " + ev._sizes_text(old, p) + ".")
        if material:
            notes.append(f"Material changed to {material.upper()}.")
        note = " ".join(notes)
        recipe = recipe_for(tag, words, mode, holes)
        need = roomy(recipe, p, tag, words, holes)
        if need and "width" not in given and (new or holes):
            p = {**p, "width": float(need)}
            note += f" Width {made[1]['width']:g} → {need} mm, so that the letters are big enough to print."
        wrong = recipe.limits(p)
        if wrong:
            return ev._unchanged(" ".join(wrong))
        act = ai.DesignAction(action="modify", template="custom", material=material, features_json=json.dumps([*recipe.build(p), *more]), explanation=note, assumptions=[ev.BY_RULES])
        spec, errors = ai.apply_action(act, current)
        if errors:
            return ev._unchanged(" ".join(errors))
        return ai.Interpretation(act, spec, [], "rules", None, 1, ai.diff_specs(current, spec))
    if re.search(r"\b(?:letters?|lettering|text|words?|font)\b", text) and (ev._DIMENSION.search(text) or re.search(r"\d", text)):
        return ask(f"Nothing was changed: the letters are sized to fill the {noun}, and stand 1.2 mm. Change the plate instead, e.g. “make it {p['height'] + 15:g} mm tall”"
                   " or “make it wider”.")
    elif ev._of_another(ev._norm(plain), old):
        return None     # "design a washer 20 mm across, 2 mm thick"
    elif re.search(r"\b(?:thick|thicker|thickness|thinner|thin)\b", text):
        return ask(f"Nothing was changed: the plate is always 3 mm thick. A {noun} has these sizes: width and height.")
    # its plate's sizes, whatever it is called: "make the sign 200 mm wide", "make the plate wider"
    res = ev.change(plain, current)
    if res is not None and res.errors:
        return ask(res.action.explanation + " " + " ".join(res.errors))
    return res


def request(message, current):
    from . import ai

    if current is not None:
        res = follow(message, current)
        if res is not None:
            return res
    if current is None:
        initials = INITIALS.fullmatch(message)      # "the letter M", "my initials MF": raised letters on a small plate
        if initials:
            res = request(f"a sign {20 + 30 * len(initials[1] or initials[2])} mm wide and 45 mm tall that says {(initials[1] or initials[2]).upper()}", None)
            if res is not None and res.spec:
                res.action.assumptions.insert(0, "The letters stand on a plate. Loose letters are not made.")
            return res
    number = HOUSE_NUMBER.fullmatch(message)
    if number:
        return request(f"a sign that says {number[1]}", current)
    whose = TAG_FOR.fullmatch(message)
    if whose and whose[2].lower() not in NOT_A_NAME and (not whose[2].islower() or not whose[2].endswith("s") or whose[2] in NAMES_IN_S):
        return request(f"a {whose[1]} that says {whose[2]}", current)
    match = re.search(f"{SIGN}|{TAG}|{KEY}", message, re.I)
    if not match:
        return None
    prefix, tail = message[:match.start()], message[match.end():]
    if re.match(NOT_ONE, tail, re.I):
        return None
    if len(message) > 2000:
        return ask("Please shorten the request and quote the text.")
    prefix, tail = re.sub(r"\s+", " ", prefix), re.sub(r"\s+", " ", tail)
    tag = not re.fullmatch(SIGN, match[0], re.I)
    words, before, after, dropped = wording(tail, prefix)
    # "a gear with a sign …", "a hook for my name tag": something else is asked for, and the sign is a detail of it
    joined = re.sub(r"\b(?:would|'d|i|we)\s+(?:really\s+)?like\b|\blooking\s+for\b", "want", prefix.replace("’", "'"), flags=re.I)
    if re.search(r"\b(?:with|and|plus|has|on|under|for|like)\s+(?:(?:an?|the|my)\s+)?$", joined, re.I) and \
            [w for w in re.findall(r"[a-z0-9']+", joined.lower()) if w not in FILLER | {"with", "plus", "has", "on", "under"}]:
        if not words:
            return None
        return ask(f"FORGE makes one part at a time. Ask for the {'name tag' if tag else 'sign'} by itself, e.g. “a {'name tag' if tag else 'sign'} that says {clean(words)[:32]}”, and for the other part in a request of its own.")
    if words is None and re.fullmatch(KEY, match[0], re.I) and not re.search(TAG, tail, re.I):
        return None  # existing blank key ring
    if words is not None and len(QUOTED.findall(message)) > 1:
        return ask("Put the whole line in one pair of quotes.")
    words = clean(words or "")
    if not words:
        return ask("What name should go on it? Say it in one line, e.g. “a keychain with the name Ana”." if tag
                   else "What should the sign say? Say it in one line, e.g. “a sign that says KEEP OUT”.")
    try:
        check_text(words)
    except ValueError as exc:
        return ask(str(exc))
    prefix, tail = before, after

    raw = QUOTED.sub(" ", prefix) + " " + re.sub(CUE, "", tail, flags=re.I)
    if current is not None:
        outside = (prefix + " " + match[0] + " " + tail).lower()
        name = re.search(f"{SIGN}|{TAG}|{KEY}", outside, re.I)
        if (re.search(r"\b(?:add|attach|put|place|mount|stick|affix|along)\b", outside)
                or ev._points_at_open(outside) or ev._attaches(outside, name, current)):
            return ev._unchanged("I can't attach lettering to the open part. Do you want a separate sign or tag?")
    # Read the pair before normalizing individual lengths so a trailing unit covers both.
    given = {}
    if re.search(rf"{NUM}{UNIT}\s*(?:(?:x|×|by)\s*\d+(?:\.\d+)?{UNIT}\s*)?(?:(?:high|tall|wide|big)\s+)?(?:letters?|lettering|text|font)\b|\b(?:letters?|lettering|text|font)\s+(?:of\s+|at\s+|are\s+|to\s+be\s+)?{NUM}", raw, re.I):
        return ask(f"The letters are sized to fill the plate. Give the plate's size instead, e.g. “a {'name tag' if tag else 'sign'} 200 mm wide and 60 mm tall that says {words}”.")
    pair = re.search(rf"{NUM}{UNIT}\s*(?:x|×|by)\s*(\d+(?:\.\d+)?){UNIT}(?![\w.])", raw, re.I)
    if pair:
        given = {"width": to_mm(float(pair[1]), pair[2] or pair[4]), "height": to_mm(float(pair[3]), pair[4])}
        raw = raw[:pair.start()] + " " + raw[pair.end():]
    instructions = ev._norm(raw)
    mode = "cut" if re.search(r"\b(?:cut|engraved?|recessed)\b", instructions) else "add"
    if re.search(r"\b(?:letters?|lettering|text|font)\b", instructions) and re.search(r"\d", instructions):
        return ask(f"The letters are sized to fill the plate. Give the plate's size instead, e.g. “a {'name tag' if tag else 'sign'} 200 mm wide and 60 mm tall that says {words}”.")
    if re.search(r"\bthick", instructions):
        return ask("The plate is always 3 mm thick. Its width and height can be chosen.")
    # Consume mounting dimensions before looking for a bare plate width.
    mounting = re.search(r"\b(?:(one|two|three|four|\d+)\s+)?(?:(\d+(?:\.\d+)?)\s*mm\s+)?"
                         r"(?:(?:screw|mounting)\s+)?(holes?)\b", instructions)
    holes = False
    if mounting:
        count, diameter, noun = mounting.groups()
        omitted = re.search(r"\b(?:without|no)\s+(?:an?\s+)?$", instructions[:mounting.start()])
        count = count or ("one" if noun == "hole" else "two")
        allowed = ("one", "1") if tag else ("two", "2")
        if omitted:
            if tag:
                return ask("A name tag needs a 6 mm hole. Would a sign work instead?")
        elif count not in allowed or (diameter and float(diameter) != (6 if tag else 4)):
            return ask("A name tag has one 6 mm hole." if tag else "A sign can have two 4 mm screw holes, or none.")
        else:
            holes = not tag
        start = omitted.start() if omitted else mounting.start()
        instructions = instructions[:start] + " " + instructions[mounting.end():]
    recipe = recipe_for(tag, words, mode, holes)
    for name, said in (("width", r"(?:wide|long)"), ("height", r"(?:tall|high)")):
        one = re.search(rf"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:mm\s*)?{said}\b", instructions)
        if one and name not in given:
            given[name] = float(one[1])
            instructions = instructions[:one.start()] + " " + instructions[one.end():]
    rest, read, _ = ev._read(recipe, instructions)
    given = {**read, **given}
    detail = re.sub(rf"\b(?:for|on)\s+(?:my|the|our|his|her|their|a)\s+(?:\w+\s+)?{PLACE}\b", " ", rest)
    allowed = FILLER | ev.POLITE | {"with", "cut", "engrave", "engraved", "recessed", "raised",
                        "letters", "lettering", "text", "in", "from", "mm", "width", "height", "length", "high"}
    unknown = [w for w in re.findall(r"[a-z']+", detail) if w not in allowed and not ai.MATERIAL_WORDS.get(w) and not ev._COLOUR.fullmatch(w)]
    if unknown:
        return ask(f"I couldn't apply “{' '.join(unknown)}”. Would a plain plate with rounded corners work?")
    leftover = ev._leftover(rest)
    if len(leftover) == 1 and re.fullmatch(r"\d+(?:\.\d+)? mm", leftover[0]) and "width" not in given:
        given["width"] = float(leftover[0].split()[0])
    elif leftover:
        return ask("Give the plate width and height in mm. Put the text in quotes.")
    p = {**recipe.defaults(), **{k: round(v, 3) for k, v in given.items()}}
    need = roomy(recipe, p, tag, words, holes)
    if need and "width" not in given:
        p["width"] = float(need)
    errors = ev._in_range(recipe, given) or recipe.limits(p)
    if errors:
        return ask(" ".join(errors))
    material, _ = ev._material(instructions, recipe, None)
    feats = recipe.build(p)
    mounting = "One 6 mm hole." if tag else "Two 4 mm screw holes." if holes else "No holes."
    act = ai.DesignAction(action="create", template="custom", name=recipe.name, material=material,
                          param_updates=[ai.ParamUpdate(name="base_shape", value="loft")],
                          features_json=json.dumps(feats),
                          explanation=f"Created a {recipe.name.lower()} with “{words}” in capitals, {ev._sizes_text(recipe, p)}.",
                          assumptions=[f"{'Raised' if mode == 'add' else 'Cut'} 1.2 mm on a 3 mm plate. {mounting}",
                                       *([f"Made it {need} mm wide, so that the letters are big enough to print."] if need and "width" not in given else []),
                                       *([] if {"width", "height"} <= set(given) else ["Unspecified sizes use FORGE's defaults."]),
                                       *(["The filament decides the colour."] if ev._COLOUR.search(instructions) else []),
                                       *([f"Read “{dropped.strip(' ,.;')}” as an instruction, not as part of the text. Put the text in quotes to keep every word."] if dropped.strip(" ,.;") else []),
                                       f"{recipe.printing} Read by fixed rules, not AI. Its sizes are in the Sizes tab; or say e.g. “make it 5 mm wider”."])
    spec, errors = ai.apply_action(act, None)
    if errors:
        return ask(" ".join(errors))
    return ai.Interpretation(act, spec, [], "rules", None, 1, ai.diff_specs(current, spec))


ev.run_late()          # changes that later modules make to this one (everyday.when_loaded)
