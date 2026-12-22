"""PRINTING.md and print/ in the build package (systems/printing.py): each measurement against a
hand calculation, then the three example systems."""
from __future__ import annotations

import io
import math
import zipfile

import cadquery as cq
import numpy as np
import pytest

from forge import engine
from forge.materials import MATERIALS
from forge.systems import examples, package, printing
from forge.systems.build import assemble
from forge.systems.spec import SystemSpec


def box(x, y, z):
    return cq.Workplane("XY").box(x, y, z, centered=(True, True, False))


def bracket(hole=0.0):
    """An L: base 50 × 30 × 4, upright 4 × 30 × 40 tall. `hole`: a hole through the upright, along x."""
    w = cq.Workplane("XZ").polyline([(0, 0), (50, 0), (50, 4), (4, 4), (4, 40), (0, 40)]).close().extrude(-30)
    return w.cut(cq.Workplane("YZ").center(15, 22).circle(hole / 2).extrude(10)) if hole else w


def way(tried, label):
    return next(t for t in tried if t["label"].startswith(label))


# ------------------------------------------------------------------ which way up
def test_a_plate_lies_flat():
    for shape in (box(100, 60, 5), box(5, 100, 60), box(60, 5, 100)):
        best = printing.orientations(shape.val())[0]
        assert sorted(best["size"]) == pytest.approx([5, 60, 100]) and best["size"][2] == pytest.approx(5)
        assert best["contact"] == pytest.approx(6000) and best["support"] == 0


def test_a_plate_with_a_hole_through_its_edge_still_lies_flat():
    plate = box(100, 60, 6).cut(cq.Workplane("XZ").center(0, 3).circle(1.5).extrude(100, both=True))
    best = printing.orientations(plate.val())[0]
    assert best["size"][2] == pytest.approx(6) and best["upright"] == 0 and best["holes"] == 1


def test_the_overhang_of_an_l_bracket_by_hand():
    tried = printing.orientations(bracket().val())
    assert way(tried, "+Z")["support"] == 0 and way(tried, "+Z")["contact"] == pytest.approx(50 * 30)
    # upside down it stands on the end of the upright (4 × 30), the base (46 × 30) in the air
    down = way(tried, "−Z")
    assert down["contact"] == pytest.approx(4 * 30) and down["support"] == pytest.approx(46 * 30)
    assert down["spots"] == [{"area": pytest.approx(1380), "from": pytest.approx(36), "to": pytest.approx(36)}]
    # on its side nothing overhangs: the L itself is on the bed
    side = way(tried, "+Y")
    assert side["support"] == 0 and side["contact"] == pytest.approx(50 * 4 + 36 * 4)


def test_a_large_hole_lying_on_its_side_needs_support_and_decides_the_way_up():
    tried = printing.orientations(bracket(20).val())
    # the quarter of the hole's wall at the top: π · 20 / 4 · 4 mm thick
    assert way(tried, "+Z")["support"] == pytest.approx(math.pi * 20 / 4 * 4, rel=0.06)
    assert tried[0]["label"] == "+X up" and tried[0]["support"] == 0 and tried[0]["upright"] == 1
    small = way(printing.orientations(bracket(6).val()), "+Z")
    assert small["support"] == 0 and small["crowns"] == pytest.approx(math.pi * 6 / 4 * 4, rel=0.1)


@pytest.mark.parametrize("run, area", [(10.0, 0.0), (10.5, 20 * math.hypot(10, 10.5))])
def test_a_slope_of_exactly_45_degrees_does_not_count_and_one_past_it_does(run, area):
    s = cq.Workplane("XZ").polyline([(0, 0), (20, 0), (20 + run, 10), (20 + run, 12), (0, 12)]).close().extrude(20)
    assert way(printing.orientations(s.val()), "+Z")["support"] == pytest.approx(area)


def test_a_part_on_a_slanted_base_is_laid_on_it():
    block = box(60, 40, 30).rotate((0, 0, 0), (1, 2, 3), 33).val()
    best = printing.orientations(block)[0]
    assert best["size"] == pytest.approx([60, 40, 30], abs=1e-3) or best["size"] == pytest.approx([40, 60, 30], abs=1e-3)
    assert best["contact"] == pytest.approx(2400, rel=1e-4)


def test_the_closed_end_of_a_small_hole_needs_no_support_and_a_wide_one_does():
    for d, support, crowns in ((6, 0, math.pi * 9), (12, math.pi * 36, 0)):
        cup = box(40, 40, 20).faces("<Z").workplane().circle(d / 2).cutBlind(-10)
        t = way(printing.orientations(cup.val()), "+Z")
        assert t["support"] == pytest.approx(support, rel=0.02) and t["crowns"] == pytest.approx(crowns, rel=0.02)


