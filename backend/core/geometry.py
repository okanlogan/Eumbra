"""Float64 atom geometry in degrees, independent of structure and viewer formats."""

import math

import numpy as np


def bond_angle(a, b, c) -> float:
    """Angle ABC in degrees. atan2 avoids loss of precision near 0 and 180."""
    a, b, c = np.asarray([a, b, c], dtype=np.float64)
    u, v = a - b, c - b
    if not np.linalg.norm(u) or not np.linalg.norm(v):
        raise ValueError("Angle is undefined for coincident atoms.")
    return math.degrees(math.atan2(np.linalg.norm(np.cross(u, v)), u @ v))


def dihedral_angle(a, b, c, d) -> float:
    """Signed torsion ABCD, positive for clockwise A to D looking down B to C."""
    a, b, c, d = np.asarray([a, b, c, d], dtype=np.float64)
    axis = c - b
    length = np.linalg.norm(axis)
    if not length:
        raise ValueError("Dihedral is undefined for coincident central atoms.")
    axis /= length
    u, v = np.cross(axis, a - b), np.cross(axis, d - c)
    if np.linalg.norm(u) <= 1e-12 or np.linalg.norm(v) <= 1e-12:
        raise ValueError("Dihedral is undefined for collinear or coincident atoms.")
    return math.degrees(math.atan2(axis @ np.cross(u, v), u @ v))


def mass_properties(coords: np.ndarray, masses: np.ndarray) -> dict:
    """Compute center of mass, radius of gyration (Rg), and inertia tensor/axes in float64.

    Falls back to uniform geometric weights when any atom lacks a positive atomic mass so
    unknown-element atoms are never silently dropped.
    """
    pts = np.asarray(coords, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] != 3 or pts.shape[0] == 0:
        raise ValueError("At least one 3D atom coordinate is required.")
    if not np.isfinite(pts).all():
        raise ValueError("Coordinates must be finite.")
    m = np.asarray(masses, dtype=np.float64)
    if m.shape != (pts.shape[0],):
        raise ValueError("Mass array length must match coordinate count.")

    centroid = pts.mean(axis=0)
    unknown_count = int(np.count_nonzero(~(np.isfinite(m) & (m > 0.0))))
    mass_weighted = unknown_count == 0
    weights = m if mass_weighted else np.ones(pts.shape[0], dtype=np.float64)
    w_sum = float(weights.sum())
    total_mass = round(w_sum, 4) if mass_weighted else None

    com = (weights[:, None] * pts).sum(axis=0) / w_sum
    r = pts - com
    r2 = np.einsum("ij,ij->i", r, r)
    rg = float(math.sqrt(max(0.0, float((weights * r2).sum()) / w_sum)))

    # I = sum_i w_i (|r_i|^2 I_3 - r_i r_i^T)
    wr = weights[:, None] * r
    tensor = float((weights * r2).sum()) * np.eye(3, dtype=np.float64) - wr.T @ r
    tensor = 0.5 * (tensor + tensor.T)
    evals, evecs = np.linalg.eigh(tensor)
    evals = np.maximum(evals, 0.0)
    if float(np.linalg.det(evecs)) < 0.0:
        evecs[:, 2] *= -1.0

    return {
        "atom_count": int(pts.shape[0]),
        "mass_weighted": mass_weighted,
        "unknown_mass_count": unknown_count,
        "total_mass": total_mass,
        "center_of_mass": [round(float(v), 4) for v in com],
        "centroid": [round(float(v), 4) for v in centroid],
        "rg": round(rg, 4),
        "inertia_tensor": [[round(float(v), 4) for v in row] for row in tensor],
        "principal_moments": [round(float(v), 4) for v in evals],
        "principal_axes": [[round(float(v), 6) for v in evecs[:, k]] for k in range(3)],
        "mass_unit": "Da" if mass_weighted else "unit",
        "inertia_unit": "Da·Å²" if mass_weighted else "Å²",
    }
