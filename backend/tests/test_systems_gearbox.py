"""The second system, a single-stage gear reduction, through the same code as the robot base:
no branch in build.py knows what a gear is. Closed-form values are worked out here by hand."""
import io
import math
import zipfile

import pytest

from forge.systems import examples, gears, package
from forge.systems.build import assemble, check_for_change
from forge.systems.graph import apply_change, resolve
from forge.systems.spec import SystemSpec


def _check(built, cid):
    return next(c for c in built.checks if c["id"] == cid)


@pytest.fixture(scope="module")
def built():
    return assemble(examples.gear_reduction())


def test_it_builds_and_every_check_passes(built):
    status = {c["id"]: c["status"] for c in built.checks}
    assert status == {"mates": "pass", "interference": "pass", "fasteners": "pass", "mesh": "pass",
                      "coupling": "pass", "drive": "pass", "teeth": "pass", "retention": "warn",
                      "shaft_stress": "pass", "bearing_load": "pass",       # bought hardened D-shaft: safety factor 2.31; no collar or e-clip, so the axial hold is a warning
                      # eng-fix 2026-12-14, two rows added: the printed bores' flats at twice the holding torque (a warning,
                      # safety factor 0.29) and the pinion's push on the motor's shaft (no sourced rating: not checked)
                      "flat_torque": "warn", "motor_shaft_load": "unknown"}
    assert built.failing == []
    assert "meets the flat of shaft" in _check(built, "coupling")["detail"]      # a D-shaped bore on a flat, measured


def test_the_mesh_is_measured_on_the_placed_gears(built):
    d = built.duty
    assert d["ratio"] == pytest.approx(45 / 18)
    assert d["centre_distance_mm"] == pytest.approx(1.5 * (18 + 45) / 2, abs=1e-6)   # 47.25
    assert d["face_in_mesh_mm"] == pytest.approx(8.0)                                # the gear is 2 mm narrower
    assert _check(built, "mesh")["basis"] == "measured" and _check(built, "mesh").get("gate", True)


def test_contact_ratio_against_the_textbook_formula():
    # two 20-tooth, module-1 gears at 20°: ε = 2 (√(11² − 9.3969²) − 10 sin 20°) / (π cos 20°) = 1.557
    rb = 10 * math.cos(math.radians(20))
    want = 2 * (math.sqrt(11 ** 2 - rb ** 2) - 10 * math.sin(math.radians(20))) / (math.pi * math.cos(math.radians(20)))
    assert gears.contact_ratio(1.0, 20, 20, 20.0, 20.0) == pytest.approx(want, rel=1e-9)
    assert want == pytest.approx(1.557, abs=1e-3)


def test_torque_and_tooth_stress_by_hand(built):
    d = built.duty
    assert d["output_holding_ncm"] == pytest.approx(59 * 2.5 * 0.9)      # 132.75 N·cm
    assert d["margin"] == pytest.approx(132.75 / 50)
    # 590 N·mm on a pinion of pitch radius 13.5 mm: 43.70 N; 8 mm in mesh, module 1.5, Y(18) = 0.309
    f_t = 590 / 13.5
    assert gears.tooth_stress(590, 1.5, 18, 8.0) == pytest.approx(f_t / (8 * 1.5 * 0.309))
    # eng-fix 2026-12-14: the row is judged at twice the holding torque (the load factor Shaft stress uses), so 4.24 / 2
    assert d["tooth_load_factor"] == 2.0
    assert d["tooth_safety_factor"] == pytest.approx(50 / (2 * f_t / (8 * 1.5 * 0.309)), rel=1e-6)   # PETG 50 MPa: 2.12
    assert gears.lewis_y(45) == pytest.approx(0.397 + (0.409 - 0.397) * 2 / 7)                   # between 43 and 50
    assert gears.lewis_y(11) is None and gears.lewis_y(301) is None


