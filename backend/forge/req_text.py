"""Requirements from a sentence: "it must hold 8 kg with a safety factor of 2 and weigh under 20 g"
→ the requirements object `forge/requirements.py` checks.

Rules only, no AI. Each clause is read from left to right. A phrase that is not one of the patterns
below ends the reading of its clause, and the rest of that clause is listed back in `unread`: a
condition is never dropped, and a number is never taken for a requirement because of what stands
beside it ("5 kg per hole", "5 Nm", "a 608 bearing").

`is_requirement` decides whether a chat message states a requirement or asks for something else.
"it must hold 8 kg" states one. "make it hold 8 kg" (sized by the optimiser), "will it hold 8 kg?"
(an analysis) and "it should be 5 mm thick" (an edit) do not."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .materials import MATERIALS
from .parsing import to_mm
from .templates import TEMPLATES

LB_KG = 0.45359237        # exact, by definition
OZ_G = 28.349523125       # exact, by definition
LBF_N = 4.4482216152605   # exact, by definition
DEFAULT_SF = 2.0


@dataclass
class Parsed:
    requirements: dict = field(default_factory=dict)
    unread: list[str] = field(default_factory=list)   # said, but not understood as a requirement
    notes: list[str] = field(default_factory=list)    # what was assumed


# ----------------------------------------------------------------------------- vocabulary
_N = r"(\d+(?:\.\d+)?)(?!\d|\.\d)"  # the whole number, never its first digits
_MASS = r"(kgs?|kilos?|kilograms?|kilogrammes?|g|grams?|grammes?|lbs?|pounds?|oz|ounces?)\b(?!\s*[/·*^])"
_FORCE = r"(kn|kilonewtons?|n|newtons?|lbf|kgs?|kilos?|kilograms?|kilogrammes?|g|grams?|grammes?|lbs?|pounds?|oz|ounces?)\b(?!\s*[/·*^])"
_LEN = r"(mm|millimet(?:er|re)s?|cm|centimet(?:er|re)s?|in|inch(?:es)?|\")(?![a-z0-9])"
_LIM = (r"(?:no\s+more\s+than|not\s+more\s+than|no\s+greater\s+than|at\s+most|less\s+than|under|below|up\s+to|within|"
        r"max(?:imum)?(?:\s+of)?|<=?|≤)")
_GE = r"(?:at\s+least|no\s+less\s+than|not\s+less\s+than|more\s+than|over|above|min(?:imum)?(?:\s+of)?|>=?|≥)"
_HOLD = (r"(?:(?:strong\s+enough\s+(?:for|to\s+(?:hold|support|carry|take|withstand|bear|handle)))|"
         r"hold(?:s|ing)?|support(?:s|ing)?|carr(?:y|ies|ying)|tak(?:es?|ing)|withstand(?:s|ing)?|bear(?:s|ing)?|"
         r"handl(?:es?|ing)|surviv(?:es?|ing)|resist(?:s|ing)?)")
_BEND = r"(?:deflect(?:ion|s|ing)?|bend(?:s|ing)?|sag(?:s|ging)?|flex(?:es|ing)?)"
_DIM = rf"{_N}\s*(?:{_LEN})?"
_DIMS = rf"{_DIM}\s*(?:x|by)\s*{_DIM}\s*(?:x|by)\s*{_DIM}(?!\s*(?:x|by)\s*\d)"
_BOX = r"(?:\s+(?:box|space|envelope|volume|(?:print\s+)?bed|printer)\b)?"
_MATERIALS = [  # longest names first
    (r"stainless(?:\s+steel)?(?:\s+304)?", "ss304"), (r"(?:mild\s+)?steel(?:\s+1018)?", "steel1018"),
    (r"alumini?um(?:\s+6061)?(?:[\s-]t6)?", "al6061"), (r"polycarbonate", "pc"), (r"delrin|pom|acetal", "pom"),
    (r"nylon(?:\s+(?:pa)?12)?|pa12", "nylon"), (r"petg", "petg"), (r"pla", "pla"), (r"abs", "abs"), (r"asa", "asa"),
    (r"tpu(?:\s+95a)?", "tpu"), (r"brass", "brass")]

# words that carry no condition of their own
_FILLER = re.compile(r"\s*(?:it|this|that|which|must|has|have|had|to|needs?|should|shall|ought|able|be|is|are|an?|the|its|"
                     r"part|also|please|with|in|at(?!\s+(?:most|least)\b)|made|out|of|from|printed|then|so|overall|total|ok|okay|thanks)\b|\s*[:\-–()!.]")
_SPLIT = re.compile(r"[;,\n]|\.(?=\s|$)|\b(?:and|but|while|plus|yet)\b")

# a load followed by one of these is not a load on the whole part, or not a minimum
_LOAD_BAD = re.compile(r"\s*(?:-|per\b|each\b|every\b|apiece\b|at\s+most\b|max|or\s+less\b|or\s+\d|to\s+\d|"
                       r"(?:on|at|in|for|from)\s+(?:each|every|both|all)\b)")

_HOLDS = re.compile(rf"({_HOLD})\s+(?:(?:at\s+least|up\s+to|about|around|an?|the|my|static|load|weight|force|of|minimum)\s+)*{_N}\s*{_FORCE}"
                    r"(?:\s+(?:of\s+)?(?:load|weight|force)\b)?(?:\s+without\s+(?:breaking|failing|snapping)\b)?")
_LOAD = re.compile(rf"(under|with|at|for)?\s*(?:an?\s+)?(?:(load|force)\s+(?:of\s+)?)?{_N}\s*{_FORCE}(\s+(?:load|weight|force)\b)?")
_SF = re.compile(r"(?:min(?:imum)?\s+)?(?:safety\s+factor|factor\s+of\s+safety|sf|fos)\b\s*(?:of|=|:|is|must\s+be)?\s*"
                 rf"(?:{_GE}\s*)?{_N}(?![\d.]*\s*(?:mm|cm|kg|g|n|lb|%|percent)\b)(?!\s*%)"
                 r"(?!\s*-\s*\d)(?:\s*(?:or\s+(?:more|higher|better|greater|above)|minimum|at\s+least)\b)?")
_SF2 = re.compile(rf"{_N}\s*(?:x|times)?\s+(?:safety\s+factor|factor\s+of\s+safety)\b")
_DEFLECT = re.compile(rf"(?:max(?:imum)?\s+)?{_BEND}\s*(?:by|of|is)?\s*{_LIM}\s*{_N}\s*{_LEN}")
_DEFLECT2 = re.compile(rf"{_LIM}\s*{_N}\s*{_LEN}\s*(?:of\s+)?{_BEND}")
_W = r"(?:(?:weigh(?:s|ing)?|weight|mass)\s+(?:of\s+|is\s+)?)?"
_MASS_MAX = re.compile(rf"{_W}(?:{_LIM}|lighter\s+than|no\s+heavier\s+than)\s*{_N}\s*{_MASS}")
_MASS_MAX2 = re.compile(rf"(?:max(?:imum)?\s+(?:weight|mass)|(?:weight|mass)\s+limit)\s*(?:of|is|:|=)?\s*{_N}\s*{_MASS}")
_MASS_MAX3 = re.compile(rf"{_W}{_N}\s*{_MASS}\s*(?:max(?:imum)?|or\s+less|or\s+lighter|or\s+under|at\s+most|tops)\b")
_MASS_MIN = re.compile(rf"{_W}(?:{_GE}|heavier\s+than|no\s+lighter\s+than)\s*{_N}\s*{_MASS}")
_MASS_MIN2 = re.compile(rf"{_W}{_N}\s*{_MASS}\s*(?:min(?:imum)?|or\s+more|or\s+heavier|at\s+least)\b")
_FIT = r"fit(?:s|ting)?\s+(?:in(?:to|side)?|within|on(?:to)?)\s+(?:an?\s+|the\s+|my\s+)?"
_SIZE_MAX = re.compile(rf"(?:{_FIT}|(?:{_LIM}|no\s+(?:larger|bigger)\s+than|smaller\s+than|max(?:imum)?\s+size(?:\s+of)?)\s+){_DIMS}{_BOX}")
_SIZE_MAX2 = re.compile(rf"{_DIMS}\s*(?:max(?:imum)?|or\s+(?:less|smaller)|at\s+most)\b")
_CUBE = re.compile(rf"(?:{_FIT}|within\s+(?:an?\s+)?){_N}\s*{_LEN}\s+cube\b")
_SIZE_MIN = re.compile(rf"(?:{_GE}|no\s+smaller\s+than|larger\s+than|bigger\s+than)\s+{_DIMS}")
_NO_WARN = re.compile(r"(?:no|without(?:\s+any)?|zero)\s+(?:design\s+|check\s+)?warnings?\b")
_NO_FAIL = re.compile(r"pass(?:es|ing)?\s+(?:all\s+|every\s+)?(?:of\s+)?(?:the\s+|its\s+|forge's\s+)?checks?\b|"
                      r"(?:no|without(?:\s+any)?|zero)\s+(?:failed|failing)\s+checks?\b|no\s+checks?\s+fail(?:s|ing)?\b")
_NO_SUPPORT = re.compile(r"(?:3d\s+)?(?:print(?:s|ed|able|ing)?)\s+(?:without|with\s+no)\s+(?:any\s+)?supports?\b|"
                         r"(?:no|without)\s+(?:print(?:ing)?\s+)?supports\b|support[\s-]free\b")
_MATERIAL = [(re.compile(rf"(?:{rx})\b(?=\s*(?:$|with\b|under\b|below\b|at\b|that\b|please\b))"), mid) for rx, mid in _MATERIALS]


def _mass_g(v: float, u: str) -> float:
    if u.startswith("k"):
        return v * 1000
    if u.startswith(("lb", "pound")):
        return v * LB_KG * 1000
    if u.startswith("o"):
        return v * OZ_G
    return v


def _force(v: float, u: str) -> dict:
    """Newtons stay newtons; a weight (kg, g, lb, oz) is kept as the mass whose weight it is."""
    if u in ("n",) or u.startswith("newton"):
        return {"force_n": v}
    if u == "kn" or u.startswith("kilonewton"):
        return {"force_n": v * 1000}
    if u == "lbf":
        return {"force_n": v * LBF_N}
    return {"load_kg": round(_mass_g(v, u) / 1000, 9)}


def _dims(g: tuple) -> list[float]:
    """Three (number, unit) pairs; a number without a unit has the unit of the next one that has."""
    vals, unit = [], next((u for u in (g[5], g[3], g[1]) if u), None)
    for v, u in ((g[4], g[5]), (g[2], g[3]), (g[0], g[1])):
        unit = u or unit
        vals.append(round(to_mm(float(v), unit), 6))
    return vals[::-1]


# ----------------------------------------------------------------------------- reading
def _normal(text: str) -> str:
    from .ai import _fractions, _spelled_numbers

    t = text.lower().replace("×", "x").replace("’", "'").replace("“", '"').replace("”", '"')
    t = re.sub(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+)(?![\d,])", lambda m: m.group(1).replace(",", ""), t)  # 1,500
    t = re.sub(r"(\d),(\d)", r"\1.\2", t)                                                              # 2,5
    t = _spelled_numbers(_fractions(t))
    t = re.sub(r"\s+", " ", t).strip()
    neg = (r"\b(?:(?:can|must|should|may|shall|does|do|will)\s*(?:not|n't)|can't|won't|cannot|not|never|without)\s+"
           r"(?:be\s+)?((?:weigh(?:ing)?|" + _BEND + r")\s+)?(?:by\s+)?")
    t = re.sub(neg + r"(?:more\s+than|over|above|exceed(?:ing)?|heavier\s+than|larger\s+than|bigger\s+than)\s+(?=\d)",
               lambda m: f"must {m.group(1) or ''}at most ", t)
    t = re.sub(neg + r"(?:less\s+than|under|below|lighter\s+than|smaller\s+than)\s+(?=\d)",
               lambda m: f"must {m.group(1) or ''}at least ", t)
    t = re.sub(rf"\bbetween\s+{_N}\s*(?:{_MASS})?\s+and\s+{_N}\s*{_MASS}",
               lambda m: f"at least {m.group(1)} {m.group(2) or m.group(4)}, at most {m.group(3)} {m.group(4)}", t)
    return t


_NOUNS = "|".join(sorted({re.escape(k) for tpl in TEMPLATES.values() for k in tpl.keywords} |
                         {"part", "design", "model", "thing", "piece", "whole thing", "weight", "mass", "total weight"},
                         key=len, reverse=True))
_SUBJ = rf"(?:(?:the|this|my|its)\s+(?:{_NOUNS})|it|this|that)"
_MODAL = (r"(?:must|has\s+to|have\s+to|needs?\s+to|should|shall|ought\s+to)\b|"
          r"(?=(?:can't|cannot|can\s+not|may\s+not|shouldn't|mustn't)\b)")
_OPEN = r"^\s*(?:(?:ok|okay|also|and|now|please|so)\s*,?\s+)*"
_PREFIX = re.compile(_OPEN + r"(?:the\s+)?(?:new\s+)?requirements?\b\s*(?:is|are)?\s*(?:that\b)?\s*[:\-–]?\s*")
_LEAD = re.compile(_OPEN + rf"(?:(?:{_SUBJ}\s+)?(?:{_MODAL})"
                           rf"|(?:make\s+sure|ensure)\s+(?:that\s+)?{_SUBJ}\s+"
                           rf"|(?:i|we)\s+(?:need|want)\s+{_SUBJ}\s+to\s+"
                           rf"|keep\s+{_SUBJ}\s+(?:at\s+)?(?={_LIM}|lighter)"
                           r"|(?=(?:the\s+)?(?:max(?:imum)?\s+(?:weight|mass)|(?:weight|mass)\s+limit)\b))")
_ASKS = re.compile(r"\?|^\s*(?:what|how|which|why|when|will|would|can|could|does|is)\b")
_OPTIMISE = re.compile(r"\bas\s+(?:light|thin|small)\s+as\s+possible|\blightest\b|\bthinnest\b|\bminimi[sz]e\b|\boptimi[sz]e\b")


def parse(text: str, have: dict | None = None) -> Parsed:
    """Read `text` as requirements. `have`: the requirements there are already (a safety factor or a
    deflection limit said on its own belongs to the load in them)."""
    t = _normal(text)
    m = _PREFIX.match(t) or _LEAD.match(t)
    if m:
        t = t[m.end():]
    out = Parsed()
    load: dict = {}
    held = False  # "hold 8 kg" asks for strength; "deflect < 1 mm under 8 kg" only for stiffness
    had = (have or {}).get("load") or {}

    def put(key: str, value) -> bool:
        if key in out.requirements:
            return out.requirements[key] == value
        out.requirements[key] = value
        return True

    def put_load(new: dict) -> bool:
        if any(k in load and load[k] != v for k, v in new.items()) or (
                {"load_kg", "force_n"} & set(new) and {"load_kg", "force_n"} & set(load)):
            return False
        load.update(new)
        return all(v > 0 for v in new.values())

    for clause in _SPLIT.split(t):
        pos, stiff = 0, False
        while True:
            while (f := _FILLER.match(clause, pos)) and f.end() > pos:
                pos = f.end()
            while pos < len(clause) and clause[pos] == " ":
                pos += 1
            if pos >= len(clause):
                break
            before = (dict(load), dict(out.requirements))
            end = None

            if m := _HOLDS.match(clause, pos):
                g_force = m.group(3).startswith("g") and re.match(r"withstand|surviv|resist|handl|tak|bear", m.group(1))
                if not g_force and not _LOAD_BAD.match(clause, m.end()) and float(m.group(2)) > 0:
                    if put_load(_force(float(m.group(2)), m.group(3))):
                        end, held = m.end(), True
            elif (m := _SF.match(clause, pos) or _SF2.match(clause, pos)):
                if put_load({"min_safety_factor": float(m.group(1))}):
                    end, stiff = m.end(), True
            elif (m := _DEFLECT.match(clause, pos) or _DEFLECT2.match(clause, pos)):
                if put_load({"max_deflection_mm": round(to_mm(float(m.group(1)), m.group(2)), 6)}):
                    end, stiff = m.end(), True
            elif (m := _LOAD.match(clause, pos)) and not _LOAD_BAD.match(clause, m.end()) and (
                    stiff or m.group(2) or m.group(5) or (m.group(1) != "under" and "load_kg" not in _force(1, m.group(4)))):
                if float(m.group(3)) > 0 and put_load(_force(float(m.group(3)), m.group(4))):
                    end = m.end()
            elif (m := _CUBE.match(clause, pos)):
                if put("max_size_mm", [round(to_mm(float(m.group(1)), m.group(2)), 6)] * 3):
                    end = m.end()
            elif (m := _SIZE_MAX.match(clause, pos) or _SIZE_MAX2.match(clause, pos)):
                if put("max_size_mm", _dims(m.groups())):
                    end = m.end()
            elif (m := _SIZE_MIN.match(clause, pos)):
                if put("min_size_mm", _dims(m.groups())):
                    end = m.end()
            elif (m := _MASS_MAX.match(clause, pos) or _MASS_MAX2.match(clause, pos) or _MASS_MAX3.match(clause, pos)):
                if put("max_mass_g", round(_mass_g(float(m.group(1)), m.group(2)), 9)):
                    end = m.end()
            elif (m := _MASS_MIN.match(clause, pos) or _MASS_MIN2.match(clause, pos)):
                if put("min_mass_g", round(_mass_g(float(m.group(1)), m.group(2)), 9)):
                    end = m.end()
            elif (m := _NO_WARN.match(clause, pos)) and put("no_warnings", True):
                end = m.end()
            elif (m := _NO_FAIL.match(clause, pos)) and put("no_failed_checks", True):
                end = m.end()
            elif (m := _NO_SUPPORT.match(clause, pos)) and put("checks_pass", ["orientation"]):
                end = m.end()
                out.notes.append("“Without supports” is checked with FORGE's print-orientation check: in the best orientation "
                                 "less than 5 % of the surface overhangs by more than 45°.")
            else:
                for rx, mid in _MATERIAL:
                    if m := rx.match(clause, pos):
                        if put("material", mid):
                            end = m.end()
                        break
            if end is None:
                load.clear()
                load.update(before[0])
                out.requirements = before[1]
                out.unread.append(clause[pos:].strip())
                break
            pos = end

    if load:
        amount = {"load_kg", "force_n"} & set(load)
        if not amount and not ({"load_kg", "force_n"} & set(had)):
            if "min_safety_factor" in load:
                out.unread.append(f"safety factor {load['min_safety_factor']:g} (say the load too, e.g. “hold 8 kg”)")
            if "max_deflection_mm" in load:
                out.unread.append(f"deflection under {load['max_deflection_mm']:g} mm (say the load too, e.g. “hold 8 kg”)")
        else:
            if amount and "min_safety_factor" not in load and "min_safety_factor" not in had and (
                    held or not ("max_deflection_mm" in load or "max_deflection_mm" in had)):
                load["min_safety_factor"] = DEFAULT_SF
                out.notes.append(f"No safety factor was given, so {DEFAULT_SF:g} is required.")
            out.requirements["load"] = load
    for k in ("max_mass_g", "min_mass_g"):
        if out.requirements.get(k) == 0:
            del out.requirements[k]
            out.unread.append("0 g")
    if not out.requirements and not out.unread:
        out.unread.append(text.strip())
    return out


def is_requirement(message: str, have: dict | None = None) -> bool:
    """Does this chat message state what the part must do (and not ask for a change or an answer)?"""
    t = _normal(message)
    if _ASKS.search(t) and not re.match(r"can(?:'t|not|\s+not)\b", t):
        return False
    if _PREFIX.match(t):
        return True
    if not _LEAD.match(t) or _OPTIMISE.search(t):
        return False
    # a material alone is a change of material ("it must be PETG"), as it always was
    return bool(set(parse(message, have).requirements) - {"material"})


# ----------------------------------------------------------------------------- keeping the set
def merge(have: dict | None, new: dict) -> dict:
    """`have` with what was said now. The newer statement wins where the two can't both hold."""
    out = json.loads(json.dumps(have or {}))
    for k, v in new.items():
        if k == "load" and isinstance(out.get("load"), dict):
            if {"load_kg", "force_n"} & set(v):
                out["load"] = {a: b for a, b in out["load"].items() if a not in ("load_kg", "force_n")}
            out["load"].update(v)
        elif k == "checks_pass" and out.get(k):
            out[k] = list(dict.fromkeys([*out[k], *v]))
        elif k in ("params", "derived") and out.get(k):
            out[k].update(v)
        else:
            out[k] = json.loads(json.dumps(v))
    for lo, hi in (("min_mass_g", "max_mass_g"), ("min_size_mm", "max_size_mm")):
        a, b = out.get(lo), out.get(hi)
        if a is None or b is None or (lo in new) == (hi in new):
            continue
        pairs = zip(sorted(a), sorted(b)) if isinstance(a, list) else [(a, b)]
        if any(x > y for x, y in pairs):
            del out[hi if lo in new else lo]
    return out


