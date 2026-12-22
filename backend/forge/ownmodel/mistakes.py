"""Plausible wrong first answers, for rows that teach a repair.

    spoil(shorthand, rng) -> (the shorthand with one or two mistakes in it, what kind they are)

The mistakes are ones a small model makes: a line left out, a wrong interface, a plate too small, a part put at the wrong
height, a number that should have followed another, a size of the request that stayed at the usual one, four of everything, a part
that links to itself, a part of the example written out again. They are only put in here. verify.py gives the result to the same reader,
builder and checks that answer a real proposal, and keeps a row only if FORGE itself finds something wrong; the problems and
the advice in the row are then FORGE's own, word for word, never written here. Ordinary code, seeded.
"""
from __future__ import annotations

import math
import random
import re
from typing import Callable

Lines = list[str]
PART = re.compile(r"^([a-z][a-z0-9_]*)(_\*\d+|\*\d+)?: (.*)$")
MATE = re.compile(r"^([a-z][a-z0-9_]*(?:\*)?)\.([a-z0-9_*]+) ([>=]) ([a-z][a-z0-9_]*(?:\*)?)\.([a-z0-9_*]+)(.*)$")


def _some(rng: random.Random, lines: Lines, test: Callable[[str], object]) -> int | None:
    hits = [i for i, x in enumerate(lines) if test(x)]
    return rng.choice(hits) if hits else None


def _drop(test: Callable[[str], object]) -> Callable[[random.Random, Lines], Lines | None]:
    def go(rng: random.Random, lines: Lines) -> Lines | None:
        i = _some(rng, lines, test)
        return None if i is None else lines[:i] + lines[i + 1:]
    return go


def _edit(test: str, change: Callable[[random.Random, re.Match], str | None]) -> Callable[[random.Random, Lines], Lines | None]:
    """Changes one place that matches `test`, in one line."""
    def go(rng: random.Random, lines: Lines) -> Lines | None:
        i = _some(rng, lines, lambda x: re.search(test, x))
        if i is None:
            return None
        m = re.search(test, lines[i])
        new = change(rng, m)
        return None if new is None or new == m[0] else lines[:i] + [lines[i][:m.start()] + new + lines[i][m.end():]] + lines[i + 1:]
    return go


def _scaled(low: float, high: float) -> Callable[[random.Random, re.Match], str]:
    def go(rng: random.Random, m: re.Match) -> str:
        return f"{m[1]}{max(round(float(m[2]) * rng.uniform(low, high) / 5) * 5, 5):g}"
    return go


def _wrong_name(rng: random.Random, m: re.Match) -> str:
    """An interface the part doesn't have, of the kind one would guess."""
    guess = {"face": ["front", "mount", "top"], "shaft": ["axis", "output"], "axis": ["shaft", "center"], "base_bottom": ["bottom", "base"], "upright_inner": ["inner", "upright"],
             "bore": ["center", "axis"], "side_b": ["back", "bottom", "face"], "hub_back": ["back", "hub"], "top": ["upper", "top_face"], "bottom": ["under", "lower"]}
    return "." + rng.choice(guess[m[1]]) + m[2]


