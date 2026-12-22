"""Design review: turn a failed or warning engineering check into a concrete, verified fix.

Every build already runs engineering checks (wall thickness, hole edge distances, print
orientation, …). This module acts on them. For a check that a parameter change can resolve it

  1. finds the smallest change to one parameter that makes the check pass, using the template's
     own check function as the oracle (so the remedy can never disagree with the check);
  2. applies it, rebuilds the part with the CAD kernel and re-runs *every* check, measured ones
     included, and reports before → after;
  3. keeps the design as it was when a fix does not make its check pass on the rebuilt part.

Nothing here is AI: the remedies are a table of engineering rules (which dimension cures which
check) and a deterministic search. A fix that changes how the part fits other parts (a bore, a
tooth count, the outside size) is offered but never applied by "fix all": it needs a decision.
"""
from __future__ import annotations

import copy
import math
import re
import time
from dataclasses import dataclass, replace
from typing import Any, Callable

from .spec import resolve
from .templates import TEMPLATES

RANK = {"pass": 0, "info": 0, "warn": 1, "fail": 2}
# ISO 54 modules (series I, and the common small ones below 1 mm)
ISO54 = (0.3, 0.4, 0.5, 0.6, 0.8, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0)
# Checks measured on the built solid or its mesh (engine.analyse): a fix for one of these is only
# known to work after a rebuild.
MEASURED = ("wall_raycast", "min_radius", "orientation", "mesh", "interference", "mates")
MAX_STEPS = 12          # fixes in one "fix all"
MEASURED_BUDGET_S = 60  # stop trying further measured remedies after this long


@dataclass(frozen=True)
class Move:
    """One way to cure a check: change `param`. With `to` the value is given (a number, an enum
    option, on/off, or a function of the parameters); without it the smallest change that makes
    the check pass is searched on a grid of `step` (0.1 mm, 1 for counts and degrees), or among
    `series` when the parameter only takes standard values."""
    param: str
    to: Any = None
    series: tuple[float, ...] = ()
    step: float | None = None
    # the change alters how the part fits others (a bore, a tooth count, the outside size):
    # offered with its numbers, never applied by "fix all"
    ask: bool = False
    why: str = ""
    # measured remedies without `to`: which way to move the parameter (+1 up, -1 down) while the
    # part is rebuilt and re-measured until the check passes
    dir: int = 0
    # the change in words, when "from → to" would mislead (a 0 that means "automatic")
    say: str = ""
    # other parameters that must move with this one: (parameters, new value) → {name: value}
    also: Callable[[dict, Any], dict] | None = None
    # a condition the changed parameters must meet for this move to be offered
    keep: Callable[[dict], bool] | None = None
    # the check only exists while it is failing (or belongs to a feature this move switches
    # off): its disappearing counts as cured
    gone: bool = False
    # parameters → {name: size} that other parts are made to fit. A change that moves one of them is
    # the user's decision, and the option says from what to what
    fits: Callable[[dict], dict[str, float]] | None = None


M = Move

STANDOFF_WEB = 1.2  # mm left between a standoff's blind holes: what the measured-wall check asks for


def _standoff_holes(p: dict) -> int:
    return {"spacer": 0, "female_female": 2}.get(p["kind"], 1)


def _standoff_web(p: dict) -> float:
    """Solid left along the axis once the blind holes are drilled (through holes leave no web to judge)."""
    n = _standoff_holes(p)
    return p["length"] - n * p["thread_depth"] if n else math.inf


def _standoff_length(p: dict, depth: float) -> dict:
    need = math.ceil((_standoff_holes(p) * depth + STANDOFF_WEB) * 10 - 1e-9) / 10
    return {"length": round(need, 4)} if need > p["length"] else {}


def _housing_fits(p: dict) -> dict[str, float]:
    """Where a bearing housing holds its shaft and is bolted down."""
    g = TEMPLATES["bearing_housing"]._g(p)
    return {"pillow_block": lambda: {"shaft height": g["ch"], "bolt spacing": g["span"]},
            "flange_round": lambda: {"bolt circle Ø": g["pcd"]},
            "flange_square": lambda: {"bolt spacing": 2 * g["bolt_off"]}}[p["style"]]()


