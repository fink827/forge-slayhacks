"""Settle a request for a new part between the phrase rules (ai.py) and the size-and-object reader (objects.py).

Deterministic code, no model. The rule, in order:

- The reader names a thing FORGE has no part type for (a hook, a winch): nothing is built; a short question.
- The phrase rules built a part of the kind the sentence asks for, with every stated size in it: that part stands,
  exactly as before.
- The phrase rules built something else, or left a stated size out: the reader's part is used when it placed every
  size; otherwise the request is asked about, naming the size or the word in the way.
- The phrase rules asked or declined: the reader's part is used when it placed every size and no word of the
  sentence asks for a shape FORGE cannot make; a question of the phrase rules' own stays as it was.
"""
from __future__ import annotations

import json
import re

from . import objects, refusals
from .templates import TEMPLATES

# words the "Not understood, so ignored" line leaves out: they say who is asking and how, never what the part is
_CHATTER = frozenset("""
anyone anybody someone somebody got get gets getting maybe perhaps bit bits gimme gotta wanna gonna pls plz please thanks thx cheers
hi hello hey ok okay sorry kindly possible possibly chance way idea ideas think thinking thought guess reckon suppose hoping hope
looking hunting searching trying tried try after lost missing broke broken cracked snapped fell gone old new little tiny small big
large huge chunky simple plain basic regular normal ordinary nice good great lovely proper decent whatever something anything thing things
stuff kind sort type one ones those them these that this there here now then just only really actually basically literally
kids kid son daughter grandson granddaughter wife husband dad mum mom friend
retired retiring hobby model toy making make made build built building draw drawing show showing see seeing look looks
want wants wanted need needs needed like likes liked love would could should might must will shall can may
my our your his her their its mine ours me us you he she they we it im id ive ill were youre
am is are was be been being do does did done have has had having say says said tell tells told ask asks asked
collected collect bought buy use uses used using keep keeps kept put puts go goes going went come comes
""".split())


def _why_not_built(first) -> str:
    return (first.help or {}).get("reason", "") if first.help else ""


def _question(text: str, options: list[tuple[str, str]], current: dict | None = None, action: str = "clarify", hint: bool = False):
    """A short question as the page shows it: what is in the way, the question, the nearest things FORGE makes."""
    from .ai import DesignAction, Interpretation
    parts = re.split(r"(?<=[.?!])\s+", text.strip())
    ask = parts[-1] if parts[-1].endswith("?") else ""
    said = " ".join(parts[:-1]) if ask else text.strip()
    h = refusals.help_for(current, said)
    h["makes"], h["question"] = "", ask
    if options:
        h["jobs"].insert(0, {"id": "alternative", "label": "Nearest part FORGE makes",
                             "parts": [{"label": label, "prompt": prompt} for label, prompt in options]})
    said = text.strip()
    if action == "unsupported" and hint:
        h["makes"] = "Here is what it can make:"
        said += " " + h["makes"]
    if hint and h["hint"] not in said:
        said += f" ({h['hint']})"
    return Interpretation(DesignAction(action=action, explanation=said), None, engine="rules", help=h)


def _material(text: str) -> str:
    from .ai import MATERIAL_WORDS
    low = text.lower()
    return next((mid for w, mid in MATERIAL_WORDS.items() if mid and re.search(rf"\b{w}\b", low)), "")


def _built(r: objects.Reading, message: str):
    """The reader's part as an Interpretation, or None when the engine's own limits refuse it."""
    from .ai import DesignAction, Interpretation, ParamUpdate, RuleInterpreter, apply_action, diff_specs
    tpl = TEMPLATES[r.template]
    act = DesignAction(action="create", template=r.template, name=tpl.name, material=_material(message),
                       param_updates=[ParamUpdate(name=k, value=v) for k, v in r.params.items()],
                       features_json=json.dumps(r.features) if r.features is not None else "",
                       assumptions=list(r.notes))
    spec, errors = apply_action(act, None)
    if errors:
        return None, errors
    changes = diff_specs(None, spec)
    act.explanation = RuleInterpreter._explain(act, tpl, changes, [])
    if r.lead:
        act.explanation = " ".join(r.lead) + " " + act.explanation
        act.assumptions.extend(r.lead)
    return Interpretation(act, spec, [], "rules", None, 1, changes), []


def _tidy(first, message: str):
    """Leave the "Not understood, so ignored" line to the words that could matter: not "anyone", "got", "maybe"."""
    notes = first.action.assumptions
    for i, a in enumerate(notes):
        if not a.startswith("Not understood, so ignored: "):
            continue
        body = a[len("Not understood, so ignored: "):].rstrip(".").rstrip("…")
        words = [w for w in body.split(", ") if w not in _CHATTER and not (w == "shelf" and first.action.template == "bracket")]
        if words:
            notes[i] = "Not understood, so ignored: " + ", ".join(words) + ("…" if a.endswith("…") else "") + "."
        else:
            del notes[i]
        break
    return first


def settle(message: str, first):
    """`first` is what the phrase rules made of `message` with no part open. Returns the Interpretation to give."""
    opening = refusals.opening_reply(message, None)
    if opening:
        return opening
    return refusals.finish_reply(message, _settle_part(message, first))


