import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

from hid_backend import HidBackend
from scrolling import TouchWheel, WheelSteps, load_scroll_compatibility, save_scroll_compatibility


class WheelTest(unittest.TestCase):
    def test_native_units_preserve_multiple_notches_and_small_deltas(self):
        wheel = WheelSteps()
        self.assertEqual(wheel.feed(360), 3)
        self.assertEqual([wheel.feed(30) for _ in range(4)], [0, 0, 0, 1])
        self.assertEqual(wheel.feed(-240), -2)
        self.assertEqual([wheel.feed(-60), wheel.feed(60), wheel.feed(0)], [0, 0, 0])
        self.assertEqual([wheel.feed(-60), wheel.feed(-60)], [0, -1])

    def test_hid_preserves_large_signed_scroll_and_held_buttons(self):
        hid = HidBackend.__new__(HidBackend)
        hid.buttons = 1
        reports = []
        hid.write = reports.append
        for steps in (300, -300, 0): hid.scroll(steps)
        self.assertEqual([r['report'] for r in reports],
                         [[1, 0, 0, n & 255] for n in (127, 127, 46, -127, -127, -46)])


class TouchWheelTest(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.cancel = threading.Event()
        self.wheel = TouchWheel(lambda *event: self.events.append(event), 400, 1000, 1000, 2000, self.cancel)

    def test_wheel_down_moves_finger_up_without_tapping_or_flinging(self):
        self.wheel.feed(-120, now=1)
        for t in (1, 1.02, 1.04, 1.06): self.wheel.tick(now=t)
        self.assertEqual(self.events[0], (0, 400, 1000, 1000, 2000))
        self.assertEqual(self.events[-1][2], 800)
        self.wheel.tick(now=1.13)
        self.assertEqual(self.events[-1][0], 3)
        self.assertNotIn(1, [event[0] for event in self.events])
        self.assertTrue(self.wheel.closed)

    def test_continuous_wheel_reuses_contact_and_limits_send_rate(self):
        for i in range(100):
            self.wheel.feed(30, now=1 + i / 1000)
            self.wheel.tick(now=1 + i / 1000)
        self.assertEqual(sum(e[0] == 0 for e in self.events), 1)
        self.assertLessEqual(sum(e[0] == 2 for e in self.events), 6)
        self.assertLessEqual(abs(self.wheel.pending), 1000)
        self.wheel.tick(now=1.23)
        self.assertEqual(self.wheel.pending, 0)
        self.assertEqual(self.events[-1][0], 3)

    def test_reverse_does_not_finish_old_scroll_first(self):
        self.wheel.feed(-1200, now=1)
        self.wheel.tick(now=1)
        previous = self.events[-1][2]
        self.wheel.feed(120, now=1.02)
        self.wheel.tick(now=1.02)
        self.assertGreater(self.events[-1][2], previous)

    def test_cancel_prevents_stale_gesture_and_releases_active_contact(self):
        self.wheel.feed(120, now=1)
        self.cancel.set()
        self.wheel.tick(now=1)
        self.assertEqual(self.events, [])
        self.setUp()
        self.wheel.feed(120, now=1)
        self.wheel.tick(now=1)
        self.cancel.set()
        self.wheel.tick(now=1.001)
        self.assertEqual([e[0] for e in self.events], [0, 2, 3])
        self.wheel.close()
        self.assertEqual(len(self.events), 3)

    def test_long_scroll_restarts_inside_screen_without_stuck_finger(self):
        for i in range(100):
            self.wheel.feed(-120, now=1 + i * .02)
            self.wheel.tick(now=1 + i * .02)
        self.wheel.close()
        self.assertGreater(sum(e[0] == 0 for e in self.events), 1)
        self.assertEqual(sum(e[0] == 0 for e in self.events), sum(e[0] == 3 for e in self.events))
        self.assertTrue(all(0 < e[1] < 1000 and 0 < e[2] < 2000 for e in self.events))

    def test_send_failure_still_allows_contact_release(self):
        touch = Mock(side_effect=[None, OSError('disconnected'), None])
        wheel = TouchWheel(touch, 500, 1000, 1000, 2000, self.cancel)
        wheel.feed(120, now=1)
        with self.assertRaises(OSError): wheel.tick(now=1)
        wheel.close()
        self.assertEqual(touch.call_args.args[0], 3)


class ScrollSettingsTest(unittest.TestCase):
    def test_persistence_default_invalid_data_and_failed_save(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'scroll.json'
            self.assertFalse(load_scroll_compatibility(path))
            save_scroll_compatibility(True, path)
            self.assertTrue(load_scroll_compatibility(path))
            with self.assertRaises(ValueError): save_scroll_compatibility('true', path)
            self.assertTrue(load_scroll_compatibility(path))
            save_scroll_compatibility(False, path)
            self.assertFalse(load_scroll_compatibility(path))
            for value in ('{', '[]', '{"compatibility": "true"}'):
                path.write_text(value)
                self.assertFalse(load_scroll_compatibility(path))
            with self.assertRaises(OSError): save_scroll_compatibility(True, path / 'blocked.json')


if __name__ == '__main__': unittest.main()
