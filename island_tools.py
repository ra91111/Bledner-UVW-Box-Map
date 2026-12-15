# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
import numpy as np
import math

ATTRS = ('uvw_island_affine_u_v1', 'uvw_island_affine_v_v1')

def face_axis(points):
    # Dominant in-plane UV direction. Near-square faces are ambiguous.
    q = points - points.mean(axis=0)
    vals, vecs = np.linalg.eigh(q.T @ q)
    if vals[-1] < 1e-15 or vals[0] > .72 * vals[-1]:
        return None
    return vecs[:, -1]

def group_faces(mesh, group_index, threshold=0.0, invert=False):
    # Match the Geometry Nodes POINT > threshold -> BOOLEAN FACE conversion.
    member=np.zeros(len(mesh.vertices),dtype=bool)
    threshold=np.float32(threshold)
    for v in mesh.vertices:
        member[v.index]=any(g.group==group_index and np.float32(g.weight)>threshold for g in v.groups)
    # Vectorized complete-face membership; preserve empty face semantics.
    totals=np.empty(len(mesh.polygons),dtype=np.int32)
    mesh.polygons.foreach_get('loop_total',totals)
    indices=np.empty(len(mesh.loops),dtype=np.int32)
    mesh.loops.foreach_get('vertex_index',indices)
    prefix=np.empty(len(indices)+1,dtype=np.int64); prefix[0]=0
    np.cumsum(~member[indices],dtype=np.int64,out=prefix[1:])
    ends=np.cumsum(totals,dtype=np.int64)
    mask=(prefix[ends]-prefix[ends-totals])==0
    return ~mask if invert else mask


def islands(mesh, uv, split=False, threshold=math.pi/4, face_mask=None):
    # Read RNA collections in bulk, then compare manifold edge UVs in batches.
    # Non-manifold edges retain the original all-pairs tolerance semantics.
    nfaces=len(mesh.polygons); n=len(mesh.loops)
    if not n: return []
    if face_mask is not None:
        face_mask=np.asarray(face_mask,dtype=bool)
        if face_mask.shape!=(nfaces,): raise ValueError("Invalid face mask")
    parent=list(range(nfaces)); sizes=[1]*nfaces
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]; i=parent[i]
        return i
    def union(a,b):
        a,b=root(a),root(b)
        if a==b: return
        if sizes[a]<sizes[b]: a,b=b,a
        parent[b]=a; sizes[a]+=sizes[b]
    vertices=np.empty(n,dtype=np.int32); edge_ids=np.empty(n,dtype=np.int32)
    starts=np.empty(nfaces,dtype=np.int32); totals=np.empty(nfaces,dtype=np.int32)
    mesh.loops.foreach_get('vertex_index',vertices)
    mesh.loops.foreach_get('edge_index',edge_ids)
    mesh.polygons.foreach_get('loop_start',starts)
    mesh.polygons.foreach_get('loop_total',totals)
    face_ids=np.repeat(np.arange(nfaces,dtype=np.int32),totals)
    nxt=np.arange(n,dtype=np.int32)+1; nxt[starts+totals-1]=starts
    forward=vertices<=vertices[nxt]
    a=np.where(forward,np.arange(n,dtype=np.int32),nxt)
    b=np.where(forward,nxt,np.arange(n,dtype=np.int32))
    order=np.argsort(edge_ids,kind='stable'); sorted_edges=edge_ids[order]
    groups=np.r_[0,np.flatnonzero(sorted_edges[1:]!=sorted_edges[:-1])+1,n]
    counts=np.diff(groups); pairs=groups[:-1][counts==2]
    x,y=order[pairs],order[pairs+1]
    ok=(np.abs(uv[a[x]]-uv[a[y]])<=1e-5).all(axis=1)&(np.abs(uv[b[x]]-uv[b[y]])<=1e-5).all(axis=1)
    # Sort in original face/loop order for deterministic ambiguous-axis flooding.
    matches=[(int(i),int(j)) for i,j in zip(y[ok],x[ok])]
    for first,last in zip(groups[:-1][counts>2],groups[1:][counts>2]):
        group=order[first:last]
        for k,i in enumerate(group):
            prev=group[:k]
            good=(np.abs(uv[a[prev]]-uv[a[i]])<=1e-5).all(axis=1)&(np.abs(uv[b[prev]]-uv[b[i]])<=1e-5).all(axis=1)
            matches.extend((int(i),int(j)) for j in prev[good])
    matches.sort()
    links=[(int(face_ids[i]),int(face_ids[j])) for i,j in matches]
    if face_mask is not None:
        links=[(i,j) for i,j in links if face_mask[i] and face_mask[j]]
    if split:
        from collections import deque
        axes=[face_axis(uv[start:start+total]) for start,total in zip(starts,totals)]
        neighbors=[[] for _ in parent]
        for i,j in links: neighbors[i].append(j); neighbors[j].append(i)
        queue=deque(i for i,axis in enumerate(axes) if axis is not None)
        while queue:
            i=queue.popleft()
            for j in neighbors[i]:
                if axes[j] is None: axes[j]=axes[i]; queue.append(j)
        limit=math.cos(threshold)
        for i,j in links:
            if axes[i] is None or axes[j] is None or abs(float(axes[i]@axes[j]))>=limit-1e-8: union(i,j)
    else:
        for i,j in links: union(i,j)
    result={}
    for i,(start,total) in enumerate(zip(starts,totals)):
        if face_mask is not None and not face_mask[i]: continue
        result.setdefault(root(i),[]).extend(range(int(start),int(start+total)))
    return list(result.values())

