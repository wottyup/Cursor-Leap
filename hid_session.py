"""Reuse a released HID device while the desktop application stays open."""
import threading
from hid_backend import HidBackend


class HidSession:
    def __init__(self, factory=HidBackend):
        self.factory = factory
        self.lock = threading.Lock()
        self.parked = None
        self.closed = False

    def acquire(self, adb, serial):
        with self.lock:
            if self.closed: raise RuntimeError('程序正在退出')
            hid, self.parked = self.parked, None
            if hid:
                if hid.serial == serial and hid.process.poll() is None:
                    return hid
                hid.close()
            return self.factory(adb, serial)

    def park(self, hid, sender, keep):
        with self.lock:
            if sender: sender.join(timeout=1)
            if sender and sender.is_alive():
                hid.close()
                return
            if self.closed or not keep or hid.process.poll() is not None:
                hid.close()
                return
            # Reset on a worker: a blocked transport must not hold up the UI.
            done = threading.Event()
            errors = []
            def reset():
                try: hid.release_all()
                except Exception as error: errors.append(error)
                finally: done.set()
            threading.Thread(target=reset, daemon=True).start()
            if not done.wait(1) or errors:
                hid.close()
                return
            if self.parked: self.parked.close()
            self.parked = hid

    def close(self):
        with self.lock:
            self.closed = True
            if self.parked:
                self.parked.close()
                self.parked = None
