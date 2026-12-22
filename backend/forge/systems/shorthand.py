"""A short line format for a SystemSpec. `read` compiles it to the spec the builder takes, `write` goes back.
Ordinary code, no model.

    name Motor with arm
    plate: plate petg length=100 width=100 thickness=6 corner_holes=no
    motor: @nema17 body_length=40
    arm: box petg length=90 width=20 height=10
    plate.bottom > motor.face
    motor.shaft > arm.bottom +plate.thickness
    pass motor.pilot thru plate c=0.3
    bolt motor.mount_* thru plate
    pass motor.shaft thru arm c=0.1

One statement per line; a value never has spaces in it. Blank lines and lines that start with # are skipped.

    id: shape material key=value ...      a made part. Shapes: plate, bracket, wheel, gear, box, cylinder, tube, or any template
                                          id. `write` gives the main sizes always, the rest where it differs from the default.
    id: @library_item key=value ...       a bought part
    id_*4: ...                            four equal parts id_1 … id_4; the sizes of 2 … 4 follow the first
    key=expression                        an expression over other parts (bracket width=motor.flange+4) becomes a link
    link a.b = expression                 the same link on a line of its own
    ground id                             the part that stays put; without it the first made part
    a.face > b.face                       "against": b's face on a's face
    a.shaft = b.bore                      "align": axes in line
        +expression or -expression (offset), dx= dy= angle=, and for a group: corners=x,y (the four corners ±x, ±y) or
        at=x,y;x,y;... (one place per part, optionally x,y,angle)
    bolt a.hole M3 thru b,c into d        dx= dy= fit= reverse; several screws at once: corners=x,y or at=x,y;x,y;...
    pass a.shaft thru b c=0.3             depth= opening= dx= dy= reverse
    setscrew hub.bore M3 onto motor       along= angle= access; into= the hub unless `into x` says otherwise
    feature id op key=value ...           an operation of a free-form part; values may be [lists] and expressions
    duty kind key=value ...               drives=motor:wheel,motor:wheel supports=a,b
    from example                          robot_base, gear_reduction, gripper or motor_stand; then
        id: key=value ...                 changes that part (a value replaces what the part had, a link too)
        drop id | drop a.x > b.y | drop bolt a.x | drop features id | drop duty
    cannot sentence                       nothing else: the parts can't make this

`post_*` stands for every part post_1, post_2 …: the line is repeated for each, all stars counting together.
`motor.mount_*` in a joint stands for every such hole of the part.

Whatever can't be read is an error that names its line. Nothing is guessed and nothing is dropped in silence.
"""
from __future__ import annotations

import ast
import copy
import json
import re
from typing import Any, Callable, get_args

from pydantic import ValidationError

from .. import fasteners
from ..materials import MATERIALS
from ..templates import TEMPLATES
from ..templates import custom as _custom
from . import examples, expr
from .graph import Resolved, resolve
from .interfaces import template_interfaces
from .library import LIBRARY
from .spec import ArmDutySpec, DutySpec, GearDutySpec, GripperDutySpec, JointSpec, SystemSpec

MAX_CHARS, MAX_LINES = 20000, 400
SAVES = 0.6       # `write` starts from an example when that takes less than this share of the whole text
BASES: dict[str, Callable[[], dict]] = {"robot_base": examples.robot_chassis, "gear_reduction": examples.gear_reduction,
                                        "gripper": examples.gripper, "motor_stand": examples.motor_stand}
SHAPES: dict[str, tuple[str, dict]] = {
    "plate": ("mounting_plate", {}), "gear": ("spur_gear", {}), "box": ("custom", {"base_shape": "box"}),
    "cylinder": ("custom", {"base_shape": "cylinder"}), "tube": ("custom", {"base_shape": "tube"})}
# the sizes a shape is known by: always written, in this order, also when one happens to be the template's default
MAIN = {"mounting_plate": ("length", "width", "thickness"), "bracket": ("base_length", "upright_height", "width", "thickness"),
        "wheel": ("diameter", "width"), "spur_gear": ("module", "teeth", "face_width"), "box": ("length", "width", "height"),
        "cylinder": ("diameter", "height"), "tube": ("diameter", "inner_diameter", "height")}
DUTIES = {"wheeled_base": DutySpec, "gear_drive": GearDutySpec, "gripper": GripperDutySpec, "arm": ArmDutySpec}
OPS: dict[str, set[str]] = {op: set(m.model_fields) for m in vars(_custom).values()
                            if isinstance(m, type) and hasattr(m, "model_fields") and "op" in m.model_fields
                            for op in get_args(m.model_fields["op"].annotation)}

ID = re.compile(r"[a-z][a-z0-9_]{0,31}")
REF = re.compile(r"([a-z][a-z0-9_]{0,31})\.([a-z][a-z0-9_]{0,47})")
NUMBER = re.compile(r"[+-]?(\d+(\.\d+)?|\.\d+)([eE][+-]?\d+)?")
STAR = re.compile(r"(?<![\w.])([a-z][a-z0-9_]*_)\*")             # a group of parts: post_*
PART = re.compile(r"([a-z][a-z0-9_]*?)(_\*(\d+)?)?:(?:\s+(.*))?")
HOLES = re.compile(r"([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*_)\*")   # motor.mount_*
KEYWORDS = ("name", "from", "ground", "link", "bolt", "pass", "setscrew", "feature", "duty", "drop", "cannot")


class ShorthandError(ValueError):
    """The text can't be read; `errors` are sentences that name their line."""

    def __init__(self, errors: list[str]):
        super().__init__(errors[0] if errors else "The text can't be read.")
        self.errors = errors


class _Bad(Exception):
    """One line's mistake, without its number."""


# ------------------------------------------------------------------------------------------ words of a line
def _split(text: str) -> list[str]:
    """The words of a line. Brackets and double quotes keep what is inside them together."""
    out, word, depth, quoted = [], "", 0, False
    k = 0
    while k < len(text):
        c = text[k]
        if quoted and c == "\\" and k + 1 < len(text):
            word += text[k:k + 2]
            k += 2
            continue
        if c == '"':
            quoted = not quoted
        if not quoted:
            depth += (c in "([{") - (c in ")]}")
            if depth < 0:
                raise _Bad(f"'{c}' closes a bracket that was never opened")
        if c.isspace() and not quoted and depth == 0:
            if word:
                out.append(word)
            word = ""
        else:
            word += c
        k += 1
    if quoted or depth:
        raise _Bad("a quote is not closed" if quoted else "a bracket is not closed")
    return [*out, word] if word else out


def _cut(text: str, sep: str) -> list[str]:
    """Split at `sep` outside brackets and quotes."""
    out, word, depth, quoted = [], "", 0, False
    for k, c in enumerate(text):
        if c == '"' and text[k - 1:k] != "\\":
            quoted = not quoted
        if not quoted:
            depth += (c in "([{") - (c in ")]}")
        if c == sep and depth == 0 and not quoted:
            out.append(word)
            word = ""
        else:
            word += c
    return [*out, word]


def _pairs(words: list[str], allowed: set[str] | None, what: str, flags: tuple[str, ...] = ()) -> dict[str, str]:
    """key=value words as a dict; a word that is neither, an unknown key or a key given twice is a mistake."""
    out: dict[str, str] = {}
    for w in words:
        if w in flags:
            key, value = w, "yes"
        else:
            key, eq, value = w.partition("=")
            if not eq or not re.fullmatch(r"[a-z][a-z0-9_]*", key):
                raise _Bad(f"'{w}' is not read here: {what} takes key=value, without spaces in a value")
            if not value:
                raise _Bad(f"'{key}=' has no value")
            if key in flags and allowed is not None and key not in allowed:
                raise _Bad(f"write '{key}' alone, without a value")
        if allowed is not None and key not in allowed and key not in flags:
            raise _Bad(f"{what} has no '{key}' (it has: {', '.join([*sorted(allowed), *flags])})")
        if key in out:
            raise _Bad(f"'{key}' is given twice")
        out[key] = value
    return out


def _refs(text: str) -> set[str]:
    try:
        return expr.refs(text)
    except expr.ExprError as e:
        raise _Bad(str(e).rstrip(".")) from None
    except (RecursionError, MemoryError, ValueError, OverflowError):
        raise _Bad(f"'{text[:60]}' is not an expression FORGE can read") from None


