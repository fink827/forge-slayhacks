"""FORGE Systems over MCP (backend/forge/routes/mcp_systems.py): each tool driven as a client drives it,
its numbers compared with the same worker functions the Systems page uses. No model is called."""
import asyncio
import copy
import io
import json
import threading
import zipfile

import pytest
from fastapi.testclient import TestClient

from forge.api import _bucket, app
from forge.systems import architect, examples, store, strength, view
from forge.systems.library import LIBRARY
from forge.systems.spec import SystemSpec


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def rpc(client, method, params=None):
    r = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def call(client, name, args=None):
    res = rpc(client, "tools/call", {"name": name, "arguments": args or {}})
    return res["isError"], json.loads(res["content"][0]["text"])


def path_of(url):
    return "/api/" + url.split("/api/", 1)[1]


def shelf():
    """Written by hand, not one of the examples: a tray screwed on a base through two linked spacers."""
    return {"kind": "system", "name": "Two-deck stand", "ground": "base",
            "parts": [{"id": "base", "template": "mounting_plate", "material": "petg",
                       "params": {"length": 80, "width": 40, "thickness": 5, "corner_holes": False}},
                      *[{"id": f"post_{i}", "template": "custom", "name": "Post", "material": "petg",
                         "params": {"base_shape": "cylinder", "diameter": 12, "height": 30}} for i in (1, 2)],
                      {"id": "tray", "template": "mounting_plate", "material": "petg",
                       "params": {"length": 80, "width": 40, "thickness": 4, "corner_holes": False}}],
            "links": [{"set": "post_2.height", "to": "post_1.height", "why": "the tray is level"}],
            "mates": [{"a": "base.top", "b": "post_1.bottom", "kind": "against", "dx": -28},
                      {"a": "base.top", "b": "post_2.bottom", "kind": "against", "dx": 28},
                      {"a": "base.top", "b": "tray.bottom", "kind": "against", "offset": "post_1.height"}],
            "joints": [j for i in (1, 2) for j in (
                {"kind": "bolt", "at": f"post_{i}.bottom", "size": "M3", "through": ["base"], "into": f"post_{i}"},
                {"kind": "bolt", "at": f"post_{i}.top", "size": "M3", "through": ["tray"], "into": f"post_{i}"})]}


# ----------------------------------------------------------------------------- what an assistant is told
def test_instructions_and_schemas(client):
    init = rpc(client, "initialize", {"protocolVersion": "2025-06-18"})["instructions"]
    assert "build_system" in init and '"warn" or "unknown"' in init and "nothing has been built or tested" in init
    tools = {t["name"]: t for t in rpc(client, "tools/list")["tools"]}
    assert tools["save_system"]["annotations"]["readOnlyHint"] is False
    assert tools["build_system"]["annotations"]["readOnlyHint"] is True


def test_the_apps_single_part_designer_is_not_offered_the_systems_tools(client):
    from forge.design_agent import LocalTools

    async def go():
        t = LocalTools(asyncio.get_running_loop(), threading.Event())
        await asyncio.to_thread(t.initialize)
        return t
    t = asyncio.run(go())
    assert len(t.tools) == 14 and not any("system" in n or n == "list_hardware" for n in t.tool_names())
    assert "build_part" in t.instructions and "build_system" not in t.instructions


def test_examples_and_hardware_with_sources(client):
    err, d = call(client, "list_example_systems")
    assert not err and [e["id"] for e in d["examples"]] == [e["id"] for e in client.get("/api/systems/examples").json()["examples"]]
    err, one = call(client, "list_example_systems", {"example": "robot_chassis"})
    # shorter than the page's spec, and the same system
    assert not err and SystemSpec.model_validate(one["spec"]) == SystemSpec.model_validate(examples.robot_chassis())
    err, d = call(client, "list_example_systems", {"example": "rocket"})
    assert err and "robot_chassis" in d["reasons"][0]
    err, d = call(client, "list_hardware")
    assert not err and {i["id"]: i["source"] for i in d["hardware"]} == {i.id: i.source for i in LIBRARY.values()}


def test_the_format_is_the_architects_own_text(client):
    err, d = call(client, "describe_system_format")
    assert not err and d["catalogue"] == architect.catalogue() and d["format"] in architect.RULES
    assert d["format"].startswith('{"kind": "system"') and "Answer with ONE JSON object" not in d["format"]
    assert d["example"] == examples.motor_stand()


