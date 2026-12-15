"""Run in Blender 4.5+: blender -b --factory-startup --python-exit-code 1 --python tests/blender_vertex_group_smoke.py"""
import sys
from pathlib import Path
import bpy
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import uvw_box_map as addon
mesh=bpy.data.meshes.new('Mask Test')
mesh.from_pydata([(0,0,0),(1,0,0),(1,1,0),(0,1,0),(2,0,0),(2,1,0)],[],[(0,1,2,3),(1,4,5,2)])
mesh.update()
obj=bpy.data.objects.new('Mask Test',mesh); bpy.context.collection.objects.link(obj)
uv=mesh.uv_layers.new(name='UVMap')
original=np.arange(16,dtype=np.float32)*.1+4
uv.uv.foreach_set('vector',original)
group=obj.vertex_groups.new(name='Only Left'); group.add([0,1,2,3],1.,'REPLACE')
m=obj.modifiers.new('UVW Box Map','NODES'); m.node_group=addon.group_create(); bpy.context.view_layer.update()
def setting(name,val): addon.set_input(m,name,val)
def result():
    obj.update_tag(); bpy.context.view_layer.update()
    ev=obj.evaluated_get(bpy.context.evaluated_depsgraph_get()); data=ev.data.uv_layers['UVMap']
    out=np.empty(16,dtype=np.float32); data.uv.foreach_get('vector',out); return out
setting('UV Map','UVMap'); setting('Projection Mode',4); setting('Plane Axis',0)
setting('Use Vertex Group',True); setting('Vertex Group',group.name)
a=result(); np.testing.assert_array_equal(a[8:],original[8:]); assert not np.array_equal(a[:8],original[:8])
setting('Invert Vertex Group',True); a=result(); np.testing.assert_array_equal(a[:8],original[:8]); assert not np.array_equal(a[8:],original[8:])
setting('Vertex Group','Does not exist'); np.testing.assert_array_equal(result(),original)
setting('Use Vertex Group',False); a=result(); assert not np.array_equal(a[:8],original[:8]) and not np.array_equal(a[8:],original[8:])
print('Vertex group smoke test passed')
