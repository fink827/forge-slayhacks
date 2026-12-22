"""Generative design: 3D topology optimisation (SIMP) of a FORGE part, reconstruction of the
density field as a printable mesh, and independent verification with FORGE's P2-tet FEA.

Deterministic engineering code — nothing in this package is AI."""
from .solver import (Cancelled, LoadCase, Problem, Simp, TopoptError, analyse, hex_stiffness, node_coords,
                     node_id, optimize)

__all__ = ["Cancelled", "LoadCase", "Problem", "Simp", "TopoptError", "analyse", "hex_stiffness", "node_coords",
           "node_id", "optimize"]