def test_changing_the_tooth_count_moves_the_axis_and_keeps_the_mesh(built):
    spec = built.resolved.canonical()
    for teeth in (44, 37):     # an even count needs the half-pitch turn, an odd one does not
        ch = apply_change(spec, [{"part": "gear", "param": "teeth", "value": teeth}], check_for_change)
        assert ch.ok, ch.errors
        assert ch.result.duty["centre_distance_mm"] == pytest.approx(1.5 * (18 + teeth) / 2, abs=1e-6)
        assert _check(ch.result, "interference")["status"] == "pass"
        assert _check(ch.result, "mesh")["status"] == "pass"


def test_the_module_travels_from_the_pinion_to_the_gear(built):
    ch = apply_change(built.resolved.canonical(), [{"part": "pinion", "param": "module", "value": 1.25}], check_for_change)
    assert ch.ok, ch.errors
    assert {"ref": "gear.module", "before": 1.5, "after": 1.25} in [{k: c[k] for k in ("ref", "before", "after")} for c in ch.changed]
    assert ch.result.duty["centre_distance_mm"] == pytest.approx(1.25 * 63 / 2, abs=1e-6)


def test_a_gear_turned_tooth_on_tooth_is_refused_by_the_overlap_check(built):
    spec = built.resolved.canonical()
    mate = next(m for m in spec["mates"] if m["b"] == "gear.bore")
    mate["angle"] = 4.0                       # half a pitch of 45 teeth: a tooth where the gap should be
    errors, _ = check_for_change(resolve(spec))
    assert any("overlap" in e for e in errors)


def test_axes_at_the_wrong_distance_fail_the_mesh_check(built):
    spec = built.resolved.canonical()
    for m in spec["mates"]:
        if m["b"] in ("bearing_back.side_b", "bearing_front.side_b"):
            m["dx"] = f"({m['dx']}) + 1"      # the output axis 1 mm further out
    b = assemble(spec)
    mesh = _check(b, "mesh")
    assert mesh["status"] == "fail" and "48.250 mm apart" in mesh["detail"] and "47.250" in mesh["detail"]
    assert mesh in b.failing
    assert _check(b, "teeth")["status"] == "unknown"      # not judged, and not shown as a pass


def cut_gear(spec, gear, diameter, dx, dy=0.0):
    """A round hole through `gear`, `dx`, `dy` from its axis, made by a pass joint of a cylinder 100 mm away."""
    spec["parts"].append({"id": "tool", "template": "custom", "params": {"base_shape": "cylinder", "diameter": diameter, "height": 10}})
    spec["mates"].append({"a": f"{gear}.front", "b": "tool.bottom", "kind": "against", "offset": 100, "dx": dx, "dy": dy})
    spec["joints"].append({"kind": "pass", "at": "tool.axis", "through": [gear], "clearance": 0, "title": "Stray cut"})
    return spec


@pytest.mark.parametrize("dx", [20, -20])          # toward the gear, and away: the pinion turns right round
def test_teeth_cut_away_by_a_joint_do_not_mesh(dx):
    # tips 15 mm from the axis, roots 13.5 - 1.875 = 11.625. The Ø26 hole, 20 mm off, reaches in to 7 mm
    b = assemble(cut_gear(examples.gear_reduction(), "pinion", 26, dx))
    mesh = _check(b, "mesh")
    assert mesh["status"] == "fail" and "teeth of pinion" in mesh["detail"] and mesh in b.failing
    assert _check(b, "drive")["status"] == _check(b, "teeth")["status"] == "unknown"
    assert "margin" not in b.duty and "tooth_safety_factor" not in b.duty and "contact_ratio" not in b.duty
    # a circle of radius 13 at 20 mm covers a whole tooth out to 15 mm within acos((15² + 20² - 13²) / (2 x 15 x 20)) = 40.5°
    # of its middle, and at the root within 37.6°; teeth are 20° apart and one points at the hole: 3 to 5 are lost
    assert 3 <= b.duty["teeth_cut"]["pinion"] <= 5


