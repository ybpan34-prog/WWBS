"""Validated, ordered combat action presets shared by daily and 4C battles."""
from __future__ import annotations

from copy import deepcopy
import json
import math
from pathlib import Path
import uuid
import threading
import time


ACTION_SPECS = {
    "idle_attack": ("空闲时持续普攻", "其他模块结束后普攻，每 N 下穿插重击", 1, 100),
    "attack_count": ("普攻 N 次", "每隔约 0.2 秒点击一次左键，共 N 次", 1, 100),
    "jump_attack": ("跳跃普攻", "跳跃后普攻 N 次", 1, 20),
    "jump": ("跳跃（空格）", "按一次空格跳跃", 1, 1),
    "dodge": ("闪避（右键）", "按排轴顺序点击一次鼠标右键", 1, 1),
    "switch_1": ("切换一号位", "立即切到一号位并开始该角色的排轴", 1, 1),
    "switch_2": ("切换二号位", "立即切到二号位并开始该角色的排轴", 1, 1),
    "switch_3": ("切换三号位", "立即切到三号位并开始该角色的排轴", 1, 1),
    "attack_seconds": ("普攻 N 秒", "按顺序执行的普攻时长", 0.01, 30),
    "heavy_count": ("重击 N 次", "长按左键进行重击", 1, 20),
    "heavy_seconds": ("长按重击 N 秒", "持续按住左键 N 秒", 0.2, 30),
    "skill_hold": ("长按技能", "按住当前设置的技能键 0.2–1 秒，松开后继续排轴", 0.2, 1),
    "skill": ("施放技能", "使用任务设置中的技能键，按间隔循环触发", 1, 1),
    "ultimate": ("施放大招", "使用任务设置中的大招键，按间隔循环触发", 1, 1),
    "echo": ("施放声骸 Q", "施放当前角色的声骸技能，按间隔循环触发", 1, 1),
    "approach": ("向前靠近", "按住 W 靠近目标", 0.05, 3),
    "wait": ("等待 N 秒", "按顺序等待，仍检查战斗结束", 0.2, 30),
    "execute": ("点击F键处决", "按排轴顺序点击一次 F 键", 1, 1),
    "skill_count": ("施放技能（按次数）", "每次驻场按顺序施放指定次数，默认一次，不循环触发", 1, 20),
    "ultimate_count": ("施放大招（按次数）", "每次驻场按顺序施放指定次数，默认一次，不循环触发", 1, 20),
    "echo_count": ("施放声骸（按次数）", "每次驻场按顺序按 Q 指定次数，默认一次，不循环触发", 1, 20),
}

DEFAULT_VALUES = {
    "idle_attack": (20, 0), "attack_count": (5, 0), "jump_attack": (3, 0), "jump": (1, 0),
    "attack_seconds": (3, 0), "heavy_count": (1, 0), "heavy_seconds": (1, 0),
    "skill": (1, 5), "skill_hold": (1, 0), "ultimate": (1, 15), "echo": (1, 20),
    "approach": (0.09, 0.75), "wait": (1, 0),
    "execute": (1, 0), "dodge": (1, 0), "skill_count": (1, 0), "ultimate_count": (1, 0),
    "echo_count": (1, 0),
    "switch_1": (1, 0), "switch_2": (1, 0), "switch_3": (1, 0),
}
COMBAT_MODES = {"combat_4c": "4C 刷取", "daily": "一键日常", "tower": "自动战斗", "forgery": "凝素领域"}
SLOT_NAMES = {1: "一号位", 2: "二号位", 3: "三号位"}
MAX_PRESET_NAME = 64
PERIODIC_ACTIONS = frozenset({"skill", "ultimate", "echo"})
COUNTED_CASTS = {"skill_count": "skill", "ultimate_count": "ultimate", "echo_count": "echo"}
WINDUP_ACTIONS = PERIODIC_ACTIONS | {"skill_count", "ultimate_count", "skill_hold", "heavy_count", "heavy_seconds"}
SWITCH_ACTIONS = {"switch_1": 1, "switch_2": 2, "switch_3": 3}


