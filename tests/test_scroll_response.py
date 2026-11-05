import threading
import time
import unittest
from windows import App, CommandQueue
from clipboard_bridge import ClipboardBridge

class ScrollResponseTest(unittest.TestCase):
    def test_scroll_delta_is_preserved_when_merged(self):
        q=CommandQueue()
        for _ in range(8):q.put_nowait({'type':'wheel_touch','delta':120,'x':400,'y':700})
        q.put_nowait(None)
        class Hid:
            x=0;y=0;buttons=0
            def mouse(self,*args,**kwargs):raise AssertionError('native wheel must not be used')
        class Bridge:
            closed=False
            def swipe_vertical(self,x,y,delta,w,h,cancelled):reports.append(delta)
        reports=[];a=App.__new__(App);a.active=True;a.pw=1080;a.ph=2400
        a.capture_token=None;a.scroll_speed=2;a.clipboard_bridge=Bridge()
        a.sender(Hid(),q,1)
        self.assertEqual(reports,[1920])

    def test_vertical_swipe_runs_on_touch_channel_and_cancels(self):
        b=ClipboardBridge.__new__(ClipboardBridge);calls=[];b.touch=lambda *args:calls.append(args)
        b.swipe_vertical(400,700,-360,1080,2400,lambda:False)
        self.assertEqual([c[0] for c in calls],[0,2,2,2,2,2,1])
        self.assertGreater(calls[0][2]-calls[-1][2],260)
        calls.clear();checks=[0]
        def cancelled():checks[0]+=1;return checks[0]>2
        b.swipe_vertical(400,700,-120,1080,2400,cancelled)
        self.assertEqual(calls[-1][0],3)

    def test_delayed_down_does_not_collapse_long_press(self):
        a=App.__new__(App);a.active=True;a.pw=1080;a.ph=2400
        times=[]
        class Bridge:
            closed=False
            def touch(self,action,*args):times.append((action,time.monotonic()))
        class Hid:
            def cursor_position(self,timeout):
                self_timeout.append(timeout);time.sleep(.15);return (400,700)
        self_timeout=[];a.clipboard_bridge=Bridge();q=CommandQueue()
        now=time.monotonic()
        q.put_nowait({'type':'touch_down','x':400,'y':700,'pressed_at':now-.7})
        q.put_nowait({'type':'touch_up','released_at':now})
        q.put_nowait(None);a.sender(Hid(),q,1)
        self.assertLessEqual(self_timeout[0],.15)
        self.assertGreaterEqual(times[-1][1]-times[0][1],.68)

if __name__=='__main__':unittest.main()
