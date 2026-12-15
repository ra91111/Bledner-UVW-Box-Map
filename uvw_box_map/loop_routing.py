# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, deterministic topology routing with cached edge/corner costs."""
import numpy as np
from collections import defaultdict


def route(vertices, faces, labels, alignment, floor=.25, strength=1., rounds=4, length_weight=1., distortion_weight=.5, junction_weight=.4, strip_limit=48, sharp_preference=0.):
    vertices=np.asarray(vertices,dtype=float)
    labels=np.asarray(labels,dtype=np.int32).copy()
    alignment=np.asarray(alignment,dtype=float)
    if not len(labels): return labels
    if alignment.shape!=(len(labels),3) or len(faces)!=len(labels):
        raise ValueError('Invalid routing labels or alignment')
    if np.any((labels<0)|(labels>2)) or not np.isfinite(alignment).all():
        raise ValueError('Invalid routing inputs')
    # Compact topology, built once. Non-manifold edges are never crossed.
    lookup={}; ev=[]; ef=[]; fe=[]; ve=defaultdict(list)
    for i,face in enumerate(faces):
        face=list(face); row=[]
        for a,b in zip(face,face[1:]+face[:1]):
            key=(min(a,b),max(a,b)); e=lookup.get(key)
            if e is None:
                e=len(ev); lookup[key]=e; ev.append(key); ef.append([])
                ve[a].append(e)
                if b!=a: ve[b].append(e)
            ef[e].append(i); row.append(e)
        fe.append(row)
    if not ev: return labels
    ev=np.asarray(ev,dtype=np.int32)
    vectors=vertices[ev[:,1]]-vertices[ev[:,0]]
    raw=np.linalg.norm(vectors,axis=1)
    positive=raw[raw>1e-10]; unit=float(np.median(positive)) if len(positive) else 1.
    lengths=raw/unit
    if sharp_preference:
        # Prefer natural creases: discount cuts across high dihedral edges.
        normals=[]
        for face in faces:
            pts=vertices[np.asarray(face,dtype=np.int32)]
            n=np.cross(pts, np.roll(pts,-1,axis=0)).sum(axis=0)
            normals.append(n/max(np.linalg.norm(n),1e-12))
        normals=np.asarray(normals)
        for e,fs in enumerate(ef):
            if len(fs)==2:
                bend=(1.-np.clip(np.dot(normals[fs[0]],normals[fs[1]]),-1.,1.))*.5
                lengths[e]*=1.-min(.95,sharp_preference)*bend
    lengths=lengths.tolist()
    directions=vectors/np.maximum(raw[:,None],1e-12)
    manifold=[e for e,fs in enumerate(ef) if len(fs)==2 and fs[0]!=fs[1]]
    if not manifold: return labels
    pairs=np.asarray([ef[e] for e in manifold],dtype=np.int32)
    seam=set(e for e,(a,b) in zip(manifold,pairs) if labels[a]!=labels[b])
    if not seam: return labels
    # Cache geometric turn costs lazily, only for vertices touched by seams.
    ev_list=[tuple(x) for x in ev.tolist()]
    face_sets=[set(fs) for fs in ef]
    turn_cache={}
    def turn(v, active):
        es=[e for e in ve[v] if e in active]
        if len(es)!=2: return junction_weight*max(0,len(es)-2)
        a,b=sorted(es); key=(v,a,b)
        cost=turn_cache.get(key)
        if cost is None:
            if len(ve[v])==4 and not face_sets[a].intersection(face_sets[b]): cost=0.
            else:
                sign=1 if (ev_list[a][0]==v)==(ev_list[b][0]==v) else -1
                cost=.5*(1+max(-1.,min(1.,sign*float(np.dot(directions[a],directions[b])))))
            turn_cache[key]=cost
        return cost
    allowed=alignment>=np.minimum(floor,alignment.max(axis=1))[:,None]-1e-9
    def attempt(patch,target):
        patch={i for i in patch if labels[i]!=target}
        if not patch or any(not allowed[i,target] for i in patch): return False
        touched={e for i in patch for e in fe[i] if len(ef[e])==2}
        flips=[]; delta=0.
        for e in touched:
            a,b=ef[e]; new=(target if a in patch else labels[a])!=(target if b in patch else labels[b])
            old=e in seam
            if new!=old:
                flips.append(e); delta+=lengths[e] if new else -lengths[e]
        if not flips: return False
        vs={v for e in flips for v in ev_list[e]}
        before=sum(turn(v,seam) for v in vs) if strength else 0.
        seam.symmetric_difference_update(flips)
        after=sum(turn(v,seam) for v in vs) if strength else 0.
        loss=sum(float(alignment[i,labels[i]]-alignment[i,target]) for i in patch)
        # Signed unary loss makes the objective consistent across passes.
        if length_weight*delta+strength*(after-before)+distortion_weight*loss < -1e-7:
            for i in patch: labels[i]=target
            return True
        seam.symmetric_difference_update(flips); return False
    def neighbor(i,e):
        fs=ef[e]
        return (fs[1] if fs[0]==i else fs[0]) if len(fs)==2 else None
    # Extend along the boundary, stopping when the target no longer touches
    # the strip or when the candidate would violate the projection floor.
    def strip(i,entry,source,target,seen):
        out=[]
        while len(out)<strip_limit and len(fe[i])==4:
            exit=fe[i][(fe[i].index(entry)+2)%4]; j=neighbor(i,exit)
            if j is None or j in seen or labels[j]!=source or not allowed[j,target] or len(fe[j])!=4: break
            k=fe[j].index(exit)
            if not any((n:=neighbor(j,fe[j][(k+d)%4])) is not None and labels[n]==target for d in (1,3)): break
            out.append(j); seen.add(j); i,entry=j,exit
        return out
    for _ in range(max(0,int(rounds))):
        changed=False; processed=set()
        # Only visit current boundary edges; skip repeated strip candidates.
        for e in sorted(seam):
            if e not in seam: continue
            a,b=ef[e]
            for i,j in ((a,b),(b,a)):
                source,target=int(labels[i]),int(labels[j])
                if source==target or not allowed[i,target] or (i,target) in processed: continue
                if attempt([i],target): changed=True; continue
                if len(fe[i])!=4: continue
                k=fe[i].index(e); seen={i}
                left=strip(i,fe[i][(k+1)%4],source,target,seen)
                right=strip(i,fe[i][(k+3)%4],source,target,seen)
                # Try multi-face patches so a whole jog can move together,
                # even where no individual face move would improve the cost.
                candidates=[]
                for n in sorted({min(strip_limit,k) for k in (2,4,8,16,48,strip_limit)}):
                    for p in ([i]+left[:n]+right[:n],[i]+left[:n],[i]+right[:n]):
                        if len(p)>1: candidates.append(tuple(sorted(p)))
                tried=set()
                for p in sorted(candidates,key=len,reverse=True):
                    if p in tried: continue
                    tried.add(p)
                    if attempt(p,target): changed=True; break
                processed.update((f,target) for f in seen)
        if not changed: break
    return labels


