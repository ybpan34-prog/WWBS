import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw
import app
from tasks.models import TaskSafetyStop
from combat_rotation import RotationClock, new_module


class RecheckTests(unittest.TestCase):
    def setUp(self):
        self.runner = app.TaskRunner(Mock(), Mock(), dry_run=False)
        self.runner._sleep_interruptible = Mock()
        self.runner._capture_for_matching = Mock()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "frame.png"

    def confirm(self, states, overworld=False):
        self.runner._inspect_4c_battle_state = Mock(side_effect=states)
        return self.runner._confirm_4c_end(self.path, 1, float("inf"), overworld)

    def test_absorb_before_relock_and_respect_skip(self):
        Image.new('RGB', (1280, 720)).save(self.path)
        self.runner._find_4c_absorb_prompt = Mock(return_value=(object(), 'echo'))
        self.runner._absorb_4c_echo = Mock(return_value=True)
        self.runner.skip_4c_absorb = False
        self.assertTrue(self.confirm([]))
        self.runner.controller.middle_click.assert_not_called()
        self.runner._absorb_4c_echo.assert_called_once()
        self.runner.skip_4c_absorb = True
        self.assertFalse(self.confirm([True]))
        self.runner._find_4c_absorb_prompt.assert_called_once()

    def test_recovery_after_phase_change(self):
        self.assertFalse(self.confirm([False, False, False, True]))
        self.runner.controller.middle_click.assert_called_once()
        self.runner.controller.left_click.assert_not_called()

    def test_recovery_before_click_and_hidden_hud(self):
        self.assertFalse(self.confirm([True]))
        self.assertFalse(self.confirm([None]))
        self.runner.controller.middle_click.assert_not_called()

    def test_overworld_requires_clean_frames(self):
        self.assertTrue(self.confirm([False]*4, True))
        self.runner.controller.middle_click.assert_called_once()

    def test_stop_during_wait(self):
        self.runner._sleep_interruptible.side_effect = lambda _: self.runner.stop_event.set()
        self.assertFalse(self.confirm([]))
        self.runner.controller.middle_click.assert_not_called()

    def test_deadline_during_final_capture(self):
        with patch("tasks.combat_4c.time.monotonic", return_value=10) as clock:
            def inspect(*args):
                if args[-1] == 6:
                    clock.return_value = 20
                return False
            self.runner._inspect_4c_battle_state = inspect
            self.assertFalse(self.runner._confirm_4c_end(self.path, 1, 20, False))

    def test_freeze_visit_not_global_timeout(self):
        item = new_module("wait")
        clock = RotationClock([item], 0, ordered_pass_deadline=30)
        clock.active = (item, 2)
        clock.delay_visit(3)
        self.assertEqual(clock.active, (item, 5))
        self.assertEqual(clock.visit_deadline, 8)
        self.assertEqual(clock.action_deadline, 30)

    def test_low_bar_without_specific_name_template(self):
        fixture = Path(__file__).parent/"fixtures"/"4c-leviathan-low-bar.png"
        image = Image.new("RGB", (1920, 1080), "#30273a")
        with Image.open(fixture) as crop:
            image.paste(crop, (660, 15))
        for size in [(1920,1080), (1600,900), (1280,720)]:
            with self.subTest(size=size):
                image.resize(size).save(self.path)
                self.assertTrue(self.runner._boss_bar_track_score(self.path))

    def test_single_grey_scenery_line_needs_corroboration(self):
        image = Image.new("RGB", (1920,1080), "#222222")
        draw = ImageDraw.Draw(image)
        draw.rectangle((680,55,1240,65), fill="#888888")
        image.save(self.path)
        self.assertFalse(self.runner._boss_bar_track_score(self.path))
        draw.polygon([(606,52),(626,52),(624,69),(616,75),(608,69)], outline="white", width=3)
        image.save(self.path)
        self.assertTrue(self.runner._boss_bar_track_score(self.path))

    def test_lock_glyph_and_unlocked_glyph(self):
        image = Image.new("RGB", (1920,1080), "#222222")
        draw = ImageDraw.Draw(image)
        draw.rectangle((1445,966,1455,978), fill="white")
        for color, locked in [("#bbbbbb", False), ("#ffcf44", True)]:
            draw.ellipse((1430,952,1470,992), outline=color, width=4)
            image.save(self.path)
            self.assertEqual(self.runner._4c_target_locked(self.path), locked)

    def test_lock_alone_cannot_start_round(self):
        self.runner._inspect_4c_boss_header = Mock(return_value=False)
        self.runner._4c_fight_objective_present = Mock(return_value=False)
        self.runner._4c_target_locked = Mock(return_value=True)
        inspect = self.runner._inspect_4c_battle_state
        self.assertFalse(inspect(self.path, 1, 0, allow_lock=False))
        self.assertTrue(inspect(self.path, 1, 1))

    def test_missing_hud_never_enters_absorb_or_restart(self):
        runner = self.runner
        runner._inspect_4c_battle_state = Mock(return_value=True)
        runner._run_rotation_action = Mock(return_value=True)
        runner._collect_4c_reward = Mock()
        runner._restart_4c_challenge = Mock()
        monitor = Mock(error=None)
        monitor.poll.side_effect = [(True,), (None,), (None,)]
        with patch("tasks.combat_4c.BattleMonitor", return_value=monitor), \
                patch("tasks.combat_4c.time.monotonic", return_value=10) as clock:
            runner._sleep_interruptible.side_effect = lambda _: setattr(clock, "return_value", clock.return_value + 16)
            with self.assertRaisesRegex(TaskSafetyStop, "15 秒"):
                runner._run_4c_combat(Mock(timeout=90))
        runner._collect_4c_reward.assert_not_called()
        runner._restart_4c_challenge.assert_not_called()
