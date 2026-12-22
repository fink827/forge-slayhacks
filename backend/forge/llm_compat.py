"""OpenAI-compatible chat-completions providers for the Assistant, beside Anthropic.

A visitor may paste their own key for one of a FIXED list of hosted providers (Google Gemini's
OpenAI-compatible endpoint, Groq, OpenRouter). The server never takes a base URL from a request:
a request names a provider id, and the address comes from the table below. Someone running FORGE
themselves may point it at their own endpoint (a local `llama-server`, say) through the server's
environment only: `FORGE_LLM_BASE_URL` and `FORGE_LLM_MODEL` (optional `FORGE_LLM_API_KEY`).

The model returns the same `DesignAction` as the Claude path: JSON-schema structured output where
the provider supports it, JSON mode or a plain "reply with this JSON" prompt where it does not, and
every reply goes through the same validation and bounded repair loop. A key is used for the one
request it came with and is never stored, logged or echoed; provider errors become plain
sentences that contain neither the key nor the provider's raw response.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, replace
from typing import Any

import httpx

from . import ai, outbound

log = logging.getLogger("forge.ai")


@dataclass(frozen=True)
class Provider:
    id: str
    label: str            # shown in Settings and in the chat ("Gemini · gemini-2.5-flash")
    base_url: str         # fixed here, or from the server's own environment ("custom")
    model: str
    key_re: re.Pattern | None   # shape check for a pasted key; None = no check (custom)
    key_hint: str         # placeholder in the key field
    structured: str       # "json_schema" | "json_object" | "none": the first format tried
    check_path: str       # GET this (with the key) to verify a key without spending tokens
    keys_url: str         # where a user creates a key
    free_tier: str        # one honest line, shown in Settings
    max_tokens: int = 8192
    key_optional: bool = False
    compact: bool = False  # shorter catalog (see ai.catalog_text) for small per-minute token limits
    max_tokens_field: str = "max_tokens"

    def public(self) -> dict:
        """What /api/health may say about this provider (never a custom base URL)."""
        return {"id": self.id, "label": self.label, "model": self.model, "key_hint": self.key_hint,
                "keys_url": self.keys_url, "free_tier": self.free_tier, "key_optional": self.key_optional}


# Base URLs, default models, key shapes and free-tier terms are from each provider's own
# documentation, read 2026-12-04 (the pages are cited next to
# each entry). A server owner may pick another model per provider with FORGE_<ID>_MODEL, never
# another address.
PROVIDERS: dict[str, Provider] = {
    "gemini": Provider(
        id="gemini", label="Google Gemini",
        # https://aistudio.google.com/docs/openai (OpenAI compatibility, "still in beta");
        # model: https://aistudio.google.com/docs/models + /docs/pricing ("Free of charge")
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        # gemini-3.5-flash-lite is the model FORGE was measured with on a free key (2026-12-05:
        # docs/evidence/assistant/ and docs/evidence/agent/). gemini-4-hydrogen, the first
        # default, allowed that free key 20 requests a day.
        model="gemini-3.5-flash-lite",
        # AI Studio keys: the older "AIza" + 35 characters, and since 2026-05-28 "auth keys"
        # (seen as "AQ." + token; the docs give no format, so this check is deliberately loose)
        key_re=re.compile(r"^(?:AIza[0-9A-Za-z_\-]{35}|AQ\.[0-9A-Za-z_\-.]{20,400})$"), key_hint="AQ.… or AIza…",
        structured="json_schema", check_path="/models",
        keys_url="https://aistudio.google.com/apikey",
        free_tier=("Free tier: limits per minute and per day (your AI Studio dashboard shows them). Google "
                   "uses free-tier prompts and replies to improve its products and people may read them, so "
                   "paste nothing private. Its terms limit the free tier in the EEA, UK and Switzerland."),
    ),
    "groq": Provider(
        id="groq", label="Groq",
        # https://console.groq.com/docs/openai; strict json_schema models:
        # https://console.groq.com/docs/structured-outputs; https://console.groq.com/docs/models
        base_url="https://api.groq.com/openai/v1",
        model="openai/gpt-oss-20b",
        # "gsk_" is the prefix in Groq's own examples; the docs state no length
        key_re=re.compile(r"^gsk_[0-9A-Za-z]{20,200}$"), key_hint="gsk_…",
        structured="json_schema", check_path="/models",
        keys_url="https://console.groq.com/keys",
        # https://console.groq.com/docs/rate-limits: 8K tokens/minute for the gpt-oss models,
        # so the compact catalog and a small output budget (max_tokens is deprecated there)
        compact=True, max_tokens=2048, max_tokens_field="max_completion_tokens",
        free_tier=("Free tier: limits per minute and per day on requests and tokens, and FORGE's long "
                   "instructions use much of a minute's tokens. Groq says it does not keep prompts by "
                   "default but may log them for up to 30 days for abuse checks."),
    ),
    "openrouter": Provider(
        id="openrouter", label="OpenRouter",
        # https://openrouter.ai/docs/api/reference/authentication; structured outputs:
        # https://openrouter.ai/docs/features/structured-outputs; key check (/key) and free
        # limits: https://openrouter.ai/docs/api/reference/limits. Model: a ":free" model whose
        # supported_parameters list "structured_outputs" in GET /api/v1/models (2026-12-04)
        base_url="https://openrouter.ai/api/v1",
        model="nvidia/nemotron-3.5-super-vl:free",
        key_re=re.compile(r"^sk-or-v1-[0-9a-f]{64}$"), key_hint="sk-or-v1-…",
        structured="json_schema", check_path="/key",
        keys_url="https://openrouter.ai/keys",
        free_tier=("Free models: 20 requests a minute and 50 a day. Depending on your OpenRouter privacy "
                   "settings, a free model's host may log prompts and train on them."),
    ),
}

# A pasted key for the server's own endpoint: any token-like string (llama-server takes any).
_GENERIC_KEY = re.compile(r"^[A-Za-z0-9._\-:]{8,300}$")
# Words of the protocol itself. A key is taken out of everything a provider answers (outbound.py), so a "key" that is
# one of these, or a piece of one, would take the field with it: the token count, the reply.
_WORDS = ("total_tokens", "prompt_tokens", "completion_tokens", "finish_reason", "tool_calls", "tool_call_id", "assistant",
          "function", "arguments", "json_schema")
STRUCTURED_MODES = ("json_schema", "json_object", "none")


def custom_provider() -> Provider | None:
    """The server owner's own OpenAI-compatible endpoint, from the environment only."""
    base = os.environ.get("FORGE_LLM_BASE_URL", "").strip().rstrip("/")
    if not base:
        return None
    if not re.match(r"^https?://[^\s/]+", base):
        log.warning("FORGE_LLM_BASE_URL is not an http(s) URL; ignoring it")
        return None
    mode = os.environ.get("FORGE_LLM_STRUCTURED", "json_schema").strip().lower()
    return Provider(
        id="custom", label="This server's model", base_url=base,
        model=os.environ.get("FORGE_LLM_MODEL", "").strip() or "local-model",
        key_re=_GENERIC_KEY, key_hint="key (optional)",
        structured=mode if mode in STRUCTURED_MODES else "json_schema", check_path="/models",
        keys_url="", free_tier="Runs on the endpoint this server's owner set up; nothing is sent to a hosted provider by FORGE.",
        key_optional=True,
    )


