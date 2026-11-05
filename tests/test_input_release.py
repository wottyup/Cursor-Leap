import unittest
from unittest.mock import patch
from windows import App

class ReleaseTest(unittest.TestCase):
    def test_lost_shift_and_mouse_up_recovered(self):
        a=App.__new__(App);a.keys={0xa0};a.drag_start=(1,2);a.touch_drag=True;a.x=1;a.y=2
        sent=[];a.send=sent.append
        with patch('windows.u.GetAsyncKeyState',return_value=0):a.reconcile_input_release()
        self.assertFalse(a.keys);self.assertIsNone(a.drag_start);self.assertFalse(a.touch_drag)
        self.assertEqual([i['type'] for i in sent],['key','touch_up'])
    def test_held_buttons_not_released(self):
        a=App.__new__(App);a.keys={0xa0};a.drag_start=(1,2);a.touch_drag=True;a.x=1;a.y=2
        sent=[];a.send=sent.append
        with patch('windows.u.GetAsyncKeyState',return_value=0x8000):a.reconcile_input_release()
        self.assertFalse(sent);self.assertIsNotNone(a.drag_start)
    def test_failed_probe_always_completes(self):
        a=App.__new__(App);results=[];a.post_ui=lambda cb:cb()
        a.finish_edge_probe=lambda *args:results.append(args)
        class Broken:
            def cursor_position(self):raise ValueError('decode failure')
        a.query_edge_position(Broken(),2,3)
        self.assertEqual(results,[(2,3,None)])

if __name__=='__main__':unittest.main()
