"""Standalone group membership and masked island regressions."""
import unittest
import types
import numpy as np
from test_algorithms import Mesh, island

class GroupTests(unittest.TestCase):
    def setUp(self):
        faces=[[0,1,2,3],[1,4,5,2]]
        self.mesh=Mesh(faces)
        for p,face in zip(self.mesh.polygons,faces): p.vertices=face
        self.mesh.vertices=[types.SimpleNamespace(index=i,groups=[types.SimpleNamespace(group=2,weight=w)] if w is not None else []) for i,w in enumerate([1.,1.,.5,1.,None,0.])]
        self.uv=np.array([(0,0),(1,0),(1,1),(0,1),(1,0),(2,0),(2,1),(1,1)],float)
    def test_complete_faces_only(self):
        np.testing.assert_array_equal(island.group_faces(self.mesh,2),[True,False])
    def test_threshold_strict(self):
        np.testing.assert_array_equal(island.group_faces(self.mesh,2,.5),[False,False])
    def test_invert(self):
        np.testing.assert_array_equal(island.group_faces(self.mesh,2,0,True),[False,True])
    def test_empty(self):
        np.testing.assert_array_equal(island.group_faces(self.mesh,99),[False,False])
    def test_empty_mesh(self):
        mesh=Mesh([]); mesh.vertices=[]
        self.assertEqual(len(island.group_faces(mesh,2)),0)
    def test_mixed_faces_matches_reference(self):
        rng=np.random.default_rng(42)
        faces=[rng.choice(60,int(rng.integers(3,8)),replace=False).tolist() for _ in range(150)]
        mesh=Mesh(faces)
        weights=rng.choice([0.,.25,.5,1.],60)
        mesh.vertices=[types.SimpleNamespace(index=i,groups=[types.SimpleNamespace(group=2,weight=w)]) for i,w in enumerate(weights)]
        for threshold in (0.,.25,.5,1.):
            expected=np.array([all(np.float32(weights[i])>np.float32(threshold) for i in f) for f in faces])
            np.testing.assert_array_equal(island.group_faces(mesh,2,threshold),expected)
            np.testing.assert_array_equal(island.group_faces(mesh,2,threshold,True),~expected)
    def test_island_boundary(self):
        self.assertEqual(island.islands(self.mesh,self.uv,face_mask=[True,False]),[list(range(4))])
        self.assertEqual(island.islands(self.mesh,self.uv,face_mask=[False,True]),[list(range(4,8))])
        self.assertEqual(island.islands(self.mesh,self.uv,face_mask=[False,False]),[])
        self.assertEqual(island.islands(self.mesh,self.uv,face_mask=[True,True]),[list(range(8))])
    def test_direction_split_boundary(self):
        self.assertEqual(island.islands(self.mesh,self.uv,split=True,face_mask=[True,False]),[list(range(4))])
if __name__=='__main__': unittest.main()
