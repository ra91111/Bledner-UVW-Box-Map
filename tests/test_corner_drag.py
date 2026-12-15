"""Headless regression tests of corner modal decisions with mocked Blender APIs."""
import ast
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
import numpy as np

class Vec(np.ndarray):
    def __new__(cls, data): return np.asarray(data, dtype=float).view(cls)
    @property
    def length_squared(self): return float(self @ self)

class Identity:
    def __matmul__(self, value): return Vec(value)
    def transposed(self): return self
    def inverted_safe(self): return self

class Region:
    x=y=0
    def as_pointer(self): return 1
    def tag_redraw(self): pass

class Obj:
    matrix_world=Identity()
    def as_pointer(self): return 2
    def update_tag(self): pass

class CornerTests(unittest.TestCase):
    def setUp(self):
        source=Path(__file__).resolve().parents[1]/'uvw_box_map'/'__init__.py'
        node=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.ClassDef) and n.name=='UVW_OT_corner_snap')
        self.preview={}; self.mod={'Offset':(0.,0.,0.),'Size':(2.,2.,2.)}
        view=NS(location_3d_to_region_2d=lambda r,v,p:Vec(p[:2]),region_2d_to_location_3d=lambda r,v,p,depth:Vec((*p,depth[2])),region_2d_to_origin_3d=lambda r,v,p:Vec((*p,10.)),region_2d_to_vector_3d=lambda *a:Vec((0.,0.,-1.)))
        def set_input(m,k,v):
            v=tuple(v); changed=m[k]!=v; m[k]=v; return changed
        scope={'bpy':NS(types=NS(Operator=object),props=NS(IntProperty=lambda **kw:None)),'Vector':Vec,'Euler':lambda *a:NS(to_matrix=Identity),'get':lambda m,k: m.get(k,(0,0,0)),'get_modifier':lambda obj:self.mod,'projection_corners':lambda m:[(1,1,1)],'ADDON_ID':'test','view3d_utils':view,'_corner_preview':self.preview,'set_input':set_input,'redraw':lambda:None}
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),scope)
        self.op=scope['UVW_OT_corner_snap'](); self.op.corner=0
        self.prefs=NS(corner_action='MOVE',corner_target='VERTEX')
        self.c=NS(object=Obj(),region=Region(),region_data=NS(is_perspective=True),preferences=NS(addons={'test':NS(preferences=self.prefs)}),window_manager=NS(modal_handler_add=lambda op:None),space_data=NS(overlay=NS(grid_scale=10.)))
        self.op.vertex_target=lambda *a:None
    def event(self,x=0,y=0,kind='MOUSEMOVE',value='NOTHING',shift=False,ctrl=False):
        return NS(mouse_x=x,mouse_y=y,type=kind,value=value,shift=shift,ctrl=ctrl)
    def start(self): self.assertEqual(self.op.invoke(self.c,self.event(1,1)),{'RUNNING_MODAL'})
    def test_free_drag_release(self):
        self.start(); self.op.modal(self.c,self.event(4,6)); self.assertEqual(self.mod['Offset'],(3.,5.,0.)); self.assertFalse(self.preview[1][2]); self.assertEqual(self.op.modal(self.c,self.event(4,6,'LEFTMOUSE','RELEASE')),{'FINISHED'}); self.assertFalse(self.preview)
    def test_snap_then_free_and_cancel(self):
        self.start(); self.op.vertex_target=lambda *a:Vec((7,8,9)); self.op.modal(self.c,self.event(4,6)); self.assertEqual(self.mod['Offset'],(6.,7.,8.)); self.assertTrue(self.preview[1][2]); self.op.modal(self.c,self.event(4,6,shift=True)); self.assertEqual(self.mod['Offset'],(3.,5.,0.)); self.assertFalse(self.preview[1][2]); self.op.modal(self.c,self.event(kind='ESC')); self.assertEqual(self.mod['Offset'],(0.,0.,0.)); self.assertFalse(self.preview)
    def test_fit_preserves_opposite_corner(self):
        self.prefs.corner_action='FIT'; self.start(); self.op.modal(self.c,self.event(4,6)); self.assertEqual(self.mod['Size'],(5.,7.,2.)); self.assertEqual(self.mod['Offset'],(1.5,2.5,0.)); self.op.modal(self.c,self.event(kind='ESC')); self.assertEqual(self.mod['Size'],(2.,2.,2.))
    def test_ctrl_switches_to_grid(self):
        self.start(); self.op.grid_target=lambda *a:Vec((5,5,0)); self.op.modal(self.c,self.event(4,6,ctrl=True)); self.assertEqual(self.mod['Offset'],(4.,4.,-1.)); self.assertTrue(self.preview[1][2])
    def test_no_drag(self):
        self.start(); self.assertEqual(self.op.modal(self.c,self.event(1,1,'LEFTMOUSE','RELEASE')),{'CANCELLED'}); self.assertFalse(self.preview)

if __name__=='__main__': unittest.main()