def test_a_part_that_would_stand_on_a_narrow_foot_is_marked():
    best = printing.orientations(cq.Workplane("XY").circle(4.5).extrude(60).val())[0]
    assert best["size"][2] == pytest.approx(60) and best["flat"] and not best["steady"]   # lying down it touches along a line


# ------------------------------------------------------------------ the bed
def test_a_part_taller_or_longer_than_the_bed_does_not_fit():
    assert printing.fits((170, 120, 6), (180, 180, 180)) and printing.fits((120, 170, 6), (180, 125, 100))
    assert not printing.fits((170, 120, 6), (150, 150, 150))
    assert not printing.fits((20, 20, 101), (180, 180, 100))
    cube = box(120, 120, 120).val()
    assert not any(t["fits"] for t in printing.orientations(cube, (200, 200, 100)))


def test_a_way_up_that_fits_is_preferred():
    rod = box(100, 30, 25).val()
    assert printing.orientations(rod)[0]["size"][2] == pytest.approx(25)
    tall = printing.orientations(rod, (60, 60, 150))[0]
    assert tall["fits"] and tall["size"][2] == pytest.approx(100)


# ------------------------------------------------------------------ holes, and parts that are the same
def test_round_holes_are_found_and_fillets_and_bosses_are_not():
    s = box(40, 40, 10).edges("|Z").fillet(3).faces(">Z").workplane().hole(5).faces(">Z").workplane().center(12, 0).circle(3).extrude(5)
    s = s.cut(cq.Workplane("XY").center(-12, 0).slot2D(10, 4).extrude(10))
    got = printing.holes(s.val())
    assert [(round(h["diameter"], 6), round(h["depth"], 6)) for h in got] == [(5, 10)]
    ends = box(10, 10, 30).faces(">Z").workplane().circle(1).cutBlind(-8).faces("<Z").workplane().circle(1).cutBlind(-8)
    assert sorted(round(h["depth"], 6) for h in printing.holes(ends.val())) == [8, 8]   # one axis, two holes


def test_the_same_solid_is_recognised_turned_but_not_mirrored_or_changed():
    # three different legs along three axes: a corner with a left and a right hand
    a = box(30, 4, 4).union(box(4, 20, 4).translate((0, 10, 0))).union(box(4, 4, 12)).translate((3, 1, 2))
    assert printing.same_solid(a.val(), a.translate((50, 0, 7)).val())
    assert printing.same_solid(a.val(), a.rotate((0, 0, 0), (0, 0, 1), 90).rotate((0, 0, 0), (1, 0, 0), 180).val())
    b = box(30, 4, 4).translate((15, 0, 0)).union(box(4, 20, 4).translate((0, 10, 0))).union(box(4, 4, 12))
    assert not printing.same_solid(b.val(), b.mirror("XY").val())
    drilled = [box(40, 20, 5).faces(">Z").workplane().center(x, 0).hole(4).val() for x in (10, 11)]
    assert drilled[0].Volume() == pytest.approx(drilled[1].Volume()) and not printing.same_solid(*drilled)


# ------------------------------------------------------------------ the examples
@pytest.fixture(scope="module", params=["robot_chassis", "gear_reduction", "gripper"])
def packed(request):
    built = assemble(SystemSpec.model_validate(getattr(examples, request.param)()))
    data, report, _ = package.build_package(built)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return request.param, built, {n: z.read(n) for n in z.namelist()}, report


WANT = {"robot_chassis": {"PRINT_1x_deck", "PRINT_2x_skid_front", "PRINT_2x_bracket_l", "PRINT_2x_wheel_l"},
        "gear_reduction": {"PRINT_1x_back", "PRINT_1x_front", "PRINT_1x_pinion", "PRINT_1x_gear", "PRINT_1x_sleeve", "PRINT_4x_spacer_1"},
        "gripper": {"PRINT_1x_back", "PRINT_1x_front", "PRINT_1x_gear_a", "PRINT_1x_gear_b", "PRINT_2x_finger_a", "PRINT_4x_spacer_1"}}


def test_the_package_has_one_file_for_each_different_printed_part(packed):
    name, built, files, report = packed
    assert report["ok"] and {n for n in files if n.startswith("print/")} == {f"print/{n}.stl" for n in WANT[name]}
    printed = sorted(p.id for p in built.parts.values() if p.kind == "made" and p.material == "petg")
    assert sorted(i for e in report["print"]["parts"] for i in e["ids"]) == printed
    assert report["print"]["all_fit"] and report["print"]["bed_mm"] == [180, 180, 180]
    assert "see PRINTING.md" in files["ASSEMBLY.md"].decode()


