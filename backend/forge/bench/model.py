"""An OpenAI-compatible chat-completions client with tools (`POST <base>/chat/completions`).

One client serves every model the benchmark uses: Gemini, Groq and OpenRouter through their
OpenAI-compatible endpoints, and a local `llama-server --jinja`. The key is read from an
environment variable named on the command line; its value is sent in the Authorization header
and nowhere else: it is never printed, logged or written, and any error text from the server is
scrubbed of it before it is kept.

Errors:
- 429 and 5xx (and connection failures) are retried with backoff. A `Retry-After` header (seconds
  or an HTTP date) is honoured; otherwise the waits are 2, 4, 8, … seconds up to `max_wait`.
- A daily quota (the error text names a per-day limit, a 402, or a wait longer than `max_wait`) is
  not waited out: `QuotaExhausted` is raised so the run stops cleanly and can be resumed later.
- Other 4xx answers raise `ModelError` with the server's text (scrubbed), so the loop can record
  it and, for a tool call the server could not parse, tell the model.
"""
from __future__ import annotations

import email.utils
import re
import time
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

from .. import outbound

_DAILY = re.compile(r"per[ _-]?day|perday|\bRPD\b|\bTPD\b|daily|free-models-per-day", re.I)


class ModelError(RuntimeError):
    """The model API refused a request (not a rate limit). `status` is the HTTP status, `body` its text."""

    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status, self.body = status, body


class QuotaExhausted(RuntimeError):
    """A quota that will not come back within this run (a daily limit). Stop and resume later."""

    def __init__(self, message: str, retry_after_s: float | None = None):
        super().__init__(message)
        self.retry_after_s = retry_after_s


def retry_after_seconds(value: str | None, now: float | None = None) -> float | None:
    """`Retry-After` as seconds: a number of seconds, or an HTTP date. None when absent or unreadable."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    return max(0.0, when.timestamp() - (time.time() if now is None else now))


class ModelClient:
    """`chat(messages, tools)` → (assistant message dict, info dict).

    `info` holds the usage the server reported (or None), the finish reason, the HTTP retries made
    and the elapsed time. The raw response is not kept beyond the assistant message, its usage
    and the response's `id`/`model`, which is what a transcript needs.
    """

    def __init__(self, base_url: str, model: str, api_key: str | None = None, *, timeout_s: float = 180.0,
                 max_retries: int = 6, max_wait_s: float = 120.0, temperature: float | None = 0.0,
                 max_completion_tokens: int | None = 2048, min_interval_s: float = 0.0,
                 sleep: Callable[[float], None] = time.sleep, transport: httpx.BaseTransport | None = None):
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("the model base URL must start with http:// or https://")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._key = api_key or None
        self.max_retries, self.max_wait_s = max_retries, max_wait_s
        self.temperature, self.max_completion_tokens = temperature, max_completion_tokens
        self.min_interval_s = min_interval_s
        self._sleep = sleep
        self._last_request = 0.0
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        self._http = outbound.client(self._key, timeout=timeout_s, headers=headers, transport=transport)

    # What a transcript may say about the model: never the key.
    def describe(self) -> dict[str, Any]:
        return {"model": self.model, "endpoint_host": urlsplit(self.base_url).hostname or "",
                "endpoint_path": urlsplit(self.base_url).path or "/", "key_used": bool(self._key),
                "temperature": self.temperature, "max_completion_tokens": self.max_completion_tokens}

    def scrub(self, text: str) -> str:
        """Remove the key from text that came back from the server, in case an error echoes it."""
        if self._key and text:
            text = text.replace(self._key, "[key]")
        return text

    def close(self) -> None:
        self._http.close()

    def _pace(self) -> None:
        if self.min_interval_s > 0 and self._last_request:
            wait = self.min_interval_s - (time.monotonic() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = time.monotonic()

    def chat(self, messages: list[dict], tools: list[dict]) -> tuple[dict, dict]:
        body: dict[str, Any] = {"model": self.model, "messages": messages}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if self.temperature is not None:
            body["temperature"] = self.temperature
        if self.max_completion_tokens:
            body["max_tokens"] = self.max_completion_tokens
        retries: list[dict] = []
        t0 = time.monotonic()
        attempt = 0
        while True:
            self._pace()
            try:
                r = self._http.post(f"{self.base_url}/chat/completions", json=body)
            except httpx.HTTPError as e:  # connection refused, reset, timeout
                status, text, header = None, f"{type(e).__name__}: {self.scrub(str(e))}", None
            else:
                status, text, header = r.status_code, self.scrub(r.text), r.headers.get("retry-after")
                if status == 200:
                    try:
                        data = r.json()
                        choice = data["choices"][0]
                        msg = choice["message"]
                    except (ValueError, KeyError, IndexError, TypeError):
                        raise ModelError("the model API answered 200 with no readable message", 200, text[:2000]) from None
                    return msg, {"usage": data.get("usage"), "finish_reason": choice.get("finish_reason"),
                                 "response_id": data.get("id"), "response_model": data.get("model"),
                                 "retries": retries, "elapsed_s": round(time.monotonic() - t0, 3)}
            retryable = status is None or status == 429 or status >= 500
            if status == 402 or (status == 429 and _DAILY.search(text or "")):
                raise QuotaExhausted(f"the model API reports a quota that will not reset during this run "
                                     f"(HTTP {status}): {text[:300]}", retry_after_seconds(header))
            if not retryable:
                raise ModelError(f"the model API refused the request (HTTP {status})", status, text[:4000])
            attempt += 1
            wait = retry_after_seconds(header)
            if wait is None:
                wait = min(self.max_wait_s, 2.0 ** attempt)
            elif wait > self.max_wait_s:
                if status == 429:
                    raise QuotaExhausted(f"the model API asks to wait {wait:.0f} s (more than {self.max_wait_s:.0f} s): "
                                         f"{text[:300]}", wait)
                wait = self.max_wait_s
            retries.append({"status": status, "wait_s": round(wait, 3), "retry_after": header,
                            "error": (text or "")[:300]})
            if attempt > self.max_retries:
                if status == 429:
                    raise QuotaExhausted(f"still rate-limited after {self.max_retries} retries: {(text or '')[:300]}")
                raise ModelError(f"the model API failed {attempt} times (last: HTTP {status})", status, (text or "")[:4000])
            self._sleep(wait)


def endpoint_host(base_url: str) -> str:
    return urlsplit(base_url).hostname or ""
