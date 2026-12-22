"""“Meet the requirements”: change a design until forge/requirements.py says it meets them, or say
which requirement it can't meet and why.

Deterministic engineering code, no AI: a fixed order of steps made of what FORGE has already
(parameter limits, the design review's fixes, the sizing search with finite elements).

    1. required parameters and material        set
    2. overall size                            the dimension that sets an over- or undersized side moves to the limit
    3. failed checks, warnings                 forge/review.py's fixes that need no decision
    4. load                                    fea.optimize on the part type's sizing dimension, if the part does not hold the
                                               load, or holds it and is too heavy
    5. mass                                    thinner dimensions; under a load, the variants in VARIANTS, each sized again
    6. what steps 4 and 5 disturbed            steps 2 and 3 again

A step changes nothing that is met already, and never a parameter outside the limits required of it.
The verdict is the checker's on the final part (`requirements.evaluate`, fine-mesh FEA included),
never this module's own."""
from __future__ import annotations

import json
import re
import time
from typing import Any, Callable

from . import requirements as reqs
from .engine import DesignError
from .materials import MATERIALS
from .spec import resolve
from .templates import TEMPLATES

BUDGET_S = 420.0  # no new finite-element search starts after this
# dimensions that may get thinner to save mass when no load is required, per part type
MASS_DIMS = {"bracket": ("thickness", "gusset_thickness"), "mounting_plate": ("thickness",), "enclosure": ("wall", "floor", "lid_thickness"),
             "bearing_housing": ("base_thickness", "wall"), "wheel": ("web_thickness", "rim_thickness"), "custom": ("height",),
             "spur_gear": ("hub_length",)}
# what sets a part's overall size (fillets, holes and clearances do not)
_ENVELOPE = re.compile(r"^(?:length|width|height|diameter|base_length|upright_height|flange_[abc]|flange_size|face_width|thickness|wall)$")


class Cancelled(BaseException):
    """The user stopped it. Not an Exception, so that it also ends a running sizing search, which
    ignores errors of whoever listens to its progress."""


def _bracket_variants(p: dict) -> list[tuple[str, dict]]:
    g = {"gusset": True, "gusset_thickness": 3.0, "gusset_size": round(0.5 * min(p["base_length"], p["upright_height"]), 1)}
    out = [] if p.get("gusset") else [("a 3 mm gusset", g)]
    for k in (0.75, 0.55):
        w = {"width": round(p["width"] * k, 1)}
        out.append((f"width {w['width']:g} mm", w))
        if not p.get("gusset"):
            out.append((f"a 3 mm gusset and width {w['width']:g} mm", {**g, **w}))
    return out


# other shapes to try, each sized again for the load, when the lightest part that holds is too heavy
VARIANTS: dict[str, Callable[[dict], list[tuple[str, dict]]]] = {
    "bracket": _bracket_variants,
    "enclosure": lambda p: [("a thinner floor and lid", {"floor": 1.2, "lid_thickness": 1.2})],
}


def _with(spec: dict, params: dict) -> dict:
    out = json.loads(json.dumps(spec))
    out["params"].update(params)
    return out


def _allowed(req: dict, params: dict, name: str) -> bool:
    """Does `params[name]` satisfy what is required of that parameter?"""
    rng = (req.get("params") or {}).get(name)
    if rng is None:
        return True
    return reqs._equals(params[name], rng["equals"]) if "equals" in rng else reqs._within(float(params[name]), rng)


