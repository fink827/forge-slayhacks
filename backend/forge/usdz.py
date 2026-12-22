"""USDZ export: the design's display mesh at true size, for AR Quick Look on an iPhone or iPad
and for any other USD reader (Quick Look and Preview on a Mac, Blender, …).

A USDZ file is a zip archive with three rules (Pixar's "Usdz File Format Specification"): no
compression and no encryption; the data of every file starts at a multiple of 64 bytes from the
start of the archive; the first file is the USD layer that is opened. This module writes that
archive itself (`package`): one text layer (`usda`), nothing else, no dependency.

Units and axes. FORGE works in millimetres with Z up. The layer is written in **metres with Y
up** and says so (`metersPerUnit = 1`, `upAxis = "Y"`): those are the values a reader assumes
when it ignores the metadata, so the size and the pose are right whether or not it honours them.
A point (x, y, z) mm becomes (x, z, −y) / 1000: a rotation, so triangles keep their outward
winding. The root prim carries one translation that puts the middle of the design's footprint on
the origin and its lowest point on the ground plane, which is where an AR viewer puts the origin.

`read` parses a file back without using anything `write` kept in memory, and `verify` compares
what it finds with what the CAD kernel measured (`engine.export_bytes` calls both before a file
is delivered). Deterministic geometry code: nothing here is AI.
"""
from __future__ import annotations

import io
import re
import struct
import zipfile
import zlib

import numpy as np

MM_PER_M = 1000.0
ALIGN = 64  # bytes: where every file's data must start, as a multiple
MIME = "model/vnd.usdz+zip"
LAYER = "model.usda"
_PAD_ID = 0x1986  # header id of the extra field that pads a local header (any id no reader interprets)
_DOS_TIME, _DOS_DATE = 0, (0 << 9) | (1 << 5) | 1  # 1980-01-01 00:00: the same bytes for the same design


# ----------------------------------------------------------------------------- the layer (text)
def _ident(name: str, i: int) -> str:
    """A USD prim name: letters, digits and underscores, not starting with a digit, unique by index."""
    s = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_") or "part"
    return f"C{i}_{s}"[:60]


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _linear(hex_color: str) -> tuple[float, float, float]:
    """sRGB "#rrggbb" → linear RGB, which is what UsdPreviewSurface's diffuseColor holds."""
    out = []
    for k in (1, 3, 5):
        c = int(hex_color[k:k + 2], 16) / 255.0
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return out[0], out[1], out[2]


def to_usd(P_mm: np.ndarray) -> np.ndarray:
    """Millimetres, Z up → metres, Y up."""
    P = np.asarray(P_mm, np.float64)
    return np.stack([P[:, 0], P[:, 2], -P[:, 1]], axis=1) / MM_PER_M


def from_usd(P_m: np.ndarray) -> np.ndarray:
    """Metres, Y up → millimetres, Z up (the inverse of `to_usd`)."""
    P = np.asarray(P_m, np.float64)
    return np.stack([P[:, 0], -P[:, 2], P[:, 1]], axis=1) * MM_PER_M


def vertex_normals(P: np.ndarray, I: np.ndarray) -> np.ndarray:
    """Area-weighted normals per vertex. The display mesh has its own vertices for every face of
    the solid, so a cylinder comes out smooth and the edge to its end face stays sharp."""
    P = np.asarray(P, np.float64)
    n = np.cross(P[I[:, 1]] - P[I[:, 0]], P[I[:, 2]] - P[I[:, 0]])
    N = np.zeros_like(P)
    for k in range(3):
        np.add.at(N, I[:, k], n)
    length = np.linalg.norm(N, axis=1)
    N[length > 0] /= length[length > 0, None]
    N[length == 0] = (0.0, 1.0, 0.0)
    return N


def placement(parts: list[dict]) -> tuple[float, float, float]:
    """The translation (metres, Y up) that puts the middle of the footprint on the origin and the
    lowest point on the ground plane."""
    P = np.concatenate([to_usd(p["P"]) for p in parts])
    lo, hi = P.min(axis=0), P.max(axis=0)
    t = (-(lo[0] + hi[0]) / 2, -lo[1], -(lo[2] + hi[2]) / 2)
    return tuple(round(float(v), 7) + 0.0 for v in t)  # + 0.0: no "-0"