# template id → check id → moves, the recommended one first
REMEDIES: dict[str, dict[str, list[Move]]] = {
    "wheel": {
        "hub_wall": [M("hub_diameter", why="a larger hub leaves more wall around the bore"),
                     M("bore_diameter", ask=True, why="a smaller bore, if the shaft allows it")],
        "rim_wall": [M("rim_thickness", why="a thicker rim leaves more under the grooves"),
                     M("traction_groove_depth", why="shallower traction grooves"),
                     M("tire_groove_depth", ask=True, why="a shallower tire groove (the tire sits higher)")],
        "web": [M("web_thickness")],
        "shoulder": [M("tire_groove_width", ask=True, why="a narrower groove (for a narrower tire)"),
                     M("width", ask=True, why="a wider wheel around the same groove")],
        "hole_edge": [M("mounting_hole_pcd", ask=True, why="holes on a larger circle, away from the bore"),
                      M("mounting_hole_diameter", ask=True, why="smaller holes")],
    },
    "bracket": {
        "thickness": [M("thickness")],
        "edge_dist": [M("width", ask=True, why="a wider bracket around the same holes"),
                      M("hole_diameter", ask=True, why="smaller holes")],
        "bend": [M("bend_radius", why="a larger inside radius spreads the corner stress")],
        "gusset_access": [M("gusset_size", ask=True, why="a smaller gusset that ends before the first hole"),
                          M("gusset", to=False, ask=True, gone=True, why="no gusset over the holes")],
    },
    "enclosure": {
        "wall": [M("wall")],
        "floor": [M("floor")],
        "boss": [M("boss_diameter", why="a wider boss around the same pilot hole"),
                 M("corner_radius", ask=True, why="a less rounded corner leaves material around the screw holes"),
                 M("screw_hole_diameter", ask=True, why="a smaller pilot hole (for a smaller screw)")],
        "fit": [M("fit_clearance", step=0.05)],
    },
    "mounting_plate": {
        "thickness": [M("thickness")],
        "edge": [M("corner_hole_inset", ask=True, why="corner holes further from the edge"),
                 M("corner_radius", ask=True, why="a less rounded corner leaves material around the holes"),
                 M("grid_spacing_x", ask=True, why="a tighter hole grid"), M("grid_spacing_y", ask=True, why="a tighter hole grid"),
                 M("circle_pcd", ask=True, why="a smaller bolt circle"),
                 M("length", ask=True, why="a longer plate"), M("width", ask=True, why="a wider plate")],
    },
    "spur_gear": {
        "tooth": [M("module", series=ISO54, ask=True, why="the next standard module with a printable tooth (the gear grows with it)")],
        "rim": [M("teeth", ask=True, why="more teeth put the root circle further from the bore"),
                M("bore_diameter", ask=True, why="a smaller bore, if the shaft allows it")],
        "hex_bore": [M("hub_diameter", why="a larger hub around the same bore"),
                     M("lightening_hole_diameter", why="smaller lightening holes"),
                     M("bore_diameter", ask=True, why="a smaller bore, if the shaft allows it")],
    },
    "gear_pair": {
        "hex_bore": [M("pinion_bore", ask=True, why="a smaller bore, if the shaft allows it"),
                     M("gear_bore", ask=True, why="a smaller bore, if the shaft allows it")],
        "contact_ratio": [M("pinion_teeth", ask=True, why="more pinion teeth share the load (the ratio changes)"),
                          M("pressure_angle", ask=True, step=0.5, why="a lower pressure angle lengthens the line of action")],
        "tooth": [M("module", series=ISO54, ask=True, why="the next standard module with a printable tooth (the pair grows with it)")],
    },
    "shaft_coupler": {
        "wall_a": [M("outer_diameter", why="a larger body around the same bores"),
                   M("bore_a_diameter", ask=True, why="a smaller bore, if the shaft allows it")],
        "wall_b": [M("outer_diameter", why="a larger body around the same bores"),
                   M("bore_b_diameter", ask=True, why="a smaller bore, if the shaft allows it")],
    },
    "timing_pulley": {
        "teeth": [M("teeth", ask=True, why="the belt maker's minimum (the pulley grows with it)")],
        "root_wall": [M("teeth", ask=True, why="a larger pulley around the same bore"),
                      M("bore_diameter", ask=True, why="a smaller bore, if the shaft allows it")],
        "land": [M("teeth", ask=True, why="a larger pulley has slightly wider lands")],
        "hub_wall": [M("hub_diameter", why="a larger hub around the same bore")],
        "flange": [M("flange_height", gone=True, why="1 mm of flange keeps the belt on")],
    },
    "belt_drive": {
        "teeth_mesh": [M("centre_distance", ask=True, why="pulleys further apart wrap the small one more"),
                       M("driver_teeth", ask=True, why="a larger small pulley"), M("driven_teeth", ask=True, why="a larger small pulley")],
        "small": [M("driver_teeth", ask=True, why="the belt maker's minimum (the ratio changes)"),
                  M("driven_teeth", ask=True, why="the belt maker's minimum (the ratio changes)")],
    },
    "bearing_housing": {
        "wall": [M("wall", fits=_housing_fits, why="a thicker wall around the bearing")],
        "lip": [M("lip_thickness", to=1.5, why="a 1.5 mm lip behind the outer race keeps the bearing in")],
    },
    "motor_mount": {
        "screw": [M("screw_length", to=0.0, say="Motor screw length: the ISO 4762 length that fits this plate",
                    why="the standard screw whose thread engagement is between 1 × d and the tapped depth"),
                  M("screw_length", step=1.0), M("plate_thickness", ask=True, step=0.5)],
        "shaft_seat": [M("coupler_length", why="a longer coupler seats each shaft deeper"),
                       M("shaft_gap", why="a smaller gap between the shaft ends")],
    },
    "sheet_metal_bracket": {
        "bend_radius": [M("bend_radius", why="an inside radius this material bends to without cracking")],
        "flange_base": [M("flange_a", ask=True, why="a longer flange for the press brake to grip")],
        "flange_upright": [M("flange_b", ask=True, why="a longer flange for the press brake to grip")],
        "flange_middle": [M("flange_b", ask=True, why="a longer flange for the press brake to grip")],
        "flange_end": [M("flange_c", ask=True, why="a longer flange for the press brake to grip")],
        "hole_bend_base": [M("hole_edge", ask=True, why="holes nearer the free edge, away from the bend"),
                           M("flange_a", ask=True, why="a longer flange")],
        "hole_bend_upright": [M("hole_edge", ask=True, why="holes nearer the free edge, away from the bend"),
                              M("flange_b", ask=True, why="a longer flange")],
        "hole_bend_middle": [M("flange_b", ask=True, why="a longer middle flange"),
                             M("hole_diameter", ask=True, why="smaller holes")],
        "hole_bend_end": [M("hole_edge", ask=True, why="holes nearer the free edge, away from the bend"),
                          M("flange_c", ask=True, why="a longer flange")],
    },
    "snap_fit": {
        "root_fillet": [M("root_fillet", why="a fillet of half the beam thickness at the root")],
        "snap_strain": [M("length", ask=True, why="a longer beam bends less sharply (the catch moves with it)"),
                        M("undercut", ask=True, why="a shallower hook (it holds less)"),
                        M("thickness", ask=True, why="a thinner beam (it holds less)")],
    },
    "hinge": {
        "knuckle_bearing": [M("length", ask=True, step=1.0, why="a longer hinge spreads the pin's load over more knuckle"),
                            M("pin_diameter", ask=True, why="a thinner pin (it shears at a lower load, before the knuckles give way)")],
    },
    "standoff": {
        "wall": [M("across", why="a wider body around the same hole")],
        "slender": [M("across", why="a wider body"), M("length", ask=True, why="a shorter standoff")],
        "pitch": [M("threads", to="pilot", gone=True, why="pilot holes for a tap or heat-set insert instead of printed threads")],
        # deeper holes; the body grows with them only when that is needed to keep a web between
        # two blind holes (a longer standoff changes the spacing it gives, so that one is a decision)
        "engagement": [M("thread_depth", keep=lambda p: _standoff_web(p) >= STANDOFF_WEB,
                         why="1.5 × the screw diameter of thread"),
                       M("thread_depth", also=_standoff_length, ask=True,
                         why="1.5 × the screw diameter of thread, and a body long enough to keep a web between the holes")],
    },
    "custom": {
        "height": [M("height")],
        "tube": [M("inner_diameter", ask=True, why="a smaller hole through the tube"),
                 M("diameter", ask=True, why="a larger outside diameter")],
        # a shell feature's own wall; `{i}` is the feature's number
        "shell_{i}": [M("features.{i}.thickness")],
    },
}

