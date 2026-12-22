"""The colour of a made part: which filament it is printed in. A short palette, chosen to read on the page's dark background.

A part with no colour is shown in the colour of its material, as before. Only a printed part has one: a bought part comes as it comes,
and a machined metal part is bare metal. The colour changes nothing that is built, measured or checked."""
from __future__ import annotations

from typing import Any

from ..materials import MATERIALS

PALETTE: dict[str, str] = {
    "orange": "#f28a2e", "red": "#e0454b", "yellow": "#f2c53d", "green": "#3fb866", "blue": "#3d7de8",
    "purple": "#8b63e6", "pink": "#f27fb3", "white": "#f5f5f1", "grey": "#9aa1ab", "black": "#33363c",
}
DEFAULT = "the material's own colour"


def printed(material: str | None) -> bool:
    """Is a part of this material printed (so that it can be had in a colour)?"""
    return bool(material) and str(MATERIALS.get(material, {}).get("process", "")).startswith("FDM")


def hex_of(part: Any, fallback: str) -> str:
    """The colour a made part is drawn in: its chosen filament, else `fallback` (its material's colour)."""
    name = getattr(part, "color", None)
    return PALETTE.get(name, fallback) if name else fallback


def listed() -> str:
    return ", ".join(PALETTE)


def of(built: Any, placed: Any) -> str | None:
    """The chosen colour of a placed part of a build, by name; None for a part with none, and for a tyre (a part's extra solid)."""
    spec = built.resolved.spec.part(placed.id)
    return spec.color if spec is not None and placed.kind == "made" and not placed.bought else None


def text(material_name: str, color: str | None) -> str:
    """"PLA", or "PLA, green"."""
    return f"{material_name}, {color}" if color else material_name
