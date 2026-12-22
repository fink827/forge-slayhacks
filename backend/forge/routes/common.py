"""Shared request models, dependencies and helpers for the route modules."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Any

from fastapi import Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ValidationError

from .. import ai, db, llm_compat, outbound
from ..engine import DesignError
from ..spec import DesignSpec, resolve
from ..worker import POOL

log = logging.getLogger("forge.api")


# ----------------------------------------------------------------------------- public-hosting guards
_CLIENT_RE = re.compile(r"^[A-Za-z0-9-]{16,64}$")
MAX_PROJECTS = int(os.environ.get("FORGE_MAX_PROJECTS", "200"))
# The desktop app has one user: every browser on that computer sees the same projects.
SINGLE_WORKSPACE = os.environ.get("FORGE_SINGLE_WORKSPACE") == "1"
# A public deployment sets this: then no request falls into the shared 'local' workspace, which
# anyone who leaves the header out could otherwise read and change (docker-compose.prod.yml).
REQUIRE_WORKSPACE = os.environ.get("FORGE_REQUIRE_WORKSPACE") == "1" and not SINGLE_WORKSPACE


def client_id(x_forge_client: str | None = Header(default=None)) -> str:
    """Anonymous per-browser workspace id. Not authentication — it keeps visitors of a public
    demo from seeing each other's projects. Requests without it use the shared 'local' space,
    and so does every request in the desktop app (FORGE_SINGLE_WORKSPACE=1)."""
    if SINGLE_WORKSPACE:
        return "local"
    if not x_forge_client:
        if REQUIRE_WORKSPACE:
            raise HTTPException(400, "Missing workspace id (X-Forge-Client header).")
        return "local"
    if not _CLIENT_RE.match(x_forge_client) or x_forge_client.startswith("mcp-"):  # that prefix is the MCP tools' (db.prune_mcp)
        raise HTTPException(400, "Malformed workspace id.")
    return x_forge_client


class BuildRequest(BaseModel):
    spec: dict[str, Any]


MAX_SPEC_CHARS = 200_000  # JSON; the largest real ones are a few thousand


def check_spec_size(raw: Any) -> None:
    """A spec is stored and sent back as it came, unknown fields inside features included."""
    if len(json.dumps(raw, default=str)) > MAX_SPEC_CHARS:
        raise DesignError("That design specification is too large.")


# ----------------------------------------------------------------------------- helpers
def _said(x: dict) -> str:
    """One of pydantic's findings as a sentence: where it is, unless the message is one of FORGE's own, and what is wrong."""
    msg, where = x["msg"], ".".join(map(str, x["loc"]))
    return msg.removeprefix("Value error, ") if msg.startswith("Value error, ") or not where else f"{where}: {msg}"


def _validate_spec(raw: dict) -> dict:
    check_spec_size(raw)
    try:
        spec = DesignSpec.model_validate(raw)
    except ValidationError as e:   # in words: pydantic's own text ends in a link to its documentation
        raise DesignError("Invalid design specification.", [_said(x) for x in e.errors()]) from e
    except Exception as e:
        raise DesignError("Invalid design specification.", [str(e)]) from e
    rd = resolve(spec)
    if not rd.ok:
        raise DesignError("The design violates its constraints.", rd.errors)
    return rd.canonical()


async def _build(spec: dict) -> dict:
    return await POOL.run("build", spec)


def _project_or_404(pid: str, owner: str) -> dict:
    p = db.get_project(pid)
    if not p or p["owner"] != owner:
        raise HTTPException(404, "Project not found")
    return p


def _head_spec(p: dict) -> dict | None:
    if not p["head_version_id"]:
        return None
    v = next((v for v in p["versions"] if v["id"] == p["head_version_id"]), None)
    return v["spec"] if v else None


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower() or "forge_part"


def _user_key(x_anthropic_key: str | None) -> str | None:
    """Visitor-supplied key from the X-Anthropic-Key header. Validated for shape only; used for
    the current request and never persisted or logged."""
    if not x_anthropic_key:
        return None
    if not ai.llm_config()["byok"]:
        raise HTTPException(403, "This deployment does not accept user-supplied API keys.")
    if not ai.valid_user_key(x_anthropic_key):
        raise HTTPException(400, "That doesn't look like an Anthropic API key (expected sk-ant-…).")
    return x_anthropic_key.strip()


def _user_cred(x_anthropic_key: str | None, x_llm_provider: str | None,
               x_llm_key: str | None) -> tuple[str, str | None]:
    """(provider id, key) for one request. X-Anthropic-Key keeps working as before; X-LLM-Provider
    names one of this host's OpenAI-compatible providers (an id, never an address) and X-LLM-Key
    carries the visitor's key for it. Shape-checked only; used for this request, never stored or
    logged."""
    pid = (x_llm_provider or "").strip().lower()
    if not pid or pid == "anthropic":
        return "anthropic", _user_key(x_anthropic_key or x_llm_key)
    if not x_llm_key:
        return pid, None
    if not ai.llm_config()["byok"]:
        raise HTTPException(403, "This deployment does not accept user-supplied API keys.")
    p = llm_compat.get(pid)
    if p is None:
        raise HTTPException(400, "This server does not offer that AI provider.")
    if outbound.PUBLIC and not p.base_url.startswith("https://"):
        raise HTTPException(400, "This server's own model is not reached over https, so it takes no visitor keys.")
    if not llm_compat.valid_key(p, x_llm_key):
        raise HTTPException(400, f"That doesn't look like a {p.label} API key (expected {p.key_hint}).")
    return pid, x_llm_key.strip()


# A stream that is silent this long gets an empty line. The proxy in front drops one that says nothing
# for 600 s (frontend/next.config.ts), and a solve or a fine mesh can be silent for minutes.
HEARTBEAT_S = 120.0


def ndjson(events, *, wait_for_reader: bool = True) -> StreamingResponse:
    """Stream an async iterator of dicts as NDJSON (one JSON object per line, unbuffered; empty lines
    are heartbeats). When the listener leaves, the iterator is closed, as if it were read directly.

    `wait_for_reader=False` for a run that holds something others wait for (the place at FORGE's own model): it goes on to its
    end and gives that back, also when the listener stays connected and stops reading. What it says until then, which its own
    time limit bounds, waits in memory."""
    async def gen():
        q: asyncio.Queue = asyncio.Queue(maxsize=1 if wait_for_reader else 0)

        async def pump() -> None:
            try:
                async for ev in events:
                    await q.put((ev, None))
                await q.put((None, StopAsyncIteration()))
            except Exception as e:  # noqa: BLE001  raised again below, where the server sees it
                await q.put((None, e))
            finally:
                await events.aclose()

        task = asyncio.create_task(pump())  # one task runs the iterator from start to end
        try:
            while True:
                try:
                    ev, end = await asyncio.wait_for(q.get(), HEARTBEAT_S)
                except TimeoutError:
                    yield "\n"
                    continue
                if isinstance(end, StopAsyncIteration):
                    return
                if end is not None:
                    raise end
                yield json.dumps(ev, default=lambda o: o.item() if hasattr(o, "item") else str(o)) + "\n"
        finally:
            task.cancel()

    return StreamingResponse(gen(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
