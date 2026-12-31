"""Keep the 1.5.4 route, adding explicit confirmation around its transitions."""
from pathlib import Path
import time

import numpy as np
from PIL import Image

from tasks.daily_154 import (Daily154Navigation, DAILY_ZONE_BUTTON_Y_OFFSETS, DAILY_ZONE_TEMPLATES)
from tasks.daily_activity import claimable_activity_chest
from tasks.daily_checks import DailyStepChecks
from tasks.daily_radio import DailyRadioVision
from tasks.daily_team import team_start_target
from tasks.weekly_rewards import WeeklyRewardsVision
from tasks.terminal_navigation import terminal_target
from tasks.tacet_navigation import tacet_card_list_present
from tasks.combat_4c_entrance import EntranceFrame
from windows_ocr import WindowsOcr


ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT


class VerifiedDailyNavigation(Daily154Navigation):
    def __init__(self, runner):
        super().__init__(runner)
        object.__setattr__(self, '_checks', DailyStepChecks(runner))
        object.__setattr__(self, '_ocr', None)
        object.__setattr__(self, '_ocr_unavailable', False)

    def _run_daily_routine(self, step):
        try:
            super()._run_daily_routine(step)
        finally:
            if self._ocr is not None:
                self._ocr.close()
        if self.dry_run or self.stop_event.is_set() or self.weekly_rewards_pending:
            return
        # 呜呜企划-整备活动已结束，日常收尾不再尝试核销邮币。

    def _run_daily_battle(self, step, skill_key, ultimate_key, cycle_index):
        super()._run_daily_battle(step, skill_key, ultimate_key, cycle_index)
        if not self.stop_event.is_set():
            self._runner._switch_to_slot_two_for_reward(cycle_index)

    def _collect_daily_reward(self, cycle_index):
        return self._runner._collect_daily_reward_in_stages(cycle_index)

    def _terminal(self, path):
        return terminal_target(path, ROOT/'templates/daily', '索拉指南') is not None

    def _panel(self, path, label='索拉指南'):
        return self._runner._terminal_destination_ready(path, label)

    def _battle(self, path):
        return self._runner._daily_combat_visible(path)

    def _world(self, path):
        if not self._runner._overworld_hud_ready(path):
            return False
        if (callable(getattr(type(self.controller), 'active_character_slot', None))
                and self.controller.active_character_slot(path) is not None
                and not self._runner._daily_combat_visible(path)
                and self._runner._read_daily_settlement(path) is None):
            return True
        # Team portraits and the pale action buttons can satisfy the coarse HUD
        # brightness checks, regardless of which characters occupy the slots.
        if team_start_target(path) is not None:
            return False
        # Radio weapon art/menu icons can satisfy the coarse HUD brightness
        # check. A known open menu must not acknowledge "returned to world".
        if self._panel(path, '先约电台') or self._panel(path) or self._terminal(path):
            return False
        return (not self._runner._daily_combat_visible(path)
                and self._runner._read_daily_settlement(path) is None)

    def _normal(self, path):
        return (self._world(path) or self._battle(path) or self._panel(path) or self._panel(path, '先约电台')
                or self._terminal(path) or self._runner._read_daily_settlement(path) is not None)

    def _tap(self, point):
        if self.stop_event.is_set():
            return False
        if callable(getattr(type(self.controller), 'tap_team_guarded', None)):
            try:
                self.controller.tap_team_guarded(*point)
            except RuntimeError as error:
                self.log(f'    点击前复核未通过，重新定位：{error}')
                return False
            return not self.stop_event.is_set()
        self.controller.tap(*point)
        return True

    def _ratio_point(self, path, x, y):
        with Image.open(path) as image:
            return round(image.width*x), round(image.height*y)

    def _match(self, path, template, threshold=.8):
        match = self._find_daily_template(template, threshold=threshold, screenshot=path)
        if match is not None and template == 'one_click_claim.png':
            with Image.open(path) as image:
                patch = np.asarray(image.crop((match.x, match.y, match.x+match.width, match.y+match.height)).convert('RGB'), dtype=np.int16)
            gold = (patch[:, :, 0] > 150) & (patch[:, :, 1] > 120) & (patch[:, :, 0]-patch[:, :, 2] > 25)
            if float(gold.mean()) < .015:
                return None  # Disabled grey claim buttons are not pending rewards.
        return match

    def _open_terminal_destination(self, label, x_ratio=None, y_ratio=None, *, require_transition=False,
                                   open_terminal_directly=False):
        radio_exit_attempts = 0
        initial_action_taken = False
        initial_escape = False
        f2_tried = False
        esc_fallback_tried = False
        point = confirmation = None
        radio_open = False

        def ready(path):
            nonlocal point, confirmation, radio_open
            # The terminal icon anchors the entry. Check it before classifying
            # the radio, whose icons can also match on a different menu.
            point = terminal_target(path, ROOT/'templates/daily', label)
            confirmation = None
            radio_open = False
            if point is not None:
                return False
            if open_terminal_directly:
                if self._panel(path, label):
                    return True
                if not initial_action_taken:
                    return False
            if label == '索拉指南':
                confirmation = self._radio_obtained_confirmation(path)
                if confirmation is not None:
                    return False
                radio_open = self._panel(path, '先约电台')
                return not radio_open and not open_terminal_directly and self._panel(path, label)
            return self._panel(path, label)

        def action(path):
            nonlocal radio_exit_attempts, initial_action_taken, initial_escape, f2_tried, esc_fallback_tried
            initial_escape = False
            if point is not None:
                initial_action_taken = True
                return self._tap(point)
            if open_terminal_directly and not initial_action_taken and not self.stop_event.is_set():
                initial_action_taken = True
                initial_escape = True
                if label == '索拉指南':
                    f2_tried = True
                    self.controller.press_key('F2', 70)
                    self.log('    开场按 F2 直接打开索拉指南。')
                    return True
                self.controller.press_key('ESC', 70)
                self.log(f'    开场按 Esc 打开终端，继续定位{label}。')
                return True
            if confirmation is not None:
                return self._tap(confirmation.center)
            if radio_open:
                use_close_button = radio_exit_attempts % 2 == 1
                radio_exit_attempts += 1
                if use_close_button and self._tap_page_close(path):
                    return True
                if not self.stop_event.is_set():
                    self.controller.press_key('ESC', 70)
                    return True
                return False
            if (label == '索拉指南' and open_terminal_directly and f2_tried
                    and not esc_fallback_tried and not self.stop_event.is_set()):
                esc_fallback_tried = True
                self.controller.press_key('ESC', 70)
                self.log('    F2 未打开索拉指南，改按 Esc 打开终端继续定位。')
                return True
            if not open_terminal_directly and self._world(path) and not self.stop_event.is_set():
                if label == '索拉指南' and not f2_tried:
                    f2_tried = True
                    self.controller.press_key('F2', 70)
                    self.log('    大世界按 F2 直接打开索拉指南。')
                    return True
                self.controller.press_key('ESC', 70)
                return True
            return False

        return self._checks.transition('进入'+label, ready, action,
                                       timeout=40 if label == '索拉指南' else 22, max_actions=6,
                                       action_delay=lambda: (2.6 if f2_tried and not esc_fallback_tried else .2) if initial_escape else 2.6)

    def _tap_page_close(self, path):
        if self._panel(path, '先约电台'):
            match = DailyRadioVision(ROOT/'templates/daily').close(path)
        elif self._panel(path):
            match = self._match(path, 'guide_close.png', .87)
        else:
            return False
        return self._tap(match.center) if match else False

    def _close_page(self):
        return self._checks.transition('退出页面并返回终端／大世界',
                                       lambda p: self._terminal(p) or self._world(p), self._tap_page_close)

    def _start_target(self, path):
        target = team_start_target(path)
        if target is not None:
            return target
        if tacet_card_list_present(path) or self._terminal(path):
            return None
        if self._world(path) or self._battle(path) or self._runner._read_daily_settlement(path) is not None:
            return None
        with Image.open(path) as source:
            image = source.convert('RGB')
        width, height = image.size
        # Require a pale filled button pill before invoking Windows OCR so dark
        # or artwork loading screens never spend seconds OCR-ing progress bars.
        rgb = np.asarray(image)
        x1, x2, y1, y2 = round(width*.76), round(width*.98), round(height*.86), round(height*.97)
        area = rgb[y1:y2, x1:x2]
        pale = (area.min(axis=2) > 155) & (area.max(axis=2)-area.min(axis=2) < 100)
        rows = np.flatnonzero(pale.mean(axis=1) > .55)
        if not len(rows):
            return None
        groups = np.split(rows, np.flatnonzero(np.diff(rows) > 2)+1)
        pill_center = None
        for group in groups:
            if not height*.028 <= len(group) <= height*.10:
                continue
            columns = np.flatnonzero(pale[group[0]:group[-1]+1].mean(axis=0) > .55)
            if not len(columns) or columns[-1]-columns[0] < width*.12:
                continue
            button = area[group[0]:group[-1]+1, columns[0]:columns[-1]+1]
            ink = float((button.max(axis=2) < 110).mean())
            if .01 < ink < .25:
                pill_center = x1+int((columns[0]+columns[-1])//2), y1+int((group[0]+group[-1])//2)
                break
        if pill_center is None:
            return None
        # The third character's portrait/name ends above this bottom strip.
        left, top = round(width*.76), round(height*.86)
        cropped = image.crop((left, top, round(width*.99), round(height*.99)))
        if not self._ocr_unavailable:
            try:
                if self._ocr is None:
                    object.__setattr__(self, '_ocr', WindowsOcr())
                crop_path = ROOT/'_daily_start_check.png'
                cropped.save(crop_path)
                lines = self._ocr.recognize(crop_path, cancelled=self.stop_event.is_set, timeout=2)
                box = EntranceFrame(cropped, lines).find('开启挑战', '开始挑战')
                if box:
                    return box.center[0]+left, box.center[1]+top
            except (OSError, RuntimeError):
                object.__setattr__(self, '_ocr_unavailable', True)
                if self._ocr is not None:
                    self._ocr.close()
                    object.__setattr__(self, '_ocr', None)
        return pill_center

    def _tap_start(self, path):
        point = self._start_target(path)
        if point is None:
            return False
        with Image.open(path) as source:
            width, height = source.size
        if not (width*.78 <= point[0] <= width*.98 and height*.86 <= point[1] <= height*.97):
            return False
        if self.stop_event.is_set():
            return False
        if callable(getattr(type(self.controller), 'tap_precise', None)):
            try:
                self.controller.tap_precise(*point)
            except RuntimeError as error:
                self.log(f'    开启挑战点击未确认，重新截图定位：{error}')
                return False
            return not self.stop_event.is_set()
        return self._tap(point)

    def _locate_zone_row(self, path, template, width, height, *, title_only=False):
        if template in DAILY_ZONE_BUTTON_Y_OFFSETS:
            result = self._find_new_daily_zone(path, template)
            if result is None:
                return None, None
            title, button = result
            if title_only:
                return title, None
            point = button.center if button and height*.20 < button.center[1] < height*.94 else None
            return title, point

        numbered = template in ('zone_huangshi_gaodi_1.png', 'zone_huangshi_gaodi_2.png')
        threshold = .97 if numbered else .88
        if template == 'zone_luori_diyu.png':
            # The recorded title scores about .82 even when the full row is visible.
            threshold = .80
        base = self._fast_scales()[0]
        title = self._find_daily_template(template, threshold=threshold, screenshot=path,
            template_crop=(6, 18, 304 if numbered else 201, 58),
            scales=[base, base*.97, base*1.03],
            region=(round(width*.36), round(height*.16), round(width*.71), round(height*.92)))
        if title is None or title_only:
            return title, None
        y = title.center[1]
        # The button is commonly lower than the title, within the same card.
        # Restrict both the search and the accepted click to that card's span.
        top = max(round(height*.19), y-round(height*.022))
        bottom = min(round(height*.94), y+round(height*.080))
        if bottom-top < round(height*.024):
            return title, None
        for name, scale in (('zone_direct_challenge.png', base), ('zone_go_native.png', base*1600/1920)):
            button = self._find_daily_template(name, threshold=.78 if template == 'zone_luori_diyu.png' else .80, screenshot=path,
                scales=[scale, scale*.94, scale*1.06],
                region=(round(width*.79), top, round(width*.97), bottom))
            if button and self._runner._daily_row_button_ready(
                    path, button.center[1], center_x=button.center[0], matched_label=True):
                return title, button.center
        return title, None

    def _enter_zone(self, zone_template):
        candidate = None

        def source_action(path):
            nonlocal candidate
            previous, candidate = candidate, None
            if team_start_target(path) is not None or not tacet_card_list_present(path):
                return False
            with Image.open(path) as image:
                width, height = image.size
            if not self._runner._guide_tacet_section_selected(path, round(height*.73)):
                return False
            _, point = self._locate_zone_row(path, zone_template, width, height)
            if point is None:
                return False
            # The list can keep moving after the last wheel event.
            if previous is None or max(abs(a-b) for a, b in zip(previous, point)) > max(3, round(height*.005)):
                candidate = point
                return False
            return self._tap(point)
        return self._checks.transition('进入所选无音区的队伍页面',
            lambda p: self._restart_battle_visible(p) or self._start_target(p) is not None,
            source_action, timeout=35, capture=lambda path: self._capture_for_matching(path, loading=True))

    def _tap_ratio(self, x_ratio, y_ratio, pause=1.):
        if abs(x_ratio-.86) < .005 and abs(y_ratio-.92) < .005:
            ready = self._checks.transition('开启挑战并进入战斗', self._restart_battle_visible,
                self._tap_start,
                timeout=90, capture=lambda path: self._capture_for_matching(path, loading=True))
            self._runner._daily_entry_ready = ready
            return ready
        if abs(x_ratio-.957) < .005 and abs(y_ratio-.058) < .005:
            return self._close_page()
        if abs(x_ratio-.744) < .005 and abs(y_ratio-.257) < .005:
            return self._open_terminal_destination('先约电台')
        if abs(x_ratio-.515) < .005 and abs(y_ratio-.671) < .005:
            return self._open_terminal_destination('索拉指南')
        if abs(x_ratio-.039) < .005 and abs(y_ratio-.174) < .012:
            return self._open_activity_page()
        return super()._tap_ratio(x_ratio, y_ratio, pause)

    def _activity_ready(self, path):
        if not self._daily_activity_page_present(path) or self._weekly_travel_page_present(path):
            return False
        return self._match(path, 'activity_title.png', .82) is not None

    def _open_activity_page(self):
        def select(path):
            if self._weekly_travel_page_present(path):
                return self._tap(self._ratio_point(path, .174, .13))
            return self._panel(path) and self._tap(self._ratio_point(path, .039, .174))
        return self._checks.transition('打开活跃度领取页面', self._activity_ready, select, max_actions=5)

    def _confirm_daily_exit_if_present(self, timeout=3.):
        if getattr(self, '_exit_verified', False):
            return True
        return super()._confirm_daily_exit_if_present(timeout)

    def _collect_daily_activity_rewards(self):
        if self.stop_event.is_set():
            return
        self.log('    无音区结算完成，进入活跃行迹领取任务与里程碑奖励。')
        direct = getattr(self, '_exit_verified', False)
        self._exit_verified = False
        if not self._open_terminal_destination('索拉指南', open_terminal_directly=direct) or self.stop_event.is_set():
            return
        if not self._open_activity_page():
            return
        path = self._checks.screenshot
        for _ in range(36):
            if self.stop_event.is_set():
                return
            self._capture_for_matching(path)
            rows = self._yellow_claim_rows(path) if self._activity_ready(path) else []
            if not rows:
                self._sleep_interruptible(.2)
                self._capture_for_matching(path)
                if self._activity_ready(path) and not self._yellow_claim_rows(path):
                    break
                continue
            count, row_y = len(rows), rows[0]
            def action(screen):
                fresh = self._yellow_claim_rows(screen) if self._activity_ready(screen) else []
                target = next((y for y in fresh if abs(y-row_y) <= 12), None)
                return target is not None and self._tap((self._ratio_point(screen, .88, 0)[0], target))
            def claimed(screen):
                fresh = self._yellow_claim_rows(screen)
                return self._activity_ready(screen) and (
                    len(fresh) < count or all(abs(y-row_y) > 25 for y in fresh))
            self._checks.transition('领取当前黄色任务奖励', claimed, action,
                recovery=lambda p: self._tap(self._ratio_point(p, .13, .86)) if not self._normal(p) else False)
        else:
            raise RuntimeError('已逐项复核36次，任务奖励尚未清空；未提前推进。')
        def highest_chest(screen):
            for tier in (100, 80, 60, 40, 20):
                point = claimable_activity_chest(screen, tier)
                if point is not None:
                    return point
            return None

        def claim_chest(screen):
            point = highest_chest(screen) if self._activity_ready(screen) else None
            return point is not None and self._tap(point)

        if not self._checks.transition('领取并复核活跃度里程碑宝箱',
                lambda screen: self._activity_ready(screen) and highest_chest(screen) is None,
                claim_chest, timeout=30, max_actions=8, max_recoveries=8,
                recovery=lambda screen: not self._activity_ready(screen)
                and self._tap(self._ratio_point(screen, .13, .86))):
            return
        self._close_page()

    def _collect_daily_battlepass_rewards(self):
        if self.stop_event.is_set():
            return
        if not self._open_terminal_destination('先约电台'):
            return
        for tab, label in ((2, '电台任务一键领取'), (1, '大众频道一键领取')):
            if not self._wait_daily_battlepass_tab(tab):
                return
            def settled(path):
                return (self._daily_battlepass_tab_selected(path, tab)
                        and self._radio_obtained_confirmation(path) is None
                        and self._match(path, 'one_click_claim.png', .66) is None)

            def claim_or_confirm(path):
                confirmation = self._radio_obtained_confirmation(path)
                if confirmation is not None:
                    return self._tap(confirmation.center)
                if self._daily_battlepass_tab_selected(path, tab):
                    claim = self._match(path, 'one_click_claim.png', .66)
                    return claim is not None and self._tap(claim.center)
                # The ordinary obtained overlay also closes on empty space.
                if not self._normal(path):
                    return self._tap(self._ratio_point(path, .13, .86))
                return False

            if not self._checks.transition(label, settled, claim_or_confirm, timeout=18, max_actions=5):
                return

    def _radio_obtained_confirmation(self, path):
        return DailyRadioVision(ROOT/'templates/daily').obtained_confirmation(path)

    def _click_daily_template(self, template_name, label, *, timeout=10., threshold=.72, region_ratio=None):
        def source_action(path):
            if region_ratio is not None:
                with Image.open(path) as source:
                    width, height = source.size
                x1, y1, x2, y2 = region_ratio
                region = (round(width * x1), round(height * y1), round(width * x2), round(height * y2))
                match = self._find_daily_template(template_name, threshold=threshold, region=region, screenshot=path)
            else:
                match = self._match(path, template_name, threshold)
            return self._tap(match.center) if match is not None else False
        if template_name == 'guide_battle_tab.png':
            destination = lambda p: self._guide_material_page_present(p) or (
                self._runner._guide_tacet_section_selected(p, self._ratio_point(p, 0, .73)[1]) and tacet_card_list_present(p))
        elif template_name == 'restart_challenge.png':
            self._runner._daily_restart_pending = True
            self._runner._daily_restart_confirmed = False
            self._runner._daily_restart_ready = False
            self._runner._click_daily_settlement_action('restart', wait_for_disappearance=False)
            path = self._checks.screenshot
            deadline = time.monotonic()+60
            next_confirm = 0.
            next_restart = time.monotonic()+1.8
            restarts = 1
            while time.monotonic() < deadline and not self.stop_event.is_set():
                if self._capture_for_matching(path, loading=True) is False:
                    self._sleep_interruptible(.15)
                    continue
                if self.stop_event.is_set():
                    return False
                prompt = self._match(path, 'insufficient_continue.png', .82)
                if prompt is not None:
                    if time.monotonic() >= next_confirm and self._tap(prompt.center):
                        self.log('    已确认体力不足继续挑战，等待战斗画面。')
                        next_confirm = time.monotonic()+1.2
                else:
                    settled = self._runner._read_daily_settlement(path)
                    if settled is None and self._restart_battle_visible(path):
                        self._runner._daily_restart_confirmed = True
                        self._runner._daily_restart_ready = True
                        return True
                    if settled is not None and restarts < 3 and time.monotonic() >= next_restart:
                        if self._tap(settled.restart.center):
                            restarts += 1
                            next_restart = time.monotonic()+1.8
                self._sleep_interruptible(.12)
            if self.stop_event.is_set():
                return False
            raise RuntimeError('重开后未确认下一轮战斗画面。')
        elif template_name == 'exit_instance.png':
            def recover(path):
                return self._tap(self._ratio_point(path, .657, .628)) if self._daily_exit_confirmation_present(path) else False
            try:
                self._exit_verified = self._checks.transition(
                    '退出副本并回到大世界', self._world, source_action,
                    timeout=75, recovery=recover,
                    capture=lambda path: self._capture_for_matching(path, loading=True),
                )
            except RuntimeError as exc:
                from tasks.models import TaskSafetyStop
                raise TaskSafetyStop(f'两轮无音区已完成，退出副本复核未通过，已停止以免重复挑战消耗体力：{exc}') from exc
            return self._exit_verified
        elif template_name == 'one_click_claim.png':
            def claim_finished(path):
                return (self._radio_obtained_confirmation(path) is None
                        and self._match(path, template_name, threshold) is None and self._normal(path))

            def handle_claim(path):
                confirmation = self._radio_obtained_confirmation(path)
                if confirmation is not None:
                    return self._tap(confirmation.center)
                return source_action(path)

            return self._checks.transition(label, claim_finished, handle_claim, timeout=max(12, timeout),
                recovery=lambda p: not self._normal(p) and self._tap(self._ratio_point(p, .13, .86)))
        else:
            # Claim buttons can become disabled without disappearing. Confirm
            # the return to the same known page; callers recheck remaining claims.
            destination = lambda p: self._match(p, template_name, threshold) is None and self._normal(p)
        return self._checks.transition(label, destination, source_action, timeout=max(12, timeout))

    def _restart_battle_visible(self, path):
        return self._battle(path)

    def _click_optional_daily_template(self, template_name, label, *, timeout=3., threshold=.72):
        if self.stop_event.is_set():
            return False
        if template_name == 'insufficient_continue.png' and getattr(self._runner, '_daily_restart_confirmed', False):
            self._runner._daily_restart_confirmed = False
            self.log('    已确认进入第二轮，立即接续战斗。')
            return False
        missing = 0
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline and not self.stop_event.is_set():
            self._capture_for_matching(self._checks.screenshot)
            if self._match(self._checks.screenshot, template_name, threshold) is not None:
                self._click_daily_template(template_name, label, timeout=timeout, threshold=threshold)
                return True
            missing = missing+1 if self._normal(self._checks.screenshot) else 0
            if missing >= 2:
                self.log(f'    已复核「{label}」当前无可领取／确认按钮，继续。')
                return False
            self._sleep_interruptible(.2)
        if self.stop_event.is_set():
            return False
        raise RuntimeError(f'未确认「{label}」是否可领取，已等待并复核，保留当前页面。')

    def _dismiss_reward_overlay_safely(self):
        def dismiss(path):
            confirmation = self._radio_obtained_confirmation(path)
            point = confirmation.center if confirmation is not None else self._ratio_point(path, .13, .86)
            return self._tap(point)

        return self._checks.transition('奖励提示关闭并返回原页面',
            lambda p: self._radio_obtained_confirmation(p) is None and self._normal(p), dismiss)

    def _wait_for_daily_success(self, cycle_index):
        return self._checks.transition(f'第{cycle_index}轮挑战成功结算',
                                      lambda p: self._runner._read_daily_settlement(p) is not None, timeout=25)

    def _wait_daily_battlepass_tab(self, tab):
        def select(path):
            return self._panel(path, '先约电台') and self._tap(
                self._ratio_point(path, .039, .174 if tab == 1 else .299))
        return self._checks.transition(f'打开先约电台第{tab}个标签',
            lambda path: self._daily_battlepass_tab_selected(path, tab), select)

    def _continue_daily_into_weekly_travel(self):
        if self.stop_event.is_set():
            return
        self.log('    电台领取结束，返回索拉指南复核周常完成情况。')
        if self.stop_event.is_set() or not self._open_terminal_destination('索拉指南'):
            return
        if not self._open_activity_page():
            return
        self._continue_daily_from_open_guide_page()

    def try_weekly_entry(self, weekly, *, check_only=False):
        """Handle standalone launches outside the park. Unknown pages stay with the park runner."""
        from game_launch import login_screen
        path = self._checks.screenshot
        matcher = self._runner.matcher
        previous = matcher.templates_dir
        matcher.templates_dir = ROOT/'templates/daily'
        try:
            for frame in range(2):
                if self.stop_event.is_set():
                    return True
                self._capture_for_matching(path)
                if self.stop_event.is_set():
                    return True
                # The bright park home screen also passes the coarse world HUD check.
                if weekly is not None:
                    with Image.open(path) as image:
                        w, h = image.size
                    if (weekly._find_daily_template('menu1.png', threshold=.78,
                            region=(int(w*.70), int(h*.76), w, h), scales=[w/1920], screenshot=path)
                            or weekly._find_weekly_saved_button(path, w, h)):
                        return False
                if self._terminal(path):
                    page = 'terminal'
                elif self._panel(path):
                    page = 'guide'
                elif self._world(path) and not login_screen(path):
                    slot = getattr(type(self.controller), 'active_character_slot', None)
                    if callable(slot) and self.controller.active_character_slot(path) is None:
                        return False
                    page = 'world'
                else:
                    return False
                if frame == 0:
                    first = page
                    self._sleep_interruptible(.2)
                elif page != first:
                    return False
            self.log('    周常：从当前界面进入索拉指南，检查周度游历。')
            if page != 'guide' and not self._open_terminal_destination('索拉指南'):
                return True
            self._continue_daily_from_open_guide_page(weekly, check_only=check_only)
            return True
        finally:
            matcher.templates_dir = previous

    def _continue_daily_from_open_guide_page(self, weekly=None, *, check_only=False):
        vision = WeeklyRewardsVision(ROOT/'templates/weekly')
        state = ['']
        def classify(screen):
            current = vision.guide_status(screen) if self._panel(screen) else None
            stable = bool(current) and state[0] == current
            state[0] = current
            return stable

        def select_progress(screen):
            if not state[0] and self._panel(screen):
                weekly_tab = vision.inactive_tab(screen)
                if weekly_tab is not None:
                    return self._tap(weekly_tab.center)
                if self._match(screen, 'activity_title.png', .82) and self._daily_activity_page_present(screen):
                    return self._tap(self._ratio_point(screen, .345, .14))
                return self._tap(self._ratio_point(screen, .039, .174))
            return False
        if not self._checks.transition('周常完成状态', classify, select_progress):
            return
        if self.stop_event.is_set():
            return
        if check_only:
            status = '已完成' if state[0] == 'completed' else '未完成'
            self.log(f'周常入口检查成功：周度游历{status}，保留指南页面，未开始游园。')
            return
        if state[0] == 'completed':
            self.log('任务完成：周常已完成')
            self._close_page()
        elif weekly is not None:
            self.log('    已确认周度游历未完成，按本次选择的轮数启动幻梦游园。')
            weekly.start_from_guide()
        else:
            self.log('    已复核周度游历仍未完成，接入1.5.0周常流程。')
            self._start_weekly_travel_from_selected_page()

    def _activity_title_present(self, screen) -> bool:
        try:
            with Image.open(screen) as source:
                width, height = source.size
            region = (round(width * .02), round(height * .04), round(width * .26), round(height * .16))
            if self._find_daily_template('activity_title.png', threshold=.82, region=region, screenshot=screen) is not None:
                return True
        except OSError:
            pass
        return self._match(screen, 'activity_title.png', .82) is not None

    def _start_weekly_travel_from_selected_page(self):
        from tasks.weekly_150 import continue_from_daily
        return continue_from_daily(self._runner)

    def _open_daily_tacet_field(self, zone_template: str) -> bool:
        self.log("    打开索拉指南 → 素材获取 → 无音清剿。")
        if not self._open_terminal_destination("索拉指南", 0.515, 0.671, open_terminal_directly=True):
            return False
        vision = WeeklyRewardsVision(ROOT/'templates/weekly')
        state = ['']

        def daily_state(screen):
            previous = state[0]
            if not self._panel(screen):
                state[0] = ''
            elif self._weekly_travel_page_present(screen):
                state[0] = 'complete'
            elif self._daily_activity_page_present(screen) and (
                    vision.inactive_tab(screen) or self._activity_title_present(screen)):
                state[0] = 'complete' if self._daily_activity_score_full(screen) else 'pending'
            else:
                state[0] = ''
            return bool(state[0]) and previous == state[0]

        def select_activity(screen):
            if not state[0] and self._panel(screen):
                return self._tap(self._ratio_point(screen, .039, .174))
            return False

        if not self._checks.transition('日常活跃度或周度游历页面', daily_state, select_activity):
            return False
        if state[0] == 'complete':
            return False
        self._click_daily_template(
            "guide_battle_tab.png",
            "索拉指南左侧战斗按钮",
            timeout=8.0,
            threshold=0.78,
            region_ratio=(0.015, 0.10, 0.095, 0.88),
        )
        self._select_daily_tacet_section()

        screenshot = APP_DIR / "_runtime_screenshot.png"
        previous_panel = None
        search_direction = -1
        reversed_search = False
        stationary = 0
        partial_attempts = 0
        zone_order = tuple(DAILY_ZONE_TEMPLATES.values())
        target_index = zone_order.index(zone_template) if zone_template in zone_order else -1
        fast_search = target_index >= 5
        fine_search = False
        anchors = sorted((index for index in range(len(zone_order)) if index != target_index),
                         key=lambda index: abs(index - target_index))
        for _ in range(40):
            if self.stop_event.is_set():
                return False
            _path, width, height = self._capture_size(screenshot)
            title, point = self._locate_zone_row(screenshot, zone_template, width, height)
            if point is not None:
                self.log(f"    已定位「{self.daily_zone_name}」同行按钮，复核后点击。")
                if not self._enter_zone(zone_template):
                    return False
                self.log("    队伍界面点击“开启挑战”，不修改队伍。")
                return self._tap_ratio(.86, .92, 5.0)

            with Image.open(screenshot) as image:
                panel = image.crop((round(width*.37), round(height*.19),
                                    round(width*.96), round(height*.94))).convert('L')
                sample = np.asarray(panel.resize((64, 48)), dtype=np.int16)
            stationary = stationary+1 if previous_panel is not None and np.abs(sample-previous_panel).mean() < 1.5 else 0
            previous_panel = sample
            if title is not None:
                partial_attempts += 1
                if partial_attempts > 6:
                    raise RuntimeError(f'已找到「{self.daily_zone_name}」，但同一行的挑战按钮无法确认。')
                # Move the card toward the middle. At the middle, a missing
                # button is not evidence that scrolling would make it appear.
                row_y = title.center[1]/height
                if .34 <= row_y <= .66:
                    self._sleep_interruptible(.35)
                    continue
                scroll = 240 if row_y < .34 else -240
            else:
                if stationary >= 2:
                    if reversed_search:
                        break
                    search_direction = 1
                    reversed_search = True
                    stationary = 0
                    fine_search = True
                elif fast_search:
                    for index in anchors:
                        anchor, _ = self._locate_zone_row(
                            screenshot, zone_order[index], width, height, title_only=True)
                        if anchor is None:
                            continue
                        distance = target_index - index
                        direction = -1 if distance > 0 else 1
                        fine_search |= abs(distance) <= 2 or direction != search_direction
                        search_direction = direction
                        break
                step = 240 if fine_search else 960 if fast_search else 480
                scroll = step * search_direction
            x, y = round(width*.91), round(height*.60)
            if hasattr(self.controller, 'screenshot_to_client'):
                x, y = self.controller.screenshot_to_client(x, y)
            self.controller.wheel_at(x, y, scroll)
            self._sleep_interruptible(.40)
        if self.stop_event.is_set():
            return False
        raise RuntimeError(f'无音清剿列表中未确认「{self.daily_zone_name}」的挑战入口。')
