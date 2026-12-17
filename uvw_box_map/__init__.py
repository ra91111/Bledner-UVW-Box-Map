# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from . import checker_preview, island_tools, modifier_compat
from .snap_screen import project_vertices, pick_vertex
from .plane_orientation import plane_orientation
import gpu
import math
from time import monotonic
import uuid
import numpy as np
from .live_seams import seam_edges
from mathutils import Vector, Euler, Matrix
from gpu_extras.batch import batch_for_shader
from bpy_extras import view3d_utils
from .pipe_mapping import tube_coordinates

ADDON_ID = __package__ or __name__
MARKER = 'uvw_box_map_v1'
PROJECTION_REVISION = 32
ROUTE_ATTRIBUTE = "uvw_box_routed_axis_v1"
ROUTE_CAPTURE = "uvw_box_capture_axis_v1"
from .loop_routing import route, sharp_chart_offsets, marked_chart_axes
SHARP_OFFSET = "uvw_box_sharp_chart_u_v1"
PIPE_ATTRIBUTE = "uvw_pipe_surface_coordinates_v2"
PIPE_SEAM = "uvw_pipe_seam_placement"
SEAM_ITEMS = [("AUTO","Automatic","Original topology-based seam"),("MARKED","Marked Edge","Follow the longitudinal column with most marked seam edges"),("NX","-X","Hide seam toward local negative X"),("PX","+X","Hide seam toward local positive X"),("NY","-Y","Hide seam toward local negative Y"),("PY","+Y","Hide seam toward local positive Y"),("NZ","-Z","Hide seam toward local negative Z"),("PZ","+Z","Hide seam toward local positive Z")]
SEAM_ITEMS += [("INSIDE","Inside Bends","Prefer the inside of bends along one continuous column"),("LOW_STRETCH","Low Stretch","Prefer a longitudinal column with lengths close to centerline lengths")]
SEAM_ITEMS += [("BALANCED","Balanced Seam","Prefer inside bends while avoiding high longitudinal stretch")]
SEAM_DIRECTIONS = {"NX":(-1,0,0),"PX":(1,0,0),"NY":(0,-1,0),"PY":(0,1,0),"NZ":(0,0,-1),"PZ":(0,0,1)}
PIPE_STATUS = "uvw_pipe_fallback_reason"
PIPE_FIT_ATTRIBUTE = "uvw_pipe_normalized_coordinates_v1"
# Hidden string inputs keep helper attributes local to each modifier instance,
# while retaining a shared Geometry Nodes graph and legacy defaults.
ATTRIBUTE_INPUTS = {
    ROUTE_ATTRIBUTE: 'Instance Routing Attribute', SHARP_OFFSET: 'Instance Sharp Attribute',
    PIPE_ATTRIBUTE: 'Instance Pipe Attribute', PIPE_FIT_ATTRIBUTE: 'Instance Pipe Fit Attribute',
    island_tools.ATTRS[0]: 'Instance Island U Attribute', island_tools.ATTRS[1]: 'Instance Island V Attribute',
}

_handle = None
_seam_cache = {}
_seam_pending = {}
_seam_retry = {}
_guide_cache = {}
_corner_preview = {}

@bpy.app.handlers.persistent
def invalidate_seam_cache(*args):
    _seam_cache.clear(); _seam_pending.clear(); _seam_retry.clear(); _guide_cache.clear(); _corner_preview.clear()

@bpy.app.handlers.persistent
def invalidate_updated_seams(scene, depsgraph):
    # Geometry and object transforms affect evaluated UVs or world positions.
    # Other updates (camera navigation, selection, materials) need not evict them.
    if not _seam_cache and not _seam_pending:
        return
    for update in depsgraph.updates:
        if isinstance(update.id, bpy.types.NodeTree):
            _seam_cache.clear(); _seam_pending.clear(); _seam_retry.clear(); return
        if update.is_updated_geometry or update.is_updated_transform:
            # Object updates can also affect dependent modifiers, so keep
            # conservative invalidation rather than display stale UV seams.
            _seam_cache.clear(); _seam_pending.clear(); _seam_retry.clear(); return

CORNERS = tuple((x,y,z) for x in (-1,1) for y in (-1,1) for z in (-1,1))

def projection_axes(m):
    return ((0,1),(0,2),(1,2))[int(get(m,'Plane Axis'))]

def projection_corners(m):
    if int(get(m,'Projection Mode')) != 4:
        return CORNERS
    a,b=projection_axes(m)
    return tuple(tuple(u if k==a else v if k==b else 0 for k in range(3)) for u,v in ((-1,-1),(1,-1),(1,1),(-1,1)))



def redraw(self=None, context=None):
    wm = bpy.context.window_manager
    if wm:
        for w in wm.windows:
            for a in w.screen.areas:
                if a.type in {'VIEW_3D', 'PROPERTIES'}:
                    a.tag_redraw()
                    for region in a.regions:
                        if region.type in {'WINDOW', 'UI'}:
                            region.tag_redraw()

class UVWPreferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_ID
    show_sidebar: bpy.props.BoolProperty(name='Show N-panel', default=False, update=redraw)
    start_at_corner: bpy.props.BoolProperty(name='Start Projection at Object Corner', description='Place new mesh projections at the minimum local bounds corner, preserving the default size', default=True)
    corner_snap: bpy.props.BoolProperty(name='Corner Snap Handles', default=False, update=redraw)
    corner_target: bpy.props.EnumProperty(name='Corner Snap Target', items=[('VERTEX','Vertex','Snap to mesh vertices in screen space'),('GRID','Grid','Snap to world grid')], default='VERTEX', update=redraw)
    corner_radius: bpy.props.IntProperty(name='Snap Radius', description='Screen-space attraction distance in pixels, independent of world scale', default=56, min=12, max=120, update=redraw)
    corner_xray: bpy.props.BoolProperty(name='X-Ray Active Vertices', description='Pick any projected vertex of the active mesh, including occluded vertices; disable to use surface ray picking only', default=True, update=redraw)
    corner_action: bpy.props.EnumProperty(name='Corner Action', items=[('MOVE','Move','Move projection without resizing'),('FIT','Fit','Resize from corner while keeping opposite corner fixed')], default='MOVE', update=redraw)
    def draw(self, context):
        self.layout.prop(self, 'show_sidebar')
        self.layout.prop(self, 'start_at_corner')
        self.layout.prop(self, 'corner_snap')
        self.layout.prop(self, 'corner_target')
        self.layout.prop(self, 'corner_radius')
        self.layout.prop(self, 'corner_xray')
        self.layout.prop(self, 'corner_action')

def add_gizmo_inputs(g):
    existing={s.name for s in g.interface.items_tree if s.item_type=='SOCKET' and s.in_out=='INPUT'}
    if 'Show Box Gizmo' not in existing:
        s=g.interface.new_socket(name='Show Box Gizmo',in_out='INPUT',socket_type='NodeSocketBool')
        s.default_value=False
        s.description='Display the projection box and transform handles in the viewport'
    if 'Gizmo Mode' not in existing:
        s=g.interface.new_socket(name='Gizmo Mode',in_out='INPUT',socket_type='NodeSocketInt')
        s.default_value=0; s.min_value=0; s.max_value=2
        s.description='0 = Move, 1 = Rotate, 2 = Scale'
    for s in g.interface.items_tree:
        if s.item_type=='SOCKET' and s.in_out=='INPUT' and s.name in {'Show Box Gizmo','Gizmo Mode'}:
            s.hide_in_modifier=True

def guides_visible(m):
    return bool(m and 'Show Box Gizmo' in sockets(m) and get(m,'Show Box Gizmo'))

def gizmo_mode(m):
    return ('MOVE','ROTATE','SCALE')[max(0,min(2,int(get(m,'Gizmo Mode'))))] if 'Gizmo Mode' in sockets(m) else 'MOVE'


def group_valid(g):
    return bool(g and any(n.bl_idname == 'NodeGroupOutput' and n.is_active_output and n.inputs.get('Geometry') and n.inputs['Geometry'].is_linked for n in g.nodes))

def group_create():
    g = bpy.data.node_groups.new('UVW Box Projection', 'GeometryNodeTree')
    try:
        build_group(g)
        if not group_valid(g):
            raise RuntimeError('Projection group has no connected geometry output')
        g[MARKER] = True
        g['uvw_projection_revision'] = PROJECTION_REVISION
        return g
    except Exception:
        bpy.data.node_groups.remove(g)
        raise

