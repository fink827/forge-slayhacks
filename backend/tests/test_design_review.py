"""Design review (forge/review.py): fixes for warnings and failures, confirmed on the rebuilt part.

Three kinds of test, none with canned results:

- **Closed forms.** The value a fix proposes is compared with the number the engineering rule gives by
  hand (4 perimeters of 0.4 mm, R = 0.5·t, hub = bore + clearance + 2 × 2 mm, …), written out here and
  not read from the review code.
- **Rebuilds.** The part is built with the CAD kernel, fixed, rebuilt, and the result is read from the
  rebuilt part: the check's status, and where there is one an independent measurement (the ray-cast
  wall, the overhang area).
- **The rule.** A fix whose check does not pass on the rebuilt part, or that makes another check worse,
  is not kept and the design stays as it was; "fix all" never applies a fix that needs a decision.
"""
import importlib.util
import math
import os

import pytest
from fastapi.testclient import TestClient

from forge import review
from forge.api import app
from forge.engine import build_design
from forge.materials import MATERIALS
from forge.spec import default_spec, resolve
from forge.templates import TEMPLATES


def spec_of(tid: str, **params) -> dict:
    s = default_spec(tid)
    s["params"].update(params)
    rd = resolve(s)
    assert rd.ok, rd.errors
    return rd.canonical()


def up(x: float, step: float = 0.1) -> float:
    """x rounded up to the search grid."""
    return round(math.ceil(x / step - 1e-9) * step, 4)


def down(x: float, step: float = 0.1) -> float:
    return round(math.floor(x / step + 1e-9) * step, 4)


PETG_STRAIN = MATERIALS["petg"]["tensile_mpa"] / MATERIALS["petg"]["e_mpa"]   # strength ÷ modulus

# template, parameters, check, the parameter the fix changes, the value the rule gives by hand
CLOSED = [
    ("enclosure", {"wall": 1.3}, "wall", "wall", 4 * 0.4),                              # 4 perimeters of 0.4 mm
    ("enclosure", {"floor": 0.9}, "floor", "floor", 1.2),                               # 3 perimeters
    ("enclosure", {"boss_diameter": 4.5}, "boss", "boss_diameter", 2.5 + 2 * 1.5),      # pilot Ø2.5 + 1.5 mm each side
    ("enclosure", {"fit_clearance": 0.6}, "fit", "fit_clearance", 0.4),                 # the band is 0.1 to 0.4 mm:
    ("enclosure", {"fit_clearance": 0.0}, "fit", "fit_clearance", 0.1),                 # the nearer edge of it
    ("bracket", {"thickness": 1.0}, "thickness", "thickness", 2.0),
    ("bracket", {"bend_radius": 0.0}, "bend", "bend_radius", 0.5 * 4.0),                # R ≥ 0.5·t, t = 4
    ("bracket", {"width": 12.0}, "edge_dist", "width", up(3 * 4.3)),                    # 1.5·d from the centre: (W − d)/2 ≥ d
    ("bracket", {"width": 12.0}, "edge_dist", "hole_diameter", down(12.0 / 3)),         # the same rule, solved for d
    ("wheel", {"bore_diameter": 11.0, "bore_type": "round"}, "hub_wall", "hub_diameter", 11.0 + 0.1 + 2 * 2.0),
    ("wheel", {"bore_diameter": 11.0, "bore_type": "round"}, "hub_wall", "bore_diameter", 14.0 - 0.1 - 2 * 2.0),
    ("wheel", {"web_thickness": 1.5}, "web", "web_thickness", 2.0),
    ("wheel", {"tire_groove_width": 13.0}, "shoulder", "tire_groove_width", 15.0 - 2 * 1.5),
    ("wheel", {"tire_groove_width": 13.0}, "shoulder", "width", 13.0 + 2 * 1.5),
    # ligament (PCD − d)/2 − r_bore ≥ 0.75·d, with r_bore = (11 + 0.1)/2 and d = 3.2
    ("wheel", {"bore_diameter": 11.0, "bore_type": "round", "hub_diameter": 16.0, "mounting_holes": 4, "mounting_hole_pcd": 18.0},
     "hole_edge", "mounting_hole_pcd", up(2 * (5.55 + 0.75 * 3.2) + 3.2)),
    ("wheel", {"rim_thickness": 3.5}, "rim_wall", "rim_thickness", 2.0 + 2.0),          # 2 mm under a 2 mm tire groove
    ("spur_gear", {"module": 0.6}, "tooth", "module", 1.0),       # π·m/2 − 0.1 ≥ 1.2 → m ≥ 0.83: next ISO 54 module
    ("gear_pair", {"module": 0.6, "pinion_bore": 3.0, "gear_bore": 5.0}, "tooth", "module", 1.0),
    ("shaft_coupler", {"outer_diameter": 12.0}, "wall_b", "outer_diameter", up(8.0 + 0.15 + 2 * 3.0)),
    ("timing_pulley", {"hub_diameter": 10.0}, "hub_wall", "hub_diameter", up(5.0 + 0.15 + 2 * 3.0)),
    ("timing_pulley", {"flange_height": 0.6}, "flange", "flange_height", 1.0),
    ("timing_pulley", {"profile": "htd5m", "teeth": 12}, "teeth", "teeth", 14),         # HTD 5M: 14 grooves or more
    ("bearing_housing", {"wall": 2.0}, "wall", "wall", 3.0),
    ("bearing_housing", {"lip_thickness": 0.0}, "lip", "lip_thickness", 1.5),
    ("sheet_metal_bracket", {"bend_radius": 1.0}, "bend_radius", "bend_radius", 2 * 2.0),   # 6061-T6: R ≥ 2·T, T = 2
    ("snap_fit", {"root_fillet": 0.0}, "root_fillet", "root_fillet", 0.5 * 2.0),        # R ≥ 0.5·h
    # ε = 1.5·h·y / L² ≤ strength ÷ modulus, solved for each of the three in turn
    ("snap_fit", {"length": 8.0}, "snap_strain", "length", up(math.sqrt(1.5 * 2.0 * 1.5 / PETG_STRAIN))),
    ("snap_fit", {"length": 8.0}, "snap_strain", "undercut", down(PETG_STRAIN * 8.0 ** 2 / (1.5 * 2.0))),
    ("standoff", {"length": 12.0}, "engagement", "thread_depth", 1.5 * 3.0),            # 1.5 × d for M3
    ("standoff", {"across": 5.0, "kind": "spacer"}, "wall", "across", 3.4 + 2 * 1.2),   # M3 clearance hole Ø3.4
    ("standoff", {"length": 60.0}, "slender", "across", 60.0 / 8),                      # L / across ≤ 8
    ("mounting_plate", {"thickness": 1.5}, "thickness", "thickness", 2.0),
    ("mounting_plate", {"corner_hole_inset": 3.0}, "edge", "corner_hole_inset", up(3.4 / 2 + 3.4)),  # ligament ≥ 1·d
    ("custom", {"base_shape": "tube", "diameter": 40.0, "inner_diameter": 37.5}, "tube", "inner_diameter", 40.0 - 2 * 1.6),
    ("custom", {"height": 1.0}, "height", "height", 1.2),
    ("motor_mount", {"screw_length": 5.0}, "screw", "screw_length", 0.0),               # 0 = the ISO 4762 length FORGE picks
    ("motor_mount", {"coupler_length": 10.0}, "shaft_seat", "coupler_length", 2 * 5.0 + 1.0),  # each Ø5 shaft 5 mm deep + the 1 mm gap
]


