"""One line of raised letters on an everyday object with a flat face: "a coaster that says HOME", "a heart with the name Ana".
The line is sized to the face and follows it when the object changes size. The CAD kernel checks that every stroke stands on the face."""
from __future__ import annotations

import json
import math
import re

from . import everyday as ev
from . import everyday_text as tx
from .everyday_parts import _HEART
from .lettering import MIN_HEIGHT, check_text

DEPTH = 0.8


def _in_circle(x: float, y: float, z: float, r: float, wide: float):
    return x, y, z, 2 * (r - 1) / math.hypot(wide, 1)


def _in_box(x: float, y: float, z: float, a: float, b: float, wide: float):
    return x, y, z, min(b, a / wide)


def _in_heart(p: dict, wide: float, top: float):
    """Between the two sides running down to the point: the lower the line starts, the narrower it must be."""
    h = p["width"] / _HEART / math.sqrt(2)           # the heart is `h` wide on each side of its middle, at the height h
    low = top * wide / (1.88 + wide)
    if low <= h:
        tall = top - low
    else:
        tall = min(1.88 * h / wide, top - h)
        low = (top + h - tall) / 2
    return 0.0, low + tall / 2, p["thickness"], tall


def _h(p: dict) -> float:
    return p["width"] / _HEART / math.sqrt(2)


def _on_shape(x, y, length, height):
    """A rectangle inside the silhouette, in hundredths of its width, clear of the ring hole."""
    def room(p, wide):
        s = p["width"] / 100
        return _in_box(x*s, y*s, p["thickness"], length*s, height*s, wide)
    return room


_SHAPE_ROOM = {
    "crescent_moon": (27, 0, 44, 40),
    "lightning_bolt": (0, 0, 68, 20),
    "arrow": (0, 0, 62, 20),
    "cross": (0, 15, 92, 14),
    "flower": (0, -5, 68, 32),
    "fish": (0, 0, 44, 28),
    "cat_face": (0, -24, 68, 12),
    "dog_bone": (4, 0, 58, 18),
    "peace_symbol": (0, 19, 10, 28),
    "puzzle_piece": (5, 4, 46, 40),
    "butterfly": (0, 0, 60, 26),
    "bow_tie": (0, 0, 60, 18),
}


# recipe → (sizes, the line's width over its height) → where its middle stands and the height that fits
FACES = {
    **{key + suffix: _on_shape(*room) for key, room in _SHAPE_ROOM.items() for suffix in ("", "_charm")},
    "paperweight": lambda p, w: _in_circle(0, 0, .23*p["diameter"], .28*p["diameter"], w),
    "garden_marker": lambda p, w: _in_box(0, p["length"]-14, 3, 72, 22, w),
    "tower_block": lambda p, w: _in_box(0, 0, p["length"]/5, p["length"]-4, p["length"]/3-4, w),
    "money_clip": lambda p, w: _in_box(p["length"]/2, 0, 10, p["length"]-8, 18, w),
    "toy_table": lambda p, w: _in_box(0, 0, p["height"], 1.4*p["height"], .52*p["height"], w),
    "top_hat": lambda p, w: _in_circle(0, 0, p["height"], .57*p["height"], w),
    "cake_topper": lambda p, w: _in_box(0, p["length"]-14, 3, 72, 22, w),
    "fridge_magnet": lambda p, w: _in_box(0, 0, 5, p["width"] - 6, p["height"] - 6, w),
    "pendant": lambda p, w: _in_circle(0, -2.5, p["thickness"], p["diameter"] / 2 - 4.5, w),
    "coaster": lambda p, w: _in_circle(0, 0, p["height"] - p["recess"], p["diameter"] / 2 - p["rim"], w),
    "heart": lambda p, w: _in_heart(p, w, 1.85 * _h(p)),
    "heart_charm": lambda p, w: _in_heart(p, w, 1.5 * _h(p) - 3.5),
    "star": lambda p, w: _in_circle(0, 0, p["thickness"], 0.235 * p["width"], w),
    "star_charm": lambda p, w: _in_circle(0, 0, p["thickness"], min(0.235 * p["width"], 0.28 * p["width"] - 2.5), w),
    "hexagon": lambda p, w: _in_circle(0, 0, p["thickness"], p["width"] / 2, w),
    "bookmark": lambda p, w: _in_box((p["length"] - 14) / 2, 0, p["thickness"], p["length"] - 26, p["width"] - 8, w),
    "medal": lambda p, w: _in_circle(0, 0, p["thickness"] - 1, p["diameter"] / 2 - 2, w),
    "coin": lambda p, w: _in_circle(0, 0, p["thickness"] - 0.6, p["diameter"] / 2 - 1.6, w),
    "checker": lambda p, w: _in_circle(0, 0, 4.8, 0.75 * p["diameter"] / 2, w),
    "cube": lambda p, w: _in_box(0, 0, p["edge"], p["edge"] - 4, p["edge"] - 4, w),
    "guitar_pick": lambda p, w: _in_box(0, 22, p["thickness"], 20, 12, w),
}
ENGRAVED = re.compile(r"\b(?:engraved\s+with|with\s+(?:(?:the|my|our|his|her|their|a)\s+)?(?:numbers?|letters?|initials?))\b", re.I)
NO_NAME = re.compile(r"(?:(?:my|our|his|her|their|a|the|your)\s+)?(?:own\s+)?(?:name|initials|text|words?|something|message|quote)?", re.I)


