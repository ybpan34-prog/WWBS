"""Keep the combat HUD recordable except during WWBS desktop captures."""

from contextlib import contextmanager
import ctypes
from threading import Lock


_windows = set()
_lock = Lock()


def register_window(window):
    with _lock:
        # Verify both transitions while the surface is still hidden.
        if not window.set_capture_excluded(True) or not window.set_capture_excluded(False):
            return False
        _windows.add(window)
        return True


def close_window(window):
    with _lock:
        _windows.discard(window)
        window.close()


def present_window(window, pixels, position):
    # An overlay must not become visible during a desktop grab.
    with _lock:
        window.present(pixels, opacity=255, position=position)


@contextmanager
def exclude_rotation_overlay():
    with _lock:
        visible = [window for window in _windows if window.visible]
        excluded = []
        try:
            for window in visible:
                if not window.capture_excluded and not window.set_capture_excluded(True):
                    raise RuntimeError("无法从本次游戏截图排除战斗悬浮窗。")
                excluded.append(window)
            if excluded:
                ctypes.windll.dwmapi.DwmFlush()
            yield
        finally:
            restored = True
            for window in excluded:
                restored = window.set_capture_excluded(False) and restored
            if not restored:
                raise RuntimeError("无法恢复战斗悬浮窗的录屏显示。")
