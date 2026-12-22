"""Every clause of a request to the parser in ai.py is applied, or named in the reply as not done.

These rules live in their own file because ai.py's word list is made from its own strings: a word here
("magnet") is not a word the parser can do something with."""
from __future__ import annotations

import re
from contextvars import ContextVar
from typing import Any

from .parsing import NUM, UNIT

_NUMBERS = "twelve eleven seven three eight four five nine one two six ten".split()
# Things people ask to have added. A number beside one that the open part does not have ("add 6 mm feet") is that
# thing's size, never a size of the part.
_THINGS = (r"(?:set ?screws?|grub ?screws?|key ?ways?|key slots?|logos?|washers?|foot|feet|handles?|hooks?|lids?|ribs?|grooves?|pins?|nuts?|"
           r"magnets?|springs?|threads?|text|labels?|knobs?|clips?|notch(?:es)?|pockets?)")
_THINGS_READ = {"bracket": ("rib",), "sheet_metal_bracket": ("rib",)}     # words a part's own rules read under another name
_HOW_MANY = rf"(?:an?|another|some|\d+|{'|'.join(map(re.escape, _NUMBERS))})"


def _own_words(tpl) -> set[str]:
    text = " ".join([tpl.name, tpl.description, tpl.example_prompt, *tpl.keywords, *_THINGS_READ.get(tpl.id, ())]
                    + [" ".join([p.name, p.label, p.description, *p.options, *p.aliases]) for p in tpl.params])
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", text.lower().replace("_", " "))}


def _lacks(tpl, thing: str) -> bool:
    """True when nothing this part type has is called by that name."""
    return not {w.rstrip("s") for w in re.findall(r"[a-z]+", thing.replace("keyway", "key way"))} <= _own_words(tpl)


def hide_what_it_lacks(t: str, tpl) -> str:
    """A change without the things the part can't have, so that no rule takes their numbers: "add 4 mm holes" on a gear
    is not its bore, and "add 6 mm feet" on a standoff is not its length. `_not_done` then names them in the reply."""
    size = rf"(?:{NUM}{UNIT}\s+)?"
    for m in list(re.finditer(rf"(?:^\s*|\b(?:add|with|and|plus|use|put)\s+|,\s*)(?:in\s+)?(?:{_HOW_MANY}\s+)?{size}(?:[a-z]+\s+)?(?P<thing>{_THINGS})\b(?!\s+holes?)"
                              rf"|\b(?:make|set|change)\s+(?:the|its)\s+(?P<named>{_THINGS})\s+(?:to\s+(?:be\s+)?)?{NUM}{UNIT}", t)):
        if _lacks(tpl, m["thing"] or m["named"]) or (tpl.id == "custom" and re.search(r"\bwashers?$", m[0])):
            t = t.replace(m[0], " , ", 1)
    if tpl.id != "custom":      # its holes are placed one by one; the other parts have a set of their own
        for m in list(re.finditer(rf"\b(add|drill|with)\s+(?:in\s+)?({_HOW_MANY})\s+{NUM}{UNIT}\s+holes?\b(?!\s+(?:in|on|per|through|at)\b)", t)):
            if not m[4] or (tpl.id == "mounting_plate" and m[2] not in ("a", "an", "another", "one", "1")):
                continue
            if m[1] != "with" or tpl.id in ("enclosure", "threaded_fastener"):
                t = t.replace(m[0], " , ", 1)
    return t


_CLAUSE = re.compile(r"\s*(?:[,;]|\.(?=\s|$))\s*(?:(?:and|with|but|then|also|plus)\s+)*|\s+(?:and|with|but|then|also|plus)\s+(?:(?:with|then|also)\s+)*|\s+(?=add\s)", re.I)
_MOST = 20      # clauses read one by one: each takes a few hundredths of a second
_NO_REQUEST = re.compile(r"\s*(?:because|since|so\s+(?:that|it|i)|it(?:'s|\s+(?:is|was|will|has|should|must|needs?))|this\s+is|which|thanks?|thank\s+you|please|i\s+(?:think|like|need\s+it))\b", re.I)
_CHECKING: ContextVar[bool] = ContextVar("forge_checking_clauses", default=False)
_FILLER = {"add", "include", "cut", "set", "change", "it", "ok", "okay", "now", "please", "again", "bit", "little"}


