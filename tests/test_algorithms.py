"""Standalone UV regression tests; no Blender install required. Requires NumPy."""
import importlib.util
import math
from pathlib import Path
import sys
import types
import unittest
import numpy as np

ROOT=Path(__file__).resolve().parents[1]/'uvw_box_map'
sys.modules.setdefault('bpy',types.ModuleType('bpy'))
def load(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/(name+'.py'))
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod
island=load('island_tools'); pipe=load('pipe_mapping'); seam=load('live_seams')
class Collection(list):
    def foreach_get(self,key,out): out[:]=np.asarray([getattr(e,key) for e in self]).ravel()
class Mesh:
    def __init__(self,faces):
        self.polygons=Collection(); self.loops=Collection(); edges={}
        for i,f in enumerate(faces):
            start=len(self.loops)
            self.polygons.append(types.SimpleNamespace(index=i,loop_indices=range(start,start+len(f)),loop_start=start,loop_total=len(f)))
            for x,y in zip(f,f[1:]+f[:1]):
                k=tuple(sorted((x,y))); e=edges.setdefault(k,len(edges)); self.loops.append(types.SimpleNamespace(vertex_index=x,edge_index=e))
class Tests(unittest.TestCase):
    def test_islands(self):
        m=Mesh([[0,1,2,3],[1,4,5,2]])
        uv=np.array([(0,0),(1,0),(1,1),(0,1),(1,0),(2,0),(2,1),(1,1)],float)
        self.assertEqual(island.islands(m,uv),[list(range(8))])
        uv[4:]+=1
        self.assertEqual(island.islands(m,uv),[list(range(4)),list(range(4,8))])
    def test_nonmanifold_tolerance(self):
        m=Mesh([[0,1,2],[1,0,3],[0,1,4]])
        uv=np.array([(l.vertex_index,0.) for l in m.loops]); uv[3:6]+=7e-6; uv[6:]+=14e-6
        self.assertEqual(island.islands(m,uv),[list(range(9))])
    def test_packing(self):
        bounds=[(np.array([0.,0.]),np.array([2.,1.])),(np.array([-2.,-3.]),np.array([1.,1.]))]
        offsets=island.packed_offsets(bounds,.02,True)
        self.assertGreaterEqual((bounds[1][0]+offsets[1])[0],(bounds[0][1]+offsets[0])[0]+.0199)
    def test_pipe(self):
        n=8; rings=4
        pts=[(math.cos(j*2*math.pi/n)+.02*k*k,math.sin(j*2*math.pi/n),k*.2) for k in range(rings) for j in range(n)]
        faces=[[k*n+j,k*n+(j+1)%n,(k+1)*n+(j+1)%n,(k+1)*n+j] for k in range(rings-1) for j in range(n)]
        for opts in ({},{'seam_direction':(1,0,0)},{'seam_strategy':'BALANCED'},{'seam_strategy':'LOW_STRETCH'},{'seam_strategy':'INSIDE'},{'marked_edges':{(0,n)}}):
            uv,norm=pipe.tube_coordinates(pts,faces,True,**opts)
            self.assertEqual(np.asarray(uv).shape,(len(faces),4,3))
            self.assertTrue(np.isfinite(uv).all()); self.assertTrue(np.isfinite(norm).all())
    def test_empty(self):
        self.assertEqual(island.islands(Mesh([]),np.empty((0,2))),[])
        self.assertEqual(len(seam.seam_edges(np.array([]),np.array([]),np.array([]),np.empty((0,2)))),0)
if __name__=='__main__': unittest.main()
