"""Wheel units and cancellable touch scrolling, independent of Windows APIs."""
import json
import os
import time

from hotkeys import settings_path, write_settings


def scroll_settings_path():
    return os.path.join(os.path.dirname(settings_path()), 'scroll.json')


def load_scroll_compatibility(path=None):
    try:
        with open(path or scroll_settings_path(), encoding='utf-8') as source:
            enabled = json.load(source).get('compatibility')
            return enabled if type(enabled) is bool else False
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def save_scroll_compatibility(enabled, path=None):
    if type(enabled) is not bool: raise ValueError('滚轮设置无效')
    write_settings({'compatibility': enabled}, path or scroll_settings_path())


class WheelSteps:
    def __init__(self):
        self.remainder = 0

    def feed(self, delta):
        total = self.remainder + delta
        steps = (abs(total) // 120) * (1 if total >= 0 else -1)
        self.remainder = total - steps * 120
        return steps


class TouchWheel:
    """One finger, advanced by the sender loop instead of blocking it per notch."""
    INTERVAL = 1 / 60
    IDLE = 0.12

    def __init__(self, touch, x, y, width, height, cancel):
        if not (8 <= width <= 65535 and 8 <= height <= 65535):
            raise ValueError('无效的屏幕尺寸')
        self.touch = touch
        self.width, self.height = width, height
        self.x = max(2, min(width - 3, x))
        self.anchor = max(height * 0.15, min(height * 0.85, y))
        self.y = self.anchor
        self.cancel = cancel
        self.pending = 0.0
        self.last_input = self.next_tick = 0.0
        self.contact = self.closed = False

    def feed(self, delta, now=None):
        if not delta or self.closed or self.cancel.is_set(): return
        now = time.monotonic() if now is None else now
        distance = delta / 120 * self.height * 0.10
        # Reverse immediately rather than finishing a queued motion the other way.
        if self.pending * distance < 0: self.pending = 0
        self.pending = max(-self.height * 0.5, min(self.height * 0.5, self.pending + distance))
        self.last_input = now

    def tick(self, now=None):
        if self.closed: return
        now = time.monotonic() if now is None else now
        if self.cancel.is_set() or now - self.last_input >= self.IDLE:
            self.close()
            return
        if now < self.next_tick or abs(self.pending) < 0.5: return
        self.next_tick = now + self.INTERVAL
        lower, upper = self.height * 0.04, self.height * 0.96
        step = max(-self.height * 0.035, min(self.height * 0.035, self.pending))
        if self.contact and (self.y <= lower and step < 0 or self.y >= upper and step > 0):
            self._release()
        if not self.contact:
            self.y = self.anchor
            self.contact = True
            self.touch(0, self.x, self.y, self.width, self.height)
        target = max(lower, min(upper, self.y + step))
        self.pending -= target - self.y
        self.y = target
        self.touch(2, self.x, self.y, self.width, self.height)

    def _release(self):
        if self.contact:
            self.contact = False
            # Cancel avoids a tap or a fling continuing after the wheel stops.
            self.touch(3, self.x, self.y, self.width, self.height)

    def close(self):
        self.closed = True
        self.pending = 0
        self._release()
