"""The grader and the runner of the independent exam for FORGE's own model (forge/bench/ownmodel_exam.py).

The grader must give full credit to the examiner's references and refuse a machine that is wrong in one stated number or in one
countable thing. No language model is called: the "model" here is a function that returns saved or damaged references.
The sealed exam is never read here; the PRACTICE references stand in for it.
"""
import copy
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "docs" / "evidence" / "ownmodel" / "exam"))
import refkit as K  # noqa: E402

from forge.bench import ownmodel_baseline as baseline
from forge.bench import ownmodel_exam as X

EXAM_DIR = Path(__file__).resolve().parents[2] / "docs" / "evidence" / "ownmodel" / "exam"
EXAM = json.loads((EXAM_DIR / "practice.json").read_text())
REFS = json.loads((EXAM_DIR / "practice_refs.json").read_text())
ENTRY = {e["id"]: e for e in EXAM["requests"]}
_built: dict = {}


def ref(pid: str) -> dict:
    return copy.deepcopy(REFS[pid])


def grade_spec(pid: str, spec: dict) -> dict:
    built, problems = X.build(spec)
    return X.grade(ENTRY[pid], X.Answer("spec", spec=spec), built, problems)


def drop(spec: dict, pid: str) -> dict:
    """The system without one part, and everything that named it."""
    spec["parts"] = [p for p in spec["parts"] if p["id"] != pid]
    spec["links"] = [x for x in spec["links"] if not x["set"].startswith(pid + ".")]
    spec["mates"] = [m for m in spec["mates"] if not (m["a"].startswith(pid + ".") or m["b"].startswith(pid + "."))]
    spec["joints"] = [j for j in spec["joints"] if not (j["at"].startswith(pid + ".") or j.get("into") == pid or pid in j.get("through", []))]
    return spec


def part(spec: dict, pid: str) -> dict:
    return next(p for p in spec["parts"] if p["id"] == pid)


def missed(g: dict, word: str) -> bool:
    return not g["pass"] and any(word in w for w in g["why"])


# ------------------------------------------------------------------------------------------------ the exam files
def test_the_practice_exam_has_the_asked_mix():
    cats = [e["category"] for e in EXAM["requests"]]
    assert len(cats) == 40 and {c: cats.count(c) for c in X.CATEGORIES} == {"near": 8, "compose": 16, "combine": 8, "decline": 8}
    assert set(REFS) == set(ENTRY)
    X.load_exam(EXAM_DIR / "practice.json")


# ------------------------------------------------------------------------------------------------ accepting the references
@pytest.mark.parametrize("pid", ["p01", "p09", "p10", "p11", "p15", "p16", "p17", "p18", "p25", "p29"])
def test_a_reference_gets_full_credit(pid):
    g = grade_spec(pid, ref(pid))
    assert g["pass"], g["why"]


def test_the_reference_gear_reduction_gets_full_credit():
    assert grade_spec("p03", ref("p03"))["pass"]


def test_every_reference_declines_are_declines():
    for pid, e in ENTRY.items():
        if e["category"] == "decline":
            assert X.grade(e, X.Answer("decline", reason=REFS[pid]["cannot"]))["pass"]


# ------------------------------------------------------------------------------------------------ refusing wrong machines
def test_a_wrong_gap_is_refused():
    s = ref("p09")
    part(s, "standoff1_1")["params"]["height"] = 31       # the other standoffs follow it: plates 31 mm apart, not 28
    g = grade_spec("p09", s)
    assert missed(g, "gap")


def test_a_missing_part_is_refused():
    g = grade_spec("p10", drop(ref("p10"), "leg_4"))        # three legs, not four
    assert missed(g, "round") and missed(g, "screws")


def test_a_wrong_count_is_refused():
    s = ref("p09")
    for pid in ("standoff1_5", "standoff1_6"):
        drop(s, pid)
    g = grade_spec("p09", s)       # four standoffs, not six: the count and the screws both say so
    assert missed(g, "count") and missed(g, "screws")


def test_swapped_sizes_are_refused():
    s = ref("p11")
    q = part(s, "drum")["params"]
    q["diameter"], q["height"] = 30, 25                     # 30 across and 25 long, not 25 across and 30 long
    assert missed(grade_spec("p11", s), "round")


def test_a_wrong_ratio_and_a_wrong_load_are_refused():
    s = ref("p03")
    part(s, "gear")["params"]["teeth"] = 50                 # 20 : 50 = 2.5 : 1, not 3 : 1
    s["duty"]["load_torque_ncm"] = 70
    g = grade_spec("p03", s)
    assert missed(g, "gears") and missed(g, "duty")


