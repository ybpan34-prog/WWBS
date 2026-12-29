"""Exercise the real navigation, matching and launch paths without sending game input."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tasks.runner import TaskRunner
from tasks.daily_verified import VerifiedDailyNavigation
from tasks.weekly_150 import original_task
from tasks.weekly_runtime_150 import WeeklyRuntime


ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'tests/fixtures'


class HandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.stage = 'world'
        self.actions = []
        self.frames = dict(world=ROOT/'assets/run-notice/daily-start.jpg',
                           radio=FIX/'daily-radio-rewards-reported.png',
                           terminal=FIX/'daily-terminal-menu.png',
                           activity=FIX/'daily-activity-claims-reported.jpg',
                           weekly=FIX/'weekly-guide-pending.png',
                           park=ROOT/'assets/run-notice/weekly-start.jpg')
        client = Mock()
        client.template_scales.side_effect = lambda: [.5] if self.stage == 'park' else [1.]
        client.screenshot_to_screen.side_effect = lambda x, y: (x, y)
        client.screencap.side_effect = self.capture
        client.tap.side_effect = self.tap
        client.press_key.side_effect = self.press
        self.runner = TaskRunner(client, Mock(), dry_run=False, max_cycles=13)
        self.runner._sleep_interruptible = Mock()
        for module in ('tasks.weekly_150', 'tasks.weekly_runtime_150'):
            self.enterContext(patch(module+'.APP_DIR', self.folder))
        self.enterContext(patch('tasks.daily_checks.Path', return_value=self.folder/'a/b.py'))
        self.enterContext(patch.object(WeeklyRuntime, '_sleep_interruptible'))
        self.cycle = self.enterContext(patch.object(WeeklyRuntime, '_run_image_cycle', autospec=True))

    def capture(self, path, **kwargs):
        shutil.copyfile(self.frames[self.stage], path)

    def press(self, key, duration):
        self.assertIn(self.stage, ('world', 'radio'))
        self.actions.append(self.stage)
        if self.stage == 'world' and key == 'F2':
            self.stage = 'activity'
        else:
            self.assertEqual(key, 'ESC')
            self.stage = 'terminal'

    def tap(self, x, y):
        self.actions.append(self.stage)
        if self.stage == 'terminal':
            self.stage = 'activity'
        elif self.stage == 'activity':
            self.assertTrue(540 < x < 750 and 105 < y < 195)
            self.stage = 'weekly'
        elif self.stage == 'weekly':
            self.assertEqual((x, y), (474, 545))
            self.stage = 'park'
        elif self.stage == 'park':
            self.assertTrue(780 < x < 935 and 470 < y < 540)
            self.stage = 'started'
        else:
            self.fail(f'Unexpected click {self.stage}: {x}, {y}')

    def assert_started(self, start, rounds):
        expected = [start, 'activity', 'weekly', 'park'] if start == 'world' else [start, 'terminal', 'activity', 'weekly', 'park']
        self.assertEqual(self.actions, expected)
        self.cycle.assert_called_once()
        weekly, step = self.cycle.call_args.args
        self.assertEqual(weekly.max_cycles, rounds)
        self.assertIs(weekly.stop_event, self.runner.stop_event)
        self.assertEqual(step.templates, original_task().steps[1].templates)

    def test_world_to_park_preserves_selected_rounds(self):
        previous = self.runner.matcher.templates_dir
        self.runner.weekly_resume_template = 'menu96.png'
        self.runner.run_task(original_task())
        self.assert_started('world', 13)
        self.assertEqual(self.runner.matcher.templates_dir, previous)

    def test_daily_radio_to_park_starts_fifteen_rounds(self):
        self.stage = 'radio'
        self.runner.matcher.templates_dir = ROOT/'templates/daily'
        VerifiedDailyNavigation(self.runner)._continue_daily_into_weekly_travel()
        self.assert_started('radio', 15)

    def test_check_only_stops_on_weekly_tab(self):
        self.stage = 'weekly'
        self.assertTrue(VerifiedDailyNavigation(self.runner).try_weekly_entry(None, check_only=True))
        self.assertEqual(self.actions, [])
        self.cycle.assert_not_called()

    def test_park_stays_on_original_route(self):
        self.stage = 'park'
        self.runner.run_task(original_task())
        self.assertEqual(self.actions, ['park'])
        self.cycle.assert_called_once()
