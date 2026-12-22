"""Lessons for what the model still gets wrong: holes it miscounts, the parts of a ready machine under another name, bearing seats
deeper than their plate, stacks with doubled gaps, and things that sound makeable and aren't.

    generate(seed) -> Pair                     as factory.generate, with families named "gap_…"

Each family has one way to build the thing, so the number in the request is the number in the answer wherever that can be: five holes
spread evenly are `grid_cols=5 grid_spacing_x=plate.length/5`, plates 25 mm apart have posts of height 25. Sizes are drawn from wide
ranges. verify.py judges the pairs as it does factory.py's. Ordinary code, no model.
"""
from __future__ import annotations

import math
import random
import re
from typing import Any, Callable

from ..systems import shorthand
from ..systems.graph import resolve
from . import words as W
from .daily import LARGE, NO, OPENERS, Make, asks
from .factory import ABOVE, BEARINGS, USUAL, Pair, Retry, Work, _size_not, f, ids, rows

FLAT = ("length", "width", "thickness")


# ------------------------------------------------------------------------------------------ small tools
def _mk(w: Work, mat: str = "petg") -> Make:
    return Make(w, {"made": [], "mat": mat}, {}, ())


def _any(w: Work, lo: float, hi: float) -> float:
    """A size from all of a range: mostly on fives, often not."""
    if math.ceil(lo) > math.floor(hi):
        raise Retry("no size in between")
    return w.size(lo, hi, 5) if w.rng.random() < 0.6 or w.v.unit != "mm" else float(w.rng.randint(math.ceil(lo), math.floor(hi)))


def _n(w: Work, n: int, **claim: Any) -> str:
    """A number of things, as a word or in digits."""
    return w.v.mark(W.NUMBERS[n] if w.v.spelled and n <= 12 else str(n), value=n, **claim)


def _a(w: Work, text: str) -> str:
    return text if w.v.terse else W.article(text)


def _tell(w: Work, head: str, clauses: list[str | tuple[str, str]], joint: str = "with", many: bool = False) -> str:
    """A thing and what it has: in one sentence, in several, or telegram style. A clause that "it has" can't stand before comes with
    its own sentence."""
    v = w.v
    both = [c if isinstance(c, tuple) else (c, "") for c in clauses if c]
    short = [c for c, _ in both]
    if v.terse:
        sep = v.pick([", ", ", ", "; ", "; ", ". ", "\n", " / "])
        first = v.pick([": ", sep]) if short else ""
        return v.pick(["", "", "", "need ", "design "]) + head + first + sep.join(short)
    opener = v.pick(OPENERS if v.chance(0.5) else W.OPENERS)
    end = "?" if asks(opener) or W.asks(opener) and opener in W.OPENERS else "."
    if not both:
        return opener + head + end
    roll = w.rng.random()
    if roll < 0.55 or len(both) == 1 and roll < 0.75 and not both[0][1]:
        return opener + head + f" {joint} " + (short[0] if len(short) == 1 else ", ".join(short[:-1]) + v.pick([" and ", ", and ", " plus "]) + short[-1]) + end
    start, rest = opener + head + end, both
    if roll < 0.75 and len(both) > 1 or joint != "with":
        start, rest = opener + head + f" {joint} " + short[0] + end, both[1:]
    it = ([" They have ", " They get ", " Give them "], [" They also have ", " Add "]) if many else ([" It has ", " It gets ", " Give it "], [" It also has ", " Add "])
    plain = 0
    for c, own in rest:
        start += f" {own}." if own else v.pick(it[plain > 0]) + c + "."
        plain += not own
    return start


def _plate(w: Work, pid: str, noun: str, lo: tuple[float, float], hi: tuple[float, float], own: tuple[float, float, float] = (120, 80, 6), least: int = 0) -> tuple[Any, float, float, float]:
    """(the plate as it is named, its sizes): all stated, some, or none; what isn't stated is the family's own."""
    say = w.rng.random()
    L, B, T = own
    sizes: dict[str, float] = {}
    if say < 0.85 or least:
        L, B = _any(w, lo[0], hi[0]), _any(w, lo[1], hi[1])
        if B > L:
            raise Retry("wider than long")
        sizes |= {"length": L, "width": B}
    if say < 0.6 or 0.85 < say < 0.92:
        T = float(w.rng.choice([3, 4, 5, 6, 8, 10, 12]) if w.v.unit != "inch" else 6)
        sizes["thickness"] = T
    return w.v.named(pid, "plate", noun, sizes=sizes), L, B, T


# ------------------------------------------------------------------------------------------ holes in a plate
DRILLS = [2.2, 2.5, 3.2, 4, 4.2, 5, 5, 5.2, 6, 6, 6.5, 7, 8, 8, 9, 10, 10, 12, 14, 15, 16, 20]