def test_a_nick_in_the_teeth_leaves_the_torque_unknown():
    b = assemble(cut_gear(examples.gear_reduction(), "gear", 1.5, 0, 33.75))      # in the teeth, at the pitch radius
    assert _check(b, "mesh")["status"] == "warn" and "cuts into 1 of the teeth of gear" in _check(b, "mesh")["detail"]
    assert _check(b, "drive")["status"] == _check(b, "teeth")["status"] == "unknown" and "margin" not in b.duty


def test_a_hole_well_inside_the_teeth_changes_nothing(built):
    b = assemble(cut_gear(examples.gear_reduction(), "gear", 8, 0, 20))           # out to 24 mm; the roots are at 31.9
    assert [_check(b, c)["status"] for c in ("mesh", "drive", "teeth")] == ["pass"] * 3
    assert b.duty["margin"] == built.duty["margin"]


def test_a_load_past_the_motor_fails_the_torque_check_but_is_accepted(built):
    ch = apply_change(built.resolved.canonical(), [{"part": "duty", "param": "load_torque_ncm", "value": 100}], check_for_change)
    assert ch.ok
    drive = _check(ch.result, "drive")
    # eng-fix 2026-12-14: 132.75 / 100 = 1.33 × is a warning, as the same margin is in the base and the gripper (it failed
    # before); under 1 × it fails, and is still accepted
    assert drive["status"] == "warn" and "1.3 times" in drive["detail"]
    ch = apply_change(built.resolved.canonical(), [{"part": "duty", "param": "load_torque_ncm", "value": 140}], check_for_change)
    assert ch.ok
    drive = _check(ch.result, "drive")
    assert drive["status"] == "fail" and "0.9 times" in drive["detail"] and "cannot hold the load" in drive["detail"]


def test_no_load_given_is_not_a_pass(built):
    spec = built.resolved.canonical()
    spec["duty"]["load_torque_ncm"] = 0
    assert _check(assemble(spec), "drive")["status"] == "unknown"


def test_opposed_screws_in_a_spacer_share_its_length(built):
    rows = [j for j in built.joints if j["kind"] == "bolt" and (j.get("into") or "").startswith("spacer_")]
    assert len(rows) == 8
    for r in rows:
        assert r["shares_axis_mm"] == pytest.approx(20.0)
        assert r["engagement_mm"] <= 20 / 2 - 0.5 and r["meets_minimum"]
        assert r["screw"] == "ISO 4762 M3×12"


def test_a_duty_must_name_parts_of_the_system():
    spec = examples.gear_reduction()
    spec["duty"]["gear"] = "nothing"
    with pytest.raises(ValueError, match="nothing"):
        SystemSpec.model_validate(spec)


def test_the_build_package_reads_back(built):
    data, report, name = package.build_package(built)
    assert report["ok"] and name == "single_stage_gear_reduction_build_package.zip"
    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    assert {"assembly.step", "parts/pinion.stl", "parts/gear.step", "bom.csv", "ASSEMBLY.md", "VALIDATION.md"} <= names
    text = z.read("VALIDATION.md").decode()
    assert "Gear mesh: PASS" in text and "Gears on their shafts: PASS" in text and "Held along the axis: WARNING" in text and "Shigley" in text
    assert "ISO 15" in z.read("bom.csv").decode()


def test_the_architect_loop_sends_a_bad_mesh_back_and_accepts_the_repair():
    """Scripted stand-in for the model: a gearbox whose axes are 1 mm too far apart, then the fix."""
    import copy
    import json

    from forge.systems import architect, view

    good = examples.gear_reduction()
    wrong = copy.deepcopy(good)
    for m in wrong["mates"]:
        if m["b"] in ("bearing_back.side_b", "bearing_front.side_b"):
            m["dx"] = f"({m['dx']}) + 1"
    left, seen = [json.dumps({"spec": wrong, "notes": []}), json.dumps({"spec": good, "notes": ["axes at m (z1 + z2) / 2"]})], []

    def chat(messages):
        seen.append(copy.deepcopy(messages))
        return left.pop(0), 1000

    out = architect.design(chat, "a 2.5 : 1 gear reduction for a NEMA 17", lambda s: (view.build_view(copy.deepcopy(s)), []), lambda e: None)
    assert out["ok"] and len(out["attempts"]) == 2
    assert "48.250 mm apart" in seen[1][-1]["content"]          # FORGE's measurement went back to the model
    assert "gear_drive" in seen[0][0]["content"] and "spur_gear" in seen[0][0]["content"] + seen[0][1]["content"]


