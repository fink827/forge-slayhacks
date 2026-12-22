"""Findings of the judge's-eye pass of 2026-12-11, each written as a test before the code changed.

The two findings about the build package's own text (the motor line of VALIDATION.md, the order of ASSEMBLY.md)
are fixed and tested in tests/test_systems_package_1211.py (package.py)."""
import pytest

from forge.systems import examples
from forge.systems.build import assemble


@pytest.fixture(scope="module")
def robot():
    return assemble(examples.robot_chassis())


def _check(b, cid):
    return next(c for c in b.checks if c["id"] == cid)


# ---------------------------------------------------------------- J2: "the other 0 only place a part"
def test_the_mates_sentence_does_not_count_zero_others(robot):
    d = _check(robot, "mates")["detail"]
    assert d.startswith("All 8 mates hold")
    assert "other 0" not in d
    assert "measured on the solids" in d


# ---------------------------------------------------------------- J4: "Finger A" printed as "Finger a"
def _bom_of(monkeypatch, *labels):
    """view.bom on made parts of one material and one volume that differ only in their names."""
    from types import SimpleNamespace as NS
    from forge.systems import view
    from forge.systems import printing
    monkeypatch.setattr(view.engine, "volume", lambda shape, adaptive: 1000.0)
    monkeypatch.setattr(printing, "same_solid", lambda a, b: True)    # the fakes are one solid: the merge test is about names
    parts = {f"p{i}": NS(id=f"p{i}", kind="made", bought=False, label=label, material="petg", components=[NS(shape=None)],
                         world=[NS(shape=None, adaptive_volume=False)], extras=lambda: ())
             for i, label in enumerate(labels)}
    resolved = NS(spec=NS(part=lambda pid: NS(color=None)))   # no part has a colour of its own (paint.of reads the spec)
    return [(r["part"], r["qty"]) for r in view.bom(NS(parts=parts, mass={"parts": []}, resolved=resolved))]


def test_a_bom_line_keeps_the_capitals_of_the_parts_name(monkeypatch):
    assert _bom_of(monkeypatch, "Finger A", "Finger B") == [("Finger A", 1), ("Finger B", 1)]   # was "Finger a", "Finger b"
    assert _bom_of(monkeypatch, "NEMA plate") == [("NEMA plate", 1)]
    assert _bom_of(monkeypatch, "Left wheel", "Right wheel") == [("Wheel", 2)]   # a left and a right one are still one line


def test_bom_lines_that_differ_only_in_capitals_are_still_one_line(monkeypatch):
    # as before the capitals were kept: the name shown is the first part's
    assert _bom_of(monkeypatch, "Left motor bracket", "Right Motor Bracket") == [("Motor bracket", 2)]
    assert _bom_of(monkeypatch, "Finger A", "finger a") == [("Finger A", 2)]


# ---------------------------------------------------------------- what the page says while a change is checked
def test_a_change_that_only_overloads_the_machine_is_applied_with_its_failing_check():
    """The wait card and the System panel say: a change that leaves the parts not fitting together is
    refused; one that only asks more of them than they can do is applied and the failing check says so."""
    from forge.systems import view
    spec = examples.robot_chassis()
    heavy = view.change_view(spec, [{"part": "duty", "param": "payload_kg", "value": 30}])
    assert heavy["ok"] and not heavy["errors"]
    assert [c["id"] for c in heavy["build"]["checks"] if c["status"] == "fail"] == ["drive"]
    narrow = view.change_view(spec, [{"part": "deck", "param": "width", "value": 40}])
    assert not narrow["ok"] and narrow["errors"] and narrow["build"] is None


# ---------------------------------------------------------------- the recorded Architect run a visitor without a key is shown
def _recorded():
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    shown = root / "frontend" / "src" / "components" / "systems" / "recorded" / "held_gears_5.json"
    saved = root / "docs" / "evidence" / "systems" / "architect_runs" / "heldout" / "held_gears_5.json"
    return shown, saved, json.loads(saved.read_text())


