"""Expanded Blender runtime checks and diagnostic benchmark. Run with factory startup on a disposable process."""
import bpy, sys, time, math, traceback
import numpy as np
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import uvw_box_map as a
passes=[]; failures=[]
def test(name, fn):
    start=time.perf_counter()
    try:
        fn(); passes.append(name); print(f'AUDIT PASS {name} ({time.perf_counter()-start:.3f}s)',flush=True)
    except Exception as exc:
        failures.append(name); print(f'AUDIT FAIL {name}: {exc}',flush=True); traceback.print_exc()
def clear():
    if bpy.context.object and bpy.context.object.mode != 'OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
    for o in list(bpy.data.objects): bpy.data.objects.remove(o,do_unlink=True)
def active(obj):
    for o in bpy.context.selected_objects: o.select_set(False)
    obj.select_set(True); bpy.context.view_layer.objects.active=obj
def op(name, **kwargs):
    result=getattr(bpy.ops.object,name)(**kwargs)
    assert result=={'FINISHED'},(name,result)
def add():
    op('uvw_box_add'); return a.get_modifier(bpy.context.object)
def cube():
    clear(); bpy.ops.mesh.primitive_cube_add(); return bpy.context.object,add()
def uv(obj,m,name=None):
    obj.update_tag(); bpy.context.view_layer.update()
    deps=bpy.context.evaluated_depsgraph_get(); e=obj.evaluated_get(deps)
    mesh=e.to_mesh(preserve_all_data_layers=True,depsgraph=deps)
    try:
        layer=mesh.uv_layers.get(name or a.get(m,'UV Map'))
        assert layer is not None, 'Missing UV map'
        arr=np.empty(len(mesh.loops)*2,np.float32); layer.uv.foreach_get('vector',arr)
        assert np.isfinite(arr).all() and len(arr)>0
        return arr.reshape(-1,2)
    finally: e.to_mesh_clear()
def compatibility():
    obj,m=cube()
    for name in ('Size','Offset','Rotation','UV Map','Use Vertex Group','Vertex Group','Weight Threshold','Projection Mode'):
        data, prop=a.input_binding(m,name); assert data.path_resolve(prop) is not None
    a.set_input(m,'Size',(2.,2.,2.)); a.set_input(m,'UV Map','CompatUV')
    for mode in ('BOX','SPHERE','CYLINDER','PLANE'):
        op('uvw_projection_mode',mode=mode); uv(obj,m)
    op('uvw_checker_preview'); p=a.checker_preview.find(obj); assert p and not p.show_render
    a.set_input(m,'UV Map','CompatUV2'); op('uvw_checker_preview',refresh=True)
    assert a.checker_preview.find(obj).node_group.get(a.checker_preview.UV_KEY)=='CompatUV2'
    obj.modifiers.remove(m); assert a.UVW_PT_modifier_tools.poll(bpy.context)
    op('uvw_checker_preview'); assert not a.checker_preview.find(obj)
def planar():
    clear(); bpy.ops.mesh.primitive_plane_add(size=2); obj=bpy.context.object; m=add()
    op('uvw_projection_mode',mode='PLANE'); op('uvw_plane_axis',axis=0); op('uvw_plane_fit')
    u=uv(obj,m); np.testing.assert_allclose(u.min(0),(0,0),atol=1e-5); np.testing.assert_allclose(u.max(0),(1,1),atol=1e-5)
    op('uvw_box_new_uv_set',uv_name='OtherUV'); u=uv(obj,m); assert 'OtherUV' in obj.data.uv_layers
    op('uvw_box_bake'); assert not a.box_modifiers(obj)
    baked=np.empty(len(obj.data.loops)*2,np.float32); obj.data.uv_layers['OtherUV'].uv.foreach_get('vector',baked)
    np.testing.assert_allclose(baked.reshape(-1,2),u,atol=1e-6)
def routing():
    obj,m=cube(); later=obj.modifiers.new('Later subdivision','SUBSURF')
    op('uvw_route_loops'); assert a.get(m,'Use Routed Seams') and not a.get(m,'Capture Routing Labels')
    assert later.show_viewport and obj.data.attributes.get(a.attribute_name(m,a.ROUTE_ATTRIBUTE))
    obj.uvw_route_settings.sharp_cuts=True; op('uvw_route_loops')
    assert obj.data.attributes.get(a.attribute_name(m,a.SHARP_OFFSET)); uv(obj,m)
def pipe():
    clear(); bpy.ops.mesh.primitive_cylinder_add(vertices=16,radius=1,depth=4,end_fill_type='NOTHING')
    obj=bpy.context.object; m=add()
    op('uvw_projection_mode',mode='PIPE'); assert a.get(m,'Projection Mode')==3
    assert obj.data.attributes.get(a.attribute_name(m,a.PIPE_ATTRIBUTE))
    for name in ('Constrain U','Constrain V'): a.set_input(m,name,True)
    u=uv(obj,m); np.testing.assert_allclose(u.min(0),(0,0),atol=1e-5); np.testing.assert_allclose(u.max(0),(1,1),atol=1e-5)
    op('uvw_pipe_seam',placement='PX'); uv(obj,m)
def curve():
    clear(); c=bpy.data.curves.new('Tube','CURVE'); c.dimensions='3D'; c.bevel_depth=.2
    s=c.splines.new('POLY'); s.points.add(2)
    for p,co in zip(s.points,[(0,0,0,1),(0,0,2,1),(2,0,3,1)]): p.co=co
    obj=bpy.data.objects.new('Test curve',c); bpy.context.collection.objects.link(obj); active(obj); m=add()
    assert a.get(m,'Projection Mode')==3; u=uv(obj,m); assert np.ptp(u[:,0])>.01 and np.ptp(u[:,1])>.01
    op('uvw_box_bake'); assert obj.type=='CURVE' and bpy.data.objects.get(obj.name+' UVW Baked')