def line(recipe, p: dict, words: str) -> dict | None:
    """The text feature for that line at those sizes, or None when its letters would be too small to print."""
    wide = (6 * len(words) - 1) / 7
    x, y, z, tall = FACES[recipe.id](p, wide)
    tall = math.floor(100 * min(tall, 60)) / 100
    return None if tall < MIN_HEIGHT else dict(op="text", text=words, x=ev._r(x), y=ev._r(y), z=ev._r(z), height=tall, depth=DEPTH, mode="add", centered=True)


def refit(recipe, p: dict, tail: list[dict]) -> list[dict]:
    """The features added after the recipe's own, with a line of letters moved to the face as it is now."""
    if recipe.id not in FACES:
        return list(tail)
    return [_fitted(recipe, p, f["text"]) if f.get("op") == "text" and f.get("depth") == DEPTH and f.get("mode", "add") == "add" else f for f in tail]


def _fitted(recipe, p: dict, words: str) -> dict:
    """The line at those sizes, or a DesignError that says from which size on it fits."""
    made = line(recipe, p, words)
    if made:
        return made
    from .engine import DesignError

    size = recipe.size(ev.PRIMARY[recipe.id])
    need = next((v for v in range(math.ceil(p[size.name]), int(size.hi) + 1) if line(recipe, {**p, size.name: float(v)}, words)), None)
    raise DesignError(f"“{words}” would be too small to print at that size. " + (f"It needs a {size.label} of at least {need} mm. " if need else "")
                         + "Use fewer letters, or say “remove the text” first.")


def _with_line(spec: dict, recipe, p: dict, tail: list[dict], words: str):
    """(features, sizes, what was enlarged) or a reason it can't be done."""
    grown = ""
    p = dict(p)
    size = recipe.size(ev.PRIMARY[recipe.id])
    before = p[size.name]
    while line(recipe, p, words) is None:
        if size.name == "thickness" or p[size.name] + 5 > size.hi:
            return None, p, f"“{words}” is too long for the {recipe.name.lower()}: the letters would be too small to print. Use fewer letters, or ask for “a sign that says {words}”."
        p[size.name] += 5
    if p[size.name] != before:
        grown = f"The {size.label} is {p[size.name]:g} mm instead of {before:g}, so that the letters are big enough to print."
    return [*recipe.build(p), *refit(recipe, p, tail), line(recipe, p, words)], p, grown