class Pattern:
    """Holes in a plate: the keys of its line, where they are, and the words for them."""

    def __init__(self, w: Work, me: str, L: float, B: float, how: str, free_x: float = 2.0, free_y: float = 2.0):
        self.w, self.me, self.L, self.B, self.how = w, me, L, B, how
        r, v = w.rng, w.v
        self.d = d = float(r.choice(DRILLS))
        self.keys: dict[str, Any] = {"corner_holes": False}
        self.line = ""                                             # a feature line, for a hole that isn't in the middle
        n = r.randint(1, 12)
        hole = self._hole
        if how == "loose":                                         # only how many: one place for every number
            how = "middle" if n == 1 else "corners" if n == 4 else "row" if n % 2 or n == 2 else "grid"
            self.n, loose = n, True
        else:
            loose = False
        if how == "middle":
            self.n = 1
            self.keys["center_hole_diameter"] = d
            self.at = [(0.0, 0.0)]
            one = _a(w, hole(1))
            self.words = v.pick([f"{one} in the middle", f"{one} in its centre", f"{one} through the centre", f"{one} in the center"]) if not loose else one
        elif how == "corners":
            self.n = 4
            self.keys |= {"corner_holes": True, "corner_hole_diameter": d}
            i = 6.0
            tell = not loose and r.random() < 0.6
            if tell:
                i = float(r.randint(6, 20))
                self.keys["corner_hole_inset"] = i
            elif d > 7:                                            # wide holes stand as far from the edges as they are wide
                i = self.keys["corner_hole_inset"] = d
            self.at = [(a * (L / 2 - i), b * (B / 2 - i)) for a in (-1, 1) for b in (-1, 1)]
            far = v.length(i, kind="hole_end", parts=[me], dia=d) if tell else ""
            self.words = self._many(4) + ("" if loose else v.pick([" in the corners", ", one in each corner", " at the corners"]) + (v.pick([f", {far} from the edges", f", {far} in from each edge"]) if far else ""))
        elif how == "row":
            n = self.n = self.n if loose else r.randint(2, 12)
            across = not loose and r.random() < 0.15
            side, other, axis, no = (B, "width", "y", "cols") if across else (L, "length", "x", "rows")
            self.keys |= {"pattern": "grid", "grid_rows": n if across else 1, "grid_cols": 1 if across else n, "pattern_hole_diameter": d}
            way = "even" if loose else r.choice(["even", "even", "pitch", "pitch", "ends"])
            if way == "pitch":
                step = _any(w, d + 3, max(d + 3, (side - d - 6) / (n - 1)))
                self.keys[f"grid_spacing_{axis}"] = step
            elif way == "ends":
                end = _any(w, max(d / 2 + 2, 5), 30)
                step = (side - 2 * end) / (n - 1)
                self.keys[f"grid_spacing_{axis}"] = f"({me}.{other}-{f(2 * end)})/{n - 1}" if n > 2 else f"{me}.{other}-{f(2 * end)}"
            else:
                step = side / n
                self.keys[f"grid_spacing_{axis}"] = f"{me}.{other}/{n}"
            spots = [(k - (n - 1) / 2) * step for k in range(n)]
            self.at = [(0.0, q) if across else (q, 0.0) for q in spots]
            line = v.pick([" in a row", " in one row", " in a line", " in one straight line"]) + (v.pick([" across the width", " along the short side"]) if across else v.pick(["", "", " along the middle", " along its length"]))
            if loose:
                self.words = self._many(n)
            elif way == "pitch":
                t = v.length(step, kind="hole_pitch", parts=[me], dia=d)
                self.words = self._many(n) + line + v.pick([f", {t} apart", f", {t} from centre to centre", f" with {t} from one to the next", f", spaced {t}"])
            elif way == "ends":
                t = v.length(end, kind="hole_side" if across else "hole_end", parts=[me], dia=d)
                self.words = self._many(n) + line + v.pick([f", the outer ones {t} from the {'edges' if across else 'ends'}", f", the first and the last {t} from the edge", f", evenly spread, starting {t} from the edge"])
            else:
                self.words = self._many(n) + line + v.pick([", evenly spread", ", evenly spaced", ", spread evenly", " with equal spacing"])
        elif how == "grid":
            if loose:
                a, b = 2, n // 2
            else:
                a, b = r.randint(2, 5), r.randint(2, 7)
            n = self.n = a * b
            self.keys |= {"pattern": "grid", "grid_rows": a, "grid_cols": b, "pattern_hole_diameter": d}
            way = "even" if loose else r.choice(["even", "pitch", "pitch", "two", "ends"])
            if way == "pitch":
                px = py = _any(w, d + 3, 60)
                self.keys |= {"grid_spacing_x": px, "grid_spacing_y": py}
            elif way == "two":
                px, py = _any(w, d + 3, 80), _any(w, d + 3, 60)
                if px == py:
                    raise Retry("the same both ways")
                self.keys |= {"grid_spacing_x": px, "grid_spacing_y": py}
            elif way == "ends":
                end = _any(w, max(d / 2 + 2, 6), 25)
                px, py = (L - 2 * end) / (b - 1), (B - 2 * end) / (a - 1)
                self.keys |= {f"grid_spacing_{q}": f"({me}.{s}-{f(2 * end)})/{k - 1}" if k > 2 else f"{me}.{s}-{f(2 * end)}" for q, s, k in (("x", "length", b), ("y", "width", a))}
            else:
                px, py = L / b, B / a
                self.keys |= {"grid_spacing_x": f"{me}.length/{b}", "grid_spacing_y": f"{me}.width/{a}"}
            self.at = [((k - (b - 1) / 2) * px, (j - (a - 1) / 2) * py) for k in range(b) for j in range(a)]
            rows_, cols = _n(w, a, kind="rows", parts=[me], dia=d), _n(w, b, kind="cols", parts=[me], dia=d)
            if loose:
                self.words = self._many(n)
            else:
                self.words = v.pick([f"{rows_} rows of {cols} {hole(n, True)}", f"{self._many(n)} in {rows_} rows of {cols}",
                                     f"{_a(w, v.mark(str(a), kind='rows', parts=[me], dia=d, value=a))} x {v.mark(str(b), kind='cols', parts=[me], dia=d, value=b)} grid of {hole(n, True)}"])
                if way == "pitch":
                    t = v.length(px, kind="hole_pitch", parts=[me], dia=d)
                    self.words += v.pick([f", {t} apart", f", {t} apart both ways", f" at {t} spacing"])
                elif way == "two":
                    tx, ty = v.length(px, kind="step_x", parts=[me], dia=d), v.length(py, kind="step_y", parts=[me], dia=d)
                    self.words += v.pick([f", {tx} apart along the length and {ty} across the width", f", {tx} between the columns and {ty} between the rows"])
                elif way == "ends":
                    self.words += f", the outer ones {v.length(end, kind='hole_end', parts=[me], dia=d)} from the edges"
                else:
                    self.words += v.pick([", evenly spread", " spread evenly over the plate", ", evenly spaced"])
        elif how == "circle":
            n = self.n = r.randint(3, 12)
            self.keys |= {"pattern": "circular", "circle_count": n, "pattern_hole_diameter": d}
            if r.random() < 0.65:
                c = _any(w, 20, B - d - 8)
                self.keys["circle_pcd"] = c
                t = _a(w, v.length(c, True, kind="pcd", parts=[me], dia=d))
                on = v.pick([f" on {t} circle", f" on {t} bolt circle", f" in a ring {v.length(c, kind='pcd', parts=[me], dia=d)} across"])
            else:
                c, on = 0.6 * B, v.pick([" in a circle", " in a ring", " on a circle around the middle"])
                self.keys["circle_pcd"] = f"{me}.width*0.6"
            self.at = [(c / 2 * math.cos(2 * math.pi * k / n + math.pi / 2), c / 2 * math.sin(2 * math.pi * k / n + math.pi / 2)) for k in range(n)]
            self.words = self._many(n) + on + v.pick(["", "", ", evenly spaced"])
        else:                                                      # off: one hole, so far from two edges
            self.n = 1
            i, j = _any(w, d / 2 + 4, L / 2), _any(w, d / 2 + 4, B / 2)
            right, back = r.random() < 0.5, r.random() < 0.5
            at = [f"{me}.length/2-{f(i)}" if right else f"{f(i)}-{me}.length/2", f"{me}.width/2-{f(j)}" if back else f"{f(j)}-{me}.width/2"]
            self.line = f"feature {me} hole x={at[0]} y={at[1]} diameter={f(d)}"
            self.at = [((1 if right else -1) * (L / 2 - i), (1 if back else -1) * (B / 2 - j))]
            a, b = v.length(i, kind="hole_end", parts=[me], dia=d), v.length(j, kind="hole_side", parts=[me], dia=d)
            self.words = f"{_a(w, hole(1))} {a} from the {'right' if right else 'left'} edge and {b} from the {'back' if back else 'front'} edge"
        near = min((math.dist(p, q) for i_, p in enumerate(self.at) for q in self.at[:i_]), default=99)
        if near < d + 2 or any(abs(x_) + d / 2 > L / 2 - free_x or abs(y_) + d / 2 > B / 2 - free_y for x_, y_ in self.at):
            raise Retry("the holes don't fit")
        w.fact("holes_at", part=me, dia=d, at=[[round(a_, 4), round(b_, 4)] for a_, b_ in self.at], only=free_y < 4)

    def _hole(self, n: int, many: bool | None = None) -> str:
        """ "6 mm holes", "holes of 6 mm", "holes 6 mm in diameter" """
        v, d, c = self.w.v, self.d, dict(kind="hole", parts=[self.me], n=n)
        s = "holes" if (n > 1 if many is None else many) else "hole"
        if v.unitless and (n == 1 or v.chance(0.3)):      # "10 hole" would read as ten of them
            return f"{s} {v.mark('Ø' + f(d), value=d, **c)}"
        return v.pick([f"{v.length(d, True, **c)} {s}", f"{v.length(d, True, **c)} {s}", f"{s} of {v.length(d, **c)}", f"{s} {v.length(d, **c)} {v.pick(['in diameter', 'across', 'wide'])}"])

    def _many(self, n: int) -> str:
        what = self._hole(n, True)
        claim = dict(kind="hole_count", parts=[self.me], dia=self.d, value=n)
        if W.bare(what)[0].isdigit() and self.w.v.chance(0.9):      # "9 5.2 mm holes" is hard to read
            return f"{self.w.v.mark(W.NUMBERS[n], **claim)} {what}"
        return f"{_n(self.w, n, **{k: x for k, x in claim.items() if k != 'value'})} {what}"


PLATES = ["plate", "plate", "plate", "flat plate", "mounting plate", "panel", "rectangular plate", "sheet", "board"]
HOW = {"loose": 4, "middle": 1, "corners": 1, "row": 7, "grid": 5, "circle": 3, "off": 1.5}


def holes(w: Work) -> str:
    """A plate and its holes, nothing else."""
    how = w.rng.choices(list(HOW), list(HOW.values()))[0]
    p, L, B, T = _plate(w, "plate", w.v.pick(PLATES), (40, 25), (320, 220))
    mat = w.material(0.5)
    p.material = mat
    h = Pattern(w, "plate", L, B, how)
    if h.line:
        w.part("plate", "box", mat or "petg", length=L, width=B, height=T)
        w.parts.append(h.line)
    else:
        w.part("plate", "plate", mat or "petg", length=L, width=B, thickness=T, **h.keys)
    w.name = "Plate with holes" if h.n > 1 else "Plate with a hole"
    head = w.v.first(p, None, FLAT)
    if not w.v.terse and w.v.chance(0.12):                         # the holes first
        opener = w.v.pick(W.PLAIN_OPENERS)
        return f"{opener}{h.words}{',' if ',' in W.bare(h.words) else ''} in {head}."
    return _tell(w, head, [h.words])


def _legs(w: Work, m: Make, plate: str, words: bool = True) -> str:
    n, dia, high = w.rng.choice([3, 4, 4, 5, 6]), float(w.rng.randint(8, 18)), _any(w, 15, 150)
    m.legs(plate, n, dia, high)
    p = w.v.named(ids("leg", n), "leg", w.v.pick(["leg", "leg", "foot", "round leg"]), sizes={k: x for k, x in (("height", high), ("diameter", dia)) if k == "height" or w.said(1.5)})
    if "diameter" not in p.sizes and dia != 12:
        raise Retry("a size nobody stated")
    return w.v.first(p, "height") + w.v.pick(["", " under it", " underneath"])


def holes_and(w: Work) -> str:
    """A plate with holes that also has legs, spacers on it, or a bracket."""
    v, r = w.v, w.rng
    p, L, B, T = _plate(w, "plate", v.pick(PLATES[:5]), (80, 60), (300, 200))
    h = Pattern(w, "plate", L, B, r.choice(["loose", "row", "row", "grid", "middle", "circle"]), free_y=18)
    if h.keys.get("corner_holes") or 2.4 <= h.d <= 3.6:
        raise Retry("in the way of the screws")
    m = _mk(w)
    m.part("plate", "plate", length=L, width=B, thickness=T, **h.keys)
    w.name = "Plate with holes"
    what = r.choice(["legs", "legs", "spacers", "bracket"])
    if what == "legs":
        more = _legs(w, m, "plate")
        w.name += " on legs"
    elif what == "spacers":
        n, high = r.choice([2, 4, 4, 6]), _any(w, 10, 80)
        m.part(f"post_*{n}", "cylinder", diameter=10, height=high)
        m.mate(f"plate.top > post_*.bottom{rows(n, 'plate.length/2-8', 'plate.width/2-8')}")
        m.join("bolt post_*.bottom M3 thru plate into post_*")
        for i in ids("post", n):
            m.fact("stands_on", part=i, on="plate")
            m.screwed(i, "plate")
        q = v.named(ids("post", n), "post", v.pick(["spacer", "standoff", "post"]), sizes={"height": high})
        more = v.first(q, "height") + v.pick([" standing on it", " on top", " screwed onto it"])
        w.name += " and spacers"
        if n == 2 and any(abs(x) > L / 2 - 20 - h.d for x, _ in h.at):
            raise Retry("in the way of the spacers")
    else:
        b, u, wide = _any(w, 28, 45), _any(w, 25, 90), _any(w, 20, 50)
        if b + 4 + h.d / 2 > min(L / 2 - abs(x) for x, _ in h.at) or wide > B:
            raise Retry("in the way of the bracket")
        m.part("bracket", "bracket", base_length=b, upright_height=u, width=wide, thickness=4, upright_holes=0, hole_diameter=3.4)
        m.mate("plate.top > bracket.base_bottom dx=-(plate.length/2-bracket.base_length/2)")
        m.join("bolt bracket.base_hole_* M3 thru bracket into plate")
        m.fact("stands_on", part="bracket", on="plate")
        m.screwed("bracket", "plate")
        q = v.named("bracket", "bracket", sizes={"upright_height": u, "width": wide, "base_length": b} if w.said() else {"upright_height": u})
        if len(q.sizes) == 1:
            w.parts[-1] = w.parts[-1].replace(f"base_length={f(b)}", "base_length=30").replace(f"width={f(wide)}", "width=30")
            if h.d / 2 + 34 > min(L / 2 - abs(x) for x, _ in h.at):
                raise Retry("in the way of the bracket")
            b = 30
        foot = f", its foot {v.length(b, kind='size', parts=['bracket'], dim='base_length')} long" if q.sizes.pop("base_length", 0) else ""
        more = v.first(q) + foot + v.pick([" screwed on at one end", " at one end", " bolted to one end of it"])
        w.name += " and a bracket"
    said = [h.words, more]
    if not v.terse and v.chance(0.3):
        said.reverse()
    return _tell(w, v.first(p, None, FLAT), said)