def build_group(g):
    def interface(name, typ, default=None, parent=None, **kw):
        s = g.interface.new_socket(name=name, in_out='INPUT', socket_type=typ, parent=parent)
        if default is not None: s.default_value = default
        for k,v in kw.items(): setattr(s,k,v)
        return s
    interface('Geometry','NodeSocketGeometry')
    interface('Size','NodeSocketVector',(3,3,3), min_value=0.00001)
    interface('Offset','NodeSocketVector',(0,0,0), subtype='TRANSLATION')
    interface('Rotation','NodeSocketVector',(0,0,0), subtype='EULER')
    interface('UV Map','NodeSocketString','UVMap')
    mask_panel = g.interface.new_panel('Vertex Group Mask', description='Restrict UV projection to complete faces in a vertex group', default_closed=True)
    interface('Use Vertex Group','NodeSocketBool',False,parent=mask_panel)
    interface('Vertex Group','NodeSocketString','',parent=mask_panel,description='Mesh vertex group name')
    interface('Weight Threshold','NodeSocketFloat',0.0,min_value=0.0,max_value=1.0,parent=mask_panel,description='All vertices of a face must have weight strictly above this threshold')
    interface('Invert Vertex Group','NodeSocketBool',False,parent=mask_panel,description='Map the complement of the selected faces')
    advanced = g.interface.new_panel('Advanced Seam Settings', description='Optional box projection seam and topology controls', default_closed=True)
    interface('Seam Reduction','NodeSocketInt',2,min_value=0,max_value=8,description='Average neighboring face directions to reduce projection switching. 0 = classic box mapping; higher values can increase stretching.',parent=advanced)
    interface('Box Axis Preference','NodeSocketVector',(1,1,1),min_value=0.1,max_value=4.0,description='Favor projection along selected local normal axes to reduce island changes; 1,1,1 is neutral. Higher weights may increase stretching.',parent=advanced)
    interface('Normal Smoothing Strength','NodeSocketFloat',1.0,min_value=0.0,max_value=1.0,description='Blend between classic dominant-axis scores and neighbor-smoothed scores',parent=advanced)
    interface('Unsigned Normal Smoothing','NodeSocketBool',False,description='Average absolute local normals to avoid cancellation across opposite-facing surfaces',parent=advanced)
    interface('Minimum Projection Alignment','NodeSocketFloat',0.0,min_value=0.0,max_value=0.57,description='Reject poorly aligned projection axes; higher values reduce stretching but may add seams',parent=advanced)
    interface('Topology Cleanup','NodeSocketInt',0,min_value=0,max_value=16,description='Smooth discrete projection regions over neighboring faces to reduce small islands and jagged seams. Zero preserves classic mapping.',parent=advanced)
    interface('Region Cohesion','NodeSocketFloat',0.8,min_value=0.0,max_value=1.0,description='Influence of neighboring projection labels versus the original alignment scores',parent=advanced)
    interface('Cleanup Stretch Guard','NodeSocketFloat',0.35,min_value=0.0,max_value=0.57,description='Minimum absolute face normal alignment allowed during cleanup; higher values protect texture proportions',parent=advanced)
    interface('Extra Region Pass','NodeSocketBool',True,description='Repeat region voting using the cleaned face labels to reduce isolated islands. Requires Topology Cleanup above zero.',parent=advanced)
    interface('Relative Stretch Limit','NodeSocketFloat',0.55,min_value=0.0,max_value=1.0,description='Minimum alignment relative to the best axis during cleanup. Higher values protect texture proportions; lower values permit larger regions.',parent=advanced)
    interface('Seam Guard Relaxation','NodeSocketFloat',0.0,min_value=0.0,max_value=1.0,description='Allow cleanup to cross the initial alignment threshold; 0 preserves previous behavior, 1 uses the independent relaxed floor',parent=advanced)
    interface('Relaxed Alignment Floor','NodeSocketFloat',0.30,min_value=0.05,max_value=0.57,description='Minimum normal alignment when relaxing cleanup guards; lower values can stretch textures',parent=advanced)
    interface('Broad Region Voting','NodeSocketFloat',0.0,min_value=0.0,max_value=1.0,description='Blend local votes with a wider topology neighborhood to suppress isolated projection patches',parent=advanced)
    interface('Broad Vote Radius','NodeSocketInt',24,min_value=1,max_value=64,description='Number of face-neighbor blur iterations for broad region voting',parent=advanced)
    interface('Boundary Polish','NodeSocketBool',False,description='Optional final local region vote to reduce short zigzags without modifying geometry',parent=advanced)
    interface('Edge Loop Continuity','NodeSocketFloat',0.0,min_value=0.0,max_value=1.0,description='Favor projection labels shared by opposite neighbors across quad faces; zero preserves previous behavior',parent=advanced)
    interface('Loop Stretch Floor','NodeSocketFloat',0.20,min_value=0.05,max_value=0.57,description='Minimum axis alignment allowed for loop cleanup',parent=advanced)
    interface('Loop Corner Correction','NodeSocketBool',True,description='Allow a tied neighbor vote only when it replaces a corner with an opposite-neighbor continuation; does not increase local seam count',parent=advanced)
    interface('Loop Alignment Tolerance','NodeSocketFloat',0.15,min_value=0.0,max_value=0.5,description='Maximum additional normal alignment loss allowed for a tied loop correction',parent=advanced)
    interface('Smart Seam Polish','NodeSocketBool',False,description='Fast face-neighbor consensus cleanup after existing edge-loop voting',parent=advanced)
    interface('Seam Polish Alignment','NodeSocketFloat',0.30,min_value=0.05,max_value=0.57,description='Minimum normal alignment for changing a face during smart polish',parent=advanced)
    interface('Seam Polish Passes','NodeSocketInt',2,min_value=1,max_value=3,description='Number of inexpensive face-neighbor smoothing iterations',parent=advanced)
    interface('Fast Region Cleanup','NodeSocketBool',True,description='Reuse broad region guidance on the first pass only; subsequent cleanup uses local voting. Disable for the older multi-pass behavior.',parent=advanced)
    interface('Use Routed Seams','NodeSocketBool',False,description='Use the last topology routing result; reroute after topology or rotation changes',parent=advanced).hide_in_modifier=True
    interface('Marked Only Orientation','NodeSocketBool',False,parent=advanced).hide_in_modifier=True
    interface('Capture Routing Labels','NodeSocketBool',False,parent=advanced).hide_in_modifier=True
    interface('Shared Opposite Face Orientation','NodeSocketBool',False,description='Use the same UV orientation on opposite-facing polygons; can reduce sign-change seams but mirrors some faces',parent=advanced)
    interface('Whole Pipe U Repeats','NodeSocketBool',False,description='Round circumferential repeats to whole tiles for seamless repeating textures; Constrain U takes priority').hide_in_modifier=True
    interface('Projection Mode','NodeSocketInt',0,min_value=0,max_value=4,description='0 Box, 1 Sphere, 2 Cylinder, 3 Pipe, 4 Plane').hide_in_modifier=True
    interface('Plane Axis','NodeSocketInt',1,min_value=0,max_value=2,description='0 XY, 1 XZ, 2 YZ in projection-local space').hide_in_modifier=True
    interface('Constrain U','NodeSocketBool',False,description='Fit the pipe side strip to U 0–1; overrides U tiling and seam offset').hide_in_modifier=True
    interface('Constrain V','NodeSocketBool',False,description='Fit the pipe side strip to V 0–1; overrides V tiling and offset').hide_in_modifier=True
    interface('Curve Input','NodeSocketBool',False).hide_in_modifier=True
    interface('Curve Length','NodeSocketFloat',1.0,min_value=0.00001).hide_in_modifier=True
    interface('Curve Circumference','NodeSocketFloat',1.0,min_value=0.00001).hide_in_modifier=True
    interface('Curve UV Source','NodeSocketString','UVMap').hide_in_modifier=True
    interface('Swap Curve UV Axes','NodeSocketBool',False).hide_in_modifier=True
    for base, name in ATTRIBUTE_INPUTS.items():
        interface(name, 'NodeSocketString', base).hide_in_modifier=True
    add_gizmo_inputs(g)
    g.interface.new_socket(name='Geometry',in_out='OUTPUT',socket_type='NodeSocketGeometry')
    columns = {}
    def node(typ, col, label=''):
        n = g.nodes.new(typ); n.label=label
        i=columns.get(col,0); columns[col]=i+1
        n.location=(col*210,-i*190); return n
    def put(s,v):
        if isinstance(v,bpy.types.NodeSocket): g.links.new(v,s)
        else: s.default_value=v
    def vm(op,a,b,col):
        n=node('ShaderNodeVectorMath',col); n.operation=op; put(n.inputs[0],a); put(n.inputs[1],b); return n.outputs[0]
    def math(op,a,b,col):
        n=node('ShaderNodeMath',col); n.operation=op; put(n.inputs[0],a); put(n.inputs[1],b)
        if op=='COMPARE': n.inputs[2].default_value=0.1
        return n.outputs[0]
    def rotate(v,col):
        n=node('ShaderNodeVectorRotate',col); n.rotation_type='EULER_XYZ'; n.invert=True
        put(n.inputs['Vector'],v); put(n.inputs['Rotation'],inp.outputs['Rotation']); return n.outputs[0]
    def sep(v,col):
        n=node('ShaderNodeSeparateXYZ',col); put(n.inputs[0],v); return tuple(n.outputs[i] for i in range(3))
    def switch(cond,a,b,col):
        n=node('GeometryNodeSwitch',col); n.input_type='FLOAT'; put(n.inputs['Switch'],cond); put(n.inputs['False'],a); put(n.inputs['True'],b); return n.outputs[0]
    inp=node('NodeGroupInput',0)
    pos=node('GeometryNodeInputPosition',0).outputs[0]
    normal=node('GeometryNodeInputNormal',0).outputs[0]
    face=node('GeometryNodeFieldOnDomain',1); face.data_type='FLOAT_VECTOR'; face.domain='FACE'; put(face.inputs['Value'],normal)
    p=rotate(vm('SUBTRACT',pos,inp.outputs['Offset'],1),2)
    # Clamp dimensions to avoid division by zero.
    size=vm('MAXIMUM',inp.outputs['Size'],(0.00001,)*3,2)
    normalized_position=vm('DIVIDE',p,size,3)
    x,y,z=sep(normalized_position,4)
    # Evaluate blur on FACE domain, not on the final corner domain.
    # Use the actual face normal to retain projection orientation and penalize
    # nearly edge-on projections even if neighbors favor another axis.
    raw=face.outputs['Value']
    blur=node('GeometryNodeBlurAttribute',2,'Neighbor face directions')
    blur.data_type='FLOAT_VECTOR'
    local_raw=rotate(raw,2)
    unsigned=node('GeometryNodeSwitch',2,'Optional unsigned normal smoothing'); unsigned.input_type='VECTOR'
    put(unsigned.inputs['Switch'],inp.outputs['Unsigned Normal Smoothing'])
    put(unsigned.inputs['False'],local_raw)
    put(unsigned.inputs['True'],vm('ABSOLUTE',local_raw,(0,0,0),2))
    put(blur.inputs['Value'],unsigned.outputs[0])
    put(blur.inputs['Iterations'],inp.outputs['Seam Reduction'])
    put(blur.inputs['Weight'],1.0)
    smooth=node('GeometryNodeFieldOnDomain',3,'Smooth on face domain')
    smooth.data_type='FLOAT_VECTOR'; smooth.domain='FACE'
    put(smooth.inputs['Value'],blur.outputs['Value'])
    nx,ny,nz=sep(local_raw,4)
    sx,sy,sz=sep(smooth.outputs['Value'],4)
    actual=[math('ABSOLUTE',v,0,5) for v in (nx,ny,nz)]
    # Favor neighbor agreement without allowing an edge-on axis to win.
    ax,ay,az=[math('MULTIPLY',a,math('ADD',.25,math('ABSOLUTE',b,0,5),6),7) for a,b in zip(actual,(sx,sy,sz))]
    weights=sep(inp.outputs['Box Axis Preference'],5)
    strength=inp.outputs['Normal Smoothing Strength']
    scores=[math('ADD',a,math('MULTIPLY',math('SUBTRACT',b,a,8),strength,8),8) for a,b in zip(actual,(ax,ay,az))]
    scores=[math('MULTIPLY',a,b,8) for a,b in zip(scores,weights)]
    minimum=math('MINIMUM',inp.outputs['Minimum Projection Alignment'],math('MAXIMUM',math('MAXIMUM',actual[0],actual[1],8),actual[2],8),8)
    ax,ay,az=[switch(math('LESS_THAN',a,minimum,8),b,-1.0,8) for a,b in zip(actual,scores)]
    # Vote on discrete projection regions on the FACE domain, not UV corners.
    # Averaging categorical one-hot labels avoids cancellation of signed normals.
    def dominant(ax,ay,az):
        xx=math('MULTIPLY',math('SUBTRACT',1,math('LESS_THAN',ax,ay,6),7),math('SUBTRACT',1,math('LESS_THAN',ax,az,6),7),7)
        yy=math('MULTIPLY',math('SUBTRACT',1,xx,7),math('SUBTRACT',1,math('LESS_THAN',ay,az,6),7),7)
        zz=math('SUBTRACT',1,math('ADD',xx,yy,7),7)
        return xx,yy,zz
    initial=dominant(ax,ay,az)
    blend=inp.outputs['Region Cohesion']
    best_alignment=math('MAXIMUM',math('MAXIMUM',actual[0],actual[1],10),actual[2],10)
    # Never disqualify all axes, even for a degenerate normal or a high guard.
    requested_guard=math('MAXIMUM',minimum,inp.outputs['Cleanup Stretch Guard'],10)
    relative=math('MULTIPLY',best_alignment,inp.outputs['Relative Stretch Limit'],10)
    guard=math('MINIMUM',best_alignment,math('MAXIMUM',requested_guard,relative,10),10)
    relaxed=math('MINIMUM',guard,inp.outputs['Relaxed Alignment Floor'],10)
    guard=math('ADD',guard,math('MULTIPLY',math('SUBTRACT',relaxed,guard,10),inp.outputs['Seam Guard Relaxation'],10),10)
    score_max=math('MAXIMUM',math('MAXIMUM',math('MAXIMUM',ax,ay,10),az,10),1e-8,10)
    base_scores=[math('DIVIDE',math('MAXIMUM',base,0,10),score_max,10) for base in (ax,ay,az)]
    def vector_gate(cond, a, b, col, label):
        def combine(values):
            n=node('ShaderNodeCombineXYZ',col,label)
            for i,v in enumerate(values): put(n.inputs[i],v)
            return n.outputs[0]
        n=node('GeometryNodeSwitch',col,label); n.input_type='VECTOR'
        put(n.inputs['Switch'],cond); put(n.inputs['False'],combine(a)); put(n.inputs['True'],combine(b))
        return sep(n.outputs[0],col+1)
    def region_pass(source, col, polish=False, second_pass=False):
        labels=node('ShaderNodeCombineXYZ',col,'Discrete face projection labels')
        for i,val in enumerate(source): put(labels.inputs[i],val)
        vote=node('GeometryNodeBlurAttribute',col+1,'Topology region voting')
        vote.data_type='FLOAT_VECTOR'
        put(vote.inputs['Value'],labels.outputs[0]); put(vote.inputs['Iterations'],2 if polish else inp.outputs['Topology Cleanup']); put(vote.inputs['Weight'],1.0)
        region=node('GeometryNodeFieldOnDomain',col+2,'Evaluate region votes on faces')
        region.data_type='FLOAT_VECTOR'; region.domain='FACE'; put(region.inputs['Value'],vote.outputs['Value'])
        votes=sep(region.outputs['Value'],col+2)
        if not polish:
            broad=node('GeometryNodeBlurAttribute',col+1,'Broad topology region votes')
            broad.data_type='FLOAT_VECTOR'
            broad_strength=inp.outputs['Broad Region Voting']
            if second_pass:
                broad_strength=switch(inp.outputs['Fast Region Cleanup'],broad_strength,0.0,col+1)
            put(broad.inputs['Value'],labels.outputs[0]); put(broad.inputs['Iterations'],switch(math('GREATER_THAN',broad_strength,0,col+1),0,inp.outputs['Broad Vote Radius'],col+1)); put(broad.inputs['Weight'],1.0)
            broad_face=node('GeometryNodeFieldOnDomain',col+2,'Broad votes on faces')
            broad_face.data_type='FLOAT_VECTOR'; broad_face.domain='FACE'; put(broad_face.inputs['Value'],broad.outputs['Value'])
            votes=[math('ADD',a,math('MULTIPLY',math('SUBTRACT',b,a,col+2),broad_strength,col+2),col+2) for a,b in zip(votes,sep(broad_face.outputs['Value'],col+2))]
        candidates=[]
        for a,base_norm,vote_value in zip(actual,base_scores,votes):
            score=math('ADD',math('MULTIPLY',base_norm,math('SUBTRACT',1,blend,col+2),col+2),math('MULTIPLY',vote_value,blend,col+2),col+2)
            candidates.append(switch(math('LESS_THAN',a,guard,col+2),score,-1.0,col+2))
        return dominant(*candidates)
    clean=region_pass(initial,8)
    second=region_pass(clean,11,second_pass=True)
    clean=vector_gate(inp.outputs['Extra Region Pass'],clean,second,14,'Optional second region pass')
    polished=region_pass(clean,15,polish=True)
    clean=vector_gate(inp.outputs['Boundary Polish'],clean,polished,18,'Optional boundary polish')
    # Opposite neighbors on quad faces favor straight boundaries over staircase turns.
    # Sample actual edge-adjacent faces; boundaries and non-manifold edges are ignored.
    def loop_pass(source,col,polish=False):
        label=node('ShaderNodeCombineXYZ',col,'Quad projection labels')
        for i,v in enumerate(source): put(label.inputs[i],v)
        idx=node('GeometryNodeInputIndex',col).outputs[0]
        neighbors=[]
        for i in range(4):
            cf=node('GeometryNodeCornersOfFace',col+1)
            put(cf.inputs['Face Index'],idx); put(cf.inputs['Sort Index'],i)
            # Corner indices are contiguous in face winding order.
            put(cf.inputs['Weights'],idx)
            ec=node('GeometryNodeEdgesOfCorner',col+2)
            put(ec.inputs['Corner Index'],cf.outputs['Corner Index'])
            ce=node('GeometryNodeCornersOfEdge',col+3)
            put(ce.inputs['Edge Index'],ec.outputs['Next Edge Index']); put(ce.inputs['Weights'],idx)
            ce1=node('GeometryNodeCornersOfEdge',col+3)
            put(ce1.inputs['Edge Index'],ec.outputs['Next Edge Index']); put(ce1.inputs['Sort Index'],1); put(ce1.inputs['Weights'],idx)
            fs=[]
            for corner in (ce,ce1):
                fc=node('GeometryNodeFaceOfCorner',col+4)
                put(fc.inputs['Corner Index'],corner.outputs['Corner Index']); fs.append(fc.outputs['Face Index'])
            other=switch(math('COMPARE',fs[0],idx,col+4),fs[0],fs[1],col+4)
            sample=node('GeometryNodeFieldAtIndex',col+5); sample.data_type='FLOAT_VECTOR'; sample.domain='FACE'
            put(sample.inputs['Index'],other); put(sample.inputs['Value'],label.outputs[0])
            valid=math('MULTIPLY',math('COMPARE',ce.outputs['Total'],2,col+5),math('COMPARE',cf.outputs['Total'],4,col+5),col+5)
            neighbors.append([math('MULTIPLY',v,valid,col+6) for v in sep(sample.outputs['Value'],col+6)])
        result=[]
        strength=inp.outputs['Edge Loop Continuity']
        floor=math('MINIMUM',best_alignment,inp.outputs['Loop Stretch Floor'],col+7)
        # Prefer changes that reduce the number of unlike edge neighbors.
        # An opposite pair supports a continuous quad strip; do not flip a
        # stable face just because a different label has an opposite pair.
        counts=[]; pairs=[]
        for i in range(3):
            a,b,c,d=[n[i] for n in neighbors]
            counts.append(math('ADD',math('ADD',a,b,col+7),math('ADD',c,d,col+7),col+7))
            pairs.append(math('MAXIMUM',math('MULTIPLY',a,c,col+7),math('MULTIPLY',b,d,col+7),col+7))
        current_count=math('ADD',math('ADD',math('MULTIPLY',source[0],counts[0],col+7),math('MULTIPLY',source[1],counts[1],col+7),col+7),math('MULTIPLY',source[2],counts[2],col+7),col+7)
        def weighted_current(values):
            terms=[math('MULTIPLY',source[i],values[i],col+7) for i in range(3)]
            return math('ADD',math('ADD',terms[0],terms[1],col+7),terms[2],col+7)
        current_pair=weighted_current(pairs)
        current_alignment=weighted_current(actual)
        for i in range(3):
            count=counts[i]; pair=pairs[i]
            gain=math('SUBTRACT',count,current_count,col+7)
            # Equal-count moves can straighten a corner only when the new
            # label has opposite support and the old one does not. This
            # cannot increase the number of unlike neighbors for this face.
            tie=math('MULTIPLY',math('COMPARE',gain,0,col+7),pair,col+7)
            tie=math('MULTIPLY',tie,math('LESS_THAN',current_pair,.5,col+7),col+7)
            tie=math('MULTIPLY',tie,inp.outputs['Loop Corner Correction'],col+7)
            loss=math('SUBTRACT',current_alignment,actual[i],col+7)
            tie=math('MULTIPLY',tie,math('SUBTRACT',1,math('GREATER_THAN',loss,inp.outputs['Loop Alignment Tolerance'],col+7),col+7),col+7)
            support=math('MAXIMUM',pair,math('GREATER_THAN',count,2.5,col+7),col+7)
            improvement=math('MULTIPLY',support,math('GREATER_THAN',gain,.5,col+7),col+7)
            allowed=math('MULTIPLY',math('MAXIMUM',improvement,tie,col+7),math('SUBTRACT',1,math('LESS_THAN',actual[i],floor,col+7),col+7),col+7)
            # A tied correction must be able to beat the existing one-hot
            # score of 1 at full continuity, without changing lower strengths.
            bonus=math('ADD',math('MAXIMUM',gain,0,col+7),math('ADD',.25,math('MULTIPLY',tie,1.0,col+7),col+7),col+7)
            score=math('MULTIPLY',allowed,math('MULTIPLY',strength,bonus,col+7),col+7)
            result.append(math('ADD',source[i],score,col+7))
        chosen=dominant(*result)
        active=math('MULTIPLY',math('COMPARE',cf.outputs['Total'],4,col+8),math('GREATER_THAN',strength,0,col+8),col+8)
        # Force the complete index-based decision to evaluate on faces.
        # Otherwise a corner-domain UV output supplies a corner index as a face index.
        result=node('ShaderNodeCombineXYZ',col+9,'Final quad labels')
        for i,(a,b) in enumerate(zip(source,chosen)):
            put(result.inputs[i],switch(active,a,b,col+9))
        face_result=node('GeometryNodeFieldOnDomain',col+10,'Lock quad labels to FACE domain')
        face_result.data_type='FLOAT_VECTOR'; face_result.domain='FACE'
        put(face_result.inputs['Value'],result.outputs[0])
        return sep(face_result.outputs['Value'],col+11)
    # Fast polish: blur one vector of discrete labels once, rather than chaining
    # three full corner/edge/face lookup graphs. Evaluate votes on FACE.
    labels=node('ShaderNodeCombineXYZ',40,'Polish input labels')
    for i,val in enumerate(clean): put(labels.inputs[i],val)
    blur=node('GeometryNodeBlurAttribute',41,'Fast seam consensus')
    blur.data_type='FLOAT_VECTOR'
    put(blur.inputs['Value'],labels.outputs[0])
    put(blur.inputs['Iterations'],switch(inp.outputs['Smart Seam Polish'],0,inp.outputs['Seam Polish Passes'],40))
    put(blur.inputs['Weight'],1.0)
    vote_face=node('GeometryNodeFieldOnDomain',42,'Polish votes on faces')
    vote_face.data_type='FLOAT_VECTOR'; vote_face.domain='FACE'
    put(vote_face.inputs['Value'],blur.outputs['Value'])
    votes=sep(vote_face.outputs['Value'],43)
    alignment=math('MINIMUM',best_alignment,inp.outputs['Seam Polish Alignment'],44)
    candidates=[]
    for i,vote in enumerate(votes):
        majority=math('GREATER_THAN',vote,0.5999,44)
        aligned=math('SUBTRACT',1,math('LESS_THAN',actual[i],alignment,44),44)
        allowed=math('MULTIPLY',majority,aligned,44)
        candidates.append(math('ADD',clean[i],math('MULTIPLY',allowed,4,44),44))
    chosen=dominant(*candidates)
    polished=node('ShaderNodeCombineXYZ',45,'Conservative consensus labels')
    for i,val in enumerate(chosen): put(polished.inputs[i],val)
    gate=node('GeometryNodeSwitch',46,'Bypass polish when disabled'); gate.input_type='VECTOR'
    put(gate.inputs['Switch'],inp.outputs['Smart Seam Polish'])
    put(gate.inputs['False'],labels.outputs[0]); put(gate.inputs['True'],polished.outputs[0])
    face_polish=node('GeometryNodeFieldOnDomain',47,'Final polish face labels')
    face_polish.data_type='FLOAT_VECTOR'; face_polish.domain='FACE'
    put(face_polish.inputs['Value'],gate.outputs[0])
    clean=sep(face_polish.outputs['Value'],48)
    looped=loop_pass(clean,20)
    clean=vector_gate(math('GREATER_THAN',inp.outputs['Edge Loop Continuity'],0,31),clean,looped,31,'Bypass quad topology when disabled')
    enabled=math('MULTIPLY',math('GREATER_THAN',inp.outputs['Topology Cleanup'],0,10),math('GREATER_THAN',blend,0,10),10)
    final_labels=node('ShaderNodeCombineXYZ',32,'Final box axis labels')
    for i,(a,b) in enumerate(zip(initial,clean)): put(final_labels.inputs[i],switch(enabled,a,b,32))
    face_labels=node('GeometryNodeFieldOnDomain',33,'One projection axis per face')
    face_labels.data_type='FLOAT_VECTOR'; face_labels.domain='FACE'
    put(face_labels.inputs['Value'],final_labels.outputs[0])
    routed=node('GeometryNodeInputNamedAttribute',34,'Cached routed face axes'); routed.data_type='FLOAT_VECTOR'
    put(routed.inputs['Name'],inp.outputs[ATTRIBUTE_INPUTS[ROUTE_ATTRIBUTE]])
    use_route=math('MULTIPLY',inp.outputs['Use Routed Seams'],routed.outputs['Exists'],34)
    route_gate=node('GeometryNodeSwitch',35,'Use routed seams'); route_gate.input_type='VECTOR'
    put(route_gate.inputs['Switch'],use_route); put(route_gate.inputs['False'],face_labels.outputs['Value']); put(route_gate.inputs['True'],routed.outputs['Attribute'])
    xdom,ydom,_=sep(route_gate.outputs[0],36)
    # Orient opposite faces consistently (avoid mirrored outward-facing textures).
    def signed(v,n,col):
        return switch(math('LESS_THAN',n,0,col),v,math('MULTIPLY',v,-1,col),col+1)
    ux=signed(y,nx,6); uy=signed(math('MULTIPLY',x,-1,6),ny,7); uz=signed(x,nz,6)
    shared=math('MAXIMUM',inp.outputs['Shared Opposite Face Orientation'],math('MULTIPLY',use_route,inp.outputs['Marked Only Orientation'],9),9)
    bx=switch(shared,ux,y,9); by=switch(shared,uy,math('MULTIPLY',x,-1,9),9); bz=switch(shared,uz,x,9)
    u=switch(xdom,switch(ydom,bz,by,9),bx,10)
    v=switch(xdom,switch(ydom,y,z,9),z,10)
    # Angular mapping: unwrap longitude per face around its center angle.
    # This avoids interpolation across an entire texture at the longitude seam.
    angle=math('DIVIDE',math('ARCTAN2',y,x,11),2*3.141592653589793,12)
    center=node('GeometryNodeFieldOnDomain',12,'Face center in projection space')
    center.data_type='FLOAT_VECTOR'; center.domain='FACE'
    put(center.inputs['Value'],normalized_position)
    cx,cy,cz=sep(center.outputs['Value'],13)
    ca=math('DIVIDE',math('ARCTAN2',cy,cx,13),2*3.141592653589793,14)
    wrap=math('FLOOR',math('ADD',math('SUBTRACT',angle,ca,14),.5,15),0,16)
    longitude=math('ADD',math('SUBTRACT',angle,wrap,17),.5,18)
    radial=math('SQRT',math('ADD',math('MULTIPLY',x,x,12),math('MULTIPLY',y,y,12),13),0,14)
    latitude=math('ADD',math('DIVIDE',math('ARCTAN2',z,radial,15),3.141592653589793,16),.5,17)
    box_u=math('ADD',u,.5,11); box_v=math('ADD',v,.5,11)
    sharp_offset=node('GeometryNodeInputNamedAttribute',37,'Sharp seam chart offset'); sharp_offset.data_type='FLOAT'
    put(sharp_offset.inputs['Name'],inp.outputs[ATTRIBUTE_INPUTS[SHARP_OFFSET]])
    sharp_u=node('GeometryNodeFieldOnDomain',38,'Sharp chart face offset'); sharp_u.data_type='FLOAT'; sharp_u.domain='FACE'
    put(sharp_u.inputs['Value'],sharp_offset.outputs['Attribute'])
    box_u=math('ADD',box_u,switch(use_route,0.,sharp_u.outputs['Value'],38),39)
    cyl_v=math('ADD',z,.5,17)
    cap=math('MULTIPLY',math('GREATER_THAN',actual[2],actual[0],14),math('GREATER_THAN',actual[2],actual[1],14),15)
    cyl_u=switch(cap,longitude,math('ADD',uz,.5,17),19)
    cyl_v_cap=switch(cap,cyl_v,math('ADD',y,.5,17),19)
    dx,dy,dz=sep(size,15)
    # Pipe: cylindrical side mapping with approximately equal physical U/V
    # texel scale for a circular tube. Z controls the repeat length.
    circumference=math('MULTIPLY',math('ADD',dx,dy,16),3.141592653589793*.5,17)
    pipe_u=math('MULTIPLY',longitude,math('DIVIDE',circumference,dz,18),19)
    # Surface-following pipe UVs are stored in physical units on mesh corners.
    # A missing attribute falls back to the original cylindrical projection.
    named=node('GeometryNodeInputNamedAttribute',20,'Tube ring coordinates')
    named.data_type='FLOAT_VECTOR'; put(named.inputs['Name'],inp.outputs[ATTRIBUTE_INPUTS[PIPE_ATTRIBUTE]])
    tu,tv,tc=sep(named.outputs['Attribute'],21)
    rx,ry,rz=sep(inp.outputs['Rotation'],21)
    ox,oy,oz=sep(inp.outputs['Offset'],21)
    turn=math('DIVIDE',rz,2*3.141592653589793,22)
    su=math('DIVIDE',math('SUBTRACT',tu,math('MULTIPLY',turn,tc,23),24),dz,25)
    # Integer repeat counts eliminate phase mismatch at the longitudinal seam
    # for periodic textures, while retaining the existing physical V scale.
    def whole_repeats(circ,col):
        return math('MAXIMUM',1,math('FLOOR',math('ADD',math('DIVIDE',circ,dz,col),.5,col),0,col),col)
    normalized_u=math('SUBTRACT',math('DIVIDE',tu,math('MAXIMUM',tc,1e-8,24),24),turn,24)
    su=switch(inp.outputs['Whole Pipe U Repeats'],su,math('MULTIPLY',normalized_u,whole_repeats(tc,25),25),25)
    sv=math('DIVIDE',math('SUBTRACT',tv,oz,23),dz,25)
    pipe_u=switch(named.outputs['Exists'],pipe_u,su,26)
    pipe_v=switch(named.outputs['Exists'],cyl_v,sv,26)
    fitted=node('GeometryNodeInputNamedAttribute',26,'Normalized pipe side bounds')
    fitted.data_type='FLOAT_VECTOR'; put(fitted.inputs['Name'],inp.outputs[ATTRIBUTE_INPUTS[PIPE_FIT_ATTRIBUTE]])
    fu,fv,_=sep(fitted.outputs['Attribute'],27)
    fit_u=math('MULTIPLY',inp.outputs['Constrain U'],fitted.outputs['Exists'],28)
    fit_v=math('MULTIPLY',inp.outputs['Constrain V'],fitted.outputs['Exists'],28)
    pipe_u=switch(fit_u,pipe_u,fu,29)
    pipe_v=switch(fit_v,pipe_v,fv,29)
    # Legacy beveled splines supply a generated surface mesh with native UVs.
    # Read those upstream UVs before writing the selected output channel.
    curve_uv=node('GeometryNodeInputNamedAttribute',29,'Native beveled spline UVs')
    curve_uv.data_type='FLOAT_VECTOR'; put(curve_uv.inputs['Name'],inp.outputs['Curve UV Source'])
    cu,cv,_=sep(curve_uv.outputs['Attribute'],30)
    around=switch(inp.outputs['Swap Curve UV Axes'],cv,cu,31)
    along=switch(inp.outputs['Swap Curve UV Axes'],cu,cv,31)
    curve_u=math('DIVIDE',math('MULTIPLY',math('SUBTRACT',around,turn,32),inp.outputs['Curve Circumference'],33),dz,34)
    curve_v=math('DIVIDE',math('SUBTRACT',math('MULTIPLY',along,inp.outputs['Curve Length'],32),oz,33),dz,34)
    curve_u=switch(inp.outputs['Whole Pipe U Repeats'],curve_u,math('MULTIPLY',math('SUBTRACT',around,turn,34),whole_repeats(inp.outputs['Curve Circumference'],34),34),34)
    curve_u=switch(inp.outputs['Constrain U'],curve_u,around,35)
    curve_v=switch(inp.outputs['Constrain V'],curve_v,along,35)
    curve_exists=math('MULTIPLY',inp.outputs['Curve Input'],curve_uv.outputs['Exists'],36)
    pipe_u=switch(curve_exists,pipe_u,curve_u,37)
    pipe_v=switch(curve_exists,pipe_v,curve_v,37)
    # Angular coordinates are invariant under uniform scaling. Apply explicit
    # tiling relative to the original 3 m projection, centered at UV 0.5.
    sphere_width=math('MULTIPLY',math('ADD',dx,dy,37),.5,37)
    sphere_u=math('ADD',math('MULTIPLY',math('SUBTRACT',longitude,.5,37),math('DIVIDE',3.,sphere_width,37),38),.5,38)
    sphere_v=math('ADD',math('MULTIPLY',math('SUBTRACT',latitude,.5,37),math('DIVIDE',3.,dz,37),38),.5,38)
    mode=inp.outputs['Projection Mode']
    sphere=math('GREATER_THAN',mode,.5,20)
    cylinder=math('GREATER_THAN',mode,1.5,20)
    pipe=math('GREATER_THAN',mode,2.5,20)
    final_u=switch(pipe,switch(cylinder,switch(sphere,box_u,sphere_u,21),cyl_u,22),pipe_u,23)
    final_v=switch(pipe,switch(cylinder,switch(sphere,box_v,sphere_v,21),cyl_v_cap,22),pipe_v,23)
    # One continuous affine projection, independent of surface normals or topology.
    plane_axis=inp.outputs['Plane Axis']
    plane_u=switch(math('GREATER_THAN',plane_axis,1.5,40),x,y,40)
    plane_v=switch(math('GREATER_THAN',plane_axis,.5,40),y,z,40)
    is_plane=math('GREATER_THAN',mode,3.5,40)
    final_u=switch(is_plane,final_u,math('ADD',plane_u,.5,40),41)
    final_v=switch(is_plane,final_v,math('ADD',plane_v,.5,40),41)
    # Optional per-corner affine transforms generated by the island tools.
    raw_u,raw_v=final_u,final_v
    oriented=[]
    for attr in island_tools.ATTRS:
        field=node('GeometryNodeInputNamedAttribute',42); field.data_type='FLOAT_VECTOR'; put(field.inputs['Name'],inp.outputs[ATTRIBUTE_INPUTS[attr]])
        a,b,t=sep(field.outputs['Attribute'],43)
        value=math('ADD',math('ADD',math('MULTIPLY',raw_u,a,44),math('MULTIPLY',raw_v,b,44),45),t,45)
        oriented.append(switch(field.outputs['Exists'],raw_u if not oriented else raw_v,value,46))
    final_u,final_v=oriented
    combine=node('ShaderNodeCombineXYZ',24); put(combine.inputs[0],final_u); put(combine.inputs[1],final_v)
    store=node('GeometryNodeStoreNamedAttribute',13); store.data_type='FLOAT2'; store.domain='CORNER'
    put(store.inputs['Geometry'],inp.outputs['Geometry']); put(store.inputs['Name'],inp.outputs['UV Map']); put(store.inputs['Value'],combine.outputs[0])
    # Vertex group weights are point-domain float attributes. Convert the
    # thresholded BOOLEAN field from POINT to FACE (all vertices must pass),
    # then to CORNER for writing UVs without modifying neighboring faces.
    weight=node('GeometryNodeInputNamedAttribute',47,'Vertex group weights'); weight.data_type='FLOAT'
    put(weight.inputs['Name'],inp.outputs['Vertex Group'])
    member=node('GeometryNodeFieldOnDomain',48,'Threshold at each vertex'); member.data_type='BOOLEAN'; member.domain='POINT'
    put(member.inputs['Value'],math('GREATER_THAN',weight.outputs['Attribute'],inp.outputs['Weight Threshold'],48))
    face_mask=node('GeometryNodeFieldOnDomain',49,'All face vertices in group'); face_mask.data_type='BOOLEAN'; face_mask.domain='FACE'
    put(face_mask.inputs['Value'],member.outputs['Value'])
    invert=node('FunctionNodeBooleanMath',50,'Invert complete face selection'); invert.operation='XOR'
    put(invert.inputs[0],face_mask.outputs['Value']); put(invert.inputs[1],inp.outputs['Invert Vertex Group'])
    valid=node('FunctionNodeBooleanMath',51,'Missing group selects nothing'); valid.operation='AND'
    put(valid.inputs[0],invert.outputs[0]); put(valid.inputs[1],weight.outputs['Exists'])
    mask=node('GeometryNodeSwitch',52,'Optional vertex group mask'); mask.input_type='BOOLEAN'
    put(mask.inputs['Switch'],inp.outputs['Use Vertex Group']); put(mask.inputs['False'],True); put(mask.inputs['True'],valid.outputs[0])
    put(store.inputs['Selection'],mask.outputs[0])
    capture=node('GeometryNodeStoreNamedAttribute',38,'Routing labels for explicit solve'); capture.data_type='FLOAT_VECTOR'; capture.domain='FACE'
    put(capture.inputs['Geometry'],inp.outputs['Geometry']); put(capture.inputs['Name'],ROUTE_CAPTURE); put(capture.inputs['Value'],face_labels.outputs['Value'])
    cg=node('GeometryNodeSwitch',39,'Capture only during routing'); cg.input_type='GEOMETRY'
    put(cg.inputs['Switch'],inp.outputs['Capture Routing Labels']); put(cg.inputs['False'],store.outputs['Geometry']); put(cg.inputs['True'],capture.outputs['Geometry'])
    out=node('NodeGroupOutput',14); put(out.inputs['Geometry'],cg.outputs[0])
    return g

