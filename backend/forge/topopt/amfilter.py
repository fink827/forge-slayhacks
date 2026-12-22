"""Overhang ("additive manufacturing") filter for layer-by-layer printing without supports.

After Langelaar, "An additive manufacturing filter for topology optimization of print-ready
designs", Struct. Multidisc. Optim. 55 (2017): a voxel can only be as dense as the densest of
the voxels that would hold it up while printing — the one directly below and its four in-plane
neighbours in the layer below. On cubic voxels that is the usual 45° overhang rule. The first
layer sits on the build plate and is always supported.

    Ξ = smax(ξ of the five supporters)        printed density ξ = smin(x, Ξ)

with smooth, differentiable min and max, so the optimiser sees the rule and designs around it
(the filter is part of the chain rule, not a clean-up afterwards):

    smin(x, Ξ) = ½ (x + Ξ − √((x − Ξ)² + ε) + √ε)
    smax(ξ₁…ξ₅) = (Σ ξᵢᴾ)^(1/Q),   Q = P + ln 5 / ln ξ₀

Arrays are (nx, ny, nz) with the build direction along +z here; `oriented` maps any of the six
axis directions onto that. `fixed` voxels (always solid or always empty: keep regions,
keep-outs, anything outside the design domain) are not filtered: they keep their value, and a
solid one holds up what is printed on it.
"""
from __future__ import annotations

import math

import numpy as np

P_NORM = 40.0
XI0 = 0.5
EPS = 1e-4
NS = 5
Q_NORM = P_NORM + math.log(NS) / math.log(XI0)
SHIFT = 100.0 * np.finfo(float).tiny ** (1.0 / P_NORM)
BACKSHIFT = 0.95 * NS ** (1.0 / Q_NORM) * SHIFT ** (P_NORM / Q_NORM)

DIRECTIONS = {"+x": (0, 1), "-x": (0, -1), "+y": (1, 1), "-y": (1, -1), "+z": (2, 1), "-z": (2, -1)}


def _stencil(a: np.ndarray) -> np.ndarray:
    """Sum over a voxel's column and its four in-plane neighbours, for a layer (nx, ny)."""
    s = a.copy()
    s[1:, :] += a[:-1, :]
    s[:-1, :] += a[1:, :]
    s[:, 1:] += a[:, :-1]
    s[:, :-1] += a[:, 1:]
    return s


def forward(x: np.ndarray, fixed: np.ndarray | None = None) -> tuple[np.ndarray, dict]:
    """Printed densities ξ for blueprint densities x (nx, ny, nz), built up along +z. `fixed`
    marks voxels whose value is kept as given. Returns (ξ, cache for `adjoint`)."""
    nz = x.shape[2]
    xi = np.empty_like(x, dtype=np.float64)
    keep = np.zeros_like(xi)  # Σ (supporters + shift)^P per voxel
    Xi = np.zeros_like(xi)
    xi[:, :, 0] = x[:, :, 0]
    for k in range(1, nz):
        keep[:, :, k] = _stencil((xi[:, :, k - 1] + SHIFT) ** P_NORM)
        Xi[:, :, k] = keep[:, :, k] ** (1.0 / Q_NORM) - BACKSHIFT
        xk = x[:, :, k]
        xi[:, :, k] = 0.5 * ((xk + Xi[:, :, k]) - np.sqrt((xk - Xi[:, :, k]) ** 2 + EPS) + math.sqrt(EPS))
        if fixed is not None:
            f = fixed[:, :, k]
            xi[:, :, k][f] = xk[f]
    return xi, {"x": x, "xi": xi, "Xi": Xi, "keep": keep, "fixed": fixed}


def adjoint(dfdxi: np.ndarray, cache: dict) -> np.ndarray:
    """∂f/∂x from ∂f/∂ξ (the transpose of the filter's Jacobian), sweeping from the top layer down."""
    x, xi, Xi, keep, fixed = cache["x"], cache["xi"], cache["Xi"], cache["keep"], cache["fixed"]
    nz = x.shape[2]
    dfdx = np.zeros_like(xi)
    lam = dfdxi[:, :, nz - 1].astype(np.float64).copy()
    for k in range(nz - 1, 0, -1):
        d = x[:, :, k] - Xi[:, :, k]
        root = np.sqrt(d * d + EPS)
        dsmin_dx = 0.5 * (1.0 - d / root)
        dsmin_dXi = 0.5 * (1.0 + d / root)
        if fixed is not None:  # a fixed voxel takes its value from x alone
            f = fixed[:, :, k]
            dsmin_dx = np.where(f, 1.0, dsmin_dx)
            dsmin_dXi = np.where(f, 0.0, dsmin_dXi)
        dfdx[:, :, k] = lam * dsmin_dx
        mu = lam * dsmin_dXi * (P_NORM / Q_NORM) * keep[:, :, k] ** (1.0 / Q_NORM - 1.0)
        lam = dfdxi[:, :, k - 1] + _stencil(mu) * (xi[:, :, k - 1] + SHIFT) ** (P_NORM - 1.0)
    dfdx[:, :, 0] = lam
    return dfdx


def oriented(a: np.ndarray, direction: str, inverse: bool = False) -> np.ndarray:
    """View of `a` with the build direction along +z (or back again with `inverse`)."""
    axis, sign = DIRECTIONS[direction]
    if inverse:
        b = a[:, :, ::-1] if sign < 0 else a
        return np.moveaxis(b, 2, axis)
    b = np.moveaxis(a, axis, 2)
    return b[:, :, ::-1] if sign < 0 else b


def unsupported(solid: np.ndarray, direction: str = "+z", exempt: np.ndarray | None = None) -> np.ndarray:
    """Solid voxels that could not be printed without supports: above the first layer and with
    none of their five supporters solid. `exempt` voxels (keep regions) are not counted."""
    s = oriented(np.asarray(solid, bool), direction)
    below = np.zeros_like(s)
    for k in range(1, s.shape[2]):
        below[:, :, k] = _stencil(s[:, :, k - 1].astype(np.int32)) > 0
    bad = s & ~below
    bad[:, :, 0] = False
    bad = oriented(bad, direction, inverse=True)
    if exempt is not None:
        bad = bad & ~np.asarray(exempt, bool)
    return bad