def usda(name: str, parts: list[dict]) -> str:
    """The USD layer as text. `parts`: [{name, color "#rrggbb", P (n, 3) mm, I (m, 3)}], one mesh each."""
    tx, ty, tz = placement(parts)
    out = ['#usda 1.0', '(', '    customLayerData = {', '        string creator = "FORGE"',
           f'        string design = {_quote(name)}', '        string sourceUnits = "millimetres, Z up"', '    }',
           '    defaultPrim = "Root"', '    metersPerUnit = 1', '    upAxis = "Y"', ')', '',
           'def Xform "Root" (', '    kind = "component"', ')', '{',
           f'    double3 xformOp:translate = ({tx:.7f}, {ty:.7f}, {tz:.7f})',
           '    uniform token[] xformOpOrder = ["xformOp:translate"]', '']
    mats = []
    for i, part in enumerate(parts):
        prim = _ident(part["name"], i)
        I = np.asarray(part["I"], np.int64)
        P = to_usd(part["P"])
        N = vertex_normals(P, I)
        lo, hi = P.min(axis=0), P.max(axis=0)
        r, g, b = _linear(part["color"])
        out += [f'    def Mesh "{prim}" (', '        prepend apiSchemas = ["MaterialBindingAPI"]',
                '        customData = {', f'            string forgeName = {_quote(part["name"])}', '        }', '    )', '    {',
                f'        float3[] extent = [({lo[0]:.7f}, {lo[1]:.7f}, {lo[2]:.7f}), ({hi[0]:.7f}, {hi[1]:.7f}, {hi[2]:.7f})]',
                '        int[] faceVertexCounts = [' + ", ".join(["3"] * len(I)) + ']',
                '        int[] faceVertexIndices = [' + ", ".join(map(str, I.ravel().tolist())) + ']',
                '        normal3f[] normals = [' + ", ".join("(%.5f, %.5f, %.5f)" % tuple(v) for v in N.tolist()) + '] (',
                '            interpolation = "vertex"', '        )',
                '        point3f[] points = [' + ", ".join("(%.7f, %.7f, %.7f)" % tuple(v) for v in P.tolist()) + ']',
                '        uniform token subdivisionScheme = "none"',
                f'        rel material:binding = </Root/Materials/M{i}>', '    }', '']
        mats += [f'        def Material "M{i}"', '        {',
                 f'            token outputs:surface.connect = </Root/Materials/M{i}/Shader.outputs:surface>', '',
                 '            def Shader "Shader"', '            {', '                uniform token info:id = "UsdPreviewSurface"',
                 f'                color3f inputs:diffuseColor = ({r:.5f}, {g:.5f}, {b:.5f})',
                 '                float inputs:metallic = 0', '                float inputs:roughness = 0.55',
                 '                token outputs:surface', '            }', '        }', '']
    out += ['    def Scope "Materials"', '    {'] + mats[:-1] + ['    }', '}', '']
    return "\n".join(out)


# ----------------------------------------------------------------------------- the package (zip)
def package(files: list[tuple[str, bytes]]) -> bytes:
    """A USDZ archive of `files` (name, bytes), in that order: stored, not compressed, and every
    file's data starting at a multiple of 64 bytes (the local header's extra field is padded)."""
    buf = io.BytesIO()
    central = []
    for name, data in files:
        fname = name.encode("utf-8")
        offset = buf.tell()
        pad = (-(offset + 30 + len(fname) + 4)) % ALIGN  # an extra field is 4 bytes of header plus its data
        extra = struct.pack("<HH", _PAD_ID, pad) + b"\0" * pad
        crc = zlib.crc32(data) & 0xFFFFFFFF
        flags = 0x0800  # UTF-8 names
        buf.write(struct.pack("<4sHHHHHIIIHH", b"PK\x03\x04", 10, flags, 0, _DOS_TIME, _DOS_DATE, crc,
                              len(data), len(data), len(fname), len(extra)))
        buf.write(fname)
        buf.write(extra)
        assert buf.tell() % ALIGN == 0
        buf.write(data)
        central.append(struct.pack("<4sHHHHHHIIIHHHHHII", b"PK\x01\x02", 20, 10, flags, 0, _DOS_TIME, _DOS_DATE, crc,
                                   len(data), len(data), len(fname), 0, 0, 0, 0, 0, offset) + fname)
    start = buf.tell()
    for c in central:
        buf.write(c)
    size = buf.tell() - start
    buf.write(struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, len(files), len(files), size, start, 0))
    return buf.getvalue()


def write(name: str, parts: list[dict]) -> bytes:
    """The design as a USDZ file."""
    return package([(LAYER, usda(name, parts).encode("utf-8"))])


