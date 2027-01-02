"""Guide navigation for material domains and the opt-in story dialog task."""
from functools import lru_cache
from pathlib import Path
import time

import numpy as np
from PIL import Image

from combat_vision import enemy_health_bar_present
from image_matcher import _match_single_scale_gray
from tasks.combat_4c_entrance import EntranceFrame
from tasks.daily_checks import DailyStepChecks
from tasks.daily_settlement import DailySettlement
from tasks.daily_team import team_start_target
from tasks.models import TaskNeedsReview
from windows_client import BlankGameCapture, ClickTargetChanged
from windows_ocr import WindowsOcr


APP_DIR = Path(__file__).resolve().parent.parent
SCREENSHOT = APP_DIR / "_runtime_screenshot.png"
# Ordered newest region first (matching DAILY_ZONE_NAMES), and by the in-game
# 索拉指南 weapon order inside each region: 迅刀 -> 音感仪 -> 长刃 -> 臂铠 -> 佩枪.
FORGERY_ZONES = (
    # 4.0 新联邦（午夜系列）
    "午夜的追忆",
    "午夜的暴雨",
    "午夜的污羽",
    "午夜的轰燃",
    "午夜的低鸣",
    # 3.x 梦州（云渊系列）
    "陨翼云渊",
    "静灭云渊",
    "裂斩云渊",
    "碎蚀云渊",
    "沉熄云渊",
    # 3.x 拉海洛（旧殿 / 终课系列）
    "荒萋旧殿",
    "残照终课",
    "灾逆旧殿",
    "虚诞终课",
    "余烬终课",
    # 2.x 黎那汐塔（庭园 / 海渊系列）
    "赦罪庭园",
    "浸礼海渊",
    "赞颂庭园",
    "祝祭海渊",
    "告解海渊",
    # 1.x 瑝珑（废都 / 之森系列）
    "熔毁废都",
    "旋雾之森",
    "侵蚀废都",
    "流月之森",
    "欲燃之森",
)
FORGERY_ZONE_TEMPLATES = {
    "陨翼云渊": "forgery_zone_1.png",
    "静灭云渊": "forgery_zone_2.png",
    "裂斩云渊": "forgery_zone_3.png",
    "碎蚀云渊": "forgery_zone_4.png",
    "沉熄云渊": "forgery_zone_5.png",
}


def _icon_edges(image):
    return np.hypot(*np.gradient(np.asarray(image, dtype=np.float64)))


@lru_cache(maxsize=12)
def _forgery_icon_edges(side):
    path = APP_DIR/'templates/daily/guide_forgery_icon.png'
    with Image.open(path) as source:
        return _icon_edges(source.convert('L').resize((side, side), Image.Resampling.LANCZOS))


def forgery_category(screenshot):
    """Find the crossed-tools glyph in the sidebar, including when its colors invert."""
    with Image.open(screenshot) as source:
        width, height = source.size
        left, top = round(width*.10), round(height*.14)
        region = source.crop((left, top, round(width*.15), round(height*.94))).convert('L')
        scene = _icon_edges(region)
        native_side = 61*width/1920
        for factor in (1., .97, 1.03):
            side = max(8, round(native_side*factor))
            if side >= min(scene.shape):
                continue
            icon = _match_single_scale_gray(scene, _forgery_icon_edges(side))
            if icon.score < .78:
                continue
            x, y = left+icon.center[0], top+icon.center[1]
            # The active card has a pale fill. Read its interior away from the
            # glyph and labels so a bright label on an inactive card can't pass.
            pad = round(height*.016)
            background = np.asarray(source.crop(
                (round(width*.267), y-pad, round(width*.315), y+pad)).convert('L'))
            selected = background.size > 0 and float((background > 150).mean()) >= .75
            return (x, y), selected
    return None