# Remedies for measured checks: known to work only after the rebuild confirms it.
MEASURED_REMEDIES: dict[str, dict[str, list[Move]]] = {
    "wheel": {"orientation": [M("web_position", to="flush",
                                why="a web flush with one face lies on the print bed instead of hanging in mid-air")]},
    "timing_pulley": {"orientation": [M("flanges", to=False, ask=True,
                                        why="without flanges nothing overhangs (the belt then needs another guide)")]},
    # the web left between the two blind bores / holes: a slightly longer body thickens it
    "shaft_coupler": {"wall_raycast": [M("length", dir=1, why="a longer body leaves a thicker web between the two bores")]},
    "standoff": {"wall_raycast": [M("length", dir=1, ask=True,
                                    why="a longer body leaves a thicker web between the two holes (it changes the spacing it gives)")]},
}

# Why a check has no automatic fix (template id or "*" → check id → reason).
NO_FIX: dict[str, dict[str, str]] = {
    "*": {
        "mesh": "This is about the display and STL mesh, not the design: the STEP export is the exact solid.",
        "interference": "Overlapping parts need a design decision; the overlaps are drawn in red in the viewport.",
        "mates": "A mate that doesn't hold needs a design decision; see the Assembly section above.",
        "wall_raycast": "No single dimension is known to set this wall. Show the thinnest spots with the shield "
                        "button in the viewport, then change the dimension there.",
        "orientation": "No dimension change is known to remove this overhang: print it with supports, or split the part.",
        "min_radius": "The smallest round feature (a hole, a pin or a fillet radius) is a size you chose. A hole this "
                      "small prints undersized: drill or ream it after printing, or make it Ø2 mm or more.",
    },
    "spur_gear": {
        "wall_raycast": "On a gear the thinnest measured wall is a tooth tip or, on a helical gear, the acute edge where "
                        "a flank meets the end face (see the tooth checks). A larger module thickens the teeth.",
    },
    "gear_pair": {
        "wall_raycast": "On a gear the thinnest measured wall is a tooth tip or, on a helical gear, the acute edge where "
                        "a flank meets the end face (see the tooth checks). A larger module thickens the teeth.",
    },
    "bracket": {
        "bend": "A larger inside radius does not fit between the bend and the holes of this bracket: lengthen the "
                "legs or use fewer holes, then ask again.",
    },
    "sheet_metal_bracket": {
        "wall_raycast": "This is a 3D-printing limit. A sheet-metal part's wall is its sheet thickness, which you chose.",
        "bend_radius": "The radius this material needs does not fit this bracket's flanges and holes: lengthen the "
                       "flanges or move the holes, then ask again.",
    },
    "mounting_plate": {
        "edge": "No single dimension cures this: more than one hole sits too close to an edge. Move the holes in, "
                "or make the plate larger.",
    },
    "threaded_fastener": {
        "pitch": "The pitch belongs to the thread size you chose. Print it in resin or SLS, or cut it with a tap or die.",
        "engagement": "A standard nut's height is fixed by its size; use two nuts or a longer threaded part for more engagement.",
    },
    "timing_pulley": {
        "land": "The land is set by the belt profile, not by a dimension here: print small-pitch pulleys with a "
                "0.25 mm nozzle, or in resin or SLS.",
        "wall_raycast": "The thin walls are the lands between belt grooves, set by the belt profile: print with a "
                        "0.25 mm nozzle, or in resin or SLS.",
    },
    "belt_drive": {
        "wall_raycast": "The thin walls are the lands between belt grooves, set by the belt profile: print with a "
                        "0.25 mm nozzle, or in resin or SLS.",
    },
    "snap_fit": {
        "wall_raycast": "The hook tapers to an edge by design, and the ray-cast reads that taper as a thin wall. "
                        "The beam itself is the thickness you set.",
    },
    "custom": {
        "thread": "The pitch belongs to the thread size you chose: use a heat-set insert or tap the hole after printing.",
        "pattern": "The spacing of a pattern is yours to choose: move the instances further apart.",
    },
}


# ----------------------------------------------------------------------------- spec access
def _get(spec: dict, path: str) -> Any:
    if path.startswith("features."):
        _, i, key = path.split(".")
        return spec["features"][int(i) - 1].get(key)
    return spec["params"].get(path)


