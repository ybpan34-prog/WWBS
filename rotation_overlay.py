"""A small, non-activating HUD for the actual combat action."""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass, replace
from functools import lru_cache
from math import ceil, floor
import os
from pathlib import Path
import sys
from time import monotonic

from PIL import Image, ImageDraw, ImageFont

from character_portraits import portrait, rotation_characters
from combat_rotation import ACTION_SPECS, SLOT_NAMES, SWITCH_ACTIONS
from rain_effect import premultiplied_bgra
from rain_overlay import LayeredRainSurface
from rotation_capture import close_window, present_window, register_window
from windows_client import POINT, RECT, user32


def action_title(module):
    kind, value = module["kind"], module["value"]
    actions = {"skill_count": "施放技能", "ultimate_count": "施放大招", "echo_count": "施放声骸"}
    if kind in actions:
        action = actions[kind]
        return f"{action} {value:g} 次"
    title = ACTION_SPECS[kind][0].replace(" N ", f" {value:g} ")
    if kind in ("skill_hold", "approach"):
        return f"{title} {value:g} 秒"
    return title


@dataclass(frozen=True)
class RotationFrame:
    cards: tuple
    index: int
    active: bool = True
    idle: tuple | None = None

    @property
    def start(self):
        return max(0, min(self.index-2, len(self.cards)-5))

    def following(self, previous, *, resting=False):
        if self.idle is not None and previous is not None and previous.cards is self.cards:
            return replace(self, index=previous.index, active=False, idle=None if resting else self.idle)
        return replace(self, active=self.active and not resting, idle=None if resting else self.idle)


def rotation_strip(preset):
    names = rotation_characters(preset["name"])
    ordered = [item for slot in preset["slot_order"] for item in preset["modules"] if item["slot"] == slot]

    def describe(item):
        slot = SWITCH_ACTIONS.get(item["kind"], item["slot"])
        return action_title(item), slot, names[slot-1] if slot <= len(names) else None

    cards = tuple(describe(item) for item in ordered if item["kind"] != "idle_attack")
    strips = {}
    index = 0
    for item in ordered:
        if item["kind"] == "idle_attack":
            strips[item["id"]] = RotationFrame(cards, min(index, max(0, len(cards)-1)), False, describe(item))
        else:
            strips[item["id"]] = RotationFrame(cards, index)
            index += 1
    return strips


def foreground_client(hwnd):
    if not hwnd or user32.GetForegroundWindow() != hwnd:
        return None
    area, point = RECT(), POINT()
    handle = wintypes.HWND(hwnd)
    if not user32.GetClientRect(handle, ctypes.byref(area)) or not user32.ClientToScreen(handle, ctypes.byref(point)):
        return None
    return point.x, point.y, area.right, area.bottom