def _number(text: str) -> int | float | str:
    """A number, or an expression that reads other parts' values (kept as text). Arithmetic without references is done here."""
    if NUMBER.fullmatch(text):
        v = float(text)
        if v in (float("inf"), float("-inf")):
            raise _Bad(f"'{text}' is too large")
        return int(text) if re.fullmatch(r"[+-]?\d+", text) else v
    if re.fullmatch(r"[+-]?[\d.]+\s*(mm|cm|m|in|kg|g|deg|°|%)", text):
        raise _Bad(f"write '{text}' as a plain number: lengths are millimetres, angles degrees, and no unit is written")
    if _refs(text):
        return text
    try:
        v = expr.evaluate(text, lambda r: 0.0)
    except expr.ExprError as e:
        raise _Bad(str(e).rstrip(".")) from None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise _Bad(f"'{text}' is not a number")
    return v


def _param(p, text: str) -> tuple[Any, bool]:
    """(value, is it an expression) for a parameter of a template or an option of a bought part."""
    if p.kind == "bool" and text in ("yes", "no", "true", "false"):
        return text in ("yes", "true"), False
    if p.kind == "enum" and re.fullmatch(r"[a-z0-9_]+", text):
        if text not in p.options:
            raise _Bad(f"{p.name} is one of {', '.join(p.options)}, not '{text}'")
        return text, False
    if p.kind == "bool" and "." not in text:
        raise _Bad(f"{p.name} is yes or no, not '{text}'")
    if p.kind == "enum" and not REF.fullmatch(text):
        raise _Bad(f"{p.name} is one of {', '.join(p.options)}, not '{text}'")
    v = _number(text)
    if isinstance(v, str):
        return v, True
    try:
        return p.coerce(v), False
    except ValueError as e:
        raise _Bad(f"{p.name}={text}: {e}") from None


def _feature_value(text: str) -> Any:
    if text.startswith("["):
        if not text.endswith("]"):
            raise _Bad(f"'{text[:60]}' is not a list")
        inner = text[1:-1].strip()
        return [_feature_value(x.strip()) for x in _cut(inner, ",")] if inner else []
    if text.startswith("{"):
        if not text.endswith("}"):
            raise _Bad(f"'{text[:60]}' is not read")
        out: dict[str, Any] = {}
        for item in _cut(text[1:-1].strip(), ","):
            key, colon, value = item.strip().partition(":")
            if not colon or not re.fullmatch(r"[a-z][a-z0-9_]*", key) or key in out:
                raise _Bad(f"'{item[:60]}' is not key:value")
            out[key] = _feature_value(value.strip())
        return out
    if text.startswith('"'):
        try:
            v = json.loads(text)
        except ValueError:
            raise _Bad(f"{text[:60]} is not a quoted text") from None
        if not isinstance(v, str) or v.startswith("="):
            raise _Bad(f"{text[:60]} is not a plain quoted text")
        return v
    if text in ("true", "false", "null"):
        return {"true": True, "false": False, "null": None}[text]
    if re.fullmatch(r"[a-z][a-z0-9_]*", text) or re.fullmatch(r"M\d+(\.\d+)?", text):
        return text
    if not text:
        raise _Bad("a value is missing")
    v = _number(text)
    return "=" + v if isinstance(v, str) else v


def title(pid: str) -> str:
    """A part's name from its id: "motor_l" → "Left motor", "post_2" → "Post 2"."""
    words = pid.split("_")
    side = {"l": "left", "r": "right"}.get(words[-1]) if len(words) > 1 else None
    if side:
        words = [side, *words[:-1]]
    text = " ".join(w for w in words if w)
    return text[:1].upper() + text[1:]