def allowed() -> dict[str, Provider]:
    """Every OpenAI-compatible provider this host accepts. FORGE_LLM_PROVIDERS (comma-separated
    ids) may narrow the fixed list; it can never add an address."""
    only = {s.strip().lower() for s in os.environ.get("FORGE_LLM_PROVIDERS", "").split(",") if s.strip()}
    out: dict[str, Provider] = {}
    for pid, p in PROVIDERS.items():
        if only and pid not in only:
            continue
        model = os.environ.get(f"FORGE_{pid.upper()}_MODEL", "").strip()
        out[pid] = replace(p, model=model) if model else p
    c = custom_provider()
    if c and (not only or "custom" in only):
        out["custom"] = c
    return out


def get(pid: str | None) -> Provider | None:
    return allowed().get((pid or "").strip().lower())


def valid_key(p: Provider, key: str | None) -> bool:
    """Shape check only. The key itself is never logged or stored."""
    if not key:
        return p.key_optional
    if any(key.strip() in w for w in _WORDS):
        return False
    return bool(p.key_re.match(key.strip())) if p.key_re else True


def _key_kind_refused(p: Provider, low_body: str) -> str | None:
    """Google has refused some new "AQ." AI Studio keys outside its own SDK with
    ACCESS_TOKEN_TYPE_UNSUPPORTED (reported on discuss.ai.google.dev); say so plainly."""
    if "access_token_type_unsupported" in low_body:
        return (f"{p.label} refused this kind of key on its OpenAI-compatible endpoint, so FORGE can't use it "
                "there; an older-style key (AIza…) or another provider may work.")
    return None


