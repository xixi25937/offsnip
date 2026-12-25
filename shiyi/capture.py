"""屏幕截图与窗口枚举（Windows）"""

import ctypes
import hashlib
import threading
from ctypes import wintypes
import numpy as np
from mss import mss

user32 = ctypes.windll.user32

# 线程局部 mss 实例，避免跨线程 GDI 冲突
_tls = threading.local()


def _get_mss():
    if not hasattr(_tls, 'mss'):
        factory = getattr(__import__('mss'), 'MSS', mss)
        _tls.mss = factory()
    return _tls.mss


def get_dpi_scale():
    """Return display scaling ratio (physical px / Qt logical px)."""
    try:
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication.instance()
        if app is not None and app.primaryScreen() is not None:
            dpr = float(app.primaryScreen().devicePixelRatio())
            if dpr > 0:
                return dpr
    except Exception:
        pass
    try:
        dpi = ctypes.windll.user32.GetDpiForSystem()
        if dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def logical_to_physical_rect(x, y, w, h, dpr=None):
    scale = get_dpi_scale() if dpr is None else dpr
    return (
        int(round(x * scale)),
        int(round(y * scale)),
        max(1, int(round(w * scale))),
        max(1, int(round(h * scale))),
    )


def enum_visible_windows():
    windows = []

    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title:
            windows.append((hwnd, title))
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return windows


def get_window_rect(hwnd):
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def capture_fullscreen():
    sct = _get_mss()
    monitor = sct.monitors[1]
    shot = sct.grab(monitor)
    arr = np.frombuffer(shot.bgra, dtype=np.uint8)
    arr = arr.reshape(shot.height, shot.width, 4)
    rgb = arr[:, :, :3][:, :, ::-1]
    return rgb


def capture_region(x, y, w, h):
    sct = _get_mss()
    region = {'left': x, 'top': y, 'width': w, 'height': h}
    shot = sct.grab(region)
    arr = np.frombuffer(shot.bgra, dtype=np.uint8)
    arr = arr.reshape(shot.height, shot.width, 4)
    rgb = arr[:, :, :3][:, :, ::-1]
    return rgb


def frame_hash(img):
    """降采样灰度图，用于帧间比较"""
    h, w = img.shape[:2]
    sh, sw = max(1, h // 64), max(1, w // 64)
    small = img[::sh, ::sw, :3].mean(axis=2)
    return small[:64, :64].astype(np.uint8)


def frame_hash_distance(h1, h2):
    """计算两帧的平均像素差异（MAD），返回差异值"""
    if h1.shape != h2.shape:
        return 9999
    return int(np.abs(h1.astype(np.int16) - h2.astype(np.int16)).mean())


def make_click_through(widget):
    hwnd = int(widget.winId())
    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    new_style = style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)


def exclude_from_capture(widget):
    """Exclude widget from mss/DXGI screenshots so overlay never re-OCRs itself."""
    try:
        hwnd = int(widget.winId())
        WDA_EXCLUDEFROMCAPTURE = 0x00000011
        user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
    except Exception:
        pass
