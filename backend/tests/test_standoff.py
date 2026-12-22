"""Standoffs and spacers: every valid combination builds, hand-calculated volumes, real threads
that accept a matching rod, feature → face attribution and the template's own parser."""
import itertools
import math

import cadquery as cq
import pytest

from forge.ai import RuleInterpreter, apply_action
from forge.engine import build_components, build_design, exact_bbox
from forge.spec import default_spec, resolve
from forge.templates.standoff import HEX_AF

HEX = lambda a: math.sqrt(3) / 2 * a * a   # noqa: E731 — area of a hexagon `a` across flats
CIRC = lambda d: math.pi / 4 * d * d       # noqa: E731


def so(**params):
    s = default_spec("standoff")
    s["params"].update(params)
    return s


@pytest.mark.parametrize("kind,shape,size,threads", list(itertools.product(
    ("spacer", "female_female", "male_female"), ("hex", "round"), ("m2", "m3", "m5", "m8"), ("pilot", "helical"))))
def test_every_valid_combination_builds(kind, shape, size, threads):
    s = so(kind=kind, shape=shape, size=size, threads=threads, across=HEX_AF[size], length=12)
    rd = resolve(s)
    assert rd.ok, rd.errors
    _, (c,) = build_components(s)
    assert c.shape.isValid() and len(c.shape.Solids()) == 1
    assert (c.mesh_scale == 3.0) == (threads == "helical" and kind != "spacer")


def test_hand_calculated_volumes():
    L, a = 10.0, 5.5
    cases = {
        # M3 clearance hole Ø3.4 right through
        ("spacer", "hex"): HEX(a) * L - CIRC(3.4) * L,
        ("spacer", "round"): CIRC(a) * L - CIRC(3.4) * L,
        # two Ø2.5 pilot holes, 4 mm deep
        ("female_female", "hex"): HEX(a) * L - 2 * CIRC(2.5) * 4,
        ("female_female", "round"): CIRC(a) * L - 2 * CIRC(2.5) * 4,
        # one pilot hole and a plain Ø3 × 6 stud
        ("male_female", "hex"): HEX(a) * L - CIRC(2.5) * 4 + CIRC(3.0) * 6,
    }
    for (kind, shape), want in cases.items():
        _, (c,) = build_components(so(kind=kind, shape=shape))
        assert c.shape.Volume() == pytest.approx(want, rel=1e-9), (kind, shape)
    # numbers, for the record: an M3 hex spacer 10 mm long is 171.2 mm³
    assert cases[("spacer", "hex")] == pytest.approx(171.2, abs=0.05)
    bb = exact_bbox(build_components(so(kind="male_female"))[1][0].shape)
    assert (bb.zmin, bb.zmax) == (pytest.approx(-6.0), pytest.approx(10.0))      # the stud is extra length


def test_hole_depth_is_capped_so_the_holes_never_meet():
    rd = resolve(so(length=6, thread_depth=4))
    assert rd.ok and rd.template._d(rd.params)["depth"] == pytest.approx(2.5)    # (6 − 1) / 2
    _, (c,) = build_components(so(length=6, thread_depth=4))
    assert c.shape.Volume() == pytest.approx(HEX(5.5) * 6 - 2 * CIRC(2.5) * 2.5, rel=1e-9)
    assert resolve(so(kind="male_female", length=6, thread_depth=9)).template._d(resolve(so(kind="male_female", length=6, thread_depth=9)).params)["depth"] == 5.0


def test_real_thread_accepts_a_matching_rod():
    """An M5 standoff with helical threads: a printed M5 rod screws into its top hole with zero
    overlap; half a pitch out of phase the threads collide."""
    P = 0.8
    _, (stand,) = build_components(so(size="m5", across=8.0, length=12, thread_depth=4.8, threads="helical"))
    rod_spec = default_spec("threaded_fastener")
    rod_spec["params"].update(kind="threaded_rod", size="m5", length=8.0, lead_chamfer=False)
    _, (rod,) = build_components(rod_spec)

    def placed(off_pitch: float = 0.0, angle: float = 90.0) -> cq.Shape:
        # the tapped hole's thread starts at z = 12 − 4.8; a screw motion keeps the rod in phase
        return (rod.shape.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), angle)
                .translate(cq.Vector(0, 0, 12 - 4.8 + (angle / 360 + off_pitch) * P)))

    def overlap(b: cq.Shape) -> float:
        r = stand.shape.intersect(b)
        return r.Volume() if r.Solids() else 0.0

    assert overlap(placed()) == pytest.approx(0, abs=1e-6)
    assert overlap(placed(off_pitch=0.5)) > 1


def test_feature_faces_and_reports():
    for kind in ("spacer", "female_female", "male_female"):
        b = build_design(so(kind=kind))
        names = {n["name"] for n in b["feature_tree"] if n["enabled"]}
        tags = {f.get("feature") for f in b["components"][0]["mesh"]["faces"]}
        assert None not in tags and tags <= names, (kind, tags, names)
        assert ("Stud" in tags) == (kind == "male_female") and ("Hole" in tags) == (kind == "spacer")
    b = build_design(so())
    chk = {c["id"]: c for c in b["analysis"]["checks"]}
    assert chk["pilot"]["status"] == "info" and "Ø2.5 is the tap-drill size for M3×0.5" in chk["pilot"]["detail"]
    assert chk["engagement"]["status"] == "warn" and "1.33 × d" in chk["engagement"]["detail"]
    assert b["analysis"]["derived"]["Section area"] == f"{HEX(5.5):.2f} mm²"
    fine = build_design(so(size="m3", threads="helical"))
    assert {c["id"]: c for c in fine["analysis"]["checks"]}["pitch"]["status"] == "fail"       # 0.5 mm pitch doesn't print


def test_validation():
    assert any("wall around the Ø3.4 hole" in e for e in resolve(so(kind="spacer", across=4.5)).errors)
    assert any("too short for its holes" in e for e in resolve(so(length=3)).errors)
    assert any("three pitches" in e for e in resolve(so(size="m8", across=13, length=6, threads="helical")).errors)


@pytest.mark.parametrize("prompt,expect", [
    ("M3 standoff 10 mm", {"size": "m3", "length": 10.0, "kind": "female_female", "across": 5.5}),
    ("Make an M4 hex standoff 12 mm long.", {"size": "m4", "length": 12.0, "shape": "hex", "across": 7.0}),
    ("hex spacer 6 mm long for M4", {"kind": "spacer", "size": "m4", "length": 6.0}),
    ("male-female M5 standoff 20 mm tall with real threads", {"kind": "male_female", "size": "m5", "length": 20.0, "threads": "helical"}),
    ("round M4 standoff 15 mm", {"shape": "round", "size": "m4", "length": 15.0}),
])
def test_template_parses_its_own_phrases(prompt, expect):
    i = RuleInterpreter().interpret(prompt, None)
    spec, errs = apply_action(i.action, None)
    assert not errs and spec["template"] == "standoff", i.action.explanation
    for k, v in expect.items():
        assert spec["params"][k] == v, (k, spec["params"])
    assert resolve(spec).ok
