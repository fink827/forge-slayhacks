"""Changing the machine on screen with FORGE's own small model: what the model is told, and what its answer does.

    messages(spec, request)     [system, user]: the machine as shorthand, then the change that is asked for
    apply(spec, answer)         the new spec (or {"cannot": sentence}); the old one is never touched
    training_row(spec, request, answer)

THE ANSWER IS ONLY THE LINES THAT CHANGE, in the words the shorthand already has for changing an example (`from robot_base` …):

    arm: length=90+20              this size; the sum is worked out here, so the model copies numbers and does no arithmetic
    leg_*: height=80               all of a group
    arm: al6061                    the material
    motor: @nema17                 another bought part
    disc: cylinder petg …          a new part, with its own mate and joint lines
    drop arm                       a part goes, with its mates and joints. `drop leg_*` for a group
    plate.top > motor.face dx=20   puts the motor there: it replaces the line that placed the motor
    bolt leg_*.top M4 thru plate into leg_*      replaces the screws at the same place through the same parts
    duty payload_kg=2              this number of the duty
    cannot <sentence>              nothing changes

What an answer doesn't name stays as it is, links included: that is settled here, by code, and not left to the model to copy.

The machine is shown as `view` writes it: no name, no free-form features, and for a long machine without the fine settings of wheels
and gears. The answer is applied to the machine itself, so what isn't shown isn't lost.

Ordinary code. The model's text is untrusted: only `apply` reads it. FORGE builds and checks the result like any other change.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from ..materials import MATERIALS
from . import expr, own, shorthand
from .graph import Resolved, resolve
from .shorthand import ShorthandError, _Bad
from .spec import SystemSpec

SYSTEM = "You change machines for FORGE. Answer in FORGE shorthand, only the lines that change."
LONG = 2300           # characters of a machine from which its fine settings are left out (about 720 tokens)
FINE = ("bore_clearance", "bore_lead_in", "bend_radius", "web_position", "web_thickness", "pressure_angle", "corner_radius", "hub_length",
        "bought_from", "flat_depth", "upright_holes", "hole_diameter")
PLACES = 6            # decimals kept of a number the answer works out: 4.5*25.4 is 114.3, not 114.29999999999998


# ------------------------------------------------------------------------------------------ what the model is told
def view(spec: dict | SystemSpec) -> str:
    """The machine as the model sees it: every part by its id, its sizes and links, its mates and joints."""
    w = shorthand._Writer(spec)
    try:
        text = w.full()
    except (ValueError, KeyError):
        text = w.full(grouped=False)
    lines = [x for x in text.split("\n") if not x.startswith(("name ", "feature "))]
    if len("\n".join(lines)) > LONG:
        fine = re.compile(r" (?:" + "|".join(FINE) + r")=\S+")
        lines = [fine.sub("", x) if shorthand.PART.fullmatch(x) else x for x in lines]
    return "\n".join(own.clean(x) for x in lines)


def messages(spec: dict | SystemSpec, request: str, previous: tuple[str, list[str], list[str]] | None = None) -> list[dict]:
    """Everything the model is told. `previous`: its last answer, what FORGE found wrong with it and what would fix it."""
    out = [{"role": "system", "content": SYSTEM},
           {"role": "user", "content": f"Machine:\n{view(spec)}\n\nChange: {own.clean(request)}"}]
    if previous:
        answer, problems, advice = previous
        lines = [own.clean(x) for x in answer.split("\n")]
        reply = own.feedback(problems, advice).rsplit("\n", 1)[0] + "\nWrite the lines that change again, for the machine above."
        out += [{"role": "assistant", "content": "\n".join(x for x in lines if x)}, {"role": "user", "content": reply}]
    return out


def training_row(spec: dict | SystemSpec, request: str, answer: str) -> dict:
    """One row for training: the messages with the answer last. `own.prompt` makes the text of them, as for a new machine."""
    return {"messages": [*messages(spec, request), {"role": "assistant", "content": answer.strip()}]}


def grammar() -> str:
    """The llama.cpp grammar of an answer: a new machine's, plus a material alone after the colon, and no `from`."""
    words = " | ".join(f'"{m}"' for m in sorted(MATERIALS))
    g = own.grammar()
    for old, new in (("kind ::= ", f"kind ::= {words} | "), ('"from " base | ', "")):
        if g.count(old) != 1:
            raise RuntimeError("own.grammar has changed: own_edit.grammar is made from it")
        g = g.replace(old, new)
    return "\n".join(x for x in g.split("\n") if not x.startswith("base ::="))


