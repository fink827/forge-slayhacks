"""A built system's solids as one small file, for a page that only draws them: the front page's example machines (made once by
scripts/home_machines.py) and a visitor's own machine while FORGE is still checking it (`tell`). Nothing is measured from it."""
from __future__ import annotations

import base64
import gzip
import json
import logging
import struct
from typing import Any, Callable

import numpy as np

from .. import engine
from ..materials import get_material
from . import paint

log = logging.getLogger(__name__)
Say = Callable[[dict], None]


def b64(text: str, kind: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(text), dtype=kind)


def pack(build: dict[str, Any], places: dict[str, np.ndarray]) -> bytes:
    """The build's solids as one file."""
    blob = bytearray()

    def put(a: np.ndarray) -> list[int]:
        at = len(blob)
        blob.extend(a.tobytes())
        blob.extend(b"\0" * (-len(blob) % 4))
        return [at, a.size]

    shapes: list[dict[str, Any]] = []
    seen: dict[bytes, int] = {}
    parts = []
    for c in build["components"]:
        T = places[c["part"]]
        back = np.linalg.inv(T)
        local = [b64(c["mesh"][k], "<f4").reshape(-1, 3).astype(float) @ back[:3, :3].T + back[:3, 3] for k in ("positions", "edges")]
        tri = b64(c["mesh"]["indices"], "<u4")
        key = (np.round(local[0], 2) + 0.0).astype("<f4").tobytes() + tri.tobytes()
        if key not in seen:
            both = np.vstack(local)
            lo, step = both.min(axis=0), np.maximum(np.ptp(both, axis=0), 1e-6) / 65535
            p, e = (np.round((x - lo) / step).clip(0, 65535).astype("<u2") for x in local)
            assert len(p) < 65536
            seen[key] = len(shapes)
            shapes.append({"lo": lo.round(5).tolist(), "step": step.tolist(), "p": put(p), "i": put(tri.astype("<u2")), "e": put(e)})
        parts.append({"name": c["name"], "part": c["part"], "kind": c["kind"], "material": c["material"], "color": c["color"],
                      "shape": seen[key], "at": T[:3].round(6).flatten().tolist()} | ({"painted": True} if c.get("painted") else {}))
    head = json.dumps({"bbox": build["bbox"], "motion": build.get("motion"), "explode": [x | {"direction": np.round(x["direction"], 4).tolist(), "distance": round(x["distance"], 2)}
                                                         for x in build["explode"]],
                       "shapes": shapes, "parts": parts}, separators=(",", ":")).encode()
    head += b" " * (-(len(head)) % 4)
    return struct.pack("<I", len(head)) + head + bytes(blob)


def _turning(spec) -> list[str]:
    """The made parts the duty names as the ones that turn. Only their colour depends on it: whether they can turn is for the checks."""
    d = spec.duty
    if d is None or d.kind == "arm":
        return []
    return ([x.wheel for x in d.drives] if d.kind == "wheeled_base" else [d.pinion, d.gear, *([d.output] if d.output else [])]
            if d.kind == "gear_drive" else [d.drive_gear, d.driven_gear, d.finger_a, d.finger_b])


def early(spec, parts: dict) -> bytes:
    """The file, from parts that are placed and cut but not yet checked. It is meshed from copies: a solid that has been meshed
    reports a slightly larger box, and no check may depend on whether somebody was watching."""
    import cadquery as cq
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy

    copies = {c.name: cq.Shape.cast(BRepBuilderAPI_Copy(c.shape.wrapped, True, False).Shape()) for p in parts.values() for c in p.world}
    boxes = {n: s.BoundingBox() for n, s in copies.items()}
    lo = np.min([[b.xmin, b.ymin, b.zmin] for b in boxes.values()], axis=0)
    hi = np.max([[b.xmax, b.ymax, b.zmax] for b in boxes.values()], axis=0)
    mid, span = (lo + hi) / 2, float(np.linalg.norm(hi - lo))
    turning = set(_turning(spec))
    comps, explode, moving = [], [], []
    for p in parts.values():
        for k, c in enumerate(p.world):
            mesh = engine.tessellate(copies[c.name], span, None, c.name, c.mesh_scale)
            own = spec.part(p.id) if k == 0 and p.kind == "made" else None
            comps.append({"name": c.name, "part": p.id, "kind": p.kind, "material": c.material,
                          "color": "#8a8f98" if c.reference else paint.hex_of(own, get_material(c.material or "pla")["color"]),
                          "mesh": mesh} | ({"painted": True} if own and own.color and not c.reference else {}))
            b, screw = boxes[c.name], p.id.startswith("screw_")
            v = np.array([b.center.x, b.center.y, b.center.z]) - mid
            far = float(np.linalg.norm(v))
            way = p.transform[:3, 2] if screw else v / far if far > 1e-9 else np.array([0.0, 0.0, 1.0])
            explode.append({"component": c.name, "direction": way.tolist(), "distance": 0.7 * far + (0.15 * span if screw else 0.0)})
            if p.id in turning:
                moving.append(c.name)
    return pack({"components": comps, "explode": explode, "bbox": {"min": lo.tolist(), "max": hi.tolist(), "size": (hi - lo).tolist()},
                 "motion": {"kind": "turn", "unit_per_s": 0, "open": None, "close": None, "ground": None, "object": None,
                            "groups": [{"components": moving, "origin": [0, 0, 0], "axis": [0, 0, 1], "per_unit": 0, "mesh": None}]}},
                {p.id: p.transform for p in parts.values()})


def tell(say: Say | None, spec, parts: dict) -> None:
    """Send the solids to whoever is watching the build. An extra: whatever goes wrong here, the build goes on."""
    if say is None:
        return
    try:
        say({"type": "solids", "parts": len(parts), "file": base64.b64encode(gzip.compress(early(spec, parts), 6, mtime=0)).decode()})
    except Exception as e:  # noqa: BLE001
        log.warning("The solids could not be shown early: %s", type(e).__name__)


def told(say: Say | None, checks: list[dict]) -> None:
    """Send checks whose result is final."""
    for c in checks if say else ():
        say({"type": "check", "id": c["id"], "title": c["title"], "status": c["status"], "text": (c.get("plain") or c["detail"])[:300]})
