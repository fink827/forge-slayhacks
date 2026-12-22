"""The assembly drawing and REPORT.pdf of the build package (forge/systems/sheets.py)."""
import copy
import io
import re
import zipfile

import numpy as np
import pypdfium2 as pdfium
import pytest

from forge.systems import examples, package, sheets
from forge.systems.build import assemble
from forge.systems.spec import SystemSpec

NAMES = ("robot_chassis", "gear_reduction", "gripper")


def pages(data: bytes) -> list[str]:
    pdf = pdfium.PdfDocument(data)
    return [p.get_textpage().get_text_range() for p in pdf]


@pytest.fixture(scope="module", params=NAMES)
def made(request):
    """(the build, its package's files, the package report, the bill of materials)."""
    built = assemble(SystemSpec.model_validate(getattr(examples, request.param)()))
    data, report, _ = package.build_package(built)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = {n: z.read(n) for n in z.namelist()}
    return built, files, report, package.bom(built)


@pytest.fixture(scope="module")
def stand():
    return assemble(SystemSpec.model_validate(examples.motor_stand()))


def test_both_pdfs_are_in_the_package_and_were_read_back(made):
    built, files, report, rows = made
    listed = {f["name"]: f["verified"] for f in report["files"]}
    assert report["ok"] and listed["drawing.pdf"] is True and listed["REPORT.pdf"] is True
    assert report["sheets"]["no_drawing"] is None
    drawing, rep = pages(files["drawing.pdf"]), pages(files["REPORT.pdf"])
    made_sheets = {"Two-wheel robot base": 4, "Single-stage gear reduction": 6, "Two-finger gripper": 7}[built.resolved.spec.name]
    assert len(drawing) == 2 + made_sheets and len(rep) >= 4      # the assembly, then a sheet per made part
    assert [sheets.squash(p) for p in rep[:2]] == [sheets.squash(p) for p in drawing[:2]]
    for p in drawing:
        text = sheets.squash(p)
        assert sheets.squash(built.resolved.spec.name) in text and sheets.squash(sheets.HONEST) in text
        assert sheets.squash(f"{len(built.parts)} parts:") in text


def test_the_drawing_shows_the_exact_overall_size(made):
    built, files, _, _ = made
    x, y, z = built.bbox["size"]
    vs = sheets.views(built)
    for key, want in (("front", (x, z)), ("right", (y, z)), ("top", (x, y))):
        x0, y0, x1, y1 = vs[key]["bounds"]
        assert (x1 - x0, y1 - y0) == pytest.approx(want, abs=1e-9)
        # the drawn lines fill exactly that box: the view is upright and not mirrored out of it
        pts = np.concatenate([np.array(pl) for pl in vs[key]["visible"]])
        assert [*pts.min(axis=0), *pts.max(axis=0)] == pytest.approx([x0, y0, x1, y1], abs=0.05)
    # the six numbers printed on sheet 1 are those
    sheet = pages(files["drawing.pdf"])[0]
    numbers = re.findall(r"^\s*(\d+(?:\.\d+)?)\s*$", sheet, re.M)
    want = [f"{v:.2f}".rstrip("0").rstrip(".") for v in (x, y, x, z, y, z)]
    assert sorted(numbers) == sorted(want)


def test_item_numbers_cover_every_bom_row_once(made):
    built, files, _, rows = made
    assert [r["item"] for r in rows] == list(range(1, len(rows) + 1))
    assert sorted(i for r in rows for i in r["ids"]) == sorted(built.parts)
    ex = sheets.exploded(built, rows)
    assert sorted(ex["anchors"]) == [r["item"] for r in rows]
    assert None not in ex["anchors"].values()          # in the three examples every item can be seen
    sheet = sheets.squash(pages(files["drawing.pdf"])[1])
    for r in rows:                                      # the parts list: item, quantity, name, make or buy, side by side
        source = r["source"] or f"This design ({r['material']})"
        assert sheet.count(sheets.squash(f"{r['item']}{r['qty']}{r['part']}{r['process']}{source}")) == 1, r


def test_report_and_validation_agree_on_every_check(made):
    built, files, _, _ = made
    rep = sheets.squash("".join(pages(files["REPORT.pdf"])[2:]))
    md = files["VALIDATION.md"].decode()
    status = dict(re.findall(r"^## (.+): (PASS|WARNING|FAIL|NOT CHECKED)$", md, re.M))
    assert status == {c["title"]: package.MARK[c["status"]] for c in built.checks}
    for c in built.checks:
        assert sheets.squash(sheets.printable(f"{c['title']}: {status[c['title']]} Basis: {package.BASIS[c['basis']]}.")) in rep
        for text in (c["detail"], c.get("formula") or "", *(c.get("assumptions") or [])):
            assert sheets.printable(text).count("?") == text.count("?")   # no character lost to the fonts
    # and the rest of both files, line by line
    for line in (files["ASSEMBLY.md"].decode() + md).splitlines():
        text = re.sub(r"^(#+| *-) ", "", line).replace("`", "")
        for piece in re.split(r"(?<=\.) ", text):       # a page break may fall inside a paragraph
            if len(piece) < 90:
                assert sheets.squash(sheets.printable(piece)) in rep, piece