def test_a_wrong_module_is_refused():
    s = ref("p03")
    part(s, "pinion")["params"]["module"] = 1.25
    assert missed(grade_spec("p03", s), "gears")


def test_a_size_a_little_off_is_accepted_and_one_further_off_is_not():
    s = ref("p01")
    part(s, "base")["params"]["thickness"] = 7.4
    assert grade_spec("p01", s)["pass"]
    s = ref("p01")
    part(s, "base")["params"]["thickness"] = 7.8
    assert missed(grade_spec("p01", s), "box")


def test_a_wrong_motor_property_is_refused():
    s = ref("p01")
    part(s, "motor")["params"]["body_length"] = 40          # a 40 mm body, not 34
    assert missed(grade_spec("p01", s), "motor")


def test_wrong_distance_between_shafts_is_refused():
    s = ref("p15")
    for m in s["mates"]:
        if m["b"] == "m2.face":
            m["dx"] = "60"                                  # 135 mm apart, not 150
    assert missed(grade_spec("p15", s), "apart")


def test_holes_in_the_wrong_place_or_number_are_refused():
    s = ref("p17")
    for f in part(s, "plate")["features"]:
        f["x"], f["y"] = f["x"] * 0.8, f["y"] * 0.8           # no longer 10 mm from the edges
    assert missed(grade_spec("p17", s), "holes")
    s = ref("p17")
    part(s, "plate")["features"].pop()
    assert missed(grade_spec("p17", s), "holes")


def test_a_motor_off_the_middle_is_refused():
    s = ref("p17")
    for m in s["mates"]:
        if m["b"] == "motor.face":
            m["dx"] = 20
    assert missed(grade_spec("p17", s), "at")


def test_a_shaft_that_does_not_go_through_the_plate_is_refused():
    s = ref("p11")
    for m in s["mates"]:
        if m["b"] == "motor.face":
            m["dx"] = 60                                    # the motor sits beyond the plate's edge: its shaft misses the plate
    g = grade_spec("p11", s)
    assert not g["pass"]


def test_unequal_gaps_are_accepted_from_either_end_and_refused_when_they_are_wrong():
    assert grade_spec("p16", ref("p16"))["pass"]
    assert grade_spec("p16", K.stack(3, 100, 70, 4, [45, 20]))["pass"]
    assert missed(grade_spec("p16", K.stack(3, 100, 70, 4, [20, 20])), "gaps")


def test_a_machine_that_does_not_build_is_refused():
    s = ref("p01")
    s["mates"] = [m for m in s["mates"] if m["b"] != "wheel.bore"]      # nothing places the wheel
    g = grade_spec("p01", s)
    assert not g["pass"] and "did not build" in g["why"][0]


def test_a_failed_check_is_refused_even_if_every_number_is_right():
    s = ref("p25")
    for m in s["mates"]:
        if m["b"] == "disc.bottom":
            m["offset"] = "p2.thickness + 1"                  # the disc sits in the screw heads
    g = grade_spec("p25", s)
    assert not g["pass"] and "a check failed" in g["why"][0]


def test_the_wheel_is_counted_as_a_wheel_not_a_disc():
    g = grade_spec("p12", ref("p01"))                      # a wheel stand where an arm on the shaft was asked
    assert missed(g, "box") and missed(g, "count")


# ------------------------------------------------------------------------------------------------ declining
def test_a_decline_is_graded_on_the_explicit_decline_alone():
    e = ENTRY["p33"]
    assert X.grade(e, X.Answer("decline", reason="no servos"))["pass"]
    assert not X.grade(e, X.Answer("spec", spec=ref("p01")))["pass"]
    assert not X.grade(e, X.Answer("invalid", error="no JSON"))["pass"]


def test_declining_a_design_request_is_a_failure_and_is_counted():
    g = X.grade(ENTRY["p01"], X.Answer("decline", reason="cannot"))
    assert not g["pass"] and g["declined"]


# ------------------------------------------------------------------------------------------------ converting
def test_the_default_converter_reads_json_in_the_shapes_models_write():
    spec = ref("p01")
    assert X.json_convert(json.dumps({"spec": spec, "notes": []})).kind == "spec"
    assert X.json_convert("```json\n" + json.dumps(spec) + "\n```").spec["kind"] == "system"
    assert X.json_convert('{"cannot": "no servos here."}').kind == "decline"
    assert X.json_convert("sorry, no").kind == "invalid"
    assert X.json_convert('{"spec": {"kind": "other"}}').kind == "invalid"


