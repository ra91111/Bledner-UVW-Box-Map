# SPDX-License-Identifier: GPL-3.0-or-later
"""Topology-based UV coordinates for open or ngon-capped quad tubes."""
from collections import defaultdict
from math import dist

def edge(a,b): return tuple(sorted((a,b)))

def tube_coordinates(points, faces, include_normalized=False, seam_direction=None, marked_edges=None, seam_strategy=None):
    incident=defaultdict(list)
    for i,f in enumerate(faces):
        for a,b in zip(f,f[1:]+f[:1]): incident[edge(a,b)].append(i)
    boundary=defaultdict(set)
    for (a,b),ids in incident.items():
        if sum(len(faces[i])==4 for i in ids)==1 and (len(ids)==1 or any(len(faces[i])!=4 for i in ids)):
            boundary[a].add(b); boundary[b].add(a)
    seeds=[]; remaining=set(boundary)
    while remaining:
        start=min(remaining); component={start}; stack=[start]
        while stack:
            for v in boundary[stack.pop()]:
                if v not in component: component.add(v); stack.append(v)
        remaining-=component
        if len(component)<3 or any(len(boundary[v])!=2 for v in component): continue
        ring=[start]; prev=None
        while True:
            v=min(boundary[ring[-1]]-{prev})
            if v==start: break
            if v in ring: break
            prev=ring[-1]; ring.append(v)
        if len(ring)==len(component): seeds.append(ring)
    def walk(ring):
        rings=[ring]; strips=[]; used=set(); seen=set(ring)
        while True:
            nxt={}; strip=[]
            for a,b in zip(ring,ring[1:]+ring[:1]):
                ids=[i for i in incident[edge(a,b)] if len(faces[i])==4 and i not in used]
                if len(ids)!=1: return rings,strips,used
                i=ids[0]; f=faces[i]; j=f.index(a)
                if f[(j+1)%4]==b: aa,bb=f[(j-1)%4],f[(j+2)%4]
                elif f[(j-1)%4]==b: aa,bb=f[(j+1)%4],f[(j+2)%4]
                else: return rings,strips,used
                if (a in nxt and nxt[a]!=aa) or (b in nxt and nxt[b]!=bb): return rings,strips,used
                nxt[a]=aa; nxt[b]=bb; strip.append(i)
            new=[nxt[v] for v in ring]
            if len(set(new))!=len(ring) or seen.intersection(new) or len(set(strip))!=len(ring): return rings,strips,used
            strips.append(strip); used.update(strip); rings.append(new); seen.update(new); ring=new
    if not seeds: raise ValueError('Pipe requires an open end or an ngon cap and continuous quad rings.')
    rings,strips,used=max((walk(r) for r in seeds),key=lambda x:len(x[2]))
    if not strips: raise ValueError('Could not trace continuous quad rings.')
    end_sets=[set(rings[0]),set(rings[-1])]
    # Accept connected triangle-fan and ngon caps, including interior cap vertices.
    # Reject leftovers attached to both ends, side edges or neither end.
    remaining=set(range(len(faces)))-used
    side_vertices=set().union(*(set(r) for r in rings))
    cap_end={}
    while remaining:
        seed=min(remaining); component={seed}; remaining.remove(seed); stack=[seed]
        while stack:
            f=faces[stack.pop()]
            for a,b in zip(f,f[1:]+f[:1]):
                for i in incident[edge(a,b)]:
                    if i in remaining:
                        remaining.remove(i); component.add(i); stack.append(i)
        vertices=set().union(*(set(faces[i]) for i in component))
        attached=vertices & side_vertices
        ends=[k for k,end in enumerate(end_sets) if attached==end]
        if len(ends)!=1 or any(len(faces[i])==4 for i in component):
            raise ValueError('Pipe requires one unbranched quad tube; unsupported faces or branches found.')
        # A cap must close the end loop and have no other boundary edges.
        cap_edges=defaultdict(int)
        for i in component:
            f=faces[i]
            for a,b in zip(f,f[1:]+f[:1]): cap_edges[edge(a,b)]+=1
        r=rings[0 if ends[0]==0 else -1]
        expected={edge(a,b) for a,b in zip(r,r[1:]+r[:1])}
        if {e for e,count in cap_edges.items() if count==1}!=expected or any(count>2 for count in cap_edges.values()):
            raise ValueError('Unsupported pipe end cap.')
        for i in component: cap_end[i]=0 if ends[0]==0 else -1
    caps=list(cap_end)
    # Pick a single longitudinal column for the seam, keeping every ring aligned.
    if seam_direction is not None or marked_edges is not None or seam_strategy is not None:
        count=len(rings[0])
        centers0=[tuple(sum(points[i][k] for i in r)/count for k in range(3)) for r in rings]
        def unit(v):
            length=sum(x*x for x in v)**.5
            return tuple(x/max(length,1e-10) for x in v)
        tangents=[unit(tuple(y-x for x,y in zip(a,b))) for a,b in zip(centers0,centers0[1:])]
        segment_lengths=[dist(a,b) for a,b in zip(centers0,centers0[1:])]
        path_length=sum(segment_lengths)
        bend_weight=sum(dist(a,b) for a,b in zip(tangents,tangents[1:]))
        def score(j):
            if seam_strategy in {'INSIDE','BALANCED'}:
                total=0.0
                for k in range(1,len(rings)-1):
                    bend=tuple(b-a for a,b in zip(tangents[k-1],tangents[k]))
                    radial=unit(tuple(a-b for a,b in zip(points[rings[k][j]],centers0[k])))
                    total+=sum(a*b for a,b in zip(bend,radial))
                if seam_strategy=='BALANCED':
                    mismatch=sum(abs(dist(points[a[j]],points[b[j]])-length) for a,b,length in zip(rings,rings[1:],segment_lengths))
                    return total/max(bend_weight,1e-8)-2*mismatch/max(path_length,1e-8)
                return total
            if seam_strategy=='LOW_STRETCH':
                return -sum(abs(dist(points[a[j]],points[b[j]])-length) for a,b,length in zip(rings,rings[1:],segment_lengths))

            if marked_edges is not None:
                return sum(edge(a[j],b[j]) in marked_edges for a,b in zip(rings,rings[1:]))
            total=0.0
            for ring,center in zip(rings,centers0):
                radial=tuple(points[ring[j]][k]-center[k] for k in range(3))
                length=sum(x*x for x in radial)**.5
                if length>1e-10: total+=sum(a*b for a,b in zip(radial,seam_direction))/length
            return total
        start=max(range(count),key=score)
        if marked_edges is not None and score(start)==0:
            raise ValueError('Mark a longitudinal edge as a seam first.')
        rings=[r[start:]+r[:start] for r in rings]
        strips=[r[start:]+r[:start] for r in strips]
    n=len(rings[0]); centers=[tuple(sum(points[v][k] for v in r)/n for k in range(3)) for r in rings]
    # Measure each ring individually so tapered tubes retain physical texel density.
    ring_u=[]
    for r in rings:
        row=[0.0]
        for j in range(n): row.append(row[-1]+dist(points[r[j]],points[r[(j+1)%n]]))
        if row[-1]<1e-8: raise ValueError('Degenerate tube circumference.')
        ring_u.append(row)
    circumference=sum(row[-1] for row in ring_u)/len(ring_u)
    u=[0.0,circumference]  # cap placement reference
    v=[0.0]
    for a,b in zip(centers,centers[1:]): v.append(v[-1]+dist(a,b))
    if v[-1]<1e-8: raise ValueError('Degenerate tube length.')
    # Use one longitudinal coordinate per ring. Independent cumulative edge
    # lengths carry bend-induced shear into every subsequent straight segment.
    # A shared circumferential template also keeps longitudinal columns straight.
    # Average physical ring widths retain the overall texture aspect ratio.
    template=[sum(row[j] for row in ring_u)/len(ring_u) for j in range(n+1)]
    def coord(k,j):
        return (template[j],v[k],circumference)
    out=[None]*len(faces)
    for k,strip in enumerate(strips):
        for j,fi in enumerate(strip):
            a,b=rings[k][j],rings[k][(j+1)%n]; c,d=rings[k+1][j],rings[k+1][(j+1)%n]
            lookup={a:coord(k,j),b:coord(k,j+1),c:coord(k+1,j),d:coord(k+1,j+1)}
            out[fi]=[lookup[x] for x in faces[fi]]
    # Bounds of the side strip only; caps must not shrink its coverage.
    side = [uv for fi in used for uv in out[fi]]
    lo = [min(uv[i] for uv in side) for i in (0,1)]
    span = [max(1e-8, max(uv[i] for uv in side)-lo[i]) for i in (0,1)]
    # Caps use a local planar basis; place beside the longitudinal strip.
    for fi in caps:
        f=faces[fi]; k=cap_end[fi]; center=centers[k]
        def sub(a,b): return tuple(x-y for x,y in zip(a,b))
        def dot(a,b): return sum(x*y for x,y in zip(a,b))
        def norm(a):
            l=dot(a,a)**.5
            if l<1e-10: raise ValueError('Degenerate cap basis.')
            return tuple(x/l for x in a)
        axis=norm(sub(centers[1],centers[0]) if k==0 else sub(centers[-1],centers[-2]))
        x=sub(points[rings[k][0]],center); x=norm(tuple(a-dot(x,axis)*b for a,b in zip(x,axis)))
        y=(axis[1]*x[2]-axis[2]*x[1],axis[2]*x[0]-axis[0]*x[2],axis[0]*x[1]-axis[1]*x[0])
        radius=max(dist(points[j],center) for j in rings[k]); shift=max(row[-1] for row in ring_u)+radius*2
        out[fi]=[(shift+dot(sub(points[j],center),x), (0 if k==0 else v[-1])+dot(sub(points[j],center),y),u[-1]) for j in f]
    if include_normalized:
        normalized = [[((u-lo[0])/span[0], (v-lo[1])/span[1], 0.0) for u,v,c in face] for face in out]
        return out, normalized
    return out
