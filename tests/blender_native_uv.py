"""Run with --background --factory-startup --python-exit-code 1."""
from pathlib import Path
import sys
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import uvw_box_map as addon


def cube():
    bpy.ops.mesh.primitive_cube_add()
    obj = bpy.context.object
    obj.data.uv_layers.remove(obj.data.uv_layers.active)
    return obj


def add(obj, target):
    assert bpy.ops.object.uvw_box_add() == {'FINISHED'}
    mod = addon.get_modifier(obj)
    assert addon.get(mod, 'UV Map') == target
    assert mod.show_in_editmode and mod.show_on_cage
    return mod


addon.register()
try:
    obj = cube()
    mod = add(obj, 'UVMap')
    assert len(obj.data.uv_layers) == 1
    for mode in ('OBJECT', 'EDIT', 'OBJECT'):
        bpy.ops.object.mode_set(mode=mode)
        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        evaluated = obj.evaluated_get(deps)
        mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=deps)
        try:
            values = [v.vector.x for v in mesh.uv_layers['UVMap'].uv]
            assert len(values) == len(mesh.loops) and max(values) > min(values)
        finally:
            evaluated.to_mesh_clear()
    # Simulate the raw modifier UI, which bypasses the input adapter.
    obj.data.attributes.new('ArtistMask', 'FLOAT', 'POINT')
    for unsafe in ('ArtistMask', ' ', ''):
        addon.modifier_compat.write(mod, addon.sockets(mod)['UV Map'], unsafe)
        assert bpy.ops.object.uvw_box_bake() == {'CANCELLED'}
        assert addon.get_modifier(obj) == mod
        assert obj.data.attributes['ArtistMask'].domain == 'POINT'
    obj = cube()
    obj.data.attributes.new('UVMap', 'FLOAT', 'POINT')
    add(obj, 'UVMap.001')
    assert obj.data.attributes['UVMap'].domain == 'POINT'
    assert obj.data.uv_layers.active.name == 'UVMap.001'
    obj = cube()
    bpy.context.collection.objects.link(obj.copy())
    add(obj, 'UVMap')
    assert not obj.data.uv_layers
    obj = cube()
    layer = obj.data.uv_layers.new(name='Existing')
    layer.uv[0].vector = (.25, .75)
    add(obj, 'Existing')
    add(obj, 'Existing')
    assert len(obj.data.uv_layers) == 1
    assert tuple(obj.data.uv_layers.active.uv[0].vector) == (.25, .75)
finally:
    addon.unregister()
print('Native UV regression checks passed')