MISTAKES: dict[str, Callable[[random.Random, Lines], Lines | None]] = {
    "no hole for the shaft": _drop(lambda x: x.startswith("pass ")),
    "a part that nothing places": _drop(lambda x: MATE.match(x)),
    "an interface that isn't there": _edit(r"\.(face|shaft|axis|base_bottom|upright_inner|bore|side_b|hub_back|top|bottom)( |$)", _wrong_name),
    "a part that isn't declared": _drop(lambda x: PART.match(x) and not re.match(r"[^:]*: plate ", x)),
    "a plate that is too small": _edit(r"(?<=plate )([a-z0-9]+ length=)(\d+(?:\.\d+)?)", _scaled(0.3, 0.6)),
    "a plate that is too narrow": _edit(r"(?<= )(width=)(\d+(?:\.\d+)?)", _scaled(0.2, 0.5)),
    "on the wrong side": _edit(r"\.(top|bottom) > ", lambda g, m: f".{'bottom' if m[1] == 'top' else 'top'} > "),
    "turns inside the plate": _edit(r" \+([a-z_0-9*]+\.thickness)\+4", lambda g, m: g.choice(["", " +4", f" +{m[1]}-4"])),
    "gears too close": _edit(r"teeth\+([a-z_0-9]+\.teeth)\)/4", lambda g, m: f"teeth+{m[1]})/{g.choice([5, 6])}"),
    "gears too far apart": _edit(r"teeth\+([a-z_0-9]+\.teeth)\)/4", lambda g, m: f"teeth+{m[1]})/{g.choice([2, 3])}"),
    "teeth on teeth": _edit(r" angle=\(1-mod\([^ ]*", lambda g, m: ""),
    "spacers beyond the plate": _edit(r"corners=([a-z_]+)\.length/2-(\d+)", lambda g, m: f"corners={m[1]}.length/2+{g.choice([2, 5, 10])}"),
    "the plate above left on the one below": _edit(r"\.bottom \+([a-z_]+)_1\.height", lambda g, m: g.choice([".bottom", ".bottom +20", ".bottom +5"])),
    "a bearing seat as deep as the plate": _edit(r"depth=([a-z_0-9*]+)\.width-1", lambda g, m: f"depth={m[1]}.width+{g.choice([0, 1])}"),
    "a bearing that isn't pressed in": _edit(r"\.side_b \+1-[a-z_0-9*]+\.width", lambda g, m: ".side_b"),
    "a shaft of another size": _edit(r"(?<=diameter=)[a-z_0-9*]+\.bore_diameter", lambda g, m: str(g.choice([9, 11, 14, 16]))),
    "a shaft that is too short": _edit(r"(cylinder [a-z0-9]+ diameter=[^ ]+ height=)(\d+(?:\.\d+)?)$", _scaled(0.15, 0.4)),
    "a bracket too small for its motor": _edit(r"upright_height=[a-z_0-9]+\.flange\+[^ ]+", lambda g, m: f"upright_height={g.choice([30, 35, 40])}"),
    "on top of its neighbour": _edit(r"(?<= )dx=(-?)(\d+(?:\.\d+)?)", lambda g, m: f"dx={m[1]}{round(float(m[2]) * g.uniform(0, 0.4)):g}"),
    "a word that isn't a size": _edit(r"(?<= )(length|width|thickness|height|diameter|teeth)=", lambda g, m: {
        "length": "long", "width": "w", "thickness": "thick", "height": "length_z", "diameter": "dia", "teeth": "tooth_count"}[m[1]] + "="),
    "an item that isn't in the library": _edit(r"@(nema17|bearing_\d+)", lambda g, m: "@" + (g.choice(["nema23", "nema_17", "stepper"]) if m[1] == "nema17" else g.choice(["bearing_6203", "bearing_623", "ball_bearing"]))),
    "a material that isn't there": _edit(r"(?<= )(petg|al6061|steel1018)(?= )", lambda g, m: {"petg": g.choice(["plastic", "petgf"]), "al6061": "aluminium", "steel1018": "steel"}[m[1]]),
    "a screw into air": _edit(r"^(bolt [^ ]+(?: M\d)? thru )([a-z_0-9*]+) into ([a-z_0-9*]+)", lambda g, m: f"{m[1]}{m[3]} into {m[2]}"),
    "a name for the item instead of the part": _edit(r"(?<=[=+(])([a-z_]*motor[a-z_0-9]*|[a-z_]*bearing[a-z_0-9]*)\.", lambda g, m: ("nema17." if "motor" in m[1] else "bearing_608.")),
}


# ------------------------------------------------------------------------------------------ what a small model does most
USUAL = {"length": (100, 80), "width": (80, 30, 20), "thickness": (6, 4, 8), "height": (30, 60, 40, 10), "diameter": (12, 10, 60, 40), "body_length": (40,), "shaft_length": (24,),
         "face_width": (8,), "module": (1.5,), "teeth": (20, 40)}


