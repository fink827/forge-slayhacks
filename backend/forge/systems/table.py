"""A whole machine as one file that a phone stands on a real table: at its true size, in the page's colours, running.

`table_view` is the worker's job. It builds the machine, takes the mesh of every solid as the page shows it, and writes

  - a USDZ file for AR Quick Look (iPhone, iPad, Mac): one mesh per solid, in millimetres under one scale to metres, Y up,
    the lowest point on the ground plane and the middle of the footprint on the origin;
  - a GLB file with the same solids and the same motion for Scene Viewer (Android);
  - a still picture of it for the page that offers the two.

What moves is motion.py's plan, the one the page runs: the same groups, about the same lines, at the same ratios. Nothing
else moves. A machine the page stops, because two parts would meet or because its motion could not be worked out, stands
still here too, and `still` says why. The file plays in a loop, so every motion ends exactly where it began:

  - a base drives to and fro on the table, and its wheels roll with it: the way is a sine of the time, so it has no jump;
  - gears turn until every shaft has made whole turns. Where that takes longer than `LONGEST_S`, they turn one way and back,
    which keeps the teeth in mesh at every moment; speeds are never bent to make a loop fit;
  - a gripper opens and closes, from open to the object its duty gives.

The speeds are chosen to be watched, and `says` names the real one next to them when the design has one.

Both files are read back (`read`, `read_glb`) and compared with what the CAD kernel measured and with motion.py's own
positions (`verify`). A file that differs is refused by the route, not sent. Deterministic geometry code: no AI.
"""
from __future__ import annotations

import json
import logging
import math
import re
import struct
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

import numpy as np

from .. import engine, usdz
from ..materials import get_material
from . import paint
from .gripper import moved

log = logging.getLogger("forge.systems")

ORANGE = "#f0692d"     # frontend/src/lib/stage.ts MOVES: made parts that move
BOUGHT = "#8a8f98"     # view.py: the solids of bought parts
FPS = 24
WATCH_DEG_S = 90.0     # the fastest gear or shaft, to be watched
FASTEST_DEG_S = 540.0  # frontend/src/lib/runClock.ts FASTEST: past this a part blurs into steps
DRIVE_MM_S = 80.0      # the most a base drives at on the table
DRIVE_MM = (80.0, 300.0)   # the shortest and the longest way it drives
STEP_DEG = 10.0        # between two positions written to the file
LONGEST_S = 240.0      # an exact loop longer than this is replaced by one way and back
BACK_S = 24.0
MIME_GLB = "model/gltf-binary"
PLACE_TOL = 0.02       # mm: a moving point read back against motion.py's
GROUND_TOL = 2e-3      # mm


# ------------------------------------------------------------------------------------------------ the motion, as a film
@dataclass
class Film:
    """The motion as it stands in the file. `values`: motion.py's value at each of `frames` (FPS a second); the first
    and the last are the same position."""
    kind: str                                  # drives | turns | swings
    frames: np.ndarray
    values: np.ndarray
    groups: list[dict]                         # motion.py's, with `components`, `origin`, `axis`, `per_unit`
    path: np.ndarray | None = None             # mm, CAD axes: how far the whole machine has gone at each frame
    says: str = ""
    closes: str = "whole turns"                # why the end is the beginning

    @property
    def seconds(self) -> float:
        return float(self.frames[-1]) / FPS

    def degrees(self, k: int) -> np.ndarray:
        return self.values * self.groups[k]["per_unit"]


def _frames(seconds: float, every: int = 1) -> np.ndarray:
    n = max(1, round(seconds * FPS / every))
    return np.arange(n + 1) * every


def loop_turns(rates: list[float]) -> int | None:
    """How many turns the fastest of these shafts makes until all of them have made whole turns; None when their ratios are
    not ones of whole numbers of teeth."""
    top = max(abs(r) for r in rates)
    n = 1
    for r in rates:
        f = Fraction(abs(r) / top).limit_denominator(5000)
        if abs(float(f) - abs(r) / top) > 1e-9:
            return None
        n = math.lcm(n, f.denominator)
    return n


def _ease(x: np.ndarray) -> np.ndarray:
    return (1 - np.cos(np.pi * np.clip(x, 0, 1))) / 2


def film(m: dict, size: list[float]) -> Film:
    """The motion `m` of motion.plan as a loop. `size`: of the machine, mm."""
    if m["kind"] == "swing":
        return _swing(m)
    g = m.get("ground")
    if g and abs(g["up"][2] - 1) < 1e-6 and g["mm_per_unit"]:
        return _drive(m, g, size)
    return _turn(m)


