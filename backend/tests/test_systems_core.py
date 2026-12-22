"""FORGE Systems, core: expressions, the dependency graph and its transaction, the hardware
library, interface frames, placement and the measured checks. Runs in well under a minute."""
import copy

import cadquery as cq
import numpy as np
import pytest

from forge import assembly as asm
from forge.systems import expr, graph
from forge.systems.build import assemble, check_for_change
from forge.systems.frames import Interface, frame_error, mate_transform
from forge.systems.graph import SystemError_, apply_change, resolve
from forge.systems.interfaces import TEMPLATE_INTERFACES, template_interfaces
from forge.systems.library import LIBRARY
from forge.systems.spec import SystemSpec
from forge.templates import TEMPLATES


# ------------------------------------------------------------------------------ expressions
def test_expr_arithmetic_and_refs():
    get = {"motor.shaft_diameter": 5.0, "w.width": 15.0, "w.bore_type": "round"}.__getitem__
    assert expr.evaluate("motor.shaft_diameter + 0.2", get) == pytest.approx(5.2)
    assert expr.evaluate("max(motor.shaft_diameter * 2, w.width / 3) - 1", get) == pytest.approx(9.0)
    assert expr.evaluate("-abs(-w.width)", get) == -15.0
    assert expr.evaluate("w.bore_type", get) == "round"
    assert expr.refs("min(a.x, b.y) + a.x") == {"a.x", "b.y"}


@pytest.mark.parametrize("bad", ["__import__('os').system('true')", "a.x ** 2", "a.x.y", "open('f')", "a", "[1]",
                                 "a.x if 1 else 2", "lambda: 1", "", "a.x; b.y", "True", "a.x @ b.y", "min()"])
def test_expr_refuses_everything_else(bad):
    with pytest.raises(expr.ExprError):
        expr.refs(bad)


def test_expr_text_in_arithmetic_and_zero_division():
    with pytest.raises(expr.ExprError):
        expr.evaluate("a.kind + 1", {"a.kind": "round"}.__getitem__)
    with pytest.raises(expr.ExprError):
        expr.evaluate("1 / a.x", {"a.x": 0.0}.__getitem__)


# ------------------------------------------------------------------------------ a small system
def drive() -> dict:
    """A NEMA 17 motor on a plate's edge is not modelled here: just the motor, a wheel on its
    shaft and a bearing whose bore follows the shaft. Enough for links, mates and checks."""
    return {
        "kind": "system", "name": "Motor and wheel", "ground": "motor",
        "parts": [
            {"id": "motor", "hardware": "nema17", "params": {"shaft_length": 24}},
            {"id": "wheel", "template": "wheel", "params": {"diameter": 65, "width": 15, "bore_type": "round",
                                                            "hub_diameter": 14}},
        ],
        "links": [
            {"set": "wheel.bore_diameter", "to": "motor.shaft_diameter", "why": "the wheel sits on the motor shaft"},
            {"set": "wheel.hub_diameter", "to": "max(14, wheel.bore_diameter * 2.4)"},
        ],
        "mates": [
            {"a": "motor.shaft", "b": "wheel.bore", "kind": "align", "offset": "motor.shaft_length - wheel.width / 2",
             "title": "Wheel on the motor shaft"},
        ],
    }


def test_links_resolve_in_dependency_order():
    s = drive()
    s["links"].reverse()  # the order they are written in must not matter
    res = resolve(s)
    assert res.ok, res.errors
    assert res.values["wheel"]["bore_diameter"] == 5.0
    assert res.values["wheel"]["hub_diameter"] == 14.0
    assert res.order == ["wheel.bore_diameter", "wheel.hub_diameter"]
    assert graph.downstream(res, "motor.shaft_diameter") == ["wheel.bore_diameter", "wheel.hub_diameter"]
    assert res.canonical()["parts"][1]["params"]["bore_diameter"] == 5.0


