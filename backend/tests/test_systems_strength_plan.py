"""`strength.plan`: before a strength run, which made parts will be analysed and why the others will not,
found without a finite-element solve. The reason is the one `check` gives."""
import pytest

from forge.systems import examples, strength
from forge.systems.build import assemble


@pytest.fixture(scope="module")
def built():
    return assemble(examples.robot_chassis())


def test_plan_names_every_made_part_and_a_reason_for_those_it_will_not_analyse(built):
    out = strength.strength_plan(examples.robot_chassis())
    made = {p.id for p in built.parts.values() if p.kind == "made"}
    assert {r["part"] for r in out["parts"]} == made
    why = {r["part"]: r["why_not"] for r in out["parts"]}
    assert why["bracket_l"] is None                      # loads derivable: it will be analysed
    assert isinstance(why["wheel_l"], str) and why["wheel_l"]   # a wheel's load case is not modelled


def test_a_reason_in_the_plan_is_the_reason_check_gives(built):
    for p in built.parts.values():
        if p.kind != "made":
            continue
        why = strength.plan(built, p.id)
        if why is None:
            continue                                      # it would be analysed: not run here (a solve)
        c = strength.check(built, p.id)
        assert c["status"] == "unknown" and c["detail"] == "Not checked: " + why


def test_the_package_report_carries_each_parts_verdict_and_never_a_pass_for_one_not_checked(built):
    from forge.systems import package

    _, report, _ = package.build_package(built, {"parts": ["wheel_l"]})   # a part with no derivable load: no solve
    r = report["strength"]["results"]["wheel_l"]
    assert r["status"] == "unknown" and r["safety_factor"] is None and r["why"] and r["label"]
    assert report["strength"]["parts"]["wheel_l"] == "unknown"


def test_the_plan_states_the_package_time_budget(built):
    from forge.systems.package import STRENGTH_BUDGET_S

    assert strength.strength_plan(examples.robot_chassis())["budget_s"] == STRENGTH_BUDGET_S


def test_the_package_row_shows_the_factor_the_verdict_rests_on_not_the_99th_percentile_alone(built):
    """The grounded deck is judged on the lower of its peak and 99th-percentile factors. At a target of 10 it is
    not a pass, and the row must carry the factor that set that, which is below the 99th-percentile one."""
    from forge.systems import package

    c = strength.check(built, "deck", target_sf=10.0, quality="coarse")
    r = c["results"]
    assert c["status"] in ("warn", "fail")
    assert r["safety_factor_governing"] == min(r["safety_factor_p99"], r["safety_factor"])
    assert r["safety_factor_governing"] < 10.0
    _, report, _ = package.build_package(built, {"parts": ["deck"], "target_sf": 10.0, "quality": "coarse"})
    row = report["strength"]["results"]["deck"]
    assert row["status"] == c["status"] and row["safety_factor"] == pytest.approx(r["safety_factor_governing"])
    assert row["safety_factor"] < 10.0           # a warning never sits beside a factor above its target


def test_the_validation_report_leads_with_the_governing_factor_and_names_the_measure(built):
    """The deck at target 10 is judged on its peak, which is below its 99th-percentile factor. VALIDATION.md (the text the
    validation PDF is drawn from) must say which measure the status rests on and give that factor first."""
    from forge.systems import package

    c = strength.check(built, "deck", target_sf=10.0, quality="coarse")
    r = c["results"]
    assert r["safety_factor_governing"] < r["safety_factor_p99"]
    st = {"seconds": 1.0, "load_factor": 2.0, "target_sf": 10.0, "quality": "coarse", "checks": [c], "not_asked": []}
    md = "\n".join(package._strength_md(st)[0])
    gov_line = next(ln for ln in md.splitlines() if ln.startswith("- Safety factor the status rests on"))
    assert f"{r['safety_factor_governing']:.1f}" in gov_line and "peak" in gov_line
    assert "Stress the status rests on (99th percentile" not in md
    peak_line = next(ln for ln in md.splitlines() if ln.startswith("- Stress at the single highest point"))
    p99_line = next(ln for ln in md.splitlines() if ln.startswith("- Stress, 99th percentile"))
    assert "the status rests on this" in peak_line and "the status rests on this" not in p99_line
    assert "- Safety factor, 99th percentile:" in md


def test_a_part_judged_on_its_99th_percentile_says_so(built):
    from forge.systems import package

    c = strength.check(built, "bracket_l")
    st = {"seconds": 1.0, "load_factor": 2.0, "target_sf": 2.0, "quality": "normal", "checks": [c], "not_asked": []}
    gov_line = next(ln for ln in "\n".join(package._strength_md(st)[0]).splitlines() if ln.startswith("- Safety factor the status rests on"))
    assert "99th percentile" in gov_line


def test_a_check_rejected_for_equilibrium_has_no_governing_factor(built, monkeypatch):
    """No verdict (`unknown`) means no governing factor or measure, in the helper and in the package report; the
    diagnostic figures stay on the check."""
    from forge.systems import package

    monkeypatch.setattr(strength, "EQUILIBRIUM_TOL", 1e-12)      # the deck's solve cannot balance to this
    c = strength.check(built, "deck", target_sf=10.0, quality="coarse")
    assert c["status"] == "unknown" and "did not balance" in c["detail"] and c["results"]["safety_factor_p99"] > 0
    assert strength.governing(c["results"], c["status"]) == (None, None)
    _, report, _ = package.build_package(built, {"parts": ["deck"], "target_sf": 10.0, "quality": "coarse"})
    row = report["strength"]["results"]["deck"]
    assert row["status"] == "unknown" and row["safety_factor"] is None and row["why"]


def test_governing_gives_a_measure_only_with_a_verdict():
    r = {"safety_factor_p99": 42.9, "safety_factor": 8.5, "safety_factor_governing": 8.5}
    assert strength.governing(r, "warn") == (8.5, "peak (the single highest point)")
    assert strength.governing({"safety_factor_p99": 3.0, "safety_factor": 2.0}, "pass") == (3.0, "99th percentile")
    assert strength.governing(r, "unknown") == (None, None)


def test_the_deck_paragraph_leads_with_the_governing_peak(built):
    c = strength.check(built, "deck", target_sf=10.0, quality="coarse")
    r = c["results"]
    low = f"{r['safety_factor_governing']:.1f}"
    assert f"safety factor {low} (the lower of the two: at the highest point;" in c["detail"]
    assert f"{r['safety_factor_p99']:.1f} at the 99th percentile)" in c["detail"]
    assert f"({low} at the highest point)" not in c["detail"]      # the old order: the 99th percentile first