def _drive(m: dict, g: dict, size: list[float]) -> Film:
    ahead = -np.array(g["direction"], float)              # the ground goes back, so the machine goes ahead
    way = float(np.clip(1.2 * abs(ahead[:2]) @ np.array(size[:2]), *DRIVE_MM))
    top = max(abs(x["per_unit"]) for x in m["groups"]) / g["mm_per_unit"]            # degrees for a millimetre
    most = min(DRIVE_MM_S, m["speed_m_s"] * 1000, FASTEST_DEG_S / top)
    frames = _frames(math.pi * way / most)
    s = way / 2 * np.sin(2 * np.pi * frames / frames[-1])
    s[0] = s[-1] = 0.0
    real = f"{m['speed_m_s']:g} m/s"
    says = (f"It drives {way / 10:.0f} cm to and fro, " + (f"at most at {most / 1000:.2g} m/s here. It is designed for {real}."
            if most < m["speed_m_s"] * 1000 - 1e-9 else f"at most at the {real} it is designed for."))
    return Film("drives", frames, s / g["mm_per_unit"], m["groups"], s[:, None] * ahead[None, :], says, "there and back")


def _turn(m: dict) -> Film:
    rates = [x["per_unit"] for x in m["groups"]]
    top = max(abs(r) for r in rates)
    n = loop_turns(rates)
    every = max(1, int(STEP_DEG / (WATCH_DEG_S / FPS)))
    if n is not None and n * 360 / WATCH_DEG_S <= LONGEST_S:
        frames = _frames(n * 360 / WATCH_DEG_S, every)
        v, closes = 360.0 * n / top * frames / frames[-1], "whole turns"
    else:
        frames = _frames(BACK_S)
        v, closes = WATCH_DEG_S * BACK_S / math.pi / top * _ease(2 * frames / frames[-1]), "there and back"
        half = frames > frames[-1] / 2
        v[half] = v[::-1][half]
    of = abs(next((r for r, x in zip(rates, m["groups"]) if x["part"] == m["of"] or x["motor"] == m["of"]), top))
    speed = WATCH_DEG_S * of / top / 6
    real = next((s["rpm"] for s in m["speeds"] if s["rpm"] and s["label"] == m["of_label"]), None)
    says = (f"{m['of_label']} turns at {speed:.3g} rev/min here, " + (f"not at its own {real:.3g} rev/min." if real else
            "slow enough to follow. The design gives no speed."))
    if closes != "whole turns":
        says = says[:-1] + ", and it turns one way and back."
    return Film("turns", frames, v, m["groups"], None, says, closes)


def _swing(m: dict) -> Film:
    open_, shut = float(m["open"]), float(m["close"])
    legs = [(0.7, open_, open_), (2.4, open_, shut), (1.5, shut, shut), (1.9, shut, open_)]
    frames = _frames(sum(t for t, _, _ in legs))
    at, v, t0 = frames / FPS, np.full(len(frames), open_), 0.0
    for t, a, b in legs:
        here = (at >= t0) & (at <= t0 + t)
        v[here] = a + (b - a) * _ease((at[here] - t0) / t)
        t0 += t
    v[0] = v[-1] = open_
    return Film("swings", frames, v, m["groups"], None, "It opens and closes slowly here. The design gives no closing speed.", "open again")


def allowed(got: dict, check: dict | None) -> tuple[dict | None, str | None]:
    """(the motion to show, why there is none): `got` from motion.plan, `check` what motion.check found on the solids. The page
    stops a machine where two parts meet, so it is not shown running here."""
    if not got["motion"]:
        return None, got["reason"]
    if check is None:
        return None, "Whether its parts meet when it runs was not checked."
    if check["status"] == "collision":
        return None, "Two of its parts would meet if it ran: " + check["headline"]
    return got["motion"], None


# ------------------------------------------------------------------------------------------------ the solids
@dataclass
class Solid:
    name: str
    color: str
    bought: bool
    P: np.ndarray                              # mm, CAD axes
    I: np.ndarray
    group: int | None = None                   # which of the film's groups it goes round with
    expected: dict = field(default_factory=dict)


def solids(built, groups: list[dict], moving: set[str]) -> tuple[list[Solid], float]:
    """(every solid with the mesh the page shows and the kernel's own figures, the largest mesh tolerance). `moving`: the
    solids the page draws as moving."""
    diag = float(np.linalg.norm(np.array(built.bbox["size"])))        # as view.view
    of = {n: k for k, g in enumerate(groups) for n in g["components"]}
    out, tol = [], 0.0
    for p in built.parts.values():
        for k, c in enumerate(p.world):
            m = engine.tessellate(c.shape, diag, None, c.name, c.mesh_scale)
            bb = engine.exact_bbox(c.shape)
            t = max(diag * 0.0006, 0.005) * c.mesh_scale
            tol = max(tol, t)
            own = built.resolved.spec.part(p.id) if k == 0 and p.kind == "made" else None
            color = BOUGHT if c.reference else paint.hex_of(own, get_material(c.material or "pla")["color"])
            # the orange that marks what moves gives way to a colour the visitor chose
            out.append(Solid(c.name, ORANGE if p.kind != "purchased" and c.name in moving and not (own and own.color) else color, p.kind == "purchased",
                             np.asarray(m["_P"], np.float64), np.asarray(m["_I"], np.int64), of.get(c.name), {
                                 "volume_mm3": engine.volume(c.shape, c.adaptive_volume), "area_mm2": c.shape.Area(), "tol_mm": t,
                                 "bbox_min": [bb.xmin, bb.ymin, bb.zmin], "bbox_max": [bb.xmax, bb.ymax, bb.zmax]}))
    return out, tol


