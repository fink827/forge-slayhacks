"""Interface frames and rigid transforms (4×4 matrices, millimetres)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass(frozen=True)
class Interface:
    """A named place on a part where another part attaches: a frame plus what is there.

    kind:   "shaft" (a cylinder that goes into something), "bore" (a hole something goes into),
            "hole" (a screw hole), "face" (a flat surface another part sits against)
    origin: a point of the frame, in the part's own coordinates
    z:      shaft/bore/hole: the axis; face: the outward normal
    x:      a direction across z that fixes rotation about it
    diameter, length: of the shaft, bore or hole, where there is one
    component: which of the part's solids it is on (None: the first)
    probe:  face only: (x, y) in the frame of a point where the surface really is (the origin of
            a motor's mounting face is on its axis, inside the pilot boss); used by the checks
    """
    name: str
    kind: str
    origin: tuple[float, float, float]
    z: tuple[float, float, float] = (0.0, 0.0, 1.0)
    x: tuple[float, float, float] = (1.0, 0.0, 0.0)
    diameter: float | None = None
    length: float | None = None
    component: str | None = None
    probe: tuple[float, float] = (0.0, 0.0)
    note: str = ""
    meta: dict[str, Any] = field(default_factory=dict, compare=False)

    def matrix(self) -> np.ndarray:
        z = _unit(self.z)
        x = np.array(self.x, dtype=float)
        x = x - (x @ z) * z
        if np.linalg.norm(x) < 1e-9:
            raise ValueError(f"interface {self.name}: x is parallel to z")
        x = _unit(x)
        m = np.eye(4)
        m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = x, np.cross(z, x), z, self.origin
        return m

    def to_json(self) -> dict:
        return {"name": self.name, "kind": self.kind, "origin": list(self.origin), "z": list(self.z),
                "x": list(self.x), "diameter": self.diameter, "length": self.length,
                "component": self.component, "note": self.note}


def _unit(v) -> np.ndarray:
    v = np.array(v, dtype=float)
    n = np.linalg.norm(v)
    if n < 1e-12:
        raise ValueError("zero-length direction")
    return v / n


def rot_z(deg: float) -> np.ndarray:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    m = np.eye(4)
    m[0, 0], m[0, 1], m[1, 0], m[1, 1] = c, -s, s, c
    return m


def trans(x: float, y: float, z: float) -> np.ndarray:
    m = np.eye(4)
    m[:3, 3] = (x, y, z)
    return m


FLIP = np.diag([1.0, -1.0, -1.0, 1.0])  # half a turn about x: z points the other way


def inverse(m: np.ndarray) -> np.ndarray:
    r, t = m[:3, :3], m[:3, 3]
    out = np.eye(4)
    out[:3, :3] = r.T
    out[:3, 3] = -r.T @ t
    return out


def mate_transform(fa: np.ndarray, fb: np.ndarray, kind: str, offset: float, angle: float,
                   dx: float = 0.0, dy: float = 0.0) -> np.ndarray:
    """Where part B goes, in the coordinates fa is given in, so that its frame fb (in B's own
    coordinates) lands on fa: turned `angle` about fa's z and moved `offset` along it. "align"
    keeps the two z directions the same (a shaft in a bore); "against" opposes them (two faces).
    `dx`, `dy` slide it across fa's own x and y first."""
    m = fa @ trans(dx, dy, offset) @ rot_z(angle)
    if kind == "against":
        m = m @ FLIP
    return m @ inverse(fb)


def frame_error(fa: np.ndarray, fb: np.ndarray, kind: str, offset: float, angle: float,
                dx: float = 0.0, dy: float = 0.0) -> dict:
    """How far two placed frames are from what a mate asks: origin distance (mm), angle between
    the z directions and the turn about z (degrees)."""
    want = fa @ trans(dx, dy, offset) @ rot_z(angle)
    if kind == "against":
        want = want @ FLIP
    d = float(np.linalg.norm(want[:3, 3] - fb[:3, 3]))
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, float(want[:3, 2] @ fb[:3, 2])))))
    twist = math.degrees(math.acos(max(-1.0, min(1.0, float(want[:3, 0] @ fb[:3, 0])))))
    return {"origin_mm": d, "tilt_deg": tilt, "twist_deg": twist}


def location(m: np.ndarray):
    """A 4×4 rigid transform as a CadQuery Location."""
    import cadquery as cq
    from OCP.gp import gp_Trsf

    t = gp_Trsf()
    t.SetValues(*[float(v) for v in m[:3, :].reshape(-1)])
    return cq.Location(t)
