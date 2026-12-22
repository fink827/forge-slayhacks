"""FORGE HTTP API (FastAPI)."""
from __future__ import annotations

import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager

import time as _time
from collections import defaultdict, deque

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import ai, db
from .engine import DesignError
from .systems import build_cache, made
from .worker import POOL, POOL_LONG, VISITOR, CadBusy, CadTimeout

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("forge.api")


class HideTokens(logging.Filter):
    """The access log without share tokens and result ids (whoever has one can open the design), without
    the name of a machine whose file is fetched, and without query strings."""

    _ID = re.compile(r"(/api/(?:systems/)?share/|/api/generative/(?!stream)|/api/systems/table/(?!(?:link|example)\b))[^/]+")
    _NAME = re.compile(r"(/api/systems/(?:share|table)/…/)[^/]+(\.(?:usdz|glb))$")

    def filter(self, record: logging.LogRecord) -> bool:
        a = record.args
        if isinstance(a, tuple) and len(a) == 5:  # uvicorn: client, method, path, HTTP version, status
            record.args = (a[0], a[1], self._NAME.sub(r"\1…\2", self._ID.sub(r"\1…", str(a[2]).split("?", 1)[0])), a[3], a[4])
        return True


async def _ahead() -> None:
    await build_cache.warm()
    await made.catch_up()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.getLogger("uvicorn.access").addFilter(HideTokens())
    db.init()
    await asyncio.to_thread(POOL.warm)
    log.info("CAD workers warm. LLM: %s", ai.llm_config())
    # the website builds the Systems examples ahead, in the background (docker-compose.prod.yml)
    ahead = asyncio.create_task(_ahead()) if os.environ.get("FORGE_WARM_EXAMPLES") == "1" else None
    yield
    if ahead is not None:
        ahead.cancel()
        await asyncio.wait([ahead])   # it stops its own worker
    POOL.shutdown()
    POOL_LONG.shutdown()


app = FastAPI(title="FORGE API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.environ.get("FORGE_CORS_ORIGINS",
                                                     "http://localhost:3000,http://127.0.0.1:3000").split(",")],
    allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Forge-Verification", "Content-Disposition"],
)


_RATE = {"ai": int(os.environ.get("FORGE_RATE_AI", "20")),
         "cad": int(os.environ.get("FORGE_RATE_CAD", "120")),
         "own": int(os.environ.get("FORGE_RATE_OWN", "6"))}   # requests to FORGE's own model (systems/own.py)
# the "ai" bucket is not called AI: without a key the offline parser answers those requests
_RATE_WORD = {"ai": "", "cad": "CAD ", "own": "design "}
_hits: dict[tuple[str, str], deque] = defaultdict(deque)
# Number of reverse proxies that APPEND to X-Forwarded-For in front of this backend. The client
# is the entry that the outermost trusted proxy appended, i.e. the N-th from the right; anything
# to its left is client-supplied and spoofable. 0 = ignore the header, use the socket peer.
TRUSTED_PROXIES = int(os.environ.get("FORGE_TRUSTED_PROXIES", "1"))


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "?"
    if TRUSTED_PROXIES <= 0:
        return peer
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    if not hops:
        return peer
    return hops[-TRUSTED_PROXIES] if len(hops) >= TRUSTED_PROXIES else hops[0]


def _bucket(method: str, path: str) -> str | None:
    if path == "/api/systems/own":
        return "own" if method == "POST" else None
    if path.endswith(("/chat", "/design")) or path in ("/api/interpret", "/api/llm/check", "/api/sketch/read"):
        return "ai"
    # everything that changes something, and the reads that make a CAD worker build
    if method not in ("GET", "HEAD", "OPTIONS") or "/export/" in path or path.endswith("/build") or path.endswith("/thumbnail"):
        return "cad"
    # the figures of a link preview are read from what is stored (routes/systems_card.py): the site's own server asks for them
    if path.startswith("/api/systems/share/") and path.endswith("/about"):
        return None
    # a saved or shared system is built each time it is opened
    if path.startswith(("/api/systems/saved/", "/api/systems/share/")):
        return "cad"
    # an example as the files that stand it on a table: made when nobody has asked for them yet
    if path.startswith("/api/systems/table/"):
        return "cad"
    # files built on request: a shared design's STEP/STL/3MF/USDZ, a shared system's package, a generative result's export
    if path.startswith("/api/systems/share/") and path.endswith("/package.zip"):
        return "cad"
    if (path.startswith("/api/share/") and path.count("/") >= 4) or (path.startswith("/api/generative/") and "/export." in path):
        return "cad"
    # a generative result read back: its whole mesh is encoded again on each request
    if path.startswith("/api/generative/"):
        return "cad"
    return None