@pytest.mark.parametrize("tid,params,cid,param,expected", CLOSED,
                         ids=[f"{c[0]}.{c[2]}→{c[3]}" for c in CLOSED])
def test_a_fix_proposes_the_value_the_rule_gives_by_hand(tid, params, cid, param, expected):
    spec = spec_of(tid, **params)
    before = review.evaluate(spec)
    assert review.RANK[before[cid]["status"]] > 0, "the case must start as a warning or failure"
    opts = [o for o in review.options(spec, cid) if o["changes"][0]["param"] == param]
    assert opts, [o["text"] for o in review.options(spec, cid)]
    o = opts[0]
    assert o["changes"][0]["to"] == pytest.approx(expected, abs=1e-6), o["text"]
    assert o["reaches"] == "pass" and o["verify"] == "checked"
    after = review.evaluate(review._with(spec, o["_updates"]))
    assert after is not None and review.RANK[after.get(cid, {"status": "pass"})["status"]] == 0


def _one_step_back(spec, cid, o):
    """The check's status with the fix's value moved one grid step back towards the original:
    None when that is not a valid design."""
    mv, tpl = o["_move"], TEMPLATES[spec["template"]]
    c = o["changes"][0]
    step = review._step(review._meta(tpl, mv.param), mv)
    back = c["to"] - step if c["to"] > c["from"] else c["to"] + step
    if (back - c["from"]) * (c["to"] - c["from"]) <= 1e-9:
        return "original"
    cs = review.evaluate(review._with(spec, review._updates(spec, mv, round(back, 4))))
    return None if cs is None else cs.get(cid, {"status": "pass"})["status"]


def test_every_searched_fix_is_the_smallest_change_on_its_grid():
    """Over the closed-form cases and 80 random designs per part type: one grid step less than the
    proposed value does not pass (or is not a valid design). The oracle is the template's own check."""
    sw = _sweep()
    specs = [spec_of(t, **p) for t, p, *_ in CLOSED]
    for tid in TEMPLATES:
        for p in sw.cases(tid, 80, seed=1201, near=True):
            s = default_spec(tid)
            s["params"] = p
            try:
                rd = resolve(s)
            except Exception:  # noqa: BLE001
                continue
            if rd.ok:
                specs.append(rd.canonical())
    tried = 0
    for spec in specs:
        cs = review.evaluate(spec)
        for cid, c in (cs or {}).items():
            if review.RANK[c["status"]] == 0:
                continue
            for o in review.options(spec, cid, cs):
                mv = o["_move"]
                if o["verify"] != "checked" or mv.to is not None or mv.series or len(o["changes"]) != 1:
                    continue
                got = _one_step_back(spec, cid, o)
                assert got in (None, "original") or review.RANK[got] > review.RANK[o["reaches"]], (spec["template"], cid, o["text"], got)
                tried += 1
    assert tried > 300, tried