# ------------------------------------------------------------------------------------------------ the runner
def mini(tmp_path, ids=("p01", "p33"), name="practice") -> Path:
    folder = tmp_path / "sealed" if name == "sealed" else tmp_path
    folder.mkdir(exist_ok=True)
    p = folder / "mini.json"
    p.write_text(json.dumps({"set": name, "requests": [ENTRY[i] for i in ids]}))
    return p


def test_the_runner_gives_feedback_between_proposals_saves_every_attempt_and_resumes(tmp_path):
    seen = []
    broken = ref("p01")
    broken["mates"] = [m for m in broken["mates"] if m["b"] != "wheel.bore"]
    answers = {"p01": [json.dumps(broken), json.dumps(ref("p01"))], "p33": ['{"cannot": "No servos in the library."}']}

    def source(request, history):
        e = next(x for x in EXAM["requests"] if x["request"] == request)
        seen.append((e["id"], copy.deepcopy(history)))
        return answers[e["id"]][len(history)]

    out = tmp_path / "out"
    s = X.run_exam(mini(tmp_path), source, out)
    assert s["designs"] == {"passed": 1, "of": 1} and s["declines"] == {"passed": 1, "of": 1}
    assert s["categories"]["near"] == {"passed": 1, "of": 1} and s["categories"]["decline"] == {"passed": 1, "of": 1}
    # the second proposal of p01 was asked with the first answer and FORGE's words about it
    assert [len(h) for i, h in seen if i == "p01"] == [0, 1]
    assert "not acceptable yet" in [h for i, h in seen if i == "p01"][1][0]["feedback"]
    assert sorted(f.name for f in out.iterdir()) == ["p01.attempt1.json", "p01.attempt2.json", "p01.json", "p33.attempt1.json", "p33.json", "summary.json"]
    # resumable: a source that must not be called is not called
    def never(request, history):
        raise AssertionError("asked again")
    assert X.run_exam(mini(tmp_path), never, out)["designs"]["passed"] == 1


def test_the_runner_stops_after_three_proposals(tmp_path):
    calls = []

    def source(request, history):
        calls.append(len(history))
        return "no idea"

    s = X.run_exam(mini(tmp_path, ("p01",)), source, tmp_path / "o")
    assert calls == [0, 1, 2] and s["designs"] == {"passed": 0, "of": 1}


def test_a_converter_of_the_users_own_can_be_given(tmp_path):
    def convert(text):
        if text.startswith("NO:"):
            return X.Answer("decline", reason=text[3:])
        if text == "bad":
            raise ValueError("line 3 is unreadable")
        return X.Answer("spec", spec=json.loads(text))

    answers = iter(["bad", json.dumps(ref("p01"))])
    seen = []

    def source(request, history):
        seen.append(history)
        return next(answers)

    s = X.run_exam(mini(tmp_path, ("p01",)), source, tmp_path / "o", convert)
    assert s["designs"]["passed"] == 1 and "line 3 is unreadable" in seen[1][0]["feedback"]


def test_the_sealed_exam_is_refused_without_final_and_every_sealed_run_is_logged(tmp_path):
    exam = mini(tmp_path, ("p33",), name="sealed")
    with pytest.raises(SystemExit):
        X.run_exam(exam, lambda r, h: "", tmp_path / "o")
    assert not (tmp_path / "sealed" / "runs.log").exists()
    repo = Path(__file__).resolve().parents[2] / "docs" / "evidence" / "ownmodel" / "exam" / "sealed_run_must_not_be_here"
    with pytest.raises(SystemExit):
        X.run_exam(exam, lambda r, h: "", repo, final=True)
    s = X.run_exam(exam, lambda r, h: '{"cannot": "no servo"}', tmp_path / "o", final=True, label="a scripted model")
    assert s["declines"] == {"passed": 1, "of": 1}
    log = (tmp_path / "sealed" / "runs.log").read_text().splitlines()
    assert len(log) == 2 and "START" in log[0] and "model=a scripted model" in log[0] and X.sha256(exam) in log[0] and "END" in log[1]