def _settle_part(message: str, first):
    if first.action.action not in ("create", "clarify", "unsupported"):
        return first
    plain = first.spec is None and first.help is None and not first.errors
    if plain and first.action.action == "clarify" and not _vague(first):
        return first            # a precise reply of the phrase rules ("1/0 is not a size", "FORGE cuts metric threads")
    try:
        r = objects.read(message)
    except Exception:           # the reader must never be the reason a request fails
        return _tidy(first, message)
    if first.errors and not (r.unmade and r.obj is None) and r.kind != "build":
        return first            # the engine's own limits refused it: its reasons are the reply
    spec = first.spec if (first.spec is not None and not first.errors) else None
    if r.kind == "build":
        shape = refusals.unsupported_shape(" " + r.scan.text.strip() + " ") if r.scan else None
        if shape and not (r.obj and r.obj.allows and re.fullmatch(r.obj.allows, shape[0])):
            r = objects.Reading("none", r.obj, r.head, scan=r.scan)      # a shape word the part cannot have: not built
    stated = {u.name: u.value for u in first.action.param_updates} if spec is not None else None
    stopped = refusals.unsupported_shape(" " + r.scan.text.strip() + " ") if (spec is None and r.scan) else None
    declared = " ".join(a for a in first.action.assumptions if a.startswith("Not used")) if spec is not None else ""
    verdict = objects.judge(r, spec, stated, stopped[0] if stopped else "", declared, first.action.explanation)
    if verdict == "keep":
        return _short(_tidy(first, message), r)
    if r.kind == "build":
        made, errors = _built(r, message)
        if made is not None:
            return made
        if spec is not None:
            return _question(f"I read this as {objects._a(r.head)}, but it can't be built as asked: {' '.join(errors)}", _options(r))
        return first
    if r.kind == "ask":
        if spec is None and first.action.explanation.startswith("To build the washer I also need"):
            return _short(first, r)        # "washer for a bolt 20 mm outside": the phrase rules know the size is the washer's
        theirs = bool(first.help) and any(j.get("id") == "alternative" for j in first.help.get("jobs", []))
        mine = r.obj is not None and r.obj.make is not None and not theirs       # an object this table reads in full
        if spec is None and not _generic(first) and verdict != "use" and not mine and not (r.unmade and r.obj is not None and _unnamed(first)):
            return _short(first, r)        # the phrase rules already ask about this one in their own words
        # A clearly named unavailable object is a refusal. An incomplete size is a question.
        unavailable = r.unmade and r.obj is None
        return _question(r.question, _options(r), action="unsupported" if unavailable or first.action.action == "unsupported" else "clarify",
                         hint=unavailable)
    # the phrase rules' part leaves a stated size out, and the reader has no better reading: ask, do not build
    lost = [s for s in objects.missing_sizes(r.scan, spec) if not objects._said_unused(s, declared)] if (r.scan and spec) else []
    if not lost:
        return _short(_tidy(first, message), r)
    said = objects._join([s.shown() for s in lost])
    name = TEMPLATES[spec["template"]].name
    return _question(f"I read this as {objects._a(r.head or name)}, but I can't tell which size {said} "
                     f"{'is' if len(lost) == 1 else 'are'}. Say {'it' if len(lost) == 1 else 'each'} with its name, e.g. “40 mm long”.",
                     _options(r))


def _options(r: objects.Reading) -> list[tuple[str, str]]:
    if r.options:
        return r.options
    if r.obj is not None and r.obj.example:
        return [(f"Example: {r.obj.label}", r.obj.example)]
    return []


def _vague(first) -> bool:
    return False


def _short(first, r: objects.Reading):
    """A reply of the phrase rules with nothing built, cut to what the person has to read: the reason and the
    question. The list of everything FORGE makes stays on the page's buttons, not in the sentence."""
    if first.spec is not None and not first.errors:
        return first
    if first.errors:
        return first
    h = first.help
    if not h or _generic(first):
        return first
    reason = h["reason"].strip()
    detail = re.search(r"The word “([^”]+)” later in the request matches (.+?), but only as a detail", reason)
    if detail:
        subject = refusals.named_thing(reason.partition("“")[2].partition("”")[0])
        what = f"“{subject}”" if subject else "that design"
        reason = (f"FORGE can't build {what}. The word “{detail[1]}” later in the request appears only as a detail of something else. "
                  f"Did you want the {detail[2]} on its own?")
        h["reason"] = reason
    first.action.explanation = (reason if reason.endswith("?") else f"{reason} {h['question']}".strip()) + f" ({h['hint']})"
    h["makes"] = ""
    if reason.endswith("?"):
        h["question"] = ""
    return first


def _generic(first) -> bool:
    """The phrase rules' refusal names nothing of its own: only that some words are unknown."""
    why = _why_not_built(first)
    return not why or why.startswith(("Which mechanical part", "FORGE can't make “", "That didn't name")) or (_unnamed(first) and "only as a detail of something else" not in why)


def _unnamed(first) -> bool:
    """The phrase rules found no part named in the request, and say only that."""
    return "not something FORGE knows" in _why_not_built(first)
