"""The dimensioned sheet of each made part in drawing.pdf (forge/systems/part_sheets.py)."""
import copy
import dataclasses
import io
import math
import zipfile

import cadquery as cq
import numpy as np
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
import pytest
from reportlab.pdfgen import canvas

from forge.systems import examples, package, part_sheets, sheets
from forge.systems.build import assemble
from forge.systems.spec import SystemSpec

SHEETS = {
    "robot_chassis": [["deck"], ["skid_front", "skid_rear"], ["bracket_l", "bracket_r"], ["wheel_l", "wheel_r"]],
    "gear_reduction": [["back"], ["front"], ["pinion"], ["gear"], ["sleeve"], ["spacer_1", "spacer_2", "spacer_3", "spacer_4"]],
    "gripper": [["back"], ["front"], ["gear_a"], ["gear_b"], ["shaft"], ["finger_a", "finger_b"], ["spacer_1", "spacer_2", "spacer_3", "spacer_4"]],
}


def build(raw: dict):
    return assemble(SystemSpec.model_validate(raw))


def draw(built, rows, plans) -> bytes:
    doc = sheets._Doc("test")
    for p in plans:
        part_sheets.pages(doc, built, rows, package._validation_md(built), p)
    return doc.done()[0]


@pytest.fixture(scope="module", params=list(SHEETS))
def system(request):
    """(name, the build, the bill of materials, its part sheets, their PDF)."""
    built = build(getattr(examples, request.param)())
    rows = package.bom(built)
    plans = part_sheets.part_sheets(built, rows)
    return request.param, built, rows, plans, draw(built, rows, plans)


def one_part(**part):
    built = build({"kind": "system", "name": "One part", "parts": [{"id": "p", "name": "Part", "material": "petg", **part}]})
    rows = package.bom(built)
    plans = part_sheets.part_sheets(built, rows)
    return built, rows, plans[0], draw(built, rows, plans)


def table(sheet) -> dict[str, tuple]:
    return {h.use: (h.size, h.depth, *part_sheets._position(sheet, h)) for h in sheet.holes}


# ------------------------------------------------------------------------- the numbers, by hand
def test_bracket_hole_table_by_hand():
    built = build(examples.robot_chassis())
    rows = package.bom(built)
    sheet = part_sheets.plan(built, ["bracket_l", "bracket_r"], rows)
    assert sheet.label == "Motor bracket"
    # motor 42.3 square: bracket 42.3 + 4 = 46.3 wide, 42.3 + 4 + 10 = 56.3 high, 4 thick. The motor sits in the
    # middle of the upright's free height, (4 + 56.3) / 2 = 30.15, and of the width, 23.15. Its screws are on a
    # 31 mm square: 15.5 either way. Two base holes at 1/4 and 3/4 of the 46 mm past the upright: 15.5 and 38.5.
    assert (sheet.hi - sheet.lo).tolist() == pytest.approx([50, 46.3, 56.3], abs=1e-6)
    motor = "Clearance for M3: Left/Right motor screw "
    base = "Clearance for M3: Left/Right bracket screw "
    assert table(sheet) == {
        "Opening for Ø22 + 0.3: Left/Right motor's pilot boss and shaft through the bracket": ("Ø22.3", "through", "-", "23.15", "30.15"),
        motor + "1": ("Ø3.4", "through", "-", "38.65", "14.65"), motor + "2": ("Ø3.4", "through", "-", "7.65", "14.65"),
        motor + "3": ("Ø3.4", "through", "-", "7.65", "45.65"), motor + "4": ("Ø3.4", "through", "-", "38.65", "45.65"),
        base + "1": ("Ø3.4", "through", "15.5", "23.15", "-"), base + "2": ("Ø3.4", "through", "38.5", "23.15", "-")}
    assert sheet.steps == {0: pytest.approx([4]), 1: [], 2: pytest.approx([4])}      # the 4 mm of each leg