# ------------------------------------------------------------------------------------------ reading
class _Reader:
    def __init__(self, text: str):
        self.errors: list[tuple[int, str]] = []
        self.parts: dict[str, dict] = {}
        self.line: dict[str, int] = {}                  # part id, "part.param" and "#i" of a mate or joint → its line
        self.links: dict[str, dict] = {}
        self.mates: list[dict] = []
        self.joints: list[dict] = []
        self.duty: dict | None = None
        self.duty_line, self.duty_read = 0, False
        self.ground_line = 0
        self.name: str | None = None
        self.ground: str | None = None
        self.based: str | None = None
        self.given: set[str] = set()                    # parameters the text itself has set
        self.lines = [(i, s.strip()) for i, s in enumerate(text.split("\n"), start=1) if s.strip() and not s.strip().startswith("#")]

    def fail(self, line: int, what: str) -> None:
        self.errors.append((line, what))

    def stop(self) -> None:
        if self.errors:
            raise ShorthandError([f"Line {n}: {t}." for n, t in dict.fromkeys(sorted(self.errors, key=lambda e: e[0]))])

    def each(self, kind: str, do: Callable[[int, str], None]) -> None:
        for n, s in self.lines:
            if self.kind(s) == kind:
                try:
                    do(n, s)
                except _Bad as e:
                    self.fail(n, str(e))

    @staticmethod
    def kind(s: str) -> str:
        head = s.split(None, 1)[0]
        if head in KEYWORDS:
            return head
        if PART.fullmatch(s):
            return "part"
        return "mate" if "." in head and re.search(r"\s(>|=|align|against)\s", s) else "?"

    # ---------------------------------------------------------------- groups
    def group(self, stem: str) -> list[int]:
        """The numbers of the parts stem1, stem2 …, in order."""
        return sorted(int(p[len(stem):]) for p in self.parts if p.startswith(stem) and re.fullmatch(r"[1-9]\d*", p[len(stem):]))

    def spread(self, s: str) -> list[tuple[int | None, str]]:
        """The line once for each member of the groups it names: [(number, line)], or the line itself."""
        stems = list(dict.fromkeys(STAR.findall(s)))
        if not stems:
            return [(None, s)]
        have = {stem: self.group(stem) for stem in stems}
        for stem, ns in have.items():
            if not ns:
                raise _Bad(f"there are no parts {stem}1, {stem}2 … for '{stem}*'")
        if len({tuple(v) for v in have.values()}) > 1:
            raise _Bad("its groups differ in size: " + ", ".join(f"{k}* has {len(v)}" for k, v in have.items()))
        return [(n, STAR.sub(lambda m: m[1] + str(n), s)) for n in have[stems[0]]]

    # ---------------------------------------------------------------- the statements
    def run(self) -> dict:
        if not self.lines:
            raise ShorthandError(["Line 1: there is nothing to read."])
        if any(self.kind(s) == "cannot" for _, s in self.lines):
            return self.cannot()
        for n, s in self.lines:
            if self.kind(s) == "?":
                self.fail(n, f"'{s[:80]}' is no statement: expected `id: shape …`, `a.x > b.y`, `a.x = b.y` or one of " + ", ".join(KEYWORDS))
        self.each("name", self.on_name)
        self.each("from", self.on_from)
        self.each("drop", self.on_drop)
        self.each("part", self.on_part)
        self.each("link", self.on_link)
        self.each("feature", self.on_feature)
        self.each("ground", self.on_ground)
        if not self.parts and not self.errors:
            self.fail(self.lines[0][0], "there is no part")
        self.stop()
        res = self.resolved()
        self.interfaces = {pid: self.faces(pid, res) for pid in self.parts}
        self.readable = {pid: set(v) for pid, v in res.values.items()}
        self.each("mate", self.on_mate)
        self.each("bolt", self.on_joint)
        self.each("pass", self.on_joint)
        self.each("setscrew", self.on_joint)
        self.each("duty", self.on_duty)
        self.stop()
        # joints in the order they are written, whatever their kind
        self.joints.sort(key=lambda j: j["_line"])
        spec = self.spec()
        try:
            SystemSpec.model_validate(spec)
        except ValidationError as e:
            for d in e.errors()[:20]:
                loc = d["loc"]
                rows = {"mates": self.mates, "joints": self.joints}.get(loc[0]) if loc else None
                line = (rows[loc[1]]["_line"] if rows and len(loc) > 1 else list(self.line[p] for p in self.parts)[loc[1]]
                        if loc and loc[0] == "parts" and len(loc) > 1 else self.duty_line or self.lines[-1][0])
                self.fail(line, d["msg"].removeprefix("Value error, ").rstrip("."))
            self.stop()
        return spec

    def cannot(self) -> dict:
        n, s = next((n, s) for n, s in self.lines if self.kind(s) == "cannot")
        why = " ".join(s.split()[1:])
        if len(self.lines) > 1:
            raise ShorthandError([f"Line {next(k for k, _ in self.lines if k != n)}: `cannot` stands alone; nothing else may be written with it."])
        if not why:
            raise ShorthandError([f"Line {n}: `cannot` needs a sentence that says what is missing."])
        if len(why) > 300:
            raise ShorthandError([f"Line {n}: the sentence is longer than 300 characters."])
        return {"cannot": why}

    def on_name(self, n: int, s: str) -> None:
        if self.name is not None:
            raise _Bad("the name is given twice")
        self.name = " ".join(s.split()[1:])
        if not self.name or len(self.name) > 120:
            raise _Bad("the name needs 1 to 120 characters")

    def on_from(self, n: int, s: str) -> None:
        if self.based:
            raise _Bad("`from` is written twice")
        words = s.split()
        if len(words) != 2 or words[1] not in BASES:
            raise _Bad(f"`from` takes one of {', '.join(BASES)}")
        first = next(k for k, t in self.lines if self.kind(t) != "name")
        if first != n:
            raise _Bad("`from` comes first, before every part (only `name` may stand above it)")
        self.based = words[1]
        base = BASES[self.based]()
        for p in base["parts"]:
            self.parts[p["id"]] = copy.deepcopy(p) | {"params": dict(p.get("params", {}))}
            self.line[p["id"]] = n
        for ln in base["links"]:
            self.links[ln["set"]] = dict(ln)
            self.line[ln["set"]] = n
        self.mates = [dict(m) | {"_line": n} for m in base["mates"]]
        self.joints = [dict(j) | {"_line": n} for j in base["joints"]]
        self.duty, self.ground, self.duty_line = copy.deepcopy(base.get("duty")), base["ground"], n
        self.name = self.name or base["name"]

    def on_drop(self, n: int, s: str) -> None:
        if not self.based:
            raise _Bad("`drop` only goes with `from`")
        w = s.split()[1:]
        if len(w) == 3 and w[1] in (">", "="):
            kind = "against" if w[1] == ">" else "align"
            left = [m for m in self.mates if not (m["a"] == w[0] and m["b"] == w[2] and m.get("kind", "align") == kind)]
            if len(left) == len(self.mates):
                raise _Bad(f"the example has no mate {' '.join(w)}")
            self.mates = left
        elif len(w) == 2 and w[0] in ("bolt", "pass", "setscrew"):
            kind = "set_screw" if w[0] == "setscrew" else w[0]
            star = HOLES.fullmatch(w[1])
            left = [j for j in self.joints if not (j["kind"] == kind and (
                j["at"] == w[1] or star and re.fullmatch(re.escape(f"{star[1]}.{star[2]}") + r"\d+", j["at"])))]
            if len(left) == len(self.joints):
                raise _Bad(f"the example has no {w[0]} at {w[1]}")
            self.joints = left
        elif w == ["duty"]:
            if self.duty is None:
                raise _Bad("the example has no duty")
            self.duty = None
        elif len(w) == 2 and w[0] == "features":
            if not self.parts.get(w[1], {}).get("features"):
                raise _Bad(f"the example has no features on '{w[1]}'")
            self.parts[w[1]]["features"] = []
        elif len(w) == 1 and w[0] in self.parts:
            self.drop_part(w[0])
        else:
            raise _Bad(f"'{s[:80]}': drop takes a part of the example, a mate (a.x > b.y), a joint (bolt a.x), `features id` or `duty`")

    def drop_part(self, pid: str) -> None:
        del self.parts[pid]
        self.links = {k: v for k, v in self.links.items() if k.split(".")[0] != pid}
        self.mates = [m for m in self.mates if pid not in (m["a"].split(".")[0], m["b"].split(".")[0])]
        kept = []
        for j in self.joints:
            through = [t for t in j.get("through", []) if t != pid]
            if pid in (j["at"].split(".")[0], j.get("into"), j.get("onto")) or j["kind"] != "set_screw" and not through:
                continue
            kept.append(j | ({"through": through} if "through" in j else {}))
        self.joints = kept
        if self.duty and pid in self.duty.get("supports", []):
            self.duty["supports"] = [x for x in self.duty["supports"] if x != pid]
        if self.ground == pid:
            self.ground = None

    def on_part(self, n: int, s: str) -> None:
        stem, star, count, rest = PART.fullmatch(s).groups()
        words = _split(rest or "")
        if star:
            stem += "_"
            if count:
                k = int(count)
                if not 2 <= k <= 20:
                    raise _Bad(f"a group has 2 to 20 parts, not {k}")
                ids, numbers = [f"{stem}{i}" for i in range(1, k + 1)], list(range(1, k + 1))
            else:
                numbers = self.group(stem)
                ids = [f"{stem}{i}" for i in numbers]
                if not ids:
                    raise _Bad(f"say how many: {stem}*4: … makes four")
        else:
            ids, numbers = [stem], [None]
        for pid in ids:
            if not ID.fullmatch(pid):
                raise _Bad(f"'{pid}' is not a part id (small letters, digits and _, at most 32)")
        item = words[0][1:] if words and words[0].startswith("@") else None
        shape = words[0] if words and (words[0] in SHAPES or words[0] in TEMPLATES) else None
        new = [pid for pid in ids if pid not in self.parts]
        if count or new:                                       # a new part
            if taken := [pid for pid in ids if pid in self.parts]:
                raise _Bad(f"'{taken[0]}' is already there (line {self.line[taken[0]]})"
                           + ("; write `id: key=value` to change it" if self.based else ""))
            if item is None and shape is None:
                raise _Bad(f"'{ids[0]}' needs what it is right after the colon: @ and a library item, or one of "
                           + ", ".join([*SHAPES, "bracket", "wheel"]) + (f"; not '{words[0][:40]}'" if words else ""))
            for pid in ids:
                self.parts[pid] = ({"id": pid, "hardware": item, "name": title(pid), "params": {}} if item is not None else
                                   {"id": pid, "template": SHAPES.get(shape, (shape,))[0], "name": title(pid),
                                    "params": dict(SHAPES[shape][1]) if shape in SHAPES else {}, "features": []})
                self.line[pid] = n
            words = words[1:]
        elif not self.based:
            raise _Bad(f"'{ids[0]}' is already there (line {self.line[ids[0]]})")
        elif shape is not None:
            raise _Bad(f"'{ids[0]}' is already a part of {self.based}: write only what changes, `{ids[0]}: key=value`")
        elif item is not None:                                  # another bought part in its place
            for pid in ids:
                if not self.parts[pid].get("hardware"):
                    raise _Bad(f"'{pid}' is a made part, so no library item can replace it")
                options = {o.name for o in LIBRARY[item].options} if item in LIBRARY else set()
                self.parts[pid]["params"] = {k: v for k, v in self.parts[pid]["params"].items() if k in options}
                self.parts[pid]["hardware"] = item
            words = words[1:]
        if item is not None and item not in LIBRARY:
            for pid in new:
                del self.parts[pid]
            raise _Bad(f"'@{item}' is not in the library (it has: {', '.join(LIBRARY)})")
        if words and "=" not in words[0]:                       # the material
            if item is not None or self.parts[ids[0]].get("hardware"):
                raise _Bad(f"'{words[0]}' is not read: a bought part has no material")
            if words[0] not in MATERIALS:
                raise _Bad(f"'{words[0]}' is not a material (there are: {', '.join(sorted(MATERIALS))})")
            from .paint import printed
            for pid in ids:
                self.parts[pid]["material"] = words[0]
                if not printed(words[0]):
                    self.parts[pid].pop("color", None)      # bare metal has no filament
            words = words[1:]
        values = _pairs(words, None, f"'{ids[0]}'")
        bad = []
        for key, text in values.items():
            if key == "color":                                  # the filament: not a size
                self.paint(ids, text)
                continue
            for i, pid in zip(numbers, ids):
                try:
                    self.set(n, pid, key, STAR.sub(lambda m: m[1] + str(i), text) if star else text,
                             follow=f"{ids[0]}.{key}" if star and pid != ids[0] and not STAR.search(text) else None)
                except _Bad as e:
                    bad.append(str(e))
                    break
        if bad:
            for x in bad[1:]:
                self.fail(n, x)
            raise _Bad(bad[0])

    def paint(self, ids: list[str], text: str) -> None:
        """`color=green` (or `color=default`): the filament of printed made parts."""
        from .paint import PALETTE, listed, printed
        if text not in PALETTE and text not in ("default", "none"):
            raise _Bad(f"'{text}' is not a colour (there are: {listed()}, or default)")
        for pid in ids:
            part = self.parts[pid]
            if not part.get("template") or part.get("bought_from") or not printed(part.get("material") or TEMPLATES[part["template"]].default_material):
                raise _Bad(f"'{pid}' is bought or not printed, so it has no colour to choose")
            if text in ("default", "none"):
                part.pop("color", None)
            else:
                part["color"] = text

    def set(self, n: int, pid: str, key: str, text: str, follow: str | None = None) -> None:
        """One value of a part. `follow`: the first of its group has this value, and this part's follows it."""
        part, ref = self.parts[pid], f"{pid}.{key}"
        if STAR.search(text):
            raise _Bad(f"'{text}': a star needs a group on the left of the colon too")
        if key == "bought_from" and part.get("template"):
            part["bought_from"] = text
            return
        if part.get("template"):
            known = {p.name: p for p in TEMPLATES[part["template"]].params}
            what = f"a {part['template']}"
        else:
            item = LIBRARY[part["hardware"]]
            known, what = {o.name: o for o in item.options}, f"@{item.id}"
            if key in item.props:
                raise _Bad(f"{key} of @{item.id} is fixed at {item.props[key]}: it can be read, not set")
        if key not in known:
            raise _Bad(f"{what} has no '{key}' (it has: {', '.join(known) or 'nothing to set'})")
        if ref in self.given:
            raise _Bad(f"{ref} is set twice")
        value, linked = _param(known[key], text)
        if follow and not linked and known[key].kind in ("float", "int"):
            value, linked = follow, True
        self.given.add(ref)
        part["params"].pop(key, None)
        self.links.pop(ref, None)
        if linked:
            self.links[ref] = {"set": ref, "to": value, "why": ""}
            self.line[ref] = n
        else:
            part["params"][key] = value

    def on_link(self, n: int, s: str) -> None:
        m = re.fullmatch(r"link\s+(\S+)\s+=\s+(\S+)", s)
        if not m:
            raise _Bad("a link is written `link part.size = expression`, the expression without spaces")
        for _, one in self.spread(s):
            target, text = re.fullmatch(r"link\s+(\S+)\s+=\s+(\S+)", one).groups()
            ref = REF.fullmatch(target)
            if not ref or ref[1] not in self.parts:
                raise _Bad(f"'{target}' is not a size of a part here")
            self.set(n, ref[1], ref[2], text)

    def on_feature(self, n: int, s: str) -> None:
        for _, one in self.spread(s):
            words = _split(one)[1:]
            if len(words) < 2:
                raise _Bad("a feature is written `feature part operation key=value …`")
            pid, op = words[:2]
            if pid not in self.parts:
                raise _Bad(f"there is no part '{pid}'")
            if not getattr(TEMPLATES.get(self.parts[pid].get("template")), "supports_features", False):
                raise _Bad(f"'{pid}' takes no features: only a box, a cylinder or a tube does")
            if op not in OPS:
                raise _Bad(f"'{op}' is not an operation (there are: {', '.join(sorted(OPS))})")
            values = _pairs(words[2:], OPS[op] - {"op"}, op)
            self.parts[pid]["features"] = [*self.parts[pid].get("features", []),
                                           {"op": op} | {k: _feature_value(v) for k, v in values.items()}]
            self.line[f"feature {pid} {len(self.parts[pid]['features'])}"] = n

    def on_ground(self, n: int, s: str) -> None:
        w = s.split()
        if len(w) != 2 or w[1] not in self.parts:
            raise _Bad("`ground` takes the id of one part")
        if self.ground_line:
            raise _Bad("`ground` is written twice")
        self.ground, self.ground_line = w[1], n

    def resolved(self) -> Resolved:
        """The parts and links by the graph's own rules; what it refuses is told with the line it comes from."""
        spec = {"kind": "system", "parts": list(self.parts.values()), "links": list(self.links.values())}
        try:
            res = resolve(spec)
        except ValidationError as e:
            ids = list(self.parts)
            for d in e.errors()[:20]:
                loc = d["loc"]
                at = self.line.get(ids[loc[1]], 1) if len(loc) > 1 and loc[0] == "parts" else (
                    self.line.get(list(self.links)[loc[1]], 1) if len(loc) > 1 and loc[0] == "links" else self.lines[-1][0])
                self.fail(at, d["msg"].removeprefix("Value error, ").rstrip("."))
            self.stop()
            raise
        except (RecursionError, MemoryError, OverflowError):
            self.fail(self.lines[-1][0], "the sizes depend on each other in too long a chain")
            self.stop()
            raise
        for text in res.errors:
            pid = text.split(":", 1)[0]
            # "Feature 0" counts from nought (the template's words), "feature 1" from one (the graph's)
            if m := re.match(r"\w+: (F|f)eature (\d+)", text):
                at = self.line.get(f"feature {pid} {int(m[2]) + (m[1] == 'F')}", self.line.get(pid, self.lines[-1][0]))
                self.fail(at, text.split(" (set by a link")[0].rstrip("."))
                continue
            refs = [f"{a}.{b}" for a, b in re.findall(r"\b([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*)\b", text)]
            at = next((self.line[r] for r in refs if r in self.links), None)
            if at is None:
                at = self.line.get(pid, self.lines[-1][0])
            self.fail(at, text.rstrip("."))
        self.stop()
        return res

    def faces(self, pid: str, res: Resolved) -> dict[str, Any]:
        p = res.spec.part(pid)
        found = LIBRARY[p.hardware].interfaces(res.values[pid]) if p.hardware else template_interfaces(p.template, res.values[pid])
        return {i.name: i for i in found}

    # ---------------------------------------------------------------- mates and joints
    def ref(self, text: str) -> str:
        m = REF.fullmatch(text)
        if not m:
            raise _Bad(f"'{text[:60]}' is not part.interface")
        if m[1] not in self.parts:
            raise _Bad(f"there is no part '{m[1]}' (the parts are: {', '.join(self.parts)})")
        if m[2] not in self.interfaces[m[1]]:
            raise _Bad(f"{m[1]} has no '{m[2]}' (it has: {', '.join(self.interfaces[m[1]]) or 'no interface'})")
        return text

    def made(self, pid: str) -> str:
        if pid not in self.parts:
            raise _Bad(f"there is no part '{pid[:40]}' (the parts are: {', '.join(self.parts)})")
        if self.parts[pid].get("hardware"):
            raise _Bad(f"{pid} is a bought part, and only made parts are cut")
        return pid

    def value(self, text: str) -> int | float | str:
        v = _number(text)
        if isinstance(v, str):
            for r in sorted(_refs(v)):
                pid, name = r.split(".", 1)
                if pid not in self.parts or name not in self.readable[pid]:
                    raise _Bad(f"'{text}' reads {r}, which doesn't exist")
        return v

    def on_mate(self, n: int, s: str) -> None:
        spread = self.spread(s)
        for k, (number, one) in enumerate(spread):
            w = _split(one)
            if len(w) < 3 or w[1] not in (">", "=", "align", "against"):
                raise _Bad("a mate is written `a.face > b.face` or `a.shaft = b.bore`")
            m = {"a": self.ref(w[0]), "b": self.ref(w[2]), "kind": "against" if w[1] in (">", "against") else "align"}
            if w[0].split(".")[0] == w[2].split(".")[0]:
                raise _Bad("it joins a part to itself")
            offsets = [x for x in w[3:] if x[0] in "+-"]
            if len(offsets) > 1:
                raise _Bad(f"it has two offsets, {offsets[0]} and {offsets[1]}: write one expression without spaces")
            if offsets:
                m["offset"] = self.value(offsets[0].removeprefix("+"))
            values = _pairs([x for x in w[3:] if x[0] not in "+-"], {"dx", "dy", "angle", "at", "corners"}, "a mate")
            places = values.pop("at", None), values.pop("corners", None)
            if any(places):
                if number is None or not STAR.search(s):
                    raise _Bad("at= and corners= place a group (post_*); for one part write dx= and dy=")
                if all(places) or set(values) & {"dx", "dy"}:
                    raise _Bad("give the places once: at=, corners=, or dx= and dy=")
                values |= self.place(places, k, len(spread), "angle" in values)
            m |= {key: self.value(v) for key, v in values.items()}
            m["title"] = f"{title(w[2].split('.')[0])} on {title(w[0].split('.')[0])}"[:120]
            self.mates.append(m | {"_line": n})

    @staticmethod
    def place(places: tuple[str | None, str | None], k: int, count: int, turned: bool) -> dict[str, str]:
        at, corners = places
        if corners:
            xy = _cut(corners, ",")
            if len(xy) != 2 or not all(xy):
                raise _Bad("corners= takes two values: corners=x,y")
            if count != 4:
                raise _Bad(f"corners= places four parts, and this group has {count}")
            sx, sy = ((1, 1), (-1, 1), (-1, -1), (1, -1))[k]
            return {"dx": xy[0] if sx > 0 else f"-({xy[0]})", "dy": xy[1] if sy > 0 else f"-({xy[1]})"}
        rows = [_cut(x, ",") for x in _cut(at, ";")]
        if len(rows) != count:
            raise _Bad(f"at= has {len(rows)} places for a group of {count}")
        row = rows[k]
        if len(row) not in (2, 3) or not all(row):
            raise _Bad("each place of at= is x,y or x,y,angle, with ; between places")
        if len(row) == 3 and turned:
            raise _Bad("an angle is not read here, or it is given twice")
        return dict(zip(("dx", "dy", "angle"), row))

    def holes(self, s: str) -> list[str]:
        """The line once for each hole that `motor.mount_*` stands for."""
        w = s.split(None, 2)
        m = HOLES.fullmatch(w[1]) if len(w) > 1 else None
        if not m:
            return [s]
        if m[1] not in self.parts:
            raise _Bad(f"there is no part '{m[1]}'")
        found = [x for x in self.interfaces[m[1]] if re.fullmatch(re.escape(m[2]) + r"\d+", x)]
        if not found:
            raise _Bad(f"{m[1]} has no {m[2]}1, {m[2]}2 … (it has: {', '.join(self.interfaces[m[1]])})")
        return [" ".join([w[0], f"{m[1]}.{x}", *w[2:]]) for x in found]

    def on_joint(self, n: int, s: str) -> None:
        made = [j | {"_line": n} for _, one in self.spread(s) for x in self.holes(one) for j in self.joint(x)]
        for k, j in enumerate(made, start=1):
            what = title(j["at"].split(".")[0])
            word = {"bolt": "screw", "pass": f"{j['at'].split('.')[1]} through {', '.join(title(t).lower() for t in j.get('through', []))}",
                    "set_screw": "set screw"}[j["kind"]]
            j["title"] = (f"{what} {word}" + (f" {k}" if len(made) > 1 else ""))[:120]
        self.joints += made

    def joint(self, s: str) -> list[dict]:
        """The joint a line describes; one for each place that a bolt's at= or corners= gives."""
        w = _split(s)
        kind = w[0]
        if len(w) < 2:
            raise _Bad(f"{kind} needs where it is: {kind} part.interface …")
        j: dict[str, Any] = {"kind": "set_screw" if kind == "setscrew" else kind, "at": self.ref(w[1])}
        host, name = w[1].split(".")
        rest, values = w[2:], []
        while rest:
            x = rest.pop(0)
            if x in ("thru", "through", "into", "onto"):
                key = {"thru": "through"}.get(x, x)
                if not rest:
                    raise _Bad(f"'{x}' names no part")
                if key in j:
                    raise _Bad(f"'{x}' is written twice")
                ids = rest.pop(0).split(",")
                if key == "through":
                    j[key] = [self.made(p) for p in ids]
                elif len(ids) != 1:
                    raise _Bad(f"'{x}' takes one part")
                elif key == "into":
                    j[key] = self.made(ids[0])
                elif ids[0] not in self.parts:
                    raise _Bad(f"there is no part '{ids[0][:40]}'")
                else:
                    j[key] = ids[0]
            elif re.fullmatch(r"M\d+(\.\d+)?", x):
                if "size" in j:
                    raise _Bad("the size is given twice")
                j["size"] = x
            else:
                values.append(x)
        keys, flags = {"bolt": ({"dx", "dy", "fit", "at", "corners"}, ("reverse",)), "pass": ({"dx", "dy", "c", "depth", "opening"}, ("reverse",)),
                       "setscrew": ({"along", "angle"}, ("access",))}[kind]
        v = _pairs(values, keys, kind, flags)
        places = v.pop("at", None), v.pop("corners", None)
        if any(places) and (all(places) or set(v) & {"dx", "dy"}):
            raise _Bad("give the places once: at=, corners=, or dx= and dy=")
        for key, text in v.items():
            if key in flags:
                j[key] = True
            elif key == "fit":
                if text not in ("fine", "medium", "coarse"):
                    raise _Bad(f"fit is fine, medium or coarse, not '{text}'")
                j[key] = text
            elif key == "c":
                c = _number(text)
                if isinstance(c, str) or not 0 <= c <= 5:
                    raise _Bad(f"c is a plain number from 0 to 5, not '{text}'")
                j["clearance"] = c
            else:
                j[key] = self.value(text)
        if any(places):
            count = 4 if places[1] else len(_cut(places[0], ";"))
            spots = [self.place(places, k, count, True) for k in range(count)]
        else:
            spots = [{}]
        iface = self.interfaces[host][name]
        if kind == "setscrew":
            if "through" in j:
                raise _Bad("a set screw goes through nothing: it has `onto` the shaft's part")
            if "onto" not in j or "size" not in j:
                raise _Bad("a set screw needs a size and `onto` the part its tip presses on")
            j.setdefault("into", self.made(host))
            if iface.kind != "bore":
                raise _Bad(f"a set screw goes through the wall of a bore, and {w[1]} is a {iface.kind}")
            if j["size"] not in fasteners.SET_SCREW:
                raise _Bad(f"'{j['size']}' is no size of set screw here ({', '.join(fasteners.SET_SCREW)})")
            return [j]
        if "onto" in j:
            raise _Bad("`onto` is for a set screw")
        if "through" not in j:
            raise _Bad(f"a {kind} needs `thru` and the parts it goes through")
        if kind == "pass":
            if extra := {"into", "size"} & set(j):
                raise _Bad(f"a pass takes no {' or '.join(sorted(extra))}: it opens the parts it goes through")
            if not iface.diameter:
                raise _Bad(f"{w[1]} has no diameter to make an opening for")
            return [j]
        tapped = bool(iface.meta.get("tapped"))
        if tapped and "into" in j:
            raise _Bad(f"{w[1]} is a tapped hole, so the screw goes into it: leave out `into`")
        if not tapped and "into" not in j:
            raise _Bad(f"say what the screw threads into: `into` a part ({w[1]} is not a tapped hole)")
        if not tapped and "size" not in j:
            raise _Bad("the screw needs a size, such as M3")
        if "size" in j and j["size"] not in fasteners.SOCKET_HEAD:
            raise _Bad(f"'{j['size']}' is no size of screw here ({', '.join(fasteners.SOCKET_HEAD)})")
        return [j | {k: self.value(t) for k, t in spot.items()} for spot in spots]

    # ---------------------------------------------------------------- what the machine has to do
    def on_duty(self, n: int, s: str) -> None:
        if self.duty_read:
            raise _Bad("the duty is written twice")
        self.duty_read = True
        w = _split(s)[1:]
        if w and w[0] in DUTIES:
            kind, duty, w = w[0], {"kind": w[0]}, w[1:]
        elif self.duty is not None:
            kind, duty = self.duty["kind"], dict(self.duty)
        else:
            raise _Bad(f"a duty starts with its kind: {', '.join(DUTIES)}")
        model = DUTIES[kind]
        fields = {k: f for k, f in model.model_fields.items() if k != "kind"}
        for key, text in _pairs(w, set(fields), kind).items():
            if key == "drives":
                rows = [x.split(":") for x in text.split(",")]
                if any(len(r) != 2 for r in rows):
                    raise _Bad("drives= lists motor:wheel pairs, with commas between them")
                duty[key] = [{"motor": self.any(a), "wheel": self.any(b)} for a, b in rows]
            elif key == "supports":
                duty[key] = [self.any(x) for x in text.split(",")]
            elif key in ("up", "payload_on"):
                duty[key] = self.ref(text)
            elif fields[key].annotation is float:
                v = _number(text)
                if isinstance(v, str):
                    raise _Bad(f"{key} is a plain number: nothing is linked to a duty")
                duty[key] = v
            else:
                duty[key] = self.any(text)
        try:
            model.model_validate(duty)
        except ValidationError as e:
            d = e.errors()[0]
            raise _Bad(f"{'.'.join(map(str, d['loc']))}: {d['msg'].removeprefix('Value error, ').rstrip('.')}") from None
        self.duty, self.duty_line = duty, n

    def any(self, pid: str) -> str:
        if pid not in self.parts:
            raise _Bad(f"there is no part '{pid[:40]}' (the parts are: {', '.join(self.parts)})")
        return pid

    def spec(self) -> dict:
        ground = self.ground or next((p for p in self.parts if self.parts[p].get("template")), next(iter(self.parts)))
        clean = lambda rows: [{k: v for k, v in r.items() if k != "_line"} for r in rows]      # noqa: E731
        out = {"kind": "system", "name": self.name or "Untitled system", "ground": ground, "parts": list(self.parts.values()),
               "links": list(self.links.values()), "mates": clean(self.mates), "joints": clean(self.joints)}
        return out | ({"duty": self.duty} if self.duty else {})


