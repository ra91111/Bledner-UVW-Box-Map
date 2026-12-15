"""Release-gating safety regressions for UV target names.

Both cases reproduce known defects in 1.0.73. Run in a fresh Blender process:
blender -b --factory-startup --python-exit-code 1 --python tests/blender_uv_target_safety.py
"""
from pathlib import Path
import sys
import traceback

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import uvw_box_map as addon


def cube_with_mapping():
    bpy.ops.mesh.primitive_cube_add()
    obj = bpy.context.object
    assert bpy.ops.object.uvw_box_add() == {'FINISHED'}
    return obj, addon.get_modifier(obj)


def check_artist_mask(mesh):
    attr = mesh.attributes.get('ArtistMask')
    assert attr is not None, 'Existing attribute disappeared'
    assert (attr.domain, attr.data_type) == ('POINT', 'FLOAT'), (
        f'ArtistMask changed from POINT/FLOAT to {attr.domain}/{attr.data_type}'
    )
    values = np.empty(len(attr.data), dtype=np.float32)
    attr.data.foreach_get('value', values)
    np.testing.assert_array_equal(values, np.full(len(values), .75, dtype=np.float32))


def collision():
    obj, modifier = cube_with_mapping()
    attr = obj.data.attributes.new('ArtistMask', 'FLOAT', 'POINT')
    attr.data.foreach_set('value', np.full(len(attr.data), .75, dtype=np.float32))

    # A validated input adapter may reject an unsafe name immediately.
    try:
        addon.set_input(modifier, 'UV Map', 'ArtistMask')
    except (ValueError, RuntimeError):
        assert addon.get(modifier, 'UV Map') != 'ArtistMask'
        check_artist_mask(obj.data)
        return
    if addon.get(modifier, 'UV Map') != 'ArtistMask':
        check_artist_mask(obj.data)
        return

    obj.update_tag()
    bpy.context.view_layer.update()
    errors = []
    try:
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        check_artist_mask(evaluated.data)
    except AssertionError as exc:
        errors.append(f'Evaluated mesh: {exc}')

    # Test the bake independently, even if the evaluated check failed.
    try:
        result = bpy.ops.object.uvw_box_bake()
    except RuntimeError:
        result = {'CANCELLED'}
    try:
        check_artist_mask(obj.data)
        assert result == {'CANCELLED'}, f'Unsafe bake returned {result}'
        assert addon.get_modifier(obj) is not None, 'Rejected bake removed the modifier'
    except AssertionError as exc:
        errors.append(f'Baked mesh: {exc}')
    assert not errors, '; '.join(errors)


def empty_target():
    obj, modifier = cube_with_mapping()
    for invalid_name in ('', '   '):
        try:
            addon.set_input(modifier, 'UV Map', invalid_name)
        except (ValueError, RuntimeError):
            assert addon.get(modifier, 'UV Map').strip()
            continue
        if addon.get(modifier, 'UV Map').strip():
            continue
        try:
            result = bpy.ops.object.uvw_box_bake()
        except RuntimeError:
            result = {'CANCELLED'}
        assert result == {'CANCELLED'}, f'Blank-target bake returned {result}'
        assert addon.get_modifier(obj) is not None, 'Rejected bake removed the modifier'


addon.register()
failures = []
try:
    for label, fn in (
        ('Protect existing non-UV attributes', collision),
        ('Reject empty/whitespace UV target without consuming modifier', empty_target),
    ):
        try:
            fn()
            print(f'PASS: {label}', flush=True)
        except Exception:
            failures.append(label)
            print(f'FAIL: {label}', flush=True)
            traceback.print_exc()
finally:
    addon.unregister()

if failures:
    raise AssertionError(f'UV target safety regressions: {failures}')
print('UV target data-integrity checks passed')
