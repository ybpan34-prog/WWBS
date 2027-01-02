"""Progress-adaptive automation for Wuthering Waves 「方块对决·命运博弈」."""
from __future__ import annotations

from itertools import combinations
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time

from PIL import Image, ImageOps
import cv2
import numpy as np

from tasks.combat_4c_entrance import EntranceFrame
from tasks.daily_154 import Daily154Navigation
from tasks.dice_duel_solver import choose_move
from tasks.dice_duel_strategy import (
    MatchStrategy,
    WeatherModifiers,
    detect_core_archetype,
    detect_match_mode,
    lookup_match_strategy,
    match_opponent_name,
    weather_modifiers_for,
)
from tasks.dice_duel_vision import (
    BANK_BTN,
    CONFIRM_BTN,
    NEXT_BTN,
    REROLL_BTN,
    ROLL_BTN,
    MarkerDetection,
    choose_best_preset_card,
    exosuit_hud_mode,
    find_dice_waypoint,
    find_first_unbeaten_opponent,
    find_minimap_dice,
    find_overhead_level_badge,
    find_unbeaten_chapter_boss,
    is_exosuit_active,
    is_waypoint_different_layer,
    locate_dice_marker,
    observe_board,
    parse_owned_ratio,
    parse_world_coords,
    plan_best_dice_swaps,
    preset_card_badge_box,
    preset_card_slot_center,
    preset_modal_has_scrollbar,
    read_hp_ratios,
    scale_point,
    scan_equip_grid,
)
from tasks.guide_challenges import _skip_target
from tasks.models import TaskNeedsReview, TaskSafetyStop
from windows_ocr import WindowsOcr


NAME = "方块对决·命运博弈"
TUTORIAL_NEXT_BTN = (1420, 870)
OPPONENT_HP_REGION = (0.68, 0.24, 0.80, 0.31)
TURN_SCORE_REGION = (0.42, 0.74, 0.58, 0.86)


def _extract_first_int(frame: EntranceFrame, region: tuple[float, float, float, float]) -> int | None:
    width, height = frame.image.size
    x1, y1 = width * region[0], height * region[1]
    x2, y2 = width * region[2], height * region[3]
    digits = []
    for line in frame.lines:
        for word in line.get("words", []):
            cx = word.get("x", 0) + word.get("width", 0) / 2
            cy = word.get("y", 0) + word.get("height", 0) / 2
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                digits.append(str(word.get("text", "")))
    match = re.search(r"\d+", "".join(digits))
    return int(match.group(0)) if match else None


def _extract_opponent_hp(frame: EntranceFrame) -> int | None:
    """Extract opponent HP strictly, rejecting truncated readings like '，600' (from '♡ 4600')."""
    width, height = frame.image.size
    x1, y1 = width * OPPONENT_HP_REGION[0], height * OPPONENT_HP_REGION[1]
    x2, y2 = width * OPPONENT_HP_REGION[2], height * OPPONENT_HP_REGION[3]
    chunks: list[str] = []
    for line in frame.lines:
        for word in line.get("words", []):
            cx = word.get("x", 0) + word.get("width", 0) / 2
            cy = word.get("y", 0) + word.get("height", 0) / 2
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                chunks.append(str(word.get("text", "")).strip())
    joined = "".join(chunks).strip()
    # Reject leading punctuation/icon-misread noise (e.g. '，600' where leading '4' of '4600' was lost)
    if not joined or not re.fullmatch(r"\d{3,5}", joined):
        return None
    val = int(joined)
    return val if val >= 50 else None


def _extract_distance_meters(frame: EntranceFrame, region: tuple[float, float, float, float]) -> int | None:
    """Extract a waypoint distance strictly requiring a meter unit ('米' or 'm') to avoid stray digit misreads."""
    width, height = frame.image.size
    x1, y1 = width * region[0], height * region[1]
    x2, y2 = width * region[2], height * region[3]
    chunks: list[str] = []
    for line in frame.lines:
        for word in line.get("words", []):
            cx = word.get("x", 0) + word.get("width", 0) / 2
            cy = word.get("y", 0) + word.get("height", 0) / 2
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                chunks.append(str(word.get("text", "")))
    if not chunks:
        return None
    joined = "".join(chunks)
    match = re.search(r"(\d{1,4})\s*(?:米|m|M)", joined)
    if match:
        val = int(match.group(1))
        if 1 <= val <= 2000:
            return val
    return None


def _find_dialogue_skip_hex(image: Image.Image) -> tuple[int, int] | None:
    """Detect the top-left white skip hexagon '>>|' in NPC dialogue HUD (works over bright sky).

    Requires BOTH the single top-left skip hex AND the 3 evenly spaced top-right dialogue hexes
    (plus the dark bottom subtitle gradient) so overworld/menu HUDs never false-trigger.
    Returns click point in source image pixels, or None.
    """
    w, h = image.size
    if w < 320 or h < 180:
        return None
    arr = np.asarray(image.resize((1920, 1080)) if (w, h) != (1920, 1080) else image.convert("RGB"))
    # Bottom subtitle band uses a dark vignette backdrop (rejects bright menus/overworld).
    sub_band = arr[840:1010, 320:1600].mean(axis=2)
    if float(sub_band.mean()) > 105.0:
        return None

    def _hex_blobs(x1: int, y1: int, x2: int, y2: int, thr: int) -> list[tuple[int, int, int, int, int]]:
        roi = arr[y1:y2, x1:x2]
        mask = ((roi[:, :, 0] > thr) & (roi[:, :, 1] > thr) & (roi[:, :, 2] > thr)).astype(np.uint8) * 255
        # Close thin internal glyph cuts (e.g. '>>|', triangle, eye) into one compact hex component.
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        num, _, stats, cents = cv2.connectedComponentsWithStats(closed)
        out = []
        for i in range(1, num):
            bx, by, bw, bh, area = stats[i]
            if 28 <= bw <= 88 and 28 <= bh <= 88 and 0.60 <= bw / max(1, bh) <= 1.45 and area >= 520:
                out.append((x1 + int(round(cents[i][0])), y1 + int(round(cents[i][1])), int(bw), int(bh), int(area)))
        return sorted(out, key=lambda b: b[0])

    for thr in (232, 224, 200):
        left_hexes = _hex_blobs(35, 22, 165, 118, thr)
        if len(left_hexes) != 1:
            continue
        right_hexes = _hex_blobs(1480, 22, 1875, 118, thr)
        if len(right_hexes) < 3:
            continue
        # Verify 3 evenly spaced (~95px) horizontally aligned top-right hexes.
        for i in range(len(right_hexes) - 2):
            a, b, c = right_hexes[i], right_hexes[i + 1], right_hexes[i + 2]
            d1, d2 = b[0] - a[0], c[0] - b[0]
            if 75 <= d1 <= 125 and 75 <= d2 <= 125 and abs(d1 - d2) <= 16 and max(abs(a[1] - b[1]), abs(b[1] - c[1])) <= 12:
                lx, ly = left_hexes[0][0], left_hexes[0][1]
                return scale_point((lx, ly), w, h)
    return None


def _is_npc_dialogue_hud(image: Image.Image) -> bool:
    """Detect the NPC dialogue HUD (3 top-right hex icons + top-left skip hex, sky-invariant)."""
    if _find_dialogue_skip_hex(image) is not None:
        return True
    w, h = image.size
    if w < 320 or h < 180:
        return False
    arr = np.asarray(image.resize((1920, 1080)) if (w, h) != (1920, 1080) else image.convert("RGB"))
    hits = 0
    bright_hits = 0
    for cx in (1608, 1704, 1800):
        patch = arr[44:86, cx - 22 : cx + 22]
        white_ratio = float(((patch[:, :, 0] > 205) & (patch[:, :, 1] > 205) & (patch[:, :, 2] > 205)).mean())
        if 0.14 <= white_ratio <= 0.96:
            hits += 1
        max_v_ratio = float((patch.max(axis=2) > 215).mean())
        if max_v_ratio >= 0.65:
            bright_hits += 1
    if hits == 3:
        return True
    if bright_hits == 3:
        tl = arr[44:86, 82:126]
        tl_white = float(((tl[:, :, 0] > 200) & (tl[:, :, 1] > 200) & (tl[:, :, 2] > 200)).mean())
        bc = arr[930:1050, 925:995]
        bc_white = float(((bc[:, :, 0] > 205) & (bc[:, :, 1] > 205) & (bc[:, :, 2] > 205)).mean())
        return tl_white >= 0.08 and bc_white >= 0.012
    return False