def _literal(words: str, message: str) -> str:
    """Quoted words stand as they were typed; others lose what belongs to the request ("the name Ana", "HOME on top")."""
    return tx.clean(words) if any(words in q for m in tx.QUOTED.finditer(message) for q in m.groups() if q) else _clean(words)


def _clean(words: str) -> str:
    words = re.sub(r"\s+(?:(?:written|printed|engraved|raised)\s+)?(?:on|in|across)\s+(?:it|top|the (?:front|top|face|middle|center|centre))\b.*$", "", " " + words, flags=re.I)
    return re.sub(r"^(?:the\s+)?(?:name|text|words?|letters?|initials?|number)\s+(?=\S)", "", tx.clean(words).strip(" .,;:"), flags=re.I)


def request(message: str, current: dict | None, read) -> "object | None":
    """The object with its line, or the question for the words. `read` is the reader itself, for the request without them."""
    from . import ai

    if current is not None:
        done = follow(message, current)
        if done is not None:
            return done
    quotes = [m.span() for m in tx.QUOTED.finditer(message)]
    said = ENGRAVED.sub(lambda m: m[0] if any(a <= m.start() < b for a, b in quotes) else "that says", message)
    text = ev._norm(said)
    found = ev.find(text)
    if found is None or found[0].id not in FACES or len(message) > 600 or ev._QUESTION.search(text) or not ev._asks_for(text, found[1]):
        return None
    at = re.search(found[0].subject, said, re.I)
    if at is None:
        return None
    words, before, after, _ = tx.wording(said[at.end():], said[:at.start()])
    if words is None:
        return None
    words = _literal(words, message)
    name = found[0].name.lower()
    if NO_NAME.fullmatch(words):
        return tx.ask(f"What should it say? Say it in one line, e.g. “{ev._article(found[0].name)} that says Ana”.")
    try:
        check_text(words)
    except ValueError as exc:
        return tx.ask(str(exc))
    base = read(re.sub(r"\bon (?:it|top)\b", " ", f"{before}{at[0]} {after}").strip())
    made = ev.recipe_of(base.spec) if base.spec and not base.errors else None
    if made is None:
        return base
    if made[0].id != found[0].id:
        return None
    feats, p, note = _with_line(base.spec, *made, words)
    if feats is None:
        return tx.ask(note)
    act = base.action
    if p != made[1]:                                             # enlarged for the letters: the notes say the sizes it has now
        m = base.spec.get("material") or "pla"
        now = dict(zip(made[0].notes(made[1], m), made[0].notes(p, m)))
        act.assumptions = [now.get(a, a) for a in act.assumptions]
    act.features_json = json.dumps(feats)
    spec, errors = ai.apply_action(act, None)
    if errors:
        return tx.ask(" ".join(errors))
    act.explanation = f"Created {ev._article(name)} with “{words}” in capitals: {ev._sizes_text(made[0], p)}."
    act.assumptions = [f"The letters stand {DEPTH:g} mm above the face and are {feats[-1]['height']:g} mm tall. The sizes above are without them.", *([note] if note else []),
                       *(a.replace(" No text or picture.", "").replace("A blank with", "A disc with").replace("A blank face with", "A face with").replace("Print turned over, on the table top.", "Print on its side, not on the letters, with supports.") for a in act.assumptions if not a.startswith("No size was given"))]
    return ai.Interpretation(act, spec, [], "rules", None, 1, ai.diff_specs(current, spec))


_TAKE_OFF = re.compile(r"\W*(?:(?:please|now|ok|okay|can you|could you)\s+)*(?:(?:remove|delete|erase|take off|get rid of|take away|clear)|(?:(?:make|i want|i'd like)\s+(?:it|this)\s+)?(?:with\s+)?(?:no|without))"
                       r"\s+(?:(?:the|this|that|its|any|all|my|raised|of)\s+)*(?:text|words?|letters?|lettering|name|writing)(?:\s+(?:from|on|off|of)\s+(?:it|this|(?:the|my)\s+(?P<where>\w+)))?(?:\s+please)?\W*", re.I)