def test_cycle_is_refused_by_name():
    s = drive()
    s["links"] = [{"set": "wheel.bore_diameter", "to": "wheel.hub_diameter / 2"},
                  {"set": "wheel.hub_diameter", "to": "wheel.width"},
                  {"set": "wheel.width", "to": "wheel.bore_diameter * 3"}]
    res = resolve(s)
    assert not res.ok
    msg = " ".join(res.errors)
    assert "circle" in msg and "wheel.bore_diameter" in msg and "wheel.hub_diameter" in msg and "wheel.width" in msg
    assert graph.find_cycle({"a": {"b"}, "b": {"c"}, "c": set()}) is None
    assert graph.find_cycle({"a": {"a"}}) == ["a", "a"]


@pytest.mark.parametrize("link,word", [
    ({"set": "motor.shaft_diameter", "to": "8"}, "fixed by the hardware"),
    ({"set": "wheel.nonsense", "to": "8"}, "not a parameter"),
    ({"set": "ghost.width", "to": "8"}, "no part"),
    ({"set": "wheel.width", "to": "motor.torque"}, "doesn't exist"),
    ({"set": "wheel.bore_diameter", "to": "6"}, "Two links"),
    ({"set": "wheel.width", "to": "motor.shaft_diameter ** 2"}, "allowed"),
])
def test_bad_links_are_refused_with_a_reason(link, word):
    s = drive()
    s["links"].append(link)
    res = resolve(s)
    assert not res.ok and any(word in e for e in res.errors), res.errors


def test_a_link_cannot_push_a_part_past_its_own_rules():
    s = drive()
    s["links"][1] = {"set": "wheel.hub_diameter", "to": "wheel.diameter + 10"}  # hub wider than the wheel
    res = resolve(s)
    assert not res.ok and "set by a link" in res.errors[0]


def test_spec_validation():
    for bad in ({"parts": []},
                {"parts": [{"id": "a", "template": "wheel"}, {"id": "a", "template": "wheel"}]},
                {"parts": [{"id": "a", "template": "wheel", "hardware": "nema17"}]},
                {"parts": [{"id": "a"}]},
                {"parts": [{"id": "a", "hardware": "nema99"}]},
                {"parts": [{"id": "A b", "template": "wheel"}]},
                {"parts": [{"id": "a", "template": "wheel"}], "ground": "b"}):
        with pytest.raises(ValueError):
            SystemSpec.model_validate({"kind": "system", **bad})


# ------------------------------------------------------------------------------ library
def test_every_library_item_has_a_source_and_builds():
    assert LIBRARY
    for item in LIBRARY.values():
        assert item.source.strip(), item.id
        vals, errs = item.resolve({})
        assert not errs
        comps = item.build(vals)
        assert comps and all(c.shape.isValid() and c.purchased and c.reference for c in comps)
        assert sum(1 for c in comps if c.bom_name != "") == 1, "one BOM line per purchased item"


def test_library_numbers_are_the_ones_already_cited_in_the_templates():
    from forge.templates.bearing_housing import BEARINGS
    from forge.templates.motor_mount import NEMA17

    n = LIBRARY["nema17"].props
    assert (n["flange"], n["bolt_square"], n["pilot_diameter"], n["shaft_diameter"]) == (
        NEMA17["flange"], NEMA17["bolt_square"], NEMA17["pilot_d"], NEMA17["shaft_d"])
    for code, (d, D, B) in BEARINGS.items():
        p = LIBRARY[f"bearing_{code}"].props
        assert (p["bore_diameter"], p["outer_diameter"], p["width"]) == (d, D, B)
    _, errs = LIBRARY["nema17"].resolve({"shaft_diameter": 8})
    assert errs and "fixed" in errs[0]


