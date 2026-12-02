import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from PIL import Image

from app import TaskRunner
from tasks.daily_verified import VerifiedDailyNavigation


class DailyRewardStagesTest(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("tasks.other.APP_DIR", directory))
        Image.new("RGB", (1920, 1080)).save(directory / "_runtime_screenshot.png")
        self.runner = TaskRunner(Mock(), Mock())
        self.navigation = VerifiedDailyNavigation(self.runner)
        self.events = Mock()
        for name, event in (
            ("_capture_for_matching", "capture"),
            ("_daily_reward_dialog_present", "dialog"),
            ("_daily_reward_marker", "arrow"),
            ("_daily_reward_orb_location", "orb"),
            ("_find_daily_reward_prompt", "prompt"),
            ("_claim_daily_double_reward", "claim"),
        ):
            setattr(self.runner, name, getattr(self.events, event))
        self.runner._sleep_interruptible = Mock()
        self.runner._wait_daily_reward_dialog = Mock(return_value="claim")
        self.events.attach_mock(self.runner.controller, "controller")
        self.events.capture.return_value = True
        self.events.dialog.return_value = False
        self.events.prompt.return_value = None

    def test_existing_dialog_is_claimed_before_navigation(self):
        self.events.dialog.return_value = True
        self.assertTrue(self.navigation._collect_daily_reward(1))
        self.events.dialog.assert_called_once()
        self.events.claim.assert_called_once_with(1)
        self.events.arrow.assert_not_called()
        self.events.orb.assert_not_called()

    def test_arrows_then_orb_then_turn_back_after_confidence_drops(self):
        self.events.arrow.side_effect = [
            (600, 300, .9, "left"), (960, 300, .9, None), (960, 300, .9, None),
        ]
        self.events.orb.side_effect = [(960, 300, .8), (None, None, .55), (960, 300, .85)]
        self.events.prompt.side_effect = [None]*5 + [(900, 500)]
        self.assertTrue(self.navigation._collect_daily_reward(2))
        self.assertEqual([event[0] for event in self.events.mock_calls if event[0] != "capture"], [
            "dialog", "prompt", "arrow", "controller.move_mouse_relative", "dialog", "prompt", "arrow",
            "dialog", "prompt", "arrow", "orb", "controller.press_keys", "dialog", "prompt", "orb",
            "controller.move_mouse_relative", "dialog", "prompt", "orb", "controller.press_keys",
            "dialog", "prompt", "controller.press_key", "claim",
        ])
        self.assertEqual(self.runner.controller.press_keys.call_args_list, [call(("W",), 750)]*2)
        self.runner.controller.press_key.assert_called_once_with("F", 100)
        self.assertEqual(self.runner.controller.move_mouse_relative.call_args, call(450, 0))
        self.events.claim.assert_called_once_with(2)

    def test_dialog_appearing_after_entry_is_claimed_before_orb_matching(self):
        self.events.dialog.side_effect = [False, True]
        self.events.arrow.side_effect = [
            (600, 300, .9, "left"), (960, 300, .9, None), (960, 300, .9, None),
        ]
        self.assertTrue(self.navigation._collect_daily_reward(1))
        self.events.orb.assert_not_called()
        self.events.prompt.assert_called_once()
        self.runner.controller.press_keys.assert_not_called()
        self.events.claim.assert_called_once_with(1)
        self.assertEqual(self.events.dialog.call_count, 2)

    def test_visible_claim_prompt_takes_priority_without_a_white_orb(self):
        self.events.prompt.return_value = (900, 500)
        self.assertTrue(self.navigation._collect_daily_reward(2))
        self.events.arrow.assert_not_called()
        self.events.orb.assert_not_called()
        self.runner.controller.press_key.assert_called_once_with("F", 100)
        self.events.claim.assert_called_once_with(2)

    def test_missing_orb_starts_camera_search_after_two_fresh_orb_checks(self):
        self.events.arrow.return_value = (None, None, 0., None)
        self.events.capture.side_effect = [True, False, True, True, True, True]
        self.events.orb.side_effect = [(None, None, .12), (None, None, .15)]
        self.events.prompt.side_effect = [None]*4 + [(900, 500)]
        self.assertTrue(self.navigation._collect_daily_reward(2))
        self.assertEqual(self.events.orb.call_count, 2)
        self.assertEqual(self.events.arrow.call_count, 3)
        self.runner.controller.move_mouse_relative.assert_called_once_with(450, 0)
        self.runner.controller.press_keys.assert_not_called()
        self.events.claim.assert_called_once_with(2)
