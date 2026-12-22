"""A small one-piece bridge: a flat deck with two side ribs and a flat end tab with one screw hole on each end.
It spans a gap between two supports (two frames, two shelves). Sizes are FORGE's choices. The only strength
figure is the same simply supported beam estimate the hooks use; it is an estimate, not a test."""
from __future__ import annotations

import re

from . import everyday as ev
from .everyday import MATERIALS, Recipe, Size

TAB = 20.0      # mm of flat tab resting on each support, beyond the gap (FORGE's choice)
HOLE = 4.5      # mm: clears a 4 mm screw (ISO 273 gives 4.3 to 4.8)
RIB_T = 4.0     # mm: thickness of each side rib (FORGE's choice)
G = ev.G

# "bridge" alone is a bridge here. These keep other bridges out: "bridge rectifier", "guitar bridge", "dental bridge",
# "bridge a gap in my code", "suspension bridge model" keep the answer they had.
_BEFORE = "".join(f"(?<!{w} )" for w in (
    "guitar", "bass", "violin", "cello", "ukulele", "suspension", "dental", "cantilever", "arch", "cable", "truss", "rail", "railway",
    "h", "wheatstone", "full", "half", "bit", "tooth", "teeth", "to", "network", "nose", "glasses", "pedestrian", "toy", "model",
    "card", "game", "river", "stone", "rope", "draw", "foot", "land", "air", "pontoon", "golden", "gate", "brooklyn", "tower"))
_AFTER = (r"(?!\s+(?:rectifier|a\b|the\b|an\b|between\s+(?:the\s+)?(?:teeth|tooth)|model\b|circuit|loan|player|pin\b|saddle|pickup|tool|crown|"
          r"abutment|tooth|teeth|club|diagram|network|chip|driver|mode|pattern|design\s+pattern|protocol|for\s+(?:my\s+|a\s+|the\s+)?"
          r"(?:dental|teeth|tooth|guitar|violin|bass|mouth|train|railway|network|code|software|bridge\s+club|card)))")
SUBJECT = (r"\b(?:(?:small|little|mini|tiny|printed|printable|simple|short|plastic|flat)\s+)*" + _BEFORE + r"bridge\b" + _AFTER)


_OVERALL = r"(?:overall|(?:in\s+)?total|altogether|end\s+to\s+end|tip\s+to\s+tip)"
_LONG = r"(?:\s+(?:long|length|size))?(?!\s+(?:width|wide|height|high|tall|thick|thickness|depth|deep)\b)"


def overall(text: str) -> tuple[str, list[str]]:
    """"100 mm overall length" is the whole bridge, with its two tabs: the gap is what is left."""
    text = re.sub(rf"\b{_OVERALL}\s+(?=(?:width|wide|height|high|tall|thickness|depth)\b)", "", text)
    m = re.search(rf"\b{_OVERALL}{_LONG}\s*(?:of\s+|is\s+|:\s*|=\s*)?{ev._NUM}\s*mm\b", text) or re.search(
        rf"(?<![\w.]){ev._NUM}\s*mm(?:\s+long)?(?:\s+in)?\s+{_OVERALL}{_LONG}\b", text)
    if not m:
        return text, []
    whole = float(next(g for g in m.groups() if g))
    gap = round(whole - 2 * TAB, 3)
    if gap < RECIPE.size("span").lo:
        raise ValueError(f"A bridge {whole:g} mm overall is too short: its two end tabs take {2 * TAB:g} mm, and the gap must be "
                         f"{RECIPE.size('span').lo:g} mm or more. Say at least {2 * TAB + RECIPE.size('span').lo:g} mm overall.")
    return text[:m.start()] + f" {gap:g} mm span " + text[m.end():], [
        f"{whole:g} mm overall: a {gap:g} mm gap and a {TAB:g} mm tab at each end."]


def _build(p):
    half = p["span"] / 2
    end = half + TAB
    w, t, r = p["width"], p["thickness"], p["rib"]
    return [ev._box(-end, end, -w / 2, w / 2, 0, t),
            ev._box(-half, half, w / 2 - RIB_T, w / 2, 0, t + r),
            ev._box(-half, half, -w / 2, -w / 2 + RIB_T, 0, t + r),
            ev._hole(-(half + TAB / 2), 0, HOLE), ev._hole(half + TAB / 2, 0, HOLE)]


def _read(f):
    deck = f[0]["sections"]
    return {"span": deck[0]["length"] - 2 * TAB, "width": deck[0]["width"], "thickness": deck[1]["z"] - deck[0]["z"],
            "rib": f[1]["sections"][1]["z"] - deck[1]["z"]}


def _section(p: dict) -> dict:
    """The cross-section at mid-span: the deck (w x t) with two ribs (RIB_T x r) standing on it, measured from the underside.
    c = the farthest fibre from the neutral axis, I = second moment of area about it."""
    w, t, r = p["width"], p["thickness"], p["rib"]
    parts = [(w * t, t / 2, w * t ** 3 / 12)] + [(RIB_T * r, t + r / 2, RIB_T * r ** 3 / 12)] * 2
    area = sum(a for a, _, _ in parts)
    mid = sum(a * y for a, y, _ in parts) / area
    inertia = sum(i + a * (y - mid) ** 2 for a, y, i in parts)
    return {"c": max(mid, t + r - mid), "I": inertia}


def stress_per_newton(p: dict) -> float:
    """Simply supported beam, one load F at the centre, the gap as its span L (the tabs are not part of it):
        M = F·L / 4        σ = M·c / I        so  σ/F = L·c / (4·I)
    The holes are in the tabs, outside the span, so the net section at mid-span is the whole section."""
    s = _section(p)
    return p["span"] * s["c"] / (4 * s["I"])