# ------------------------------------------------------------------------------ interfaces on the solids
def _check_interface(i: Interface, comps) -> None:
    shape = next((c.shape for c in comps if c.name == i.component), comps[0].shape)
    f = i.matrix()
    if i.kind in ("shaft", "bore", "hole"):
        me = {"origin": f[:3, 3], "axis": f[:3, 2]}
        hits = [c for c in asm.cylinders(shape) if abs(c["radius"] - i.diameter / 2) <= 1e-6
                and max(asm.axis_offset(me, c)) <= 1e-6]
        assert hits, f"{i.name}: no Ø{i.diameter:g} cylinder on its axis"
    else:
        on = f @ np.array([i.probe[0], i.probe[1], 0.0, 1.0])
        out = f @ np.array([i.probe[0], i.probe[1], 0.01, 1.0])
        inn = f @ np.array([i.probe[0], i.probe[1], -0.01, 1.0])
        v = cq.Vertex.makeVertex(*on[:3])
        assert asm.min_distance(shape, v) <= 1e-6, f"{i.name}: its probe point is not on the solid"
        assert not asm._inside(shape, cq.Vector(*out[:3])), f"{i.name}: its normal points into the part"
        assert asm._inside(shape, cq.Vector(*inn[:3])), f"{i.name}: there is no material behind it"


def test_every_library_interface_lies_on_its_solid():
    for item in LIBRARY.values():
        vals, _ = item.resolve({})
        names = [i.name for i in item.interfaces(vals)]
        assert len(names) == len(set(names))
        for i in item.interfaces(vals):
            _check_interface(i, item.build(vals))


@pytest.mark.parametrize("tid,params", [
    ("wheel", {}), ("wheel", {"bore_type": "round", "hub_extension": 6, "bore_diameter": 8}),
    ("wheel", {"bore_type": "hex", "bore_diameter": 6}),
    ("mounting_plate", {}), ("mounting_plate", {"pattern": "grid", "center_hole_diameter": 12, "edge_chamfer": 1}),
    ("mounting_plate", {"pattern": "circular", "corner_holes": False, "thickness": 8}),
])
def test_every_template_interface_lies_on_its_solid(tid, params):
    assert tid in TEMPLATE_INTERFACES
    p, errs = TEMPLATES[tid].resolve(params)
    assert not errs
    comps = TEMPLATES[tid].build(p)
    ifaces = template_interfaces(tid, p)
    assert ifaces and len({i.name for i in ifaces}) == len(ifaces)
    for i in ifaces:
        if i.kind == "bore" and p.get("bore_type") == "hex":
            continue  # a hexagonal bore has no cylinder to find
        _check_interface(i, comps)


def test_mate_transform_puts_one_frame_on_the_other():
    fa = Interface("a", "face", (10, 0, 5), z=(1, 0, 0), x=(0, 1, 0)).matrix()
    fb = Interface("b", "face", (0, 3, 0), z=(0, 0, 1)).matrix()
    for kind in ("align", "against"):
        t = mate_transform(fa, fb, kind, 2.5, 30.0)
        assert np.allclose(t[:3, :3] @ t[:3, :3].T, np.eye(3)) and np.linalg.det(t[:3, :3]) == pytest.approx(1.0)
        e = frame_error(fa, t @ fb, kind, 2.5, 30.0)
        assert max(e.values()) < 1e-9
        z = (t @ fb)[:3, 2]
        assert np.allclose(z, [1, 0, 0] if kind == "align" else [-1, 0, 0])


# ------------------------------------------------------------------------------ build and measure
def test_the_system_builds_and_every_number_is_measured():
    built = assemble(drive())
    assert not built.failing, built.checks
    assert [c["id"] for c in built.checks] == ["mates", "interference", "retention"]
    m = built.mates[0]
    assert m["ok"] and m["placed"] and m["solid"]["kind"] == "fit"
    # Ø5 shaft in a Ø5.1 bore: the wheel template adds its 0.1 mm clearance to the linked 5 mm
    assert m["solid"]["measured"]["diametral_clearance_mm"] == pytest.approx(0.1, abs=1e-9)
    assert m["solid"]["measured"]["axis_offset_mm"] <= 1e-9
    # the wheel's far face is flush with the end of the 24 mm shaft
    wheel = next(c for c in built.components if c.name == "wheel")
    bb = wheel.shape.BoundingBox()
    assert (bb.zmin, bb.zmax) == (pytest.approx(9.0), pytest.approx(24.0))
    assert built.interference["pairs_checked"] == 3 and not built.interference["clashes"]
    # mass: the wheel's own volume × PLA; the motor has none on record and says so
    vol = TEMPLATES["wheel"].build(built.resolved.values["wheel"])[0].shape.Volume()
    assert built.mass["made_g"] == pytest.approx(vol / 1000 * 1.24, rel=1e-6)
    assert built.mass["without_mass"] == ["motor"]
    assert built.mass["center_of_gravity"][2] == pytest.approx(16.5, abs=0.5)
    s = built.summary()
    assert s["parts"][0]["source"].startswith("NEMA ICS 16") and s["parts"][1]["source"] is None
    import json
    json.dumps(s)


