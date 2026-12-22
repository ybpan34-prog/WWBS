"""A slow first paint must never show a modal while the main window is transparent."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import app
from ui_controls import show_ready_main_window


class VisibleStartupNoticeTests(unittest.TestCase):
    def test_slow_first_paint_still_shows_main_window_before_the_announcement(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as patches:
            patches.enter_context(patch.object(app, 'UPDATE_NOTICE_CONFIG', Path(directory)/'notice.json'))
            for method in ('_load_config', '_drain_logs', '_start_stop_hotkey',
                           '_start_desktop_pet', '_scan_local_models', '_report_settings_import'):
                patches.enter_context(patch.object(app.App, method))
            patches.enter_context(patch.object(app.sys, 'argv', ['app.py']))
            signal = patches.enter_context(patch.object(app, 'signal_update_ready'))
            root = tk.Tk()
            root.withdraw()
            timeout = None
            try:
                ui = app.App(root)
                observed = []
                def announcement(*_args, **options):
                    observed.append((root.winfo_ismapped(), root.attributes('-alpha'),
                                     root._main_frame_ready, options['parent'] is root))
                    root.quit()
                patches.enter_context(patch.object(app.messagebox, 'showinfo', side_effect=announcement))
                time.sleep(.35)  # The old constructor timer is now overdue.
                show_ready_main_window(root, ui._on_main_window_ready)
                self.assertEqual(observed, [])
                timeout = root.after(1500, root.quit)
                root.mainloop()
                self.assertEqual(observed, [(1, 1., True, True)])
                signal.assert_called_once()
                ui._on_main_window_ready()
                signal.assert_called_once()
            finally:
                if timeout:
                    root.after_cancel(timeout)
                root.destroy()

    def test_launch_after_elevation_does_not_wait_for_game_it_needs_to_start(self):
        with patch.object(app.sys, 'argv', ['app.py', '--run', 'daily']):
            _, args = app.App._elevated_launch_command(resume_launch=True)
        self.assertIn('--run launch_game', args)
        self.assertNotIn('--run daily', args)
        self.assertEqual(args.count('--admin-restarted'), 1)
        ui = app.App.__new__(app.App)
        ui.root, ui.worker, ui._log = Mock(), None, Mock()
        ui.target_mode = Mock()
        ui.target_mode.get.return_value = 'client'
        launch = Mock()
        ui._quick_task_commands = {'launch_game': ('启动鸣潮', launch)}
        ui._cli_run_request = app._parse_cli_args(['--run', 'launch_game'])
        with patch.object(app, 'ClientWindowController') as controller:
            self.assertTrue(ui._schedule_cli_task())
            ui.root.after_idle.call_args.args[0]()
            controller.assert_not_called()
            launch.assert_called_once_with()

    def test_cli_waits_for_window_and_dispatches_once_after_delay(self):
        ui = app.App.__new__(app.App)
        ui.root = Mock()
        ui.worker = None
        ui.window_title = Mock()
        ui.target_mode = Mock()
        ui.target_mode.get.return_value = 'client'
        ui._log = Mock()
        run = Mock()
        ui._quick_task_commands = {'daily': ('一键日常', run)}
        ui._cli_run_request = app._parse_cli_args(['--run=daily', '--run-wait', '8', '--run-delay', '2'])
        with patch.object(app, "ClientWindowController") as controller, \
                patch.object(app.time, "monotonic", side_effect=[0, 1, 2, 3, 4]):
            controller.return_value.connect.side_effect = [RuntimeError(), None, None, None]
            self.assertTrue(ui._schedule_cli_task())
            self.assertFalse(ui._schedule_cli_task())
            ui.root.after_idle.call_args.args[0]()
            for _ in range(3):
                run.assert_not_called()
                ui.root.after.call_args.args[1]()
            run.assert_called_once_with()

    def test_admin_restart_still_skips_automatic_notice_after_ready(self):
        ui = app.App.__new__(app.App)
        ui.root = Mock()
        with patch.object(app.sys, 'argv', ['app.py', '--admin-restarted']), \
                patch.object(app, 'is_running_as_admin', return_value=True), \
                patch.object(app, 'signal_update_ready'):
            ui._on_main_window_ready()
        callbacks = [call.args[1] for call in ui.root.after.call_args_list]
        self.assertNotIn(ui._show_startup_notice_once, callbacks)
