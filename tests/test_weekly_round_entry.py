from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from tasks.models import Step, TaskSafetyStop
from tasks.runner import TaskRunner
from tasks.weekly_150 import original_task
from tasks.weekly_restart import next_day_match, round_entry
from tasks.weekly_runtime_150 import WeeklyRuntime, WeeklyAdvanced, DAY_BUTTONS


FIXTURES = Path(__file__).parent / 'fixtures'
BOARD = FIXTURES / 'weekly-after-menu2-reported.png'
CARDS = FIXTURES / 'weekly-exit-board-reported.png'


class RoundEntryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.screen = self.folder / 'frame.png'
        self.runner = WeeklyRuntime(Mock(), Mock(), dry_run=False)
        self.runner._sleep_interruptible = Mock()

    def test_unanswered_day_click_retries_once_then_accepts_cards(self):
        runner = self.runner
        match = next_day_match(BOARD)
        day = Step(action='tap_image', template='menu3.png')
        cards = Step(action='tap_image', template='menu4.png')
        runner._last_frame = BOARD
        runner._click_cycle_template(day, *match.center)
        runner.controller.screencap.side_effect = lambda path, **kw: shutil.copyfile(BOARD, path)
        runner._find_image = Mock(side_effect=[RuntimeError(), RuntimeError(), (10, 12, .97)])
        with patch('tasks.weekly_runtime_150.APP_DIR', self.folder):
            self.assertEqual(runner._wait_for_cycle_template(cards, day), (10, 12, .97))
        self.assertEqual(runner.controller.tap.call_count, 2)
        runner.controller.tap.assert_called_with(*match.center)

    def test_changed_day_or_hidden_board_does_not_repeat_click(self):
        runner = self.runner
        runner._day_before_click = runner._day_signature(BOARD)
        day = Step(action='tap_image', template='menu3.png')
        with Image.open(BOARD) as image:
            image.paste('black', (110, 106, 260, 185))
            image.save(self.screen)
        for source in (self.screen, CARDS):
            runner.controller.screencap.side_effect = lambda path, **kw: shutil.copyfile(source, path)
            with patch('tasks.weekly_runtime_150.APP_DIR', self.folder):
                runner._retry_day(day, {day.template: next_day_match(BOARD)})
        runner.controller.tap.assert_not_called()

    def test_skip_aliases_retry_only_twice(self):
        runner = self.runner
        runner._find_image = Mock(side_effect=RuntimeError())
        runner._probe_neighbors = Mock(return_value={name: Mock(center=(70, 80))
                                                   for name in ('menu4.png', 'menu6.png')})
        with self.assertRaises(TaskSafetyStop):
            runner._wait_for_cycle_template(Step(action='tap_image', template='menu5.png'),
                                            Step(action='tap_image', template='menu4.png'))
        self.assertEqual(runner.controller.tap.call_count, 2)

    def test_title_without_action_is_not_a_round_entry(self):
        with Image.open(BOARD) as image:
            image.paste('black', (1410, 770, 1920, 1080))
            image.save(self.screen)
        from tasks.weekly_board import board_ready
        self.assertTrue(board_ready(self.screen))
        self.assertIsNone(round_entry(self.screen))

    def test_recognizes_caption_without_decorative_background_at_four_scales(self):
        with Image.open(BOARD) as image:
            original = image.crop((1607, 898, 1877, 996))
            image.paste('black', (1410, 770, 1920, 1080))
            image.paste(original, (1607, 898))
            for width in (1280, 1600, 1920, 2560):
                with self.subTest(width=width):
                    image.resize((width, width * 9 // 16)).save(self.screen)
                    match = next_day_match(self.screen)
                    self.assertAlmostEqual(match.center[0]/width, 1742/1920, delta=.005)
                    self.assertAlmostEqual(match.center[1]/width, 948/1920, delta=.005)

    def test_modal_does_not_authorize_next_day(self):
        for label in ('shop', 'stage-goal', 'crystal-detail', 'exit-board', 'restart-result'):
            with self.subTest(label=label), self.assertRaises(RuntimeError):
                next_day_match(FIXTURES / f'weekly-{label}-reported.png')

    def test_late_card_page_resumes_after_two_frames_without_blind_click(self):
        runner = self.runner
        runner.controller.screencap.side_effect = lambda path, **kw: shutil.copyfile(CARDS, path)
        runner._find_image = Mock(side_effect=RuntimeError('menu3 missing'))
        with patch('tasks.weekly_runtime_150.APP_DIR', self.folder), self.assertRaises(WeeklyAdvanced) as caught:
            runner._wait_for_cycle_template(Step(action='tap_image', template='menu3.png'))
        self.assertEqual(caught.exception.template, 'menu4.png')
        self.assertEqual(runner.controller.screencap.call_count, 2)
        runner.controller.tap.assert_not_called()

    def test_repeated_day_artwork_checked_only_once_per_frame(self):
        runner = self.runner
        runner.controller.screencap.side_effect = lambda path, **kw: shutil.copyfile(BOARD, path)
        with patch('tasks.weekly_runtime_150.APP_DIR', self.folder), patch(
                'tasks.weekly_restart.next_day_match', wraps=next_day_match) as match:
            found = runner._probe_neighbors('menu4.png')
        self.assertEqual(set(found) & DAY_BUTTONS, {'menu3.png', 'menu5.png'})
        self.assertEqual(match.call_count, 2)

    def test_exhausted_probes_reach_host_as_incomplete_even_with_stop_flag(self):
        runner = self.runner
        host = TaskRunner(runner.controller, Mock(), dry_run=False, stop_event=runner.stop_event)
        runner._find_image = Mock(side_effect=RuntimeError('0.448'))
        runner._probe_neighbors = Mock(return_value={})
        host._run_task_once = lambda _: runner._wait_for_cycle_template(
            Step(action='tap_image', template='menu3.png'))
        with self.assertRaisesRegex(TaskSafetyStop, 'menu3'):
            host.run_task(original_task())
        self.assertEqual(runner._probe_neighbors.call_count, 5)
        self.assertTrue(host.stop_event.is_set())
        runner.controller.tap.assert_not_called()
