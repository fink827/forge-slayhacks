"""The MCP tools added for brief 07 (backend/forge/routes/mcp.py): each one returns the same numbers
as the route or worker job the app itself uses, refuses bad input with reasons, and the
engineering numbers have closed-form checks where one exists. No model is called."""
import json
import math
import time

import pytest
from fastapi.testclient import TestClient

from forge.api import _bucket, app
from forge.engine import build_design
from forge.requirements import evaluate
from forge.routes import generative as gen
from forge.spec import default_spec

NEW = ["check_requirements", "size_for_load", "start_generative", "generative_status", "check_assembly",
       "flat_pattern", "compare_designs", "natural_frequencies"]
SYSTEMS = ["list_example_systems", "list_hardware", "describe_system_format", "build_system", "change_system",
           "check_system_strength", "save_system"]  # test_mcp_systems.py


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def call(client, name, args):
    r = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": name, "arguments": args}})
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    return res["isError"], json.loads(res["content"][0]["text"])


def block(**params):
    s = default_spec("custom")
    s["params"].update({"base_shape": "box", "length": 40.0, "width": 20.0, "height": 10.0, **params})
    s["features"] = []
    return s


@pytest.fixture(scope="module")
def bracket():
    return build_design(default_spec("bracket"))["spec"]


def path_of(url):
    return "/api/" + url.split("/api/", 1)[1]


def test_tool_list_keeps_the_six_and_adds_the_new(client):
    tools = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).json()["result"]["tools"]
    names = [t["name"] for t in tools]
    assert names[:6] == ["list_part_types", "describe_part_type", "build_part", "check_strength", "fix_warnings", "save_design"]
    assert names[6:] == NEW + SYSTEMS
    for t in tools:
        assert t["description"] and t["inputSchema"]["type"] == "object" and t["inputSchema"]["additionalProperties"] is False
    gen_tool = next(t for t in tools if t["name"] == "start_generative")
    assert ", ".join(gen.RESOLUTIONS) in gen_tool["description"] and "not an editable" in gen_tool["description"]
    init = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                         "params": {"protocolVersion": "2025-06-18"}}).json()["result"]
    assert "check_requirements" in init["instructions"] and "not AI" in init["instructions"]


def test_new_tools_refuse_unknown_arguments(client):
    for name, args in (("check_requirements", {"spec": block(), "requirements": {"max_mass_g": 1}, "strict": True}),
                       ("flat_pattern", {"spec": block(), "x": 1}), ("generative_status", {"job_id": "0" * 32, "wait": 5})):
        err, d = call(client, name, args)
        assert err and "Unknown argument" in d["error"], (name, d)


def test_check_requirements_is_evaluate(client):
    spec = block()
    req = {"max_mass_g": 10, "max_size_mm": [45, 25, 12], "load": {"force_n": 100, "min_safety_factor": 2},
           "checks_pass": ["orientation"], "params": {"height": {"equals": 10}}}
    err, d = call(client, "check_requirements", {"spec": spec, "requirements": req})
    assert not err and d["ok"] and d["passed"] and d["met"] == d["total"] == 5
    direct = json.loads(json.dumps(evaluate(spec, req)))
    assert {k: v for k, v in d.items() if k != "graded_by"} == direct
    assert "not a model" in d["graded_by"]
    # 9.92 g against a 9.9 g limit: the closed-form mass fails it
    err, d = call(client, "check_requirements", {"spec": spec, "requirements": {"max_mass_g": 9.9}})
    assert not err and not d["passed"] and d["results"][0]["measured"] == "9.92 g"


def test_check_requirements_refusals(client):
    err, d = call(client, "check_requirements", {"spec": block(), "requirements": {"max_mass": 9}})
    assert err and not d["ok"] and any("Unknown requirement key" in r for r in d["reasons"])
    err, d = call(client, "check_requirements", {"spec": block(), "requirements": {"checks_pass": ["print_orientation"]}})
    assert err and any("no check 'print_orientation'" in r for r in d["reasons"])
    err, d = call(client, "check_requirements", {"spec": block()})
    assert err and "requirements" in d["error"]
    err, d = call(client, "check_requirements", {"requirements": {"max_mass_g": 1}})
    assert err and "spec" in d["error"]
    err, d = call(client, "check_requirements", {"spec": block(), "requirements": {"no_warnings": False}})
    assert err and any("check nothing" in r for r in d["reasons"])


def test_wrongly_typed_arguments_get_a_plain_reason_not_an_internal_error(client):
    err, d = call(client, "build_part", {"part_type": ["bracket"]})
    assert err and "must be a part type's id" in d["error"]
    err, d = call(client, "describe_part_type", {"part_type": {"a": 1}})
    assert err and "Unknown part type" in d["error"]
    err, d = call(client, "check_strength", {"spec": block(), "load_kg": 10 ** 400})
    assert err and "positive number" in d["error"]


