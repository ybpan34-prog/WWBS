import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from tasks.models import TaskSafetyStop
from tasks.revive_4c import ReviveDialog, read_revive_dialog
from tasks.runner import TaskRunner


class Revive4CTests(unittest.TestCase):
    def test_recognizes_real_dialog_and_corrects_titlebar_and_scaling(self):
        source = Path(__file__).parent / "fixtures" / "4c-revive-dialog.png"
        with tempfile.TemporaryDirectory() as tmp, Image.open(source) as modal:
            image = Image.new("RGB", (1920, 1118), "#20201f")
            image.paste(modal, (320, 210))
            path = Path(tmp) / "scene.png"
            for scale in (.8, 1, 1.25):
                with self.subTest(scale=scale):
                    image.resize(tuple(round(side*scale) for side in image.size)).save(path)
                    dialog = read_revive_dialog(path)
                    self.assertEqual(len(dialog.cards), 2)
                    self.assertGreater(dialog.cards[0][0], dialog.cards[1][0])
                    self.assertEqual(dialog.selected, dialog.cards[1])
                    self.assertAlmostEqual(dialog.confirm[1], 821*scale, delta=3)

    def test_unavailable_right_option_falls_back_without_confirming_old_selection(self):
        controller = Mock()
        controller.tap.return_value = {"cancelled": False}
        runner = TaskRunner(controller, Mock(), dry_run=False, auto_4c_revive=True)
        runner._capture_for_matching = Mock()
        now = 0.

        def sleep(seconds):
            nonlocal now
            now += seconds

        right, middle, left = (1120, 444), (960, 444), (800, 444)
        confirm = (1330, 783)
        dialog = ReviveDialog((right, middle, left), left, confirm, 15)

        def read(_path):
            last = controller.tap.call_args.args
            if last == right:
                return dialog  # Disabled card click leaves the preselected left card active.
            if last == middle:
                return ReviveDialog(dialog.cards, middle, confirm, 15)
            self.assertEqual(last, confirm)
            return None

        runner._sleep_interruptible = sleep
        with patch("tasks.combat_4c.time.monotonic", side_effect=lambda: now), \
             patch("tasks.combat_4c.read_revive_dialog", side_effect=read):
            self.assertTrue(runner._revive_4c_character(dialog, 20.))
        self.assertEqual([item.args for item in controller.tap.call_args_list], [right, middle, confirm])

    def test_disabled_switch_pauses_and_stops_without_any_medicine_click(self):
        controller = Mock()
        runner = TaskRunner(controller, Mock(), dry_run=False)
        runner._4c_battle_deadline = 100.
        runner._read_rotation_slot = Mock(return_value=None)
        worker = Mock()
        with patch("tasks.combat_4c.time.monotonic", return_value=0.), \
             patch("tasks.combat_4c.read_revive_dialog", return_value=ReviveDialog((), None, None, 15)):
            with self.assertRaisesRegex(TaskSafetyStop, "自动复苏已关闭"):
                runner._confirm_rotation_slot(2, worker)
        worker.pause.assert_called_once()
        controller.tap.assert_not_called()
        controller.press_key.assert_not_called()