def read(text: str) -> dict:
    """The spec a text stands for, as plain data the builder takes; {"cannot": sentence} for a text that declines.
    Raises ShorthandError, whose `errors` each name a line."""
    if not isinstance(text, str):
        raise ShorthandError(["Line 1: this is not text."])
    if len(text) > MAX_CHARS or text.count("\n") >= MAX_LINES:
        raise ShorthandError([f"Line 1: the text is longer than {MAX_CHARS} characters or {MAX_LINES} lines."])
    return _Reader(text.replace("\r\n", "\n")).run()


# ------------------------------------------------------------------------------------------ the same machine
def machine(spec: dict | SystemSpec) -> dict:
    """What decides the solids and the checks, with nothing that doesn't (names, titles, reasons, the order of rows, which
    number was written and which followed a link). Two specs with the same `machine` build the same machine."""
    from .build import frames

    res = resolve(spec)
    if not res.ok:
        raise ValueError("; ".join(res.errors))
    s = res.spec

    def num(v: Any) -> Any:
        if isinstance(v, bool) or v is None:
            return v
        if isinstance(v, str):
            try:
                v = expr.evaluate(v, res.get)
            except expr.ExprError:
                return v
        return round(float(v), 9) + 0.0 if isinstance(v, (int, float)) else v

    def deep(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: deep(x) for k, x in v.items()}
        return [deep(x) for x in v] if isinstance(v, list) else v if isinstance(v, (str, bool)) or v is None else round(float(v), 9) + 0.0

    def rows(items: list[dict]) -> list[str]:
        return sorted(json.dumps(x, sort_keys=True) for x in items)

    placed = frames(s)
    return {
        "ground": s.ground or s.parts[0].id,
        "parts": {p.id: {"is": p.template or p.hardware, "material": p.made_of, "bought_from": p.bought_from,
                         "values": deep(dict(res.values[p.id])), "features": deep(res.features[p.id]),
                         "at": [[round(float(x), 6) + 0.0 for x in row] for row in placed[p.id].transform]} for p in s.parts},
        "mates": rows([{"a": m.a, "b": m.b, "kind": m.kind} | {k: num(getattr(m, k)) for k in ("offset", "dx", "dy", "angle")} for m in s.mates]),
        "joints": rows([j.model_dump(exclude={"title", "dx", "dy", "along", "angle", "depth", "opening"})
                        | {k: num(getattr(j, k)) for k in ("dx", "dy", "along", "angle", "depth", "opening")} for j in s.joints]),
        "duty": deep(s.duty.model_dump()) if s.duty else None,
    }