_KINDS = {"load": ("load",), "strength": ("load",), "weight": ("max_mass_g", "min_mass_g"), "mass": ("max_mass_g", "min_mass_g"),
          "size": ("max_size_mm", "min_size_mm"), "material": ("material",), "warnings": ("no_warnings",),
          "checks": ("no_failed_checks", "no_warnings", "checks_pass")}
_REMOVE = re.compile(r"^\s*(?:please\s+)?(?:remove|clear|delete|drop|forget|reset)\s+(?:all\s+)?(?:of\s+)?(?:the\s+|my\s+)?"
                     rf"(?:({'|'.join(_KINDS)})\s+(?:requirements?|limits?)|requirements)(?:\s+please)?\s*[.!]*\s*$", re.I)


def removal(message: str) -> tuple[str, ...] | None:
    """The keys a message asks to remove: "clear the requirements" → (), "remove the weight limit" →
    the mass keys. None when it asks for something else."""
    m = _REMOVE.match(message)
    if not m:
        return None
    return _KINDS[m.group(1).lower()] if m.group(1) else ()


# ----------------------------------------------------------------------------- saying it back
def _amount(ld: dict) -> str:
    return f"{ld['load_kg']:g} kg" if ld.get("load_kg") is not None else f"{ld['force_n']:g} N"


