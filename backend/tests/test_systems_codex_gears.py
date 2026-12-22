"""Gear geometry and Lewis stress with independent closed-form expectations."""

import math
from types import SimpleNamespace

import numpy as np
import pytest

from forge.materials import MATERIALS
from forge.systems import gears
from forge.systems.frames import FLIP, Interface, trans
from forge.systems.spec import SystemSpec


@pytest.fixture
def pair():
    spec = SystemSpec.model_validate({"kind": "system", "parts": [
        {"id": "pinion", "template": "spur_gear", "material": "al6061"},
        {"id": "gear", "template": "spur_gear", "material": "abs"},
    ]})
    values = {
        "pinion": {"module": 2, "teeth": 20, "pressure_angle": 20, "face_width": 8},
        "gear": {"module": 2, "teeth": 40, "pressure_angle": 20, "face_width": 6},
    }
    bore = {"bore": Interface("bore", "bore", (0, 0, 0))}
    parts = {
        "pinion": SimpleNamespace(transform=np.eye(4), interfaces=bore, cuts=[]),
        "gear": SimpleNamespace(transform=trans(60, 0, 5) @ FLIP, interfaces=bore, cuts=[]),
    }
    return spec, parts, values


@pytest.mark.parametrize(("axial_origin", "status"), [(5, "warn"), (2, "fail")])
def test_opposed_axes_use_signed_face_intervals(pair, axial_origin, status):
    spec, parts, values = pair
    parts["gear"].transform[2, 3] = axial_origin
    check, numbers, state = gears.mesh(spec, parts, values, "pinion", "gear")
    # Pitch radii 2*20/2 + 2*40/2 = 60 mm. Faces [0,8] and [z-6,z] overlap by z.
    assert numbers["centre_distance_mm"] == pytest.approx(60)
    assert numbers["face_in_mesh_mm"] == pytest.approx(axial_origin)
    # The narrower face is 6 mm. At 5 mm overlap it is partial, at 2 mm it is below half (3 mm).
    assert check["status"] == status and check["gate"] is True
    assert state["bad"] == (status == "fail")
    assert ("contact_ratio" in numbers) == (status != "fail")


def test_offset_center_uses_the_working_pressure_angle():
    # Pitch radii 20 and 40, addendum radii 22 and 42, base radii 20c and 40c, c=cos 20°.
    # At 60.035 mm the common tangent between the base circles spans sqrt(60.035²-(60c)²).
    c = math.cos(math.radians(20))
    path = math.sqrt(22**2 - (20*c)**2) + math.sqrt(42**2 - (40*c)**2) - math.sqrt(60.035**2 - (60*c)**2)
    assert gears.contact_ratio(2, 20, 40, 20, 60.035) == pytest.approx(path / (2 * math.pi * c), rel=1e-10)


def test_pair_stress_reports_both_members_and_the_weaker_material(pair):
    spec, _, values = pair
    rows, minimum = gears.pair_stress(spec, values, "pinion", "gear", 1200, 5)
    # eng-fix 2026-12-14: each row also says which strength it was compared with, and why not when it can't be judged
    (pinion, pinion_stress, pinion_sf, pinion_mat, pinion_kind, pinion_why), (gear, gear_stress, gear_sf, gear_mat, gear_kind, gear_why) = rows
    assert pinion_why is None and gear_why is None                   # both are judged
    assert (pinion_kind, gear_kind) == ("yield", "tensile")
    # Pinion radius 2*20/2=20 mm, so both see 1200/20=60 N over 5 mm of shared face.
    # Shigley 14-2 gives Y20=.322 and Y40=.384+(.397-.384)*(40-38)/(43-38).
    # Lewis stress is F/(b*m*Y). Divide the al6061 yield (from the materials table) or 40 MPa tensile by the respective stress.
    pinion_want = 60 / (5 * 2 * 0.322)
    gear_want = 60 / (5 * 2 * (0.384 + (0.397 - 0.384) * 2 / 5))
    assert (pinion, pinion_mat, gear, gear_mat) == ("pinion", "al6061", "gear", "abs")
    assert [pinion_stress, gear_stress] == pytest.approx([pinion_want, gear_want])
    assert [pinion_sf, gear_sf, minimum] == pytest.approx([MATERIALS["al6061"]["yield_mpa"] / pinion_want, 40 / gear_want, 40 / gear_want])