def test_size_for_load_is_the_apps_optimiser(client, bracket):
    args = {"spec": bracket, "load_kg": 5, "target_safety_factor": 2}
    err, d = call(client, "size_for_load", args)
    assert not err and d["ok"], d
    r = client.post("/api/optimize", json={"spec": bracket, "load_n": 5 * 9.80665, "target_sf": 2})
    assert r.status_code == 200, r.text
    o = r.json()
    assert d["changed"] == {"param": o["param"], "label": o["label"], "unit": o["unit"], "from": o["from"], "to": o["to"]}
    assert d["after"]["safety_factor"] == round(o["final"]["sf"], 2) and d["after"]["mass_g"] == round(o["final"]["mass_g"], 2)
    assert d["before"]["safety_factor"] == round(o["start"]["sf"], 2) and d["fea_runs"] == len(o["evaluations"])
    assert d["spec"]["params"]["thickness"] == o["to"] and d["after"]["mesh"] == "fine"
    assert d["after"]["safety_factor"] >= 2  # the answer holds on the fine mesh
    # independent check of the sized design: check_strength on the fine mesh reads the same safety factors. Sizing
    # counts the hot spot too (its `safety_factor` is the lowest of three); check_strength's is the 99th percentile's.
    err, s = call(client, "check_strength", {"spec": d["spec"], "load_kg": 5, "quality": "fine"})
    assert not err and s["safety_factor"] == d["after"]["safety_factor_p99"]
    assert s["reaches_strength_at_n"] == d["after"]["reaches_strength_at_n"]
    assert d["after"]["safety_factor"] == min(v for k, v in d["after"].items() if k.startswith("safety_factor_") and v is not None)
    for bad in ({"spec": bracket}, {"spec": bracket, "load_kg": 5, "target_safety_factor": 50},
                {"spec": bracket, "load_kg": 5, "param": 7}, {"spec": bracket, "load_kg": 5, "speed": 1}):
        err, d = call(client, "size_for_load", bad)
        assert err and not d["ok"]
    err, d = call(client, "size_for_load", {"spec": default_spec("wheel"), "load_kg": 5})
    assert err and "Sizing isn't available" in d["error"]


def test_generative_start_poll_and_downloads_match_the_route(client, bracket, monkeypatch):
    err, d = call(client, "start_generative", {"spec": bracket, "load_kg": 5, "resolution": "draft"})
    assert not err and d["status"] == "running" and len(d["job_id"]) == 32, d
    job = d["job_id"]
    # one run at a time per caller; the busy slot is the app's own
    err, again = call(client, "start_generative", {"spec": bracket, "load_kg": 5, "resolution": "draft"})
    assert err and ("already in progress" in again["error"] or "busy" in again["error"])
    seen_running = False
    deadline = time.monotonic() + gen.TIMEOUT_S + 60
    while True:
        err, s = call(client, "generative_status", {"job_id": job})
        assert not err, s
        if s["status"] != "running":
            break
        seen_running = True
        assert s["phase"] and s["elapsed_s"] >= 0
        assert time.monotonic() < deadline
        time.sleep(3)
    assert seen_running and s["status"] == "done"
    # the same saved result the app's GET /api/generative/{job} serves
    r = client.get(f"/api/generative/{job}")
    assert r.status_code == 200, r.text
    g = r.json()
    assert s["mass"]["generated_g"] == round(g["mass"]["generated_g"], 2)
    assert s["verified_strength"]["safety_factor"] == round(g["verification"]["results"]["safety_factor_p99"], 2)
    assert s["verified_strength"]["max_deflection_mm"] == round(g["verification"]["results"]["max_displacement_mm"], 3)
    assert s["mesh_checks"]["watertight"] is True
    # closed form: generated mass = mesh volume × density
    assert g["mass"]["generated_g"] == pytest.approx(g["checks"]["volume_mm3"] * 1.27 / 1000, rel=1e-6)
    st = client.get(path_of(s["downloads"]["stl"]))
    assert st.status_code == 200 and st.headers["content-type"] == "model/stl"
    assert json.loads(st.headers["X-Forge-Verification"])["ok"] is True
    # the slot is free again
    assert not gen._running
    # unknown and malformed ids
    err, d = call(client, "generative_status", {"job_id": "0" * 32})
    assert err and "No generative run" in d["error"]
    err, d = call(client, "generative_status", {"job_id": "../etc"})
    assert err and "job_id" in d["error"]
    # a resolution this server doesn't offer, and settings out of range
    monkeypatch.setattr(gen, "RESOLUTIONS", ("draft",))
    err, d = call(client, "start_generative", {"spec": bracket, "load_kg": 5, "resolution": "high"})
    assert err and "isn't offered" in d["error"]
    err, d = call(client, "start_generative", {"spec": bracket, "load_kg": 5, "resolution": "draft", "target_fraction": 2})
    assert err and any("target_fraction" in r for r in d["reasons"])
    assert not gen._running