def _kept(rng: random.Random, lines: Lines) -> Lines | None:
    """A stated size that stayed at the usual one."""
    hits = [(i, m) for i, x in enumerate(lines) if PART.match(x) or re.match(r"[a-z][a-z0-9_]*: ", x)
            for m in re.finditer(r"(?<= )([a-z_]+)=(\d+(?:\.\d+)?)(?= |$)", x) if m[1] in USUAL and float(m[2]) not in USUAL[m[1]]]
    if not hits:
        return None
    i, m = rng.choice(hits)
    return lines[:i] + [f"{lines[i][:m.start()]}{m[1]}={min(USUAL[m[1]], key=lambda v: abs(math.log(v / max(float(m[2]), 0.1))))}{lines[i][m.end():]}"] + lines[i + 1:]


def _four(rng: random.Random, lines: Lines) -> Lines | None:
    """Four of them, whatever the request says; or one more or less. The places follow, as a model that miscounts would write them."""
    i = _some(rng, lines, lambda x: re.match(r"[a-z][a-z0-9_]*_\*\d+: ", x))
    if i is None:
        return None
    m = re.match(r"([a-z][a-z0-9_]*)_\*(\d+): ", lines[i])
    was = int(m[2])
    now = 4 if was != 4 and rng.random() < 0.7 else max(2, was + rng.choice([-1, 1]))
    out = []
    for x in lines[:i] + [lines[i].replace(f"_*{was}:", f"_*{now}:", 1)] + lines[i + 1:]:
        p = re.search(r" at=([^ ]+)", x)
        if f" {m[1]}_*." in x and ">" in x and p:
            places = p[1].split(";")
            places = places[:now] if now < was else places + [places[-1]] * (now - was)
            if now == 4 and "," in places[0] and "0" not in places[0].split(",")[1:2]:
                a, b = places[0].split(",")[:2]
                x = x[:p.start()] + f" corners={a},{b}" + x[p.end():]
            else:
                x = x[:p.start()] + " at=" + ";".join(places) + x[p.end():]
        elif f" {m[1]}_*." in x and ">" in x and (c := re.search(r" corners=([^ ,]+),([^ ]+)", x)) and now != 4:
            a, b = c[1], c[2]
            spots = [f"{a},{b}", f"-({a}),{b}", f"0,-({b})", f"{a},-({b})", f"-({a}),-({b})"]
            x = x[:c.start()] + " at=" + ";".join((spots * 2)[:now]) + x[c.end():]
        out.append(x)
    return out


def _nobody(rng: random.Random, lines: Lines) -> Lines | None:
    """A line that speaks of a part under another name than it has: the word the request uses, or the plain one."""
    mine = [m[1] for x in lines if (m := PART.match(x))]
    i = _some(rng, lines, lambda x: MATE.match(x) or x.startswith(("bolt ", "pass ", "setscrew ")))
    if i is None or not mine:
        return None
    at = [m for m in re.finditer(r"(?<![\w.])([a-z][a-z0-9_]*?)(?=(?:_\d+|_\*)?[. ,]|$)", lines[i]) if m[1] in mine or m[1].rstrip("_") in mine]
    if not at:
        return None
    m = rng.choice(at)
    other = rng.choice([x for x in ["plate", "base", "wheel", "disc", "leg", "post", "bracket", "motor_1", "shaft", "spacer", "arm", "top_plate", "gear"] if x not in mine])
    return lines[:i] + [lines[i][:m.start()] + other + lines[i][m.end():]] + lines[i + 1:]