def is_box(m):
    return m.type=='NODES' and m.node_group and m.node_group.get(MARKER,False)

def obj_visible(c):
    obj=getattr(c,"object",None)
    return bool(obj and obj.visible_get(view_layer=c.view_layer,viewport=c.space_data))

def object_mode(c):
    obj = getattr(c, 'object', None)
    return bool(obj and obj.type in {'MESH','CURVE'} and obj.mode == 'OBJECT')

def rebuild_pipe(obj, seam_override=None, m=None):
    m=m if m is not None else get_modifier(obj)
    if m is None: raise ValueError('Select a UVW modifier first')
    if instance_conflict(obj,m): raise ValueError('Make UVW Instance Independent first')
    pipe_attr=attribute_name(m,PIPE_ATTRIBUTE); fit_attr=attribute_name(m,PIPE_FIT_ATTRIBUTE)
    if obj.type == 'CURVE':
        curve = obj.data
        if curve.bevel_depth <= 0 or curve.bevel_mode != 'ROUND':
            raise ValueError('Pipe on curves requires a positive round Bevel Depth in Curve Data > Geometry.')
        if len(curve.splines)!=1:
            raise ValueError('Curve Pipe mode currently requires one spline per object.')
        spline=curve.splines[0]
        if spline.use_cyclic_u:
            raise ValueError('Curve Pipe mode currently supports open splines only.')
        points=spline.bezier_points if spline.type=='BEZIER' else spline.points
        radius=sum(p.radius for p in points)/max(1,len(points))
        length=spline.calc_length()
        if length<=1e-8: raise ValueError('Spline length is zero.')
        set_input(m,'Curve Input',True)
        set_input(m,'Curve Length',length)
        set_input(m,'Curve Circumference',max(1e-5,2*math.pi*curve.bevel_depth*radius))
        obj.update_tag(); redraw()
        return
    mesh = obj.data
    if mesh.users > 1:
        raise ValueError('Make the mesh single-user before generating pipe coordinates.')
    seam = seam_override if seam_override is not None else obj.get(instance_key(m,PIPE_SEAM),obj.get(PIPE_SEAM,'AUTO') if attribute_name(m,PIPE_ATTRIBUTE)==PIPE_ATTRIBUTE else 'AUTO')
    marked = {tuple(sorted(e.vertices)) for e in mesh.edges if e.use_seam} if seam=='MARKED' else None
    coords, normalized = tube_coordinates([tuple(v.co) for v in mesh.vertices], [list(p.vertices) for p in mesh.polygons], include_normalized=True, seam_direction=SEAM_DIRECTIONS.get(seam), marked_edges=marked, seam_strategy=seam if seam in {'INSIDE','LOW_STRETCH','BALANCED'} else None)
    for name in (pipe_attr, fit_attr):
        attr = mesh.attributes.get(name)
        if attr and (attr.domain != 'CORNER' or attr.data_type != 'FLOAT_VECTOR'):
            raise ValueError('Reserved pipe attribute has an incompatible type: '+name)
    for name, data in ((pipe_attr, coords),(fit_attr, normalized)):
        attr = mesh.attributes.get(name)
        if attr is None:
            attr = mesh.attributes.new(name, 'FLOAT_VECTOR', 'CORNER')
        values = np.empty((len(mesh.loops),3),dtype=np.float32)
        for polygon, uv in zip(mesh.polygons, data):
            if len(uv)!=polygon.loop_total: raise ValueError('Pipe coordinate count does not match mesh corners.')
            start=polygon.loop_start
            values[start:start+polygon.loop_total]=uv
        attr.data.foreach_set('vector', values.ravel())
    mesh.update()
    obj.update_tag()

def choose_pipe_or_fallback(obj, m, report):
    """Keep the modifier usable when adaptive topology is unsupported."""
    try:
        rebuild_pipe(obj,m=m)
    except ValueError as exc:
        reason=str(exc)
        # The cylindrical branch does not read stale adaptive pipe attributes.
        mode=2 if obj.type=='MESH' else 0
        set_input(m,'Projection Mode',mode)
        obj[instance_key(m,PIPE_STATUS)]=reason
        report({'INFO'}, 'Adaptive Pipe unavailable. Using '+('Cylinder' if mode==2 else 'Box')+' projection instead.')
        obj.update_tag(); redraw()
        return False
    set_input(m,'Projection Mode',3)
    if instance_key(m,PIPE_STATUS) in obj: del obj[instance_key(m,PIPE_STATUS)]
    obj.update_tag(); redraw()
    return True

def draw_pipe_status(layout, obj, m):
    reason=obj.get(instance_key(m,PIPE_STATUS),'')
    if not reason or 'Projection Mode' not in sockets(m) or int(get(m,'Projection Mode'))==3: return
    box=layout.box()
    box.label(text='Adaptive Pipe unavailable',icon='INFO')
    box.label(text='Using '+('Cylinder' if int(get(m,'Projection Mode'))==2 else 'Box')+' mapping instead.')
    if obj.type=='MESH':
        box.label(text='Use continuous quad rings with')
        box.label(text='open ends or simple end caps.')
        if 'single-user' in reason: box.label(text='Make mesh data single-user first.')
    else:
        box.label(text='Use one open spline with round bevel.')
    box.operator('object.uvw_projection_mode',text='Retry Adaptive Pipe',icon='FILE_REFRESH').mode='PIPE'


def box_modifiers(obj):
    return [m for m in obj.modifiers if is_box(m)] if obj else []

def get_modifier(obj):
    if not obj: return None
    active=getattr(obj.modifiers,'active',None)
    preferred=obj.get('uvw_selected_modifier','')
    m=obj.modifiers.get(preferred) if preferred else None
    if obj.get('uvw_manual_selection',False) and m is not None and is_box(m): return m
    if active is not None and is_box(active): return active
    # Do not silently choose another UVW if Blender selects a non-UVW modifier.
    if m is not None and is_box(m): return m
    return next(iter(box_modifiers(obj)),None)

def select_modifier(obj,m):
    if not is_box(m): raise ValueError('Choose a UVW Box Map modifier')
    # Some UI contexts/builds may not allow setting the native active pointer.
    # The explicit dropdown still works in that case.
    try:
        obj.modifiers.active=m
        obj['uvw_manual_selection']=getattr(obj.modifiers,'active',None)!=m
    except (AttributeError,RuntimeError,TypeError):
        obj['uvw_manual_selection']=True
    obj['uvw_selected_modifier']=m.name

def attribute_name(m,base,available=None):
    socket=ATTRIBUTE_INPUTS[base]
    available=sockets(m) if available is None else available
    return get(m,socket,available) if socket in available else base

def initialize_instance(m):
    suffix=uuid.uuid4().hex[:12]
    for base,socket in ATTRIBUTE_INPUTS.items():
        set_input(m,socket,base+'_'+suffix)

def instance_conflict(obj,m):
    # Native Duplicate copies hidden socket values. Do not let a helper
    # operator write into another modifier's attribute namespace.
    others=[v for v in box_modifiers(obj) if v!=m]
    if not others: return False
    available=sockets(m)
    names={b:attribute_name(m,b,available) for b in ATTRIBUTE_INPUTS}
    for v in others:
        other_sockets=sockets(v)
        if any(attribute_name(v,b,other_sockets)==name for b,name in names.items()):
            return True
    return False

def instance_key(m,base):
    name=attribute_name(m,PIPE_ATTRIBUTE)
    return base if name==PIPE_ATTRIBUTE else base+'_'+name.rsplit('_',1)[-1]

def draw_instance_selector(layout,c):
    obj=c.object; m=get_modifier(obj)
    row=layout.row(align=True)
    row.menu('UVW_MT_instances',text=m.name if m else 'Select UVW Box Map',icon='MOD_UVPROJECT')
    row.operator('object.uvw_box_add',text='',icon='ADD')
    if len(box_modifiers(obj))>1:
        layout.label(text='Tools and gizmo target the selected modifier',icon='INFO')
        if m and instance_conflict(obj,m):
            layout.operator('object.uvw_independent_instance',icon='MOD_UVPROJECT')

class UVW_OT_select_instance(bpy.types.Operator):
    bl_idname='object.uvw_select_instance'; bl_label='Select UVW Modifier'; bl_options={'INTERNAL'}
    modifier_name: bpy.props.StringProperty()
    def execute(self,c):
        obj=c.object; m=obj.modifiers.get(self.modifier_name) if obj else None
        if m is None or not is_box(m): return {'CANCELLED'}
        try: select_modifier(obj,m)
        except (RuntimeError,AttributeError,TypeError) as e:
            self.report({'ERROR'},str(e)); return {'CANCELLED'}
        _seam_cache.clear(); _seam_pending.clear(); _seam_retry.clear(); redraw(); return {'FINISHED'}

class UVW_MT_instances(bpy.types.Menu):
    bl_idname='UVW_MT_instances'; bl_label='UVW Box Map Instances'
    def draw(self,c):
        active=get_modifier(c.object)
        for m in box_modifiers(c.object):
            self.layout.operator('object.uvw_select_instance',text=m.name,icon='CHECKMARK' if m==active else 'MOD_UVPROJECT').modifier_name=m.name
        self.layout.separator()
        self.layout.operator('object.uvw_box_add',text='Add UVW Box Map',icon='ADD')

class UVW_OT_independent_instance(bpy.types.Operator):
    bl_idname='object.uvw_independent_instance'; bl_label='Make UVW Instance Independent'; bl_options={'REGISTER','UNDO'}
    bl_description='Copy shared generated UV attributes to an independent namespace for this modifier'
    @classmethod
    def poll(cls,c): return object_mode(c) and bool(get_modifier(c.object))
    def execute(self,c):
        obj=c.object; m=get_modifier(obj)
        if m.node_group.get('uvw_projection_revision',0)!=PROJECTION_REVISION:
            if 'FINISHED' not in bpy.ops.object.uvw_box_upgrade(): return {'CANCELLED'}
            m=get_modifier(obj)
        if not instance_conflict(obj,m): return {'FINISHED'}
        if obj.type=='MESH' and obj.data.users!=1:
            self.report({'ERROR'},'Make mesh data single-user first'); return {'CANCELLED'}
        old={b:attribute_name(m,b) for b in ATTRIBUTE_INPUTS}
        old_seam=obj.get(instance_key(m,PIPE_SEAM),'AUTO')
        old_status=obj.get(instance_key(m,PIPE_STATUS),'')
        made=[]; suffix=uuid.uuid4().hex[:12]
        try:
            for b,socket in ATTRIBUTE_INPUTS.items():
                name=b+'_'+suffix
                a=obj.data.attributes.get(old[b]) if obj.type=='MESH' else None
                if a:
                    if a.data_type not in {'FLOAT_VECTOR','FLOAT'}: raise ValueError('Unexpected helper attribute type')
                    field='vector' if a.data_type=='FLOAT_VECTOR' else 'value'
                    values=np.empty(len(a.data)*(3 if field=='vector' else 1),dtype=np.float32)
                    a.data.foreach_get(field,values)
                    out=obj.data.attributes.new(name,a.data_type,a.domain); made.append(out.name)
                    out.data.foreach_set(field,values)
                set_input(m,socket,name)
        except Exception as e:
            for b,socket in ATTRIBUTE_INPUTS.items(): set_input(m,socket,old[b])
            for name in made:
                a=obj.data.attributes.get(name)
                if a: obj.data.attributes.remove(a)
            self.report({'ERROR'},str(e)); return {'CANCELLED'}
        obj[instance_key(m,PIPE_SEAM)]=old_seam
        if old_status: obj[instance_key(m,PIPE_STATUS)]=old_status
        obj.update_tag(); redraw(); return {'FINISHED'}

def sockets(m):
    return {s.name:s.identifier for s in m.node_group.interface.items_tree if s.item_type=='SOCKET' and s.in_out=='INPUT'}

def input_binding(m, name, available=None):
    identifier=(sockets(m) if available is None else available)[name]
    return modifier_compat.binding(m, identifier)

def get(m,name,available=None):
    identifier=(sockets(m) if available is None else available)[name]
    return modifier_compat.read(m,identifier)

def uv_target_error(obj, name):
    if not isinstance(name, str) or not name.strip():
        return 'Choose a non-empty UV map name'
    if len(name.encode('utf-8')) > 63:
        return 'UV map names must fit in 63 UTF-8 bytes'
    if obj.type == 'MESH':
        mesh = obj.data
        if mesh.attributes.get(name) is not None and mesh.uv_layers.get(name) is None:
            return 'Name belongs to a non-UV attribute. Choose another UV map'
    return None


def set_input(m, name, value):
    if name == 'UV Map':
        error = uv_target_error(m.id_data, value)
        if error:
            raise ValueError(error)
    if not modifier_compat.write(m,sockets(m)[name],value): return False
    _seam_cache.clear(); _seam_pending.clear(); _seam_retry.clear()
    return True

def draw_input(layout,m,name,available=None,**kwargs):
    data, prop=input_binding(m,name,available)
    layout.prop(data,prop,**kwargs)

def draw_input_search(layout,m,name,search_data,search_property,**kwargs):
    data, prop=input_binding(m,name)
    layout.prop_search(data,prop,search_data,search_property,**kwargs)


def fit(obj,m):
    pts=[Vector(p) for p in obj.bound_box]
    if not pts: return
    lo=Vector(tuple(min(p[i] for p in pts) for i in range(3)))
    hi=Vector(tuple(max(p[i] for p in pts) for i in range(3)))
    set_input(m, 'Size', tuple(max(v,0.00001) for v in hi-lo))
    set_input(m, 'Offset', tuple((hi+lo)*.5))
    set_input(m, 'Rotation', (0.,0.,0.))
    obj.update_tag(); redraw()

def corner_aligned_offset(points, size, rotation, axes=(0,1,2)):
    # Row-vector multiplication by R transforms local coordinates into
    # projection space (equivalent to R.transposed() @ column vector).
    coords=np.asarray(points,dtype=np.float64)
    if coords.ndim!=2 or coords.shape[1]!=3 or not len(coords) or not np.isfinite(coords).all():
        raise ValueError('No valid object bounds for corner alignment')
    r=np.asarray(rotation,dtype=np.float64)
    projected=coords @ r
    lo=projected.min(axis=0); hi=projected.max(axis=0)
    center=(lo+hi)*.5
    for i in axes:
        center[i]=lo[i]+float(size[i])*.5
    return tuple(r @ center)


class UVW_OT_anchor_corner(bpy.types.Operator):
    bl_idname='object.uvw_anchor_corner'
    bl_label='Snap Projection to Object Corner'
    bl_description='Align the minimum projection corner to object bounds without changing size or rotation'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c):
        m=get_modifier(c.object)
        return bool(object_mode(c) and m and c.object.type=='MESH' and int(get(m,'Projection Mode')) in (0,4))
    def execute(self,c):
        obj=c.object; m=get_modifier(obj)
        evaluated=obj.evaluated_get(c.evaluated_depsgraph_get()); mesh=None
        try:
            mesh=evaluated.to_mesh()
            if not mesh or not len(mesh.vertices): raise ValueError('No surface vertices to align')
            coords=np.empty(len(mesh.vertices)*3,dtype=np.float32)
            mesh.vertices.foreach_get('co',coords)
            axes=projection_axes(m) if int(get(m,'Projection Mode'))==4 else (0,1,2)
            offset=corner_aligned_offset(coords.reshape(-1,3),get(m,'Size'),Euler(get(m,'Rotation')).to_matrix(),axes)
            set_input(m,'Offset',offset)
        except Exception as e:
            self.report({'WARNING'},str(e)); return {'CANCELLED'}
        finally:
            if mesh is not None: evaluated.to_mesh_clear()
        obj.update_tag(); redraw(); return {'FINISHED'}