def test_strength_results_are_in_the_report(stand):
    st = {"load_factor": 2.0, "target_sf": 2.0, "quality": "coarse", "seconds": 0.0, "not_asked": [],
          "checks": [{"id": "strength:base", "title": "Strength of Base", "part": "base", "status": "unknown",
                      "basis": "not checked", "detail": "Not checked: it is the part everything stands on."}]}
    rows = package.bom(stand)
    out, _ = sheets.sheets(stand, rows, package._assembly_md(stand, rows), package._validation_md(stand, st))
    text = sheets.squash("".join(pages(out[-1][1])))
    assert out[-1][2]["ok"] and sheets.squash("(base): it is the part everything stands on.") in text


def test_names_the_fonts_cannot_print_do_not_stop_the_package():
    raw = examples.motor_stand()
    raw["name"] = "Motor-stand 電動機 😀 Ø5 – μ"
    built = assemble(SystemSpec.model_validate(raw))
    _, report, _ = package.build_package(built)
    assert report["ok"] and sheets.printable(raw["name"]) == "Motor-stand ??? ? Ø5 – μ"


def test_a_system_too_slow_to_project_says_so_and_still_has_its_report(stand, monkeypatch):
    monkeypatch.setattr(sheets, "DRAWING_BUDGET_S", -1.0)
    data, report, _ = package.build_package(stand)
    names = [f["name"] for f in report["files"]]
    assert report["ok"] and "drawing.pdf" not in names and "REPORT.pdf" in names
    assert "takes longer" in report["sheets"]["no_drawing"]
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        first = sheets.squash(pages(z.read("REPORT.pdf"))[0])
    assert sheets.squash("No assembly drawing: projecting this machine's views") in first
    assert all(sheets.squash(r["part"]) in first for r in package.bom(stand))


def test_a_part_with_modelled_threads_is_not_projected(stand):
    b = copy.copy(stand)
    b.parts = dict(stand.parts)
    p = b.parts["base"] = copy.copy(stand.parts["base"])
    p.components = [copy.copy(c) for c in p.components]
    p.components[0].display_shape = p.components[0].shape   # what threads.py gives a threaded part
    with pytest.raises(sheets.NoDrawing, match="modelled threads"):
        sheets.drawing(b, package.bom(b))


def test_read_back_notices_a_missing_text_page_or_file(stand):
    rows = package.bom(stand)
    (_, data, ok), _ = sheets.sheets(stand, rows, "", "")[0]
    assert ok["ok"]
    assert sheets.read_back(data, 2, ["Not in this file"])["missing"] == ["Not in this file"]
    assert not sheets.read_back(data, 3, [])["ok"] and not sheets.read_back(b"%PDF-1.4", 1, [])["ok"]


def test_leaders_do_not_cross_and_balloons_do_not_touch():
    rng = np.random.default_rng(3)
    pts = {i: tuple(rng.uniform((60, 20), (340, 380))) for i in range(1, 25)}
    at = sheets.balloons(pts, (0, 0, 400, 400), 8)
    ids = list(pts)
    for k, i in enumerate(ids):
        for j in ids[k + 1:]:
            assert not sheets._cross(pts[i], at[i], pts[j], at[j])
            assert np.hypot(*np.subtract(at[i], at[j])) > 16


def test_long_parts_lists_and_words_stay_on_the_page(stand):
    rows = [dict(r, item=i + 1, part="W" * 80) for i, r in enumerate(package.bom(stand) * 12)]
    out, _ = sheets.sheets(stand, rows, "# A\n\n" + "x" * 900 + "\n", "# V\n")
    data = out[-1][1]
    assert out[-1][2]["ok"]
    for page in pdfium.PdfDocument(data):
        tp, (W, H) = page.get_textpage(), page.get_size()
        for k in range(tp.count_rects()):
            l, b, r, t = tp.get_rect(k)
            assert l > 20 and r < W - 20 and b > 15 and t < H - 20


# ------------------------------------------------------- found by reading every page, 2026-12-08
def inside_the_page(data: bytes) -> None:
    for page in pdfium.PdfDocument(data):
        tp, (W, H) = page.get_textpage(), page.get_size()
        for k in range(tp.count_rects()):
            l, b, r, t = tp.get_rect(k)
            assert l > 35 and r < W - 35 and b > 20 and t < H - 25, tp.get_text_bounded(l, b, r, t)


