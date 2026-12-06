"""Redeem available event coins from the Wuwu carousel."""

from functools import lru_cache
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time

from PIL import Image, ImageDraw, ImageFont

from tasks.combat_4c_entrance import EntranceFrame
from tasks.models import TaskNeedsReview
from windows_ocr import WindowsOcr


TITLE = (.77, .10, .99, .20)
COINS = (.71, .043, .785, .074)
REDEEM = (.76, .88, .94, .98)
EVENT_NAMES = ("呜呜企划整备", "鸣鸣企划整备")


def _navigation_target(frame):
    if frame.find("推荐活动", region=(.04, .025, .15, .11)):
        entry = frame.find("呜呜企划", "鸣鸣企划", "呜鸥企划", region=(.08, .14, .20, .86))
        return ("呜呜企划·整备", entry.center) if entry else None
    if (frame.find("终端", region=(.04, .02, .14, .11))
            and frame.find("索拉指南", region=(.44, .75, .55, .85))
            and frame.find("先约电台", region=(.69, .26, .80, .34))):
        width, height = frame.image.size
        return "活动", (round(width * .496), round(height * .19))
    return None


@lru_cache(maxsize=2)
def _digit_prefix(height):
    font = ImageFont.truetype(Path(os.environ["SystemRoot"]) / "Fonts" / "segoeui.ttf", round(height * 1.42))
    _, top, right, _ = font.getbbox("48")
    prefix = Image.new("L", (right + 4, height), 255)
    ImageDraw.Draw(prefix).text((0, -top), "48", font=font, fill=0)
    return prefix


def _balance(image, path, ocr, cancelled):
    width, height = image.size
    box = tuple(round(value * size) for value, size in zip(COINS, (width, height, width, height)))
    crop = image.crop(box).convert("L")
    bounds = crop.point(lambda value: 255 if value >= 174 else 0).getbbox()
    if bounds is None:
        return None
    crop = crop.crop(bounds)
    candidates = set()
    for height in (28, 40):
        size = max(1, round(crop.width * height / crop.height)), height
        digits = crop.resize(size).point(lambda value: 0 if value >= 160 else 255)
        # Windows OCR often ignores a lone digit. Prepend two known digits and require them back.
        prefix = _digit_prefix(height)
        canvas = Image.new("L", (prefix.width + digits.width + 28, height + 36), 255)
        canvas.paste(prefix, (14, 18))
        canvas.paste(digits, (14 + prefix.width, 18))
        canvas.convert("RGB").save(path)
        lines = ocr.recognize(path, cancelled=cancelled)
        value = "".join(word["text"] for line in lines for word in line["words"]).strip()
        if re.fullmatch(r"48[0-9]{1,3}", value):
            candidates.add(int(value[2:]))
    return next(iter(candidates)) if len(candidates) == 1 else None


def run_wuwu_post(runner, *, from_terminal=False):
    cancelled = runner.stop_event.is_set
    ocr = WindowsOcr()
    try:
        with TemporaryDirectory(prefix="wwbs-wuwu-") as directory:
            _redeem_post(runner, ocr, Path(directory), cancelled, from_terminal=from_terminal)
    finally:
        ocr.close()


def _redeem_post(runner, ocr, directory, cancelled, *, from_terminal=False):
    screenshot = directory / "screen.png"
    balance_crop = directory / "balance.png"
    last_spent = None
    last_read = None
    clicked_reward = False
    navigating = from_terminal
    opened = set()
    deadline = time.monotonic() + (12 if navigating else 8)
    while not cancelled() and time.monotonic() < deadline:
        if runner._capture_for_matching(screenshot, loading=True) is False:
            runner.stop_event.wait(.20)
            continue
        with Image.open(screenshot) as source:
            image = source.convert("RGB")
        frame = EntranceFrame(image, ocr.recognize(screenshot, cancelled=cancelled))
        event = frame.find(*EVENT_NAMES, region=TITLE)
        if navigating:
            if event:
                navigating = False
                deadline = time.monotonic() + 8
            else:
                target = _navigation_target(frame)
                if target and target[0] not in opened and not cancelled():
                    label, point = target
                    runner.log(f"    已定位「{label}」，打开后复核页面。")
                    runner.controller.tap(*point, precise=True, verify_bounds=True)
                    opened.add(label)
                runner.stop_event.wait(.30)
                continue
        reward = frame.find("获得", "获得奖励", "获得物品", region=(.38, .18, .62, .35))
        dismiss = frame.find("点击空白处关闭", "点击空白处继续", "点击任意处继续", region=(.30, .63, .70, .98))
        if last_spent is not None and reward and dismiss:
            if not clicked_reward and not cancelled():
                runner.controller.tap(round(image.width * .27), dismiss.center[1],
                                      precise=True, verify_bounds=True)
                runner.log("    已关闭奖励弹窗，回到转盘后复核邮币余额。")
                clicked_reward = True
                last_read = None
            runner.stop_event.wait(.35)
            continue

        balance = _balance(image, balance_crop, ocr, cancelled) if event and not reward else None
        action = frame.find("核销呜呜邮币", "核销鸣鸣邮币", "核销呜鸥邮币", region=REDEEM) if event else None
        if (balance is not None and balance == last_read and not cancelled()
                and (last_spent is None or balance == last_spent - 1)):
            if balance == 0:
                runner.log("    已确认呜呜邮币余额为 0。")
                return
            if action:
                if runner.dry_run:
                    runner.log(f"    干运行：当前有 {balance} 枚呜呜邮币。")
                    return
                runner.log(f"    当前剩余 {balance} 枚呜呜邮币，核销一次。")
                runner.controller.tap(*action.center, precise=True, verify_bounds=True)
                last_spent, last_read, clicked_reward = balance, None, False
                deadline = time.monotonic() + 18
                runner.stop_event.wait(.8)
                continue
        last_read = balance
        runner.stop_event.wait(.25)
    if not cancelled():
        if navigating:
            raise TaskNeedsReview("未能从终端进入「呜呜企划·整备」，请确认活动仍开放。")
        if last_spent is None:
            raise TaskNeedsReview("请打开「呜呜企划·整备」转盘页，并确认邮币余额和核销按钮可见。")
        raise TaskNeedsReview("未能确认核销后的余额或奖励页面。已停止，请查看当前游戏画面。")
