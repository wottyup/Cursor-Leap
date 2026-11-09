import ctypes
import queue
import threading
import unittest
from collections import deque
from unittest.mock import Mock, call, patch

from hotkeys import default_hotkeys
from windows import App, Key, Mouse


CTRL, ALT, SHIFT = 0xa2, 0xa4, 0xa0
F11, F12, ESC = 0x7a, 0x7b, 0x1b
PASSED = 77


class HotkeyTest(unittest.TestCase):
    def setUp(self):
        self.app = a = App.__new__(App)
        a.keys = set(); a.key_owners = {}
        a.hotkeys = {'phone': {'key': F11, 'modifiers': 3}, 'pc': {'key': F12, 'modifiers': 3}}
        a.hotkey_capture = False; a.edge_switch_enabled = False; a.edge_revision = 0
        a.edge_switch = Mock(); a.switch_mode = Mock(); a.edge_options = []; a.hotkey_controls = []
        a.active = False; a.running = True; a.generation = 9; a.closing = False
        a.raw_ready = True; a.key_hook = 101; a.mouse_hook = None; a.phone_mouse_buttons = set()
        a.mouse_cb = object(); a.key_cb = object(); a.module = 1
        a.input_cooldown_until = 0; a.entry_id = 0
        a.pw, a.ph = 1080, 2400
        a.x = a.y = 0; a.anchor = (960, 540); a.pc_return = None; a.phone_position = None
        a.image_navigation_keys = set(); a.image_navigation_enabled = True
        a.shortcut_keys = set(); a.paste_key_held = False; a.phone_copy_sequence = None
        a.volume_held = {}; a.volume_lock = threading.Lock()
        a.cancel_image_navigation = Mock()
        a.status = Mock()
        self.sent = []; a.send = self.sent.append
        self.pending = deque(); a.post_ui = self.pending.append
        self.patches = [
            patch('windows.u.CallNextHookEx', return_value=PASSED),
            patch('windows.u.SetWindowsHookExW', side_effect=lambda kind, *_: 100 + kind),
            patch('windows.u.UnhookWindowsHookEx', return_value=1),
            patch('windows.u.GetAsyncKeyState', return_value=0),
            patch('windows.u.GetCursorPos', side_effect=self.get_cursor_pos),
        ]
        self.mocks = [p.start() for p in self.patches]
        self.addCleanup(lambda: [p.stop() for p in reversed(self.patches)])

    @staticmethod
    def get_cursor_pos(point):
        from ctypes import wintypes
        value = ctypes.cast(point, ctypes.POINTER(wintypes.POINT)).contents
        value.x, value.y = 432, 123
        return 1

    def key(self, vk, down=True, flags=0, scan=0):
        key = Key(); key.vk = vk; key.flags = flags; key.scan = scan
        return self.app.keyboard(0, 0x100 if down else 0x101, ctypes.addressof(key))

    def mouse(self, message, data=0):
        mouse = Mouse(); mouse.data = data
        return self.app.mouse(0, message, ctypes.addressof(mouse))

    def flush(self):
        while self.pending:
            self.pending.popleft()()

    def chord(self, key):
        self.key(CTRL); self.key(ALT); return self.key(key)

    def release_chord(self, key):
        return [self.key(key, False), self.key(ALT, False), self.key(CTRL, False)]

    def test_switch_both_ways_preserves_positions_and_key_releases(self):
        a = self.app
        self.assertEqual(self.chord(F11), 1)
        self.assertEqual(self.key(F11), 1)  # auto-repeat does not queue another switch
        self.assertEqual(len(self.pending), 1)
        self.flush()
        self.assertTrue(a.active)
        self.assertEqual(a.pc_return, (432, 123))
        self.assertEqual(self.release_chord(F11), [1, PASSED, PASSED])
        self.assertEqual(self.sent, [{'type': 'enter', 'x': 540, 'y': 1200, 'entry': 1}])

        a.x, a.y = 205, 613
        self.assertEqual(self.chord(F12), 1)
        self.flush()
        self.assertFalse(a.active)
        self.assertEqual(a.phone_position, (205, 613))
        self.assertEqual(self.release_chord(F12), [1, 1, 1])
        self.assertEqual(self.sent[-1], {'type': 'hide', 'x': 205, 'y': 613})
        self.assertEqual(a.key_hook, 101)
        self.assertIsNone(a.mouse_hook)
        self.assertEqual(a.keys, set())
        self.assertEqual(a.key_owners, {})
        self.assertEqual(self.key(0x41), PASSED)
        self.assertEqual(self.key(0x41, False), PASSED)

        self.chord(F11); self.flush()
        self.assertEqual((a.x, a.y), (205, 613))
        self.release_chord(F11)

    def test_held_phone_modifiers_do_not_leak_after_quick_return_and_reentry(self):
        a = self.app
        a.enter(20, 30); self.sent.clear()
        self.chord(F12); self.flush()
        self.assertEqual(a.key_owners[CTRL], 'retired')
        self.key(F12, False)
        self.assertEqual(self.key(F11), 1); self.flush()
        self.assertTrue(a.active)
        self.assertEqual(self.key(CTRL), 1)  # repeated held key stays retired
        self.key(0x43); self.key(0x43, False)
        self.assertEqual(self.sent[-2:], [
            {'type': 'key', 'vk': 0x43, 'down': True},
            {'type': 'key', 'vk': 0x43, 'down': False},
        ])
        self.assertEqual(self.release_chord(F11), [1, 1, 1])
        self.assertNotIn(CTRL, a.key_owners)

    def test_held_arrow_does_not_disable_image_navigation_after_reentry(self):
        a = self.app
        a.request_image_navigation = Mock()
        a.enter(20, 30)
        self.key(0x25, flags=1)
        a.leave()
        self.mocks[3].side_effect = lambda vk: 0x8000 if vk == 0x25 else 0
        a.enter(20, 30)
        self.key(0x25, False, flags=1)
        self.key(0x25, flags=1)
        self.assertEqual(a.request_image_navigation.call_args_list, [call(0x25), call(0x25)])

    def test_edge_switch_keeps_pc_keys_on_pc_and_clears_phone_input(self):
        a = self.app
        self.assertEqual(self.key(0x41), PASSED)
        a.enter(1919, 300)
        self.assertEqual(self.key(0x41), PASSED)
        self.assertEqual(self.key(0x41, False), PASSED)
        self.key(0x42)
        a.volume_held[0x74] = 123
        a.shortcut_keys.add(0x74); a.paste_key_held = True
        a.drag_start = (5, 5); a.touch_drag = True
        a.leave()
        self.assertEqual(self.key(0x42, False), 1)
        self.assertEqual(a.volume_held, {})
        self.assertEqual(a.shortcut_keys, set())
        self.assertFalse(a.paste_key_held)
        self.assertIsNone(a.drag_start)
        self.assertEqual(self.sent[-1]['type'], 'hide')
        self.assertEqual(a.key_hook, 101)

    def test_shortcuts_require_ctrl_alt_and_no_extra_modifier(self):
        self.key(CTRL); self.assertEqual(self.key(F11), PASSED)
        self.key(F11, False); self.key(ALT); self.key(SHIFT)
        self.assertEqual(self.key(F11), PASSED)
        self.assertEqual(self.key(F11, False), PASSED)
        self.assertEqual(len(self.pending), 0)
        self.key(SHIFT, False)
        self.assertEqual(self.key(F11), 1)
        self.flush()
        self.release_chord(F11)
        self.sent.clear()
        self.key(F12); self.key(F12, False)
        self.assertEqual(self.sent, [
            {'type': 'key', 'vk': F12, 'down': True},
            {'type': 'key', 'vk': F12, 'down': False},
        ])

    def test_custom_shortcuts_take_effect_without_reconnecting(self):
        a = self.app
        updated = {'phone': {'key': 0x51, 'modifiers': 1}, 'pc': {'key': 0x57, 'modifiers': 5}}
        a.hotkey_vars = {'phone': (Mock(), Mock()), 'pc': (Mock(), Mock())}
        with patch('windows.save_hotkeys', return_value=updated):
            self.assertTrue(a.apply_hotkeys(updated))
        self.key(CTRL)
        self.assertEqual(self.key(0x51), 1)  # Ctrl + Q
        self.flush()
        self.assertTrue(a.active)
        self.assertEqual(self.key(0x51, False), 1)
        self.assertEqual(self.key(CTRL, False), PASSED)
        self.key(CTRL); self.key(SHIFT)
        self.assertEqual(self.key(0x57), 1)  # Ctrl + Shift + W
        self.flush()
        self.assertFalse(a.active)
        self.assertEqual(self.key(0x57, False), 1)
        self.assertEqual(self.key(SHIFT, False), 1)
        self.assertEqual(self.key(CTRL, False), 1)
        self.assertEqual(self.chord(F11), PASSED)  # Previous shortcut no longer switches.
        self.flush()
        self.assertFalse(a.active)

    def test_new_default_shortcuts_switch_both_directions(self):
        a = self.app
        a.hotkeys = default_hotkeys()
        self.assertEqual(self.chord(0x31), 1)
        self.flush()
        self.assertTrue(a.active)
        self.release_chord(0x31)
        self.assertEqual(self.chord(0x32), 1)
        self.flush()
        self.assertFalse(a.active)
        self.release_chord(0x32)

    def test_shortcuts_still_switch_when_edge_switching_is_disabled(self):
        a = self.app
        a.edge_switch_enabled = False
        self.chord(F11); self.flush()
        self.assertTrue(a.active)
        self.release_chord(F11)
        self.chord(F12); self.flush()
        self.assertFalse(a.active)
        self.release_chord(F12)

    def test_edge_mode_passes_switch_shortcuts_and_keeps_emergency_return(self):
        a = self.app
        with patch('windows.save_edge_switch'):
            self.assertTrue(a.apply_edge_switch(True))
        self.assertEqual(self.chord(F11), PASSED)
        self.assertEqual(self.release_chord(F11), [PASSED, PASSED, PASSED])
        self.flush(); self.assertFalse(a.active)
        a.enter(20, 30); self.sent.clear()
        self.chord(F12)
        self.assertTrue(a.active)
        self.assertEqual(self.sent[-1], {'type': 'key', 'vk': F12, 'down': True})
        self.release_chord(F12)
        self.chord(ESC)
        self.assertFalse(a.active)

    def test_edge_mode_forwards_configured_keypad_to_phone(self):
        a = self.app
        a.hotkeys = {'phone': {'key': 0x61, 'modifiers': 0}, 'pc': {'key': 0x62, 'modifiers': 0}}
        with patch('windows.save_edge_switch'):
            a.apply_edge_switch(True)
        a.enter(20, 30); self.sent.clear()
        self.assertEqual(self.key(0x62, scan=0x50), 1)
        self.assertTrue(a.active)
        self.assertEqual(self.sent, [{'type': 'key', 'vk': 0x62, 'down': True}])

    def test_edge_mode_enters_and_returns_through_selected_edges(self):
        a = self.app
        with patch('windows.save_edge_switch'):
            a.apply_edge_switch(True)
        a.width = a.height = 100; a.pc_edge = 'right'; a.phone_edge = 'left'
        a.speed_value = 1; a.last = None; a.closing = True
        points = iter(((98, 20), (99, 20)))
        def get_pos(pointer):
            from ctypes import wintypes
            point = ctypes.cast(pointer, ctypes.POINTER(wintypes.POINT)).contents
            point.x, point.y = next(points)
            return 1
        self.mocks[4].side_effect = get_pos
        a.poll_edge(); self.assertFalse(a.active)
        a.poll_edge(); self.assertTrue(a.active)
        a.x = a.raw_x = 0
        a.raw_move(-20, 0)
        self.assertEqual(self.sent[-1]['type'], 'edge_probe')
        a.finish_edge_probe(a.generation, a.entry_id, a.edge_revision, (0, a.y))
        self.assertFalse(a.active)

    def test_pending_shortcut_is_invalidated_by_mode_changes(self):
        a = self.app
        self.chord(F11)
        self.assertEqual(len(self.pending), 1)
        with patch('windows.save_edge_switch'):
            a.apply_edge_switch(True)
            a.apply_edge_switch(False)
        self.flush()
        self.assertFalse(a.active)
        self.release_chord(F11)

    def test_edge_mode_cancels_and_rejects_shortcut_recording(self):
        a = self.app
        a.bridge_mode = True; a.emit_bridge = Mock()
        a.set_hotkey_capture(True, 7)
        self.assertTrue(a.hotkey_capture)
        with patch('windows.save_edge_switch'):
            a.apply_edge_switch(True)
        self.assertFalse(a.hotkey_capture)
        self.assertTrue(any(call.args[0]['type'] == 'hotkey_capture_cancelled' for call in a.emit_bridge.call_args_list))
        a.set_hotkey_capture(True, 8)
        event = a.emit_bridge.call_args.args[0]
        self.assertFalse(event['enabled'])
        self.assertIn('启用快捷键', event['error'])

    def test_single_function_key_and_extra_modifiers(self):
        a = self.app
        a.hotkeys = {'phone': {'key': 0x79, 'modifiers': 0}, 'pc': {'key': 0x31, 'modifiers': 1}}
        self.key(CTRL)
        self.assertEqual(self.key(0x79), PASSED)  # Ctrl + F10 is a different shortcut.
        self.key(0x79, False); self.key(CTRL, False)
        self.assertEqual(self.key(0x79), 1)
        self.flush()
        self.assertTrue(a.active)

    def test_keypad_shortcuts_work_with_numlock_on_and_off(self):
        a = self.app
        a.hotkeys = {'phone': {'key': 0x61, 'modifiers': 1}, 'pc': {'key': 0x62, 'modifiers': 1}}
        self.key(CTRL)
        self.assertEqual(self.key(0x23, flags=1, scan=0x4f), PASSED)  # Dedicated End.
        self.key(0x23, False, flags=1, scan=0x4f)
        self.assertEqual(self.key(0x31), PASSED)  # Main keyboard 1 is distinct.
        self.key(0x31, False)
        self.assertEqual(self.key(0x23, scan=0x4f), 1)  # Keypad 1 with Num Lock off.
        self.flush()
        self.assertTrue(a.active)
        self.key(0x23, False, scan=0x4f); self.key(CTRL, False)
        self.key(CTRL)
        self.assertEqual(self.key(0x62, scan=0x50), 1)  # Keypad 2 with Num Lock on.
        self.flush()
        self.assertFalse(a.active)

    def test_keypad_single_keys_switch_with_numlock_on_and_off(self):
        a = self.app
        a.edge_switch_enabled = False
        a.hotkeys = {'phone': {'key': 0x61, 'modifiers': 0}, 'pc': {'key': 0x62, 'modifiers': 0}}
        self.assertEqual(self.key(0x31), PASSED)  # Main keyboard 1 is not the keypad key.
        self.key(0x31, False)
        self.assertEqual(self.key(0x61, scan=0x4f), 1)  # Num Lock on.
        self.flush(); self.assertTrue(a.active)
        self.key(0x61, False, scan=0x4f)
        self.assertEqual(self.key(0x28, scan=0x50), 1)  # Num Lock off.
        self.flush(); self.assertFalse(a.active)

    def test_capture_suspends_shortcuts_until_release_and_resumes(self):
        a = self.app
        a.bridge_mode = True; a.emit_bridge = Mock()
        a.set_hotkey_capture(True, 42)
        self.assertEqual(a.emit_bridge.call_args.args[0], {'type': 'hotkey_capture', 'enabled': True, 'token': 42, 'error': None})
        self.assertEqual(self.chord(F11), PASSED)
        self.flush(); self.assertFalse(a.active)
        a.set_hotkey_capture(False, 43)
        self.assertEqual(self.key(F11), PASSED)  # Auto-repeat of the recording key is ignored.
        self.assertEqual(self.key(F11, False), PASSED)
        self.assertEqual(self.key(F11), 1)
        self.flush(); self.assertTrue(a.active)

    def test_recording_does_not_trigger_an_existing_single_keypad_shortcut(self):
        a = self.app
        a.hotkeys = {'phone': {'key': 0x61, 'modifiers': 0}, 'pc': {'key': 0x62, 'modifiers': 0}}
        a.set_hotkey_capture(True, 1)
        self.assertEqual(self.key(0x61, scan=0x4f), PASSED)
        self.assertEqual(self.key(0x61, False, scan=0x4f), PASSED)
        self.flush(); self.assertFalse(a.active)
        a.set_hotkey_capture(False, 2)
        self.assertEqual(self.key(0x61, scan=0x4f), 1)
        self.flush(); self.assertTrue(a.active)

    def test_recording_is_rejected_while_phone_has_control(self):
        a = self.app
        a.bridge_mode = True; a.emit_bridge = Mock()
        a.enter(20, 30)
        a.set_hotkey_capture(True, 9)
        event = a.emit_bridge.call_args.args[0]
        self.assertFalse(event['enabled'])
        self.assertIn('切回电脑', event['error'])
        self.assertFalse(a.hotkey_capture)

    def test_emergency_escape_works_while_pc_modifiers_are_still_held(self):
        self.chord(F11); self.flush()
        self.key(F11, False)
        self.assertTrue(self.app.active)
        self.assertEqual(self.key(ESC), 1)
        self.assertFalse(self.app.active)
        self.assertEqual(self.key(ESC, False), 1)
        self.assertEqual(self.key(ALT, False), PASSED)
        self.assertEqual(self.key(CTRL, False), PASSED)
        self.assertNotIn('back', [item['type'] for item in self.sent])

    def test_hook_installation_tracks_held_keys_and_cleanup_removes_hooks(self):
        a = self.app
        a.key_hook = None
        self.mocks[3].side_effect = lambda vk: 0x8000 if vk in (CTRL, 0x11, 0x41) else 0
        self.assertTrue(a.install_keyboard_hook())
        self.assertEqual(a.keys, {CTRL, 0x41})
        self.assertEqual(a.key_owners, {CTRL: 'pc', 0x41: 'pc'})
        a.mouse_hook = 114
        a.remove_hooks()
        self.mocks[2].assert_has_calls([call(114), call(113)])
        self.assertIsNone(a.key_hook)
        self.assertIsNone(a.mouse_hook)
        self.assertFalse(a.keys)
        self.assertFalse(a.key_owners)

    def test_failed_mouse_listener_and_unavailable_raw_input_keep_pc_control(self):
        a = self.app
        a.raw_ready = False; a.enter(20, 30)
        self.assertFalse(a.active)
        a.raw_ready = True; self.mocks[1].return_value = 0; self.mocks[1].side_effect = None
        a.enter(20, 30)
        self.assertFalse(a.active)
        self.assertEqual(a.key_hook, 101)
        self.assertFalse(self.sent)

    def test_mouse_drag_release_stays_with_phone_after_shortcut_return(self):
        a = self.app
        a.enter(20, 30)
        self.assertEqual(self.mouse(0x201), 1)
        self.chord(F12); self.flush()
        self.assertFalse(a.active)
        self.assertEqual(self.sent[-1]['type'], 'hide')
        self.assertEqual(a.phone_mouse_buttons, {'left'})
        self.assertIsNotNone(a.mouse_hook)
        self.assertEqual(self.mouse(0x200), PASSED)
        a.enter(20, 30)  # Do not enter again while the phone's button is held.
        self.assertFalse(a.active)
        self.assertEqual(self.mouse(0x202), 1)
        self.assertIsNone(a.mouse_hook)
        self.assertFalse(a.phone_mouse_buttons)
        a.enter(20, 30)
        self.assertTrue(a.active)

    def test_held_pc_mouse_button_does_not_lose_its_release(self):
        self.mocks[3].side_effect = lambda vk: 0x8000 if vk == 0x01 else 0
        self.chord(F11); self.flush()
        self.assertFalse(self.app.active)
        self.assertFalse(self.sent)
        self.app.status.set.assert_called_with('请先松开鼠标按键，再进入手机')

    def test_disconnect_during_drag_cleans_up_all_hooks(self):
        a = self.app
        a.image_navigation_pending = None; a.capture_lock = threading.Lock(); a.capture_token = None
        a.video_frames = None; a.clipboard_bridge = None; a.clone_port = None
        a.serial = None; a.port = None; a.sock = None; a.hid = None; a.overlay = None
        a.stop_actions = Mock(); a.actions = Mock(); a.out = Mock()
        a.enter(20, 30); self.mouse(0x201)
        a.disconnect()
        self.flush()
        self.assertFalse(a.running)
        self.assertFalse(a.active)
        self.assertIsNone(a.key_hook)
        self.assertIsNone(a.mouse_hook)
        self.assertFalse(a.phone_mouse_buttons)
        self.assertFalse(a.key_owners)
        a.status.set.assert_called_with('已断开')

    def test_return_releases_phone_touch_mouse_and_keyboard(self):
        a = self.app
        bridge = Mock(); bridge.closed = False
        a.clipboard_bridge = bridge
        hid = Mock(); hid.buttons = 1; hid.modifiers = 2; hid.keys = {4}
        hid.cursor_position.return_value = None
        pending = queue.Queue()
        pending.put({'type': 'touch_down', 'x': 100, 'y': 200})
        pending.put({'type': 'hide', 'x': 100, 'y': 200})
        pending.put(None)
        a.overlay = None
        a.sender(hid, pending, a.generation)
        bridge.touch.assert_has_calls([call(0, 100, 200, 1080, 2400), call(3, 100, 200, 1080, 2400)])
        hid.button.assert_called_with(0)
        hid.keyboard.assert_called_with(0, False)
        self.assertEqual(hid.modifiers, 0)
        self.assertEqual(hid.keys, set())

    def test_stale_shortcuts_and_cooldown_cannot_enter(self):
        a = self.app
        self.chord(F11)
        a.generation += 1
        self.flush()
        self.assertFalse(a.active)
        self.release_chord(F11)
        a.input_cooldown_until = float('inf')
        self.chord(F11); self.flush()
        self.assertFalse(a.active)
        self.assertFalse(self.sent)

    def test_failed_keyboard_listener_aborts_connection(self):
        a = self.app
        a.connecting = True; a.phone_position = None
        a.install_keyboard_hook = Mock(return_value=False)
        a.disconnect = Mock(); a.start_clipboard_bridge = Mock()
        hid = Mock()
        with patch('windows.threading.Thread'):
            a.connected(a.generation, 'phone', 1080, 2400, hid, None, None, None)
        a.disconnect.assert_called_once_with(keep_hid=False)
        a.start_clipboard_bridge.assert_not_called()
        a.status.set.assert_called_with('键盘监听失败，请重新连接')


if __name__ == '__main__':
    unittest.main()
