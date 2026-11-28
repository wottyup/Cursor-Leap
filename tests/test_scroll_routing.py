import ctypes
import queue
import threading
import unittest
from unittest.mock import Mock, call, patch

from windows import App, CommandQueue, Mouse


class ScrollRoutingTest(unittest.TestCase):
    def setUp(self):
        self.app = a = App.__new__(App)
        a.running = a.active = True
        a.pw, a.ph = 1080, 2400
        a.x, a.y = 540, 1200
        a.scroll_token = None; a.scroll_compatibility = False
        a.capture_token = a.drag_start = a.image_navigation_pending = None
        a.out = CommandQueue()
        a.clipboard_bridge = Mock(closed=False)
        a.status = Mock(); a.post_ui = lambda callback: callback()
        a.lost = Mock(); a.cancel_image_navigation = Mock()
        self.hid = Mock(buttons=0)
        self.hid.cursor_position.return_value = (a.x, a.y)

    def run_sender(self):
        self.app.out.put_nowait(None)
        self.app.sender(self.hid, self.app.out, 1)
        self.app.lost.assert_not_called()

    def test_native_multi_notches_high_resolution_and_reversal(self):
        for delta in (240, 60, 60, -120): self.app.request_scroll(delta)
        self.run_sender()
        self.assertEqual(self.hid.scroll.call_args_list, [call(3), call(-1)])
        self.app.clipboard_bridge.touch.assert_not_called()

    def test_touch_mode_only_sends_touch_and_releases_on_exit(self):
        self.app.scroll_compatibility = True
        self.app.request_scroll(-120)
        self.run_sender()
        self.hid.scroll.assert_not_called()
        self.assertEqual([c.args[0] for c in self.app.clipboard_bridge.touch.call_args_list], [0, 3])

    def test_native_small_deltas_survive_pointer_movement(self):
        self.app.request_scroll(60)
        self.app.send({'type': 'move', 'dx': 2, 'dy': 3})
        self.app.request_scroll(60)
        self.run_sender()
        self.hid.scroll.assert_called_once_with(1)
        self.hid.move_delta.assert_called_once_with(2, 3)

    def test_clicking_or_leaving_discards_queued_wheel(self):
        for kind in ('down', 'hide'):
            with self.subTest(kind=kind):
                self.setUp()
                self.app.scroll_compatibility = True
                self.app.request_scroll(120)
                token = self.app.scroll_token
                self.app.send({'type': kind, 'dx': 1, 'dy': 1})
                self.assertTrue(token.is_set())
                self.run_sender()
                self.app.clipboard_bridge.touch.assert_not_called()
                self.hid.scroll.assert_not_called()

    def test_small_pointer_jitter_keeps_scroll_and_is_flushed_after_release(self):
        a = self.app
        a.scroll_compatibility = True
        events = []
        a.clipboard_bridge.touch.side_effect = lambda action, *_: events.append(action)
        self.hid.move_delta.side_effect = lambda dx, dy: events.append(('move', dx, dy))
        released = threading.Event()
        def touch(action, *_):
            events.append(action)
            if action == 1: released.set()
        a.clipboard_bridge.touch.side_effect = touch
        a.request_scroll(-120)
        token = a.scroll_token
        for _ in range(3): a.send({'type': 'move', 'dx': 1, 'dy': -1})
        a.edge_switch_enabled = False
        a.send({'type': 'edge_probe', 'entry': 1, 'revision': 0})
        self.assertFalse(token.is_set())
        thread = threading.Thread(target=a.sender, args=(self.hid, a.out, 1))
        thread.start()
        try: self.assertTrue(released.wait(1))
        finally:
            a.out.put_nowait(None); thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        self.assertNotIn(3, events)
        self.assertEqual(events.count(0), 1)
        self.assertEqual(events[-2:], [1, ('move', 3, -3)])
        a.lost.assert_not_called()

    def test_deliberate_movement_cancels_wheel_and_discards_old_queued_input(self):
        a = self.app
        a.scroll_compatibility = True
        a.request_scroll(-120)
        token = a.scroll_token
        a.send({'type': 'move', 'dx': 100, 'dy': 20})
        a.request_scroll(-120)
        self.run_sender()
        self.assertTrue(token.is_set())
        self.assertEqual([c.args[0] for c in a.clipboard_bridge.touch.call_args_list], [0, 3])
        self.hid.move_delta.assert_called_once_with(100, 20)
        a.request_scroll(-120)
        self.assertIsNot(a.scroll_token, token)

    def test_active_wheel_releases_before_manual_touch_drag(self):
        a = self.app
        a.scroll_compatibility = True
        def on_touch(action, *_):
            if action == 2:
                a.send({'type': 'touch_down', 'x': a.x, 'y': a.y})
                a.send({'type': 'touch_up'})
                a.out.put_nowait(None)
        a.clipboard_bridge.touch.side_effect = on_touch
        a.request_scroll(120)
        a.sender(self.hid, a.out, 1)
        self.assertEqual([c.args[0] for c in a.clipboard_bridge.touch.call_args_list], [0, 2, 3, 0, 1])

    def test_idle_sender_releases_without_another_input_event(self):
        a = self.app
        a.scroll_compatibility = True
        released = threading.Event()
        a.clipboard_bridge.touch.side_effect = lambda action, *_: released.set() if action == 1 else None
        a.request_scroll(120)
        thread = threading.Thread(target=a.sender, args=(self.hid, a.out, 1))
        thread.start()
        try: self.assertTrue(released.wait(1), 'Touch must stop after the wheel stops')
        finally:
            a.out.put_nowait(None)
            thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        a.lost.assert_not_called()

    def test_crop_manual_drag_and_navigation_do_not_start_scroll(self):
        self.app.scroll_compatibility = True
        for field in ('capture_token', 'drag_start', 'image_navigation_pending'):
            with self.subTest(field=field):
                setattr(self.app, field, object())
                self.app.request_scroll(120)
                with self.assertRaises(queue.Empty): self.app.out.get(timeout=0)
                setattr(self.app, field, None)

    def test_disconnect_releases_touch_before_closing_transport(self):
        a = self.app
        a.scroll_compatibility = True
        a.generation = 1; a.image_navigation_keys = set(); a.shortcut_keys = set()
        a.capture_lock = threading.Lock(); a.volume_lock = threading.Lock(); a.volume_held = {}
        a.video_frames = a.hid = None
        a.stop_actions = threading.Event(); a.actions = queue.Queue()
        a.leave = lambda: setattr(a, 'active', False)
        a.remove_hooks = Mock()
        moved = threading.Event(); closed = threading.Event()
        events = []
        def touch(action, *_):
            events.append(action)
            if action == 2: moved.set()
        def close():
            events.append('close'); closed.set()
        bridge = a.clipboard_bridge
        bridge.touch.side_effect = touch; bridge.close.side_effect = close
        a.request_scroll(120)
        a.sender_thread = threading.Thread(target=a.sender, args=(self.hid, a.out, 1))
        a.sender_thread.start()
        try:
            self.assertTrue(moved.wait(1))
            a.disconnect()
            self.assertTrue(closed.wait(1))
        finally:
            a.out.put_nowait(None)
            a.sender_thread.join(timeout=2)
        self.assertFalse(a.sender_thread.is_alive())
        self.assertEqual(events[-2:], [3, 'close'])

    def test_setting_failure_keeps_actual_mode_and_success_cancels_old_input(self):
        a = self.app
        a.bridge_mode = True; a.emit_bridge = Mock(); a.scroll_compatibility_var = Mock()
        a.request_scroll(120)
        token = a.scroll_token
        with patch('windows.save_scroll_compatibility', side_effect=OSError('blocked')):
            self.assertFalse(a.apply_scroll_compatibility(True))
        self.assertFalse(a.scroll_compatibility)
        self.assertFalse(a.emit_bridge.call_args.args[0]['enabled'])
        self.assertFalse(token.is_set())
        with patch('windows.save_scroll_compatibility'):
            self.assertTrue(a.apply_scroll_compatibility(True))
        self.assertTrue(token.is_set())
        a.request_scroll(120)
        self.run_sender()
        self.hid.scroll.assert_not_called()
        self.assertEqual(a.emit_bridge.call_args.args[0], {'type': 'scroll_compatibility', 'enabled': True})

    def test_missing_touch_channel_reports_error_without_native_double_scroll(self):
        self.app.scroll_compatibility = True
        self.app.clipboard_bridge = None
        self.app.request_scroll(120)
        self.run_sender()
        self.hid.scroll.assert_not_called()
        self.assertIn('未连接', self.app.status.set.call_args.args[0])

    def test_mouse_hook_keeps_signed_delta_and_passes_pc_wheel_through(self):
        self.app.phone_mouse_buttons = set()
        mouse = Mouse(); mouse.data = (-240 & 0xffff) << 16
        self.assertEqual(self.app.mouse(0, 0x20a, ctypes.addressof(mouse)), 1)
        self.assertEqual(self.app.out.get(timeout=0)['delta'], -240)
        self.app.active = False
        with patch('windows.u.CallNextHookEx', return_value=77):
            self.assertEqual(self.app.mouse(0, 0x20a, ctypes.addressof(mouse)), 77)


if __name__ == '__main__': unittest.main()