def _signature(res: Any) -> tuple:
    act = res.action
    return (act.action, act.template, act.material, act.features_json, tuple((u.name, u.value) for u in act.param_updates),
            tuple(a for a in act.assumptions if not a.startswith(("Not used: ", "Not understood, "))))


def _not_done(message: str, current: dict | None, res: Any, read: Any, tpl) -> list[str]:
    """The clauses of a request that made no difference: reading it without one gives the same answer, and so
    nothing in the reply speaks of it. The reply names them, instead of saying only what was changed."""
    marks = [(m.start(), m.end()) for m in _CLAUSE.finditer(message)]
    clauses = [(a, b) for a, b in zip([0, *[e for _, e in marks]], [*[a for a, _ in marks], len(message)]) if message[a:b].strip()]
    if len(clauses) < 2:
        return []
    from .ai import NUM_WORDS, STOPWORDS, _known, _vocabulary

    out: list[str] = []
    whole, vocab = _signature(res), _vocabulary()
    for i, (a, b) in enumerate(clauses):
        said = message[a:b].strip(" .!?")
        words = [w for w in re.findall(r"[a-z][a-z'-]+", said.lower()) if w not in _FILLER and w not in STOPWORDS]
        counted = bool(re.search(r"\d", said)) or any(w in NUM_WORDS for w in re.findall(r"[a-z]+", said.lower()))
        if _NO_REQUEST.match(said) or not (words or counted) or (words and not counted and not any(_known(w, vocab) for w in words)):
            continue        # a reason, filler, or only words that are already listed as not understood
        if current is None:     # a new part's request is also a description: only a thing it lacks or a number is a request
            thing = re.search(rf"\b{_THINGS}\b", said.lower())
            load = re.search(r"\d\s*(?:kgs?|kilo\w*|g|grams?|n|newtons?|lbs?|pounds?)\b", said.lower())     # has a note of its own
            if i == 0 or not (thing and _lacks(tpl, thing[0]) or counted and not load):
                continue
        # without the clause and the word that joins it to the rest
        rest = message[:clauses[i - 1][1]] + " " + message[b:] if i else message[clauses[1][0]:]
        without = read(rest, current)
        if without.spec is None or _signature(without) != whole:
            continue
        if current is not None:     # said twice, or already so: it was read
            alone = {(u.name, u.value) for u in read(said, current).action.param_updates}
            if alone and alone <= {(u.name, u.value) for u in res.action.param_updates}:
                continue
        out.append(said if len(said) <= 80 else said[:77] + "…")
    return out


def name_what_was_not_done(message: str, current: dict | None, res: Any, read: Any) -> None:
    """Adds the clauses that were not applied to the reply. `read` is the parser itself, without this step."""
    from .templates import TEMPLATES

    act = res.action
    if _CHECKING.get() or res.spec is None or res.errors or act.action not in ("create", "modify") or act.template not in TEMPLATES:
        return
    open_part = current if act.action == "modify" else None
    if len(_CLAUSE.findall(message)) > _MOST:
        act.explanation += " That was a long message, and FORGE did not check that every part of it was done: compare it with the list above."
        return
    token = _CHECKING.set(True)
    try:
        missed = _not_done(message, open_part, res, read, TEMPLATES[act.template])
    finally:
        _CHECKING.reset(token)
    if missed:
        act.explanation += (" Not done: " + ", ".join(f"“{c}”" for c in missed) + ". I couldn't read " + ("that" if len(missed) == 1 else "those")
                            + (" as a change to this part." if open_part else " as something this part can have."))
