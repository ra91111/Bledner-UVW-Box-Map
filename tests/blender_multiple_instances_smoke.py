"""Run with Blender 4.5+: blender -b --factory-startup --python-exit-code 1 --python tests/blender_multiple_instances_smoke.py"""
import sys
from pathlib import Path
import bpy
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import uvw_box_map as addon
mesh=bpy.data.meshes.new('Two regions')
mesh.from_pydata([(0,0,0),(1,0,0),(1,1,0),(0,1,0),(2,0,0),(2,1,0)],[],[(0,1,2,3),(1,4,5,2)])
mesh.update()
obj=bpy.data.objects.new('Two regions',mesh); bpy.context.collection.objects.link(obj)
bpy.context.view_layer.objects.active=obj; obj.select_set(True)
uv=mesh.uv_layers.new(name='UVMap'); uv.uv.foreach_set('vector',np.arange(16,dtype=np.float32)*.1+4)
left=obj.vertex_groups.new(name='Left'); left.add([0,1,2,3],1.,'REPLACE')
right=obj.vertex_groups.new(name='Right'); right.add([1,4,5,2],1.,'REPLACE')
addon.register()
try:
    assert bpy.ops.object.uvw_box_add()=={'FINISHED'}; a=addon.get_modifier(obj)
    assert bpy.ops.object.uvw_box_add()=={'FINISHED'}; b=addon.get_modifier(obj)
    assert a!=b and len(addon.box_modifiers(obj))==2
    assert not addon.instance_conflict(obj,a)
    for mod,group,size in ((a,left,1.),(b,right,2.)):
        for name,value in (('UV Map','UVMap'),('Projection Mode',4),('Plane Axis',0),('Size',(size,size,size)),('Offset',(0.,0.,0.)),('Use Vertex Group',True),('Vertex Group',group.name)):
            addon.set_input(mod,name,value)
    def result():
        obj.update_tag(); bpy.context.view_layer.update()
        ev=obj.evaluated_get(bpy.context.evaluated_depsgraph_get()); data=ev.data.uv_layers['UVMap']
        out=np.empty(16,dtype=np.float32); data.uv.foreach_get('vector',out); return out
    both=result(); b.show_viewport=False; left_only=result(); b.show_viewport=True; a.show_viewport=False; right_only=result(); a.show_viewport=True
    np.testing.assert_allclose(both[:8],left_only[:8]); np.testing.assert_allclose(both[8:],right_only[8:])
    addon.select_modifier(obj,b); addon.set_input(b,'Size',(4.,4.,4.)); changed=result()
    np.testing.assert_allclose(changed[:8],both[:8]); assert not np.allclose(changed[8:],both[8:])
    assert tuple(addon.get(a,'Size'))==(1.,1.,1.)
    assert bpy.ops.object.uvw_island_transform(action='FLIP_U')=={'FINISHED'}
    flipped=result(); np.testing.assert_allclose(flipped[:8],changed[:8]); assert not np.allclose(flipped[8:],changed[8:])
    print('Multiple UVW instances smoke test passed')
finally: addon.unregister()
