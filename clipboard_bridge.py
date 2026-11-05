"""Receive clipboard changes from the scrcpy Android server over ADB."""
import os
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time
from wheel_gesture import wheel_bounds


class ClipboardBridge:
    def __init__(self, adb, serial, on_text, on_error):
        self.adb, self.serial = adb, serial
        self.on_text, self.on_error = on_text, on_error
        self.process = self.sock = self.port = None
        self.closed = False
        self.send_lock = threading.Lock()
        self.ack_lock = threading.Lock()
        self.acks = {}
        self.next_sequence = 0

    def touch(self, action, x, y, width, height):
        if self.closed or not self.sock: raise OSError('触摸控制通道未连接')
        x = max(0, min(width - 1, round(x)))
        y = max(0, min(height - 1, round(y)))
        pressure = 0 if action in (1, 3) else 0xffff
        message = struct.pack('>BBQiiHHHII', 2, action, 0xfffffffffffffffe, x, y, width, height, pressure, 0, 0)
        with self.send_lock: self.sock.sendall(message)

    def swipe_vertical(self, x, y, delta, width, height, cancelled):
        if not delta or cancelled(): return
        x1, y1, x2, y2 = wheel_bounds(x, y, delta, width, height)
        pressed = False
        try:
            pressed = True
            self.touch(0, x1, y1, width, height)
            started = time.monotonic()
            for step in range(1, 6):
                time.sleep(max(0, started + step * .08 / 5 - time.monotonic()))
                if cancelled(): return
                self.touch(2, x1, y1 + (y2 - y1) * step / 5, width, height)
            self.touch(1, x2, y2, width, height)
            pressed = False
        finally:
            if pressed:
                try: self.touch(3, x1, y1, width, height)
                except OSError: pass

    def swipe_horizontal(self, direction, width, height, cancel):
        """Swipe inside the screen: -1 = previous image, +1 = next image."""
        if direction not in (-1, 1) or not (2 <= width <= 65535 and 2 <= height <= 65535):
            raise ValueError('无效的切图方向或屏幕尺寸')
        if cancel.is_set(): return False
        start = (width - 1) * (0.75 if direction == 1 else 0.25)
        end = (width - 1) * (0.25 if direction == 1 else 0.75)
        x, y = start, (height - 1) * 0.5
        pressed = False
        try:
            pressed = True
            self.touch(0, x, y, width, height)
            started = time.monotonic()
            # A short fling lets the viewer finish the page transition promptly.
            steps, duration = 5, 0.08
            for step in range(1, steps + 1):
                if cancel.wait(max(0, started + step * duration / steps - time.monotonic())):
                    return False
                x = start + (end - start) * step / steps
                self.touch(2, x, y, width, height)
            self.touch(1, x, y, width, height)
            pressed = False
            return True
        finally:
            if pressed:
                try: self.touch(3, x, y, width, height)
                except (OSError, ValueError): pass

    def set_clipboard(self, text, wait=False, paste=False):
        data = text.encode('utf-8')
        if len(data) > 262139: raise ValueError('文字过长')
        event = threading.Event() if wait else None
        with self.ack_lock:
            self.next_sequence += 1
            sequence = self.next_sequence if wait else 0
            if event: self.acks[sequence] = event
        try:
            with self.send_lock:
                if self.closed or not self.sock: raise OSError('手机剪贴板通道未连接')
                self.sock.sendall(struct.pack('>BQBI', 9, sequence, int(paste), len(data)) + data)
            if event and not event.wait(2): raise TimeoutError('手机剪贴板同步超时')
        finally:
            if event:
                with self.ack_lock: self.acks.pop(sequence, None)

    def start(self):
        try:
            local = os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(__file__)), 'scrcpy-server-5.0.1.apk')
            remote = '/data/local/tmp/phonebridge-scrcpy-server.apk'
            result = subprocess.run([self.adb, '-s', self.serial, 'push', local, remote], capture_output=True, timeout=15, creationflags=0x08000000)
            if result.returncode: raise RuntimeError('上传剪贴板服务失败')
            scid = format(secrets.randbelow(0x7fffffff) + 1, '08x')
            self.process = subprocess.Popen([self.adb, '-s', self.serial, 'shell', '-T', 'CLASSPATH=' + remote, 'app_process', '/', 'com.genymobile.scrcpy.Server', '5.0.1', 'scid=' + scid, 'video=false', 'audio=false', 'control=true', 'tunnel_forward=true', 'send_device_meta=false', 'send_dummy_byte=true', 'clipboard_autosync=true', 'cleanup=false', 'power_on=false'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
            result = subprocess.run([self.adb, '-s', self.serial, 'forward', 'tcp:0', 'localabstract:scrcpy_' + scid], capture_output=True, text=True, timeout=8, creationflags=0x08000000)
            if result.returncode: raise RuntimeError('剪贴板端口转发失败')
            self.port = int(result.stdout.strip())
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not self.closed:
                if self.process.poll() is not None: raise RuntimeError('手机剪贴板服务已退出')
                try:
                    self.sock = socket.create_connection(('127.0.0.1', self.port), timeout=0.5)
                    self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    if self.sock.recv(1) != b'\x00': raise ConnectionError('握手失败')
                    self.sock.settimeout(None)
                    threading.Thread(target=self.receive, daemon=True).start()
                    return
                except OSError:
                    if self.sock: self.sock.close(); self.sock = None
                    time.sleep(0.1)
            raise TimeoutError('手机剪贴板服务连接超时')
        except Exception:
            self.close()
            raise

    def read_exact(self, length):
        data = bytearray()
        while len(data) < length:
            chunk = self.sock.recv(length - len(data))
            if not chunk: raise ConnectionError('手机剪贴板连接已断开')
            data.extend(chunk)
        return bytes(data)

    def receive(self):
        try:
            while not self.closed:
                kind = self.read_exact(1)[0]
                if kind == 0:
                    length = struct.unpack('>I', self.read_exact(4))[0]
                    if length > 262139: raise ValueError('剪贴板数据过长')
                    self.on_text(self.read_exact(length).decode('utf-8'))
                elif kind == 1:
                    sequence = struct.unpack('>Q', self.read_exact(8))[0]
                    with self.ack_lock: event = self.acks.get(sequence)
                    if event: event.set()
                elif kind == 2:
                    self.read_exact(2)
                    self.read_exact(struct.unpack('>H', self.read_exact(2))[0])
                else: raise ValueError('未知的剪贴板消息')
        except (OSError, ValueError, UnicodeError) as error:
            if not self.closed: self.on_error(str(error))
        finally:
            self.close()

    def close(self):
        if self.closed: return
        self.closed = True
        if self.sock:
            try: self.sock.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            self.sock.close()
        if self.process and self.process.poll() is None: self.process.terminate()
        if self.port:
            try: subprocess.run([self.adb, '-s', self.serial, 'forward', '--remove', 'tcp:' + str(self.port)], capture_output=True, timeout=3, creationflags=0x08000000)
            except (OSError, subprocess.TimeoutExpired): pass