# ----------------------------------------------------------------------------- reading it back
def layout(data: bytes) -> dict:
    """The archive's layout, read from its own headers (and by Python's zip reader, which also
    checks every CRC): entries in file order with where their data starts."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        bad_crc = z.testzip()
        infos = sorted(z.infolist(), key=lambda i: i.header_offset)
    entries = []
    for i in infos:
        sig, _, flags, method, _, _, _, csize, usize, nlen, xlen = struct.unpack("<4sHHHHHIIIHH", data[i.header_offset:i.header_offset + 30])
        entries.append({"name": i.filename, "data_offset": i.header_offset + 30 + nlen + xlen, "bytes": usize,
                        "stored": method == 0 and csize == usize and i.compress_type == zipfile.ZIP_STORED,
                        "encrypted": bool(flags & 0x1), "data_descriptor": bool(flags & 0x8), "signature_ok": sig == b"PK\x03\x04"})
    return {"entries": entries, "crc_ok": bad_crc is None}


_MESH = re.compile(r'def Mesh "([^"]+)"(.*?)\n    \}', re.S)
_ARRAY = r'\b%s = \[(.*?)\]'


def _numbers(text: str, name: str, dtype) -> np.ndarray:
    m = re.search(_ARRAY % re.escape(name), text, re.S)
    if not m:
        return np.zeros(0, dtype)
    return np.array(re.findall(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", m.group(1)), dtype=dtype)


def read(data: bytes) -> dict:
    """Parse a USDZ file written by `write`: the archive's layout, the layer's metadata, and every
    mesh back in millimetres with Z up. Uses only the bytes of the file."""
    lay = layout(data)
    first = lay["entries"][0] if lay["entries"] else None
    text = ""
    if first and first["stored"] and first["name"].lower().endswith((".usda", ".usd")):  # compressed: not a layer to read
        text = data[first["data_offset"]:first["data_offset"] + first["bytes"]].decode("utf-8", errors="replace")
    meta = {"header": text[:9] == "#usda 1.0",
            "meters_per_unit": (lambda m: float(m.group(1)) if m else None)(re.search(r"\bmetersPerUnit = ([-\d.eE+]+)", text)),
            "up_axis": (lambda m: m.group(1) if m else None)(re.search(r'\bupAxis = "(\w)"', text)),
            "default_prim": (lambda m: m.group(1) if m else None)(re.search(r'\bdefaultPrim = "(\w+)"', text))}
    t = re.search(r"double3 xformOp:translate = \(([^)]*)\)", text)
    translate = [float(v) for v in t.group(1).split(",")] if t else [0.0, 0.0, 0.0]
    meshes = []
    for prim, body in _MESH.findall(text):
        P = _numbers(body, "point3f[] points", np.float64).reshape(-1, 3)
        I = _numbers(body, "int[] faceVertexIndices", np.int64).reshape(-1, 3)
        counts = _numbers(body, "int[] faceVertexCounts", np.int64)
        N = _numbers(body, "normal3f[] normals", np.float64).reshape(-1, 3)
        name = re.search(r'string forgeName = "((?:[^"\\]|\\.)*)"', body)
        color = re.search(r"color3f inputs:diffuseColor = \(([^)]*)\)", text[text.find(f'def Material "M{len(meshes)}"'):])
        meshes.append({"prim": prim, "name": name.group(1).replace('\\"', '"').replace("\\\\", "\\") if name else prim,
                       "P": from_usd(P), "P_usd": P, "I": I, "triangles_only": bool(len(counts) == len(I) and (counts == 3).all()),
                       "normals": N, "subdivision": (lambda m: m.group(1) if m else None)(re.search(r'subdivisionScheme = "(\w+)"', body)),
                       "bound": f"</Root/Materials/M{len(meshes)}>" in body,
                       "color_linear": [float(v) for v in color.group(1).split(",")] if color else None})
    return {"layout": lay, "meta": meta, "translate_m": translate, "meshes": meshes, "layer_bytes": len(text.encode("utf-8"))}


def signed_volume(P: np.ndarray, I: np.ndarray) -> float:
    a, b, c = P[I[:, 0]], P[I[:, 1]], P[I[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def watertight(P: np.ndarray, I: np.ndarray, decimals: int = 4) -> bool:
    """Every edge used by exactly two triangles, once the faces' own vertices are welded by position."""
    _, inv = np.unique(np.round(P, decimals), axis=0, return_inverse=True)
    T = inv.reshape(-1)[I]
    e = np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
    e = e[e[:, 0] != e[:, 1]]
    _, counts = np.unique(e, axis=0, return_counts=True)
    return bool(len(counts)) and bool((counts == 2).all())


