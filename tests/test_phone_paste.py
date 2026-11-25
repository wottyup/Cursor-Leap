import ctypes
import queue
import unittest
from unittest.mock import Mock, patch
from hotkeys import default_hotkeys
from windows import App, Key

class PasteTest(unittest.TestCase):
    def test_copy_to_phone_uses_scrcpy_without_mobile_app(self):
        app = App.__new__(App)
        app.bridge_mode = True; app.generation = 3
        app.status = Mock(); app.post_ui = lambda callback: callback()
        app.clipboard_bridge = Mock(closed=False)
        with patch.object(App, 'read_windows_clipboard', return_value='普通复制文字'), patch('windows.threading.Thread') as thread:
            thread.return_value.start.side_effect = lambda: thread.call_args.kwargs['target']()
            app.copy_to_phone()
        app.clipboard_bridge.set_clipboard.assert_called_once_with('普通复制文字')
        app.status.set.assert_called_once_with('文字已送到手机剪贴板')

    def test_sender_pastes_through_scrcpy_with_acknowledgement(self):
        app = App.__new__(App)
        app.clipboard_bridge = Mock(closed=False)
        app.read_windows_clipboard = Mock(return_value='同步粘贴文字')
        app.post_ui = Mock()
        pending = queue.Queue()
        pending.put({'type': 'paste'}); pending.put(None)
        app.sender(Mock(), pending, 3)
        app.clipboard_bridge.set_clipboard.assert_called_once_with('同步粘贴文字', wait=True, paste=True)
        app.post_ui.assert_not_called()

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