def _with(spec: dict, updates: dict[str, Any]) -> dict:
    """A copy of `spec` with parameters (or `features.<n>.<key>` fields) replaced."""
    out = copy.deepcopy(spec)
    for path, v in updates.items():
        if path.startswith("features."):
            _, i, key = path.split(".")
            out["features"][int(i) - 1][key] = v
        else:
            out["params"][path] = v
    return out


def _meta(tpl, path: str) -> dict:
    """Label, unit, kind and limits of a parameter or feature field."""
    if path.startswith("features."):
        _, i, key = path.split(".")
        return {"label": f"Feature {i} {key}", "unit": "mm", "kind": "float", "min": 0.1, "max": 1000.0}
    p = tpl.param(path)
    return {"label": p.label, "unit": p.unit, "kind": p.kind, "min": p.min, "max": p.max}


def evaluate(spec: dict) -> dict[str, dict] | None:
    """The parametric checks of a spec (id → check), or None when the spec is not a valid design.
    This is the oracle of the search: the template's own check code, no copy of its thresholds."""
    try:
        rd = resolve(spec)
        if not rd.ok:
            return None
        tpl = rd.template
        cs = tpl.checks_for(rd.params, rd.spec.material) if hasattr(tpl, "checks_for") else tpl.checks(rd.params)
        if getattr(tpl, "supports_features", False):
            cs = list(cs) + list(tpl.checks_features(rd.params, rd.features))
        return {c.id: c.to_json() for c in cs}
    except Exception:  # noqa: BLE001 — a value outside a formula's domain is simply not a valid design
        return None


# ----------------------------------------------------------------------------- the search
def _first(f: Callable[[int], bool | None], n: int) -> int | None:
    """Smallest k in 1..n with f(k) true; f is false below a threshold and true above it, or None
    where the design is invalid. The first 64 steps are tried one by one (a pass band can be
    narrow there), the rest by doubling and bisection."""
    lin = min(n, 64)
    for k in range(1, lin + 1):
        if f(k):
            return k
    if n <= lin:
        return None
    lo, k, hi = lin, lin, None
    while hi is None and k < n:
        k = min(2 * k, n)
        r = f(k)
        if r:
            hi = k
        elif r is None:
            # ran into an invalid design: look for the last valid value below it
            a, b = lo, k
            while b - a > 1:
                mid = (a + b) // 2
                rm = f(mid)
                if rm:
                    hi = mid
                    break
                if rm is None:
                    b = mid
                else:
                    a = mid
            if hi is None:
                return None
        else:
            lo = k
    if hi is None:
        return None
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if f(mid):
            hi = mid
        else:
            lo = mid
    return hi


def _step(meta: dict, move: Move) -> float:
    if move.step:
        return move.step
    if meta["kind"] == "int" or meta["unit"] == "°":
        return 1.0
    return 0.1


def _grid(x0: float, lo: float, hi: float, step: float, up: bool) -> list[float]:
    """Grid values beyond x0 in one direction, nearest first, ending on the limit itself."""
    out: list[float] = []
    if up:
        k = math.floor(x0 / step + 1e-9) + 1
        n = int(math.floor((hi - k * step) / step + 1e-9)) + 1 if hi >= k * step - 1e-9 else 0
        out = [round((k + i) * step, 6) for i in range(max(n, 0))]
        if hi > x0 + 1e-9 and (not out or out[-1] < hi - 1e-9):
            out.append(hi)
    else:
        k = math.ceil(x0 / step - 1e-9) - 1
        n = int(math.floor((k * step - lo) / step + 1e-9)) + 1 if lo <= k * step + 1e-9 else 0
        out = [round((k - i) * step, 6) for i in range(max(n, 0))]
        if lo < x0 - 1e-9 and (not out or out[-1] > lo + 1e-9):
            out.append(lo)
    return out


def _search(spec: dict, tpl, move: Move, cid: str, goal: int) -> Any:
    """The value of `move.param` nearest the current one for which check `cid` is at most `goal`
    (0 = pass, 1 = warn), or None."""
    meta = _meta(tpl, move.param)
    x0 = _get(spec, move.param)
    if x0 is None:
        return None
    if meta["kind"] in ("bool", "enum") or isinstance(x0, (bool, str)):
        return None  # only an explicit `to` can change these

    def ok(v: float) -> bool | None:
        new = _with(spec, _updates(spec, move, int(v) if meta["kind"] == "int" else v))
        cs = evaluate(new)
        if cs is None:
            return None
        if move.keep and not move.keep(new["params"]):
            return False
        c = cs.get(cid)
        return move.gone if c is None else RANK[c["status"]] <= goal

    lo = meta["min"] if meta["min"] is not None else -1e9
    hi = meta["max"] if meta["max"] is not None else 1e9
    if move.series:
        for v in sorted((s for s in move.series if lo <= s <= hi and abs(s - x0) > 1e-9), key=lambda s: abs(s - x0)):
            if ok(v):
                return v
        return None
    best = None
    for up in (True, False):
        grid = _grid(float(x0), lo, hi, _step(meta, move), up)
        if not grid:
            continue
        memo: dict[int, bool | None] = {}

        def f(k: int, grid=grid, memo=memo) -> bool | None:
            if k not in memo:
                memo[k] = ok(grid[k - 1])
            return memo[k]

        k = _first(f, len(grid))
        if k is not None:
            v = grid[k - 1]
            if best is None or abs(v - x0) < abs(best - x0) - 1e-9:
                best = v
    if best is None:
        return None
    return int(round(best)) if meta["kind"] == "int" else round(best, 4)


def _updates(spec: dict, move: Move, v: Any) -> dict[str, Any]:
    """The parameter changes of a move at value `v`: the parameter itself and what must follow it."""
    return {move.param: v, **(move.also(spec["params"], v) if move.also else {})}


