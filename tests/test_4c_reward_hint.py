import tempfile
from threading import Event, Lock
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

import app
from combat_rotation import RotationClock, new_module
from tasks.models import TaskSafetyStop


class BattleEndTests(unittest.TestCase):
    def test_boss_without_reward_hint_still_uses_missing_header_confirmations(self):
        runner = app.TaskRunner(Mock(), lambda _: None, dry_run=False)
        runner._sleep_interruptible = Mock()
        runner._run_rotation_action = Mock(return_value=True)
        runner._inspect_4c_battle_state = Mock(side_effect=[True] + [False] * 6)
        monitor = Mock(error=None)
        monitor.poll.side_effect = [(True,), (False,)]
        with patch("tasks.combat_4c.BattleMonitor", return_value=monitor):
            runner._run_4c_battle(Mock(timeout=80), "E", "R", 1)
        self.assertEqual(runner._inspect_4c_battle_state.call_count, 7)

    def test_configured_timeout_does_not_retry_or_enter_reward_flow(self):
        runner = app.TaskRunner(Mock(), Mock(), dry_run=False, max_cycles=2)
        runner._inspect_4c_battle_state = Mock(return_value=True)
        runner._run_rotation_action = Mock(return_value=True)
        runner._collect_4c_reward = Mock()
        runner._restart_4c_challenge = Mock()
        task = app.WeeklyTask(name="通用4C", steps=[app.Step(action="combat_4c", timeout=180)])
        with patch("tasks.combat_4c.time.monotonic", side_effect=[0., 0., 180.]+[180.]*20):
            with self.assertRaisesRegex(TaskSafetyStop, "第1轮4C达到 180 秒"):
                runner.run_task(task)
        runner.controller.middle_click.assert_called_once()
        runner.controller.release_keys.assert_called()
        runner._collect_4c_reward.assert_not_called()
        runner._restart_4c_challenge.assert_not_called()

    def test_live_leviathan_partially_depleted_health_bar_is_still_detected(self):
        runner = app.TaskRunner(Mock(), Mock(), skip_4c_absorb=True)
        runner._capture_for_matching = Mock()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"leviathan.png"
            frame = Image.new("RGB", (1920, 1080), "#30273a")
            with Image.open(Path(__file__).parent/"fixtures"/"4c-leviathan-live-bar.png") as bar:
                frame.paste(bar, (660, 15))
            frame.save(path)
            self.assertEqual(runner._inspect_4c_battle_state(path, 2, 2), True)

    def test_low_health_leviathan_with_or_without_nearby_reward_prompt_is_alive(self):
        runner = app.TaskRunner(Mock(), Mock(), dry_run=False, skip_4c_absorb=True)
        runner._capture_for_matching = Mock()
        fixtures = Path(__file__).parent/"fixtures"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"low-health.png"
            base = Image.new("RGB", (1920, 1080), "#30273a")
            with Image.open(fixtures/"4c-reward-right.png") as prompt:
                base.paste(prompt, (1213, 522))
            base.save(path)
            self.assertIs(runner._inspect_4c_battle_state(path, 1, 0), False)
            with Image.open(fixtures/"4c-leviathan-low-bar.png") as bar:
                base.paste(bar, (660, 15))
            base.save(path)
            self.assertIs(runner._inspect_4c_battle_state(path, 1, 0), True)

    def test_fight_objective_prevents_completion_when_health_bar_is_hidden(self):
        runner = app.TaskRunner(Mock(), Mock(), skip_4c_absorb=True)
        runner._capture_for_matching = Mock()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"leviathan.png"
            frame = Image.new("RGB", (1920, 1080), "#30273a")
            with Image.open(app.TEMPLATES_DIR/"4c"/"defeat_enemy_hint.png") as objective:
                frame.paste(objective, (55, 270))
            frame.save(path)
            self.assertEqual(runner._boss_bar_track_score(path), 0.0)
            self.assertEqual(runner._inspect_4c_battle_state(path, 2, 2), True)

    def test_4c_counts_all_attacks_even_past_dwell_and_obeys_explicit_switch(self):
        for explicit in (False, True):
            with self.subTest(explicit=explicit):
                attacks = new_module("attack_count", 2)
                attacks["value"] = 4
                idle = new_module("idle_attack", 2)
                last = new_module("skill_count", 2)
                modules = [attacks, idle]
                if explicit:
                    modules.append(new_module("switch_1", 2))
                modules.extend((last, new_module("attack_count", 1)))
                runner = app.TaskRunner(Mock(), Mock())
                runner._rotation_idle_worker = Mock()
                runner._select_rotation_slot = Mock(
                    side_effect=lambda slot, **_: setattr(runner, "_rotation_slot", slot) or True)
                clock = RotationClock(modules, 0, attack_interval=.10,
                                      slot_times={"2": .02}, slot_order=[2, 1, 3],
                                      background_idle=True, ordered_pass_deadline=10.)
                idle_during_pass = []
                runner._rotation_idle_worker.arm.side_effect = lambda *_a, **_kw: idle_during_pass.append(
                    clock.in_ordered_pass)
                attack_enabled, attack_lock = Event(), Lock()
                now = 0.
                with patch("tasks.combat_4c.time.monotonic", side_effect=lambda: now):
                    for tick in range(100):
                        now = tick*.05
                        action = clock.next_action(now)
                        runner._run_rotation_action(action, clock, "E", "R",
                                                    attack_enabled, attack_lock, mode="combat_4c")
                        if clock.slot == 1:
                            break
                self.assertEqual(clock.slot, 1)
                self.assertEqual(runner.controller.left_click.call_count, 4)
                self.assertEqual(runner.controller.press_binding.call_count, 0 if explicit else 1)
                self.assertNotIn(True, idle_during_pass)

    def test_restart_does_not_click_a_match_returned_after_stop(self):
        runner = app.TaskRunner(Mock(), Mock(), dry_run=False)
        runner._sleep_interruptible = Mock()

        def match_after_stop(_step):
            runner.stop_event.set()
            return 645, 663, .999

        runner._find_image = Mock(side_effect=match_after_stop)
        runner._restart_4c_challenge(3)
        runner.controller.tap.assert_not_called()

    def test_restart_retries_esc_when_first_press_is_swallowed(self):
        runner = app.TaskRunner(Mock(), Mock(), dry_run=False)
        runner._sleep_interruptible = Mock()
        runner._find_image = Mock(side_effect=[RuntimeError("not found"), (645, 663, 0.91)])
        runner._restart_4c_challenge(9)
        self.assertEqual(runner.controller.press_key.call_count, 2)
        runner.controller.tap.assert_called_once_with(645, 663)

    def test_transient_error_suppresses_summary_popup(self):
        notice = Mock()
        runner = app.TaskRunner(Mock(), Mock(), dry_run=False, skip_4c_absorb=True, max_cycles=5, notice=notice)
        runner.controller.normalize_input_binding = lambda k: k
        runner._sleep_interruptible = Mock()
        runner._run_4c_battle = Mock()
        runner._restart_4c_challenge = Mock(side_effect=RuntimeError("transient miss"))
        with self.assertRaisesRegex(RuntimeError, "transient miss"):
            runner._run_4c_combat(app.Step(action="combat_4c", text="domain"))
        notice.assert_not_called()

    def test_bright_boss_name_region_alone_cannot_keep_battle_alive(self):
        runner = app.TaskRunner(Mock(), Mock())
        runner._capture_for_matching = Mock()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"sky.png"
            image = Image.new("RGB", (1920, 1080), "#24344c")
            image.paste("#e3e6eb", (685, 4, 1235, 36))
            image.save(path)
            self.assertGreaterEqual(runner._boss_name_ratio(path), .015)
            self.assertFalse(runner._inspect_4c_boss_header(path, 1, 0))

if __name__ == "__main__":
    unittest.main()
