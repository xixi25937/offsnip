"""Windows 全局快捷键管理（原生 Win32 RegisterHotKey + Qt NativeEventFilter，零额外依赖）"""

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_MOD_MAP = {
    'alt': MOD_ALT,
    'ctrl': MOD_CONTROL,
    'control': MOD_CONTROL,
    'shift': MOD_SHIFT,
    'win': MOD_WIN,
    'meta': MOD_WIN,
}

_SPECIAL_VK = {
    'space': 0x20,
    'enter': 0x0D,
    'return': 0x0D,
    'tab': 0x09,
    'esc': 0x1B,
    'escape': 0x1B,
    'backspace': 0x08,
    'insert': 0x2D,
    'delete': 0x2E,
    'home': 0x24,
    'end': 0x23,
    'pageup': 0x21,
    'pagedown': 0x22,
    'up': 0x26,
    'down': 0x28,
    'left': 0x25,
    'right': 0x27,
    'printscreen': 0x2C,
    '`': 0xC0,
    '-': 0xBD,
    '=': 0xBB,
    '[': 0xDB,
    ']': 0xDD,
    ';': 0xBA,
    "'": 0xDE,
    ',': 0xBC,
    '.': 0xBE,
    '/': 0xBF,
    '\\': 0xDC,
}
for _i in range(1, 25):
    _SPECIAL_VK[f'f{_i}'] = 0x6F + _i


class _POINT(ctypes.Structure):
    _fields_ = [('x', wintypes.LONG), ('y', wintypes.LONG)]


class _MSG(ctypes.Structure):
    _fields_ = [
        ('hwnd', wintypes.HWND),
        ('message', wintypes.UINT),
        ('wParam', wintypes.WPARAM),
        ('lParam', wintypes.LPARAM),
        ('time', wintypes.DWORD),
        ('pt', _POINT),
    ]


def parse_hotkey(shortcut_str):
    """解析快捷键字符串（如 'Alt+Q', 'Ctrl+Shift+A', 'F6'）为 (modifiers, vk)。"""
    if not shortcut_str or not isinstance(shortcut_str, str):
        return None
    parts = [p.strip().lower() for p in shortcut_str.split('+') if p.strip()]
    if not parts:
        return None
    mods = 0
    key_token = None
    for part in parts:
        if part in _MOD_MAP:
            mods |= _MOD_MAP[part]
        elif key_token is None:
            key_token = part
        else:
            return None
    if not key_token:
        return None
    if key_token in _SPECIAL_VK:
        vk = _SPECIAL_VK[key_token]
    elif len(key_token) == 1 and ('a' <= key_token <= 'z' or '0' <= key_token <= '9'):
        vk = ord(key_token.upper())
    else:
        return None
    return mods, vk


class GlobalHotkeyManager(QAbstractNativeEventFilter):
    """基于 Win32 RegisterHotKey 的全局快捷键管理器（隐藏到托盘后依旧生效）。"""

    def __init__(self, hwnd=None):
        super().__init__()
        self._hwnd = int(hwnd) if hwnd else None
        self._callbacks = {}
        self._registered = {}  # hid -> shortcut_str
        self._next_id = 100
        self._installed = False
        try:
            self._user32 = ctypes.windll.user32
        except Exception:
            self._user32 = None

    def _ensure_filter(self):
        if self._installed:
            return
        app = QCoreApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self)
            self._installed = True

    def register(self, shortcut_str, callback):
        """注册单个全局快捷键，返回 (ok: bool, hotkey_id_or_None)。"""
        if self._user32 is None:
            return False, None
        parsed = parse_hotkey(shortcut_str)
        if parsed is None:
            return False, None
        mods, vk = parsed
        self._ensure_filter()
        hid = self._next_id
        self._next_id += 1
        ok = bool(self._user32.RegisterHotKey(self._hwnd, hid, mods | MOD_NOREPEAT, vk))
        if ok:
            self._callbacks[hid] = callback
            self._registered[hid] = shortcut_str
            return True, hid
        return False, None

    def unregister_all(self):
        if self._user32 is not None:
            for hid in list(self._registered.keys()):
                try:
                    self._user32.UnregisterHotKey(self._hwnd, hid)
                except Exception:
                    pass
        self._callbacks.clear()
        self._registered.clear()
        if self._installed:
            app = QCoreApplication.instance()
            if app is not None:
                try:
                    app.removeNativeEventFilter(self)
                except Exception:
                    pass
            self._installed = False

    def nativeEventFilter(self, eventType, message):
        if eventType in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
            try:
                msg = _MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    cb = self._callbacks.get(int(msg.wParam))
                    if cb is not None:
                        cb()
                        return True, 0
            except Exception:
                pass
        return False, 0