def test_gearbox_back_plate_hole_table_by_hand():
    built = build(examples.gear_reduction())
    got = table(part_sheets.plan(built, ["back"]))
    # centre distance 1.5 (18 + 45) / 2 = 47.25; axes 8 mm left of the middle of a 120 mm plate: 60 - 8 ± 23.625
    assert got.pop("Opening for Ø22 + 0.3: Motor's pilot boss and shaft through the back plate") == ("Ø22.3", "through", "28.375", "42", "-")
    # a 625 bearing, 16 × 5, in a 5 mm plate with a 1 mm lip; the lip's hole is 16 - 2.6
    assert got.pop("Seat for Back bearing (Ø16 × 5)") == ("Ø16", "4 deep from +Z", "75.625", "42", "-")
    assert got.pop("Through the lip behind the seat for Back bearing") == ("Ø13.4", "through", "75.625", "42", "-")
    want = {f"Motor screw {i}": (str(28.375 + 15.5 * x), str(42 + 15.5 * y)) for i, (x, y) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1)), 1)}
    want |= {f"Spacer {i}, screw from the back": xy for i, xy in enumerate((("113", "77"), ("7", "77"), ("7", "7"), ("113", "7")), 1)}
    assert got == {f"Clearance for M3: {t}": ("Ø3.4", "through", x, y, "-") for t, (x, y) in want.items()}


def test_spacer_wheel_and_shaft_by_hand():
    built = build(examples.gear_reduction())
    sp = part_sheets.plan(built, SHEETS["gear_reduction"][5])
    # 24 - 5 + 1 = 20 long. M3 × 12 through 5 mm of plate: 7 mm of thread, drilled 1 mm deeper, from each end
    assert sp.label == "Spacer 1/2/3/4" and (sp.hi - sp.lo)[2] == pytest.approx(20)
    assert [(h.size, h.depth, h.use) for h in sp.holes] == [
        ("Ø2.5", "8 deep from -Z", "Tap drill for M3: Spacer 1/2/3/4, screw from the back"),
        ("Ø2.5", "8 deep from +Z", "Tap drill for M3: Spacer 1/2/3/4, screw from the front")]
    # the output shaft is bought (a 5 × 45 D-cut bearing-steel shaft): it has no fabrication sheet and is a purchased line in the BOM
    assert built.parts["shaft"].bought and ["shaft"] not in part_sheets.groups(built)
    row = next(r for r in package.bom(built) if "shaft" in r["ids"])
    assert row["process"] == "Purchased" and "kb-3d.com" in row["source"] and row["qty"] == 1
    sl = part_sheets.plan(built, ["sleeve"])
    # the sleeve from the back bearing's inner ring (5 + 1) to the gear (11): 5 long, Ø8, with the shaft's Ø5 + 0.2 through it
    assert (sl.hi - sl.lo)[2] == pytest.approx(5) and sl.radius == pytest.approx(4)
    assert [(h.size, h.depth) for h in sl.holes] == [("Ø5.2", "through")] and "Output shaft" in sl.holes[0].use
    wheel = part_sheets.plan(build(examples.robot_chassis()), ["wheel_l", "wheel_r"])
    # bore 5 + 0.3, its flat 0.5 in: 2.65 + 2.15 across. Hub 16. Rim 5 thick: Ø80 inside. Web 4 thick, flush with the motor side
    # M3 set screw: 3 - 0.5 = 2.5 drill, from the bore's flat (2.15) out to the Ø16 hub (8), midway between web (4) and outer end (15)
    assert table(wheel) == {
        "Shaft fit, Ø5: Left/Right motor": ("Ø5.3, 4.8 across its flat", "through", "0", "0", "-"),
        "Tap drill for M3 set screw onto the shaft's flat: Left/Right wheel set screw": ("Ø2.5", "through 5.85 wall toward +Y", "0", "-", "9.5"),
        "Way in for the screw and its key: Left/Right wheel set screw": ("Ø6", "through 5 wall toward +Y", "0", "-", "9.5")}
    assert sorted((r.d, r.inside) for r in wheel.rounds) == [(16, False), (80, True)]   # one recess, on the open side
    assert wheel.steps[2] == pytest.approx([4])


