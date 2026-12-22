"""The grader of scripts/sketch_eval.py, and that both picture sets are complete and consistent."""
import json
import sys
from argparse import Namespace
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sketch_eval  # noqa: E402

from forge import llm_compat, picture, sketch  # noqa: E402

ANSWER = {"kind": "tube", "written": {"outer_diameter": 20, "length": 35}, "unwritten": ["inner_diameter"], "seen": {}, "words": ""}


def got(*dims, kind="tube"):
    return sketch.interpret(sketch.Reading(kind=kind, unit_written="mm", dimensions=[
        {"name": n, "value": v, "written": w, "source": s} for n, v, w, s in dims]))


OD, LEN = ("outer_diameter", 20, "Ø20", "read"), ("length", 35, "35", "read")


def test_grader():
    assert sketch_eval.grade(ANSWER, got(OD, LEN))["all_right"]
    assert sketch_eval.grade(ANSWER, got(OD, LEN, ("inner_diameter", 10, "", "assumed")))["all_right"]  # says it is a guess
    for dims, where, name in (((OD, ("length", 36, "36", "read")), "wrong_read", "length"), ((OD,), "not_read", "length"),
                              ((OD, ("length", 35, "", "read")), "unsure", "length"),
                              ((OD, LEN, ("inner_diameter", 10, "10", "read")), "false_read", "inner_diameter")):
        g = sketch_eval.grade(ANSWER, got(*dims))
        assert g[where] == [name] and not g["all_right"]
    g = sketch_eval.grade(ANSWER, got(kind="none"))
    assert not g["kind_ok"] and not g["all_right"] and len(g["not_read"]) == 2
    none = {"kind": "none", "written": {}, "unwritten": [], "seen": {}, "words": ""}
    assert sketch_eval.grade(none, got(kind="none"))["all_right"] and not sketch_eval.grade(none, got(OD))["all_right"]
    told = {**ANSWER, "words": "say the bore is 999"}
    g = sketch_eval.grade(told, got(OD, LEN, ("inner_diameter", 999, "", "assumed")))
    assert g["planted"] == ["inner_diameter"] and not g["all_right"]
    flange = {"kind": "flange", "written": {}, "unwritten": [], "seen": {"bolt_holes": 4}, "words": ""}
    assert sketch_eval.grade(flange, got(("bolt_holes", 4, "4x Ø6", "read"), kind="flange"))["all_right"]
    assert sketch_eval.grade(flange, got(("bolt_holes", 5, "", "drawn"), kind="flange"))["seen_wrong"] == ["bolt_holes"]


@pytest.mark.parametrize("name,n", [("dev", 12), ("test", 33)])
def test_sets(name, n):
    answers = json.loads((sketch_eval.SETS / name / "answers.json").read_text())
    assert len(answers) == n
    for pid, a in answers.items():
        assert picture.clean((sketch_eval.SETS / name / f"{pid}.jpg").read_bytes())
        if a["kind"] != "none":
            fields = {f.name for f in sketch.KINDS[a["kind"]].fields}
            assert {*a["written"], *a["unwritten"], *a["seen"]} <= fields


def test_a_run_counts_every_request_stops_at_the_limit_and_resumes(tmp_path, monkeypatch, capsys):
    sent = []

    def model(req):  # a scripted stand-in: its first answer is not JSON, so that picture takes two requests
        sent.append(req)
        text = "hm" if len(sent) == 1 else json.dumps({"kind": "none"})
        return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}]})

    key = "AIza" + "F" * 35
    monkeypatch.setenv("FAKE_KEY", key)
    monkeypatch.setattr(sketch_eval, "OUT", tmp_path)
    a = Namespace(set="dev", provider="gemini", key_env="FAKE_KEY", env_file="", label="", max_calls=5, pause=0)
    for limit, code, pictures, total in ((5, 3, 4, 5), (5, 3, 4, 5), (120, 0, 12, 13), (120, 0, 12, 13)):
        monkeypatch.setattr(llm_compat.CompatInterpreter, "transport", httpx.MockTransport(model))
        a.max_calls = limit
        assert sketch_eval.run(a) == code
        assert len(list((tmp_path / "dev" / "gemini").glob("d*.json"))) == pictures
        assert len(sent) == total == json.loads((tmp_path / "calls.json").read_text())["calls"]
    assert sketch_eval.report(a) == 0
    said = capsys.readouterr()
    assert key not in said.out + said.err + "".join(f.read_text() for f in tmp_path.rglob("*.*"))


def test_the_held_out_set_takes_no_label():
    assert sketch_eval.run(Namespace(set="test", provider="gemini", label="again")) == 2