def _sweep():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "sweep_templates.py")
    sp = importlib.util.spec_from_file_location("sweep_templates", path)
    mod = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(mod)
    return mod


def test_every_warning_in_a_random_sweep_has_a_fix_or_a_stated_reason_and_every_fix_does_what_it_says():
    """300 random designs per part type, parametric checks only (no kernel, a few seconds)."""
    sw = _sweep()
    generic = review._reason("wheel", "no-such-check")
    seen, unexplained = 0, set()
    for tid in TEMPLATES:
        for p in sw.cases(tid, 300, seed=1201, near=True):
            s = default_spec(tid)
            s["params"] = p
            try:
                rd = resolve(s)
            except Exception:  # noqa: BLE001
                continue
            if not rd.ok:
                continue
            spec = rd.canonical()
            cs = review.evaluate(spec)
            assert cs is not None
            for cid, c in cs.items():
                if review.RANK[c["status"]] == 0:
                    continue
                seen += 1
                opts = review.options(spec, cid, cs)
                if not opts and review._reason(tid, cid) == generic:
                    unexplained.add((tid, cid))
                for o in opts:
                    after = review.evaluate(review._with(spec, o["_updates"]))
                    assert after is not None, (tid, cid, o["text"])           # still a valid design
                    got = after.get(cid, {"status": "pass"})["status"]
                    assert review.RANK[got] <= review.RANK[o["reaches"]], (tid, cid, o["text"], got)
                    worse = {i for i, x in after.items() if i != cid and review.RANK[x["status"]] > review.RANK[cs[i]["status"] if i in cs else "pass"]}
                    assert worse == {x["id"] for x in o["side_effects"]}, (tid, cid, o["text"])   # side effects are announced
    assert seen > 1000, seen
    # the one warning without a fix or a specific reason: a belt drive whose small pulley is at the parameter's limit
    assert unexplained <= {("belt_drive", "small")}, unexplained


def test_the_remedy_tables_name_real_parameters():
    for table in (review.REMEDIES, review.MEASURED_REMEDIES):
        for tid, by in table.items():
            tpl = TEMPLATES[tid]
            for cid, moves in by.items():
                for mv in moves:
                    if mv.param.startswith("features."):
                        continue
                    p = tpl.param(mv.param)                         # KeyError if the parameter was renamed
                    if mv.to is not None and not callable(mv.to):
                        p.coerce(mv.to)                             # the given value is one the parameter accepts
                    assert mv.to is not None or mv.series or p.kind in ("float", "int"), (tid, cid, mv.param)
    assert set(review.REMEDIES) | {"threaded_fastener"} == set(TEMPLATES)   # every part type was looked at


# ----------------------------------------------------------------------------- rebuilds
def _ids(out, outcome):
    return {r["id"] for r in out["table"] if r["outcome"] == outcome}


def test_wheel_print_warning_is_cured_by_a_flush_web_and_the_overhang_is_measured_again():
    b0 = build_design(default_spec("wheel"))
    item = next(i for i in b0["review"]["items"] if i["id"] == "orientation")
    assert item["auto"] and item["options"][0]["verify"] == "rebuild"       # only the rebuilt part can tell
    out = review.run(default_spec("wheel"))
    assert out["applied"] and out["spec"]["params"]["web_position"] == "flush"
    assert _ids(out, "fixed") == {"orientation"} and not out["rejected"]
    a0, a1 = b0["analysis"], out["build"]["analysis"]
    limit = lambda a: 0.05 * a["components"][0]["area_mm2"]                  # noqa: E731 — the check's rule: under 5 % of the surface
    assert a0["orientations"][0]["overhang_area"] > limit(a0)               # 2616 mm² hanging under the centred web
    assert a1["orientations"][0]["overhang_area"] < limit(a1)
    assert a1["orientations"][0]["overhang_area"] < 0.2 * a0["orientations"][0]["overhang_area"]
    assert out["counts"]["after"] == {"pass": 8, "warn": 0, "fail": 0}
    assert out["remaining"]["issues"] == 0


def test_thin_enclosure_walls_and_floor_are_fixed_and_the_ray_cast_wall_agrees():
    spec = spec_of("enclosure", wall=1.0, floor=1.0)
    b0 = build_design(spec)
    assert b0["analysis"]["wall_thickness"]["min"] == pytest.approx(1.0, abs=0.001)
    out = review.run(spec)
    p = out["spec"]["params"]
    assert (p["wall"], p["floor"]) == (1.6, 1.2)
    assert {s["id"] for s in out["steps"]} == {"wall", "floor"}
    assert _ids(out, "fixed") == {"wall", "floor", "wall_raycast"}          # the measured wall was a warning too
    assert out["build"]["analysis"]["wall_thickness"]["min"] == pytest.approx(1.2, abs=0.001)   # the new floor, measured, not assumed
    assert out["counts"]["after"]["warn"] == out["counts"]["after"]["fail"] == 0
    # everything else about the box is as the user set it
    assert {c["param"] for c in out["changes"]} == {"wall", "floor"}