def test_every_row_is_true_of_the_solid(system):
    """Each hole is empty at its stated size over its stated length, and has a wall just outside it.
    A hole out through the side of a hub has that wall only as far as the hub's round outside, a
    cylinder of the radius the hole's row gives: the rest of the ring stands in the air."""
    _, built, _, plans, _ = system
    for sheet in plans:
        shape = built.parts[sheet.ids[0]].components[0].shape
        for h in sheet.holes:
            L = h.s1 - h.s0
            plane = cq.Plane(origin=tuple(h.at(h.s0)), normal=tuple(h.axis))
            if not h.flats:
                assert cq.Workplane(plane).circle(h.d / 2 - 0.01).extrude(L).val().intersect(shape).Volume() < 1e-6, (sheet.label, h.tag)
                ring = cq.Workplane(plane).circle(h.d / 2 + 0.05).circle(h.d / 2).extrude(L).val()
                if h.wall:
                    assert (sheet.label, h.k, sheet.k) == ("Wheel", 1, 2)
                    # the set screw's, from the bore's flat out to the Ø16 hub; the key's, from the recess out to the Ø90 tread
                    r0, wall = {2.5: (2.15, 5.85), 6: (40, 5)}[round(h.d, 6)]
                    assert h.wall == pytest.approx(wall)
                    ring = ring.intersect(cq.Workplane("XY").circle(r0 + h.wall).extrude(15, both=True).val())
                    if r0 == 40:
                        ring = ring.cut(cq.Workplane("XY").circle(r0).extrude(15, both=True).val())
                    assert ring.Volume() > 0.98 * math.pi * ((h.d / 2 + 0.05) ** 2 - (h.d / 2) ** 2) * wall
                assert ring.intersect(shape).Volume() == pytest.approx(ring.Volume(), rel=1e-3), (sheet.label, h.tag)
            assert h.through or h.ends.count("open") == 1
            assert h.use != "No joint or mate uses it" and h.marked
        assert not sheet.unplaced and all(r.marked for r in sheet.rounds)


def test_every_hole_a_joint_cut_is_in_a_table(system):
    _, built, _, plans, _ = system
    for sheet in plans:
        for pid in sheet.ids:     # a seat with a hole through its lip is one cut and two holes
            cuts = built.parts[pid].cuts
            assert sum(not h.use.startswith("Shaft fit") for h in sheet.holes) == len(cuts) + sum("through its lip" in c for c in cuts)


# ------------------------------------------------------------------------- the pages
def test_one_sheet_per_different_part(system):
    name, built, rows, plans, data = system
    assert [p.ids for p in plans] == SHEETS[name] and not any(p.why for p in plans)
    assert sorted(i for p in plans for i in p.ids) == sorted(p.id for p in built.parts.values() if p.kind == "made" and not p.bought)
    pages = [p.get_textpage().get_text_range() for p in pdfium.PdfDocument(data)]
    assert len(pages) == len(plans)
    for text, p in zip(map(sheets.squash, pages), plans):
        row = next(r for r in rows if p.ids[0] in r["ids"])
        for t in (f"{built.resolved.spec.name} · {p.label}", sheets.HONEST, f"{len(p.ids)} off ({', '.join(p.ids)})",
                  row["material"], f"{row['mass_g']:.1f} g", "third-angle projection"):
            assert sheets.squash(t) in text, t
        for h in p.holes:
            x, y, z = part_sheets._position(p, h)
            assert sheets.squash(h.use) in text and sheets.squash(f"{h.size}, {h.depth}") in text
            assert all(sheets.squash(v) in text for v in (x, y, z))


def text_boxes(page) -> list[tuple]:
    return [o.get_bounds() for o in page.get_objects() if o.type == pdfium_c.FPDF_PAGEOBJ_TEXT]


def no_overlap(data: bytes) -> None:
    """Every text lies inside the page's margins and no two touch."""
    for n, page in enumerate(pdfium.PdfDocument(data), 1):
        W, H = page.get_size()
        b = np.array([q for q in text_boxes(page) if q[2] - q[0] > 0.1])
        assert len(b) > 10 and (b[:, 0] > 35).all() and (b[:, 1] > 20).all() and (b[:, 2] < W - 35).all() and (b[:, 3] < H - 25).all(), n
        w = np.minimum(b[:, None, 2], b[None, :, 2]) - np.maximum(b[:, None, 0], b[None, :, 0])
        h = np.minimum(b[:, None, 3], b[None, :, 3]) - np.maximum(b[:, None, 1], b[None, :, 1])
        hit = np.argwhere(np.triu((w > 0.3) & (h > 0.3), 1))
        assert not len(hit), (n, b[hit[0]])


def no_text_on_lines(built, rows, plans, data: bytes, monkeypatch) -> None:
    """The same pages drawn without their text are blank wherever a text goes."""
    with monkeypatch.context() as m:
        for meth in ("drawString", "drawCentredString", "drawRightString"):
            m.setattr(canvas.Canvas, meth, lambda *a, **k: None)
        for p in plans:
            p.unplaced.clear()
        bare = draw(built, rows, plans)
    k = 4
    for n, (page, blank) in enumerate(zip(pdfium.PdfDocument(data), pdfium.PdfDocument(bare)), 1):
        img, H = np.asarray(blank.render(scale=k).to_pil().convert("L")), page.get_size()[1]
        for l, b, r, t in text_boxes(page):
            under = img[int((H - t) * k) + 1:int((H - b) * k), int(l * k) + 1:int(r * k)]
            assert not under.size or under.min() > 200, (n, page.get_textpage().get_text_bounded(l, b, r, t))