def new_module(kind: str, slot: int = 1) -> dict:
    if kind not in ACTION_SPECS:
        raise ValueError("未知战斗模块")
    value, interval = DEFAULT_VALUES[kind]
    if slot not in SLOT_NAMES:
        raise ValueError("角色位须为一号位、二号位或三号位")
    return {"id": uuid.uuid4().hex[:12], "kind": kind, "value": value, "interval": interval, "slot": slot}


def _legacy_default_store() -> dict:
    modules = [new_module(kind) for kind in
               ("skill", "ultimate", "echo", "approach", "idle_attack")]
    modules[0]["interval"] = 10
    modules[-1]["value"] = 15
    # The former healing combo is editable through ordinary third-slot modules.
    for kind, value in (("wait", .35), ("skill", 1), ("wait", .2),
                        ("jump_attack", 3), ("wait", 1), ("jump_attack", 3),
                        ("wait", .3), ("echo", 1), ("wait", .8), ("idle_attack", 100)):
        item = new_module(kind, 3)
        item["value"] = value
        if kind == "skill":
            item["interval"] = 10
        modules.append(item)
    return {"version": 3, "active": "default", "modes": {mode: "default" for mode in COMBAT_MODES}, "presets": [
        {"id": "default", "name": "默认战斗轴", "slot_times": {"1": 5, "2": 5, "3": 8}, "modules": modules},
    ]}


def _previous_default_store() -> dict:
    """Frozen factory profile used only to recognize unedited older settings."""
    store = _legacy_default_store()
    store["version"] = 5
    preset = store["presets"][0]
    preset["slot_times"] = {"1": 25, "2": 15, "3": 5}
    preset["slot_order"] = [1, 2, 3]
    modules = preset["modules"]
    modules.insert(0, modules.pop(4))
    modules[0]["value"] = 20
    for item in modules:
        if item["kind"] == "skill":
            item["interval"] = 5
    return store


def _october_default_store() -> dict:
    """Factory axis supplied as 默认战斗轴 / WWBS4 on 2026-10-19."""
    store = _previous_default_store()
    preset = store['presets'][0]
    preset['slot_times'] = {'1': 30, '2': 15, '3': 4}
    first = []
    for kind, value in (('idle_attack', 40), ('attack_count', 15), ('heavy_count', 1),
                        ('skill', 1), ('attack_count', 15), ('ultimate', 1),
                        ('echo', 1), ('approach', .09)):
        module = new_module(kind, 1)
        module['value'] = value
        first.append(module)
    preset['modules'] = first + [m for m in preset['modules'] if m['slot'] == 3]
    return store


def default_store() -> dict:
    modules = []
    for slot, kind, value, interval in (
        (1, 'wait', 0.5, 0.0),
        (1, 'skill', 1, 5.0),
        (1, 'execute', 1, 0.0),
        (1, 'attack_seconds', 5, 0.0),
        (1, 'execute', 1, 0.0),
        (1, 'heavy_count', 3, 0.0),
        (1, 'ultimate', 1, 1.0),
        (1, 'wait', 0.5, 0.0),
        (1, 'dodge', 1, 0.0),
        (1, 'skill', 1, 1.0),
        (1, 'switch_3', 1, 0.0),
        (2, 'attack_count', 1, 0.0),
        (2, 'wait', 0.5, 0.0),
        (2, 'ultimate', 1, 5.0),
        (2, 'wait', 0.5, 0.0),
        (2, 'skill', 1, 5.0),
        (2, 'echo', 1, 5.0),
        (2, 'switch_1', 1, 0.0),
        (3, 'wait', 0.5, 0.0),
        (3, 'ultimate', 1, 10.0),
        (3, 'dodge', 1, 0.0),
        (3, 'attack_count', 3, 0.0),
        (3, 'echo', 1, 10.0),
        (3, 'skill', 1, 5.0),
        (3, 'jump_attack', 3, 0.0),
        (3, 'switch_2', 1, 0.0),
    ):
        module = new_module(kind, slot)
        module.update(value=value, interval=interval)
        modules.append(module)
    preset = {
        "id": "default", "name": "暗散维", "slot_times": {"1": 10, "2": 5, "3": 10},
        "slot_order": [3, 2, 1], "modules": modules,
    }
    return {"version": 5, "active": "default",
            "modes": dict.fromkeys(COMBAT_MODES, "default"), "presets": [preset]}