def _look(s: Solid) -> tuple[str, bool]:
    return s.color, s.bought


def _surface(look: tuple[str, bool]) -> tuple[float, float]:
    """(metallic, roughness), as SystemViewport.tsx draws the two kinds of part."""
    return (0.6, 0.4) if look[1] else (0.05, 0.62)


def _up(v: np.ndarray) -> np.ndarray:
    """CAD axes (Z up) → the file's (Y up), unit kept."""
    v = np.atleast_2d(np.asarray(v, np.float64))
    return np.stack([v[:, 0], v[:, 2], -v[:, 1]], axis=1)


def _quats(axis: np.ndarray, degrees: np.ndarray) -> np.ndarray:
    """(n, 4) w, x, y, z about `axis` (file axes). Not wrapped at a full turn, so that neighbours never differ in sign."""
    h = np.radians(degrees) / 2
    return np.concatenate([np.cos(h)[:, None], np.sin(h)[:, None] * axis[None, :]], axis=1)


def lowest(parts: list[Solid], f: Film | None) -> float:
    """The lowest height (mm, CAD z) any solid reaches at any moment of the film."""
    low = min(float(s.P[:, 2].min()) for s in parts)
    if f is None:
        return low
    for k, g in enumerate(f.groups):
        P = [s.P for s in parts if s.group == k]
        if not P:
            continue
        P = np.unique(np.round(np.concatenate(P), 3), axis=0)
        deg = f.degrees(k)
        span = deg.max() - deg.min()
        at = np.arange(0, 360, 3.0) if span >= 360 else np.linspace(deg.min(), deg.max(), max(2, int(span / 3) + 2))
        for d in at:
            m = moved(g, d / g["per_unit"])
            low = min(low, float((P @ m[2, :3]).min() + m[2, 3]))
    return low


def placement(parts: list[Solid], f: Film | None) -> np.ndarray:
    """What is added (mm, CAD axes) to put the middle of the footprint on the origin and the lowest point at height 0."""
    lo, hi = np.min([s.P.min(axis=0) for s in parts], axis=0), np.max([s.P.max(axis=0) for s in parts], axis=0)
    return np.array([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lowest(parts, f)])


def facing(parts: list[Solid], f: Film | None) -> int:
    """Degrees about the vertical that bring the side where the moving solids reach out furthest towards the person: a phone
    stands a model with its front (the file's +Z, the CAD model's -y) to the viewer. 0 where they reach out nowhere or alike."""
    mine, rest = [s.P for s in parts if f and s.group is not None], [s.P for s in parts if s.group is None]
    if not mine or not rest:
        return 0
    lo, hi = np.min([P.min(axis=0) for P in rest], axis=0), np.max([P.max(axis=0) for P in rest], axis=0)
    a, b = np.min([P.min(axis=0) for P in mine], axis=0), np.max([P.max(axis=0) for P in mine], axis=0)
    out = {0: lo[1] - a[1], 180: b[1] - hi[1], 270: b[0] - hi[0], 90: lo[0] - a[0]}
    best = max(out, key=out.get)
    return best if out[best] > max(0.0, out[0]) + 0.5 else 0


# ------------------------------------------------------------------------------------------------ USDZ
def _rows(a: np.ndarray, form: str) -> str:
    one = "(" + ", ".join([form] * a.shape[1]) + ")"
    return ", ".join([one] * len(a)) % tuple(a.ravel().tolist())


def _samples(frames: np.ndarray, rows: np.ndarray, form: str) -> str:
    one = "%d: (" + ", ".join([form] * rows.shape[1]) + ")"
    flat = [x for f, r in zip(frames.tolist(), rows.tolist()) for x in (f, *r)]
    return "{ " + ", ".join([one] * len(rows)) % tuple(flat) + " }"


