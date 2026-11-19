import ctypes as c
from ctypes import wintypes as w
import io, json, os, queue, socket, struct, subprocess, sys, tempfile, threading, time
from PIL import Image
from screenshot_codec import save_dib_png
import win32clipboard
from collections import deque
from hid_backend import HidBackend
from hid_session import HidSession
from clipboard_bridge import ClipboardBridge
from video_frames import VideoFrames
from hotkeys import (KEYS, MODIFIERS, default_hotkeys, format_hotkey, load_edge_switch, load_hotkeys,
                     match_hotkey, normalize_hotkey_key, save_edge_switch, save_hotkeys)
import tkinter as tk
from tkinter import ttk, messagebox, colorchooser

APP_VERSION = '0.5.1'

u = c.windll.user32
u.SetProcessDPIAware()
HOOK = c.WINFUNCTYPE(c.c_ssize_t, c.c_int, w.WPARAM, w.LPARAM)
u.SetWindowsHookExW.argtypes = [c.c_int, HOOK, w.HINSTANCE, w.DWORD]
u.SetWindowsHookExW.restype = w.HANDLE
u.CallNextHookEx.restype = c.c_ssize_t
u.CallNextHookEx.argtypes = [w.HANDLE, c.c_int, w.WPARAM, w.LPARAM]
u.UnhookWindowsHookEx.argtypes = [w.HANDLE]
c.windll.kernel32.GetModuleHandleW.restype = w.HMODULE
NL = chr(10)

class CommandQueue:
    def __init__(self):
        self.items = deque()
        self.ready = threading.Condition()
    def put_nowait(self, item):
        with self.ready:
            if item is not None and item.get('type') == 'move' and self.items and self.items[-1] is not None and self.items[-1].get('type') == 'move':
                self.items[-1]['dx'] += item['dx']
                self.items[-1]['dy'] += item['dy']
                self.items[-1]['queued_at'] = item.get('queued_at', time.monotonic())
            else:
                if len(self.items) >= 256: raise queue.Full
                self.items.append(item)
            self.ready.notify()
    def get(self):
        with self.ready:
            while not self.items: self.ready.wait()
            return self.items.popleft()

class Mouse(c.Structure):
    _fields_ = [('pt', w.POINT), ('data', w.DWORD), ('flags', w.DWORD), ('time', w.DWORD), ('extra', c.c_size_t)]
class Key(c.Structure):
    _fields_ = [('vk', w.DWORD), ('scan', w.DWORD), ('flags', w.DWORD), ('time', w.DWORD), ('extra', c.c_size_t)]

class RawDevice(c.Structure):
    _fields_ = [('usage_page', w.USHORT), ('usage', w.USHORT), ('flags', w.DWORD), ('target', w.HWND)]
class RawHeader(c.Structure):
    _fields_ = [('type', w.DWORD), ('size', w.DWORD), ('device', w.HANDLE), ('wparam', w.WPARAM)]
class RawMouse(c.Structure):
    _fields_ = [('flags', w.USHORT), ('buttons', w.ULONG), ('raw_buttons', w.ULONG), ('x', w.LONG), ('y', w.LONG), ('extra', w.ULONG)]
