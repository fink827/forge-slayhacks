"""FORGE's mender: ordinary code that repairs the small slips of a proposal in shorthand before the model is asked again.

No model is in here. `mend(text, problems, request)` is a pure function: it returns candidate texts, each with the
plain sentences that say what was changed ("Wrote 6 spacers: the text gave 6 places for 3"). A candidate is only a guess.
It counts as a repair when the caller has read it, built it, and every check and every number of the request passes,
exactly as for the model's own proposal (`search` does that, with a few builds at most). Nothing is loosened here:

- a rule changes a text only where its problem names the place, or where the request's own numbers say what is right;
- where two readings are possible both are offered, and the build and the request decide which one stands;
- an answer that says `cannot ...` is never mended.

Every rule is one small function with a name (`RULES`). The sentences are shown to the visitor next to the model's own text.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from fractions import Fraction
from typing import Awaitable, Callable

from . import expr, shorthand

MAX_BUILDS = 3            # builds spent on the candidates of one proposal
MAX_SECONDS = 10.0        # and about this long
MAX_DEPTH = 3             # rules applied one after another to one text
MAX_CANDIDATES = 12       # texts tried or looked at, per proposal


@dataclass(frozen=True)
class Mend:
    """A candidate text, and what was done to the model's text to get it."""
    text: str
    says: tuple[str, ...]
    rules: tuple[str, ...] = ()
    cost: int = 0         # higher: tried later

    def then(self, text: str, says: str, rule: str, cost: int = 0) -> "Mend":
        return Mend(text, (*self.says, says), (*self.rules, rule), self.cost + cost)


Rule = Callable[[str, list[str], str], list[tuple[str, str, int]]]       # (text, problems, request) -> [(new text, sentence, cost)]

WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
         "twelve": 12, "a pair of": 2, "single": 1}


