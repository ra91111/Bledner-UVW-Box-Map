"""Run in a fresh Blender process with factory settings."""
from pathlib import Path
import sys
import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import uvw_box_map as addon


def coords(obj):
    graph = bpy.context.evaluated_depsgraph_get()
    mesh = obj.evaluated_get(graph).data
    return np.array([tuple(x.vector) for x in mesh.uv_layers['UVMap'].uv])


def islands():
    bpy.ops.mesh.primitive_plane_add()
    obj = bpy.context.object
    assert bpy.ops.object.uvw_box_add() == {'FINISHED'}
    initial = coords(obj)
    assert np.ptp(initial[:, 0]) > 0.01
    tri = obj.modifiers.new('Downstream', 'TRIANGULATE')
    assert len(coords(obj)) == 6  # Prime the graph with changed topology.
    assert bpy.ops.object.uvw_island_transform(action='FLIP_U') == {'FINISHED'}
    assert tri.show_viewport and len(coords(obj)) == 6
    tri.show_viewport = False
    expected = initial.copy()
    expected[:, 0] = initial[:, 0].min() + initial[:, 0].max() - initial[:, 0]
    np.testing.assert_allclose(coords(obj), expected, atol=1e-6)
    assert bpy.ops.object.uvw_island_transform(action='RESET') == {'FINISHED'}
    np.testing.assert_allclose(coords(obj), initial, atol=1e-6)
    print('PASS numerical island flip with primed triangulation')


def cleanup():
    obj = bpy.context.object
    assert bpy.ops.object.uvw_auto_plane_transfer() == {'FINISHED'}
    group = obj.modifiers[-1].object.users_collection[0]
    name = group.name
    scene = bpy.context.scene
    ordinary = bpy.data.collections.new('Artist collection')
    scene.collection.children.link(ordinary)
    child = bpy.data.collections.new('Keep this child')
    group.children.link(child)
    bpy.data.objects.remove(obj, do_unlink=True)
    assert bpy.ops.object.uvw_cleanup_normal_sources() == {'FINISHED'}
    assert not group.objects and group.children.get(child.name)
    bpy.data.collections.remove(child)
    assert bpy.ops.object.uvw_cleanup_normal_sources() == {'FINISHED'}
    assert bpy.data.collections.get(name) is None
    assert scene.collection.children.get(ordinary.name)
    print('PASS helper cleanup and unrelated collection retention')


def cache():
    addon.invalidate_seam_cache()
    key = (-1, 0)
    addon._seam_pending[key] = -1
    assert addon.refresh_seam_queue() is None
    assert key in addon._seam_retry and key not in addon._seam_cache
    for i in range(9):
        addon.cache_seam_result((i,), (None, None))
    assert len(addon._seam_cache) == 8 and (0,) not in addon._seam_cache
    addon.invalidate_seam_cache()
    assert not addon._seam_retry
    print('PASS missing viewport, bounded cache and invalidation')


addon.register()
try:
    islands()
    cleanup()
    cache()
finally:
    addon.unregister()
