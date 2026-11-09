import ctypes
import unittest
from unittest.mock import patch
from hotkeys import default_hotkeys
from windows import App, Key

class PasteTest(unittest.TestCase):
    def test_phone_copy_then_paste_and_new_pc_copy(self):
        a=App.__new__(App);a.keys={0x11};a.key_owners={};a.hotkeys=default_hotkeys();a.hotkey_capture=False;a.edge_switch_enabled=False;a.active=True;a.paste_key_held=False
        a.phone_copy_sequence=None;a.image_navigation_keys=set();a.image_navigation_enabled=False
        a.shortcut_keys=set();sent=[];a.send=sent.append
        def key(vk,down):
            k=Key();k.vk=vk;k.flags=0
            a.keyboard(0,0x100 if down else 0x101,ctypes.addressof(k))
        with patch('windows.u.GetClipboardSequenceNumber',return_value=10):
            key(0x43,True);key(0x43,False);sent.clear()
            key(0x56,True);key(0x56,False)
            self.assertEqual(sent,[{'type':'key','vk':0x56,'down':True},{'type':'key','vk':0x56,'down':False}])
        sent.clear()
        with patch('windows.u.GetClipboardSequenceNumber',return_value=11):
            key(0x56,True);key(0x56,False)
            self.assertEqual(sent,[{'type':'paste'}])

if __name__=='__main__':unittest.main()
