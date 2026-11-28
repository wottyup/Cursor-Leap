"""ADB shell virtual HID transport. The shell process owns both devices."""
import json
import re
import subprocess
import threading
import time

MOUSE = [5,1,9,2,161,1,9,1,161,0,5,9,25,1,41,3,21,0,37,1,149,3,117,1,129,2,149,1,117,5,129,3,5,1,9,48,9,49,9,56,21,129,37,127,117,8,149,3,129,6,192,192]
KEYBOARD = [5,1,9,6,161,1,5,7,25,224,41,231,21,0,37,1,117,1,149,8,129,2,149,1,117,8,129,1,149,6,117,8,21,0,37,101,5,7,25,0,41,101,129,0,192]

class HidBackend:
    def __init__(self, adb, serial):
        self.adb = adb
        self.serial = serial
        self.process = subprocess.Popen([adb, '-s', serial, 'shell', 'hid', '-'], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
        self.lock = threading.Lock()
        self.buttons = 0
        self.x = self.y = None
        self.remainder_x = self.remainder_y = 0.0
        self.modifiers = 0
        self.keys = set()
        try:
            self.write({'id': 1, 'command': 'register', 'name': 'Phone Bridge Mouse', 'vid': 6353, 'pid': 61441, 'bus': 'usb', 'descriptor': MOUSE})
            self.write({'id': 2, 'command': 'register', 'name': 'Phone Bridge Keyboard', 'vid': 6353, 'pid': 61442, 'bus': 'usb', 'descriptor': KEYBOARD})
            time.sleep(1.5)
            if self.process.poll() is not None: raise RuntimeError('手机不支持 ADB 虚拟 HID，或 USB 调试已断开')
        except Exception:
            self.close()
            raise
    def write(self, command):
        with self.lock:
            self.process.stdin.write((json.dumps(command) + chr(10)).encode())
            self.process.stdin.flush()
    def mouse(self, x, y, width, height, buttons=None, wheel=0):
        if buttons is not None: self.buttons = buttons
        if self.x is None:
            self.x, self.y = x, y
            self.write({'id': 1, 'command': 'report', 'report': [self.buttons, 0, 0, wheel & 255]})
            return
        dx, dy = round(x - self.x), round(y - self.y)
        if dx or dy: self.move_delta(dx, dy)
        if wheel: self.write({'id': 1, 'command': 'report', 'report': [self.buttons, 0, 0, wheel & 255]})
    def move_delta(self, dx, dy):
        total_x, total_y = dx + self.remainder_x, dy + self.remainder_y
        dx, dy = round(total_x), round(total_y)
        self.remainder_x, self.remainder_y = total_x - dx, total_y - dy
        self.x = (self.x or 0) + dx
        self.y = (self.y or 0) + dy
        while dx or dy:
            step_x = max(-127, min(127, dx))
            step_y = max(-127, min(127, dy))
            self.write({'id': 1, 'command': 'report', 'report': [self.buttons, step_x & 255, step_y & 255, 0]})
            dx -= step_x; dy -= step_y
    def button(self, buttons):
        self.buttons = buttons
        self.write({'id': 1, 'command': 'report', 'report': [buttons, 0, 0, 0]})
    def scroll(self, steps):
        # The descriptor declares a signed byte in the range -127..127.
        while steps:
            step = max(-127, min(127, steps))
            self.write({'id': 1, 'command': 'report', 'report': [self.buttons, 0, 0, step & 255]})
            steps -= step
    def cursor_position(self):
        try:
            result = subprocess.run([self.adb, '-s', self.serial, 'shell', 'dumpsys', 'input'], capture_output=True, text=True, timeout=1.5, creationflags=0x08000000)
        except (subprocess.TimeoutExpired, OSError): return None
        if result.returncode: return None
        events = []
        for line in result.stdout.splitlines():
            if 'source=MOUSE' not in line or 'action=HOVER_MOVE' not in line: continue
            match = re.search(r'xCursorPosition=([0-9.]+), yCursorPosition=([0-9.]+)', line)
            age = re.search(r'age=([0-9]+)ms', line)
            if match and age: events.append((int(age[1]), float(match[1]), float(match[2])))
        if not events: return None
        age, x, y = min(events)
        return (x, y) if age <= 10000 else None
    def enter(self, x, y, width, height):
        self.buttons = 0
        self.x, self.y = x, y
        self.write({'id': 1, 'command': 'report', 'report': [0, 0, 0, 0]})
    def keyboard(self, vk, down):
        modifiers = {0x10: 1, 0xa0: 1, 0xa1: 5, 0x11: 0, 0xa2: 0, 0xa3: 4, 0x12: 2, 0xa4: 2, 0xa5: 6, 0x5b: 3, 0x5c: 7}
        codes = {0x0d:40, 0x1b:41, 0x08:42, 0x09:43, 0x20:44, 0xbd:45, 0xbb:46, 0xdb:47, 0xdd:48, 0xdc:49, 0xba:51, 0xde:52, 0xc0:53, 0xbc:54, 0xbe:55, 0xbf:56, 0x14:57, 0x2e:76, 0x27:79, 0x25:80, 0x28:81, 0x26:82, 0x24:74, 0x23:77, 0x21:75, 0x22:78}
        if 0x41 <= vk <= 0x5a: code = vk - 0x41 + 4
        elif 0x31 <= vk <= 0x39: code = vk - 0x31 + 30
        elif vk == 0x30: code = 39
        # Windows resolves Num Lock before emitting VK_NUMPAD*. Use ordinary
        # digit usages so Android's independent Num Lock state cannot block them.
        elif 0x61 <= vk <= 0x69: code = vk - 0x61 + 30
        elif vk == 0x60: code = 39
        elif vk in (0x6a, 0x6b, 0x6c, 0x6d, 0x6e, 0x6f):
            code = {0x6a:85, 0x6b:87, 0x6c:54, 0x6d:86, 0x6e:55, 0x6f:84}[vk]
        elif vk == 0x2d: code = 73
        elif 0x70 <= vk <= 0x7b: code = vk - 0x70 + 58
        else: code = codes.get(vk)
        if vk in modifiers:
            bit = 1 << modifiers[vk]
            self.modifiers = self.modifiers | bit if down else self.modifiers & ~bit
        elif code:
            if down: self.keys.add(code)
            else: self.keys.discard(code)
        self.write({'id': 2, 'command': 'report', 'report': [self.modifiers, 0] + list(sorted(self.keys))[:6] + [0] * (6 - min(len(self.keys), 6))})
    def release_all(self):
        self.button(0)
        self.modifiers = 0
        self.keys.clear()
        self.keyboard(0, False)
        self.remainder_x = self.remainder_y = 0.0

    def close(self):
        if self.process.poll() is None:
            try: self.process.terminate()
            except OSError: pass
        try: self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            try: self.process.kill()
            except OSError: pass