# ----------------------------------------------------------------------------- build
def test_build_the_robot_base_example(client):
    err, d = call(client, "build_system", {"example": "robot_chassis"})
    b = view.build_view(examples.robot_chassis())
    assert not err and d["ok"] and not d["saved"]
    assert d["measured"]["size_mm"] == [round(v, 2) for v in b["bbox"]["size"]]
    assert d["measured"]["mass_g"] == round(b["mass"]["made_g"], 2)
    assert [(r["part"], r["qty"]) for r in d["parts_list"]] == [(r["part"], r["qty"]) for r in b["bom"]]
    # every check, word for word, with what it rests on
    assert len(d["checks"]) == len(b["checks"])
    for got, c in zip(d["checks"], json.loads(json.dumps(b["checks"]))):
        for k in ("id", "title", "status", "basis", "detail", "formula"):
            assert got[k] == c[k]
        assert got.get("assumptions", []) == c.get("assumptions", []) and got["gates"] == c.get("gate", True)
    assert d["all_pass"] == all(c["status"] == "pass" for c in b["checks"])
    assert d["not_passed"] == [f"{c['title']}: {c['status']}" for c in b["checks"] if c["status"] != "pass"]
    assert SystemSpec.model_validate(d["spec"]) == SystemSpec.model_validate(examples.robot_chassis())


def test_build_a_spec_written_by_hand_and_change_it(client):
    err, d = call(client, "build_system", {"spec": shelf()})
    assert not err, d
    assert d["measured"]["size_mm"][:2] == [80, 40]
    assert {c["id"]: c["status"] for c in d["checks"]}["interference"] == "pass"
    assert d["linked_values"] == {"post_2.height": {"value": 30, "follows": "post_1.height"}}
    posts = next(r for r in d["parts_list"] if r["part"] == "Post")
    assert posts["qty"] == 2
    err, e = call(client, "change_system", {"spec": d["spec"], "edits": [{"part": "post_1", "param": "height", "value": 40}]})
    assert not err, e
    # the taller posts also take longer screws (M3×16 to M3×20): listed since the judge pass of 13 December
    assert [c["what"] for c in e["also_changed"]] == ["post_2.height", "screw_1", "screw_2", "screw_3", "screw_4"]
    assert e["measured"]["size_mm"][2] == pytest.approx(d["measured"]["size_mm"][2] + 10, abs=0.011)


def test_a_system_that_fails_a_check_says_so(client):
    bad = shelf()
    bad["mates"][1]["dx"] = -20      # the posts now overlap
    err, d = call(client, "build_system", {"spec": bad})
    assert not err and not d["all_pass"] and "Interference between parts: fail" in d["not_passed"]
    c = next(c for c in d["checks"] if c["id"] == "interference")
    assert c["status"] == "fail" and {"post_1", "post_2"} <= set(c["parts"]) and c["gates"]


# ----------------------------------------------------------------------------- change
def test_the_skids_follow_the_wheels(client):
    err, d = call(client, "change_system", {"example": "robot_chassis", "edits": [{"part": "wheel_l", "param": "diameter", "value": 100}]})
    assert not err and d["accepted"] and not d["saved"]
    assert d["changed"] == [{"what": "wheel_l.diameter", "before": 90, "after": 100}]
    also = {c["what"]: c for c in d["also_changed"]}
    # the skid screws are chosen by length from the skids' height: the longer ones are in the list (judge pass rc21, 13)
    assert set(also) == {"wheel_r.diameter", "skid_front.height", "skid_rear.height", "screw_1", "screw_2"}
    assert also["screw_1"]["before"] == "ISO 4762 M3×12" and also["screw_1"]["after"] == "ISO 4762 M3×16"
    assert also["skid_front.height"]["after"] - also["skid_front.height"]["before"] == pytest.approx(5)   # the radius grew by 5
    assert "wheel_l.diameter" in also["skid_front.height"]["because_it_follows"]
    # the returned spec is the changed system
    err, again = call(client, "build_system", {"spec": d["spec"]})
    assert not err and again["measured"] == d["measured"] and again["linked_values"]["skid_front.height"]["value"] == also["skid_front.height"]["after"]