def validate_store(raw) -> dict:
    if not isinstance(raw, dict) or not isinstance(raw.get("presets"), list):
        raise ValueError("战斗排轴配置格式错误")
    presets = []
    seen_presets = set()
    seen_names = set()
    for source in raw["presets"]:
        if not isinstance(source, dict):
            raise ValueError("战斗预设格式错误")
        preset_id = str(source.get("id", ""))
        name = str(source.get("name", "")).strip()
        if not preset_id or preset_id in seen_presets or not name or name in seen_names or len(name) > MAX_PRESET_NAME:
            raise ValueError("战斗预设名称或标识无效")
        seen_presets.add(preset_id)
        seen_names.add(name)
        modules = []
        seen_modules = set()
        for entry in source.get("modules", []):
            if not isinstance(entry, dict):
                raise ValueError("战斗模块格式错误")
            kind = entry.get("kind")
            if kind == "continuous":
                kind = "idle_attack"
            # beta2's fixed healing macro is retired; all actions now have a slot.
            if kind == "heal" and raw.get("version", 1) == 1:
                continue
            if kind not in ACTION_SPECS:
                raise ValueError(f"未知战斗模块：{kind}")
            module_id = str(entry.get("id", ""))
            if not module_id or module_id in seen_modules:
                raise ValueError("战斗模块标识重复")
            seen_modules.add(module_id)
            # Timed casts have no count parameter; old burst counts migrate to
            # one key press on each recurring trigger.
            value = 1.0 if kind in PERIODIC_ACTIONS else float(entry.get("value", 0))
            low, high = ACTION_SPECS[kind][2:]
            interval = float(entry.get("interval", 0))
            if raw.get("version", 1) == 1 and preset_id == "default":
                if kind == "idle_attack" and value == 10:
                    value = 15.0
                if kind == "ultimate" and interval == 10:
                    interval = 15.0
            if not math.isfinite(value) or not math.isfinite(interval) or not low <= value <= high or not 0 <= interval <= 120:
                raise ValueError(f"{ACTION_SPECS[kind][0]}参数超出范围")
            if kind in {"skill", "ultimate", "echo", "approach"} and interval < 0.2:
                raise ValueError(f"{ACTION_SPECS[kind][0]}的执行间隔至少为 0.2 秒")
            if kind in {"idle_attack", "attack_count", "jump_attack", "heavy_count", "skill", "ultimate", "echo", "execute", *COUNTED_CASTS} and not value.is_integer():
                raise ValueError(f"{ACTION_SPECS[kind][0]}次数必须为整数")
            slot = entry.get("slot", 1)
            if isinstance(slot, bool) or slot not in SLOT_NAMES:
                raise ValueError("角色位须为一号位、二号位或三号位")
            modules.append({"id": module_id, "kind": kind, "value": int(value) if value.is_integer() else value,
                            "interval": interval, "slot": int(slot)})
        for slot in SLOT_NAMES:
            if sum(m["kind"] == "idle_attack" and m["slot"] == slot for m in modules) > 1:
                raise ValueError("每个角色位只能添加一个空闲普攻模块")
        if not modules and raw.get("version", 1) == 1:
            modules = _october_default_store()["presets"][0]["modules"]
        if not modules or len(modules) > 100:
            raise ValueError("每个预设须有 1 到 100 个模块")
        times = source.get("slot_times", {})
        if not isinstance(times, dict):
            raise ValueError("驻场时间格式错误")
        checked_times = {}
        for slot in SLOT_NAMES:
            duration = float(times.get(str(slot), 5))
            if not math.isfinite(duration) or not 0.2 <= duration <= 120:
                raise ValueError("驻场时间须在 0.2 到 120 秒之间")
            checked_times[str(slot)] = duration
        order = source.get("slot_order", [1, 2, 3])
        if (not isinstance(order, list) or len(order) != 3
                or any(type(slot) is not int for slot in order) or set(order) != {1, 2, 3}):
            raise ValueError("角色顺序须包含一、二、三号位各一次")
        presets.append({"id": preset_id, "name": name, "slot_times": checked_times, "slot_order": list(order),
                        "modules": sorted(modules, key=lambda m: m["slot"])})
    if not 1 <= len(presets) <= 30:
        raise ValueError("预设数量须为 1 到 30")
    active = str(raw.get("active", ""))
    if active not in seen_presets:
        raise ValueError("当前战斗预设不存在")
    mode_source = raw.get("modes", {mode: active for mode in COMBAT_MODES})
    if not isinstance(mode_source, dict):
        raise ValueError("模式预设配置格式错误")
    modes = {}
    for mode in COMBAT_MODES:
        selected = str(mode_source.get(mode, active))
        if selected not in seen_presets:
            raise ValueError(f"{COMBAT_MODES[mode]}的战斗预设不存在")
        modes[mode] = selected
    return {"version": 5, "active": active, "modes": modes, "presets": presets}