def test_bracket_fix_all_fixes_what_it_may_and_leaves_the_width_to_the_user():
    spec = spec_of("bracket", thickness=1.0, bend_radius=0.0, width=12.0)
    out = review.run(spec)
    p = out["spec"]["params"]
    assert p["thickness"] == 2.0 and p["bend_radius"] == 1.0                 # R = 0.5·t for the NEW thickness
    assert p["width"] == 12.0 and p["hole_diameter"] == 4.3                 # needs a decision: not touched
    assert _ids(out, "fixed") == {"thickness", "bend", "wall_raycast"}
    assert _ids(out, "open") == {"edge_dist"}
    left = {i["id"]: i for i in out["remaining"]["items"]}
    assert not left["edge_dist"]["auto"] and all(o["ask"] for o in left["edge_dist"]["options"])
    assert out["build"]["analysis"]["wall_thickness"]["min"] == pytest.approx(2.0, abs=0.001)
    # the user's decision, taken explicitly, is applied and verified like any other fix
    k = next(i for i, o in enumerate(left["edge_dist"]["options"]) if o["changes"][0]["param"] == "width")
    one = review.run(out["spec"], ["edge_dist"], k)
    assert one["applied"] and one["spec"]["params"]["width"] == up(3 * 4.3)
    assert one["counts"]["after"]["warn"] == 0


def test_coupler_web_is_found_by_rebuilding_until_the_measured_wall_passes():
    b0 = build_design(default_spec("shaft_coupler"))
    assert b0["analysis"]["wall_thickness"]["min"] == pytest.approx(1.0, abs=0.001)   # 25 − 12 − 12 mm between the bores
    opt = next(i for i in b0["review"]["items"] if i["id"] == "wall_raycast")["options"][0]
    assert opt["verify"] == "search" and opt["changes"] == []               # no value is claimed before the rebuilds
    out = review.run(default_spec("shaft_coupler"))
    assert out["applied"] and [s["id"] for s in out["steps"]] == ["wall_raycast"]
    L = out["spec"]["params"]["length"]
    assert L == 25.2                                                         # web = L − 24 ≥ 1.2, to the 0.1 mm grid
    assert out["build"]["analysis"]["wall_thickness"]["min"] == pytest.approx(L - 24.0, abs=0.001)   # 1.2 mm, measured
    # one step shorter does not pass: the search stopped at the first passing length
    b = build_design(spec_of("shaft_coupler", length=round(L - 0.1, 4)))
    assert next(c for c in b["analysis"]["checks"] if c["id"] == "wall_raycast")["status"] != "pass"


def test_standoff_engagement_needs_a_longer_body_so_it_is_a_decision_and_holds_when_taken():
    out = review.run(default_spec("standoff"))                               # "fix all"
    assert not out["applied"] and out["spec"]["params"] == spec_of("standoff")["params"]
    item = next(i for i in out["remaining"]["items"] if i["id"] == "engagement")
    assert not item["auto"] and item["options"][0]["ask"]
    assert {c["param"]: c["to"] for c in item["options"][0]["changes"]} == {"thread_depth": 4.5, "length": 10.2}   # 2 × 4.5 + a 1.2 mm web
    one = review.run(default_spec("standoff"), ["engagement"], 0)
    assert one["applied"] and _ids(one, "fixed") == {"engagement"} and not _ids(one, "worse")
    assert one["build"]["analysis"]["wall_thickness"]["min"] == pytest.approx(10.2 - 2 * 4.5, abs=0.001)   # the web, measured
    assert one["counts"]["after"]["warn"] == 0
    # a standoff long enough for deeper holes gets them without growing
    long = review.run(spec_of("standoff", length=12.0))
    assert long["applied"] and long["changes"] == [{"param": "thread_depth", "label": "Hole depth", "from": 4.0, "to": 4.5, "unit": "mm"}]


