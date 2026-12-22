"""The dependency graph between parts' parameters.

A link says "this parameter follows that expression". `resolve` checks the links (every
reference exists, one link per parameter, no cycles), evaluates them in dependency order and
resolves every part with its driven values. `apply_change` is a transaction: it edits a copy,
resolves it again, lets a caller-supplied check build and judge the result, and returns either
the new spec with the list of what changed, or the old spec untouched with the reasons.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

from ..materials import MATERIALS
from ..templates import TEMPLATES
from . import expr
from .library import LIBRARY
from .spec import PartSpec, SystemSpec


class SystemError_(Exception):
    """An invalid system; `errors` are sentences for the user."""

    def __init__(self, errors: list[str]):
        super().__init__(errors[0] if errors else "The system is invalid.")
        self.errors = errors


@dataclass
class Resolved:
    spec: SystemSpec
    values: dict[str, dict[str, Any]]          # part id → every value (parameters, hardware properties)
    driven: dict[str, dict[str, Any]]          # "part.param" → {"to": expression, "value": v, "reads": [...], "why": ...}
    order: list[str]                           # driven parameters, in the order they were evaluated
    errors: list[str] = field(default_factory=list)
    features: dict[str, list[dict]] = field(default_factory=dict)   # part id → its features, expressions evaluated

    @property
    def ok(self) -> bool:
        return not self.errors

    def get(self, ref: str) -> Any:
        pid, name = ref.split(".", 1)
        return self.values[pid][name]

    def canonical(self) -> dict:
        """The spec with every parameter explicit: template parameters and hardware options with
        defaults filled in and driven values written in. Features keep their expressions (nothing
        else holds the rule, so a number here would freeze them); their values are in `features`."""
        d = self.spec.model_dump()
        for p in d["parts"]:
            names = _settable(self.spec.part(p["id"]))
            p["params"] = {k: v for k, v in self.values.get(p["id"], {}).items() if k in names}
        return d


def _settable(part: PartSpec) -> set[str]:
    if part.template:
        return {p.name for p in TEMPLATES[part.template].params}
    return {o.name for o in LIBRARY[part.hardware].options}


def _readable(part: PartSpec) -> set[str]:
    return _settable(part) | (set(LIBRARY[part.hardware].props) if part.hardware else set())


def _raw(part: PartSpec) -> tuple[dict[str, Any], list[str]]:
    """A part's values from its own parameters and defaults, before any link."""
    if part.template:
        tpl = TEMPLATES[part.template]
        out, errors = tpl.defaults(), []
        for k, v in part.params.items():
            try:
                out[k] = tpl.param(k).coerce(v)
            except KeyError:
                errors.append(f"Unknown parameter '{k}' for {tpl.name}")
            except ValueError as e:
                errors.append(str(e))
        return out, errors
    return LIBRARY[part.hardware].resolve(part.params)


def _expressions(node: Any, path: str = "") -> dict[str, str]:
    """Every expression inside a part's features: "1.profile.2.0" → the text after its "="."""
    if isinstance(node, str):
        return {path: node[1:]} if node.startswith("=") else {}
    items = node.items() if isinstance(node, dict) else enumerate(node, 1 if not path else 0) if isinstance(node, list) else ()
    return {k: v for key, sub in items for k, v in _expressions(sub, f"{path}.{key}" if path else str(key)).items()}


def _evaluated(node: Any, get: Callable[[str], Any]) -> Any:
    """The same features with each expression replaced by its value."""
    if isinstance(node, str) and node.startswith("="):
        return expr.evaluate(node[1:], get)
    if isinstance(node, dict):
        return {k: _evaluated(v, get) for k, v in node.items()}
    return [_evaluated(v, get) for v in node] if isinstance(node, list) else node


def _full(part: PartSpec, values: dict[str, Any], features: list[dict]) -> tuple[dict[str, Any], list[str]]:
    """Resolve a part with its final values: coercion, limits and the template's own rules."""
    names = _settable(part)
    given = {k: v for k, v in values.items() if k in names}
    if part.template:
        tpl = TEMPLATES[part.template]
        out, errors = tpl.resolve(given)
        if not errors and getattr(tpl, "supports_features", False):
            feats, ferr = tpl.parse_features(features)
            errors = ferr or tpl.validate_features(out, feats)
        elif not errors and part.features:
            errors = [f"{tpl.name} does not take free-form features."]
        return out, errors
    return LIBRARY[part.hardware].resolve(given)


