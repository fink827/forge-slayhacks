"""After a warning of the build (a check that says "warn"): which change of the machine clears it, tried for real.

Ordinary code, no model. Each warning has a short rule that lists changes of one thing the format already allows: another
material of the parts a check names, a thicker part that a screw threads into, more teeth on a gear. A rule only lists. Every
change is then made through the same transaction as any edit (graph.apply_change, so linked parts follow), the machine is built
and every check runs. A change is offered only when

- the warning itself is gone: its check is there and says "pass",
- no check fails and none is worse than before (a check that went missing counts as worse),
- every number of the request that matched the machine before still matches.

Up to CHOICES are offered, the smallest change first. What a check asks, its limits and its tolerances are never touched, nor
what the visitor asked of the machine (its duty): a lower load is not a fix. When the only honest answer is something FORGE has no
part for (a metal or clamping hub, a set screw added where none is), that is said.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..materials import MATERIALS, strength_basis
from . import asked
from .build import Assembled, check_for_change
from .graph import apply_change

CHOICES = 3
BUDGET_S = 150.0          # of the whole search, as for a collision in motion
MOST_BUILT = 7            # builds of changed machines in one search
WORSE = {"pass": 0, "warn": 1, "unknown": 2, "fail": 3}
FLAT_SF = 2.0             # what torque.py asks of a flat; read again from the check's own text, never changed here
MIN_E_MPA = 1000.0        # torque.MIN_E_MPA: a softer material is not judged at all, so it could not clear anything

SHORT = {"al6061": "aluminium", "steel1018": "steel", "ss304": "stainless steel", "brass": "brass", "pc": "polycarbonate",
         "pom": "POM (Delrin)", "steel100cr6": "hardened bearing steel", "petg": "PETG", "pla": "PLA", "abs": "ABS", "asa": "ASA", "nylon": "nylon"}


@dataclass
class Cand:
    """One change to try: edits made together as one, said in words, and which lever it belongs to (the first of a lever that
    works is the one offered: a thicker one than needed is not another choice)."""
    lever: str
    edits: list[dict]
    text: str
    number: str


@dataclass
class Rule:
    cands: list[Cand] = field(default_factory=list)
    why_none: str = ""        # said when the list is empty, or when every one of them was tried and none works


def _n(x: float) -> str:
    return f"{x:.2f}" if x < 10 else f"{x:.1f}" if x < 100 else f"{x:.0f}"


def _g(v: float) -> str:
    return f"{v:g}"


def _label(built: Assembled, pids: Iterable[str]) -> str:
    """"both wheels" for a left and a right part of one name, else the labels in a list."""
    labels = [built.parts[p].label for p in pids]
    stripped = [re.sub(r"^(Left|Right) ", "", s) for s in labels]
    if len(labels) == 2 and labels[0] != stripped[0] and stripped[0] == stripped[1]:
        return f"both {stripped[0][:1].lower() + stripped[0][1:]}s"
    return " and ".join(labels[:-1]) + (" and " if len(labels) > 1 else "") + labels[-1] if len(labels) > 1 else labels[0]


def _materials(built: Assembled, pid: str) -> str:
    return built.resolved.spec.part(pid).made_of or ""


def _pass_row(built: Assembled, cid: str) -> dict | None:
    return next((c for c in built.checks if c["id"] == cid), None)


# ------------------------------------------------------------------------------------------------ the rules
def _flat_torque(built: Assembled, row: dict) -> Rule:
    """The flat of a printed bore is too weak for the torque: a stronger material of the parts the check names, all together.
    The factor goes with the material's strength alone (the flat, the torque and the load factor stay), so a material that
    cannot reach the factor is not built."""
    bores = {b["part"]: b for b in row["numbers"]["bores"]}
    pids = [p for p in row["parts"] if p in bores]
    if not pids:
        return Rule(why_none="No part is named by this check.")
    r = Rule()
    cur = {p: MATERIALS.get(_materials(built, p)) or {} for p in pids}
    cands = []
    for mid, m in MATERIALS.items():
        s = strength_basis(m)[0]
        if not s or float(m.get("e_mpa") or 0) < MIN_E_MPA:
            continue
        if any(mid == _materials(built, p) for p in pids):
            continue
        # what the factor of every bore of the check would be (a part the check does not name already has enough)
        sf = min((b["safety_factor"] * float(s) / b["strength_mpa"] if b["part"] in pids else b["safety_factor"]) for b in bores.values())
        if sf >= FLAT_SF:
            cands.append((float(s), mid, m))
    for _, mid, m in sorted(cands):      # the least stronger one that is enough first: the smallest change
        was = " and ".join(dict.fromkeys(cur[p].get("name", "?") for p in pids))
        r.cands.append(Cand(f"material {mid}", [{"part": p, "material": mid} for p in pids], f"Make {_label(built, pids)} {SHORT.get(mid, m['name'])}",
                            f"Material: {was} → {m['name']}"))
    if not r.cands:
        r.why_none = ("No material FORGE has is strong enough for this flat. A metal hub or a clamping hub pinned or screwed to the part would be "
                      "needed, and FORGE has no such part to add.")
    return r


def _same_part(built: Assembled, pid: str) -> list[str]:
    """The parts that are the same part on the other side (a left and a right bracket): they change together."""
    spec = built.resolved.spec
    me = spec.part(pid)
    word = re.compile(r"^(Left|Right) ")
    base = word.sub("", built.parts[pid].label)
    return [p.id for p in spec.parts if p.id != pid and p.template and p.template == me.template and word.sub("", built.parts[p.id].label) == base]


def _source(built: Assembled, pid: str, param: str) -> tuple[str, str] | None:
    """The part and param that a number really is written in: itself, or the one a plain link makes it follow."""
    ref = f"{pid}.{param}"
    res = built.resolved
    for _ in range(4):
        link = res.driven.get(ref)
        if link is None:
            return tuple(ref.split(".", 1))        # type: ignore[return-value]
        m = re.fullmatch(r"\s*(\w+)\.(\w+)\s*", str(link["to"]))
        if not m:
            return None
        ref = f"{m[1]}.{m[2]}"
    return None


def _fasteners(built: Assembled, row: dict) -> Rule:
    """A screw's thread has less than its rule of thumb asks in the part it screws into: that part a little thicker (it may
    take a longer screw, which FORGE picks from ISO 4762 itself). Steps of half a millimetre; the first that works is offered."""
    weak = [j for j in built.joints if j.get("into") and j.get("ok") and j.get("notes") and not j.get("meets_minimum", True) and j.get("screw")]
    if not weak:
        return Rule(why_none="The remark is about a tapped hole in a bought part (a motor flange), which FORGE cannot make thicker.")
    r = Rule()
    into = list(dict.fromkeys(j["into"] for j in weak))
    sources = []
    for pid in into:
        for p in [pid, *_same_part(built, pid)]:
            if "thickness" not in built.resolved.values.get(p, {}):
                continue
            src = _source(built, p, "thickness")
            if src and src not in sources:
                sources.append(src)
    if not sources:
        return Rule(why_none="The part the screw threads into has no thickness FORGE can change here.")
    for step in (0.5, 1.0, 1.5, 2.0, 3.0):
        edits = [{"part": p, "param": k, "value": round(float(built.resolved.values[p][k]) + step, 4)} for p, k in sources]
        names = _label(built, dict.fromkeys(into))
        r.cands.append(Cand("thickness", edits, f"Make {names} {_g(step)} mm thicker",
                            "; ".join(f"Thickness of {built.parts[p].label}: {_g(built.resolved.values[p][k])} → {_g(built.resolved.values[p][k] + step)} mm" for p, k in sources)))
    return r


def _drive(built: Assembled, row: dict) -> Rule:
    """The output has less than 2 times the load: more teeth on the output gear, or fewer on the pinion (the ratio is what
    multiplies the motor's torque). The load stays as it was asked."""
    d, spec = built.duty or {}, built.resolved.spec
    if not d.get("margin") or spec.duty is None or getattr(spec.duty, "kind", "") != "gear_drive" or not d.get("load_ncm"):
        return Rule(why_none="This warning is not about the gear ratio.")
    z1, z2 = (int(built.resolved.values[p]["teeth"]) for p in (spec.duty.pinion, spec.duty.gear))
    need = 2.0 * z2 / z1 / d["margin"]          # ratio z2 / z1 that gives the margin asked: STEPPER_MARGIN in gears.py
    r = Rule()
    cands = []
    for extra in (0, 1):
        z = math.ceil(need * z1 - 1e-9) + extra
        if z > z2 and z <= 200:
            cands.append((z - z2, "gear", spec.duty.gear, z))
    for extra in (0, 1):
        z = math.floor(z2 / need + 1e-9) - extra
        if 6 <= z < z1:
            cands.append((z1 - z, "pinion", spec.duty.pinion, z))
    for _, kind, pid, z in sorted(cands):
        now = int(built.resolved.values[pid]["teeth"])
        label = built.parts[pid].label
        r.cands.append(Cand(f"teeth {kind}", [{"part": pid, "param": "teeth", "value": z}],
                            f"Give {label} {z} teeth instead of {now}", f"Teeth of {label}: {now} → {z}"))
    if not r.cands:
        r.why_none = "No number of teeth within the gears' limits gives the output twice the load, and the motor is a bought part."
    return r


def _shaft_stress(built: Assembled, row: dict) -> Rule:
    spec = built.resolved.spec
    pid = getattr(spec.duty, "output", None) if spec.duty else None
    if not pid:
        return Rule(why_none="The part is not named by this check.")
    cur = MATERIALS.get(_materials(built, pid)) or {}
    y0 = float(cur.get("yield_mpa") or cur.get("tensile_mpa") or 0)
    sf = (row.get("numbers") or {}).get("safety_factor")
    if not y0 or not sf:
        return Rule(why_none="No strength is on record for its material.")
    r = Rule()
    for mid, m in sorted(MATERIALS.items(), key=lambda kv: float(kv[1]["density"])):
        y = float(m.get("yield_mpa") or 0)
        if y > y0 and sf * y / y0 >= 2.0:
            r.cands.append(Cand(f"material {mid}", [{"part": pid, "material": mid}], f"Make {built.parts[pid].label} {SHORT.get(mid, m['name'])}",
                                f"Material: {cur.get('name', '?')} → {m['name']}"))
    if not r.cands:
        r.why_none = (f"Its material, {cur.get('name', '?')}, is already the strongest FORGE has, and its diameter follows the bearings it runs in: "
                      "FORGE has nothing stronger to offer.")
    return r


def _retention(built: Assembled, row: dict) -> Rule:
    return Rule(why_none="Only a stop or a clamping part would hold it: a collar or a set screw is a part to add to the machine, which is a design "
                         "decision and not one number to change, so FORGE does not offer it.")


RULES = {"flat_torque": _flat_torque, "fasteners": _fasteners, "drive": _drive, "shaft_stress": _shaft_stress, "retention": _retention}


# ------------------------------------------------------------------------------------------------ what a fix measures
def _measure(cid: str, built: Assembled) -> str | None:
    row = _pass_row(built, cid)
    if row is None:
        return None
    if cid in ("flat_torque", "shaft_stress"):
        return _n((row.get("numbers") or {}).get("safety_factor", 0.0))
    if cid == "drive":
        return _n((built.duty or {}).get("margin", 0.0))
    if cid == "fasteners":
        got = [j["engagement_d"] for j in built.joints if j.get("into") and j.get("screw") and j.get("engagement_d")]
        return f"{min(got):.2f}" if got else None
    return None


def _how(cid: str, before: str | None, after: str | None) -> str:
    if cid in ("flat_torque", "shaft_stress"):
        return f"safety factor {before} → {after}"
    if cid == "drive":
        return f"the output has {before} → {after} times the torque the load needs"
    if cid == "fasteners":
        return f"the shortest thread in a screw joint is {before} × d → {after} × d"
    return ""


class _Try:
    def __init__(self, built: Assembled, row: dict, request: str | None, budget: float):
        self.built, self.cid, self.request = built, row["id"], request or ""
        self.before = {c["id"]: c["status"] for c in built.checks}
        self.t0 = time.monotonic()
        self.end = self.t0 + budget
        self.said: list[dict] | None = None
        self.start = _measure(self.cid, built)
        self.built_n = 0

    def late(self) -> bool:
        return time.monotonic() >= self.end

    def prove(self, c: Cand) -> dict | str:
        ch = apply_change(self.built.resolved.spec, c.edits, check_for_change)
        self.built_n += 1
        if not ch.ok:
            return ch.errors[0]
        built = ch.result
        mine = _pass_row(built, self.cid)
        if mine is None:
            return "the check no longer judges it"
        if mine["status"] != "pass":
            return f"{mine['title']} still says {mine['status']}"
        bad = [x for x in built.checks if x["status"] == "fail"]
        if bad:
            return f"{bad[0]['title']}: {bad[0]['detail']}"
        now = {x["id"]: x["status"] for x in built.checks}
        for cid, was in self.before.items():
            if WORSE[now.get(cid, "unknown")] > WORSE[was] :
                return f"{next(x for x in built.checks if x['id'] == cid)['title'] if cid in now else cid} would get worse"
        for cid, st in now.items():
            if cid not in self.before and st != "pass":
                return f"a new check, {cid}, would say {st}"
        if self.request and asked.has_numbers(self.request):
            if self.said is None:
                self.said = asked.compare(self.request, self.built)
            for was, row in zip(self.said, asked.compare(self.request, built)):
                if was["status"] == asked.MATCH and row["status"] != asked.MATCH:
                    return f"your request says \"{row['quote']}\", and that would no longer be so"
        return {"built": built, "after": _measure(self.cid, built)}

    def choice(self, c: Cand, got: dict) -> dict:
        built = got["built"]
        n = len(built.checks)
        passed = sum(x["status"] == "pass" for x in built.checks)
        checks = f"all {n} checks pass" if passed == n and n > 1 else f"{passed} of {n} checks pass, none fails"
        mass = built.mass.get("made_g")
        was = self.built.mass.get("made_g")
        return {"edits": c.edits, "text": c.text, "number": c.number, "result": f"{_how(self.cid, self.start, got['after'])}; {checks}",
                "mass_g": [round(was, 1), round(mass, 1)] if mass is not None and was is not None else None}


def _short(why: str) -> str:
    why = re.sub(r"\s+", " ", why).strip()
    return why if len(why) <= 160 else why[:157].rstrip() + "…"


def search(built: Assembled, cid: str, request: str | None = None, budget: float = BUDGET_S) -> dict:
    row = _pass_row(built, cid)
    base = {"check": cid, "title": row["title"] if row else cid, "choices": [], "tried": [], "rebuilt": 0, "finished": True, "seconds": 0.0,
            "estimate": bool(row and row.get("basis") == "calculated")}
    if row is None or row["status"] != "warn":
        return base | {"headline": "This check does not warn, so there is nothing to fix.", "none": None}
    rule = RULES.get(cid)
    if rule is None:
        return base | {"headline": "FORGE has no change to offer for this warning.", "none": "It is a measurement of the design as drawn; nothing here is one number to change."}
    plan = rule(built, row)
    t = _Try(built, row, request, budget)
    found: list[tuple[Cand, dict]] = []
    levers: set[str] = set()
    cost = 0.0
    done = True
    for c in plan.cands:
        if len(found) >= CHOICES or c.lever in levers:
            continue
        if t.built_n >= MOST_BUILT or time.monotonic() + cost >= t.end:
            done = False
            break
        t0 = time.monotonic()
        got = t.prove(c)
        cost = max(cost, time.monotonic() - t0)
        if isinstance(got, dict):
            found.append((c, got))
            levers.add(c.lever)
        else:
            base["tried"].append({"text": c.text, "why": _short(got)})
    base["tried"] = base["tried"][:8]
    base["choices"] = [t.choice(c, g) for c, g in found]
    base["rebuilt"] = t.built_n
    base["finished"] = done
    base["seconds"] = round(time.monotonic() - t.t0, 1)
    n = len(base["choices"])
    if n:
        base["headline"] = "This one change clears it." if n == 1 else f"Any one of these {n} changes clears it."
        base["none"] = None
    elif not done:
        base["headline"] = "No change was proven to clear it in the time FORGE gives this."
        base["none"] = None
    else:
        base["headline"] = "FORGE found no change that clears it."
        base["none"] = plan.why_none or ("Each change it tried either left the warning, or made another check worse, or broke something the machine "
                                         "was asked to do.")
    return base


def fix_view(raw: Any, cid: str, request: str | None = None, budget: float = BUDGET_S) -> dict:
    """The worker's job for POST /api/systems/warnings/fix."""
    from .view import _assemble

    t0 = time.monotonic()
    built = _assemble(raw)
    return search(built, cid, request, budget - (time.monotonic() - t0))