@pytest.mark.parametrize("tid,params,fixed,final", [
    ("bearing_housing", {"style": "flange_square", "flange_size": 50.0, "wall": 2.0, "lip_thickness": 0.0}, {"wall", "lip"}, {"wall": 3.0, "lip_thickness": 1.5}),
    ("snap_fit", {"root_fillet": 0.0}, {"root_fillet"}, {"root_fillet": 1.0}),
    ("mounting_plate", {"thickness": 1.5}, {"thickness"}, {"thickness": 2.0}),
    ("sheet_metal_bracket", {"bend_radius": 1.0}, {"bend_radius"}, {"bend_radius": 4.0}),   # 6061-T6: 2 × T
    ("motor_mount", {"screw_length": 5.0}, {"screw"}, {"screw_length": 0.0}),
    ("timing_pulley", {"hub_diameter": 10.0}, {"hub_wall"}, {"hub_diameter": 11.2}),
    ("wheel", {"bore_diameter": 11.0, "bore_type": "round", "web_thickness": 1.5}, {"hub_wall", "web", "orientation"},
     {"hub_diameter": 15.1, "web_thickness": 2.0, "web_position": "flush"}),
    ("custom", {"height": 1.0}, {"height"}, {"height": 1.2}),
])
def test_fix_all_on_the_rebuilt_part(tid, params, fixed, final):
    spec = spec_of(tid, **params)
    out = review.run(spec)
    assert out["applied"]
    assert fixed <= _ids(out, "fixed"), out["table"]
    assert not _ids(out, "worse") and not out["rejected"]
    for k, v in final.items():
        assert out["spec"]["params"][k] == pytest.approx(v), k
    after = {c["id"]: c["status"] for c in out["build"]["analysis"]["checks"]}      # read from the rebuilt part
    assert all(after[i] == "pass" for i in fixed)
    # nothing the fixes did not name was changed
    assert {c["param"] for c in out["changes"]} == set(final)
    if tid == "motor_mount":   # the standard screw leaves the assembly sound: no overlap, every mate holds
        assert after["interference"] == "pass" and after["mates"] == "pass"


def test_screws_set_too_long_clash_with_the_motor_and_the_standard_screw_cures_the_overlap_too():
    """The clash demo: 12 mm motor screws bottom out in the 4.5 mm tapped holes and overlap the motor.
    The screw check has the fix; the overlap is an exact boolean, run again on the rebuilt assembly."""
    spec = spec_of("motor_mount", screw_length=12.0)
    b = build_design(spec)
    items = {i["id"]: i for i in b["review"]["items"]}
    assert items["screw"]["status"] == "fail" and items["screw"]["auto"]
    assert items["interference"]["options"] == [] and items["interference"]["follows"]
    assert len(b["assembly"]["clashes"]) == 4 and all(c["volume_mm3"] > 1 for c in b["assembly"]["clashes"])
    out = review.run(spec)
    assert out["applied"] and out["spec"]["params"]["screw_length"] == 0.0     # 0 = the ISO 4762 length FORGE picks
    assert _ids(out, "fixed") == {"screw", "interference"}
    assert out["build"]["assembly"]["clashes"] == [] and all(m["ok"] for m in out["build"]["assembly"]["mates"])
    assert out["remaining"]["issues"] == 0


def test_decisions_on_measured_checks_are_judged_by_the_rebuild():
    """A pin under Ø2 mm and a pulley's overhanging flanges: both cures change what the part does, so
    they are decisions; when taken, the measured check must pass on the rebuilt part."""
    spec = spec_of("hinge", pin_diameter=1.5)
    b = build_design(spec)
    item = next(i for i in b["review"]["items"] if i["id"] == "min_radius")
    assert [(o["text"], o["ask"], o["verify"]) for o in item["options"]] == [("Pin Ø 1.5 → 2 mm", True, "rebuild")]
    assert b["analysis"]["min_cylinder_diameter"] == pytest.approx(1.8, abs=0.01)          # the pin hole: 1.5 + 0.3 clearance
    out = review.run(spec, ["min_radius"], 0)
    assert out["applied"] and "min_radius" in _ids(out, "fixed")
    assert out["build"]["analysis"]["min_cylinder_diameter"] >= 2.0                        # measured on the rebuilt hinge

    out = review.run(default_spec("timing_pulley"), ["orientation"], 0)
    assert out["applied"] and out["spec"]["params"]["flanges"] is False
    a = out["build"]["analysis"]
    assert a["orientations"][0]["overhang_area"] < 0.05 * a["components"][0]["area_mm2"]
    assert review.run(default_spec("timing_pulley"))["spec"]["params"]["flanges"] is True   # "fix all" leaves them on


@pytest.mark.parametrize("tid,param,label,extra", [("bearing_housing", "lip_thickness", "Lip thickness", {}),
                                                   ("bracket", "gusset_thickness", "Gusset thickness", {"gusset": True})])
def test_a_thin_measured_wall_that_is_one_thickness_parameter_is_raised_to_the_limit_and_measured_again(tid, param, label, extra):
    """No dimension check covers a 0.9 mm bearing lip or gusset; the ray-cast finds it. When the thinnest
    measured wall equals a thickness parameter, that parameter is the wall."""
    spec = spec_of(tid, **{param: 0.9, **extra})
    b = build_design(spec)
    assert b["analysis"]["wall_thickness"]["min"] == pytest.approx(0.9, abs=0.001)
    item = next(i for i in b["review"]["items"] if i["id"] == "wall_raycast")
    assert [(o["text"], o["verify"], o["ask"]) for o in item["options"]] == [(f"{label} 0.9 → 1.2 mm", "rebuild", False)]
    out = review.run(spec)
    assert out["applied"] and out["spec"]["params"][param] == 1.2 and _ids(out, "fixed") == {"wall_raycast"}
    assert out["build"]["analysis"]["wall_thickness"]["min"] == pytest.approx(1.2, abs=0.001)   # three 0.4 mm perimeters, measured


