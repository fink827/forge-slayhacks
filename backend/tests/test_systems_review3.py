"""Findings of the third systems review (2026-12-08), each written as a test before the code changed."""
import io
import math
import zipfile

import cadquery as cq
import numpy as np
import pytest

from forge.systems import examples, export, expr, package, running, strength
from forge.systems.build import assemble, check_for_change
from forge.systems.graph import apply_change


def _check(b, cid):
    return next(c for c in b.checks if c["id"] == cid)


def _block(s, host, centre_in_rotor, rotor, side=1.0):
    """`s` with a fixed cube of this side, its centre given in the frame of `rotor`'s bore."""
    b = assemble(s)
    f = b.parts[rotor].transform @ b.parts[rotor].interfaces["bore"].matrix()
    centre = (f @ [*centre_in_rotor, 1])[:3]
    h = b.parts[host].transform @ b.parts[host].interfaces["top"].matrix()
    at = h[:3, :3].T @ (centre - h[:3, 3])
    s["parts"].append({"id": "stop", "template": "custom", "material": "petg", "params": {"length": side, "width": side, "height": side}})
    s["mates"].append({"a": f"{host}.top", "b": "stop.bottom", "kind": "align", "dx": float(at[0]), "dy": float(at[1]), "offset": float(at[2] - side / 2)})
    return assemble(s)


# ---------------------------------------------------------------- 1: what a turning part runs into
def _grooved():
    s = examples.robot_chassis()
    for p in s["parts"]:
        if p["id"].startswith("wheel"):
            p["params"].update(traction_grooves=4, traction_groove_width=3, traction_groove_depth=2)
    return s


def test_a_block_in_a_wheels_groove_is_hit_when_it_turns():
    c = _check(b := _block(_grooved(), "deck", (44.5, 0, 0), "wheel_l"), "interference")
    assert b.interference["clashes"] == []                     # as built nothing overlaps
    assert c["status"] == "fail" and "wheel_l hits stop" in c["detail"] and {"wheel_l", "stop"} <= set(c["parts"])
    assert c in b.failing                                      # so a change that leads here is refused


def test_a_block_between_the_pinions_teeth_is_hit_when_it_turns():
    c = _check(_block(examples.gear_reduction(), "back", (0, 14.25, 5), "pinion"), "interference")
    assert c["status"] == "fail" and "pinion hits stop" in c["detail"]


def test_a_block_in_the_wheels_open_side_is_clear():
    """Inside the rim, beside the hub and outside the web: within the wheel's outline, but never touched."""
    c = _check(_block(examples.robot_chassis(), "deck", (24, 0, 4), "wheel_l", 4.0), "interference")
    assert c["status"] == "pass" and "Nothing fixed is in the way" in c["detail"]


def _shadow(shape, *z):
    return running.shadow(*running.mesh(shape, np.eye(4)), np.array(z, dtype=float))


def test_the_shadow_by_hand():
    # a disc Ø20 with a Ø6 bore, and a Ø2 hole 7 from the axis: the hole disappears as it turns
    disc = cq.Workplane("XY").circle(10).circle(3).extrude(4).cut(cq.Workplane("XY").center(7, 0).circle(1).extrude(4)).val()
    (one,), = [_shadow(disc, 2)[0]],
    assert len(one) == 1 and one[0] == pytest.approx((3, 10), abs=0.03)
    # a 2 mm cube centred 5 from the axis: from 4 to the far corner; a solid bar over the axis: from 0
    assert _shadow(cq.Workplane("XY", origin=(5, 0, 0)).box(2, 2, 2).val(), 0)[0][0] == pytest.approx((4, math.hypot(6, 1)), abs=1e-6)
    assert _shadow(cq.Workplane("XY").box(6, 2, 2).val(), 0)[0][0] == pytest.approx((0, math.hypot(3, 1)), abs=1e-6)


# ---------------------------------------------------------------- 2: skids that never reach the ground
def _high_skids(height, diameter=250):
    s = examples.robot_chassis()
    next(p for p in s["parts"] if p["id"] == "wheel_l")["params"]["diameter"] = diameter
    next(x for x in s["links"] if x["set"] == "skid_front.height")["to"] = height
    return s


def test_skids_that_can_never_touch_do_not_keep_it_from_tipping():
    b = assemble(_high_skids("3"))
    c = _check(b, "stability")
    assert c["status"] == "fail" and "skid_front, skid_rear can never touch the ground" in c["detail"]
    assert _check(b, "ground")["status"] == "warn"


def test_skids_a_long_tilt_away_leave_tipping_unknown():
    # 15 mm short of the ground, about 67 mm from the axle: more than 5° of pitch
    c = _check(b := assemble(_high_skids("wheel_l.diameter / 2 - (bracket_l.upright_height + bracket_l.thickness) / 2 - deck.thickness - 15", 110)), "stability")
    assert c["status"] == "unknown" and "tilt" in c["detail"]
    with pytest.raises(strength.NotDerivable):
        # the payload at one end would need the skid there
        strength.standing_reactions(10.0, np.array([5.0, 0, 0]), [np.array([0.0, 0, 0]), np.array([0.0, 100, 0])],
                                    [{"id": "s", "at": np.array([67.0, 50, 0]), "gap": 15.0}], np.array([0, 0, 1.0]))
    assert b.duty["ground"]["supports"][0]["gap_mm"] == pytest.approx(15)


def test_half_a_millimetre_under_the_skids_is_as_before():
    b = assemble(examples.robot_chassis())
    assert b.duty["stability"]["tip_angle_deg"] == pytest.approx(47.3, abs=0.05) and _check(b, "stability")["status"] == "pass"