# ------------------------------------------------------------------------------------------ a ready machine, its parts by other names
def _mat(w: Work, p: Any) -> str:
    """Now and then a part gets a material: " al6061" for its line."""
    if w.rng.random() < 0.16:
        p.material = w.rng.choice(["al6061", "al6061", "steel1018", "pla", "abs", "nylon", "asa", "brass"])
        return " " + p.material
    return ""


def _some(w: Work, offers: dict[str, Callable[[], str | None]], most: int = 3) -> list[str]:
    """One to three of the changes, in any order; each writes its lines and gives its words."""
    out = [offers[k]() for k in w.rng.sample(list(offers), w.rng.choices([1, 2, 3], [30, 45, 25])[0])]
    return [x for x in out if x]


def _flat(w: Work, lo: tuple[float, float], hi: tuple[float, float], thick: tuple[int, int] | None) -> dict[str, float]:
    """Length and width of a plate, its thickness, or all three."""
    how = w.rng.choices(["two", "all", "thick", "long"], [4, 4 if thick else 0, 2 if thick else 0, 1])[0]
    L, B = _any(w, lo[0], hi[0]), _any(w, lo[1], hi[1])
    if B > L:
        raise Retry("wider than long")
    out = {"length": L} if how == "long" else {} if how == "thick" else {"length": L, "width": B}
    if how in ("all", "thick"):
        out["thickness"] = float(w.rng.randint(*thick))
    return out


def _line(w: Work, pid: str, mat: str = "", **sizes: Any) -> None:
    if mat or sizes:
        w.parts.append(f"{pid}:{mat}" + "".join(f" {k}={f(x) if not isinstance(x, str) else x}" for k, x in sizes.items()))


def _ready(w: Work, head: list[str], offers: dict[str, Callable[[], str | None]]) -> str:
    said = _some(w, offers)
    if len(w.parts) < 2 and not w.duty:
        raise Retry("nothing changed")
    return _tell(w, _a(w, w.v.pick(head)), said)


def ready_stand(w: Work) -> str:
    v, r = w.v, w.rng
    w.parts = ["from motor_stand"]

    def plate() -> str:
        s = _flat(w, (90, 60), (220, 170), (3, 15))
        p = v.named("base", "plate", v.pick(["plate", "base plate", "foot plate", "bottom plate", "ground plate", "floor plate", "base", "stand plate", "bottom"]), sizes=s)
        _line(w, "base", _mat(w, p), **s)
        return v.first(p, None, FLAT)

    def wheel() -> str:
        s = {"diameter": _any(w, 30, 60)} | ({"width": float(r.randint(6, 16))} if w.said() else {})
        p = v.named("wheel", "wheel", v.pick(["wheel", "wheel", "drive wheel", "roller wheel"]), sizes=s)
        _line(w, "wheel", _mat(w, p), **s)
        return v.first(p, "diameter")

    def bracket() -> str:
        s = {"thickness": float(r.choice([3, 5, 6]))} if r.random() < 0.6 else {"width": float(r.randint(48, 60))}
        p = v.named("bracket", "bracket", v.pick(["bracket", "motor bracket", "L-bracket", "upright", "motor holder", "upright bracket", "angle"]), sizes=s)
        _line(w, "bracket", _mat(w, p), **s)
        return v.first(p)

    def motor() -> str:
        if r.random() < 0.5:
            _line(w, "motor", body_length=(b := float(r.choice([28, 34, 38, 44]))))
            return f"a motor body {v.length(b, kind='size', parts=['motor'], dim='body_length')} long"
        return _a(w, v.mark("NEMA 17", kind="frame", parts=["motor"], value="NEMA 17") + v.pick([" motor", " stepper", "", " on it"]))

    w.fact("motor_on_bracket", motor="motor", bracket="bracket", plate="base")
    w.fact("on_shaft", part="wheel", shaft="motor", where="centre")
    return _ready(w, ["motor stand", "stand for a motor", "motor stand with a wheel", "little motor stand", "motor holder with a wheel", "stand with a motor and a wheel", "stepper stand", "motor test stand", "motor on a stand"],
                  {"plate": plate, "wheel": wheel, "bracket": bracket, "motor": motor})


def ready_reduction(w: Work) -> str:
    v, r = w.v, w.rng
    w.parts = ["from gear_reduction"]
    size: dict[str, Any] = {"m": 1.5, "a": 18, "b": 45}

    def gears() -> str:
        how = r.choice(["ratio", "teeth", "module", "big"])
        if how == "module":
            size["m"] = r.choice([1, 1.25, 2])
            _line(w, "pinion", module=size["m"])
            return f"{v.pick(['module ', 'mod '])}{v.mark(f(size['m']), kind='module', parts=['pinion', 'gear'], value=size['m'])} gears"
        if how == "ratio":
            k = r.choice([2, 3, 3.5, 4, 5])
            size["b"] = int(18 * k)
            _line(w, "gear", teeth=size["b"])
            t = v.mark(v.pick([f"{f(k)}:1", f"{f(k)} to 1"]), kind="ratio", parts=["pinion", "gear"], value=k)
            return _a(w, f"{t} ratio") if r.random() < 0.5 else f"a ratio of {t}"
        size["b"] = r.randint(30, 80)
        big = v.pick(["big gear", "large gear", "output gear", "driven gear", "slow gear", "larger gear"])
        out = f"{_a(w, big)} with {v.mark(str(size['b']), kind='teeth', parts=['gear'], value=size['b'])} teeth"
        if how == "teeth":
            size["a"] = r.randint(18, 26)
            _line(w, "pinion", teeth=size["a"])
            small = v.pick(["small gear", "motor gear", "drive gear", "little gear", "fast gear"])
            out = f"{_a(w, small)} with {v.mark(str(size['a']), kind='teeth', parts=['pinion'], value=size['a'])} teeth and " + out
        _line(w, "gear", teeth=size["b"])
        return out

    def plates() -> str:
        s = _flat(w, (120, 84), (220, 180), None)
        size["plate"] = s
        p = v.named(["back", "front"], "plate", v.pick(["plate", "plate", "side plate", "outer plate", "housing plate", "cover plate", "case plate", "end plate"]), sizes=s, counted=v.chance(0.6))
        _line(w, "back", **s)
        return v.first(p, None, FLAT)

    def posts() -> str:
        d = float(r.randint(8, 14))
        for i in range(1, 5):
            _line(w, f"spacer_{i}", diameter=d)
        return v.first(v.named(ids("spacer", 4), "post", v.pick(["spacer", "pillar", "post", "standoff", "column"]), sizes={"diameter": d}, counted=v.chance(0.5)), "diameter")

    def load() -> str:
        t = r.choice([15, 25, 30, 40, 60, 70, 80])
        w.duty = f"duty load_torque_ncm={t}"
        return "a load of " + v.mark(v.pick([f"{t} Ncm", f"{t} N·cm", f"{f(t / 100)} Nm"]), kind="duty", key="load_torque_ncm", value=t) + v.pick(["", " at the output"])

    w.fact("mesh", a="pinion", b="gear")
    text = _ready(w, ["gearbox", "gear reduction", "reduction gearbox", "gear reducer", "small gearbox", "gearbox with a motor", "spur gear box", "gear unit", "gearbox between two plates".replace("two", v.mark("two", kind="count", parts=["back", "front"], value=2))],
                  {"gears": gears, "plates": plates, "posts": posts, "load": load})
    long, wide = size["m"] * (size["a"] + size["b"] + 2) + 30, max(84, size["m"] * (size["b"] + 2) + 6)
    s = size.get("plate", {})
    if s:
        if s.get("length", 120) < long or s.get("width", 84) < wide:
            raise Retry("the gears are larger than the plates")
    elif size != {"m": 1.5, "a": 18, "b": 45}:
        w.parts.append("back: length=pinion.module*(pinion.teeth+gear.teeth+2)+30 width=max(84,gear.module*(gear.teeth+2)+6)")
    return text


def _grips(long: float, wide: float, plates: float, opens: float, thing: float) -> bool:
    """Whether the stock gripper works with these sizes: its fingers reach out of the plates, swing clear of the spacers in the plates'
    corners, meet what they hold flat enough, and are short enough for the motor to hold it. FORGE's checks measure the same on the
    machine; here it only spares a build that they would refuse."""
    turn = math.radians(opens)
    reach = long - 8 - plates / 2                                  # the gear's axis is 8 mm from the finger's end, in the middle of the plates
    x, y = 56 - 23.25, plates / 2 - 7                              # a spacer, seen from the axis of the gear next to it
    clear = x * math.cos(turn) - y * math.sin(turn) > wide - 21.25 + 4.5 + 2 or x * math.sin(turn) + y * math.cos(turn) > long - 8 + 4.5 + 2
    closed = math.degrees(math.asin(min(1.0, (thing / 2 - 2) / (long - 8))))
    return reach >= 15 and clear and closed <= min(16.0, opens - 1) and long <= 105


