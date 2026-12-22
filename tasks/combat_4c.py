"""4C 战斗、轮换、吸收与重开流程。"""

import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

from combat_rotation import BattleMonitor, IdleAttackWorker, RotationClock, SLOT_NAMES, SWITCH_ACTIONS
from tasks.models import Step, TaskSafetyStop
from tasks.revive_4c import read_revive_dialog


APP_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = APP_DIR / "templates"
ROLE_SCREENSHOT = APP_DIR / "_role_screenshot.png"


class Combat4CTask:
    def _run_4c_combat(self, step: Step) -> None:
        required = (
            "press_keys",
            "press_key",
            "press_binding",
            "left_click",
            "hold_left_button",
            "middle_click",
            "wheel_at",
            "move_mouse_relative",
            "release_keys",
        )
        if any(not hasattr(self.controller, name) for name in required):
            raise RuntimeError("4C刷取目前只支持 PC 客户端窗口。")
        skill_key = self.controller.normalize_input_binding(self.combat_skill_key)
        ultimate_key = self.controller.normalize_input_binding(self.combat_ultimate_key)
        cycle_count = max(1, int(self.max_cycles or 1))
        overworld = step.text == 'overworld'
        if self.dry_run:
            self.log(
                f"    干运行：计划执行 {cycle_count} 轮；每轮开打先按鼠标中键锁定敌人，"
                f"然后按4C预设依次执行 {len(self.rotation_presets.get('combat_4c', self.rotation_modules))} 个模块；"
                f"技能键 {skill_key}，大招键 {ultimate_key}。"
            )
            return

        self.log(
            f"    4C刷取已开始：共 {cycle_count} 轮，当前技能键位 {skill_key}，"
            f"大招键位 {ultimate_key}。"
        )
        try:
            if self.boss_challenge is not None and not self.boss_challenge.enter(self):
                return
            for cycle_index in range(1, cycle_count + 1):
                if self.stop_event.is_set():
                    self.log("    收到停止信号，4C刷取已停止。")
                    return
                self.log(f"    === 第 {cycle_index}/{cycle_count} 轮 ===")
                self._4c_collected = False
                self._run_4c_battle(step, skill_key, ultimate_key, cycle_index)
                if self.stop_event.is_set():
                    return
                if self.skip_4c_absorb:
                    self.log(f"    第{cycle_index}轮：已跳过声骸吸收。")
                elif not self._4c_collected:
                    self._collect_4c_reward(cycle_index)
                if self.stop_event.is_set():
                    return
                if cycle_index >= cycle_count:
                    self.log(f"    已完成 {cycle_count} 轮战斗，停止4C刷取。")
                    return
                if overworld:
                    self._wait_4c_overworld_boss()
                else:
                    self._restart_4c_challenge(cycle_index + 1)
                    if self.boss_challenge is not None:
                        self.boss_challenge.wait_for_battle(self)
        finally:
            try:
                self.controller.release_keys(("W", "A", "S", "D", "SPACE", "1", "2", "3", "4"))
            except Exception as exc:
                self.log(f"    释放战斗按键时遇到问题: {exc}")

    def _run_4c_battle(self, step: Step, skill_key: str, ultimate_key: str, cycle_index: int) -> None:
        started = time.monotonic()
        timeout = max(0.1, float(step.timeout))
        deadline = started + timeout
        modules = self.rotation_presets.get("combat_4c", self.rotation_modules)
        self._rotation_slot = None
        self._rotation_battle_finished = False
        self._combat_animation_until = 0.
        self._combat_input_cancel.clear()
        self._rotation_continuous_started = False
        last_header_check = 0.0
        boss_header_seen = False
        unknown_since = None
        screenshot = APP_DIR / "_runtime_screenshot.png"
        self.log(f"    第{cycle_index}轮：鼠标中键锁定敌人。")
        self.controller.middle_click()
        attack_enabled = threading.Event()
        attack_lock = threading.Lock()
        idle_worker = IdleAttackWorker(self.controller, self.stop_event, attack_lock,
                                       attack_interval=self.MAIN_ATTACK_CLICK_INTERVAL,
                                       heavy_hold_ms=self.HEAVY_ATTACK_HOLD_MS,
                                       on_error=lambda exc: self.log(f"    空闲普攻失败：{exc}"))
        self._rotation_idle_worker = idle_worker
        self._4c_battle_deadline = deadline
        monitor = None
        try:
            def inspect():
                return self._inspect_4c_battle_state(screenshot, cycle_index, 0, log_result=False,
                                                     allow_lock=boss_header_seen)

            initial = inspect()
            rotation = RotationClock(modules, time.monotonic(), self.MAIN_ATTACK_CLICK_INTERVAL,
                                     self.rotation_times.get("combat_4c"), background_idle=True,
                                     slot_order=self.rotation_orders.get("combat_4c"),
                                     ordered_pass_deadline=deadline)
            def pause_when_bar_disappears(present):
                if present is False and boss_header_seen:
                    self._combat_input_cancel.set()
                    idle_worker.pause()

            monitor = BattleMonitor(inspect, initial, self.stop_event, on_result=pause_when_bar_disappears)
            while time.monotonic() < deadline:
                if self.stop_event.is_set():
                    return
                now = time.monotonic()
                checked = monitor.poll()
                if checked is not None:
                    header_present = checked[0]
                    last_header_check = time.monotonic()
                    if header_present is not None or now < self._combat_animation_until:
                        unknown_since = None
                    if header_present:
                        boss_header_seen = True
                        self._combat_input_cancel.clear()
                    elif header_present is None or time.monotonic() < self._combat_animation_until:
                        # Allow cutscenes, but never attack blindly until the round timeout.
                        if now >= self._combat_animation_until:
                            if unknown_since is None:
                                unknown_since = now
                            elif now - unknown_since >= 8.:
                                raise TaskSafetyStop("连续 8 秒无法确认战斗界面，已停止4C，未判定击杀。")
                        self._combat_input_cancel.clear()
                    elif boss_header_seen:
                        self._combat_input_cancel.set()
                        idle_worker.pause()
                        self._show_rotation_module("combat_4c", None)
                        monitor.pause()
                        attack_enabled.clear()
                        with attack_lock:
                            pass
                        self.controller.release_keys()
                        paused = time.monotonic()
                        if self._confirm_4c_end(screenshot, cycle_index, deadline, step.text == "overworld"):
                            if self._4c_collected:
                                return
                            self.log(f"    第{cycle_index}轮：血条持续消失，重新锁定未发现目标，结束战斗。")
                            return
                        if self.stop_event.is_set():
                            return
                        if time.monotonic() >= deadline:
                            break
                        rotation.delay_visit(time.monotonic() - paused)
                        self._combat_input_cancel.clear()
                        monitor.resume()
                        last_header_check = time.monotonic()
                    elif not boss_header_seen and now - started >= 15.0:
                        raise TaskSafetyStop("没有检测到屏幕顶部的首领血条，已停止4C刷取。请先进入战斗。")
                elif now - last_header_check >= self.BOSS_HEADER_CHECK_INTERVAL:
                    monitor.request()
                if time.monotonic() >= deadline:
                    break
                if self._combat_input_cancel.is_set():
                    self._sleep_interruptible(.025)
                    continue
                action = rotation.next_action(time.monotonic())
                if not self._run_rotation_action(action, rotation, skill_key, ultimate_key,
                                                 attack_enabled, attack_lock, mode="combat_4c"):
                    if self.stop_event.is_set():
                        return
                    raise TaskSafetyStop("4C排轴意外中止，未确认击杀，已停止刷取。")
                self._sleep_interruptible(0.025)
            self._combat_input_cancel.set()
            raise TaskSafetyStop(f"第{cycle_index}轮4C达到 {timeout:g} 秒，未确认击败首领，已停止整项刷取。")
        finally:
            self._show_rotation_module("combat_4c", None)
            idle_worker.close()
            self._rotation_end_check = None
            self._rotation_idle_worker = None
            self._4c_battle_deadline = float("inf")
            attack_enabled.clear()
            try:
                self.controller.release_keys()
            except Exception as exc:
                self.log(f"    释放战斗按键时遇到问题：{exc}")
            finally:
                if monitor is not None:
                    monitor.close()
            if monitor is not None and monitor.error is not None:
                raise RuntimeError(f"战斗画面检查失败：{monitor.error}") from monitor.error
            if idle_worker.error is not None:
                raise RuntimeError(f"空闲普攻失败：{idle_worker.error}") from idle_worker.error

    def _confirm_4c_end(self, screenshot, cycle_index, deadline, overworld):
        """Called with the monitor and attack worker paused. Only clean HUD frames count."""
        self._4c_collected = False
        def collect_visible():
            if self.skip_4c_absorb or self.stop_event.is_set() or not screenshot.is_file():
                return False
            with Image.open(screenshot) as image:
                scale = image.width / 1920
            prompt, name = self._find_4c_absorb_prompt(screenshot, scale, fast=True)
            if prompt is None or time.monotonic() >= deadline or self.stop_event.is_set():
                return False
            self._4c_collected = self._absorb_4c_echo(screenshot, cycle_index, name)
            return self._4c_collected

        if time.monotonic() < deadline and collect_visible():
            return True
        self.log("    首领血条消失，已暂停攻击，等待复核。")
        # First recheck without clicking. One lock attempt, then multiple fresh frames.
        checks = (self.OVERWORLD_EMPTY_HEALTH_CONFIRMATIONS if overworld else self.EMPTY_HEALTH_CONFIRMATIONS) - 1
        for index in range(1, checks + 1):
            if self.stop_event.is_set() or time.monotonic() >= deadline:
                return False
            if index == 2:
                self.controller.middle_click()
            self._sleep_interruptible(min(self.EMPTY_HEALTH_CONFIRMATION_INTERVAL,
                                          max(0., deadline - time.monotonic())))
            if self.stop_event.is_set() or time.monotonic() >= deadline:
                return False
            state = self._inspect_4c_battle_state(screenshot, cycle_index, index)
            if state is False and time.monotonic() >= self._combat_animation_until and collect_visible():
                return True
            if state is not False or time.monotonic() < self._combat_animation_until:
                self.log("    战斗信号恢复，继续原排轴。" if state else "    画面不完整，取消本次击杀判定。")
                return False
        return not self.stop_event.is_set() and time.monotonic() < deadline

    def _inspect_4c_battle_state(
        self, screenshot: Path, cycle_index: int, missing_checks: int, *, log_result: bool = True, allow_lock: bool = True,
    ) -> bool | None:
        inspected_at = time.monotonic()
        if self._inspect_4c_boss_header(screenshot, cycle_index, missing_checks, log_result=log_result):
            return True
        if self._4c_fight_objective_present(screenshot) or (allow_lock and self._4c_target_locked(screenshot)):
            return True
        native_check = callable(getattr(type(self.controller), 'active_character_slot', None))
        if (inspected_at < self._combat_animation_until
                or (native_check and (not self._overworld_hud_ready(screenshot)
                                      or self.controller.active_character_slot(screenshot) is None))):
            return None
        return False

    def _4c_leviathan_present(self, screenshot: Path) -> bool:
        try:
            with Image.open(screenshot) as source:
                width, height = source.size
        except OSError:
            return False
        scale = width / 1920.0
        titlebar = max(0, height - round(width * 9 / 16))
        return self._find_daily_template(
            str(TEMPLATES_DIR / "4c" / "leviathan_name.png"), threshold=.84,
            region=(round(width * .40), titlebar, round(width * .64), titlebar + round(70 * scale)),
            scales=[scale, scale * .96, scale * 1.04], screenshot=screenshot,
        ) is not None

    def _4c_fight_objective_present(self, screenshot: Path) -> bool:
        try:
            with Image.open(screenshot) as source:
                width, height = source.size
        except OSError:
            return False
        scale = width / 1920.0
        return self._find_daily_template(
            str(TEMPLATES_DIR / "4c" / "defeat_enemy_hint.png"), threshold=0.88,
            region=(0, round(height * .17), round(width * .15), round(height * .40)),
            scales=[scale, scale * .96, scale * 1.04], screenshot=screenshot,
        ) is not None

    def _inspect_4c_boss_header(
        self,
        screenshot: Path,
        cycle_index: int,
        missing_checks: int,
        *,
        log_result: bool = True,
    ) -> bool:
        """Capture a fresh frame and look for the boss bar track."""
        self._capture_for_matching(screenshot)
        track = self._boss_bar_track_score(screenshot)
        header_present = bool(track) or self._4c_leviathan_present(screenshot)
        if log_result:
            self.log(f"    第{cycle_index}轮复核 {missing_checks}：首领栏{'可见' if header_present else '不可见'}。")
        return header_present

    def _run_4c_continuous_attack(
        self,
        attack_enabled: threading.Event,
        attack_finished: threading.Event,
        attack_lock: threading.Lock,
        heavy_every: int | None = None,
    ) -> None:
        """Attack on its own clock so screenshots and movement never form click bursts."""
        attack_count = 0
        while not attack_finished.is_set() and not self.stop_event.is_set():
            if not attack_enabled.wait(timeout=0.05):
                continue
            if attack_finished.is_set() or self.stop_event.is_set():
                return
            try:
                with attack_lock:
                    if attack_enabled.is_set():
                        if attack_count >= (heavy_every or self.HEAVY_ATTACK_EVERY):
                            self.controller.hold_left_button(self.HEAVY_ATTACK_HOLD_MS)
                            attack_count = 0
                        else:
                            self.controller.left_click()
                            attack_count += 1
            except Exception as exc:
                self.log(f"    持续普攻失败：{exc}")
                self.stop_event.set()
                return
            attack_finished.wait(self.MAIN_ATTACK_CLICK_INTERVAL)

    def _rotation_first_slot(self, modules: list[dict], mode: str) -> int:
        occupied = {item.get("slot", 1) for item in modules}
        return next(slot for slot in self.rotation_orders.get(mode, [1, 2, 3]) if slot in occupied)

    def _read_rotation_slot(self, *, check_end: bool = True) -> int | None:
        screenshot = ROLE_SCREENSHOT
        self._capture_for_matching(screenshot)
        observed = self.controller.active_character_slot(screenshot)
        # The first frame checks settlement. On the second, inspect it again only
        # when the HUD disappeared; a valid portrait does not need another full scan.
        if ((check_end or observed is None) and self._rotation_end_check is not None
                and self._rotation_end_check(screenshot)):
            self._rotation_battle_finished = True
            self._combat_input_cancel.set()
            self.log("    切人确认时发现战斗结束，停止切人并进入任务收尾。")
            return None
        return observed

    def _select_rotation_slot(self, slot: int, *, verify: bool = False) -> bool:
        if self.stop_event.is_set():
            return False
        if self._rotation_battle_finished:
            return False
        native_check = callable(getattr(type(self.controller), 'active_character_slot', None))
        if native_check and (verify or self._rotation_slot != slot):
            worker = getattr(self, '_rotation_idle_worker', None)
            owned = not isinstance(worker, IdleAttackWorker)
            if owned:
                worker = IdleAttackWorker(self.controller, self.stop_event, threading.Lock(),
                    attack_interval=self.MAIN_ATTACK_CLICK_INTERVAL,
                    on_error=lambda exc: self.log(f'    切人确认时普攻失败：{exc}'))
            try:
                switched = self._confirm_rotation_slot(slot, worker)
            finally:
                if owned:
                    worker.close()
                else:
                    worker.pause()
            if (switched is None or self.stop_event.is_set() or self._rotation_battle_finished
                    or time.monotonic() >= getattr(self, "_4c_battle_deadline", float("inf"))):
                return False
            if switched:
                self.controller.middle_click()
            return not self.stop_event.is_set() and not self._rotation_battle_finished
        return self._switch_rotation_slot_by_key(slot)

    def _switch_rotation_slot_by_key(self, slot: int) -> bool:
        if self.stop_event.is_set() or self._rotation_battle_finished:
            return False
        if self._rotation_slot != slot:
            self.controller.press_key(str(slot), 65)
            if self.stop_event.is_set() or self._rotation_battle_finished:
                return False
            self._rotation_slot = slot
            self.controller.middle_click()
        return not self.stop_event.is_set() and not self._rotation_battle_finished

    def _confirm_rotation_slot(self, slot, worker) -> bool | None:
        """Return whether a switch was sent, or None if the role stayed unconfirmed."""
        battle_deadline = getattr(self, "_4c_battle_deadline", float("inf"))
        deadline = min(time.monotonic()+6.0, battle_deadline)
        in_4c = battle_deadline < float("inf")
        revived = False
        attempt, observed = 0, None
        while time.monotonic() < deadline and not self.stop_event.is_set():
            observed = self._read_rotation_slot()
            if (self._rotation_battle_finished or self.stop_event.is_set()
                    or (in_4c and self._combat_input_cancel.is_set())):
                return None
            if in_4c and observed is None and (dialog := read_revive_dialog(ROLE_SCREENSHOT)):
                worker.pause()
                if not self.auto_4c_revive:
                    raise TaskSafetyStop("检测到角色倒地，自动复苏已关闭。请处理复苏窗口后重试。")
                if revived:
                    raise TaskSafetyStop("复苏后再次出现复苏窗口，已停止4C，请检查角色状态。")
                self.controller.release_keys()
                if not self._revive_4c_character(dialog, battle_deadline):
                    return None
                revived = True
                deadline = min(time.monotonic()+6.0, battle_deadline)
                continue
            if observed is None and time.monotonic() < self._combat_animation_until:
                self._sleep_interruptible(.08)
                continue
            if observed == slot:
                self._sleep_interruptible(.025)
                if self.stop_event.is_set():
                    return None
                if (self._read_rotation_slot(check_end=False) == slot and not self._rotation_battle_finished
                        and not self.stop_event.is_set()):
                    self._rotation_slot = slot
                    self.log(f"    已确认{SLOT_NAMES[slot]}上场，开始执行该角色模块。")
                    return attempt > 0
                if self._rotation_battle_finished:
                    return None
            attempt += 1
            with worker.input_lock:
                if (self.stop_event.is_set() or self._rotation_battle_finished
                        or (in_4c and self._combat_input_cancel.is_set())
                        or time.monotonic() >= deadline):
                    return None
                self.controller.release_keys(("W", "A", "S", "D", "SPACE", "1", "2", "3"))
                self.controller.press_key(str(slot), 65)
            if not in_4c:
                worker.arm_switch_confirmation(deadline)
            self.log(f"    请求切到{SLOT_NAMES[slot]}（第{attempt}次），确认头像栏。")
            self._sleep_interruptible(.08)
        if self.stop_event.is_set():
            return None
        current = SLOT_NAMES.get(observed, '未识别')
        self._rotation_slot = observed or 0
        self.log(f"    未能确认切到{SLOT_NAMES[slot]}，最后识别为{current}；跳过本次角色模块，继续下一个角色。")
        return None

    def _revive_4c_character(self, dialog, battle_deadline) -> bool:
        from windows_client import ClickTargetChanged

        def can_continue():
            return not self.stop_event.is_set() and time.monotonic() < battle_deadline

        def click(point):
            if not can_continue():
                return False
            try:
                result = self.controller.tap(*point, precise=True, verify_bounds=True, foreground_only=True)
            except ClickTargetChanged as exc:
                raise TaskSafetyStop("复苏窗口位置已变化，请手动确认后重试。") from exc
            if result.get("cancelled") and not self.stop_event.is_set():
                raise TaskSafetyStop("复苏期间游戏失去焦点，请检查复苏窗口。")
            return not result.get("cancelled")

        def read_frame():
            self._sleep_interruptible(.12)
            if not can_continue():
                return None
            try:
                self._capture_for_matching(ROLE_SCREENSHOT)
                return read_revive_dialog(ROLE_SCREENSHOT)
            except (RuntimeError, OSError) as exc:
                if self.stop_event.is_set():
                    return None
                raise TaskSafetyStop("复苏途中无法复核游戏画面，请手动检查角色状态。") from exc

        for card in dialog.cards:
            if not click(card):
                return False
            selection_deadline = min(time.monotonic()+.9, battle_deadline)
            while can_continue() and time.monotonic() < selection_deadline:
                current = read_frame()
                if current is None:
                    if not can_continue():
                        return False
                    raise TaskSafetyStop("复苏窗口在确认用药前关闭，请检查角色状态。")
                if (current.selected is not None and current.confirm is not None
                        and abs(current.selected[0] - card[0]) <= current.selection_tolerance):
                    if not click(current.confirm):
                        return False
                    close_deadline = min(time.monotonic()+3.0, battle_deadline)
                    while can_continue() and time.monotonic() < close_deadline:
                        if read_frame() is None and can_continue():
                            self.log("    已使用可用的复苏药，重新确认上场角色。")
                            return True
                    if not can_continue():
                        return False
                    raise TaskSafetyStop("用药后复苏窗口未关闭，已停止4C，避免重复用药。")
        if not can_continue():
            return False
        raise TaskSafetyStop("当前没有可确认使用的复苏药，已停止4C。")

    def _run_rotation_action(self, action: dict | None, rotation: RotationClock,
                             skill_key: str, ultimate_key: str,
                             attack_enabled: threading.Event, attack_lock: threading.Lock,
                             *, daily: bool = False, task_seen: bool = True,
                             screenshot: Path | None = None, mode=None) -> bool:
        if self._rotation_battle_finished or self.stop_event.is_set():
            return False
        if action is None:
            if rotation.active is None:
                self._show_rotation_module(mode, None, between_actions=True)
            return not self.stop_event.is_set()
        kind, item = action["kind"], action["module"]
        ordered_4c = (mode == "combat_4c" and isinstance(rotation, RotationClock)
                      and rotation.ordered_pass_deadline is not None)
        action_deadline = rotation.action_deadline if ordered_4c else rotation.visit_deadline
        if mode == "combat_4c":
            if self._combat_input_cancel.is_set():
                return True
            if kind == "select_slot":
                self._show_rotation_module(mode, None)
            if kind == "execute" and self.skip_4c_absorb:
                return True
        idle_worker = getattr(self, "_rotation_idle_worker", None)
        if kind == "idle_attack":
            if idle_worker is not None and self._rotation_slot == item.get("slot", 1):
                idle_worker.arm(item, rotation.visit_deadline, not_before=rotation.module_ready_at)
                self._show_rotation_module(mode, item["id"])
            return not self.stop_event.is_set()
        if idle_worker is not None:
            idle_worker.pause()
        attack_enabled.clear()
        if kind == "windup":
            self._show_rotation_module(mode, item["id"])
            return not self.stop_event.is_set()
        if kind in SWITCH_ACTIONS:
            if self.stop_event.is_set() or self._rotation_battle_finished:
                return False
            self._show_rotation_module(mode, item["id"])
            target = SWITCH_ACTIONS[kind]
            switched = self._rotation_slot != target
            if mode == "combat_4c":
                if not self._select_rotation_slot(target, verify=True):
                    if ordered_4c and self._combat_input_cancel.is_set():
                        rotation.cursor -= 1
                        rotation.last_run[item["id"]] = float("-inf")
                        return True
                    rotation.skip_visit(time.monotonic())
                    return not self.stop_event.is_set() and not self._rotation_battle_finished
            elif not self._switch_rotation_slot_by_key(target):
                return False
            now = time.monotonic()
            if not rotation.switch_to(target, now):
                if switched:
                    rotation.start_visit(now, after_switch=True)
                else:
                    rotation.finish_module_action(item, now)
            return not self.stop_event.is_set()
        slot = item.get("slot", 1)
        previous_slot = self._rotation_slot
        if daily:
            if self.stop_event.is_set() or self._rotation_battle_finished:
                return False
            if not self._switch_rotation_slot_by_key(slot):
                return False
        elif not self._select_rotation_slot(slot, verify=kind == "select_slot"):
            if self.stop_event.is_set() or self._rotation_battle_finished:
                return False
            if ordered_4c and self._combat_input_cancel.is_set():
                rotation.needs_select = True
                return True
            # Skip this visit without pretending that the requested role is active.
            rotation.skip_visit(time.monotonic())
            return True
        if self._rotation_battle_finished or self.stop_event.is_set():
            return False
        if kind == "select_slot":
            self._show_rotation_module(mode, None, between_actions=True)
            rotation.start_visit(time.monotonic(), after_switch=previous_slot != slot)
            return True
        if kind == "wait":
            self._show_rotation_module(mode, item["id"])
            rotation.finish_module_action(item, time.monotonic())
            return True
        if time.monotonic() >= action_deadline:
            return True
        self._show_rotation_module(mode, item["id"])
        if kind == "left_click":
            self.controller.left_click()
        elif kind in {"hold_left", "heavy_seconds"}:
            if kind == "heavy_seconds":
                duration = round(float(item["value"]) * 1000)
                if mode == "combat_4c":
                    duration = min(duration, max(1, round((action_deadline-time.monotonic())*1000)))
            else:
                remaining_ms = max(1, round((action_deadline - time.monotonic()) * 1000))
                duration = min(self.HEAVY_ATTACK_HOLD_MS, remaining_ms)
            if callable(getattr(type(self.controller), 'hold_left_button_cancelable', None)):
                self.controller.hold_left_button_cancelable(duration, self._combat_input_cancel)
            else:
                self.controller.hold_left_button(duration)
        elif kind == "skill_hold":
            duration = min(1000, round(item["value"] * 1000))
            if mode == "combat_4c":
                duration = min(duration, max(1, round((action_deadline-time.monotonic())*1000)))
            self.controller.hold_binding(skill_key, duration, self._combat_input_cancel)
        elif kind == "jump":
            self.controller.press_key("SPACE", 50)
        elif kind == "execute":
            self.controller.press_key("F", 65)
        elif kind == "dodge":
            self.controller.right_click()
        elif kind == "echo":
            rotation.last_run[item["id"]] = time.monotonic()
            self.controller.press_key("Q", 120)
        elif kind in {"skill", "ultimate"}:
            if self.stop_event.is_set():
                return False
            rotation.last_run[item["id"]] = time.monotonic()
            explicit_wait = rotation.has_following_wait(time.monotonic())
            idle_module = next((module for module in rotation.columns[rotation.slot]
                                if module['kind'] == 'idle_attack'), None)
            resume_idle = (idle_worker is not None and rotation.background_idle
                           and idle_module is not None and not explicit_wait
                           and (not ordered_4c or not rotation.in_ordered_pass))
            if kind == "skill":
                self.controller.press_binding(skill_key, 65)
                if not (explicit_wait or resume_idle):
                    self._sleep_interruptible(min(0.20, max(0, action_deadline - time.monotonic())))
            else:
                self._cast_timed_ultimate(ultimate_key, attack_enabled, attack_lock, resume_attacks=False,
                                         settle_delay=0 if explicit_wait or resume_idle else min(0.8, max(0, action_deadline - time.monotonic())))
            # Resume only after the cast key is released. Due-module inspection
            # then runs alongside the idle worker; actual actions pause it again.
            if resume_idle and not self.stop_event.is_set() and not self._rotation_battle_finished:
                # Preserve the skill-to-skill cadence, but represent it in the
                # scheduler so idle clicks and ending checks remain responsive.
                delay = .2 if kind == "skill" else .8
                rotation.defer_cast_followup(time.monotonic(), delay)
                idle_worker.arm(idle_module, rotation.visit_deadline, not_before=time.monotonic()+rotation.module_gap)
        elif kind == "approach":
            duration = min(float(item["value"]), max(0, action_deadline - time.monotonic()))
            if callable(getattr(type(self.controller), 'press_keys_cancelable', None)):
                self.controller.press_keys_cancelable(("W",), max(1, round(duration*1000)), self._combat_input_cancel)
            else:
                self.controller.press_keys(("W",), max(1, round(duration * 1000)))
        rotation.finish_module_action(item, time.monotonic())
        return not self.stop_event.is_set()

    def _perform_4c_main_attack(self) -> None:
        """Send one main-character normal attack."""
        self.controller.left_click()
        self._sleep_interruptible(self.MAIN_ATTACK_CLICK_INTERVAL)

    def _cast_timed_ultimate(
        self,
        ultimate_key: str,
        attack_enabled: threading.Event,
        attack_lock: threading.Lock,
        *, resume_attacks: bool = True, settle_delay: float = 0.8,
    ) -> None:
        """Give the ultimate input a quiet window without competing attack clicks."""
        attack_enabled.clear()
        with attack_lock:
            pass
        try:
            if self.stop_event.is_set():
                return
            self._combat_animation_until = time.monotonic()+5.
            self.controller.press_binding(ultimate_key, 120)
            self._sleep_interruptible(settle_delay)
        finally:
            if resume_attacks and not self.stop_event.is_set():
                attack_enabled.set()

    def _perform_4c_heal_rotation(self, skill_key: str) -> bool:
        """Third-slot heal combo with short attack spacing and a clear return delay."""
        if self.stop_event.is_set():
            return False
        self.controller.press_key("3", 65)
        self._sleep_interruptible(self.HEAL_SWITCH_SETTLE_DELAY)
        if self.stop_event.is_set():
            return False
        self.controller.press_binding(skill_key, 65)
        self._sleep_interruptible(0.08)
        if self.stop_event.is_set():
            return False
        self.controller.press_key("SPACE", 50)
        self._sleep_interruptible(0.035)
        for click_index in range(3):
            if self.stop_event.is_set():
                return False
            self.controller.left_click()
            if click_index < 2:
                self._sleep_interruptible(self.HEAL_ATTACK_CLICK_INTERVAL)
        self._sleep_interruptible(self.HEAL_RETURN_DELAY)
        if self.stop_event.is_set():
            return False
        self.controller.press_key("SPACE", 50)
        self._sleep_interruptible(0.035)
        for click_index in range(3):
            if self.stop_event.is_set():
                return False
            self.controller.left_click()
            if click_index < 2:
                self._sleep_interruptible(self.HEAL_ATTACK_CLICK_INTERVAL)
        if self.stop_event.is_set():
            return False
        self._sleep_interruptible(self.HEAL_ATTACK_TO_Q_DELAY)
        if self.stop_event.is_set():
            return False
        self.controller.press_key("Q", 120)
        self._sleep_interruptible(self.HEAL_Q_TO_RETURN_DELAY)
        if self.stop_event.is_set():
            return False
        self.controller.press_key("1", 65)
        self._sleep_interruptible(0.22)
        return not self.stop_event.is_set()

    def _wait_4c_overworld_boss(self) -> None:
        from boss_rain import boss_bar_present

        screenshot = APP_DIR / "_runtime_screenshot.png"
        deadline = time.monotonic()+180
        self.log("    等待大世界首领刷新并出现首领血条。")
        next_lock = 0.
        while time.monotonic() < deadline and not self.stop_event.is_set():
            self._capture_for_matching(screenshot)
            if self._overworld_hud_ready(screenshot):
                with Image.open(screenshot) as image:
                    if boss_bar_present(image):
                        return
                if time.monotonic() >= next_lock and not self.stop_event.is_set():
                    self.controller.middle_click()
                    next_lock = time.monotonic()+3
            self._sleep_interruptible(.35)
        if not self.stop_event.is_set():
            raise TaskSafetyStop("等待大世界首领刷新超时，已停止4C刷取。请确认角色仍在首领附近。")

    def _capture_4c_absorb_prompt(self, screenshot):
        self._capture_for_matching(screenshot)
        with Image.open(screenshot) as image:
            scale = image.width / 1920
        return self._find_4c_absorb_prompt(screenshot, scale)

    def _collect_4c_reward(self, cycle_index: int) -> bool:
        screenshot = APP_DIR / "_runtime_screenshot.png"
        try:
            settle_until = time.monotonic() + 2.5
            while not self.stop_event.is_set():
                prompt, name = self._capture_4c_absorb_prompt(screenshot)
                if prompt is not None:
                    return self._absorb_4c_echo(screenshot, cycle_index, name)
                if time.monotonic() >= settle_until:
                    break
                self._sleep_interruptible(self.REWARD_INITIAL_CHECK_DELAY)

            if self.stop_event.is_set():
                return False
            self.log(f"    第{cycle_index}轮：未见吸收提示，回正视角，先向后、再向前查找声骸。")
            self.controller.middle_click()
            self._sleep_interruptible(.2)
            for key, steps in (("S", 5), ("W", 15)):
                for segment in range(steps + 1):
                    if self.stop_event.is_set():
                        return False
                    prompt, name = self._capture_4c_absorb_prompt(screenshot)
                    if prompt is not None:
                        return self._absorb_4c_echo(screenshot, cycle_index, name)
                    if segment == steps or self.stop_event.is_set():
                        break
                    if callable(getattr(type(self.controller), "press_keys_cancelable", None)):
                        self.controller.press_keys_cancelable((key,), 200, self.stop_event)
                    else:
                        self.controller.press_keys((key,), 200)

            if not self.stop_event.is_set():
                self.log(f"    第{cycle_index}轮未确认有可吸收声骸，继续刷取。")
            return False
        finally:
            self.controller.release_keys()

    def _absorb_4c_echo(self, screenshot, cycle_index, name):
        for attempt in range(1, 3):
            if self.stop_event.is_set():
                return False
            self.controller.release_keys()
            self.log(f"    第{cycle_index}轮：已识别 F／吸收（{name}），第{attempt}次交互。")
            self.controller.press_key("F", 100)
            absent = 0
            for _ in range(5):
                self._sleep_interruptible(.25)
                if self.stop_event.is_set():
                    return False
                prompt, name = self._capture_4c_absorb_prompt(screenshot)
                if self.stop_event.is_set():
                    return False
                with Image.open(screenshot) as image:
                    width, height = image.size
                reward_title = self._find_daily_template(
                    str(TEMPLATES_DIR/"daily"/"reward_dialog_title.png"), threshold=.88,
                    scales=[width/1920], screenshot=screenshot,
                    region=(round(width*.22), round(height*.29), round(width*.34), round(height*.37)),
                )
                if reward_title is not None:
                    self.controller.press_key("ESC", 70)
                    self._sleep_interruptible(.25)
                    self.log("    F 打开了领取奖励窗口，已关闭，未记为声骸吸收。")
                    return False
                absent = absent+1 if prompt is None else 0
                if absent >= 2:
                    self.log(f"    第{cycle_index}轮已复核吸收提示消失。")
                    return True
            if prompt is None:
                break
        raise RuntimeError("未确认吸收交互生效，已停止刷取。")

    def _find_4c_absorb_prompt(self, screenshot: Path, scale: float, *, fast: bool = False):
        best = None
        best_name = ""
        with Image.open(screenshot) as captured:
            width, height = captured.size
        prompt_region = (
            round(width * 0.42),
            round(height * 0.22),
            round(width * 0.96),
            round(height * 0.86),
        )
        scales = []
        candidates = ((scale, scale * 0.97, scale * 1.03) if fast else
                      (scale, scale * 0.94, scale * 0.97, scale * 1.03, scale * 1.06, scale * 0.88, scale * 1.12))
        for candidate in candidates:
            if candidate > 0.2 and all(abs(candidate - known) > 0.01 for known in scales):
                scales.append(candidate)
        for template_name in self.ABSORB_PROMPT_TEMPLATES:
            text_crop = self.ABSORB_TEXT_CROPS[template_name]
            key_crop = (17, 28, 46, 58) if template_name.endswith('_dark.png') else (11, 15, 42, 45)
            for candidate_scale in scales:
                try:
                    match = self.matcher.find_fast(
                        screenshot,
                        template_name,
                        threshold=0.80,
                        scale=candidate_scale,
                        region=prompt_region,
                        template_crop=text_crop,
                    )
                    # An absorb label alone may be another item in the prompt list.
                    # Match the F key immediately to the left on the same row.
                    left = match.x + round((key_crop[0]-text_crop[0])*candidate_scale)
                    top = match.y + round((key_crop[1]-text_crop[1])*candidate_scale)
                    margin = max(3, round(7*candidate_scale))
                    self.matcher.find_fast(
                        screenshot, template_name, threshold=.76, scale=candidate_scale,
                        region=(left-margin, top-margin,
                                left+round((key_crop[2]-key_crop[0])*candidate_scale)+margin,
                                top+round((key_crop[3]-key_crop[1])*candidate_scale)+margin),
                        template_crop=key_crop,
                    )
                except Exception:
                    continue
                if best is None or match.score > best.score:
                    best = match
                    best_name = template_name
                if fast or match.score >= 0.90:
                    return match, template_name
        return best, best_name

    def _restart_4c_challenge(self, next_cycle: int) -> None:
        if self.stop_event.is_set():
            return
        self.log(f"    按 Esc 并准备第 {next_cycle} 轮。")
        self.controller.press_key("ESC", 70)
        self._sleep_interruptible(0.85)
        if self.stop_event.is_set():
            return
        probe = Step(
            action="tap_image",
            template="restart_challenge.png",
            threshold=0.75,
            timeout=10.0,
            offset_x=0,
            offset_y=0,
        )
        try:
            x, y, score = self._find_image(probe)
        except RuntimeError:
            if self.stop_event.is_set():
                return
            raise
        if self.stop_event.is_set():
            return
        self.log(f"    找到重新挑战按钮：({x}, {y})，相似度 {score:.3f}。")
        self.controller.tap(x, y)
        self._sleep_interruptible(3.0)

    @staticmethod
    def _boss_health_ratio(screenshot: Path) -> float:
        with Image.open(screenshot) as source:
            image = np.asarray(source.convert("RGB"))
        height, width = image.shape[:2]
        expected_game_height = round(width * 9 / 16)
        titlebar_height = max(0, height - expected_game_height)
        game_height = height - titlebar_height
        top = max(0, titlebar_height + round(game_height * 0.035))
        bottom = min(height, titlebar_height + round(game_height * 0.070))
        left = max(0, round(width * 0.34))
        right = min(width, round(width * 0.66))
        region = image[top:bottom, left:right]
        if region.size == 0:
            return 0.0
        red = region[:, :, 0].astype(np.float32)
        green = region[:, :, 1].astype(np.float32)
        blue = region[:, :, 2].astype(np.float32)
        colored_health = (
            (red > 145)
            & (red > green * 1.12)
            & (red > blue * 1.22)
            & ((green > 55) | (red > 190))
        )
        return float(colored_health.mean())

    @staticmethod
    def _boss_name_ratio(screenshot: Path) -> float:
        with Image.open(screenshot) as source:
            image = np.asarray(source.convert("RGB")).astype(np.float32)
        height, width = image.shape[:2]
        titlebar_height = max(0, height - round(width * 9 / 16))
        game_height = height - titlebar_height
        top = titlebar_height + round(game_height * 0.008)
        bottom = titlebar_height + round(game_height * 0.045)
        left, right = round(width * 0.34), round(width * 0.66)
        region = image[top:bottom, left:right]
        if region.size == 0:
            return 0.0
        high = region.max(axis=2)
        low = region.min(axis=2)
        bright_name = (
            (region[:, :, 0] > 165)
            & (region[:, :, 1] > 155)
            & (region[:, :, 2] > 145)
            & ((high - low) < 95)
        )
        return float(bright_name.mean())

    @staticmethod
    def _boss_bar_track_score(screenshot: Path) -> float:
        from boss_rain import boss_bar_present

        with Image.open(screenshot) as source:
            width, height = source.size
            titlebar_height = max(0, height - round(width * 9 / 16))
            game_height = height - titlebar_height
            top_strip = source.crop((0, titlebar_height, width,
                                     titlebar_height + round(game_height * .10)))
            if boss_bar_present(top_strip, (width, game_height), require_secondary=True):
                return 1.0
            # A single grey line is common in the scenery. Require a title or
            # shield alongside it. A short anchored health fill can survive
            # even when the track blends into the background.
            strip = np.asarray(top_strip.convert("RGB"), dtype=np.int16)
            title = strip[round(game_height*.008):round(game_height*.045),
                          round(width*.34):round(width*.66)]
            if not title.size:
                return 0.
            white = (title.min(axis=2) > 145) & (np.ptp(title, axis=2) < 95)
            named = .012 < white.mean() < .42
            badge = strip[round(game_height*.045):round(game_height*.073),
                          round(width*.313):round(width*.329)]
            shield = (badge.size > 0 and .12 < (badge.min(axis=2) > 175).mean() < .65
                      and (badge.max(axis=2) < 110).mean() > .20)
            if (named or shield) and boss_bar_present(top_strip, (width, game_height), require_secondary=False):
                return 1.
            left, right = round(width*.353), round(width*.48)
            red, green, blue = np.moveaxis(strip[:, left:right], -1, 0)
            warm = (red > 165) & (red > green * 1.12) & (green > blue * 1.25)
            anchor = max(1, round(width*.008))
            stable = warm[:, :anchor].mean(axis=1) > .60
            if not (named or shield):
                stable &= warm.mean(axis=1) > .80
            edges = np.flatnonzero(np.diff(np.r_[False, stable, False]))
            return float(any(game_height*.038 <= start < game_height*.075
                             and game_height*.003 <= end-start <= game_height*.014
                             for start, end in zip(edges[::2], edges[1::2])))

    @staticmethod
    def _4c_target_locked(screenshot: Path) -> bool:
        """Look for the gold rim around the white target glyph above middle mouse."""
        try:
            with Image.open(screenshot) as source:
                w, h = source.size
                top = max(0, h - round(w*9/16))
                roi = source.crop((round(w*.726), top+round((h-top)*.866),
                                   round(w*.784), top+round((h-top)*.932)))
                pixels = np.asarray(roi.convert("RGB").resize((112, 72)), dtype=np.int16)
        except OSError:
            return False
        r, g, b = np.moveaxis(pixels, -1, 0)
        gold = (r > 160) & (g > 115) & (r > g) & (g > b+38)
        if gold.sum() < 45:
            return False
        white = pixels.min(axis=2) > 185
        # Require a ring across several quadrants, not a patch of gold scenery.
        y, x = np.mgrid[26:49:2, 30:83:2]
        angles = np.arange(24)*np.pi/12
        for radius in (16, 18, 20, 22):
            dy = np.rint(radius*np.sin(angles)).astype(int)
            dx = np.rint(radius*np.cos(angles)).astype(int)
            rim = gold[y[..., None]+dy, x[..., None]+dx]
            for cy, cx in zip(y[rim.sum(axis=2) >= 15], x[rim.sum(axis=2) >= 15]):
                center = np.s_[cy-10:cy+10, cx-10:cx+10]
                if white[center].mean() > .09 and gold[center].mean() < .12:
                    return True
        return False
