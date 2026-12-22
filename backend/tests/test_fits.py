"""ISO 286 fits against values from the standard's tables."""
import pytest
from fastapi.testclient import TestClient

from forge import fits
from forge.api import app


def um(v):
    return round(v * 1000, 6)


@pytest.mark.parametrize("size,grade,want", [(2, 7, 10), (5, 6, 8), (10, 7, 15), (18, 7, 18), (25, 6, 13), (25, 7, 21),
                                             (30, 8, 33), (40, 9, 62), (50, 11, 160), (80, 7, 30), (100, 6, 22), (150, 8, 63)])
def test_standard_tolerances(size, grade, want):
    assert um(fits.tolerance(size, grade)) == want  # ISO 286-1 table 1, µm


def test_range_boundaries_belong_to_the_lower_range():
    assert um(fits.tolerance(18, 7)) == 18 and um(fits.tolerance(18.001, 7)) == 21
    assert um(fits.tolerance(3, 6)) == 6 and um(fits.tolerance(3.5, 6)) == 8


@pytest.mark.parametrize("text,hole,shaft,cmin,cmax,kind", [
    # the classic textbook examples
    ("25 H7/g6", (0, 21), (-20, -7), 7, 41, "clearance"),
    ("25 H7/h6", (0, 21), (-13, 0), 0, 34, "clearance"),
    ("10 H7/k6", (0, 15), (1, 10), -10, 14, "transition"),
    ("40 H7/p6", (0, 25), (26, 42), -42, -1, "interference"),
    ("50 H8/f7", (0, 39), (-50, -25), 25, 89, "clearance"),
    ("30 H7/n6", (0, 21), (15, 28), -28, 6, "transition"),
    ("60 H9/d9", (0, 74), (-174, -100), 100, 248, "clearance"),
    ("8 H7/js6", (0, 15), (-4.5, 4.5), -4.5, 19.5, "transition"),
    ("20 H11/d11", (0, 130), (-195, -65), 65, 325, "clearance"),
    ("6 H7/m6", (0, 12), (4, 12), -12, 8, "transition"),
])
def test_fits_match_the_tables(text, hole, shaft, cmin, cmax, kind):
    f = fits.fit(*fits.parse(text))
    assert (um(f["hole"]["lower_mm"]), um(f["hole"]["upper_mm"])) == hole
    assert (um(f["shaft"]["lower_mm"]), um(f["shaft"]["upper_mm"])) == shaft
    assert (um(f["min_clearance_mm"]), um(f["max_clearance_mm"])) == (cmin, cmax)
    assert f["kind"] == kind and f["designation"] == text


def test_limits_are_absolute_sizes_and_notes_are_honest():
    f = fits.fit(25, 7, "g", 6)
    assert (f["hole"]["min_mm"], f["hole"]["max_mm"]) == (25.0, pytest.approx(25.021))
    assert (f["shaft"]["min_mm"], f["shaft"]["max_mm"]) == (pytest.approx(24.980), pytest.approx(24.993))
    assert "sliding fit" in f["use"]
    assert "drill or ream" in f["printing_note"]          # 21 µm is far below what a printer holds
    loose = fits.fit(100, 11, "d", 11)
    assert um(loose["hole"]["upper_mm"]) == 220 and "tighter than a desktop printer" in loose["printing_note"]
    assert "0.2 mm (snug) to 0.4 mm (free)" in loose["printing_note"]
    assert "relax over time" in fits.fit(40, 7, "p", 6)["printing_note"]


def test_parse_and_errors():
    assert fits.parse("Ø25H7/g6") == (25.0, 7, "g", 6)
    assert fits.parse("a 12.5 mm H8 f7 fit") == (12.5, 8, "f", 7)
    assert fits.parse("10 H7/js6") == (10.0, 7, "js", 6)
    for bad, needle in (("25 g6", "Write a fit like"), ("500 H7/g6", "between 1 and 180"), ("25 H7/z6", "isn't tabulated"),
                        ("25 H4/g6", "IT4 isn't tabulated"), ("25 H7/k9", "k shafts")):
        with pytest.raises(ValueError, match=needle):
            fits.fit(*fits.parse(bad))


@pytest.mark.parametrize("purpose,code", [("a press fit for a bearing seat", "H7/p6"), ("sliding", "H7/g6"),
                                          ("shaft rotating in a bushing", "H8/f7"), ("dowel pin", "H7/k6"),
                                          ("snug by hand", "H7/h6")])
def test_recommend(purpose, code):
    assert fits.recommend(purpose) == code


def test_endpoint():
    with TestClient(app) as c:
        r = c.post("/api/fits", json={"fit": "25 H7/g6"})
        assert r.status_code == 200, r.text
        assert r.json()["min_clearance_mm"] == pytest.approx(0.007) and r.json()["kind"] == "clearance"
        r = c.post("/api/fits", json={"size_mm": 8, "purpose": "press fit"})
        assert r.json()["code"] == "H7/p6" and r.json()["kind"] == "interference"
        assert c.post("/api/fits", json={"fit": "25 H7/z6"}).status_code == 422