# ------------------------------------------------------------------------------------------ writing
def _plain(v: Any) -> str:
    """A number in as few characters as keep its value."""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, int):
        return str(v)
    short = f"{v:.6g}"
    return short if float(short) == v and "e" not in short else str(int(v)) if v == int(v) and abs(v) < 1e15 else repr(v)


def _tight(text: str) -> str:
    """An expression without spaces, and without the "1 *" in front that code-written specs have."""
    tree = ast.parse(text.strip(), mode="eval").body
    if isinstance(tree, ast.BinOp) and isinstance(tree.op, ast.Mult):
        k = tree.left
        sign = 1
        if isinstance(k, ast.UnaryOp) and isinstance(k.op, ast.USub):
            k, sign = k.operand, -1
        if isinstance(k, ast.Constant) and k.value == 1:
            tree = tree.right if sign == 1 else ast.UnaryOp(ast.USub(), tree.right)
    out = ast.unparse(tree)
    if "'" in out or '"' in out:
        raise ValueError(f"the expression {text!r} holds a text, which the shorthand writes as a plain value only")
    return re.sub(r"(?<![\w.])(\d+)\.0(?![\d])", r"\1", out.replace(" ", ""))


def _text(v: Any, get: Callable[[str], Any] | None = None) -> str:
    """A number or an expression, as it is written; an expression that reads nothing is its value."""
    if not isinstance(v, str):
        return _plain(v)
    if not expr.refs(v):
        got = expr.evaluate(v, get or (lambda r: 0.0))
        return got if isinstance(got, str) else _plain(got)
    return _tight(v)


