"""Exercise the real desktop bridge, including persisted mode and failure replies.

On Windows, CURSOR_LEAP_TEST_ENGINE may point at a packaged engine executable.
"""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from windows import APP_VERSION


@unittest.skipUnless(sys.platform == 'win32', 'Requires Windows APIs and Tk')
class BridgeModeTest(unittest.TestCase):
    def start_engine(self, settings_directory):
        executable = os.environ.get('CURSOR_LEAP_TEST_ENGINE')
        command = [executable, '--bridge'] if executable else [
            sys.executable, str(Path(__file__).resolve().parents[1] / 'windows.py'), '--bridge']
        environment = dict(os.environ, APPDATA=str(settings_directory), PYTHONIOENCODING='utf-8')
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, encoding='utf-8',
                                   env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
        messages = queue.Queue()

        def read_messages():
            for line in process.stdout:
                messages.put(json.loads(line))
            messages.put(None)

        reader = threading.Thread(target=read_messages, daemon=True)
        reader.start()

        def stop():
            if process.poll() is None:
                try:
                    process.stdin.write('{"command":"close"}\n')
                    process.stdin.flush()
                    process.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    process.kill()
                    process.wait(timeout=5)
            reader.join(timeout=2)
            process.stdin.close(); process.stdout.close(); process.stderr.close()

        self.addCleanup(stop)

        def receive(kind):
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                item = messages.get(timeout=max(0.01, deadline - time.monotonic()))
                if item is None:
                    self.fail('Engine exited before reply: ' + process.stderr.read())
                if item.get('type') == kind:
                    return item
            self.fail('No bridge reply: ' + kind)

        def send(command, **values):
            process.stdin.write(json.dumps(dict(command=command, **values)) + '\n')
            process.stdin.flush()

        return receive, send, stop

    def test_startup_selection_and_repeated_mode_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            receive, send, stop = self.start_engine(directory)
            ready = receive('ready')
            self.assertEqual(ready['version'], APP_VERSION)
            self.assertIs(ready['edge_switch'], True)
            for enabled in (False, True, True, False, False, True):
                send('edge_switch', enabled=enabled)
                acknowledgement = receive('edge_switch')
                self.assertIs(acknowledgement['enabled'], enabled)
                self.assertNotIn('error', acknowledgement)
                send('get_state')
                self.assertIs(receive('state')['edge_switch'], enabled)
            stop()

    def test_restart_reports_saved_mode_in_first_message(self):
        with tempfile.TemporaryDirectory() as directory:
            receive, send, stop = self.start_engine(directory)
            receive('ready')
            send('edge_switch', enabled=False)
            self.assertIs(receive('edge_switch')['enabled'], False)
            stop()
            receive, send, stop = self.start_engine(directory)
            self.assertIs(receive('ready')['edge_switch'], False)
            send('get_state')
            self.assertIs(receive('state')['edge_switch'], False)
            stop()

    def test_save_failure_acknowledges_actual_mode_and_allows_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            blocked = Path(directory) / 'blocked'
            blocked.write_text('cannot create settings here', encoding='utf-8')
            receive, send, stop = self.start_engine(blocked)
            self.assertIs(receive('ready')['edge_switch'], True)
            send('edge_switch', enabled=False)
            failed = receive('edge_switch')
            self.assertIs(failed['enabled'], True)
            self.assertIn('error', failed)
            blocked.unlink()
            send('edge_switch', enabled=False)
            retried = receive('edge_switch')
            self.assertIs(retried['enabled'], False)
            self.assertNotIn('error', retried)
            stop()

    def test_scroll_mode_persists_and_failed_save_can_be_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            blocked = Path(directory) / 'settings'
            blocked.write_text('blocked', encoding='utf-8')
            receive, send, stop = self.start_engine(blocked)
            self.assertIs(receive('ready')['scroll_compatibility'], False)
            send('scroll_compatibility', enabled=True)
            reply = receive('scroll_compatibility')
            self.assertIs(reply['enabled'], False)
            self.assertIn('error', reply)
            blocked.unlink()
            send('scroll_compatibility', enabled=True)
            self.assertIs(receive('scroll_compatibility')['enabled'], True)
            send('get_state')
            self.assertIs(receive('state')['scroll_compatibility'], True)
            stop()
            receive, send, stop = self.start_engine(blocked)
            self.assertIs(receive('ready')['scroll_compatibility'], True)
            send('scroll_compatibility', enabled=False)
            self.assertIs(receive('scroll_compatibility')['enabled'], False)
            stop()


if __name__ == '__main__':
    unittest.main()