def _itself(rng: random.Random, lines: Lines) -> Lines | None:
    """A size that follows itself, or a part put against itself."""
    if rng.random() < 0.6:
        hits = [(i, m) for i, x in enumerate(lines) if (p := PART.match(x)) for m in re.finditer(r"(?<= )(length|width|height|diameter|thickness)=([a-z_0-9]+)\.(\w+)", x) if m[2] != p[1]]
        if hits:
            i, m = rng.choice(hits)
            return lines[:i] + [f"{lines[i][:m.start()]}{m[1]}={PART.match(lines[i])[1]}{'_1' if '_*' in lines[i].split(':')[0] else ''}.{m[1]}{lines[i][m.end():]}"] + lines[i + 1:]
    i = _some(rng, lines, MATE.match)
    if i is None:
        return None
    m = MATE.match(lines[i])
    return lines[:i] + [f"{m[1]}.{m[2]} {m[3]} {m[1]}.{m[5] if rng.random() < 0.5 else m[2]}{m[6]}"] + lines[i + 1:]


TYPICAL: dict[str, Callable[[random.Random, Lines], Lines | None]] = {
    "a usual size kept instead of the stated one": _kept, "another number of them": _four, "a part that doesn't exist": _nobody, "a link to itself": _itself}


def _again(rng: random.Random, lines: Lines) -> Lines | None:
    """After `from`: a part of the example written out again, as if it weren't there."""
    from ..systems import shorthand

    try:
        full = shorthand._Writer(shorthand.read(lines[0])).full().split("\n")
    except shorthand.ShorthandError:
        return None
    have = {m[1] for x in lines[1:] if (m := re.match(r"([a-z][a-z0-9_]*)(?:_\*\d+)?: ", x))}
    theirs = [x for x in full if (m := PART.match(x)) and m[1] not in have]
    links = [x for x in full if MATE.match(x) or x.startswith(("bolt ", "pass "))]
    if not theirs:
        return None
    again = [rng.choice(theirs)]
    if rng.random() < 0.5 and links:
        again.append(rng.choice(links))
    return lines[:1] + again + lines[1:]


def _dropped(rng: random.Random, lines: Lines) -> Lines | None:
    """After `from`: one of the changes forgotten."""
    if len(lines) < 3:
        return None
    i = rng.randrange(1, len(lines))
    return lines[:i] + lines[i + 1:]


def _rather(rng: random.Random, lines: Lines) -> Lines | None:
    """After `from`: a part the example doesn't have is changed."""
    names = ["plate", "output_shaft", "motor_1", "leg", "base_plate", "wheel_1", "gear_1", "body"]
    return lines[:1] + [f"{rng.choice(names)}: {rng.choice(['length=120', 'diameter=60', 'thickness=8', 'height=40'])}"] + lines[1:]


WEIGHT = {"a usual size kept instead of the stated one": 14, "another number of them": 10, "a part that doesn't exist": 5, "a link to itself": 3,
          "a part of the example written out again": 6, "a change left out": 4}                   # how often, beside 1 for each of the others
FROM: dict[str, Callable[[random.Random, Lines], Lines | None]] = {
    "a part of the example written out again": _again, "a change left out": _dropped, "a part the example doesn't have": _rather}


def spoil(shorthand: str, rng: random.Random) -> tuple[str, list[str]] | None:
    """One mistake, sometimes two. None when none of them fits this machine."""
    lines = shorthand.split("\n")
    if lines[0].startswith("cannot"):
        return None
    made: list[str] = []
    want = 1 if rng.random() < 0.8 else 2
    every = MISTAKES | TYPICAL
    if lines[0].startswith("from "):                                # the typical ones first: there are fewer lines to spoil
        every = FROM | TYPICAL if rng.random() < 0.8 else every
    kinds = sorted(every, key=lambda k: rng.random() ** (1 / WEIGHT.get(k, 1)), reverse=True)
    for kind in kinds:
        new = every[kind](rng, lines)
        if new is not None and new != lines and "\n".join(new) != shorthand:          # a second one may undo the first
            lines = new
            made.append(kind)
            if len(made) == want:
                return "\n".join(lines), made
    return ("\n".join(lines), made) if made else None
