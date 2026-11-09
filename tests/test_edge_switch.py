import ctypes
import os
import queue
import tempfile
import unittest
from unittest.mock import Mock, patch

from hotkeys import default_hotkeys, load_edge_switch, load_hotkeys, save_edge_switch, save_hotkeys
from windows import App


class EdgeSwitchTest(unittest.TestCase):
    def test_preference_persists_without_changing_shortcuts(self):
        with tempfile.TemporaryDirectory() as directory:
            edge = os.path.join(directory, 'edge.json')
            shortcuts = os.path.join(directory, 'hotkeys.json')
            self.assertTrue(load_edge_switch(edge))
            save_hotkeys(default_hotkeys(), shortcuts)
            save_edge_switch(False, edge)
            self.assertFalse(load_edge_switch(edge))
            self.assertEqual(load_hotkeys(shortcuts), default_hotkeys())
            save_edge_switch(True, edge)
            self.assertTrue(load_edge_switch(edge))
            with open(edge, 'w', encoding='utf-8') as output: output.write('{"enabled": "false"}')
            self.assertTrue(load_edge_switch(edge))

    def make_app(self):
        app = App.__new__(App)
        app.running = True; app.active = True; app.generation = 4; app.entry_id = 2
        app.edge_switch_enabled = True; app.edge_revision = 0; app.hotkey_capture = False
        app.edge_switch = Mock(); app.switch_mode = Mock(); app.edge_options = []; app.hotkey_controls = []
        app.status = Mock(); app.leave = Mock()
        app.exit_probe = False; app.edge_failures = 0; app.edge_probe_at = 0; app.last = None
        app.drag_start = None; app.moving_toward_exit = False
        app.speed_value = 1; app.phone_edge = 'left'; app.pw = 400; app.ph = 800
        app.x = app.raw_x = 0; app.y = app.raw_y = 200
        app.send = Mock(); app.bridge_mode = True; app.emit_bridge = Mock()
        return app

    def test_disabling_both_directions_and_reenabling(self):
        app = self.make_app()
        with patch('windows.save_edge_switch'):
            self.assertTrue(app.apply_edge_switch(False))
            app.raw_move(-20, 0)
            self.assertEqual([call.args[0]['type'] for call in app.send.call_args_list], ['move'])
            self.assertFalse(app.exit_probe)
            self.assertTrue(app.apply_edge_switch(True))
        app.raw_move(-20, 0)
        self.assertEqual(app.send.call_args_list[-1].args[0], {'type': 'edge_probe', 'entry': 2, 'revision': 2})

    def test_disabling_and_reenabling_ignores_previous_edge_query(self):
        app = self.make_app()
        app.raw_move(-20, 0)
        self.assertTrue(app.exit_probe)
        with patch('windows.save_edge_switch'):
            app.apply_edge_switch(False)
            app.apply_edge_switch(True)
        app.exit_probe = True  # A newer probe must not be cleared by the old response.
        app.moving_toward_exit = True
        app.finish_edge_probe(4, 2, 0, (0, 200))
        app.leave.assert_not_called(); self.assertTrue(app.exit_probe)
        app.finish_edge_probe(4, 2, 2, (0, 200))
        app.leave.assert_called_once()

    def test_disabled_pc_edge_does_not_enter_and_reenable_resets_position(self):
        app = self.make_app()
        app.active = False; app.edge_switch_enabled = False; app.closing = True
        app.width = app.height = 100; app.pc_edge = 'right'; app.input_cooldown_until = 0
        app.last = (98, 20); app.enter = Mock()
        with patch('windows.u.GetCursorPos') as get_cursor:
            app.poll_edge()
            get_cursor.assert_not_called(); self.assertIsNone(app.last)
            app.edge_switch_enabled = True
            points = iter(((98, 20), (99, 20)))
            def get_pos(pointer):
                from ctypes import wintypes
                point = ctypes.cast(pointer, ctypes.POINTER(wintypes.POINT)).contents
                point.x, point.y = next(points)
                return 1
            get_cursor.side_effect = get_pos
            app.poll_edge(); app.enter.assert_not_called()
            app.poll_edge(); app.enter.assert_called_once_with(99, 20)

    def test_save_failure_restores_the_previous_setting(self):
        app = self.make_app()
        with patch('windows.save_edge_switch', side_effect=OSError('disk error')):
            self.assertFalse(app.apply_edge_switch(False))
        self.assertTrue(app.edge_switch_enabled)
        self.assertEqual(app.edge_revision, 0)
        app.edge_switch.set.assert_called_once_with(True)
        self.assertIn('error', app.emit_bridge.call_args.args[0])

    def test_old_queued_edge_query_is_not_started_after_toggle(self):
        app = self.make_app()
        app.edge_revision = 2; app.edge_switch_enabled = True
        pending = queue.Queue()
        pending.put({'type': 'edge_probe', 'entry': 2, 'revision': 0})
        pending.put(None)
        with patch('windows.threading.Thread') as thread:
            app.sender(Mock(), pending, app.generation)
        thread.assert_not_called()


if __name__ == '__main__':
    unittest.main()