def test_check_assembly_is_the_builds_measurement(client):
    spec = default_spec("motor_mount")
    err, d = call(client, "check_assembly", {"spec": spec})
    assert not err and d["ok"]
    a = build_design(spec)["assembly"]
    assert d["overlaps"]["pairs_checked"] == a["pairs_checked"] and len(d["overlaps"]["overlapping"]) == len(a["clashes"])
    assert [(m["title"], m["holds"]) for m in d["mates"]] == [(m["title"], m["ok"]) for m in a["mates"]]
    # closed form: the shaft fits clear by bore − shaft, here 0.15 mm (5.15 in 5.0)
    shaft = next(m for m in d["mates"] if m["title"] == "Motor shaft in the coupler")
    assert shaft["measured"]["diametral_clearance_mm"] == pytest.approx(shaft["expected"]["diametral_clearance_mm"], abs=1e-6)
    motor = next(p for p in d["parts"] if p["name"] == "Motor")
    assert motor["mass_g"] is None and "mass isn't known" in motor["reference"]
    err, d = call(client, "check_assembly", {"spec": default_spec("bracket")})
    assert err and "single part" in d["error"] and "motor_mount" in d["reasons"][0]


def test_flat_pattern_closed_form(client):
    spec = default_spec("sheet_metal_bracket")
    p = spec["params"]
    err, d = call(client, "flat_pattern", {"spec": spec})
    assert not err and d["ok"]
    T, R, K, th = p["thickness"], p["bend_radius"], p["k_factor"], math.radians(p["bend_angle"])
    ba = th * (R + K * T)
    ossb = (R + T) * math.tan(th / 2)
    assert d["bend_allowance_mm"] == round(ba, 3) and d["outside_setback_mm"] == round(ossb, 3)
    assert d["blank_mm"] == [round(p["flange_a"] + p["flange_b"] - (2 * ossb - ba), 3), p["width"]]
    assert d["bends"] == 1 and len(d["holes"]["centres_mm"]) == p["holes_a"] + p["holes_b"]
    err, u = call(client, "flat_pattern", {"spec": {**spec, "params": {**p, "form": "u_channel"}}})
    assert not err and u["bends"] == 2
    err, d = call(client, "flat_pattern", {"spec": default_spec("bracket")})
    assert err and "isn't sheet metal" in d["error"]


def test_compare_designs(client, bracket):
    b2 = {**bracket, "params": {**bracket["params"], "thickness": bracket["params"]["thickness"] + 1}}
    err, d = call(client, "compare_designs", {"spec_a": bracket, "spec_b": b2})
    assert not err and d["same_part_type"]
    assert d["params_changed"] == [{"name": "thickness", "a": bracket["params"]["thickness"],
                                    "b": bracket["params"]["thickness"] + 1, "change": 1.0}]
    ma, mb = build_design(bracket)["analysis"]["totals"], build_design(b2)["analysis"]["totals"]
    assert d["measured"]["mass_g"]["a"] == round(ma["mass_g"], 2) and d["measured"]["mass_g"]["b"] == round(mb["mass_g"], 2)
    assert d["measured"]["mass_g"]["change"] == round(round(mb["mass_g"], 2) - round(ma["mass_g"], 2), 2)
    # closed form for blocks: one more mm of height adds L × W × 1 mm × ρ
    err, d = call(client, "compare_designs", {"spec_a": block(), "spec_b": block(height=11.0)})
    assert not err and d["measured"]["mass_g"]["change"] == round(40 * 20 * 1 * 1.24 / 1000, 2)
    assert d["measured"]["size_mm"]["change"] == [0.0, 0.0, 1.0] and d["measured"]["mass_g"]["change_pct"] == 10.0
    err, d = call(client, "compare_designs", {"spec_a": bracket})
    assert err and "spec_b" in d["error"]


