import unittest
from hid_session import HidSession

class FakeHid:
    def __init__(self, adb, serial):
        self.serial=serial;self.dead=False;self.released=False;self.process=self
    def poll(self):return 0 if self.dead else None
    def close(self):self.dead=True
    def release_all(self):self.released=True

class SessionTest(unittest.TestCase):
    def test_reuse_reset_and_exit(self):
        pool=HidSession(FakeHid);a=pool.acquire('adb','one')
        pool.park(a,None,True)
        self.assertTrue(a.released);self.assertFalse(a.dead)
        self.assertIs(pool.acquire('adb','one'),a)
        pool.park(a,None,True);pool.close();self.assertTrue(a.dead)
    def test_failure_and_switch_discard_device(self):
        pool=HidSession(FakeHid);a=pool.acquire('adb','one');pool.park(a,None,False)
        self.assertTrue(a.dead)
        b=pool.acquire('adb','one');pool.park(b,None,True)
        c=pool.acquire('adb','two');self.assertTrue(b.dead);self.assertEqual(c.serial,'two')
        pool.park(c,None,True);pool.close()

if __name__=='__main__':unittest.main()
