import ctypes
import unittest
from unittest.mock import patch
from hid_backend import HidBackend
from hotkeys import default_hotkeys
from windows import App, Key

class NumpadTest(unittest.TestCase):
    def test_digits_and_operators_press_release(self):
        h = HidBackend.__new__(HidBackend)
        h.modifiers = 0; h.keys = set(); reports = []; h.write = reports.append
        mapping = {0x60:39, **{0x61+i:30+i for i in range(9)},
                   0x6a:85,0x6b:87,0x6c:54,0x6d:86,0x6e:55,0x6f:84,0x2d:73}
        for vk, usage in mapping.items():
            h.keyboard(vk,True)
            self.assertEqual(reports[-1]['report'], [0,0,usage,0,0,0,0,0])
            h.keyboard(vk,False)
            self.assertEqual(reports[-1]['report'], [0]*8)

    def test_numpad_navigation_does_not_switch_images(self):
        a=App.__new__(App);a.keys=set();a.key_owners={};a.hotkeys=default_hotkeys();a.hotkey_capture=False;a.edge_switch_enabled=False;a.active=True;a.paste_key_held=False
        a.image_navigation_keys=set();a.image_navigation_enabled=True
        sent=[];swipes=[];a.send=sent.append;a.request_image_navigation=swipes.append
        key=Key();key.vk=0x25;key.flags=0
        a.keyboard(0,0x100,ctypes.addressof(key))
        a.keyboard(0,0x101,ctypes.addressof(key))
        self.assertEqual(len(sent),2);self.assertFalse(swipes)
        key.flags=1;a.keyboard(0,0x100,ctypes.addressof(key))
        self.assertEqual(swipes,[0x25])
        key.vk=0x90
        with patch('windows.u.CallNextHookEx',return_value=77):
            self.assertEqual(a.keyboard(0,0x100,ctypes.addressof(key)),77)

if __name__=='__main__':unittest.main()
