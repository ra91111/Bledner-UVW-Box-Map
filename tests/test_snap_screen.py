import importlib.util
from pathlib import Path
import unittest
import numpy as np

spec=importlib.util.spec_from_file_location('snap_screen',Path(__file__).resolve().parents[1]/'uvw_box_map'/'snap_screen.py')
mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

class ScreenSnapTests(unittest.TestCase):
    def test_radius_screen_space(self):
        pts,px,z=mod.project_vertices([[0,0,0],[.5,0,0]],np.eye(4),np.eye(4),800,600,56)
        np.testing.assert_array_equal(px,[[400,300],[600,300]])
        self.assertIsNone(mod.pick_vertex(pts,px,z,[445,300],30))
        np.testing.assert_array_equal(mod.pick_vertex(pts,px,z,[445,300],56)[0],[0,0,0])
    def test_depth_tie(self):
        pts,px,z=mod.project_vertices([[0,0,.7],[0,0,-.7]],np.eye(4),np.eye(4),800,600,56)
        np.testing.assert_array_equal(mod.pick_vertex(pts,px,z,[400,300],56)[0],[0,0,-.7])
    def test_world_transform_and_view_bounds(self):
        world=np.eye(4); world[0,3]=.25
        pts,px,z=mod.project_vertices([[0,0,0],[3,0,0],[0,0,2]],world,np.eye(4),800,600,56)
        np.testing.assert_array_equal(pts,[[.25,0,0]])
        np.testing.assert_array_equal(px,[[500,300]])
    def test_behind_camera(self):
        perspective=np.eye(4); perspective[3]=[0,0,-1,0]; perspective[2]=[0,0,0,0]
        pts,px,z=mod.project_vertices([[0,0,1],[0,0,-1]],np.eye(4),perspective,800,600,56)
        np.testing.assert_array_equal(pts,[[0,0,-1]])
    def test_empty(self):
        self.assertIsNone(mod.pick_vertex(*mod.project_vertices([],np.eye(4),np.eye(4),800,600,56),[0,0],56))
    def test_nearest_not_depth_first(self):
        pts,px,z=mod.project_vertices([[0,0,.7],[.02,0,-.7]],np.eye(4),np.eye(4),800,600,56)
        np.testing.assert_array_equal(mod.pick_vertex(pts,px,z,[400,300],56)[0],[0,0,.7])

if __name__=='__main__': unittest.main()
