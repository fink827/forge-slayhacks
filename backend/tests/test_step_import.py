"""STEP import: FORGE reads parts it exported itself (so every hole is known exactly),
recognises their holes and bolt patterns, and designs a plate that is then measured against
the imported solid."""
import base64
import math
import os
import tempfile

import cadquery as cq
import numpy as np
import pytest
from fastapi.testclient import TestClient

from forge import importer
from forge.api import app
from forge.engine import DesignError, build_components, export_bytes
from forge.spec import default_spec, resolve


def step_of(tid, component=None, **over):
    s = default_spec(tid)
    s["params"].update(over)
    return export_bytes(s, "step", component)[0]


def step_bytes(shape: cq.Shape) -> bytes:
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "x.step")
        cq.exporters.export(shape, path, "STEP")
        return open(path, "rb").read()


@pytest.fixture(scope="module")
def motor():
    return importer.import_step(step_of("motor_mount", "Motor"))


def test_recognises_a_nema17_motor(motor):
    part = motor["part"]
    assert len(part["holes"]) == 4 and len(part["bosses"]) == 1 and part["recesses"] == []
    for h in part["holes"]:
        assert h["diameter"] == pytest.approx(3.0) and h["depth"] == pytest.approx(4.5)
        assert h["through"] is False and sorted(h["open"]) == [False, True]          # blind, open at the flange
    assert part["bosses"][0]["diameter"] == pytest.approx(22.0)
    (pat,) = part["patterns"]
    assert pat["kind"] == "square" and pat["a"] == pytest.approx(31.0) and pat["b"] == pytest.approx(31.0)
    assert pat["description"] == "4 × Ø3 holes on a 31 mm square"
    assert pat["normal"] == pytest.approx([1, 0, 0]) and pat["depth"] == pytest.approx(4.5)
    assert part["volume_mm3"] == pytest.approx(42.3 ** 2 * 40 + math.pi * 11 ** 2 * 2 - 4 * math.pi * 1.5 ** 2 * 4.5, rel=1e-9)


def test_adapter_plate_fits_the_motor(motor):
    a = motor["adapter"]
    assert a["screw"] == "M3" and a["hole_diameter"] == 3.4 and a["openings"] == 1
    assert a["plate"] == {"length": 44.6, "width": 44.6, "thickness": 5.0}        # 31 + 3.4 + 2 × 5.1 margin
    c = a["checks"]
    assert c["ok"] and c["overlap_mm3"] == 0 and c["touching"] and c["holes_checked"] == 4
    assert c["worst_axis_offset_mm"] < 1e-9 and c["gap_mm"] == pytest.approx(0, abs=1e-9)
    assert any("nominal diameter of M3" in n and "Ø3.4 clearance holes" in n for n in motor["notes"])
    assert any("Ø22 boss stands 2 mm out" in n and "Ø22.3 opening" in n for n in motor["notes"])
    # the plate is an ordinary spec: it builds on its own, with five holes
    rd = resolve(a["spec"])
    assert rd.ok and a["spec"]["template"] == "custom" and len(a["spec"]["features"]) == 5
    _, (plate,) = build_components(a["spec"])
    want = 44.6 * 44.6 * 5 - 4 * math.pi / 4 * 3.4 ** 2 * 5 - math.pi / 4 * 22.3 ** 2 * 5
    assert plate.shape.Volume() == pytest.approx(want, rel=1e-9)
    # the reference mesh is the motor in the plate's frame: behind the plate (z ≤ 0) except its pilot
    P = np.frombuffer(base64.b64decode(motor["reference"]["positions"]), np.float32).reshape(-1, 3)
    assert P[:, 2].max() == pytest.approx(2.0, abs=1e-4) and P[:, 2].min() == pytest.approx(-40.0, abs=1e-4)
    assert np.abs(P[:, :2]).max() == pytest.approx(21.15, abs=1e-3)


def test_a_wrong_plate_is_caught_by_the_same_measurements(motor):
    """The checks are real: move one hole by 0.5 mm, or drop the opening for the pilot, and they fail."""
    solid, _ = importer.load_step(step_of("motor_mount", "Motor"))
    rec = importer.recognise(solid)
    good = importer.adapter(solid, rec)
    shifted = {**good["spec"], "features": [dict(f) for f in good["spec"]["features"]]}
    shifted["features"][0]["x"] += 0.5
    c = importer.verify(solid, shifted, good["placement"], rec["patterns"][0], rec, good["hole_diameter"])
    assert not c["ok"] and c["worst_axis_offset_mm"] == pytest.approx(0.5, abs=1e-6)
    no_opening = {**good["spec"], "features": good["spec"]["features"][:4]}
    c = importer.verify(solid, no_opening, good["placement"], rec["patterns"][0], rec, good["hole_diameter"])
    assert not c["ok"] and c["overlap_mm3"] == pytest.approx(math.pi * 11 ** 2 * 2, rel=1e-6)   # the pilot, inside the plate