def _plan_ocr_action(
    frame: EntranceFrame,
    *,
    should_check_equip: bool = False,
    equip_checked: bool = False,
    prefer_esc_dialogue: bool = True,
    skip_npc_challenge: bool = False,
) -> tuple[str, tuple[int, int] | str] | None:
    """Inspect non-board screens via OCR and return (label, point_or_key) to advance progress."""
    w, h = frame.image.size

    # 1. Fast-travel or dialogue-skip confirmation modal
    if frame.find(
        "是否快速旅行",
        "当前位置更接近目标点",
        "完整观看剧情",
        "是否确认跳过",
        "确认跳过",
        "确定跳过",
        region=(0.20, 0.30, 0.80, 0.65),
    ):
        confirm = frame.find("确认", "确定", region=(0.50, 0.56, 0.78, 0.76))
        if confirm:
            label = "确认快速旅行" if frame.find("快速旅行", region=(0.20, 0.30, 0.80, 0.65)) else "确认跳过剧情"
            return (label, confirm.center)

    # 2. Multi-page tutorial overlay ("切换至最后一页后可关闭界面")
    if frame.find("切换至最后一页", region=(0.30, 0.86, 0.70, 0.99)):
        return ("翻页查看规则", scale_point(TUTORIAL_NEXT_BTN, w, h))

    # 3. Formal victory reward / rank-up result screen ("获胜奖励" / "挑战赛结果" -> prefer "下一个对手", fallback "确定")
    if frame.find("获胜奖励", "挑战赛结果", region=(0.35, 0.30, 0.68, 0.74)):
        next_opp = frame.find("下一个对手", region=(0.74, 0.80, 0.98, 0.98))
        if next_opp:
            return ("领取奖励并切换下一个对手", next_opp.center)
        ok_btn = frame.find("确定", region=(0.58, 0.80, 0.98, 0.98))
        if ok_btn:
            return ("领取获胜/晋级奖励", ok_btn.center)

    # 3.5 Equipment adjustment screens (preset-first workflow:
    #     空白方案 -> 新建方案 -> 预设方案 -> max owned (ties: lower, right) -> 应用方案 -> 确定 -> 完成调整 -> 使用方案 -> 右上角退出)
    if frame.find("未拥有全部装备", "自动使用备选替代", region=(0.18, 0.28, 0.82, 0.68)):
        ok_btn = frame.find("确定", "确认", region=(0.50, 0.56, 0.82, 0.78))
        if ok_btn:
            return ("确认使用备选装备方案", ok_btn.center)
    if frame.find("请选择预设方案", region=(0.04, 0.08, 0.36, 0.22)):
        return ("自动选择拥有数最多的预设方案", "pick_best_preset")
    if frame.find("请选择残象徽记", region=(0.04, 0.08, 0.36, 0.22)):
        preset_btn = frame.find("预设方案", region=(0.64, 0.80, 0.84, 0.96))
        return ("点击预设方案", preset_btn.center if preset_btn else scale_point((1407, 958), w, h))
    if frame.find("品质顺序", region=(0.04, 0.84, 0.34, 0.99)) or frame.find("完成调整", region=(0.68, 0.78, 0.96, 0.98)):
        return ("自动装备最高品质方块", "auto_equip_dice")
    if frame.find("装备调整", region=(0.02, 0.02, 0.25, 0.14)):
        if equip_checked:
            return ("退出装备调整返回挑战详情", scale_point((1808, 62), w, h))
        return ("进入预设方案配装", "open_preset_loadout")

    # 4. Pre-match preparation screen ("挑战详情" + "开始挑战")
    # Trigger auto-equip when:
    #   (a) "已解锁新装备" is visible, OR
    #   (b) "挑战赛" (rank-up boss match) is visible, OR
    #   (c) caller requested a post-loss / post-victory recheck (should_check_equip=True)
    # Guarded by `not equip_checked` so we never loop on the same opponent.
    start_btn = frame.find("开始挑战", region=(0.35, 0.84, 0.66, 0.99))
    if start_btn:
        # If we just won and haven't switched opponents yet, back out instead of rematching the same NPC!
        if skip_npc_challenge:
            return ("已战胜当前对手，按ESC退出挑战详情换人", "key:esc")
        if not equip_checked:
            has_new = frame.find("已解锁新装备", region=(0.14, 0.58, 0.36, 0.72)) is not None
            is_rankup = frame.find("挑战赛", "获胜可提升命运等级", region=(0.38, 0.50, 0.62, 0.68)) is not None
            if has_new or is_rankup or should_check_equip:
                equip_btn = frame.find("装备调整", region=(0.02, 0.58, 0.20, 0.72))
                if equip_btn:
                    if has_new:
                        reason = "发现新装备，前往装备调整"
                    elif is_rankup:
                        reason = "晋级挑战赛，先检查并优化装备"
                    else:
                        reason = "检查并优化装备配置"
                    return (reason, equip_btn.center)
        return ("开始挑战", start_btn.center)

    # 5. Special-effect / reward / rank-up / new-chapter dismiss banners
    dismiss = frame.find(
        "点击任意空白处继续",
        "点击空白处继续",
        "点击空白处关闭",
        "点击任意处继续",
        "点击屏幕继续",
        "命运等级提升",
        "解锁新对手",
        "解锁新章节",
        region=(0.20, 0.15, 0.80, 0.99),
    )
    if dismiss:
        return ("关闭提示弹窗", (round(w * 0.5), dismiss.center[1]))
    if frame.find("特殊效果", region=(0.36, 0.02, 0.64, 0.16)):
        return ("关闭特殊效果提示", (round(w * 0.5), round(h * 0.90)))

    # 6. Defeat / retry / continue buttons
    for btn_text in ("再次挑战", "再来一局", "继续挑战", "下一步"):
        btn = frame.find(btn_text, region=(0.35, 0.68, 0.88, 0.94))
        if btn:
            return (btn_text, btn.center)

    # 6.5 Quest journal screen ("任务" + "方块对决"/"命运博弈" + "取消追踪"/"飞讯") -> intro quest not completed yet
    if frame.find("任务", region=(0.02, 0.02, 0.14, 0.12)) and (
        frame.find("方块对决", "命运博弈", region=(0.16, 0.08, 0.82, 0.50))
        and frame.find("取消追踪", "追踪任务", "飞讯", region=(0.45, 0.14, 0.92, 0.92))
    ):
        return ("前置引导任务未完成", "quest_not_unlocked")

    # 7. Event lobby ("方块对决·命运博弈" + "寻找对手" / Opponent Map "前往")
    if frame.find("方块对决", "命运博弈", region=(0.02, 0.02, 0.30, 0.14)):
        find_opp = frame.find("寻找对手", region=(0.65, 0.75, 0.96, 0.96))
        if find_opp:
            return ("寻找对手", find_opp.center)
        go_btn = frame.find("前往", region=(0.66, 0.82, 0.98, 0.98))
        if go_btn:
            return ("前往对手位置", go_btn.center)
        if frame.find("任务占用中", "占用中", region=(0.66, 0.82, 0.98, 0.98)):
            return ("当前对手被任务占用，切换下一位对手", "skip_occupied_opponent")
        if frame.find("命运等级", region=(0.08, 0.08, 0.30, 0.24)):
            return ("选择章节对手", "pick_map_opponent")
        return None

    # 8. Terminal -> Activity -> Event page navigation
    if (
        frame.find("终端", region=(0.04, 0.02, 0.14, 0.11))
        and frame.find("索拉指南", region=(0.44, 0.75, 0.55, 0.85))
        and frame.find("先约电台", region=(0.69, 0.26, 0.80, 0.34))
    ):
        return ("打开活动页", (round(w * 0.496), round(h * 0.19)))
    if frame.find("推荐活动", region=(0.04, 0.025, 0.15, 0.11)):
        # If right panel already shows 「方块对决·命运博弈」, click 「前往」 directly instead of re-clicking left tab.
        if frame.find("方块对决", "命运博弈", region=(0.70, 0.08, 0.98, 0.24)):
            go_act = frame.find("前往", "参与活动", "前往参与", region=(0.68, 0.82, 0.98, 0.98))
            if go_act:
                return ("前往方块对决活动", go_act.center)
        entry = frame.find("方块对决", "命运博弈", region=(0.05, 0.14, 0.25, 0.90))
        if entry:
            return ("切换至方块对决活动", entry.center)

    # 9. Formal NPC [F] challenge prompt (check BEFORE dialogue skip so we never skip "挑战"!)
    if not skip_npc_challenge:
        challenge = frame.find("挑战", region=(0.62, 0.46, 0.86, 0.66))
        if challenge:
            # Check if a real white [F] keycap already sits next to this prompt (or no row exists above it).
            # A downward-pitched camera can place a solo 「再次挑战」 row below y=0.545; scrolling there spins/misses it!
            px_n = challenge.center[0] / max(1, w)
            py_n = challenge.center[1] / max(1, h)
            has_f_key = False
            arr_rgb = np.asarray(frame.image.convert("RGB"))
            rx1 = max(0, int(challenge.center[0] - w * 0.12))
            rx2 = max(rx1 + 1, int(challenge.center[0] - w * 0.02))
            ry1 = max(0, int(challenge.center[1] - h * 0.025))
            ry2 = min(h, int(challenge.center[1] + h * 0.025))
            strip = arr_rgb[ry1:ry2, rx1:rx2]
            if strip.size > 0:
                white_px = ((strip[:, :, 0] > 215) & (strip[:, :, 1] > 215) & (strip[:, :, 2] > 215)).mean()
                has_f_key = float(white_px) >= 0.05
            has_upper_row = any(
                (w * 0.60 <= float(wd.get("x", 0)) <= w * 0.86)
                and (max(0.0, py_n - 0.105) * h <= float(wd.get("y", 0)) <= max(0.0, py_n - 0.032) * h)
                and str(wd.get("text", "")).strip()
                for line in frame.lines
                for wd in (line.get("words") or [])
            )
            if (
                challenge.center[1] > h * 0.545
                and not has_f_key
                and has_upper_row
                and not frame.find("离开", region=(0.62, 0.54, 0.86, 0.72))
            ):
                return ("滚轮切至「挑战」并交互", "wheel_f")
            is_rematch = frame.find("再次挑战", region=(0.62, 0.46, 0.86, 0.66)) is not None
            label = "选择「再次挑战」(F)" if is_rematch else "选择「挑战」(F)"
            return (label, "key:f")

        # 10. Overworld tutorial/activity NPC interaction prompt
        if frame.find(
            "学习基础规则",
            "学习进阶规则",
            "学习全部规则",
            "开始对决",
            "命运博弈",
            "方块对决",
            "切磋",
            region=(0.60, 0.40, 0.88, 0.65),
        ):
            return ("与活动NPC交互(F)", "key:f")

    # 11. Automatic NPC dialogue skip (reuse WWBS's battle-tested story_skip detector + bright-sky 1+3 hex fallback)
    skip_kind, skip_pt = _skip_target(frame, pending=True, visual=True)
    if skip_pt is not None:
        if skip_kind == "confirm":
            return ("确认跳过NPC对话", skip_pt)
        return ("跳过NPC对话", skip_pt)
    skip_hex = _find_dialogue_skip_hex(frame.image)
    if skip_hex is not None:
        return ("点击跳过NPC对话", skip_hex)

    # 12. Dialogue choice or subtitle advance when in NPC dialogue HUD (no skip icon or waiting for [F] choice)
    if skip_npc_challenge:
        # Right after winning: prefer clicking 「离开」 to exit post-match dialogue; never click rematch choices!
        leave = frame.find("离开", "告辞", "下次再战", region=(0.60, 0.40, 0.96, 0.88))
        if leave:
            return (f"战后退出对话「{leave.text}」", leave.center)
        skip_only = frame.find("跳过", region=(0.62, 0.40, 0.96, 0.88))
        if skip_only:
            return ("选择「跳过」", skip_only.center)
    else:
        for choice in ("开始对决", "进行对决", "来一局", "开始吧", "跳过"):
            hit = frame.find(choice, region=(0.62, 0.40, 0.96, 0.88))
            if hit:
                return (f"选择「{choice}」", hit.center)

    if _is_npc_dialogue_hud(frame.image):
        if not skip_npc_challenge:
            # If there is a dialogue option on the right (other than 离开), select it with F;
            has_choice = any(
                (w * 0.60 <= word.get("x", 0) <= w * 0.86 and h * 0.48 <= word.get("y", 0) <= h * 0.70)
                and "离开" not in str(word.get("text", ""))
                for line in frame.lines
                for word in line.get("words", [])
            )
            if has_choice:
                return ("选择NPC对话选项(F)", "key:f")
        if prefer_esc_dialogue:
            return ("按ESC呼出跳过剧情确认", "key:esc")
        return ("推进NPC对话(Space)", "key:space")

    return None