def test_a_refused_change_comes_back_with_its_reason(client):
    err, d = call(client, "change_system", {"example": "robot_chassis", "edits": [{"part": "deck", "param": "width", "value": 84}]})
    assert err and not d["ok"] and not d["accepted"] and "nothing was changed" in d["error"]
    assert "Interference between parts" in d["reasons"][0] and {"motor_l", "motor_r"} <= set(d["parts_involved"])
    assert d["would_have_changed"][0] == {"what": "deck.width", "before": 120, "after": 84} and "spec" not in d
    # a driven dimension names its link
    err, d = call(client, "change_system", {"example": "robot_chassis", "edits": [{"part": "skid_front", "param": "height", "value": 9}]})
    assert err and "follows a link" in d["reasons"][0]
    err, d = call(client, "change_system", {"example": "robot_chassis", "edits": [{"part": "motor_l", "hardware": "warp_drive"}]})
    assert err and "not in the hardware library" in d["reasons"][0]
    err, d = call(client, "change_system", {"example": "robot_chassis", "edits": [{"part": "motor_l", "param": "shaft_diameter", "value": 8}]})
    assert err and "fixed" in d["reasons"][0]


# ----------------------------------------------------------------------------- strength
def test_strength_of_a_bracket_is_the_pages_own(client):
    err, d = call(client, "check_system_strength", {"example": "robot_chassis", "part": "bracket_l"})
    c = strength.strength_view(examples.robot_chassis(), "bracket_l")["check"]
    assert not err and d["checked"] and d["status"] == c["status"] and d["detail"] == c["detail"]
    assert d["assumptions"] == c["assumptions"] and d["results"]["safety_factor"] == round(c["results"]["safety_factor_p99"], 2)
    assert any(x["what"].startswith("weight of Left motor") and "datasheet" in x["from"] for x in d["loads"])


def test_strength_of_a_gearbox_plate_lists_both_directions(client):
    err, d = call(client, "check_system_strength", {"example": "gear_reduction", "part": "front"})
    assert not err and d["checked"], d
    assert len(d["loads"]) == 2 and all("gear tooth force" in x["from"] and x["force_n"] > 0 for x in d["loads"])


def test_strength_that_cannot_be_derived_is_unknown_not_a_pass(client):
    err, d = call(client, "check_system_strength", {"spec": shelf(), "part": "tray"})
    assert not err and d["status"] == "unknown" and d["checked"] is False and "Not checked" in d["detail"] and "results" not in d
    err, d = call(client, "check_system_strength", {"example": "robot_chassis", "part": "motor_l"})
    assert err and "bracket_l" in d["reasons"][0]


def test_how_to_say_which_way_is_up_is_a_hint_here_not_words_in_the_reason(client):
    """The reason is the page's too, where nothing can be "passed": the argument's name is this tool's to give."""
    err, d = call(client, "check_system_strength", {"example": "gear_reduction", "part": "shaft"})
    assert not err and d["checked"] is False and d["detail"] == "Not checked: " + strength.NO_UP and "`" not in d["detail"]
    assert d["hint"].startswith("Give `up`: an interface (part.interface) whose z points away from the ground")
    err, d = call(client, "check_system_strength", {"example": "gear_reduction", "part": "shaft", "up": "back.top"})
    assert not err and d["checked"] is False and "hint" not in d and strength.NO_UP not in d["detail"]


# ----------------------------------------------------------------------------- save
def test_save_gives_a_page_link_and_a_package_link(client, monkeypatch):
    monkeypatch.setenv("FORGE_PUBLIC_URL", "https://forge.example")
    err, d = call(client, "save_system", {"spec": shelf(), "name": "Desk stand"})
    assert not err and d["saved"] and d["name"] == "Desk stand", d
    token = d["view_url"].removeprefix("https://forge.example/systems?share=")
    seen = client.get(f"/api/systems/share/{token}").json()
    assert seen["name"] == "Desk stand" and [round(v, 2) for v in seen["build"]["bbox"]["size"]] == d["measured"]["size_mm"]
    r = client.get(path_of(d["package_url"]))
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert json.loads(r.headers["x-forge-verification"])["ok"]
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert {"assembly.step", "VALIDATION.md", "parts/tray.stl"} <= set(names)
    assert _bucket("GET", path_of(d["package_url"])) == "cad"      # a build per request: rate-limited like the others
    assert client.get("/api/systems/share/nope/package.zip").status_code == 404


