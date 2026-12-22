"""The practice scores the site shows (frontend/src/data/own-model-results.json) are counted again from the runs kept word for word in
docs/evidence/ownmodel/exam/runs/. A round with no kept run (round 4's practice exam ran on the training laptop) is not checked here."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RESULTS = json.loads((ROOT / "frontend/src/data/own-model-results.json").read_text())
RUNS = ROOT / "docs/evidence/ownmodel/exam/runs"
PRACTICE = RESULTS["practice"]
ROUNDS = {r["round"]: r for r in PRACTICE["rounds"]}


def _design_run(n: int) -> Path:
    return RUNS / ("practice_before_with_manual.json" if n == 0 else f"practice_round_{n}.json")


@pytest.mark.parametrize("n", sorted(n for n in ROUNDS if _design_run(n).exists()))
def test_designs_declines_and_first_answers_are_those_of_the_kept_run(n):
    rows = json.loads(_design_run(n).read_text())
    assert len(rows) == PRACTICE["designs_of"] + PRACTICE["declines_of"] == PRACTICE["first_try_of"]
    designs = [r for r in rows if r["kind"] != "decline"]
    declines = [r for r in rows if r["kind"] == "decline"]
    assert len(designs) == PRACTICE["designs_of"] and len(declines) == PRACTICE["declines_of"]
    got = ROUNDS[n]
    assert got["designs"] == sum(r["pass"] for r in designs)
    assert got["declines"] == sum(r["pass"] for r in declines)
    assert got["first_try"] == sum(r["pass"] and len(r["answers"]) == 1 for r in rows)


@pytest.mark.parametrize("n", sorted(n for n in ROUNDS if (RUNS / f"changes_round_{n}.json").exists()))
def test_changes_are_those_of_the_kept_run(n):
    rows = json.loads((RUNS / f"changes_round_{n}.json").read_text())
    assert len(rows) == PRACTICE["changes_of"]
    assert ROUNDS[n]["changes"] == sum(r["pass"] for r in rows)


def test_every_round_since_the_change_exam_began_has_a_kept_change_run():
    measured = [n for n, r in ROUNDS.items() if r.get("changes") is not None]
    assert measured and all((RUNS / f"changes_round_{n}.json").exists() for n in measured)


def test_a_round_measured_twice_shows_the_later_run_and_says_so():
    for r in PRACTICE["rounds"]:
        if "earlier" in r:
            assert r["earlier"]["designs"] != r["designs"] or r["earlier"]["declines"] != r["declines"]
            assert _design_run(r["round"]).exists()


def test_only_the_last_round_is_a_picked_version():
    assert [r["round"] for r in PRACTICE["rounds"] if r.get("picked")] in ([], [max(ROUNDS)])


# ---------------------------------------------------------------- the sealed exam (taken once, on 2026-12-21)
# Its outputs may not go inside a git repository (exam/SEALED.md); the counts by kind each run printed are in SEALED.md's table, and the
# site's results file must say the same. The line was fixed on 2026-12-19, before any result.
SEALED = RESULTS["sealed"]
LINE = {"designs": 60, "declines": 80, "gain": 20}


def _sealed_table() -> dict[str, list[int]]:
    text = (ROOT / "docs/evidence/ownmodel/exam/SEALED.md").read_text()
    rows = {}
    for line in text[text.index("## Result"):].splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 6 and cells[1].isdigit():
            rows[cells[0]] = [int(c) for c in cells[1:]]
    return rows


def test_the_sealed_scores_are_those_the_runs_printed():
    rows = _sealed_table()
    copy, before, after = (rows[k] for k in ("Copy the nearest example (ordinary code)",
                                             "Qwen3.5 0.8B before training, with the manual and five worked examples", "Round 6, the final model"))
    for row in (copy, before, after):
        assert sum(row[:3]) == row[3]               # near, compose and combine add up to the designs
    assert (SEALED["designs_of"], SEALED["declines_of"]) == (48, 12)
    assert [SEALED["after"]["designs"], SEALED["after"]["declines"]] == after[3:] == [27, 12]
    assert [SEALED["before"]["designs"], SEALED["before"]["declines"]] == before[3:] == [2, 8]
    assert [SEALED["copy_rule"]["designs"], SEALED["copy_rule"]["declines"]] == copy[3:] == [9, 3]
    assert after[:3] == [6, 14, 7]
    # the round that sat it is the one picked for the practice exam
    assert SEALED["round"] == next(r["round"] for r in PRACTICE["rounds"] if r.get("picked")) == 6


def _need(key: str) -> int:
    return -(-LINE[key] * SEALED[f"{key}_of"] // 100)


def test_the_model_missed_the_line_on_designs_alone():
    after, before, copy = SEALED["after"], SEALED["before"], SEALED["copy_rule"]
    assert (_need("designs"), _need("declines")) == (29, 10)
    assert after["designs"] < _need("designs")                                   # 27 < 29: missed
    assert after["declines"] >= _need("declines")                                # 12 >= 10
    gain = 100 * (after["designs"] - before["designs"]) / SEALED["designs_of"]
    assert gain >= LINE["gain"] and round(gain) == 52
    assert after["designs"] > copy["designs"]


def _here(doc: str) -> None:
    """The entry's text (docs/DEVPOST.md) is left out of the public copy, which has no docs/HANDOFF.md either. There, and
    only there, what it says cannot be read."""
    if doc == "docs/DEVPOST.md" and not (ROOT / doc).exists() and not (ROOT / "docs/HANDOFF.md").exists():
        pytest.skip("the public copy leaves the entry's text out")


@pytest.mark.parametrize("doc, said", [
    ("README.md", "model missed it and is not released: the site doesn't use it, and its file is not published"),
    ("README.md", "| Round 6, the final model | 25 of 32 | 8 of 8 | 27 of 48 | 12 of 12 |"),
    ("docs/DEVPOST.md", "against a bar fixed before any result: 29 of 48 machines right and 10 of 12 impossible requests turned down. It got 27 and 12. It missed the first bar, so the model is not released and is not on the site."),
    ("docs/DEVPOST.md", "the trained model file is not distributed and the site doesn't use it."),
    ("NOTICE.md", "The trained model file is not distributed, and the site does not use it"),
    ("docs/evidence/ownmodel/TRAINING.md", "**The model missed the bar on designs, 27 of 48, so it is not released.**"),
])
def test_below_the_line_every_text_says_the_model_is_not_released(doc, said):
    _here(doc)
    assert SEALED["after"]["designs"] < _need("designs")
    assert said in " ".join((ROOT / doc).read_text().split())


def test_below_the_line_no_text_offers_the_model_file_or_its_score_slots():
    for doc in ("README.md", "NOTICE.md", "docs/evidence/ownmodel/TRAINING.md", "docs/DEVPOST.md"):
        _here(doc)          # the last one: the rest are read in every copy
        text = (ROOT / doc).read_text()
        for slot in ("[[WEIGHTS_URL]]", "[[SEALED_", "[[PRACTICE_FINAL_", "[[EDITS_PRACTICE]]", "[[ANSWER_SECONDS]]", "[[FINAL"):
            assert slot not in text, (doc, slot)
    assert "llama.cpp" not in (ROOT / "docs/DEVPOST.md").read_text()
    entry = " ".join((ROOT / "docs/DEVPOST.md").read_text().split())
    assert "Before training the model got 2 and 8; copying the nearest example got 9 and 3." in entry
    assert "no model of FORGE's runs on the site." in entry
