import ctypes
import unittest
from unittest.mock import Mock
import child_session_safety as safety


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.WTSIsChildSessionsEnabled.side_effect = self.state
        self.active = True
        self.api.WTSGetChildSessionId.return_value = False
        ctypes.set_last_error(1168)

    def state(self, ptr):
        ptr._obj.value = int(self.active)
        return True

    def test_present(self):
        self.api.WTSGetChildSessionId.return_value = True
        with self.assertRaises(RuntimeError):
            safety.disable(self.api)
        self.api.WTSEnableChildSessions.assert_not_called()

    def test_unknown(self):
        ctypes.set_last_error(5)
        with self.assertRaises(OSError):
            safety.disable(self.api)
        self.api.WTSEnableChildSessions.assert_not_called()

    def test_disabled(self):
        self.active = False
        safety.disable(self.api)
        self.api.WTSEnableChildSessions.assert_not_called()

    def test_disable(self):
        def change(flag):
            self.active = flag
            return True
        self.api.WTSEnableChildSessions.side_effect = change
        safety.disable(self.api)
        self.api.WTSEnableChildSessions.assert_called_once_with(False)

    def test_verify(self):
        with self.assertRaises(RuntimeError):
            safety.disable(self.api)
