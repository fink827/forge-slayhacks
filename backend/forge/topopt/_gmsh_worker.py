"""Tetrahedralise an STL surface with gmsh — run as a separate process:

    python _gmsh_worker.py <surface.stl> <out.npz> <size> <remesh 0|1> <crease angle, degrees>

gmsh's surface classification/parametrisation can take minutes or never return on some
triangulations, and it can't be interrupted from Python, so `verify.tet_mesh` runs it here
under a timeout and kills the process if it overruns. This file imports nothing from FORGE
(only numpy and gmsh), so it starts in a fraction of a second.
"""
import math
import os
import sys
import threading
import time

import numpy as np


def main(stl: str, out: str, size: float, remesh: bool, angle: float) -> None:
    import gmsh

    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("generated")
        gmsh.merge(stl)
        if remesh:
            gmsh.model.mesh.classifySurfaces(math.radians(angle), True, True, math.pi)
            gmsh.model.mesh.createGeometry()
        else:
            gmsh.model.mesh.createTopology()
        surfs = [s for _, s in gmsh.model.getEntities(2)]
        loop = gmsh.model.geo.addSurfaceLoop(surfs)
        gmsh.model.geo.addVolume([loop])
        gmsh.model.geo.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", size / 4)
        gmsh.option.setNumber("Mesh.Algorithm3D", 1)  # Delaunay
        gmsh.option.setNumber("Mesh.Optimize", 1)
        gmsh.model.mesh.generate(3)
        tags, coords, _ = gmsh.model.mesh.getNodes()
        X = coords.reshape(-1, 3)
        idx = np.full(int(tags.max()) + 1, -1, dtype=np.int64)
        idx[tags.astype(np.int64)] = np.arange(len(tags))
        types, _, enodes = gmsh.model.mesh.getElements(3)
        if 4 not in list(types):
            raise RuntimeError("the mesher produced no tetrahedra")
        tets = idx[np.asarray(enodes[list(types).index(4)], dtype=np.int64)].reshape(-1, 4)
    finally:
        gmsh.finalize()
    np.savez(out, X=X, tets=tets)


def _end_with_parent() -> None:
    """The time limit is kept by the CAD worker that started this. If that worker is killed, stop too."""
    parent = os.getppid()

    def watch() -> None:
        while os.getppid() == parent:
            time.sleep(1)
        os._exit(3)

    threading.Thread(target=watch, daemon=True).start()


if __name__ == "__main__":
    _end_with_parent()
    try:
        main(sys.argv[1], sys.argv[2], float(sys.argv[3]), sys.argv[4] == "1", float(sys.argv[5]))
    except Exception as e:  # noqa: BLE001 — the parent reads the reason from stderr
        sys.stderr.write(f"{type(e).__name__}: {e}\n")
        sys.exit(2)