def load_store(path: Path) -> dict:
    if not path.exists():
        return default_store()
    store = validate_store(json.loads(path.read_text(encoding="utf-8")))
    defaults = _legacy_default_store()["presets"][0]
    previous_modules = [m for m in defaults["modules"] if m["slot"] == 1]
    def signature(modules):
        return [{k: v for k, v in m.items() if k != "id"} for m in modules]
    for preset in store["presets"]:
        # Only upgrade the untouched built-in axis. Customized axes stay intact.
        if (preset["id"] == "default" and preset["name"] == "默认战斗轴"
                and preset["slot_times"] == {"1": 5, "2": 5, "3": 5}
                and signature(preset["modules"]) == signature(previous_modules)):
            preset["modules"].extend(deepcopy(defaults["modules"][len(previous_modules):]))
            preset["slot_times"]["3"] = defaults["slot_times"]["3"]
        elif preset["id"] == "default" and preset["name"] == "默认战斗轴" and preset["slot_times"] == defaults["slot_times"]:
            previous_healing = deepcopy(defaults["modules"][:-1])
            previous_healing[len(previous_modules)]["value"] = 2
            if signature(preset["modules"]) == signature(previous_healing):
                preset["modules"][len(previous_modules)]["value"] = .35
                preset["modules"].append(deepcopy(defaults["modules"][-1]))
        # Upgrade only an untouched built-in profile. Edited user profiles keep
        # their times, order, intervals and mode assignments.
        untouched = any(preset['slot_times'] == prior['slot_times']
                        and signature(preset['modules']) == signature(prior['modules'])
                        for prior in (defaults, _previous_default_store()['presets'][0]))
        if (preset["id"] == "default" and preset["name"] == "默认战斗轴"
                and preset["slot_order"] == [1, 2, 3] and untouched):
            replacement = _october_default_store()["presets"][0]
            old_ids = {}
            for item in preset["modules"]:
                old_ids.setdefault((item["slot"], item["kind"]), []).append(item["id"])
            for item in replacement["modules"]:
                ids = old_ids.get((item["slot"], item["kind"]), [])
                if ids:
                    item["id"] = ids.pop(0)
            preset.update(replacement)
    return store


