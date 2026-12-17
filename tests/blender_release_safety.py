"""Run in a fresh factory startup process."""
import sys
import tempfile
from pathlib import Path
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import uvw_box_map as addon

def cube():
    bpy.ops.mesh.primitive_cube_add()
    obj = bpy.context.object
    assert bpy.ops.object.uvw_box_add() == {'FINISHED'}
    return obj, addon.get_modifier(obj)

addon.register()
try:
    obj, mapping = cube()
    obj.shape_key_add(name='Basis')
    obj.shape_key_add(name='Target')
    assert bpy.ops.object.uvw_box_bake() == {'CANCELLED'}
    assert addon.get_modifier(obj) == mapping
    assert len(obj.data.shape_keys.key_blocks) == 2
    assert bpy.ops.object.uvw_checker_preview() == {'FINISHED'}
    other, second = cube()
    assert bpy.ops.object.uvw_checker_preview() == {'FINISHED'}
    assert bpy.ops.object.uvw_clear_checkers() == {'FINISHED'}
    assert all(not addon.checker_preview.find(o) for o in (obj, other))
    assert addon.get_modifier(other) == second
    group = second.node_group
    name = group.name
    group['uvw_projection_revision'] = -1
    assert bpy.ops.object.uvw_box_upgrade() == {'FINISHED'}
    assert mapping.node_group == group and second.node_group != group
    downstream = other.modifiers.new('Downstream', 'TRIANGULATE')
    assert bpy.ops.object.uvw_island_transform(action='FLIP_U') == {'FINISHED'}
    assert downstream.show_viewport
    assert bpy.ops.object.uvw_island_transform(action='RESET') == {'FINISHED'}
    bpy.context.view_layer.objects.active = obj
    assert bpy.ops.object.uvw_box_upgrade() == {'FINISHED'}
    assert bpy.data.node_groups.get(name) is None
    bpy.ops.mesh.primitive_plane_add()
    plane = bpy.context.object
    plane.data.vertices[0].co.z = 0.3
    plane.data.update()
    plane.name = 'Тест' * 7
    assert bpy.ops.object.uvw_box_add() == {'FINISHED'}
    assert bpy.ops.object.uvw_auto_plane_transfer(direction='X') == {'FINISHED'}
    helper = plane.modifiers[-1].object
    assert helper.users_collection[0].get('uvw_helper_collection')
    assert len(helper.name.encode()) <= 63
    def verify():
        obj = bpy.context.object
        deps = bpy.context.evaluated_depsgraph_get()
        evaluated = obj.evaluated_get(deps)
        normals = [tuple(n.vector) for n in evaluated.data.corner_normals]
        print('Transferred normals', normals)
        assert len(normals) == 4 and all(n[0] > .99 for n in normals)
        assert obj.modifiers[-1].object.users_collection[0].get("uvw_helper_collection")
    verify()
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / 'helpers.blend')
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
        verify()
finally:
    addon.unregister()
print('Release safety checks passed')