class GuideFrames:
    def __init__(self, runner, ocr):
        self.runner = runner
        self.ocr = ocr
        self.stamp = None
        self.frame = None

    def read(self, path):
        stamp = path.stat().st_mtime_ns
        if self.stamp != stamp:
            with Image.open(path) as source:
                image = source.copy()
            lines = self.ocr.recognize(path, cancelled=self.runner.stop_event.is_set)
            self.frame = EntranceFrame(image, lines)
            self.stamp = stamp
        return self.frame

    def tap(self, point):
        if point is None or self.runner.stop_event.is_set():
            return False
        self.runner.controller.tap(*point)
        return True


@lru_cache(maxsize=48)
def _story_skip_icon_edges(side, name, soft):
    import cv2
    with Image.open(APP_DIR/f'templates/daily/{name}.png') as source:
        icon = np.asarray(source.convert('L').resize((side, side), Image.Resampling.LANCZOS))
    if soft:
        icon = cv2.GaussianBlur(icon, (0, 0), 1.1)
    return _icon_edges(icon).astype(np.float32)


def _story_skip_icon(image):
    import cv2
    width, height = image.size
    left, top = round(width*.018), round(height*.018)
    region = image.crop((left, top, round(width*.105), round(height*.245))).convert('L')
    gray = np.asarray(region)
    scene = _icon_edges(region).astype(np.float32)
    base = 49 * min(width/1920, height/1080)
    # A softened hexagon alone resembles other controls. Use a stricter
    # threshold on softened templates and only look in the top-left strip.
    sizes = dict.fromkeys((round(base), round(base)-1, round(base)+1,
                           round(base*.94), round(base*1.06)))
    for soft, threshold in ((False, .76), (True, .86)):
        best, point = threshold, None
        for side in sizes:
            if not 8 <= side < min(scene.shape):
                continue
            for name in ('story_skip_icon', 'story_skip_icon_light'):
                icon = _story_skip_icon_edges(side, name, soft)
                # Omit the outermost pixels affected by the moving background.
                margin = max(1, round(side*.06)) if soft else 0
                end = side - margin
                scores = cv2.matchTemplate(scene[margin:scene.shape[0]-margin, margin:scene.shape[1]-margin],
                                           icon[margin:end, margin:end], cv2.TM_CCOEFF_NORMED)
                _, score, _, (x, y) = cv2.minMaxLoc(scores)
                if score < best or scene[y:y+side, x:x+side].std() < icon.std()*.08:
                    continue
                # The play and skip controls share the hexagon and triangle.
                # Only skip has a dark vertical stroke just beyond the triangle.
                patch = cv2.resize(gray[y:y+side, x:x+side], (49, 49))
                rows = patch[[17, 18, 19, 29, 30, 31]].mean(axis=0)
                if max(min(rows[i-4], rows[i+3]) - rows[i] for i in range(28, 32)) < 5:
                    continue
                best, point = score, (left+x+side//2, top+y+side//2)
                if score >= .92:
                    return point
        if point:
            return point
    return None


@lru_cache(maxsize=16)
def _summary_label(name, width, height):
    with Image.open(APP_DIR/f'templates/daily/story_summary_{name}.png') as source:
        return np.asarray(source.resize((width, height), Image.Resampling.LANCZOS), dtype=np.float64)


def _summary_skip(frame, visual):
    width, height = frame.image.size
    has_title = frame.find('剧情梗概', region=(.25, .12, .75, .48)) is not None
    has_continue = frame.find('继续观看', region=(.12, .54, .50, .86)) is not None
    right = frame.find('跳过剧情', region=(.50, .54, .88, .86))
    if right is None and has_title and has_continue:
        right = frame.find('跳过', region=(.50, .54, .88, .86))
    if right and (has_title or has_continue):
        return right.center

    # Windows OCR may be unavailable. Require both labels on the same row (supports legacy + 4.0 white pill UI).
    scale = min(width/1920, height/1080)
    if scale < .3 or not visual:
        return None
    w, h = round(136*scale), round(40*scale)
    top = round(.56*height)
    bottom = round(.82*height)
    for pair in ((('skip', 340), ('continue', -345)), (('skip_v4', 255), ('continue_v4', -259))):
        points = []
        matched = True
        for name, offset in pair:
            if not (APP_DIR/f'templates/daily/story_summary_{name}.png').exists():
                matched = False
                break
            x = round(width/2 + offset*scale)
            left = max(0, x - round(160*scale))
            right_x = min(width, x + round(160*scale))
            area = frame.image.crop((left, top, right_x, bottom))
            match = _match_single_scale_gray(np.asarray(area.convert('L'), dtype=np.float64),
                                               _summary_label(name, w, h))
            if match.score < .78:
                matched = False
                break
            points.append((left+match.center[0], top+match.center[1]))
        if matched and len(points) == 2 and abs(points[0][1]-points[1][1]) <= .018*height:
            return points[0]
    return None


def _skip_target(frame, pending, *, visual=True):
    summary = _summary_skip(frame, visual)
    if summary:
        return 'confirm', summary
    dialog = frame.find('是否跳过', '确认跳过', '确定跳过', '跳过当前剧情',
                        region=(.20,.22,.80,.64))
    if dialog or (pending and frame.find('跳过后', region=(.20,.28,.80,.64))):
        button = frame.find('确认', '确定', '跳过', region=(.49,.52,.79,.83))
        if button and (not dialog or button.y > dialog.y + dialog.height):
            return 'confirm', button.center
        return None, None
    button = frame.find('跳过', 'skip', region=(.015,.014,.22,.235))
    if button is None:
        button = frame.find('跳过剧情', 'skip', region=(.77,.014,.99,.235))
    point = button.center if button else (_story_skip_icon(frame.image) if visual else None)
    return ('skip', point) if point else (None, None)


def _same_story_target(previous, target, size):
    if previous is None or target[1] is None or target[0] != previous[0]:
        return False
    return all(abs(current - last) <= length * .012
               for current, last, length in zip(target[1], previous[1], size))


def run_story_skip(runner):
    if runner.dry_run:
        return
    controller = runner.controller
    ocr = None
    pending_until = 0.
    next_click = {'skip': 0., 'confirm': 0.}
    last_sent = None
    previous = None
    runner.log('    剧情跳过已开启。切回鸣潮后开始识别，关闭开关或按停止键可结束。')
    try:
        try:
            ocr = WindowsOcr()
        except (OSError, RuntimeError) as exc:
            runner.log(f'    剧情跳过无法启动文字识别，使用跳过图标识别。{exc}')
        while not runner.stop_event.is_set():
            if not controller.is_foreground():
                previous = last_sent = None
                runner._sleep_interruptible(.5)
                continue
            try:
                controller.screencap(SCREENSHOT, foreground_only=True)
                with Image.open(SCREENSHOT) as source:
                    image = source.copy()
                # Do not wait for a full-screen OCR pass when the icon or button pair is visible.
                lines = None
                target = _skip_target(EntranceFrame(image, []), False)
                if target[1] is None and ocr is not None:
                    try:
                        lines = ocr.recognize(SCREENSHOT, cancelled=runner.stop_event.is_set)
                    except InterruptedError:
                        if runner.stop_event.is_set():
                            return
                        raise
                    except RuntimeError as exc:
                        runner.log(f'    剧情跳过的文字识别不可用，将继续识别跳过图标。{exc}')
                        worker, ocr = ocr, None
                        worker.close()
                now = time.monotonic()
                if lines:
                    target = _skip_target(EntranceFrame(image, lines), now < pending_until, visual=False)
                retry = False
                if not controller.is_foreground():
                    previous = None
                elif (_same_story_target(previous, target, image.size)
                      and now >= next_click[target[0]] and not runner.stop_event.is_set()):
                    result = controller.tap(*target[1], precise=True, verify_bounds=True, foreground_only=True)
                    previous = None
                    if result.get('cancelled'):
                        retry = True
                    else:
                        kind, point = target
                        pending_until = now + 12 if kind == 'skip' else 0.
                        next_click[kind] = now + .65
                        label = '剧情跳过图标' if kind == 'skip' else '跳过剧情确认按钮'
                        action = '按钮仍在，已重试' if _same_story_target(last_sent, target, image.size) else '已点击'
                        runner.log(f'    {action}{label} {point}。')
                        last_sent = target
                else:
                    retry = bool(previous and previous[1])
                    previous = target
                    if not target[1]:
                        last_sent = None
            except (BlankGameCapture, ClickTargetChanged):
                previous = None
                retry = True
            runner._sleep_interruptible(.10 if retry or (previous and previous[1]) else .20)
    finally:
        if ocr is not None:
            ocr.close()


class ForgeryChallenge(GuideFrames):
    def __init__(self, runner, ocr, target):
        super().__init__(runner, ocr)
        self.target = target
        self.checks = DailyStepChecks(runner, SCREENSHOT)

    def guide(self, path):
        return self.read(path).find('索拉指南', '活跃行迹', '素材获取', region=(.01,.01,.36,.23))

    def challenge_prompt(self, path):
        if self.runner._overworld_hud_ready(path):
            if self.runner._tower_template_present(path, 'start_prompt.png', (.50, .32, .95, .75)):
                return True
            return self.read(path).find('开启挑战', '开始挑战', region=(.47,.27,.90,.77))
        return None

    def battle(self, path):
        if not self.runner._overworld_hud_ready(path):
            return False
        with Image.open(path) as image:
            return enemy_health_bar_present(image)

    def loaded(self, path):
        runner = self.runner
        return (runner._overworld_hud_ready(path)
                and team_start_target(path) is None
                and runner.controller.active_character_slot(path) is not None)

    def detail_button(self, path):
        frame = self.read(path)
        if frame.find(self.target, region=(.30,.03,.98,.31)):
            return frame.find('开启挑战', '开始挑战', '前往挑战', '进入副本',
                              region=(.72,.75,.985,.99))
        return None

    def _detail_button_any(self, path):
        frame = self.read(path)
        button = frame.find('开启挑战', '开始挑战', '前往挑战', '进入副本',
                            region=(.72, .75, .985, .99))
        if button is None:
            return None, None
        for zone in FORGERY_ZONES:
            if frame.find(zone, region=(.30, .03, .98, .31)) is not None:
                return zone, button
        return None, None

    def _refill_visible(self, path):
        match = self.runner._find_daily_template('refill_dialog.png', threshold=.80, screenshot=path)
        if match is not None and isinstance(getattr(match, 'score', None), (int, float)):
            return True
        return self.read(path).find('体力不足', '结晶波片不足', region=(.20, .22, .80, .72)) is not None

    def _domain_objective_visible(self, path):
        return self.read(path).find(
            '凝素领域', '击败所有', '剩余敌人', '挑战目标',
            region=(.01, .08, .32, .48),
        ) is not None

    def _detect_initial_stage(self):
        """Detect the current screen so Forgery Challenge can start from anywhere."""
        if self.runner._capture_for_matching(SCREENSHOT) is False or not SCREENSHOT.is_file():
            return 'navigate', None
        if not isinstance(getattr(self.read(SCREENSHOT), 'lines', None), (list, tuple)):
            return 'navigate', None
        if self._refill_visible(SCREENSHOT):
            return 'refill', None
        settled = self.runner._read_daily_settlement(SCREENSHOT)
        if isinstance(settled, DailySettlement):
            return 'settlement', settled
        claim_btn = self.claim_button(SCREENSHOT)
        if claim_btn is not None and hasattr(claim_btn, 'center'):
            return 'claim', claim_btn
        team_pt = team_start_target(SCREENSHOT)
        if team_pt is not None:
            return 'team', team_pt
        zone_name, detail_btn = self._detail_button_any(SCREENSHOT)
        if detail_btn is not None:
            return 'detail', (zone_name, detail_btn)
        if self.runner._guide_material_page_present(SCREENSHOT) is True:
            return 'navigate', None
        if self.challenge_prompt(SCREENSHOT):
            return 'prompt', None
        if self.runner._daily_combat_visible(SCREENSHOT) is True or (
            self.runner._overworld_hud_ready(SCREENSHOT) is True and self.battle(SCREENSHOT) is True
        ):
            return 'battle', None
        if self.runner._daily_battle_end_present(SCREENSHOT, combat_visible=False) is True:
            return 'reward', None
        if (self.loaded(SCREENSHOT) is True
                and self._domain_objective_visible(SCREENSHOT)
                and self.runner._daily_reward_orb_location(SCREENSHOT)[0] is not None):
            return 'domain_orb', None
        return 'navigate', None

    def _list_signature(self, path):
        with Image.open(path) as image:
            width, height = image.size
            crop = image.crop((round(width*.34), round(height*.16),
                               round(width*.96), round(height*.88))).convert('L').resize((160, 120))
            return np.asarray(crop, dtype=np.float32)

    def select_row(self, path, scroll_direction=-1):
        title = None
        template_name = FORGERY_ZONE_TEMPLATES.get(self.target)
        if template_name:
            with Image.open(path) as image:
                width, height = image.size
            title = self._find_row_label(path, template_name, width, height,
                                         (.36, .15, .56, .90))
            if title is not None:
                row = title.center[1]/height
                button = self._find_row_label(path, 'forgery_direct.png', width, height,
                                              (.81, max(.16, row-.018), .98, min(.89, row+.068)))
                if button is not None:
                    return self.tap(button.center)
        frame = self.read(path)
        title = title or frame.find(self.target, region=(.34,.13,.76,.93))
        if title is not None:
            height = frame.image.height
            row = title.center[1] / height
            button = frame.find('直接挑战', '前往', '传送',
                                region=(.75, max(.15,row-.025), .985, min(.91,row+.085)))
            if button is not None:
                return self.tap(button.center)
        x, y = round(frame.image.width*.90), round(frame.image.height*.62)
        controller = self.runner.controller
        x, y = controller.screenshot_to_client(x, y)
        step = 120 if title is not None and row < .30 else -120 if title else 480 * scroll_direction
        controller.wheel_at(x, y, step)
        return True

    def _find_row_label(self, path, template, width, height, region):
        scale = width/1920
        return self.runner._find_daily_template(
            str(APP_DIR/'templates/daily'/template), threshold=.86, screenshot=path,
            scales=[scale, scale*.97, scale*1.03],
            region=tuple(round(v*(width if i%2 == 0 else height)) for i, v in enumerate(region)),
        )

    def _start_team_into_domain(self):
        def start_team(path):
            target = team_start_target(path)
            return self.tap(target) if target is not None else False
        return self.checks.transition('进入凝素领域', self.loaded, start_team,
                                      require_action=True, timeout=60)

    def enter(self, *, start_detail=None):
        runner = self.runner
        if start_detail is not None:
            zone_name, detail_btn = start_detail
            self.runner.log(f'    检测到已在「{zone_name}」详情页，直接进入当前关卡。')
            self.tap(detail_btn.center)
            deadline = time.monotonic() + 25
            while not runner.stop_event.is_set() and time.monotonic() < deadline:
                runner._sleep_interruptible(.25)
                runner._capture_for_matching(SCREENSHOT)
                if team_start_target(SCREENSHOT) is not None:
                    return self._start_team_into_domain()
                if self.battle(SCREENSHOT) or self.challenge_prompt(SCREENSHOT) or self.loaded(SCREENSHOT):
                    return True
            raise RuntimeError(f'未能从「{zone_name}」详情页进入凝素领域。')
        runner._capture_for_matching(SCREENSHOT)
        if not runner._guide_material_page_present(SCREENSHOT):
            if not self.guide(SCREENSHOT):
                runner._open_terminal_destination('索拉指南')
            runner._click_daily_template('guide_battle_tab.png', '索拉指南战斗标签', threshold=.78,
                                         region_ratio=(.01,.10,.10,.88))
        def category(path):
            if runner._guide_material_page_present(path):
                return forgery_category(path)
            return None

        def open_category(path):
            state = category(path)
            return self.tap(state[0]) if state and not state[1] else False

        def selected(path):
            state = category(path)
            return bool(state and state[1])

        if not self.checks.transition('打开凝素领域列表', selected, open_category, timeout=16):
            return False
        deadline, next_click = time.monotonic()+65, 0.
        scroll_dir = -1
        last_sig = None
        stalled = 0
        for _ in range(50):
            if runner.stop_event.is_set() or time.monotonic() >= deadline:
                return False
            runner._capture_for_matching(SCREENSHOT)
            team = team_start_target(SCREENSHOT)
            if team is not None:
                break
            if self.battle(SCREENSHOT) or self.challenge_prompt(SCREENSHOT):
                return True
            if time.monotonic() >= next_click:
                button = self.detail_button(SCREENSHOT)
                if button is not None:
                    self.tap(button.center)
                    next_click = time.monotonic()+1.5
                    stalled = 0
                elif selected(SCREENSHOT):
                    sig = self._list_signature(SCREENSHOT)
                    if last_sig is not None and float(np.abs(sig - last_sig).mean()) < 1.2:
                        stalled += 1
                        if stalled >= 2:
                            scroll_dir = -scroll_dir
                            stalled = 0
                            self.runner.log(f'    凝素领域列表已到边界，反向滚动查找「{self.target}」。')
                    else:
                        stalled = 0
                    last_sig = sig
                    self.select_row(SCREENSHOT, scroll_direction=scroll_dir)
                    next_click = time.monotonic()+.45
            runner._sleep_interruptible(.20)
        else:
            raise RuntimeError(f'未能确认凝素领域「{self.target}」的入口。')
        return self._start_team_into_domain()

    def start_combat(self, *, approach):
        interacted = False

        def fighting(path):
            return (self.battle(path) and not self.challenge_prompt(path)
                    and (interacted or self.runner._daily_reward_orb_location(path)[0] is None))

        def interact(path):
            nonlocal interacted
            if self.read(path).find('体力不足', '结晶波片不足', region=(.20,.22,.80,.72)):
                raise TaskNeedsReview('凝素领域体力不足，已停止刷取。')
            if self.challenge_prompt(path) and not self.runner.stop_event.is_set():
                self.runner.controller.release_keys()
                self.runner.controller.press_key('F', 100)
                interacted = True
                self.runner.log('    已识别光球的开始挑战提示，按 F 开启凝素领域战斗。')
                return True
            return False
        def walk(path):
            if approach and self.loaded(path):
                target_x, _, _ = self.runner._daily_reward_orb_location(path)
                self.runner._step_toward_challenge_orb(path, target_x)
                return True
            return False
        return self.checks.transition('通过光球开启凝素领域战斗', fighting, interact, timeout=35,
                                      recovery=walk, max_recoveries=18, recovery_delay=.2,
                                      capture=lambda path: self.runner._capture_for_matching(path, loading=True))

    def claim_button(self, path):
        with Image.open(path) as image:
            width, height = image.size
        if self.runner._find_daily_template('reward_dialog_title.png', threshold=.83,
                screenshot=path, scales=[width/1920],
                region=(round(width*.21), round(height*.26), round(width*.40), round(height*.42))) is None:
            return None
        return self.read(path).find('单倍领取', '领取奖励', region=(.24,.53,.77,.75))

    def claim(self, cycle):
        button = self.claim_button(SCREENSHOT)
        if button is None or not self.tap(button.center):
            raise RuntimeError('未确认凝素领域的单倍领取按钮。')
        state = self.runner._wait_daily_claim_state(8)
        if state == 'refill':
            raise TaskNeedsReview('凝素领域体力不足，已停止刷取。')
        if state != 'success':
            raise RuntimeError('凝素领域未确认领取成功，请检查当前体力及结算页面。')
        self.runner.log(f'    凝素领域第{cycle}轮已领取奖励。')

    def run(self, step):
        stage, payload = self._detect_initial_stage()
        if stage == 'refill':
            raise TaskNeedsReview('凝素领域体力不足，已停止刷取。')
        if stage == 'settlement':
            self.runner.log('    检测到已在凝素领域结算界面，直接点击「重新挑战」继续刷取。')
            self.runner._click_daily_settlement_action('restart')
            self.runner._daily_restart_pending = False
            start_mode = 'prompt'
        elif stage == 'claim':
            self.runner.log('    检测到已在领奖弹窗，直接领取当前轮奖励并继续。')
            start_mode = 'claim'
        elif stage == 'reward':
            self.runner.log('    检测到当前战斗已结束，直接前往领取奖励并继续。')
            start_mode = 'reward'
        elif stage == 'battle':
            self.runner.log('    检测到已在凝素领域战斗中，直接接管战斗并继续刷取。')
            start_mode = 'battle'
        elif stage in ('prompt', 'domain_orb'):
            self.runner.log('    检测到已进入凝素领域，直接靠近光球开启挑战。')
            start_mode = 'prompt'
        elif stage == 'team':
            self.runner.log('    检测到已在编队出发界面，直接进入凝素领域。')
            if not self._start_team_into_domain():
                if not self.runner.stop_event.is_set():
                    raise RuntimeError('从编队界面进入凝素领域超时。')
                return
            start_mode = 'prompt'
        elif stage == 'detail':
            if not self.enter(start_detail=payload):
                if not self.runner.stop_event.is_set():
                    raise RuntimeError(f'未能从详情页进入凝素领域「{payload[0]}」。')
                return
            start_mode = 'prompt'
        else:
            if not self.enter():
                if not self.runner.stop_event.is_set():
                    raise RuntimeError(f'等待凝素领域「{self.target}」入口超时。')
                return
            start_mode = 'prompt'
        cycles = max(1, int(self.runner.max_cycles or 1))
        for cycle in range(1, cycles+1):
            cur_mode = start_mode if cycle == 1 else 'prompt'
            if cur_mode == 'prompt':
                if not self.start_combat(approach=True):
                    return
            if cur_mode in ('prompt', 'battle'):
                while not self.runner.stop_event.is_set():
                    self.runner._run_tower_battle(step, SCREENSHOT, mode='forgery', end_check=self.battle_ended)
                    if self.runner.stop_event.is_set():
                        return
                    if self.runner._collect_daily_reward(cycle, claim_dialog=self.claim_button,
                                                         claim_reward=self.claim):
                        break
            elif cur_mode == 'reward':
                while not self.runner.stop_event.is_set():
                    if self.runner._collect_daily_reward(cycle, claim_dialog=self.claim_button,
                                                         claim_reward=self.claim):
                        break
            elif cur_mode == 'claim':
                self.claim(cycle)
            if self.runner.stop_event.is_set():
                return
            self.runner._wait_for_daily_success(cycle)
            if cycle < cycles:
                self.runner._click_daily_settlement_action('restart')
                self.runner._daily_restart_pending = False

    def battle_ended(self, path):
        return self.runner._daily_battle_end_present(path, combat_visible=self.battle(path))


def run_forgery_challenge(runner, step):
    if runner.dry_run:
        return
    ocr = WindowsOcr()
    try:
        ForgeryChallenge(runner, ocr, step.text).run(step)
    finally:
        ocr.close()
        runner.controller.release_keys()