def test_no_text_touches_another_text_the_margin_or_a_line(system, monkeypatch):
    _, built, rows, plans, data = system
    no_overlap(data)
    no_text_on_lines(built, rows, plans, data, monkeypatch)


def test_the_check_for_text_on_lines_notices_one(monkeypatch):
    built, rows, sheet, _ = one_part(template="mounting_plate")
    monkeypatch.setattr(part_sheets.Paper, "free", lambda *a, **k: True)
    with pytest.raises(AssertionError):
        data = draw(built, rows, [sheet])
        no_overlap(data)
        no_text_on_lines(built, rows, [sheet], data, monkeypatch)


ODD = {
    "many holes": dict(template="mounting_plate", params={"length": 120, "width": 90, "pattern": "grid", "grid_rows": 6, "grid_cols": 8,
                                                          "grid_spacing_x": 12, "grid_spacing_y": 11}),
    "L without holes": dict(template="bracket", params={"base_holes": 0, "upright_holes": 0, "bend_radius": 0, "edge_fillet": 0, "width": 20}),
    "tire groove, hex bore": dict(template="wheel", params={"bore_type": "hex", "bore_diameter": 6, "hub_diameter": 16}),
    "two solids": dict(template="enclosure"),
    "bearing housing": dict(template="bearing_housing"),
    "thin rod": dict(template="custom", params={"base_shape": "cylinder", "diameter": 2, "height": 60}),
    "large": dict(template="custom", params={"base_shape": "box", "length": 900, "width": 20, "height": 3}),
}


@pytest.mark.parametrize("what", list(ODD))
def test_other_parts_keep_their_text_clear(what, monkeypatch):
    built, rows, sheet, data = one_part(**ODD[what])
    no_overlap(data)
    no_text_on_lines(built, rows, [sheet], data, monkeypatch)
    text = sheets.squash("".join(p.get_textpage().get_text_range() for p in pdfium.PdfDocument(data)))
    if what == "many holes":
        assert len(sheet.holes) == 52 and len(pdfium.PdfDocument(data)) == 2      # the table goes on
        assert text.count(sheets.squash("No joint or mate uses it")) == 52
    if what == "L without holes":
        assert sheet.views[0].out.tolist() == [0, -1, 0]                          # seen along its own profile
    if what == "tire groove, hex bore":
        assert sheets.squash("More steps between flat faces, from the datum: Z 12") in text
    if what == "two solids":
        assert sheets.squash("covers its first solid only") in text


# ------------------------------------------------------------------------- measuring
def test_a_set_screw_hole_is_measured_and_the_section_goes_along_it():
    shape = cq.Workplane("XY").circle(10).circle(2.5).extrude(16).cut(
        cq.Workplane("YZ", origin=(0, 0, 8)).circle(1.25).extrude(20)).val()       # from the bore out along +X
    built, rows, _, _ = one_part(template="custom", params={"base_shape": "cylinder"})
    b = copy.copy(built)
    p = copy.copy(built.parts["p"])
    p.components = [dataclasses.replace(p.components[0], shape=shape)]
    b.parts = {"p": p}
    sheet = part_sheets.part_sheets(b, rows)[0]
    cross = next(h for h in sheet.holes if h.d == pytest.approx(2.5))
    assert cross.k == 0 and cross.through and part_sheets._position(sheet, cross) == ["-", "0", "8"]
    assert cross.depth == "through 7.5 wall toward +X"       # on its axis: Ø5 bore to Ø20 outside
    section = next(v for v in sheet.views if v.section)
    assert abs(section.up[0]) == 1
    data = draw(b, rows, [sheet])
    assert all(h.marked for h in sheet.holes)
    no_overlap(data)


@pytest.mark.parametrize("angle, depth, at", [
    (0, "through 5.85 wall toward +Y", ["0", "-", "9.5"]), (180, "through 5.35 wall toward -Y", ["0", "-", "9.5"]),
    (90, "through 5.35 wall toward -X", ["-", "0", "9.5"]), (150, "through 5.35 wall toward 60° from -X to -Y", ["-", "-", "9.5"])])