def normals():
    clear(); bpy.ops.mesh.primitive_plane_add(); obj=bpy.context.object; m=add()
    op('uvw_auto_plane_transfer'); transfer=next(v for v in obj.modifiers if v.type=='DATA_TRANSFER'); source=transfer.object
    name=source.name; op('uvw_auto_plane_transfer'); assert transfer.object==source
    op('uvw_cleanup_normal_sources'); assert bpy.data.objects.get(name)
    bpy.data.objects.remove(obj,do_unlink=True); op('uvw_cleanup_normal_sources'); assert bpy.data.objects.get(name) is None
def cleanup_referenced():
    obj,m=cube()
    for name in ('Orphan','Referenced'):
        o=bpy.data.objects.new(name,bpy.data.meshes.new(name)); bpy.context.scene.collection.objects.link(o); o['uvw_auto_normal_source']=True
    ref=obj.modifiers.new('Reference','DATA_TRANSFER'); ref.object=bpy.data.objects['Referenced']
    op('uvw_cleanup_normal_sources'); assert bpy.data.objects.get('Orphan') is None and bpy.data.objects.get('Referenced')
def overlay():
    obj,m=cube()
    obj[a.SEAM_OVERLAY]=True
    key=(0,0,obj.as_pointer(),m.as_pointer(),a.get(m,'UV Map'),False)
    pos=a.evaluate_seam_positions(bpy.context,obj,key); assert pos is not None and pos.shape[1]==3
    name='missing'; bad=(0,0,obj.as_pointer(),m.as_pointer(),name,False)
    assert a.evaluate_seam_positions(bpy.context,obj,bad) is None
    a.cache_seam_result(key,(None,pos)); a.set_input(m,'Size',(4,4,4)); assert not a._seam_cache
def linked():
    obj,m=cube(); other=obj.copy(); bpy.context.collection.objects.link(other)
    assert other.data==obj.data
    other_m=a.get_modifier(other); baseline=uv(other,other_m)
    a.set_input(m,'Size',(6,6,6)); assert not np.allclose(uv(obj,m),baseline); np.testing.assert_allclose(uv(other,other_m),baseline)
    # Native modifier duplication creates a shared helper namespace, then explicit independence repairs it.
    active(obj); bpy.ops.object.modifier_copy(modifier=m.name); mods=a.box_modifiers(obj); assert len(mods)==2 and a.instance_conflict(obj,mods[-1])
    a.select_modifier(obj,mods[-1]); obj.data=obj.data.copy(); op('uvw_independent_instance'); assert not a.instance_conflict(obj,mods[-1])
def persistence():
    import tempfile
    obj,m=cube(); a.set_input(m,'Size',(2.5,3.5,4.5)); a.set_input(m,'UV Map','PersistentUV')
    before=uv(obj,m); op('uvw_checker_preview')
    name=obj.name; modname=m.name
    with tempfile.TemporaryDirectory() as td:
        path=str(Path(td)/'persistence.blend')
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        obj=bpy.data.objects[name]; m=obj.modifiers[modname]
        assert tuple(a.get(m,'Size'))==(2.5,3.5,4.5); assert a.checker_preview.find(obj)
        np.testing.assert_allclose(uv(obj,m),before,atol=1e-6)
def benchmark():
    clear(); bpy.ops.mesh.primitive_grid_add(x_subdivisions=317,y_subdivisions=317,size=30)
    obj=bpy.context.object; m=add(); n=len(obj.data.polygons); print('BENCH faces',n,'graph nodes',len(m.node_group.nodes),flush=True)
    for label,settings in [('default_box',{}),('plane',{'Projection Mode':4}),('advanced_box',{'Projection Mode':0,'Topology Cleanup':4,'Smart Seam Polish':True,'Edge Loop Continuity':1.0})]:
        for k,v in settings.items(): a.set_input(m,k,v)
        times=[]
        for i in range(3):
            start=time.perf_counter(); a.set_input(m,'Offset',(0.02*i,0.,0.)); uv(obj,m)
            times.append(time.perf_counter()-start)
        print(f'BENCH {label} seconds {times}',flush=True)
a.register()
try:
    for name,fn in [('Compatibility bindings, four modes and checker',compatibility),('Plane fit, new UV and bake',planar),('Manual routing and sharp seams with downstream subdivision',routing),('Adaptive mesh pipe, constraints and seam placement',pipe),('Beveled curve pipe and bake',curve),('Normal transfer, reuse and owner deletion cleanup',normals),('Orphan cleanup preserves referenced sources',cleanup_referenced),('Real evaluated seam extraction and cache invalidation',overlay),('Linked mesh and native modifier duplication independence',linked),('Save and reopen modifier settings and UVs',persistence),('Performance probe',benchmark)]:
        test(name,fn)
finally: a.unregister()
def lifecycle():
    a.register(); a.unregister()
    assert not hasattr(bpy.types.Object,'uvw_route_settings')
    assert not bpy.app.timers.is_registered(a.refresh_seam_queue)
    assert a.invalidate_updated_seams not in bpy.app.handlers.depsgraph_update_post
test('Repeated register/unregister lifecycle',lifecycle)
print(f'AUDIT SUMMARY {len(passes)} passed, {len(failures)} failed: {failures}',flush=True)
if failures: raise AssertionError(failures)