def _key_rejected(status: int, low_body: str) -> bool:
    """401/403, or Google's 400 "API key not valid" (its API answers a bad key with 400)."""
    return status in (401, 403) or (status == 400 and any(
        w in low_body for w in ("api key not valid", "api_key_invalid", "valid api key")))


class Malformed(Exception):
    """The model's reply was not a DesignAction. `raw` is the reply (for the repair turn only)."""

    def __init__(self, reason: str, raw: str = "") -> None:
        super().__init__(reason)
        self.reason, self.raw = reason, raw


def parse_action(text: str) -> ai.DesignAction:
    """A DesignAction from a reply that should be one JSON object (code fences tolerated)."""
    t = (text or "").strip()
    if not t:
        raise Malformed("the reply was empty", t)
    fence = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if fence:
        t = fence.group(1).strip()
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j < i:
        raise Malformed("the reply contained no JSON object", text)
    try:
        data = json.loads(t[i:j + 1])
    except json.JSONDecodeError as e:
        raise Malformed(f"invalid JSON ({e.msg} at character {e.pos})", text) from e
    try:
        return ai.DesignAction.model_validate(data)
    except Exception as e:  # pydantic.ValidationError
        errs = getattr(e, "errors", lambda: [])()
        what = "; ".join(f"{'.'.join(str(x) for x in d.get('loc', ()))}: {d.get('msg', '')}" for d in errs[:4])
        raise Malformed(f"it did not match the schema ({what or 'invalid'})", text) from e


def _format(mode: str, name: str, schema: dict) -> dict | None:
    if mode == "json_schema":
        return {"type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": schema}}
    if mode == "json_object":
        return {"type": "json_object"}
    return None


_JSON_ONLY = ("\n\n# Reply format\nReply with ONE JSON object and nothing else (no prose, no code "
              "fences). It must match this JSON schema exactly, with every listed key present:\n")