def _prune_hits(now: float) -> None:
    """Forget clients idle for a minute, so the table can't grow without end (many addresses)."""
    for k in [k for k, q in _hits.items() if not q or now - q[-1] > 60]:
        del _hits[k]


def over_limit(bucket: str, request: Request) -> str | None:
    """Counts this request of an address; the sentence that refuses it when it is one too many for this minute."""
    if _RATE[bucket] <= 0:
        return None
    now = _time.monotonic()
    if len(_hits) > 10_000:
        _prune_hits(now)
    q = _hits[(bucket, client_ip(request))]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= _RATE[bucket]:
        return f"Rate limit: max {_RATE[bucket]} {_RATE_WORD[bucket]}requests per minute. Please wait a moment."
    q.append(now)
    return None


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    bucket = _bucket(request.method, request.url.path)
    if bucket and (why := over_limit(bucket, request)):
        return JSONResponse(status_code=429, content={"error": why, "errors": []})
    return await call_next(request)


# Most CAD requests one address may have in progress at once (0 = no cap; also off when
# FORGE_RATE_CAD is 0, as on a test or benchmark server). The per-minute limit above does not
# bound this: 120 slow analyses a minute from one address would fill the queue of waiting jobs
# (worker.py) and everyone else would be told the server is busy. Thumbnails are not counted (a
# project list asks for many at once, and they are cached). A classroom or an office can share one address, so it is not one person's number.
MAX_INFLIGHT = int(os.environ.get("FORGE_MAX_INFLIGHT", "16"))
_inflight: dict[str, int] = defaultdict(int)


def _counts_inflight(method: str, path: str) -> bool:
    return _bucket(method, path) is not None and not path.endswith("/thumbnail")  # AI requests build parts too


class InFlightCap:
    """Pure ASGI middleware, so a request counts until its response has ended (a streamed
    analysis is in progress for minutes after its headers are sent)."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or MAX_INFLIGHT <= 0 or _RATE["cad"] <= 0
                or not _counts_inflight(scope["method"], scope["path"])):
            return await self.inner(scope, receive, send)
        ip = client_ip(Request(scope))
        if _inflight[ip] >= MAX_INFLIGHT:
            resp = JSONResponse(status_code=429, headers={"Retry-After": "10"}, content={
                "error": f"Too many requests in progress at once from your address (max {MAX_INFLIGHT}). "
                         "Wait for one to finish.", "errors": []})
            return await resp(scope, receive, send)
        _inflight[ip] += 1
        whose = VISITOR.set(ip)      # the pool gives one visitor's long jobs not every worker
        try:
            await self.inner(scope, receive, send)
        finally:
            VISITOR.reset(whose)
            _inflight[ip] -= 1
            if _inflight[ip] <= 0:
                del _inflight[ip]


app.add_middleware(InFlightCap)


# Largest request body accepted (the biggest legitimate one is a STEP import: 12 MB of file as
# base64 inside JSON, about 16 MB). The website's Caddy enforces a limit too (deploy/Caddyfile),
# also for bodies sent without a Content-Length.
MAX_BODY = int(float(os.environ.get("FORGE_MAX_BODY_MB", "20")) * 1_000_000)
# Host names this server answers to; empty = any. The desktop app sets its own localhost names,
# so a web page can't reach its API through a DNS-rebinding host name.
ALLOWED_HOSTS = {h.strip().lower() for h in os.environ.get("FORGE_ALLOWED_HOSTS", "").split(",") if h.strip()}


def _host_ok(host: str) -> bool:
    if not ALLOWED_HOSTS:
        return True
    host = host.strip().lower()
    name = host[1:].split("]", 1)[0] if host.startswith("[") else host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return name in ALLOWED_HOSTS


@app.middleware("http")
async def request_guards(request: Request, call_next):
    if not _host_ok(request.headers.get("host", "")):
        return JSONResponse(status_code=421, content={"error": "Unknown host name.", "errors": []})
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isdigit():
            return JSONResponse(status_code=400, content={"error": "Bad Content-Length.", "errors": []})
        if int(length) > MAX_BODY:
            return JSONResponse(status_code=413, content={
                "error": f"The request is larger than {MAX_BODY // 1_000_000} MB.", "errors": []})
    return await call_next(request)


class BodyLimit:
    """Counts the bytes of a body as they arrive: one sent in chunks has no Content-Length to check."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        got, answered = 0, False

        async def counted():
            nonlocal got
            msg = await receive()
            got += len(msg.get("body") or b"")
            if got > MAX_BODY:
                raise ValueError("request body over the limit")
            return msg

        async def answer(msg):
            """Whatever a route made of the cut-off body, the client is told the real reason."""
            nonlocal answered
            if got <= MAX_BODY:
                return await send(msg)
            if not answered:
                answered = True
                await JSONResponse(status_code=413, content={
                    "error": f"The request is larger than {MAX_BODY // 1_000_000} MB.", "errors": []})(scope, receive, send)

        await self.inner(scope, counted, answer)


