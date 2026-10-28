"""Keep the latest Android video frame available for screenshots."""
import os
import secrets
import socket
import subprocess
import sys
import threading
import time


class VideoFrames:
    def __init__(self, adb, serial):
        self.adb, self.serial = adb, serial
        self.closed = False
        self.server = self.decoder = self.sock = self.port = None
        self.lock = threading.Lock()
        self.frame = None
        self.frame_at = 0

    def start(self):
        try:
            base = getattr(sys, '_MEIPASS', os.path.dirname(__file__))
            ffmpeg = os.path.join(base, 'ffmpeg.exe')
            if not os.path.isfile(ffmpeg): ffmpeg = 'ffmpeg.exe'
            remote = '/data/local/tmp/phonebridge-video-server.apk'
            local = os.path.join(base, 'scrcpy-server-5.0.1.apk')
            pushed = subprocess.run([self.adb, '-s', self.serial, 'push', local, remote], capture_output=True, timeout=15, creationflags=0x08000000)
            if pushed.returncode: raise RuntimeError('视频服务上传失败')
            scid = format(secrets.randbelow(0x7fffffff) + 1, '08x')
            self.server = subprocess.Popen([self.adb, '-s', self.serial, 'shell', '-T', 'CLASSPATH=' + remote, 'app_process', '/', 'com.genymobile.scrcpy.Server', '5.0.1', 'scid=' + scid, 'video=true', 'audio=false', 'control=false', 'tunnel_forward=true', 'send_device_meta=false', 'send_dummy_byte=true', 'send_frame_meta=false', 'send_stream_meta=false', 'max_fps=15', 'video_bit_rate=8000000', 'cleanup=false', 'power_on=false'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
            forward = subprocess.run([self.adb, '-s', self.serial, 'forward', 'tcp:0', 'localabstract:scrcpy_' + scid], capture_output=True, text=True, timeout=8, creationflags=0x08000000)
            if forward.returncode: raise RuntimeError('视频端口转发失败')
            self.port = int(forward.stdout.strip())
            deadline = time.monotonic() + 5
            while not self.closed and time.monotonic() < deadline:
                if self.server.poll() is not None: raise RuntimeError('视频服务已退出')
                try:
                    candidate = socket.create_connection(('127.0.0.1', self.port), timeout=0.5)
                    if candidate.recv(1) == bytes([0]):
                        self.sock = candidate; break
                    candidate.close()
                except OSError: pass
                time.sleep(0.1)
            if not self.sock: raise TimeoutError('视频服务连接超时')
            self.sock.settimeout(None)
            self.decoder = subprocess.Popen([ffmpeg, '-loglevel', 'error', '-probesize', '32', '-analyzeduration', '0', '-f', 'h264', '-i', 'pipe:0', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-q:v', '3', 'pipe:1'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, creationflags=0x08000000)
            threading.Thread(target=self.feed, daemon=True).start()
            threading.Thread(target=self.read_frames, daemon=True).start()
        except Exception:
            self.close()
            raise

    def feed(self):
        try:
            while not self.closed:
                data = self.sock.recv(65536)
                if not data: break
                self.decoder.stdin.write(data)
        except (OSError, ValueError): pass
        finally: self.close()

    def read_frames(self):
        buffer = bytearray()
        try:
            while not self.closed:
                chunk = self.decoder.stdout.read(65536)
                if not chunk: break
                buffer.extend(chunk)
                while True:
                    start = buffer.find(bytes([255, 216]))
                    if start < 0:
                        if len(buffer) > 2: del buffer[:-2]
                        break
                    if start: del buffer[:start]
                    end = buffer.find(bytes([255, 217]), 2)
                    if end < 0:
                        if len(buffer) > 20000000: raise ValueError('视频帧过大')
                        break
                    frame = bytes(buffer[:end + 2]); del buffer[:end + 2]
                    with self.lock: self.frame, self.frame_at = frame, time.monotonic()
        except (OSError, ValueError): pass
        finally: self.close()

    def latest(self):
        with self.lock:
            return self.frame, self.frame_at

    def close(self):
        if self.closed: return
        self.closed = True
        if self.sock:
            try: self.sock.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            self.sock.close()
        for process in (self.decoder, self.server):
            if process and process.poll() is None:
                try: process.terminate()
                except OSError: pass
        if self.port:
            try: subprocess.run([self.adb, '-s', self.serial, 'forward', '--remove', 'tcp:' + str(self.port)], capture_output=True, timeout=3, creationflags=0x08000000)
            except (OSError, subprocess.TimeoutExpired): pass