def ready_gripper(w: Work) -> str:
    v, r = w.v, w.rng
    w.parts = ["from gripper"]
    size: dict[str, float] = {"plates": 90.0, "wide": 12.0, "opens": 30.0, "thing": 40.0}

    def fingers() -> str:
        offer = {"length": _any(w, 68, 105), "width": float(r.randint(9, 16)), "thickness": float(r.randint(5, 10))}
        s = {k: offer[k] for k in r.choice([("length",), ("length",), ("length", "width"), ("length", "width", "thickness"), ("thickness",), ("length", "thickness"), ("width",)])}
        p = v.named(["finger_a", "finger_b"], "arm", v.pick(["finger", "finger", "jaw", "arm", "claw", "prong", "gripping arm", "tong"]), sizes=s, counted=v.chance(0.4))
        size.update(({"finger": s["length"]} if "length" in s else {}) | ({"wide": s["width"]} if "width" in s else {}))
        _line(w, "finger_a", **{"height" if k == "thickness" else k: x for k, x in s.items()})
        return v.first(p, "length", FLAT)

    def plates() -> str:
        b = _any(w, 90, 138)
        p = v.named(["back", "front"], "plate", v.pick(["plate", "side plate", "outer plate", "housing plate", "case plate"]), sizes={"width": b}, counted=v.chance(0.6))
        size["plates"] = b
        _line(w, "back", width=b)
        return v.first(p)

    def opens() -> str:
        o = size["opens"] = r.choice([15, 20, 25, 35, 40])
        w.duty += f" open_deg={o}"
        return f"an opening of {v.mark(f'{o} degrees', kind='duty', key='open_deg', value=o)} on each side"

    def thing() -> str:
        o = size["thing"] = float(r.randint(22, 45))
        w.duty += f" object_width={f(o)}"
        return f"room for something {v.length(o, kind='duty', key='object_width')} wide"

    w.fact("mesh", a="gear_a", b="gear_b")
    text = _ready(w, ["gripper", "robot gripper", "robot hand", "claw", "grabber", "gripper driven by a motor", "mechanical claw", "geared gripper"],
                  {"fingers": fingers, "plates": plates, "opens": opens, "thing": thing})
    w.duty = "duty" + w.duty if w.duty else ""
    if not _grips(size.get("finger", size["plates"] / 2 + 35), size["wide"], size["plates"], size["opens"], size["thing"]):
        raise Retry("it wouldn't grip")
    if "finger" not in size and size["plates"] > 90:               # wider plates, longer fingers: they stick out as far as before
        at = next((i for i, x in enumerate(w.parts) if x.startswith("finger_a:")), None)
        if at is None:
            w.parts.append("finger_a: length=back.width/2+35")
        else:
            w.parts[at] += " length=back.width/2+35"
    return text


def ready_robot(w: Work) -> str:
    v, r = w.v, w.rng
    w.parts = ["from robot_base"]
    size = {"wheel": 90.0, "thick": 6.0, "bracket": 4.0}

    def deck() -> str:
        s = _flat(w, (150, 120), (300, 220), (3, 10))
        size["thick"] = s.get("thickness", 6.0)
        p = v.named("deck", "plate", v.pick(["plate", "base plate", "deck", "chassis plate", "platform", "chassis", "body plate", "floor plate", "main plate"]), sizes=s)
        _line(w, "deck", _mat(w, p), **s)
        return v.first(p, None, FLAT)

    def wheels() -> str:
        s = {"diameter": _any(w, 80, 160)} | ({"width": float(r.randint(10, 15))} if w.said(0.8) else {})
        size["wheel"] = s["diameter"]
        p = v.named(["wheel_l", "wheel_r"], "wheel", v.pick(["wheel", "wheel", "drive wheel"]), sizes=s, counted=v.chance(0.5))
        _line(w, "wheel_l", **s)
        return v.first(p, "diameter")

    def skids() -> str:
        d = float(r.randint(12, 24))
        p = v.named(["skid_front", "skid_rear"], "post", v.pick(["skid", "glider", "support foot", "sliding foot", "support post"]), sizes={"diameter": d}, counted=v.chance(0.5))
        _line(w, "skid_front", diameter=d)
        _line(w, "skid_rear", diameter=d)
        return v.first(p, "diameter")

    def brackets() -> str:
        t = float(r.choice([3, 5, 6]))
        size["bracket"] = t
        p = v.named(["bracket_l", "bracket_r"], "bracket", v.pick(["bracket", "motor bracket", "L-bracket", "motor holder", "angle"]), sizes={"thickness": t}, counted=v.chance(0.4))
        _line(w, "bracket_l", thickness=t)
        return v.first(p)

    def load() -> str:
        k = r.choice([0.3, 0.4, 0.6, 0.8, 1.2, 1.5, 1.8, 2, 2.5])
        w.duty = f"duty payload_kg={f(k)}"
        return "a load of " + v.mark(f"{f(k * 1000)} g" if k < 1 else f"{f(k)} kg", kind="duty", key="payload_kg", value=k) + v.pick([" on top", " on it", ""])

    w.fact("wheels_on_ground", wheels=["wheel_l", "wheel_r"])
    text = _ready(w, ["robot base", "robot", "robot chassis", "driving robot", "rolling robot base", "mobile robot", "robot on wheels", "robot platform"],
                  {"deck": deck, "wheels": wheels, "skids": skids, "brackets": brackets, "load": load})
    if size["wheel"] / 2 - 30.2 - size["thick"] - (size["bracket"] - 4) < 5:
        raise Retry("the wheels are too small for this deck")
    return text


# ------------------------------------------------------------------------------------------ bearings in plates and uprights
def _bearing(w: Work, n: int, pids: list[str]) -> tuple[str, Any, int, float, float]:
    """(library item, as it is named, bore, outer diameter, width)"""
    v, r = w.v, w.rng
    if r.random() < 0.65:
        key = r.choice(list(BEARINGS))
        named = v.named(pids, "bearing", v.pick([f"{key} bearing", f"{key} ball bearing"]), hardware="bearing_" + key)
    else:
        key = USUAL[r.choice([5, 6, 8, 8, 10, 12, 15])]
        named = v.named(pids, "bearing", v.pick(["ball bearing", "bearing"]))
        named.extra = "" if key == "608" else "-"                  # for which shaft must then be said
    return key, named, *BEARINGS[key]


def _seat(b: str, host: str, stated: float | None, width: float) -> tuple[str, str]:
    """(the offset of the bearing from the face it is put in, the joint of its seat): the seat is as deep as the bearing is wide, less
    the millimetre it stands proud; in a thinner part it stops a millimetre before the far side, at least half the bearing down."""
    deep = f"{b}.width" if stated is None or stated >= width else f"{host}.thickness"
    return f"+1-{deep}", f"pass {b}.outer thru {host} c=0 depth={deep}-1 opening={b}.outer_diameter-2.6"


def seat_plate(w: Work) -> str:
    """A ball bearing let into a plate that is as thick as stated, or as the bearing is wide; mostly with a shaft in it."""
    v, r = w.v, w.rng
    key, bearing, bore, od, t = _bearing(w, 1, ["bearing"])
    T = float(r.randint(math.ceil(t / 2) + 2, 25)) if r.random() < 0.6 else None
    L, B = 100.0, 80.0
    sizes: dict[str, float] = {}
    if r.random() < 0.7:
        L, B = _any(w, od + 14, 220), _any(w, od + 14, 160)
        if B > L:
            raise Retry("wider than long")
        sizes = {"length": L, "width": B}
    if T:
        sizes["thickness"] = T
    m = _mk(w)
    m.plate("plate", L, B, T if T else "bearing.width")
    m.bought("bearing", "bearing_" + key)
    off, seat = _seat("bearing", "plate", T, t)
    m.mate(f"plate.top > bearing.side_b {off}")
    m.join(seat)
    w.fact("seat_in", bearing="bearing", host="plate")
    p = v.named("plate", "plate", v.pick(["plate", "plate", "base plate", "panel", "mounting plate"]), sizes=sizes)
    w.name = "Bearing in a plate"
    shaft = ""
    loose = bearing.extra == "-"
    bearing.extra = ""
    if r.random() < 0.7:
        long = _any(w, t + 30, 180) if r.random() < 0.7 else 80.0
        w.part("shaft", "cylinder", "steel1018", diameter="bearing.bore_diameter", height=long)
        m.mate("bearing.bore = shaft.axis -bearing.width/2-4")
        w.fact("bearing_in", bearing="bearing", host="plate", shaft="shaft")
        w.fact("upright", shaft="shaft", plate="plate")
        s = v.named("shaft", "shaft", v.pick(["shaft", "rod", "axle", "spindle"]), sizes=({"diameter": float(bore)} if loose or w.said() else {}) | ({"length": long} if long != 80 or w.said() else {}))
        shaft = v.first(s, "diameter") + v.pick([" in it", " standing in it", " that turns in it", " through it"])
        w.name = "Shaft in a bearing in a plate"
    elif loose:
        raise Retry("which bearing?")
    one = v.first(bearing)
    set_ = v.pick(["let into it", "pressed into it", "set into it", "sunk into it", "in the middle"])
    return _tell(w, v.first(p, None, FLAT), [f"{one} {set_}", shaft])