app.add_middleware(BodyLimit)


@app.exception_handler(db.StorageFull)
async def _full(_: Request, e: db.StorageFull):
    return JSONResponse(status_code=507, content={"error": str(e), "errors": []})


@app.exception_handler(DesignError)
async def _design_error(_: Request, e: DesignError):
    return JSONResponse(status_code=422, content={"error": str(e), "errors": e.errors})


TIMEOUT_ADVICE = ("Very large parts take longest to build and check: hundreds of gear or pulley teeth, wide "
                  "helical faces, long real threads, many holes. Make it smaller or simpler and try again.")


@app.exception_handler(CadBusy)
async def _busy(_: Request, e: CadBusy):
    return JSONResponse(status_code=503, headers={"Retry-After": "60"}, content={"error": str(e), "errors": [str(e)]})


@app.exception_handler(db.sqlite3.OperationalError)
async def _db_error(_: Request, exc: db.sqlite3.OperationalError):
    # a database that cannot be written or opened: say so plainly instead of a bare 500
    log.error("Database error: %s", exc)
    if "is full" in str(exc):  # SQLite reached the budget (db.conn) or the disk is full
        return JSONResponse(status_code=507, content={"error": db.FULL_MSG, "errors": []})
    db._write_probe = None  # the next health check looks again
    return JSONResponse(status_code=503, content={
        "detail": "The server cannot save or load designs right now (its database is not available). "
                  "Nothing was saved. Please try again later."})


@app.exception_handler(CadTimeout)
async def _timeout(_: Request, e: CadTimeout):
    msg = f"{e} {TIMEOUT_ADVICE}"  # say what to change, not only that it stopped
    return JSONResponse(status_code=504, content={"error": msg, "errors": [str(e)]})


# ----------------------------------------------------------------------------- routes
from .routes import chat, export, fea, generative, meta, parts, projects, share  # noqa: E402
from .routes import design as design_routes  # noqa: E402
from .routes import everyday as everyday_routes  # noqa: E402
from .routes import mcp as mcp_routes  # noqa: E402
from .routes import requirements as requirements_routes  # noqa: E402
from .routes import review as review_routes  # noqa: E402
from .routes import sketch as sketch_routes  # noqa: E402
from .routes import systems as systems_routes  # noqa: E402
from .routes import systems_card as systems_card_routes  # noqa: E402
from .routes import systems_say as systems_say_routes  # noqa: E402
from .routes import systems_table as systems_table_routes  # noqa: E402
from .routes.common import MAX_PROJECTS, client_id  # noqa: E402,F401  (re-exported)

__all__ = ["app", "client_id", "client_ip", "MAX_PROJECTS"]

for _r in (meta.router, parts.router, fea.router, export.router, chat.router, projects.router):
    app.include_router(_r)
app.include_router(generative.router)
app.include_router(share.router)
app.include_router(review_routes.router)
app.include_router(requirements_routes.router)
app.include_router(design_routes.router)
app.include_router(everyday_routes.router)  # an everyday object's own sizes, set from the Sizes panel
app.include_router(sketch_routes.router)
app.include_router(systems_routes.router)  # several parts as one design (forge/systems/)
app.include_router(systems_card_routes.router)  # a shared machine's link preview; before the table's "{name}.{kind}"
app.include_router(systems_table_routes.router)  # the machine on a real table, through a phone (forge/systems/table.py)
app.include_router(systems_say_routes.router)  # changing such a design in plain words
app.include_router(mcp_routes.router)  # FORGE's tools for an AI assistant (Model Context Protocol)

# The downloadable app (desktop/) serves the exported frontend from this same port. Last, so
# every API route above is matched first.
if os.environ.get("FORGE_STATIC_DIR"):
    from . import static_site  # noqa: E402

    static_site.mount(app, os.environ["FORGE_STATIC_DIR"])