def test_patterns_of_other_parts():
    plate = importer.import_step(step_of("mounting_plate"))
    (pat,) = plate["part"]["patterns"]
    assert pat["kind"] == "rectangle" and (pat["a"], pat["b"]) == (pytest.approx(48.0), pytest.approx(88.0))
    assert pat["through"] and plate["adapter"]["screw"] == "M3" and plate["adapter"]["checks"]["ok"]
    assert any("ISO 273 clearance hole for M3" in n for n in plate["notes"])
    housing = importer.import_step(step_of("bearing_housing"))
    pat = housing["part"]["patterns"][0]
    assert pat["kind"] == "circle" and pat["count"] == 3
    assert housing["adapter"]["checks"]["ok"] and housing["adapter"]["checks"]["worst_axis_offset_mm"] < 1e-8
    bracket = importer.import_step(step_of("bracket"))
    assert [p["kind"] for p in bracket["part"]["patterns"]] == ["pair", "pair"]
    assert bracket["part"]["patterns"][0]["spacing"] == pytest.approx(18.0)
    second = importer.import_step(step_of("bracket"), {"pattern": 1, "thickness": 3, "screw": "m4"})
    assert second["adapter"]["pattern"] == 1 and second["adapter"]["plate"]["thickness"] == 3 and second["adapter"]["checks"]["ok"]
    assert second["adapter"]["placement"]["z"] != bracket["adapter"]["placement"]["z"]


def _flange(hub: float = 0.0) -> cq.Shape:
    """A Ø68 × 9 disc with a Ø17 centre hole and 3 × Ø6 holes on a Ø48 circle; `hub`: height of a Ø30 hub on top."""
    w = cq.Workplane("XY").circle(34).extrude(9)
    if hub:
        w = w.faces(">Z").workplane().circle(15).extrude(hub)
    w = w.faces("<Z").workplane().circle(8.5).cutThruAll()
    return w.faces("<Z").workplane().polarArray(24, 0, 360, 3).circle(3).cutThruAll().val()


def test_a_discs_own_rim_is_not_a_boss_and_the_plate_is_made_in_tenths():
    """Judge pass of 2026-12-13, second part, finding 7: a plain flange read "4 round holes and 1 round boss"
    (the boss was its rim), and its plate was "62.4 × 67.969 × 5 mm"."""
    disc = importer.import_step(step_bytes(_flange()))
    assert len(disc["part"]["holes"]) == 4 and disc["part"]["bosses"] == []
    a = disc["adapter"]
    # 24 + 12 and 2 × 24 sin 60° = 41.569 across the holes, + Ø6.6 + 2 × 9.9 margin: 62.4 and 67.969, made 68.0
    assert sorted((a["plate"]["length"], a["plate"]["width"])) == [62.4, 68.0] and a["checks"]["ok"]
    assert a["checks"]["worst_axis_offset_mm"] < 1e-8        # the holes did not move with the edge
    _, (plate,) = build_components(a["spec"])
    bb = plate.shape.BoundingBox()
    assert sorted((bb.xlen, bb.ylen)) == pytest.approx([62.4, 68.0], abs=1e-9)   # the size said is the size built


def _bosses(shape: cq.Shape) -> list[float]:
    return sorted(round(b["diameter"], 6) for b in importer.import_step(step_bytes(shape))["part"]["bosses"])


def test_a_hub_on_a_disc_is_the_only_boss():
    """The flange with a Ø30 × 5 hub on it: the hub stands on the disc, and the Ø68 disc under it is the
    part's body, though it no longer runs the whole height of the part (Codex review r22h)."""
    assert _bosses(_flange(hub=5)) == [30.0]


def test_a_disc_with_a_chamfered_edge_has_no_boss():
    """Codex review r22h: a plain Ø68 disc with a 0.5 mm chamfer on its top edge. Its cylinder stops 0.5 mm
    short of the top face; what is between is an edge break, not something the disc stands on."""
    assert _bosses(cq.Workplane("XY").circle(34).extrude(9).faces(">Z").chamfer(0.5).val()) == []


def test_a_disc_with_both_edges_broken_has_no_boss():
    """The cylinder reaches neither end face directly: chamfers on both edges, or fillets."""
    assert _bosses(cq.Workplane("XY").circle(34).extrude(9).faces(">Z or <Z").chamfer(0.5).val()) == []
    assert _bosses(cq.Workplane("XY").circle(34).extrude(9).faces(">Z or <Z").fillet(1).val()) == []


