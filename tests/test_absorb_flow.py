import tempfile
import unittest
from pathlib import Path
from threading import Event, Lock
from unittest.mock import Mock, patch

from PIL import Image

import app


class AbsorbFlowTests(unittest.TestCase):
    def screen(self, directory):
        screen = Path(directory) / "screen.png"
        Image.new("RGB", (1920, 1080), (25, 30, 35)).save(screen)
        return screen

    def test_absorb_on_initial_frame_ends_only_battle_then_runs_remaining_rounds(self):
        runner = app.TaskRunner(Mock(), Mock(), dry_run=False, max_cycles=2)
        runner._sleep_interruptible = Mock()
        runner._inspect_4c_battle_state = Mock(return_value=(True, "吸收"))
        runner._run_rotation_action = Mock()
        runner._collect_4c_reward = Mock()
        runner._restart_4c_challenge = Mock()
        runner._run_4c_combat(Mock(timeout=30))
        self.assertEqual(runner._collect_4c_reward.call_count, 2)
        runner._restart_4c_challenge.assert_called_once_with(2)
        runner._run_rotation_action.assert_not_called()
        self.assertFalse(runner.stop_event.is_set())

    def test_fresh_absorb_text_is_a_battle_end_signal(self):
        with tempfile.TemporaryDirectory() as directory:
            screen = self.screen(directory)
            with Image.open(screen) as source, Image.open(app.TEMPLATES_DIR / "4c" / "absorb_prompt_dark.png") as prompt:
                source.paste(prompt.convert("RGB"), (1200, 515))
                source.save(screen)
            runner = app.TaskRunner(Mock(), Mock())
            runner.matcher.templates_dir = app.TEMPLATES_DIR / "4c"
            runner._capture_for_matching = Mock()
            runner._boss_name_ratio = Mock(return_value=.03)
            runner._boss_bar_track_score = Mock(return_value=.3)
            self.assertEqual(runner._inspect_4c_battle_state(screen, 1, 0), (True, "吸收"))
            self.assertTrue(runner._4c_switch_end_present(screen))

            runner.skip_4c_absorb = True
            self.assertEqual(runner._inspect_4c_battle_state(screen, 2, 0), (True, False))
            self.assertFalse(runner._4c_switch_end_present(screen))
            runner._inspect_4c_boss_header = Mock(return_value=False)
            self.assertEqual(runner._inspect_4c_battle_state(screen, 2, 1), (False, False))

    def test_skip_absorb_preserves_reward_notice_as_battle_end_signal(self):
        runner = app.TaskRunner(Mock(), Mock(), skip_4c_absorb=True)
        runner._inspect_4c_boss_header = Mock(return_value=True)
        runner._4c_reward_hint_present = Mock(return_value=True)
        runner._find_4c_absorb_prompt = Mock()
        screen = Path("not-needed.png")
        self.assertEqual(runner._inspect_4c_battle_state(screen, 1, 0), (True, "领取奖励"))
        self.assertTrue(runner._4c_switch_end_present(screen))
        runner._find_4c_absorb_prompt.assert_not_called()

    def test_skip_absorb_suppresses_execute_only_in_4c(self):
        for skip_absorb, mode, presses_f in (
                (True, "combat_4c", False), (False, "combat_4c", True), (True, "daily", True)):
            with self.subTest(skip_absorb=skip_absorb, mode=mode):
                runner = app.TaskRunner(Mock(), Mock(), skip_4c_absorb=skip_absorb)
                runner._select_rotation_slot = Mock(return_value=True)
                rotation = Mock(visit_deadline=float("inf"))
                action = {"kind": "execute", "module": {"id": "execute", "slot": 1}}
                self.assertTrue(runner._run_rotation_action(
                    action, rotation, "E", "R", Event(), Lock(), mode=mode))
                if presses_f:
                    runner.controller.press_key.assert_called_once_with("F", 65)
                else:
                    runner.controller.press_key.assert_not_called()
                    rotation.finish_module_action.assert_not_called()

    def test_skip_absorb_keeps_instance_restart_and_overworld_respawn(self):
        for scene in ("", "overworld"):
            with self.subTest(scene=scene):
                runner = app.TaskRunner(Mock(), Mock(), dry_run=False, max_cycles=2, skip_4c_absorb=True)
                calls = Mock()
                runner._run_4c_battle = calls.battle
                runner._collect_4c_reward = calls.absorb
                runner._restart_4c_challenge = calls.restart
                runner._wait_4c_overworld_boss = calls.respawn
                runner._run_4c_combat(app.Step(action="combat_4c", text=scene))
                next_step = "respawn" if scene else "restart"
                self.assertEqual([call[0] for call in calls.mock_calls], ["battle", next_step, "battle"])

    def test_sidebar_hint_works_from_actual_4c_template_group(self):
        with tempfile.TemporaryDirectory() as directory:
            screen = self.screen(directory)
            with Image.open(screen) as source, Image.open(Path(__file__).parent / "fixtures" / "4c-reward-sidebar.png") as sidebar:
                source.paste(sidebar, (0, 0))
                source.save(screen)
            runner = app.TaskRunner(Mock(), Mock())
            runner.matcher.templates_dir = app.TEMPLATES_DIR / "4c"
            self.assertTrue(runner._4c_reward_hint_present(screen))

    def test_prompt_is_absorbed_before_any_movement(self):
        with tempfile.TemporaryDirectory() as directory:
            screen = self.screen(directory)
            runner = app.TaskRunner(Mock(), Mock(), dry_run=False)
            runner._capture_for_matching = Mock()
            runner._find_4c_absorb_prompt = Mock(side_effect=[(Mock(score=.95), "absorb"), (None, ""), (None, "")])
            runner._sleep_interruptible = Mock()
            with patch("tasks.combat_4c.APP_DIR", screen.parent):
                screen.rename(screen.parent / "_runtime_screenshot.png")
                runner._collect_4c_reward(1)
            runner.controller.press_key.assert_called_once_with("F", 100)
            runner.controller.press_keys.assert_not_called()
            runner.controller.move_mouse_relative.assert_not_called()
            runner.controller.wheel_at.assert_not_called()

    def test_search_recenters_and_walks_backward_before_forward(self):
        with tempfile.TemporaryDirectory() as directory:
            runner = app.TaskRunner(Mock(), Mock(), dry_run=False)
            events = []
            runner._capture_4c_absorb_prompt = Mock(side_effect=[(None, "")]*8 + [(Mock(), "absorb")])
            runner._absorb_4c_echo = Mock(return_value=True)
            runner._sleep_interruptible = Mock()
            runner.controller.middle_click.side_effect = lambda: events.append("center")
            runner.controller.press_keys.side_effect = lambda keys, ms: events.append((keys[0], ms))
            with patch("tasks.combat_4c.APP_DIR", Path(directory)), patch(
                    "tasks.combat_4c.time.monotonic", side_effect=[0, 3]):
                self.assertTrue(runner._collect_4c_reward(1))
            self.assertEqual(events, ["center"] + [("S", 200)]*5 + [("W", 200)])
            runner._absorb_4c_echo.assert_called_once()
            runner.controller.move_mouse_relative.assert_not_called()

    def test_no_prompt_completes_bounded_search_without_pressing_f(self):
        runner = app.TaskRunner(Mock(), Mock(), dry_run=False)
        runner._capture_4c_absorb_prompt = Mock(return_value=(None, ""))
        runner._sleep_interruptible = Mock()
        with patch("tasks.combat_4c.time.monotonic", side_effect=[0, 3]):
            self.assertFalse(runner._collect_4c_reward(1))
        self.assertEqual(runner.controller.press_keys.call_count, 20)
        runner.controller.press_key.assert_not_called()
        runner.controller.release_keys.assert_called()

    def test_unchanged_absorb_prompt_retries_once(self):
        with tempfile.TemporaryDirectory() as directory:
            screen = self.screen(directory)
            runner = app.TaskRunner(Mock(), Mock(), dry_run=False)
            runner._capture_4c_absorb_prompt = Mock(side_effect=[(Mock(), "absorb")]*5 + [(None, "")]*2)
            runner._find_daily_template = Mock(return_value=None)
            runner._sleep_interruptible = Mock()
            self.assertTrue(runner._absorb_4c_echo(screen, 1, "absorb"))
            self.assertEqual(runner.controller.press_key.call_count, 2)

    def test_reward_dialog_is_dismissed_and_not_counted_as_absorption(self):
        with tempfile.TemporaryDirectory() as directory:
            screen = self.screen(directory)
            runner = app.TaskRunner(Mock(), Mock(), dry_run=False)
            runner._capture_4c_absorb_prompt = Mock(return_value=(None, ""))
            runner._find_daily_template = Mock(return_value=Mock())
            runner._sleep_interruptible = Mock()
            self.assertFalse(runner._absorb_4c_echo(screen, 1, "absorb"))
            self.assertEqual([item.args[0] for item in runner.controller.press_key.call_args_list], ["F", "ESC"])

    def test_stop_during_probe_prevents_forward_movement(self):
        with tempfile.TemporaryDirectory() as directory:
            screen = self.screen(directory)
            runner = app.TaskRunner(Mock(), Mock(), dry_run=False)
            runner._capture_for_matching = Mock()
            runner._find_4c_absorb_prompt = Mock(side_effect=lambda *_: (runner.stop_event.set(), (None, ""))[1])
            with patch("tasks.combat_4c.APP_DIR", screen.parent):
                screen.rename(screen.parent / "_runtime_screenshot.png")
                runner._collect_4c_reward(1)
            runner.controller.press_keys.assert_not_called()
            runner.controller.press_key.assert_not_called()


if __name__ == "__main__":
    unittest.main()