def find_cycle(edges: dict[str, set[str]]) -> list[str] | None:
    """A cycle in `node → the nodes it reads`, as the list of nodes round it, or None."""
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(n: str) -> list[str] | None:
        state[n] = 1
        stack.append(n)
        for m in sorted(edges.get(n, ())):
            if state.get(m) == 1:
                return stack[stack.index(m):] + [m]
            if m in edges and state.get(m) is None:
                found = visit(m)
                if found:
                    return found
        stack.pop()
        state[n] = 2
        return None

    for n in sorted(edges):
        if state.get(n) is None:
            found = visit(n)
            if found:
                return found
    return None


def resolve(spec: SystemSpec | dict) -> Resolved:
    if isinstance(spec, dict):
        spec = SystemSpec.model_validate(spec)
    errors: list[str] = []
    values: dict[str, dict[str, Any]] = {}
    for p in spec.parts:
        values[p.id], errs = _raw(p)
        errors += [f"{p.id}: {e}" for e in errs]

    # ---- the links, checked before anything is evaluated
    reads: dict[str, set[str]] = {}
    links: dict[str, Any] = {}
    for ln in spec.links:
        pid, name = ln.set.split(".", 1)
        part = spec.part(pid)
        if part is None:
            errors.append(f"A link sets {ln.set}, but there is no part '{pid}'.")
            continue
        if name not in _settable(part):
            fixed = part.hardware and name in LIBRARY[part.hardware].props
            errors.append(f"A link sets {ln.set}, but " + (
                f"that is fixed by the hardware ({LIBRARY[part.hardware].source})." if fixed
                else f"'{name}' is not a parameter of that part."))
            continue
        if ln.set in links:
            errors.append(f"Two links set {ln.set}; a parameter can follow only one.")
            continue
        text = ln.to if isinstance(ln.to, str) else repr(float(ln.to))
        try:
            rs = expr.refs(text)
        except expr.ExprError as e:
            errors.append(f"The link for {ln.set}: {e}")
            continue
        bad = False
        for r in sorted(rs):
            rp, rn = r.split(".", 1)
            other = spec.part(rp)
            if other is None or rn not in _readable(other):
                errors.append(f"The link for {ln.set} reads {r}, which doesn't exist" + (
                    f": no {rn} is on record for the {LIBRARY[other.hardware].name}." if other is not None and other.hardware else "."))
                bad = True
        if bad:
            continue
        links[ln.set], reads[ln.set] = (text, ln.why), rs
    for p in spec.parts:   # expressions in features: nothing reads a feature, so they can't be part of a cycle
        for where, text in _expressions(p.features).items():
            try:
                for r in sorted(expr.refs(text)):
                    other = spec.part(r.split(".", 1)[0])
                    if other is None or r.split(".", 1)[1] not in _readable(other):
                        errors.append(f"{p.id}: feature {where} reads {r}, which doesn't exist.")
            except expr.ExprError as e:
                errors.append(f"{p.id}: feature {where}: {e}")
    cycle = find_cycle(reads)
    if cycle:
        errors.append("These links depend on each other in a circle: " + " → ".join(cycle)
                      + ". Remove one of them.")
    res = Resolved(spec, values, {}, [], errors)
    if errors:
        return res

    # ---- evaluate in dependency order (depth-first: a parameter after everything it reads)
    done: set[str] = set()

    def run(target: str) -> None:
        if target in done:
            return
        for r in sorted(reads[target]):
            if r in links:
                run(r)
        done.add(target)
        text, why = links[target]
        pid, name = target.split(".", 1)
        try:
            v = expr.evaluate(text, res.get)
        except expr.ExprError as e:
            res.errors.append(f"The link for {target}: {e}")
            return
        part = spec.part(pid)
        if part.template:      # what reads it next must see the value the part is built with, not the number before it
            try:
                v = TEMPLATES[part.template].param(name).coerce(v)
            except ValueError:
                pass           # refused below, with the part's own message
        values[pid][name] = v
        res.driven[target] = {"to": text, "value": v, "reads": sorted(reads[target]), "why": why}
        res.order.append(target)

    for target in links:
        run(target)
    if res.errors:
        return res

    # ---- every part with its final values, by its own rules
    for p in spec.parts:
        try:
            res.features[p.id] = _evaluated(p.features, res.get)
        except expr.ExprError as e:
            res.errors.append(f"{p.id}: a feature: {e}")
            continue
        out, errs = _full(p, values[p.id], res.features[p.id])
        for e in errs:
            drivers = [f"{t} = {d['to']}" for t, d in res.driven.items() if t.startswith(p.id + ".")]
            res.errors.append(f"{p.id}: {e}" + (f" (set by a link: {'; '.join(drivers)})" if drivers else ""))
        if not errs:
            values[p.id] = out
            for t, d in res.driven.items():
                if t.startswith(p.id + "."):
                    d["value"] = out[t.split(".", 1)[1]]
    return res


