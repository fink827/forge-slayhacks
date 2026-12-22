"""The robot base's printed wheel against its motor's drawing (shaft Ø5, 4.5 ± 0.1 across a flat 15 ± 0.25 long),
measured on the finished solids. Printed holes come out 0.1 to 0.2 mm small: here a worst-case shaft is 0.2 larger."""

import cadquery as cq
import pytest

from forge import engine
from forge.systems import examples, printing
from forge.systems.build import assemble

UNDERSIZE = 0.2


@pytest.fixture(scope="module", params=["petg", "pla"])
def base(request):
    s = examples.robot_chassis()
    for p in s["parts"]:
        if p.get("material"):
            p["material"] = request.param
    return assemble(s)


def in_motor_frame(built, pid):
    """The part with its motor's shaft on +z and the shaft's flat toward +y."""
    m = built.parts["motor_l"].transform
    plane = cq.Plane(tuple(m[:3, 3]), tuple(m[:3, 0]), tuple(m[:3, 2]))
    return built.parts[pid].world[0].shape.transformShape(plane.fG)


def shaft(across, flat, grow):
    """Ø5 + grow, `across` + grow over its flat, the flat on the last `flat` of 24 mm. Pushed 0.05 off the flat side when
    it is at its largest: it may lie against the round of the bore."""
    r = (5 + grow) / 2
    cut = cq.Workplane("XY", origin=(0, across + grow - r + 5, 24 - flat)).box(20, 10, flat + 1, centered=(True, True, False))
    return cq.Workplane("XY").circle(r).extrude(24).cut(cut).val()


@pytest.mark.parametrize("across", [4.4, 4.6])
@pytest.mark.parametrize("flat", [14.75, 15.25])
def test_the_bore_goes_on_at_the_drawings_limits_though_printed_small(base, across, flat):
    wheel = in_motor_frame(base, "wheel_l")
    s = shaft(across, flat, UNDERSIZE)
    assert s.BoundingBox().zmax == pytest.approx(24) and engine.exact_bbox(wheel).zmin == pytest.approx(9, abs=1e-3)
    room = min(wheel.intersect(s.translate(cq.Vector(0, -dy, 0))).Volume() for dy in (0, 0.05))
    assert room == pytest.approx(0, abs=1e-3)


def test_the_hub_beside_the_set_screw_is_thick_enough_for_pla(base):
    row = next(r for r in base.joints if r.get("press_on"))
    z = (base.parts["screw_15"].transform[:3, 3] - base.parts["motor_l"].transform[:3, 3]) @ base.parts["motor_l"].transform[:3, 2]
    # the open side of the hub runs from the web (9 + 4) to its end (24), and an M3 thread takes 1.5 to each side
    assert z - 1.5 - 13 == pytest.approx(4) and 24 - z - 1.5 == pytest.approx(4) and row["meets_minimum"]


def test_a_thread_cutting_screw_the_key_and_a_tap_go_straight_in(base):
    row = next(r for r in base.joints if r.get("press_on"))
    m = base.parts["screw_15"].transform
    out, o = cq.Vector(*m[:3, 2]), m[:3, 3]
    def rod(d, start, length):
        return cq.Solid.makeCylinder(d / 2, length, cq.Vector(*(o + start * m[:3, 2])), out)

    # from the hub's outside, all the way out of the wheel. The set screw's end is level with the hub
    start = row["length_mm"] + 0.01
    for d in (5.5 + UNDERSIZE, 3.58 + UNDERSIZE):         # the head of an ISO 4762 M3; the shank of an inch-standard M3 tap
        for pid, p in base.parts.items():
            assert sum(rod(d, start, 80).intersect(c.shape).Volume() for c in p.world) == pytest.approx(0, abs=1e-6), pid
    # with the shaft out, an M3×8 driven to its head goes right through the hub's wall and stays clear of the far side
    assert row["former_mm"] == 8 and row["wall_mm"] + 1.5 < 8 < 8 + 2.65


def test_it_still_prints_without_supports_at_full_size(base):
    e = next(e for e in printing.plan(base) if "wheel_l" in e["ids"])
    b = engine.exact_bbox(base.parts["wheel_l"].world[0].shape)
    assert e["best"]["support"] == 0 and b.ylen == pytest.approx(15, abs=1e-3) and b.xlen == pytest.approx(90, abs=1e-3)
    assert [c["status"] for c in base.checks] == ["pass"] * 8 + ["warn"]      # eng-fix 2026-12-14: the ninth row, Torque through the flats
    assert base.checks[-1]["id"] == "flat_torque"
    assert sorted(r["screw"] for r in base.joints if r.get("screw")) == sorted(
        ["ISO 4026 M3×6"] * 2 + ["ISO 4762 M3×10"] * 4 + ["ISO 4762 M3×12"] * 2 + ["ISO 4762 M3×8"] * 8)