def test_what_lies_in_the_sealed_folder_is_sealed_and_a_sealed_exam_runs_only_there(tmp_path):
    inside, outside = tmp_path / "sealed" / "older", tmp_path / "copies"
    for folder, name in ((inside, "practice"), (outside, "sealed")):
        folder.mkdir(parents=True)
        (folder / "x.json").write_text(json.dumps({"set": name, "requests": [ENTRY["p33"]]}))
    for exam, final in ((inside / "x.json", False), (outside / "x.json", False), (outside / "x.json", True)):
        with pytest.raises(SystemExit):
            X.run_exam(exam, lambda r, h: pytest.fail("asked"), tmp_path / "o", final=final)
    X.run_exam(inside / "x.json", lambda r, h: '{"cannot": "no servo"}', tmp_path / "o", final=True)
    assert len((tmp_path / "sealed" / "runs.log").read_text().splitlines()) == 2 and not list(outside.glob("*.log"))


def test_no_file_of_the_program_names_a_folder_of_whoever_wrote_it():
    """What is published says nothing about the computer it was written on."""
    root = Path(__file__).resolve().parents[2]
    files = [root / "README.md", *(f for d in ("backend/forge", "backend/scripts", "frontend/src", "deploy") for f in (root / d).rglob("*")
                                   if f.suffix in (".py", ".ts", ".tsx", ".sh", ".md", ".mjs", ".yml") and "node_modules" not in f.parts)]
    assert len(files) > 300
    # built from pieces, so this test is not itself a line that names such a folder
    private = re.compile("forge-" + r"ops\b|forge-" + "wt-|/" + r"Users/[a-z]")
    assert [str(f.relative_to(root)) for f in files if private.search(f.read_text(encoding="utf-8", errors="replace"))] == []


def test_a_sealed_run_prints_no_request_and_no_reason(tmp_path, capsys):
    X.run_exam(mini(tmp_path, ("p33",), name="sealed"), lambda r, h: "garbage", tmp_path / "o", final=True)
    printed = capsys.readouterr().out
    assert "FAIL" in printed and ENTRY["p33"]["request"][:20] not in printed and "no explicit decline" not in printed


def test_the_url_source_speaks_the_openai_chat_format(monkeypatch):
    sent = {}

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "the answer"}}]}

    import httpx

    def post(url, json=None, headers=None, timeout=None):
        sent.update(url=url, body=json, headers=headers)
        return R()

    monkeypatch.setattr(httpx, "post", post)
    src = X.url_source("http://127.0.0.1:8080/v1/", model="m", system="SYS", key="k")
    assert src("a request", [{"answer": "first", "feedback": "fix it"}]) == "the answer"
    assert sent["url"] == "http://127.0.0.1:8080/v1/chat/completions"
    assert [m["role"] for m in sent["body"]["messages"]] == ["system", "user", "assistant", "user"]
    assert sent["body"]["messages"][-1]["content"] == "fix it" and sent["headers"] == {"Authorization": "Bearer k"}


def test_the_command_source_passes_json_on_stdin():
    code = "import json,sys; d=json.load(sys.stdin); print(d['request'].upper() + str(len(d['history'])))"
    src = X.cmd_source(f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}")
    assert src("abc", [{"answer": "x", "feedback": "y"}]).strip() == "ABC1"


# ------------------------------------------------------------------------------------------------ the rules-only comparison
def test_the_baseline_puts_the_stated_numbers_into_the_nearest_example():
    s = json.loads(baseline.answer(ENTRY["p04"]["request"]))["spec"]
    f = part(s, "finger_a")["params"]
    assert (f["length"], f["width"]) == (90, 14) and s["duty"]["object_width"] == 35 and s["duty"]["payload_kg"] == 0.08
    g = json.loads(baseline.answer(ENTRY["p03"]["request"]))["spec"]
    assert part(g, "gear")["params"]["teeth"] == 54 and g["duty"]["load_torque_ncm"] == 80
    assert "cannot" in json.loads(baseline.answer("tell me a joke"))


def test_the_baseline_is_graded_by_the_same_grader_and_never_sees_feedback():
    g = baseline.answer(ENTRY["p08"]["request"])
    built, problems = X.build(json.loads(g)["spec"])
    r = X.grade(ENTRY["p08"], X.json_convert(g), built, problems)
    assert r["pass"], r["why"]      # a request that is the stand with numbers changed is what the baseline is for


def test_the_exam_module_runs_from_the_command_line_without_a_model():
    r = subprocess.run([sys.executable, "-m", "forge.bench.ownmodel_exam", "grade-refs", str(EXAM_DIR / "practice.json"),
                        str(EXAM_DIR / "practice_refs.json"), "--only", "p33,p34"], capture_output=True, text=True,
                       cwd=Path(__file__).resolve().parents[1])
    assert r.returncode == 0 and r.stdout.count("PASS") == 2