def downstream(res: Resolved, ref: str) -> list[str]:
    """Every driven parameter that depends on `ref`, directly or through other links, in
    evaluation order."""
    hit: set[str] = {ref}
    out = []
    for t in res.order:
        if hit & set(res.driven[t]["reads"]):
            hit.add(t)
            out.append(t)
    return out


# ------------------------------------------------------------------------------- transaction
MOVES = ("offset", "dx", "dy")     # what an edit may change of a mate: where it puts the part, not what it joins


def _mate_value(m: dict, name: str, res: Resolved) -> float:
    v = m.get(name, 0.0)
    return float(expr.evaluate(v, res.get)) if isinstance(v, str) else float(v)


def _edit_mate(new: dict, e: dict, old: Resolved) -> tuple[int, str] | str:
    """Write one edit into a mate of `new`: (its place in the list, the field), or why not."""
    i, name, v = e["mate"], e.get("param"), e.get("value")
    if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(new["mates"]):
        return f"There is no mate number {i}."
    m = new["mates"][i]
    if name not in MOVES:
        return f"Of a mate only {', '.join(MOVES)} can be changed, not '{name}'."
    try:
        if isinstance(v, bool) or not isinstance(v, (int, float, str)) or not math.isfinite(_mate_value({name: v}, name, old)):
            return f"'{v}' is not a length for `{name}` of the mate {m['a']} → {m['b']}."
    except KeyError:
        return f"`{name}` of the mate {m['a']} → {m['b']}: '{v}' reads a value that doesn't exist"
    except (expr.ExprError, TypeError, ValueError) as x:
        return f"`{name}` of the mate {m['a']} → {m['b']}: {x}"
    m[name] = v
    return i, name


@dataclass
class Change:
    ok: bool
    spec: dict                     # the new spec when ok, the old one unchanged when not
    changed: list[dict]            # {ref, before, after, via}: every value that differs, edits first
    errors: list[str]
    result: Any = None             # whatever `check` returned for the accepted spec