class CompatInterpreter:
    """Same contract as ai.LLMInterpreter, over an OpenAI-compatible /chat/completions."""

    transport: httpx.BaseTransport | None = None  # tests put an httpx.MockTransport here
    timeout_s: float = 90.0

    def __init__(self, provider: Provider, api_key: str | None = None) -> None:
        self.provider = provider
        self.model = provider.model
        self._key = api_key.strip() if api_key else None
        self.mode = provider.structured
        self.system = ai.SYSTEM_PROMPT + ai.catalog_text(compact=provider.compact)
        self.schema, self.schema_name = ai.action_schema(), "design_action"
        self.usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0}

    # -- HTTP ----------------------------------------------------------------------------
    def _client(self, timeout: float) -> httpx.Client:
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        if self.provider.id == "openrouter":  # optional attribution headers (no user data)
            headers["X-Title"] = "FORGE"
        return outbound.client(self._key, timeout=httpx.Timeout(timeout, connect=10.0), transport=self.transport,
                               headers=headers)

    def _status_error(self, status: int) -> ai.LLMError:
        name, m = self.provider.label, self.model
        if status in (401, 403):
            return ai.LLMError(f"{name} rejected this key.")
        if status == 404:
            return ai.LLMError(f"{name} has no model {m} for this key.")
        if status == 413:
            return ai.LLMError(f"The request is larger than {name} allows for {m} on this key's tier.")
        if status == 429:
            return ai.LLMError(f"{name}'s rate limit for this key was reached (free tiers allow only a few "
                               "requests a minute and a daily quota); wait a minute and try again.")
        if status >= 500:
            return ai.LLMError(f"{name} had a server error ({status}); try again shortly.")
        return ai.LLMError(f"{name} refused the request ({status}).")

    def _post(self, messages: list[dict]) -> dict:
        """One chat-completions call. Downgrades the output format once per step if the provider
        or model does not support it. Raises LLMError (plain sentence) or Malformed."""
        while True:
            system = self.system + ("" if self.mode == "json_schema" else
                                    _JSON_ONLY + json.dumps(self.schema, separators=(",", ":")))
            body: dict[str, Any] = {"model": self.model, self.provider.max_tokens_field: self.provider.max_tokens,
                                    "messages": [{"role": "system", "content": system}, *messages]}
            fmt = _format(self.mode, self.schema_name, self.schema)
            if fmt:
                body["response_format"] = fmt
                if self.provider.id == "openrouter":  # route only to hosts that honour it
                    body["provider"] = {"require_parameters": True}
            try:
                with self._client(self.timeout_s) as c:
                    r = c.post(f"{self.provider.base_url}/chat/completions", json=body)
            except httpx.TimeoutException as e:
                raise ai.LLMError(f"{self.provider.label} did not answer within {self.timeout_s:g} s.") from e
            except httpx.HTTPError as e:
                raise ai.LLMError(f"Could not reach {self.provider.label} from the FORGE server.") from e
            if r.status_code == 200:
                try:
                    return r.json()
                except ValueError as e:
                    raise ai.LLMError(f"{self.provider.label} sent a reply FORGE could not read.") from e
            low = r.text[:4000].lower()
            kind = _key_kind_refused(self.provider, low)
            if kind:
                raise ai.LLMError(kind)
            if _key_rejected(r.status_code, low):
                raise ai.LLMError(f"{self.provider.label} rejected this key.")
            if r.status_code == 400 and "json_validate_failed" in low:
                # Groq: the model's output failed the provider's own JSON check: a repair turn
                raise Malformed("the provider's JSON check rejected the reply")
            if r.status_code == 400 and self.mode != "none" and any(
                    w in low for w in ("response_format", "json_schema", "json schema", "structured", "schema")):
                nxt = STRUCTURED_MODES[STRUCTURED_MODES.index(self.mode) + 1]
                log.info("%s: output format %s not supported for %s; trying %s",
                         self.provider.id, self.mode, self.model, nxt)
                self.mode = nxt
                continue
            raise self._status_error(r.status_code)

    def _text(self, messages: list[dict]) -> str:
        """One call; the reply's text, which should be JSON for `self.schema`."""
        data = self._post(messages)
        try:
            choice = data["choices"][0]
            msg = choice.get("message") or {}
        except (KeyError, IndexError, TypeError) as e:
            raise ai.LLMError(f"{self.provider.label} sent a reply without a message.") from e
        u = data.get("usage")
        u = u if isinstance(u, dict) else {}
        self.usage["calls"] += 1
        self.usage["input_tokens"] += int(u.get("prompt_tokens") or 0)
        self.usage["output_tokens"] += int(u.get("completion_tokens") or 0)
        if msg.get("refusal") or choice.get("finish_reason") == "content_filter":
            raise ai.LLMError("The AI model declined this request.")
        if choice.get("finish_reason") == "length":
            raise ai.LLMError("The AI response was truncated.")
        text = msg.get("content") or ""
        if isinstance(text, list):  # content parts
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        return text

    def _call(self, messages: list[dict]) -> tuple[ai.DesignAction, str]:
        text = self._text(messages)
        return parse_action(text), text

    # -- the same contract as LLMInterpreter ---------------------------------------------
    def interpret(self, message: str, current: dict | None, history: list[dict],
                  max_repairs: int = 2) -> ai.Interpretation:
        dump = (json.dumps(current, separators=(",", ":")) if self.provider.compact
                else json.dumps(current, indent=1)) if current else ""
        ctx = ("Current design spec (JSON):\n" + dump if current else "There is no current design yet.")
        convo = "\n".join(f"{m['role']}: {m['content']}" for m in history[-8:])
        user = (f"{ctx}\n\nRecent conversation:\n{convo or '(none)'}\n\nNew request:\n{message}")
        messages: list[dict] = [{"role": "user", "content": user}]
        attempts = 0
        while True:
            attempts += 1
            try:
                action, _ = self._call(messages)
            except Malformed as e:
                if attempts > max_repairs:
                    raise ai.LLMError(f"{self.provider.label}'s model returned output FORGE could not "
                                      f"read, {attempts} times ({e.reason}).") from e
                if e.raw:
                    messages.append({"role": "assistant", "content": e.raw[:6000]})
                messages.append({"role": "user", "content": f"FORGE could not read that reply: {e.reason}. "
                                 "Reply with the corrected JSON object only, matching the schema."})
                continue
            spec, errors = ai.apply_action(action, current)
            if not errors or attempts > max_repairs:
                return ai.Interpretation(action, spec if not errors else None, errors, "llm", self.model,
                                         attempts, ai.diff_specs(current, spec) if not errors else [],
                                         provider=self.provider.id)
            messages += [
                {"role": "assistant", "content": action.model_dump_json()},
                {"role": "user", "content": "FORGE validation rejected that spec:\n- " +
                 "\n- ".join(errors) + "\nReturn a corrected action that satisfies every "
                 "constraint (keep the user's stated values where physically possible)."},
            ]

    def repair_after_kernel_error(self, message: str, current: dict | None, failed: dict,
                                  kernel_errors: list[str]) -> ai.Interpretation:
        prompt = (f"Current design spec:\n{json.dumps(current) if current else 'none'}\n\n"
                  f"Request: {message}\n\nYour previous spec:\n{json.dumps(failed)}\n\n"
                  "The CAD kernel failed to build it:\n- " + "\n- ".join(kernel_errors) +
                  "\nReturn a corrected action (smaller fillets/chamfers or adjusted dimensions).")
        try:
            action, _ = self._call([{"role": "user", "content": prompt}])
        except Malformed as e:
            raise ai.LLMError(f"{self.provider.label}'s model returned output FORGE could not read ({e.reason}).") from e
        spec, errors = ai.apply_action(action, current)
        return ai.Interpretation(action, spec if not errors else None, errors, "llm", self.model, 2,
                                 ai.diff_specs(current, spec) if not errors else [], provider=self.provider.id)