class UVW_OT_add(bpy.types.Operator):
    bl_idname='object.uvw_box_add'; bl_label='Add UVW Box Map'; bl_description='Add a non-destructive UVW box projection modifier'; bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c): return object_mode(c) and c.object and c.object.type in {'MESH','CURVE'}
    def execute(self,c):
        obj=c.object; g=None; m=None; created=False; native_uv=None
        try:
            offset=(0.,0.,0.)
            prefs=c.preferences.addons.get(ADDON_ID)
            if obj.type=='MESH' and len(obj.data.vertices) and (not prefs or prefs.preferences.start_at_corner):
                offset=corner_aligned_offset(tuple(tuple(v) for v in obj.bound_box),(3.,3.,3.),np.eye(3))
            g=next((g for g in bpy.data.node_groups if g.get(MARKER,False) and g.get('uvw_projection_revision',0)==PROJECTION_REVISION and group_valid(g)),None)
            if g is None: g=group_create(); created=True
            add_gizmo_inputs(g)
            m=obj.modifiers.new('UVW Box Map','NODES'); m.node_group=g
            m.show_in_editmode=True
            if obj.type=='MESH': m.show_on_cage=True
            c.view_layer.update()
            initialize_instance(m)
            preview=checker_preview.find(obj)
            if preview: obj.modifiers.move(len(obj.modifiers)-1,list(obj.modifiers).index(preview))
            select_modifier(obj,m)
            target='UVMap'
            if obj.type=='MESH':
                if obj.data.uv_layers.active:
                    target=obj.data.uv_layers.active.name
                else:
                    # Avoid shadowing a non-UV artist attribute on the evaluated mesh.
                    index = 0
                    while obj.data.attributes.get(target) is not None:
                        index += 1
                        target = f'UVMap.{index:03d}'
                if not obj.data.uv_layers.active and obj.data.users==1 and obj.data.is_editable:
                    native_uv=obj.data.uv_layers.new(name=target,do_init=False)
                    if native_uv is None: raise RuntimeError('Unable to initialize native UV layer')
                    target=native_uv.name
                elif not obj.data.uv_layers.active:
                    self.report({'INFO'},'Native UV initialization skipped for shared or read-only mesh data')
            # set_input returns False when the socket already has the desired name.
            set_input(m, 'UV Map', target)
            actual = get(m, 'UV Map')
            if actual != target:
                raise RuntimeError(f'Expected UV target {target!r}, got {actual!r}')
            set_input(m, 'Size', (3.,3.,3.))
            set_input(m, 'Offset', offset)
            set_input(m, 'Rotation', (0.,0.,0.))
            if obj.type=='CURVE':
                choose_pipe_or_fallback(obj,m,self.report)
            obj.update_tag(); redraw()
        except Exception as e:
            if m: obj.modifiers.remove(m)
            if native_uv is not None: obj.data.uv_layers.remove(native_uv)
            if created and g and g.users==0: bpy.data.node_groups.remove(g)
            import traceback
            traceback.print_exc()
            self.report({'ERROR'},f'UVW Box Map: {type(e).__name__}: {e} (see system console)'); return {'CANCELLED'}
        return {'FINISHED'}

class UVW_OT_size_preset(bpy.types.Operator):
    bl_idname='object.uvw_size_preset'
    bl_label='UVW Map Size Preset'
    bl_description='Set all three projection dimensions, keeping the lower projection corner fixed for Box and Plane'
    bl_options={'REGISTER','UNDO'}
    size: bpy.props.FloatProperty(name='Size', default=3.0, min=0.00001, subtype='DISTANCE')
    @classmethod
    def poll(cls,c):
        return bool(object_mode(c) and get_modifier(c.object))
    def execute(self,c):
        obj=c.object; m=get_modifier(obj)
        old=Vector(get(m,'Size')); new=Vector((self.size,)*3)
        mode=int(get(m,'Projection Mode')) if 'Projection Mode' in sockets(m) else 0
        if mode in (0,4):
            axes=projection_axes(m) if mode==4 else (0,1,2)
            delta=Vector(tuple((new[i]-old[i])*0.5 if i in axes else 0.0 for i in range(3)))
            center=Vector(get(m,'Offset'))+Euler(get(m,'Rotation')).to_matrix() @ delta
            set_input(m,'Offset',tuple(center))
        set_input(m,'Size',tuple(new))
        obj.update_tag(); redraw()
        return {'FINISHED'}


def draw_size_presets(layout):
    layout.label(text='Quick Size Presets (m)')
    row=layout.row(align=True)
    row.operator_context='EXEC_DEFAULT'
    for value in (0.5,1.0,1.5,2.0,2.5,3.0,4.0,4.5):
        row.operator('object.uvw_size_preset',text=f'{value:g}').size=value


class UVW_OT_fit(bpy.types.Operator):
    bl_idname='object.uvw_box_fit'; bl_label='UVW Box Map: Fit Box to Object'; bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c): return object_mode(c) and bool(get_modifier(c.object))
    def execute(self,c): fit(c.object,get_modifier(c.object)); return {'FINISHED'}

class UVW_OT_bake(bpy.types.Operator):
    bl_idname='object.uvw_box_bake'; bl_label='UVW Box Map: Apply / Bake UVs'; bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c): return object_mode(c) and bool(get_modifier(c.object))
    bl_description = 'Apply UV projection, replacing the coordinates in the target UV map'

    def invoke(self, context, event):
        obj = context.object
        name = get(get_modifier(obj), 'UV Map')
        if obj.type == 'MESH' and obj.data.uv_layers.get(name):
            return context.window_manager.invoke_confirm(
                self, event, title="Replace existing UV coordinates?",
                message=f'Bake will write to "{name}" on "{obj.name}".',
                confirm_text="Replace UVs", icon='WARNING')
        return self.execute(context)

    def execute(self,c):
        m=get_modifier(c.object)
        # Native Geometry Nodes fields can bypass set_input.
        error = uv_target_error(c.object, get(m, 'UV Map'))
        if error:
            self.report({'WARNING'}, error)
            return {'CANCELLED'}
        if checker_preview.find(c.object):
            self.report({'WARNING'},'Turn off Checker Preview before baking UVs'); return {'CANCELLED'}
        if c.object.type=='CURVE':
            # Bake the evaluated result as a separate mesh, retaining the spline.
            obj=c.object; deps=c.evaluated_depsgraph_get()
            mesh=None; baked=None
            try:
                mesh=bpy.data.meshes.new_from_object(obj.evaluated_get(deps),preserve_all_data_layers=True,depsgraph=deps)
                name=get(m,'UV Map')
                if not mesh.uv_layers.get(name): raise ValueError('Evaluated curve has no target UV map; check bevel and mapping settings.')
                mesh.uv_layers.active=mesh.uv_layers[name]
                baked=bpy.data.objects.new(obj.name+' UVW Baked',mesh)
                c.collection.objects.link(baked); baked.matrix_world=obj.matrix_world.copy()
            except Exception as e:
                if baked: bpy.data.objects.remove(baked,do_unlink=True)
                if mesh and mesh.users==0: bpy.data.meshes.remove(mesh)
                self.report({'ERROR'},str(e)); return {'CANCELLED'}
            self.report({'INFO'},'Created baked mesh copy; original spline retained')
            return {'FINISHED'}
        if c.object.data.shape_keys is not None:
            self.report({'WARNING'}, 'Bake on a separate mesh without shape keys')
            return {'CANCELLED'}
        if not group_valid(m.node_group):
            self.report({'WARNING'},'Repair UVW Modifier before baking'); return {'CANCELLED'}
        if c.object.data.users>1:
            self.report({'WARNING'},'Make mesh data single-user before baking'); return {'CANCELLED'}
        # Avoid applying out of stack order, which can change evaluated results.
        if c.object.modifiers[0]!=m:
            self.report({'WARNING'},'Move UVW Box Map to the top of the modifier stack before baking'); return {'CANCELLED'}
        name=get(m,'UV Map')
        try: result=bpy.ops.object.modifier_apply(modifier=m.name)
        except RuntimeError as e: self.report({'ERROR'},str(e)); return {'CANCELLED'}
        if 'FINISHED' in result and c.object.data.uv_layers.get(name): c.object.data.uv_layers.active=c.object.data.uv_layers[name]
        return result

class UVW_OT_select_uv_set(bpy.types.Operator):
    bl_idname='object.uvw_box_select_uv_set'
    bl_label='Select UV Set'
    bl_options={'REGISTER','UNDO'}
    uv_name: bpy.props.StringProperty()
    @classmethod
    def poll(cls,c): return object_mode(c) and bool(get_modifier(c.object))
    def execute(self,c):
        obj=c.object
        if obj.type=='MESH' and not obj.data.uv_layers.get(self.uv_name):
            self.report({'WARNING'},'UV set no longer exists'); return {'CANCELLED'}
        set_input(get_modifier(obj),'UV Map',self.uv_name)
        obj.update_tag(); redraw()
        return {'FINISHED'}

class UVW_MT_uv_sets(bpy.types.Menu):
    bl_idname='UVW_MT_uv_sets'
    bl_label='UV Sets'
    def draw(self,c):
        obj=c.object; m=get_modifier(obj)
        if not m: return
        current=get(m,'UV Map')
        if obj.type=='CURVE':
            op=self.layout.operator('object.uvw_box_select_uv_set',text='UVMap',icon='GROUP_UVS'); op.uv_name='UVMap'
            if current!='UVMap':
                op=self.layout.operator('object.uvw_box_select_uv_set',text=current,icon='CHECKMARK'); op.uv_name=current
        for uv in getattr(obj.data,'uv_layers',()):
            op=self.layout.operator('object.uvw_box_select_uv_set',text=uv.name,icon='CHECKMARK' if uv.name==current else 'GROUP_UVS')
            op.uv_name=uv.name
        if obj.type=='MESH' and not obj.data.uv_layers: self.layout.label(text='No existing UV sets')
        self.layout.separator()
        self.layout.operator('object.uvw_box_new_uv_set',icon='ADD')

class UVW_OT_new_uv_set(bpy.types.Operator):
    bl_idname='object.uvw_box_new_uv_set'
    bl_label='UVW Box Map: Create New UV Set'
    bl_options={'REGISTER','UNDO'}
    uv_name: bpy.props.StringProperty(name='UV Set Name',default='UVW_Box')
    @classmethod
    def poll(cls,c): return object_mode(c) and bool(get_modifier(c.object))
    def invoke(self,c,event): return c.window_manager.invoke_props_dialog(self)
    def draw(self,c): self.layout.prop(self,'uv_name')
    def execute(self,c):
        obj=c.object; name=self.uv_name.strip()
        error = uv_target_error(obj, name)
        if error:
            self.report({'ERROR'}, error); return {'CANCELLED'}
        if obj.type=='CURVE':
            set_input(get_modifier(obj),'UV Map',name); obj.update_tag(); redraw(); return {'FINISHED'}
        if obj.data.attributes.get(name):
            self.report({'ERROR'},'Name already exists. Choose a different name.'); return {'CANCELLED'}
        if obj.data.users>1:
            self.report({'ERROR'},'Mesh data is shared. Make it single-user before adding a UV set.'); return {'CANCELLED'}
        old=obj.data.uv_layers.active
        try:
            uv=obj.data.uv_layers.new(name=name,do_init=False)
        except RuntimeError as e:
            self.report({'ERROR'},str(e)); return {'CANCELLED'}
        if uv is None:
            self.report({'ERROR'},'Unable to create UV set'); return {'CANCELLED'}
        try: set_input(get_modifier(obj),'UV Map',uv.name)
        except Exception as e:
            obj.data.uv_layers.remove(uv)
            if old: obj.data.uv_layers.active=old
            self.report({'ERROR'},str(e)); return {'CANCELLED'}
        if old: obj.data.uv_layers.active=old
        obj.update_tag(); redraw()
        return {'FINISHED'}

class UVW_OT_init_edit_uv(bpy.types.Operator):
    bl_idname='object.uvw_init_edit_uv'
    bl_label='Initialize Native UV Layer'
    bl_description='Create the missing native UV layer for Edit Mode material compatibility without baking projection'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c):
        return bool(object_mode(c) and c.object.type=='MESH' and get_modifier(c.object))
    def execute(self,c):
        obj=c.object; m=get_modifier(obj); name=get(m,'UV Map')
        if uv_target_error(obj, name) or obj.data.attributes.get(name):
            self.report({'WARNING'},'UV name is empty or already exists'); return {'CANCELLED'}
        if not obj.data.is_editable or obj.data.users>1:
            self.report({'ERROR'},'Make mesh data editable and single-user first'); return {'CANCELLED'}
        try:
            uv=obj.data.uv_layers.new(name=name,do_init=False)
            if uv is None: raise RuntimeError('Unable to create UV layer')
        except RuntimeError as e:
            self.report({'ERROR'},str(e)); return {'CANCELLED'}
        obj.update_tag(); redraw()
        return {'FINISHED'}

def draw_uv_sets(layout,c,m):
    box=layout.box()
    box.label(text='UV Set / Map Channel')
    row=box.row(align=True)
    row.menu('UVW_MT_uv_sets',text=get(m,'UV Map') or 'Select UV Set',icon='GROUP_UVS')
    row.operator('object.uvw_box_new_uv_set',text='',icon='ADD')
    draw_input(box,m,'UV Map',text='Target Name')
    if c.object.type=='CURVE' or not c.object.data.uv_layers.get(get(m,'UV Map')):
        box.label(text='New evaluated UV set',icon='INFO')

class UVW_PT_panel(bpy.types.Panel):
    bl_label='UVW Box Map'; bl_idname='VIEW3D_PT_uvw_box_map'; bl_space_type='VIEW_3D'; bl_region_type='UI'; bl_category='UVW Map'
    @classmethod
    def poll(cls,c):
        a=c.preferences.addons.get(ADDON_ID)
        return bool(a and a.preferences.show_sidebar and c.object and c.object.type in {'MESH','CURVE'})
    def draw(self,c):
        draw_all_controls(self.layout,c)

def draw_all_controls(l,c):
    m=get_modifier(c.object)
    if not m:
        l.operator('object.uvw_box_add'); return
    draw_instance_selector(l,c)
    for name in ('Size','Offset','Rotation','Seam Reduction'):
        if name not in sockets(m): continue
        draw_input(l,m,name,text=name)
    draw_vertex_group_controls(l,c,m)
    draw_projection_modes(l,m)
    draw_size_presets(l)
    draw_pipe_status(l,c.object,m)
    draw_pipe_constraints(l,c,m)
    if c.object.type=='CURVE' and 'Swap Curve UV Axes' in sockets(m): draw_input(l,m,'Swap Curve UV Axes',text='Swap Curve UV Axes')
    draw_uv_sets(l,c,m)
    draw_gizmo_controls(l,c)
    draw_seam_controls(l,c)
    draw_checker_controls(l,c,m)
    draw_normal_controls(l,c)
    draw_island_controls(l,c)
    l.operator('object.uvw_box_fit')
    bake = l.row()
    bake.operator_context = 'INVOKE_DEFAULT'
    bake.operator('object.uvw_box_bake')
    l.label(text='Dimensions are object-local.')

def build_guide_batch(world,size,offset,rot,mode,plane_axis):
    verts=[world @ (offset+rot @ Vector(tuple(size[i]*s[i]*.5 for i in range(3)))) for s in ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),(-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1))]
    edges=((0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7))
    if mode:
        verts=[]; edges=[]
        def ring(points):
            start=len(verts)
            verts.extend(world @ (offset+rot @ Vector(tuple(v[i]*size[i]*.5 for i in range(3)))) for v in points)
            edges.extend((start+i,start+(i+1)%len(points)) for i in range(len(points)))
        angles=[2*math.pi*i/48 for i in range(48)]
        if mode==4:
            a,b=((0,1),(0,2),(1,2))[plane_axis]
            ring([tuple(u if k==a else v if k==b else 0 for k in range(3)) for u,v in ((-1,-1),(1,-1),(1,1),(-1,1))])
        elif mode==1:
            for axis in range(3):
                ring([tuple(0 if k==axis else math.cos(t) if k==(axis+1)%3 else math.sin(t) for k in range(3)) for t in angles])
        else:
            for z in (-1,1): ring([(math.cos(t),math.sin(t),z) for t in angles])
            edges.extend((i,48+i) for i in range(0,48,12))
    shader=gpu.shader.from_builtin('UNIFORM_COLOR'); batch=batch_for_shader(shader,'LINES',{'pos':verts},indices=edges)
    return shader,batch


def draw_guides():
    draw_live_seams()
    c=bpy.context; a=c.preferences.addons.get(ADDON_ID)
    if not a or not c.space_data or c.space_data.type!='VIEW_3D' or not c.space_data.overlay.show_overlays: return
    obj=c.object; m=get_modifier(obj)
    if not m or not m.show_viewport or not guides_visible(m) or not obj_visible(c): return
    if obj.mode=='EDIT' and not m.show_in_editmode: return
    size=tuple(get(m,'Size')); offset=tuple(get(m,'Offset')); rotation=tuple(get(m,'Rotation'))
    mode=int(get(m,'Projection Mode')) if 'Projection Mode' in sockets(m) else 0
    axis=int(get(m,'Plane Axis')) if mode==4 else 0
    world=obj.matrix_world.copy()
    key=c.window.as_pointer()
    signature=(obj.as_pointer(),m.as_pointer(),size,offset,rotation,mode,axis,tuple(tuple(row) for row in world))
    cached=_guide_cache.get(key)
    if cached is None or cached[0]!=signature:
        shader,batch=build_guide_batch(world,Vector(size),Vector(offset),Euler(rotation).to_matrix(),mode,axis)
        if len(_guide_cache)>=8 and key not in _guide_cache: _guide_cache.clear()
        _guide_cache[key]=(signature,shader,batch)
    else:
        _,shader,batch=cached
    depth=gpu.state.depth_test_get(); blend=gpu.state.blend_get()
    try:
        gpu.state.depth_test_set('NONE'); gpu.state.blend_set('ALPHA'); shader.bind(); shader.uniform_float('color',(1,.65,.1,.9)); batch.draw(shader)
        draw_corner_preview(c,obj,shader)
    finally: gpu.state.depth_test_set(depth); gpu.state.blend_set(blend)


def draw_corner_preview(c,obj,shader):
    if not c.region or not c.region_data: return
    preview=_corner_preview.get(c.region.as_pointer())
    if not preview or preview[0]!=obj.as_pointer(): return
    _,point,snapped=preview
    uv=view3d_utils.location_3d_to_region_2d(c.region,c.region_data,point)
    if uv is None: return
    # Constant screen-size marker, independent of perspective and zoom.
    r=12. if snapped else 8.
    pairs=(((-r,0),(0,r)),((0,r),(r,0)),((r,0),(0,-r)),((0,-r),(-r,0)),((-r-3,0),(r+3,0)),((0,-r-3),(0,r+3)))
    verts=[view3d_utils.region_2d_to_location_3d(c.region,c.region_data,uv+Vector(d),point) for pair in pairs for d in pair]
    batch=batch_for_shader(shader,'LINES',{'pos':verts})
    shader.uniform_float('color',(.25,1.,.35,1.) if snapped else (1.,.8,.22,1.))
    batch.draw(shader)


# Overlay is per object, independent of the projection gizmo and original seam flags.
SEAM_OVERLAY = 'uvw_live_seams'
SEAM_XRAY = 'uvw_live_seams_xray'
SEAM_BOUNDARY = 'uvw_live_seams_boundary'

class UVW_OT_seam_overlay(bpy.types.Operator):
    bl_idname='object.uvw_seam_overlay'
    bl_label='Live UV Seams'
    bl_description='Display actual UV discontinuities in the evaluated modifier output'
    bl_options={'INTERNAL','UNDO'}
    setting: bpy.props.EnumProperty(items=[('SHOW','Show',''),('XRAY','X-Ray',''),('BOUNDARY','Boundaries',''),('REFRESH','Refresh','')],default='SHOW')
    @classmethod
    def poll(cls,c): return bool(get_modifier(c.object))
    def execute(self,c):
        if self.setting=='REFRESH':
            _seam_cache.clear(); _seam_pending.clear(); _seam_retry.clear(); redraw(); return {'FINISHED'}
        key={'SHOW':SEAM_OVERLAY,'XRAY':SEAM_XRAY,'BOUNDARY':SEAM_BOUNDARY}[self.setting]
        c.object[key]=not bool(c.object.get(key,False))
        redraw()
        return {'FINISHED'}

def draw_seam_controls(layout,c):
    obj=c.object
    enabled=bool(obj.get(SEAM_OVERLAY,False))
    op=layout.operator('object.uvw_seam_overlay',text='Show Live UV Seams',depress=enabled,icon='HIDE_OFF' if enabled else 'HIDE_ON')
    op.setting='SHOW'
    if enabled:
        row=layout.row(align=True)
        row.operator('object.uvw_seam_overlay',text='X-Ray',depress=bool(obj.get(SEAM_XRAY,False))).setting='XRAY'
        row.operator('object.uvw_seam_overlay',text='Open Boundaries',depress=bool(obj.get(SEAM_BOUNDARY,False))).setting='BOUNDARY'
        row.operator('object.uvw_seam_overlay',text='',icon='FILE_REFRESH').setting='REFRESH'
        layout.label(text='Red: evaluated UV discontinuities')

def cache_seam_result(key, result):
    if len(_seam_cache)>=8 and key not in _seam_cache:
        _seam_cache.pop(next(iter(_seam_cache)))
    _seam_retry.pop(key, None)
    _seam_cache[key]=result


def defer_seam_request(key):
    if len(_seam_retry) >= 16 and key not in _seam_retry:
        _seam_retry.pop(next(iter(_seam_retry)))
    _seam_retry[key] = monotonic() + 0.25