def test_a_clash_is_found_whatever_caused_it():
    s = drive()
    s["mates"][0]["offset"] = -3  # the wheel pushed through the mounting face into the motor
    built = assemble(s)
    assert [c["id"] for c in built.failing] == ["interference"]
    assert {built.interference["clashes"][0]["a"], built.interference["clashes"][0]["b"]} == {"motor/Motor", "wheel"}


def test_a_d_bore_on_a_round_shaft_is_caught_as_an_overlap():
    s = drive()
    s["parts"][1]["params"]["bore_type"] = "d_shaft"
    built = assemble(s)
    assert any(c["id"] == "interference" for c in built.failing)


def test_a_shaft_too_big_for_its_bore_fails_the_mate():
    s = drive()
    s["links"] = []
    s["parts"][1]["params"]["bore_diameter"] = 4.0
    built = assemble(s)
    assert not built.mates[0]["ok"] and "larger than the hole" in built.mates[0]["detail"]


def test_a_mate_that_closes_a_loop_is_measured_not_trusted():
    s = drive()
    s["parts"].append({"id": "bearing", "hardware": "bearing_625"})
    s["mates"].append({"a": "motor.shaft", "b": "bearing.bore", "offset": 5.0, "title": "Bearing on the shaft"})
    s["mates"].append({"a": "bearing.side_a", "b": "wheel.hub_back", "kind": "against", "title": "Wheel against the bearing"})
    built = assemble(s)  # bearing spans z 2.5…7.5, the wheel starts at 9: they don't touch
    loop = built.mates[2]
    assert not loop["placed"] and not loop["ok"] and loop["frame"]["origin_mm"] == pytest.approx(1.5)
    assert any(c["id"] == "mates" and c["status"] == "fail" for c in built.checks)
    s["mates"][1]["offset"] = 6.5  # now the bearing's face is at z = 9
    built = assemble(s)
    assert built.mates[2]["ok"] and built.mates[2]["solid"]["kind"] == "contact"
    assert not built.failing


def test_unplaced_and_unknown_are_refused():
    s = drive()
    s["parts"].append({"id": "bearing", "hardware": "bearing_608"})
    with pytest.raises(SystemError_, match="not joined"):
        assemble(s)
    s = drive()
    s["mates"][0]["b"] = "wheel.axle"
    with pytest.raises(SystemError_, match="no interface 'axle'"):
        assemble(s)


def test_placement_does_not_depend_on_which_side_is_grounded():
    a = assemble(drive())
    s = drive()
    s["ground"] = "wheel"
    b = assemble(s)
    rel_a = np.linalg.inv(a.parts["motor"].transform) @ a.parts["wheel"].transform
    rel_b = np.linalg.inv(b.parts["motor"].transform) @ b.parts["wheel"].transform
    assert np.allclose(rel_a, rel_b, atol=1e-12)
    assert not b.failing