class DiceDuelSession:
    """Closed-loop progress-adaptive runner for 「方块对决·命运博弈」."""

    def __init__(
        self,
        runner,
        *,
        max_matches: int = 10,
        idle_timeout: float = 35.0,
        gadget_key: str = "T",
    ):
        self.runner = runner
        self.max_matches = max(1, int(max_matches))
        self.idle_timeout = float(idle_timeout)
        key = str(gadget_key or "T").strip()
        self.gadget_key = "" if key in ("", "禁用", "无", "none", "None") else key
        self.ocr: WindowsOcr | None = None
        self.ocr_disabled = False

    def _get_ocr(self) -> WindowsOcr | None:
        if self.ocr_disabled:
            return None
        if self.ocr is None:
            try:
                self.ocr = WindowsOcr()
            except Exception:
                self.ocr_disabled = True
                return None
        return self.ocr

    def _close_ocr(self) -> None:
        if self.ocr is not None:
            try:
                self.ocr.close()
            finally:
                self.ocr = None

    def _ocr_frame(self, screenshot: Path) -> EntranceFrame | None:
        ocr = self._get_ocr()
        if ocr is None:
            return None
        try:
            with Image.open(screenshot) as source:
                image = source.convert("RGB")
            lines = ocr.recognize(screenshot, cancelled=self.runner.stop_event.is_set, timeout=3)
            return EntranceFrame(image, lines)
        except Exception:
            return None

    def _tap(self, x: int, y: int, wait: float = 0.25) -> None:
        if self.runner.dry_run:
            self.runner.log(f"    干运行：点击 ({x}, {y})")
            self.runner.stop_event.wait(min(wait, 0.2))
            return
        self.runner.controller.tap(x, y, precise=True)
        if wait > 0:
            self.runner.stop_event.wait(wait)

    def _press(self, key: str, wait: float = 0.8) -> None:
        if self.runner.dry_run:
            self.runner.log(f"    干运行：按键 {key}")
            self.runner.stop_event.wait(min(wait, 0.2))
            return
        self.runner.controller.press_key(key, duration_ms=80)
        if wait > 0:
            self.runner.stop_event.wait(wait)

    def _hold(self, key: str, duration_ms: int, wait: float = 0.08) -> None:
        if self.runner.dry_run:
            self.runner.log(f"    干运行：长按 {key} ({duration_ms}ms)")
            self.runner.stop_event.wait(0.1)
            return
        self.runner.controller.press_key(key, duration_ms=duration_ms)
        if wait > 0:
            self.runner.stop_event.wait(wait)

    def _turn_camera(self, dx: int, dy: int = 0) -> None:
        ctrl = self.runner.controller
        if self.runner.dry_run or not hasattr(ctrl, "move_mouse_relative"):
            return
        steps = max(1, (max(abs(dx), abs(dy)) + 74) // 75)
        rem_x, rem_y = dx, dy
        for i in range(steps):
            if self.runner.stop_event.is_set():
                break
            left = steps - i
            sx = int(round(rem_x / left))
            sy = int(round(rem_y / left))
            rem_x -= sx
            rem_y -= sy
            ctrl.move_mouse_relative(sx, sy)

    @staticmethod
    def _detect_marker(screenshot: Path) -> MarkerDetection | None:
        """Prefer edge-aware `locate_dice_marker`, with fallback to plain template match."""
        det = locate_dice_marker(screenshot)
        if det is not None:
            return det
        wp = find_dice_waypoint(screenshot)
        if wp is None:
            return None
        (wx, wy), sc = wp
        return MarkerDetection(
            x=wx,
            y=wy,
            score=sc,
            edge=False,
            diff_layer=is_waypoint_different_layer(screenshot, (wx, wy)),
        )

    @staticmethod
    def _extract_world_coords(ef: EntranceFrame) -> tuple[int, int, int] | None:
        w, h = ef.image.size
        chunks: list[str] = []
        for line in ef.lines:
            words = line.get("words") or []
            if not words:
                continue
            x0 = min(float(wd.get("x", 0)) for wd in words)
            y0 = min(float(wd.get("y", 0)) for wd in words)
            if x0 <= w * 0.28 and y0 >= h * 0.88:
                chunks.append("".join(str(wd.get("text", "")) for wd in words))
        return parse_world_coords(" ".join(chunks))

    @staticmethod
    def _extract_match_context(ef: EntranceFrame) -> tuple[MatchStrategy | None, str]:
        """Extract matched rival strategy and equipped core archetype from OCR frame."""
        w, h = ef.image.size
        full_lines: list[str] = []
        rival_name = ""
        for line in ef.lines:
            words = line.get("words") or []
            if not words:
                continue
            text = "".join(str(wd.get("text", "")) for wd in words).strip()
            if not text:
                continue
            full_lines.append(text)
            if not rival_name:
                x0 = min(float(wd.get("x", 0)) for wd in words)
                y0 = min(float(wd.get("y", 0)) for wd in words)
                if x0 <= w * 0.85 and y0 <= h * 0.72:
                    matched = match_opponent_name(text)
                    if matched:
                        rival_name = matched
        joined = " ".join(full_lines)
        core_arch = detect_core_archetype(joined)
        if not rival_name:
            return None, core_arch
        mode = detect_match_mode(joined, rival_name)
        return lookup_match_strategy(rival_name, mode), core_arch

    @staticmethod
    def _find_nearby_npc_overhead(ef: EntranceFrame) -> tuple[tuple[int, int], str] | None:
        """Locate an overhead Dice-Duel NPC name/title (e.g. “绝境反击”布里吉特) when close-range waypoint hides."""
        w, h = ef.image.size
        x1, y1, x2, y2 = w * 0.14, h * 0.10, w * 0.86, h * 0.62
        known_tokens = (
            "“", "”",
            "淘金客", "雷迪欧", "机械师", "弗朗索瓦", "荒野行者", "安布罗司",
            "德雷斯", "文崔斯", "艾莉盖特", "布里吉特", "迪伦", "杰西卡",
            "文森特", "格里宾", "梅尔", "华宴侍者", "曼弗雷德", "米米",
            "威吉", "马仪", "布朗特", "乌鸦", "乌鸫", "逆刃", "布兰登", "乔伊斯",
            "灰脚", "锯齿", "芙蕾雅", "群山", "短刀", "耶格尔", "沉默的男人",
            "精明的女士", "乔瓦娜", "斐萨烈", "贝拉克", "米耶尔", "塔希娅", "威吉老爹", "憨厚的淘金客",
        )
        for line in ef.lines:
            words = line.get("words") or []
            if not words:
                continue
            text = "".join(str(wd.get("text", "")) for wd in words).strip()
            if not text or (not any(tok in text for tok in known_tokens) and not match_opponent_name(text)):
                continue
            xs = [float(wd.get("x", 0)) for wd in words]
            ys = [float(wd.get("y", 0)) for wd in words]
            ws = [float(wd.get("width", 0)) for wd in words]
            hs = [float(wd.get("height", 0)) for wd in words]
            cx = (min(xs) + max(x + ww for x, ww in zip(xs, ws))) / 2.0
            cy = (min(ys) + max(y + hh for y, hh in zip(ys, hs))) / 2.0
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                # Normalize to 1920x1080 coordinates
                nx = int(round(cx * 1920.0 / max(1, w)))
                ny = int(round(cy * 1080.0 / max(1, h)))
                return (nx, ny), text
        return None

    def _walk_to_nearby_waypoint(self, screenshot: Path, *, max_steps: int = 16) -> bool:
        """Align and walk a few short steps on foot toward a nearby dice waypoint or overhead NPC title until [F] appears."""
        cancelled = self.runner.stop_event.is_set
        missing_wp = 0
        last_xy: tuple[int, int] | None = None
        stuck_xy_streak = 0
        sidestep_count = 0
        for _ in range(max_steps):
            if cancelled():
                return False
            if self.runner._capture_for_matching(screenshot, loading=True) is False:
                self.runner.stop_event.wait(0.15)
                continue
            ef = self._ocr_frame(screenshot)
            cur_coords = self._extract_world_coords(ef) if ef is not None else None
            if ef is not None:
                # Any dice-duel interaction prompt on the right side
                if ef.find("挑战", "学习基础规则", "学习进阶规则", "学习全部规则", region=(0.60, 0.44, 0.88, 0.68)):
                    return True
                # If an NPC name / dialogue prompt appears with a REAL [F] keycap right next to it (ignore floating overhead names!)
                npc_prompt = ef.find(
                    "对话", "交谈", "对决", "命运博弈",
                    "迪伦", "马仪", "威吉", "布里吉特", "艾莉盖特", "米米",
                    "德雷斯", "文崔斯", "安布罗司",
                    "布朗特", "荒野行者", "弗朗索瓦", "乌鸦", "乌鸫", "机械师", "逆刃", "布兰登",
                    "乔伊斯", "雷迪欧", "淘金客", "灰脚", "锯齿", "芙蕾雅",
                    "群山", "短刀", "耶格尔", "格里宾", "梅尔", "侍者", "曼弗雷德",
                    "精明的女士", "乔瓦娜", "斐萨烈", "贝拉克", "米耶尔", "塔希娅", "威吉老爹", "憨厚的淘金客",
                    region=(0.60, 0.44, 0.88, 0.68),
                )
                if npc_prompt is not None:
                    # Verify a real [F] interaction keycap is to the left of the text (prevents mistaking floating overhead NPC names for [F]!)
                    w_im, h_im = ef.image.size
                    py_n = npc_prompt.center[1] / max(1, h_im)
                    px_n = npc_prompt.center[0] / max(1, w_im)
                    has_f_key = (
                        ef.find("F", region=(max(0.46, px_n - 0.16), max(0.0, py_n - 0.045), max(0.50, px_n - 0.02), min(1.0, py_n + 0.045)))
                        is not None
                    )
                    if not has_f_key:
                        # Fallback pixel check: white [F] keycap square (~24x24 bright white patch) to the left
                        arr = np.asarray(ef.image.convert("RGB"))
                        rx1 = max(0, int(npc_prompt.center[0] - w_im * 0.15))
                        rx2 = max(rx1 + 1, int(npc_prompt.center[0] - w_im * 0.03))
                        ry1 = max(0, int(npc_prompt.center[1] - h_im * 0.025))
                        ry2 = min(h_im, int(npc_prompt.center[1] + h_im * 0.025))
                        strip = arr[ry1:ry2, rx1:rx2]
                        if strip.size > 0:
                            white_px = ((strip[:, :, 0] > 215) & (strip[:, :, 1] > 215) & (strip[:, :, 2] > 215)).mean()
                            has_f_key = float(white_px) >= 0.06
                    if has_f_key:
                        self.runner.log(f"    地面走近：检测到交互提示「{npc_prompt.text}」，按 F 交互。")
                        self._press("f", wait=0.9)
                        return True
            det = self._detect_marker(screenshot)
            if det is None:
                # Waypoint hides at very close range -> track NPC's overhead hex level badge (immune to white sky) or title!
                badge = find_overhead_level_badge(screenshot)
                if badge is not None:
                    (nx, ny), _ = badge
                    missing_wp = 0
                    ex = nx - 960
                    if abs(ex) > 105:
                        self._turn_camera(max(-260, min(260, int(ex * 0.28))), 0)
                        self.runner.stop_event.wait(0.10)
                        continue
                    self.runner.log(f"    近距离锁定头顶等级徽章 ({nx},{ny})，步行走近触发交互。")
                    self._hold("w", 380, wait=0.22)
                    continue
            if det is None and ef is not None:
                overhead = self._find_nearby_npc_overhead(ef)
                if overhead is not None:
                    (nx, ny), npc_txt = overhead
                    missing_wp = 0
                    ex = nx - 960
                    if abs(ex) > 110:
                        self._turn_camera(max(-260, min(260, int(ex * 0.28))), 0)
                        self.runner.stop_event.wait(0.10)
                        continue
                    self.runner.log(f"    近距离锁定头顶目标「{npc_txt}」，步行走近触发交互。")
                    self._hold("w", 360, wait=0.22)
                    continue
            if det is None:
                missing_wp += 1
                if missing_wp == 1:
                    # Reset camera pitch to horizontal level with middle-click so we never stare at the floor!
                    ctrl = getattr(self.runner, "controller", None)
                    if ctrl is not None and hasattr(ctrl, "middle_click"):
                        try:
                            ctrl.middle_click()
                            self.runner.stop_event.wait(0.25)
                            continue
                        except Exception:
                            pass
                if missing_wp <= 9:
                    # Spin a full circle (~8 x 320px) at level pitch to spot waypoint or overhead NPC
                    self._turn_camera(320, 0)
                    self.runner.stop_event.wait(0.18)
                    continue
                return False
            missing_wp = 0
            wx, wy = det.x, det.y
            ex = wx - 960
            # Clamped HUD-edge arrow: rotate proportionally without walking blind into obstacles.
            if det.edge:
                yaw = (1 if ex >= 0 else -1) * (500 if abs(ex) > 360 else 235)
                pitch = 160 if wy > 680 else (-160 if wy < 320 else 0)
                self._turn_camera(yaw, pitch)
                self.runner.stop_event.wait(0.14)
                continue
            if wy >= 820:
                # Could be camera pitched up at the sky OR target behind us: pitch down first, then turn
                self._turn_camera(0, 180)
                self.runner.stop_event.wait(0.15)
                continue
            if abs(ex) > 110:
                self._turn_camera(max(-260, min(260, int(ex * 0.28))), 0)
                self.runner.stop_event.wait(0.10)
                continue
            # World-coordinate progress check to detect stalled walking into chairs/walls/railings.
            if cur_coords is not None:
                cur_xy = (cur_coords[0], cur_coords[1])
                if last_xy is not None and abs(cur_xy[0] - last_xy[0]) <= 1 and abs(cur_xy[1] - last_xy[1]) <= 1:
                    stuck_xy_streak += 1
                else:
                    stuck_xy_streak = 0
                last_xy = cur_xy
                if stuck_xy_streak >= 2 and sidestep_count < 2:
                    side_key = "d" if sidestep_count % 2 == 0 else "a"
                    sidestep_count += 1
                    stuck_xy_streak = 0
                    self.runner.log(f"    地面坐标未推进，短退后向「{side_key.upper()}」侧移绕障。")
                    self._hold("s", 320, wait=0.10)
                    self._hold(side_key, 560, wait=0.16)
                    continue
            self._hold("w", 280, wait=0.22)
        return False

    def _fly_to_dice_waypoint(self, screenshot: Path, *, max_seconds: float = 110.0) -> bool:
        """Use 隧铠 (Exosuit) flight to steer toward the floating dice opponent waypoint."""
        if not self.gadget_key or self.runner.dry_run:
            return False
        cancelled = self.runner.stop_event.is_set
        key = self.gadget_key.lower()

        # If we are already on foot and within ~15m (or minimap <=18px) of the NPC, walk in directly instead of taking off
        if exosuit_hud_mode(screenshot) != "pilot":
            init_det = self._detect_marker(screenshot)
            init_mm = find_minimap_dice(screenshot)
            if init_det is not None and not init_det.edge:
                iwx, iwy = init_det.x, init_det.y
                ef0 = self._ocr_frame(screenshot)
                init_dist = None
                if ef0 is not None:
                    r0 = (
                        max(0.0, (iwx - 85) / 1920.0),
                        max(0.0, (iwy + 12) / 1080.0),
                        min(1.0, (iwx + 85) / 1920.0),
                        min(1.0, (iwy + 82) / 1080.0),
                    )
                    init_dist = _extract_distance_meters(ef0, r0)
                close_by_ocr = init_dist is not None and init_dist <= 15 and iwy >= 240
                close_by_mm = init_mm is not None and init_mm[1] <= 18.0 and iwy >= 115
                if close_by_ocr or close_by_mm:
                    self.runner.log(f"    已在对手附近（距离≈{init_dist if init_dist is not None else '极近'}），直接步行走近对话。")
                    return self._walk_to_nearby_waypoint(screenshot)

        self.runner.log(f"    检测到对手标志，使用「隧铠」（键位 {self.gadget_key.upper()}）自动飞往目标。")

        if exosuit_hud_mode(screenshot) != "pilot":
            mounted = False
            for mount_try in range(2):
                self._press(key, wait=0.72)
                if self.runner._capture_for_matching(screenshot, loading=True) is not False:
                    if exosuit_hud_mode(screenshot) == "pilot":
                        mounted = True
                        break
                if mount_try == 0:
                    self.runner.log("    未确认进入隧铠状态，重试触发起飞。")
            if not mounted:
                self.runner.log("    隧铠未能确认起飞，改为尝试地面接近。")
                return self._walk_to_nearby_waypoint(screenshot, max_steps=14)
            # Climb generously (~2.8s) on takeoff to clear slopes, roofs, and rock ledges
            self._hold("space", 950, wait=0.0)
            self._hold("space", 950, wait=0.0)
            self._hold("space", 900, wait=0.12)

        deadline = time.monotonic() + max_seconds
        missing_streak = 0
        aligned_once = False
        prev_ex: int | None = None
        last_turn_sign = 1
        last_ocr_check = 0.0
        last_log_at = 0.0
        last_boost_at = 0.0
        dist_m: int | None = None
        pending_dist: int | None = None
        best_dist: int | None = None
        best_mm_dist: float | None = None
        last_mm_dist: float | None = None
        last_mm_at = 0.0
        last_progress_at = time.monotonic()
        stale_dist_reads = 0
        last_z: int | None = None
        blocked_drop = 0
        climb_until = 0.0
        close_streak = 0
        overhead_streak = 0
        rear_turn_streak = 0
        edge_streak = 0
        arrived = False
        while not cancelled() and time.monotonic() < deadline:
            if self.runner._capture_for_matching(screenshot, loading=True) is False:
                self.runner.stop_event.wait(0.15)
                continue

            det = self._detect_marker(screenshot)
            if det is None:
                missing_streak += 1
                prev_ex = None
                if missing_streak >= 16:
                    break
                if aligned_once and missing_streak <= 2:
                    # Waypoint may be briefly occluded by the exosuit body; pitch slightly to reveal it
                    self._turn_camera(0, 120)
                else:
                    # Keep turning in the SAME direction as last seen waypoint (never reverse into HUD occlusion loop)
                    self._turn_camera(360 * last_turn_sign, 0)
                self.runner.stop_event.wait(0.12)
                continue

            missing_streak = 0
            wx, wy = det.x, det.y
            # If the waypoint carries the stacked-layer badge, NPC is on a different floor -> abort flight & switch NPC
            if det.diff_layer:
                self.runner.log("    检测到目标标志带有分层图标（与当前不在同一层），取消飞行并切换其他对手。")
                self._different_layer_detected = True
                arrived = False
                break
            ex = wx - 960
            if abs(ex) >= 40:
                last_turn_sign = -1 if ex < 0 else 1
            # Keep waypoint near y=340 (above exosuit head) so the character body never occludes it
            ey = wy - 340

            # Clamped HUD-edge arrow: use ellipse-guided proportional turn (avoid blind lunges or false overhead drop).
            if det.edge:
                edge_streak += 1
                if abs(ex) > 165:
                    yaw = (1 if ex > 0 else -1) * (540 if abs(ex) > 410 else 245)
                    self._turn_camera(yaw, 0)
                elif wy < 420:
                    if edge_streak % 3 == 1:
                        self._turn_camera(0, -180)
                    else:
                        self._hold("space", 900, wait=0.06)
                        if edge_streak >= 4:
                            self._hold("d" if edge_streak % 2 == 0 else "a", 500, wait=0.06)
                else:
                    if edge_streak % 3 == 0:
                        self._turn_camera(0, 170)
                    else:
                        self._hold("ctrl", 750, wait=0.06)
                self.runner.stop_event.wait(0.14)
                continue
            edge_streak = 0

            # If waypoint is pinned at bottom edge (wy>=820) with no close distance:
            # First pitch camera DOWN (in case camera was tilted up at the sky); if still pinned, target is behind us -> ~180° turn.
            if wy >= 820 and (dist_m is None or dist_m > 30):
                rear_turn_streak += 1
                if rear_turn_streak == 1:
                    self._turn_camera(0, 200)
                    self.runner.stop_event.wait(0.16)
                    continue
                if rear_turn_streak >= 4:
                    # Check minimap before declaring overhead arrival: if still far (>26px), descend & fly forward instead of landing
                    mm_chk = find_minimap_dice(screenshot)
                    if mm_chk is not None and mm_chk[1] > 26.0:
                        self.runner.log(f"    目标仍在下方远处（小地图≈{mm_chk[1]:.0f}px），主动下降并前飞。")
                        self._hold("ctrl", 750, wait=0.05)
                        self._hold("w", 550, wait=0.08)
                        rear_turn_streak = 0
                        continue
                    self.runner.log("    掉头后标志仍在正下方，判定已到目标上空，垂直降落。")
                    arrived = True
                    break
                self.runner.log("    标志贴在屏幕底边（目标位于后方），执行掉头对准。")
                self._turn_camera(880, 60)
                prev_ex = None
                dist_m = None
                pending_dist = None
                self.runner.stop_event.wait(0.18)
                continue
            rear_turn_streak = 0

            # If waypoint snapped across left/right edges, target is directly behind us -> ~180° turn
            if prev_ex is not None and ((prev_ex < -320 and ex > 320) or (prev_ex > 320 and ex < -320)):
                self.runner.log("    目标位于正后方，执行掉头对准。")
                self._turn_camera(880, 0)
                prev_ex = None
                dist_m = None
                pending_dist = None
                self.runner.stop_event.wait(0.18)
                continue
            prev_ex = ex

            # Align horizontally first before flying forward or reading distance
            if abs(ex) > 180:
                dx = max(-280, min(280, int(ex * 0.26)))
                dy = max(-70, min(70, int(ey * 0.12)))
                self._turn_camera(dx, dy)
                self.runner.stop_event.wait(0.10)
                continue

            aligned_once = True
            # Fine horizontal centering (avoid over-tilting pitch when target is already below us)
            dx = max(-140, min(140, int(ex * 0.24)))
            dy = max(-50, min(50, int(ey * 0.12))) if wy < 680 else 0
            if abs(dx) >= 18 or abs(dy) >= 18:
                self._turn_camera(dx, dy)

            # Periodically OCR distance and NPC prompt (avoid running OCR every frame)
            now = time.monotonic()
            if now - last_ocr_check >= 1.0:
                last_ocr_check = now
                ef = self._ocr_frame(screenshot)
                if ef is not None:
                    if ef.find("挑战", "学习基础规则", "学习进阶规则", "学习全部规则", region=(0.60, 0.44, 0.88, 0.68)):
                        arrived = True
                        break
                    coords = self._extract_world_coords(ef)
                    if coords is not None:
                        if wy > 550 and last_z is not None and abs(coords[2] - last_z) < 2:
                            blocked_drop += 1
                            if blocked_drop >= 2:
                                side_k = "s" if blocked_drop == 2 else "a"
                                self.runner.log(f"    下降时高度未变化（疑似悬崖/树冠遮挡），向「{side_k.upper()}」侧移后下降。")
                                self._hold(side_k, 520, wait=0.04)
                                self._hold("ctrl", 680, wait=0.06)
                        else:
                            blocked_drop = 0
                        last_z = coords[2]
                    region = (
                        max(0.0, (wx - 85) / 1920.0),
                        max(0.0, (wy + 12) / 1080.0),
                        min(1.0, (wx + 85) / 1920.0),
                        min(1.0, (wy + 82) / 1080.0),
                    )
                    new_dist = _extract_distance_meters(ef, region)
                    if new_dist is not None:
                        # Reject sudden single-frame OCR digit clips (e.g. '90m' -> '9m' or '62m' -> '2m')
                        plausible_step = (
                            dist_m is None
                            or (abs(new_dist - dist_m) <= 140 and (new_dist > 14 or dist_m <= 28))
                        )
                        if plausible_step:
                            dist_m = new_dist
                            pending_dist = None
                        elif pending_dist is not None and abs(new_dist - pending_dist) <= 25:
                            # Two consecutive consistent readings override a stale distance
                            dist_m = new_dist
                            pending_dist = None
                        else:
                            pending_dist = new_dist
                        if dist_m is not None:
                            if best_dist is None or dist_m <= best_dist - 4:
                                best_dist = dist_m
                                last_progress_at = now
                                stale_dist_reads = 0
                            else:
                                # Only count a confirmed fresh OCR reading that did NOT decrease
                                stale_dist_reads += 1

            mm = find_minimap_dice(screenshot)
            mm_dist = mm[1] if mm is not None else None
            if mm_dist is not None:
                last_mm_dist = mm_dist
                last_mm_at = now
            eff_mm_dist = mm_dist if mm_dist is not None else (last_mm_dist if now - last_mm_at <= 4.0 else None)
            if mm_dist is not None and (best_mm_dist is None or mm_dist <= best_mm_dist - 6.0):
                best_mm_dist = mm_dist
                last_progress_at = now
                stale_dist_reads = 0
            # Cross-check with minimap: if minimap icon is still far (>26px), veto any false close OCR reading
            minimap_says_far = eff_mm_dist is not None and eff_mm_dist > 26.0
            near_target = (
                (dist_m is not None and dist_m <= 35 and not minimap_says_far)
                or (mm_dist is not None and mm_dist <= 26.0)
            )

            if now - last_log_at >= 2.2:
                last_log_at = now
                dist_txt = f"{dist_m}m" if dist_m is not None else "未知"
                mm_txt = f"，小地图≈{mm_dist:.0f}px" if mm_dist is not None else ""
                self.runner.log(f"    隧铠导航中：标志=({wx},{wy})，距离≈{dist_txt}{mm_txt}")

            close_reading = (
                (dist_m is not None and dist_m <= 14 and not minimap_says_far)
                or (mm_dist is not None and mm_dist <= 15.0)
            )
            if close_reading:
                # If the NPC is still above us (e.g. on a cliff/boulder/ledge, wy < 340), back off wall and climb up!
                if wy < 340:
                    self.runner.log("    目标仍在正上方高崖/高台，先后退脱墙再大幅拔高。")
                    self._hold("s", 600, wait=0.05)
                    self._hold("space", 950, wait=0.0)
                    self._hold("space", 950, wait=0.0)
                    self._hold("space", 750, wait=0.06)
                    self._hold("w", 450, wait=0.08)
                    close_streak = 0
                    climb_until = time.monotonic() + 6.0
                    continue
                close_streak += 1
                # Require 2 consecutive close readings (or minimap <= 11px) to prevent single-frame misread landing
                if close_streak >= 2 or (mm_dist is not None and mm_dist <= 11.0):
                    self.runner.log(f"    已靠近对手（距离≈{dist_m if dist_m is not None else '?'}m），收起隧铠降落。")
                    # Only descend before dismounting if target is below us; avoid dropping off a ledge
                    if wy > 520:
                        self._hold("ctrl", 650, wait=0.08)
                    arrived = True
                    break
            else:
                close_streak = 0

            # Only treat bottom-screen waypoint as directly overhead when close enough (<=18m or minimap <=18px)
            if wy >= 760 and ((dist_m is not None and dist_m <= 18) or (mm_dist is not None and mm_dist <= 18.0)):
                overhead_streak += 1
                if overhead_streak >= 2:
                    self.runner.log("    已飞抵对手正上方，先下降贴地并收起隧铠。")
                    self._hold("ctrl", 750, wait=0.08)
                    arrived = True
                    break
                self._hold("ctrl", 600, wait=0.08)
                continue
            overhead_streak = 0

            # Stall recovery: only trigger after >=2 FRESH OCR readings confirm distance stopped decreasing
            if dist_m is not None and dist_m > 18 and stale_dist_reads >= 2 and now - last_progress_at >= 3.5:
                stale_dist_reads = 0
                if wy >= 740:
                    self.runner.log(f"    目标位于正下方（距离≈{dist_m}m，wy={wy}），大幅按 Ctrl 垂直下降。")
                    self._hold("ctrl", 950, wait=0.0)
                    self._hold("ctrl", 950, wait=0.06)
                    last_progress_at = time.monotonic()
                    if dist_m <= 32 or (mm_dist is not None and mm_dist <= 28.0):
                        arrived = True
                        break
                    continue
                self.runner.log(f"    距离停留在 {dist_m}m 未缩短（疑似被山体/岩壁阻挡），大幅后退脱墙并持续拔高翻越。")
                self._hold("s", 650, wait=0.0)
                self._hold("s", 650, wait=0.05)
                for _ in range(6):
                    if cancelled():
                        break
                    self._hold("space", 950, wait=0.0)
                self._hold("w", 950, wait=0.0)
                self._hold("w", 950, wait=0.0)
                self._hold("w", 400, wait=0.08)
                last_progress_at = time.monotonic()
                climb_until = time.monotonic() + 14.0
                continue

            # Early descent when approaching target (<=35m or minimap <=28px) to prevent overshooting
            if near_target:
                if wy > 500 and now >= climb_until:
                    self._hold("ctrl", 520, wait=0.05)
                elif wy < 280:
                    self._hold("space", 750, wait=0.05)
                self._hold("w", 220, wait=0.08)
                continue

            # Cruise altitude adjustment when far away (suppress descent while climbing over a mountain)
            if wy < 310:
                self._hold("space", 950, wait=0.04)
            elif wy > 580 and now >= climb_until:
                self._hold("ctrl", 480, wait=0.05)

            # Staged speed control: use Q boost only when far away (>95m), well-aligned, and not near on minimap
            if (
                dist_m is not None
                and dist_m > 95
                and (mm_dist is None or mm_dist > 40.0)
                and abs(ex) <= 130
                and wy < 560
                and now - last_boost_at >= 2.6
            ):
                self._press("q", wait=0.12)
                last_boost_at = now

            # Fly forward toward centered waypoint (shorter bursts as we approach)
            if dist_m is None or dist_m > 60:
                self._hold("w", 980, wait=0.0)
                self._hold("w", 800, wait=0.05)
            else:
                self._hold("w", 520, wait=0.06)

        # Exit 隧铠 cleanly: dismount key is always T, then left-click (plunge attack) to negate fall damage!
        def _dismount_and_plunge() -> None:
            self._press("t", wait=0.40)
            ctrl = getattr(self.runner, "controller", None)
            if not cancelled() and ctrl is not None and hasattr(ctrl, "left_click"):
                try:
                    ctrl.left_click()
                    self.runner.stop_event.wait(0.45)
                    if not cancelled():
                        ctrl.left_click()
                except Exception:
                    pass
            self.runner.stop_event.wait(0.75)

        if not cancelled():
            _dismount_and_plunge()
        for _ in range(2):
            if cancelled():
                break
            if self.runner._capture_for_matching(screenshot, loading=True) is False:
                break
            if not is_exosuit_active(screenshot):
                break
            _dismount_and_plunge()

        # Ground walk-in (up to 10 steps) if landed a few meters short of the NPC
        if arrived and not cancelled():
            self._walk_to_nearby_waypoint(screenshot, max_steps=10)
        return arrived

    def run(self) -> dict[str, int]:
        cancelled = self.runner.stop_event.is_set
        matches_won = 0
        turn_score = 0
        last_roll_at = 0.0
        last_action_at = time.monotonic()
        last_ocr_at = 0.0
        last_waiting_log_at = 0.0
        fast_traveled_at: float | None = None
        flight_attempts = 0
        camera_scan_steps = 0
        go_btn_streak = 0
        need_next_opponent = False
        skip_opponent_index = 0
        self._different_layer_detected = False
        equip_checked = False
        recheck_equip_after_loss = True
        checked_after_loss = False
        last_esc_at = 0.0
        last_f1_at = 0.0
        last_board_at = 0.0
        rejected_subsets: set[tuple[int, ...]] = set()
        last_pool_vals: list[int] | None = None
        bust_wait_streak = 0
        pair_mode = False
        active_strategy: MatchStrategy | None = None
        active_weather = WeatherModifiers()
        core_archetype = ""
        turn_number = 0
        hot_dice_triggered = False
        using_retry_policy = False
        last_strategy_log_key = ""
        opponent_losses: dict[str, int] = {}
        preset_applied = False
        preset_pending_use = False
        suppress_camera_scan_until = 0.0

        self.runner.log(f"    启动「{NAME}」自适应流程：自动识别当前进度并推进对局。")
        try:
            with TemporaryDirectory(prefix="wwbs-dice-") as directory:
                screenshot = Path(directory) / "screen.png"
                while not cancelled():
                    if matches_won >= self.max_matches:
                        self.runner.log(f"    已完成 {matches_won} 场对局，自动停止。")
                        break

                    if self.runner._capture_for_matching(screenshot, loading=True) is False:
                        self.runner.stop_event.wait(0.25)
                        continue

                    obs = observe_board(screenshot)

                    # 1. Rules / tutorial confirmation popup
                    if obs.state == "confirm_popup":
                        x, y = scale_point(CONFIRM_BTN, obs.width, obs.height)
                        self.runner.log("    检测到规则/教学确认弹窗，点击确认。")
                        self._tap(x, y, wait=0.7)
                        last_action_at = time.monotonic()
                        continue

                    # 2. Guided tutorial spotlight (click center immediately, never wait)
                    if obs.state == "tutorial_spotlight" and obs.spotlight_point is not None:
                        x, y = scale_point(obs.spotlight_point, obs.width, obs.height)
                        self.runner.log(f"    检测到教学高亮框，点击 ({x}, {y}) 跳过引导。")
                        self._tap(x, y, wait=0.65)
                        last_action_at = time.monotonic()
                        continue

                    # 3. Victory / match summary screen
                    if obs.state == "victory_next":
                        matches_won += 1
                        turn_score = 0
                        turn_number = 0
                        hot_dice_triggered = False
                        using_retry_policy = False
                        if active_strategy is not None:
                            opponent_losses.pop(f"{active_strategy.name}:{active_strategy.mode}", None)
                        # After winning, switch to the next opponent once post-match rewards/dialogue finish.
                        need_next_opponent = True
                        skip_opponent_index = 0
                        # Winning may unlock new dice/badges -> allow re-checking equipment before next match.
                        equip_checked = False
                        recheck_equip_after_loss = False
                        checked_after_loss = False
                        x, y = scale_point(NEXT_BTN, obs.width, obs.height)
                        self.runner.log(f"    本场对局胜利（累计 {matches_won} 场），点击下一步。")
                        self._tap(x, y, wait=2.5)
                        last_action_at = time.monotonic()
                        continue

                    # 4. Player turn start ("投掷")
                    if obs.state == "roll_ready":
                        last_board_at = time.monotonic()
                        rejected_subsets.clear()
                        last_pool_vals = None
                        bust_wait_streak = 0
                        turn_score = 0
                        hot_dice_triggered = False
                        if time.monotonic() - last_roll_at >= 1.5:
                            turn_number += 1
                            x, y = scale_point(ROLL_BTN, obs.width, obs.height)
                            self.runner.log(f"    轮到我方回合（第 {turn_number} 轮），点击投掷。")
                            self._tap(x, y, wait=1.6)
                            last_roll_at = time.monotonic()
                            last_action_at = time.monotonic()
                        else:
                            self.runner.stop_event.wait(0.3)
                        continue

                    # 5. Dice selection phase ("选择需要计分的方块")
                    if obs.state == "select_dice" and obs.dice:
                        last_board_at = time.monotonic()
                        # Debounce one frame to ensure rolling animation has settled
                        self.runner.stop_event.wait(0.22)
                        if cancelled() or self.runner._capture_for_matching(screenshot, loading=True) is False:
                            continue
                        obs2 = observe_board(screenshot)
                        if obs2.state != "select_dice" or [d.value for d in obs2.dice] != [d.value for d in obs.dice]:
                            continue
                        obs = obs2

                        active_pool = list(obs.dice)
                        vals = [d.value for d in active_pool]
                        if vals != last_pool_vals:
                            rejected_subsets.clear()
                            last_pool_vals = list(vals)
                            bust_wait_streak = 0

                        # If any dice show a crimson diamond border, they are selected in an INVALID combo (0 score)
                        # (e.g., due to a Stage IV+ opponent special effect). Record this subset as rejected,
                        # deselect all red dice, and immediately pick the next-best valid subset.
                        red_indices = tuple(sorted(i for i, d in enumerate(active_pool) if d.blocked))
                        if red_indices:
                            rejected_subsets.add(red_indices)
                            self.runner.log(
                                f"    检测到 {len(red_indices)} 枚红框无效选中方块，取消选中并切换备选组合。"
                            )
                            for idx in red_indices:
                                if cancelled():
                                    break
                                d = active_pool[idx]
                                cx, cy = scale_point((d.click_x, d.click_y), obs.width, obs.height)
                                self._tap(cx, cy, wait=0.18)
                            self.runner.stop_event.wait(0.25)
                            last_action_at = time.monotonic()
                            continue

                        # Optional OCR check for opponent HP & turn score (enables exact lethal banking)
                        opponent_hp = None
                        ef = self._ocr_frame(screenshot)
                        if ef is not None:
                            opponent_hp = _extract_opponent_hp(ef)
                            ocr_turn = _extract_first_int(ef, TURN_SCORE_REGION)
                            if ocr_turn is not None and ocr_turn % 50 == 0 and ocr_turn >= turn_score:
                                turn_score = ocr_turn

                        # Read both HP bar fill ratios directly from pixels for HP-aware tactics (desperate vs safe-lead)
                        my_hp_ratio, opp_hp_ratio = read_hp_ratios(screenshot)
                        # If boss puts a damage-reduction badge (e.g. "-30%") on the Bank button, apply 0.65x lethal margin
                        dmg_mult = 1.0
                        if ef is not None and ef.find("-30", "-50", "-20", "-40", region=(0.76, 0.74, 0.88, 0.84)):
                            dmg_mult = 0.65

                        active_policy = (
                            (active_strategy.retry_policy if using_retry_policy else active_strategy.policy)
                            if active_strategy is not None
                            else "combo_hold"
                        )
                        phase_cap = active_strategy.phase_hps[0] if active_strategy is not None else None
                        mv = choose_move(
                            vals,
                            turn_score=turn_score,
                            opponent_hp=opponent_hp,
                            excluded_subsets=rejected_subsets or None,
                            pair_mode=pair_mode,
                            damage_mult=dmg_mult,
                            my_hp_ratio=my_hp_ratio,
                            opp_hp_ratio=opp_hp_ratio,
                            weather=active_weather,
                            policy=active_policy,
                            turn_number=max(1, turn_number),
                            hot_dice_triggered=hot_dice_triggered,
                            phase_hp_cap=phase_cap,
                            core_archetype=core_archetype,
                        )
                        if mv is None:
                            # On first empty-move frame with no prior rejections, wait briefly once
                            # in case this really is a Bust (空掷 auto-ends turn in ~1.5s).
                            if not rejected_subsets and bust_wait_streak == 0:
                                bust_wait_streak += 1
                                self.runner.log(f"    当前点数 {vals} 无常规得分组合，确认是否空掷...")
                                self.runner.stop_event.wait(1.8)
                                last_action_at = time.monotonic()
                                continue
                            # Still on select_dice after waiting (or after red rejections) -> NOT a Bust!
                            # A special emblem / die effect (e.g. 黑曜方块 pairs, 两对, 特殊单骰) must allow
                            # a non-standard subset. Probe candidates until one turns green.
                            n_pool = len(vals)
                            probe_cands: list[tuple[int, ...]] = []
                            if n_pool >= 2:
                                probe_cands.append(tuple(range(n_pool)))
                            # Prioritize duplicate-value pairs / two-pairs first (e.g. [4,4,6,6], [4,4], [6,6])
                            if n_pool >= 4:
                                dup_quads = [
                                    c for c in combinations(range(n_pool), 4)
                                    if len({vals[i] for i in c}) <= 2
                                ]
                                probe_cands.extend(dup_quads)
                            if n_pool >= 2:
                                dup_pairs = [c for c in combinations(range(n_pool), 2) if vals[c[0]] == vals[c[1]]]
                                other_pairs = [c for c in combinations(range(n_pool), 2) if vals[c[0]] != vals[c[1]]]
                                probe_cands.extend(dup_pairs)
                                probe_cands.extend(other_pairs)
                            probe_cands.extend((i,) for i in range(n_pool))
                            if n_pool >= 3:
                                probe_cands.extend(combinations(range(n_pool), 3))
                            # Deduplicate while preserving order
                            seen_cands: set[tuple[int, ...]] = set()
                            ordered_cands: list[tuple[int, ...]] = []
                            for c in probe_cands:
                                if c not in seen_cands and c not in rejected_subsets:
                                    seen_cands.add(c)
                                    ordered_cands.append(c)
                            next_cand = ordered_cands[0] if ordered_cands else None
                            if next_cand is not None:
                                self.runner.log(
                                    f"    未触发空掷（疑似徽记/特殊方块效果），探测非常规子集 {[vals[i] for i in next_cand]}。"
                                )
                                for idx in next_cand:
                                    if cancelled():
                                        break
                                    die = active_pool[idx]
                                    if not die.selected:
                                        cx, cy = scale_point((die.click_x, die.click_y), obs.width, obs.height)
                                        self._tap(cx, cy, wait=0.20)
                                if cancelled():
                                    break
                                self.runner.stop_event.wait(0.25)
                                if self.runner._capture_for_matching(screenshot, loading=True) is not False:
                                    obs_chk = observe_board(screenshot)
                                    if obs_chk.state == "select_dice":
                                        has_red = any(d.blocked for d in obs_chk.dice)
                                        has_green = any(d.selected for d in obs_chk.dice)
                                        if not has_red and has_green:
                                            # If a pair of {2,3,4,6} scored cleanly, we are wearing the Pair Emblem!
                                            cand_vals = [vals[i] for i in next_cand]
                                            if (
                                                not pair_mode
                                                and len(cand_vals) == 2
                                                and cand_vals[0] == cand_vals[1]
                                                and cand_vals[0] in (2, 3, 4, 6)
                                            ):
                                                pair_mode = True
                                                self.runner.log("    检测到对子计分生效，自动切换为「对子徽记」计分模式！")
                                            if len(next_cand) == n_pool:
                                                rx, ry = scale_point(REROLL_BTN, obs_chk.width, obs_chk.height)
                                                self.runner.log(
                                                    f"    非常规全选 {[vals[i] for i in next_cand]} 有效，触发连击重投！"
                                                )
                                                self._tap(rx, ry, wait=1.5)
                                            else:
                                                bx, by = scale_point(BANK_BTN, obs_chk.width, obs_chk.height)
                                                self.runner.log(
                                                    f"    非常规子集 {[vals[i] for i in next_cand]} 有效，直接结算推进回合。"
                                                )
                                                self._tap(bx, by, wait=1.6)
                                                turn_score = 0
                                            rejected_subsets.clear()
                                            bust_wait_streak = 0
                                            last_action_at = time.monotonic()
                                            continue
                                        rejected_subsets.add(next_cand)
                                        for d in obs_chk.dice:
                                            if (d.blocked or d.selected) and not cancelled():
                                                cx, cy = scale_point((d.click_x, d.click_y), obs_chk.width, obs_chk.height)
                                                self._tap(cx, cy, wait=0.18)
                                        self.runner.stop_event.wait(0.25)
                                        last_action_at = time.monotonic()
                                        continue
                            self.runner.log(f"    当前点数 {vals} 常规与备选组合均无效，等待回合切换。")
                            turn_score = 0
                            self.runner.stop_event.wait(1.2)
                            continue

                        for idx in mv.keep_indices:
                            if cancelled():
                                break
                            die = active_pool[idx]
                            if not die.selected:
                                cx, cy = scale_point((die.click_x, die.click_y), obs.width, obs.height)
                                self._tap(cx, cy, wait=0.20)
                        if cancelled():
                            break
                        self.runner.stop_event.wait(0.25)

                        # Verify the selected subset was not rejected by a special effect (crimson diamond border)
                        if self.runner._capture_for_matching(screenshot, loading=True) is not False:
                            obs_chk = observe_board(screenshot)
                            if obs_chk.state == "select_dice" and any(d.blocked for d in obs_chk.dice):
                                chosen_key = tuple(sorted(mv.keep_indices))
                                rejected_subsets.add(chosen_key)
                                # Auto-detect Pair Emblem (成双成对徽记): 3-of-a-kind / 5-of-a-kind of {2,3,4,6} is rejected!
                                face_cnts = {v: mv.keep_values.count(v) for v in (2, 3, 4, 6)}
                                if not pair_mode and any(c in (3, 5) for c in face_cnts.values()):
                                    pair_mode = True
                                    rejected_subsets.clear()
                                    self.runner.log(
                                        f"    所选组合 {list(mv.keep_values)} 触发红框无效，自动切换为「对子徽记」计分模式并重算！"
                                    )
                                elif pair_mode and any(c in (2, 4) for c in face_cnts.values()):
                                    pair_mode = False
                                    rejected_subsets.clear()
                                    self.runner.log(
                                        f"    对子组合 {list(mv.keep_values)} 触发红框无效，自动切回标准计分模式并重算！"
                                    )
                                else:
                                    self.runner.log(
                                        f"    所选组合 {list(mv.keep_values)} 触发红框无效（疑似对手特殊效果限制），"
                                        "取消选中并自动尝试其他组合。"
                                    )
                                for d in obs_chk.dice:
                                    if (d.blocked or d.selected) and not cancelled():
                                        cx, cy = scale_point((d.click_x, d.click_y), obs_chk.width, obs_chk.height)
                                        self._tap(cx, cy, wait=0.18)
                                self.runner.stop_event.wait(0.25)
                                last_action_at = time.monotonic()
                                continue

                        if mv.action == "bank":
                            bx, by = scale_point(BANK_BTN, obs.width, obs.height)
                            total_dmg = turn_score + mv.gain
                            reason_txt = f"｜{mv.reason}" if mv.reason else ""
                            self.runner.log(
                                f"    点数 {vals} -> 选取 {list(mv.keep_values)} (+{mv.gain})，"
                                f"结算造成 {total_dmg} 伤害{reason_txt}。"
                            )
                            self._tap(bx, by, wait=1.6)
                            turn_score = 0
                            hot_dice_triggered = False
                        else:
                            rx, ry = scale_point(REROLL_BTN, obs.width, obs.height)
                            turn_score += mv.gain
                            if mv.remaining_dice == 0:
                                hot_dice_triggered = True
                            hot = "（连击重投6枚！）" if mv.remaining_dice == 0 else f"（重投剩余 {mv.remaining_dice} 枚）"
                            reason_txt = f"｜{mv.reason}" if mv.reason else ""
                            self.runner.log(
                                f"    点数 {vals} -> 选取 {list(mv.keep_values)} (+{mv.gain})，"
                                f"本回合累计 {turn_score}，继续重投{hot}{reason_txt}"
                            )
                            self._tap(rx, ry, wait=1.6)
                        last_action_at = time.monotonic()
                        continue

                    # 6. Non-board / transition / overworld / lobby screens -> OCR adaptive check
                    now = time.monotonic()
                    if now - last_ocr_at >= 1.1:
                        last_ocr_at = now
                        ef = self._ocr_frame(screenshot)
                        if ef is not None:
                            matched_strat, seen_core = self._extract_match_context(ef)
                            if seen_core and seen_core != core_archetype:
                                core_archetype = seen_core
                                if core_archetype == "resonance" and not pair_mode:
                                    pair_mode = True
                                    self.runner.log("    识别到核心徽记「聚响」，提前启用对子计分策略。")
                            if matched_strat is not None and ef.find("挑战详情", "开始挑战", "方块对决", "命运博弈", region=(0.02, 0.02, 0.90, 0.99)):
                                s_key = f"{matched_strat.name}:{matched_strat.mode}"
                                if active_strategy is None or s_key != f"{active_strategy.name}:{active_strategy.mode}":
                                    active_strategy = matched_strat
                                    active_weather = weather_modifiers_for(
                                        matched_strat.weather_code,
                                        phase_hp_cap=matched_strat.phase_hps[0],
                                    )
                                    using_retry_policy = opponent_losses.get(s_key, 0) > 0
                                    if matched_strat.core_archetype == "resonance" and not core_archetype:
                                        pair_mode = True
                                    if s_key != last_strategy_log_key:
                                        last_strategy_log_key = s_key
                                        pol_name = matched_strat.retry_policy if using_retry_policy else matched_strat.policy
                                        self.runner.log(
                                            f"    匹配对手策略：{matched_strat.name}（{matched_strat.mode}）"
                                            f"｜策略={pol_name}｜天气：{active_weather.note}"
                                        )
                            planned = _plan_ocr_action(
                                ef,
                                should_check_equip=recheck_equip_after_loss,
                                equip_checked=equip_checked,
                                prefer_esc_dialogue=(now - last_esc_at >= 2.5),
                                skip_npc_challenge=need_next_opponent,
                            )
                            if planned is not None:
                                label, target = planned
                                self.runner.log(f"    自适应推进：{label}")
                                if label == "再次挑战":
                                    turn_number = 0
                                    hot_dice_triggered = False
                                    using_retry_policy = True
                                    if active_strategy is not None:
                                        l_key = f"{active_strategy.name}:{active_strategy.mode}"
                                        opponent_losses[l_key] = opponent_losses.get(l_key, 0) + 1
                                        self.runner.log(
                                            f"    切换重战策略：{active_strategy.name} -> {active_strategy.retry_policy}（累计失利 {opponent_losses[l_key]} 次）"
                                        )
                                    if not checked_after_loss:
                                        # After a loss, re-check equipment once before retrying.
                                        equip_checked = False
                                        recheck_equip_after_loss = True
                                        checked_after_loss = True
                                if target == "open_preset_loadout":
                                    w_img, h_img = ef.image.size
                                    if preset_pending_use or ef.find("方案保存成功", region=(0.30, 0.14, 0.70, 0.36)):
                                        self.runner.log("    方案已保存，点击「使用方案」并退出返回挑战详情。")
                                        self._tap(*scale_point((1512, 924), w_img, h_img), wait=0.9)
                                        self._tap(*scale_point((1808, 62), w_img, h_img), wait=1.0)
                                        preset_pending_use = False
                                        preset_applied = False
                                        equip_checked = True
                                        recheck_equip_after_loss = False
                                        last_action_at = time.monotonic()
                                        continue
                                    blank = ef.find("空白方案", region=(0.04, 0.16, 0.45, 0.96))
                                    if blank is None:
                                        for _ in range(3):
                                            if cancelled():
                                                break
                                            if not self.runner.dry_run and hasattr(self.runner.controller, "scroll"):
                                                self.runner.controller.scroll(round(w_img * 0.25), round(h_img * 0.55), -5)
                                                self.runner.stop_event.wait(0.45)
                                            if self.runner._capture_for_matching(screenshot, loading=True) is False:
                                                break
                                            ef_sc = self._ocr_frame(screenshot)
                                            if ef_sc is not None:
                                                blank = ef_sc.find("空白方案", region=(0.04, 0.16, 0.45, 0.96))
                                                if blank is not None:
                                                    break
                                    if blank is not None:
                                        self.runner.log("    点击「空白方案」->「新建方案」。")
                                        self._tap(blank.center[0], blank.center[1], wait=0.45)
                                        self._tap(*scale_point((1530, 928), w_img, h_img), wait=0.85)
                                    else:
                                        # Scheme list already full: enter edit screen to apply a preset instead.
                                        self.runner.log("    未见空白方案，点击当前方案「编辑」进入预设方案。")
                                        self._tap(*scale_point((1512, 924), w_img, h_img), wait=0.85)
                                    preset_applied = False
                                    last_action_at = time.monotonic()
                                    continue
                                elif target == "pick_best_preset":
                                    w_img, h_img = ef.image.size
                                    all_cards: list[tuple[int, int, int, int]] = []
                                    page_sig: np.ndarray | None = None
                                    max_pages = 2
                                    scrolled_pages = 0
                                    for page in range(max_pages):
                                        if cancelled():
                                            break
                                        cur_ef = ef if page == 0 else self._ocr_frame(screenshot)
                                        if cur_ef is None:
                                            break
                                        cur_img = cur_ef.image.convert("RGB")
                                        norm_arr = np.asarray(
                                            cur_img.resize((1920, 1080)) if cur_img.size != (1920, 1080) else cur_img
                                        )
                                        page_cards: dict[tuple[int, int], int] = {}
                                        # Pass 1: full-frame OCR 'X/10' badges.
                                        for line in cur_ef.lines:
                                            words = line.get("words") or []
                                            if not words:
                                                continue
                                            txt = "".join(str(wd.get("text", "")) for wd in words)
                                            ratio = parse_owned_ratio(txt)
                                            if ratio is None:
                                                continue
                                            cx = (min(wd["x"] for wd in words) + max(wd["x"] + wd["width"] for wd in words)) * 960.0 / max(1, cur_img.width)
                                            cy = (min(wd["y"] for wd in words) + max(wd["y"] + wd["height"] for wd in words)) * 540.0 / max(1, cur_img.height)
                                            col = 0 if cx < 1050 else 1
                                            row = min(2, max(0, int((cy - 180) // 218)))
                                            page_cards[(row, col)] = max(page_cards.get((row, col), -1), ratio[0])
                                        # Pass 2: cropped padded grayscale OCR fallback for any missed badge.
                                        ocr = self._get_ocr()
                                        badge_tmp = screenshot.with_name("preset-badge.png")
                                        for row in range(3):
                                            for col in range(2):
                                                if (row, col) in page_cards or ocr is None:
                                                    continue
                                                x1, y1, x2, y2 = preset_card_badge_box(row, col)
                                                crop = Image.fromarray(norm_arr[y1:y2, x1:x2]).convert("L")
                                                padded = ImageOps.expand(
                                                    crop.resize((crop.width * 3, crop.height * 3), Image.Resampling.BICUBIC),
                                                    border=24,
                                                    fill=35,
                                                )
                                                padded.save(badge_tmp)
                                                try:
                                                    b_lines = ocr.recognize(badge_tmp, cancelled=cancelled, timeout=2)
                                                    b_txt = "".join(str(wd.get("text", "")) for ln in b_lines for wd in (ln.get("words") or []))
                                                    ratio = parse_owned_ratio(b_txt)
                                                    if ratio is not None:
                                                        page_cards[(row, col)] = ratio[0]
                                                except Exception:
                                                    pass
                                        for (row, col), owned in page_cards.items():
                                            all_cards.append((page, row, col, owned))
                                        self.runner.log(
                                            f"    预设第 {page + 1} 页拥有数：" + "，".join(
                                                f"({r + 1}行{c + 1}列={o})" for (r, c), o in sorted(page_cards.items())
                                            )
                                        )
                                        if page == 0 and preset_modal_has_scrollbar(screenshot) and not self.runner.dry_run and hasattr(self.runner.controller, "scroll"):
                                            page_sig = norm_arr[240:820, 320:1700].copy()
                                            self.runner.controller.scroll(round(w_img * 0.50), round(h_img * 0.52), -6)
                                            self.runner.stop_event.wait(0.55)
                                            if self.runner._capture_for_matching(screenshot, loading=True) is False:
                                                break
                                            with Image.open(screenshot) as nxt_im:
                                                nxt_arr = np.asarray(nxt_im.convert("RGB").resize((1920, 1080)))
                                            if float(np.abs(nxt_arr[240:820, 320:1700].astype(np.float32) - page_sig.astype(np.float32)).mean()) >= 4.0:
                                                scrolled_pages = 1
                                                continue
                                        break
                                    best = choose_best_preset_card(all_cards)
                                    if best is not None:
                                        b_page, b_row, b_col, b_owned = best
                                        if scrolled_pages > 0 and b_page < scrolled_pages and not self.runner.dry_run and hasattr(self.runner.controller, "scroll"):
                                            self.runner.controller.scroll(round(w_img * 0.50), round(h_img * 0.52), 8)
                                            self.runner.stop_event.wait(0.55)
                                        cx, cy = scale_point(preset_card_slot_center(b_row, b_col), w_img, h_img)
                                        self.runner.log(
                                            f"    选中预设方案：第 {b_page + 1} 页 {b_row + 1} 行 {b_col + 1} 列（拥有 {b_owned} 件），点击「应用方案」。"
                                        )
                                        self._tap(cx, cy, wait=0.45)
                                        apply_btn = ef.find("应用方案", region=(0.68, 0.78, 0.94, 0.94))
                                        ax, ay = apply_btn.center if apply_btn else scale_point((1564, 905), w_img, h_img)
                                        self._tap(ax, ay, wait=0.75)
                                        preset_applied = True
                                        preset_pending_use = True
                                    else:
                                        self.runner.log("    未识别到预设拥有数，默认应用右侧下方的推荐预设。")
                                        self._tap(*scale_point(preset_card_slot_center(1, 0), w_img, h_img), wait=0.45)
                                        self._tap(*scale_point((1564, 905), w_img, h_img), wait=0.75)
                                        preset_applied = True
                                        preset_pending_use = True
                                    last_action_at = time.monotonic()
                                    continue
                                elif target == "auto_equip_dice":
                                    w_img, h_img = ef.image.size
                                    if not preset_applied:
                                        # Arrived directly at edit page (e.g. scheme list full): click 预设方案 first.
                                        preset_edit = ef.find("预设方案", region=(0.50, 0.78, 0.76, 0.94))
                                        self.runner.log("    当前处于编辑页，点击「预设方案」打开预设列表。")
                                        self._tap(*(preset_edit.center if preset_edit else scale_point((1150, 922), w_img, h_img)), wait=0.75)
                                        last_action_at = time.monotonic()
                                        continue
                                    self.runner.log("    预设已应用，点击「完成调整」。")
                                    self._tap(*scale_point((1527, 938), w_img, h_img), wait=0.9)
                                    preset_pending_use = True
                                    last_action_at = time.monotonic()
                                    continue
                                elif target == "wheel_f":
                                    if not self.runner.dry_run and hasattr(self.runner.controller, "scroll"):
                                        self.runner.controller.scroll(round(ef.image.width * 0.5), round(ef.image.height * 0.5), -1)
                                        self.runner.stop_event.wait(0.35)
                                    self._press("f", wait=1.2)
                                elif isinstance(target, str) and target.startswith("key:"):
                                    k = target.split(":", 1)[1]
                                    if k == "esc":
                                        last_esc_at = time.monotonic()
                                    self._press(k, wait=0.9 if k == "esc" else 1.2)
                                elif target == "quest_not_unlocked":
                                    msg = "检测到「方块对决·命运博弈」前置引导任务尚未完成（当前停留在任务界面），请先手动完成前置任务并解锁正式活动页面后再启动。"
                                    self.runner.log(f"    {msg}")
                                    raise TaskSafetyStop(msg)
                                elif target == "skip_occupied_opponent":
                                    skip_opponent_index += 1
                                    w_img, h_img = ef.image.size
                                    pick_pt = find_first_unbeaten_opponent(screenshot, skip_count=skip_opponent_index)
                                    if pick_pt is not None:
                                        self.runner.log(f"    当前对手被任务占用，自动跳过并切换本章节下一位对手（跳过 {skip_opponent_index}）。")
                                        self._tap(*scale_point(pick_pt, w_img, h_img), wait=0.9)
                                    else:
                                        lv = _extract_first_int(ef, (0.04, 0.08, 0.28, 0.22))
                                        roman_ys = (305, 400, 495, 590, 685, 785, 880)
                                        if lv is not None and 1 <= lv <= len(roman_ys):
                                            self.runner.log(f"    本章节其余对手均已清空或被占用，自动切至命运等级 {lv} 章节页签。")
                                            skip_opponent_index = 0
                                            self._tap(*scale_point((130, roman_ys[lv - 1]), w_img, h_img), wait=0.9)
                                    last_action_at = time.monotonic()
                                    continue
                                elif target == "pick_map_opponent":
                                    w_img, h_img = ef.image.size
                                    pick_pt = find_first_unbeaten_opponent(screenshot, skip_count=skip_opponent_index)
                                    if pick_pt is not None:
                                        self._tap(*scale_point(pick_pt, w_img, h_img), wait=0.9)
                                    else:
                                        # Current Roman-numeral chapter tab has no unbeaten opponents -> switch to Fate Level N tab
                                        lv = _extract_first_int(ef, (0.04, 0.08, 0.28, 0.22))
                                        roman_ys = (305, 400, 495, 590, 685, 785, 880)
                                        if lv is not None and 1 <= lv <= len(roman_ys):
                                            self.runner.log(f"    当前章节未见待挑战对手，自动切至命运等级 {lv} 章节页签。")
                                            self._tap(*scale_point((130, roman_ys[lv - 1]), w_img, h_img), wait=0.9)
                                    last_action_at = time.monotonic()
                                    continue
                                elif label == "前往对手位置":
                                    # Prefer challenging the chapter's final Rank-Up Boss first (unlocks emblem/legendary die)
                                    boss_pt = find_unbeaten_chapter_boss(screenshot)
                                    if boss_pt is not None:
                                        w_img, h_img = ef.image.size
                                        self.runner.log("    检测到本章节最终晋级 Boss 尚未击败，优先选中并挑战该 Boss。")
                                        self._tap(*scale_point(boss_pt, w_img, h_img), wait=0.9)
                                        go_btn_streak = 0
                                        last_action_at = time.monotonic()
                                        continue
                                    go_btn_streak += 1
                                    if go_btn_streak >= 4:
                                        msg = "连续点击「前往」未触发快速旅行（目标可能位于未解锁信标的区域，如旧伊甸），请手动前往或切换其他对手后再启动。"
                                        self.runner.log(f"    {msg}")
                                        raise TaskSafetyStop(msg)
                                    self._tap(target[0], target[1], wait=1.0)
                                    fast_traveled_at = None
                                    need_next_opponent = False
                                    last_action_at = time.monotonic()
                                    continue
                                else:
                                    go_btn_streak = 0
                                    self._tap(target[0], target[1], wait=1.0)
                                if label == "确认快速旅行":
                                    fast_traveled_at = time.monotonic()
                                    flight_attempts = 0
                                    need_next_opponent = False
                                elif label == "前往对手位置":
                                    fast_traveled_at = None
                                    need_next_opponent = False
                                else:
                                    fast_traveled_at = None
                                last_action_at = time.monotonic()
                                continue
                            elif need_next_opponent and now - last_f1_at >= 3.5 and (
                                Daily154Navigation._overworld_hud_ready(screenshot)
                                or ef.find("再次挑战", "离开", region=(0.60, 0.44, 0.88, 0.72)) is not None
                                or ef.find("Lv.", "Lv", region=(0.54, 0.90, 0.66, 0.99)) is not None
                            ):
                                # Back in overworld / indoor tavern after winning (including Rank-Up Bosses!):
                                # press F1 to open Activity -> 方块对决 -> 寻找对手 -> next chapter / next opponent.
                                self.runner.log("    本场已胜利且战后对话结束，按 F1 打开活动页前往下一位对手。")
                                last_f1_at = now
                                self._press("f1", wait=1.3)
                                last_action_at = time.monotonic()
                                continue
                            elif (
                                not need_next_opponent
                                and now - last_board_at >= 15.0
                                and Daily154Navigation._overworld_hud_ready(screenshot)
                                and find_dice_waypoint(screenshot) is None
                                and (
                                    find_overhead_level_badge(screenshot) is not None
                                    or self._find_nearby_npc_overhead(ef) is not None
                                )
                            ):
                                # Close to NPC so floating waypoint disappeared: walk directly toward overhead level badge/title
                                if self._walk_to_nearby_waypoint(screenshot, max_steps=14):
                                    # Immediately run OCR on the next frame and suppress blind camera spinning!
                                    last_ocr_at = 0.0
                                    suppress_camera_scan_until = time.monotonic() + 3.5
                                    last_action_at = time.monotonic()
                                    continue

                    # 7. Overworld dice waypoint -> check different-layer badge first, then try 隧铠 flight
                    det_now = self._detect_marker(screenshot)
                    has_wp = det_now is not None
                    if has_wp:
                        camera_scan_steps = 0
                    if has_wp and not need_next_opponent and det_now.diff_layer:
                        msg = "检测到目标 NPC 带有分层图标（位于地底或室内不同层），请手动走到该 NPC 面前后再次启动。"
                        self.runner.log(f"    {msg}")
                        raise TaskSafetyStop(msg)

                    if (
                        self.gadget_key
                        and not need_next_opponent
                        and flight_attempts < 3
                        and (fast_traveled_at is None or now - fast_traveled_at >= 4.0)
                    ):
                        if has_wp:
                            flight_attempts += 1
                            self._different_layer_detected = False
                            if self._fly_to_dice_waypoint(screenshot):
                                fast_traveled_at = None
                                last_action_at = time.monotonic()
                                continue
                            if self._different_layer_detected:
                                msg = "检测到目标 NPC 带有分层图标（位于地底或室内不同层），请手动走到该 NPC 面前后再次启动。"
                                self.runner.log(f"    {msg}")
                                raise TaskSafetyStop(msg)
                            last_action_at = time.monotonic()
                        elif fast_traveled_at is not None and now - fast_traveled_at >= 6.0 and camera_scan_steps < 12:
                            # After teleport or landing, lift camera pitch (in case looking at ground) and pan
                            camera_scan_steps += 1
                            self._turn_camera(420, -120 if camera_scan_steps <= 3 else 0)
                            self.runner.stop_event.wait(0.22)
                            continue

                    # 8. Started directly in overworld with no tracked waypoint -> lift pitch & pan if minimap shows dice, else press F1
                    # (Never spin camera if we're already standing in front of an NPC badge or just spotted an [F] prompt!)
                    has_mm_dice = (not has_wp) and (find_minimap_dice(screenshot) is not None)
                    has_npc_badge = (not has_wp) and (find_overhead_level_badge(screenshot) is not None)
                    if (
                        not has_wp
                        and not need_next_opponent
                        and not has_npc_badge
                        and now >= suppress_camera_scan_until
                        and (flight_attempts > 0 or has_mm_dice)
                        and fast_traveled_at is None
                        and camera_scan_steps < 12
                        and now - last_action_at >= 1.2
                        and Daily154Navigation._overworld_hud_ready(screenshot)
                    ):
                        # Camera pitched down or NPC behind us: lift pitch + pan horizontally to spot waypoint
                        camera_scan_steps += 1
                        self._turn_camera(450, -140 if camera_scan_steps <= 3 else 0)
                        self.runner.stop_event.wait(0.22)
                        continue
                    elif (
                        not has_wp
                        and flight_attempts == 0
                        and fast_traveled_at is None
                        and now - last_board_at >= 25.0
                        and now - last_action_at >= 2.5
                        and now - last_f1_at >= 4.5
                        and Daily154Navigation._overworld_hud_ready(screenshot)
                    ):
                        self.runner.log("    当前处于大世界且未发现对手标志，按 F1 打开活动页面。")
                        last_f1_at = now
                        self._press("f1", wait=1.3)
                        last_action_at = time.monotonic()
                        continue

                    # Only stop for manual walk-in when the user explicitly disabled 隧铠 flight
                    if not self.gadget_key and fast_traveled_at is not None and now - fast_traveled_at >= 10.0:
                        self.runner.log("    已传送至目标对手附近信标（隧铠已禁用），请手动走到对手 NPC 面前后再次启动。")
                        raise TaskSafetyStop("已传送至目标对手附近信标，请手动走到对手 NPC 面前后再次启动。")

                    if now - last_action_at >= self.idle_timeout:
                        if matches_won > 0:
                            self.runner.log(
                                f"    已胜利 {matches_won} 场；当前画面未发现可继续推进的活动控件，已安全停止。"
                            )
                            break
                        raise TaskNeedsReview(
                            "未检测到「方块对决·命运博弈」对局或活动入口。请靠近对手 NPC 或打开活动界面后重试。"
                        )

                    if now - last_waiting_log_at >= 8.0:
                        last_waiting_log_at = now
                        self.runner.log("    等待对手回合或加载界面完成...")
                    self.runner.stop_event.wait(0.35)
        finally:
            self._close_ocr()

        return {"matches_won": matches_won}


def run_dice_duel(runner, *, max_matches: int = 30, gadget_key: str = "T") -> dict[str, int]:
    return DiceDuelSession(runner, max_matches=max_matches, gadget_key=gadget_key).run()