def seam_context_key(c):
    obj=c.object
    if not obj or not obj.get(SEAM_OVERLAY,False) or not c.window or not c.space_data or c.space_data.type!='VIEW_3D' or not c.space_data.overlay.show_overlays: return None
    m=get_modifier(obj)
    if not m or not m.show_viewport or not group_valid(m.node_group): return None
    if obj.mode=='EDIT' and not m.show_in_editmode: return None
    if not obj.visible_get(view_layer=c.view_layer,viewport=c.space_data): return None
    return (c.window.as_pointer(), c.view_layer.as_pointer(), obj.as_pointer(),
            m.as_pointer(), get(m, 'UV Map'), bool(obj.get(SEAM_BOUNDARY, False)),
            obj.session_uid)


def evaluate_seam_positions(c,obj,key):
    name=key[4]
    evaluated=None; mesh=None
    try:
        deps=c.evaluated_depsgraph_get()
        evaluated=obj.evaluated_get(deps)
        mesh=evaluated.to_mesh(preserve_all_data_layers=True,depsgraph=deps)
        if mesh is None or not len(mesh.loops):
            return None
        layer=mesh.uv_layers.get(name)
        if layer is None:
            return None
        n=len(mesh.loops)
        uv=np.empty(n*2,dtype=np.float32)
        layer.uv.foreach_get('vector',uv)
        vertices=np.empty(n,dtype=np.int32); edges=np.empty(n,dtype=np.int32)
        totals=np.empty(len(mesh.polygons),dtype=np.int32)
        mesh.loops.foreach_get('vertex_index',vertices)
        mesh.loops.foreach_get('edge_index',edges)
        mesh.polygons.foreach_get('loop_total',totals)
        ids=seam_edges(vertices,edges,totals,uv.reshape(-1,2),boundaries=bool(obj.get(SEAM_BOUNDARY,False)))
        if not len(ids):
            return None
        endpoints=np.empty(len(mesh.edges)*2,dtype=np.int32)
        mesh.edges.foreach_get('vertices',endpoints)
        coords=np.empty(len(mesh.vertices)*3,dtype=np.float32)
        mesh.vertices.foreach_get('co',coords)
        positions=coords.reshape(-1,3)[endpoints.reshape(-1,2)[ids].reshape(-1)]
        world=np.asarray(evaluated.matrix_world,dtype=np.float32)
        positions=positions @ world[:3,:3].T + world[:3,3]
    except (RuntimeError,ReferenceError,AttributeError,ValueError,KeyError,TypeError):
        # Retry on the next geometry/transform update, not every redraw.
        return None
    finally:
        if evaluated is not None and mesh is not None: evaluated.to_mesh_clear()
    return positions


def refresh_seam_queue():
    # One-shot, read-only work outside the GPU draw callback. Never runs a
    # routing operator, changes modifiers, or writes scene data.
    if not _seam_pending: return None
    key,area_id=next(iter(_seam_pending.items()))
    _seam_pending.pop(key,None)
    try:
        wm=bpy.context.window_manager
        window=next((w for w in wm.windows if w.as_pointer()==key[0]),None) if wm else None
        area=next((a for a in window.screen.areas if a.as_pointer()==area_id and a.type=='VIEW_3D'),None) if window and window.screen else None
        region=next((r for r in area.regions if r.type=='WINDOW'),None) if area else None
        if region is None:
            defer_seam_request(key)
        else:
            with bpy.context.temp_override(window=window,area=area,region=region):
                c=bpy.context
                if seam_context_key(c)==key:
                    positions=evaluate_seam_positions(c,c.object,key)
                    cache_seam_result(key,(None,positions))
                    for view in window.screen.areas:
                        if view.type == 'VIEW_3D':
                            view.tag_redraw()
                else:
                    # Rate-limit requests during workspace or selection changes.
                    defer_seam_request(key)
    except (RuntimeError,ReferenceError,AttributeError,ValueError,KeyError,TypeError):
        defer_seam_request(key)
    return .02 if _seam_pending else None


def draw_live_seams():
    c=bpy.context
    key=seam_context_key(c)
    if key is None: return
    obj=c.object
    cached=_seam_cache.get(key)
    if cached is None:
        if _seam_retry.get(key, 0) > monotonic():
            return
        _seam_retry.pop(key, None)
        if c.area and (key in _seam_pending or len(_seam_pending)<8):
            _seam_pending[key]=c.area.as_pointer()
            if not bpy.app.timers.is_registered(refresh_seam_queue):
                bpy.app.timers.register(refresh_seam_queue,first_interval=.01)
        return
    shader,batch=cached
    if batch is None: return
    if shader is None:
        # Only GPU upload remains in draw context; evaluated mesh work has
        # already completed in the one-shot callback.
        positions=batch
        try:
            shader=gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            batch=batch_for_shader(shader,'LINES',{'pos':positions})
        except (RuntimeError,ValueError,TypeError,AttributeError):
            cache_seam_result(key,(None,None)); return
        cache_seam_result(key,(shader,batch))
    depth=gpu.state.depth_test_get(); blend=gpu.state.blend_get()
    try:
        gpu.state.depth_test_set('NONE' if obj.get(SEAM_XRAY,False) else 'LESS_EQUAL')
        gpu.state.blend_set('ALPHA')
        shader.bind()
        shader.uniform_float('viewportSize',gpu.state.viewport_get()[2:])
        shader.uniform_float('lineWidth',2.5)
        shader.uniform_float('color',(1.0,0.12,0.06,1.0))
        batch.draw(shader)
    finally:
        gpu.state.depth_test_set(depth); gpu.state.blend_set(blend)

class UVW_OT_gizmo_control(bpy.types.Operator):
    bl_idname='object.uvw_box_gizmo_control'
    bl_label='UVW Box Gizmo'
    bl_options={'UNDO','INTERNAL'}
    action: bpy.props.EnumProperty(items=[('TOGGLE','Toggle',''),('MOVE','Move',''),('ROTATE','Rotate',''),('SCALE','Scale','')])
    @classmethod
    def poll(cls,c): return object_mode(c) and bool(get_modifier(c.object))
    def execute(self,c):
        m=get_modifier(c.object)
        if 'Show Box Gizmo' not in sockets(m) or 'Gizmo Mode' not in sockets(m):
            add_gizmo_inputs(m.node_group)
            c.view_layer.update()
        if self.action=='TOGGLE':
            set_input(m,'Show Box Gizmo',not guides_visible(m))
        else:
            set_input(m,'Gizmo Mode',('MOVE','ROTATE','SCALE').index(self.action))
            set_input(m,'Show Box Gizmo',True)
        c.object.update_tag(); redraw()
        if c.area: c.area.tag_redraw()
        return {'FINISHED'}

def draw_gizmo_controls(layout, context):
    m=get_modifier(context.object)
    if not m: return
    visible=guides_visible(m)
    op=layout.operator('object.uvw_box_gizmo_control',text='Show Box Gizmo',depress=visible,icon='HIDE_OFF' if visible else 'HIDE_ON')
    op.action='TOGGLE'
    row=layout.row(align=True)
    for mode,label in [('MOVE','Move'),('ROTATE','Rotate'),('SCALE','Scale')]:
        op=row.operator('object.uvw_box_gizmo_control',text=label,depress=visible and gizmo_mode(m)==mode)
        op.action=mode
    prefs=context.preferences.addons[ADDON_ID].preferences
    if visible and gizmo_mode(m)=='MOVE' and ('Projection Mode' not in sockets(m) or int(get(m,'Projection Mode')) in (0,4)):
        layout.prop(prefs,'corner_snap',toggle=True)
        if prefs.corner_snap:
            layout.prop(prefs,'corner_target',expand=True)
            layout.prop(prefs,'corner_action',expand=True)
            layout.prop(prefs,'corner_radius',slider=True)
            layout.prop(prefs,'corner_xray',toggle=True)
            layout.label(text='Drag freely; snaps near targets')
            layout.label(text='Shift: free drag  |  Ctrl: switch target')

class UVW_OT_projection_mode(bpy.types.Operator):
    bl_idname='object.uvw_projection_mode'; bl_label='UVW Projection Mode'; bl_options={'REGISTER','UNDO'}
    mode: bpy.props.EnumProperty(items=[('BOX','Box','Adaptive box projection'),('SPHERE','Sphere','Longitude and latitude'),('CYLINDER','Cylinder','Cylindrical sides and planar caps'),('PIPE','Pipe / Cable','Follow continuous quad rings along bent tubes'),('PLANE','Plane','Continuous planar mapping for relief walls and modular assets')])
    @classmethod
    def poll(cls,c): return object_mode(c) and bool(get_modifier(c.object))
    def execute(self,c):
        m=get_modifier(c.object)
        if 'Projection Mode' not in sockets(m) or not group_valid(m.node_group) or m.node_group.get('uvw_projection_revision',0)!=PROJECTION_REVISION:
            if 'FINISHED' not in bpy.ops.object.uvw_box_upgrade(): return {'CANCELLED'}
            m=get_modifier(c.object)
        if self.mode == 'PIPE':
            if instance_conflict(c.object,m):
                self.report({'WARNING'},'Make UVW Instance Independent first'); return {'CANCELLED'}
            choose_pipe_or_fallback(c.object,m,self.report)
            return {'FINISHED'}
        if instance_key(m,PIPE_STATUS) in c.object: del c.object[instance_key(m,PIPE_STATUS)]
        set_input(m,'Projection Mode',('BOX','SPHERE','CYLINDER','PIPE','PLANE').index(self.mode))
        c.object.update_tag(); redraw(); return {'FINISHED'}

def draw_projection_modes(l,m):
    current=int(get(m,'Projection Mode')) if 'Projection Mode' in sockets(m) else 0
    l.label(text='Projection')
    row=l.row(align=True)
    for i,(mode,label) in enumerate((('BOX','Box'),('SPHERE','Sphere'),('CYLINDER','Cylinder'),('PIPE','Pipe'),('PLANE','Plane'))):
        row.operator('object.uvw_projection_mode',text=label,depress=current==i).mode=mode
    if current in (0,4):
        l.operator('object.uvw_anchor_corner',icon='SNAP_VERTEX')
    if current==0:
        l.operator('object.uvw_plane_fit',text='Fit Box to UV Bounds',icon='FULLSCREEN_ENTER')
    if current==4 and 'Plane Axis' in sockets(m):
        l.label(text='Projection plane (local)')
        row=l.row(align=True)
        for axis,label in enumerate(('XY','XZ','YZ')):
            row.operator('object.uvw_plane_axis',text=label,depress=int(get(m,'Plane Axis'))==axis).axis=axis
        l.operator('object.uvw_plane_fit',text='Fit Plane to UV Bounds',icon='FULLSCREEN_ENTER')
        l.label(text='One projection; depth does not affect UVs.')

class UVW_OT_plane_axis(bpy.types.Operator):
    bl_idname='object.uvw_plane_axis'; bl_label='UVW Plane Axis'; bl_options={'REGISTER','UNDO'}
    axis: bpy.props.IntProperty(min=0,max=2)
    @classmethod
    def poll(cls,c):
        m=get_modifier(c.object)
        return object_mode(c) and bool(m and 'Plane Axis' in sockets(m))
    def execute(self,c):
        set_input(get_modifier(c.object),'Plane Axis',self.axis)
        c.object.update_tag(); redraw(); return {'FINISHED'}

class UVW_OT_plane_fit(bpy.types.Operator):
    bl_idname='object.uvw_plane_fit'; bl_label='UVW Projection: Fit to UV Bounds'; bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c):
        m=get_modifier(c.object)
        return object_mode(c) and bool(m and 'Plane Axis' in sockets(m) and int(get(m,'Projection Mode')) in (0,4))
    def execute(self,c):
        obj=c.object; m=get_modifier(obj)
        evaluated=obj.evaluated_get(c.evaluated_depsgraph_get()); mesh=None
        try:
            mesh=evaluated.to_mesh()
            if not mesh or not len(mesh.vertices): raise ValueError('No surface vertices to fit')
            coords=np.empty(len(mesh.vertices)*3,dtype=np.float32)
            mesh.vertices.foreach_get('co',coords)
            rot=Euler(get(m,'Rotation')).to_matrix()
            projected=coords.reshape(-1,3) @ np.asarray(rot)
            lo=projected.min(axis=0); hi=projected.max(axis=0)
            size=list(get(m,'Size')); axes=projection_axes(m) if int(get(m,'Projection Mode'))==4 else (0,1,2)
            for i in axes: size[i]=max(float(hi[i]-lo[i]),.00001)
            center=rot @ Vector(tuple((hi+lo)*.5))
            set_input(m,'Size',tuple(size)); set_input(m,'Offset',tuple(center))
        except Exception as e:
            self.report({'WARNING'},str(e)); return {'CANCELLED'}
        finally:
            if mesh is not None: evaluated.to_mesh_clear()
        obj.update_tag(); redraw(); return {'FINISHED'}

class UVW_OT_rebuild_pipe(bpy.types.Operator):
    bl_idname='object.uvw_rebuild_pipe'; bl_label='Rebuild Pipe UVs'; bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c): return object_mode(c) and bool(get_modifier(c.object))
    def execute(self,c):
        m=get_modifier(c.object)
        if m.node_group.get('uvw_projection_revision',0)!=PROJECTION_REVISION:
            if 'FINISHED' not in bpy.ops.object.uvw_box_upgrade(): return {'CANCELLED'}
        m=get_modifier(c.object)
        if instance_conflict(c.object,m):
            self.report({'WARNING'},'Make UVW Instance Independent first'); return {'CANCELLED'}
        choose_pipe_or_fallback(c.object,m,self.report)
        redraw(); return {'FINISHED'}

class UVW_OT_pipe_seam(bpy.types.Operator):
    bl_idname='object.uvw_pipe_seam'; bl_label='Pipe Seam Placement'; bl_options={'REGISTER','UNDO'}
    placement: bpy.props.EnumProperty(items=SEAM_ITEMS,default='AUTO')
    @classmethod
    def poll(cls,c):
        m=get_modifier(c.object)
        return object_mode(c) and c.object.type=='MESH' and bool(m and 'Projection Mode' in sockets(m) and int(get(m,'Projection Mode'))==3)
    def execute(self,c):
        try:
            rebuild_pipe(c.object, self.placement)
        except ValueError as exc:
            self.report({'WARNING'},str(exc)); return {'CANCELLED'}
        c.object[instance_key(get_modifier(c.object),PIPE_SEAM)]=self.placement
        c.object.update_tag(); redraw(); return {'FINISHED'}

class UVW_MT_pipe_seam(bpy.types.Menu):
    bl_idname='UVW_MT_pipe_seam'; bl_label='Pipe Seam Placement'
    def draw(self,c):
        for ident,label,description in SEAM_ITEMS:
            self.layout.operator('object.uvw_pipe_seam',text=label).placement=ident

def draw_pipe_constraints(l,c,m):
    if 'Projection Mode' not in sockets(m) or int(get(m,'Projection Mode')) != 3: return
    if not all(name in sockets(m) for name in ('Constrain U','Constrain V')): return
    row=l.row(align=True)
    row.enabled=c.object.type=='CURVE' or bool(c.object.data.attributes.get(attribute_name(m,PIPE_FIT_ATTRIBUTE)))
    draw_input(row,m,'Constrain U',text='Constrain U (X)',toggle=True)
    draw_input(row,m,'Constrain V',text='Constrain V (Y)',toggle=True)
    if 'Whole Pipe U Repeats' in sockets(m):
        repeat_row=l.row(); repeat_row.enabled=not bool(get(m,'Constrain U'))
        draw_input(repeat_row,m,'Whole Pipe U Repeats',text='Whole U Repeats (Tile Seam)')
        if get(m,'Constrain U'): l.label(text='U constraint already fits one repeat',icon='INFO')
    if not row.enabled: l.label(text='Rebuild Pipe UVs to enable constraints',icon='INFO')
    if c.object.type=='MESH':
        box=l.box(); box.label(text='Seam Placement')
        current=c.object.get(instance_key(m,PIPE_SEAM),c.object.get(PIPE_SEAM,'AUTO') if attribute_name(m,PIPE_ATTRIBUTE)==PIPE_ATTRIBUTE else 'AUTO')
        box.menu('UVW_MT_pipe_seam',text=dict((a,b) for a,b,_ in SEAM_ITEMS).get(current,'Automatic'))
        box.label(text='Directions use object-local axes')
        if current=='INSIDE': box.label(text='Prefers concave side of bends')
        if current=='LOW_STRETCH': box.label(text='Prefers low length mismatch')
        if current=='BALANCED': box.label(text='Balances bend visibility and length mismatch')
        if current=='MARKED': box.label(text='Uses marked longitudinal edges')
    else:
        l.label(text='Curve seam follows native spline UVs')


class UVW_OT_before_subdivision(bpy.types.Operator):
    bl_idname='object.uvw_before_subdivision'; bl_label='Map Before Subdivision'; bl_options={'REGISTER','UNDO'}
    bl_description='Move the UVW modifier before the first Subdivision Surface modifier so UV seams follow the control cage'
    @classmethod
    def poll(cls,c):
        obj=c.object
        return bool(object_mode(c) and obj and obj.type=='MESH' and get_modifier(obj) and any(m.type=='SUBSURF' for m in obj.modifiers))
    def execute(self,c):
        obj=c.object; m=get_modifier(obj)
        old=list(obj.modifiers).index(m)
        target=next(i for i,v in enumerate(obj.modifiers) if v.type=='SUBSURF')
        if old>target:
            obj.modifiers.move(old,target)
            obj.update_tag(); redraw()
        return {'FINISHED'}

class UVWRouteSettings(bpy.types.PropertyGroup):
    island_split: bpy.props.BoolProperty(name='Split by Direction',default=False,description='Split connected UV islands at changes in dominant face direction without cutting geometry')
    island_threshold: bpy.props.FloatProperty(name='Corner Threshold',default=math.pi/4,min=math.radians(1),max=math.radians(89),subtype='ANGLE')
    island_pack: bpy.props.BoolProperty(name='Prevent Overlap',default=True,description='Arrange resulting islands in separate strips without changing UV scale; may extend beyond the 0–1 tile')
    island_padding: bpy.props.FloatProperty(name='Island Gap',default=.02,min=.0001,max=10,precision=4)
    live: bpy.props.BoolProperty(name='Live Routed Seams',default=False,description='Legacy setting; automatic routing is disabled in 1.0.73. Use Route Topology Seams')
    strength: bpy.props.FloatProperty(name='Loop Preference',default=1.5,min=0,max=8)
    floor: bpy.props.FloatProperty(name='Stretch Floor',default=.25,min=.05,max=.57)
    rounds: bpy.props.IntProperty(name='Routing Passes',default=4,min=1,max=12)
    length_weight: bpy.props.FloatProperty(name='Shorter Seams',default=1.,min=.1,max=5)
    distortion_weight: bpy.props.FloatProperty(name='Distortion Protection',default=.5,min=0,max=5)
    junction_weight: bpy.props.FloatProperty(name='Junction Penalty',default=.4,min=0,max=3)
    strip_limit: bpy.props.IntProperty(name='Strip Search Length',default=48,min=4,max=128)
    sharp_preference: bpy.props.FloatProperty(name='Prefer Creases',default=0.,min=0,max=.95)
    marked_only: bpy.props.BoolProperty(name='Marked Seams Only',default=False,description='One planar projection per region bounded by marked UV seams; suppress automatic cuts and opposite-face flips. May stretch or overlap on curved regions')
    sharp_cuts: bpy.props.BoolProperty(name='Seams on Sharp Edges',default=False,description='Cut UV charts at sharp dihedral angles and optionally marked Sharp edges; integer U shifts preserve repeating textures but may change UDIM tiles')
    angle_sharp: bpy.props.BoolProperty(name='Use Sharp Angle',default=True,description='Automatically cut edges by dihedral angle; disable to use only manually marked Sharp edges')
    sharp_angle: bpy.props.FloatProperty(name='Sharp Angle',default=math.radians(60),min=0.01,max=math.pi,subtype='ANGLE')
    marked_sharp: bpy.props.BoolProperty(name='Include Marked Sharp',default=True)
    delay: bpy.props.FloatProperty(name='Live Update Delay',default=.8,min=.25,max=5,subtype='TIME')
    max_faces: bpy.props.IntProperty(name='Live Face Limit',default=50000,min=1000,max=1000000)
    expanded: bpy.props.BoolProperty(name='Advanced Routing',default=False)


def routing_blocker(obj, m):
    if not m.show_viewport:
        return 'Enable UVW in the viewport'
    if obj.data.users != 1:
        return 'Mesh data is shared; make it single-user'
    if instance_conflict(obj,m): return 'Make UVW Instance Independent first'
    if any(v.show_viewport and not is_box(v) for v in list(obj.modifiers)[:list(obj.modifiers).index(m)]):
        return 'Move UVW before other enabled modifiers'
    return ''


