import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from app import App, parse_task_hotkey


class StopHotkeyTests(unittest.TestCase):
    def test_configurable_bindings_accept_reordered_modifiers(self):
        self.assertEqual(parse_task_hotkey("Alt + Ctrl + s"), parse_task_hotkey("Ctrl + Alt + S"))
        self.assertEqual(parse_task_hotkey("F8"), (0, 0x77))
        with self.assertRaises(ValueError):
            parse_task_hotkey("Ctrl + Ctrl + S")

    def test_quick_task_and_auto_battle_dispatch_without_interrupting_a_run(self):
        application = App.__new__(App)
        daily, battle = Mock(), Mock()
        application.worker = None
        application._task_hotkey_target = "daily"
        application._quick_task_commands = {"daily": ("一键日常", daily), "tower": ("自动战斗", battle)}
        application._run_task_hotkey(1)
        application._run_task_hotkey(2)
        application.worker = Mock()
        application.worker.is_alive.return_value = True
        application._run_task_hotkey(1)
        application._run_task_hotkey(2)
        daily.assert_called_once_with()
        battle.assert_called_once_with()

    def test_auto_battle_hotkey_stops_active_battle_and_can_start_again(self):
        application = App.__new__(App)
        application.worker = Mock()
        application.worker.is_alive.return_value = True
        application.stop_event = threading.Event()
        application._stop = Mock(side_effect=application.stop_event.set)
        battle = Mock()
        application._quick_task_commands = {"tower": ("自动战斗", battle)}
        application._last_started_tasks = [SimpleNamespace(steps=[SimpleNamespace(action="tower_challenge")])]

        application._run_task_hotkey(2)
        application._run_task_hotkey(2)
        application._stop.assert_called_once_with()
        battle.assert_not_called()

        application.worker.is_alive.return_value = False
        application._run_task_hotkey(2)
        battle.assert_called_once_with()

    def test_async_key_polling_stops_once_per_key_press(self):
        application = App.__new__(App)
        application.root = Mock()
        application.root.winfo_exists.return_value = True
        application._hotkey_poll_job = None
        application._hotkey_ready = threading.Event()
        application._hotkey_status_reported = True
        application._hotkey_registered = False
        application._hotkey_triggered = threading.Event()
        application._hotkey_was_down = False
        application._stop_from_hotkey = Mock()
        application._stop_hotkey_is_down = Mock(side_effect=(True, True, False, True))

        for _ in range(4):
            application._poll_stop_hotkey()

        self.assertEqual(application._stop_from_hotkey.call_count, 2)
        self.assertEqual(application.root.after.call_count, 4)


if __name__ == "__main__":
    unittest.main()
