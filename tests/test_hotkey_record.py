import json
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace
from pathlib import Path
import app

class Recorder(unittest.TestCase):
    def setUp(self):
        u=self.u=app.App.__new__(app.App)
        u.root=tk.Tcl()
        u._task_hotkey_labels=app.HOTKEY_DEFAULTS
        u._task_hotkey_bindings=tuple(map(app.parse_task_hotkey,app.HOTKEY_DEFAULTS))
        u._task_hotkey_fields=[tk.StringVar(u.root,value=s) for s in app.HOTKEY_DEFAULTS]
        u._task_hotkey_choices={'Daily':'daily'}
        u._task_hotkey_selection=Mock()
        u._task_hotkey_selection.get.return_value='Daily'
        u._log=Mock()
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'settings.json'
        self.addCleanup(patch.stopall)
        patch.object(app,'APP_SETTINGS_CONFIG',self.path).start()
        self.error=patch.object(app.messagebox,'showerror').start()
        self.api=patch.object(app.ctypes.windll,'user32').start()
        self.api.GetKeyState.return_value=0
        self.event=SimpleNamespace(widget=Mock(),keycode=119)
        u._record_hotkey(self.event.widget,0)

    def send(self):
        self.u._capture_hotkey(self.event)
        self.u._release_hotkey(self.event)

    def test_function(self):
        self.assertFalse(self.u._stop_hotkey_is_down())
        self.send()
        self.assertEqual(json.loads(self.path.read_text())['task_hotkeys'][0],'F8')

    def test_combo(self):
        self.api.GetKeyState.side_effect=lambda vk: 32768 if vk in (16,17) else 0
        self.event.keycode=70
        self.send()
        self.assertEqual(self.u._task_hotkey_labels[0],'Ctrl + Shift + F')

    def test_cancel(self):
        self.event.keycode=27
        self.send()
        self.assertFalse(self.path.exists())
        self.assertEqual(self.u._task_hotkey_fields[0].get(),app.HOTKEY_DEFAULTS[0])

    def test_conflict(self):
        self.api.RegisterHotKey.return_value=0
        self.send()
        self.error.assert_called_once()
        self.assertFalse(self.path.exists())

    def test_duplicate(self):
        self.api.GetKeyState.side_effect=lambda vk: 32768 if vk in (17,18) else 0
        self.event.keycode=84
        self.send()
        self.error.assert_called_once()
        self.assertFalse(self.path.exists())
