import json
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from hotkeys import default_hotkeys, format_hotkey, load_hotkeys, match_hotkey, normalize_hotkey_key, save_hotkeys, validate_hotkeys
from windows import App


class ShortcutSettingsTest(unittest.TestCase):
    def test_defaults_and_persistent_round_trip(self):
        defaults = default_hotkeys()
        self.assertEqual(format_hotkey(defaults['phone']), 'Ctrl + Alt + 1')
        self.assertEqual(format_hotkey(defaults['pc']), 'Ctrl + Alt + 2')
        settings = {'phone': {'key': 0x51, 'modifiers': 1}, 'pc': {'key': 0x79, 'modifiers': 0}}
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'settings', 'hotkeys.json')
            self.assertEqual(load_hotkeys(path), defaults)
            self.assertEqual(save_hotkeys(settings, path), settings)
            self.assertEqual(load_hotkeys(path), settings)
            with open(path, encoding='utf-8') as source:
                self.assertEqual(json.load(source), settings)

    def test_corrupt_or_invalid_saved_settings_fall_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'hotkeys.json')
            for contents in ('not json', '{}', '{"phone": null, "pc": null}'):
                with open(path, 'w', encoding='utf-8') as output: output.write(contents)
                self.assertEqual(load_hotkeys(path), default_hotkeys())
                with open(path, encoding='utf-8') as source: self.assertEqual(source.read(), contents)

    def test_invalid_duplicate_or_reserved_combinations_are_rejected(self):
        for invalid in (
            {'key': 0x41, 'modifiers': 0},  # Plain letters would hijack normal typing.
            {'key': 0x31, 'modifiers': 0},  # Main keyboard digits also need a modifier.
            {'key': 0x1b, 'modifiers': 3},  # Emergency escape is reserved.
            {'key': 0x41, 'modifiers': 8},
            {'key': True, 'modifiers': 1},
            {'key': 0x41, 'modifiers': True},
        ):
            pair = default_hotkeys(); pair['phone'] = invalid
            with self.subTest(shortcut=invalid), self.assertRaises(ValueError): validate_hotkeys(pair)
        pair = default_hotkeys(); pair['pc'] = dict(pair['phone'])
        with self.assertRaises(ValueError): validate_hotkeys(pair)

    def test_single_keypad_keys_are_valid_and_distinct(self):
        pair = {'phone': {'key': 0x61, 'modifiers': 0}, 'pc': {'key': 0x62, 'modifiers': 0}}
        self.assertEqual(validate_hotkeys(pair), pair)
        self.assertEqual(format_hotkey(pair['phone']), '小键盘 1')
        pair['pc']['key'] = 0x6b
        self.assertEqual(validate_hotkeys(pair), pair)

    def test_failed_atomic_save_preserves_previous_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'hotkeys.json')
            previous = default_hotkeys()
            save_hotkeys(previous, path)
            updated = {'phone': {'key': 0x51, 'modifiers': 1}, 'pc': {'key': 0x57, 'modifiers': 1}}
            with patch('hotkeys.os.replace', side_effect=OSError('disk error')):
                with self.assertRaises(OSError): save_hotkeys(updated, path)
            self.assertEqual(load_hotkeys(path), previous)
            self.assertEqual(os.listdir(directory), ['hotkeys.json'])

    def test_modifier_matching_is_exact_and_windows_key_is_excluded(self):
        shortcut = {'key': 0x31, 'modifiers': 3}
        self.assertTrue(match_hotkey(shortcut, 0x31, {0xa2, 0xa5, 0x31}))
        self.assertFalse(match_hotkey(shortcut, 0x31, {0xa2, 0xa5, 0xa0, 0x31}))
        self.assertFalse(match_hotkey(shortcut, 0x31, {0xa2, 0xa5, 0x5b, 0x31}))
        self.assertFalse(match_hotkey(shortcut, 0x32, {0xa2, 0xa5, 0x32}))

    def test_keypad_scan_codes_distinguish_navigation_cluster(self):
        for vk, scan, expected in ((0x2d, 0x52, 0x60), (0x23, 0x4f, 0x61), (0x28, 0x50, 0x62),
                                   (0x22, 0x51, 0x63), (0x25, 0x4b, 0x64), (0x0c, 0x4c, 0x65),
                                   (0x27, 0x4d, 0x66), (0x24, 0x47, 0x67), (0x26, 0x48, 0x68),
                                   (0x21, 0x49, 0x69), (0x2e, 0x53, 0x6e)):
            with self.subTest(scan=scan):
                self.assertEqual(normalize_hotkey_key(vk, scan, False), expected)
                self.assertEqual(normalize_hotkey_key(vk, scan, True), vk)
        self.assertEqual(normalize_hotkey_key(0x31, 0x02, False), 0x31)

    def test_apply_failure_keeps_running_configuration_and_reports_error(self):
        app = App.__new__(App)
        app.hotkeys = default_hotkeys(); app.status = Mock(); app.bridge_mode = True
        app.hotkey_vars = {'phone': (Mock(), Mock()), 'pc': (Mock(), Mock())}
        app.emit_bridge = Mock()
        updated = {'phone': {'key': 0x51, 'modifiers': 1}, 'pc': {'key': 0x57, 'modifiers': 1}}
        with patch('windows.save_hotkeys', side_effect=OSError('disk error')):
            self.assertFalse(app.apply_hotkeys(updated))
        self.assertEqual(app.hotkeys, default_hotkeys())
        self.assertEqual(app.emit_bridge.call_args.args[0]['type'], 'hotkey_error')
        for modifiers, key in app.hotkey_vars.values():
            modifiers.set.assert_not_called(); key.set.assert_not_called()

    def test_apply_updates_both_shortcuts_and_ui_together(self):
        app = App.__new__(App)
        app.hotkeys = default_hotkeys(); app.status = Mock(); app.bridge_mode = True
        app.hotkey_vars = {'phone': (Mock(), Mock()), 'pc': (Mock(), Mock())}
        app.emit_bridge = Mock()
        updated = {'phone': {'key': 0x51, 'modifiers': 1}, 'pc': {'key': 0x57, 'modifiers': 5}}
        with patch('windows.save_hotkeys', return_value=updated):
            self.assertTrue(app.apply_hotkeys(updated))
        self.assertEqual(app.hotkeys, updated)
        app.hotkey_vars['phone'][0].set.assert_called_with('Ctrl')
        app.hotkey_vars['phone'][1].set.assert_called_with('Q')
        self.assertEqual(app.emit_bridge.call_args.args[0]['type'], 'hotkeys')
        self.assertEqual(app.emit_bridge.call_args.args[0]['pc'], updated['pc'])
        self.assertEqual(app.emit_bridge.call_args.args[0]['phone_label'], 'Ctrl + Q')
        self.assertEqual(app.emit_bridge.call_args.args[0]['pc_label'], 'Ctrl + Shift + W')


if __name__ == '__main__':
    unittest.main()