def save_store(path: Path, store: dict) -> None:
    checked = validate_store(store)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(checked, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def active_modules(store: dict, mode: str | None = None) -> list[dict]:
    checked = validate_store(store)
    selected = checked["active"] if mode is None else checked["modes"][mode]
    return deepcopy(next(p["modules"] for p in checked["presets"] if p["id"] == selected))


class RotationClock:
    """Ordered visits with recurring timed casts; idle never overlaps actions."""

    MODULE_GAP = .3
    COUNTED_ATTACK_INTERVAL = .20

    def __init__(self, modules, started, attack_interval=0.15, slot_times=None, background_idle=False,
                 slot_order=None, *, module_windup=0., ordered_pass_deadline=None):
        self.modules = deepcopy(modules)
        if not modules:
            raise ValueError("战斗轴不能为空")
        self.columns = {slot: [m for m in self.modules if m.get("slot", 1) == slot]
                        for slot in SLOT_NAMES}
        order = [1, 2, 3] if slot_order is None else slot_order
        if (not isinstance(order, list) or len(order) != 3
                or any(type(slot) is not int for slot in order) or set(order) != {1, 2, 3}):
            raise ValueError("角色顺序须包含一、二、三号位各一次")
        targets = {SWITCH_ACTIONS[m["kind"]] for m in modules if m["kind"] in SWITCH_ACTIONS}
        self.slots = [slot for slot in order if self.columns[slot] or slot in targets]
        self.times = {str(slot): 5 for slot in SLOT_NAMES}
        if slot_times is not None:
            self.times.update(slot_times)
        self.slot = next(slot for slot in self.slots if self.columns[slot])
        self.slot_index = self.slots.index(self.slot)
        self.visit_deadline = started + float(self.times[str(self.slot)])
        self.needs_select = True
        self.cursor = 0
        self.active = None
        self.last_run = {m["id"]: float("-inf") for m in self.modules}
        self.attack_interval = attack_interval
        self.next_attack = started
        self.remaining = 0
        self.idle_count = 0
        self.background_idle = background_idle
        self.cast_ready_at = started
        self.module_ready_at = started
        self.in_ordered_pass = True
        self.module_windup = module_windup
        self.ordered_pass_deadline = ordered_pass_deadline
        self.module_gap = 0. if module_windup else self.MODULE_GAP
        self._pending_windup = None
        self._skip_next_windup = False

    def delay_visit(self, seconds):
        """Freeze the local timeline during a 4C recheck, never the battle timeout."""
        self.visit_deadline += seconds
        self.next_attack += seconds
        self.module_ready_at += seconds
        self.cast_ready_at += seconds
        if self.active is not None:
            item, until = self.active
            self.active = (item, min(self.action_deadline, until + seconds))

    def _next_slot(self, now):
        for distance in range(1, len(self.slots)+1):
            slot = self.slots[(self.slot_index + distance) % len(self.slots)]
            if self.columns[slot]:
                self._enter_slot(slot, now)
                return

    def _enter_slot(self, slot, now):
        self.slot = slot
        self.slot_index = self.slots.index(slot)
        self.visit_deadline = now + float(self.times[str(self.slot)])
        self.needs_select = True
        self.cursor = 0
        self.active = None
        self.idle_count = 0
        self.next_attack = now
        self.cast_ready_at = now
        self.in_ordered_pass = True
        self._pending_windup = None
        self._skip_next_windup = False

    def switch_to(self, slot, now):
        if slot != self.slot:
            self._enter_slot(slot, now)
            self.needs_select = False
            self.start_visit(now, after_switch=True)
            return True
        return False

    def rerun_slot(self, slot, now):
        if slot not in self.slots or not self.columns.get(slot):
            return False
        self._enter_slot(slot, now)
        self.needs_select = False
        self.start_visit(now, after_switch=True)
        return True

    def defer_cast_followup(self, now, delay):
        """Keep input cadence without blocking clicks or screenshot decisions."""
        self.cast_ready_at = min(self.visit_deadline, now+max(0, delay))

    def finish_module_action(self, item, now):
        if item["kind"] in {"idle_attack", "echo", "echo_count"}:
            return
        if self.active and self.active[0] is item:
            _, deadline = self.active
            if item["kind"] in {"wait", "attack_seconds"}:
                if item["kind"] == "attack_seconds" and self.module_ready_at > deadline:
                    self.module_ready_at = max(self.module_ready_at, now + self.module_gap)
                    return
                now = max(now, deadline)
            elif self.remaining > 0:
                return
        self.module_ready_at = now + self.module_gap
        # The new spacing should not eat the time allotted to the first pass.
        # Recurring casts still respect the configured visit deadline.
        if self.in_ordered_pass:
            self.visit_deadline += self.module_gap

    def _windup_pending(self, item, now):
        if self._skip_next_windup:
            self._skip_next_windup = False
            return False
        if not self.module_windup or item['kind'] not in WINDUP_ACTIONS:
            return False
        if self._pending_windup is None or self._pending_windup[0] != item['id']:
            self._pending_windup = (item['id'], now + self.module_windup)
            if self.in_ordered_pass:
                self.visit_deadline += self.module_windup
        if now < self._pending_windup[1]:
            return True
        self._pending_windup = None
        return False

    def has_following_wait(self, now):
        if self.active and self.active[0]['kind'] in COUNTED_CASTS and self.remaining > 0:
            return False
        column = self.columns[self.slot]
        if self.cursor >= len(column):
            return False
        item = column[self.cursor]
        return item["kind"] == "wait" and now - self.last_run[item["id"]] >= float(item["interval"])

    def start_visit(self, now, *, after_switch=False):
        """Count the full visit only after the requested character is selected."""
        self.visit_deadline = now + float(self.times[str(self.slot)])
        if after_switch:
            self.module_ready_at = self.cast_ready_at = now
            self._pending_windup = None
            self._skip_next_windup = True

    @property
    def action_deadline(self):
        if self.ordered_pass_deadline is None:
            return self.visit_deadline
        if self.in_ordered_pass:
            return self.ordered_pass_deadline
        return min(self.visit_deadline, self.ordered_pass_deadline)

    def skip_visit(self, now):
        self.in_ordered_pass = False
        self.visit_deadline = self.module_ready_at = now

    def _schedule_counted_attack(self, item, now):
        self.remaining -= 1
        self.next_attack = now + self.COUNTED_ATTACK_INTERVAL
        # Reserve the rest of this batch even if the nominal visit is nearly over.
        self.visit_deadline = max(
            self.visit_deadline, self.next_attack + self.remaining * self.COUNTED_ATTACK_INTERVAL)
        return {"kind": "left_click", "module": item}

    def next_action(self, now):
        # A module gap must not postpone a visit that has already expired.
        if now < self.module_ready_at and now < self.action_deadline:
            active = self.active
            if not active or active[0]["kind"] != "attack_seconds":
                return None
            if now >= active[1] or now >= self.action_deadline:
                return None
        counted_attack_pending = (self.active and self.active[0]["kind"] == "attack_count"
                                  and self.remaining > 0)
        if now >= self.action_deadline and not counted_attack_pending:
            # A timed-out action must not bypass the visit's explicit destination.
            for item in self.columns[self.slot]:
                target = SWITCH_ACTIONS.get(item["kind"])
                if target is not None and target != self.slot:
                    return {"kind": item["kind"], "module": item}
            self._next_slot(now)
        column = self.columns[self.slot]
        if self.needs_select:
            self.needs_select = False
            return {"kind": "select_slot", "module": column[0]}
        if now < self.cast_ready_at:
            idle = next((m for m in column if m['kind'] == 'idle_attack'), None)
            allow_idle = self.ordered_pass_deadline is None or not self.in_ordered_pass
            return {'kind': 'idle_attack', 'module': idle} if idle and self.background_idle and allow_idle else None
        if self.active:
            item, deadline = self.active
            kind = item["kind"]
            if kind in COUNTED_CASTS and self.remaining > 0:
                if now < self.next_attack:
                    return None
                self.remaining -= 1
                self.next_attack = now if kind == "echo_count" else now + max(.15, self.attack_interval)
                return {"kind": COUNTED_CASTS[kind], "module": item}
            if kind == "wait" and now < deadline:
                return None
            if kind == "attack_seconds" and now < deadline:
                if now < self.next_attack:
                    return None
                self.next_attack = now + self.attack_interval
                return {"kind": "left_click", "module": item}
            if kind == "attack_count":
                if self.next_attack - now > 1e-9:
                    return None
                if self.remaining > 0:
                    return self._schedule_counted_attack(item, now)
            if kind in {"jump_attack", "heavy_count"} and self.remaining > 0:
                if now < self.next_attack:
                    return None
                self.remaining -= 1
                self.next_attack = now + (max(.15, self.attack_interval) if kind == "heavy_count" else self.attack_interval)
                return {"kind": "hold_left" if kind == "heavy_count" else "left_click", "module": item}
            self.active = None
        while self.cursor < len(column):
            item = column[self.cursor]
            kind = item["kind"]
            if kind == "idle_attack":
                self.cursor += 1
                continue
            if now - self.last_run[item["id"]] < float(item["interval"]):
                self.cursor += 1
                continue
            if self._windup_pending(item, now):
                return {"kind": "windup", "module": item}
            self.cursor += 1
            self.last_run[item["id"]] = now
            if kind in COUNTED_CASTS:
                self.active = (item, self.visit_deadline)
                self.remaining = int(item["value"])-1
                self.next_attack = now if kind == "echo_count" else now + max(.15, self.attack_interval)
                return {"kind": COUNTED_CASTS[kind], "module": item}
            if kind in {"attack_count", "jump_attack", "attack_seconds", "heavy_count", "wait"}:
                self.active = (item, min(self.action_deadline, now + float(item["value"])))
                self.remaining = int(item["value"])
                if kind == "attack_count":
                    return self._schedule_counted_attack(item, now)
                self.next_attack = now + (max(.15, self.attack_interval) if kind == "heavy_count" else self.attack_interval)
                if kind == "wait":
                    return {"kind": "wait", "module": item}
                if kind == "jump_attack":
                    return {"kind": "jump", "module": item}
                self.remaining -= 1
                return {"kind": "hold_left" if kind == "heavy_count" else "left_click", "module": item}
            return {"kind": kind, "module": item}
        # Finite actions execute once per visit. Once that ordered pass ends,
        # keep checking timed casts in card order for the rest of the visit.
        self.in_ordered_pass = False
        if self.ordered_pass_deadline is not None and now >= self.action_deadline:
            return None
        for item in column:
            if (item["kind"] in PERIODIC_ACTIONS
                    and now - self.last_run[item["id"]] >= float(item["interval"])):
                if self._windup_pending(item, now):
                    return {"kind": "windup", "module": item}
                self.last_run[item["id"]] = now
                return {"kind": item["kind"], "module": item}
        idle = next((m for m in column if m["kind"] == "idle_attack"), None)
        if idle is not None and self.background_idle:
            return {"kind": "idle_attack", "module": idle}
        if idle is not None and now >= self.next_attack:
            self.next_attack = now + self.attack_interval
            if self.idle_count >= int(idle["value"]):
                self.idle_count = 0
                return {"kind": "hold_left", "module": idle}
            self.idle_count += 1
            return {"kind": "left_click", "module": idle}
        return None


class BattleMonitor:
    """One screenshot check at a time, independent of the input scheduler."""

    def __init__(self, inspect, initial, stop_event, *, on_result=None, auto_interval: float = 0.0):
        self.inspect = inspect
        self.stop_event = stop_event
        self.on_result = on_result
        self.auto_interval = max(0.0, float(auto_interval or 0.0))
        self.condition = threading.Condition()
        self.result = (initial,)
        self.requested = False
        self.busy = False
        self.enabled = True
        self.closed = False
        self.error = None
        self.thread = threading.Thread(target=self._run, name="wwbs-battle-monitor", daemon=True)
        self.thread.start()

    def poll(self):
        with self.condition:
            result, self.result = self.result, None
            return result

    def request(self):
        with self.condition:
            if self.enabled and not self.closed and not self.busy and self.result is None:
                self.requested = True
                self.condition.notify_all()

    def pause(self):
        with self.condition:
            self.enabled = False
            self.requested = False
            self.result = None
            while self.busy:
                self.condition.wait()

    def resume(self):
        with self.condition:
            self.enabled = True

    def close(self):
        with self.condition:
            self.closed = True
            self.requested = False
            self.condition.notify_all()
        self.thread.join()

    def _run(self):
        try:
            next_auto = 0.0
            while True:
                with self.condition:
                    while not self.closed and not self.stop_event.is_set() and not self.requested:
                        interval = float(getattr(self, "auto_interval", 0.0) or 0.0)
                        if (interval > 0 and self.enabled
                                and (self.result is None or self.result[0] is not False)):
                            now = time.monotonic()
                            if next_auto <= 0.0:
                                next_auto = now + interval
                            if now >= next_auto:
                                self.requested = True
                                break
                        self.condition.wait(.05)
                    if self.closed or self.stop_event.is_set():
                        return
                    self.requested = False
                    self.busy = True
                try:
                    result = self.inspect()
                    with self.condition:
                        deliver = self.enabled and not self.closed
                    if deliver and self.on_result is not None:
                        self.on_result(result)
                    with self.condition:
                        if self.enabled and not self.closed:
                            if self.result is None or self.result[0] is not False:
                                self.result = (result,)
                finally:
                    interval = float(getattr(self, "auto_interval", 0.0) or 0.0)
                    next_auto = (time.monotonic() + interval) if interval > 0 else 0.0
                    with self.condition:
                        self.busy = False
                        self.condition.notify_all()
        except Exception as exc:
            self.error = exc
            self.stop_event.set()


class IdleAttackWorker:
    """Steady idle clicks independent of screenshot latency, with a pause barrier."""

    def __init__(self, controller, stop_event, input_lock, *, attack_interval=0.15,
                 heavy_hold_ms=800, on_error=None):
        self.controller = controller
        self.stop_event = stop_event
        self.input_lock = input_lock
        self.interval = attack_interval
        self.heavy_hold_ms = heavy_hold_ms
        self.on_error = on_error or (lambda exc: None)
        self.condition = threading.Condition()
        self.state = None
        self.identity = None
        self.count = 0
        self.next_click = 0.0
        self.closed = False
        self.error = None
        self.pause_event = threading.Event()
        self.pause_event.set()
        self.thread = threading.Thread(target=self._run, name="wwbs-idle-attack", daemon=True)
        self.thread.start()

    def arm(self, module, deadline, *, not_before=0.0):
        with self.condition:
            if self.closed or self.stop_event.is_set():
                return
            identity = (module["id"], module.get("slot", 1))
            if identity != self.identity:
                self.identity = identity
                self.count = 0
            if self.state is None:
                self.next_click = max(time.monotonic(), not_before)
            self.state = (int(module["value"]), deadline)
            self.pause_event.clear()
            self.condition.notify_all()

    def arm_switch_confirmation(self, deadline):
        # Switch confirmation uses plain clicks only, never a charged attack.
        self.arm({'id': 'switch-confirmation', 'slot': 0, 'value': 0}, deadline)

    def pause(self):
        with self.condition:
            self.pause_event.set()
            self.state = None
            self.condition.notify_all()
        # A long press must finish and release before a skill or switch begins.
        with self.input_lock:
            pass

    def close(self):
        self.pause()
        with self.condition:
            self.closed = True
            self.condition.notify_all()
        self.thread.join(timeout=2)

    def _run(self):
        try:
            while True:
                with self.condition:
                    if self.closed or self.stop_event.is_set():
                        return
                    now = time.monotonic()
                    if self.state is not None and now >= self.state[1]:
                        self.state = None
                    if self.state is None:
                        self.condition.wait(0.05)
                        continue
                    delay = self.next_click - now
                    if delay > 0:
                        self.condition.wait(min(delay, max(0, self.state[1] - now), 0.05))
                        continue
                with self.input_lock:
                    with self.condition:
                        now = time.monotonic()
                        if self.closed or self.stop_event.is_set():
                            return
                        if self.state is None or now >= self.state[1]:
                            continue
                        heavy_every, deadline = self.state
                        heavy = heavy_every > 0 and self.count >= heavy_every
                        hold_ms = min(self.heavy_hold_ms, max(1, int((deadline-now)*1000)))
                    if heavy:
                        if callable(getattr(type(self.controller), 'hold_left_button_cancelable', None)):
                            self.controller.hold_left_button_cancelable(hold_ms, self.pause_event)
                        else:
                            self.controller.hold_left_button(hold_ms)
                        self.count = 0
                        # Holding is itself an attack; resume without another full gap.
                        next_click = time.monotonic() + 0.025
                    else:
                        self.controller.left_click()
                        self.count += 1
                        # Target a start-to-start rhythm, never catch up with bursts.
                        next_click = max(now + self.interval, time.monotonic())
                    with self.condition:
                        self.next_click = next_click
        except Exception as exc:
            self.error = exc
            self.stop_event.set()
            self.on_error(exc)