@lru_cache(maxsize=8)
def _font(size, bold=False):
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    paths = ("msyhbd.ttc", "msyh.ttc", "simsun.ttc") if bold else ("msyh.ttc", "simsun.ttc")
    for name in paths:
        try:
            return ImageFont.truetype(str(fonts / name), size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _draw_strip(card_size, gap, sizes, frame, start, badge, badge_active):
    width, height = card_size
    strip = Image.new("RGBA", sizes)
    for index in range(max(0, floor(start)), min(len(frame.cards), ceil(start)+5)):
        card = _draw_card(card_size, *frame.cards[index], active=frame.active and index == frame.index)
        strip.alpha_composite(card, dest=(round((index-start)*(width+gap)), 0))
    if badge is not None:
        badge_height = sizes[1] - height - gap
        if badge_height > 0:
            status = _draw_idle_badge(card_size[0], badge_height, badge, badge_active)
            strip.alpha_composite(status, dest=((sizes[0]-status.width)//2, height+gap if frame.cards else 0))
    return premultiplied_bgra(strip)


@lru_cache(maxsize=48)
def _draw_idle_badge(width, height, idle, active):
    _, slot, name = idle
    image = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((1, 1, width-2, height-2), radius=height//2, fill="#132333e8", outline="#536878")
    radius = max(2, height//11)
    middle = height//2
    dot_x = width-middle
    draw.ellipse((dot_x-radius, middle-radius, dot_x+radius, middle+radius),
                 fill="#84ead3" if active else "#607482")
    x = max(6, height//3)
    if name:
        side = max(12, height-6)
        avatar = portrait(name, side)
        if avatar is not None:
            image.alpha_composite(avatar, (x, (height-side)//2))
            x += side+4
    font = _font(max(8, round(height*.46)))
    title = f"空闲普攻 · {SLOT_NAMES[slot]}"
    if name and font.getlength(f"{title} · {name}") < dot_x-x-radius-4:
        title += f" · {name}"
    draw.text((x, middle), title, font=font, fill="#e0e9ee", anchor="lm")
    return image


@lru_cache(maxsize=128)
def _draw_card(sizes, title, slot, character, *, active):
    width, height = sizes
    image = Image.new("RGBA", sizes)
    draw = ImageDraw.Draw(image)
    scale = height / 68
    draw.rounded_rectangle((1, 1, width-2, height-2), radius=round(11*scale),
                           fill="#101d2af5", outline="#84ead3" if active else "#546e81",
                           width=max(1, round(scale * (2 if active else 1))))
    x = round(12*scale)
    if character:
        avatar_size = round(42*scale)
        avatar = portrait(character, avatar_size)
        if avatar is not None:
            image.alpha_composite(avatar, (x, (height-avatar_size)//2))
            x += avatar_size + round(9*scale)
    context = SLOT_NAMES[slot] + (f" · {character}" if character else "")
    for label, row, size, color in ((context, 13, 12, "#acd4dc"), (title, 34, 18, "#f5fffd")):
        point = max(8, round(size*scale))
        font = _font(point, row == 34)
        while point > 8 and font.getlength(label) > width-x-round(8*scale):
            point -= 1
            font = _font(point, row == 34)
        draw.text((x, round(row*scale)), label, font=font, fill=color, anchor="lt")
    if not active:
        image.putalpha(image.getchannel("A").point(lambda alpha: alpha*55//100))
    return image


@lru_cache(maxsize=16)
def _draw_toggle(side, enabled):
    image = Image.new("RGBA", (side, side))
    draw = ImageDraw.Draw(image)
    color = "#84ead3" if enabled else "#bdc9d7"
    draw.rounded_rectangle((1, 1, side-2, side-2), radius=side//4, fill="#101d2af5", outline=color)
    inset = side//4
    draw.arc((inset, inset, side-inset-1, side-inset-1), -53, 233, fill=color, width=max(1, side//14))
    draw.line((side//2, inset-1, side//2, side//2), fill=color, width=max(1, side//14))
    return premultiplied_bgra(image)


class RotationOverlay:
    SCROLL_SECONDS = .16
    IDLE_GRACE_SECONDS = .28

    def __init__(self, on_toggle):
        self.on_toggle = on_toggle
        self.surface = None
        self.button = None
        self.frame = None
        self.pixels = None
        self.position = None
        self.button_state = None
        self.timeline = None
        self.scroll_from = self.scroll_target = self.scroll_started = 0.
        self.idle_badge = None
        self.idle_seen_at = float("-inf")

    def _scroll_position(self, now):
        t = min(1., max(0., (now-self.scroll_started)/self.SCROLL_SECONDS))
        eased = t*t*(3-2*t)
        return self.scroll_from + (self.scroll_target-self.scroll_from)*eased

    @property
    def scrolling(self):
        return (self.surface is not None and self.surface.visible
                and self.scroll_from != self.scroll_target
                and monotonic()-self.scroll_started < self.SCROLL_SECONDS)

    def _follow(self, frame, now, snap):
        if self.timeline is not frame.cards:
            self.timeline = frame.cards
            self.idle_badge = None
            self.idle_seen_at = float("-inf")
            snap = True
        if frame.idle is not None:
            self.idle_badge, self.idle_seen_at = frame.idle, now
        target = frame.start
        if snap:
            self.scroll_from = self.scroll_target = target
        elif target != self.scroll_target:
            position = self._scroll_position(now)
            # Explicit switches and repeats can skip several cards. Keep the scroll local.
            self.scroll_from = max(target-1.5, min(target+1.5, position))
            self.scroll_target = target
            self.scroll_started = now
        return self._scroll_position(now)

    def update(self, hwnd, strip, *, enabled=True):
        client = foreground_client(hwnd)
        if client is None or client[2] < 320 or client[3] < 240:
            for window in (self.surface, self.button):
                if window is not None:
                    window.hide()
            return
        left, top, game_width, game_height = client
        now = monotonic()
        scale = min(1.4, max(.52, game_height / 1080), game_width / 1135)
        card_size = round(209*scale), round(68*scale)
        gap, side = max(3, round(6*scale)), max(20, round(29*scale))
        columns = max(1, min(5, len(strip.cards)))
        badge_height = max(15, round(26*scale))
        sizes = (columns*(card_size[0]+gap)-gap, card_size[1]+gap+badge_height)
        position = (left + (game_width-sizes[0])//2, top + round(game_height*.30))
        button_position = (min(left+game_width-side, position[0]+sizes[0]+gap), position[1])

        if enabled:
            if self.surface is None or self.surface.rectangle[2:] != sizes:
                if self.surface is not None:
                    close_window(self.surface)
                self.surface = self._window(position, sizes)
                self.frame = None
            start = self._follow(strip, now, snap=not self.surface.visible)
            badge_active = now-self.idle_seen_at < self.IDLE_GRACE_SECONDS
            frame = (card_size, gap, strip, round(start*(card_size[0]+gap)), self.idle_badge, badge_active)
            if self.frame != frame:
                self.pixels = _draw_strip(card_size, gap, sizes, strip, start, self.idle_badge, badge_active)
            if self.frame != frame or self.position != position or not self.surface.visible:
                present_window(self.surface, self.pixels, position)
                self.frame, self.position = frame, position
        elif self.surface is not None:
            self.surface.hide()

        if self.button is None or self.button.rectangle[2:] != (side, side):
            if self.button is not None:
                close_window(self.button)
            self.button = self._window(button_position, (side, side), self.on_toggle)
            self.button_state = None
        button_state = (button_position, enabled)
        if self.button_state != button_state or not self.button.visible:
            present_window(self.button, _draw_toggle(side, enabled), button_position)
            self.button_state = button_state

    @staticmethod
    def _window(position, sizes, on_click=None):
        if sys.getwindowsversion().build < 19041:
            raise OSError("系统不支持将悬浮窗从游戏截图中排除")
        title = "WWBS 战斗提示开关" if on_click else "WWBS 战斗排轴提示"
        window = LayeredRainSurface((*position, *sizes), exclude_capture=False, title=title, on_click=on_click)
        if not register_window(window):
            close_window(window)
            raise OSError("无法从游戏截图中排除悬浮窗")
        return window

    def close(self):
        if self.surface is not None:
            close_window(self.surface)
            self.surface = None
        if self.button is not None:
            close_window(self.button)
            self.button = None
        self.frame = self.pixels = self.position = None
        self.button_state = None
        self.timeline = None