def apply_change(spec: SystemSpec | dict, edits: list[dict],
                 check: Callable[[Resolved], tuple[list[str], Any]] | None = None) -> Change:
    """Apply edits as one transaction.

    An edit is {"part": id, "param": name, "value": v}, or {"part": id, "hardware": item id} to swap
    a purchased part for another, or {"part": id, "color": a key of paint.PALETTE, or None for the material's own} to choose the
    filament of a printed part, or {"mate": its place in the list, "param": "offset" | "dx" | "dy",
    "value": a number or an expression} to move what that mate places. `check(resolved)` may build and judge the new system: it returns
    (reasons to refuse it, a result to hand back). When anything fails, the old spec is returned
    as it was, with the reasons."""
    old = resolve(spec)
    before = old.spec.model_dump()
    if not old.ok:
        return Change(False, before, [], ["The system was already invalid: " + old.errors[0]])
    new = old.spec.model_dump()
    errors: list[str] = []
    edited: list[str] = []
    duty_before: dict[str, Any] = {}     # each edited number of the duty, as it was
    moved: list[tuple[int, str]] = []    # each edited number of a mate
    colour_before: dict[str, str | None] = {}   # each repainted part, as it was
    material_before: dict[str, str | None] = {}   # each part made of another material, as it was
    for e in edits:
        if e.get("mate") is not None:
            got = _edit_mate(new, e, old)
            if isinstance(got, str):
                errors.append(got)
            elif got not in moved:
                moved.append(got)
            continue
        part = next((p for p in new["parts"] if p["id"] == e.get("part")), None)
        if e.get("part") == "duty" and part is None:
            # the job the system is checked against: plain numbers, nothing follows them
            d, k = new.get("duty"), e.get("param")
            if not d or k not in d or isinstance(d[k], (list, dict)) or k == "kind":
                errors.append(f"'{k}' is not a number of this system's duty.")
            else:
                duty_before.setdefault(k, d[k])
                d[k] = e.get("value")
        elif part is None:
            errors.append(f"There is no part '{e.get('part')}'.")
        elif "color" in e:
            part["color"] = e["color"]
            colour_before.setdefault(part["id"], old.spec.part(part["id"]).color)
        elif "material" in e:
            if part.get("hardware"):
                errors.append(f"{part['id']} is purchased hardware: it has no material to choose.")
            elif e["material"] not in MATERIALS:
                errors.append(f"'{e['material']}' is not one of FORGE's materials.")
            else:
                part["material"] = e["material"]
                material_before.setdefault(part["id"], old.spec.part(part["id"]).made_of)
        elif "hardware" in e:
            if not part.get("hardware"):
                errors.append(f"{part['id']} is a made part, not purchased hardware.")
            elif e["hardware"] not in LIBRARY:
                errors.append(f"'{e['hardware']}' is not in the hardware library.")
            else:
                keep = {o.name for o in LIBRARY[e["hardware"]].options}
                part["hardware"] = e["hardware"]
                part["params"] = {k: v for k, v in part["params"].items() if k in keep}
                edited.append(part["id"] + ".*")
        else:
            ref = f"{part['id']}.{e.get('param')}"
            if ref in old.driven:
                errors.append(f"{ref} follows a link ({old.driven[ref]['to']}): change what it reads, "
                              "or remove the link.")
            else:
                part["params"][e.get("param")] = e.get("value")
                edited.append(ref)
    if errors:
        return Change(False, before, [], errors)
    try:
        res = resolve(new)
    except ValueError as e:
        found = getattr(e, "errors", None)   # pydantic: one sentence per field, without its boilerplate
        msgs = [f"{'.'.join(str(x) for x in d.get('loc', ()) if x not in ('wheeled_base', 'gear_drive', 'gripper'))}: {str(d.get('msg', '')).removeprefix('Value error, ')}"
                for d in found()] if callable(found) else []
        return Change(False, before, [], msgs or [str(e)])
    if not res.ok:
        return Change(False, before, [], res.errors)
    changed = []
    for pid, vals in res.values.items():
        for k, v in vals.items():
            b = old.values.get(pid, {}).get(k)
            if b != v:
                ref = f"{pid}.{k}"
                changed.append({"ref": ref, "before": b, "after": v,
                                "via": res.driven[ref]["to"] if ref in res.driven else None})
    for p in res.spec.parts:   # numbers inside features that follow other parts
        was = old.spec.part(p.id)
        for where, text in _expressions(p.features).items():
            b, a = (expr.evaluate(text, r.get) for r in (old, res))
            if was is not None and b != a:
                changed.append({"ref": f"{p.id}.feature {where}", "before": b, "after": a, "via": text})
    changed.sort(key=lambda c: (c["via"] is not None, c["ref"]))
    for pid, b in material_before.items():
        a = res.spec.part(pid).made_of
        if a != b:
            changed.insert(0, {"ref": f"{pid}.material", "before": MATERIALS[b]["name"] if b in MATERIALS else b, "after": MATERIALS[a]["name"], "via": None})
    for pid, b in colour_before.items():
        if res.spec.part(pid).color != b:
            changed.insert(0, {"ref": f"{pid}.color", "before": b or "default", "after": res.spec.part(pid).color or "default", "via": None})
    for k, b in duty_before.items():
        if getattr(res.spec.duty, k) != b:
            changed.insert(0, {"ref": f"duty.{k}", "before": b, "after": getattr(res.spec.duty, k), "via": None})
    for i, name in reversed(moved):
        was, now = old.spec.model_dump()["mates"][i], res.spec.model_dump()["mates"][i]
        try:
            b, a = _mate_value(was, name, old), _mate_value(now, name, res)
        except (expr.ExprError, KeyError, TypeError, ValueError):
            continue       # an expression that can't be read is refused when the system is built, with its reason
        if b != a:
            changed.insert(0, {"ref": f"{now['b'].split('.')[0]} on {now['a']}, {name}", "before": round(b, 6), "after": round(a, 6), "via": None})
    result = None
    if check is not None:
        reasons, result = check(res)
        if reasons:
            return Change(False, before, changed, list(reasons), result)
    return Change(True, res.spec.model_dump(), changed, [], result)