def describe(req: dict) -> list[str]:
    """The requirements in words, one line each, in the order the checker grades them."""
    out: list[str] = []
    if req.get("part_type"):
        out.append(f"be a {TEMPLATES[req['part_type']].name}" if req["part_type"] in TEMPLATES else f"be a {req['part_type']}")
    if req.get("material"):
        out.append("be made of " + MATERIALS.get(req["material"], {}).get("name", str(req["material"])))
    if req.get("max_mass_g") is not None:
        out.append(f"weigh at most {req['max_mass_g']:g} g")
    if req.get("min_mass_g") is not None:
        out.append(f"weigh at least {req['min_mass_g']:g} g")
    for k, w in (("max_size_mm", "fit in"), ("min_size_mm", "be at least")):
        if req.get(k):
            out.append(f"{w} " + " × ".join(f"{v:g}" for v in req[k]) + " mm")
    ld = req.get("load")
    if ld:
        if ld.get("min_safety_factor") is not None:
            out.append(f"hold {_amount(ld)} with a safety factor of at least {ld['min_safety_factor']:g}")
        if ld.get("max_deflection_mm") is not None:
            out.append(f"deflect at most {ld['max_deflection_mm']:g} mm under {_amount(ld)}")
    if req.get("no_failed_checks"):
        out.append("have no failed check")
    if req.get("no_warnings"):
        out.append("have no warning or failed check")
    for c in req.get("checks_pass") or []:
        out.append("print without supports (print-orientation check)" if c == "orientation" else f"pass the check “{c}”")
    for group in ("params", "derived"):
        for name, rng in (req.get(group) or {}).items():
            lab = name.replace("_", " ")
            out.append(f"have {lab} = {rng['equals']}" if "equals" in rng else
                       f"have {lab} " + " and ".join(f"{w} {rng[k]:g}" for k, w in (("min", "≥"), ("max", "≤")) if rng.get(k) is not None))
    return out