def seat_upright(w: Work) -> str:
    """One or two upright brackets with a bearing in each, and a level shaft."""
    v, r = w.v, w.rng
    n = r.choice([1, 2, 2])
    bids, hids = ids("bearing", n), ids("support", n)
    key, bearing, bore, od, t = _bearing(w, n, bids)
    T = float(r.randint(math.ceil(t / 2) + 2, 18)) if r.random() < 0.6 else None
    high = _any(w, max(od / 2 + 12, 25, 1.5 * (T or t) + 4), 100)
    between = _any(w, 60, 180)
    g = "_*" if n == 2 else ""
    b, h = "bearing" + g, "support" + g
    b1, h1 = bids[0], hids[0]
    foot = max(30.0, (T or t) + 22)
    long = between + r.choice([30, 40, 50]) if n == 2 else _any(w, t + 30, 120)
    m = _mk(w)
    m.plate("base", between + 2 * 25 if n == 2 else 100, max(60, 5 * math.ceil((od + 22) / 5)))
    m.part("support" + ("_*2" if n == 2 else ""), "bracket", base_length=foot, upright_height=f"2*{f(high)}-{h1}.thickness", width=f"{b1}.outer_diameter+12", thickness=T if T else f"{b1}.width",
           bend_radius=1, base_holes=1, upright_holes=0, hole_diameter=3.4)
    m.bought("bearing" + ("_*2" if n == 2 else ""), "bearing_" + key)
    w.part("shaft", "cylinder", "steel1018", diameter=f"{b1}.bore_diameter", height=long)
    off, seat = _seat(b, h, T, t)
    if n == 2:
        x = f"support_1.base_length/2-support_1.thickness/2-{f(between / 2 + 1)}"
        m.mate(f"base.top > support_*.base_bottom at={x},0,0;-({x}),0,180")
    else:
        m.mate("base.top > support.base_bottom")
    m.mate(f"{h}.upright_inner > {b}.side_b {off}", f"{b1}.bore = shaft.axis -(shaft.height-{f(between)})/2" if n == 2 else f"{b1}.bore = shaft.axis -shaft.height/2")
    m.join(f"bolt {h}.base_hole_* M3 thru {h} into base", seat)
    for i, j in zip(bids, hids):
        w.fact("bearing_in", bearing=i, host=j, shaft="shaft")
        w.fact("seat_in", bearing=i, host=j)
        m.screwed(j, "base")
    w.fact("level", shaft="shaft", plate="base")
    loose, bearing.extra = bearing.extra == "-", ""
    p = v.named(hids, "support", v.pick(["upright", "bracket", "upright bracket", "support", "L-bracket", "bearing bracket"]), sizes={"thickness": T} if T else {})
    s = v.named("shaft", "shaft", v.pick(["shaft", "rod", "axle"]), sizes=({"diameter": float(bore)} if loose or w.said() else {}) | ({"length": long}))
    w.name = "Shaft in two bearings" if n == 2 else "Shaft in a bearing on a bracket"
    t_ = v.length(high, kind="axis_height", parts=["shaft"], over="base")
    up_ = (f"its axis {t_} above the base plate", v.pick([f"Its axis is {t_} above the base plate", f"The middle of the {s.noun} is {t_} above the base plate", f"It runs {t_} above the base plate, measured at its axis"]))
    each = v.pick([", a bearing in each", ", each with a bearing"]) if v.chance(0.5) and not bearing.hardware else f", {'each with ' if n == 2 else 'with '}" + (v.first(bearing) if n == 1 else W.article(v.mark(key, kind="hardware", parts=bids, value="bearing_" + key) + " bearing") if bearing.hardware else "a ball bearing") + " in it"
    if n == 1 and "each" in each:
        each = ", with a bearing in it"
    return _tell(w, v.first(s, "diameter"), [v.first(p) + each, up_], joint=v.pick(["in", "held by", "carried by"])) if not v.terse else _tell(w, v.first(s, "diameter"), [v.first(p) + each, up_])


# ------------------------------------------------------------------------------------------ stacks, posts, rods
LAYERS = ["plate", "plate", "plate", "shelf", "deck", "layer", "level", "panel", "tier"]


def stack(w: Work) -> str:
    """Two to six alike plates, the free gap between them stated: every post is as long as that gap."""
    v, r = w.v, w.rng
    n = r.choice([2, 2, 3, 3, 4, 4, 5, 6])
    gap = _any(w, 12, 120 if n < 4 else 80)
    noun = v.pick(LAYERS)
    q = W.slug(noun)
    P = ids(q, n)
    p, L, B, T = _plate(w, q, noun, (70, 50), (300, 220))
    p.ids = P
    if T > 10:
        raise Retry("heavy")
    dia = float(r.randint(8, 16)) if w.said(1.2) else 10.0
    m = _mk(w)
    m.plate(f"{q}_*{n}", L, B, T)
    inner = 2 * dia
    if min(L, B) < 2 * inner + 2 * dia + 10:
        raise Retry("no room for two sets of posts")
    groups = []
    for k in range(1, n):
        s = "post" if n == 2 else f"post_{'abcde'[k - 1]}"
        a, b, i = f"{q}_{k}", f"{q}_{k + 1}", 8 if k % 2 else 8 + dia + 4          # the screws of two gaps must not meet
        m.part(f"{s}_*4", "cylinder", diameter=dia, height=gap)
        m.mate(f"{a}.top > {s}_*.bottom corners={q}_1.length/2-{f(i)},{q}_1.width/2-{f(i)}", f"{a}.top > {b}.bottom +{s}_1.height")
        m.join(f"bolt {s}_*.bottom M3 thru {a} into {s}_*", f"bolt {s}_*.top M3 thru {b} into {s}_*")
        w.fact("over", upper=b, lower=a)
        w.fact("same_outline", a=b, b=a)
        m.screwed(f"{s}_1", a)
        m.screwed(f"{s}_1", b)
        groups.append(ids(s, 4))
    w.name = "Two plates on posts" if n == 2 else "Stack of plates on posts"
    t = v.length(gap, kind="between", parts=P)
    every = [i for g in groups for i in g]
    if n == 2:
        space = v.pick([f"{t} of free space between them", f"a gap of {t} between them", f"{t} of air between them", f"a clear gap of {t}"])
    else:
        space = v.pick([f"{t} of free space between neighbours", f"a gap of {t} from one to the next", f"{t} of air between them", f"a clear {v.length(gap, True, kind='between', parts=P)} gap at every level",
                        f"{t} free between one and the next"])
    posts = v.named(every, "post", v.pick(["post", "spacer", "pillar", "standoff", "column"]), sizes={"diameter": dia} if dia != 10 else {}, counted=False)
    each = v.count(4, True, kind="count_each", groups=groups) if n > 2 else v.count(4, True, kind="count", parts=every)
    say = v.chance(0.5) and "pair" not in W.bare(each)
    held = v.first(posts, "diameter")
    held = (f"{each} {held}" + (" in every gap" if n > 2 else v.pick([" at the corners", ""]))) if say else (held + v.pick([" in the corners", " between them"])) if dia != 10 or v.chance(0.3) else ""
    plates = v.first(p, None, FLAT)
    head = plates if v.chance(0.6) or v.terse else f"a stack of {plates}"
    return _tell(w, head, [space, held] if v.chance(0.7) or not held else [held, space], many=head == plates)