def test_a_request_about_gears_is_shown_the_gear_example_and_others_are_not():
    from forge.systems import architect

    gear = architect.first_messages("a 3 : 1 gear reduction for a stepper")[0]["content"]
    base = architect.first_messages("a two-wheel robot base that carries 1 kg")[0]["content"]
    assert "Single-stage gear reduction" in gear and "mod(gear.teeth, 2)" in gear
    assert "Single-stage gear reduction" not in base and "Motor stand" in base and "Two-wheel robot base" in base
    assert "Two-wheel robot base" not in gear
    assert architect.worked_examples("gear")[1][1]["duty"]["kind"] == "gear_drive"


def test_the_bought_shaft_is_purchased_in_every_listing(built):
    """The output shaft keeps its solid and material for the checks, but is bought: purchased in the summary and the BOM,
    no print file, no fabrication sheet, and its seller's page is its source."""
    from forge.systems import package as pkg, part_sheets
    assert built.parts["shaft"].bought and built.summary()["parts"][[p["id"] for p in built.summary()["parts"]].index("shaft")]["bought"] is True
    assert not any(p.bought for pid, p in built.parts.items() if pid != "shaft")
    rows = pkg.bom(built)
    row = next(r for r in rows if r["ids"] == ["shaft"])
    assert row["process"] == "Purchased" and row["material"] == "Bearing steel 100Cr6, hardened"
    assert row["source"].startswith("KB-3D") and "kb-3d.com" in row["source"]
    assert ["shaft"] not in part_sheets.groups(built)
    data, report, _ = pkg.build_package(built)
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert not any("shaft" in n for n in names if n.startswith("print/")) and "parts/shaft.step" in names      # the solid is still given for CAD
    assert "buy; dimensions per KB-3D" in zipfile.ZipFile(io.BytesIO(data)).read("ASSEMBLY.md").decode()


def test_bought_from_needs_a_modelled_part():
    spec = examples.gear_reduction()
    next(p for p in spec["parts"] if p["id"] == "motor")["bought_from"] = "somewhere"
    with pytest.raises(ValueError, match="bought_from"):
        SystemSpec.model_validate(spec)


# ---------------------------------------------------------------- Codex r22f: the bought claim is FORGE's, and it holds only for the cited part
def _classify(built):
    """What every consumer says of one part: the summary, the BOM, the sheets, the print groups."""
    from forge.systems import part_sheets, printing
    out = {}
    for pid, p in built.parts.items():
        if p.kind != "made":
            continue
        row = next(r for r in pkg_bom(built) if pid in r["ids"])
        out[pid] = {"bought": p.bought, "bom": row["process"], "sheet": any(pid in g for g in part_sheets.groups(built)),
                    "print": any(pid == q.id for g in printing.groups(built) for q in g)}
    return out


def pkg_bom(built):
    return package.bom(built)


def test_free_text_bought_from_is_refused_not_trusted():
    for bad in (" ", "", "Vendor A", "kb3d_d_shaft_5x45 "):
        spec = examples.gear_reduction()
        next(p for p in spec["parts"] if p["id"] == "back")["bought_from"] = bad      # a PETG plate
        with pytest.raises(ValueError, match="bought_from"):
            SystemSpec.model_validate(spec)


def test_every_listing_classifies_each_part_the_same_way(built):
    got = _classify(built)
    assert got["shaft"] == {"bought": True, "bom": "Purchased", "sheet": False, "print": False}
    for pid, c in got.items():
        if pid != "shaft":
            assert c["bought"] is False and c["bom"] != "Purchased" and c["sheet"], pid
    assert got["back"]["print"] is True


