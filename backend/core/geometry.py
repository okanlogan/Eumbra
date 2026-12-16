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
