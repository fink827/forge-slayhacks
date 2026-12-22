"""A client for FORGE's MCP endpoint (`POST /api/mcp`, Streamable HTTP, stateless, one JSON-RPC
message per POST), plus the conversion of MCP tool schemas to the chat-completions tool format.

The tool list is read from the server (`tools/list`) every run, never hard-coded, so the harness
offers whatever tools the FORGE under test has.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx

PROTOCOL = "2025-06-18"
CLIENT_INFO = {"name": "forge-agent-bench", "version": "1"}
_TOKEN = re.compile(r"/s/([A-Za-z0-9_-]{16,64})/?$")

# JSON-schema keys passed on to the model API. Some OpenAI-compatible endpoints (Gemini's among
# them) refuse keys they do not know, such as `additionalProperties` or `title`, so the schemas
# are reduced to this set, the same way for every model. The exact tools sent are recorded in
# every transcript.
SCHEMA_KEYS = {"type", "description", "properties", "required", "items", "enum", "minimum", "maximum",
               "minItems", "maxItems", "anyOf", "format"}


class MCPError(RuntimeError):
    """The MCP endpoint answered with a JSON-RPC error."""


class MCPUnavailable(MCPError):
    """FORGE did not answer, or answered with an HTTP error (down, rate-limited, wrong address).
    Not the model's doing: a run stops on it rather than handing the model an error."""


def share_token(view_url: str) -> str | None:
    """The token of a `…/s/<token>` link from save_design, or None."""
    m = _TOKEN.search(view_url or "")
    return m.group(1) if m else None


def clean_schema(s: Any) -> Any:
    """A tool's input schema reduced to SCHEMA_KEYS (recursively). A list `type` such as
    ["number", "null"] becomes its first non-null entry."""
    if isinstance(s, list):
        return [clean_schema(x) for x in s]
    if not isinstance(s, dict):
        return s
    out: dict[str, Any] = {}
    for k, v in s.items():
        if k not in SCHEMA_KEYS:
            continue
        if k == "properties" and isinstance(v, dict):
            out[k] = {name: clean_schema(p) for name, p in v.items()}
        elif k == "type" and isinstance(v, list):
            non_null = [t for t in v if t != "null"]
            out[k] = non_null[0] if non_null else "null"
        elif k in ("items", "anyOf"):
            out[k] = clean_schema(v)
        else:
            out[k] = v
    if out.get("type") == "object" and "properties" not in out:
        out["properties"] = {}
    return out


def to_model_tools(mcp_tools: list[dict]) -> list[dict]:
    """MCP tools → chat-completions `tools` (type function, name, description, parameters)."""
    out = []
    for t in mcp_tools:
        params = clean_schema(t.get("inputSchema") or {"type": "object"})
        if params.get("type") != "object":
            params = {"type": "object", "properties": {}}
        out.append({"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                      "parameters": params}})
    return out


class MCPClient:
    """`MCPClient("http://127.0.0.1:8200")` talks to a running FORGE. Pass `http=` to use another
    httpx.Client, e.g. FastAPI's TestClient (an httpx.Client) in the tests."""

    def __init__(self, base_url: str = "http://127.0.0.1:8200", *, http: httpx.Client | None = None,
                 timeout_s: float = 300.0):
        self.base_url = base_url.rstrip("/")
        self._http = http or httpx.Client(timeout=timeout_s)
        self._own = http is None
        self._id = 0
        self.server_info: dict = {}
        self.instructions: str = ""
        self.protocol: str = ""
        self.tools: list[dict] = []

    def close(self) -> None:
        if self._own:
            self._http.close()

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}" if self.base_url else path

    def rpc(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        body = {"jsonrpc": "2.0", "id": self._id, "method": method, **({"params": params} if params is not None else {})}
        try:
            r = self._http.post(self._url("/api/mcp"), json=body,
                                headers={"Accept": "application/json, text/event-stream"})
        except httpx.HTTPError as e:
            raise MCPUnavailable(f"FORGE's MCP endpoint did not answer: {type(e).__name__}: {e}") from None
        if r.status_code != 200:
            hint = " (start the bench server with FORGE_RATE_CAD=0)" if r.status_code == 429 else ""
            raise MCPUnavailable(f"FORGE's MCP endpoint answered HTTP {r.status_code}{hint}: {r.text[:300]}")
        data = r.json()
        if "error" in data:
            raise MCPError(f"{data['error'].get('message')} (JSON-RPC {data['error'].get('code')})")
        return data["result"]

    def initialize(self) -> dict:
        res = self.rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": CLIENT_INFO})
        self.server_info = res.get("serverInfo", {})
        self.instructions = res.get("instructions", "") or ""
        self.protocol = res.get("protocolVersion", "")
        self._http.post(self._url("/api/mcp"), json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.tools = self.rpc("tools/list").get("tools", [])
        return res

    def tool_names(self) -> list[str]:
        return [t["name"] for t in self.tools]

    def call_tool(self, name: str, arguments: dict) -> dict:
        """`{"text": <the tool's text>, "is_error": bool, "json": <parsed text or None>, "elapsed_s"}`.
        A JSON-RPC error (e.g. an unknown tool) comes back the same way with is_error set."""
        t0 = time.monotonic()
        try:
            res = self.rpc("tools/call", {"name": name, "arguments": arguments})
            text = "".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
            is_error = bool(res.get("isError"))
        except MCPUnavailable:
            raise
        except MCPError as e:  # a JSON-RPC error, e.g. an unknown tool: the model is told
            text, is_error = json.dumps({"ok": False, "error": str(e)}), True
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        return {"text": text, "is_error": is_error, "json": parsed, "elapsed_s": round(time.monotonic() - t0, 3)}

    def shared_design(self, token: str) -> dict:
        """`GET /api/share/<token>`: the saved design's name, version and spec."""
        r = self._http.get(self._url(f"/api/share/{token}"))
        if r.status_code != 200:
            raise MCPUnavailable(f"GET /api/share/{token} answered HTTP {r.status_code}: {r.text[:200]}")
        return r.json()