def test_a_catalogue_key_on_a_printed_plate_is_not_bought_and_is_still_made_everywhere():
    """The key names the shaft: on a PETG plate its size and material do not match, so the claim is dropped everywhere."""
    spec = examples.gear_reduction()
    next(p for p in spec["parts"] if p["id"] == "back")["bought_from"] = "kb3d_d_shaft_5x45"
    b = assemble(spec)
    c = _classify(b)["back"]
    assert c == {"bought": False, "bom": "3D print", "sheet": True, "print": True}
    assert b.parts["back"].bought_dropped and b.parts["back"].source is None


@pytest.mark.parametrize("edit,says", [
    (("link", "shaft.height", "back.height + spacer_1.height + front.height + 20"), "length is 50.0000 mm"),
    (("param", "gear", "flat_depth", 0.5), "at 2.0000 mm from the axis"),
    (("param", "shaft", "diameter", 6.0), "no cylindrical face of Ø5"),
    (("material", "shaft", "steel1018"), "material is steel1018")])
def test_an_edit_that_leaves_the_cited_shaft_drops_the_purchase_claim(edit, says):
    spec = examples.gear_reduction()
    if edit[0] == "link":
        next(l for l in spec["links"] if l["set"] == edit[1])["to"] = edit[2]
    elif edit[0] == "param":
        next(p for p in spec["parts"] if p["id"] == edit[1])["params"][edit[2]] = edit[3]
        if (edit[1], edit[2]) == ("shaft", "diameter"):
            spec["links"] = [l for l in spec["links"] if l["set"] not in ("shaft.diameter",)]
    else:
        next(p for p in spec["parts"] if p["id"] == edit[1])["material"] = edit[2]
    b = assemble(spec)
    sh = b.parts["shaft"]
    assert not sh.bought and sh.source is None and any(says in w for w in sh.bought_dropped), sh.bought_dropped
    c = _classify(b)["shaft"]
    assert c["bom"] == "CNC machine" and c["sheet"] is True, c      # listed and drawn as a made part again
    assert b.summary()["parts"][[p["id"] for p in b.summary()["parts"]].index("shaft")]["bought_dropped"]


def test_purchases_of_one_name_from_two_sources_are_two_bom_lines():
    from types import SimpleNamespace as NS
    from forge.systems import view
    mk = lambda i, src: NS(id=i, kind="made", bought=True, label="Plate", material="steel1018", source=src,
                           world=[NS(shape=None, adaptive_volume=False)], extras=lambda: ())
    parts = {"a": mk("a", "Vendor A"), "b": mk("b", "Vendor B"), "c": mk("c", "Vendor A")}
    import forge.systems.view as v
    orig = v.engine.volume
    v.engine.volume = lambda shape, adaptive: 1000.0
    try:
        rows = view.bom(NS(parts=parts, mass={"parts": []}))
    finally:
        v.engine.volume = orig
    assert [(r["source"], r["qty"], r["ids"]) for r in rows] == [("Vendor A", 2, ["a", "c"]), ("Vendor B", 1, ["b"])]


def test_the_mass_note_and_the_mcp_notes_say_from_the_modelled_solid(built):
    note = built.mass["note"]
    assert "from its modelled solid" in note and "datasheet" in note          # the datasheet clause is for the real purchased parts
    from forge.routes import mcp_systems
    import inspect
    src = inspect.getsource(mcp_systems)
    assert "from its modelled solid" in src and "Made parts: " not in src and "must be the id of a made part of this system" not in src


def _plate_with_key(**part):
    spec = examples.gear_reduction()
    sh = next(p for p in spec["parts"] if p["id"] == "shaft")
    sh.update(part)
    return assemble(spec).parts["shaft"]