def sharp_chart_offsets(vertices, faces, labels, normals, angle, marked=()):
    """Cut sharp edges without changing projected texture scale (integer U shifts).

    If a cut does not separate a chart, isolate an endpoint face as needed.
    This can add connecting cuts but never changes the original mesh seams.
    """
    labels=np.asarray(labels)
    normals=np.asarray(normals,dtype=float)
    marked={tuple(sorted(e)) for e in marked}
    edges=defaultdict(list)
    for i,face in enumerate(faces):
        for a,b in zip(face,face[1:]+face[:1]):
            edges[tuple(sorted((a,b)))].append(i)
    cut=[]; smooth=[]
    threshold=np.cos(angle) if angle is not None else None
    valid=np.linalg.norm(normals,axis=1)>1e-10
    for e,fs in edges.items():
        if len(fs)!=2 or fs[0]==fs[1]: continue
        a,b=fs
        if e in marked or (threshold is not None and valid[a] and valid[b] and np.dot(normals[a],normals[b]) < threshold-1e-7):
            cut.append((a,b))
        elif labels[a]==labels[b]: smooth.append((a,b))
    if not cut: return np.zeros(len(faces),dtype=np.float32),0
    def components(isolated):
        parent=list(range(len(faces))); sizes=[1]*len(faces)
        def root(i):
            while parent[i]!=i:
                parent[i]=parent[parent[i]]; i=parent[i]
            return i
        for a,b in smooth:
            if a in isolated or b in isolated: continue
            a,b=root(a),root(b)
            if a!=b:
                if sizes[a]<sizes[b]: a,b=b,a
                parent[b]=a; sizes[a]+=sizes[b]
        return [root(i) for i in range(len(faces))]
    charts=components(set())
    # A non-separating cut needs an additional boundary to be representable.
    # Prefer isolating faces already touching more mandatory cuts.
    conflicts=defaultdict(int)
    for a,b in cut:
        if charts[a]==charts[b]: conflicts[a]+=1; conflicts[b]+=1
    isolated=set()
    for a,b in cut:
        if charts[a]==charts[b] and a not in isolated and b not in isolated:
            isolated.add(a if conflicts[a]>=conflicts[b] else b)
    if isolated: charts=components(isolated)
    adjacency=defaultdict(set)
    for a,b in cut:
        a,b=charts[a],charts[b]
        if a!=b: adjacency[a].add(b); adjacency[b].add(a)
    colors={}
    for a in sorted(adjacency,key=lambda x:(-len(adjacency[x]),x)):
        used={colors[b] for b in adjacency[a] if b in colors}
        color=0
        while color in used: color+=1
        colors[a]=color
    return np.asarray([colors.get(a,0) for a in charts],dtype=np.float32),len(cut)


