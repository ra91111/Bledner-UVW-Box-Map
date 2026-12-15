# SPDX-License-Identifier: GPL-3.0-or-later
"""Best-fit plane and facing direction for normal transfer."""
import numpy as np


def plane_orientation(vertices, triangles, preferred=None):
    p = np.asarray(vertices, dtype=np.float64)
    t = p[np.asarray(triangles, dtype=np.int64)]
    cross = np.cross(t[:, 1]-t[:, 0], t[:, 2]-t[:, 0])
    weights = np.linalg.norm(cross, axis=1)
    good = weights > 1e-20
    t, cross, weights = t[good], cross[good], weights[good]
    if not len(weights):
        raise ValueError('Mesh has no non-degenerate faces')
    center = np.average(t.mean(axis=1), axis=0, weights=weights)
    if preferred is None:
        q = t-center
        # Exact second moment of uniform samples on each triangle.
        sums = q.sum(axis=1)
        cov = (np.einsum('t,tvi,tvj->ij', weights, q, q) +
               np.einsum('t,ti,tj->ij', weights, sums, sums)) / (12*weights.sum())
        eigenvalues, eigenvectors = np.linalg.eigh(cov)
        n = eigenvectors[:, 0]
        if eigenvalues[1] <= max(1e-20, eigenvalues[2]*1e-12):
            raise ValueError('Cannot fit a plane to nearly linear geometry')
        # Deterministic reference sign for geometrically ambiguous closed meshes.
        if n[np.argmax(np.abs(n))] < 0: n = -n
    else:
        n = np.asarray(preferred, dtype=np.float64)
        n = n / np.linalg.norm(n)
    # Compare surface area of forward/backward faces, excluding side walls.
    # Projected signed area alone is zero on closed meshes.
    dots = (cross @ n) / weights
    forward = weights[dots > 0.35].sum()
    backward = weights[dots < -0.35].sum()
    ambiguous = abs(forward-backward) <= 0.01*max(forward,backward,1e-20)
    if not ambiguous and backward > forward: n = -n
    return n, ambiguous