def test_the_recorded_run_in_the_app_is_the_evidence_file_byte_for_byte():
    shown, saved, run = _recorded()
    assert shown.read_bytes() == saved.read_bytes()
    # what the page says about it: it passed on the day, on its second proposal, after FORGE refused the first
    assert run["pass"] and run["route_ok"] and run["date"] == "2026-12-08"
    assert [(a["n"], a["ok"]) for a in run["attempts"]] == [(1, False), (2, True)]
    assert run["attempts"][0]["problems"]


def test_the_recorded_proposal_still_builds_and_fails_only_the_shaft_check_today():
    """Recorded 2026-12-08, before the calculated Shaft stress check existed: its 5 mm aluminium output shaft carries
    the gear's torque and tooth force at load factor 2 with a safety factor under 1 against yield (0.41 with the 6061-T6
    minimum yield, 240 MPa, in the materials table; 0.48 when that table said 276: the check's own number from the measured section). That is a real finding, not a bug: the one check that fails today."""
    from forge.systems.spec import SystemSpec
    _, _, run = _recorded()
    b = assemble(SystemSpec.model_validate(run["spec"]))
    assert [c["id"] for c in b.checks if c["status"] == "fail"] == ["shaft_stress"]
    shaft = next(c for c in b.checks if c["id"] == "shaft_stress")
    from forge.materials import MATERIALS
    assert shaft["numbers"]["safety_factor"] == pytest.approx(MATERIALS["al6061"]["yield_mpa"] / shaft["numbers"]["von_mises_mpa"], rel=1e-6)
    assert shaft["numbers"]["safety_factor"] < 1 and shaft["gate"] is False
    assert b.failing == []          # it reports; it does not stop the build


# ---------------------------------------------------------------- the recording the start screen leads to (2026-12-16)
def _bridge():
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    shown = root / "frontend" / "src" / "components" / "systems" / "recorded" / "h2_inspection_bridge.json"
    saved = root / "docs" / "evidence" / "systems" / "architect_runs" / "heldout2" / "h2_inspection_bridge.json"
    return shown, saved, json.loads(saved.read_text())


def test_the_recorded_bridge_in_the_app_is_the_evidence_file_byte_for_byte():
    shown, saved, run = _bridge()
    assert shown.read_bytes() == saved.read_bytes()
    # what the page says about it: saved on 9 December from gemini-3.5-flash-lite, accepted on its third proposal after
    # FORGE refused one that built and one that did not
    assert run["pass"] and run["route_ok"] and run["date"] == "2026-12-09" and run["model"] == "gemini-3.5-flash-lite"
    assert [(a["n"], a["ok"], a["built"]) for a in run["attempts"]] == [(1, False, True), (2, False, False), (3, True, True)]
    assert run["attempts"][0]["problems"] and run["attempts"][1]["problems"]
    # and about its set: 11 of 13 designs passed the machine score, 5 of 13 had full geometry credit, this one among them
    credit = json_of(saved.parent / "full_credit.json")
    assert (credit["summary"]["designs"], credit["summary"]["designs_machine_pass"], credit["summary"]["designs_full_credit"]) == (13, 11, 5)
    assert next(c for c in credit["cases"] if c["id"] == "h2_inspection_bridge")["full_credit"] is True
    assert (credit["summary"]["declines"], credit["summary"]["declines_full_credit"]) == (3, 3)


def json_of(path):
    import json
    return json.loads(path.read_text())


def test_the_recorded_bridge_still_builds_passes_every_check_and_keeps_its_full_geometry_credit_today():
    """The start screen shows this recording because today's code agrees with the day's verdict: no check fails or
    warns, and the geometry grader that gave it full credit (written after the run) still measures every relation
    the request states."""
    from forge.bench.heldout2_fullcredit import G, inspection_bridge
    _, _, run = _bridge()
    g = G(run["spec"])
    assert [(c["id"], c["status"]) for c in g.b.checks] == [("mates", "pass"), ("interference", "pass"), ("fasteners", "pass")]
    assert g.b.failing == []
    graded = inspection_bridge(g)
    assert len(graded) == 7 and all(c["status"] == "pass" for c in graded)
