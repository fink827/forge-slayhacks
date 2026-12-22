"""FORGE's MCP endpoint (backend/forge/routes/mcp.py): the protocol handshake, the tool list, and
each tool's result checked against the same engineering code the app uses. No model is called."""
import json

import pytest
from fastapi.testclient import TestClient

from forge import db
from forge.api import app
from forge.engine import build_design
from forge.spec import default_spec


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def rpc(client, method, params=None, mid=1, headers=None):
    body = {"jsonrpc": "2.0", "id": mid, "method": method, **({"params": params} if params is not None else {})}
    r = client.post("/api/mcp", json=body, headers=headers or {})
    return r


def call(client, name, args):
    r = rpc(client, "tools/call", {"name": name, "arguments": args})
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    return res["isError"], json.loads(res["content"][0]["text"])


def test_handshake_and_tool_list(client):
    r = rpc(client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                   "clientInfo": {"name": "test", "version": "0"}})
    res = r.json()["result"]
    assert res["protocolVersion"] == "2025-06-18" and res["serverInfo"]["name"] == "forge"
    assert "tools" in res["capabilities"] and "not AI" in res["instructions"]
    # an unknown revision gets one the server speaks
    assert rpc(client, "initialize", {"protocolVersion": "1999-01-01"}).json()["result"]["protocolVersion"] == "2025-06-18"
    # a notification gets no body
    n = client.post("/api/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert n.status_code == 202 and n.content == b""
    tools = rpc(client, "tools/list").json()["result"]["tools"]
    assert [t["name"] for t in tools][:6] == ["list_part_types", "describe_part_type", "build_part",
                                              "check_strength", "fix_warnings", "save_design"]  # more: test_mcp_full.py
    assert all(t["inputSchema"]["type"] == "object" and t["description"] for t in tools)
    assert rpc(client, "ping").json()["result"] == {}


def test_protocol_errors(client):
    assert rpc(client, "nope").json()["error"]["code"] == -32601
    assert rpc(client, "tools/call", {"name": "rm_rf", "arguments": {}}).json()["error"]["code"] == -32602
    bad = client.post("/api/mcp", content=b"{not json", headers={"Content-Type": "application/json"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == -32700
    assert client.get("/api/mcp").status_code == 405
    # a web page from another site can't use it; a page of this deployment can
    assert rpc(client, "ping", headers={"Origin": "https://evil.example"}).status_code == 403
    assert rpc(client, "ping", headers={"Origin": "http://localhost:3000"}).status_code == 200


def test_build_part_reports_the_kernels_own_numbers(client):
    err, d = call(client, "build_part", {"part_type": "wheel", "params": {"diameter": 70, "width": 18}})
    assert not err and d["ok"] and not d["saved"]
    b = build_design(d["spec"])  # the same spec built directly
    t = b["analysis"]["totals"]
    assert d["measured"]["size_mm"] == [round(v, 2) for v in t["bbox_size"]]
    assert d["measured"]["mass_g"] == round(t["mass_g"], 2)
    assert abs(d["measured"]["size_mm"][0] - 70) < 0.05 and abs(d["measured"]["size_mm"][2] - 18) < 0.05
    assert len(d["checks"]) == len(b["analysis"]["checks"]) and "measured on the CAD solid" in d["measured"]["how"]
    # a spec handed back with one change keeps everything else
    err, d2 = call(client, "build_part", {"spec": d["spec"], "params": {"width": 20}})
    assert not err and d2["spec"]["params"]["width"] == 20 and d2["spec"]["params"]["diameter"] == 70


def test_refusals_are_tool_results_with_reasons(client):
    err, d = call(client, "build_part", {"part_type": "spur_gear", "params": {"teeth": 3}})
    assert err and not d["ok"] and d["reasons"] and any("describe_part_type" in r for r in d["reasons"])
    err, d = call(client, "build_part", {"part_type": "spaceship"})
    assert err and "Unknown part type" in d["error"]
    err, d = call(client, "check_strength", {"spec": default_spec("bracket")})
    assert err and "load" in d["error"]


def test_describe_part_type(client):
    err, d = call(client, "describe_part_type", {"part_type": "bracket"})
    assert not err and d["id"] == "bracket" and d["parameters"]
    p = d["parameters"][0]
    assert {"name", "type", "default"} <= set(p)
    err, d = call(client, "describe_part_type", {"part_type": "custom"})
    assert not err and "threaded_hole" in d["features"]


def test_check_strength_matches_the_apps_fea(client):
    from forge import fea

    s = build_design(default_spec("bracket"))["spec"]
    err, d = call(client, "check_strength", {"spec": s, "load_kg": 5})
    assert not err and d["ok"]
    g = fea.suggest(s)
    r = fea.run_fea(s, {"component": g["component"], "fixtures": g["fixtures"], "sliders": [], "quality": "normal",
                        "gravity": None, "loads": [{"faces": g["load_faces"], "force_n": 5 * 9.80665, "direction": g["direction"]}]})
    assert d["safety_factor"] == round(r["results"]["safety_factor_p99"], 2)
    assert d["max_deflection_mm"] == round(r["results"]["max_displacement_mm"], 3)
    assert d["how_it_is_held"] == g["description"] and "49.0 N" in d["load"]


def test_fix_warnings_and_save(client):
    err, d = call(client, "build_part", {"part_type": "wheel"})
    assert any(f["check_id"] == "orientation" for f in d["fixes"])
    err, f = call(client, "fix_warnings", {"spec": d["spec"]})
    assert not err and f["changed"] and f["applied"]
    assert any(x["check"] == "Print orientation" and x["after"] == "pass" for x in f["before_after"])
    err, s = call(client, "save_design", {"spec": f["spec"], "name": "MCP test wheel"})
    assert not err and s["saved"] and "/s/" in s["view_url"]
    token = s["view_url"].rsplit("/s/", 1)[1]
    shared = client.get(f"/api/share/{token}").json()
    assert shared["name"] == "MCP test wheel" and shared["spec"]["params"] == f["spec"]["params"]
    # saved in a space of its own: no browser workspace lists it
    assert all(p["name"] != "MCP test wheel" for p in db.list_projects("local"))


def test_wrong_input_is_answered_in_words(client):
    err, d = call(client, "build_part", {"part_type": "bracket", "material": "unobtainium"})
    assert err and "Unknown material 'unobtainium'" in d["reasons"][0]
    assert "pydantic" not in json.dumps(d) and "validation error" not in json.dumps(d)
    err, d = call(client, "describe_part_type", {})
    assert err and "Say which part type" in d["error"]
    err, d = call(client, "describe_part_type", {"part_type": "bracket", "colour": "red"})
    assert not err and d["ignored_arguments"] == ["colour"] and "part_type" in d["ignored_note"]
    err, d = call(client, "describe_part_type", {"part_type": "bracket"})
    assert not err and "ignored_arguments" not in d