def posts(w: Work) -> str:
    """Round posts, rods or legs, counted, their diameter and length stated."""
    v, r = w.v, w.rng
    n, dia, long = r.choice([2, 3, 4, 4, 5, 6, 7, 8]), float(r.randint(8, 30)), _any(w, 20, 250)
    p, L, B, T = _plate(w, "plate", v.pick(["plate", "base plate", "base", "board", "panel"]), (80, 60), (320, 240), own=(160, 100, 6))
    inset = 8.0 if dia <= 16 else math.ceil(dia / 2)
    if L - 2 * inset < ((n + 1) // 2 - 1) * (dia + 4) or B - 2 * inset < dia + 4:
        raise Retry("no room for them")
    legs = r.random() < 0.4
    mat = w.material(0.35)
    m = _mk(w)
    m.plate("plate", L, B, T)
    s = "leg" if legs else "post"
    w.part(f"{s}_*{n}", "cylinder", mat or "petg", diameter=dia, height=long)
    where = rows(n, f"plate.length/2-{f(inset)}", f"plate.width/2-{f(inset)}")
    a, b, what = ("bottom", "top", "hangs_from") if legs else ("top", "bottom", "stands_on")
    m.mate(f"plate.{a} > {s}_*.{b}{where}")
    m.join(f"bolt {s}_*.{b} M3 thru plate into {s}_*")
    for i in ids(s, n):
        w.fact(what, **{"part": i, "under" if legs else "on": "plate"})
        m.screwed(i, "plate")
    q = v.named(ids(s, n), s, v.pick(["leg", "round leg", "leg", "foot"] if legs else ["post", "round post", "rod", "round rod", "pin", "pillar", "peg", "round bar"]), sizes={"diameter": dia, "length" if v.chance(0.5) else "height": long}, material=mat)
    w.name = "Plate on round legs" if legs else "Plate with round posts"
    return _tell(w, v.first(p, None, FLAT), [v.first(q, "diameter") + (v.pick(["", " under it"]) if legs else v.pick([" standing on it", " on top", " upright on it"]))])


def apart(w: Work) -> str:
    """Two or more rods, or spindles in bearings, a stated distance between them."""
    v, r = w.v, w.rng
    n, spin = r.choice([2, 2, 2, 3, 4]), r.random() < 0.5
    m = _mk(w)
    S = ids("rod", n)
    far = _any(w, 25, 160 if n == 2 else 70)
    at = ";".join(f"{f((k - (n - 1) / 2) * far)},0" for k in range(n))
    long = _any(w, 30, 160)
    if spin:
        key, bearing, bore, od, t = _bearing(w, n, ids("bearing", n))
        loose, bearing.extra, dia = bearing.extra == "-", "", float(bore)
        if far < od + 4:
            raise Retry("the bearings would touch")
        wide = od
    else:
        dia = wide = float(r.randint(6, 25))
        if far < dia + 5:
            raise Retry("the rods would touch")
    p, L, B, T = _plate(w, "plate", v.pick(["plate", "base plate", "board"]), (70, 50), (400, 200), own=(far * (n - 1) + 60, 80, 6))
    if L < far * (n - 1) + wide + 12 or B < wide + 12:
        raise Retry("the plate is too short")
    T_ = p.sizes.get("thickness")
    if spin and T_ and T_ < t / 2 + 2:
        raise Retry("too thin for the bearing")
    m.plate("plate", L, B, T if T_ or not spin else "bearing_1.width")
    if spin:
        m.bought(f"bearing_*{n}", "bearing_" + key)
        w.part(f"rod_*{n}", "cylinder", "steel1018", diameter="bearing_*.bore_diameter", height=long)
        off, seat = _seat("bearing_*", "plate", T_, t)
        if long < t + 12:
            raise Retry("too short a shaft")
        m.mate(f"plate.top > bearing_*.side_b {off} at={at}", "bearing_*.bore = rod_*.axis -bearing_*.width/2-4")
        m.join(seat)
        for i, j in zip(S, ids("bearing", n)):
            w.fact("bearing_in", bearing=j, host="plate", shaft=i)
            w.fact("seat_in", bearing=j, host="plate")
    else:
        mat = "steel1018" if r.random() < 0.3 else "petg"
        w.part(f"rod_*{n}", "cylinder", mat, diameter=dia, height=long)
        m.mate(f"plate.top > rod_*.bottom at={at}")
        m.join("bolt rod_*.bottom M3 thru plate into rod_*")
        for i in S:
            w.fact("stands_on", part=i, on="plate")
            m.screwed(i, "plate")
    w.fact("upright", shaft=S[0], plate="plate")
    q = v.named(S, "shaft", v.pick(["shaft", "spindle", "axle", "rod"] if spin else ["rod", "pin", "upright rod", "round bar", "post", "upright shaft"]), sizes={"length": long} | ({"diameter": dia} if not spin or loose or w.said() else {}),
                material="steel1018" if not spin and mat == "steel1018" else None)
    t = v.length(far, kind="pitch", parts=S)
    space = v.pick([f"{t} apart", f"{t} from axis to axis", f"{t} from one to the next", f"with {t} between their axes"])
    turn = f", each in {_a(w, bearing.noun) if not bearing.hardware else W.article(v.mark(key, kind='hardware', parts=ids('bearing', n), value='bearing_' + key) + ' bearing')}" if spin else ""
    w.name = "Upright shafts in bearings" if spin else "Plate with upright rods"
    return _tell(w, v.first(p, None, FLAT), [f"{v.first(q, 'diameter')}{'' if space.startswith('with') else ','} {space}{turn}"])


def standoffs(w: Work) -> str:
    """Two plates on six, eight or ten standoffs in two rows, a screw in each end."""
    v, r = w.v, w.rng
    n, size_ = r.choice([4, 6, 6, 8, 8, 10, 10]), r.choice(["M3", "M3", "M4"])
    gap = _any(w, 14, 120)
    dia = float(r.randint(9 if size_ == "M3" else 11, 18)) if w.said(1.2) else 12.0
    k = n // 2
    p, L, B, T = _plate(w, "lower", "plate", (90, 60), (340, 220), own=(200, 100, 5))
    i = math.ceil(dia / 2) + 3
    if (L - 2 * i) / (k - 1) < dia + 6 or B - 2 * i < dia + 6 or T > 8:
        raise Retry("no room for them")
    m = _mk(w)
    m.plate("lower", L, B, T)
    m.plate("upper", "lower.length", "lower.width", "lower.thickness")
    m.part(f"standoff_*{n}", "cylinder", diameter=dia, height=gap)
    x, y = f"(lower.length/2-{i})", f"lower.width/2-{i}"
    along = {2: [x, f"-{x}"], 3: [x, "0", f"-{x}"], 4: [x, f"{x}/3", f"-{x}/3", f"-{x}"], 5: [x, f"{x}/2", "0", f"-{x}/2", f"-{x}"]}[k]
    m.mate("lower.top > standoff_*.bottom at=" + ";".join([f"{a},{y}" for a in along] + [f"{a},-({y})" for a in along]), "lower.top > upper.bottom +standoff_1.height")
    m.join(f"bolt standoff_*.bottom {size_} thru lower into standoff_*", f"bolt standoff_*.top {size_} thru upper into standoff_*")
    S = ids("standoff", n)
    w.fact("over", upper="upper", lower="lower")
    w.fact("same_outline", a="upper", b="lower")
    w.fact("in_rows", parts=S, on="lower", rows=2)
    w.fact("screws", n=2 * n)
    for j in S:
        m.screwed(j, "lower")
        m.screwed(j, "upper")
    p.ids = ["lower", "upper"]
    q = v.named(S, "post", v.pick(["standoff", "standoff", "spacer", "pillar", "post"]), sizes={"diameter": dia} if dia != 12 else {})
    t = v.length(gap, kind="gap", parts=["lower", "upper"])
    M = v.mark(size_, kind="screw", value=size_, parts=S, into=S)
    screws = v.pick([f", {_a(w, M + ' screw')} in each end", f", screwed at both ends with {M}", f", fixed by {_a(w, M + ' screw')} at either end"]) if size_ == "M4" or v.chance(0.6) else v.pick([", a screw in each end", ", screwed at both ends", ""])
    lines = f" in {_n(w, 2, kind='in_rows', parts=S, over='lower')} rows" if v.chance(0.4) else ""
    w.name = "Two plates on standoffs"
    if not v.terse and v.chance(0.4):
        return _tell(w, v.first(p, None, FLAT), [f"{t} {v.pick(['of space', 'of room', 'free'])} between them", v.first(q, "diameter") + lines + screws], many=True)
    return _tell(w, v.first(p, None, FLAT), [v.first(q, "diameter") + lines + f" holding them {t} apart" + screws], many=True)


# ------------------------------------------------------------------------------------------ wheels side by side, total heights, single parts
def wheels(w: Work) -> str:
    """Wheels lying side by side on motors under one plate: free of each other and above the screws."""
    v, r = w.v, w.rng
    n, D, wide = r.choice([2, 2, 2, 3]), _any(w, 40, 140), float(r.randint(8, 18))
    say_gap, gap = r.random() < 0.6, 10.0
    if say_gap:
        gap = _any(w, 4, 60)
    if D + gap < 48:
        raise Retry("the motors would touch")
    M, Q = ids("motor", n), ids("wheel", n)
    m = _mk(w)
    sizes: dict[str, float] = {}
    if r.random() < 0.4:
        L, B = _any(w, 120, 480), _any(w, 60, 200)
        if L < (n - 1) * (D + gap) + 60 or B > L:
            raise Retry("the plate is too short")
        sizes = {"length": L, "width": B}
    T = float(r.randint(4, 8)) if w.said() else 6.0
    if T != 6:
        sizes["thickness"] = T
    step = f"(wheel_1.diameter+{f(gap)})"
    m.plate("plate", sizes.get("length", f"{n}*{step}" if D >= 60 else f"{n - 1}*{step}+70"), sizes.get("width", "max(wheel_1.diameter,60)"), T)
    m.bought(f"motor_*{n}", "nema17")
    said_w = w.said()
    m.part(f"wheel_*{n}", "wheel", diameter=D, width=wide if said_w else 15, bore_type="round", bore_diameter="motor_*.shaft_diameter", tire_groove=False)
    at = f"-{step}/2,0;{step}/2,0" if n == 2 else f"-{step},0;0,0;{step},0"
    m.mate(f"plate.bottom > motor_*.face at={at}", f"motor_*.shaft > wheel_*.hub_back +plate.thickness+{ABOVE}")
    m.join("pass motor_*.pilot thru plate c=0.3", "bolt motor_*.mount_* thru plate")
    for a, b in zip(M, Q):
        w.fact("motor_on_plate", motor=a, plate="plate", side="below")
        w.fact("on_shaft", part=b, shaft=a, where="centre")
        w.fact("clear_above", part=b, over="plate", least=3.5)
    w.fact("apart", parts=Q, least=3)
    p = v.named("plate", "plate", v.pick(["plate", "base plate", "panel"]), sizes=sizes)
    q = v.named(Q, "wheel", sizes={"diameter": D} | ({"width": wide} if said_w else {}))
    noun = v.pick(["NEMA 17 motor", "NEMA 17 stepper", "motor", "stepper motor"])
    z = v.named(M, "motor", noun, hardware="nema17" if "17" in noun else None)
    free = f"{v.length(gap, kind='between', parts=Q)} {v.pick(['of free space between the wheels', 'between their rims', 'free between the wheels'])}" if say_gap else v.pick(["room between the wheels so they don't touch", "enough space that the wheels never touch", ""])
    w.name = "Wheels on motors under a plate"
    return _tell(w, v.first(p, None, FLAT), [v.first(z) + v.pick([" under it", " underneath"]), v.first(q, "diameter") + v.pick([" on their shafts", " on the shafts"]), free])


def total(w: Work) -> str:
    """The height of the whole thing stated, not that of its legs or posts: the plates come off it."""
    v, r = w.v, w.rng
    two = r.random() < 0.5
    H = _any(w, 40, 260)
    p, L, B, T = _plate(w, "top", v.pick(["plate", "top", "flat top"]) if not two else "plate", (80, 60), (320, 240), own=(160, 100, 6))
    if H < 2 * T + 25:
        raise Retry("too low")
    m = _mk(w)
    every: list[str]
    if two:
        m.plate("lower", L, B, T)
        m.plate("upper", "lower.length", "lower.width", "lower.thickness")
        m.part("post_*4", "cylinder", diameter=12, height=f"{f(H)}-lower.thickness-upper.thickness")
        m.mate("lower.top > post_*.bottom corners=lower.length/2-8,lower.width/2-8", "lower.top > upper.bottom +post_1.height")
        m.join("bolt post_*.bottom M3 thru lower into post_*", "bolt post_*.top M3 thru upper into post_*")
        w.fact("over", upper="upper", lower="lower")
        p.ids, every = ["lower", "upper"], ids("post", 4)
        w.name = "Two plates on posts"
        hold = v.first(v.named(every, "post", v.pick(["post", "spacer", "pillar"]), counted=v.chance(0.7))) + " between them"
    else:
        n = r.choice([3, 4, 4, 6])
        m.plate("top", L, B, T)
        m.legs("top", n, 12, f"{f(H)}-top.thickness")
        w.name = "Plate on legs"
        hold = v.first(v.named(ids("leg", n), "leg", "leg"))
    t = v.length(H, kind="overall", dim="height")
    whole = (v.pick([f"a total height of {t}", f"an overall height of {t}", f"{t} from the table to the very top", f"a height of {t} all together"]),
             v.pick([f"The whole thing is {t} high", f"All together it is {t} tall", f"From the table to the very top it is {t}", f"The total height is {t}"]))
    return _tell(w, v.first(p, None, FLAT), [hold, whole] if v.chance(0.6) else [whole, hold], many=two)


def single(w: Work) -> str:
    """One part and nothing else."""
    v, r = w.v, w.rng
    what = r.choice(["disc", "ring", "tube", "block", "gear", "wheel", "bracket", "rod"])
    mat = w.material(0.8) or "petg"
    m = _mk(w, mat)
    said = mat if mat != "petg" else None
    if what in ("disc", "ring"):
        D, T = _any(w, 30, 300), float(r.randint(3, 20))
        m.part("disc", "cylinder", diameter=D, height=T)
        p = v.named("disc", "disc", v.pick(["disc", "round plate", "disk", "round disc"]), sizes={"diameter": D, "thickness": T}, material=said)
        more = []
        if r.random() < 0.5:
            c = float(r.choice(DRILLS))
            if c > D / 3:
                raise Retry("a large hole")
            w.parts.append(f"feature disc hole diameter={f(c)}")
            more.append(_a(w, v.length(c, True, kind="hole", parts=["disc"], n=1) + " hole in the middle"))
        else:
            c = 0.0
        if what == "ring":
            n, d, ring = r.randint(3, 12), float(r.choice(DRILLS)), _any(w, 20, 260)
            if d == c or ring + d + 6 > D or ring - d - 4 < c or math.pi * ring / n < d + 3:
                raise Retry("the holes don't fit")
            w.parts.append(f"feature disc circular_holes count={n} pcd={f(ring)} diameter={f(d)}")
            more.append(f"{_n(w, n, kind='hole_count', parts=['disc'], dia=d)} {v.length(d, True, kind='hole', parts=['disc'], n=n)} holes on {_a(w, v.length(ring, True, kind='pcd', parts=['disc'], dia=d))} circle")
        w.name = "Round plate"
        return _tell(w, v.first(p, "diameter"), more)
    if what == "tube":
        D = _any(w, 15, 150)
        d = _any(w, max(5, D * 0.3), D - 4)
        H = _any(w, 10, 300)
        m.part("tube", "tube", diameter=D, inner_diameter=d, height=H)
        w.name = "Tube"
        tube = v.pick(["tube", "pipe", "sleeve", "bushing"])
        a, b, c = v.length(D, kind="size", parts=["tube"], dim="diameter"), v.length(d, kind="hole", parts=["tube"], n=1), v.length(H, kind="size", parts=["tube"], dim="height")
        made = v.mark(v.pick(W.MATERIAL_WORDS[mat]), kind="material", parts=["tube"], value=mat) + " " if said else ""
        return _tell(w, _a(w, made + tube), [f"an outer diameter of {a}", v.pick([f"an inner diameter of {b}", f"a bore of {b}"]), (f"a length of {c}", v.pick([f"It is {c} long", f"Its length is {c}"]))])
    if what == "block":
        L, B, H = _any(w, 20, 200), _any(w, 15, 120), _any(w, 10, 80)
        if B > L:
            raise Retry("wider than long")
        m.part("block", "box", length=L, width=B, height=H)
        p = v.named("block", "block", v.pick(["block", "solid block", "cuboid", "rectangular block", "bar"]), sizes={"length": L, "width": B, "thickness": H}, material=said)
        more = []
        if r.random() < 0.5:
            c = float(r.choice(DRILLS))
            if c > min(L, B) - 8:
                raise Retry("a large hole")
            w.parts.append(f"feature block hole diameter={f(c)}")
            more = [_a(w, v.length(c, True, kind="hole", parts=["block"], n=1) + " hole straight down through the middle")]
        w.name = "Block"
        return _tell(w, v.first(p, None, FLAT), more)
    if what == "gear":
        M, z, t, c = r.choice([1, 1.5, 2, 2, 2.5, 3]), r.randint(18, 80), float(r.randint(4, 25)), float(r.choice([4, 5, 6, 8, 10]))
        if M * (z - 2.5) < c + 8:
            raise Retry("a large bore")
        m.part("gear", "gear", module=M, teeth=z, face_width=t, bore_diameter=c)
        w.name = "Spur gear"
        more = [f"{v.mark(str(z), kind='teeth', parts=['gear'], value=z)} teeth", (f"module {(M_ := v.mark(f(M), kind='module', parts=['gear'], value=M))}", f"The module is {M_}")]
        if w.said(1.5):
            more.append(f"a face {v.length(t, kind='size', parts=['gear'], dim='face_width')} wide")
        else:
            w.parts[-1] = w.parts[-1].replace(f"face_width={f(t)}", "face_width=8")
        if c != 5 or w.said():
            more.append(_a(w, v.length(c, True, kind="hole", parts=["gear"], n=1) + " bore"))
        return _tell(w, _a(w, (v.mark(v.pick(W.MATERIAL_WORDS[mat]), kind="material", parts=["gear"], value=mat) + " " if said else "") + v.pick(["spur gear", "gear", "gear wheel"])), more)
    if what == "wheel":
        s = {"diameter": _any(w, 30, 300), "width": float(r.randint(8, 50))}
        m.part("wheel", "wheel", **s, bore_type="round", bore_diameter=8, tire_groove=False)
        w.name = "Wheel"
        return _tell(w, v.first(v.named("wheel", "wheel", sizes=s, material=said), "diameter"), [])
    if what == "bracket":
        s = {"base_length": _any(w, 25, 120), "upright_height": _any(w, 25, 150), "width": _any(w, 15, 80), "thickness": float(r.randint(3, 8))}
        m.part("bracket", "bracket", **s)
        w.name = "L-bracket"
        p = v.named("bracket", "bracket", v.pick(["L-bracket", "angle bracket", "bracket"]), sizes={k: s[k] for k in ("width", "thickness")}, material=said)
        return _tell(w, v.first(p), [f"a foot {v.length(s['base_length'], kind='size', parts=['bracket'], dim='base_length')} long", f"an upright leg {v.length(s['upright_height'], kind='size', parts=['bracket'], dim='upright_height')} high"])
    D, H = float(r.randint(5, 60)), _any(w, 30, 400)
    m.part("rod", "cylinder", diameter=D, height=H)
    w.name = "Round rod"
    return _tell(w, v.first(v.named("rod", "shaft", v.pick(["rod", "round bar", "shaft", "cylinder", "pin"]), sizes={"diameter": D, "length": H}, material=said), "diameter"), [])


# ------------------------------------------------------------------------------------------ what sounds makeable
# (the part that is missing, things that have it, what a makeable thing is said to have or use)
NOT_HERE: list[tuple[str, list[str], list[str]]] = [
    ("servo motors", ["servo mount with the servo in it", "pan and tilt head with {k} micro servos", "robot arm with {k} hobby servos", "servo-driven gripper", "steering servo on a bracket", "RC servo with an arm of {l}", "robot leg with {k} servos", "robot arm driven by servos",
                      "servo tester stand with a servo", "{k}-servo robot hand", "camera mount turned by a servo", "flap moved by a small servo", "robot arm with MG90S servos", "DS3218 servo on a plate", "continuous rotation servo with a wheel"],
     ["hobby servos", "a micro servo", "an RC servo", "a servo instead of a stepper", "{k} servos", "an MG90S servo", "a digital servo", "standard-size servos"]),
    ("DC motors", ["DC gear motor with a wheel", "robot with {k} yellow TT motors", "{v} V gear motor on a bracket", "brushless motor on a plate", "car with brushed motors", "robot car with {k} DC gear motors", "plate with a brushless outrunner motor", "fan motor holder with the motor", "{v} V DC motor turning a disc of {l}",
                   "wheel hub motor on an axle", "robot arm with {v} V gear motors", "N20 gear motor on a plate", "775 motor on a stand", "BLDC motor turning a wheel", "robot with hoverboard motors", "windscreen wiper motor with an arm"],
     ["DC gear motors", "a {v} V DC motor", "brushless motors", "a brushed motor", "TT motors", "N20 motors", "{k} small DC motors", "a hoverboard motor", "a BLDC motor"]),
    ("electronics", ["holder with an Arduino Uno on it", "plate with an ESP32 board", "robot with an Arduino and a battery", "box with a relay board in it", "plate with {k} 18650 cells", "battery pack of {k} cells", "robot base with a LiPo battery", "stand with a motor driver board", "plate with an A4988 driver and a stepper", "power supply on legs",
                     "robot with a Raspberry Pi Pico", "breadboard holder with the breadboard", "robot controlled over Bluetooth", "motor stand with its controller board", "solar charger on a stand", "plate with a circuit board and cables", "USB charging stand with the charger", "Arduino robot car with wiring"],
     ["an Arduino Nano", "a {v} V battery", "a LiPo battery", "a motor driver", "a control board", "the wiring", "a microcontroller", "a power supply", "a Wi-Fi module", "a battery holder with batteries in it", "an ESP32"]),
    ("lights or displays", ["stand with an OLED display", "box with an LCD screen", "plate with a {l} touchscreen", "robot with a screen as its face", "turntable with LED strips", "panel with {k} LEDs", "LED ring on a stand", "counter with a seven-segment display", "laser pointer on a motor", "sign with lit letters"],
     ["an LCD display", "LED strips", "a small touchscreen", "{k} LEDs", "an OLED screen", "indicator lights", "a laser pointer"]),
    ("linear actuators", ["linear actuator on a bracket", "{v} V linear actuator with {l} of stroke", "lift with {k} electric linear actuators", "hatch opened by a linear actuator", "plate raised {l} by a linear actuator"],
     ["a linear actuator", "an electric linear actuator", "{k} linear actuators"]),
    ("lead screws or ball screws", ["Z stage that moves up by {l} on a threaded rod", "motorised screw jack", "stage that a lead screw moves by {l}"], ["a threaded spindle that lifts it", "a T8 lead screw", "a ball screw"]),
    ("sensors", ["robot with an ultrasonic sensor", "plate with {k} infrared sensors", "stand with a load cell", "turntable with a rotary encoder", "robot with a lidar on top", "gearbox with a Hall sensor", "robot with a camera that sees obstacles", "arm with a force sensor", "gripper that feels how hard it presses", "shelf that weighs what is on it"],
     ["an ultrasonic sensor", "a lidar", "limit switches", "a rotary encoder", "a camera module", "a load cell", "an infrared sensor", "a gyroscope"]),
    ("solenoids", ["solenoid lock on a plate", "solenoid that kicks a ball", "plate with {k} solenoids", "stamp pushed down by a solenoid"], ["a solenoid", "a pull solenoid", "an electromagnet"]),
    ("pneumatic parts", ["gripper closed by an air cylinder", "vacuum gripper with {k} suction cups", "press with a pneumatic cylinder", "plate with a suction cup"], ["suction cups", "an air cylinder", "a pneumatic valve"]),
    ("belts or pulleys", ["motor driving a shaft by a toothed belt", "robot arm with belt-driven joints", "{k} shafts joined by a round belt", "turntable driven by a rubber belt"], ["a toothed belt", "GT2 pulleys", "a rubber belt"]),
    ("linear rails or linear bearings", ["slide on {k} smooth rods with LM8UU bearings", "camera slider {l} long", "gantry with linear rails", "carriage that rolls along a V-slot profile"], ["a linear rail", "linear bearings", "a sliding carriage"]),
    ("worm gears", ["worm gear motor on a plate", "winch with a worm drive"], ["a worm gear", "a worm drive"]),
    ("shaft couplings", ["{k} shafts joined by a flexible coupler", "motor coupled to a shaft with a jaw coupling"], ["a flexible coupler", "a jaw coupling"]),
    ("springs", ["pen plunger with a spring", "clamp closed by a spring", "wheel on a sprung arm"], ["a return spring", "a torsion spring"]),
    ("slip rings", ["turntable with a slip ring"], ["a slip ring"])]
CAN = ["robot arm", "robot car", "motor stand", "gearbox", "gripper", "turntable", "robot base", "small winch", "plate with a motor on it", "small shelf", "table", "spindle in a bearing", "motor bracket", "shaft in ball bearings", "barrier arm"]


def _too_big(w: Work) -> tuple[str, str]:
    """(the reason, the request): a part larger, or finer, than FORGE makes any."""
    r = w.rng
    far = r.choice([1100, 1200, 1250, 1400, 1500, 1600, 1800, 2000, 2200, 2500, 3000, 3500, 4000, 5000, 6000])
    long = r.choice([f"{far} mm", f"{far / 10:g} cm", f"{far / 1000:g} m", f"{far / 1000:g} metre" + ("" if far == 1000 else "s")])
    wide = r.choice([200, 300, 400, 500, 600, 800])
    what = r.choice(["long", "long", "long", "wheel", "gear"])
    if what == "wheel":
        d = r.choice([520, 550, 600, 650, 700, 800, 900, 1000, 1200])
        t = r.choice([f"{d} mm", f"{d / 10:g} cm"])
        return "cannot FORGE's wheels are at most 500 mm in diameter", r.choice([f"wheel {t} in diameter", f"cart with wheels {t} across", f"wheel of {t} on an axle", f"robot base with wheels {t} in diameter", f"wheel {t} across with a bore for a shaft"])
    if what == "gear":
        z = r.choice([210, 220, 240, 250, 260, 300, 320, 360, 400, 500])
        return "cannot FORGE's gears have at most 200 teeth", r.choice([f"gear with {z} teeth", f"spur gear with {z} teeth and module {r.choice([0.5, 1, 1.5, 2])}", f"gear pair, the large one with {z} teeth", f"gearbox whose big gear has {z} teeth"])
    return LARGE, r.choice([f"plate {long} long and {wide} mm wide", f"shaft {long} long in bearings", f"shelf {long} wide", f"table {long} long", f"steel rod {long} long", f"beam {long} long on legs", f"plate {long} long with holes along it", f"rack {long} tall", f"bench {long} long",
                           f"aluminium bar {long} long", f"workbench {long} wide", f"robot arm that reaches {long}", f"post {long} high on a plate", f"base plate measuring {long} by {wide} mm"])


def cannot(w: Work) -> str:
    r, v = w.rng, w.v
    fill = lambda t: (t.replace("{k}", r.choice(["two", "two", "three", "four", "2", "4", "6"])).replace("{v}", str(r.choice([6, 9, 12, 24])))                  # noqa: E731
                      .replace("{l}", r.choice([f"{q} mm" for q in (40, 50, 60, 100, 120, 150, 200, 250, 300)] + ["5 cm", "12 cm", "20 cm"])))
    roll = r.random()
    if roll < 0.18:
        reason, thing = _too_big(w)
    elif roll < 0.32:
        what, thing = _size_not(w)
        reason, thing = NO + what, re.sub(r"^an? ", "", thing)
    else:
        what, things, has = r.choices(NOT_HERE, [4 + len(x[1]) for x in NOT_HERE])[0]
        reason = NO + what
        if r.random() < 0.6:
            thing = fill(r.choice(things))
        else:
            thing = fill(f"{r.choice(CAN)} {r.choice(['with', 'with', 'that uses', 'and', 'including'])} {r.choice(has)}")
    plural = re.match(r"(two|three|four|2|4|6|\w+ shafts) (?!V\b)", thing) is not None and not thing.startswith(("two-", "three-", "four-"))
    w.parts = [reason]
    more = ""
    if r.random() < 0.3 and not roll < 0.18:
        more = fill(r.choice([", on a {l} plate", " on a base plate", ", 3D printed", ", made of aluminium", " for my workshop", " for a school project", ", everything screwed to a plate", " on four legs"]))
    text = thing if plural else re.sub("^a (?=L[EC]D|N20|RC|MG|X)", "an ", W.article(thing))
    if v.terse:
        return v.pick(["", "", "need ", "design "]) + thing + more
    opener = v.pick(OPENERS)
    return opener + text + more + (v.pick(["?", "?", " please?"]) if asks(opener) else v.pick([".", ".", "", "." if "lease" in opener else ", please."]))


# ------------------------------------------------------------------------------------------ the families
FAMILIES: dict[str, tuple[float, Callable[[Work], str]]] = {
    "gap_holes": (15, holes), "gap_holes_and": (6, holes_and), "gap_stand": (5, ready_stand), "gap_reduction": (4, ready_reduction), "gap_gripper": (3.5, ready_gripper), "gap_robot": (4, ready_robot),
    "gap_seat_plate": (4.5, seat_plate), "gap_seat_upright": (4, seat_upright), "gap_stack": (6, stack), "gap_posts": (5, posts), "gap_apart": (5, apart), "gap_standoffs": (4.5, standoffs), "gap_wheels": (4, wheels),
    "gap_total": (3.5, total), "gap_single": (4.5, single), "gap_cannot": (26, cannot)}


# ------------------------------------------------------------------------------------------ sizes set aside
ASIDE = ((14, 70), (90, 4, 60), (80, 3, 15))


def set_aside(pair: Pair) -> bool:
    """Whether a pair has one of three sets of sizes that no lesson may have: all of a set among the numbers of its words (in mm or
    in cm, whatever they are said of), or in the parts of its answer."""
    said = {round(float(x) * unit, 3) for x in re.findall(r"\d+(?:\.\d+)?", pair.request) for unit in (1, 10)}
    if any(said >= set(group) for group in ASIDE):
        return True
    spec = shorthand.read(pair.shorthand)
    if "cannot" in spec:
        return False
    parts = list(resolve(spec).values.values())

    def has(p: dict[str, Any], **want: float) -> bool:
        return all(isinstance(p.get(k), (int, float)) and abs(p[k] - x) < 1e-6 for k, x in want.items())

    def square(a: float, thick: float) -> bool:
        return any(has(p, length=a, width=a, thickness=thick) or has(p, length=a, width=a, height=thick) for p in parts)

    return (any(has(p, diameter=14, height=70) for p in parts)
            or square(90, 4) and any(has(p, diameter=60) for p in parts)
            or square(80, 3) and any(has(p, height=15) for p in parts))


def drawn(seed: int, family: str | None = None) -> tuple[Pair, int]:
    """The pair of a seed, and how many draws before it were left out for their sizes."""
    rng = random.Random(f"forge-own-model-gaps-1:{seed}")
    name = family or rng.choices(list(FAMILIES), [x[0] for x in FAMILIES.values()])[0]
    left_out = 0
    for _ in range(600):
        w = Work(rng)
        w.base, w.v.unitless = None, w.v.unitless and name != "gap_cannot"
        try:
            request = FAMILIES[name][1](w)
        except (Retry, IndexError):                                # IndexError: no size on this person's grid
            continue
        ready = any(ln.startswith("from ") for ln in w.parts)
        if name != "gap_cannot" and not ready:
            w.rename(set())
            w.fact("whole", ids=sorted(w.ids))
        if len(W.bare(request)) > 400 or len(w.text()) > 2100:
            continue
        text, claims = w.v.finish(request)
        if len(text) < 8 or w.v.unitless and re.search(r"\d in ", text):              # "8 in a row", "8 in diameter" read as inches
            continue
        if name == "gap_cannot":
            claims, w.facts = [], []
        pair = Pair(seed, name, text, w.text(), claims, w.facts, [name.removeprefix("gap_")] if claims else [])
        try:
            if set_aside(pair):
                left_out += 1
                continue
        except shorthand.ShorthandError:                           # a size that a part's template doesn't take beside its others
            continue
        return pair, left_out
    raise RuntimeError(f"seed {seed}: no draw of {name} fits together")


def generate(seed: int, family: str | None = None) -> Pair:
    """The pair of a seed; the same seed always gives the same pair."""
    return drawn(seed, family)[0]