def marked_chart_axes(faces, alignment, marked):
    """One projection axis per component separated by marked edges.

    Return chart labels and number of marked edges that do not separate charts.
    No unmarked internal edges are cut by this algorithm.
    """
    marked={tuple(sorted(e)) for e in marked}
    edges=defaultdict(list)
    for i,face in enumerate(faces):
        face=list(face)
        for a,b in zip(face,face[1:]+face[:1]):
            edges[tuple(sorted((a,b)))].append(i)
    parent=list(range(len(faces)))
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]; i=parent[i]
        return i
    for e,fs in edges.items():
        if e not in marked:
            for f in fs[1:]: parent[root(f)]=root(fs[0])
    roots=np.array([root(i) for i in range(len(faces))],dtype=np.int32)
    if not len(roots): return roots, np.zeros(0,dtype=np.float32),0
    _,charts=np.unique(roots,return_inverse=True)
    scores=np.zeros((int(charts.max())+1,3))
    np.add.at(scores,charts,np.asarray(alignment)**2)
    axes=np.argmax(scores,axis=1)[charts]
    adjacency=defaultdict(set); unresolved=0
    for e in marked:
        fs=edges.get(e,[])
        if len(fs)!=2: continue
        a,b=charts[fs[0]],charts[fs[1]]
        if a==b: unresolved+=1
        else: adjacency[a].add(b); adjacency[b].add(a)
    colors=np.zeros(len(scores),dtype=np.float32)
    assigned=set()
    for a in sorted(adjacency,key=lambda x:(-len(adjacency[x]),x)):
        used={colors[b] for b in adjacency[a] if b in assigned}
        color=0
        while color in used: color+=1
        colors[a]=color; assigned.add(a)
    return axes,colors[charts],unresolved