def test_a_thin_wall_that_a_dimension_check_already_cures_gets_one_fix_not_two():
    """Enclosure walls of 1 mm: the wall check's fix is 1.6 mm (four perimeters). The measured wall is
    the same dimension, so it offers nothing of its own (not a second fix to 1.2 mm) and is measured
    again after the wall fix."""
    b = build_design(spec_of("enclosure", wall=1.0))
    items = {i["id"]: i for i in b["review"]["items"]}
    assert [o["text"] for o in items["wall"]["options"]] == ["Wall thickness 1 → 1.6 mm"]
    assert items["wall_raycast"]["options"] == [] and items["wall_raycast"]["follows"]
    assert b["review"]["auto"] == 1


def test_small_round_feature_fix_is_only_offered_for_a_diameter_the_measurement_could_belong_to():
    tpl, spec = TEMPLATES["hinge"], spec_of("hinge", pin_diameter=1.5)
    assert [m.param for m in review._small_feature_moves(spec, tpl, 1.8)] == ["pin_diameter"]   # pin + 0.3 clearance
    assert review._small_feature_moves(spec, tpl, 1.0) == []                   # a Ø1 feature is something else (a fillet)
    assert review._small_feature_moves(spec, tpl, 2.4) == []


def test_sheet_metal_is_never_thickened_to_meet_a_printing_limit():
    b = build_design(spec_of("sheet_metal_bracket", thickness=1.0, bend_radius=1.0))
    item = next(i for i in b["review"]["items"] if i["id"] == "wall_raycast")
    assert item["options"] == [] and "sheet" in item["reason"]
    assert review.run(b["spec"])["spec"]["params"]["thickness"] == 1.0


def test_a_custom_part_shell_feature_is_fixed_through_its_own_thickness():
    spec = default_spec("custom")
    spec["features"] = [{"op": "shell", "thickness": 0.9, "open": "top"}]
    spec = resolve(spec).canonical()
    opts = review.options(spec, "shell_1")
    assert [(o["text"], o["ask"]) for o in opts] == [("Feature 1 thickness 0.9 → 1.2 mm", False)]   # 3 perimeters of 0.4 mm
    out = review.run(spec)
    assert out["applied"] and out["spec"]["features"][0]["thickness"] == 1.2
    assert {"shell_1", "wall_raycast"} <= _ids(out, "fixed")
    assert out["build"]["analysis"]["wall_thickness"]["min"] == pytest.approx(1.2, abs=0.001)   # the shell wall, measured


def test_every_part_type_as_first_built_has_a_review_that_matches_its_checks():
    auto = {}
    for tid in TEMPLATES:
        b = build_design(default_spec(tid))
        r = b["review"]
        bad = [c for c in b["analysis"]["checks"] if c["status"] in ("warn", "fail")]
        assert r["issues"] == len(bad) and {i["id"] for i in r["items"]} == {c["id"] for c in bad}, tid
        for i in r["items"]:
            assert i["options"] or len(i["reason"]) > 40, (tid, i["id"])     # a fix, or a sentence saying why not
            assert i["auto"] == any(not o["ask"] and o["reaches"] == "pass" and not o["side_effects"] for o in i["options"])
            for o in i["options"]:
                assert o["text"] and not any(k.startswith("_") for k in o)   # nothing internal reaches the browser
        auto[tid] = r["auto"]
    # as first built, three part types have a warning that "fix all" cures: the wheel's centred web, the
    # coupler's 1 mm web between its bores, and the sheet-metal bracket's R = T bend in 6061-T6
    assert {t for t, n in auto.items() if n} == {"wheel", "shaft_coupler", "sheet_metal_bracket"}


# ----------------------------------------------------------------------------- the rule
def _tampering(target_status=None, worsen=None):
    """The real build, with one check's status overwritten on every design but the first: what the
    rule does when the rebuilt part disagrees with the plan. (The kernel never does this for a
    parametric check; a measured one can.)"""
    first = {}

    def build(spec):
        b = build_design(spec)
        key = repr(sorted(b["spec"]["params"].items()))
        first.setdefault("key", key)
        if key != first["key"]:
            for c in b["analysis"]["checks"]:
                if target_status and c["id"] == target_status[0]:
                    c["status"], c["detail"] = target_status[1], "tampered by the test"
                if worsen and c["id"] == worsen:
                    c["status"], c["detail"] = "fail", "tampered by the test"
        return b
    return build


def test_a_fix_whose_check_does_not_pass_on_the_rebuilt_part_is_not_kept():
    spec = spec_of("enclosure", wall=1.2)
    out = review.run(spec, build=_tampering(target_status=("wall", "warn")))
    assert not out["applied"] and out["steps"] == []
    assert out["spec"] == spec and out["build"]["spec"] == spec              # the design is as the user left it
    assert [(r["id"], r["result"]) for r in out["rejected"]] == [("wall", "warn")]
    assert "did not keep it" in review.describe(out)