def numbers(request: str) -> set[float]:
    """Every number a request says, in digits or in words."""
    out = {float(m) for m in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", request)}
    out |= {float(v) for w, v in WORDS.items() if re.search(rf"\b{w}\b", request, re.I)}
    return out


def _lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").split("\n")


def _line_of(problem: str) -> int | None:
    m = re.match(r"Line (\d+):", problem)
    return int(m[1]) if m else None


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


# ------------------------------------------------------------------------------------------ places of a group: at=
def _split(text: str, sep: str) -> list[str]:
    return shorthand._cut(text, sep)


def _num(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _frac(x: str, num: int, den: int) -> str:
    """`num/den` of the expression x, written so that the shorthand reads it."""
    f = Fraction(num, den)
    if f == 0:
        return "0"
    if f == 1:
        return x
    if f == -1:
        return f"-({x})"
    sign = "-" if f < 0 else ""
    f = abs(f)
    top = "" if f.numerator == 1 else f"{f.numerator}*"
    return f"{sign}{top}({x})/{f.denominator}" if f.denominator != 1 else f"{sign}{f.numerator}*({x})"


def _shares(n: int, rows: int) -> list[int]:
    """n parts in `rows` rows, the first rows longest."""
    base, extra = divmod(n, rows)
    return [base + (i < extra) for i in range(rows)]


def _fmt(v: float) -> str:
    v = round(v, 3)
    return str(int(v)) if v == int(v) else str(v)


MOTOR = 42.3             # mm across a NEMA 17 body
EDGE = 26.0              # mm from a motor's middle to the edge of its plate, where the screws still have material


def _dim(lines: list[str], pid: str, key: str, depth: int = 0) -> float | None:
    """A number a part is written with, following `key=other.key` links a few steps."""
    for line in lines:
        if re.match(rf"{re.escape(pid)}(_\*\d*)?:", line):
            m = re.search(rf"(?<![\w.]){key}=(\S+)", line)
            if not m:
                return None
            if _num(m[1]) is not None:
                return _num(m[1])
            link = re.fullmatch(r"(\w+)\.(\w+)", m[1])
            return _dim(lines, link[1], link[2], depth + 1) if link and depth < 4 else None
    return None


def _footprint(lines: list[str], count: int, own: str | None) -> float | None:
    """The widest thing that sits on each part of a group of `count`: the group's own parts, and the wheels, discs and arms on it."""
    out: list[float] = []
    for line in lines:
        m = re.match(r"([a-z][a-z0-9_]*?)_\*(\d+):\s*(.*)", line)
        if not m or int(m[2]) != count:
            continue
        if m[3].startswith("@") and re.search(r"nema ?17|17hs", m[3]):
            out.append(MOTOR)
        elif (d := _dim(lines, m[1], "diameter")) is not None:
            out.append(d)
        elif m[3].startswith("box"):
            out += [v for k in ("length", "width") if (v := _dim(lines, m[1], k)) is not None]
    return max(out) if out else None


def fit(n: int, length: float, width: float, size: float, pitch: float, y: float, edge: float) -> list[list[str]] | None:
    """n places for parts `size` across on a plate length × width: one row if it fits, else two (three, four). None: no room."""
    for rows in (1, 2, 3, 4):
        k = -(-n // rows)
        step = max(pitch, size + 6)
        room = length - 2 * edge
        if k > 1 and (k - 1) * step > room:
            step = room / (k - 1)
            if step < size + 1:
                continue
        rise = max(step, size + 6)
        if rows > 1 and (rows - 1) * rise > width - 2 * edge:
            continue
        if rows == 1 and abs(y) > width / 2 - edge:
            continue
        counts = _shares(n, rows)
        ys = [y] if rows == 1 else [(rows - 1) / 2 * rise - j * rise for j in range(rows)]
        return [[_fmt((i - (c - 1) / 2) * step), _fmt(yy)] for c, yy in zip(counts, ys) for i in range(c)]
    return None


def relay(places: list[list[str]], n: int, pitch_scale: float = 1.0) -> list[list[str]] | None:
    """`places` (x, y pairs of text) laid out again for n parts in the same manner: the same rows, the same inset or pitch."""
    if not places or any(len(p) != 2 for p in places):
        return None
    ys: list[str] = []
    for _, y in places:
        if y not in ys:
            ys.append(y)
    rows = {y: [x for x, yy in places if yy == y] for y in ys}
    if len(ys) > 2 or n < 1:
        return None
    counts = _shares(n, len(ys)) if len(ys) > 1 else [n]
    out: list[list[str]] = []
    first_x = places[0][0]
    if all(_num(x) is not None for x, _ in places):
        pitches = [abs(_num(r[i + 1]) - _num(r[i])) for r in rows.values() for i in range(len(r) - 1)]
        if not pitches:
            return None
        pitch = min(pitches) * pitch_scale
        every = [_num(x) for x, _ in places]
        mid = sum(every) / len(every)
        centre = 0.0 if abs(mid) < pitch else mid
        for y, k in zip(ys, counts):
            out += [[_fmt(centre + (i - (k - 1) / 2) * pitch), y] for i in range(k)]
        return out
    for y, k in zip(ys, counts):                    # an inset from the edge: ±X, written as the model wrote it
        if k == 1:
            out.append(["0", y])
        else:
            out += [[_frac(first_x, k - 1 - 2 * i, k - 1), y] for i in range(k)]
    return out


def _group_of(line: str) -> str | None:
    m = re.search(r"\b([a-z][a-z0-9_]*_)\*", line)
    return m[1] if m else None


def rule_places(text: str, problems: list[str], request: str) -> list[tuple[str, str, int]]:
    """`at=` gives a number of places that is not the number of parts of the group: lay the places out again for the
    parts, or count the parts as the places do. The request's own numbers say which of the two comes first."""
    out: list[tuple[str, str, int]] = []
    lines = _lines(text)
    said = numbers(request)
    for p in problems:
        m = re.match(r"Line (\d+): at= has (\d+) places for a group of (\d+)\.", p)
        if not m:
            continue
        ln, have, want = int(m[1]), int(m[2]), int(m[3])
        if ln > len(lines) or " at=" not in lines[ln - 1]:
            continue
        head, _, tail = lines[ln - 1].partition(" at=")
        value, _, rest = tail.partition(" ")
        group = _group_of(head)
        raw = [_split(x, ",") for x in _split(value, ";")]
        read_first = want in said or have not in said
        for turn, how in enumerate(("places", "count") if read_first else ("count", "places")):
            if how == "places":
                tries = [relay(raw, want)]
                plate = re.match(r"(\w+)\.", head)
                numeric = all(len(p2) == 2 and _num(p2[0]) is not None and _num(p2[1]) is not None for p2 in raw)
                if plate and numeric and (size := _footprint(lines, want, group)) is not None:
                    length, wide = _dim(lines, plate[1], "length"), _dim(lines, plate[1], "width")
                    if length and wide:
                        pitch = min([abs(_num(r2[0]) - _num(r1[0])) for r1, r2 in zip(raw, raw[1:]) if r1[1] == r2[1]] or [size + 6])
                        tries.insert(0, fit(want, length, wide, size, pitch, _num(raw[0][1]) or 0.0, EDGE if size == MOTOR or size > 40 else size / 2 + 4))
                for k, new in enumerate(t for t in tries if t):
                    ats = ";".join(",".join(p2) for p2 in new)
                    fixed = [*lines]
                    fixed[ln - 1] = f"{head} at={ats}" + (f" {rest}" if rest else "")
                    out.append(("\n".join(fixed),
                                f"Laid out {_plural(want, 'place')} for the group {group}*{want}: the text gave {have} places for {want} parts.",
                                2 * turn + k))
            elif group:
                fixed = _recount(lines, group, want, have)
                if fixed:
                    out.append(("\n".join(fixed), f"Wrote {_plural(have, 'part')} in the group {group}*, as many as the text gave places: it said {want} parts and gave {have} places.", 2 * turn))
    return out


def _recount(lines: list[str], group: str, was: int, now: int) -> list[str] | None:
    """The declaration of the group with another count, and every other group of the same count that was declared with it
    (a motor and its wheel and its disc)."""
    done = False
    out = []
    for line in lines:
        m = re.match(rf"({re.escape(group)})\*{was}:", line)
        if m:
            line, done = f"{group}*{now}:" + line[m.end():], True
        out.append(line)
    return out if done else None


# ------------------------------------------------------------------------------------------ a part of an example
def _base(lines: list[str]) -> tuple[str, dict] | None:
    """(name, spec) of the example the text starts from."""
    for line in lines:
        m = re.fullmatch(r"from (\w+)\s*", line.strip())
        if m and m[1] in shorthand.BASES:
            return m[1], shorthand.BASES[m[1]]()
    return None


def _declared(lines: list[str]) -> set[str]:
    return {m[1] for line in lines if (m := re.match(r"([a-z][a-z0-9_]*?)(?:_\*\d*)?:", line))}


def _keys(line: str) -> list[str]:
    return [w.partition("=")[0] for w in line.split()[1:] if "=" in w]


def rule_wheel_seat(text: str, problems: list[str], request: str) -> list[tuple[str, str, int]]:
    """A wheel of the robot base that turns into the heads of the motor's screws: the example seats it close to the bracket.
    Seat it 5 mm clear of the bracket, as the example does for a wheel of another size."""
    lines = _lines(text)
    if not (b := _base(lines)) or b[0] != "robot_base" or "drop motor_l.shaft" in text:
        return []
    if not any(re.search(r"wheel_[lr] (hits|and) screw", p) for p in problems):
        return []
    add = [x for s in "lr" for x in (f"drop motor_{s}.shaft = wheel_{s}.bore",
                                    f"motor_{s}.shaft = wheel_{s}.bore +bracket_{s}.thickness+5+wheel_{s}.width/2")]
    at = max((i for i, line in enumerate(lines) if re.match(r"wheel_[lr]:", line)), default=None)
    if at is None:
        return []
    return [("\n".join([*lines[:at + 1], *add, *lines[at + 1:]]),
             "Seated both wheels 5 mm clear of their brackets: the wheel turned into the heads of the motor's screws.", 0)]


def rule_unknown_drop(text: str, problems: list[str], request: str) -> list[tuple[str, str, int]]:
    """`drop x` where the example has no x: there is nothing to drop."""
    lines = _lines(text)
    out = []
    for p in problems:
        m = re.match(r"Line (\d+): 'drop (\w+)': drop takes", p)
        if m and int(m[1]) <= len(lines) and lines[int(m[1]) - 1].strip() == f"drop {m[2]}":
            rest = [x for i, x in enumerate(lines) if i != int(m[1]) - 1]
            out.append(("\n".join(rest), f"Left out `drop {m[2]}`: the example has no {m[2]} to drop.", 0))
    return out


def rule_unmade_part(text: str, problems: list[str], request: str) -> list[tuple[str, str, int]]:
    """`x: key=value` for a part that does not exist yet. If the example has exactly one part of the kind these keys are of, x is
    that part (`plate: thickness=4` after `from motor_stand`, whose plate is called base); a plate of its own that the request
    describes (a base plate under legs) is written out with its mates."""
    from ..templates import TEMPLATES

    lines = _lines(text)
    base = _base(lines)
    out = []
    for p in problems:
        m = re.match(r"Line (\d+): '(\w+)' needs what it is right after the colon", p)
        if not m or int(m[1]) > len(lines) or not lines[int(m[1]) - 1].startswith(f"{m[2]}:"):
            continue
        ln, name = int(m[1]) - 1, m[2]
        keys = _keys(lines[ln])
        if not base:
            continue
        if f"drop {name}" in [x.strip() for x in lines] and name in {q["id"] for q in base[1]["parts"]}:
            gone = next(i for i, x in enumerate(lines) if x.strip() == f"drop {name}")
            out.append(("\n".join(x for i, x in enumerate(lines) if i != gone),
                        f"Kept `{name}`: the text dropped it and then changed it, so it is changed and not dropped.", 0))
            continue
        kind = [q for q in base[1]["parts"] if q.get("template") and all(k in {x.name for x in TEMPLATES[q["template"]].params} for k in keys)]
        if len(kind) == 1 and kind[0]["id"] not in _declared(lines):
            new = [*lines]
            new[ln] = f"{kind[0]['id']}:" + lines[ln][len(name) + 1:]
            out.append(("\n".join(new), f"Wrote `{name}:` as `{kind[0]['id']}:`: the {base[0]} has one part of that kind, and it is called {kind[0]['id']}.", 0))
        if keys and set(keys) <= {"length", "width", "thickness"} and {"length", "width"} <= set(keys):
            legs = [(i, re.match(r"(\w+)\.(top|bottom) > (\w+_)\*\.(top|bottom)", x)) for i, x in enumerate(lines)]
            legs = [(i, g) for i, g in legs if g]
            if len(legs) == 1:
                g = legs[0][1]
                above, leg = g[1], g[3]             # the part the legs are under, and the legs
                new = [*lines]
                thick = "" if "thickness" in keys else " thickness=6"
                new[ln] = f"{name}: plate petg {' '.join(lines[ln].split()[1:])}{thick} corner_holes=no"
                new += [f"{name}.top > {above}.bottom +{leg}1.height", f"bolt {leg}*.bottom M3 thru {name} into {leg}*"]
                out.append(("\n".join(new), f"Made {name} a plate of the sizes the text gave it, put the legs under {above} on it and screwed them to it.", 1))
    return out


def rule_remade_part(text: str, problems: list[str], request: str) -> list[tuple[str, str, int]]:
    """`x: shape material key=value` for a part the example already has. Either only what changes is written, or x is a second part
    and gets another name."""
    lines = _lines(text)
    out = []
    for p in problems:
        m = re.match(r"Line (\d+): '(\w+)' is already a part of (\w+)", p)
        if not m or int(m[1]) > len(lines):
            continue
        ln, name = int(m[1]) - 1, m[2]
        words = lines[ln].split()
        if words[0] != f"{name}:" or len(words) < 2:
            continue
        pairs = [w for w in words[1:] if "=" in w]
        first = len(words) - len(pairs) - 1               # shape and material, before the key=value words
        a = None
        if pairs and 1 <= first <= 2:
            a = ("\n".join([*lines[:ln], f"{name}: {' '.join(pairs)}", *lines[ln + 1:]]),
                 f"Wrote only what changes of `{name}`, which the {m[3]} already has.", 0)
        second = f"{name}_2"
        rename = [*lines]
        rename[ln] = f"{second}:" + lines[ln][len(name) + 1:]
        for i in range(ln + 1, len(rename)):
            rename[i] = re.sub(rf"(?<![\w.]){name}(?=\.)", second, rename[i])
        b = ("\n".join(rename), f"Named the new part `{second}`: the {m[3]} already has a part called {name}.", 1)
        out += [x[:2] + (i,) for i, x in enumerate(x for x in ([a, b] if name != "gear" else [b, a]) if x)]
    return out


# ------------------------------------------------------------------------------------------ what a shaft carries on top
def _top_of_expression(off: str) -> tuple[str, str]:
    """`(inner)tail` or `single tail` of what follows `shaft.height-` in an offset: (the length that is taken off the top, the rest)."""
    if off.startswith("("):
        depth = 0
        for k, c in enumerate(off):
            depth += (c == "(") - (c == ")")
            if depth == 0:
                return off[1:k], off[k + 1:]
        raise ValueError("bracket")
    m = re.match(r"[\w.]+", off)
    if not m:
        raise ValueError("offset")
    return m[0], off[m.end():]


def rule_stack(text: str, problems: list[str], request: str) -> list[tuple[str, str, int]]:
    """Parts carried on the top of the output shaft (arms, discs, a drum, a second gear) that run into the gear: the shaft is the length
    of the example's, and the offsets of the parts are measured from its top. A shaft is the bearing's width plus 38 mm plus the
    length of the stack it carries, as every shaft of the factory's machines is; the parts of a stack are spread by the pitch the text
    gives them, or by their own height and 10 mm."""
    if not any(re.search(r"Interference|set screw|hits|screw crosses", p) for p in problems):
        return []
    lines = _lines(text)
    for si, line in enumerate(lines):
        m = re.match(r"(\w+): cylinder (\S+) (diameter=bearing\.bore_diameter) height=bearing\.width\+(\S+)(.*)$", line)
        if not m:
            continue
        name = m[1]
        items = []
        for i, x in enumerate(lines):
            g = re.fullmatch(rf"{name}\.axis ([>=]) (\w+)\.(bottom|bore|hub_back) \+{name}\.height-(.+)", x)
            if g:
                inner, tail = _top_of_expression(g[4])
                items.append({"line": i, "op": g[1], "item": g[2], "face": g[3], "inner": inner, "tail": tail, "plain": not g[4].startswith("(")})
        if not items:
            continue
        new = [*lines]
        if items[0]["plain"]:
            ref = items[0]["inner"]
            if any(it["tail"] for it in items):
                if len(items) > 1:
                    continue
                total = ref
            elif len(items) == 1:
                total = ref
            else:                                           # identical parts one on the other: spread them
                ref_h = re.fullmatch(r"(\w+)\.(height|width)", ref)
                size = _dim(lines, re.sub(r"_\d+$", "", ref_h[1]) if ref_h and _dim(lines, ref_h[1], ref_h[2]) is None else ref_h[1], ref_h[2]) if ref_h else None
                if size is None or len({it["inner"] for it in items}) != 1 and len(items) > 1 and not all(re.sub(r"\d+$", "", it["item"]) == re.sub(r"\d+$", "", items[0]["item"]) for it in items):
                    continue
                total = f"{_fmt((len(items) - 1) * (size + 10))}+{ref}"
                for k, it in enumerate(items):
                    new[it["line"]] = f"{name}.axis {it['op']} {it['item']}.{it['face']} +{name}.height-({total})" + (f"+{_fmt(k * (size + 10))}" if k else "")
        else:
            total = items[0]["inner"]
            lead = re.fullmatch(r"(\d+(?:\.\d+)?)\+(\w+\.height)", total)
            tails = [_num(it["tail"][1:]) for it in items if it["tail"].startswith("+") and _num(it["tail"][1:]) is not None]
            if lead and tails and max(tails) != _num(lead[1]) and len(tails) == len(items) - 1:
                total = f"{_fmt(max(tails))}+{lead[2]}"
                for it in items:
                    new[it["line"]] = lines[it["line"]].replace(f"({it['inner']})", f"({total})", 1)
        was = f"bearing.width+{m[4]}"
        now = f"bearing.width+38+{total}"
        if was == now:
            continue
        new[si] = f"{name}: cylinder {m[2]} {m[3]} height={now}{m[5]}"
        if new == lines:
            continue
        return [("\n".join(new), f"Made `{name}` as long as what it carries needs: its length was {was}, and the parts on its top (the stack of {len(items)}) were meeting the gear.", 0)]
    return []


# ------------------------------------------------------------------------------------------ the gear ratio of the request
def rule_ratio(text: str, problems: list[str], request: str) -> list[tuple[str, str, int]]:
    """The request says a ratio (4:1) and the gear has another number of teeth: the teeth of the gear are the pinion's times the ratio,
    when that is a whole number."""
    lines = _lines(text)
    out = []
    for p in problems:
        m = re.match(r'The request says "([^"]*?(\d+(?:\.\d+)?)\s*(?::|to)\s*(\d+(?:\.\d+)?))[^"]*", but Gear ratio is [\d.]+ : [\d.]+ \((\d+) and (\d+) teeth\)', p)
        if not m:
            continue
        ratio = float(m[2]) / float(m[3])
        gear, pinion = int(m[4]), int(m[5])
        teeth = pinion * ratio
        if teeth != int(teeth) or int(teeth) == gear or teeth < 8:
            continue
        hits = [i for i, x in enumerate(lines) if re.search(rf"(?<![\w.])teeth={gear}(?!\d)", x) and re.match(r"\w+:", x)]
        if len(hits) != 1:
            continue
        new = [*lines]
        new[hits[0]] = re.sub(rf"(?<![\w.])teeth={gear}(?!\d)", f"teeth={int(teeth)}", lines[hits[0]], count=1)
        out.append(("\n".join(new), f"Gave the gear {int(teeth)} teeth, not {gear}: the request says {m[1].strip()}, and the pinion has {pinion}.", 0))
    return out


# ------------------------------------------------------------------------------------------ small slips
def rule_flat_depth(text: str, problems: list[str], request: str) -> list[tuple[str, str, int]]:
    """A gear with a flat on its bore whose size is taken from a motor that has no such size on record: the bore is round."""
    lines = _lines(text)
    out = []
    for p in problems:
        m = re.match(r"Line (\d+): The link for (\w+)\.flat_depth reads (\w+)\.shaft_flat_across, which doesn't exist", p)
        if not m or int(m[1]) > len(lines) or not lines[int(m[1]) - 1].startswith(f"{m[2]}:"):
            continue
        words = [w for w in lines[int(m[1]) - 1].split(" ") if not w.startswith(("bore_type=", "flat_depth="))]
        new = [*lines]
        new[int(m[1]) - 1] = " ".join(words)
        out.append(("\n".join(new), f"Gave {m[2]} a round bore: the {m[3]} has no flat size on record for a flat.", 0))
    return out


def rule_dropped_then_changed(text: str, problems: list[str], request: str) -> list[tuple[str, str, int]]:
    """`drop x` and then `x: key=value`: a part that is dropped can't be changed, and its mates go with it. It stays, changed."""
    lines = _lines(text)
    out = []
    for i, x in enumerate(lines):
        m = re.fullmatch(r"drop (\w+)", x.strip())
        if m and any(re.match(rf"{m[1]}:\s+(\w+=)", y) for y in lines[i + 1:]):
            out.append(("\n".join(y for k, y in enumerate(lines) if k != i), f"Kept `{m[1]}`: the text dropped it and then changed it, so it is changed and not dropped.", 0))
    return out


LEG_INSET = 8.0           # mm from a plate's edge to the middle of a leg under its corner, as the model's own tables and turntables have it
PLATE_MIN = 90.0          # mm: legs under the corners of a plate this wide clear a NEMA 17's body (42.3 mm) on legs up to 12 mm across


def rule_legs_into_motor(text: str, problems: list[str], request: str) -> list[tuple[str, str, int]]:
    """Legs screwed into a motor (`bolt leg_*.bottom M3 thru motor into leg_*`): a motor is bought, and nothing is drilled into it. The
    model's own machines stand a motor on legs with a plate between them: the motor is bolted under the plate by its own holes, the legs
    stand under the plate's corners, and what turns on the shaft sits above the plate, as far above it as the text had it above the motor.
    That plate is written out here, as wide as the widest round part on the shaft and at least PLATE_MIN. Only for a group of four legs
    (they go under the corners) and a motor whose face nothing else holds."""
    from .library import LIBRARY

    lines = _lines(text)
    out = []
    for p in problems:
        m = re.match(r"Line (\d+): (\w+) is a bought part, and only made parts are cut\.", p)
        if not m or int(m[1]) > len(lines):
            continue
        ln, motor = int(m[1]) - 1, m[2]
        b = re.fullmatch(rf"bolt ([a-z][a-z0-9_]*_)\*\.(?:top|bottom)(?: (M\d+(?:\.\d+)?))? thru {motor} into \1\*", lines[ln].strip())
        decl = next((re.match(rf"{motor}: @(\w+)", x) for x in lines if x.startswith(f"{motor}:")), None)
        if not b or not decl or decl[1] not in LIBRARY or LIBRARY[decl[1]].category != "Motors":
            continue
        legs, screw = b[1], b[2] or "M3"
        legs_decl = next((x for x in lines if re.match(rf"{legs}\*4:", x)), None)
        if legs_decl is None or any(re.search(rf"(?<![\w.]){motor}\.(?:face|mount_|pilot|back)", x) for x in lines):
            continue
        plate = next(n for n in ("base", "plate", "base_plate", "motor_plate") if n not in _declared(lines))
        tied = re.compile(rf"(?:{motor}\.\w+ [>=] {legs}\*\.|{legs}\*\.\w+ [>=] {motor}\.)")
        on_shaft = re.compile(rf"({motor}\.shaft ([>=]) (\w+)\.\w+)(?: \+(\S+))?((?: \S+=\S+)*)$")
        rounds, kept = [], []
        for i, x in enumerate(lines):
            if i == ln or tied.match(x):
                continue
            if (s := on_shaft.fullmatch(x.strip())) and not s[3].startswith(legs):
                if _dim(lines, s[3], "diameter") is not None:
                    rounds.append(s[3])
                x = f"{s[1]} +{plate}.thickness" + (f"+{s[4]}" if s[4] else "") + s[5]
            kept.append(x)
        words = legs_decl.split()
        material = words[2] if len(words) > 2 and "=" not in words[2] else "petg"
        across = _dim(lines, legs.rstrip("_"), "diameter")
        inset = _fmt(max(LEG_INSET, across / 2 + 2)) if across is not None else _fmt(LEG_INSET)
        width = f"max({','.join(f'{r}.diameter' for r in rounds)},{_fmt(PLATE_MIN)})" if rounds else _fmt(PLATE_MIN)
        last_part = max(i for i, x in enumerate(kept) if re.match(r"[a-z][a-z0-9_]*(?:_\*\d*)?:", x))
        new = [*kept[:last_part + 1], f"{plate}: plate {material} length={width} width={plate}.length thickness=6 corner_holes=no", *kept[last_part + 1:],
               f"{plate}.bottom > {motor}.face", f"pass {motor}.pilot thru {plate} c=0.3", f"bolt {motor}.mount_* thru {plate}",
               f"{plate}.bottom > {legs}*.top corners={plate}.length/2-{inset},{plate}.width/2-{inset}", f"bolt {legs}*.top {screw} thru {plate} into {legs}*"]
        out.append(("\n".join(new), f"Put a plate `{plate}` between the legs and the motor `{motor}`: the text screwed the legs into the motor, which is bought and can't be "
                                    "drilled. The motor is bolted under the plate, the legs stand under its corners, and what turns on its shaft is raised by the plate's thickness.", 1))
    return out


RULES: dict[str, Rule] = {"places": rule_places, "wheel_seat": rule_wheel_seat, "unknown_drop": rule_unknown_drop,
                           "unmade_part": rule_unmade_part, "remade_part": rule_remade_part, "stack": rule_stack, "ratio": rule_ratio,
                           "flat_depth": rule_flat_depth, "dropped_then_changed": rule_dropped_then_changed, "legs_into_motor": rule_legs_into_motor}


# ------------------------------------------------------------------------------------------ the whole
def mend(text: str, problems: list[str], request: str = "") -> list[Mend]:
    """Candidate texts for a proposal that has `problems`, the cheapest first. Pure: nothing is read or built here. An answer that
    declines is never mended."""
    if not text.strip() or text.lstrip().startswith("cannot"):
        return []
    out: list[Mend] = []
    seen = {text}
    for name, rule in RULES.items():
        try:
            found = rule(text, problems, request)
        except (ValueError, IndexError, KeyError, TypeError, expr.ExprError, shorthand.ShorthandError, RecursionError):
            continue
        for new, says, cost in found:
            if new not in seen:
                seen.add(new)
                out.append(Mend(new, (says,), (name,), cost))
    return sorted(out, key=lambda m: m.cost)


# ------------------------------------------------------------------------------------------ trying the candidates
Judge = Callable[[str], Awaitable[list[str]]]      # a readable text -> the problems of building and checking it, which cost a build


def read_problems(text: str) -> list[str]:
    """What can be found wrong with a text without building it: milliseconds."""
    from . import repair
    try:
        spec = shorthand.read(text)
    except shorthand.ShorthandError as e:
        return e.errors
    except Exception:  # noqa: BLE001
        return ["FORGE could not read that."]
    if "cannot" in spec:
        return ["cannot"]
    return repair.precheck(spec)


async def search(text: str, problems: list[str], request: str, judge: Judge, left: Callable[[], float] = lambda: MAX_SECONDS,
                 max_builds: int = MAX_BUILDS, max_seconds: float = MAX_SECONDS) -> Mend | None:
    """The first candidate that reads and passes `judge` (which builds, checks and compares), or None. At most `max_builds` builds
    and `max_seconds` seconds, and never longer than `left()`; texts that don't read cost no build."""
    began, builds, looked = time.monotonic(), 0, 0
    queue: list[tuple[Mend, list[str], int]] = [(m, problems, 1) for m in mend(text, problems, request)]
    seen = {text}
    while queue and looked < MAX_CANDIDATES:
        queue.sort(key=lambda q: (q[0].cost, q[2]))
        cand, _, depth = queue.pop(0)
        if cand.text in seen:
            continue
        seen.add(cand.text)
        looked += 1
        bad = read_problems(cand.text)
        if bad == ["cannot"]:
            continue
        if bad:
            if depth < MAX_DEPTH:
                queue += [(cand.then(n.text, n.says[0], n.rules[0], n.cost), bad, depth + 1) for n in mend(cand.text, bad, request)]
            continue
        if builds >= max_builds or time.monotonic() - began > max_seconds or left() < 1:
            break
        builds += 1
        try:
            rest = await judge(cand.text)
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception:  # noqa: BLE001  a build that fails is no mend
            continue
        if not rest:
            return cand
        if depth < MAX_DEPTH:
            queue += [(cand.then(n.text, n.says[0], n.rules[0], n.cost), rest, depth + 1) for n in mend(cand.text, rest, request)]
    return None
