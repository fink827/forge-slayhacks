"""Travel subdivision and grip claims when a drive connection is unverified."""

from copy import deepcopy

import pytest

from forge.systems import examples, gripper
from forge.systems.build import assemble


@pytest.fixture(scope="module")
def built():
    return assemble(examples.gripper())


def test_non_multiple_open_angle_is_checked_in_equal_steps(built):
    spec = built.resolved.spec
    spec = spec.model_copy(update={"duty": spec.duty.model_copy(update={"open_deg": 25})})
    checks, duty = gripper.run(spec, built.parts, built.resolved.values, built.joints)
    # ceil(25/10)=3 steps, so the tested angles are 25/3, 50/3, and 25 degrees.
    assert duty["travel"]["angles_deg"] == pytest.approx([25 / 3, 50 / 3, 25])
    assert duty["travel"]["clashes"] == []
    assert next(c for c in checks if c["id"] == "travel")["status"] == "pass"


def test_unknown_drive_flat_cannot_establish_grip_force(built):
    values = deepcopy(built.resolved.values)
    # Keep the holding torque and finger screws, but remove the evidence of a drive flat.
    values["motor"].pop("shaft_flat_across")
    checks, duty = gripper.run(built.resolved.spec, built.parts, values, built.joints)
    by_id = {check["id"]: check for check in checks}
    assert by_id["coupling"]["status"] == "unknown"
    assert by_id["grip"]["status"] == "unknown"
    assert "grip" not in duty