def usda(name: str, parts: list[Solid], f: Film | None) -> str:
    """The USD layer as text. Under Root (millimetres to metres, and the place on the table) stands Machine, which drives; in it
    Still, and one Turn for each group that goes round: its solids are written from a point on their axis, so that a player
    which fills in between two positions turns them about that axis and moves them nowhere."""
    put = _up(placement(parts, f))[0] / usdz.MM_PER_M
    looks = list(dict.fromkeys(_look(s) for s in parts))
    out = ['#usda 1.0', '(', '    customLayerData = {', '        string creator = "FORGE"', f'        string design = {usdz._quote(name)}',
           '        string sourceUnits = "millimetres, Z up"', '    }', '    defaultPrim = "Root"']
    if f:
        out += [f'    endTimeCode = {int(f.frames[-1])}', f'    framesPerSecond = {FPS}']
    out += ['    metersPerUnit = 1'] + (['    startTimeCode = 0', f'    timeCodesPerSecond = {FPS}'] if f else []) + [
        '    upAxis = "Y"', ')', '', 'def Xform "Root" (', '    kind = "component"', ')', '{',
        '    double3 xformOp:translate = (%.8f, %.8f, %.8f)' % tuple(put + 0.0),
        '    float3 xformOp:scale = (0.001, 0.001, 0.001)',
        f'    float xformOp:rotateY = {facing(parts, f)}',
        '    uniform token[] xformOpOrder = ["xformOp:rotateY", "xformOp:translate", "xformOp:scale"]', '', '    def Xform "Machine"', '    {']
    if f and f.path is not None:
        out += ['        double3 xformOp:translate:drive.timeSamples = ' + _samples(f.frames, _up(f.path), "%.4f"),
                '        uniform token[] xformOpOrder = ["xformOp:translate:drive"]', '']

    def mesh(s: Solid, i: int, at: list[float]) -> list[str]:
        P = _up(s.P - np.asarray(at))
        lo, hi = P.min(axis=0), P.max(axis=0)
        return [f'            def Mesh "{usdz._ident(s.name, i)}" (', '                prepend apiSchemas = ["MaterialBindingAPI"]',
                '                customData = {', f'                    string forgeName = {usdz._quote(s.name)}', '                }',
                '            )', '            {',
                '                float3[] extent = [' + _rows(np.array([lo, hi]), "%.3f") + ']',
                '                int[] faceVertexCounts = [' + ", ".join(["3"] * len(s.I)) + ']',
                '                int[] faceVertexIndices = [' + ", ".join(map(str, s.I.ravel().tolist())) + ']',
                '                normal3f[] normals = [' + _rows(usdz.vertex_normals(P, s.I), "%.3f") + '] (',
                '                    interpolation = "vertex"', '                )',
                '                point3f[] points = [' + _rows(P, "%.3f") + ']',
                '                uniform token subdivisionScheme = "none"',
                f'                rel material:binding = </Root/Materials/M{looks.index(_look(s))}>', '            }', '']

    numbered = list(enumerate(parts))
    for k in [None, *range(len(f.groups) if f else 0)]:
        here = [(i, s) for i, s in numbered if (s.group if f else None) == k]
        if not here:
            continue
        out += [f'        def Xform "{"Still" if k is None else f"Turn{k}"}"', '        {']
        if k is not None:
            g = f.groups[k]
            o, axis = _up(g["origin"])[0], _up(g["axis"])[0]
            out += ['            double3 xformOp:translate:at = (%.6f, %.6f, %.6f)' % tuple(o),
                    '            quatf xformOp:orient:turn.timeSamples = ' + _samples(f.frames, _quats(axis / np.linalg.norm(axis), f.degrees(k)), "%.7f"),
                    '            uniform token[] xformOpOrder = ["xformOp:translate:at", "xformOp:orient:turn"]', '']
        for i, s in here:
            out += mesh(s, i, f.groups[k]["origin"] if k is not None else [0.0, 0.0, 0.0])
        out += ['        }', '']
    out += ['    }', '', '    def Scope "Materials"', '    {']
    for n, look in enumerate(looks):
        (r, g_, b), (metal, rough) = usdz._linear(look[0]), _surface(look)
        out += [f'        def Material "M{n}"', '        {', f'            token outputs:surface.connect = </Root/Materials/M{n}/Shader.outputs:surface>',
                '', '            def Shader "Shader"', '            {', '                uniform token info:id = "UsdPreviewSurface"',
                f'                color3f inputs:diffuseColor = ({r:.5f}, {g_:.5f}, {b:.5f})', f'                float inputs:metallic = {metal:g}',
                f'                float inputs:roughness = {rough:g}', '                token outputs:surface', '            }', '        }', '']
    return "\n".join(out + ['    }', '}', ''])


_TUPLES = str.maketrans("(),", "   ")


def _array(text: str, name: str, width: int, dtype=np.float64) -> np.ndarray:
    m = re.search(r"%s = \[(.*?)\]" % re.escape(name), text, re.S)
    got = np.array(m.group(1).translate(_TUPLES).split() if m else [], dtype=dtype)
    return got.reshape(-1, width) if width > 1 else got


def _timed(text: str, name: str, width: int) -> tuple[np.ndarray, np.ndarray] | None:
    m = re.search(r"%s\.timeSamples = \{(.*?)\}" % re.escape(name), text, re.S)
    if not m:
        return None
    a = np.array(m.group(1).replace(":", " ").translate(_TUPLES).split(), np.float64).reshape(-1, width + 1)
    return a[:, 0], a[:, 1:]


def _vector(text: str, name: str) -> np.ndarray | None:
    m = re.search(r"%s = \(([^)]*)\)" % re.escape(name), text)
    return np.array([float(x) for x in m.group(1).split(",")]) if m else None