# ------------------------------------------------------------------------------ the transaction
def shaft_system() -> dict:
    """A bearing fixes the shaft size; the wheel's bore and hub follow it."""
    return {
        "kind": "system", "name": "Idler", "ground": "bearing",
        "parts": [{"id": "bearing", "hardware": "bearing_625"},
                  {"id": "wheel", "template": "wheel", "params": {"bore_type": "round", "bore_clearance": 0.0}},
                  {"id": "plate", "template": "mounting_plate", "params": {"corner_holes": False}}],
        "links": [{"set": "wheel.bore_diameter", "to": "bearing.outer_diameter"},
                  {"set": "wheel.hub_diameter", "to": "wheel.bore_diameter + 8"},
                  {"set": "plate.center_hole_diameter", "to": "bearing.bore_diameter + 0.4"}],
        "mates": [{"a": "bearing.outer", "b": "wheel.bore", "offset": "bearing.width / 2"},
                  {"a": "bearing.side_b", "b": "plate.top", "kind": "against", "offset": "wheel.width / 2"}],
    }


def test_swapping_hardware_updates_everything_downstream_and_nothing_else():
    s = shaft_system()
    ch = apply_change(s, [{"part": "bearing", "hardware": "bearing_608"}], check_for_change)
    assert ch.ok, ch.errors
    after = {c["ref"]: (c["before"], c["after"]) for c in ch.changed}
    assert after["wheel.bore_diameter"] == (16.0, 22.0)
    assert after["wheel.hub_diameter"] == (24.0, 30.0)
    assert after["plate.center_hole_diameter"] == (5.4, 8.4)
    assert {r.split(".")[0] for r in after} == {"bearing", "wheel", "plate"}
    assert not [r for r in after if r.startswith("plate.") and r != "plate.center_hole_diameter"]
    assert ch.spec["parts"][0]["hardware"] == "bearing_608"
    assert not ch.result.failing and ch.result.mates[0]["solid"]["measured"]["diametral_clearance_mm"] == pytest.approx(0)


def test_a_change_that_breaks_a_part_rolls_back():
    s = shaft_system()
    before = copy.deepcopy(SystemSpec.model_validate(s).model_dump())
    # a 6204 is 47 mm across: the hub would be 55 mm, wider than the 65 mm wheel's rim allows
    ch = apply_change(s, [{"part": "bearing", "hardware": "bearing_6204"}], check_for_change)
    assert not ch.ok and ch.spec == before
    assert "wheel" in ch.errors[0] and "set by a link" in ch.errors[0]


def test_a_change_that_builds_but_fails_a_check_rolls_back():
    s = shaft_system()
    before = SystemSpec.model_validate(s).model_dump()
    ch = apply_change(s, [{"part": "wheel", "param": "bore_clearance", "value": 0.0},
                          {"part": "plate", "param": "thickness", "value": 4.0}], check_for_change)
    assert ch.ok and not ch.changed  # nothing differs from what was there
    # the wheel is centred on the bearing (z −7.5 … 7.5); the plate's top is at −2.5 − gap
    s2 = copy.deepcopy(s)
    s2["mates"][1]["offset"] = "plate.thickness * 2 - 2"
    ok = apply_change(s2, [{"part": "plate", "param": "thickness", "value": 5.0}], check_for_change)
    assert ok.ok and ok.spec["parts"][2]["params"]["thickness"] == 5.0   # gap 8 mm: clear
    bad = apply_change(s2, [{"part": "plate", "param": "thickness", "value": 3.0}], check_for_change)
    assert not bad.ok and "Interference" in bad.errors[0]                # gap 4 mm: 1 mm into the wheel
    assert bad.changed == [{"ref": "plate.thickness", "before": 4.0, "after": 3.0, "via": None}]
    assert bad.spec == SystemSpec.model_validate(s2).model_dump() and bad.spec != before


def test_a_driven_parameter_cannot_be_edited_directly():
    ch = apply_change(shaft_system(), [{"part": "wheel", "param": "bore_diameter", "value": 9}])
    assert not ch.ok and "follows a link" in ch.errors[0]
    ch = apply_change(shaft_system(), [{"part": "wheel", "hardware": "bearing_608"}])
    assert not ch.ok and "made part" in ch.errors[0]
    ch = apply_change(shaft_system(), [{"part": "nobody", "param": "x", "value": 1}])
    assert not ch.ok
