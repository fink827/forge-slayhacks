"""Load cases that are linear combinations of a few basis loads, solved by superposition (2026-12-12).

The gripper's front plate is analysed for 4 load states × 8 weight corners × 2 thrust paths = 64 cases. Each is a sum of a few
basis loads (a state's seat forces, a unit seat force along each of two axes, a unit thrust on the lip, gravity along three
axes), and the analysis is linear, so each basis load is solved once, on the same mesh and the same stiffness matrix
(`fea._solver`), and each case's displacement, stress tensors and reactions are the same combination of the basis ones. The
numbers a case reports are then computed from its combined fields exactly as `fea._analyse_mesh` computes them from its own:
von Mises per quadrature point (element mean), the surface's vertex-averaged tensors, the equilibrium sums, the largest
displacement, and the 99th percentile by volume of the pointwise worst case. Nothing here edits `fea.py`: it uses its model,
solver and helpers, and `tests/test_systems_fea_basis.py` holds the combined fields to directly solved ones.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .. import fea
from ..engine import DesignError

# What one superposed solve may take on this server (2026-12-13). Measured on the stock gripper front plate (the mesh and
# the part's interpreter aside): coarse 7,225 tets / 42,228 dofs, normal 8,579 / 49,698, fine 37,397 / 195,687; fine peaked
# at 2,277 MiB resident, 1.7 GiB above the meshed process. The estimate below is the retained basis tensors (7,920 B per
# tet for 10 bases), the stiffness assembly (21,600 B per tet at its peak), and the matrix with its preconditioner
# (2,400 B per dof), times a margin of 1.25; it comes to 1.9 GiB for the stock fine plate, which the budget admits.
MAX_ELEMENTS = 60_000
MAX_DOFS = 300_000
MAX_BYTES = 2.5 * 2 ** 30
DIRECT_DOFS = 100_000     # the sparse direct fallback, which needs several times the iterative solver's memory, only below this
MARGIN = 1.25
SF_MAX = 1.0e6   # a case with no stress (a load of zero) has no finite safety factor: it reads this, which is JSON-safe


def _rhs(mdl, loads: list[dict], grav: dict | None, mat: dict) -> tuple[np.ndarray, float]:
    """(the load vector, the part's weight in N at that gravity) of one basis load, as `_analyse_mesh`'s `rhs`."""
    from skfem import ElementTetP2, FacetBasis, LinearForm, asm

    m, sb = mdl.m, mdl.sb
    f = np.zeros(mdl.ndof)
    for ld in loads:
        F = float(ld.get("force_n", 0))
        if not F or not len(ld["tri"]):
            continue
        fac = mdl.facets(ld["tri"])
        fb = FacetBasis(m, ElementTetP2(), facets=fac)
        tri = m.p[:, m.facets[:, fac]]
        area = float(0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0], axis=0), axis=0).sum())
        dv = np.asarray(ld.get("direction", [0, 0, -1]), dtype=float)
        if dv.shape != (3,) or np.linalg.norm(dv) < 1e-12:
            raise DesignError("Load direction must be a non-zero 3-vector.")
        phi = asm(LinearForm(lambda v, w: v), fb)
        for i in range(3):
            f[i::3] += dv[i] / np.linalg.norm(dv) * F / area * phi
    weight = 0.0
    g_mult = float(grav.get("g", 0)) if grav else 0.0
    if g_mult:
        gd = np.asarray(grav.get("direction", [0, 0, -1]), dtype=float)
        if gd.shape != (3,) or np.linalg.norm(gd) < 1e-12:
            raise DesignError("Gravity direction must be a non-zero 3-vector.")
        gd /= np.linalg.norm(gd)
        b = float(mat["density"]) * 1e-6 * 9.80665 * g_mult
        phi = asm(LinearForm(lambda v, w: v), sb)
        for i in range(3):
            f[i::3] += b * gd[i] * phi
        weight = b * float(phi.sum())
    return f, weight


def working_set_bytes(nel: int, ndof: int, n_basis: int) -> float:
    """The estimated working set of a superposed solve of `n_basis` loads (see the measurements above)."""
    return MARGIN * (nel * (792 * n_basis + 21_600) + ndof * (16 * n_basis + 2_400))


def admit(tets: np.ndarray, n_basis: int) -> str | None:
    """None when a solve of this mesh fits the budget, else why not (the text to show). Checks the element count first, so an
    oversized mesh costs no more than that; the dofs are the exact count of a quadratic mesh (vertices plus edges, times 3)."""
    nel = len(tets)
    if nel > MAX_ELEMENTS:
        return f"the mesh has {nel:,} elements and the limit is {MAX_ELEMENTS:,}"
    pairs = np.sort(np.concatenate([tets[:, [a, b]] for a, b in ((0, 1), (1, 2), (0, 2), (0, 3), (1, 3), (2, 3))]), axis=1)
    nv = len(np.unique(tets))
    ndof = 3 * (nv + len(np.unique(pairs, axis=0)))
    if ndof > MAX_DOFS:
        return f"the mesh has {ndof:,} unknowns and the limit is {MAX_DOFS:,}"
    need = working_set_bytes(nel, ndof, n_basis)
    if need > MAX_BYTES:
        return f"the analysis would need about {need / 2 ** 30:.1f} GiB and the limit is {MAX_BYTES / 2 ** 30:.1f} GiB"
    return None


class Group:
    """The envelope of a group of cases built as they come: only the running worst at each point and the governing case's
    fields are kept, not every case's."""

    def __init__(self, bas: "Basis"):
        self.bas, self.env_el, self.peak, self.disp, self.gov, self.rows = bas, None, 0.0, 0.0, None, []

    def add(self, name: str, run: dict) -> None:
        r = run["results"]
        self.env_el = run["vm_el"].copy() if self.env_el is None else np.maximum(self.env_el, run["vm_el"])
        self.peak, self.disp = max(self.peak, r["max_von_mises_mpa"]), max(self.disp, r["max_displacement_mm"])
        self.rows.append({"name": name, "results": r})
        if self.gov is None or r["p99_von_mises_mpa"] > self.gov[1]["results"]["p99_von_mises_mpa"]:
            self.gov = (name, run)

    def envelope(self) -> dict[str, Any]:
        p99, b = self.bas._p99(self.env_el), self.bas
        return {"max_von_mises_mpa": self.peak, "p99_von_mises_mpa": p99, "safety_factor": b.sf(self.peak),
                "safety_factor_p99": b.sf(p99), "max_displacement_mm": self.disp}


class Basis:
    """The solved basis loads of one part on one mesh."""

    def __init__(self, X: np.ndarray, tets: np.ndarray, fix_tris: np.ndarray, mat: dict, basis: dict[str, dict],
                 surface: bool = False):
        from skfem import Basis as SkBasis, ElementTetP2

        self.mat = mat
        E, nu = float(mat["e_mpa"]), float(mat["nu"])
        self.strength = float(mat.get("yield_mpa") or mat["tensile_mpa"])
        mdl = self.mdl = fea._Model(X, tets, E, nu)
        self.fixed = mdl.fixed_dofs(fix_tris)
        solve = fea._solver(mdl.K, self.fixed, mdl.sb.doflocs, 800, DIRECT_DOFS, many=True)
        self.keys = list(basis)
        built = [_rhs(mdl, basis[k].get("loads") or [], basis[k].get("gravity"), mat) for k in self.keys]
        solved = fea._solve_all(solve, [b[0] for b in built])
        self.vol_el = mdl.dx.sum(axis=1)
        corners = np.array([[0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]])
        cb = SkBasis(mdl.m, ElementTetP2(), quadrature=(corners, np.full(4, 1 / 24)))
        Gc = np.stack([cb.basis[a][0].grad for a in range(10)])
        self.u, self.Sq, self.Sv, self.react, self.app, self.weight = {}, {}, {}, {}, {}, {}
        self.f = {k: b[0] for k, b in zip(self.keys, built)}   # each basis load vector
        m, lam, mu = mdl.m, mdl.lam, mdl.mu
        eye = np.eye(3)
        for k, (f, w), (u, _) in zip(self.keys, built, solved):
            r = mdl.K @ u - f
            self.react[k] = np.array([r[self.fixed[self.fixed % 3 == c]].sum() for c in range(3)])
            self.app[k] = np.array([f[c::3].sum() for c in range(3)])
            self.weight[k] = w
            self.u[k] = u
            ue = u.reshape(-1, 3)[mdl.edofs]
            grad = np.einsum("Eai,ajEq->Eqij", ue, mdl.G, optimize=True)
            eps = 0.5 * (grad + grad.transpose(0, 1, 3, 2))
            self.Sq[k] = 2 * mu * eps + lam * np.trace(eps, axis1=2, axis2=3)[..., None, None] * eye
            gc = np.einsum("Eai,ajEc->Ecij", ue, Gc, optimize=True)
            ec = 0.5 * (gc + gc.transpose(0, 1, 3, 2))
            Sc = 2 * mu * ec + lam * np.trace(ec, axis1=2, axis2=3)[..., None, None] * eye
            Sv = np.zeros((m.nvertices, 3, 3))
            cnt = np.zeros(m.nvertices)
            for c in range(4):
                np.add.at(Sv, m.t[c], Sc[:, c])
                np.add.at(cnt, m.t[c], 1)
            self.Sv[k] = Sv / np.maximum(cnt, 1)[:, None, None]
        self.surf = mdl.surface() if surface else None
        self.size = tuple(float(v) for v in (X.max(axis=0) - X.min(axis=0)))
        self._local = None
        self._fix_tris = fix_tris

    def _comb(self, table: dict, combo: list[tuple[str, float]]):
        out = None
        for k, c in combo:
            out = table[k] * c if out is None else out + table[k] * c
        return out

    def load_vector(self, combo: list[tuple[str, float]]) -> np.ndarray:
        """The load vector of a combined case, assembled from the basis load vectors."""
        return self._comb(self.f, combo)

    def sf(self, stress: float) -> float:
        """Strength over a stress, finite: SF_MAX when the stress is (nearly) zero."""
        return min(self.strength / stress, SF_MAX) if stress > 1e-300 else SF_MAX

    def _p99(self, vm_el: np.ndarray) -> float:
        order = np.argsort(vm_el)
        cdf = np.cumsum(self.vol_el[order]) / self.vol_el.sum()
        return float(vm_el[order][np.searchsorted(cdf, 0.99)])

    def case(self, combo: list[tuple[str, float]], body_force_n: float | None = None) -> dict:
        """The combined case: the figures `_analyse_mesh` gives a case, plus its per-element von Mises (`vm_el`)."""
        S = self._comb(self.Sq, combo)
        vm_q = fea._von_mises(S)
        vm_el = vm_q.mean(axis=1)
        vm_v = fea._von_mises(self._comb(self.Sv, combo))
        peak = float(max(vm_q.max(), vm_v.max()))
        react, app = self._comb(self.react, combo), self._comb(self.app, combo)
        u = self._comb(self.u, combo)
        ue = u.reshape(-1, 3)[self.mdl.edofs]
        p99 = self._p99(vm_el)
        return {"combo": combo, "vm_el": vm_el, "vm_v": vm_v, "u": u, "results": {
            "max_von_mises_mpa": peak, "p99_von_mises_mpa": p99,
            "max_displacement_mm": fea._max_displacement(ue),
            "safety_factor": self.sf(peak), "safety_factor_p99": self.sf(p99),
            "reaction_n": react.tolist(), "applied_n": app.tolist(),
            "equilibrium_error": float(np.linalg.norm(react + app) / max(np.linalg.norm(app), 1e-12)),
            "body_force_n": body_force_n if body_force_n is not None else abs(self._comb(self.weight, combo))}}

    def envelope(self, runs: list[dict]) -> dict[str, Any]:
        """The worst of the cases at each point, as `_analyse_mesh`'s `envelope` (p99 of the pointwise worst)."""
        env_el = np.max([r["vm_el"] for r in runs], axis=0)
        p99 = self._p99(env_el)
        peak = max(r["results"]["max_von_mises_mpa"] for r in runs)
        return {"max_von_mises_mpa": peak, "p99_von_mises_mpa": p99,
                "safety_factor": self.sf(peak), "safety_factor_p99": self.sf(p99),
                "max_displacement_mm": max(r["results"]["max_displacement_mm"] for r in runs)}

    def field(self, run: dict, size: tuple[float, float, float]) -> dict:
        """The surface fields of a combined case for the viewer, as `_analyse_mesh` returns them (needs `surface=True`)."""
        P, verts, btri = self.surf
        disp = run["u"].reshape(-1, 3)[self.mdl.sb.nodal_dofs[0]]
        mx = run["results"]["max_displacement_mm"]
        return {"surface": {"positions": fea._b64(P[verts].astype(np.float32)), "indices": fea._b64(btri.astype(np.uint32)),
                            "von_mises": fea._b64(run["vm_v"][verts].astype(np.float32)),
                            "displacement": fea._b64(disp[verts].astype(np.float32)), "count": int(len(verts))},
                "deform_scale": (0.08 * math.sqrt(sum(v * v for v in size)) / mx) if mx > 0 else 1.0}

    def notes(self, run: dict, loads: list[tuple[np.ndarray, float]], g_mult: float,
              size: tuple[float, float, float] | None = None) -> list[str]:
        """The notes `_analyse_mesh` gives a case, from its combined result: its support-adjacent / smooth-peak reading
        (`_LocalStress`), `fea.governing`, `fea._peak_note`, and the same fixed sentences. `loads`: [(boundary triangles,
        force)] of the case. Sets the local-stress figures on `run["results"]` too, as the direct path does."""
        mat, r = self.mat, run["results"]
        if self._local is None:
            self._local = fea._LocalStress(self.mdl.m, [self._fix_tris])
        # the quadrature-point von Mises of the case (the per-point field `case` keeps only as its element mean)
        vm_q = fea._von_mises(self._comb(self.Sq, run["combo"]))
        loc = self._local.read(loads, run["vm_el"], run["vm_v"], vm_q)
        r.update(loc)
        sec, smooth = loc["section_von_mises_mpa"], loc["smooth_von_mises_mpa"]
        r["safety_factor_section"] = self.strength / sec if sec else None
        r["safety_factor_smooth"] = self.strength / smooth if smooth else None
        gov = fea.governing(r)
        sx, sy, sz = size if size is not None else self.size
        peak, sf_peak, sf_p99, max_d = r["max_von_mises_mpa"], r["safety_factor"], r["safety_factor_p99"], r["max_displacement_mm"]
        weight_n = r["body_force_n"]
        return [n for n in (
            "Linear-static, small-displacement, isotropic material.",
            (f"Includes the part's own weight ({weight_n:.3g} N" + (f" at {g_mult:g} g" if g_mult != 1 else "")
             + ") as a body force.") if g_mult else "",
            ("FDM parts are anisotropic: strength across layers is often 50–70 % of the in-plane "
             "value — orient the print so the highest stress runs along the layers.") if "FDM" in mat["process"] else "",
            ("TPU is far from linear-elastic; treat these numbers as qualitative.") if mat["id"] == "tpu" else "",
            (f"The 99th-percentile safety factor is {sf_p99:.2f}, but {gov['reason']}. The verdict uses the lower figure.")
            if gov["reason"] and gov["safety_factor"] < 2 else "",
            fea._peak_note(loc, peak, sf_peak) if peak > 1.5 * r["p99_von_mises_mpa"] else "",
            (f"Large deflection: {max_d:.3g} mm is {100 * max_d / max(sx, sy, sz):.0f} % of the part's "
             "size — beyond small-displacement theory, so treat these numbers as approximate; the part is "
             "likely too flexible for its job even if it doesn't break.")
            if max_d > 0.05 * max(sx, sy, sz) else "",
        ) if n]
