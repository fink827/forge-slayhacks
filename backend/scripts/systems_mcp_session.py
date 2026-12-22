"""Record an MCP client session with the systems tools against a running FORGE: no model, only tool
calls and results. Writes a trimmed transcript (default docs/evidence/systems/mcp_session.md).

    FORGE_PUBLIC_URL=http://127.0.0.1:8060 python -m uvicorn forge.api:app --port 8060
    python scripts/systems_mcp_session.py --forge http://127.0.0.1:8060
"""
from __future__ import annotations

import argparse
import datetime
import io
import json
import pathlib
import subprocess
import sys
import zipfile

import httpx

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from forge.bench.mcp_client import MCPClient  # noqa: E402

LONG = 700


def trim(x, key=""):
    """Shorter for reading. Cuts are marked; a check that did not pass is left whole."""
    if key == "spec" and isinstance(x, dict):
        return f"[a SystemSpec with {len(x.get('parts', []))} parts, {len(json.dumps(x)):,} characters]"
    if key == "checks":
        return [c if c["status"] != "pass" else {k: v for k, v in c.items() if k not in ("formula", "assumptions")} for c in x]
    if key == "hardware" and isinstance(x, list):
        return [{k: i[k] for k in ("id", "name", "source")} for i in x]
    if isinstance(x, dict):
        return {k: trim(v, k) for k, v in x.items()}
    if isinstance(x, list):
        return [trim(v) for v in x]
    if isinstance(x, str) and len(x) > LONG and key in ("format", "catalogue"):
        return x[:LONG] + f" […{len(x) - LONG:,} more characters]"
    return x


def lines(x: dict) -> str:
    """The object as JSON with one line per key, and one per entry of a list of objects."""
    def one(v) -> str:
        if isinstance(v, list) and v and all(isinstance(i, dict) for i in v):
            return "[\n  " + ",\n  ".join(json.dumps(i, ensure_ascii=False) for i in v) + "]"
        return json.dumps(v, ensure_ascii=False)
    return "{" + ",\n ".join(f"{json.dumps(k)}: {one(v)}" for k, v in x.items()) + "}"


def hand_written() -> dict:
    """A new small system, not one of FORGE's examples: two plates held apart by two posts."""
    plate = {"template": "mounting_plate", "material": "petg"}
    return {"kind": "system", "name": "Two-deck stand", "ground": "base",
            "parts": [{"id": "base", **plate, "params": {"length": 80, "width": 40, "thickness": 5, "corner_holes": False}},
                      *[{"id": f"post_{i}", "template": "custom", "name": "Post", "material": "petg",
                         "params": {"base_shape": "cylinder", "diameter": 12, "height": 30}} for i in (1, 2)],
                      {"id": "tray", **plate, "params": {"length": 80, "width": 40, "thickness": 4, "corner_holes": False}}],
            "links": [{"set": "post_2.height", "to": "post_1.height", "why": "the tray is level"}],
            "mates": [{"a": "base.top", "b": "post_1.bottom", "kind": "against", "dx": -28},
                      {"a": "base.top", "b": "post_2.bottom", "kind": "against", "dx": 28},
                      {"a": "base.top", "b": "tray.bottom", "kind": "against", "offset": "post_1.height"}],
            "joints": [j for i in (1, 2) for j in (
                {"kind": "bolt", "at": f"post_{i}.bottom", "size": "M3", "through": ["base"], "into": f"post_{i}"},
                {"kind": "bolt", "at": f"post_{i}.top", "size": "M3", "through": ["tray"], "into": f"post_{i}"})]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--forge", default="http://127.0.0.1:8060")
    ap.add_argument("--out", default=str(ROOT / "docs/evidence/systems/mcp_session.md"))
    a = ap.parse_args()
    c = MCPClient(a.forge)
    c.initialize()
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    L = ["# An MCP client session with FORGE Systems", "",
         f"Recorded {datetime.date.today()} by `backend/scripts/systems_mcp_session.py` over HTTP against a local FORGE server "
         f"(code on top of commit {commit}). No language model took part: a script made these tool calls, in this order. "
         "The client is the one FORGE's benchmark uses (`forge/bench/mcp_client.py`). No website ran beside this server, so the "
         "`view_url` of step 10 was not opened; the package link was.", "",
         "Trimmed for reading: whole specs are replaced by their size, the format text is cut, hardware shows three fields, and "
         "passing checks are shown without their formula and assumptions (every result carries them). Nothing else is changed.", "",
         f"`initialize` → {c.server_info['title']}, protocol {c.protocol}. `tools/list` → {len(c.tools)} tools: "
         + ", ".join(f"`{n}`" for n in c.tool_names()) + ".", ""]
    n = 0

    def call(why: str, name: str, args: dict, full_args: bool = False) -> dict:
        nonlocal n
        n += 1
        r = c.call_tool(name, args)
        L.extend([f"## {n}. {why}", "", f"`{name}`", "```json", json.dumps(args if full_args else trim(args), ensure_ascii=False), "```",
                  f"{'Refused (`isError`: true)' if r['is_error'] else 'Result'}, {r['elapsed_s']:.1f} s:", "```json",
                  lines(trim(r["json"])), "```", ""])
        print(n, name, "refused" if r["is_error"] else "ok", r["elapsed_s"], "s", f"{len(r['text']):,} characters")
        return r["json"]

    call("What is there", "list_example_systems", {})
    call("Purchased parts and their sources", "list_hardware", {})
    call("How to write a system", "describe_system_format", {})
    call("Open the robot base", "build_system", {"example": "robot_chassis"})
    big = call("Larger wheels: the skids follow", "change_system",
               {"example": "robot_chassis", "edits": [{"part": "wheel_l", "param": "diameter", "value": 100}]})
    call("A deck too narrow for its motors is refused", "change_system",
         {"spec": big["spec"], "edits": [{"part": "deck", "param": "width", "value": 84}]})
    call("Strength of a motor bracket in the changed base", "check_system_strength", {"spec": big["spec"], "part": "bracket_l"})
    call("A new system, written by hand", "build_system", {"spec": hand_written()}, full_args=True)
    call("Strength where the loads are not known", "check_system_strength", {"spec": hand_written(), "part": "tray"})
    saved = call("Save the changed base", "save_system", {"spec": big["spec"], "name": "Robot base, 100 mm wheels"})
    r = httpx.get(saved["package_url"], timeout=300)
    r.raise_for_status()
    files = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    L.extend([f"## {n + 1}. Open the package link", "", f"`GET package_url` → HTTP {r.status_code}, {len(r.content):,} bytes, "
              f"{len(files)} files: " + ", ".join(f"`{f}`" for f in files) + ".", ""])
    pathlib.Path(a.out).write_text("\n".join(L), encoding="utf-8")
    print("wrote", a.out)


if __name__ == "__main__":
    main()
