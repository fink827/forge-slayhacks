"""Exports of a built system, each read back and compared with the solids it was written from."""
from __future__ import annotations

import os
import re
import tempfile

import cadquery as cq
import numpy as np

from .. import engine
from ..materials import get_material
from . import paint
from .build import Assembled
from .validate import accurate

VOLUME_REL_TOL = 1e-6
PLACE_TOL = 0.01      # mm


def _same_volume(wrote: list, read: list) -> bool:
    """Do the solids read back have the volume of those written, to VOLUME_REL_TOL? Where the kernel's quick rule
    says no, the same question is asked of its accurate one."""
    for volume in (lambda s: s.Volume(), lambda s: accurate(s)[0]):
        a, b = sum(map(volume, wrote)), sum(map(volume, read))
        if abs(a - b) <= VOLUME_REL_TOL * a:
            return True
    return False


def _centre(solids: list) -> np.ndarray:
    return sum(s.Volume() * np.array(s.Center().toTuple()) for s in solids) / sum(s.Volume() for s in solids)


def _same_place(wrote: list, read: list) -> bool:
    """Is what was read back where it was written? By the common centre of volume."""
    return bool(read) and float(np.linalg.norm(_centre(wrote) - _centre(read))) <= PLACE_TOL


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_") or "part"


def assembly_step(built: Assembled) -> tuple[bytes, dict]:
    """The whole assembly as one STEP file, every solid named and in place. Returns (bytes,
    report): the file is read back, and the report compares the number of solids and their
    total volume with what was written."""
    comps = built.components
    assy = cq.Assembly(name=_safe(built.resolved.spec.name))
    first = {p.world[0].name: built.resolved.spec.part(p.id) for p in built.parts.values() if p.world and p.kind == "made"}   # a part's own solid, not its tyre
    for c in comps:
        rgb = paint.hex_of(first.get(c.name), get_material(c.material or "pla")["color"])
        assy.add(c.shape, name=_safe(c.name), color=cq.Color(*(int(rgb[i:i + 2], 16) / 255 for i in (1, 3, 5)), 1.0))
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "assembly.step")
        assy.export(path, "STEP")
        with open(path, "rb") as fh:
            data = fh.read()
        back = cq.importers.importStep(path)
    solids = back.solids().vals()
    wrote = sum(c.shape.Volume() for c in comps)
    read = sum(s.Volume() for s in solids)
    report = {"format": "step", "bytes": len(data), "solids_written": len(comps), "solids_read": len(solids),
              "volume_written_mm3": wrote, "volume_read_mm3": read,
              "ok": len(solids) == len(comps) and _same_volume([c.shape for c in comps], solids) and _same_place([c.shape for c in comps], solids)}
    return data, report


def stl_file(shape: cq.Shape) -> tuple[bytes, dict, np.ndarray]:
    """(STL bytes, read-back report, the points read back). Read back: watertight, and the mesh
    volume against the solid's."""
    tol = max(engine.fast_diag(shape) * 0.0003, 0.002)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "part.stl")
        cq.exporters.export(shape, path, cq.exporters.ExportTypes.STL, tolerance=tol, angularTolerance=0.1)
        P, I = engine.read_stl(path)
        with open(path, "rb") as fh:
            data = fh.read()
    vol = abs(engine.mesh_signed_volume(P, I))
    tight = engine.is_watertight(I)
    dev = abs(vol - shape.Volume()) / shape.Volume()
    b = engine.exact_bbox(shape)
    off = max(np.abs(P.min(axis=0) - [b.xmin, b.ymin, b.zmin]).max(), np.abs(P.max(axis=0) - [b.xmax, b.ymax, b.zmax]).max())
    return data, {"format": "stl", "triangles": int(len(I)), "watertight": bool(tight),
                  "volume_mesh_mm3": float(vol), "volume_solid_mm3": float(shape.Volume()),
                  "volume_deviation": float(dev), "ok": bool(tight and dev <= 0.005 and off <= max(0.1, 5 * tol))}, P


def part_files(built: Assembled, fmt: str = "stl", only: str | None = None) -> list[dict]:
    """One file per made part, in the part's own coordinates (as it would be printed or machined),
    with the holes its joints cut. Returns [{part, filename, data, report}]; identical parts are
    still listed one by one. STL files are read back: watertight, and the mesh volume against
    the solid's."""
    out = []
    for p in (x for q in built.parts.values() for x in (q, *q.extras())):
        if p.kind != "made" or (only is not None and p.id != only):
            continue
        shape = p.components[0].shape
        if fmt == "step":
            with tempfile.TemporaryDirectory() as td:
                path = os.path.join(td, "part.step")
                cq.exporters.export(shape, path, cq.exporters.ExportTypes.STEP)
                back = cq.importers.importStep(path).solids().vals()
                with open(path, "rb") as fh:
                    data = fh.read()
            vol = sum(s.Volume() for s in back)
            report = {"format": "step", "solids_read": len(back), "volume_read_mm3": vol,
                      "ok": len(back) == 1 and _same_volume([shape], back) and _same_place([shape], back)}
        elif fmt == "stl":
            data, report, _ = stl_file(shape)
        else:
            raise ValueError(f"Unsupported format '{fmt}'.")
        report["bytes"] = len(data)
        out.append({"part": p.id, "filename": f"{_safe(p.id)}.{fmt}", "data": data, "report": report})
    return out
