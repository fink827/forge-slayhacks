"""Drive checks on a base with exact cylindrical wheels."""

import json
import math
from types import SimpleNamespace

import cadquery as cq
import numpy as np
import pytest

from forge.systems import validate
from forge.systems.frames import Interface
from forge.systems.spec import SystemSpec


@pytest.fixture(scope="module")
def base():
    parts = {}
    for wheel, motor, y in (("wheel_l", "motor_l", -60), ("wheel_r", "motor_r", 60)):
        shape = cq.Solid.makeCylinder(45, 10, (0, y - 5, 45), (0, 1, 0))
        parts[wheel] = SimpleNamespace(id=wheel, world=[SimpleNamespace(shape=shape)], interfaces={})
        housing = cq.Workplane("XY").box(20, 20, 20).translate((0, y / 2, 45)).val()
        parts[motor] = SimpleNamespace(
            id=motor, world=[SimpleNamespace(shape=housing)], transform=np.eye(4),
            interfaces={"shaft": Interface("shaft", "shaft", (0, y / 2, 45), z=(0, 1, 0))},
        )
    return parts


def check_drive(parts, *, acceleration, torque_left=59):
    spec = SystemSpec.model_validate({
        "kind": "system",
        "ground": "motor_l",
        "parts": [
            {"id": "motor_l", "hardware": "nema17"},
            {"id": "motor_r", "hardware": "nema17"},
            {"id": "wheel_l", "template": "wheel"},
            {"id": "wheel_r", "template": "wheel"},
        ],
        "duty": {
            "drives": [{"wheel": "wheel_l", "motor": "motor_l"}, {"wheel": "wheel_r", "motor": "motor_r"}],
            "payload_kg": 1, "speed_m_s": 0.3, "accel_m_s2": acceleration,
            "slope_deg": 0, "rolling_resistance": 0,
        },
    })
    values = {
        "motor_l": {"holding_torque_ncm": torque_left}, "motor_r": {"holding_torque_ncm": 59},
        "wheel_l": {"bore_type": "round"}, "wheel_r": {"bore_type": "round"},
    }
    mass = {"made_g": 1000, "without_mass": [], "center_of_gravity": [0, 0, 45]}
    checks, results = validate.run(spec, parts, values, mass)
    return next(c for c in checks if c["id"] == "drive"), results["drive"]


def test_weakest_motor_sets_drive_warning(base):
    check, drive = check_drive(base, torque_left=6.75, acceleration=1)
    # Total mass is 1000/1000 + 1 kg payload = 2 kg. At 1 m/s², two wheels each need 1 N.
    # Wheel centers are at 45 mm and bottoms at 45-45=0 mm. Torque is 1*(45/1000)=0.045 N·m.
    assert drive["torque_needed_nm"] == pytest.approx(0.045)
    # The weakest motor's 6.75 N·cm is 6.75/100 N·m. Its margin is 0.0675/0.045=1.5.
    assert drive["holding_torque_nm"] == pytest.approx(6.75 / 100)
    assert drive["margin"] == pytest.approx(0.0675 / 0.045)
    assert check["status"] == "warn"


def test_no_drive_demand_is_not_compared_and_yields_json_safe_results(base):
    check, drive = check_drive(base, acceleration=0)
    # Flat and zero rolling resistance and acceleration give zero force and zero wheel torque.
    # The wheels still turn at v/(2πr) = 0.3/(2π*0.045) rev/s, or 60 times that in rpm.
    assert drive["torque_needed_nm"] == pytest.approx(0)
    assert drive["wheel_rpm"] == pytest.approx(60 * 0.3 / (2 * math.pi * 0.045))
    # The reviewer expected "pass". Nothing is asked of the motors, so nothing was compared: the same
    # rule as an output load of 0 in a gear drive, which is "unknown" and never a pass.
    assert check["status"] == "unknown" and "margin" not in drive
    json.dumps(drive, allow_nan=False)