# ---------------------------------------------------------------- 3: a second mate that asks for another turn
@pytest.mark.parametrize("angle, ok", [(90, False), (180, False), (0, True)])
def test_a_d_shaft_mate_cannot_ask_for_another_turn(angle, ok):
    s = examples.robot_chassis()
    s["mates"].append(dict(next(m for m in s["mates"] if m["b"] == "wheel_l.bore"), angle=angle))
    b = assemble(s)
    assert b.mates[-1]["ok"] is ok and _check(b, "mates")["status"] == ("pass" if ok else "fail")
    assert ok or f"turned {angle}°" in b.mates[-1]["detail"]


def test_a_round_fit_turned_by_a_second_mate():
    """A round shaft does not stop the wheel turning, but the wheel is not the same turned (its set screw and the
    hole for its key), so a second mate at another angle puts it somewhere else: since the review of [revision omitted]
    (test_systems_rel3.py) a conflict, so which pose holds does not depend on the order of the mates."""
    s = examples.robot_chassis("nema17")
    s["mates"].append(dict(next(m for m in s["mates"] if m["b"] == "wheel_l.bore"), angle=90))
    m = assemble(s).mates[-1]
    assert not m["ok"] and "turned 90° from where another mate placed it" in m["detail"] and "do not allow" not in m["detail"]


# ---------------------------------------------------------------- the medium and low findings
def _box(pid, length=10.0, width=10.0, height=2.0):
    return {"id": pid, "template": "custom", "material": "petg", "params": {"length": length, "width": width, "height": height}}


def _on(a, b, **kw):
    return {"a": a, "b": b, "kind": "against", **kw}


def test_a_link_reads_the_value_the_part_is_built_with():
    s = {"parts": [_box("a"), {"id": "deck", "template": "mounting_plate"}, _box("b")], "mates": [_on("a.top", "deck.bottom"), _on("deck.top", "b.bottom")],
         "links": [{"set": "deck.corner_holes", "to": "a.height - 2"}, {"set": "b.length", "to": "10 + deck.corner_holes"}]}
    ch = apply_change(s, [{"part": "a", "param": "height", "value": 4}], check_for_change)
    assert not ch.ok and "is not a number" in " ".join(ch.errors)


@pytest.mark.parametrize("text", ["1e309", "1e309 - 1e309", "1e200 * 1e200"])
def test_an_expression_must_be_finite(text):
    with pytest.raises(expr.ExprError, match="finite"):
        expr.evaluate(text, lambda _: None)


def test_a_wheels_tyre_is_in_the_package():
    b = assemble({"parts": [{"id": "wheel", "template": "wheel", "params": {"include_tire": True}}]})
    data, report, _ = package.build_package(b)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        md = z.read("PRINTING.md").decode()
    assert report["ok"] and {"parts/wheel.stl", "parts/wheel_tire.stl", "parts/wheel_tire.step", "print/PRINT_1x_wheel_tire.stl"} <= names
    assert "TPU" in md
    tyre = next(r for r in package.bom(b) if r["ids"] == ["wheel_tire"])
    assert tyre["qty"] == 1 and tyre["material"] == "TPU 95A" and tyre["mass_g"] > 0


def test_mated_faces_must_share_area():
    edge = assemble({"parts": [_box("a"), _box("b")], "mates": [_on("a.top", "b.bottom", dx=10)]})
    assert not edge.mates[0]["ok"] and "0.00 mm² of contact" in edge.mates[0]["detail"]
    half = assemble({"parts": [_box("a"), _box("b")], "mates": [_on("a.top", "b.bottom", dx=5)]})
    assert half.mates[0]["ok"] and half.mates[0]["solid"]["measured"]["area_mm2"] == pytest.approx(50)


@pytest.mark.parametrize("outer, inner, ok", [(60, 50, False), (14, 8, True)])
def test_a_mate_to_a_hub_is_not_met_by_the_rim(outer, inner, ok):
    ring = {"id": "ring", "template": "custom", "params": {"base_shape": "tube", "diameter": outer, "inner_diameter": inner, "height": 2}}
    b = assemble({"parts": [{"id": "wheel", "template": "wheel"}, ring], "mates": [_on("wheel.hub_front", "ring.bottom")]})
    assert b.mates[0]["ok"] is ok


def test_a_payload_height_needs_something_to_stand_on():
    s = examples.robot_chassis()
    s["duty"].update(payload_on=None, payload_height=1000)
    c = _check(assemble(s), "stability")
    assert c["status"] == "unknown" and "payload_on" in c["detail"]


def test_the_steps_place_a_part_after_the_one_it_goes_on():
    b = assemble({"parts": [_box(x) for x in "abcd"], "mates": [_on("b.top", "c.bottom"), _on("c.top", "d.bottom"), _on("a.top", "b.bottom")]})
    assert [s["text"].split(":")[0] for s in package.steps(b)] == ["b.bottom on a.top", "c.bottom on b.top", "d.bottom on c.top"]


def test_a_file_written_in_the_wrong_place_is_caught(monkeypatch):
    b = assemble({"parts": [_box("a")]})
    assert export.assembly_step(b)[1]["ok"] and all(f["report"]["ok"] for fmt in ("stl", "step") for f in export.part_files(b, fmt))
    add, write = cq.Assembly.add, cq.exporters.export
    far = cq.Vector(100, 0, 0)
    monkeypatch.setattr(cq.Assembly, "add", lambda self, x, **kw: add(self, x.translate(far) if isinstance(x, cq.Shape) else x, **kw))
    assert not export.assembly_step(b)[1]["ok"]
    monkeypatch.setattr(cq.Assembly, "add", add)
    monkeypatch.setattr(cq.exporters, "export", lambda x, *a, **kw: write(x.translate(far), *a, **kw))
    assert not any(f["report"]["ok"] for fmt in ("stl", "step") for f in export.part_files(b, fmt))