def _feature_text(v: Any) -> str:
    if isinstance(v, dict):
        return "{" + ",".join(f"{k}:{_feature_text(x)}" for k, x in v.items() if x is not None) + "}"
    if isinstance(v, list):
        return "[" + ",".join(_feature_text(x) for x in v) + "]"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        if v.startswith("="):
            return _text(v[1:])
        plain = re.fullmatch(r"[a-z][a-z0-9_]*|M\d+(\.\d+)?", v) and v not in ("true", "false", "null")
        return v if plain else json.dumps(v)
    return _plain(v)


class _Writer:
    def __init__(self, spec: dict | SystemSpec):
        self.s = spec if isinstance(spec, SystemSpec) else SystemSpec.model_validate(spec)
        self.res = resolve(self.s)
        if not self.res.ok:
            raise ValueError("; ".join(self.res.errors))
        self.linked = {ln.set: ln.to for ln in self.s.links}
        self.ids = [p.id for p in self.s.parts]

    # ---------------------------------------------------------------- one statement each
    def head(self, p) -> str:
        if p.hardware:
            return "@" + p.hardware
        shape = p.template
        if shape == "custom" and f"{p.id}.base_shape" not in self.linked:
            base = self.res.values[p.id]["base_shape"]
            shape = base if base in SHAPES else "custom"
        shape = {"mounting_plate": "plate", "spur_gear": "gear"}.get(shape, shape)
        return shape + (f" {p.material}" if p.material else "")

    def settings(self, p) -> dict[str, str]:
        """What the part's line says: key → text, for every value that differs from the default or follows a link."""
        known = TEMPLATES[p.template].params if p.template else LIBRARY[p.hardware].options
        main = MAIN.get(p.template) or MAIN.get(self.head(p).split()[0], ())
        out = {}
        for q in sorted(known, key=lambda q: main.index(q.name) if q.name in main else len(main)):
            ref = f"{p.id}.{q.name}"
            if ref in self.linked:
                to = self.linked[ref]
                if isinstance(to, str) and expr.refs(to):
                    out[q.name] = _tight(to)
                    continue
                v = q.coerce(expr.evaluate(to, lambda r: 0.0) if isinstance(to, str) else to)
            elif q.name in p.params:
                v = q.coerce(p.params[q.name])
            elif q.name in main:
                v = q.default
            else:
                continue
            if v != q.default or q.name in main:
                out[q.name] = v if isinstance(v, str) else _plain(v)
        if p.template == "custom" and self.head(p).split()[0] in SHAPES:
            out.pop("base_shape", None)
        return out | ({"bought_from": p.bought_from} if p.bought_from else {}) | ({"color": p.color} if p.color else {})

    def part(self, p, said: dict[str, str] | None = None, pid: str | None = None) -> str:
        said = self.settings(p) if said is None else said
        return " ".join([f"{pid or p.id}:", self.head(p), *(f"{k}={v}" for k, v in said.items())])

    def features(self, p) -> list[str]:
        return [" ".join(["feature", p.id, f["op"], *(f"{k}={_feature_text(v)}" for k, v in f.items() if k != "op" and v is not None)])
                for f in p.features]

    def mate(self, m, places: str | None = None) -> str:
        out = [m.a, ">" if m.kind == "against" else "=", m.b]
        off = _text(m.offset)
        if off not in ("0", "-0"):
            out.append(off if off[0] == "-" else "+" + off)
        for k in ("dx", "dy", "angle"):
            if places and (k != "angle" or places.startswith("at=") and places.count(",") == 2 * (places.count(";") + 1)):
                continue
            if (v := _text(getattr(m, k))) not in ("0", "-0"):
                out.append(f"{k}={v}")
        return " ".join(out + ([places] if places else []))

    def joint(self, j: JointSpec, places: str | None = None) -> str:
        out = ["setscrew" if j.kind == "set_screw" else j.kind, j.at]
        host = j.at.split(".")[0]
        if j.size and j.kind != "pass":
            out.append(j.size)
        if j.through:
            out += ["thru", ",".join(j.through)]
        if j.into and j.kind != "pass" and not (j.kind == "set_screw" and j.into == host):
            out += ["into", j.into]
        if j.onto and j.kind == "set_screw":
            out += ["onto", j.onto]
        if j.kind == "pass" and j.clearance != 0.4:
            out.append(f"c={_plain(j.clearance)}")
        if j.kind == "bolt" and j.fit != "medium":
            out.append(f"fit={j.fit}")
        keys = {"bolt": ("dx", "dy"), "pass": ("dx", "dy", "depth", "opening"), "set_screw": ("along", "angle")}[j.kind]
        for k in keys:
            v = getattr(j, k)
            if v is not None and ((t := _text(v)) not in ("0", "-0") or k == "depth"):
                out.append(f"{k}={t}")
        if places:
            out = [x for x in out if not x.startswith(("dx=", "dy="))] + [places]
        flag = {"bolt": "reverse", "pass": "reverse", "set_screw": "access"}[j.kind]
        return " ".join(out + ([flag] if getattr(j, flag) else []))

    def duty(self) -> str | None:
        d = self.s.duty
        if d is None:
            return None
        out = ["duty", d.kind]
        for k, f in type(d).model_fields.items():
            v = getattr(d, k)
            if k == "kind" or v is None or v == f.default or v == []:
                continue
            out.append(f"{k}=" + (",".join(f"{x.motor}:{x.wheel}" for x in v) if k == "drives" else ",".join(v) if isinstance(v, list)
                                  else v if isinstance(v, str) else _plain(v)))
        return " ".join(out)

    # ---------------------------------------------------------------- groups
    def groups(self) -> dict[str, int]:
        """Stems with parts stem1 … stemN and nothing else, N from 2 to 20."""
        out = {}
        for pid in self.ids:
            if pid.endswith("_1"):
                stem = pid[:-1]
                ns = sorted(int(x[len(stem):]) for x in self.ids if x.startswith(stem) and re.fullmatch(r"[1-9]\d*", x[len(stem):]))
                if 2 <= len(ns) <= 20 and ns == list(range(1, len(ns) + 1)):
                    out[stem] = len(ns)
        return out

    @staticmethod
    def starred(lines: list[str], stems: list[str]) -> str | None:
        """One line with stars that stands for all of `lines` (those of members 1, 2 …), or None."""
        for some in ([s for s in stems], stems[:1]):
            pattern = lines[0]
            for stem in some:
                pattern = re.sub(rf"(?<![\w.]){re.escape(stem)}1(?!\w)", stem + "*", pattern)
            if "*" in pattern and all(STAR.sub(lambda m: m[1] + str(i), pattern) == x for i, x in enumerate(lines, start=1)):
                return pattern
        return None

    def full(self, grouped: bool = True) -> str:
        groups = self.groups() if grouped else {}
        part = {p.id: p for p in self.s.parts}
        lines = [f"name {self.s.name}"] if self.s.name and self.s.name != "Untitled system" else []
        done: set[str] = set()
        merged: dict[str, int] = {}
        for p in self.s.parts:
            if p.id in done:
                continue
            stem = p.id[:-1] if p.id.endswith("_1") and p.id[:-1] in groups else None
            if stem:
                members = [part[f"{stem}{i}"] for i in range(1, groups[stem] + 1)]
                first = self.settings(p)
                texts = []
                for m in members:
                    said = {k: first.get(k, "?") if v == f"{p.id}.{k}" and m is not p else v for k, v in self.settings(m).items()}
                    texts.append(self.part(m, said))
                same = [n for n, size in groups.items() if size == groups[stem]]
                one = self.starred(texts, [stem, *[x for x in same if x != stem]])
                feats = [self.features(m) for m in members]
                if one and len({len(f) for f in feats}) == 1:
                    rows = [self.starred([f[k] for f in feats], [stem, *[x for x in same if x != stem]]) for k in range(len(feats[0]))]
                    if all(rows):
                        lines += [one.replace(f"{stem}*:", f"{stem}*{groups[stem]}:", 1), *rows]
                        done |= {m.id for m in members}
                        merged[stem] = groups[stem]
                        continue
            lines += [self.part(p), *self.features(p)]
            done.add(p.id)
        ground = self.s.ground or self.ids[0]
        if ground != next((p.id for p in self.s.parts if p.template), self.ids[0]):
            lines.append(f"ground {ground}")
        lines += self.gather(self.mates(merged), merged)
        lines += self.gather(self.joints(), merged)
        return "\n".join([*lines, *([self.duty()] if self.s.duty else [])])

    def gather(self, rows: list[str], groups: dict[str, int]) -> list[str]:
        """Lines that say the same of each member of a group, as one line."""
        out, left = [], list(rows)
        while left:
            line = left.pop(0)
            for stem, size in groups.items():
                if not re.search(rf"(?<![\w.]){re.escape(stem)}1(?!\w)", line):
                    continue
                same = [stem, *[x for x, n in groups.items() if n == size and x != stem]]
                for some in (same, [stem]):
                    pattern = line
                    for x in some:
                        pattern = re.sub(rf"(?<![\w.]){re.escape(x)}1(?!\w)", x + "*", pattern)
                    others = [STAR.sub(lambda m: m[1] + str(i), pattern) for i in range(2, size + 1)]
                    if all(x in left for x in others):
                        for x in others:
                            left.remove(x)
                        line = pattern
                        break
                if "*" in line:
                    break
            out.append(line)
        return out

    def places(self, rows: list[tuple]) -> str:
        """The x, y and angle of several parts or screws, as corners= or at=."""
        n = [[float(expr.evaluate(v, self.res.get)) if isinstance(v, str) else float(v) for v in r] for r in rows]
        turns = len({r[2] for r in n}) > 1
        x, y = n[0][:2]
        corners = [[x, y], [-x, y], [-x, -y], [x, -y]]
        if not turns and len(n) == 4 and all(abs(a - b) < 1e-9 for r, c in zip(n, corners) for a, b in zip(r, c)):
            return f"corners={_text(rows[0][0])},{_text(rows[0][1])}"
        return "at=" + ";".join(",".join(_text(v) for v in (r if turns else r[:2])) for r in rows)

    def mates(self, groups: dict[str, int]) -> list[str]:
        out, used = [], set()
        for i, m in enumerate(self.s.mates):
            if i in used:
                continue
            pid, _, face = m.b.partition(".")
            stem = pid[:-1] if pid.endswith("_1") else None
            if stem in groups:
                rows = [next((k for k, x in enumerate(self.s.mates) if (x.a, x.kind, x.b) == (m.a, m.kind, f"{stem}{n}.{face}")), None)
                        for n in range(1, groups[stem] + 1)]
                if None not in rows and len({_text(self.s.mates[k].offset) for k in rows}) == 1:
                    places = self.places([(x.dx, x.dy, x.angle) for x in (self.s.mates[k] for k in rows)])
                    used |= set(rows)
                    out.append(self.mate(m, places).replace(m.b, f"{stem}*.{face}"))
                    continue
            out.append(self.mate(m))
        return out

    def joints(self) -> list[str]:
        """Their lines; one for all the holes of a part that are used alike (motor.mount_1 … 4)."""
        rows = [(j, self.joint(j)) for j in self.s.joints]
        out, used = [], set()
        for i, (j, line) in enumerate(rows):
            if i in used:
                continue
            pid, name = j.at.split(".")
            m = re.fullmatch(r"(.*_)1", name)
            if m:
                names = [x for x in self.faces(pid) if re.fullmatch(re.escape(m[1]) + r"\d+", x)]
                want = [line.replace(j.at, f"{pid}.{x}", 1) for x in names]
                at = [next((k for k, (_, t) in enumerate(rows) if t == w and k not in used), None) for w in want]
                if len(names) > 1 and None not in at:
                    used |= set(at)
                    out.append(line.replace(j.at, f"{pid}.{m[1]}*", 1))
                    continue
            if j.kind == "bolt":                    # several screws at one face, side by side in the list
                alike = self.joint(j, "at=")
                run = [i]
                while run[-1] + 1 < len(rows) and run[-1] + 1 not in used and self.joint(rows[run[-1] + 1][0], "at=") == alike:
                    run.append(run[-1] + 1)
                if len(run) > 1:
                    used |= set(run)
                    out.append(self.joint(j, self.places([(rows[k][0].dx, rows[k][0].dy, 0) for k in run])))
                    continue
            out.append(line)
        return out

    def faces(self, pid: str) -> list[str]:
        p = self.s.part(pid)
        v = self.res.values[pid]
        return [i.name for i in (LIBRARY[p.hardware].interfaces(v) if p.hardware else template_interfaces(p.template, v))]

    # ---------------------------------------------------------------- as a change to an example
    def changed(self, name: str) -> str | None:
        """The same machine as `from` an example with changes; None when they have too little in common."""
        base = _Writer(BASES[name]())
        mine, old = {p.id: p for p in self.s.parts}, {p.id: p for p in base.s.parts}
        common = [pid for pid in old if pid in mine and old[pid].template == mine[pid].template]
        if len(common) < 0.6 * len(old):
            return None
        if any(old[pid].template != p.template for pid, p in mine.items() if pid in old):
            return None
        lines = ([f"name {self.s.name}"] if self.s.name != base.s.name else []) + [f"from {name}"]
        lines += [f"drop {pid}" for pid in old if pid not in mine]
        gone = {pid for pid in old if pid not in mine}
        added: list[str] = []
        for pid, p in mine.items():
            if pid not in old:
                added += [self.part(p), *self.features(p)]
                continue
            q = old[pid]
            known = {x.name: x for x in (TEMPLATES[p.template].params if p.template else LIBRARY[p.hardware].options)}
            now, was = self.settings(p), base.settings(q)
            if p.hardware != q.hardware:
                options = {o.name for o in LIBRARY[p.hardware].options}
                was = {k: v for k, v in was.items() if k in options}
            diff = {k: v for k, v in now.items() if was.get(k) != v}
            for k in was:
                if k not in now:
                    if k == "bought_from":
                        return None
                    if k == "color":
                        diff[k] = "default"
                        continue
                    d = known[k].default
                    diff[k] = d if isinstance(d, str) else _plain(d)
            head = ([f"@{p.hardware}"] if p.hardware != q.hardware else []) + ([p.made_of] if p.made_of != q.made_of else [])
            if head or diff:
                added.append(" ".join([f"{pid}:", *head, *(f"{k}={v}" for k, v in diff.items())]))
            if self.features(p) != base.features(q):
                added += ([f"drop features {pid}"] if q.features else []) + self.features(p)
        ground = self.s.ground or self.ids[0]
        if ground != base.s.ground:
            added.append(f"ground {ground}")
        lost = lambda refs: bool(gone & {r.split(".")[0] for r in refs})     # noqa: E731  went with a dropped part
        my, their = [self.mate(m) for m in self.s.mates], {base.mate(m): m for m in base.s.mates}
        drops = [f"drop {m.a} {'>' if m.kind == 'against' else '='} {m.b}" for t, m in their.items() if t not in my and not lost((m.a, m.b))]
        added += self.gather([t for t in my if t not in their], {})
        my_j, their_j = [self.joint(j) for j in self.s.joints], [(base.joint(j), j) for j in base.s.joints]
        stale = {(j.kind, j.at) for t, j in their_j if t not in my_j and not lost((j.at, j.into or "", j.onto or ""))}
        drops += [f"drop {'setscrew' if k == 'set_screw' else k} {at}" for k, at in sorted(stale)]
        kept = {t for t, j in their_j if (j.kind, j.at) not in stale}
        added += [t for t in my_j if t not in kept]
        mine_d, base_d = self.s.duty, base.s.duty
        if mine_d is None and base_d is not None:
            drops.append("drop duty")
        elif mine_d is not None and (base_d is None or mine_d.model_dump() != base_d.model_dump()):
            if base_d is None or mine_d.kind != base_d.kind:
                added.append(self.duty())
            else:
                a, b = mine_d.model_dump(), base_d.model_dump()
                diff = {k: v for k, v in a.items() if b[k] != v}
                if any(isinstance(v, list) or v is None for v in diff.values()):
                    added.append(self.duty())
                else:
                    added.append(" ".join(["duty", *(f"{k}={v if isinstance(v, str) else _plain(v)}" for k, v in diff.items())]))
        return "\n".join([*lines, *drops, *added])