UNDO = re.compile(r"(please |can you |could you )?(undo|revert|take back|roll back|go back|reverse)( (that|it|this|the|my|last|latest|previous|change|edit|step|one|to|before|version|please))*[ .!?]*", re.I)


def undo_asked(request: str) -> bool:
    """Is it only "undo that"? The page keeps the machines that came before and the model doesn't, so the page answers it."""
    return UNDO.fullmatch(own.clean(request)) is not None


# ------------------------------------------------------------------------------------------ what its answer does
class _Edit(shorthand._Reader):
    """Reads the changed lines against the machine on screen, the way `from` reads them against an example."""

    def __init__(self, spec: dict, text: str):
        super().__init__(text)
        self.before: Resolved = resolve(spec)
        if not self.before.ok:
            raise ShorthandError(["Line 1: the machine on screen is invalid: " + self.before.errors[0]])
        base = self.before.spec.model_dump()
        self.based = "the machine"
        self.old_name = base["name"]
        for p in base["parts"]:
            self.parts[p["id"]] = {k: v for k, v in p.items() if v is not None}
            self.line[p["id"]] = 1
        for ln in base["links"]:
            self.links[ln["set"]] = ln
            self.line[ln["set"]] = 1
        self.mates = [m | {"_line": 0} for m in base["mates"]]
        self.joints = [j | {"_line": 0} for j in base["joints"]]
        self.duty, self.duty_line, self.ground = base.get("duty"), 1, base["ground"]

    def run(self) -> dict:
        out = super().run()
        return out if "cannot" in out else out | {"name": self.name or self.old_name}

    def on_from(self, n: int, s: str) -> None:
        raise _Bad("a change starts from the machine on screen, so `from` is not used: write only the lines that change")

    def fail(self, line: int, what: str) -> None:
        super().fail(line, what.replace("a part of the example", "a part of the machine").replace("the example", "the machine"))

    # ---------------------------------------------------------------- what goes
    def on_drop(self, n: int, s: str) -> None:
        for _, one in self.spread(s):
            super().on_drop(n, one)

    def drop_part(self, pid: str) -> None:
        """What read a size of the part that goes keeps that size as a number."""
        super().drop_part(pid)
        ref = re.compile(rf"(?<![\w.]){re.escape(pid)}\.([a-z][a-z0-9_]*)")

        def keep(v: Any, feature: bool = False) -> Any:
            if isinstance(v, dict):
                return {k: keep(x, feature) for k, x in v.items()}
            if isinstance(v, list):
                return [keep(x, feature) for x in v]
            if not isinstance(v, str) or not ref.search(v) or feature and not v.startswith("="):
                return v
            return ref.sub(lambda m: self.number(self.before.values[pid][m[1]]), v)

        for k, ln in list(self.links.items()):
            if not ref.search(str(ln["to"])):
                continue
            self.links[k] = ln | {"to": keep(ln["to"])}
            if not expr.refs(str(self.links[k]["to"])):              # it follows nothing any more
                p, _, name = k.partition(".")
                self.parts[p]["params"][name] = self.before.values[p][name]
                del self.links[k]
        self.mates = [m | {k: keep(m[k]) for k in ("offset", "dx", "dy", "angle") if k in m} for m in self.mates]
        self.joints = [j | {k: keep(j[k]) for k in ("dx", "dy", "along", "angle", "depth", "opening") if j.get(k) is not None} for j in self.joints]
        for p in self.parts.values():
            if p.get("features"):
                p["features"] = keep(p["features"], True)

    @staticmethod
    def number(v: Any) -> str:
        return shorthand._plain(v) if not isinstance(v, str) else v

    # ---------------------------------------------------------------- what a line replaces
    def on_mate(self, n: int, s: str) -> None:
        have = len(self.mates)
        super().on_mate(n, s)
        new, old = self.mates[have:], self.mates[:have]
        for m in new:
            part = m["b"].split(".")[0]
            was = [k for k, x in enumerate(old) if x["_line"] == 0 and {x["a"], x["b"]} == {m["a"], m["b"]}]
            was = was or [k for k, x in enumerate(old) if x["_line"] == 0 and x["b"].split(".")[0] == part]
            if was:
                old[was[0]] = m                               # in its place, so the rest keep their order
                old = [x for k, x in enumerate(old) if k not in was[1:]]
            else:
                old.append(m)
        self.mates = old

    def on_joint(self, n: int, s: str) -> None:
        have = len(self.joints)
        super().on_joint(n, s)
        key = lambda j: (j["kind"], j["at"], frozenset([*(j.get("through") or []), *([j["into"]] if j.get("into") else [])]))     # noqa: E731
        new = {key(j) for j in self.joints[have:]}
        self.joints = [j for k, j in enumerate(self.joints) if k >= have or j["_line"] != 0 or key(j) not in new]