def test_a_steel_box_of_the_shafts_size_is_not_the_bought_shaft():
    """Codex r22i: a 5 × 4 × 45 box in 100Cr6 has the cited bounding box and material; it has no round face and no D-cut."""
    spec = {"kind": "system", "name": "One bar", "ground": "rod", "links": [], "mates": [], "joints": [],
            "parts": [{"id": "rod", "template": "custom", "name": "Output shaft", "material": "steel100cr6", "bought_from": "kb3d_d_shaft_5x45",
                       "params": {"base_shape": "box", "length": 5, "width": 4, "height": 45}}]}
    p = assemble(spec).parts["rod"]
    assert not p.bought and p.source is None
    assert any("no cylindrical face of Ø5" in w for w in p.bought_dropped), p.bought_dropped
    assert any("4 flat faces" in w for w in p.bought_dropped)
    bb = p.components[0].shape.BoundingBox()          # the bounding box alone IS the cited one, which is why it was not enough
    assert (round(bb.xlen, 3), round(bb.ylen, 3), round(bb.zlen, 3)) == (5.0, 4.0, 45.0)


def test_a_round_bar_of_the_same_size_without_the_flat_is_not_the_bought_shaft():
    p = _plate_with_key(features=[])
    assert not p.bought and any("0 flat faces" in w for w in p.bought_dropped), p.bought_dropped


def test_a_groove_cut_into_the_cited_shaft_makes_it_a_made_part():
    p = _plate_with_key(features=examples.gear_reduction()["parts"][[q["id"] for q in examples.gear_reduction()["parts"]].index("shaft")]["features"]
                        + [{"op": "revolve", "mode": "cut", "profile": [[2.0, 35], [3, 35], [3, 36], [2.0, 36]]}])
    assert not p.bought and any("another round face" in w for w in p.bought_dropped), p.bought_dropped


def test_the_decision_reads_the_solid_after_the_joint_cuts(monkeypatch):
    """Codex r22i: the check runs on the finished solid. A joint that cuts a cross hole through the cited shaft (a cut the plan
    adds, as a real joint's would) takes it out of the cited part; read before the cuts it would have passed."""
    import cadquery as cq
    from forge.systems import build, joints
    real = build.jn.plan

    def plan(*a, **k):
        r = real(*a, **k)
        z = 30.0     # a Ø1.2 hole across the round part of the shaft, in world coordinates of the build
        sh = a[1]["shaft"]
        c = cq.Workplane("YZ").circle(0.6).extrude(20, both=True).val().moved(cq.Location(cq.Vector(*(sh.transform[:3, 3] + sh.transform[:3, 2] * z))))
        r.cuts.append(joints.Cut("shaft", c, "a cross hole for the test"))
        return r
    monkeypatch.setattr(build.jn, "plan", plan)
    p = assemble(examples.gear_reduction()).parts["shaft"]
    assert p.cuts == ["a cross hole for the test"]
    assert not p.bought and any("cylindrical" in w or "another round face" in w for w in p.bought_dropped), p.bought_dropped


def test_the_comparison_is_labelled_nominal_and_prints_decimals():
    """A shaft 0.02 mm too long is refused, and the words say it is a comparison with the catalogue's nominal size."""
    spec = examples.gear_reduction()
    next(l for l in spec["links"] if l["set"] == "shaft.height")["to"] = "back.height + spacer_1.height + front.height + 15.02"
    why = assemble(spec).parts["shaft"].bought_dropped
    assert any("length is 45.0200 mm" in w and "nominal, within ±0.01 mm" in w for w in why), why
    spec = examples.gear_reduction()
    next(l for l in spec["links"] if l["set"] == "shaft.height")["to"] = "back.height + spacer_1.height + front.height + 15.005"
    assert assemble(spec).parts["shaft"].bought       # 0.005 mm is inside the ±0.01 mm


def test_a_dropped_claim_does_not_keep_the_size_in_the_name():
    spec = examples.gear_reduction()
    sh = next(p for p in spec["parts"] if p["id"] == "shaft")
    sh["material"] = "steel1018"
    b = assemble(spec)
    assert "45" not in b.parts["shaft"].label and "D-cut" not in b.parts["shaft"].label


# ---------------------------------------------------------------- Codex r22k: where the flat runs is part of the cited part (FORGE's assumption)
def _d_shaft(lo: float, hi: float):
    """A Ø5 × 45 rod in its own frame with a 1 mm D-flat (1.5 mm from the axis) from z = lo to z = hi."""
    import cadquery as cq
    rod = cq.Workplane("XY").circle(2.5).extrude(45).val()
    return rod.cut(cq.Workplane("XY").box(8, 3, hi - lo, centered=(True, False, False)).translate((0, 1.5, lo)).val())