def _sigma(p: dict, load_n: float) -> float:
    return stress_per_newton(p) * load_n


def _formula(p: dict) -> str:
    s = _section(p)
    return f"σ = M·c / I, M = F·L / 4, L = {p['span']:g} mm, c = {s['c']:.1f} mm, I = {s['I']:.0f} mm⁴"


def _fit(p: dict, stated: set, hints: dict) -> list[str]:
    out = []
    if "span" not in stated:
        out.append(f"No gap was given, so the default span of {p['span']:g} mm was used. Measure the gap between the two supports "
                   f"with a ruler and say it, e.g. “a bridge {p['span'] + 20:g} mm long”.")
    load = hints.get("load_n")
    if not load:
        return out
    strength, was = MATERIALS[hints.get("material", "pla")]["tensile_mpa"], (p["rib"], p["thickness"])
    for name, step in (("rib", 1.0), ("thickness", 0.5)):
        while name not in stated and p[name] + step <= RECIPE.size(name).hi and strength / _sigma(p, load) < ev.SF_AIM:
            p[name] += step
    now = [f"{p[k]:g} mm {word}" for k, word, old in (("rib", "rib height", was[0]), ("thickness", "thick deck", was[1])) if p[k] != old]
    if now:
        out.append(f"Made {' and '.join(now)} for the {load / G:.3g} kg (FORGE aims for a safety factor of {ev.SF_AIM:g} in its beam estimate).")
    return out


def _notes(p: dict, material: str, hints: dict | None = None) -> list[str]:
    m, load = MATERIALS[material], (hints or {}).get("load_n")
    tabs = (f"Each end has a flat tab {TAB:g} mm long with one {HOLE:g} mm hole{ev._for_4mm(HOLE)}. Each support needs "
            f"{TAB:g} mm of flat room under its tab, and the gap is {p['span']:g} mm.")
    if not load:
        said = (f"Beam estimate: {_sigma(p, G):.1f} MPa of bending at mid-span per kilogram in the middle ({_formula(p)}); "
                f"{m['name']} is listed at {m['tensile_mpa']:g} MPa and printed layers are weaker. Say a load, e.g. “for 5 kg”, to size it.")
    else:
        s = _sigma(p, load)
        sf = m["tensile_mpa"] / s
        said = (f"For {load / G:.3g} kg in the middle the beam estimate ({_formula(p)}) gives {s:.1f} MPa: a safety factor of {sf:.1f} on "
                f"{m['name']}'s listed {m['tensile_mpa']:g} MPa" + ("" if sf >= ev.SF_AIM else f", under the {ev.SF_AIM:g} FORGE aims for") + ".")
    return [tabs, said, "An estimate, not a promise. Not checked: the screws, the supports and the bond between printed layers."]


def overload(p: dict, hints: dict) -> list[str]:
    load = hints.get("load_n")
    if not load:
        return []
    m = MATERIALS[hints.get("material", "pla")]
    s = _sigma(p, load)
    if m["tensile_mpa"] / s >= ev.SF_LEAST:
        return []
    return [f"By the beam estimate {load / G:.3g} kg in the middle bends this bridge ({p['width']:g} mm wide, {p['thickness']:g} mm deck, "
            f"{p['rib']:g} mm ribs, {p['span']:g} mm gap) to {s:.0f} MPa, a safety factor of {m['tensile_mpa'] / s:.1f} on {m['name']}'s listed "
            f"{m['tensile_mpa']:g} MPa. FORGE does not build a bridge for a load with less than {ev.SF_LEAST:g}: say a smaller load, a shorter gap, "
            "a wider bridge or a stronger material."]


RECIPE = Recipe(
    "bridge", "Small bridge", SUBJECT,
    (Size("span", "span", 60, 20, 200, words=("span", "gap", "spans", "long", "length", "apart"), more=("longer",), less=("shorter",),
          patterns=(r"{N}\s*(?:mm\s+)?(?:gap|span|apart)\b", r"\bspans?\s+(?:an?\s+|the\s+)?(?:gap\s+(?:of\s+)?)?{N}"),
          why="a typical gap between two frames"),
     Size("width", "width", 40, 20, 100, **ev.WIDTH),
     Size("thickness", "deck thickness", 4, 3, 8, words=("thick", "thickness", "deck"), more=("thicker",), less=("thinner",)),
     Size("rib", "rib height", 12, 4, 30, words=("rib", "ribs", "rib height", "tall", "high", "height"), more=("taller", "higher"),
          less=("shorter", "lower"), patterns=(r"{N}\s*(?:mm\s+)?(?:tall\s+|high\s+)?ribs?\b",))),
    _build, _read,
    own="bridge deck rib ribs tab tabs span gap frame frames support supports shelf shelves connect connecting between screw screws holes hole "
        "wall corner photo measurement measurements measure hold expect small little mini tiny",
    fit=_fit, notes=_notes, loads=True, example="a bridge for a 60 mm gap",
    printing="Print flat, deck down, ribs up, no supports.")

ev.RECIPES[RECIPE.id] = RECIPE
ev.PRIMARY[RECIPE.id] = "span"

_unsafe = ev._unsafe


def _unsafe_with_bridge(recipe, p, hints):
    return overload(p, hints) if recipe.id == RECIPE.id else _unsafe(recipe, p, hints)


ev._unsafe = _unsafe_with_bridge