# "put ribs on it" asks for a feature, not for the word RIBS: letters need a word that says so, quotes or capitals
_LETTERS = re.compile(r"\b(?:says?|saying|reads?|text|words?|name|named|letters?|lettering|initials?|writing|write|engrave)\b", re.I)
_CAPITALS = re.compile(r"\W*(?:please\s+)?(?:add|put)\s+(?:the\s+)?[A-Z][A-Z0-9&' -]*[A-Z0-9]\s+(?:on|in)\b", re.S)

_A_NAME = re.compile(r"\W*(?:[Pp]lease\s+)?(?:[Aa]dd|[Pp]ut)\s+(?:the\s+)?([A-Z][a-z'’-]+)\s+(?:on|in)\b")


def _named(message: str) -> bool:
    """"put Ana on it": a word with a capital that names nothing FORGE makes."""
    from .ai import unknown_words

    m = _A_NAME.match(message)
    return bool(m and unknown_words(m[1].lower()))


def follow(message: str, current: dict):
    """The words of the open object: put on, changed or taken off. None for any other request."""
    from . import ai

    made = ev.recipe_of(current)
    if made is None or made[0].id not in FACES or ev._QUESTION.search(ev._norm(message)):
        return None
    recipe, p, tail = made
    old = next((f for f in tail if f.get("op") == "text"), None)
    rest = [f for f in tail if f is not old]
    off = _TAKE_OFF.fullmatch(message) if old else None
    if off and (not off["where"] or off["where"].lower() in ev._words(recipe) | {"top", "front", "face", "part", "object", "thing", "piece", "surface", "design", "model"}):
        feats, note = [*recipe.build(p), *rest], f"Removed “{old['text']}”."
    else:
        text = ev._norm(message)
        other = ev.find(text)
        if other and ev._asks_for(text, other[1]) and not ev._points_at_open(text):
            return None
        say = tx._SAY.search(message)
        if say and any(m.start() < say.start() < m.end() for m in tx.QUOTED.finditer(message)):
            say = None                                           # a sign "IT SAYS HOT" is another thing, with its own words
        new = tx._RENAME.search(message) or say or re.search(
            r"^\W*(?:please\s+)?(?:add|put|write|engrave)\s+(?:the\s+)?(?:(?:text|words?|name|letters?|initials?)\s+)?(?=[\"“']|\S+\s+on\b|.*\b(?:text|words?|name|letters?|initials?)\b)(.+)$", message, re.I)
        q = tx.QUOTED.match(new[1].strip()) if new else None
        if not new or not q and (not _LETTERS.search(message) and not _CAPITALS.match(message) and not _named(message)
                                 or re.search(r"\b(?:hole|fillet|chamfer|slot|pocket|boss|thread)", new[1], re.I)):
            return None
        words = tx.clean(next(g for g in q.groups() if g is not None)) if q else _clean(tx.split(new[1])[0])
        if NO_NAME.fullmatch(words):
            return tx.ask("Nothing was changed. What should it say? Say e.g. “make it say Ana”.")
        try:
            check_text(words)
        except ValueError as exc:
            return tx.ask("Nothing was changed. " + str(exc))
        feats, p, note = _with_line(current, recipe, p, rest, words)
        if feats is None:
            return tx.ask("Nothing was changed. " + note)
        note = (f"Changed the text “{old['text']}” → “{words}”." if old else f"Added “{words}” in raised capitals.") + (" " + note if note else "")
        if re.search(r"\b(?:engrav|etch|carv)", message, re.I):
            note += " The letters are raised: FORGE doesn't engrave this object."
    act = ai.DesignAction(action="modify", template="custom", features_json=json.dumps(feats), explanation=note, assumptions=[ev.BY_RULES])
    spec, errors = ai.apply_action(act, current)
    return tx.ask(" ".join(errors)) if errors else ai.Interpretation(act, spec, [], "rules", None, 1, ai.diff_specs(current, spec))