def _rounded(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _rounded(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_rounded(x) for x in v]
    return round(v, PLACES) if isinstance(v, float) else v


def apply(spec: dict | SystemSpec, answer: str) -> dict:
    """The machine after the change, as plain data the builder takes, or {"cannot": sentence}. `spec` is left as it is.
    Raises ShorthandError, whose `errors` each name a line of the answer. Nothing is built here."""
    if not isinstance(answer, str):
        raise ShorthandError(["Line 1: this is not text."])
    if len(answer) > shorthand.MAX_CHARS or answer.count("\n") >= shorthand.MAX_LINES:
        raise ShorthandError(["Line 1: the answer is too long."])
    plain = spec.model_dump() if isinstance(spec, SystemSpec) else copy.deepcopy(spec)
    out = _Edit(plain, answer.replace("\r\n", "\n")).run()
    return out if "cannot" in out else _rounded(out)


# ------------------------------------------------------------------------------------------ what is different
def difference(before: dict | SystemSpec, after: dict | SystemSpec) -> dict[str, Any]:
    """What differs between two machines, as they are written (not built): parts that are new or gone, and for the parts in both
    the values that differ, with how: "set" by the change itself or "follows" through a link that was there. `rules` are the links,
    mates and joints that aren't in both, as text. Names, titles and reasons don't count."""
    a, b = resolve(before), resolve(after)
    for r in (a, b):
        if not r.ok:
            raise ValueError("; ".join(r.errors))
    ids = [p.id for p in a.spec.parts], [p.id for p in b.spec.parts]
    both = [i for i in ids[0] if i in ids[1]]
    out: dict[str, Any] = {"new": [i for i in ids[1] if i not in ids[0]], "gone": [i for i in ids[0] if i not in ids[1]], "values": {}, "rules": {}}
    links = [{ln.set: shorthand._text(ln.to) for ln in r.spec.links} for r in (a, b)]
    for i in both:
        p, q = a.spec.part(i), b.spec.part(i)
        for k in sorted({*a.values[i], *b.values[i]}):
            x, y = a.values[i].get(k), b.values[i].get(k)
            if x != y and not (isinstance(x, float) and isinstance(y, (int, float)) and abs(x - y) < 1e-9):
                ref = f"{i}.{k}"
                same = links[0].get(ref) is not None and links[0].get(ref) == links[1].get(ref)
                if k in (b.spec.part(i).params if b.spec.part(i).template else {}) or ref in {**links[0], **links[1]} or not q.hardware or p.hardware == q.hardware:
                    out["values"][ref] = {"before": x, "after": y, "how": "follows" if same else "set"}
        for k, x, y in (("material", p.made_of, q.made_of), ("hardware", p.hardware, q.hardware), ("template", p.template, q.template),
                        ("features", p.features, q.features), ("color", p.color, q.color)):
            if x != y:
                out["values"][f"{i}.{k}"] = {"before": x, "after": y, "how": "set"}
    da, db = (r.spec.duty.model_dump() if r.spec.duty else {} for r in (a, b))
    for k in sorted({*da, *db}):
        if da.get(k) != db.get(k):
            out["values"][f"duty.{k}"] = {"before": da.get(k), "after": db.get(k), "how": "set"}
    rows = []
    for r in (a, b):
        w = shorthand._Writer(r.spec)
        rows.append([f"link {k} = {v}" for k, v in links[len(rows)].items()] + [w.mate(m) for m in r.spec.mates] + [w.joint(j) for j in r.spec.joints])
    out["rules"] = {"gone": [x for x in rows[0] if x not in rows[1]], "new": [x for x in rows[1] if x not in rows[0]]}
    if (a.spec.ground or ids[0][0]) != (b.spec.ground or ids[1][0]):
        out["values"]["ground"] = {"before": a.spec.ground, "after": b.spec.ground, "how": "set"}
    return out