def _changes(tpl, old: dict, new: dict) -> list[dict]:
    out = []
    for p in tpl.params:
        a, b = old["params"].get(p.name, p.default), new["params"].get(p.name, p.default)
        if a != b:
            out.append({"param": p.name, "label": p.label, "from": a, "to": b, "unit": p.unit})
    for i, (fa, fb) in enumerate(zip(old.get("features") or [], new.get("features") or []), 1):
        for key in fb:
            if fa.get(key) != fb.get(key):
                out.append({"param": f"features.{i}.{key}", "label": f"Feature {i} {key}", "from": fa.get(key),
                            "to": fb.get(key), "unit": "mm"})
    return out


def _moves(tid: str, cid: str, table: dict) -> list[Move]:
    """The moves for a check; `shell_3` uses the `shell_{i}` entry with its feature number filled in."""
    by = table.get(tid, {})
    if cid in by:
        return by[cid]
    m = re.fullmatch(r"([a-z_]+)_(\d+)", cid)
    if m and f"{m.group(1)}_{{i}}" in by:
        return [replace(mv, param=mv.param.replace("{i}", m.group(2))) for mv in by[f"{m.group(1)}_{{i}}"]]
    return []


def _reason(tid: str, cid: str) -> str:
    for scope in (tid, "*"):
        by = NO_FIX.get(scope, {})
        if cid in by:
            return by[cid]
        stem = re.sub(r"_\d+$", "", cid)
        if stem in by:
            return by[stem]
    return "No dimension change is known to cure this check: it depends on a choice that is yours to make."


WALL_OK = 1.2  # mm: the measured-wall check's limit (engine.analyse)
_WALL_PARAM = re.compile(r"thickness$|^wall$|^floor$")


def measured_of(build: dict) -> dict:
    """The two measurements the remedies for measured checks start from."""
    a = build["analysis"]
    return {"wall_min": (a.get("wall_thickness") or {}).get("min"), "min_d": a.get("min_cylinder_diameter")}


def _thin_wall_moves(spec: dict, tpl, wall_min: float | None, taken: set[str]) -> list[Move]:
    """When the thinnest measured wall equals a thickness parameter (to 0.01 mm), that parameter is
    the wall: raise it to the limit and measure again. Not for sheet metal, whose thickness is the
    sheet's and has nothing to do with a printing limit, and not for a parameter in `taken`: one a
    flagged dimension check already cures (with its own, usually stricter, limit)."""
    if wall_min is None or hasattr(tpl, "flat_pattern"):
        return []
    out = []
    for p in tpl.params:
        v = spec["params"].get(p.name)
        if (p.kind == "float" and p.name not in taken and _WALL_PARAM.search(p.name)
                and isinstance(v, (int, float)) and not isinstance(v, bool)
                and abs(v - wall_min) <= 0.01 and v < WALL_OK and (p.max is None or p.max >= WALL_OK)):
            out.append(Move(p.name, to=WALL_OK, why=f"the thinnest measured wall is this dimension: {WALL_OK} mm is three 0.4 mm perimeters"))
    return out


def options(spec: dict, cid: str, checks: dict[str, dict] | None = None, measured: dict | None = None) -> list[dict]:
    """Every known way to cure check `cid` of `spec`, the recommended one first. Each option is
    {text, changes, reaches, ask, why, verify, side_effects, also_fixes}. `verify` says how much
    is known before the rebuild: "checked" (the parametric check passes with this change),
    "rebuild" (a measured check: only the rebuilt part can tell) or "search" (a measured check
    and no value yet: the parameter is moved step by step, rebuilding, until the check passes)."""
    tpl = TEMPLATES[spec["template"]]
    cs0 = checks if checks is not None else evaluate(spec)
    if cs0 is None:
        return []
    out: list[dict] = []
    seen: set[str] = set()
    moves = _moves(spec["template"], cid, MEASURED_REMEDIES if cid in MEASURED else REMEDIES)
    got = measured or {}
    if cid == "min_radius":
        moves = moves + _small_feature_moves(spec, tpl, got.get("min_d"))
    if cid == "wall_raycast":
        taken = {mv.param for i, c in cs0.items() if RANK[c["status"]] > 0 for mv in _moves(spec["template"], i, REMEDIES)}
        moves = _thin_wall_moves(spec, tpl, got.get("wall_min"), taken) + moves
    by_rebuild = cid in MEASURED   # only the rebuilt part can tell
    for goal in ((0,) if by_rebuild else (0, 1)):
        if goal == 1 and (out or RANK[(cs0.get(cid) or {}).get("status", "pass")] < 2):
            break  # warn is only worth offering for a failed check that nothing gets to pass
        for mv in moves:
            try:
                meta = _meta(tpl, mv.param)
            except (KeyError, IndexError, ValueError):
                continue
            cur = _get(spec, mv.param)
            if cur is None:
                continue
            base = {"reaches": "pass" if goal == 0 else "warn", "ask": mv.ask, "why": mv.why, "_move": mv}
            if mv.to is None and by_rebuild:
                # a measured search: the value is found by rebuilding (see `_search_measured`)
                lim = meta["max"] if mv.dir > 0 else meta["min"]
                if mv.dir == 0 or (lim is not None and abs(lim - cur) < 1e-9) or f"{mv.param}~" in seen:
                    continue
                seen.add(f"{mv.param}~")
                out.append({**base, "text": f"{meta['label']}: {'raised' if mv.dir > 0 else 'lowered'} in steps of "
                                            f"{_step(meta, mv):g} {meta['unit']} until the rebuilt part passes".replace("  ", " "),
                            "changes": [], "verify": "search", "side_effects": [], "also_fixes": [], "_updates": None})
                continue
            if mv.to is not None:
                v = mv.to(spec["params"]) if callable(mv.to) else mv.to
                if v == cur:
                    continue
            else:
                v = _search(spec, tpl, mv, cid, goal)
                if v is None:
                    continue
            upd = _updates(spec, mv, v)
            new = _with(spec, upd)
            cs1 = evaluate(new)
            if cs1 is None or (mv.keep and not mv.keep(new["params"])):
                continue
            if not by_rebuild:
                c1 = cs1.get(cid)
                if (c1 is None and not mv.gone) or (c1 is not None and RANK[c1["status"]] > goal):
                    continue
            if mv.fits:
                a, b = mv.fits(spec["params"]), mv.fits(new["params"])
                moved = [f"{k} {a[k]:.6g} → {b[k]:.6g} mm" for k in b if k in a and abs(a[k] - b[k]) > 1e-6]
                if moved:
                    base = {**base, "ask": True, "why": f"{mv.why}; it moves what other parts fit: " + ", ".join(moved)}
            key = repr(sorted(upd.items()))
            if key in seen:
                continue
            seen.add(key)
            side = [{"id": i, "title": c["title"], "from": cs0[i]["status"] if i in cs0 else "pass", "to": c["status"]}
                    for i, c in cs1.items()
                    if i != cid and RANK[c["status"]] > RANK[cs0[i]["status"] if i in cs0 else "pass"]]
            also = [i for i, c in cs0.items() if i != cid and RANK[c["status"]] > 0 and i in cs1
                    and RANK[cs1[i]["status"]] < RANK[c["status"]]]
            changes = _changes(tpl, spec, new)
            out.append({**base, "text": mv.say or change_text(changes), "changes": changes,
                        "verify": "rebuild" if by_rebuild else "checked", "side_effects": side, "also_fixes": also,
                        "_updates": upd})
    # a fix that makes something else worse goes behind every clean one
    out.sort(key=lambda o: bool(o["side_effects"]))
    return out


