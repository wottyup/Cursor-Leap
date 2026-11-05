import ctypes
import threading
import unittest
from windows import App, Mouse, CommandQueue

class TouchModeTest(unittest.TestCase):
    def test_mode_routes_down_and_up_even_if_toggled_mid_drag(self):
        a=App.__new__(App);a.active=True;a.touch_mode=True;a.keys=set();a.x=100;a.y=200
        sent=[];a.send=sent.append
        m=Mouse();m.flags=0
        a.mouse(0,0x201,ctypes.addressof(m))
        a.touch_mode=False
        a.mouse(0,0x202,ctypes.addressof(m))
        self.assertEqual([v['type'] for v in sent],['touch_down','touch_up'])
        sent.clear();a.mouse(0,0x201,ctypes.addressof(m));a.mouse(0,0x202,ctypes.addressof(m))
        self.assertEqual([v['type'] for v in sent],['down','up'])

    def test_sender_emits_finger_sequence_without_hid_drag(self):
        a=App.__new__(App);a.active=True;a.pw=1080;a.ph=2400
        calls=[]
        arrows=[]
        class Arrow:
            def update(self,*args):arrows.append(args)
        a.touch_indicator=Arrow()
        class Bridge:
            closed=False
            def touch(self,*args):calls.append(args)
        class Hid:
            def cursor_position(self, timeout=1.5):return (100,200)
            def move_delta(self,*args):raise AssertionError('mouse movement during touch')
        a.clipboard_bridge=Bridge();q=CommandQueue()
        for item in [{'type':'touch_down','x':10,'y':20},{'type':'move','dx':20,'dy':50},{'type':'touch_up'},None]:q.put_nowait(item)
        a.sender(Hid(),q,1)
        self.assertEqual([c[0] for c in calls],[0,2,1])
        self.assertEqual(calls[1][1:3],(120,250))
        self.assertEqual(arrows[:3],[(True,100,200),(True,120,250),(False,0,0)])

if __name__=='__main__':unittest.main()
