"""Windowed smoke test for an installed extension in an isolated CI user profile."""
import bpy
import sys
import traceback
from pathlib import Path

assert not bpy.app.background
bpy.context.preferences.view.show_splash = False
module = next(a.module for a in bpy.context.preferences.addons if a.module.endswith('.uvw_box_map'))
addon = sys.modules[module]
folder = Path.cwd() / 'ci-logs'
folder.mkdir(exist_ok=True)
step = 0


def escape(window):
    for value in ('PRESS', 'RELEASE'):
        window.event_simulate(type='ESC', value=value)


def run():
    global step
    try:
        ctx = bpy.context
        window = ctx.window_manager.windows[0]
        area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
        region = next(r for r in area.regions if r.type == 'WINDOW')
        with ctx.temp_override(window=window, area=area, region=region):
            obj = ctx.object
            if step == 0:
                escape(window)
                assert bpy.ops.object.uvw_box_add() == {'FINISHED'}
                panel = next(a for a in window.screen.areas if a.type == 'PROPERTIES')
                panel.spaces.active.context = 'MODIFIER'
                assert bpy.ops.object.uvw_seam_overlay(setting='SHOW') == {'FINISHED'}
            elif step in (1, 2, 3):
                mode = ('ROTATE', 'SCALE', 'MOVE')[step - 1]
                assert bpy.ops.object.uvw_box_gizmo_control(action=mode) == {'FINISHED'}
                assert addon.gizmo_mode(addon.get_modifier(obj)) == mode
                assert addon.UVW_GGT_box.poll(ctx)
                print('WINDOW gizmo', mode, flush=True)
            elif step == 4:
                bpy.ops.screen.screenshot(filepath=str(folder / 'viewport.png'))
                assert bpy.ops.object.uvw_corner_snap('INVOKE_DEFAULT', corner=0) == {'RUNNING_MODAL'}
                assert addon._corner_preview
                escape(window)
            elif step == 5:
                assert not addon._corner_preview
                assert obj.data.uv_layers.active.name == 'UVMap'
                result = bpy.ops.object.uvw_box_bake('INVOKE_DEFAULT')
                assert result == {'RUNNING_MODAL'}, result
                assert addon.get_modifier(obj)
                print('WINDOW Bake confirmation opened', flush=True)
            elif step == 6:
                bpy.ops.screen.screenshot(filepath=str(folder / 'bake-confirm.png'))
                escape(window)
            elif step == 7:
                assert addon.get_modifier(obj)
                assert len(obj.data.uv_layers) == 1
                print('WINDOW smoke passed', bpy.app.version_string, flush=True)
                bpy.ops.wm.quit_blender()
                return None
            area.tag_redraw()
            step += 1
        return 0.6
    except Exception:
        print('WINDOW failed at step', step, flush=True)
        traceback.print_exc()
        bpy.ops.wm.quit_blender()
        return None


bpy.app.timers.register(run, first_interval=1.5)