def verify(data: bytes, expected: list[dict], tol_mm: float) -> dict:
    """Re-read `data` and compare it with what the CAD kernel measured.

    `expected`: per component, in order, {name, volume_mm3 (exact B-rep volume), area_mm2, bbox_min,
    bbox_max (the B-rep's bounding box, mm), triangles (of the mesh that was written)}; `tol_mm`: the
    mesh's chordal tolerance. Checked: the archive (first file a USD layer, nothing compressed or
    encrypted, every file's data at a multiple of 64 bytes, CRCs); the layer's header and metadata
    (metres, Y up, a default prim); per mesh: only triangles, as many as were written, indices in
    range, no subdivision, a material bound, one normal per point; the volume inside the triangles read
    back against the exact volume (within 0.5 %, or within tolerance × area, the rigorous bound for a
    mesh whose facets are within the tolerance of the surface); its bounding box against the B-rep's
    (within the tolerance, and a tenth of a micrometre for the text's 7 decimals of a metre); and the
    placement: the lowest point of the design on the ground plane, the middle of its footprint on the
    origin."""
    r = read(data)
    lay, meta = r["layout"], r["meta"]
    ents = lay["entries"]
    rep = {"format": "usdz", "bytes": len(data), "media_type": MIME, "units": "metres, Y up (from millimetres, Z up)",
           "files": [e["name"] for e in ents], "layer_bytes": r["layer_bytes"],
           "aligned_64": bool(ents) and all(e["data_offset"] % ALIGN == 0 for e in ents),
           "stored": bool(ents) and all(e["stored"] and not e["encrypted"] and not e["data_descriptor"] and e["signature_ok"] for e in ents),
           "crc_ok": lay["crc_ok"], "first_is_layer": bool(ents) and ents[0]["name"].lower().endswith((".usda", ".usdc", ".usd")),
           "meters_per_unit": meta["meters_per_unit"], "up_axis": meta["up_axis"], "translate_m": r["translate_m"]}
    rep["layer_ok"] = bool(meta["header"] and meta["meters_per_unit"] == 1.0 and meta["up_axis"] == "Y" and meta["default_prim"] == "Root")
    comps, ok = [], len(r["meshes"]) == len(expected) and len(expected) > 0
    for m, e in zip(r["meshes"], expected):
        P, I = m["P"], m["I"]
        in_range = bool(len(I)) and int(I.min()) >= 0 and int(I.max()) < len(P)
        vol = signed_volume(P, I) if in_range else 0.0
        err = abs(vol - e["volume_mm3"]) / e["volume_mm3"] * 100
        bound = tol_mm * e["area_mm2"] / e["volume_mm3"] * 100
        lo, hi = (P.min(axis=0), P.max(axis=0)) if len(P) else (np.zeros(3), np.zeros(3))
        box = float(max(np.abs(lo - np.asarray(e["bbox_min"])).max(), np.abs(hi - np.asarray(e["bbox_max"])).max()))
        c = {"name": m["name"], "triangles": int(len(I)), "points": int(len(P)), "mesh_volume_mm3": vol,
             "expected_volume_mm3": e["volume_mm3"], "volume_error_pct": err, "chordal_bound_pct": bound,
             "bbox_error_mm": box, "watertight": watertight(P, I) if in_range else False,
             "size_mm": [float(v) for v in (hi - lo)]}
        c["ok"] = bool(in_range and m["triangles_only"] and len(I) == e["triangles"] and m["subdivision"] == "none" and m["bound"]
                       and len(m["normals"]) == len(P) and m["name"] == e["name"] and err < max(0.5, bound)
                       and box <= tol_mm + 2e-4)
        ok = ok and c["ok"]
        comps.append(c)
    rep["components"] = comps
    rep["triangles"] = sum(c["triangles"] for c in comps)
    if r["meshes"]:
        A = np.concatenate([m["P_usd"] for m in r["meshes"]]) + np.asarray(r["translate_m"])
        lo, hi = A.min(axis=0), A.max(axis=0)
        rep["placed_min_m"], rep["placed_max_m"] = [float(v) for v in lo], [float(v) for v in hi]
        rep["size_m"] = [float(v) for v in (hi - lo)]
        rep["on_ground"] = bool(abs(lo[1]) < 2e-7 and abs(lo[0] + hi[0]) < 4e-7 and abs(lo[2] + hi[2]) < 4e-7)
    else:
        rep["on_ground"] = False
    rep["ok"] = bool(ok and rep["aligned_64"] and rep["stored"] and rep["crc_ok"] and rep["first_is_layer"]
                     and rep["layer_ok"] and rep["on_ground"])
    return rep


__all__ = ["ALIGN", "LAYER", "MIME", "from_usd", "layout", "package", "placement", "read", "to_usd", "usda", "verify",
           "vertex_normals", "write"]