def _small_feature_moves(spec: dict, tpl, min_d: float | None) -> list[Move]:
    """Round features under Ø2 mm print undersized. A diameter parameter under 2 mm that the
    smallest measured cylinder could belong to (the same size, or up to 0.6 mm larger for a
    clearance) is a candidate to raise to 2 mm; the rebuild settles whether it was the one."""
    out = []
    for p in tpl.params:
        v = spec["params"].get(p.name)
        if (p.kind == "float" and p.unit == "mm" and "diameter" in p.name and isinstance(v, (int, float))
                and 0 < v < 2.0 and (p.max is None or p.max >= 2.0)
                and (min_d is None or -0.01 <= min_d - v <= 0.6)):
            out.append(Move(p.name, to=2.0, ask=True, why="2 mm is the smallest round feature that prints true to size"))
    return out


def _public(o: dict) -> dict:
    return {k: v for k, v in o.items() if not k.startswith("_")}


def _auto(o: dict) -> bool:
    """May "fix all" apply this option? Only one that reaches a pass, needs no decision from the
    user and is not already known to make another check worse."""
    return not o["ask"] and o["reaches"] == "pass" and not o["side_effects"]


def review(spec: dict, checks: list[dict], measured: dict | None = None) -> dict:
    """What can be done about the warnings and failures of a built design. `checks` are the
    build's own (measured ones included), `measured` its `measured_of`. Cheap: no geometry is
    built here."""
    tid = spec["template"]
    cs0 = evaluate(spec) or {}
    items = []
    for c in checks:
        if RANK.get(c["status"], 0) == 0:
            continue
        opts = options(spec, c["id"], cs0, measured) if cs0 else []
        item = {"id": c["id"], "title": c["title"], "status": c["status"], "measured": c["id"] in MEASURED,
                "auto": any(_auto(o) for o in opts), "options": [_public(o) for o in opts]}
        if not opts:
            item["reason"] = _reason(tid, c["id"])
        items.append(item)
    if any(i["options"] and not i["measured"] for i in items):
        # a measurement with no fix of its own, taken again on the rebuilt part after each fix
        for i in items:
            if i["options"]:
                continue
            if i["id"] == "wall_raycast" and "wall_raycast" not in NO_FIX.get(tid, {}):
                i["follows"] = True
                i["reason"] = ("Measured again after every fix: a thin wall usually comes from one of the dimensions "
                               "flagged here.")
            elif i["id"] in ("interference", "mates"):
                i["follows"] = True
                i["reason"] = ("Measured again after every fix: parts that overlap or a mate that does not hold usually "
                               "come from a dimension flagged here.")
    items.sort(key=lambda i: -RANK[i["status"]])
    return {"issues": len(items), "fixable": sum(1 for i in items if i["options"]),
            "auto": sum(1 for i in items if i["auto"]), "items": items}


# ----------------------------------------------------------------------------- apply and verify
def _status(build: dict) -> dict[str, dict]:
    return {c["id"]: c for c in build["analysis"]["checks"]}


def _rank(status: dict[str, dict], cid: str) -> int:
    return RANK[status[cid]["status"]] if cid in status else 0


def _worse(new: dict[str, dict], old: dict[str, dict], allow: tuple[str, ...] = ()) -> list[str]:
    return [i for i in new if i not in allow and _rank(new, i) > _rank(old, i)]


