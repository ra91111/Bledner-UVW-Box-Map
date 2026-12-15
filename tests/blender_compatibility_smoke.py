"""Run in Blender 4.5+ with factory startup. No existing project is modified."""
import sys
from pathlib import Path
import bpy
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import uvw_box_map as addon

assert bpy.app.version >= (4,5,0), 'Blender 4.5+ required'
addon.register()
try:
    bpy.ops.mesh.primitive_cube_add()
    obj=bpy.context.object
    assert bpy.ops.object.uvw_box_add()=={'FINISHED'}
    m=addon.get_modifier(obj)
    assert m is not None and addon.group_valid(m.node_group)
    for name in ('Size','Offset','Rotation','UV Map','Use Vertex Group','Vertex Group','Weight Threshold','Projection Mode'):
        data, prop=addon.input_binding(m,name)
        assert data.path_resolve(prop) is not None, (name,prop)
    addon.set_input(m,'Size',(2.,2.,2.))
    assert tuple(addon.get(m,'Size'))==(2.,2.,2.)
    addon.set_input(m,'UV Map','CompatUV')
    for mode in (0,1,2,4):
        addon.set_input(m,'Projection Mode',mode)
        obj.update_tag(); bpy.context.view_layer.update()
        ev=obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        uv=ev.data.uv_layers.get('CompatUV')
        assert uv is not None, f'Missing UV layer in mode {mode}'
        out=np.empty(len(ev.data.loops)*2,dtype=np.float32)
        uv.uv.foreach_get('vector',out)
        assert len(out) and np.isfinite(out).all(), f'Invalid UVs in mode {mode}'
    assert bpy.ops.object.uvw_checker_preview()=={'FINISHED'}
    preview=addon.checker_preview.find(obj)
    assert preview is not None and not preview.show_render
    addon.set_input(m,'UV Map','CompatUV2')
    assert bpy.ops.object.uvw_checker_preview(refresh=True)=={'FINISHED'}
    assert addon.checker_preview.find(obj).node_group.get(addon.checker_preview.UV_KEY)=='CompatUV2'
    obj.modifiers.remove(m)
    assert addon.UVW_PT_modifier_tools.poll(bpy.context), 'Checker cleanup panel must remain available'
    assert bpy.ops.object.uvw_checker_preview()=={'FINISHED'}
    assert addon.checker_preview.find(obj) is None
    # Orphan cleanup must not remove any still-referenced helper.
    mesh=bpy.data.meshes.new('Test UVW orphan mesh')
    orphan=bpy.data.objects.new('Test UVW orphan',mesh)
    bpy.context.scene.collection.objects.link(orphan)
    orphan['uvw_auto_normal_source']=True
    name=orphan.name
    linked_mesh=bpy.data.meshes.new('Test UVW referenced mesh')
    linked=bpy.data.objects.new('Test UVW referenced',linked_mesh)
    bpy.context.scene.collection.objects.link(linked)
    linked['uvw_auto_normal_source']=True
    ref=obj.modifiers.new('Test reference','DATA_TRANSFER'); ref.object=linked
    assert bpy.ops.object.uvw_cleanup_normal_sources()=={'FINISHED'}
    assert bpy.data.objects.get(name) is None, 'Orphan helper not removed'
    assert bpy.data.objects.get(linked.name) is not None, 'Referenced helper removed'
finally:
    addon.unregister()
# Exercise a clean second lifecycle.
addon.register(); addon.unregister()
print('Compatibility and checker smoke test passed')