def packed_offsets(bounds, padding, vertical=False):
    # One row/column of bounding boxes: no rescaling and no inter-island overlap.
    cursor=0.; offsets=[]
    axis=0 if vertical else 1
    for lo,hi in bounds:
        t=-lo.copy(); t[axis]+=cursor
        offsets.append(t)
        cursor+=float(hi[axis]-lo[axis])+max(float(padding),1e-5)
    return offsets

def transform(points, xyz, mode):
    center = (points.min(axis=0)+points.max(axis=0))*.5
    if mode == 'FLIP_U': r=np.diag([-1.,1.])
    elif mode == 'FLIP_V': r=np.diag([1.,-1.])
    else:
        # Principal direction from unique UV coordinates, not face count.
        unique=np.unique(np.round(points,7),axis=0)
        if len(unique)<2: return np.eye(2),np.zeros(2)
        q=unique-unique.mean(axis=0)
        vals,vecs=np.linalg.eigh(q.T@q)
        if vals[-1]<1e-15: return np.eye(2),np.zeros(2)
        axis=vecs[:,-1]
        if vals[0] > .95*vals[-1]:
            axis=np.array([0.,1.]) if mode=='VERTICAL' else np.array([1.,0.])
        # Resolve 180-degree ambiguity against dominant local-space direction.
        direction=(xyz-xyz.mean(axis=0)).T @ ((points-points.mean(axis=0))@axis)
        k=int(np.argmax(np.abs(direction)))
        if direction[k]<-1e-10 or (abs(direction[k])<=1e-10 and axis[np.argmax(np.abs(axis))]<0): axis=-axis
        angle=(math.pi/2 if mode=='VERTICAL' else 0.)-math.atan2(axis[1],axis[0])
        c,s=math.cos(angle),math.sin(angle); r=np.array([[c,-s],[s,c]])
    return r,center-r@center

