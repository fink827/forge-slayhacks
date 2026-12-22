"""The run page (scripts/agent_run_view.py) only copies or shortens what a transcript holds."""
import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUNS = os.path.join(ROOT, "docs", "evidence", "agent", "test", "transcripts",
                    "gemini-3.5-flash-lite@generativelanguage.googleapis.com")


def _view():
    spec = importlib.util.spec_from_file_location("agent_run_view", os.path.join(ROOT, "backend", "scripts", "agent_run_view.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load(name):
    with open(os.path.join(RUNS, name), encoding="utf-8") as f:
        return json.load(f)


def test_a_passing_run_shows_every_call_and_the_grade():
    v = _view()
    t, g = _load("t01-bracket-12kg__a1.json"), _load("t01-bracket-12kg__a1.grade.json")
    rows = v.steps(t["messages"])
    assert len(rows) == t["counts"]["tool_calls"] == 9
    assert [r["tool"] for r in rows][:4] == ["list_part_types", "describe_part_type", "build_part", "build_part"]
    assert rows[2]["kind"] == "bad" and rows[2]["text"].startswith("Refused: Say which part type to build.")
    assert rows[5]["text"].startswith("Thickness 2 → 3.8 mm · safety factor 2.54 on the fine mesh")
    page = v.page(t, g, "the/transcript.json")
    assert "Passed: 4 of 4 requirements" in page and "5.46 g ✓" in page
    assert t["brief"]["request"] in page and "the/transcript.json" in page
    assert "http://" not in page.split("final answer")[0]  # the page itself loads nothing


def test_a_run_that_saved_nothing_says_so():
    v = _view()
    t, g = _load("t01-bracket-12kg__a2.json"), _load("t01-bracket-12kg__a2.grade.json")
    page = v.page(t, g, "x.json")
    assert "Not passed: no design" in page and "save_design never returned a saved design" in page
    assert "Passed:" not in page


def test_a_spec_argument_is_shown_by_what_differs_from_the_last_design():
    v = _view()
    assert v.call_args({"spec": {"params": {"t": 2, "w": 5}}}, {"t": 2, "w": 5}) == "‹the design›"
    assert v.call_args({"spec": {"params": {"t": 3, "w": 5}}}, {"t": 2, "w": 5}) == "‹the design, with t 3›"
    assert v.call_args({}, None) == "(no arguments)"