def test_old_mcp_saves_go_first_and_a_browsers_are_left_alone():
    b = {"spec": {"name": "x"}, "bbox": {"size": [1, 1, 1]}, "mass": {"made_g": 1}, "parts": [], "checks": []}
    mine = store.create("browser-1", b)
    ids = [store.create(f"mcp-prune-{i}", b)["id"] for i in range(3)]
    store.prune("mcp-prune-", 2)
    assert [store.get(x, f"mcp-prune-{i}") is not None for i, x in enumerate(ids)] == [False, True, True]
    assert store.get(mine["id"], "browser-1")


# ----------------------------------------------------------------------------- refusals
def test_bad_input_gets_readable_reasons(client):
    def broken(f):
        s = shelf()
        f(s)
        return {"spec": s}
    cases = [
        ({}, "one of the two"), ({"spec": shelf(), "example": "gripper"}, "one of the two"), ({"spec": [1]}, "must be a SystemSpec"),
        ({"spec": {"kind": "system"}}, "parts: Field required"),
        (broken(lambda s: s["mates"][0].update(offest=3)), "mates[0]: unknown key 'offest'"),
        (broken(lambda s: s["mates"][0].update(kind="glued")), "mates.0.kind"),
        (broken(lambda s: s["parts"][0].update(template="teapot")), "unknown template 'teapot'"),
        (broken(lambda s: s["parts"][0]["params"].update(lenght=3)), "lenght"),
        (broken(lambda s: s["links"].append({"set": "post_1.height", "to": "post_2.height"})), "circle"),
        (broken(lambda s: s["mates"].pop()), "tray"),
        (broken(lambda s: s["mates"][0].update(a="base.lid")), "lid"),
        (broken(lambda s: s["links"].append({"set": "tray.width", "to": "__import__('os')"})), "tray.width"),
        ({"example": "gripper", "strict": True}, "Unknown argument"),
    ]
    for args, say in cases:
        err, d = call(client, "build_system", copy.deepcopy(args))
        text = json.dumps(d, ensure_ascii=False)
        assert err and not d["ok"] and say in text, (say, d)
        assert "internal error" not in text and "Traceback" not in text
    for edits in (None, [], "x", [{"part": "deck"}], [{"part": "deck", "param": "width", "value": [1]}],
                  [{"part": "deck", "param": "width", "value": 1, "unit": "mm"}], [{"part": 3, "hardware": "nema17"}]):
        err, d = call(client, "change_system", {"example": "robot_chassis", "edits": edits})
        assert err and "edits" in d["error"] and "internal error" not in d["error"], d
    err, d = call(client, "check_system_strength", {"example": "robot_chassis", "part": "bracket_l", "load_factor": 99})
    assert err and "load_factor" in d["error"]


def test_strength_result_names_the_governing_factor_and_keeps_the_old_field(client):
    """The deck at target 10 is judged on its peak: `safety_factor_governing` is that, `safety_factor` keeps the
    99th percentile it always was, and `safety_factor_p99` says so."""
    err, d = call(client, "check_system_strength", {"example": "robot_chassis", "part": "deck", "target_safety_factor": 10})
    res = d["results"]
    assert res["safety_factor_governing"] < res["safety_factor"] == res["safety_factor_p99"]
    assert res["safety_factor_governing"] == res["safety_factor_at_highest_point"]
    assert "peak" in res["governing_measure"]


def test_a_change_that_leaves_the_machine_failing_says_so_and_a_refused_size_names_its_parts(client):
    err, d = call(client, "change_system", {"example": "robot_base", "edits": [{"part": "duty", "param": "payload_kg", "value": 60}]})
    assert not err and d["accepted"] and "now fails" in d["warning"] and "torque" in d["warning"].lower()
    err, d = call(client, "change_system", {"example": "robot_chassis", "edits": [{"part": "wheel_l", "param": "diameter", "value": 40}]})
    assert err and {"skid_front", "skid_rear"} <= set(d["parts_involved"])
