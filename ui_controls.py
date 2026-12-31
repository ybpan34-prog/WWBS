"""Shared rounded controls for WWBS pages and application dialogs."""
import tkinter as tk
import ctypes
from ctypes import wintypes
import re
import time
import weakref
from tkinter import font as tkfont
from functools import lru_cache
from math import cos, sin, pi


def work_area(owner):
    try:
        class MonitorInfo(ctypes.Structure):
            _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT),
                        ('work', wintypes.RECT), ('flags', wintypes.DWORD)]
        user32 = ctypes.windll.user32
        user32.MonitorFromWindow.restype = wintypes.HANDLE
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        monitor = user32.MonitorFromWindow(owner.winfo_id(), 2)
        info = MonitorInfo()
        info.size = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
            return info.work.left, info.work.top, info.work.right, info.work.bottom
    except (AttributeError, OSError, TypeError):
        pass
    return (owner.winfo_vrootx(), owner.winfo_vrooty(),
            owner.winfo_vrootx()+owner.winfo_vrootwidth(),
            owner.winfo_vrooty()+owner.winfo_vrootheight()-40)


class CenteredToplevel(tk.Toplevel):
    """Center application dialogs before their first visible frame."""
    def __init__(self, master=None, **options):
        self._requested_size = None
        super().__init__(master, **options)
        self.withdraw()
        self.after_idle(self._center_first_frame)

    def geometry(self, value=None):
        if value and (match := re.match(r'(\d+)x(\d+)', value)):
            self._requested_size = tuple(map(int, match.groups()))
        return super().geometry(value)

    wm_geometry = geometry

    def _center_first_frame(self):
        try:
            if not self.winfo_exists():
                return
            if getattr(self, '_centered_by_app', False):
                return
            if self.overrideredirect():  # Drag cards follow the pointer.
                self.deiconify()
                return
            # Packer requests are queued after construction of this window.
            # Resolve them before measuring, while it is still withdrawn.
            self.update_idletasks()
            if not self.winfo_exists():
                return
            owner = self.master.winfo_toplevel()
            self.transient(owner)
            left, top, right, bottom = work_area(owner)
            decoration = max(32, owner.winfo_rooty()-owner.winfo_y())
            requested = self._requested_size or (self.winfo_reqwidth(), self.winfo_reqheight())
            width, height = max(requested[0], self.winfo_reqwidth()), max(requested[1], self.winfo_reqheight())
            maximum_width, maximum_height = max(1, right-left-32), max(1, bottom-top-decoration-32)
            minimum_width, minimum_height = self.minsize()
            self.minsize(min(minimum_width, maximum_width), min(minimum_height, maximum_height))
            width, height = min(width, maximum_width), min(height, maximum_height)
            x = max(left+16, min(owner.winfo_x()+(owner.winfo_width()-width)//2, right-width-16))
            y = max(top+16, min(owner.winfo_y()+(owner.winfo_height()-height)//2, bottom-height-decoration-16))
            super().geometry(f'{width}x{height}{x:+d}{y:+d}')
            self.deiconify()
        except tk.TclError:
            pass


class ParentDialogs:
    """Supply the main window as the owner of otherwise unparented native dialogs."""
    def __init__(self, module):
        self.module = module

    def __getattr__(self, name):
        value = getattr(self.module, name)
        if not callable(value) or not name.startswith(('ask', 'show')):
            return value
        def invoke(*args, **options):
            owner = tk._default_root
            if owner is not None and 'parent' not in options:
                options['parent'] = owner
            return value(*args, **options)
        return invoke


def _redraw_native_window(root):
    """Invalidate the complete native window, including all Tk child surfaces."""
    try:
        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        hwnd = user32.GetAncestor(root.winfo_id(), 2) or root.winfo_id()
        user32.RedrawWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        user32.RedrawWindow.restype = wintypes.BOOL
        # Invalidate all children without erasing their backing surfaces first.
        # INVALIDATE | ALLCHILDREN | UPDATENOW | FRAME
        return bool(user32.RedrawWindow(hwnd, None, None, 0x581))
    except (AttributeError, OSError, TypeError, tk.TclError):
        return False


class RestoreRedraw:
    """Repaint after a real minimize/restore, without rebuilding UI or task state."""
    def __init__(self, root, on_restore=lambda: None):
        self.root = root
        self.on_restore = on_restore
        self.unmapped = False
        self.generation = 0
        self.paint_count = 0
        root.bind('<Unmap>', self._unmap, add='+')
        root.bind('<Map>', self._map, add='+')

    def _unmap(self, event):
        if event.widget is self.root:
            self.generation += 1
            self.unmapped = bool(getattr(self.root, '_main_frame_ready', False))

    def _map(self, event):
        if event.widget is not self.root or not self.unmapped:
            return
        self.unmapped = False
        generation = self.generation
        self.root.after_idle(lambda: self._paint(generation))
        self.root.after(140, lambda: self._paint(generation))

    def _paint(self, generation, *, restoring=True):
        try:
            if generation != self.generation or not self.root.winfo_exists() or not self.root.winfo_ismapped():
                return
            if self.root.state() in ('iconic', 'withdrawn'):
                return
            # Tk's retained Canvas content and PhotoImages stay intact. Ask Tk
            # and Win32 to expose every visible child instead of reloading tabs.
            pending = [self.root]
            while pending:
                widget = pending.pop()
                if widget.winfo_ismapped():
                    widget.event_generate('<Expose>', when='now')
                    pending.extend(widget.winfo_children())
            self.root.update_idletasks()
            _redraw_native_window(self.root)
            try:
                if restoring:
                    self.on_restore()
            except (tk.TclError, OSError):
                pass  # A preview file may be getting replaced by the worker.
            self.paint_count += 1
        except tk.TclError:
            return


def show_ready_main_window(root, on_ready=lambda: None, on_restore=lambda: None):
    """Lay out the withdrawn window and map it as an ordinary opaque window."""
    root.update_idletasks()
    if not hasattr(root, '_restore_redraw'):
        root._restore_redraw = RestoreRedraw(root, on_restore)
    root.deiconify()
    # Mapping delivers native Map/Expose events as well as Tk idle redraws.
    # Idle-only flushing leaves child controls unpainted on Windows.
    root.update()
    root.update_idletasks()

    redraw = root._restore_redraw
    generation = redraw.generation
    redraw._paint(generation, restoring=False)
    root._main_frame_ready = True
    root.after(140, lambda: redraw._paint(generation, restoring=False))
    on_ready()


_FONT_CACHE = weakref.WeakKeyDictionary()


def cached_font(widget, family='Microsoft YaHei UI', size=10, weight='normal'):
    owner = widget.nametowidget('.')
    cache = _FONT_CACHE.setdefault(owner, {})
    key = (family, int(size), weight)
    font = cache.get(key)
    if font is None:
        font = tkfont.Font(root=owner, family=family, size=int(size), weight=weight)
        cache[key] = font
    return font


def cached_measure(font, text):
    table = getattr(font, '_wwbs_measure', None)
    if table is None:
        table = {}
        font._wwbs_measure = table
    width = table.get(text)
    if width is None:
        width = font.measure(text)
        if len(table) < 512:
            table[text] = width
    return width


def cached_linespace(font):
    value = getattr(font, '_wwbs_linespace', None)
    if value is None:
        value = font.metrics('linespace')
        font._wwbs_linespace = value
    return value


@lru_cache(maxsize=64)
def _round_arc(radius):
    return tuple((radius*cos(i*pi/16), radius*sin(i*pi/16)) for i in range(9))


def paint_round_points(x0, y0, x1, y1, radius):
    # Coordinates are half-open like a widget's width/height. Polygon fills
    # include their right/bottom boundary, so keep it inside the final pixel;
    # otherwise the inner fill covers the outer border on those two sides.
    x1, y1 = max(x0, x1-1), max(y0, y1-1)
    radius = min(radius, max(0, (x1-x0)/2), max(0, (y1-y0)/2))
    # One closed surface avoids seams where stroked rectangles and circles used
    # to overlap, especially along the one-pixel right/bottom border.
    # Sample real circular arcs with the original radius. Tk's smoothed polygon
    # shrinks the effective corner radius and makes these controls look square.
    points = []
    arc = _round_arc(radius)
    for cx, cy, sx, sy in ((x1-radius, y0+radius, 1, -1),
                          (x1-radius, y1-radius, 1, 1),
                          (x0+radius, y1-radius, -1, 1),
                          (x0+radius, y0+radius, -1, -1)):
        quadrant = reversed(arc) if sx*sy < 0 else arc
        for dx, dy in quadrant:
            points.extend((cx+sx*dx, cy+sy*dy))
    return points


def paint_round(canvas, x0, y0, x1, y1, radius, color):
    return canvas.create_polygon(*paint_round_points(x0, y0, x1, y1, radius),
                                 fill=color, outline='', tags='shape')


def on_accent(color):
    """Choose readable text on a solid accent background."""
    if not color.startswith("#") or len(color) != 7:
        return "#ffffff"
    rgb = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
    channels = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb]
    luminance = sum(value * weight for value, weight in zip(channels, (.2126, .7152, .0722)))
    return "#000000" if luminance > .179 else "#ffffff"


class RoundedButton(tk.Canvas):
    def __init__(self, parent, *, colors, text='', command=None, width=130,
                 primary=False, state='normal', font_family='Microsoft YaHei UI', **options):
        self.colors, self.label, self.command = dict(colors), text, command
        self.primary, self.control_state, self.pressed = primary, state, False
        self._focused = False
        font = cached_font(parent, font_family, 10, 'bold' if primary else 'normal')
        self.text_font = font
        req_width = max(width, cached_measure(font, text)+32)
        req_height = max(42, cached_linespace(font)+18)
        self._req_size = (req_width, req_height)
        self._outer_id = None
        self._inner_id = None
        self._text_id = None
        self._last_size = None
        self._last_style = None
        super().__init__(parent, width=req_width, height=req_height,
                         bg=parent.cget('bg'), bd=0, highlightthickness=0,
                         takefocus=True, cursor='hand2')
        self._keep_canvas_style = True
        self._is_rounded_button = True
        self.bind('<Configure>', self._on_configure)
        self.bind('<Enter>', lambda _: self.draw('hover'))
        self.bind('<Leave>', lambda _: self.draw())
        self.bind('<ButtonPress-1>', self.press)
        self.bind('<ButtonRelease-1>', self.release)
        self.bind('<Return>', lambda _: self.invoke())
        self.bind('<space>', lambda _: self.invoke())
        self.bind('<FocusIn>', self._on_focus_in)
        self.bind('<FocusOut>', self._on_focus_out)
        self.draw()

    def _on_configure(self, event):
        self.draw(size=(event.width, event.height))

    def _on_focus_in(self, _event):
        self._focused = True
        self.draw()

    def _on_focus_out(self, _event):
        self._focused = False
        self.draw()

    def configure(self, cnf=None, **options):
        if cnf is None and not options:
            return super().configure()
        options = dict(cnf or {}, **options)
        visual_changed = False
        if 'state' in options:
            new_state = options.pop('state')
            if new_state != self.control_state or self.pressed:
                self.control_state = new_state
                self.pressed = False
                visual_changed = True
        if 'text' in options:
            new_label = options.pop('text')
            if new_label != self.label:
                self.label = new_label
                visual_changed = True
            options.setdefault('width', cached_measure(self.text_font, self.label)+32)
        if 'command' in options:
            self.command = options.pop('command')
        result = super().configure(**options) if options else None
        if 'width' in options or 'height' in options:
            self._req_size = (int(super().cget('width')), int(super().cget('height')))
            visual_changed = True
        if visual_changed:
            self.draw()
        return result

    config = configure

    def cget(self, key):
        if key == 'state':
            return self.control_state
        if key == 'text':
            return self.label
        return super().cget(key)

    def draw(self, phase='default', size=None):
        if size is None:
            width, height = max(1, self.winfo_width()), max(1, self.winfo_height())
        else:
            width, height = max(1, size[0]), max(1, size[1])
        if width <= 1:
            width, height = self._req_size
        c = self.colors
        disabled = self.control_state == 'disabled'
        fill = c['primary'] if self.primary else c['panel']
        if phase == 'hover' and not disabled:
            fill = c['primary_hover'] if self.primary else c['panel_alt']
        if phase == 'pressed' and not disabled:
            fill = c['primary_hover'] if self.primary else c['line_soft']
        edge = c['primary'] if self.primary or self._focused else c['line']
        text_fill = c['muted'] if disabled else on_accent(fill) if self.primary else c['text']
        current_size = (width, height)
        current_style = (fill, edge, self.label, text_fill)
        if current_size == self._last_size and current_style == self._last_style:
            return
        prev_style = self._last_style
        if self._outer_id is None:
            self._outer_id = paint_round(self, 0, 0, width, height, 9, edge)
            self._inner_id = paint_round(self, 1, 1, width-1, height-1, 8, fill)
            self._text_id = self.create_text(width/2, height/2, text=self.label,
                                             font=self.text_font, fill=text_fill)
        else:
            if current_size != self._last_size:
                self.coords(self._outer_id, *paint_round_points(0, 0, width, height, 9))
                self.coords(self._inner_id, *paint_round_points(1, 1, width-1, height-1, 8))
                self.coords(self._text_id, width/2, height/2)
            if prev_style is None or prev_style[1] != edge:
                self.itemconfigure(self._outer_id, fill=edge)
            if prev_style is None or prev_style[0] != fill:
                self.itemconfigure(self._inner_id, fill=fill)
            if prev_style is None or prev_style[2] != self.label or prev_style[3] != text_fill:
                self.itemconfigure(self._text_id, text=self.label, fill=text_fill)
        self._last_size = current_size
        self._last_style = current_style

    def press(self, _event):
        self.pressed = self.control_state != 'disabled'
        if self.pressed:
            self.focus_set()
            self.draw('pressed')

    def release(self, event):
        invoke = self.pressed and 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self.pressed = False
        self.draw('hover')
        if invoke:
            self.invoke()

    def invoke(self):
        if self.control_state != 'disabled' and self.command:
            return self.command()


def _blend_hex(first, second, ratio):
    if not (first.startswith('#') and second.startswith('#') and len(first) == 7 and len(second) == 7):
        return first
    t = max(0., min(1., ratio))
    channels = [round(int(first[i:i+2], 16) + (int(second[i:i+2], 16) - int(first[i:i+2], 16)) * t)
                for i in (1, 3, 5)]
    return f'#{channels[0]:02x}{channels[1]:02x}{channels[2]:02x}'


class ThinScrollbar(tk.Canvas):
    LANE_WIDTH = 12
    REST_WIDTH = 5.0
    HOVER_WIDTH = 9.0
    ANIM_EXPAND_MS = 140
    ANIM_COLLAPSE_MS = 180

    def __init__(self, parent, *, colors, command=None, orient='vertical', width=None):
        lane = self.LANE_WIDTH if width is None else max(int(width), int(self.HOVER_WIDTH)+2)
        super().__init__(parent, width=lane, bd=0, highlightthickness=0,
                         bg=parent.cget('bg'), cursor='hand2')
        self.colors, self.command, self.range = dict(colors), command, (0., 1.)
        self._keep_canvas_style = True
        self._is_thin_scrollbar = True
        self._thumb_id = None
        self._hover = False
        self._dragging = False
        self._thumb_width = self.REST_WIDTH
        self._anim_after = None
        self._anim_from = self.REST_WIDTH
        self._anim_to = self.REST_WIDTH
        self._anim_start = 0.0
        self._anim_duration = self.ANIM_EXPAND_MS / 1000.0
        self.bind('<Configure>', lambda _: self.draw())
        self.bind('<Enter>', self._on_enter)
        self.bind('<Leave>', self._on_leave)
        self.bind('<Button-1>', self._on_press)
        self.bind('<B1-Motion>', self.drag)
        self.bind('<ButtonRelease-1>', self._on_release)
        self.bind('<MouseWheel>', self.wheel)
        self.bind('<Destroy>', self._cancel_animation)

    def configure(self, cnf=None, **options):
        options = dict(cnf or {}, **options)
        if 'command' in options:
            self.command = options.pop('command')
        return super().configure(**options)

    config = configure

    def _cancel_animation(self, _event=None):
        if self._anim_after is not None:
            try:
                self.after_cancel(self._anim_after)
            except tk.TclError:
                pass
            self._anim_after = None

    def _animate_to(self, target_width, duration_ms):
        self._cancel_animation()
        if abs(self._thumb_width - target_width) < 0.05:
            self._thumb_width = target_width
            self.draw()
            return
        self._anim_from = self._thumb_width
        self._anim_to = target_width
        self._anim_start = time.monotonic()
        self._anim_duration = max(0.016, duration_ms / 1000.0)
        self._tick_animation()

    def _tick_animation(self):
        self._anim_after = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        progress = min(1.0, (time.monotonic() - self._anim_start) / self._anim_duration)
        eased = 1.0 - (1.0 - progress) ** 3
        self._thumb_width = self._anim_from + (self._anim_to - self._anim_from) * eased
        self.draw()
        if progress < 1.0:
            self._anim_after = self.after(16, self._tick_animation)

    def _on_enter(self, _event=None):
        self._hover = True
        self._animate_to(self.HOVER_WIDTH, self.ANIM_EXPAND_MS)

    def _on_leave(self, _event=None):
        self._hover = False
        if not self._dragging:
            self._animate_to(self.REST_WIDTH, self.ANIM_COLLAPSE_MS)

    def _on_press(self, event):
        self._dragging = True
        self._animate_to(self.HOVER_WIDTH, self.ANIM_EXPAND_MS)
        self.drag(event)

    def _on_release(self, _event=None):
        self._dragging = False
        if not self._hover:
            self._animate_to(self.REST_WIDTH, self.ANIM_COLLAPSE_MS)

    def set(self, first, last):
        self.range = float(first), float(last)
        self.draw()

    def draw(self):
        first, last = self.range
        height = self.winfo_height()
        width = max(int(super().cget('width')), self.winfo_width())
        hover_ratio = (self._thumb_width - self.REST_WIDTH) / max(0.01, self.HOVER_WIDTH - self.REST_WIDTH)
        fill = _blend_hex(self.colors['line'], self.colors.get('muted', self.colors['line']), hover_ratio * 0.28)
        key = (height, width, round(first, 4), round(last, 4), round(self._thumb_width, 2), fill)
        if getattr(self, '_last_draw_key', None) == key:
            return
        self._last_draw_key = key
        if height <= 1 or last-first >= .999:
            if self._thumb_id is not None:
                self.itemconfigure(self._thumb_id, state='hidden')
            return
        cx = width / 2.0
        pad = max(3.0, self._thumb_width / 2.0 + 1.0)
        y0 = max(pad, first * height)
        y1 = min(height - pad, max(y0 + 24.0, last * height))
        if y1 < y0:
            y0 = y1 = height / 2.0
        if self._thumb_id is None:
            self._thumb_id = self.create_line(
                cx, y0, cx, y1, fill=fill, width=self._thumb_width, capstyle='round'
            )
        else:
            self.coords(self._thumb_id, cx, y0, cx, y1)
            self.itemconfigure(self._thumb_id, fill=fill, width=self._thumb_width, state='normal')

    def drag(self, event):
        first, last = self.range
        visible = min(1., last-first)
        height = max(1, self.winfo_height())
        thumb = max(24, visible*height)
        travel = max(1, height-thumb)
        if self.command:
            self.command('moveto', max(0, min(travel, event.y-thumb/2))/travel*(1-visible))

    def wheel(self, event):
        if self.command:
            self.command('scroll', -3 if event.delta > 0 else 3, 'units')
        return 'break'