def test_natural_frequencies_is_the_apps_modal_analysis(client, bracket):
    err, d = call(client, "natural_frequencies", {"spec": bracket, "modes": 3})
    assert not err and len(d["modes"]) == 3, d
    g = client.post("/api/fea/suggest", json={"spec": bracket}).json()
    r = client.post("/api/fea/modal", json={"spec": bracket, "component": g["component"], "fixtures": g["fixtures"], "modes": 3})
    assert r.status_code == 200, r.text
    assert [m["frequency_hz"] for m in d["modes"]] == [round(m["frequency_hz"], 1) for m in r.json()["modes"]]
    err, f = call(client, "natural_frequencies", {"spec": bracket, "held": "free", "modes": 2})
    assert not err and "Free in space" in f["how_it_is_held"] and f["modes"][0]["frequency_hz"] > 0
    for bad in ({"spec": bracket, "held": "glued"}, {"spec": bracket, "modes": 0}, {"spec": bracket, "modes": 2.5}):
        err, d = call(client, "natural_frequencies", bad)
        assert err


def test_save_design_lists_working_downloads(client):
    spec = block()
    err, s = call(client, "save_design", {"spec": spec, "name": "MCP download test"})
    assert not err and {"ok", "saved", "view_url", "name", "measured", "checks_summary", "note"} <= set(s)
    assert set(s["downloads"]) == {"step", "stl", "3mf", "usdz"}
    token = s["view_url"].rsplit("/s/", 1)[1]
    for fmt, url in s["downloads"].items():
        assert f"/api/share/{token}/" in url and url.endswith("." + fmt)
    # each link serves the export the app's own Export menu makes, verified
    shared = client.get(f"/api/share/{token}").json()["spec"]
    for fmt in ("stl", "step", "3mf"):
        got = client.get(path_of(s["downloads"][fmt]))
        assert got.status_code == 200, (fmt, got.text)
        app_export = client.post(f"/api/export/{fmt}", json={"spec": shared})
        rep, rep_app = json.loads(got.headers["X-Forge-Verification"]), json.loads(app_export.headers["X-Forge-Verification"])
        assert rep["ok"] and rep_app["ok"]
        if fmt == "stl":
            assert got.content == app_export.content
        assert "attachment" in got.headers["content-disposition"]
    us = client.get(path_of(s["downloads"]["usdz"]))
    assert us.status_code == 200 and us.headers["content-type"] == "model/vnd.usdz+zip"
    assert client.get(f"/api/share/{token}/x.obj").status_code == 404
    assert client.get("/api/share/nottherighttoken00/x.step").status_code == 404


def test_file_downloads_count_against_the_rate_limit():
    assert _bucket("GET", "/api/share/abcdefghijklmnop/part.step") == "cad"
    assert _bucket("GET", "/api/share/abcdefghijklmnop/part.usdz") == "cad"
    assert _bucket("GET", "/api/generative/" + "a" * 32 + "/export.step") == "cad"
    assert _bucket("GET", "/api/share/abcdefghijklmnop") is None  # reading a share is not CAD work
    # a generative result read back re-encodes its whole mesh: CAD work since the 2026-12-11 security
    # review (tests/test_security_1211.py::test_a_generative_result_read_is_admitted_like_its_exports)
    assert _bucket("GET", "/api/generative/" + "a" * 32) == "cad"


def test_a_spec_that_says_part_type_instead_of_template_is_understood(client):
    """Found by a repeat benchmark run (2026-12-05): a model rebuilt the spec by hand with
    `part_type` where the spec has `template`, and every tool refused it with "Say which part
    type to build" until the run ended. The spec means the same part either way."""
    err, built = call(client, "build_part", {"part_type": "bracket", "params": {"thickness": 6.0, "width": 40.0}})
    assert not err
    spec = built["spec"]
    renamed = {("part_type" if k == "template" else k): v for k, v in spec.items()}
    for tool, extra in (("build_part", {}), ("check_requirements", {"requirements": {"max_mass_g": 1000}}),
                        ("check_strength", {"load_kg": 2})):
        e1, a = call(client, tool, {"spec": spec, **extra})
        e2, b = call(client, tool, {"spec": renamed, **extra})
        assert not e1 and not e2, (tool, b)
        assert a["measured"]["mass_g"] == b["measured"]["mass_g"] if "measured" in a else a.keys() == b.keys()
    assert call(client, "build_part", {"spec": renamed})[1]["spec"] == spec
    # a spec with neither says what is missing, not "say which part type" as if nothing was sent
    bare = {k: v for k, v in spec.items() if k != "template"}
    err, out = call(client, "check_strength", {"spec": bare, "load_kg": 2})
    assert err and "no `template`" in out["error"] and any("as build_part returned it" in r for r in out["reasons"])
    # an unknown part type is still refused, wherever it is written
    err, out = call(client, "build_part", {"spec": {**bare, "part_type": "teapot"}})
    assert err and "Unknown part type" in out["error"]
