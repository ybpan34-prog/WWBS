from __future__ import annotations

import ctypes
import os
import time
import threading
from contextlib import nullcontext
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageChops, ImageGrab, ImageStat
from rotation_capture import exclude_rotation_overlay


user32 = ctypes.windll.user32
user32.GetForegroundWindow.restype = wintypes.HWND
kernel32 = ctypes.windll.kernel32

SW_RESTORE = 9
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
XBUTTON1 = 0x0001
XBUTTON2 = 0x0002
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202

DEFAULT_GAME_WINDOW_TITLES = ("鸣潮", "鳴潮", "Wuthering Waves")
AUTO_TITLE_KEYWORDS = {"", "自动", "auto", "鸣潮", "鳴潮", "wuthering waves"}
MIN_GAME_CLIENT_SIZE = (640, 360)


def _enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


_enable_dpi_awareness()


class BlankGameCapture(RuntimeError):
    """The focused game returned only blank frames."""


class ClickTargetChanged(RuntimeError):
    """The precise click was cancelled before sending any input."""


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", INPUT_UNION)]


class ClientWindowController:
    def __init__(self, title_keyword: str = "自动", base_size: tuple[int, int] | None = None):
        self.title_keyword = title_keyword.strip() or "自动"
        self.title_keywords = self._expand_title_keywords(self.title_keyword)
        self.base_size = base_size
        self._input_lock = threading.RLock()
        self._held_keys = set()
        self._held_mouse = set()
        self._input_cancel_event = None
        self.hwnd = 0
        self.scale = 1.0
        self.last_capture_size: tuple[int, int] | None = None
        self.last_screen_bbox: tuple[int, int, int, int] | None = None
        self.last_capture_method = ""

    def set_cancel_event(self, event):
        self._input_cancel_event = event

    def _input_stopped(self):
        event = getattr(self, '_input_cancel_event', None)
        return event is not None and event.is_set()

    def emergency_stop(self):
        event = getattr(self, '_input_cancel_event', None)
        if event is None:
            event = self._input_cancel_event = threading.Event()
        event.set()
        with getattr(self, '_input_lock', nullcontext()):
            for key in list(getattr(self, '_held_keys', ())):
                self._send_keyboard_event(key, key_up=True)
            up_flags = {MOUSEEVENTF_LEFTDOWN: MOUSEEVENTF_LEFTUP,
                        MOUSEEVENTF_RIGHTDOWN: MOUSEEVENTF_RIGHTUP,
                        MOUSEEVENTF_MIDDLEDOWN: MOUSEEVENTF_MIDDLEUP,
                        MOUSEEVENTF_XDOWN: MOUSEEVENTF_XUP}
            for flag, data in list(getattr(self, '_held_mouse', ())):
                self._send_mouse_button(up_flags[flag], data)

    def connect(self) -> str:
        self.hwnd = self._find_window()
        title = self._window_title(self.hwnd)
        width, height = self.client_size()
        size_text = f"{width}x{height}"
        self.resolution_notice = self.resolution_warning(width, height)
        if self.base_size:
            base_width, base_height = self.base_size
            width_scale = width / base_width
            height_scale = height / base_height
            if abs(width_scale - height_scale) > 0.03:
                base = f"{base_width}x{base_height}"
                raise RuntimeError(f"已找到窗口：{title}，但当前 {size_text} 不是 {base} 的等比例缩放。")
            self.scale = (width_scale + height_scale) / 2
            base = f"{base_width}x{base_height}"
            return f"已找到窗口：{title}，当前 {size_text}，按 {base} 的 {self.scale:.3f} 倍识别"
        self.scale = 1.0
        return f"已找到窗口：{title}，分辨率 {size_text}"

    @staticmethod
    def resolution_warning(width: int, height: int) -> str:
        if (width, height) == (1920, 1080):
            return ''
        if abs(width/1920-height/1080) <= .03:
            return (f'当前游戏分辨率为 {width}×{height}，推荐 1920×1080。'
                    '当前为推荐分辨率的等比缩放，仍可正常使用，将按缩放比例识别；若识别不稳定，请调整为推荐分辨率。')
        return (f'当前游戏分辨率为 {width}×{height}，与推荐的 1920×1080 比例不一致，'
                '请调整为 1920×1080 或相同比例的分辨率后重试。')

    def template_scales(self) -> list[float]:
        return [self.scale, self.scale * 0.97, self.scale * 1.03, self.scale * 0.94, self.scale * 1.06]

    def press_keys(self, keys: tuple[str, ...] | list[str], duration_ms: int = 100, *, cancel_event=None) -> None:
        """Press one or more ordinary keyboard keys, then always release them."""
        if self._input_stopped():
            return None
        self._ensure_window()
        if user32.GetForegroundWindow() != self.hwnd:
            self._focus_window()
        if user32.GetForegroundWindow() != self.hwnd:
            raise RuntimeError("游戏窗口未获得焦点，已取消键盘操作。")
        cancel_event = cancel_event or getattr(self, '_input_cancel_event', None)
        virtual_keys = [self._virtual_key(key) for key in keys]
        try:
            for virtual_key in virtual_keys:
                self._send_keyboard_event(virtual_key, key_up=False)
            duration = max(0.02, min(duration_ms, 1000)/1000.)
            if cancel_event is None:
                time.sleep(duration)
            else:
                cancel_event.wait(duration)
        finally:
            for virtual_key in reversed(virtual_keys):
                self._send_keyboard_event(virtual_key, key_up=True)

    def press_key(self, key: str, duration_ms: int = 80) -> None:
        self.press_keys((key,), duration_ms)

    def press_keys_cancelable(self, keys, duration_ms, cancel_event):
        self.press_keys(keys, duration_ms, cancel_event=cancel_event)

    def active_character_slot(self, screenshot_path: Path) -> int | None:
        from combat_vision import active_character_slot
        from image_matcher import TemplateMatcher
        if not hasattr(self, '_role_matcher'):
            self._role_matcher = TemplateMatcher(Path(__file__).resolve().parent / 'templates' / 'roles')
        cached = getattr(self, '_last_saved_capture', None)
        cached_image = None
        if cached is not None:
            try:
                path = Path(screenshot_path)
                st = path.stat()
                if cached[0] == str(path.resolve()) and cached[1] == st.st_mtime_ns and cached[2] == st.st_size:
                    cached_image = cached[3]
            except OSError:
                pass
        return active_character_slot(screenshot_path, self._role_matcher, image=cached_image)

    def press_binding(self, binding: str, duration_ms: int = 80) -> None:
        if self._input_stopped():
            return None
        normalized = self.normalize_input_binding(binding)
        if normalized == "XBUTTON1":
            self._press_mouse_side_button(XBUTTON1, duration_ms)
        elif normalized == "XBUTTON2":
            self._press_mouse_side_button(XBUTTON2, duration_ms)
        else:
            self.press_key(normalized, duration_ms)

    def hold_binding(self, binding: str, duration_ms: int, cancel_event) -> None:
        normalized = self.normalize_input_binding(binding)
        if normalized in {"XBUTTON1", "XBUTTON2"}:
            button = XBUTTON1 if normalized == "XBUTTON1" else XBUTTON2
            self._press_mouse_side_button(button, duration_ms, cancel_event=cancel_event)
        else:
            self.press_keys((normalized,), duration_ms, cancel_event=cancel_event)

    def left_click(self) -> None:
        if self._input_stopped():
            return None
        self._ensure_window()
        if user32.GetForegroundWindow() != self.hwnd:
            self._focus_window()
        if user32.GetForegroundWindow() != self.hwnd:
            raise RuntimeError("游戏窗口未获得焦点，已取消鼠标攻击。")
        try:
            self._send_mouse_button(MOUSEEVENTF_LEFTDOWN)
            time.sleep(0.025)
        finally:
            self._send_mouse_button(MOUSEEVENTF_LEFTUP)

    def right_click(self) -> None:
        if self._input_stopped():
            return
        self._ensure_window()
        if user32.GetForegroundWindow() != self.hwnd:
            self._focus_window()
        if user32.GetForegroundWindow() != self.hwnd:
            raise RuntimeError("游戏窗口未获得焦点，已取消闪避。")
        try:
            self._send_mouse_button(MOUSEEVENTF_RIGHTDOWN)
            time.sleep(0.025)
        finally:
            self._send_mouse_button(MOUSEEVENTF_RIGHTUP)

    def hold_left_button(self, duration_ms: int = 800, *, cancel_event=None) -> None:
        """Hold basic attack for a charged attack, always releasing the button."""
        if self._input_stopped():
            return None
        self._ensure_window()
        if user32.GetForegroundWindow() != self.hwnd:
            self._focus_window()
        if user32.GetForegroundWindow() != self.hwnd:
            raise RuntimeError("游戏窗口未获得焦点，已取消重击操作。")
        cancel_event = cancel_event or getattr(self, '_input_cancel_event', None)
        try:
            self._send_mouse_button(MOUSEEVENTF_LEFTDOWN)
            duration = max(0.1, min(duration_ms, 30_000) / 1000.0)
            if cancel_event is None:
                time.sleep(duration)
            else:
                cancel_event.wait(duration)
        finally:
            self._send_mouse_button(MOUSEEVENTF_LEFTUP)

    def hold_left_button_cancelable(self, duration_ms, cancel_event):
        self.hold_left_button(duration_ms, cancel_event=cancel_event)

    def middle_click(self) -> None:
        """Click the middle mouse button once to lock the current combat target."""
        if self._input_stopped():
            return None
        self._ensure_window()
        if user32.GetForegroundWindow() != self.hwnd:
            self._focus_window()
        if user32.GetForegroundWindow() != self.hwnd:
            raise RuntimeError("游戏窗口未获得焦点，已取消目标锁定。")
        try:
            self._send_mouse_button(MOUSEEVENTF_MIDDLEDOWN)
            time.sleep(0.04)
        finally:
            self._send_mouse_button(MOUSEEVENTF_MIDDLEUP)

    def wheel_at(self, x: int, y: int, delta: int) -> None:
        """Move over a client point and send a mouse-wheel scroll."""
        if self._input_stopped():
            return None
        self._ensure_window()
        if user32.GetForegroundWindow() != self.hwnd:
            self._focus_window()
        if user32.GetForegroundWindow() != self.hwnd:
            raise RuntimeError("游戏窗口未获得焦点，已取消滚轮操作。")
        sx, sy = self._client_to_screen(x, y)
        user32.SetCursorPos(sx, sy)
        wheel_data = ctypes.c_ulong(int(delta) & 0xFFFFFFFF).value
        if self._input_stopped():
            return
        user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, wheel_data, 0)
        time.sleep(0.06)

    def move_mouse_relative(self, dx: int, dy: int = 0) -> None:
        if self._input_stopped():
            return None
        self._ensure_window()
        if user32.GetForegroundWindow() != self.hwnd:
            self._focus_window()
        if user32.GetForegroundWindow() != self.hwnd:
            raise RuntimeError("游戏窗口未获得焦点，已取消镜头转动。")
        if self._input_stopped():
            return
        move = INPUT(
            type=INPUT_MOUSE,
            union=INPUT_UNION(mi=MOUSEINPUT(int(dx), int(dy), 0, MOUSEEVENTF_MOVE, 0, 0)),
        )
        sent = user32.SendInput(1, ctypes.byref(move), ctypes.sizeof(move))
        if sent != 1:
            raise RuntimeError("镜头转动发送失败，请尝试以管理员身份运行。")
        time.sleep(0.035)

    def _press_mouse_side_button(self, button: int, duration_ms: int, *, cancel_event=None) -> None:
        if self._input_stopped():
            return None
        self._ensure_window()
        if user32.GetForegroundWindow() != self.hwnd:
            self._focus_window()
        if user32.GetForegroundWindow() != self.hwnd:
            raise RuntimeError("游戏窗口未获得焦点，已取消鼠标侧键操作。")
        try:
            self._send_mouse_button(MOUSEEVENTF_XDOWN, button)
            duration = max(0.02, min(duration_ms, 1000) / 1000.0)
            event = cancel_event or getattr(self, '_input_cancel_event', None)
            event.wait(duration) if event is not None else time.sleep(duration)
        finally:
            self._send_mouse_button(MOUSEEVENTF_XUP, button)

    def release_keys(self, keys: tuple[str, ...] = ("W", "A", "S", "D", "F")) -> None:
        for key in keys:
            self._send_keyboard_event(self._virtual_key(key), key_up=True)

    @staticmethod
    def normalize_input_binding(binding: str) -> str:
        normalized = binding.strip().upper().replace(" ", "")
        aliases = {
            "鼠标侧键1": "XBUTTON1",
            "侧键1": "XBUTTON1",
            "MOUSE4": "XBUTTON1",
            "鼠标侧键2": "XBUTTON2",
            "侧键2": "XBUTTON2",
            "MOUSE5": "XBUTTON2",
            "空格": "SPACE",
            "空格键": "SPACE",
            "CTRL": "CTRL",
            "CONTROL": "CTRL",
            "LCTRL": "CTRL",
            "LCONTROL": "CTRL",
            "ESC键": "ESC",
            "ESCAPE": "ESC",
        }
        normalized = aliases.get(normalized, normalized)
        if normalized in {"XBUTTON1", "XBUTTON2", "SPACE", "CTRL", "ESC", "F1", "F2"}:
            return normalized
        if len(normalized) == 1 and normalized.isascii() and normalized.isalnum():
            return normalized
        raise ValueError(f"不支持的输入键位: {binding}")

    @classmethod
    def _virtual_key(cls, key: str) -> int:
        normalized = cls.normalize_input_binding(key)
        if normalized == "SPACE":
            return 0x20
        if normalized == "CTRL":
            return 0xA2
        if normalized == "ESC":
            return 0x1B
        if normalized in {"XBUTTON1", "XBUTTON2"}:
            raise ValueError("鼠标侧键不能作为键盘事件发送。")
        if normalized == "F1":
            return 0x70
        if normalized == "F2":
            return 0x71
        if len(normalized) != 1 or not normalized.isascii() or not normalized.isalnum():
            raise ValueError(f"不支持的键盘按键: {key}")
        return ord(normalized)

    def _send_keyboard_event(self, virtual_key: int, key_up: bool) -> None:
        with getattr(self, '_input_lock', nullcontext()):
            if not key_up and self._input_stopped():
                return
            event = INPUT(
                type=INPUT_KEYBOARD,
                union=INPUT_UNION(
                    ki=KEYBDINPUT(
                        virtual_key,
                        0,
                        KEYEVENTF_KEYUP if key_up else 0,
                        0,
                        0,
                    )
                ),
            )
            sent = user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(event))
            if sent != 1:
                raise RuntimeError("键盘操作发送失败，请尝试以管理员身份运行。")
            held = getattr(self, '_held_keys', None)
            if held is not None:
                held.discard(virtual_key) if key_up else held.add(virtual_key)

    def is_foreground(self) -> bool:
        return user32.GetForegroundWindow() == self.hwnd and not user32.IsIconic(self.hwnd)

    def screencap(self, target: Path, bring_to_front: bool = False, tolerate_blank: bool = False,
                  *, foreground_only: bool = False) -> str:
        self._ensure_window()
        if foreground_only and not self.is_foreground():
            raise ClickTargetChanged('游戏已切到后台，已取消截图。')
        if user32.IsIconic(self.hwnd):
            user32.ShowWindow(self.hwnd, SW_RESTORE)
            time.sleep(0.18)
        bbox = self._client_bbox()
        self.last_screen_bbox = bbox

        # Pillow's window capture uses PrintWindow on Windows.  Unlike a desktop
        # crop it is not contaminated by wwbs (or any other window) covering the
        # game.  Some DirectX windows reject PrintWindow or return an empty frame,
        # so validate the result and fall back to a foreground desktop capture.
        image = None if foreground_only or self._requires_foreground_capture() else self._capture_window_client(bbox)
        method = "window"
        if (
            image is None
            or not self._capture_has_content(image)
            or self._capture_is_desktop_copy(image, bbox)
        ):
            if foreground_only:
                with exclude_rotation_overlay():
                    image = self._grab_desktop_rgb(bbox)
                if not self.is_foreground() or bbox != self._client_bbox():
                    raise ClickTargetChanged('截图期间游戏窗口位置或焦点已变化。')
                if not self._capture_has_content(image):
                    raise BlankGameCapture('当前游戏画面为空白。')
            else:
                image, bbox = (self._capture_foreground_client(tolerate_blank=True) if tolerate_blank
                               else self._capture_foreground_client())
            self.last_screen_bbox = bbox
            method = "foreground"

        expected_size = (bbox[2] - bbox[0], bbox[3] - bbox[1])
        if image.size != expected_size:
            image = image.resize(expected_size, Image.Resampling.BILINEAR)
        self.last_capture_size = image.size
        self.last_capture_method = method
        target_path = Path(target)
        image.save(target_path, format="PNG", compress_level=1)
        try:
            st = target_path.stat()
            self._last_saved_capture = (str(target_path.resolve()), st.st_mtime_ns, st.st_size, image)
        except OSError:
            self._last_saved_capture = None
        self.last_capture_path = target_path
        return method

    @staticmethod
    def _grab_desktop_rgb(bbox: tuple[int, int, int, int]) -> Image.Image:
        left, top, right, bottom = bbox
        width, height = right - left, bottom - top
        if width > 0 and height > 0:
            gdi32 = ctypes.windll.gdi32
            hdc = user32.GetDC(0)
            if hdc:
                mem = gdi32.CreateCompatibleDC(hdc)
                bmp = gdi32.CreateCompatibleBitmap(hdc, width, height) if mem else 0
                old = gdi32.SelectObject(mem, bmp) if bmp else 0
                try:
                    if mem and bmp and gdi32.BitBlt(mem, 0, 0, width, height, hdc, left, top, 0x00CC0020):
                        class _BITMAPINFOHEADER(ctypes.Structure):
                            _fields_ = [
                                ("biSize", wintypes.DWORD),
                                ("biWidth", wintypes.LONG),
                                ("biHeight", wintypes.LONG),
                                ("biPlanes", wintypes.WORD),
                                ("biBitCount", wintypes.WORD),
                                ("biCompression", wintypes.DWORD),
                                ("biSizeImage", wintypes.DWORD),
                                ("biXPelsPerMeter", wintypes.LONG),
                                ("biYPelsPerMeter", wintypes.LONG),
                                ("biClrUsed", wintypes.DWORD),
                                ("biClrImportant", wintypes.DWORD),
                            ]
                        bih = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
                        buf = ctypes.create_string_buffer(width * height * 4)
                        if gdi32.GetDIBits(mem, bmp, 0, height, buf, ctypes.byref(bih), 0):
                            return Image.frombuffer("RGB", (width, height), buf, "raw", "BGRX", 0, 1).copy()
                except (OSError, ValueError):
                    pass
                finally:
                    if old and mem:
                        gdi32.SelectObject(mem, old)
                    if bmp:
                        gdi32.DeleteObject(bmp)
                    if mem:
                        gdi32.DeleteDC(mem)
                    user32.ReleaseDC(0, hdc)
        return ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")

    def _requires_foreground_capture(self) -> bool:
        # Unreal/DirectX windows can make PrintWindow report success while it
        # returns a composed desktop (including wwbs) or an unrendered surface.
        # For these windows the dependable path is to focus the game first.
        return self._window_class_name() == "UnrealWindow"

    def _window_class_name(self) -> str:
        return self._window_class_name_for(self.hwnd)

    @staticmethod
    def _window_class_name_for(hwnd: int) -> str:
        buffer = ctypes.create_unicode_buffer(256)
        if not user32.GetClassNameW(hwnd, buffer, len(buffer)):
            return ""
        return buffer.value

    def _capture_window_client(self, bbox: tuple[int, int, int, int]) -> Image.Image | None:
        try:
            window_image = ImageGrab.grab(window=self.hwnd).convert("RGB")
            client_width = bbox[2] - bbox[0]
            client_height = bbox[3] - bbox[1]
            if client_width <= 0 or client_height <= 0:
                return None

            # Current Pillow versions return the PrintWindow client image.  Its
            # pixel size can still be DPI-virtualized by the target process, so
            # normalize it to the physical client size used by our mapping.
            image_aspect = window_image.width / window_image.height
            client_aspect = client_width / client_height
            if abs(image_aspect / client_aspect - 1.0) <= 0.015:
                return window_image.resize((client_width, client_height), Image.Resampling.BILINEAR)

            # Keep compatibility with Pillow builds that return the full window.
            window_rect = RECT()
            if not user32.GetWindowRect(self.hwnd, ctypes.byref(window_rect)):
                return None
            client_left, client_top, client_right, client_bottom = bbox
            window_width = window_rect.right - window_rect.left
            window_height = window_rect.bottom - window_rect.top
            if window_width <= 0 or window_height <= 0:
                return None
            scale_x = window_image.width / window_width
            scale_y = window_image.height / window_height
            crop_box = (
                int(round((client_left - window_rect.left) * scale_x)),
                int(round((client_top - window_rect.top) * scale_y)),
                int(round((client_right - window_rect.left) * scale_x)),
                int(round((client_bottom - window_rect.top) * scale_y)),
            )
            if (
                crop_box[0] < 0
                or crop_box[1] < 0
                or crop_box[2] > window_image.width
                or crop_box[3] > window_image.height
            ):
                return None
            return window_image.crop(crop_box).resize((client_width, client_height), Image.Resampling.BILINEAR)
        except (OSError, TypeError, ValueError):
            return None

    def _capture_foreground_client(self, tolerate_blank: bool = False) -> tuple[Image.Image, tuple[int, int, int, int]]:
        already_front = user32.GetForegroundWindow() == self.hwnd and not user32.IsIconic(self.hwnd)
        self._focus_window()
        if user32.GetForegroundWindow() != self.hwnd:
            # A second attempt helps when Windows' foreground-lock timeout races
            # with the worker thread that requested the capture.
            time.sleep(0.12)
            self._focus_window()
        if user32.GetForegroundWindow() != self.hwnd:
            raise RuntimeError("游戏窗口未获得焦点，已取消截图。")
        for _attempt in range(4):
            # An already focused game only needs a new rendering frame. Focusing
            # a different window has its own settle delay in _focus_window.
            time.sleep(.03 if already_front and _attempt == 0 else .12)
            bbox = self._client_bbox()
            with exclude_rotation_overlay():
                image = self._grab_desktop_rgb(bbox)
            if self._capture_has_content(image) or tolerate_blank:
                return image, bbox
        raise BlankGameCapture("游戏窗口已置前，但连续获取到空白画面。请确认游戏未最小化后重试。")

    @staticmethod
    def _capture_has_content(image: Image.Image) -> bool:
        if image.width < 2 or image.height < 2:
            return False
        sample = image.convert("RGB")
        sample.thumbnail((160, 90), Image.Resampling.BILINEAR)
        extrema = sample.getextrema()
        dynamic_channels = sum(high - low >= 8 for low, high in extrema)
        deviation = sum(ImageStat.Stat(sample).stddev)
        return dynamic_channels >= 2 and deviation >= 6.0

    def _capture_is_desktop_copy(
        self,
        image: Image.Image,
        bbox: tuple[int, int, int, int],
    ) -> bool:
        try:
            with exclude_rotation_overlay():
                desktop = ImageGrab.grab(bbox=bbox, all_screens=True)
            desktop = desktop.convert("RGB")
            if desktop.size != image.size:
                desktop = desktop.resize(image.size, Image.Resampling.BILINEAR)
            sample_size = (160, 90)
            first = image.resize(sample_size, Image.Resampling.BILINEAR)
            second = desktop.resize(sample_size, Image.Resampling.BILINEAR)
            mean_difference = sum(ImageStat.Stat(ImageChops.difference(first, second)).mean) / 3
            return mean_difference < 1.5
        except OSError:
            return False

    def tap_precise(self, x: int, y: int) -> dict[str, tuple[int, int] | bool]:
        return self.tap(x, y, precise=True, guard_team=True)

    def tap_team_guarded(self, x: int, y: int):
        return self.tap(x, y, guard_team=True)

    def tap_weekly_exit(self):
        from tasks.weekly_exit import weekly_exit_match
        return self._tap_verified_weekly(weekly_exit_match, '_weekly_exit_guard.png', '退出')

    def tap_weekly_restart(self):
        from tasks.weekly_restart import restart_match
        return self._tap_verified_weekly(restart_match, '_weekly_restart_guard.png', '重新挑战')

    def _tap_verified_weekly(self, find_target, guard_name, label):
        previous = getattr(self, 'last_capture_path', None)
        if previous is None:
            raise RuntimeError(f'{label}点击前缺少截图，需重新定位。')
        fresh = Path(previous).with_name(guard_name)
        geometry = None
        center = None
        for _ in range(2):
            if self._input_stopped():
                return {'cancelled': True}
            self.screencap(fresh, bring_to_front=True)
            current_geometry = (self.last_capture_size, self.last_screen_bbox)
            match = find_target(fresh)
            if geometry is not None and (current_geometry != geometry
                    or abs(center[0]-match.center[0]) > 3 or abs(center[1]-match.center[1]) > 3):
                raise RuntimeError(f'{label}按钮或窗口位置变化，取消点击，重新定位。')
            geometry, center = current_geometry, match.center
        return self.tap(*center, precise=True, verify_bounds=True)

    def _verify_team_click(self, x, y, *, precise=False):
        """Reject stale guide coordinates before they can hit a party portrait."""
        previous = getattr(self, 'last_capture_path', None)
        if previous is None:
            return
        from tasks.daily_team import team_start_target
        with Image.open(previous) as source:
            size = source.size
            before = source.convert('RGB').resize((80, 45))
        bounds = self.last_screen_bbox
        previous_team = team_start_target(previous)
        fresh = Path(previous).with_name('_team_click_guard.png')
        self.screencap(fresh, bring_to_front=True)
        with Image.open(fresh) as source:
            if source.size != size or self.last_screen_bbox != bounds:
                raise RuntimeError('窗口位置或尺寸已变化，取消旧坐标点击，需重新截图定位。')
            after = source.convert('RGB').resize((80, 45))
        target = team_start_target(fresh)
        if target is not None:
            if abs(x-target[0]) > size[0]*.045 or abs(y-target[1]) > size[1]*.02:
                raise RuntimeError('已进入队伍页，拒绝旧页面坐标及角色区域点击；只允许开启挑战。')
        elif previous_team is not None or precise:
            raise RuntimeError('当前新截图未确认开启挑战按钮，未发送点击。')
        elif sum(ImageStat.Stat(ImageChops.difference(before, after)).mean)/3 > 18:
            raise RuntimeError('点击前页面已变化，取消旧坐标点击，需重新定位。')
        return target is not None

    def tap(self, x: int, y: int, *, precise: bool = False, guard_team: bool = False,
            verify_bounds: bool = False, foreground_only: bool = False) -> dict[str, tuple[int, int] | bool]:
        if self._input_stopped():
            return {'cancelled': True}
        self._ensure_window()
        if guard_team:
            precise = self._verify_team_click(x, y, precise=precise) or precise
            if self._input_stopped():
                return {'cancelled': True}
        client_x, client_y = self.screenshot_to_client(x, y)
        screen_x, screen_y = self._screenshot_point_to_desktop(x, y)
        clamped = self._clamp_to_virtual_screen(screen_x, screen_y)
        if precise and clamped != (screen_x, screen_y):
            raise RuntimeError('精确点击目标超出屏幕范围，未发送点击。')
        screen_x, screen_y = clamped
        before = self.cursor_position()
        if foreground_only:
            if not self.is_foreground():
                return {'cancelled': True}
        else:
            self._focus_window()
        moved, input_x, input_y, move_method = self._set_cursor_with_dpi_fallback(screen_x, screen_y)
        time.sleep(0.08)
        after_move = self.cursor_position()
        if precise and (not moved or abs(after_move[0]-screen_x) > 4 or abs(after_move[1]-screen_y) > 4):
            raise ClickTargetChanged('光标未落在目标中心，未发送点击。')
        if precise and self._input_stopped():
            return {'cancelled': True}
        if verify_bounds and self._client_bbox() != self.last_screen_bbox:
            raise ClickTargetChanged('点击前窗口已移动，未发送点击。')
        if foreground_only and not self.is_foreground():
            return {'cancelled': True}
        self._send_mouse_button(MOUSEEVENTF_LEFTDOWN)
        time.sleep(0.08)
        self._send_mouse_button(MOUSEEVENTF_LEFTUP)
        # The input API already reports send failures. Unconditionally following
        # a successful click with mouse_event and PostMessage clicks can toggle
        # speed repeatedly or also hit the newly opened page.
        after_click = self.cursor_position()
        return {
            "target": (screen_x, screen_y),
            "input": (input_x, input_y),
            "method": move_method,
            "client": (client_x, client_y),
            "capture": self.last_capture_size or (-1, -1),
            "bbox": self.last_screen_bbox or (-1, -1, -1, -1),
            "before": before,
            "after_move": after_move,
            "after_click": after_click,
            "set_cursor_ok": moved,
        }

    def screenshot_to_client(self, x: int, y: int) -> tuple[int, int]:
        if not self.last_capture_size:
            return x, y
        capture_width, capture_height = self.last_capture_size
        client_width, client_height = self.client_size()
        if capture_width <= 0 or capture_height <= 0:
            return x, y
        mapped_x = int(round(x * client_width / capture_width))
        mapped_y = int(round(y * client_height / capture_height))
        return mapped_x, mapped_y

    def screenshot_to_screen(self, x: int, y: int) -> tuple[int, int]:
        if not self.last_capture_size or not self.last_screen_bbox:
            return self._client_to_screen(x, y)
        capture_width, capture_height = self.last_capture_size
        left, top, right, bottom = self.last_screen_bbox
        screen_width = right - left
        screen_height = bottom - top
        if capture_width <= 0 or capture_height <= 0:
            return self._client_to_screen(x, y)
        return (
            int(round(left + x * screen_width / capture_width)),
            int(round(top + y * screen_height / capture_height)),
        )

    def _screenshot_point_to_desktop(self, x: int, y: int) -> tuple[int, int]:
        if self.last_screen_bbox and self.last_capture_size:
            left, top, right, bottom = self.last_screen_bbox
            capture_width, capture_height = self.last_capture_size
            if capture_width > 0 and capture_height > 0:
                return (
                    int(round(left + x * (right - left) / capture_width)),
                    int(round(top + y * (bottom - top) / capture_height)),
                )
        if self.base_size:
            client_width, client_height = self.client_size()
            base_width, base_height = self.base_size
            return self._client_to_screen(
                int(round(x * client_width / base_width)),
                int(round(y * client_height / base_height)),
            )
        return self._client_to_screen(x, y)

    def swipe(self, x: int, y: int, x2: int, y2: int, duration_ms: int) -> None:
        if self._input_stopped():
            return
        self._ensure_window()
        x, y = self.screenshot_to_client(x, y)
        x2, y2 = self.screenshot_to_client(x2, y2)
        sx, sy = self._client_to_screen(x, y)
        ex, ey = self._client_to_screen(x2, y2)
        self._focus_window()
        event = getattr(self, '_input_cancel_event', None)
        try:
            if self._input_stopped():
                return
            user32.SetCursorPos(sx, sy)
            self._send_mouse_button(MOUSEEVENTF_LEFTDOWN)
            steps = max(4, int(duration_ms/30))
            for index in range(1, steps+1):
                if self._input_stopped():
                    break
                fraction = index/steps
                user32.SetCursorPos(int(sx+(ex-sx)*fraction), int(sy+(ey-sy)*fraction))
                delay = duration_ms/steps/1000
                event.wait(delay) if event is not None else time.sleep(delay)
        finally:
            self._send_mouse_button(MOUSEEVENTF_LEFTUP)

    def drag_rotating(self, source: tuple[int, int], target: tuple[int, int], turns: int) -> None:
        """Drag an activity tile and rotate it while the left button is held."""
        self._ensure_window()
        self._focus_window()
        event = getattr(self, '_input_cancel_event', None)

        def check():
            if self._input_stopped() or user32.GetForegroundWindow() != self.hwnd:
                raise RuntimeError("方块拖动已停止：鸣潮窗口失去焦点或任务已停止。")

        def wait(delay):
            event.wait(delay) if event is not None else time.sleep(delay)
            check()

        def move(point):
            check()
            if not user32.SetCursorPos(*self._client_to_screen(*self.screenshot_to_client(*point))):
                raise RuntimeError("无法移动鼠标到鸣潮窗口。")

        x, y = source
        move(source)
        try:
            self._send_mouse_button(MOUSEEVENTF_LEFTDOWN)
            wait(.10)
            move((x - 16, y))
            wait(.18)
            move((x - 32, y))
            wait(.12)
            for _ in range(turns):
                self._send_mouse_button(MOUSEEVENTF_RIGHTDOWN)
                try:
                    wait(.035)
                finally:
                    self._send_mouse_button(MOUSEEVENTF_RIGHTUP)
                wait(.19)
            move(target)
            wait(.18)
            move((target[0] + 1, target[1]))
            wait(.12)
        finally:
            self._send_mouse_button(MOUSEEVENTF_LEFTUP)

    def text(self, value: str) -> None:
        raise RuntimeError("PC 客户端模式暂不支持自动输入文字。")

    def client_size(self) -> tuple[int, int]:
        self._ensure_window()
        rect = RECT()
        if not user32.GetClientRect(self.hwnd, ctypes.byref(rect)):
            raise RuntimeError("无法读取窗口分辨率。")
        return rect.right - rect.left, rect.bottom - rect.top

    def _ensure_window(self) -> None:
        if self.hwnd and user32.IsWindow(self.hwnd):
            return
        self.hwnd = self._find_window()

    def _find_window(self) -> int:
        candidates: list[tuple[int, str, int, int, str]] = []
        rejected_sizes: list[tuple[int, int]] = []
        current_pid = os.getpid()

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def enum_proc(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == current_pid:
                    return True
                title = self._window_title(hwnd)
                if not title:
                    return True
                match_kind = self._title_match_kind(title, self.title_keywords)
                if match_kind == "none":
                    return True
                width, height = self._window_client_size(hwnd)
                if not self._is_plausible_game_size(width, height):
                    rejected_sizes.append((width, height))
                    return True
                class_name = self._window_class_name_for(hwnd)
                candidates.append((hwnd, match_kind, width, height, class_name))
            return True

        user32.EnumWindows(enum_proc, 0)
        if not candidates:
            attempted = "、".join(self.title_keywords)
            if rejected_sizes:
                sizes = "、".join(f"{width}x{height}" for width, height in sorted(set(rejected_sizes)))
                raise RuntimeError(
                    f"找到了同名小窗口（{sizes}），但它不是游戏画面。"
                    f"请确认国服或国际服 Steam 游戏已完成启动，而不是只打开启动器。"
                )
            raise RuntimeError(f"没有找到游戏窗口（已尝试：{attempted}）。请先打开国服或国际服 Steam PC 客户端。")
        candidates.sort(
            key=lambda candidate: self._candidate_sort_key(
                candidate[1], candidate[2], candidate[3], candidate[4]
            ),
            reverse=True,
        )
        return candidates[0][0]

    @staticmethod
    def _window_client_size(hwnd: int) -> tuple[int, int]:
        rect = RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return 0, 0
        return rect.right - rect.left, rect.bottom - rect.top

    @staticmethod
    def _is_plausible_game_size(width: int, height: int) -> bool:
        minimum_width, minimum_height = MIN_GAME_CLIENT_SIZE
        return width >= minimum_width and height >= minimum_height

    @staticmethod
    def _candidate_sort_key(match_kind: str, width: int, height: int, class_name: str) -> tuple[int, int, int]:
        return (
            1 if class_name == "UnrealWindow" else 0,
            1 if match_kind == "exact" else 0,
            width * height,
        )

    @staticmethod
    def _expand_title_keywords(value: str) -> tuple[str, ...]:
        normalized = value.strip()
        if normalized.casefold() in AUTO_TITLE_KEYWORDS:
            return DEFAULT_GAME_WINDOW_TITLES
        keywords = tuple(
            part.strip()
            for part in normalized.replace("，", ",").replace("；", ";").replace("/", "|").replace(",", "|").replace(";", "|").split("|")
            if part.strip()
        )
        return keywords or DEFAULT_GAME_WINDOW_TITLES

    @staticmethod
    def _title_match_kind(title: str, keywords: tuple[str, ...]) -> str:
        folded_title = title.strip().casefold()
        folded_keywords = tuple(keyword.strip().casefold() for keyword in keywords if keyword.strip())
        if folded_title in folded_keywords:
            return "exact"
        if any(keyword in folded_title for keyword in folded_keywords):
            return "partial"
        return "none"

    @staticmethod
    def _window_title(hwnd: int) -> str:
        length = user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        return buffer.value

    def _client_bbox(self) -> tuple[int, int, int, int]:
        width, height = self.client_size()
        left_top = self._client_to_screen(0, 0)
        return (left_top[0], left_top[1], left_top[0] + width, left_top[1] + height)

    def _client_to_screen(self, x: int, y: int) -> tuple[int, int]:
        point = POINT(int(x), int(y))
        if not user32.ClientToScreen(self.hwnd, ctypes.byref(point)):
            raise RuntimeError("窗口坐标转换失败。")
        return point.x, point.y

    def _click_to_screen(self, x: int, y: int) -> tuple[int, int]:
        if self.last_capture_size and self.last_screen_bbox:
            return self.screenshot_to_screen(x, y)
        return self._client_to_screen(x, y)

    @staticmethod
    def _clamp_to_virtual_screen(x: int, y: int) -> tuple[int, int]:
        left = user32.GetSystemMetrics(76)
        top = user32.GetSystemMetrics(77)
        width = user32.GetSystemMetrics(78)
        height = user32.GetSystemMetrics(79)
        if width <= 0 or height <= 0:
            return x, y
        return (
            max(left, min(x, left + width - 1)),
            max(top, min(y, top + height - 1)),
        )

    def _set_cursor_with_dpi_fallback(self, x: int, y: int) -> tuple[bool, int, int, str]:
        if self._input_stopped():
            return False, x, y, 'cancelled'
        candidates = [(x, y)]
        scale = self._dpi_scale()
        if scale and abs(scale - 1.0) > 0.01:
            candidates.append((int(round(x / scale)), int(round(y / scale))))
        if self.last_screen_bbox:
            left, top, _right, _bottom = self.last_screen_bbox
            if scale and abs(scale - 1.0) > 0.01:
                candidates.append((int(round(left / scale + (x - left) / scale)), int(round(top / scale + (y - top) / scale))))

        seen: set[tuple[int, int]] = set()
        for candidate_x, candidate_y in candidates:
            point = (candidate_x, candidate_y)
            if point in seen:
                continue
            seen.add(point)
            if self._send_absolute_move(candidate_x, candidate_y):
                return True, candidate_x, candidate_y, "SendInputAbsolute"
            try:
                if user32.SetPhysicalCursorPos(candidate_x, candidate_y):
                    return True, candidate_x, candidate_y, "SetPhysicalCursorPos"
            except Exception:
                pass
            if user32.SetCursorPos(candidate_x, candidate_y):
                return True, candidate_x, candidate_y, "SetCursorPos"
        return False, x, y, "failed"

    def _send_absolute_move(self, x: int, y: int) -> bool:
        if self._input_stopped():
            return False
        left = user32.GetSystemMetrics(76)
        top = user32.GetSystemMetrics(77)
        width = user32.GetSystemMetrics(78)
        height = user32.GetSystemMetrics(79)
        if width <= 1 or height <= 1:
            return False
        absolute_x = int(round((x - left) * 65535 / (width - 1)))
        absolute_y = int(round((y - top) * 65535 / (height - 1)))
        move = INPUT(
            type=INPUT_MOUSE,
            union=INPUT_UNION(
                mi=MOUSEINPUT(
                    absolute_x,
                    absolute_y,
                    0,
                    MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                    0,
                    0,
                )
            ),
        )
        sent = user32.SendInput(1, ctypes.byref(move), ctypes.sizeof(move))
        time.sleep(0.05)
        current = self.cursor_position()
        return sent == 1 and abs(current[0] - x) <= 2 and abs(current[1] - y) <= 2

    def _dpi_scale(self) -> float:
        try:
            dpi = user32.GetDpiForWindow(self.hwnd)
            if dpi:
                return dpi / 96.0
        except Exception:
            pass
        return 1.0

    @staticmethod
    def cursor_position() -> tuple[int, int]:
        point = POINT()
        if not user32.GetCursorPos(ctypes.byref(point)):
            return (-1, -1)
        return point.x, point.y

    def _focus_window(self) -> None:
        if self._input_stopped():
            return None
        if user32.GetForegroundWindow() == self.hwnd and not user32.IsIconic(self.hwnd):
            return
        user32.ShowWindow(self.hwnd, SW_RESTORE)
        foreground = user32.GetForegroundWindow()
        current_thread = kernel32.GetCurrentThreadId()
        target_thread = user32.GetWindowThreadProcessId(self.hwnd, None)
        foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
        if foreground_thread:
            user32.AttachThreadInput(current_thread, foreground_thread, True)
        if target_thread:
            user32.AttachThreadInput(current_thread, target_thread, True)
        try:
            user32.BringWindowToTop(self.hwnd)
            user32.SetActiveWindow(self.hwnd)
            user32.SetForegroundWindow(self.hwnd)
            time.sleep(0.25)
        finally:
            if target_thread:
                user32.AttachThreadInput(current_thread, target_thread, False)
            if foreground_thread:
                user32.AttachThreadInput(current_thread, foreground_thread, False)

    def _send_mouse_button(self, flag: int, mouse_data: int = 0) -> None:
        with getattr(self, '_input_lock', nullcontext()):
            down_flags = {MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_XDOWN}
            if flag in down_flags and self._input_stopped():
                return
            event = INPUT(type=INPUT_MOUSE, union=INPUT_UNION(mi=MOUSEINPUT(0, 0, mouse_data, flag, 0, 0)))
            sent = user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(event))
            if sent != 1:
                raise RuntimeError("鼠标点击发送失败。")
            held = getattr(self, '_held_mouse', None)
            if held is not None:
                inverse = {MOUSEEVENTF_LEFTUP: MOUSEEVENTF_LEFTDOWN,
                           MOUSEEVENTF_RIGHTUP: MOUSEEVENTF_RIGHTDOWN,
                           MOUSEEVENTF_MIDDLEUP: MOUSEEVENTF_MIDDLEDOWN,
                           MOUSEEVENTF_XUP: MOUSEEVENTF_XDOWN}
                if flag in down_flags:
                    held.add((flag, mouse_data))
                elif flag in inverse:
                    held.discard((inverse[flag], mouse_data))

    def _post_client_click(self, x: int, y: int) -> None:
        if self._input_stopped():
            return None
        lparam = (int(y) << 16) | (int(x) & 0xFFFF)
        user32.PostMessageW(self.hwnd, WM_LBUTTONDOWN, 1, lparam)
        user32.PostMessageW(self.hwnd, WM_LBUTTONUP, 0, lparam)