def _search_measured(spec: dict, tpl, mv: Move, cid: str, build: Callable[[dict], dict], budget: int = 10):
    """Move one parameter in `mv.dir` until measured check `cid` passes on the rebuilt part: the
    step doubles until it does, then the gap is bisected, so the answer is the first passing value
    on the grid if the measurement grows steadily with the parameter. Every candidate is a real
    build. Returns (value, its build), or (None, what the last try measured)."""
    meta = _meta(tpl, mv.param)
    x0 = float(_get(spec, mv.param))
    grid = _grid(x0, meta["min"] if meta["min"] is not None else -1e9, meta["max"] if meta["max"] is not None else 1e9,
                 _step(meta, mv), mv.dir > 0)
    memo: dict[int, tuple[bool, Any]] = {}
    last = ""

    def f(k: int) -> bool:
        nonlocal budget, last
        if k not in memo:
            if budget <= 0:
                return False
            budget -= 1
            try:
                b = build(_with(spec, {mv.param: grid[k - 1]}))
            except Exception as e:  # noqa: BLE001 — not a valid design at this value
                memo[k], last = (False, None), str(e)
            else:
                c = _status(b).get(cid)
                memo[k] = (c is None or RANK[c["status"]] == 0, b)
                last = c["detail"] if c else ""
        return memo[k][0]

    lo, k, hi = 0, 1, None
    while grid and hi is None and budget > 0:
        if f(k):
            hi = k
        elif k >= len(grid):
            break
        else:
            lo, k = k, min(2 * k, len(grid))
    if hi is None:
        return None, last
    while hi - lo > 1 and budget > 0:
        mid = (lo + hi) // 2
        if f(mid):
            hi = mid
        else:
            lo = mid
    return grid[hi - 1], memo[hi][1]


def run(spec: dict, check_ids: list[str] | None = None, option: int | None = None,
        build: Callable[[dict], dict] | None = None, expect: str | None = None) -> dict:
    """Fix, rebuild and re-check.

    `check_ids` None: every warning and failure that has a fix needing no decision ("fix all").
    One id with an `option` index: that option of that check, whatever it is (the user chose it);
    with `expect`, only if that option still reads as the text the user was shown.

    Each fix is its own rebuild, and is kept only if, on the rebuilt part, its check reaches
    what it promised and no other check is worse than before. When a fix does cure its check but
    makes another one worse, the fixes for that one are tried on top; the pair is kept only if
    together they leave nothing worse. Everything else is listed in `rejected` with what was
    measured, and the design stays as it was.

    Returns {applied, spec, build, steps, rejected, table, counts, changes, remaining}; `build`
    is the final design's (the original's when nothing was applied)."""
    if build is None:
        from .engine import build_design as build
    t0 = time.monotonic()
    tpl = TEMPLATES[spec["template"]]
    b0 = build(spec)
    before = _status(b0)
    single = bool(check_ids) and len(check_ids) == 1 and option is not None
    cur_spec, cur_build = b0["spec"], b0
    steps: list[dict] = []
    rejected: list[dict] = []
    banned: set[str] = set()

    def late() -> bool:
        return time.monotonic() - t0 > MEASURED_BUDGET_S

    def attempt(base_spec: dict, base_build: dict, c: dict, o: dict, depth: int = 0):
        """Try one option on top of a design. Returns (spec, build, steps) or None."""
        cid, now = c["id"], _status(base_build)
        rec = {"id": cid, "title": c["title"], **_public(o)}
        if o["verify"] == "search":
            v, b2 = _search_measured(base_spec, tpl, o["_move"], cid, build)
            if v is None:
                rejected.append({**rec, "result": c["status"],
                                 "detail": "no value within the search budget made the rebuilt part pass" + (f" (last: {b2})" if b2 else "")})
                return None
            new_spec = b2["spec"]
            rec["changes"] = _changes(tpl, base_spec, new_spec)
            rec["text"] = change_text(rec["changes"])
        else:
            try:
                b2 = build(_with(base_spec, o["_updates"]))
            except Exception as e:  # noqa: BLE001 — the kernel refused this candidate
                rejected.append({**rec, "result": "error", "detail": str(e)})
                return None
            new_spec = b2["spec"]
        s2 = _status(b2)
        if _rank(s2, cid) > RANK[o["reaches"]]:
            rejected.append({**rec, "result": s2[cid]["status"], "detail": s2[cid]["detail"]})
            return None
        # the user saw an explicit choice's side effects before choosing it
        announced = tuple(x["id"] for x in o["side_effects"]) if single and depth == 0 else ()
        worse = _worse(s2, now, announced)
        if not worse:
            return new_spec, b2, [rec]
        if depth == 0 and len(worse) <= 2 and not late():
            # cure what it made worse, on top of it; keep the lot only if nothing is left worse
            sp, bd, extra = new_spec, b2, []
            for w in worse:
                done = None
                for o2 in (x for x in options(sp, w, measured=measured_of(bd)) if _auto(x)):
                    done = attempt(sp, bd, _status(bd)[w], o2, depth=1)
                    if done:
                        break
                if not done:
                    break
                sp, bd = done[0], done[1]
                extra += done[2]
            else:
                if not _worse(_status(bd), now, announced):
                    return sp, bd, [rec] + extra
        rejected.append({**rec, "result": "worse",
                         "detail": "its own check passes, but on the rebuilt part this got worse: "
                                   + "; ".join(f"{s2[i]['title']} ({s2[i]['status']}: {s2[i]['detail']})" for i in worse)})
        return None

    for _ in range(MAX_STEPS):
        now = _status(cur_build)
        issues = sorted((c for c in now.values() if RANK[c["status"]] > 0 and (not check_ids or c["id"] in check_ids)),
                        key=lambda c: (-RANK[c["status"]], c["id"] in MEASURED))
        got = None
        for c in issues:
            opts = options(cur_spec, c["id"], measured=measured_of(cur_build))
            if single:
                opts = opts[option:option + 1] if 0 <= option < len(opts) else []
                if opts and expect is not None and opts[0]["text"] != expect:
                    # the design moved on since the option was shown (another tab, another edit)
                    rejected.append({"id": c["id"], "title": c["title"], **_public(opts[0]), "text": expect, "result": "changed",
                                     "detail": f"the design has changed since that fix was offered; the fix is now “{opts[0]['text']}”"})
                    opts = []
            else:
                opts = [o for o in opts if _auto(o)]
            for o in opts:
                key = f"{c['id']}|{o['_move'].param}|{o['_updates']}"
                if key in banned or late():
                    continue
                banned.add(key)
                got = attempt(cur_spec, cur_build, c, o)
                if got:
                    break
            if got:
                break
        if not got:
            break
        cur_spec, cur_build = got[0], got[1]
        steps += got[2]
        if single:
            break
    after = _status(cur_build)
    table = []
    for cid in list(before) + [i for i in after if i not in before]:
        a, b = before.get(cid), after.get(cid)
        ra, rb = _rank(before, cid), _rank(after, cid)
        if ra == 0 and rb == 0:
            continue
        table.append({"id": cid, "title": (b or a)["title"],
                      "before": {"status": a["status"], "detail": a["detail"]} if a else None,
                      "after": {"status": b["status"], "detail": b["detail"]} if b else None,
                      "outcome": "fixed" if rb == 0 else "improved" if rb < ra else "worse" if rb > ra else "open"})

    def counts(s: dict[str, dict]) -> dict[str, int]:
        return {k: sum(1 for c in s.values() if c["status"] == k) for k in ("pass", "warn", "fail")}

    return {"applied": bool(steps), "spec": cur_spec, "build": cur_build, "steps": steps, "rejected": rejected,
            "table": table, "counts": {"before": counts(before), "after": counts(after)},
            "changes": _changes(tpl, b0["spec"], cur_spec),
            "remaining": cur_build.get("review") or review(cur_spec, cur_build["analysis"]["checks"], measured_of(cur_build))}


