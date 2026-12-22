"""Exact bolt loads and the limiting support-apex free body."""

import numpy as np
import pytest

from forge.systems import strength


def test_translated_bolt_group_resolves_coupled_moments_per_bolt():
    points = np.array([[2, 2, 0], [-2, -2, 0], [-1, 1, 0], [1, -1, 0]]) + [7, -4, 5]
    # Centered sums give Jxx=Jyy=10, Jxy=-6 and Jzz=20. With omega=(1,2,3), J*omega=(-2,14,60).
    forces = strength.bolt_group(points, np.array([4, 8, 12]), np.array([-2, 14, 60]))
    # Direct load is (1,2,3) per bolt. Add omega×(x,y,0)=(-3y,3x,y-2x) in the order above.
    assert forces == pytest.approx(np.array([[-5, 8, 1], [7, -4, 5], [-2, -1, 6], [4, 5, 0]]))


@pytest.mark.parametrize("cg_along", [3, 4])
def test_when_only_the_skid_carries_weight_the_cg_must_be_directly_above_it(cg_along):
    wheels = [np.array([0.0, 0, 0]), np.array([10.0, 0, 0])]
    skid = {"id": "front", "at": np.array([3.0, 10, 0]), "gap": 0.5}
    cg = np.array([cg_along, 10.0, 20])
    up = np.array([0, 0, 1.0])
    # Moments about the wheel line give Rs*10=20*10, so Rs=20 N and both wheel reactions are zero.
    # At x=3 the skid balances the full load. At x=4 an unbalanced moment of 20*(4-3)=20 N·mm remains.
    if cg_along == 3:
        wheel_push, support_push, _ = strength.standing_reactions(20, cg, wheels, [skid], up)
        assert wheel_push == pytest.approx([0, 0])
        assert support_push == pytest.approx({"front": 20})
    else:
        with pytest.raises(strength.NotDerivable, match="falls over"):
            strength.standing_reactions(20, cg, wheels, [skid], up)
