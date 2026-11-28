"""Wheel units and cancellable touch scrolling, independent of Windows APIs."""
import json
import math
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
    INTERVAL = 1 / 120
    IDLE = 0.18
    SMOOTHING = 0.055
    RELEASE_PAUSE = 0.04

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
        self.last_tick = None
        self.last_motion = self.distance = 0.0
        self.contact = self.closed = False
        self.minimum_drag = min(height * 0.1, max(48, min(width, height) * 0.06))

    def feed(self, delta, now=None):
        if not delta or self.closed or self.cancel.is_set(): return
        now = time.monotonic() if now is None else now
        distance = delta / 120 * self.height * 0.10
        # Reverse immediately rather than finishing a queued motion the other way.
        if self.pending * distance < 0: self.pending = 0
        self.pending = max(-self.height * 0.35, min(self.height * 0.35, self.pending + distance))
        self.last_input = now

    def tick(self, now=None):
        if self.closed: return
        now = time.monotonic() if now is None else now
        if self.cancel.is_set():
            self.close()
            return
        if now < self.next_tick: return
        elapsed = self.INTERVAL if self.last_tick is None else min(0.032, now - self.last_tick)
        self.last_tick = now
        self.next_tick = now + self.INTERVAL
        if not self.contact and abs(self.pending) < self.minimum_drag:
            if now - self.last_input >= self.IDLE: self.close()
            return
        if abs(self.pending) < 0.5:
            if self.pending and self.contact:
                self.y += self.pending
                self.distance = max(self.distance, abs(self.y - self.anchor))
                self.touch(2, self.x, self.y, self.width, self.height)
                self.last_motion = now
            self.pending = 0
            if now - self.last_input >= self.IDLE and now - self.last_motion >= self.RELEASE_PAUSE:
                self.close(cancelled=False)
            return
        lower, upper = self.height * 0.04, self.height * 0.96
        # Use elapsed time: Windows waits and wireless delivery need not run at 120 Hz.
        step = self.pending * -math.expm1(-elapsed / self.SMOOTHING)
        limit = self.height * 1.8 * elapsed
        step = max(-limit, min(limit, step))
        if self.contact and (self.y <= lower and step < 0 or self.y >= upper and step > 0):
            self._release()
        if not self.contact:
            self.y = self.anchor
            self.distance = 0
            self.contact = True
            self.touch(0, self.x, self.y, self.width, self.height)
            return  # Let the page receive DOWN before the first movement.
        target = max(lower, min(upper, self.y + step))
        self.pending -= target - self.y
        self.distance = max(self.distance, abs(target - self.anchor))
        self.y = target
        self.touch(2, self.x, self.y, self.width, self.height)
        self.last_motion = now

    def _release(self, cancelled=True):
        if self.contact:
            self.contact = False
            # Tiny high-resolution input must never become a click or long press.
            small = self.distance < self.minimum_drag
            self.touch(3 if cancelled or small else 1, self.x, self.y, self.width, self.height)

    def close(self, cancelled=True):
        self.closed = True
        self.pending = 0
        self._release(cancelled)