def apply(obj, modifier, context, mode, uv_name, split=False, threshold=math.pi/4, pack=False, padding=.02, face_mask=None, attr_names=ATTRS, allowed_previous=None):
    mesh=obj.data
    if mesh.users>1: raise ValueError('Make mesh data single-user first')
    if face_mask is not None:
        face_mask=np.asarray(face_mask,dtype=bool)
        if face_mask.shape!=(len(mesh.polygons),): raise ValueError('Invalid face mask')
        if not face_mask.any(): return 0
    if mode=='RESET' and face_mask is not None:
        totals=np.empty(len(mesh.polygons),dtype=np.int32); mesh.polygons.foreach_get('loop_total',totals)
        selected=np.repeat(face_mask,totals)
        for i,name in enumerate(attr_names):
            a=mesh.attributes.get(name)
            if a:
                if a.domain!='CORNER' or a.data_type!='FLOAT_VECTOR': raise ValueError('Conflicting UV orientation attribute')
                arr=np.empty(len(mesh.loops)*3,dtype=np.float32); a.data.foreach_get('vector',arr)
                arr=arr.reshape(-1,3); arr[selected]=(1,0,0) if i==0 else (0,1,0)
                a.data.foreach_set('vector',arr.ravel())
        mesh.update(); obj.update_tag(); return 0
    if mode=='RESET':
        for name in attr_names:
            a=mesh.attributes.get(name)
            if a: mesh.attributes.remove(a)
        mesh.update(); obj.update_tag(); return 0
    mods=list(obj.modifiers); index=mods.index(modifier)
    if any(m.show_viewport and not (allowed_previous and allowed_previous(m)) for m in mods[:index]): raise ValueError('Move UVW Box Map above other enabled modifiers first')
    if not modifier.show_viewport: raise ValueError('Enable UVW Box Map in the viewport first')
    disabled=[m for m in mods[index+1:] if m.show_viewport]
    try:
        for m in disabled: m.show_viewport=False
        context.view_layer.update()
        ev=obj.evaluated_get(context.evaluated_depsgraph_get()); em=ev.data
        if len(em.loops)!=len(mesh.loops) or len(em.polygons)!=len(mesh.polygons): raise ValueError('Mapping changed mesh topology')
        layer=em.uv_layers.get(uv_name)
        if not layer: raise ValueError('Target UV map missing on evaluated mesh')
        uv=np.empty(len(em.loops)*2,dtype=np.float32); layer.uv.foreach_get('vector',uv); uv=uv.reshape(-1,2).astype(float)
        groups=islands(em,uv,split and mode in {'VERTICAL','HORIZONTAL'},threshold,face_mask=face_mask)
        vi=np.empty(len(mesh.loops),dtype=np.int32); mesh.loops.foreach_get('vertex_index',vi)
        xyz=np.empty(len(mesh.vertices)*3,dtype=np.float32); mesh.vertices.foreach_get('co',xyz); xyz=xyz.reshape(-1,3)[vi]
    finally:
        for m in disabled: m.show_viewport=True
        context.view_layer.update()
    n=len(mesh.loops); old=np.zeros((n,2,3),dtype=np.float32); old[:,0,0]=1; old[:,1,1]=1
    for i,name in enumerate(attr_names):
        a=mesh.attributes.get(name)
        if a:
            if a.domain!='CORNER' or a.data_type!='FLOAT_VECTOR': raise ValueError('Conflicting UV orientation attribute')
            arr=np.empty(n*3,dtype=np.float32); a.data.foreach_get('vector',arr); old[:,i,:]=arr.reshape(-1,3)
    new=old.copy() if face_mask is not None else np.empty_like(old)
    transforms=[]; bounds=[]
    for group in groups:
        ids=np.asarray(group,dtype=np.intp); r,t=transform(uv[ids],xyz[ids],mode)
        points=uv[ids]@r.T+t
        transforms.append((ids,r,t)); bounds.append((points.min(axis=0),points.max(axis=0)))
    offsets=packed_offsets(bounds,padding,mode=='VERTICAL') if pack and mode in {'VERTICAL','HORIZONTAL'} else [np.zeros(2) for _ in transforms]
    for (ids,r,t),offset in zip(transforms,offsets):
        new[ids]=r@old[ids]; new[ids,:,2]+=t+offset
    for i,name in enumerate(attr_names):
        a=mesh.attributes.get(name) or mesh.attributes.new(name,'FLOAT_VECTOR','CORNER')
        a.data.foreach_set('vector',np.ascontiguousarray(new[:,i,:]).ravel())
    mesh.update(); obj.update_tag(); return len(groups)