def check_key(p: Provider, api_key: str | None) -> dict:
    """Verify a key with a lookup that spends no tokens (the provider's model list, or OpenRouter's
    key endpoint), and say whether the default model is there."""
    it = CompatInterpreter(p, api_key)
    try:
        with it._client(20.0) as c:
            r = c.get(f"{p.base_url}{p.check_path}")
    except httpx.TimeoutException:
        return {"ok": False, "error": f"{p.label} did not answer within 20 s."}
    except httpx.HTTPError:
        return {"ok": False, "error": f"Could not reach {p.label} from the FORGE server."}
    low = r.text[:4000].lower() if r.status_code != 200 else ""
    kind = _key_kind_refused(p, low)
    if kind:
        return {"ok": False, "error": kind}
    if _key_rejected(r.status_code, low):
        return {"ok": False, "error": f"{p.label} rejected this key."}
    if r.status_code == 429:
        return {"ok": False, "error": f"{p.label}'s rate limit for this key was reached; wait a minute and try again."}
    if r.status_code != 200:
        return {"ok": False, "error": f"{p.label} returned an error ({r.status_code})."}
    if p.check_path == "/models":
        try:
            ids = {str(m.get("id", "")) for m in r.json().get("data", [])}
        except (ValueError, AttributeError):
            ids = set()
        if ids and p.model not in ids and f"models/{p.model}" not in ids:
            return {"ok": False, "error": f"The key works, but {p.label} does not list {p.model} for it."}
    return {"ok": True, "model": p.model, "provider": p.id, "label": p.label}
