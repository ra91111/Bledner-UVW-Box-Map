"""Standalone checks for audit follow-up helpers, not Blender runtime tests."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

source = ast.parse((Path(__file__).resolve().parents[1] / 'uvw_box_map' / '__init__.py').read_text())

def function(name):
    return next(n for n in source.body if isinstance(n, ast.FunctionDef) and n.name == name)

class AuditTests(unittest.TestCase):
    def test_negative_cache_and_bound(self):
        cache = {}
        ns = {'_seam_cache': cache}
        exec(compile(ast.Module(body=[function('cache_seam_result')], type_ignores=[]), '<helper>', 'exec'), ns)
        store = ns['cache_seam_result']
        store('missing', (None, None))
        self.assertEqual(cache['missing'], (None, None))
        for i in range(7): store(i, (None, None))
        store('missing', (None, None))
        self.assertEqual(len(cache), 8)
        store('new', (None, None))
        self.assertEqual(cache, {'new': (None, None)})

    def test_no_background_routing(self):
        names={n.name for n in source.body if isinstance(n,ast.FunctionDef)}
        self.assertNotIn('live_route_tick',names)
        calls = {n.func.id for n in ast.walk(function('refresh_seam_queue')) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name)}
        self.assertFalse(calls & {'sync_checker','solve_routing','set_input'})

    def test_no_mesh_evaluation_in_draw(self):
        calls={n.func.attr for n in ast.walk(function('draw_live_seams')) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)}
        self.assertFalse(calls & {'to_mesh','evaluated_get','evaluated_depsgraph_get'})

    def test_empty_queue_does_not_poll(self):
        ns={'_seam_pending':{}}
        exec(compile(ast.Module(body=[function('refresh_seam_queue')],type_ignores=[]),'<helper>','exec'),ns)
        self.assertIsNone(ns['refresh_seam_queue']())

    def test_queue_releases_stale_window(self):
        ns={'_seam_pending':{(1,2,3,4,'UVMap',False): 10},'bpy':SimpleNamespace(context=SimpleNamespace(window_manager=SimpleNamespace(windows=[])))}
        exec(compile(ast.Module(body=[function('refresh_seam_queue')],type_ignores=[]),'<helper>','exec'),ns)
        self.assertIsNone(ns['refresh_seam_queue']())
        self.assertEqual(ns['_seam_pending'],{})

    def test_refresh_only_if_channel_changed(self):
        calls = []
        preview = SimpleNamespace(node_group={'uv': 'Old'})
        mapping = SimpleNamespace(show_viewport=True)
        checker = SimpleNamespace(find=lambda obj: preview, UV_KEY='uv', enable=lambda obj, name: calls.append((obj, name)))
        ns = {'checker_preview': checker, 'get_modifier': lambda obj: mapping, 'sockets': lambda m: {'UV Map': 'id'}, 'get': lambda *args: 'New', 'redraw': lambda: None}
        exec(compile(ast.Module(body=[function('sync_checker')], type_ignores=[]), '<helper>', 'exec'), ns)
        ns['sync_checker']('object')
        self.assertEqual(calls, [('object', 'New')])
        preview.node_group['uv'] = 'New'
        ns['sync_checker']('object')
        self.assertEqual(len(calls), 1)

if __name__ == '__main__': unittest.main()
