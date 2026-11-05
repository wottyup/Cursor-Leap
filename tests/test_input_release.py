import unittest
import ctypes
from unittest.mock import patch
from windows import App, Mouse

class ReleaseTest(unittest.TestCase):
    def test_suppressed_button_stays_down_until_hook_up(self):
        a=App.__new__(App);a.keys={0xa0};a.active=True;a.running=True
        a.touch_mode=True;a.x=1;a.y=2;a.closing=False
        class Root:
            def after(self,*args):pass
        a.root=Root();sent=[];a.send=sent.append
        m=Mouse();m.flags=0
        a.mouse(0,0x201,ctypes.addressof(m))
        with patch('windows.u.GetAsyncKeyState',return_value=0):
            for _ in range(100):a.poll_edge()
        self.assertEqual([i['type'] for i in sent],['touch_down'])
        self.assertIsNotNone(a.drag_start);self.assertIn(0xa0,a.keys)
        a.mouse(0,0x202,ctypes.addressof(m))
        self.assertEqual([i['type'] for i in sent],['touch_down','touch_up'])
        self.assertIsNone(a.drag_start)
    def test_failed_probe_always_completes(self):
        a=App.__new__(App);results=[];a.post_ui=lambda cb:cb()
        a.finish_edge_probe=lambda *args:results.append(args)
        class Broken:
            def cursor_position(self):raise ValueError('decode failure')
        a.query_edge_position(Broken(),2,3)
        self.assertEqual(results,[(2,3,None)])

if __name__=='__main__':unittest.main()