def read(data: bytes) -> dict:
    """What a USDZ file of `usda` says, from its bytes only: lengths in millimetres along the CAD axes, times in frames."""
    lay = usdz.layout(data)
    e = lay["entries"][0] if lay["entries"] else None
    text = data[e["data_offset"]:e["data_offset"] + e["bytes"]].decode("utf-8", errors="replace") if e and e["stored"] else ""
    head = text[:text.find("\ndef ")]

    def number(key: str) -> float | None:
        m = re.search(r"\b%s = ([-\d.eE+]+)" % key, head)
        return float(m.group(1)) if m else None

    up = re.search(r'\bupAxis = "(\w)"', head)
    scale = _vector(text, "float3 xformOp:scale")
    mm = (number("metersPerUnit") or 0.0) * (float(scale[0]) if scale is not None and len(set(scale)) == 1 else 0.0) * usdz.MM_PER_M

    def back(v: np.ndarray, k: float = mm) -> np.ndarray:
        v = np.atleast_2d(v)
        return np.stack([v[:, 0], -v[:, 2], v[:, 1]], axis=1) * k

    put = _vector(text, "double3 xformOp:translate")
    face = re.search(r"float xformOp:rotateY = ([-\d.]+)", text) if '["xformOp:rotateY", "xformOp:translate", "xformOp:scale"]' in text else None
    drive = _timed(text, "xformOp:translate:drive", 3)
    materials = {}
    for m in re.finditer(r'def Material "(M\d+)"(.*?)\n {8}\}', text, re.S):
        materials[m.group(1)] = {"color": _vector(m.group(2), "color3f inputs:diffuseColor"),
                                 "metallic": float(re.search(r"inputs:metallic = ([\d.]+)", m.group(2)).group(1)),
                                 "roughness": float(re.search(r"inputs:roughness = ([\d.]+)", m.group(2)).group(1))}
    groups = []
    for g in re.finditer(r'\n {8}def Xform "(\w+)"\n {8}\{(.*?)\n {8}\}', text, re.S):
        body, turns = g.group(2), None
        at, q = _vector(body, "double3 xformOp:translate:at"), _timed(body, "xformOp:orient:turn", 4)
        if at is not None and q is not None and '["xformOp:translate:at", "xformOp:orient:turn"]' in body:
            turns = {"origin": back(at)[0], "frames": q[0], "q": np.concatenate([q[1][:, :1], back(q[1][:, 1:], 1.0)], axis=1)}
        meshes = []
        for m in re.finditer(r'\n {12}def Mesh "([^"]+)"(.*?)\n {12}\}(?=\n)', body, re.S):
            t = m.group(2)
            name = re.search(r'string forgeName = "((?:[^"\\]|\\.)*)"', t)
            bound = re.search(r"material:binding = </Root/Materials/(M\d+)>", t)
            counts = _array(t, "faceVertexCounts", 1, np.int64)
            meshes.append({"name": name.group(1).replace('\\"', '"').replace("\\\\", "\\") if name else m.group(1),
                           "P": back(_array(t, "points", 3)) + (turns["origin"] if turns else 0.0), "I": _array(t, "faceVertexIndices", 3, np.int64),
                           "normals": len(_array(t, "normals", 3)), "triangles_only": bool((counts == 3).all()), "faces": len(counts),
                           "flat": 'subdivisionScheme = "none"' in t, "look": materials.get(bound.group(1)) if bound else None})
        groups.append({"prim": g.group(1), "turns": turns, "meshes": meshes})
    return {"layout": lay, "header": text.startswith("#usda 1.0"), "up_axis": up.group(1) if up else None, "mm_per_unit": mm,
            "fps": number("timeCodesPerSecond"), "start": number("startTimeCode"), "end": number("endTimeCode"),
            "put": back(put, usdz.MM_PER_M)[0] if put is not None else np.zeros(3), "faces": float(face.group(1)) if face else None,
            "drive": (drive[0], back(drive[1])) if drive else None, "groups": groups}