# ----------------------------------------------------------------------------- wording
def _val(v: Any, unit: str = "") -> str:
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, float):
        v = f"{v:.4f}".rstrip("0").rstrip(".")
    return f"{str(v).replace('_', ' ')}{' ' + unit if unit and unit != '°' else unit}"


def change_text(changes: list[dict]) -> str:
    return ", ".join(f"{c['label']} {_val(c['from'])} → {_val(c['to'], c.get('unit', ''))}" for c in changes)


def describe(out: dict) -> str:
    """One paragraph for the chat and Design History: what was changed, and what the rebuilt
    part's checks say. Only statements the outcome supports."""
    fixed = [r for r in out["table"] if r["outcome"] == "fixed"]
    worse = [r for r in out["table"] if r["outcome"] == "worse"]
    parts: list[str] = []
    if not out["applied"] and not out["rejected"] and not out["remaining"]["items"]:
        return "Design review found nothing to fix: no check has a warning or a failure."
    if out["applied"]:
        parts.append("Design review changed " + "; ".join(f"{s['text']} ({s['title']})" for s in out["steps"])
                     + ". The part was rebuilt and every check run again:")
        parts.append((f"{len(fixed)} now pass" + ("es" if len(fixed) == 1 else "") + " ("
                      + ", ".join(f"{r['title']}: {r['before']['status'] if r['before'] else 'new'} → pass" for r in fixed) + ").")
                     if fixed else "no check changed to a pass.")
    else:
        parts.append("Design review changed nothing.")
    for r in out["rejected"]:
        parts.append(f"Tried {r['text']} for “{r['title']}” but did not keep it: {r['detail']}.".replace("..", "."))
    items = out["remaining"]["items"]
    need = [i for i in items if i["options"] and not i["auto"]]
    none = [i for i in items if not i["options"]]
    if need:
        parts.append("Left for you to decide (each changes how the part fits others or what it does): " + "; ".join(
            f"{i['title']} ({i['status']}): {i['options'][0]['text']}" for i in need[:4]) + ("; …" if len(need) > 4 else "") + ".")
    if none:
        parts.append("No automatic fix for: " + "; ".join(f"{i['title']} ({i['status']})" for i in none[:4])
                     + ("; …" if len(none) > 4 else "") + ".")
    if worse:
        parts.append("Worse than before: " + ", ".join(f"{r['title']} ({r['after']['status']})" for r in worse) + ".")
    if out["applied"] and not items:
        parts.append("No warnings or failures are left.")
    return " ".join(parts)


# ----------------------------------------------------------------------------- chat phrases
_FIX = re.compile(
    r"^\s*(?:please\s+|ok\s+|now\s+)?(?:(?:can|could|would)\s+you\s+)?(?:just\s+)?"
    r"(?:(?:fix|repair|resolve|cure|clear|sort\s+out|deal\s+with|get\s+rid\s+of)\s+"
    r"(?:(?:all|every|each|any|both)\s+)?(?:of\s+)?(?:the\s+|these\s+|those\s+|its\s+|my\s+|that\s+|this\s+)?"
    r"(?:(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\s+)?"
    r"(?:(?:design|engineering|printability|failed|failing|open|remaining|red|amber|yellow)\s+)*"
    r"(?:warnings?|errors?|problems?|issues?|fail(?:ure)?s?|checks?|it|them|everything|all|design|part)"
    r"|(?:run|do)\s+(?:a\s+|the\s+)?design\s+review(?:\s+and\s+fix(?:\s+\w+){0,3})?"
    r"|make\s+(?:it|this|that|the\s+(?:part|design|model))\s+(?:printable|manufacturable|pass(?:\s+(?:all\s+|every\s+)?(?:the\s+|its\s+)?checks?)?)"
    r"|make\s+(?:all\s+|every\s+)?(?:the\s+)?checks?\s+pass"
    r"|fix\s+(?:what|whatever)\s+(?:you\s+)?can(?:\s+be\s+fixed)?"
    r")(?:\s+(?:please|for\s+me|now|automatically|that\s+(?:you\s+)?can(?:\s+be\s+fixed)?|you\s+can))*\s*[.!?]*\s*$",
    re.I)


def is_fix_request(text: str) -> bool:
    """True for a request to fix the design's warnings as a whole ("fix the warnings", "make it
    printable"). Anything that names a dimension ("fix the hub at 20 mm") is not one."""
    return bool(_FIX.match(text or ""))
