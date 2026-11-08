"""Validation and persistent settings for the two screen-switching hotkeys."""
import json
import os
import tempfile


MODIFIERS = {
    0: '无', 1: 'Ctrl', 2: 'Alt', 4: 'Shift',
    3: 'Ctrl + Alt', 5: 'Ctrl + Shift', 6: 'Alt + Shift', 7: 'Ctrl + Alt + Shift',
}
KEYS = {
    **{vk: chr(vk) for vk in range(0x30, 0x3a)},
    **{vk: chr(vk) for vk in range(0x41, 0x5b)},
    **{vk: 'F' + str(vk - 0x6f) for vk in range(0x70, 0x7c)},
    **{vk: '小键盘 ' + str(vk - 0x60) for vk in range(0x60, 0x6a)},
    0x6a: '小键盘 *', 0x6b: '小键盘 +', 0x6d: '小键盘 -', 0x6e: '小键盘 .', 0x6f: '小键盘 /',
    0x20: '空格', 0x21: 'Page Up', 0x22: 'Page Down', 0x23: 'End', 0x24: 'Home',
    0x25: '←', 0x26: '↑', 0x27: '→', 0x28: '↓', 0x2d: 'Insert', 0x2e: 'Delete',
}
DEFAULTS = {'phone': {'key': 0x31, 'modifiers': 3}, 'pc': {'key': 0x32, 'modifiers': 3}}
NUMPAD_SCANS = {0x52: 0x60, 0x4f: 0x61, 0x50: 0x62, 0x51: 0x63, 0x4b: 0x64,
                0x4c: 0x65, 0x4d: 0x66, 0x47: 0x67, 0x48: 0x68, 0x49: 0x69, 0x53: 0x6e}
NUMPAD_NAV_KEYS = {0x0c, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2d, 0x2e}


def default_hotkeys():
    return {target: dict(shortcut) for target, shortcut in DEFAULTS.items()}


def can_use_without_modifiers(key):
    return key in KEYS and (0x60 <= key <= 0x6f or 0x70 <= key <= 0x7b)


def validate_hotkeys(value):
    if not isinstance(value, dict): raise ValueError('快捷键配置无效')
    result = {}
    for target in ('phone', 'pc'):
        shortcut = value.get(target)
        if not isinstance(shortcut, dict): raise ValueError('请选择两个方向的快捷键')
        key, modifiers = shortcut.get('key'), shortcut.get('modifiers')
        if type(key) is not int or key not in KEYS or type(modifiers) is not int or modifiers not in MODIFIERS:
            raise ValueError('快捷键包含不支持的按键')
        if modifiers == 0 and not can_use_without_modifiers(key):
            raise ValueError('单独按键支持 F1～F12 或小键盘；其他按键请搭配 Ctrl、Alt 或 Shift')
        result[target] = {'key': key, 'modifiers': modifiers}
    if result['phone'] == result['pc']: raise ValueError('进入手机和返回电脑不能使用相同快捷键')
    return result


def format_hotkey(shortcut):
    modifier = MODIFIERS[shortcut['modifiers']]
    return (modifier + ' + ' if shortcut['modifiers'] else '') + KEYS[shortcut['key']]


def settings_path():
    return os.path.join(os.environ.get('APPDATA') or os.path.expanduser('~'), 'wotty-Cursor-Leap', 'hotkeys.json')


def edge_settings_path():
    return os.path.join(os.path.dirname(settings_path()), 'edge-switch.json')


def load_edge_switch(path=None):
    try:
        with open(path or edge_settings_path(), 'r', encoding='utf-8') as source:
            value = json.load(source).get('enabled')
            return value if type(value) is bool else True
    except (OSError, ValueError, TypeError, AttributeError):
        return True


def load_hotkeys(path=None):
    try:
        with open(path or settings_path(), 'r', encoding='utf-8') as source:
            return validate_hotkeys(json.load(source))
    except (OSError, ValueError, TypeError):
        return default_hotkeys()


def save_hotkeys(value, path=None):
    value = validate_hotkeys(value)
    write_settings(value, path or settings_path())
    return value


def save_edge_switch(enabled, path=None):
    if type(enabled) is not bool: raise ValueError('边缘切屏开关无效')
    write_settings({'enabled': enabled}, path or edge_settings_path())
    return enabled


def write_settings(value, path):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=directory, prefix='.hotkeys-', suffix='.tmp', delete=False) as output:
            temporary = output.name
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write('\n')
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary:
            try: os.unlink(temporary)
            except OSError: pass


def normalize_hotkey_key(vk, scan, extended):
    # With Num Lock off Windows reports keypad digits as non-extended
    # navigation keys; the physical scan code keeps them distinguishable.
    if not extended and vk in NUMPAD_NAV_KEYS:
        return NUMPAD_SCANS.get(scan, vk)
    return vk


def match_hotkey(shortcut, key, keys):
    if any(vk in keys for vk in (0x5b, 0x5c)): return False
    modifiers = (int(any(vk in keys for vk in (0x11, 0xa2, 0xa3)))
                 | int(any(vk in keys for vk in (0x12, 0xa4, 0xa5))) << 1
                 | int(any(vk in keys for vk in (0x10, 0xa0, 0xa1))) << 2)
    return key == shortcut['key'] and modifiers == shortcut['modifiers']