def test_a_fix_that_makes_another_check_worse_is_not_kept():
    spec = spec_of("enclosure", wall=1.2)
    out = review.run(spec, build=_tampering(worsen="mesh"))                  # nothing can cure the mesh check
    assert not out["applied"] and out["spec"] == spec
    assert out["rejected"][0]["result"] == "worse" and "Tessellation fidelity" in out["rejected"][0]["detail"]
    assert all(r["outcome"] != "worse" for r in out["table"])


def test_fix_all_never_applies_a_fix_that_needs_a_decision():
    for tid, params in (("hinge", {}), ("snap_fit", {"length": 8.0}), ("spur_gear", {"module": 0.6}),
                        ("mounting_plate", {"corner_hole_inset": 3.0}), ("timing_pulley", {})):
        spec = spec_of(tid, **params)
        out = review.run(spec)
        assert out["spec"]["params"] == spec["params"], tid
        assert any(i["options"] and not i["auto"] for i in out["remaining"]["items"]), tid


def test_an_unknown_check_or_option_changes_nothing():
    spec = spec_of("enclosure", wall=1.2)
    for ids, opt in ((["no_such_check"], 0), (["wall"], 7)):
        out = review.run(spec, ids, opt)
        assert not out["applied"] and out["spec"] == spec


def test_a_fix_offered_for_an_older_design_is_not_applied_to_a_changed_one():
    """The browser sends the option's text as it was shown. If the design has moved on and that option
    now reads differently, nothing is applied and the reply says what the fix is now."""
    shown = review.options(spec_of("wheel", bore_diameter=11.0, bore_type="round"), "hub_wall")[0]["text"]
    assert shown == "Hub diameter 14 → 15.1 mm"
    now = spec_of("wheel", bore_diameter=11.4, bore_type="round")              # edited in another tab
    out = review.run(now, ["hub_wall"], 0, expect=shown)
    assert not out["applied"] and out["spec"] == now
    assert out["rejected"][0]["result"] == "changed" and "Hub diameter 14 → 15.5 mm" in out["rejected"][0]["detail"]
    assert review.run(now, ["hub_wall"], 0, expect="Hub diameter 14 → 15.5 mm")["applied"]


def test_nothing_to_fix_says_so():
    out = review.run(default_spec("bracket"))
    assert not out["applied"] and out["table"] == []
    assert review.describe(out) == "Design review found nothing to fix: no check has a warning or a failure."


# ----------------------------------------------------------------------------- chat phrases
@pytest.mark.parametrize("text", [
    "fix the warnings", "Fix the warning", "fix the 3 warnings", "fix all warnings", "fix all the warnings please",
    "can you fix the problems?", "please fix the issues", "fix it", "fix everything", "fix all", "fix the design",
    "fix the failed checks", "resolve the warnings", "make it printable", "Make it printable.", "make the part printable",
    "make it pass the checks", "make all checks pass", "run a design review and fix what you can", "fix what you can",
    "sort out the warnings", "fix them",
])
def test_requests_to_fix_the_design_are_recognised(text):
    assert review.is_fix_request(text)


@pytest.mark.parametrize("text", [
    "fix the hub diameter at 20 mm", "make it printable in PETG with 3 mm walls", "fix the bore to 6 mm",
    "make it 20% wider", "add a fillet", "what are the warnings?", "make the walls thicker", "fix the wall thickness at 2 mm",
    "Print it without supports", "make it pass through a 10 mm hole", "a bracket that fixes a shelf to the wall",
    "", "fix",
])
def test_requests_that_name_a_dimension_or_ask_something_else_are_left_to_the_interpreter(text):
    assert not review.is_fix_request(text)


def test_no_suggestion_chip_or_recorded_prompt_is_taken_for_a_fix_request():
    """Every prompt the app suggests and every prompt in the parser's corpus and eval sets still goes to
    the interpreter."""
    import json

    from chips import chips as ui_chips
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    prompts = [c for said in ui_chips().values() for c in said]
    sets = os.path.join(root, "backend", "scripts", "eval_sets")
    for name in sorted(os.listdir(sets)):
        if name.endswith(".json"):
            with open(os.path.join(sets, name)) as f:
                data = json.load(f)
            for row in (data if isinstance(data, list) else data.get("cases", [])):
                for key in ("prompt", "message", "text", "request", "edit"):
                    if isinstance(row, dict) and isinstance(row.get(key), str):
                        prompts.append(row[key])
    prompts += [t.example_prompt for t in TEMPLATES.values() if t.example_prompt]
    assert len(prompts) > 300, len(prompts)       # 282 eval-set requests, the chips and the example prompts
    assert [p for p in prompts if review.is_fix_request(p)] == []


