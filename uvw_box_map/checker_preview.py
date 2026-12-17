# SPDX-License-Identifier: GPL-3.0-or-later
"""Non-destructive viewport-only checker material override."""
from pathlib import Path
import bpy

KEY = 'uvw_checker_preview_v1'
UV_KEY = 'uvw_checker_uv_name'
U_KEY = 'uvw_checker_tiles_u'
V_KEY = 'uvw_checker_tiles_v'

def settings(obj):
    return (obj.uvw_checker_u, obj.uvw_checker_v, obj.uvw_checker_image)

def matches(block, uv_name, u, v):
    return block.get(KEY) and block.get(UV_KEY) == uv_name and block.get(U_KEY, 1.0) == u and block.get(V_KEY, 1.0) == v

def texture_of(mat):
    if mat and mat.node_tree:
        return next((n.image for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE'), None)

def material_of(g):
    if g:
        return next((n.inputs['Material'].default_value for n in g.nodes if n.bl_idname == 'GeometryNodeSetMaterial'), None)

def cleanup(g):
    if g and g.get(KEY) and g.users == 0:
        mat = material_of(g)
        bpy.data.node_groups.remove(g)
        if mat and mat.get(KEY) and mat.users == 0:
            bpy.data.materials.remove(mat)



def find(obj):
    if obj is None or not hasattr(obj, 'modifiers'):
        return None
    return next((m for m in obj.modifiers if m.type == 'NODES' and
                 m.node_group and m.node_group.get(KEY)), None)


def image():
    existing = next((im for im in bpy.data.images if im.get(KEY)), None)
    if existing is not None:
        return existing
    im = bpy.data.images.load(str(Path(__file__).with_name('checker_grid.png')), check_existing=False)
    try:
        im.name = 'UVW Checker A1-H8'
        im.pack()
        im[KEY] = True
        return im
    except Exception:
        bpy.data.images.remove(im)
        raise


def material(uv_name, u, v, im):
    existing = next((m for m in bpy.data.materials if matches(m, uv_name, u, v) and texture_of(m) == im), None)
    if existing is not None:
        return existing
    mat = bpy.data.materials.new('UVW Checker Preview — ' + uv_name)
    try:
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        uv = nt.nodes.new('ShaderNodeUVMap')
        uv.uv_map = uv_name
        uv.location = (-500, 0)
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = im
        tex.extension = 'REPEAT'
        tex.interpolation = 'Linear'
        tex.location = (-250, 0)
        nt.nodes.active = tex
        emission = nt.nodes.new('ShaderNodeEmission')
        emission.location = (50, 0)
        output = nt.nodes.new('ShaderNodeOutputMaterial')
        output.location = (250, 0)
        scale = nt.nodes.new('ShaderNodeVectorMath')
        scale.operation = 'MULTIPLY'
        scale.inputs[1].default_value = (u, v, 1.0)
        scale.location = (-500, -180)
        nt.links.new(uv.outputs['UV'], scale.inputs[0])
        nt.links.new(scale.outputs['Vector'], tex.inputs['Vector'])
        nt.links.new(tex.outputs['Color'], emission.inputs['Color'])
        nt.links.new(emission.outputs['Emission'], output.inputs['Surface'])
        mat[KEY] = True
        mat[UV_KEY] = uv_name
        mat[U_KEY] = u
        mat[V_KEY] = v
        return mat
    except Exception:
        bpy.data.materials.remove(mat)
        raise


def group(uv_name, u, v, im):
    existing = next((g for g in bpy.data.node_groups if g.bl_idname == 'GeometryNodeTree' and matches(g, uv_name, u, v) and texture_of(material_of(g)) == im), None)
    if existing is not None:
        return existing
    g = bpy.data.node_groups.new('UVW Checker Preview — ' + uv_name, 'GeometryNodeTree')
    try:
        g.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
        g.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
        source = g.nodes.new('NodeGroupInput')
        source.location = (-250, 0)
        assign = g.nodes.new('GeometryNodeSetMaterial')
        assign.inputs['Material'].default_value = material(uv_name, u, v, im)
        out = g.nodes.new('NodeGroupOutput')
        out.location = (250, 0)
        g.links.new(source.outputs['Geometry'], assign.inputs['Geometry'])
        g.links.new(assign.outputs['Geometry'], out.inputs['Geometry'])
        g[KEY] = True
        g[UV_KEY] = uv_name
        g[U_KEY] = u
        g[V_KEY] = v
        return g
    except Exception:
        bpy.data.node_groups.remove(g)
        raise


def enable(obj, uv_name):
    u, v, custom = settings(obj)
    g = group(uv_name, u, v, custom or image())
    mod = find(obj)
    old = mod.node_group if mod else None
    created = mod is None
    if created:
        mod = obj.modifiers.new('UVW Checker Preview (viewport only)', 'NODES')
    try:
        mod.show_render = False
        mod.show_in_editmode = True
        mod.node_group = g
        mod.show_viewport = True
        mod.show_expanded = False
        obj.update_tag()
    except Exception:
        if created:
            obj.modifiers.remove(mod)
        raise
    if old and old != g:
        cleanup(old)
    return mod


def remove(obj):
    mod = find(obj)
    if mod:
        old = mod.node_group
        obj.modifiers.remove(mod)
        cleanup(old)
        obj.update_tag()


def draw(layout, context, mapping):
    obj = context.object
    enabled = find(obj) is not None
    row = layout.row()
    row.enabled = bool(obj and obj.mode == 'OBJECT' and (mapping or enabled))
    row.operator('object.uvw_checker_preview', text='Hide Checker Preview' if enabled else 'Show Checker Preview', icon='HIDE_OFF' if enabled else 'TEXTURE', depress=enabled)
    if obj and (mapping or enabled):
        box = layout.column(align=True)
        box.prop(obj, 'uvw_checker_u', text='Checker Tiling U')
        box.prop(obj, 'uvw_checker_v', text='Checker Tiling V')
        box.prop(obj, 'uvw_checker_image', text='Custom Checker')
        box.label(text='Empty: bundled A1-H8 checker')
    if enabled:
        layout.label(text='Use Material Preview shading', icon='STATUS_INFO')
        layout.label(text='Remove previews before export', icon='ERROR')
        row = layout.row()
        row.operator_context = 'INVOKE_DEFAULT'
        row.operator('object.uvw_clear_checkers')


def update_settings(obj, context):
    mod = find(obj)
    if mod:
        try:
            enable(obj, mod.node_group.get(UV_KEY, 'UVMap'))
        except Exception as exc:
            print('UVW Checker Preview update:', exc)
    if context and context.area:
        context.area.tag_redraw()


def register():
    bpy.types.Object.uvw_checker_u = bpy.props.FloatProperty(name='Checker Tiling U', default=1.0, min=0.01, max=1000.0, soft_max=32.0, update=update_settings)
    bpy.types.Object.uvw_checker_v = bpy.props.FloatProperty(name='Checker Tiling V', default=1.0, min=0.01, max=1000.0, soft_max=32.0, update=update_settings)
    bpy.types.Object.uvw_checker_image = bpy.props.PointerProperty(name='Custom Checker', type=bpy.types.Image, update=update_settings)


def unregister():
    for key in ('uvw_checker_u', 'uvw_checker_v', 'uvw_checker_image'):
        if hasattr(bpy.types.Object, key):
            delattr(bpy.types.Object, key)
