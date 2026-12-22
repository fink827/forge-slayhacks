"""The release review of 2026-12-08 (findings 3 and 4), reproduced before the fixes."""
import math

import cadquery as cq
import pytest

from forge.spec import default_spec, resolve
from forge.systems import part_sheets

R3 = math.sqrt(3)


def wheel(**params):
    s = default_spec("wheel")
    s["params"].update(params)
    rd = resolve(s)
    assert rd.ok, rd.errors
    return {c.id: c.to_json() for c in rd.template.checks(rd.params)}, rd


def test_the_hub_wall_counts_the_lead_in_entrance():
    """Ø8 hex + 0.1 clearance reaches 8.1/√3 = 4.677; the lead-in's cone starts 1.8 mm further out, 0.523 inside the Ø14 hub."""
    c, rd = wheel(bore_type="hex", bore_diameter=8, hub_diameter=14, bore_lead_in=1.8)
    entrance = 7 - 8.1 / R3 - 1.8
    assert c["hub_wall"]["status"] == "fail" and f"{entrance:.2f} mm" in c["hub_wall"]["detail"]
    # the solid: a circle of radius 7 − 0.523 on the end face is where the cone meets it
    body = rd.template.build(rd.params)[0].shape
    rings = [e for f in body.Faces() if f.geomType() == "CONE" for e in f.Edges() if e.geomType() == "CIRCLE"]
    assert max(e.radius() for e in rings) == pytest.approx(7 - entrance, abs=1e-6)
    # no lead-in, or a round bore: as before
    assert wheel(bore_type="hex", bore_diameter=8, hub_diameter=14)[0]["hub_wall"]["status"] == "pass"
    c = wheel(bore_type="round", bore_diameter=8, hub_diameter=14, bore_lead_in=1.8)[0]["hub_wall"]
    assert c["detail"].startswith(f"{7 - 4.05:.2f} mm") and f"{7 - 4.05 - 1.8:.2f} mm" in c["detail"]


@pytest.mark.parametrize("depth, ends", [(4.997, "closed"), (4.95, "closed"), (5.0, "open")])
def test_a_blind_hole_with_a_thin_floor_is_drawn_blind(depth, ends):
    plate = cq.Workplane("XY").box(20, 20, 5).faces(">Z").workplane().circle(2).cutBlind(-depth).val()
    holes, _, _ = part_sheets.measure(plate)
    assert len(holes) == 1 and sorted(holes[0].ends) == sorted(["open", ends])