def test_each_print_file_is_the_part_resting_on_the_bed(packed, tmp_path):
    _, built, files, report = packed
    for e in report["print"]["parts"]:
        (tmp_path / "p.stl").write_bytes(files[e["file"]])
        P, I = engine.read_stl(str(tmp_path / "p.stl"))
        assert P[:, 2].min() == pytest.approx(0, abs=1e-4) and np.ptp(P, axis=0) == pytest.approx(e["size_mm"], abs=0.1)
        # not mirrored: the signed volume is the part's own
        assert engine.mesh_signed_volume(P, I) == pytest.approx(built.parts[e["ids"][0]].components[0].shape.Volume(), rel=0.005)


def test_the_text_says_what_was_measured_and_what_is_an_estimate(packed):
    name, built, files, report = packed
    md = files["PRINTING.md"].decode()
    assert "don't print those" in md and "No print time is given" in md and "None of these parts has been printed" in md
    assert "(estimate)" in md and "20 % infill" in md and "PETG 1.27 g/cm³" in md
    for e in report["print"]["parts"]:
        assert md.count(f"| {e['file']} | {len(e['ids'])} |") == 1
    if name == "robot_chassis":
        assert "Largest footprint: Deck, 170.0 × 120.0 mm." in md
        assert "4 × Ø2.5 mm hole, 6.0 mm deep, for an M3 screw" in md
        assert "Ø22.30 mm opening for the motor (Ø22.00 mm): modelled 0.30 mm larger" in md
        assert "Ø5.30 mm bore for a Ø5.00 mm shaft (motor): modelled 0.30 mm larger" in md
        assert "run an M3×8 socket head screw slowly in and out again" in md and "The Ø6 mm hole in the rim is the way in; it is 43 mm" in md
        assert "Not printed" not in md
        # the wheel lies on its flush web: Ø90 less the bore on the bed, and nothing in the whole base needs support
        assert not any(e["supports"] for e in report["print"]["parts"]) and "Supports: yes" not in md
        assert "its `hub_back` face on the bed; 6327 mm² touches the bed" in md
    else:
        shaft_material = MATERIALS[built.resolved.spec.part("shaft").made_of]["name"]       # the gripper's shaft is machined, not printed
        if name == "gear_reduction":     # its shaft is bought (a purchased line of the BOM), so nothing here is left unprinted
            assert built.parts["shaft"].bought and "Not printed" not in md and shaft_material not in md
        else:
            assert "Not printed: " in md and shaft_material in md
        assert "Ø16.00 mm 4.0 mm deep seat for the back bearing (Ø16.00 mm): modelled at the same size" in md


def test_bearing_seats_open_upward(packed):
    name, built, _, _ = packed
    if name == "robot_chassis":
        pytest.skip("no bearings")
    up = {e["ids"][0]: e["best"]["up"][2] for e in printing.plan(built)}
    assert up["back"] == 1 and up["front"] == -1   # the two seats face each other; neither prints over a 1 mm lip in the air


def test_filament_follows_its_formula(packed):
    _, built, _, _ = packed
    e = printing.plan(built)[0]
    shape = built.parts[e["ids"][0]].components[0].shape
    used = shape.Area() * 1.2 + 0.2 * (shape.Volume() - shape.Area() * 1.2)
    assert e["filament"]["filament_mass_g"] == pytest.approx(used / 1000 * 1.27)
    assert e["filament"]["filament_length_m"] == pytest.approx(used / (math.pi * 0.875 ** 2) / 1000)


def test_a_smaller_bed_is_reported_as_too_small_and_changes_no_file_check(packed):
    name, built, _, _ = packed
    if name != "robot_chassis":
        pytest.skip("one system is enough")
    data, report, _ = package.build_package(built, bed=(150, 150, 150))
    md = zipfile.ZipFile(io.BytesIO(data)).read("PRINTING.md").decode()
    assert report["ok"] and not report["print"]["all_fit"]
    assert [e["ids"] for e in report["print"]["parts"] if not e["fits"]] == [["deck"]]
    assert "| print/PRINT_1x_deck.stl | 1 | PETG | 170.0 × 120.0 | 6.0 | NO |" in md
    assert "DOES NOT FIT a 150.0 × 150.0 × 150.0 mm bed" in md