def test_a_boss_wider_than_its_base_is_still_a_boss():
    """Codex review r22g, Medium: a 20 × 20 × 6 block with a centred Ø30 × 3 boss raised from its top. Nothing
    reaches farther from the boss's axis than the boss, so "nothing beyond its radius" alone called it the
    part's rim and dropped it. A rim runs the whole height of the solid; this boss stands on the block."""
    block = cq.Workplane("XY").box(20, 20, 6, centered=(True, True, False)).faces(">Z").workplane().circle(15).extrude(3).val()
    part = importer.import_step(step_bytes(block))["part"]
    assert [(round(b["diameter"], 6), round(b["depth"], 6)) for b in part["bosses"]] == [(30.0, 3.0)]


def test_orientation_does_not_matter():
    """The same plate turned 30° about X and 40° about Z and moved away from the origin."""
    _, (c,) = build_components(default_spec("mounting_plate"))
    turned = (c.shape.rotate(cq.Vector(0, 0, 0), cq.Vector(1, 0, 0), 30).rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 40)
              .translate(cq.Vector(17.0, -42.0, 9.5)))
    r = importer.import_step(step_bytes(turned))
    (pat,) = r["part"]["patterns"]
    assert pat["kind"] == "rectangle" and (pat["a"], pat["b"]) == (pytest.approx(48.0, abs=1e-6), pytest.approx(88.0, abs=1e-6))
    n = np.array(pat["normal"])
    z = np.array([math.sin(math.radians(30)) * math.sin(math.radians(40)), -math.sin(math.radians(30)) * math.cos(math.radians(40)),
                  math.cos(math.radians(30))])
    assert abs(abs(float(n @ z)) - 1) < 1e-9
    assert r["adapter"]["checks"]["ok"] and r["adapter"]["checks"]["worst_axis_offset_mm"] < 1e-8


def test_screw_inference():
    assert importer.screw_for(2.5)[0] == "M3" and "tap-drill size for M3" in importer.screw_for(2.5)[1]
    assert importer.screw_for(3.0)[0] == "M3" and importer.screw_for(4.5)[0] == "M4" and importer.screw_for(6.6)[0] == "M6"
    assert importer.screw_for(5.0)[0] == "M6"          # Ø5 is M6's tap drill before it is M5's nominal size
    size, why = importer.screw_for(7.3)
    assert size is None and "matches no standard" in why


def test_parts_without_a_pattern_and_bad_files():
    wheel = importer.import_step(step_of("wheel"))
    assert wheel["adapter"] is None and "No bolt pattern was found" in wheel["no_adapter_reason"]
    assert wheel["reference"]["count"] > 0                                            # still shown
    # its dished recesses around the hub are listed as recesses, not as two Ø55 "holes" (judge-pass log #32)
    assert [round(r["diameter"], 2) for r in wheel["part"]["recesses"]] == [55.0, 55.0] and wheel["part"]["holes"] == []
    with pytest.raises(DesignError, match="doesn't look like a STEP file"):
        importer.import_step(b"solid ascii stl\nendsolid\n")
    with pytest.raises(DesignError, match="couldn't be read|no solid body"):
        importer.import_step(b"ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n")
    with pytest.raises(DesignError, match="there is no pattern 4"):
        importer.import_step(step_of("mounting_plate"), {"pattern": 3})
    assembly_file = importer.import_step(step_of("motor_mount"))         # nine solids: the largest is used, and it says so
    assert assembly_file["file"]["solids"] == 9 and any("9 solid bodies" in n for n in assembly_file["notes"])


def test_endpoint():
    data = base64.b64encode(step_of("motor_mount", "Motor")).decode()
    with TestClient(app) as c:
        r = c.post("/api/import/step", json={"filename": "motor.step", "data_b64": data, "thickness": 4})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["file"]["name"] == "motor.step" and body["adapter"]["plate"]["thickness"] == 4
        assert body["adapter"]["checks"]["ok"] and body["part"]["patterns"][0]["description"] == "4 × Ø3 holes on a 31 mm square"
        built = c.post("/api/build", json={"spec": body["adapter"]["spec"]})
        assert built.status_code == 200 and built.json()["analysis"]["totals"]["bbox_size"] == pytest.approx([44.6, 44.6, 4.0])
        assert c.post("/api/import/step", json={"data_b64": "not base64 !!"}).status_code == 422
        bad = c.post("/api/import/step", json={"data_b64": base64.b64encode(b"hello").decode()})
        assert bad.status_code == 422 and "STEP file" in bad.text
