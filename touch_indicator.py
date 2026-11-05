"""Temporarily display Android's actual touch point without injecting mouse events."""
import subprocess
import threading


class TouchIndicator:
    def __init__(self, adb, serial):
        self.adb, self.serial = adb, serial
        self.lock = threading.Lock()
        self.previous = None
        self.user = None
        self.closed = False

    def command(self, *args):
        result = subprocess.run([self.adb, '-s', self.serial, 'shell', *args],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
            timeout=3, creationflags=0x08000000)
        if result.returncode: raise OSError(result.stderr.strip() or '触点显示设置失败')
        return result.stdout.strip()

    def enable(self):
        with self.lock:
            if self.closed or self.previous is not None: return
            user = self.command('am', 'get-current-user')
            if not user.isdigit(): raise ValueError('无法读取当前手机用户')
            previous = self.command('settings', '--user', user, 'get', 'system', 'show_touches')
            if previous not in ('0', '1', 'null'): raise ValueError('无效的触点显示设置')
            self.user, self.previous = user, previous
            if previous != '1': self.command('settings', '--user', user, 'put', 'system', 'show_touches', '1')

    def close(self):
        with self.lock:
            self.closed = True
            if self.previous is None or self.previous == '1': return
            # Avoid overwriting a setting subsequently disabled by the user.
            if self.command('settings', '--user', self.user, 'get', 'system', 'show_touches') == '1':
                operation = 'delete' if self.previous == 'null' else 'put'
                args = ['settings', '--user', self.user, operation, 'system', 'show_touches']
                if operation == 'put': args.append(self.previous)
                self.command(*args)
            self.previous = None