class _Solver:
    def __init__(self, spec: dict, req: dict, emit: Callable[[dict], None], cancelled: Callable[[], bool], budget_s: float) -> None:
        self.start = self.cur = spec
        self.req, self._emit, self._cancelled = req, emit, cancelled
        self.deadline = time.monotonic() + budget_s
        self.tpl = TEMPLATES[spec["template"]]
        self.steps: list[dict] = []
        self.why: list[str] = []  # what stands in the way of a requirement that is not met
        self._static: dict[str, dict] = {}
        self.failing0 = self.failing(spec)

    # ---- measuring
    def tick(self) -> None:
        if self._cancelled():
            raise Cancelled()

    def static(self, spec: dict) -> dict:
        """The checker's rows that need no FEA, and the state of FORGE's own checks."""
        self.tick()
        key = json.dumps(spec, sort_keys=True)
        if key not in self._static:
            from .engine import build_design

            b = build_design(spec)
            checks = {c["id"]: c["status"] for c in b["analysis"]["checks"]}
            rows = {r["requirement"]: r for r in reqs.evaluate(spec, self.req, False, False)["results"]}
            self._static[key] = {"rows": rows, "checks": checks, "mass": float(b["analysis"]["totals"]["mass_g"])}
        return self._static[key]

    def failing(self, spec: dict) -> set[str]:
        return {k for k, v in self.static(spec)["checks"].items() if v == "fail"}

    def mass(self, spec: dict) -> float:
        return self.static(spec)["mass"]

    def unmet(self, spec: dict, *prefixes: str) -> set[str]:
        return {k for k, r in self.static(spec)["rows"].items() if not r["passed"] and (not prefixes or k.startswith(prefixes))}

    def legal(self, spec: dict) -> dict | None:
        """The canonical spec if the part type allows it and it keeps every required parameter."""
        rd = resolve(spec)
        if not rd.ok:
            return None
        c = rd.canonical()
        return c if all(_allowed(self.req, c["params"], n) for n in (self.req.get("params") or {})) else None

    def harmless(self, new: dict, old: dict, ignore: tuple[str, ...] = ()) -> bool:
        """Nothing that was met, and no check of the part that did not fail, is lost."""
        lost = {k for k in self.unmet(new) - self.unmet(old) if not k.startswith(ignore)} if ignore else self.unmet(new) - self.unmet(old)
        return not lost and not (self.failing(new) - self.failing(old))

    # ---- reporting
    def step(self, title: str, new: dict | None, detail: str = "") -> None:
        from .ai import diff_specs

        s = {"type": "step", "title": title, "detail": detail, "changes": diff_specs(self.cur, new) if new else [], "changed": bool(new)}
        if new:
            self.cur = new
        self.steps.append(s)
        self._emit(s)

    def working(self, text: str) -> None:
        self.tick()
        self._emit({"type": "working", "text": text})

    # ---- steps
    def set_required(self) -> None:
        want: dict[str, Any] = {}
        for name, rng in (self.req.get("params") or {}).items():
            v = self.cur["params"].get(name)
            if name not in self.cur["params"] or _allowed(self.req, self.cur["params"], name):
                continue
            want[name] = rng["equals"] if "equals" in rng else (rng["min"] if rng.get("min") is not None and v < rng["min"] else rng["max"])
        if want:
            rd = resolve(_with(self.cur, want))
            if rd.ok:
                self.step("Set the required dimensions", rd.canonical())
            else:
                self.why.append("The required parameters don't fit the rest of the part: " + "; ".join(rd.errors))
        mat = self.req.get("material")
        if mat and self.cur["material"] != mat:
            self.step(f"Material set to {MATERIALS[mat]['name']}", resolve({**self.cur, "material": mat}).canonical())

    def _excess(self, spec: dict) -> tuple[float, float]:
        """(millimetres outside the size limits, signed change the worst side needs)."""
        size = self.static(spec)["rows"]
        total, worst = 0.0, 0.0
        for k, sign in (("max_size_mm", 1), ("min_size_mm", -1)):
            if k in size:
                for s, lim in zip(size[k]["value"], size[k]["limit"]):
                    d = sign * (s - lim)
                    if d > 1e-6:
                        total += d
                        worst = -sign * d if d > abs(worst) else worst
        return total, worst

    def fit_size(self) -> None:
        if not self.unmet(self.cur, "max_size_mm", "min_size_mm"):
            return
        from .fea import SIZING

        new = self.cur
        names = [p.name for p in self.tpl.params if p.kind == "float" and _ENVELOPE.match(p.name)]
        names.sort(key=lambda n: n == SIZING.get(self.cur["template"]))  # the strength-giving dimension last
        for _ in range(8):
            total, delta = self._excess(new)
            if total <= 1e-6:
                break
            best = None
            for n in names:
                cand = self.legal(_with(new, {n: round(new["params"][n] + delta, 4)}))
                if cand is None:
                    continue
                try:
                    left = self._excess(cand)[0]
                except DesignError:
                    continue
                if left < total - 1e-6 and (best is None or left < best[0] - 1e-6) and self.harmless(cand, new, ("max_mass_g", "min_mass_g", "max_size", "min_size")):
                    best = (left, cand)
            if best is None:
                break
            new = best[1]
        if new is not self.cur:
            self.step("Moved the outer dimensions to the size limit", new)
        if self.unmet(self.cur, "max_size_mm", "min_size_mm"):
            self.why.append("The overall size can't be brought within its limits by changing one dimension at a time without breaking "
                            "the part's own rules (holes need room, for example).")

    def fix_checks(self, title: str = "Design review") -> None:
        from . import review

        st = self.static(self.cur)["checks"]
        ids = {c for c in self.req.get("checks_pass") or [] if st.get(c) in ("warn", "fail")}
        ids |= self.failing(self.cur) - self.failing0  # a step before this one broke it
        if self.req.get("no_warnings"):
            ids |= {k for k, v in st.items() if v in ("warn", "fail")}
        elif self.req.get("no_failed_checks"):
            ids |= self.failing(self.cur)
        if not ids:
            return
        self.working("Fixing checks")
        out = review.run(self.cur, sorted(ids))
        new = self.legal(out["spec"]) if out["applied"] else None
        if new is not None and self.harmless(new, self.cur, ("max_mass_g", "min_mass_g")):
            self.step(title, new, "; ".join(f"{s['title']}: {s['text']}" for s in out["steps"]))
        now = self.static(self.cur)["checks"]
        left = [c for c in sorted(ids) if now.get(c) == "fail" or (now.get(c) == "warn" and (
            self.req.get("no_warnings") or c in (self.req.get("checks_pass") or [])))]
        if left:
            self.why.append("No automatic fix for: " + ", ".join(left) + " (see the Checks tab).")

    def _size_for_load(self, spec: dict, what: str) -> dict:
        """The lightest value of the sizing dimension that holds the load, within what is required of it."""
        from . import fea

        ld = self.req["load"]
        force = float(ld["force_n"]) if ld.get("force_n") is not None else float(ld["load_kg"]) * reqs.G
        n = [0]

        def relay(ev: dict) -> None:
            self.tick()
            if ev.get("type") == "eval":
                n[0] += 1
                sf = f": safety factor {ev['sf']:.2f}, {ev['mass_g']:.1f} g" if ev.get("valid") else ""
                self._emit({"type": "working", "text": f"{what}, finite-element run {n[0]}: {ev['value']:g} mm{sf}"})

        self.working(f"{what}: searching by finite elements")
        r = fea.optimize(spec, force, max(1.0, float(ld.get("min_safety_factor") or 1.0)), None, None, ld.get("max_deflection_mm"), relay)
        self.tick()
        name, new = r["param"], resolve(r["spec"]).canonical()
        rng = (self.req.get("params") or {}).get(name)
        if rng and not _allowed(self.req, new["params"], name):
            need, hi = new["params"][name], rng.get("equals", rng.get("max"))
            lo = rng.get("equals", rng.get("min"))
            if hi is not None and need > hi:
                raise DesignError(f"The load needs {r['label'].lower()} {need:g} {r['unit']}, but {hi:g} {r['unit']} is required.")
            new = resolve(_with(new, {name: lo})).canonical()  # thicker than the load needs: it holds
        return new

    def _lighter_under_load(self, ld: dict) -> None:
        """A part type the sizing search doesn't cover, too heavy: thinner, if it then still holds the load."""
        before = self.cur
        self.meet_mass(under_load=True)
        if self.cur is before:
            return
        self.working("Checking strength on the fine mesh")
        if not all(r["passed"] for r in reqs.load_rows(self.cur, ld)["rows"]):
            thin = self.mass(self.cur)
            self.step("Put the thicknesses back", before, f"At {thin:.2f} g it no longer holds the load")
            self.why.append(f"Thinned to {thin:.1f} g, the part no longer holds the load, so its thicknesses were put back.")

    def carry_load(self) -> None:
        from .fea import SIZING

        ld = self.req.get("load")
        if not ld:
            return
        too_heavy = "max_mass_g" in self.unmet(self.cur)
        if not too_heavy:
            self.working("Checking strength on the fine mesh")
            if all(r["passed"] for r in reqs.load_rows(self.cur, ld)["rows"]):
                return
        base = self.cur
        limit = self.req.get("max_mass_g")
        if base["template"] not in SIZING and too_heavy:
            self._lighter_under_load(ld)
            return
        best, label, problem = None, "", ""
        try:
            best = self._size_for_load(base, "Sizing for the load")
        except DesignError as e:
            problem = str(e)
        late = False
        tried = 0
        if (best is None or (limit and not reqs._le(self.mass(best), limit))) and (limit or best is None):
            for name, params in VARIANTS.get(base["template"], lambda p: [])(base["params"]):
                v = self.legal(_with(base, params))
                if v is None or not self.harmless(v, base, ("max_mass_g",)):
                    continue
                if time.monotonic() > self.deadline:
                    late = True
                    break
                tried += 1
                try:
                    v = self._size_for_load(v, f"Trying {name}")
                except DesignError:
                    continue
                if best is None or self.mass(v) < self.mass(best):
                    best, label = v, name
                if limit is None or reqs._le(self.mass(best), limit):
                    break
        if best is None:
            self.why.append(problem)
            return
        m = self.mass(best)
        if best != base:
            self.step("Sized for the load" + (f" with {label}" if label else ""), best, f"{m:.2f} g")
        if limit and not reqs._le(m, limit):
            self.why.append(f"{limit:g} g and the load can't both be met by the changes FORGE can make here: the lightest part it found "
                            f"that holds the load is {m:.1f} g" + (f" ({tried} other shape{'s' if tried != 1 else ''} tried)" if tried else "")
                            + (", and the time limit was reached before every shape was tried" if late else "") + ".")

    def meet_mass(self, under_load: bool = False) -> None:
        """Without a load, a thinner (or thicker) dimension brings the mass within its limits."""
        for key, up in (("max_mass_g", False), ("min_mass_g", True)):
            if key not in self.unmet(self.cur) or (self.req.get("load") and not up and not under_load):
                continue
            limit, new = float(self.req[key]), self.cur

            def met(s: dict) -> bool:
                return reqs._le(limit, self.mass(s)) if up else reqs._le(self.mass(s), limit)

            for n in MASS_DIMS.get(self.cur["template"], ()):
                if n not in new["params"] or met(new):
                    continue
                prm, x0 = self.tpl.param(n), float(new["params"][n])
                end = float(prm.max or 4 * x0) if up else float(prm.min or 0.1)

                def at(x: float, base: dict = new, n: str = n) -> dict | None:
                    c = self.legal(_with(base, {n: round(x, 2)}))
                    try:
                        return c if c and self.harmless(c, base, ("max_mass_g", "min_mass_g")) else None
                    except DesignError:
                        return None

                good, a, b, got = new, x0, min(end, 8 * x0) if up else end, None
                for _ in range(12):  # the smallest change that meets the limit, or the largest one allowed
                    mid = (a + b) / 2
                    c = at(mid)
                    if c is None:
                        b = mid
                    elif met(c):
                        got, b = c, mid
                    else:
                        good, a = c, mid
                    if abs(b - a) < 0.02:
                        break
                new = got or good
            if new is not self.cur and self.mass(new) != self.mass(self.cur):
                self.step("Thicker, to reach the mass" if up else "Thinner, to save mass", new, f"{self.mass(new):.2f} g")
            if not met(self.cur):
                self.why.append(f"The {'heaviest' if up else 'lightest'} this part gets by changing its thicknesses is {self.mass(self.cur):.1f} g; "
                                f"{limit:g} g is required.")