# ------------------------------------------------------------------------------------------------ GLB (glTF 2.0)
def glb(name: str, parts: list[Solid], f: Film | None) -> bytes:
    """The same solids, colours and motion as one binary glTF file."""
    blob, views, accessors = bytearray(), [], []

    def add(a: np.ndarray, kind: str, target: int | None = None, bounds: bool = False) -> int:
        code = {"float32": 5126, "uint32": 5125, "uint16": 5123}[a.dtype.name]
        blob.extend(b"\0" * (-len(blob) % 4))
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": a.nbytes, **({"target": target} if target else {})})
        blob.extend(a.tobytes())
        acc = {"bufferView": len(views) - 1, "componentType": code, "count": len(a), "type": kind}
        if bounds:
            b = a.reshape(len(a), -1)
            acc |= {"min": [float(x) for x in b.min(axis=0)], "max": [float(x) for x in b.max(axis=0)]}
        accessors.append(acc)
        return len(accessors) - 1

    looks = list(dict.fromkeys(_look(s) for s in parts))
    materials = []
    for look in looks:
        metal, rough = _surface(look)
        materials.append({"pbrMetallicRoughness": {"baseColorFactor": [*(round(x, 5) for x in usdz._linear(look[0])), 1.0], "metallicFactor": metal, "roughnessFactor": rough}})
    meshes, nodes = [], [{"name": "Root", "translation": [float(x) for x in _up(placement(parts, f))[0] / usdz.MM_PER_M], "scale": [0.001] * 3, "children": [1]},
                         {"name": "Machine", "children": []}]
    channels, samplers = [], []
    times = add((f.frames / FPS).astype(np.float32), "SCALAR", None, True) if f else None

    def animate(node: int, path: str, rows: np.ndarray) -> None:
        samplers.append({"input": times, "output": add(rows.astype(np.float32), "VEC4" if path == "rotation" else "VEC3"), "interpolation": "LINEAR"})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": node, "path": path}})

    if f and f.path is not None:
        animate(1, "translation", _up(f.path))
    for k in [None, *range(len(f.groups) if f else 0)]:
        here = [s for s in parts if (s.group if f else None) == k]
        if not here:
            continue
        holder = 1
        if k is not None:
            g = f.groups[k]
            o, axis = _up(g["origin"])[0], _up(g["axis"])[0]
            q = _quats(axis / np.linalg.norm(axis), f.degrees(k))
            nodes.append({"name": f"Turn{k}", "translation": o.tolist(), "children": [len(nodes) + 1]})
            nodes[1]["children"].append(len(nodes) - 1)
            animate(len(nodes) - 1, "rotation", q[:, [1, 2, 3, 0]])
            nodes.append({"name": f"Turn{k}_parts", "translation": (-o).tolist(), "children": []})
            holder = len(nodes) - 1
        for s in here:
            P = _up(s.P)
            I = s.I.ravel()
            meshes.append({"name": s.name, "primitives": [{"attributes": {
                "POSITION": add(P.astype(np.float32), "VEC3", 34962, True), "NORMAL": add(usdz.vertex_normals(P, s.I).astype(np.float32), "VEC3", 34962)},
                "indices": add(I.astype(np.uint16 if len(P) < 65535 else np.uint32), "SCALAR", 34963), "material": looks.index(_look(s))}]})
            nodes.append({"name": s.name, "mesh": len(meshes) - 1})
            nodes[holder]["children"].append(len(nodes) - 1)
    half = math.radians(facing(parts, f)) / 2
    nodes.append({"name": "Front", "rotation": [0.0, math.sin(half), 0.0, math.cos(half)], "children": [0]})      # about the middle, after it was put there
    doc = {"asset": {"version": "2.0", "generator": "FORGE"}, "scene": 0, "scenes": [{"name": name, "nodes": [len(nodes) - 1]}], "nodes": nodes, "meshes": meshes,
           "materials": materials, "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(blob) + (-len(blob) % 4)}]}
    if f:
        doc["animations"] = [{"name": "Run", "channels": channels, "samplers": samplers}]
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    blob.extend(b"\0" * (-len(blob) % 4))
    return (struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(blob)) + struct.pack("<I4s", len(text), b"JSON") + text
            + struct.pack("<I4s", len(blob), b"BIN\0") + bytes(blob))


def read_glb(data: bytes) -> dict:
    """A GLB file of `glb` as `read` gives a USDZ: each solid where the file's own nodes put it, and the motion of its group."""
    magic, version, total = struct.unpack("<4sII", data[:12])
    n, kind = struct.unpack("<I4s", data[12:20])
    doc = json.loads(data[20:20 + n])
    blob = data[28 + n:]
    ok = magic == b"glTF" and version == 2 and total == len(data) and kind == b"JSON" and data[24 + n:28 + n] == b"BIN\0"

    def array(i: int) -> np.ndarray:
        a = doc["accessors"][i]
        v = doc["bufferViews"][a["bufferView"]]
        t = {5126: "<f4", 5125: "<u4", 5123: "<u2"}[a["componentType"]]
        w = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[a["type"]]
        got = np.frombuffer(blob, t, a["count"] * w, v["byteOffset"]).astype(np.float64)
        return got.reshape(-1, w) if w > 1 else got

    def back(v) -> np.ndarray:
        v = np.atleast_2d(np.asarray(v, np.float64))
        return np.stack([v[:, 0], -v[:, 2], v[:, 1]], axis=1)

    moves = {}
    for a in doc.get("animations", []):
        for c in a["channels"]:
            s = a["samplers"][c["sampler"]]
            moves[(c["target"]["node"], c["target"]["path"])] = (array(s["input"]) * FPS, array(s["output"]))
    root, machine, front = doc["nodes"][0], doc["nodes"][1], doc["nodes"][doc["scenes"][0]["nodes"][0]]
    turn = front["rotation"]
    faces = math.degrees(2 * math.atan2(turn[1], turn[3])) if front["children"] == [0] and turn[0] == turn[2] == 0 else None
    mm = root["scale"][0] * usdz.MM_PER_M

    def mesh(i: int) -> dict:
        node = doc["nodes"][i]
        p, = doc["meshes"][node["mesh"]]["primitives"]
        P = back(array(p["attributes"]["POSITION"])) * mm
        return {"name": node["name"], "P": P, "I": array(p["indices"]).astype(np.int64).reshape(-1, 3), "normals": len(array(p["attributes"]["NORMAL"])),
                "triangles_only": p.get("mode", 4) == 4, "flat": True, "look": doc["materials"][p["material"]]}

    still, groups = [], []
    for i in machine["children"]:
        node = doc["nodes"][i]
        if "mesh" in node:
            still.append(mesh(i))
            continue
        inner, = node["children"]
        fr, q = moves[(i, "rotation")]
        fits = np.allclose(np.array(node["translation"]) + np.array(doc["nodes"][inner]["translation"]), 0, atol=1e-9)
        groups.append({"prim": node["name"], "turns": {"origin": back(node["translation"])[0] * mm, "frames": fr,
                       "q": np.concatenate([q[:, 3:], back(q[:, :3])], axis=1)} if fits else None, "meshes": [mesh(j) for j in doc["nodes"][inner]["children"]]})
    for g in groups + [{"meshes": still}]:
        for m in g["meshes"]:
            m["faces"] = len(m["I"])
    drive = moves.get((1, "translation"))
    ends = [max(m[0]) for m in moves.values()]
    return {"header": ok, "up_axis": "Y", "mm_per_unit": mm, "fps": float(FPS) if moves else None, "start": 0.0 if moves else None,
            "end": float(max(ends)) if ends else None, "put": back(root["translation"])[0] * usdz.MM_PER_M, "faces": faces,
            "drive": (drive[0], back(drive[1]) * mm) if drive else None, "groups": ([{"prim": "Still", "turns": None, "meshes": still}] if still else []) + groups}


