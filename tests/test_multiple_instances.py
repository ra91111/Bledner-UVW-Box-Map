"""Exercise the actual modifier-selection and namespace helpers without bpy."""
import ast
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace

source=ast.parse((Path(__file__).resolve().parents[1]/'uvw_box_map'/'__init__.py').read_text())
names={'box_modifiers','get_modifier','select_modifier','attribute_name','initialize_instance','instance_conflict','instance_key'}
ns={'uuid':uuid,'ATTRIBUTE_INPUTS':{'route':'Route Name','pipe':'Pipe Name','island':'Island Name'},'PIPE_ATTRIBUTE':'pipe',
    'is_box':lambda m: m.is_box,'sockets':lambda m: m.inputs,'get':lambda m,n,available=None:m.inputs[n],'set_input':lambda m,n,v:m.inputs.__setitem__(n,v)}
exec(compile(ast.Module(body=[n for n in source.body if isinstance(n,ast.FunctionDef) and n.name in names],type_ignores=[]),'<helpers>','exec'),ns)
class Mod:
    def __init__(self,name,is_box=True,legacy=False):
        self.name=name; self.is_box=is_box; self.inputs={} if legacy else dict(zip(ns['ATTRIBUTE_INPUTS'].values(),ns['ATTRIBUTE_INPUTS']))
    def as_pointer(self): return id(self)
class Mods(list):
    active=None
    def get(self,name): return next((m for m in self if m.name==name),None)
class Obj(dict):
    def __init__(self,*mods): super().__init__(dummy=True); self.modifiers=Mods(mods)
    def as_pointer(self): return id(self)
class Tests(unittest.TestCase):
    def setUp(self):
        self.a=Mod('UVW Box Map'); self.b=Mod('UVW Box Map.001'); self.other=Mod('Bevel',False); self.obj=Obj(self.a,self.b,self.other)
    def test_select_second(self):
        ns['select_modifier'](self.obj,self.b); self.assertIs(ns['get_modifier'](self.obj),self.b)
    def test_native_selection(self):
        self.obj.modifiers.active=self.b; self.assertIs(ns['get_modifier'](self.obj),self.b)
    def test_non_uvw_fallback(self):
        ns['select_modifier'](self.obj,self.b); self.obj.modifiers.active=self.other; self.assertIs(ns['get_modifier'](self.obj),self.b)
    def test_removed_modifier_fallback(self):
        ns['select_modifier'](self.obj,self.b); self.obj.modifiers.remove(self.b); self.obj.modifiers.active=None; self.assertIs(ns['get_modifier'](self.obj),self.a)
    def test_namespaces(self):
        ns['initialize_instance'](self.a); ns['initialize_instance'](self.b)
        self.assertFalse(ns['instance_conflict'](self.obj,self.a))
        for base in ns['ATTRIBUTE_INPUTS']: self.assertNotEqual(ns['attribute_name'](self.a,base),ns['attribute_name'](self.b,base))
        self.assertNotEqual(ns['instance_key'](self.a,'seam'),ns['instance_key'](self.b,'seam'))
    def test_socket_lookup_linear(self):
        ns['initialize_instance'](self.a); ns['initialize_instance'](self.b)
        original=ns['sockets']; calls=[]
        def counted(m): calls.append(m); return original(m)
        ns['sockets']=counted
        try:
            self.assertFalse(ns['instance_conflict'](self.obj,self.a))
            self.assertEqual(len(calls),2)
        finally: ns['sockets']=original
    def test_native_duplicate_conflict(self):
        ns['initialize_instance'](self.a); self.b.inputs=self.a.inputs.copy(); self.assertTrue(ns['instance_conflict'](self.obj,self.b)); ns['initialize_instance'](self.b); self.assertFalse(ns['instance_conflict'](self.obj,self.b))
    def test_legacy_defaults(self):
        m=Mod('Legacy',legacy=True); self.assertEqual(ns['attribute_name'](m,'pipe'),'pipe'); self.assertEqual(ns['instance_key'](m,'seam'),'seam')
    def test_selected_instance_after_rename(self):
        ns['select_modifier'](self.obj,self.b); self.b.name='Renamed'; self.obj.modifiers.active=self.b
        self.assertIs(ns['get_modifier'](self.obj),self.b)
if __name__=='__main__': unittest.main()
