"""Serve the exported frontend from the backend itself (the downloadable app, `desktop/`).

On the website, Next.js serves the pages and proxies /api to this backend. The desktop app has
no Next server: `next build` with FORGE_DESKTOP=1 writes plain files, and the backend serves
them on the same port as the API when FORGE_STATIC_DIR points at them. Not used otherwise.
"""
from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


def mount(app: FastAPI, root: str) -> None:
    root = os.path.abspath(root)
    share_page = os.path.join(root, "s", "_", "index.html")
    if not os.path.isfile(os.path.join(root, "index.html")) or not os.path.isfile(share_page):
        raise RuntimeError(f"FORGE_STATIC_DIR={root} is not an exported FORGE frontend "
                           "(build it with FORGE_DESKTOP=1 npx next build)")

    @app.get("/s/{token}", include_in_schema=False)
    @app.get("/s/{token}/", include_in_schema=False)
    def share_page_for(token: str) -> FileResponse:
        # one static page serves every share link; it reads the token from the address
        return FileResponse(share_page)

    @app.get("/api/{rest:path}", include_in_schema=False)
    def unknown_api(rest: str) -> None:
        # keep unknown API paths a JSON 404 instead of falling through to the pages
        raise HTTPException(404, "Not Found")

    app.mount("/", StaticFiles(directory=root, html=True), name="site")