WNDPROC = c.WINFUNCTYPE(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
u.SetWindowLongPtrW.argtypes = [w.HWND, c.c_int, c.c_ssize_t]
u.SetWindowLongPtrW.restype = c.c_ssize_t
u.CallWindowProcW.argtypes = [c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM]
u.CallWindowProcW.restype = c.c_ssize_t
u.GetParent.argtypes = [w.HWND]; u.GetParent.restype = w.HWND
u.GetRawInputData.argtypes = [w.HANDLE, w.UINT, c.c_void_p, c.POINTER(w.UINT), w.UINT]
u.GetRawInputData.restype = w.UINT

class App:
    sides = {'左': 'left', '右': 'right', '上': 'top', '下': 'bottom'}
    def __init__(self, root):
        self.root = root; self.running = False; self.active = False; self.sock = None
        self.serial = None; self.port = None; self.keys = set(); self.key_owners = {}; self.last = None
        self.hotkeys = load_hotkeys()
        self.hotkey_capture = False
        self.edge_switch_enabled = load_edge_switch(); self.edge_revision = 0
        self.hid = None; self.connecting = False; self.generation = 0; self.overlay = None; self.shortcut_keys = set()
        self.hid_session = HidSession()
        self.sender_thread = None
        self.clipboard_bridge = None
        self.clone_port = None
        self.clone_last_text = ''
        self.clone_adb = None
        self.clone_user = None
        self.clone_bridge_enabled = False
        self.clone_socket = None
        self.clone_socket_lock = threading.Lock()
        self.video_frames = None
        self.capture_lock = threading.Lock()
        self.capture_token = None
        self.capture_finished_at = 0
        self.image_navigation_enabled = True
        self.image_navigation_keys = set()
        self.paste_key_held = False
        self.phone_copy_sequence = None
        self.image_navigation_pending = None
        self.volume_held = {}; self.volume_lock = threading.Lock()
        self.brightness_value = None
        self.drag_start = None
        self.exit_probe = False; self.entry_id = 0
        self.pc_return = None; self.phone_position = None; self.cursor_hide_calls = 0; self.entry_moved = False
        self.edge_failures = 0; self.edge_probe_at = 0
        self.raw_ready = False; self.raw_hwnd = None; self.raw_old_proc = None
        self.raw_x = self.raw_y = 0
        self.moving_toward_exit = False
        self.touch_drag = False
        self.sender_pending_since = None
        self.sender_pending_kind = None
        self.sender_progress_at = time.monotonic()
        self.last_raw_move_at = None
        self.input_cooldown_until = 0
        self.ui_queue = queue.SimpleQueue(); self.closing = False
        self.pc_edge = 'right'; self.phone_edge = 'left'; self.speed_value = 1.0
        self.width, self.height = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
        self.anchor = (self.width // 2, self.height // 2); self.x = self.y = 0
        self.status = tk.StringVar(value='未连接'); self.device = tk.StringVar()
        self.wifi_address = tk.StringVar(); self.pair_address = tk.StringVar(); self.pair_code = tk.StringVar()
        self.pc = tk.StringVar(value='右'); self.phone = tk.StringVar(value='左')
        self.speed = tk.DoubleVar(value=1.0)
        self.cursor_size = tk.IntVar(value=36); self.cursor_color = '#FFFFFF'
        root.title('键鼠跨屏 · wotty-Cursor-Leap'); root.geometry('680x860')
        icon_path = os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(__file__)), 'phone-bridge.ico')
        if os.path.isfile(icon_path): root.iconbitmap(icon_path)
        f = ttk.Frame(root, padding=20); f.pack(fill='both', expand=True)
        ttk.Label(f, text='键鼠跨屏', font=('Microsoft YaHei UI', 18, 'bold')).pack(anchor='w')
        ttk.Label(f, text='Windows + Android · ADB 连接').pack(anchor='w', pady=(0, 16))
        row = ttk.Frame(f); row.pack(fill='x')
        ttk.Label(row, text='ADB 设备').pack(side='left')
        self.devices = ttk.Combobox(row, textvariable=self.device, state='readonly', width=25); self.devices.pack(side='left', padx=10)
        ttk.Button(row, text='刷新', command=self.refresh).pack(side='left')
        row = ttk.Frame(f); row.pack(fill='x', pady=(10, 2))
        ttk.Label(row, text='无线地址').pack(side='left')
        ttk.Entry(row, textvariable=self.wifi_address, width=26).pack(side='left', padx=10)
        ttk.Button(row, text='连接 WiFi', command=self.connect_wifi).pack(side='left')
        row = ttk.Frame(f); row.pack(fill='x', pady=2)
        ttk.Label(row, text='配对地址').pack(side='left')
        ttk.Entry(row, textvariable=self.pair_address, width=26).pack(side='left', padx=10)
        ttk.Entry(row, textvariable=self.pair_code, width=8).pack(side='left')
        ttk.Button(row, text='配对', command=self.pair_wifi).pack(side='left', padx=8)
        ttk.Label(f, text='在手机“无线调试”查看 IP、端口和配对码；配对端口与连接端口可能不同。').pack(anchor='w', pady=(2, 6))
        self.edge_options = []
        for label, variable in [('电脑进入手机的边缘', self.pc), ('手机返回电脑的边缘', self.phone)]:
            row = ttk.Frame(f); row.pack(fill='x', pady=8)
            ttk.Label(row, text=label, width=24).pack(side='left')
            option = ttk.Combobox(row, textvariable=variable, values=list(self.sides), state='readonly', width=8)
            option.pack(side='left'); self.edge_options.append(option)
        row = ttk.Frame(f); row.pack(fill='x', pady=6)
        ttk.Label(row, text='手机指针速度').pack(side='left')
        ttk.Scale(row, from_=0.1, to=2.0, variable=self.speed, orient='horizontal').pack(side='left', fill='x', expand=True, padx=10)
        speed_label = ttk.Label(row, width=5)
        speed_label.pack(side='left')
        def update_speed(*_):
            self.speed_value = self.speed.get()
            speed_label.configure(text=f'{self.speed_value:.1f}×')
        self.speed.trace_add('write', update_speed); update_speed()
        self.image_navigation = tk.BooleanVar(value=self.image_navigation_enabled)
        ttk.Checkbutton(f, text='左右方向键切图（控制手机时：← 上一张，→ 下一张）',
                        variable=self.image_navigation, command=self.change_image_navigation).pack(anchor='w', pady=(4, 0))
        self.edge_switch = tk.BooleanVar(value=self.edge_switch_enabled)
        self.switch_mode = tk.StringVar(value='edge' if self.edge_switch_enabled else 'hotkey')
        ttk.Radiobutton(f, text='启用鼠标边缘切屏', variable=self.switch_mode, value='edge',
                        command=lambda: self.apply_edge_switch(True)).pack(anchor='w', pady=(4, 0))
        self.pc.trace_add('write', lambda *_: setattr(self, 'pc_edge', self.sides[self.pc.get()]))
        self.phone.trace_add('write', lambda *_: setattr(self, 'phone_edge', self.sides[self.phone.get()]))
        ttk.Label(f, text='支持 USB 或无线 ADB；使用手机系统指针').pack(anchor='w', pady=8)
        row = ttk.Frame(f); row.pack(fill='x', pady=10)
        ttk.Button(row, text='连接并启用', command=self.connect).pack(side='left')
        ttk.Button(row, text='断开', command=self.disconnect).pack(side='left', padx=10)
        row = ttk.Frame(f); row.pack(fill='x', pady=3)
        ttk.Button(row, text='电脑文字 → 手机', command=self.copy_to_phone).pack(side='left')
        ttk.Label(f, textvariable=self.status).pack(anchor='w')
        ttk.Radiobutton(f, text='启用快捷键切屏', variable=self.switch_mode, value='hotkey',
                        command=lambda: self.apply_edge_switch(False)).pack(anchor='w', pady=(10, 2))
        self.hotkey_vars = {}; self.hotkey_controls = []
        for target, label in (('phone', '进入手机'), ('pc', '返回电脑')):
            row = ttk.Frame(f); row.pack(fill='x', pady=2)
            ttk.Label(row, text=label, width=12).pack(side='left')
            modifiers = tk.StringVar(value=MODIFIERS[self.hotkeys[target]['modifiers']])
            key = tk.StringVar(value=KEYS[self.hotkeys[target]['key']])
            modifier_box = ttk.Combobox(row, textvariable=modifiers, values=list(MODIFIERS.values()), state='readonly', width=20)
            modifier_box.pack(side='left', padx=(0, 8)); self.hotkey_controls.append((modifier_box, 'readonly'))
            key_box = ttk.Combobox(row, textvariable=key, values=list(KEYS.values()), state='readonly', width=12)
            key_box.pack(side='left'); self.hotkey_controls.append((key_box, 'readonly'))
            self.hotkey_vars[target] = (modifiers, key)
        row = ttk.Frame(f); row.pack(fill='x', pady=(4, 0))
        save = ttk.Button(row, text='保存快捷键', command=self.apply_tk_hotkeys); save.pack(side='left')
        reset = ttk.Button(row, text='恢复默认', command=lambda: self.apply_hotkeys(default_hotkeys())); reset.pack(side='left', padx=8)
        self.hotkey_controls.extend(((save, 'normal'), (reset, 'normal')))
        self.sync_tk_switch_mode()
        ttk.Label(f, text='可单独使用 F1～F12 或小键盘；所选按键在连接期间会被占用。').pack(anchor='w', pady=(4, 0))
        ttk.Label(f, text='手机快捷键：Enter 确定/发送   |   Esc / 鼠标右键 返回' + NL + 'F1 主页   |   F2 最近任务   |   F3 通知栏   |   F4 电源键' + NL + 'F5/F6 音量减/加   |   F7/F8 亮度减/加   |   F9 手机框选截图' + NL + 'Shift + 左键拖动：模拟手指滑动   |   Ctrl + Alt + Esc 紧急返回电脑').pack(anchor='w', pady=12)
        self.mouse_cb = HOOK(self.mouse); self.key_cb = HOOK(self.keyboard)
        module = c.windll.kernel32.GetModuleHandleW(None)
        self.module = module; self.mouse_hook = None; self.key_hook = None; self.phone_mouse_buttons = set()
        root.protocol('WM_DELETE_WINDOW', self.close); root.after(20, self.poll_ui); root.after(20, self.poll_edge); root.after(100, self.poll_sender); root.after(50, self.refresh)
        root.after(50, self.setup_raw_input)
    def setup_raw_input(self):
        self.raw_hwnd = u.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        self.raw_proc = WNDPROC(self.raw_window_proc)
        self.raw_old_proc = u.SetWindowLongPtrW(self.raw_hwnd, -4, c.cast(self.raw_proc, c.c_void_p).value)
        if not self.raw_old_proc: return
        device = RawDevice(1, 2, 0x100, self.raw_hwnd)
        self.raw_ready = bool(u.RegisterRawInputDevices(c.byref(device), 1, c.sizeof(device)))
    def raw_window_proc(self, hwnd, msg, wp, lp):
        if msg == 0x00ff and self.active:
            try: self.read_raw_mouse(lp)
            except Exception:
                self.leave()
                self.status.set('鼠标输入异常，已返回电脑')
        return u.CallWindowProcW(self.raw_old_proc, hwnd, msg, wp, lp)
    def read_raw_mouse(self, lp):
        if self.active:
            size = w.UINT(0)
            if u.GetRawInputData(lp, 0x10000003, None, c.byref(size), c.sizeof(RawHeader)) == 0 and size.value >= c.sizeof(RawHeader) + c.sizeof(RawMouse):
                data = c.create_string_buffer(size.value)
                if u.GetRawInputData(lp, 0x10000003, data, c.byref(size), c.sizeof(RawHeader)) == size.value:
                    header = RawHeader.from_buffer_copy(data)
                    if header.type == 0:
                        mouse = RawMouse.from_buffer_copy(data, c.sizeof(RawHeader))
                        if not mouse.flags & 1 and (mouse.x or mouse.y): self.raw_move(mouse.x, mouse.y)
    def post_ui(self, callback):
        self.ui_queue.put(callback)
    def poll_ui(self):
        for _ in range(32):
            try: callback = self.ui_queue.get_nowait()
            except queue.Empty: break
            try: callback()
            except Exception as error:
                self.status.set('操作失败：' + str(error))
        if not self.closing: self.root.after(20, self.poll_ui)
    def poll_sender(self):
        if self.active and self.sender_pending_since is not None and time.monotonic() - self.sender_pending_since > 1.2:
            self.release_stalled_input('手机输入通道无响应，已断开并返回电脑')
        elif self.active and self.last_raw_move_at is not None and time.monotonic() - self.last_raw_move_at < 1.5 and time.monotonic() - self.sender_progress_at > 2.5:
            self.release_stalled_input('手机鼠标停止响应，已断开并返回电脑')
        if not self.closing: self.root.after(100, self.poll_sender)
    def release_stalled_input(self, message):
        self.active = False
        self.remove_hooks()
        self.input_cooldown_until = time.monotonic() + 5
        self.disconnect(keep_hid=False)
        self.status.set(message)
    def poll_edge(self):
        if self.running and not self.active and self.edge_switch_enabled and not self.hotkey_capture:
            point = w.POINT()
            if u.GetCursorPos(c.byref(point)):
                px, py = point.x, point.y
                if self.last:
                    lx, ly = self.last
                    side = self.pc_edge
                    if time.monotonic() >= self.input_cooldown_until and (side == 'left' and px <= 0 and px < lx or side == 'right' and px >= self.width - 1 and px > lx or side == 'top' and py <= 0 and py < ly or side == 'bottom' and py >= self.height - 1 and py > ly):
                        self.enter(px, py)
                self.last = (px, py)
        elif not self.active:
            self.last = None
        if not self.closing: self.root.after(12, self.poll_edge)
    def adb(self, *args):
        bundled = os.path.join(getattr(sys, '_MEIPASS', ''), 'adb.exe')
        adb = bundled if os.path.isfile(bundled) else 'adb'
        return subprocess.run([adb, *args], capture_output=True, text=True, timeout=8, creationflags=0x08000000)
    def validate_address(self, address):
        import ipaddress
        try:
            host, port = address.strip().rsplit(':', 1)
            ipaddress.IPv4Address(host)
            if not port.isdecimal() or not 1 <= int(port) <= 65535: raise ValueError()
            return host + ':' + str(int(port))
        except ValueError:
            raise ValueError('请输入手机无线调试显示的 IPv4 地址和端口，例如 192.168.1.10:37123')
    def connect_wifi(self):
        try: address = self.validate_address(self.wifi_address.get())
        except ValueError as e: messagebox.showerror('地址无效', str(e)); return
        self.status.set('正在连接 ' + address + '…')
        def work():
            try:
                result = self.adb('connect', address)
                output = (result.stdout + result.stderr).strip()
                lines = self.adb('devices').stdout.splitlines()[1:]
                devices = [p[0] for line in lines if len(p := line.split()) > 1 and p[1] == 'device' and not p[0].startswith('adb-')]
                self.post_ui(lambda: self.wifi_connected(address, devices, output))
            except Exception as e:
                message = str(e); self.post_ui(lambda: self.status.set('无线连接失败：' + message))
        threading.Thread(target=work, daemon=True).start()
    def wifi_connected(self, address, devices, output):
        self.devices['values'] = devices
        if address in devices:
            self.device.set(address); self.status.set('无线 ADB 已连接，请点击“连接并启用”')
        else: self.status.set('无线连接失败：' + output)
        if getattr(self, 'bridge_mode', False): self.emit_bridge({'type': 'devices', 'devices': devices, 'selected': self.device.get()})
    def pair_wifi(self):
        try: address = self.validate_address(self.pair_address.get())
        except ValueError as e: messagebox.showerror('地址无效', str(e)); return
        code = self.pair_code.get().strip()
        if len(code) != 6 or not code.isascii() or not code.isdecimal():
            messagebox.showerror('配对码无效', '请输入手机显示的 6 位配对码。'); return
        self.status.set('正在配对手机…')
        def work():
            try:
                result = self.adb('pair', address, code)
                output = (result.stdout + result.stderr).strip()
                self.post_ui(lambda: self.pair_done(output, result.returncode))
            except Exception as e:
                message = str(e); self.post_ui(lambda: self.status.set('配对失败：' + message))
        threading.Thread(target=work, daemon=True).start()
    def pair_done(self, output, returncode):
        self.pair_code.set('')
        if returncode == 0 and 'Successfully paired' in output:
            self.status.set('配对成功，请输入无线调试主页面的连接地址')
        else: self.status.set('配对失败：' + output)
    def choose_color(self):
        _, color = colorchooser.askcolor(color=self.cursor_color, parent=self.root, title='选择手机指针颜色')
        if color:
            self.cursor_color = color
            self.color_preview.configure(background=color)
            self.send_style()
    def send_style(self):
        self.send({'type': 'style', 'size': self.cursor_size.get(), 'color': self.cursor_color})
    def copy_to_phone(self):
        if not self.clone_port and (not self.clipboard_bridge or self.clipboard_bridge.closed):
            self.status.set('手机剪贴板通道未连接'); return
        try: value = self.root.clipboard_get() if not getattr(self, 'bridge_mode', False) else self.read_windows_clipboard()
        except tk.TclError: value = ''
        if not value:
            self.status.set('电脑剪贴板没有文字'); return
        generation = self.generation
        def work():
            try:
                if self.clone_port:
                    self.clone_request({'type': 'clipboard_set', 'value': value})
                    message = '文字已送到分身 App，请在 App 中点击放入手机剪贴板'
                else:
                    self.clipboard_bridge.set_clipboard(value)
                    message = '文字已送到手机剪贴板'
            except (OSError, ValueError, TimeoutError) as error:
                message = '发送文字失败：' + str(error)
            self.post_ui(lambda: self.status.set(message) if generation == self.generation else None)
        threading.Thread(target=work, daemon=True).start()
    @staticmethod
    def read_windows_clipboard():
        win32clipboard.OpenClipboard()
        try: return win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
        finally: win32clipboard.CloseClipboard()
    def clone_request(self, command):
        if not self.clone_port: raise OSError('分身文字通道未连接')
        with self.clone_socket_lock:
            try:
                if self.clone_socket is None:
                    self.clone_socket = socket.create_connection(('127.0.0.1', self.clone_port), timeout=1)
                    self.clone_socket.settimeout(1)
                self.clone_socket.sendall((json.dumps(command, ensure_ascii=False) + NL).encode('utf-8'))
                line = bytearray()
                while not line.endswith(bytes([10])):
                    chunk = self.clone_socket.recv(4096)
                    if not chunk or len(line) + len(chunk) > 1000000: raise ConnectionError('分身文字响应无效')
                    line.extend(chunk)
                response = json.loads(line.decode('utf-8'))
                if response.get('type') == 'error': raise RuntimeError(response.get('message', '分身文字操作失败'))
                return response if command['type'] == 'clipboard_peek' else response.get('value', '')
            except Exception:
                if self.clone_socket:
                    self.clone_socket.close()
                    self.clone_socket = None
                raise
    def copy_from_phone(self):
        if not self.overlay:
            self.status.set('剪贴板同步需要手机端悬浮服务，请在手机 App 中开启悬浮指针'); return
        self.send({'type': 'clipboard_get'})
    def refresh(self):
        self.status.set('正在查找设备…')
        def work():
          try:
            lines = self.adb('devices').stdout.splitlines()[1:]
            devices = [p[0] for line in lines if len(p := line.split()) > 1 and p[1] == 'device' and not p[0].startswith('adb-')]
            self.post_ui(lambda: self.refresh_done(devices))
          except Exception as e:
            message = str(e)
            self.post_ui(lambda: self.status.set('ADB 不可用：' + message))
        threading.Thread(target=work, daemon=True).start()
    def refresh_done(self, devices):
        previous = self.device.get()
        self.devices['values'] = devices; self.device.set(previous if previous in devices else devices[0] if devices else '')
        self.status.set('请选择设备并连接' if devices else '未发现 ADB 设备，请检查连接与调试授权')
        if getattr(self, 'bridge_mode', False): self.emit_bridge({'type': 'devices', 'devices': devices, 'selected': self.device.get()})
    def bridge_get_state(self):
        if getattr(self, 'bridge_mode', False):
            self.emit_bridge({'type': 'state', 'pc_edge': self.pc_edge, 'phone_edge': self.phone_edge,
                              'speed': self.speed_value, 'image_navigation': self.image_navigation_enabled,
                              'edge_switch': self.edge_switch_enabled, 'running': self.running, 'device': self.device.get()})
    def sync_tk_switch_mode(self):
        self.edge_switch.set(self.edge_switch_enabled)
        self.switch_mode.set('edge' if self.edge_switch_enabled else 'hotkey')
        for option in self.edge_options: option.configure(state='readonly' if self.edge_switch_enabled else 'disabled')
        for control, state in self.hotkey_controls: control.configure(state='disabled' if self.edge_switch_enabled else state)
    def apply_edge_switch(self, enabled):
        try: save_edge_switch(enabled)
        except (OSError, ValueError) as error:
            message = '保存切屏模式失败：' + str(error)
            self.sync_tk_switch_mode()
            self.status.set(message)
            if getattr(self, 'bridge_mode', False):
                self.emit_bridge({'type': 'edge_switch', 'enabled': self.edge_switch_enabled, 'error': message})
            return False
        if enabled != self.edge_switch_enabled:
            self.edge_revision += 1
            self.edge_switch_enabled = enabled
            self.exit_probe = False; self.edge_failures = 0; self.last = None
        if enabled and self.hotkey_capture:
            self.hotkey_capture = False
            if getattr(self, 'bridge_mode', False): self.emit_bridge({'type': 'hotkey_capture_cancelled'})
        self.sync_tk_switch_mode()
        self.status.set('已启用边缘切屏，快捷键切屏已关闭' if enabled else '已启用快捷键切屏，边缘切屏已关闭')
        if getattr(self, 'bridge_mode', False):
            self.emit_bridge({'type': 'edge_switch', 'enabled': enabled})
        return True
    def set_hotkey_capture(self, enabled, token):
        if type(enabled) is not bool: raise ValueError('快捷键录入状态无效')
        error = ('请先启用快捷键切屏' if enabled and self.edge_switch_enabled else
                 '请先将鼠标切回电脑再设置快捷键' if enabled and self.active else None)
        self.hotkey_capture = enabled and not error
        self.last = None
        if getattr(self, 'bridge_mode', False):
            self.emit_bridge({'type': 'hotkey_capture', 'enabled': self.hotkey_capture, 'token': token, 'error': error})
    def emit_hotkeys(self):
        if getattr(self, 'bridge_mode', False):
            self.emit_bridge({'type': 'hotkeys', 'phone': self.hotkeys['phone'], 'pc': self.hotkeys['pc'],
                              'phone_label': format_hotkey(self.hotkeys['phone']), 'pc_label': format_hotkey(self.hotkeys['pc']),
                              'keys': [{'value': value, 'label': label} for value, label in KEYS.items()],
                              'modifiers': [{'value': value, 'label': label} for value, label in MODIFIERS.items()]})
    def apply_tk_hotkeys(self):
        try:
            value = {target: {'key': next(code for code, name in KEYS.items() if name == key.get()),
                              'modifiers': next(code for code, name in MODIFIERS.items() if name == modifiers.get())}
                     for target, (modifiers, key) in self.hotkey_vars.items()}
        except StopIteration:
            self.status.set('请选择有效的快捷键'); return
        self.apply_hotkeys(value)
    def apply_hotkeys(self, value):
        try: updated = save_hotkeys(value)
        except (OSError, ValueError) as error:
            message = '保存快捷键失败：' + str(error)
            self.status.set(message)
            if getattr(self, 'bridge_mode', False): self.emit_bridge({'type': 'hotkey_error', 'message': message})
            return False
        self.hotkeys = updated
        for target, (modifiers, key) in self.hotkey_vars.items():
            modifiers.set(MODIFIERS[updated[target]['modifiers']]); key.set(KEYS[updated[target]['key']])
        self.status.set('快捷键已保存，立即生效')
        self.emit_hotkeys()
        return True
    def bridge_connect(self):
        if getattr(self, 'bridge_mode', False) and not self.device.get():
            self.status.set('请先选择 ADB 设备并授权调试')
            return
        self.connect()
    def connect(self):
        if self.running or self.connecting: return
        if not self.device.get(): messagebox.showerror('连接失败', '请先连接并授权 Android ADB 调试。'); return
        self.connecting = True; self.generation += 1
        generation, serial = self.generation, self.device.get()
        self.status.set('正在连接手机…')
        threading.Thread(target=self.connect_worker, args=(serial, generation), daemon=True).start()
    def connect_worker(self, serial, generation):
        hid = None; overlay = None; port = None
        try:
            import re
            result = self.adb('-s', serial, 'shell', 'wm', 'size')
            matches = re.findall(r'([0-9]+)x([0-9]+)', result.stdout)
            if not matches: raise RuntimeError('无法读取手机屏幕尺寸')
            width, height = map(int, matches[-1])
            brightness_result = self.adb('-s', serial, 'shell', 'settings', 'get', 'system', 'screen_brightness')
            try: brightness = max(6, min(4095, int(brightness_result.stdout.strip())))
            except ValueError: brightness = None
            bundled = os.path.join(getattr(sys, '_MEIPASS', ''), 'adb.exe')
            hid = self.hid_session.acquire(bundled if os.path.isfile(bundled) else 'adb', serial)
            if generation != self.generation or self.closing:
                hid.close(); return
            self.post_ui(lambda: self.connected(generation, serial, width, height, hid, overlay, port, brightness))
        except Exception as e:
            if hid: hid.close()
            if overlay: overlay.close()
            if port:
                try: self.adb('-s', serial, 'forward', '--remove', 'tcp:' + str(port))
                except Exception: pass
            error = str(e)
            self.post_ui(lambda: self.connection_failed(generation, error))
    def connected(self, generation, serial, width, height, hid, overlay, port, brightness):
        if generation != self.generation:
            if overlay: overlay.close()
            threading.Thread(target=hid.close, daemon=True).start(); return
        self.connecting = False; self.serial = serial; self.pw, self.ph = width, height; self.hid = hid
        self.phone_position = None
        self.overlay = overlay; self.port = port
        self.brightness_value = brightness
        self.running = True; self.out = CommandQueue()
        self.actions = queue.Queue()
        stop_actions = threading.Event(); self.stop_actions = stop_actions
        threading.Thread(target=self.action_worker, args=(serial, self.actions, stop_actions), daemon=True).start()
        self.sender_thread = threading.Thread(target=self.sender, args=(hid, self.out, generation), daemon=True)
        self.sender_thread.start()
        if not self.install_keyboard_hook():
            self.disconnect(keep_hid=False)
            self.status.set('键盘监听失败，请重新连接')
            return
        threading.Thread(target=self.start_clipboard_bridge, args=(hid.adb, serial, generation), daemon=True).start()
        if self.clone_bridge_enabled:
            threading.Thread(target=self.start_clone_bridge, args=(hid.adb, serial, generation), daemon=True).start()
        method = '移动鼠标到电脑边缘' if self.edge_switch_enabled else '按 ' + format_hotkey(self.hotkeys['phone'])
        self.status.set('已连接，' + method + ' 进入手机')
        if getattr(self, 'bridge_mode', False): self.emit_bridge({'type': 'connection', 'connected': True, 'serial': serial})
    def start_video_frames(self, adb, serial, generation):
        video = VideoFrames(adb, serial)
        try:
            video.start()
            self.post_ui(lambda: self.video_started(video, generation))
        except Exception:
            video.close()
    def video_started(self, video, generation):
        if generation != self.generation or not self.running:
            threading.Thread(target=video.close, daemon=True).start(); return
        self.video_frames = video
    def start_clipboard_bridge(self, adb, serial, generation):
        def received(value):
            self.post_ui(lambda: self.set_pc_clipboard(value) if generation == self.generation and self.running else None)
        def failed(error):
            self.post_ui(lambda: self.status.set('手机剪贴板同步已断开：' + error) if generation == self.generation and self.running else None)
        bridge = ClipboardBridge(adb, serial, received, failed)
        try:
            bridge.start()
            self.post_ui(lambda: self.clipboard_started(bridge, generation))
        except Exception as error:
            failed(str(error))
    def clipboard_started(self, bridge, generation):
        if generation != self.generation or not self.running:
            threading.Thread(target=bridge.close, daemon=True).start(); return
        self.clipboard_bridge = bridge
        self.status.set('键鼠通道已连接；主系统支持文字自动同步，系统分身不保证支持')
    def start_clone_bridge(self, adb, serial, generation):
        port = None
        try:
            result = subprocess.run([adb, '-s', serial, 'shell', 'am', 'get-current-user'], capture_output=True, text=True, timeout=5, creationflags=0x08000000)
            user = int(result.stdout.strip()) if result.returncode == 0 else 0
            if user == 0: return
            started = subprocess.run([adb, '-s', serial, 'shell', 'am', 'start-foreground-service', '--user', str(user), '-n', 'com.phonebridge/.CursorService'], capture_output=True, text=True, timeout=7, creationflags=0x08000000)
            if started.returncode or 'Error:' in started.stdout: raise RuntimeError('无法启动分身手机服务')
            forwarded = subprocess.run([adb, '-s', serial, 'forward', 'tcp:0', 'tcp:27184'], capture_output=True, text=True, timeout=6, creationflags=0x08000000)
            if forwarded.returncode: raise RuntimeError('无法转发分身文字端口')
            port = int(forwarded.stdout.strip())
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=0.6): break
                except OSError: time.sleep(0.15)
            else: raise TimeoutError('分身手机服务未响应')
            self.post_ui(lambda: self.clone_started(port, user, generation))
        except Exception as error:
            if port:
                try: subprocess.run([adb, '-s', serial, 'forward', '--remove', 'tcp:' + str(port)], capture_output=True, timeout=3, creationflags=0x08000000)
                except OSError: pass
            message = str(error)
            self.post_ui(lambda: self.status.set('分身文字通道不可用：' + message) if generation == self.generation else None)
    def clone_started(self, port, user, generation):
        if generation != self.generation or not self.running: return
        self.clone_port = port
        self.clone_socket = None
        self.clone_last_text = ''
        self.clone_adb = self.hid.adb if self.hid else 'adb'
        self.clone_user = user
        threading.Thread(target=self.poll_clone_clipboard, args=(generation,), daemon=True).start()
    def restart_clone_service(self, generation):
        if generation != self.generation or not self.running or not self.serial: return
        try:
            adb = self.clone_adb or 'adb'
            subprocess.run([adb, '-s', self.serial, 'shell', 'am', 'start-foreground-service', '--user', str(self.clone_user), '-n', 'com.phonebridge/.CursorService'], capture_output=True, timeout=4, creationflags=0x08000000)
        except (OSError, subprocess.TimeoutExpired): pass
    def poll_clone_clipboard(self, generation):
        retry_at = 0
        failures = 0
        while generation == self.generation and self.running and self.clone_port:
            if self.active:
                time.sleep(0.5)
                continue
            try:
                response = self.clone_request({'type': 'clipboard_peek'})
                value = response.get('value', '')
                failures = 0
                if value:
                    # Do not remove the phone copy before Windows accepts it.
                    delivered = threading.Event()
                    succeeded = []
                    def deliver(value=value, delivered=delivered, succeeded=succeeded):
                        try:
                            if generation == self.generation and self.running:
                                self.set_pc_clipboard(value)
                                succeeded.append(True)
                        finally: delivered.set()
                    self.post_ui(deliver)
                    if delivered.wait(2) and succeeded and generation == self.generation:
                        self.clone_request({'type': 'clipboard_ack', 'id': response.get('id', '')})
            except (OSError, ValueError, ConnectionError):
                failures += 1
                if failures >= 3:
                    self.post_ui(lambda: self.status.set('分身文字中转无响应，已停止重试；键鼠控制仍可使用') if generation == self.generation else None)
                    return
            time.sleep(0.7 if failures == 0 else min(5, failures))
    def connection_failed(self, generation, error):
        if generation != self.generation: return
        self.connecting = False; self.status.set('连接失败')
        if not getattr(self, 'bridge_mode', False): messagebox.showerror('连接失败', '请检查 USB 调试连接及手机虚拟 HID 支持。' + NL + error)
    def sender(self, hid, out, generation):
        touch_pressed = False
        touch_x = touch_y = 0
        touch_bridge = None
        try:
            while True:
                item = out.get()
                if item is None: break
                kind = item['type']
                if kind == 'move' and self.active and time.monotonic() - item.get('queued_at', time.monotonic()) > 0.8:
                    self.post_ui(lambda: self.lost(generation))
                    break
                if kind in ('enter', 'move', 'down', 'up', 'key', 'scroll'):
                    self.sender_pending_since = time.monotonic()
                    self.sender_pending_kind = kind
                if kind == 'image_navigation':
                    self.run_image_navigation(item, generation, touch_pressed or bool(hid.buttons))
                elif kind == 'move':
                    if touch_pressed:
                        touch_x = max(0, min(self.pw - 1, touch_x + item['dx']))
                        touch_y = max(0, min(self.ph - 1, touch_y + item['dy']))
                        touch_bridge.touch(2, touch_x, touch_y, self.pw, self.ph)
                    else: hid.move_delta(item['dx'], item['dy'])
                elif kind == 'touch_down':
                    touch_bridge = self.clipboard_bridge
                    if not touch_bridge or touch_bridge.closed:
                        self.post_ui(lambda: self.status.set('触摸滑动通道未连接，请重新连接手机'))
                        continue
                    point = hid.cursor_position() or (item['x'], item['y'])
                    touch_x, touch_y = point
                    touch_bridge.touch(0, touch_x, touch_y, self.pw, self.ph)
                    touch_pressed = True
                elif kind == 'touch_up':
                    if touch_pressed: touch_bridge.touch(1, touch_x, touch_y, self.pw, self.ph)
                    touch_pressed = False
                elif kind == 'edge_probe':
                    if self.edge_switch_enabled and item['revision'] == self.edge_revision:
                        threading.Thread(target=self.query_edge_position, args=(hid, generation, item['entry'], item['revision']), daemon=True).start()
                elif kind == 'enter':
                    hid.enter(item['x'], item['y'], self.pw, self.ph)
                elif kind == 'down': hid.button(1)
                elif kind == 'up': hid.button(0)
                elif kind == 'touch_swipe':
                    start_x, start_y = item['start']
                    end_x, end_y = item['end']
                    self.actions.put_nowait({'type': 'touch_swipe', 'start': (start_x, start_y), 'end': (end_x, end_y)})
                elif kind == 'back': self.actions.put_nowait({'type': 'android', 'code': 4})
                elif kind == 'scroll': hid.mouse(hid.x, hid.y, self.pw, self.ph, wheel=1 if item['delta'] > 0 else -1)
                elif kind == 'key': hid.keyboard(item['vk'], item['down'])
                elif kind == 'paste':
                    try:
                        value = self.read_windows_clipboard()
                        if not value: raise ValueError('电脑剪贴板没有文字')
                        if self.clone_port:
                            self.clone_request({'type': 'clipboard_set', 'value': value})
                            self.post_ui(lambda: self.status.set('电脑文字已送到分身 App，请在 App 中点击放入手机剪贴板'))
                        else:
                            bridge = self.clipboard_bridge
                            if not bridge or bridge.closed: raise OSError('手机剪贴板通道未连接')
                            bridge.set_clipboard(value, wait=True, paste=True)
                    except Exception as error:
                        message = str(error)
                        self.post_ui(lambda message=message: self.status.set('同步粘贴失败：' + message))
                elif kind == 'confirm':
                    hid.keyboard(0x0d, True)
                    hid.keyboard(0x0d, False)
                elif kind == 'focus' and self.overlay:
                    try: self.overlay.sendall((json.dumps(item) + NL).encode())
                    except OSError: self.overlay = None
                elif kind in ('clipboard_set', 'clipboard_get') and self.overlay:
                    try:
                        self.overlay.sendall((json.dumps(item, ensure_ascii=False) + NL).encode('utf-8'))
                        if kind == 'clipboard_get':
                            self.overlay.settimeout(2)
                            line = bytearray()
                            while not line.endswith(bytes([10])):
                                chunk = self.overlay.recv(4096)
                                if not chunk or len(line) + len(chunk) > 1000000: raise ConnectionError('手机剪贴板响应无效')
                                line.extend(chunk)
                            value = json.loads(line.decode('utf-8')).get('value', '')
                            self.post_ui(lambda: self.set_pc_clipboard(value))
                    except Exception as error:
                        message = str(error)
                        self.post_ui(lambda: self.status.set('剪贴板同步失败：' + message))
                    finally:
                        if self.overlay: self.overlay.settimeout(None)
                elif kind in ('android', 'notifications', 'brightness', 'crop'): self.actions.put_nowait(item)
                elif kind == 'hide':
                    if touch_pressed:
                        touch_bridge.touch(3, touch_x, touch_y, self.pw, self.ph)
                        touch_pressed = False
                    hid.button(0)
                    hid.modifiers = 0; hid.keys.clear(); hid.keyboard(0, False)
                    if self.overlay:
                        try: self.overlay.sendall((json.dumps({'type': 'hide'}) + NL).encode())
                        except OSError: self.overlay = None
                if kind in ('enter', 'move', 'down', 'up', 'key', 'scroll'):
                    self.sender_pending_since = None
                    self.sender_pending_kind = None
                    self.sender_progress_at = time.monotonic()
        except (OSError, ValueError):
            self.post_ui(lambda: self.lost(generation))
        finally:
            self.sender_pending_since = None
            self.sender_pending_kind = None
            if touch_pressed:
                try: touch_bridge.touch(3, touch_x, touch_y, self.pw, self.ph)
                except (OSError, ValueError): pass
    def change_image_navigation(self):
        self.image_navigation_enabled = self.image_navigation.get()
        if not self.image_navigation_enabled: self.cancel_image_navigation()
    def cancel_image_navigation(self):
        if self.image_navigation_pending is not None:
            self.image_navigation_pending.set()
    def request_image_navigation(self, vk):
        if not self.active or not self.running or not self.image_navigation_enabled: return
        if self.capture_token is not None or self.drag_start is not None: return
        if self.image_navigation_pending is not None: return
        bridge = self.clipboard_bridge
        if not bridge or bridge.closed:
            self.status.set('切图通道未连接，请稍后重试或重新连接手机'); return
        token = threading.Event()
        self.image_navigation_pending = token
        self.send({'type': 'image_navigation', 'direction': -1 if vk == 0x25 else 1,
                   'token': token, 'generation': self.generation, 'entry': self.entry_id})
    def run_image_navigation(self, item, generation, pointer_pressed):
        token = item['token']
        try:
            if token.is_set() or generation != self.generation or item['generation'] != generation: return
            if not self.running or not self.active or item['entry'] != self.entry_id: return
            if pointer_pressed or self.drag_start is not None or self.capture_token is not None: return
            if not self.image_navigation_enabled: return
            bridge = self.clipboard_bridge
            if not bridge or bridge.closed: return
            bridge.swipe_horizontal(item['direction'], self.pw, self.ph, token)
        finally:
            self.post_ui(lambda token=token: self.finish_image_navigation(token))
    def finish_image_navigation(self, token):
        if self.image_navigation_pending is token: self.image_navigation_pending = None
    def action_worker(self, serial, actions, stop_actions):
        bundled = os.path.join(getattr(sys, '_MEIPASS', ''), 'adb.exe')
        adb = bundled if os.path.isfile(bundled) else 'adb'
        shell = None
        try:
            shell = subprocess.Popen([adb, '-s', serial, 'shell', '-T'], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0, creationflags=0x08000000)
            self.action_process = shell
            if stop_actions.is_set(): return
            while True:
                item = actions.get()
                if item is None: break
                if item.get('repeat_vk') is not None:
                    with self.volume_lock:
                        if self.volume_held.get(item['repeat_vk']) != item['token']: continue
                if item['type'] == 'crop':
                    threading.Thread(target=self.capture_worker, args=(serial, adb, item['capture_token'], item['generation']), daemon=True).start()
                    continue
                if item['type'] == 'touch_swipe':
                    x1, y1 = item['start']; x2, y2 = item['end']
                    shell.stdin.write((f'input touchscreen swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} 220' + NL).encode())
                    continue
                if item['type'] == 'android': command = 'input keyevent ' + str(item['code'])
                elif item['type'] == 'brightness': command = 'settings put system screen_brightness_mode 0; settings put system screen_brightness ' + str(item['value'])
                else: command = 'cmd statusbar expand-notifications'
                shell.stdin.write((command + NL).encode())
        except (OSError, ValueError): pass
        finally:
            if shell and shell.poll() is None:
                try: shell.terminate()
                except OSError: pass
    def capture_worker(self, serial, adb, token, generation):
        try:
            if generation != self.generation or not self.running: return
            self.capture_region(serial, adb)
        finally:
            with self.capture_lock:
                if self.capture_token is token:
                    self.capture_token = None
                    self.capture_finished_at = time.monotonic()
    def capture_region(self, serial, adb):
        try:
            self.post_ui(lambda: self.status.set('正在准备区域截图，请稍候…'))
            capture_start = time.perf_counter()
            capture = subprocess.run([adb, '-s', serial, 'exec-out', 'screencap', '-p'], capture_output=True, timeout=15, creationflags=0x08000000)
            if capture.returncode: raise RuntimeError(capture.stderr.decode(errors='replace').strip() or '截图失败')
            payload = capture.stdout
            with Image.open(io.BytesIO(payload)) as image:
                if image.format != 'PNG': raise RuntimeError('手机未返回 PNG 截图')
                image.load()
            capture_elapsed = time.perf_counter() - capture_start
            import secrets
            device_port = 30000 + secrets.randbelow(25000)
            launch = subprocess.run([adb, '-s', serial, 'shell', 'am', 'start', '--user', 'current', '--activity-no-animation', '--activity-clear-task', '-n', 'com.phonebridge/.CropActivity', '--ei', 'port', str(device_port)], capture_output=True, text=True, timeout=8, creationflags=0x08000000)
            if launch.returncode or 'Error' in launch.stdout: raise RuntimeError((launch.stdout + launch.stderr).strip())
            forward = subprocess.run([adb, '-s', serial, 'forward', 'tcp:0', 'tcp:' + str(device_port)], capture_output=True, text=True, timeout=8, creationflags=0x08000000)
            if forward.returncode: raise RuntimeError(forward.stderr.strip() or '无法连接截图界面')
            port = int(forward.stdout.strip())
            try:
                deadline = time.monotonic() + 5
                acknowledged = False
                while True:
                    try:
                        with socket.create_connection(('127.0.0.1', port), timeout=2) as connection:
                            connection.settimeout(15)
                            connection.sendall(struct.pack('>I', len(payload)) + payload)
                            if self.read_socket(connection, 1) != bytes([1]): raise ConnectionError('手机未确认收到截图')
                            total_elapsed = time.perf_counter() - capture_start
                            acknowledged = True
                            self.post_ui(lambda: self.status.set(f'区域截图已就绪（抓图 {capture_elapsed:.1f}s，总计 {total_elapsed:.1f}s）；拖动框选，Esc 取消'))
                            connection.settimeout(300)
                            if self.read_socket(connection, 1) == bytes([1]):
                                bounds = struct.unpack('>iiii', self.read_socket(connection, 16))
                                with Image.open(io.BytesIO(payload)) as source:
                                    left, top, right, bottom = bounds
                                    if not (0 <= left < right <= source.width and 0 <= top < bottom <= source.height):
                                        raise ValueError('手机返回的截图区域无效')
                                    with source.crop(bounds).convert('RGB') as cropped:
                                        output = io.BytesIO(); cropped.save(output, 'BMP')
                                        dib = output.getvalue()[14:]
                                self.post_ui(lambda dib=dib: self.set_image_clipboard(dib))
                        break
                    except OSError:
                        if acknowledged or time.monotonic() >= deadline: raise
                        time.sleep(0.15)
            finally:
                subprocess.run([adb, '-s', serial, 'forward', '--remove', 'tcp:' + str(port)], capture_output=True, timeout=8, creationflags=0x08000000)
        except Exception as error:
            message = str(error)
            self.post_ui(lambda: self.status.set('区域截图失败：' + message))
    @staticmethod
    def read_socket(connection, length):
        data = bytearray()
        while len(data) < length:
            chunk = connection.recv(length - len(data))
            if not chunk: raise ConnectionError('截图连接已断开')
            data.extend(chunk)
        return bytes(data)
    def set_image_clipboard(self, dib):
        try:
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32clipboard.CF_DIB, dib)
            finally: win32clipboard.CloseClipboard()
            self.status.set('截图已复制到电脑剪贴板，可按 Ctrl+V 粘贴')
        except Exception as error:
            self.status.set('电脑剪贴板写入失败：' + str(error))
    def send(self, item):
        if self.running:
            if item.get('type') in ('down', 'touch_down', 'back', 'android', 'notifications', 'crop'):
                self.cancel_image_navigation()
            if item.get('type') == 'crop':
                with self.capture_lock:
                    if self.capture_token is not None or time.monotonic() - self.capture_finished_at < 0.5: return
                    self.capture_token = object()
                    item = dict(item, capture_token=self.capture_token, generation=self.generation)
            try: self.out.put_nowait(item)
            except queue.Full: self.post_ui(lambda: self.lost(self.generation))
    def lost(self, generation=None):
        if generation is not None and generation != self.generation: return
        self.disconnect(keep_hid=False); self.status.set('连接中断，控制已返回电脑')
    def set_pc_clipboard(self, value):
        if not value:
            self.status.set('手机剪贴板没有可读取的文字'); return
        if getattr(self, 'bridge_mode', False):
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32clipboard.CF_UNICODETEXT, value)
            finally: win32clipboard.CloseClipboard()
            if self.phone_copy_sequence is not None:
                self.phone_copy_sequence = u.GetClipboardSequenceNumber()
            self.status.set('已复制手机文字到电脑')
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self.root.update()
        self.status.set('已复制手机准备的文字到电脑')
    def disconnect(self, keep_hid=True):
        self.generation += 1; self.connecting = False
        self.sender_pending_since = None
        self.sender_pending_kind = None
        self.cancel_image_navigation()
        self.image_navigation_pending = None
        self.image_navigation_keys.clear()
        with self.capture_lock:
            self.capture_token = None
        if self.video_frames:
            video, self.video_frames = self.video_frames, None
            threading.Thread(target=video.close, daemon=True).start()
        if self.clipboard_bridge:
            bridge, self.clipboard_bridge = self.clipboard_bridge, None
            threading.Thread(target=bridge.close, daemon=True).start()
        if self.clone_port and self.serial:
            port, serial = self.clone_port, self.serial
            self.clone_port = None
            if self.clone_socket:
                self.clone_socket.close()
                self.clone_socket = None
            adb = self.clone_adb or 'adb'
            self.clone_adb = None
            self.clone_user = None
            threading.Thread(target=lambda: subprocess.run([adb, '-s', serial, 'forward', '--remove', 'tcp:' + str(port)], capture_output=True, timeout=3, creationflags=0x08000000), daemon=True).start()
        with self.volume_lock: self.volume_held.clear()
        self.leave()
        self.remove_hooks()
        if self.running:
            self.running = False
            self.stop_actions.set()
            self.actions.put_nowait(None)
            process = getattr(self, 'action_process', None)
            if process and process.poll() is None:
                try: process.terminate()
                except OSError: pass
            self.action_process = None
            try: self.out.put_nowait(None)
            except queue.Full: pass
        if self.sock:
            try: self.sock.close()
            except OSError: pass
            self.sock = None
        if self.hid:
            hid, self.hid = self.hid, None
            sender, self.sender_thread = self.sender_thread, None
            threading.Thread(target=self.hid_session.park, args=(hid, sender, keep_hid and not self.closing), daemon=True).start()
        if self.overlay:
            overlay, self.overlay = self.overlay, None
            try: overlay.close()
            except OSError: pass
        if self.serial and self.port:
            serial, port = self.serial, self.port
            def remove_forward():
                try: self.adb('-s', serial, 'forward', '--remove', 'tcp:' + str(port))
                except Exception: pass
            threading.Thread(target=remove_forward, daemon=True).start()
        self.serial = self.port = None; self.status.set('已断开')
        if getattr(self, 'bridge_mode', False): self.emit_bridge({'type': 'connection', 'connected': False})
        self.brightness_value = None
        self.shortcut_keys.clear()
    def start_volume_repeat(self, vk, code):
        token = time.monotonic_ns()
        with self.volume_lock: self.volume_held[vk] = token
        self.send({'type': 'android', 'code': code})
        threading.Thread(target=self.volume_repeat, args=(vk, code, token, self.generation), daemon=True).start()
    def change_brightness(self, direction):
        if self.brightness_value is None: return
        self.brightness_value = max(6, min(4095, self.brightness_value + direction * 205))
        self.send({'type': 'brightness', 'value': self.brightness_value})
    def start_brightness_repeat(self, vk, direction):
        token = time.monotonic_ns()
        with self.volume_lock: self.volume_held[vk] = token
        self.change_brightness(direction)
        threading.Thread(target=self.brightness_repeat, args=(vk, direction, token, self.generation), daemon=True).start()
    def brightness_repeat(self, vk, direction, token, generation):
        time.sleep(0.36)
        while generation == self.generation and self.running:
            with self.volume_lock:
                if self.volume_held.get(vk) != token: return
            if self.actions.qsize() < 2: self.change_brightness(direction)
            time.sleep(0.16)
    def volume_repeat(self, vk, code, token, generation):
        time.sleep(0.36)
        while generation == self.generation and self.running:
            with self.volume_lock:
                if self.volume_held.get(vk) != token: return
            actions = getattr(self, 'actions', None)
            if actions is not None and actions.qsize() < 2:
                actions.put_nowait({'type': 'android', 'code': code, 'repeat_vk': vk, 'token': token})
            time.sleep(0.16)
    def stop_volume_repeat(self, vk):
        with self.volume_lock: self.volume_held.pop(vk, None)
    def enter(self, px, py):
        if self.active or not self.running: return
        if not self.raw_ready:
            self.status.set('无法启用鼠标输入，未进入手机'); return
        if self.phone_mouse_buttons or any(u.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02, 0x04, 0x05, 0x06)):
            self.status.set('请先松开鼠标按键，再进入手机'); return
        self.drag_start = None
        self.touch_drag = False
        if not self.key_hook:
            self.status.set('键盘监听失败，无法进入手机'); return
        self.mouse_hook = u.SetWindowsHookExW(14, self.mouse_cb, self.module, 0)
        if not self.mouse_hook:
            self.status.set('鼠标监听失败，无法进入手机'); return
        self.image_navigation_keys.clear()
        for vk in (0x25, 0x27):
            self.keys.discard(vk)
            if u.GetAsyncKeyState(vk) & 0x8000:
                self.keys.add(vk)
                self.image_navigation_keys.add(vk)
        self.pc_return = (px, py)
        self.x, self.y = self.phone_position or (self.pw / 2, self.ph / 2)
        self.raw_x, self.raw_y = self.x, self.y
        self.entry_id += 1; self.exit_probe = False; self.entry_moved = False; self.edge_failures = 0; self.edge_probe_at = 0
        self.moving_toward_exit = False
        self.sender_pending_since = time.monotonic()
        self.sender_pending_kind = 'enter'
        self.sender_progress_at = time.monotonic()
        self.last_raw_move_at = None
        self.active = True
        self.send({'type': 'enter', 'x': self.x, 'y': self.y, 'entry': self.entry_id})
        method = '移向手机所选边缘' if self.edge_switch_enabled else format_hotkey(self.hotkeys['pc'])
        self.status.set('正在控制手机 · ' + method + ' 返回电脑')
    def switch_screen(self, target, generation, revision):
        if generation != self.generation or revision != self.edge_revision or not self.running or self.edge_switch_enabled or self.hotkey_capture: return
        if target == 'phone' and not self.active:
            if time.monotonic() < self.input_cooldown_until:
                self.status.set('输入通道正在恢复，请稍后再试'); return
            point = w.POINT()
            if u.GetCursorPos(c.byref(point)):
                self.enter(point.x, point.y)
            else:
                self.status.set('无法读取电脑鼠标位置，未进入手机')
        elif target == 'pc' and self.active:
            self.leave()
    def sync_entry_position(self, generation, entry, point):
        if generation != self.generation or entry != self.entry_id or not self.active or self.entry_moved: return
        self.x, self.y = point
        self.raw_x, self.raw_y = point
    def leave(self):
        if not self.active: return
        self.cancel_image_navigation()
        self.image_navigation_keys.clear()
        self.shortcut_keys.clear()
        self.paste_key_held = False
        with self.volume_lock: self.volume_held.clear()
        # The phone receives a release-all below; held physical keys must not
        # become new phone presses if the user switches back before releasing.
        for vk, owner in self.key_owners.items():
            if owner == 'phone': self.key_owners[vk] = 'retired'
        self.drag_start = None
        self.touch_drag = False
        self.active = False; self.send({'type': 'hide', 'x': self.x, 'y': self.y})
        if not self.phone_mouse_buttons: self.remove_mouse_hook()
        self.sender_pending_since = None
        self.sender_pending_kind = None
        self.phone_position = (self.x, self.y)
        x, y = self.pc_return or self.anchor
        self.last = (x, y)
        generation = self.generation
        self.post_ui(lambda: self.finish_leave(generation))
    def query_edge_position(self, hid, generation, entry, revision):
        point = hid.cursor_position()
        self.post_ui(lambda: self.finish_edge_probe(generation, entry, revision, point))
    def finish_edge_probe(self, generation, entry, revision, point):
        if generation != self.generation or entry != self.entry_id or revision != self.edge_revision or not self.edge_switch_enabled or not self.active: return
        self.exit_probe = False
        if not self.moving_toward_exit or self.drag_start is not None: return
        if point is None:
            self.edge_failures += 1
            if self.edge_failures >= 3 and self.drag_start is None:
                self.leave()
            return
        self.edge_failures = 0
        x, y = point; side = self.phone_edge
        at_edge = (side == 'left' and x <= 8 or side == 'right' and x >= self.pw - 9
                   or side == 'top' and y <= 8 or side == 'bottom' and y >= self.ph - 9)
        if at_edge and self.drag_start is None:
            self.x, self.y = x, y; self.leave()
        else:
            self.raw_x, self.raw_y = x, y
    def finish_leave(self, generation):
        if generation != self.generation or self.active or not self.running: return
        if not self.closing: self.status.set('已返回电脑')
    def install_keyboard_hook(self):
        self.keys.clear(); self.key_owners.clear()
        # Remember keys already held by Windows before the listener was installed.
        # Generic modifier VKs alias their left/right variants, so skip them.
        for vk in range(8, 256):
            if vk not in (0x10, 0x11, 0x12, 0x90) and u.GetAsyncKeyState(vk) & 0x8000:
                self.keys.add(vk); self.key_owners[vk] = 'pc'
        self.key_hook = u.SetWindowsHookExW(13, self.key_cb, self.module, 0)
        return bool(self.key_hook)
    def remove_mouse_hook(self):
        if self.mouse_hook: u.UnhookWindowsHookEx(self.mouse_hook)
        self.mouse_hook = None
    def remove_hooks(self):
        self.remove_mouse_hook()
        self.phone_mouse_buttons.clear()
        if self.key_hook: u.UnhookWindowsHookEx(self.key_hook)
        self.key_hook = None
        self.keys.clear(); self.key_owners.clear()
    def mouse(self, code, msg, ptr):
        if code < 0: return u.CallNextHookEx(None, code, msg, ptr)
        d = c.cast(ptr, c.POINTER(Mouse)).contents
        if d.flags & 1: return u.CallNextHookEx(None, code, msg, ptr)
        button = {0x201: 'left', 0x202: 'left', 0x204: 'right', 0x205: 'right',
                  0x207: 'middle', 0x208: 'middle'}.get(msg)
        if msg in (0x20b, 0x20c): button = 'x' + str(d.data >> 16)
        button_down = msg in (0x201, 0x204, 0x207, 0x20b)
        if not self.active and button and not button_down and button in self.phone_mouse_buttons:
            self.phone_mouse_buttons.discard(button)
            if not self.phone_mouse_buttons: self.remove_mouse_hook()
            return 1
        px, py = d.pt.x, d.pt.y
        if msg == 0x200 and self.active: return 1
        if self.active:
            if button:
                if button_down: self.phone_mouse_buttons.add(button)
                else: self.phone_mouse_buttons.discard(button)
            if msg == 0x201:
                self.drag_start = (self.x, self.y)
                self.touch_drag = any(k in self.keys and self.key_owners.get(k) not in ('pc', 'retired') for k in (0x10, 0xa0, 0xa1))
                if self.touch_drag: self.send({'type': 'touch_down', 'x': self.x, 'y': self.y})
                else: self.send({'type': 'down', 'x': self.x, 'y': self.y})
            elif msg == 0x202:
                start = self.drag_start
                self.drag_start = None
                if start and self.touch_drag:
                    self.send({'type': 'touch_up'})
                    self.x, self.y = start; self.raw_x, self.raw_y = start
                else: self.send({'type': 'up', 'x': self.x, 'y': self.y})
                self.touch_drag = False
            elif msg == 0x204: self.send({'type': 'back', 'x': self.x, 'y': self.y})
            elif msg == 0x20a: self.send({'type': 'scroll', 'x': self.x, 'y': self.y, 'delta': c.c_short(d.data >> 16).value})
            return 1
        return u.CallNextHookEx(None, code, msg, ptr)
    def raw_move(self, mx, my):
        if not self.active: return
        self.last_raw_move_at = time.monotonic()
        dx, dy = mx * self.speed_value, my * self.speed_value
        self.entry_moved = True
        nx, ny = self.raw_x + dx, self.raw_y + dy
        side = self.phone_edge
        self.x, self.y = max(0, min(self.pw - 1, nx)), max(0, min(self.ph - 1, ny))
        self.moving_toward_exit = (side == 'left' and dx < 0 or side == 'right' and dx > 0 or side == 'top' and dy < 0 or side == 'bottom' and dy > 0)
        self.raw_x, self.raw_y = self.x, self.y
        self.send({'type': 'move', 'dx': dx, 'dy': dy, 'queued_at': time.monotonic()})
        beyond = (side == 'left' and nx < 0 and dx < 0 or side == 'right' and nx >= self.pw and dx > 0 or side == 'top' and ny < 0 and dy < 0 or side == 'bottom' and ny >= self.ph and dy > 0)
        if self.edge_switch_enabled and beyond and not self.exit_probe and self.drag_start is None and time.monotonic() - self.edge_probe_at >= 0.2:
            self.exit_probe = True; self.edge_probe_at = time.monotonic()
            self.send({'type': 'edge_probe', 'entry': self.entry_id, 'revision': self.edge_revision})
    def keyboard(self, code, msg, ptr):
        if code < 0: return u.CallNextHookEx(None, code, msg, ptr)
        d = c.cast(ptr, c.POINTER(Key)).contents
        if d.flags & 0x10: return u.CallNextHookEx(None, code, msg, ptr)
        # Keep Num Lock local: Windows supplies digits or navigation VK codes.
        if d.vk == 0x90: return u.CallNextHookEx(None, code, msg, ptr)
        down = msg in (0x100, 0x104)
        was_down = d.vk in self.keys
        if down: self.keys.add(d.vk)
        else: self.keys.discard(d.vk)
        owner = self.key_owners.get(d.vk)
        if owner in ('shortcut', 'retired'):
            if not down:
                self.key_owners.pop(d.vk, None)
                self.image_navigation_keys.discard(d.vk)
            return 1
        physical_ctrl = any(k in self.keys for k in (0x11, 0xa2, 0xa3))
        physical_alt = any(k in self.keys for k in (0x12, 0xa4, 0xa5))
        shortcut_key = normalize_hotkey_key(d.vk, d.scan, bool(d.flags & 1))
        target = next((name for name, shortcut in self.hotkeys.items() if match_hotkey(shortcut, shortcut_key, self.keys)), None) if down and not was_down and not self.hotkey_capture and not self.edge_switch_enabled else None
        if target:
            self.key_owners[d.vk] = 'shortcut'
            generation, revision = self.generation, self.edge_revision
            self.post_ui(lambda: self.switch_screen(target, generation, revision))
            return 1
        # A release follows the device that received the press, even if the
        # pointer crossed screens while the key was held.
        if owner == 'pc' or (owner is None and (not self.active or not down)):
            if down: self.key_owners[d.vk] = 'pc'
            else:
                self.key_owners.pop(d.vk, None)
                self.image_navigation_keys.discard(d.vk)
            return u.CallNextHookEx(None, code, msg, ptr)
        if owner == 'phone' and not self.active:
            if not down: self.key_owners.pop(d.vk, None)
            return 1
        if down: self.key_owners[d.vk] = 'phone'
        else: self.key_owners.pop(d.vk, None)
        if self.active:
            ctrl = any(k in self.keys and self.key_owners.get(k) not in ('pc', 'retired') for k in (0x11, 0xa2, 0xa3))
            alt = any(k in self.keys and self.key_owners.get(k) not in ('pc', 'retired') for k in (0x12, 0xa4, 0xa5))
            if d.vk in (0x43, 0x58) and down and ctrl and not alt:
                self.phone_copy_sequence = u.GetClipboardSequenceNumber()
            if d.vk == 0x56 and self.paste_key_held:
                if not down: self.paste_key_held = False
                return 1
            if d.vk == 0x56 and down and not was_down and ctrl and not alt:
                self.paste_key_held = True
                if getattr(self, 'phone_copy_sequence', None) == u.GetClipboardSequenceNumber():
                    # Preserve the phone clipboard after phone-side Copy/Cut.
                    self.send({'type': 'key', 'vk': 0x56, 'down': True})
                    self.send({'type': 'key', 'vk': 0x56, 'down': False})
                else:
                    self.phone_copy_sequence = None
                    self.send({'type': 'paste'})
                return 1
            if d.vk in self.image_navigation_keys:
                if not down: self.image_navigation_keys.discard(d.vk)
                return 1
            modified = ctrl or alt or any(k in self.keys and self.key_owners.get(k) not in ('pc', 'retired') for k in (0x10, 0xa0, 0xa1, 0x5b, 0x5c))
            if d.vk in (0x25, 0x27) and d.flags & 1 and down and not was_down and not modified and self.image_navigation_enabled:
                self.image_navigation_keys.add(d.vk)
                self.request_image_navigation(d.vk)
                return 1
            if down and d.vk == 0x1b and physical_ctrl and physical_alt: self.leave()
            elif d.vk == 0x0d:
                if down and d.vk not in self.shortcut_keys:
                    self.shortcut_keys.add(d.vk)
                    self.send({'type': 'confirm'})
                elif not down: self.shortcut_keys.discard(d.vk)
            elif d.vk == 0x1b:
                if down and d.vk not in self.shortcut_keys: self.shortcut_keys.add(d.vk); self.send({'type': 'back'})
                elif not down: self.shortcut_keys.discard(d.vk)
            elif d.vk in (0x70, 0x71, 0x72, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78) and not ctrl and not alt:
                if down and d.vk not in self.shortcut_keys:
                    self.shortcut_keys.add(d.vk)
                    actions = {0x70: 3, 0x71: 187, 0x73: 26, 0x74: 25, 0x75: 24}
                    if d.vk in (0x74, 0x75): self.start_volume_repeat(d.vk, actions[d.vk])
                    elif d.vk in (0x76, 0x77): self.start_brightness_repeat(d.vk, -1 if d.vk == 0x76 else 1)
                    elif d.vk == 0x78: self.send({'type': 'crop'})
                    else: self.send({'type': 'notifications'} if d.vk == 0x72 else {'type': 'android', 'code': actions[d.vk]})
                elif not down:
                    self.shortcut_keys.discard(d.vk)
                    if d.vk in (0x74, 0x75, 0x76, 0x77): self.stop_volume_repeat(d.vk)
            else: self.send({'type': 'key', 'vk': d.vk, 'down': down})
            return 1
        return u.CallNextHookEx(None, code, msg, ptr)
    def close(self):
        self.closing = True
        self.disconnect(keep_hid=False)
        threading.Thread(target=self.hid_session.close, daemon=True).start()
        self.root.destroy()