def test_every_text_is_on_its_page_and_every_symbol_is_printed(made):
    built, files, _, _ = made
    inside_the_page(files["drawing.pdf"])
    inside_the_page(files["REPORT.pdf"])
    got = sheets.squash("".join(pages(files["REPORT.pdf"])))
    md = files["ASSEMBLY.md"].decode() + files["VALIDATION.md"].decode()
    for ch in {c for c in sheets.squash(md) if ord(c) > 126}:   # × Ø ° · − → ² √ π and the rest
        assert ch in got, ch
    # the report is longer by the shaft and bearing checks' text: 6 pages for the gearbox (its shaft row passes now and says less
    # than the steel shaft's warning did: it was 7), 6 for the gripper: it was 7 until [revision omitted] (judge pass rc21, lower findings).
    # That commit writes "its driver ... it turns" for the gripper's one motor where it wrote "their drivers ... they turn", 4
    # characters fewer (VALIDATION.md 11957 to 11953), and the 469 characters that had spilled onto a page of their own then fit
    # on the page before
    # eng-fix 2026-12-14: one page more each (5, 6, 6 before). Every example has a new calculated row, Torque through the
    # flats, with its formula and assumptions, the gearbox a second (Motor shaft load), and Tooth strength and the strength
    # rows now list where each strength figure comes from
    sheets_in_report = {"Two-wheel robot base": 6, "Single-stage gear reduction": 7, "Two-finger gripper": 7}
    assert "■" not in got and len(pages(files["REPORT.pdf"])) == sheets_in_report[built.resolved.spec.name]


def test_the_whole_validation_text_is_in_the_report_in_order(made):
    """Word for word, page headers aside: the list layout of a long paragraph changes no character."""
    built, files, _, _ = made
    name, body = built.resolved.spec.name, ""
    for n, p in enumerate(pages(files["REPORT.pdf"])[2:], 3):
        t = sheets.squash(p)
        for extra in (f"FORGE{name} · validation (continued)Page {n}", f"FORGE{name} · validationPage {n}", f"FORGE{name} · assemblyPage {n}",
                      f"FORGE{name} · assembly (continued)Page {n}"):
            t = t.replace(sheets.squash(extra), "", 1)
        body += t
    for f in ("ASSEMBLY.md", "VALIDATION.md"):
        want = "".join(sheets.squash(sheets.printable(re.sub(r"^(#+| *-) ", "", ln).replace("`", ""))) for ln in files[f].decode().splitlines())
        assert want in body
    assert "-0.0," not in files["VALIDATION.md"].decode()


def test_the_three_views_share_one_standard_scale(made):
    built, files, _, _ = made
    W, H = 842 - 2 * sheets.M - 8, 440
    left, upper, s, text = sheets.arrange(built.bbox["size"], W, H)
    x, y, z = built.bbox["size"]
    assert x * s < left and y * s < min(W - left, upper) and z * s < H - upper
    n = float(re.fullmatch(r"1:([\d.]+) on A4", text)[1])
    assert n in sheets.SCALES and s == pytest.approx(72 / 25.4 / n)
    assert re.search(r"top, front, right 1:[\d.]+ on A4", pages(files["drawing.pdf"])[0])
    for size in ((2000, 5, 5), (5, 2000, 5), (5, 5, 2000), (3, 2, 1), (90000, 10, 10)):
        left, upper, s, text = sheets.arrange(list(size), W, H)
        assert size[0] * s < left < W and size[1] * s < min(W - left, upper) and size[2] * s < H - upper, (size, text)


def test_the_title_block_counts_what_validation_md_says(made):
    built, files, _, _ = made
    md = files["VALIDATION.md"].decode()
    line = sheets.results(md)
    for status, mark in package.MARK.items():
        titles = [c["title"] for c in built.checks if c["status"] == status]
        assert (f"{len(titles)} {mark}" in line) == bool(titles)
        assert status == "pass" or all(t in line for t in titles)
    assert line.startswith(f"{len(built.checks)} checks: ") and line.endswith("strength of the parts: not run")
    assert all(sheets.squash(line) in sheets.squash(p) for p in pages(files["drawing.pdf"]))


