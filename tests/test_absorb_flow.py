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

    def test_absorb_prompt_does_not_override_the_boss_health_bar(self):
        runner = app.TaskRunner(Mock(), Mock())
        runner._inspect_4c_boss_header = Mock(return_value=True)
        runner._find_4c_absorb_prompt = Mock(return_value=(Mock(), "吸收"))
        self.assertIs(runner._inspect_4c_battle_state(Path("not-needed.png"), 1, 0), True)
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

    def test_search_recenters_turns_full_circle_and_absorbs_when_seen(self):
        with tempfile.TemporaryDirectory() as directory:
            screen = self.screen(directory)
            screen.rename(screen.parent / "_runtime_screenshot.png")
            runner = app.TaskRunner(Mock(), Mock(), dry_run=False)
            events = []
            runner._capture_4c_absorb_prompt = Mock(side_effect=[(None, "")] * 4 + [(Mock(), "absorb")])
            runner._absorb_4c_echo = Mock(return_value=True)
            runner._sleep_interruptible = Mock()
            runner.controller.middle_click.side_effect = lambda: events.append("center")
            runner.controller.move_mouse_relative.side_effect = lambda dx, dy: events.append((dx, dy))
            with patch("tasks.combat_4c.APP_DIR", screen.parent), \
                    patch("tasks.combat_4c.time.time", return_value=0.0), \
                    patch("tasks.combat_4c.time.monotonic", side_effect=[0, 3]):
                self.assertTrue(runner._collect_4c_reward(1))
            self.assertEqual(events, ["center", (380, 0), (380, 0), (380, 0), (380, 0)])
            runner._absorb_4c_echo.assert_called_once()
            runner.controller.press_keys.assert_not_called()

    def test_no_prompt_after_full_circle_returns_false_to_restart_immediately(self):
        with tempfile.TemporaryDirectory() as directory:
            screen = self.screen(directory)
            screen.rename(screen.parent / "_runtime_screenshot.png")
            runner = app.TaskRunner(Mock(), Mock(), dry_run=False)
            runner._capture_4c_absorb_prompt = Mock(return_value=(None, ""))
            runner._sleep_interruptible = Mock()
            with patch("tasks.combat_4c.APP_DIR", screen.parent), \
                    patch("tasks.combat_4c.time.time", return_value=0.0), \
                    patch("tasks.combat_4c.time.monotonic", side_effect=[0, 3]):
                self.assertFalse(runner._collect_4c_reward(1))
            self.assertEqual(runner.controller.move_mouse_relative.call_count, 8)
            runner.controller.press_keys.assert_not_called()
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

    def test_absorb_every_n_cycles_skips_intermediate_rounds_and_absorbs_last(self):
        runner = app.TaskRunner(Mock(), Mock(), dry_run=False, max_cycles=5, skip_4c_absorb=False, absorb_4c_every=3)
        absorbed_cycles = []
        runner._run_4c_battle = Mock()
        runner._collect_4c_reward = Mock(side_effect=lambda c: absorbed_cycles.append(c) or True)
        runner._restart_4c_challenge = Mock()
        runner._run_4c_combat(app.Step(action="combat_4c", text="domain"))
        self.assertEqual(absorbed_cycles, [3, 5])

    def test_gold_echo_hologram_detector_locks_tall_gold_and_ignores_floor_strips(self):
        with tempfile.TemporaryDirectory() as directory:
            # 1. Tall glowing gold Echo on the right (x=1520..1580, y=140..360)
            pos = Path(directory) / "echo_pos.png"
            img = Image.new("RGB", (1920, 1080), (20, 28, 36))
            for y in range(140, 360):
                for x in range(1520, 1580):
                    img.putpixel((x, y), (250, 210, 85))
            img.save(pos)
            pt = app.TaskRunner._find_4c_echo_hologram(pos)
            self.assertIsNotNone(pt)
            self.assertTrue(1500 <= pt[0] <= 1600)

            # 2. Horizontal gold floor strip below y=600 -> must return None
            neg = Path(directory) / "echo_floor.png"
            img2 = Image.new("RGB", (1920, 1080), (20, 28, 36))
            for y in range(620, 740):
                for x in range(300, 1400):
                    img2.putpixel((x, y), (220, 180, 70))
            img2.save(neg)
            self.assertIsNone(app.TaskRunner._find_4c_echo_hologram(neg))

    def test_wipe_retry_repeats_failed_round_and_caps_at_three(self):
        runner = app.TaskRunner(Mock(), Mock(), dry_run=False, max_cycles=1, skip_4c_absorb=True, auto_4c_revive=True)
        calls = [0]
        def fake_battle(*_args, **_kwargs):
            calls[0] += 1
            runner._4c_wipe_retry = calls[0] == 1
        runner._run_4c_battle = Mock(side_effect=fake_battle)
        runner._run_4c_combat(app.Step(action="combat_4c", text="domain"))
        self.assertEqual(calls[0], 2)


if __name__ == "__main__":
    unittest.main()