class UVW_OT_prepare_routing(bpy.types.Operator):
    bl_idname='object.uvw_prepare_routing'; bl_label='Prepare and Route Seams'; bl_options={'REGISTER','UNDO'}
    bl_description='Move UVW before other modifiers, enable it, and copy shared mesh data if needed. Other linked objects are not modified'
    @classmethod
    def poll(cls,c):
        return bool(object_mode(c) and c.object and c.object.type=='MESH' and get_modifier(c.object))
    def invoke(self,c,event):
        return c.window_manager.invoke_confirm(self,event)
    def execute(self,c):
        obj=c.object; m=get_modifier(obj)
        if 'Use Routed Seams' not in sockets(m) or int(get(m,'Projection Mode'))!=0:
            self.report({'WARNING'},'Upgrade modifier and select Box mode first'); return {'CANCELLED'}
        if instance_conflict(obj,m):
            self.report({'WARNING'},'Make UVW Instance Independent first'); return {'CANCELLED'}
        old=list(obj.modifiers).index(m)
        try:
            if any(v.show_viewport and not is_box(v) for v in list(obj.modifiers)[:old]):
                obj.modifiers.move(old,0)
            if obj.data.users!=1:
                obj.data=obj.data.copy()
            m.show_viewport=True
            obj.update_tag(); c.view_layer.update()
        except Exception as exc:
            self.report({'ERROR'},'Could not prepare routing: '+str(exc)); return {'CANCELLED'}
        result=bpy.ops.object.uvw_route_loops('EXEC_DEFAULT')
        if result!={'FINISHED'}:
            self.report({'WARNING'},'Routing failed; preparation was retained. Undo to restore previous stack and mesh link.')
        return {'FINISHED'}


def solve_routing(c,settings,report):
    obj=c.object; m=get_modifier(obj)
    if 'Use Routed Seams' not in sockets(m) or int(get(m,'Projection Mode'))!=0:
        report({'WARNING'},'Upgrade modifier and select Box mode first'); return {'CANCELLED'}
    blocker=routing_blocker(obj,m)
    if blocker:
        report({'WARNING'},blocker+'. Use Prepare and Route Seams.'); return {'CANCELLED'}
    route_attr=attribute_name(m,ROUTE_ATTRIBUTE); sharp_name=attribute_name(m,SHARP_OFFSET)
    reserved=obj.data.attributes.get(route_attr)
    if reserved is not None and (reserved.domain!='FACE' or reserved.data_type!='FLOAT_VECTOR'):
        report({'ERROR'},'Reserved routing attribute has incompatible type; rename it before routing.'); return {'CANCELLED'}
    sharp_attr=obj.data.attributes.get(sharp_name)
    if sharp_attr is not None and (sharp_attr.domain!='FACE' or sharp_attr.data_type!='FLOAT'):
        report({'ERROR'},'Reserved sharp seam attribute has incompatible type'); return {'CANCELLED'}
    if (settings.sharp_cuts or settings.marked_only) and m.node_group.get('uvw_projection_revision',0)!=PROJECTION_REVISION:
        report({'WARNING'},'Repair / Upgrade UVW Modifier first'); return {'CANCELLED'}
    later=[(v,v.show_viewport) for v in list(obj.modifiers)[list(obj.modifiers).index(m)+1:]]
    evaluated=None; mesh=None
    try:
        for v,visible in later:
            if visible: v.show_viewport=False
        set_input(m,'Capture Routing Labels',True); obj.update_tag(); c.view_layer.update()
        deps=c.evaluated_depsgraph_get(); evaluated=obj.evaluated_get(deps)
        mesh=evaluated.to_mesh(preserve_all_data_layers=True,depsgraph=deps)
        attr=mesh.attributes.get(ROUTE_CAPTURE)
        if not attr or len(mesh.polygons)!=len(obj.data.polygons): raise ValueError('Could not capture control mesh labels')
        vals=np.empty(len(mesh.polygons)*3,dtype=np.float32); attr.data.foreach_get('vector',vals)
        labels=np.argmax(vals.reshape(-1,3),axis=1)
        vertices=np.empty(len(obj.data.vertices)*3,dtype=np.float32)
        obj.data.vertices.foreach_get('co',vertices); vertices=vertices.reshape(-1,3)
        faces=[list(f.vertices) for f in obj.data.polygons]
        inv=Euler(tuple(get(m,'Rotation'))).to_matrix().transposed()
        normals=np.empty(len(obj.data.polygons)*3,dtype=np.float32)
        obj.data.polygons.foreach_get('normal',normals)
        align=np.abs(normals.reshape(-1,3) @ np.asarray(inv,dtype=np.float32).T)
        offsets=np.zeros(len(faces),dtype=np.float32); cuts=0; unresolved=0
        if settings.marked_only:
            marked=[tuple(e.vertices) for e in obj.data.edges if e.use_seam]
            result,offsets,unresolved=marked_chart_axes(faces,align,marked)
        else:
            result=route(vertices,faces,labels,align,settings.floor,settings.strength,settings.rounds, settings.length_weight, settings.distortion_weight, settings.junction_weight, settings.strip_limit, settings.sharp_preference)
        if settings.sharp_cuts and not settings.marked_only:
            marked=[tuple(e.vertices) for e in obj.data.edges if e.use_edge_sharp] if settings.marked_sharp else []
            offsets,cuts=sharp_chart_offsets(vertices,faces,result,normals.reshape(-1,3),settings.sharp_angle if settings.angle_sharp else None,marked)
    except Exception as e:
        report({'ERROR'},str(e)); return {'CANCELLED'}
    finally:
        if mesh is not None: evaluated.to_mesh_clear()
        set_input(m,'Capture Routing Labels',False)
        for v,visible in later:
            if v.show_viewport!=visible: v.show_viewport=visible
        obj.update_tag()
    attr=obj.data.attributes.get(route_attr)
    if attr is not None and (attr.domain!='FACE' or attr.data_type!='FLOAT_VECTOR'):
        report({'ERROR'},'Reserved routing attribute has incompatible type; rename it before routing.'); return {'CANCELLED'}
    if attr is None: attr=obj.data.attributes.new(route_attr,'FLOAT_VECTOR','FACE')
    values=np.eye(3,dtype=np.float32)[result].ravel()
    previous=np.empty_like(values); attr.data.foreach_get('vector',previous)
    if not np.array_equal(previous,values): attr.data.foreach_set('vector',values)
    sharp_attr=obj.data.attributes.get(sharp_name)
    if settings.marked_only or settings.sharp_cuts or sharp_attr is not None:
        if sharp_attr is None: sharp_attr=obj.data.attributes.new(sharp_name,'FLOAT','FACE')
        sharp_attr.data.foreach_set('value',offsets)
    if 'Marked Only Orientation' in sockets(m): set_input(m,'Marked Only Orientation',settings.marked_only)
    set_input(m,'Use Routed Seams',True); obj.data.update(); obj.update_tag(); redraw()
    if settings.marked_only:
        report({'WARNING'} if unresolved else {'INFO'},f'Marked-only mapping: {unresolved} non-separating marked edges cannot be cut without extra seams' if unresolved else 'Marked-only mapping updated')
    else: report({'INFO'},f'Routed {int(np.count_nonzero(result!=labels))} faces; {cuts} sharp cuts')
    return {'FINISHED'}

class UVW_OT_route_loops(bpy.types.Operator):
    bl_idname='object.uvw_route_loops'; bl_label='Route Topology Seams'; bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c):
        return bool(object_mode(c) and c.object and c.object.type=='MESH' and get_modifier(c.object))
    def execute(self,c):
        return solve_routing(c,c.object.uvw_route_settings,self.report)


def draw_vertex_group_controls(layout,c,m):
    if c.object.type!='MESH': return
    box=layout.box(); box.label(text='Vertex Group Mask',icon='GROUP_VERTEX')
    if 'Use Vertex Group' not in sockets(m):
        box.operator('object.uvw_box_upgrade',text='Upgrade to Enable Vertex Groups',icon='FILE_REFRESH')
        return
    draw_input(box,m,'Use Vertex Group',text='Use Vertex Group')
    if not get(m,'Use Vertex Group'): return
    draw_input_search(box,m,'Vertex Group',c.object,'vertex_groups',text='Group')
    draw_input(box,m,'Weight Threshold',text='Weight Threshold')
    draw_input(box,m,'Invert Vertex Group',text='Invert')
    if c.object.vertex_groups.get(get(m,'Vertex Group')) is None:
        box.label(text='Choose an existing vertex group',icon='ERROR')
    else:
        box.label(text='Only complete faces are mapped',icon='INFO')
    if c.object.data.uv_layers.get(get(m,'UV Map')) is None:
        box.label(text='New UV map: other faces start at zero',icon='INFO')


def draw_modifier_inputs(layout,m):
    # Use the same RNA inputs as the native Geometry Nodes modifier, not copies.
    available=sockets(m)
    box=layout.box()
    box.label(text='Projection Transform')
    for name in ('Size','Offset','Rotation','UV Map'):
        if name in available:
            draw_input(box,m,name,available,text=name)
    # Reuse the group interface to keep the advanced controls in sync with
    # the native modifier without reconstructing the geometry node graph.
    advanced=[item for item in m.node_group.interface.items_tree
              if item.item_type=='SOCKET' and item.in_out=='INPUT'
              and item.parent and item.parent.name=='Advanced Seam Settings'
              and not item.hide_in_modifier]
    if advanced:
        header,body=layout.panel('UVW_BOX_MAP_advanced_inputs',default_closed=True)
        header.label(text='Advanced Seam Settings')
        if body is not None:
            for item in advanced:
                draw_input(body,m,item.name,available,text=item.name)

class UVW_PT_modifier_tools(bpy.types.Panel):
    bl_label='UVW Box Map — Settings & Tools'
    bl_idname='PROPERTIES_PT_uvw_box_tools'
    bl_space_type='PROPERTIES'
    bl_region_type='WINDOW'
    bl_context='modifier'
    bl_order=1000
    @classmethod
    def poll(cls,c):
        return bool(c.object and c.object.type in {'MESH','CURVE'} and (get_modifier(c.object) or checker_preview.find(c.object)))
    def draw(self,c):
        l=self.layout; m=get_modifier(c.object)
        if m is None:
            l.label(text='UVW mapping removed; checker preview remains',icon='INFO')
            draw_checker_controls(l,c,None)
            l.operator('object.uvw_box_add',icon='ADD')
            return
        # Use the mesh's actual mode, not the active modifier's UI context.
        l.enabled=True
        l.operator_context='EXEC_DEFAULT'
        if not object_mode(c):
            l.label(text='Topology-writing tools require Object Mode',icon='INFO')
        l.prop(m,'show_in_editmode',text='Show Projection in Edit Mode')
        error = uv_target_error(c.object, get(m, 'UV Map'))
        if error:
            l.label(text=error,icon='ERROR')
        elif c.object.type=='MESH' and not c.object.data.uv_layers.get(get(m,'UV Map')):
            l.operator('object.uvw_init_edit_uv',icon='GROUP_UVS')
            l.label(text='Create a native UV layer for Edit Mode preview',icon='INFO')
        if c.object.type=='MESH':
            row=l.row(); row.enabled=m.show_in_editmode
            row.prop(m,'show_on_cage',text='Show Projection on Edit Cage')
        draw_instance_selector(l,c)
        draw_modifier_inputs(l,m)
        draw_vertex_group_controls(l,c,m)
        draw_projection_modes(l,m)
        draw_size_presets(l)
        if c.object.type=='MESH' and any(v.type=='SUBSURF' for v in c.object.modifiers) and int(get(m,'Projection Mode'))==0:
            l.operator('object.uvw_before_subdivision',icon='MOD_SUBSURF')
        if c.object.type=='MESH' and 'Use Routed Seams' in sockets(m) and int(get(m,'Projection Mode'))==0:
            settings=c.object.uvw_route_settings
            box=l.box()
            blocker=routing_blocker(c.object,m)
            if blocker:
                box.label(text=blocker,icon='INFO')
                row=box.row(); row.operator_context='INVOKE_DEFAULT'
                row.operator('object.uvw_prepare_routing',icon='MOD_EDGESPLIT')
            else:
                box.operator('object.uvw_route_loops',icon='MOD_EDGESPLIT')
            draw_input(box,m,'Use Routed Seams',text='Use Routed Seams')
            box.prop(settings,'marked_only')
            if settings.marked_only:
                box.label(text='Only marked UV seam regions; may overlap',icon='INFO')
            else:
                box.prop(settings,'strength'); box.prop(settings,'floor')
                box.prop(settings,'sharp_cuts')
            if settings.sharp_cuts and not settings.marked_only:
                box.prop(settings,'angle_sharp')
                row=box.row(); row.enabled=settings.angle_sharp; row.prop(settings,'sharp_angle')
                box.prop(settings,'marked_sharp')
                box.label(text='Sharp cuts may shift UV tiles',icon='INFO')
            box.prop(settings,'expanded',icon='TRIA_DOWN' if settings.expanded else 'TRIA_RIGHT',emboss=False)
            if settings.expanded:
                for name in ('rounds','length_weight','distortion_weight','junction_weight','strip_limit','sharp_preference'):
                    box.prop(settings,name)
            if get(m,'Use Routed Seams'): box.label(text='Reroute after geometry or rotation changes',icon='INFO')
        draw_pipe_status(l,c.object,m)
        if 'Projection Mode' in sockets(m) and int(get(m,'Projection Mode'))==3:
            l.operator('object.uvw_rebuild_pipe',icon='FILE_REFRESH')
            draw_pipe_constraints(l,c,m)
            l.label(text='Pipe repeat: Size Z; seam: Rotation Z')
            if c.object.type=='CURVE':
                l.label(text='Rebuild after editing spline length or depth')
                if 'Swap Curve UV Axes' in sockets(m): draw_input(l,m,'Swap Curve UV Axes',text='Swap Curve UV Axes')
            elif not c.object.data.attributes.get(attribute_name(m,PIPE_ATTRIBUTE)):
                l.label(text='Rebuild required for curved pipe UVs',icon='ERROR')
        row=l.row(align=True)
        row.menu('UVW_MT_uv_sets',text=get(m,'UV Map') or 'Select UV Set',icon='GROUP_UVS')
        row.operator_context='INVOKE_DEFAULT'
        row.operator('object.uvw_box_new_uv_set',text='',icon='ADD')
        draw_gizmo_controls(l,c)
        draw_seam_controls(l,c)
        draw_checker_controls(l,c,m)
        draw_normal_controls(l,c)
        draw_island_controls(l,c)
        row=l.row(align=True)
        row.operator('object.uvw_box_fit',text='Fit Box')
        row.operator_context = 'INVOKE_DEFAULT'
        row.operator('object.uvw_box_bake',text='Bake UVs')
        if not group_valid(m.node_group) or m.node_group.get('uvw_projection_revision',0)!=PROJECTION_REVISION:
            l.operator('object.uvw_box_upgrade',text='Repair / Upgrade UVW Modifier',icon='FILE_REFRESH')
        elif any(s.item_type=='SOCKET' and s.in_out=='INPUT' and s.name in {'Show Box Gizmo','Gizmo Mode'} and not s.hide_in_modifier for s in m.node_group.interface.items_tree) or 'Show Box Gizmo' not in sockets(m):
            l.operator('object.uvw_box_upgrade',text='Clean Up Old Modifier UI',icon='FILE_REFRESH')

class UVW_OT_upgrade(bpy.types.Operator):
    bl_idname='object.uvw_box_upgrade'; bl_label='Upgrade UVW Box Map'; bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c): return object_mode(c) and bool(get_modifier(c.object))
    def execute(self,c):
        m=get_modifier(c.object); old=m.node_group
        if old.get('uvw_projection_revision',0)==PROJECTION_REVISION and group_valid(old):
            add_gizmo_inputs(old)
            c.object.update_tag(); redraw(); return {'FINISHED'}
        names=('Size','Offset','Rotation','UV Map','Show Box Gizmo','Gizmo Mode','Seam Reduction','Box Axis Preference','Normal Smoothing Strength','Unsigned Normal Smoothing','Minimum Projection Alignment','Shared Opposite Face Orientation','Topology Cleanup','Region Cohesion','Cleanup Stretch Guard','Extra Region Pass','Relative Stretch Limit','Seam Guard Relaxation','Relaxed Alignment Floor','Broad Region Voting','Broad Vote Radius','Boundary Polish','Edge Loop Continuity','Loop Stretch Floor','Loop Corner Correction','Loop Alignment Tolerance','Smart Seam Polish','Seam Polish Alignment','Seam Polish Passes','Fast Region Cleanup','Whole Pipe U Repeats','Projection Mode','Plane Axis','Constrain U','Constrain V','Curve Input','Curve Length','Curve Circumference','Curve UV Source','Swap Curve UV Axes','Use Routed Seams','Marked Only Orientation','Use Vertex Group','Vertex Group','Weight Threshold','Invert Vertex Group')
        values={}
        new=None
        try:
            for name in (*names,*ATTRIBUTE_INPUTS.values()):
                if name in sockets(m):
                    value=get(m,name)
                    values[name]=tuple(value) if name in ('Size','Offset','Rotation','Box Axis Preference') else value
            new=group_create()
            m.node_group=new; c.view_layer.update()
            for name,value in values.items(): set_input(m,name,value)
            for base,socket in ATTRIBUTE_INPUTS.items():
                if socket not in values: set_input(m,socket,base)
        except Exception as e:
            m.node_group=old; c.view_layer.update()
            failed = []
            for name, value in values.items():
                try:
                    # Restore even legacy values which fail current target validation.
                    modifier_compat.write(m, sockets(m)[name], value)
                except (KeyError, AttributeError, RuntimeError, TypeError, ValueError) as error:
                    failed.append(f'{name}: {error}')
            if failed:
                self.report({'WARNING'}, 'Could not restore ' + ', '.join(failed))
            if new and new.users==0: bpy.data.node_groups.remove(new)
            self.report({'ERROR'},str(e)); return {'CANCELLED'}
        if (old.users == 0 and old.library is None and old.override_library is None
                and old.get(MARKER) and not old.use_fake_user and not old.asset_data):
            bpy.data.node_groups.remove(old)
        if values.get('Projection Mode')==3 and not instance_conflict(c.object,m):
            choose_pipe_or_fallback(c.object,m,self.report)
        c.object.update_tag(); redraw(); return {'FINISHED'}

class UVW_OT_move_axis(bpy.types.Operator):
    bl_idname='object.uvw_box_move_axis'; bl_label='Move UVW Box Axis'; bl_options={'INTERNAL','UNDO','BLOCKING'}
    axis: bpy.props.IntProperty(min=0,max=2)
    def parameter(self,c,event):
        mouse=(event.mouse_x-self.region.x,event.mouse_y-self.region.y)
        origin=view3d_utils.region_2d_to_origin_3d(self.region,self.rv3d,mouse)
        ray=view3d_utils.region_2d_to_vector_3d(self.region,self.rv3d,mouse)
        w=origin-self.center; d=self.direction; q=d.dot(ray); den=1-q*q
        if den<1e-5: return None
        return (d.dot(w)-q*ray.dot(w))/den
    def snap(self,c,event,offset):
        ts=c.scene.tool_settings
        if not (bool(ts.use_snap) != bool(event.ctrl)): return offset
        modes=set(getattr(ts,'snap_elements',{'INCREMENT'}))
        if 'INCREMENT' in modes or 'GRID' in modes:
            step=max(1e-8, float(getattr(c.space_data.overlay,'grid_scale',1.0)))
            if event.shift: step *= .1
            delta=(offset[self.axis]-self.initial[self.axis])*self.length
            if getattr(ts,'use_snap_grid_absolute',False) or 'GRID' in modes:
                coordinate=(self.obj.matrix_world @ offset).dot(self.direction)
                delta += round(coordinate/step)*step-coordinate
            else: delta=round(delta/step)*step
            offset[self.axis]=self.initial[self.axis]+delta/self.length
        if modes.intersection({'VERTEX','EDGE','EDGE_MIDPOINT','EDGE_PERPENDICULAR','FACE','FACE_PROJECT','FACE_NEAREST'}):
            mouse=(event.mouse_x-self.region.x,event.mouse_y-self.region.y)
            origin=view3d_utils.region_2d_to_origin_3d(self.region,self.rv3d,mouse)
            ray=view3d_utils.region_2d_to_vector_3d(self.region,self.rv3d,mouse)
            deps=c.evaluated_depsgraph_get()
            hit,loc,normal,index,obj,matrix=c.scene.ray_cast(deps,origin,ray)
            if hit:
                target=None
                candidates=[]
                mesh=getattr(obj.evaluated_get(deps),'data',None)
                if mesh and hasattr(mesh,'polygons') and 0<=index<len(mesh.polygons):
                    pts=[matrix @ mesh.vertices[i].co for i in mesh.polygons[index].vertices]
                    if 'VERTEX' in modes: candidates.extend(pts)
                    for a,b in zip(pts,pts[1:]+pts[:1]):
                        edge=b-a
                        if 'EDGE_MIDPOINT' in modes: candidates.append((a+b)*.5)
                        if 'EDGE' in modes and edge.length_squared>1e-12:
                            candidates.append(a+edge*max(0.,min(1.,(loc-a).dot(edge)/edge.length_squared)))
                        if 'EDGE_PERPENDICULAR' in modes and edge.length_squared>1e-12:
                            candidates.append(a+edge*max(0.,min(1.,(self.center-a).dot(edge)/edge.length_squared)))
                scored=[]
                for p in candidates:
                    uv=view3d_utils.location_3d_to_region_2d(self.region,self.rv3d,p)
                    if uv is not None: scored.append(((uv-Vector(mouse)).length,p))
                if scored:
                    distance,target=min(scored,key=lambda x:x[0])
                    if distance>24: target=None
                if target is None and modes.intersection({'FACE','FACE_PROJECT','FACE_NEAREST'}): target=loc
                if target is not None:
                    offset[self.axis]=self.initial[self.axis]+(target-self.center).dot(self.direction)/self.length
        return offset
    def invoke(self,c,event):
        self.obj=c.object; self.mod=get_modifier(self.obj)
        if not self.mod or c.area.type!='VIEW_3D': return {'CANCELLED'}
        self.region=c.region; self.rv3d=c.region_data
        if not self.rv3d: return {'CANCELLED'}
        self.initial=Vector(get(self.mod,'Offset'))
        self.center=self.obj.matrix_world @ self.initial
        axis=Vector(tuple(float(i==self.axis) for i in range(3)))
        world=self.obj.matrix_world.to_3x3() @ axis
        self.length=world.length
        if self.length<1e-8: return {'CANCELLED'}
        self.direction=world.normalized()
        self.start=self.parameter(c,event)
        if self.start is None:
            self.report({'INFO'},'Orbit the view slightly to drag this axis'); return {'CANCELLED'}
        c.window_manager.modal_handler_add(self); return {'RUNNING_MODAL'}
    def modal(self,c,event):
        if event.type in {'ESC','RIGHTMOUSE'}:
            set_input(self.mod,'Offset',tuple(self.initial)); self.obj.update_tag(); redraw(); return {'CANCELLED'}
        if event.type=='LEFTMOUSE' and event.value=='RELEASE':
            redraw(); return {'FINISHED'}
        if event.type in {'MOUSEMOVE','LEFT_CTRL','RIGHT_CTRL','LEFT_SHIFT','RIGHT_SHIFT'}:
            value=self.parameter(c,event)
            if value is not None:
                offset=self.initial.copy(); offset[self.axis]+=(value-self.start)/self.length
                offset=self.snap(c,event,offset)
                if set_input(self.mod,'Offset',tuple(offset)):
                    self.obj.update_tag(); self.region.tag_redraw()
        return {'RUNNING_MODAL'}

