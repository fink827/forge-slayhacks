"""Purchased hardware as data.

Every item names the document its numbers come from (`source`). A dimension that the source
doesn't fix (a stepper's body length differs by model) is an option the user sets, never a
property. Geometry is a mounting envelope: the surfaces other parts touch, not the real part.
Nothing here is estimated; an item without a source doesn't go in.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from ...templates.base import Component, Param
from ..frames import Interface


@dataclass(frozen=True)
class Item:
    id: str
    name: str
    category: str
    source: str
    props: dict[str, Any]                 # fixed by the source; other parts may read them
    build: Callable[[dict[str, Any]], list[Component]]
    interfaces: Callable[[dict[str, Any]], list[Interface]]
    options: tuple[Param, ...] = ()       # not fixed by the source: set per part
    note: str = ""
    # a motor's pull-out torque once it turns, from its maker: {"points": ((rev/min, N·cm), …), "conditions", "source"}
    torque_curve: dict[str, Any] | None = None

    def resolve(self, values: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        errors: list[str] = []
        out = dict(self.props)
        opts = {o.name: o for o in self.options}
        out.update({n: o.default for n, o in opts.items()})
        for k, v in (values or {}).items():
            if k in self.props:
                errors.append(f"{k} of {self.name} is fixed ({self.props[k]}): it comes from {self.source}.")
            elif k not in opts:
                errors.append(f"Unknown option '{k}' for {self.name}")
            else:
                try:
                    out[k] = opts[k].coerce(v)
                except ValueError as e:
                    errors.append(str(e))
        return out, errors

    def to_json(self) -> dict:
        return {"id": self.id, "name": self.name, "category": self.category, "source": self.source,
                "props": dict(self.props), "options": [o.to_json() for o in self.options], "note": self.note}


def _load() -> dict[str, Item]:
    from . import bearings, motors

    items = [*motors.ITEMS, *bearings.ITEMS]
    out = {i.id: i for i in items}
    assert len(out) == len(items), "duplicate library id"
    return out


LIBRARY: dict[str, Item] = _load()