def solve(spec: dict, requirements: dict, budget_s: float = BUDGET_S, on_event: Callable[[dict], None] | None = None,
          cancel: Callable[[], bool] | None = None) -> dict:
    """{passed, spec, changed, changes, steps, why, verdict}. `verdict` is `requirements.evaluate` on
    the final part; `passed` is its answer. Raises DesignError when the requirements can't be checked.
    An analysis of the same design, supports and load is run once however often the steps ask for it
    (`fea.search_scope`), and the steps' analyses use the strong preconditioner: the same
    residual tests, figures that differ from the plain solver's at about the ninth digit (see `fea.search_scope`),
    in much less time."""
    from . import fea

    with fea.search_scope():
        return _solve(spec, requirements, budget_s, on_event, cancel)


def _solve(spec: dict, requirements: dict, budget_s: float, on_event: Callable[[dict], None] | None,
           cancel: Callable[[], bool] | None) -> dict:
    """{passed, spec, changed, changes, steps, why, verdict}. `verdict` is `requirements.evaluate` on
    the final part; `passed` is its answer. Raises DesignError when the requirements can't be checked."""
    from .ai import diff_specs

    def emit(ev: dict) -> None:
        if on_event is not None:
            try:
                on_event(ev)
            except Exception:  # noqa: BLE001: a lost progress message must not fail the solve
                pass

    canon, req = reqs.check_static(spec, requirements)
    t0 = time.monotonic()
    s = _Solver(canon, req, emit, cancel or (lambda: False), budget_s)
    if req.get("part_type") and req["part_type"] != canon["template"]:
        s.why.append(f"The part is a {s.tpl.name}; a {TEMPLATES[req['part_type']].name} is required. Make a new design for that.")
    else:
        s.set_required()
        s.fit_size()
        s.fix_checks()
        s.carry_load()
        s.meet_mass()
        s.fit_size()
        s.fix_checks("Design review again")
        for k in s.unmet(s.cur, "derived."):
            s.why.append(f"{k.split('.', 1)[1]} follows from several parameters at once; the solver doesn't change it.")
    s.working("Final check of every requirement")
    verdict = reqs.evaluate(s.cur, req, True, False)
    if verdict["passed"]:
        s.why = []
    return {"passed": verdict["passed"], "spec": s.cur, "changed": s.cur != canon, "changes": diff_specs(canon, s.cur),
            "steps": s.steps, "why": list(dict.fromkeys(w for w in s.why if w)), "verdict": verdict,
            "seconds": round(time.monotonic() - t0, 1)}
