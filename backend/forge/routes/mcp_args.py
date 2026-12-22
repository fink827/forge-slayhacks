"""What the MCP tool modules (mcp.py, mcp_systems.py) share: refusals, argument checks, rounding and
the address of the app's pages."""
from __future__ import annotations

import os
from typing import Any

from fastapi import Request

from ..engine import DesignError


class Refused(Exception):
    """A refusal that carries more than its reasons: `payload` is the tool's (error) result."""

    def __init__(self, payload: dict):
        super().__init__(payload.get("error", "Refused"))
        self.payload = payload


def _bad(message: str, *reasons: str) -> DesignError:
    return DesignError(message, list(reasons))


def _only(args: dict, allowed: tuple[str, ...]) -> None:
    """The newer tools refuse an argument they don't know, so a misspelt one isn't silently ignored."""
    extra = [k for k in args if k not in allowed]
    if extra:
        raise _bad("Unknown argument(s): " + ", ".join(map(repr, extra)) + ".", "This tool takes: " + ", ".join(allowed) + ".")


def _number(args: dict, key: str, lo: float, hi: float, default: float | None = None) -> float | None:
    v = args.get(key)
    if v is None:
        return default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise _bad(f"`{key}` must be a number from {lo:g} to {hi:g}.")
    return float(v)


def _r(x: Any, n: int = 2) -> Any:
    return round(float(x), n) if isinstance(x, (int, float)) and not isinstance(x, bool) else x


def _public_base(request: Request) -> str:
    """Where the app's pages are served, for links handed to the user."""
    explicit = os.environ.get("FORGE_PUBLIC_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    origins = [o.strip() for o in os.environ.get("FORGE_CORS_ORIGINS", "").split(",") if o.strip()]
    return (origins[0] if origins else "http://localhost:3000").rstrip("/")