@pytest.mark.parametrize("lo,hi,says", [
    (0.0, 34.0, "its flat runs 0.0000 to 34.0000 mm"),        # at the wrong end
    (0.0, 45.0, "45.0000 mm long"),                           # the full length
    (44.0, 45.0, "1.0000 mm long"),                           # a 1 mm long flat at the right end
    (5.0, 39.0, "its flat runs 5.0000 to 39.0000 mm"),        # buried: reaches neither end
])
def test_the_flats_extent_must_be_the_models_assumed_one(lo, hi, says):
    from forge.systems import bought
    why = bought.mismatches("kb3d_d_shaft_5x45", _d_shaft(lo, hi), "steel100cr6")
    assert any(says in w and "assumption because the seller states no extent" in w for w in why), why
    assert bought.mismatches("kb3d_d_shaft_5x45", _d_shaft(11.0, 45.0), "steel100cr6") == []      # the modelled extent is accepted
    assert bought.mismatches("kb3d_d_shaft_5x45", _d_shaft(11.005, 45.0), "steel100cr6") == []    # within the nominal ±0.01 mm


def test_a_one_part_system_with_a_1_mm_pocket_is_not_the_bought_shaft():
    spec = {"kind": "system", "name": "One rod", "ground": "rod", "links": [], "mates": [], "joints": [],
            "parts": [{"id": "rod", "template": "custom", "name": "Output shaft", "material": "steel100cr6", "bought_from": "kb3d_d_shaft_5x45",
                       "params": {"base_shape": "cylinder", "diameter": 5, "height": 45},
                       "features": [{"op": "pocket", "y": 2.5, "length": 6, "width": 2.0, "depth": 1}]}]}
    p = assemble(spec).parts["rod"]
    assert not p.bought and any("1.0000 mm long" in w for w in p.bought_dropped), p.bought_dropped
    spec["parts"][0]["features"][0]["depth"] = 34       # the same part with the modelled extent is the cited one
    assert assemble(spec).parts["rod"].bought


def test_the_stock_gearbox_still_shows_the_shaft_bought_from_kb3d_at_sf_4_63(built):
    sh = built.parts["shaft"]
    assert sh.bought and "KB-3D" in sh.source and "FORGE ASSUMES a single flat 34 mm long" in sh.source and "not the seller's" in sh.source
    c = next(c for c in built.checks if c["id"] == "shaft_stress")
    # eng-fix 2026-12-14: the stress on a stretch with a flat carries an assumed stress-concentration factor of 2: 4.63 / 2
    assert c["status"] == "pass" and round(c["numbers"]["safety_factor"], 2) == 2.31
    assert round(c["numbers"]["safety_factor"] * c["numbers"]["stress_concentration"], 2) == 4.63


def test_a_round_lip_microns_short_of_the_end_is_not_the_bought_shaft():
    """Codex r22l: a Ø5 × 44.995 rod with the 34 mm flat and a full-radius cap from z = 44.995 to 45. The gap is inside the nominal
    ±0.01 mm; the flat does not meet the end face, and the lip would block a D-bore."""
    import cadquery as cq
    from forge.systems import bought
    rod = cq.Workplane("XY").circle(2.5).extrude(44.995).val()
    rod = rod.cut(cq.Workplane("XY").box(8, 3, 34, centered=(True, False, False)).translate((0, 1.5, 10.995)).val())
    capped = rod.fuse(cq.Workplane("XY").circle(2.5).extrude(0.005).translate((0, 0, 44.995)).val()).clean()
    why = bought.mismatches("kb3d_d_shaft_5x45", capped, "steel100cr6")
    assert any("does not reach the end face" in w for w in why), why
    assert bought.mismatches("kb3d_d_shaft_5x45", _d_shaft(11.0, 45.0), "steel100cr6") == []