# ------------------------------------------------------------------------------------------------ the comparison
def _turned(P: np.ndarray, origin: np.ndarray, q: np.ndarray) -> np.ndarray:
    """Points turned about `origin` by the quaternion as it was read (w, x, y, z), normalised as a reader does."""
    q = q / np.linalg.norm(q)
    w, v, d = q[0], q[1:], P - origin
    c = np.cross(v, d)
    return origin + d + 2 * (w * c + np.cross(v, c))


def verify(r: dict, parts: list[Solid], f: Film | None, size: list[float]) -> dict:
    """What was read back (`read` or `read_glb`) against what was measured on the solids and derived by motion.py.

    Each solid: there once, in the right group, only triangles, as many as were meshed, its volume against the exact one
    (0.5 % or the mesh tolerance times the area, as usdz.verify) and its box against the B-rep's. The machine: its size, its
    lowest point over the whole film on the table, the middle of its footprint on the origin. The motion: the solids that
    move are those of the plan and no others; at every position that was written, the corners of each moving solid are
    where the checks of the build would put them (gripper.moved); it ends where it began, in step with the clock."""
    want = {s.name: s for s in parts}
    rows, bad = [], []

    def need(ok: bool, what: str) -> None:
        if not ok and what not in bad:
            bad.append(what)

    need(r["header"] and r["up_axis"] == "Y" and abs(r["mm_per_unit"] - 1) < 1e-6, "units")
    need(r["faces"] is not None and abs(r["faces"] - facing(parts, f)) < 1e-6, "front")
    seen = [m["name"] for g in r["groups"] for m in g["meshes"]]
    need(sorted(seen) == sorted(want), "solids")
    turning = 0
    for g in r["groups"]:
        of = {want[m["name"]].group if f else None for m in g["meshes"] if m["name"] in want}
        need(len(of) == 1, "groups")
        k = next(iter(of), None)
        need((k is None) == (g["turns"] is None), "what moves")
        for m in g["meshes"]:
            s = want.get(m["name"])
            if s is None:
                continue
            P, I, e = m["P"], m["I"], s.expected
            whole = len(I) > 0 and int(I.min()) >= 0 and int(I.max()) < len(P)
            vol = usdz.signed_volume(P, I) if whole else 0.0
            err = abs(vol - e["volume_mm3"]) / e["volume_mm3"] * 100
            box = float(max(np.abs(P.min(axis=0) - e["bbox_min"]).max(), np.abs(P.max(axis=0) - e["bbox_max"]).max())) if whole else math.inf
            ok = (whole and m["triangles_only"] and m["flat"] and m["faces"] == len(I) == len(s.I) and m["normals"] == len(P) and m["look"] is not None
                  and err < max(0.5, e["tol_mm"] * e["area_mm2"] / e["volume_mm3"] * 100) and box <= e["tol_mm"] + 2e-3)
            need(ok, m["name"])
            rows.append({"name": m["name"], "volume_error_pct": err, "bbox_error_mm": box, "ok": bool(ok)})
        if k is None or g["turns"] is None or not f:
            continue
        turning += 1
        t = g["turns"]
        need(len(t["frames"]) == len(f.frames) and np.allclose(t["frames"], f.frames, atol=1e-3), "timing")
        corners = np.concatenate([np.array(np.meshgrid(*zip(m["P"].min(axis=0), m["P"].max(axis=0)))).reshape(3, -1).T for m in g["meshes"]])
        off = 0.0
        for v, q in zip(f.values, t["q"]):
            M = moved(f.groups[k], v)
            off = max(off, float(np.abs(_turned(corners, t["origin"], q) - (corners @ M[:3, :3].T + M[:3, 3])).max()))
        need(off <= PLACE_TOL, "motion")
        ends = float(np.abs(_turned(corners, t["origin"], t["q"][0]) - _turned(corners, t["origin"], t["q"][-1])).max())
        need(ends <= PLACE_TOL, "loop")
        rows.append({"turn": f.groups[k]["part"], "place_error_mm": off, "end_to_start_mm": ends})
    rep: dict[str, Any] = {"solids": len(seen), "turning": turning}
    if f:
        need(turning == sum(any(s.group == k for s in parts) for k in range(len(f.groups))), "what moves")
        need(r["fps"] == FPS and r["start"] == 0 and r["end"] is not None and abs(r["end"] - f.frames[-1]) < 1e-3, "timing")
        need((f.path is not None) == (r["drive"] is not None), "path")
        if f.path is not None and r["drive"] is not None:
            got = r["drive"][1]
            need(got.shape == f.path.shape and float(np.abs(got - f.path).max()) <= 1e-3 and float(np.abs(got[0] - got[-1]).max()) <= 1e-3
                 and float(np.abs(got[:, 2]).max()) <= 1e-3, "path")
        rep |= {"seconds": f.seconds, "ends": f.closes}
    else:
        need(r["drive"] is None and r["end"] is None, "what moves")
    if seen:
        A = np.concatenate([m["P"] for g in r["groups"] for m in g["meshes"]])
        lo, hi = A.min(axis=0) + r["put"], A.max(axis=0) + r["put"]
        rep["size_mm"] = [round(float(x), 3) for x in hi - lo]
        rep["tolerance_mm"] = max(s.expected["tol_mm"] for s in parts)
        need(float(np.abs((hi - lo) - np.array(size)).max()) <= 2 * rep["tolerance_mm"] + 2e-3, "size")
        need(abs(lo[0] + hi[0]) < 4e-3 and abs(lo[1] + hi[1]) < 4e-3, "centre")
        # the lowest point over the film, worked out again from what was read
        again = [Solid(m["name"], "", False, m["P"], m["I"], want[m["name"]].group) for g in r["groups"] for m in g["meshes"] if m["name"] in want]
        rep["lowest_mm"] = round(lowest(again, f) + float(r["put"][2]), 4) if again else None
        need(rep["lowest_mm"] is not None and abs(rep["lowest_mm"]) <= GROUND_TOL, "on the table")
    if "layout" in r:
        ents = r["layout"]["entries"]
        need(len(ents) == 1 and all(e["data_offset"] % usdz.ALIGN == 0 and e["stored"] and not e["encrypted"] and not e["data_descriptor"] and e["signature_ok"]
                                    for e in ents) and r["layout"]["crc_ok"] and ents[0]["name"].endswith(".usda"), "archive")
    rep |= {"volume_error_pct": max((x["volume_error_pct"] for x in rows if "name" in x), default=None),
            "bbox_error_mm": max((x["bbox_error_mm"] for x in rows if "name" in x), default=None),
            "place_error_mm": max((x["place_error_mm"] for x in rows if "turn" in x), default=None),
            "end_to_start_mm": max((x["end_to_start_mm"] for x in rows if "turn" in x), default=None), "differs": bad, "ok": not bad}
    return rep