def write(spec: dict | SystemSpec) -> str:
    """The shortest text FORGE can find for a spec, checked: reading it back gives the same machine (`machine`). Names, titles
    and reasons are left out; the compiler makes its own."""
    if isinstance(spec, dict) and isinstance(spec.get("cannot"), str):
        return "cannot " + " ".join(spec["cannot"].split())
    w = _Writer(spec)
    want = machine(w.s)
    texts: list[str] = []
    for make in (w.full, *(lambda n=n: w.changed(n) for n in BASES), lambda: w.full(grouped=False)):
        try:
            t = make()
        except (ValueError, KeyError):       # this way of writing it has no words for something in the spec
            continue
        # a change to an example is worth it when it is much shorter: else the machine is told better by itself
        if t and not ("\nfrom " in "\n" + t and texts and len(t) > SAVES * len(texts[0])):
            texts.append(t)
    for t in sorted(texts, key=len):
        try:
            if machine(read(t)) == want:
                return t
        except (ValueError, KeyError):
            continue
    raise ValueError("This system has something the shorthand can't write.")


def lengths() -> list[tuple[str, int, int, int]]:
    """(name, characters as JSON, as shorthand written out in full, as the shortest shorthand) of the examples and of every accepted development spec."""
    from pathlib import Path

    runs = Path(__file__).resolve().parents[3] / "docs" / "evidence" / "systems" / "architect_runs" / "development"
    specs = [(n, f()) for n, f in BASES.items()]
    for f in sorted(runs.glob("*.json")):
        d = json.loads(f.read_text())
        if d["pass"] and d["spec"]:
            specs.append((f.stem, d["spec"]))
    return [(n, len(json.dumps(s)), len(_Writer(s).full()), len(write(s))) for n, s in specs]


if __name__ == "__main__":
    print(f"{'':22}{'JSON':>8}{'in full':>9}{'shortest':>10}")
    for n, a, b, c in lengths():
        print(f"{n:22}{a:8}{b:9}{c:10}")