# ----------------------------------------------------------------------------- HTTP
@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _project(client, message):
    pid = client.post("/api/projects", json={}).json()["project"]["id"]
    r = client.post(f"/api/projects/{pid}/chat", json={"message": message}).json()
    assert r["build"], r
    return pid, r


def test_chat_fix_the_warnings_adds_a_verified_version(client):
    pid, r = _project(client, "an enclosure 80 x 50 x 30 mm with 1 mm walls")
    assert r["build"]["spec"]["params"]["wall"] == 1.0 and r["build"]["review"]["auto"] == 1
    r2 = client.post(f"/api/projects/{pid}/chat", json={"message": "fix the warnings"}).json()
    assert r2["version"]["number"] == 2 and r2["version"]["source"] == "fix"
    assert r2["version"]["message"] == "Design review: Wall thickness 1 → 1.6 mm"
    assert r2["build"]["spec"]["params"]["wall"] == 1.6
    meta = r2["reply"]["meta"]
    assert meta["engine"] == "review" and meta["action"] == "fix"           # not labelled as an interpreter, or as AI
    assert meta["changes"] == [{"param": "wall", "label": "Wall thickness", "from": 1.0, "to": 1.6, "unit": "mm"}]
    assert {(row["id"], row["before"]["status"], row["after"]["status"]) for row in meta["review"]["table"]} == {
        ("wall", "fail", "pass"), ("wall_raycast", "warn", "pass")}   # the measured wall: 1.00 mm before, 1.60 after
    assert "rebuilt" in r2["reply"]["content"] and "No warnings or failures are left." in r2["reply"]["content"]
    # the chat shows both sides of the exchange, and the head is the fixed design
    p = client.get(f"/api/projects/{pid}").json()
    assert [m["content"] for m in p["messages"] if m["role"] == "user"][-1] == "fix the warnings"
    assert p["head_version_id"] == r2["version"]["id"]
    # asking again: nothing to fix, and no empty version is added
    r3 = client.post(f"/api/projects/{pid}/chat", json={"message": "make it printable"}).json()
    assert r3["version"] is None and r3["build"] is None
    assert r3["reply"]["content"] == "Design review found nothing to fix: no check has a warning or a failure."
    assert len(client.get(f"/api/projects/{pid}").json()["versions"]) == 2
    # undo is one step back, like any other version
    v1 = p["versions"][0]["id"] if p["versions"][0]["number"] == 1 else p["versions"][-1]["id"]
    back = client.post(f"/api/projects/{pid}/head", json={"version_id": v1}).json()
    assert back["build"]["spec"]["params"]["wall"] == 1.0 and back["build"]["review"]["auto"] == 1


def test_fix_endpoint_one_check_one_option(client):
    pid, r = _project(client, "a 65 mm wheel, 15 mm wide, with an 11 mm round bore")
    items = {i["id"]: i for i in r["build"]["review"]["items"]}
    assert set(items) == {"hub_wall", "orientation"}
    k = next(i for i, o in enumerate(items["hub_wall"]["options"]) if o["changes"][0]["param"] == "bore_diameter")
    assert items["hub_wall"]["options"][k]["ask"]                            # a smaller bore is the user's call…
    r2 = client.post(f"/api/projects/{pid}/fix", json={"check_id": "hub_wall", "option": k,
                                                       "expect": items["hub_wall"]["options"][k]["text"]}).json()
    assert r2["build"]["spec"]["params"]["bore_diameter"] == pytest.approx(9.9)   # …and is applied when they make it
    assert r2["build"]["spec"]["params"]["hub_diameter"] == 14.0
    assert r2["outcome"]["applied"] and [s["id"] for s in r2["outcome"]["steps"]] == ["hub_wall"]
    assert {i["id"] for i in r2["build"]["review"]["items"]} == {"orientation"}   # the other warning is still there
    r3 = client.post(f"/api/projects/{pid}/fix", json={}).json()             # "fix all"
    assert r3["build"]["spec"]["params"]["web_position"] == "flush" and r3["build"]["review"]["issues"] == 0
    assert r3["version"]["number"] == 3


def test_fix_without_a_design_and_stateless_fix(client):
    pid = client.post("/api/projects", json={}).json()["project"]["id"]
    assert client.post(f"/api/projects/{pid}/fix", json={}).status_code == 400
    assert client.post("/api/projects/nope/fix", json={}).status_code == 404
    r = client.post("/api/review/fix", json={"spec": spec_of("bearing_housing", style="flange_square", flange_size=50.0, wall=2.0)}).json()
    assert r["build"]["spec"]["params"]["wall"] == 3.0 and r["outcome"]["applied"]
    assert client.post("/api/review/fix", json={"spec": {"template": "enclosure", "params": {"wall": 0.1}}}).status_code == 422


def test_another_workspace_cannot_fix_my_project(client):
    pid, _ = _project(client, "an enclosure 80 x 50 x 30 mm with 1 mm walls")
    r = client.post(f"/api/projects/{pid}/fix", json={}, headers={"X-Forge-Client": "b" * 32})
    assert r.status_code == 404