# ------------------------------------------------------------------------------------------------ the worker's job
def make(built, got: dict, check: dict | None) -> dict:
    """The files of a built machine. `got`: motion.plan's answer, `check`: motion.check's."""
    from . import picture3d

    m, still = allowed(got, check)
    f = film(m, built.bbox["size"]) if m else None
    shown = got["motion"] or (built.duty or {}).get("motion") or {"groups": []}      # SystemViewport.tsx, `moving`: what wears the accent
    parts, _ = solids(built, f.groups if f else [], {n for g in shown["groups"] for n in g["components"]})
    name, size = built.resolved.spec.name, [float(x) for x in built.bbox["size"]]
    files = {"usdz": usdz.package([(usdz.LAYER, usda(name, parts, f).encode("utf-8"))]), "glb": glb(name, parts, f)}
    reports = {"usdz": verify(read(files["usdz"]), parts, f, size) | {"format": "usdz", "bytes": len(files["usdz"]), "media_type": usdz.MIME},
               "glb": verify(read_glb(files["glb"]), parts, f, size) | {"format": "glb", "bytes": len(files["glb"]), "media_type": MIME_GLB}}
    files["webp"] = picture3d.draw(parts, f)
    return {"files": files, "reports": reports, "info": {
        "name": name, "size_mm": [round(x, 2) for x in size], "moves": f.kind if f else None, "seconds": round(f.seconds, 2) if f else None,
        "says": f.says if f else None, "still": still, "bytes": {k: len(v) for k, v in files.items()}}}


def table_view(raw: Any, check: dict | None) -> dict:
    """The worker's job: the files, what was read back from them, and what a saved copy of the machine needs."""
    from . import motion, store
    from .view import _assemble

    built = _assemble(raw)
    out = make(built, motion.plan(built), check)
    s = built.summary()
    return out | {"spec": s["spec"], "summary": store.summary(s)}