def test_a_set_screw_joint_at_any_angle(angle, depth, at, monkeypatch):
    """Off the flat the wall is 8 - 2.65. The section is cut along the hole, which is numbered there."""
    raw = examples.robot_chassis()
    for j in raw["joints"]:
        if j["kind"] == "set_screw":
            j["angle"] = angle
    built = build(raw)
    rows = package.bom(built)
    sheet = next(p for p in part_sheets.part_sheets(built, rows) if "wheel_l" in p.ids)
    screw = next(h for h in sheet.holes if h.use.startswith("Tap drill"))
    onto = "the shaft's flat" if angle == 0 else "the shaft"
    assert screw.use == f"Tap drill for M3 set screw onto {onto}: Left/Right wheel set screw"
    assert screw.depth == depth and part_sheets._position(sheet, screw) == at
    assert abs(next(v for v in sheet.views if v.section).up @ screw.axis) == pytest.approx(1)
    data = draw(built, rows, [sheet])
    assert all(h.marked for h in sheet.holes)
    no_overlap(data)
    no_text_on_lines(built, rows, [sheet], data, monkeypatch)


def test_face_lines_are_the_kernels_visible_lines():
    """The quick face view of a stepped plate covers the same ink as hidden-line removal."""
    built = build(examples.gear_reduction())
    for pid, sign in (("back", 1), ("front", -1)):
        shape = built.parts[pid].components[0].shape
        right, up = part_sheets._frame(2, sign)

        def ink(lines):
            p = part_sheets.Paper((0, 0, 1, 1))
            for pl in lines:
                p.line(pl)
            return np.concatenate(p.ink)
        a, b = ink(part_sheets.face_lines(shape, right, up)), ink(sheets._lines(shape, (right, up)))
        for p, q in ((a, b), (b, a)):
            assert max(np.hypot(*(q - x).T).min() for x in p) < 1.0          # samples are up to 1.5 mm apart
    rounded = cq.Workplane("XY").box(10, 10, 5).edges("|Z").fillet(1).faces(">Z").edges().chamfer(0.5).val()
    assert part_sheets.face_lines(rounded, *part_sheets._frame(2, 1)) is None


def test_merged_texts():
    assert part_sheets.merged(["Left motor screw 1", "Right motor screw 1"]) == "Left/Right motor screw 1"
    assert part_sheets.merged(["Same", "Same"]) == "Same"
    assert part_sheets.merged(["Motor", "The left motor"]) == "Motor or The left motor"


def test_parts_that_differ_by_a_hole_get_their_own_sheets():
    a = cq.Workplane("XY").box(20, 20, 5).faces(">Z").workplane().center(5, 0).hole(3).val()
    b = cq.Workplane("XY").box(20, 20, 5).faces(">Z").workplane().center(6, 0).hole(3).val()
    assert a.Volume() == pytest.approx(b.Volume())
    assert part_sheets.same_solid(part_sheets.outline(a), part_sheets.outline(a.copy()))
    assert not part_sheets.same_solid(part_sheets.outline(a), part_sheets.outline(b))


# ------------------------------------------------------------------------- when a part can't be drawn
def test_a_threaded_part_keeps_its_table_and_the_others_their_views():
    built = build(examples.motor_stand())
    p = built.parts["base"]
    p.components[0] = dataclasses.replace(p.components[0], display_shape=p.components[0].shape)   # what threads.py gives a threaded part
    data, report, _ = package.build_package(built)
    assert report["ok"] and "modelled threads" in report["sheets"]["no_drawing"]
    assert list(report["sheets"]["parts_without_views"]) == ["base"]
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        pages = [sheets.squash(q.get_textpage().get_text_range()) for q in pdfium.PdfDocument(z.read("drawing.pdf"))]
    assert len(pages) == 4 and "Noassemblydrawing" in pages[0]
    assert sheets.squash("No views: this part has modelled threads") in pages[1] and sheets.squash("Tap drill for M3: Bracket screw 1") in pages[1]
    assert all("Noviews" not in q for q in pages[2:])


def test_scales_are_standard(system):
    _, _, _, plans, _ = system
    for p in plans:
        views, _, s, text = part_sheets.compose(p, 487, 440)
        a, b = map(float, text.split(":"))
        assert s == pytest.approx(72 / 25.4 * a / b) and math.isclose(b / a, min(part_sheets.PART_SCALES, key=lambda n: abs(n - b / a)), rel_tol=0.01)
