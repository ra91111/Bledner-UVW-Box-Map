# SPDX-License-Identifier: GPL-3.0-or-later
"""Bulk screen-space vertex projection and picking (independent of Blender RNA)."""
import numpy as np


def project_vertices(coords, world, perspective, width, height, margin):
    """Return world points, pixel positions and NDC depths within the view."""
    coords = np.asarray(coords, dtype=np.float64).reshape(-1, 3)
    world = np.asarray(world, dtype=np.float64)
    perspective = np.asarray(perspective, dtype=np.float64)
    points = coords @ world[:3, :3].T + world[:3, 3]
    clip = points @ perspective[:, :3].T + perspective[:, 3]
    valid = np.isfinite(clip).all(axis=1) & (clip[:, 3] > 1e-8)
    points = points[valid]
    clip = clip[valid]
    ndc = clip[:, :3] / clip[:, 3:4]
    pixels = (ndc[:, :2] + 1.) * np.array((width * .5, height * .5))
    depth = ndc[:, 2]
    valid = ((depth >= -1.) & (depth <= 1.) &
             (pixels[:, 0] >= -margin) & (pixels[:, 0] <= width + margin) &
             (pixels[:, 1] >= -margin) & (pixels[:, 1] <= height + margin))
    return points[valid], pixels[valid], depth[valid]


def pick_vertex(points, pixels, depth, mouse, radius):
    """Closest screen-space vertex; prefer the front one for near-identical hits."""
    if not len(points):
        return None
    delta = pixels - np.asarray(mouse, dtype=np.float64)
    d2 = np.einsum('ij,ij->i', delta, delta)
    i = int(np.argmin(d2))
    if d2[i] > radius * radius:
        return None
    # Only use depth to break almost coincident screen positions. A farther
    # vertex should not steal an otherwise clear mouse target.
    if d2[i] <= 4.:
        candidates = np.flatnonzero(d2 <= min(4., radius * radius))
        i = int(candidates[np.argmin(depth[candidates])])
    return points[i], float(d2[i])
