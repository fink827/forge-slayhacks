"""The one way FORGE talks to a language-model provider with a key.

Everything a provider answers passes through `send` below before any other code sees it, and the
key the request carried is taken out of it: body (also when JSON wrote the key with \\u escapes) and
headers, errors and successful replies alike. So no error text, reply, saved chat, transcript or log
line can hold a visitor's key because a provider repeated it.

On a public server (FORGE_REQUIRE_WORKSPACE=1) proxy settings in the environment are ignored too."""
from __future__ import annotations

import os
import re
from typing import Any

import httpx

PUBLIC = os.environ.get("FORGE_REQUIRE_WORKSPACE") == "1"
ANTHROPIC_URL = "https://api.anthropic.com"
MARK = "[key]"


def _pattern(key: str) -> re.Pattern[str]:
    """The key, each character as itself or as a JSON \\u escape (a reply's text is itself JSON, so
    the backslash may be doubled once per level)."""
    return re.compile("".join(rf"(?:{re.escape(c)}|\\+u(?i:{ord(c):04x}))" for c in key))


def _scrubbing(lib: Any) -> type:
    class Client(lib.Client):
        forge_key: re.Pattern[str] | None = None

        def send(self, request: Any, **kw: Any) -> Any:
            r = super().send(request, **kw)
            if self.forge_key is None:
                return r
            r.read()
            # latin-1 maps every byte to one character and back, so nothing but the key can change
            body = self.forge_key.sub(MARK, r.content.decode("latin-1")).encode("latin-1")
            drop = ("content-encoding", "content-length", "transfer-encoding")  # the body is decoded by now
            headers = [(k, self.forge_key.sub(MARK, v)) for k, v in r.headers.multi_items() if k.lower() not in drop]
            out = lib.Response(r.status_code, headers=headers, content=body, request=r.request,
                               extensions={k: v for k, v in r.extensions.items() if k == "http_version"})
            if hasattr(r, "_elapsed"):  # unset when a test's transport answers with a finished response
                out.elapsed = r.elapsed
            return out

    return Client


_Client = _scrubbing(httpx)


def client(key: str | None, **kw: Any) -> httpx.Client:
    """An httpx client whose answers never contain `key`. The caller sets the headers."""
    c = _Client(follow_redirects=False, trust_env=not PUBLIC, **kw)
    c.forge_key = _pattern(key) if key else None
    return c


def anthropic_client(key: str | None, timeout: float, max_retries: int) -> Any:
    """The Anthropic SDK over the same kind of client. A visitor's key only ever goes to Anthropic's
    own address; without one, the server owner's environment decides, as the SDK documents."""
    import anthropic
    import httpx2  # the SDK's HTTP library

    secret = key or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
    http = _scrubbing(httpx2)(timeout=timeout, follow_redirects=not key, trust_env=not PUBLIC)
    http.forge_key = _pattern(secret.strip()) if secret and secret.strip() else None
    if key:
        return anthropic.Anthropic(api_key=key, base_url=ANTHROPIC_URL, timeout=timeout, max_retries=max_retries, http_client=http)
    return anthropic.Anthropic(timeout=timeout, max_retries=max_retries, http_client=http)