class UVW_OT_scale_box(bpy.types.Operator):
    bl_idname='object.uvw_box_scale_box'
    bl_label='Scale UVW Projection Box'
    bl_options={'INTERNAL','UNDO','BLOCKING'}
    axis: bpy.props.IntProperty(default=3,min=0,max=3)

    def invoke(self,c,event):
        self.obj=c.object; self.mod=get_modifier(self.obj)
        if not self.mod or c.area.type!='VIEW_3D' or not c.region_data:
            return {'CANCELLED'}
        self.region=c.region; self.rv3d=c.region_data
        self.initial=Vector(get(self.mod,'Size'))
        self.center=self.obj.matrix_world @ Vector(get(self.mod,'Offset'))
        self.start_mouse=Vector((event.mouse_x,event.mouse_y))
        self.last_mouse=self.start_mouse.copy()
        self.drag=0.0
        if self.axis!=3:
            direction=Vector(tuple(float(i==self.axis) for i in range(3)))
            direction=Euler(get(self.mod,'Rotation')).to_matrix() @ direction
            world=self.obj.matrix_world.to_3x3() @ direction
            self.length=world.length
            if self.length<1e-8: return {'CANCELLED'}
            self.direction=world.normalized()
            self.screen_center=view3d_utils.location_3d_to_region_2d(self.region,self.rv3d,self.center)
            probe=max(self.initial[self.axis]*self.length*.5, .01)
            screen_tip=view3d_utils.location_3d_to_region_2d(self.region,self.rv3d,self.center+self.direction*probe)
            if self.screen_center is None or screen_tip is None:
                return {'CANCELLED'}
            projected=screen_tip-self.screen_center
            if projected.length<8.:
                self.report({'INFO'},'Orbit the view slightly to scale this axis'); return {'CANCELLED'}
            self.screen_axis=projected.normalized()
            self.units_per_pixel=probe/projected.length
            self.start=0.
            if self.start is None:
                self.report({'INFO'},'Orbit the view slightly to scale this axis')
                return {'CANCELLED'}
            self.last_parameter=self.start
        c.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self,c,event):
        if event.type in {'ESC','RIGHTMOUSE'}:
            set_input(self.mod,'Size',tuple(self.initial)); self.obj.update_tag(); redraw()
            return {'CANCELLED'}
        if event.type=='LEFTMOUSE' and event.value=='RELEASE':
            redraw(); return {'FINISHED'}
        if event.type in {'MOUSEMOVE','LEFT_CTRL','RIGHT_CTRL','LEFT_SHIFT','RIGHT_SHIFT'}:
            precision=.1 if event.shift else 1.
            snap=bool(c.scene.tool_settings.use_snap) != bool(event.ctrl)
            size=self.initial.copy()
            if self.axis==3:
                mouse=Vector((event.mouse_x,event.mouse_y))
                delta=mouse-self.last_mouse; self.last_mouse=mouse
                self.drag+=(delta.x+delta.y)*precision
                factor=math.exp(max(-15.,min(15.,self.drag/180.)))
                if snap and 'INCREMENT' in c.scene.tool_settings.snap_elements:
                    step=.01 if event.shift else .1
                    factor=max(step,round(factor/step)*step)
                factor=max(factor,.00001/max(min(self.initial),.000000001))
                size=self.initial*factor
            else:
                value=(Vector((event.mouse_x,event.mouse_y))-self.start_mouse).dot(self.screen_axis)*self.units_per_pixel
                self.drag+=(value-self.last_parameter)*precision
                self.last_parameter=value
                value=self.initial[self.axis]+2.*self.drag/self.length
                if snap and 'INCREMENT' in c.scene.tool_settings.snap_elements:
                    step=max(1e-8,float(c.space_data.overlay.grid_scale))*(.1 if event.shift else 1.)
                    value=self.initial[self.axis]+round((value-self.initial[self.axis])*self.length/step)*step/self.length
                size[self.axis]=max(.00001,value)
            if set_input(self.mod,'Size',tuple(size)):
                self.obj.update_tag(); self.region.tag_redraw()
        return {'RUNNING_MODAL'}

class UVW_OT_corner_snap(bpy.types.Operator):
    bl_idname='object.uvw_corner_snap'
    bl_label='Drag UVW Projection Corner'
    bl_description='Drag freely with live UV preview; snap near vertices or grid points. Shift disables snapping, Ctrl switches target type'
    bl_options={'INTERNAL','UNDO','BLOCKING'}
    corner: bpy.props.IntProperty(min=0,max=7)

    def invoke(self,c,event):
        self.obj=c.object; self.mod=get_modifier(self.obj)
        if not self.mod or not c.region_data: return {'CANCELLED'}
        self.region=c.region; self.rv3d=c.region_data
        self.region_key=self.region.as_pointer()
        self.initial=Vector(get(self.mod,'Offset'))
        size=Vector(get(self.mod,'Size')); rot=Euler(get(self.mod,'Rotation')).to_matrix()
        corners=projection_corners(self.mod)
        if self.corner>=len(corners): return {'CANCELLED'}
        self.signs=corners[self.corner]; self.initial_size=size.copy(); self.rot=rot
        self.corner_local=rot @ Vector(tuple(size[i]*self.signs[i]*.5 for i in range(3)))
        self.opposite=self.initial-self.corner_local
        self.action=c.preferences.addons[ADDON_ID].preferences.corner_action
        self.anchor=self.obj.matrix_world @ (self.initial+self.corner_local)
        self.inverse=self.obj.matrix_world.inverted_safe()
        prefs=c.preferences.addons[ADDON_ID].preferences
        self.target_mode=prefs.corner_target
        self.snap_radius=float(getattr(prefs,'corner_radius',56))
        self.snap_xray=bool(getattr(prefs,'corner_xray',True))
        self.snap_coords=None; self.snap_view=None; self.snap_projected=None
        mouse=Vector((event.mouse_x-self.region.x,event.mouse_y-self.region.y))
        uv=view3d_utils.location_3d_to_region_2d(self.region,self.rv3d,self.anchor)
        if uv is None: return {'CANCELLED'}
        # Preserve the grab offset when clicking the edge of a handle.
        self.grab_offset=uv-mouse
        self.start_mouse=mouse.copy(); self.dragged=False
        _corner_preview[self.region_key]=(self.obj.as_pointer(),self.anchor.copy(),False)
        self.region.tag_redraw()
        c.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def active_vertex_target(self,c,mouse,deps):
        # Read evaluated positions once per drag. UV-only updates do not change
        # positions; do not rebuild this snapshot on every mouse move.
        if not self.snap_xray: return None
        if self.snap_coords is None:
            obj=self.obj.evaluated_get(deps)
            mesh=obj.data
            count=len(mesh.vertices) if hasattr(mesh,'vertices') else 0
            # Bound cost on dense evaluated meshes: use surface rays instead.
            if not 0<count<=250000:
                self.snap_coords=False
                return None
            coords=np.empty(count*3,dtype=np.float32)
            mesh.vertices.foreach_get('co',coords)
            self.snap_coords=coords.reshape(-1,3)
        if self.snap_coords is False: return None
        world=tuple(tuple(row) for row in self.obj.matrix_world)
        perspective=tuple(tuple(row) for row in self.rv3d.perspective_matrix)
        key=(world,perspective,self.region.width,self.region.height)
        if key!=self.snap_view:
            self.snap_projected=project_vertices(self.snap_coords,world,perspective,self.region.width,self.region.height,self.snap_radius)
            self.snap_view=key
        result=pick_vertex(*self.snap_projected,mouse,self.snap_radius)
        return Vector(result[0]) if result is not None else None

    def vertex_target(self,c,mouse,origin,ray):
        deps=c.evaluated_depsgraph_get()
        # The active mesh has priority, so a nearby unrelated surface cannot
        # steal its target. This also covers corners on the far side of a wall.
        active=self.active_vertex_target(c,mouse,deps)
        if active is not None: return active
        best=None; dist=self.snap_radius*self.snap_radius
        def sample(o,d):
            nonlocal best,dist
            hit,loc,normal,index,obj,matrix=c.scene.ray_cast(deps,o,d)
            if not hit or not obj: return
            if not obj.visible_get(view_layer=c.view_layer,viewport=c.space_data): return
            if c.space_data.local_view and not obj.local_view_get(c.space_data): return
            mesh=obj.evaluated_get(deps).data
            if not hasattr(mesh,'polygons') or not 0<=index<len(mesh.polygons): return
            for i in mesh.polygons[index].vertices:
                p=matrix @ mesh.vertices[i].co
                uv=view3d_utils.location_3d_to_region_2d(self.region,self.rv3d,p)
                if uv is not None:
                    d2=(uv-mouse).length_squared
                    if d2<dist: best=p; dist=d2
        sample(origin,ray)
        # Search beyond a single polygon, including silhouettes. A very close
        # direct hit needs no extra rays; otherwise sample around the cursor.
        if dist>8.*8.:
            r=self.snap_radius*.65; d=r*.70710678
            for dx,dy in ((r,0),(-r,0),(0,r),(0,-r),(d,d),(-d,d),(d,-d),(-d,-d)):
                pos=mouse+Vector((dx,dy))
                sample(view3d_utils.region_2d_to_origin_3d(self.region,self.rv3d,pos),
                       view3d_utils.region_2d_to_vector_3d(self.region,self.rv3d,pos))
        return best

    def grid_target(self,c,mouse,origin,ray):
        # Preserve the original ground/principal-grid behavior, but only
        # attract the handle when close to a grid intersection on screen.
        axis=2 if self.rv3d.is_perspective else max(range(3),key=lambda i:abs(ray[i]))
        if abs(ray[axis])<1e-8: return None
        t=-origin[axis]/ray[axis]
        if self.rv3d.is_perspective and t<0: return None
        p=origin+ray*t
        step=max(1e-8,float(c.space_data.overlay.grid_scale))
        target=Vector(tuple(0. if i==axis else round(p[i]/step)*step for i in range(3)))
        uv=view3d_utils.location_3d_to_region_2d(self.region,self.rv3d,target)
        return target if uv is not None and (uv-mouse).length_squared<=self.snap_radius*self.snap_radius else None

    def finish(self,c,cancel=False):
        _corner_preview.pop(self.region_key,None)
        self.snap_coords=None; self.snap_view=None; self.snap_projected=None
        if cancel:
            try:
                changed=set_input(self.mod,'Offset',tuple(self.initial))
                changed=set_input(self.mod,'Size',tuple(self.initial_size)) or changed
                if changed: self.obj.update_tag()
            except (ReferenceError,RuntimeError,AttributeError): pass
        try: self.region.tag_redraw()
        except ReferenceError: pass
        redraw()
        return {'CANCELLED'} if cancel or not self.dragged else {'FINISHED'}

    def cancel(self,c):
        self.finish(c,True)

    def modal(self,c,event):
        if event.type in {'ESC','RIGHTMOUSE'}: return self.finish(c,True)
        if event.type=='LEFTMOUSE' and event.value=='RELEASE': return self.finish(c)
        if event.type not in {'MOUSEMOVE','INBETWEEN_MOUSEMOVE','LEFT_CTRL','RIGHT_CTRL','LEFT_SHIFT','RIGHT_SHIFT'}:
            return {'RUNNING_MODAL'}
        mouse=Vector((event.mouse_x-self.region.x,event.mouse_y-self.region.y))
        if not self.dragged and (mouse-self.start_mouse).length_squared<1.: return {'RUNNING_MODAL'}
        self.dragged=True
        pos=mouse+self.grab_offset
        try:
            # Always derive a free location at the original corner depth.
            # A missing snap target must not freeze the live projection.
            free=view3d_utils.region_2d_to_location_3d(self.region,self.rv3d,pos,self.anchor)
            target=None
            if not event.shift:
                origin=view3d_utils.region_2d_to_origin_3d(self.region,self.rv3d,pos)
                ray=view3d_utils.region_2d_to_vector_3d(self.region,self.rv3d,pos)
                mode=self.target_mode if not event.ctrl else ('GRID' if self.target_mode=='VERTEX' else 'VERTEX')
                target=self.vertex_target(c,pos,origin,ray) if mode=='VERTEX' else self.grid_target(c,pos,origin,ray)
            local=self.inverse @ (target if target is not None else free)
            if self.action=='FIT':
                # Preserve the opposite corner and the unused Plane axis.
                delta=self.rot.transposed() @ (local-self.opposite)
                size=self.initial_size.copy(); half=Vector((0.,0.,0.))
                for i,sign in enumerate(self.signs):
                    if sign:
                        size[i]=max(.00001,delta[i]*sign)
                        half[i]=size[i]*sign*.5
                offset=self.opposite+self.rot @ half
                changed=set_input(self.mod,'Size',tuple(size))
                changed=set_input(self.mod,'Offset',tuple(offset)) or changed
                actual=self.obj.matrix_world @ (offset+self.rot @ half)
            else:
                changed=set_input(self.mod,'Offset',tuple(local-self.corner_local))
                actual=self.obj.matrix_world @ local
            # Mark the actual snap target, or the moving corner when free.
            _corner_preview[self.region_key]=(self.obj.as_pointer(),(target if target is not None else actual).copy(),target is not None)
            if changed: self.obj.update_tag()
            self.region.tag_redraw()
        except (ReferenceError,RuntimeError,AttributeError):
            return self.finish(c,True)
        return {'RUNNING_MODAL'}

class UVW_GT_fixed_handle(bpy.types.Gizmo):
    bl_idname = 'VIEW3D_GT_uvw_fixed_handle'

    def setup(self):
        self.handle_style = 'MOVE'
        self.shapes = {}
        def cuboid(x0,x1,y0,y1,z0,z1):
            v=[(x,y,z) for z in (z0,z1) for y in (y0,y1) for x in (x0,x1)]
            faces=((0,2,3,1),(4,5,7,6),(0,1,5,4),(2,6,7,3),(0,4,6,2),(1,3,7,5))
            return [v[i] for a,b,c,d in faces for i in (a,b,c,a,c,d)]
        shaft=cuboid(-.013,.013,-.013,.013,.08,.82)
        cube=cuboid(-.065,.065,-.065,.065,.80,.93)
        cone=[]
        ring=[]
        for i in range(32):
            a=2*math.pi*i/32; b=2*math.pi*(i+1)/32
            p=(.065*math.cos(a),.065*math.sin(a),.79)
            q=(.065*math.cos(b),.065*math.sin(b),.79)
            cone.extend((p,q,(0,0,1.0),q,p,(0,0,.79)))
            def r(t,k): return (k*math.cos(t),k*math.sin(t),0.)
            p,q,u,v=r(a,.14),r(b,.14),r(a,.18),r(b,.18)
            ring.extend((p,u,v,p,v,q))
        self.shapes['MOVE']=self.new_custom_shape('TRIS',shaft+cone)
        self.shapes['SCALE']=self.new_custom_shape('TRIS',shaft+cube)
        self.shapes['UNIFORM']=self.new_custom_shape('TRIS',ring)
        self.shapes['CORNER']=self.new_custom_shape('TRIS',cuboid(-.075,.075,-.075,.075,-.075,.075))
        # Slightly thicker hit areas, without changing visible geometry.
        hit_shaft=cuboid(-.035,.035,-.035,.035,.08,.83)
        self.hits={k:self.new_custom_shape('TRIS',hit_shaft+cuboid(-.09,.09,-.09,.09,.78,1.02)) for k in ('MOVE','SCALE')}
        self.hits['UNIFORM']=self.shapes['UNIFORM']
        self.hits['CORNER']=self.new_custom_shape('TRIS',cuboid(-.16,.16,-.16,.16,-.16,.16))

    def draw(self, context):
        self.draw_custom_shape(self.shapes[self.handle_style])

    def draw_select(self, context, select_id):
        self.draw_custom_shape(self.hits[self.handle_style], select_id=select_id)


class UVW_GGT_box(bpy.types.GizmoGroup):
    bl_idname='VIEW3D_GGT_uvw_box_transform'
    bl_label='UVW Box Transform'
    bl_space_type='VIEW_3D'
    bl_region_type='WINDOW'
    bl_options={'3D','PERSISTENT'}

    @classmethod
    def poll(cls,c):
        a=c.preferences.addons.get(ADDON_ID)
        m=get_modifier(c.object)
        return bool(a and guides_visible(m) and object_mode(c) and m and m.show_viewport and c.space_data.overlay.show_overlays and obj_visible(c))

    def setup(self,c):
        self.items=[]
        for mode,prop in [('MOVE','Offset'),('ROTATE','Rotation'),('SCALE','Size')]:
            for i,color in enumerate(((.9,.12,.12),(.25,.8,.15),(.18,.42,1.))):
                gz=self.gizmos.new('GIZMO_GT_dial_3d' if mode=='ROTATE' else 'VIEW3D_GT_uvw_fixed_handle')
                if mode!='ROTATE': gz.handle_style=mode
                gz.color=color; gz.alpha=.85
                gz.color_highlight=(1.,1.,.55); gz.alpha_highlight=1.
                gz.scale_basis=1.15 if mode=='ROTATE' else 1.
                gz.use_draw_modal=True
                gz.use_draw_value=False
                gz.matrix_offset=Matrix.Identity(4)
                gz.use_undo=True
                item={'gz':gz,'mode':mode,'prop':prop,'axis':i,'obj':None,'mod':None,'base':0.,'factor':1.}
                self.items.append(item)
                if mode=='MOVE':
                    gz.target_set_operator('object.uvw_box_move_axis').axis=i
                elif mode=='SCALE':
                    gz.target_set_operator('object.uvw_box_scale_box').axis=i
                else:
                    self.bind(item)
        self.uniform=self.gizmos.new('VIEW3D_GT_uvw_fixed_handle')
        self.uniform.handle_style='UNIFORM'
        self.uniform.color=(.9,.9,.9); self.uniform.alpha=.95
        self.uniform.color_highlight=(1.,1.,.55); self.uniform.alpha_highlight=1.
        self.uniform.scale_basis=1.0; self.uniform.matrix_offset=Matrix.Identity(4)
        self.uniform.use_draw_modal=True; self.uniform.use_undo=True
        self.uniform.target_set_operator('object.uvw_box_scale_box').axis=3
        self.corners=[]
        for i in range(8):
            gz=self.gizmos.new('VIEW3D_GT_uvw_fixed_handle')
            gz.handle_style='CORNER'; gz.color=(1.,.65,.12); gz.alpha=.95
            gz.color_highlight=(1.,1.,.6); gz.alpha_highlight=1.
            gz.scale_basis=.65; gz.use_draw_modal=True; gz.use_undo=True
            gz.target_set_operator('object.uvw_corner_snap').corner=i
            self.corners.append(gz)

    def bind(self,item):
        def read():
            m=item['mod']
            if m is None: return 0.
            try: return (float(get(m,item['prop'])[item['axis']])-item['base'])/item['factor']
            except (ReferenceError,AttributeError,TypeError): return 0.
        def write(value):
            m=item['mod']; obj=item['obj']
            if m is None or obj is None: return
            try:
                vals=list(get(m,item['prop']))
                v=item['base']+float(value)*item['factor']
                vals[item['axis']]=max(.00001,v) if item['mode']=='SCALE' else v
                if set_input(m,item['prop'],tuple(vals)):
                    obj.update_tag()
                    redraw()
            except (ReferenceError,AttributeError,TypeError,RuntimeError):
                import traceback
                traceback.print_exc()
        item['gz'].target_set_handler('offset',get=read,set=write)

    def draw_prepare(self,c):
        obj=c.object; m=get_modifier(obj)
        mode=gizmo_mode(m)
        offset=Vector(get(m,'Offset')); rot=Euler(get(m,'Rotation'))
        center=obj.matrix_world @ offset
        linear=obj.matrix_world.to_3x3()
        prefs=c.preferences.addons[ADDON_ID].preferences
        show_corners=mode=='MOVE' and prefs.corner_snap and ('Projection Mode' not in sockets(m) or int(get(m,'Projection Mode')) in (0,4))
        size=Vector(get(m,'Size'))
        corners=projection_corners(m) if show_corners else ()
        for i,gz in enumerate(self.corners):
            gz.hide=i>=len(corners)
            if not gz.hide:
                mat=Matrix.Identity(4)
                mat.translation=obj.matrix_world @ (offset+rot.to_matrix() @ Vector(tuple(size[k]*corners[i][k]*.5 for k in range(3))))
                gz.matrix_basis=mat
        self.uniform.hide=mode!='SCALE'
        if not self.uniform.hide:
            mat=c.region_data.view_rotation.to_matrix().to_4x4()
            mat.translation=center
            self.uniform.matrix_basis=mat
        for item in self.items:
            gz=item['gz']; axis=item['axis']; kind=item['mode']
            gz.hide=kind!=mode
            if gz.hide or (kind=='ROTATE' and gz.is_modal): continue
            item['obj']=obj; item['mod']=m
            item['base']=float(get(m,item['prop'])[axis])
            direction=Vector((float(axis==0),float(axis==1),float(axis==2)))
            if kind=='SCALE': direction=rot.to_matrix() @ direction
            elif kind=='ROTATE':
                # XYZ Euler component axes: later rotations orient earlier axes.
                if axis==0: direction=Euler((0.,rot.y,rot.z)).to_matrix() @ direction
                elif axis==1: direction=Euler((0.,0.,rot.z)).to_matrix() @ direction
            direction=linear @ direction
            length=max(direction.length,1e-8)
            item['factor']=1. if kind=='ROTATE' else (2. if kind=='SCALE' else 1.)/length
            mat=direction.normalized().to_track_quat('Z','Y').to_matrix().to_4x4()
            mat.translation=center
            gz.matrix_basis=mat


