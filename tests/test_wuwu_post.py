from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, call, patch

from PIL import Image

from tasks.models import TaskNeedsReview
from tasks.wuwu_post import _redeem_post


def _word(text, x, y):
    return {"words": [{"text": text, "x": x, "y": y, "width": 130, "height": 30}]}


class WuwuPostTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        Image.new("RGB", (1920, 1080)).save(self.directory / "screen.png")
        self.runner = Mock(dry_run=False)
        self.runner.stop_event.is_set.return_value = False
        self.event = [_word("呜呜企划·整备", 1550, 150), _word("核销呜呜邮币", 1570, 990)]
        self.reward = [_word("获得", 917, 256), _word("点击空白处继续", 879, 943)]

    def test_waits_for_exact_decrement_and_closes_reward_before_next_coin(self):
        ocr = Mock()
        ocr.recognize.side_effect = [self.event, self.event, self.reward] + [self.event] * 6
        with patch("tasks.wuwu_post._balance", side_effect=[2, 2, 2, 2, 1, 1, 0, 0]):
            _redeem_post(self.runner, ocr, self.directory, lambda: False)
        self.assertEqual(self.runner.controller.tap.call_args_list, [
            call(1635, 1005, precise=True, verify_bounds=True),
            call(518, 958, precise=True, verify_bounds=True),
            call(1635, 1005, precise=True, verify_bounds=True),
        ])

    def test_unknown_screen_stops_without_clicking(self):
        ocr = Mock()
        ocr.recognize.return_value = [_word("其他活动", 1550, 150)]
        with patch("tasks.wuwu_post.time.monotonic", side_effect=[0, 0, 9]):
            with self.assertRaisesRegex(TaskNeedsReview, "转盘页"):
                _redeem_post(self.runner, ocr, self.directory, lambda: False)
        self.runner.controller.tap.assert_not_called()

    def test_daily_navigates_to_carousel_before_redeeming(self):
        terminal = [_word("终端", 100, 45), _word("索拉指南", 890, 850),
                    _word("先约电台", 1380, 303)]
        activity_list = [_word("推荐活动", 105, 55), _word("呜鸥企划", 175, 308)]
        ocr = Mock()
        ocr.recognize.side_effect = [
            terminal, terminal, activity_list, activity_list, self.event, self.event,
            self.reward, self.event, self.event,
        ]
        with patch("tasks.wuwu_post._balance", side_effect=[1, 1, 0, 0]):
            _redeem_post(self.runner, ocr, self.directory, lambda: False, from_terminal=True)
        self.assertEqual([tap.args for tap in self.runner.controller.tap.call_args_list],
                         [(952, 205), (240, 323), (1635, 1005), (518, 958)])