def test_fail_warning_and_not_checked_are_printed_as_such():
    # real causes: no mass on record for this motor (two checks not done); a round bore on its round shaft without
    # the set screws, so nothing carries the torque (fail) and nothing stops the wheels sliding off (warning)
    raw = examples.robot_chassis("nema17")
    raw["joints"] = [j for j in raw["joints"] if j["kind"] != "set_screw"]
    built = assemble(SystemSpec.model_validate(raw))
    assert {c["status"] for c in built.checks} == {"pass", "warn", "fail", "unknown"}
    data, report, _ = package.build_package(built)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        pdf = z.read("REPORT.pdf")
    inside_the_page(pdf)
    first, text = pages(pdf)[0], sheets.squash("".join(pages(pdf)[2:]))
    for c in built.checks:
        assert sheets.squash(f"{c['title']}: {package.MARK[c['status']]}Basis:") in text
        assert c["status"] == "pass" or sheets.squash(c["title"]) in sheets.squash(first)
    # too many names for the line: the counts alone, never a cut-off list
    many = "".join(f"## A check with quite a long title {i}: FAIL\n" for i in range(12))
    rows = package.bom(built)
    doc = sheets._Doc("x")
    doc.page((842, 595), "x")
    sheets._title_block(doc, built, rows, many, "", 40, 760)
    assert "12 checks: 12 FAIL · strength" in pages(doc.done()[0])[0]


def test_exploded_view_shows_each_item_and_keeps_parts_whole(made, monkeypatch):
    built, _, _, rows = made
    moves = []
    real = sheets._seen
    item_of = {pid: r["item"] for r in rows for pid in r["ids"]}

    def spy(solids, px):
        out = real(solids, px)
        moves.append(([t for _, t in solids], out[1]))
        return out
    monkeypatch.setattr(sheets, "_seen", spy)
    sheets.exploded(built, rows)
    tris, share = moves[-1]
    assert share >= sheets.CLEAR          # nothing is only a glimpse through a hole in another part
    names = [(p.id, c) for p in built.parts.values() for c in p.world]
    shift: dict = {}
    for (pid, c), t in zip(names, tris):  # the solids of one part (a motor's body and shaft) move together
        bb = c.shape.BoundingBox()
        at = t.reshape(-1, 3).min(axis=0) - (bb.xmin, bb.ymin, bb.zmin)
        assert shift.setdefault(pid, at) == pytest.approx(at, abs=0.7), pid
    assert sorted(item_of) == sorted(shift)


def test_a_wheel_is_drawn_outside_the_screws_behind_it(stand):
    names = [(p.id, c.name, sheets._triangles(c.shape, 0.5)) for p in stand.parts.values() for c in p.world]
    points = {n: t for _, n, t in names}
    move = sheets._past_screws(stand, points, {n: np.zeros(3) for n in points})
    moved = {pid for pid, n, _ in names if np.abs(move[n]).max() > 0}
    assert moved == {"wheel"}             # bolted parts and screws stay
    k = int(np.abs(stand.parts["motor"].transform[:3, 2]).argmax())

    def span(pid):
        t = np.concatenate([(p + move[n]).reshape(-1, 3)[:, k] for i, n, p in names if i == pid])
        return t.min(), t.max()
    w = span("wheel")
    for j in stand.joints:
        if j.get("screw_id") and j["at"].startswith("motor."):
            s = span(j["screw_id"])
            assert w[1] < s[0] or w[0] > s[1]


def test_a_set_screw_goes_with_its_wheel_and_does_not_hold_it_behind_the_motor_screws():
    b = assemble(SystemSpec.model_validate(examples.robot_chassis()))
    points = {c.name: sheets._triangles(c.shape, 0.5) for p in b.parts.values() for c in p.world}
    move = sheets._past_screws(b, points, {n: np.zeros(3) for n in points})
    of = {p.id: move[p.world[0].name] for p in b.parts.values()}
    sets = [j for j in b.joints if j.get("press_on")]
    assert len(sets) == 2
    for j in sets:
        assert np.abs(of[j["into"]]).max() > 5 and of[j["screw_id"]] == pytest.approx(of[j["into"]])
    assert {i for i, m in of.items() if np.abs(m).max() > 0} == {j[k] for j in sets for k in ("into", "screw_id")}


def test_lines_break_between_numbers_and_units_never_inside():
    text = "held after 0.20 mm by a Ball bearing 625 (5 × 16 × 5 mm), ISO 888, 59 N·cm and 3.67 MPa"
    for width in range(90, 300, 7):
        lines = sheets._split(text, "Helvetica", 8, width)
        assert " ".join(lines) == text
        assert all(any(t in ln for ln in lines) for t in ("0.20 mm", "(5 × 16 × 5 mm)", "ISO 888", "59 N·cm", "3.67 MPa"))


def test_only_a_long_run_on_list_is_laid_out_as_a_list():
    run_on = "All are held. " + "; ".join(f"part_{i} away from the motor (+z): held by the front plate after 0.{i}0 mm" for i in range(12)) + "."
    got = sheets._clauses(run_on, "Helvetica", 8.5, 500)
    assert got[0] == "All are held." and len(got) == 13 and all(t.startswith("- ") for t in got[1:])
    assert " ".join(t.removeprefix("- ") for t in got) == run_on
    for plain in ("a; b; c; d; e; f.", "A long sentence without a list in it. " * 20):
        assert sheets._clauses(plain, "Helvetica", 8.5, 500) == [plain]