_menus = []
_registered = []

def draw_add_modifier(self, context):
    if context.object and context.object.type in {'MESH','CURVE'}:
        self.layout.operator('object.uvw_box_add', text='UVW Box Map', icon='MOD_UVPROJECT')

def sync_checker(obj):
    preview=checker_preview.find(obj)
    mapping=get_modifier(obj)
    if not preview or not mapping:
        raise ValueError('Enable a checker preview and select a UVW modifier first')
    available=sockets(mapping)
    if 'UV Map' not in available: raise ValueError('Repair / Upgrade UVW Modifier first')
    name=get(mapping,'UV Map',available)
    if not name: raise ValueError('Choose a UV set first')
    if not mapping.show_viewport: raise ValueError('Enable UVW mapping in the viewport first')
    if preview.node_group.get(checker_preview.UV_KEY)!=name:
        checker_preview.enable(obj,name)
    redraw()


def draw_checker_controls(layout,c,m):
    checker_preview.draw(layout,c,m)
    preview=checker_preview.find(c.object)
    if preview and m and 'UV Map' in sockets(m):
        if preview.node_group.get(checker_preview.UV_KEY)!=get(m,'UV Map'):
            layout.operator('object.uvw_checker_preview',text='Refresh Checker UV Set',icon='FILE_REFRESH').refresh=True


class UVW_OT_clear_checkers(bpy.types.Operator):
    bl_idname = 'object.uvw_clear_checkers'
    bl_label = 'Remove Scene Checker Previews'
    bl_description = 'Remove UVW checker modifiers from editable objects in this scene before export'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        count = skipped = 0
        for obj in list(context.scene.objects):
            if not checker_preview.find(obj):
                continue
            if not obj.is_editable or obj.override_library or obj.mode != 'OBJECT':
                skipped += 1
                continue
            while checker_preview.find(obj):
                checker_preview.remove(obj)
                count += 1
        self.report({'WARNING'} if skipped else {'INFO'},
                    f'Removed {count} checker previews. Skipped {skipped} objects')
        return {'FINISHED'}


class UVW_OT_checker_preview(bpy.types.Operator):
    bl_idname='object.uvw_checker_preview'
    bl_label='Toggle UV Checker Preview'
    bl_description='Temporarily show the supplied checker using the evaluated UV set; original materials remain unchanged'
    bl_options={'REGISTER','UNDO'}
    refresh: bpy.props.BoolProperty(default=False,options={'HIDDEN','SKIP_SAVE'})
    @classmethod
    def poll(cls,c):
        return bool(object_mode(c) and (get_modifier(c.object) or checker_preview.find(c.object)))
    def execute(self,c):
        obj=c.object
        try:
            if self.refresh:
                sync_checker(obj)
            elif checker_preview.find(obj):
                checker_preview.remove(obj)
            else:
                m=get_modifier(obj)
                name=get(m,'UV Map')
                if not name: raise ValueError('Choose a UV set first')
                if not m.show_viewport: raise ValueError('Enable UVW mapping in the viewport first')
                checker_preview.enable(obj,name)
                select_modifier(obj,m)
            redraw()
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc)); return {'CANCELLED'}


class UVW_OT_auto_plane_transfer(bpy.types.Operator):
    bl_idname='object.uvw_auto_plane_transfer'
    bl_label='Auto Plane Normal Transfer'
    bl_description='Automatically create a hidden flat source plane and a native Custom Normals Data Transfer modifier'
    bl_options={'REGISTER','UNDO'}
    direction: bpy.props.EnumProperty(name='Direction',items=[('AUTO','Auto','Fit a flat plane to the mesh surface and match its dominant facing direction'),('PROJECTION','Projection Plane','Use the rotated UVW projection plane'),('X','Local X','Object local X'),('Y','Local Y','Object local Y'),('Z','Local Z','Object local Z')],default='AUTO')
    flip: bpy.props.BoolProperty(name='Flip Direction',default=False)
    strength: bpy.props.FloatProperty(name='Mix Factor',default=1.0,min=0.0,max=1.0)
    @classmethod
    def poll(cls,c):
        return bool(c.object and c.object.type=='MESH' and c.object.mode=='OBJECT' and c.object.is_editable and get_modifier(c.object) and len(c.object.data.polygons))
    def execute(self,c):
        obj=c.object; uvw=get_modifier(obj)
        source=None; data=None; transfer=None; created=False; old_source=None
        source_created=False; old_data=None; old_matrix=None
        created_collection = None
        try:
            mesh=obj.data
            mesh.calc_loop_triangles()
            coords=np.empty(len(mesh.vertices)*3,dtype=np.float32)
            mesh.vertices.foreach_get('co',coords)
            coords=coords.reshape(-1,3)
            triangles=np.empty(len(mesh.loop_triangles)*3,dtype=np.int32)
            mesh.loop_triangles.foreach_get('vertices',triangles)
            triangles=triangles.reshape(-1,3)
            ambiguous=False
            if self.direction=='AUTO':
                normal,ambiguous=plane_orientation(coords,triangles)
                n=Vector(normal)
            elif self.direction=='PROJECTION':
                a,b=projection_axes(uvw); n=Vector((0,0,0)); n[3-a-b]=1.0
                n=Euler(get(uvw,'Rotation')).to_matrix() @ n
                normal,ambiguous=plane_orientation(coords,triangles,tuple(n))
                n=Vector(normal)
            else:
                axis='XYZ'.index(self.direction)
                n=Vector(tuple(float(i==axis) for i in range(3)))
            points=[Vector(p) for p in obj.bound_box]
            lo=Vector(tuple(min(p[i] for p in points) for i in range(3)))
            hi=Vector(tuple(max(p[i] for p in points) for i in range(3)))
            center=(lo+hi)*0.5
            if self.flip: n.negate()
            n.normalize()
            ref=Vector((0,0,1)) if abs(n.z)<0.9 else Vector((1,0,0))
            u=ref.cross(n).normalized(); v=n.cross(u).normalized()
            pu=coords @ np.asarray(tuple(u)); pv=coords @ np.asarray(tuple(v)); pn=coords @ np.asarray(tuple(n))
            center=u*float((pu.min()+pu.max())*0.5)+v*float((pv.min()+pv.max())*0.5)+n*float(pn.max())
            w=max(1e-4,float(pu.max()-pu.min())*0.505)
            h=max(1e-4,float(pv.max()-pv.min())*0.505)
            verts=[tuple(center+u*(s*w)+v*(t*h)) for s,t in ((-1,-1),(1,-1),(1,1),(-1,1))]
            data=bpy.data.meshes.new('UVW Normal Source Plane')
            data.from_pydata(verts,[],[(0,1,2,3)]); data.update()
            data.polygons[0].use_smooth=True
            data.normals_split_custom_set([tuple(n)]*4)
            transfer=next((m for m in obj.modifiers if m.type=='DATA_TRANSFER' and m.object and m.object.get('uvw_auto_normal_source') and m.object.get('uvw_normal_owner')==obj),None)
            if transfer is not None:
                old_source=transfer.object
                source=old_source
            else:
                # Reuse the owned source even if the transfer was applied or removed.
                source=next((o for o in bpy.data.objects if o.type=='MESH' and o.get('uvw_auto_normal_source') and o.get('uvw_normal_owner')==obj and o.is_editable),None)
            if source is None:
                # Reserve space for the suffix Blender adds when names collide.
                label = ('UVW Normal Source - ' + obj.name).encode('utf-8')[:59].decode('utf-8', 'ignore')
                source = bpy.data.objects.new(label, data)
                source_created=True
                source['uvw_auto_normal_source']=True
                source['uvw_normal_owner']=obj
            else:
                old_data=source.data
                old_matrix=source.matrix_world.copy()
                source.data=data
            # The transfer reference alone does not keep an unlinked source on reload.
            if source.name not in c.scene.objects:
                helpers = next((child for child in c.scene.collection.children
                                if child.get('uvw_helper_collection') and child.is_editable
                                and child.library is None and child.users == 1), None)
                if helpers is None:
                    helpers = bpy.data.collections.new('UVW Normal Helpers')
                    created_collection = helpers
                    helpers['uvw_helper_collection'] = True
                    helpers.hide_render = True
                    helpers.hide_select = True
                    c.scene.collection.children.link(helpers)
                helpers.objects.link(source)
            source.matrix_world = obj.matrix_world.copy()
            source.hide_render = True
            source.hide_select = True
            if source.name in c.view_layer.objects:
                source.hide_set(True, view_layer=c.view_layer)
            if transfer is None:
                transfer=obj.modifiers.new('UVW Plane Normal Transfer','DATA_TRANSFER'); created=True
            transfer.use_object_transform=False
            transfer.use_vert_data=False; transfer.use_edge_data=False; transfer.use_poly_data=False
            transfer.use_loop_data=True; transfer.data_types_loops={'CUSTOM_NORMAL'}
            transfer.loop_mapping='NEAREST_POLYNOR'; transfer.use_max_distance=False
            transfer.mix_mode='REPLACE'; transfer.mix_factor=self.strength
            transfer.object=source
            transfer.show_viewport=True; transfer.show_render=True
            redraw()
        except Exception as exc:
            if transfer is not None:
                if created: obj.modifiers.remove(transfer)
                elif old_source is not None: transfer.object=old_source
            if source is not None:
                if source_created:
                    bpy.data.objects.remove(source,do_unlink=True)
                elif old_data is not None:
                    source.data=old_data
                    source.matrix_world=old_matrix
            if created_collection and not created_collection.objects:
                bpy.data.collections.remove(created_collection)
            if data is not None and data.users==0: bpy.data.meshes.remove(data)
            self.report({'ERROR'},str(exc)); return {'CANCELLED'}
        if old_data is not None and old_data.users==0:
            bpy.data.meshes.remove(old_data)
        if ambiguous and self.direction in {'AUTO','PROJECTION'}:
            self.report({'INFO'},'Plane fitted; front/back ambiguous. Use F9 Flip Direction if needed.')
        else:
            self.report({'INFO'},'Flat source plane aligned to mesh facing direction; Custom Normals transfer configured')
        return {'FINISHED'}

class UVW_OT_island_transform(bpy.types.Operator):
    bl_idname='object.uvw_island_transform'; bl_label='Transform UV Islands'; bl_options={'REGISTER','UNDO'}
    action: bpy.props.EnumProperty(items=[('VERTICAL','Orient Vertical','Align long island axes to V'),('HORIZONTAL','Orient Horizontal','Align long island axes to U'),('FLIP_U','Flip X','Mirror each island in U'),('FLIP_V','Flip Y','Mirror each island in V'),('RESET','Reset','Remove island transforms')])
    @classmethod
    def poll(cls,c): return object_mode(c) and c.object.type=='MESH' and bool(get_modifier(c.object))
    def execute(self,c):
        obj=c.object; m=get_modifier(obj)
        try:
            if self.action!='RESET' and m.node_group.get('uvw_projection_revision',0)!=PROJECTION_REVISION:
                if 'FINISHED' not in bpy.ops.object.uvw_box_upgrade(): return {'CANCELLED'}
                m=get_modifier(obj)
            if instance_conflict(obj,m): raise ValueError('Make UVW Instance Independent first')
            settings=obj.uvw_route_settings
            face_mask=None
            if 'Use Vertex Group' in sockets(m) and get(m,'Use Vertex Group'):
                group=obj.vertex_groups.get(get(m,'Vertex Group'))
                if group is None: raise ValueError('Choose an existing vertex group')
                face_mask=island_tools.group_faces(obj.data,group.index,get(m,'Weight Threshold'),get(m,'Invert Vertex Group'))
            count=island_tools.apply(obj,m,c,self.action,get(m,'UV Map'),settings.island_split,settings.island_threshold,settings.island_pack,settings.island_padding,face_mask=face_mask, attr_names=tuple(attribute_name(m,b) for b in island_tools.ATTRS), allowed_previous=is_box)
        except Exception as e:
            self.report({'ERROR'},str(e)); return {'CANCELLED'}
        _seam_cache.clear(); _seam_pending.clear(); _seam_retry.clear(); redraw()
        self.report({'INFO'},'Island orientation reset' if self.action=='RESET' else f'Transformed {count} UV islands')
        return {'FINISHED'}

def draw_island_controls(layout,c):
    if c.object.type!='MESH': return
    box=layout.box(); box.label(text='UV Island Orientation')
    settings=c.object.uvw_route_settings
    box.prop(settings,'island_split')
    if settings.island_split: box.prop(settings,'island_threshold')
    box.prop(settings,'island_pack')
    if settings.island_pack: box.prop(settings,'island_padding')
    row=box.row(align=True)
    row.operator('object.uvw_island_transform',text='Vertical').action='VERTICAL'
    row.operator('object.uvw_island_transform',text='Horizontal').action='HORIZONTAL'
    row=box.row(align=True)
    row.operator('object.uvw_island_transform',text='Flip X').action='FLIP_U'
    row.operator('object.uvw_island_transform',text='Flip Y').action='FLIP_V'
    box.operator('object.uvw_island_transform',text='Reset Orientation').action='RESET'
    box.label(text='Reorient after changing projection or topology',icon='INFO')

class UVW_OT_cleanup_normal_sources(bpy.types.Operator):
    bl_idname='object.uvw_cleanup_normal_sources'
    bl_label='Clean Orphaned Normal Sources'
    bl_description='Remove local UVW helper planes whose owner is gone and which are not referenced by any other data except collections'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c): return c.mode=='OBJECT'
    def invoke(self,c,event): return c.window_manager.invoke_confirm(self,event)
    def execute(self,c):
        candidates=[o for o in bpy.data.objects if o.type=='MESH' and o.get('uvw_auto_normal_source') and not o.get('uvw_normal_owner') and o.is_editable and o.library is None and o.override_library is None and not o.use_fake_user]
        users = bpy.data.user_map(subset=set(candidates)) if candidates else {}
        removed=0
        for source in candidates:
            # user_map also reports Scene for objects inside nested collections.
            # Count direct collection links too, so another ID reference is
            # never mistaken for a collection link from the same datablock.
            if source.users>len(source.users_collection): continue
            if any(not (
                (isinstance(user, bpy.types.Collection) and user.objects.get(source.name) == source)
                or (isinstance(user, bpy.types.Scene) and user.objects.get(source.name) == source)
            ) for user in users.get(source, ())):
                continue
            data=source.data
            bpy.data.objects.remove(source,do_unlink=True)
            if data is not None and data.users==0 and data.library is None and not data.use_fake_user:
                bpy.data.meshes.remove(data)
            removed+=1
        # Only direct child collections created by this add-on in the current scene.
        empty = {group for group in c.scene.collection.children
                 if group.get('uvw_helper_collection') and group.is_editable
                 and not group.objects and not group.children and group.users == 1
                 and not group.library and not group.override_library
                 and not group.use_fake_user and not group.asset_data}
        references = bpy.data.user_map(subset=empty) if empty else {}
        cleared = 0
        for group in empty:
            if references.get(group, set()) - {c.scene, c.scene.collection}:
                continue
            bpy.data.collections.remove(group)
            cleared += 1
        self.report({'INFO'}, f'Removed {removed} orphaned sources and {cleared} empty helper collections')
        redraw()
        return {'FINISHED'}


def draw_normal_controls(layout,c):
    if c.object.type!='MESH': return
    box=layout.box(); box.label(text='Mesh Normals')
    box.operator('object.uvw_auto_plane_transfer',icon='MOD_DATA_TRANSFER')
    box.label(text='Reuses one hidden source plane per object')
    box.operator('object.uvw_cleanup_normal_sources',icon='TRASH')
    m=get_modifier(c.object)
    if m and 'Use Vertex Group' in sockets(m) and get(m,'Use Vertex Group'):
        box.label(text='Normal transfer is not UV-masked',icon='INFO')

classes=(UVW_OT_clear_checkers,UVW_OT_cleanup_normal_sources,UVW_OT_select_instance,UVW_MT_instances,UVW_OT_independent_instance,UVW_OT_island_transform,UVW_OT_auto_plane_transfer,UVWRouteSettings,UVWPreferences,UVW_OT_checker_preview,UVW_OT_size_preset,UVW_OT_anchor_corner,UVW_OT_plane_axis,UVW_OT_plane_fit,UVW_OT_route_loops,UVW_OT_prepare_routing,UVW_OT_before_subdivision,UVW_OT_seam_overlay,UVW_OT_pipe_seam,UVW_MT_pipe_seam,UVW_OT_rebuild_pipe,UVW_OT_projection_mode,UVW_OT_add,UVW_OT_fit,UVW_OT_bake,UVW_OT_select_uv_set,UVW_OT_new_uv_set,UVW_OT_init_edit_uv,UVW_MT_uv_sets,UVW_OT_upgrade,UVW_OT_move_axis,UVW_OT_corner_snap,UVW_OT_scale_box,UVW_OT_gizmo_control,UVW_PT_panel,UVW_PT_modifier_tools,UVW_GT_fixed_handle,UVW_GGT_box)
def register():
    if _registered: return
    try:
        _register_impl()
    except Exception:
        unregister()
        raise

def _register_impl():
    global _handle
    for cls in classes:
        bpy.utils.register_class(cls)
        _registered.append(cls)
    checker_preview.register()
    bpy.types.Object.uvw_route_settings=bpy.props.PointerProperty(type=UVWRouteSettings)
    # Prefer the native Edit modifier category alongside UV Project / UV Warp.
    # The root fallback supports Blender builds that lack the category menu.
    modifier_menu = getattr(bpy.types, 'OBJECT_MT_modifier_add_edit', None)
    if modifier_menu is None:
        modifier_menu = getattr(bpy.types, 'OBJECT_MT_modifier_add', None)
    if modifier_menu is not None:
        modifier_menu.append(draw_add_modifier)
        _menus.append(modifier_menu)
    viewport_menu = getattr(bpy.types, 'VIEW3D_MT_object', None)
    if viewport_menu is not None:
        viewport_menu.append(draw_add_modifier)
        _menus.append(viewport_menu)
    for handlers in (bpy.app.handlers.load_post,bpy.app.handlers.undo_post,bpy.app.handlers.redo_post):
        if invalidate_seam_cache not in handlers: handlers.append(invalidate_seam_cache)
    if invalidate_updated_seams not in bpy.app.handlers.depsgraph_update_post: bpy.app.handlers.depsgraph_update_post.append(invalidate_updated_seams)
    if not bpy.app.background: _handle=bpy.types.SpaceView3D.draw_handler_add(draw_guides,(),'WINDOW','POST_VIEW')
def unregister():
    global _handle
    if bpy.app.timers.is_registered(refresh_seam_queue): bpy.app.timers.unregister(refresh_seam_queue)
    checker_preview.unregister()
    if hasattr(bpy.types.Object,'uvw_route_settings'): del bpy.types.Object.uvw_route_settings
    for handlers in (bpy.app.handlers.load_post,bpy.app.handlers.undo_post,bpy.app.handlers.redo_post):
        if invalidate_seam_cache in handlers: handlers.remove(invalidate_seam_cache)
    if invalidate_updated_seams in bpy.app.handlers.depsgraph_update_post: bpy.app.handlers.depsgraph_update_post.remove(invalidate_updated_seams)
    _seam_cache.clear(); _seam_pending.clear(); _seam_retry.clear(); _guide_cache.clear(); _corner_preview.clear()
    if _handle is not None: bpy.types.SpaceView3D.draw_handler_remove(_handle,'WINDOW'); _handle=None
    for menu in reversed(_menus):
        menu.remove(draw_add_modifier)
    _menus.clear()
    for cls in reversed(_registered): bpy.utils.unregister_class(cls)
    _registered.clear()
    redraw()
