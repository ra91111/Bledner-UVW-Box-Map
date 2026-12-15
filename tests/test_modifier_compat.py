"""Both modifier API branches, using small stand-ins for Blender RNA."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest

spec = importlib.util.spec_from_file_location('modifier_compat', Path(__file__).resolve().parents[1] / 'uvw_box_map' / 'modifier_compat.py')
compat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compat)

class Legacy(dict):
    def __init__(self):
        super().__init__(Socket_1=[3.,3.,3.], Socket_2='UVMap', Socket_3=False, Socket_4=0, Socket_5=0.0)
        self.tags = 0
        self.id_data = SimpleNamespace(update_tag=self.tag)
    def tag(self): self.tags += 1

class Modern:
    def __init__(self):
        self.properties = SimpleNamespace(inputs=SimpleNamespace(Socket_1=SimpleNamespace(value=(3.,3.,3.)), Socket_2=SimpleNamespace(value='UVMap'), Socket_3=SimpleNamespace(value=False)))

class CompatTests(unittest.TestCase):
    def test_legacy_read_write(self):
        m=Legacy(); self.assertEqual(compat.read(m,'Socket_2'),'UVMap')
        self.assertTrue(compat.write(m,'Socket_2','UV2')); self.assertEqual(m['Socket_2'],'UV2'); self.assertEqual(m.tags,1)
    def test_legacy_vector_in_place(self):
        m=Legacy(); arr=m['Socket_1']; self.assertTrue(compat.write(m,'Socket_1',(1.,2.,3.)))
        self.assertIs(m['Socket_1'],arr); self.assertEqual(arr,[1.,2.,3.]); self.assertEqual(m.tags,1)
    def test_legacy_noop(self):
        m=Legacy(); self.assertFalse(compat.write(m,'Socket_1',(3.,3.,3.))); self.assertFalse(compat.write(m,'Socket_2','UVMap')); self.assertEqual(m.tags,0)
    def test_legacy_types(self):
        m=Legacy(); compat.write(m,'Socket_3',True); compat.write(m,'Socket_4',2); compat.write(m,'Socket_5',1)
        self.assertIs(type(m['Socket_3']),bool); self.assertIs(type(m['Socket_4']),int); self.assertIs(type(m['Socket_5']),float)
    def test_legacy_ui(self):
        m=Legacy(); self.assertEqual(compat.binding(m,'Socket_1'),(m,'["Socket_1"]'))
    def test_modern_ui(self):
        m=Modern(); self.assertEqual(compat.binding(m,'Socket_1'),(m.properties.inputs.Socket_1,'value'))
    def test_modern_read_write(self):
        m=Modern(); self.assertTrue(compat.write(m,'Socket_2','UV2')); self.assertEqual(compat.read(m,'Socket_2'),'UV2')
        self.assertTrue(compat.write(m,'Socket_1',(1.,2.,3.))); self.assertFalse(compat.write(m,'Socket_1',(1.,2.,3.)))
    def test_instance_isolation(self):
        for cls in (Legacy,Modern):
            a,b=cls(),cls(); compat.write(b,'Socket_2','UV2'); self.assertEqual(compat.read(a,'Socket_2'),'UVMap')
    def test_missing_modern_socket_does_not_fallback(self):
        with self.assertRaises(AttributeError): compat.read(Modern(),'Missing')

if __name__=='__main__': unittest.main()