def run_bridge():
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stdin.reconfigure(encoding='utf-8')
    root = tk.Tk()
    root.withdraw()
    app = App(root); app.bridge_mode = True
    root.withdraw()
    output_lock = threading.Lock()
    def emit(message):
        with output_lock:
            print(json.dumps(message, ensure_ascii=False), flush=True)
    app.emit_bridge = emit
    app.status.trace_add('write', lambda *_: emit({'type': 'status', 'text': app.status.get()}))
    def save_screenshot(dib):
        try:
            output = os.path.join(tempfile.gettempdir(), f'cursor-leap-{time.monotonic_ns()}.png')
            save_dib_png(dib, output)
            app.emit_bridge({'type': 'screenshot', 'path': output})
        except (OSError, ValueError) as error:
            message = str(error)
            app.post_ui(lambda: app.status.set('截图转换失败：' + message))
    app.set_image_clipboard = save_screenshot
    def command(message):
        try: name = message.get('command')
        except AttributeError: return
        try:
            apply_command(name, message)
        except (ValueError, TypeError, tk.TclError) as error:
            app.status.set('操作失败：' + str(error))
    def apply_command(name, message):
        if name == 'refresh': app.refresh()
        elif name == 'get_state': app.bridge_get_state()
        elif name == 'get_hotkeys': app.emit_hotkeys()
        elif name == 'edge_switch': app.apply_edge_switch(message.get('enabled'))
        elif name == 'hotkey_capture': app.set_hotkey_capture(message.get('enabled'), message.get('token'))
        elif name == 'set_hotkeys': app.apply_hotkeys({'phone': message.get('phone'), 'pc': message.get('pc')})
        elif name == 'reset_hotkeys': app.apply_hotkeys(default_hotkeys())
        elif name == 'select_device': app.device.set(str(message.get('serial', '')))
        elif name == 'connect': app.bridge_connect()
        elif name == 'disconnect': app.disconnect()
        elif name == 'connect_wifi': app.wifi_address.set(str(message.get('address', ''))); app.connect_wifi()
        elif name == 'pair_wifi':
            app.pair_address.set(str(message.get('address', '')))
            app.pair_code.set(str(message.get('code', '')))
            app.pair_wifi()
        elif name == 'pc_edge' and message.get('value') in app.sides.values():
            app.pc.set(next(label for label, value in app.sides.items() if value == message['value']))
        elif name == 'phone_edge' and message.get('value') in app.sides.values():
            app.phone.set(next(label for label, value in app.sides.items() if value == message['value']))
        elif name == 'speed': app.speed.set(max(0.1, min(2.0, float(message.get('value', 1)))))
        elif name == 'image_navigation': app.image_navigation.set(bool(message.get('enabled', True))); app.change_image_navigation()
        elif name == 'clone_bridge': app.clone_bridge_enabled = bool(message.get('enabled', False))
        elif name == 'copy_to_phone': app.copy_to_phone()
        elif name == 'close': app.close()
    def read_commands():
        for line in sys.stdin:
            try: message = json.loads(line)
            except json.JSONDecodeError: continue
            app.post_ui(lambda message=message: command(message))
        app.post_ui(app.close)
    threading.Thread(target=read_commands, daemon=True).start()
    emit({'type': 'ready', 'version': APP_VERSION, 'edge_switch': app.edge_switch_enabled})
    root.mainloop()

if __name__ == '__main__':
    if '--bridge' in sys.argv: run_bridge()
    else:
        root = tk.Tk(); app = App(root); root.mainloop()
