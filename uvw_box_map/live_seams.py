# SPDX-License-Identifier: GPL-3.0-or-later
"""Detect UV discontinuities on evaluated mesh edges, independent of seam flags."""
import numpy as np


def seam_edges(vertices, edges, totals, uv, tolerance=1e-5, boundaries=False):
    n=len(vertices)
    if not n: return np.empty(0,dtype=np.int32)
    next_loop=np.arange(n,dtype=np.int32)+1
    ends=np.cumsum(totals)-1
    next_loop[ends]=ends-totals+1
    forward=vertices<=vertices[next_loop]
    a=np.where(forward[:,None],uv,uv[next_loop])
    b=np.where(forward[:,None],uv[next_loop],uv)
    order=np.argsort(edges,kind='stable')
    sorted_edges=edges[order]
    starts=np.r_[0,np.flatnonzero(sorted_edges[1:]!=sorted_edges[:-1])+1]
    counts=np.diff(np.r_[starts,n])
    first=np.repeat(order[starts],counts)
    mismatch=(np.max(np.abs(a[order]-a[first]),axis=1)>tolerance)|(np.max(np.abs(b[order]-b[first]),axis=1)>tolerance)
    result=np.unique(sorted_edges[mismatch])
    if boundaries: result=np.union1d(result,sorted_edges[starts[counts==1]])
    return result
