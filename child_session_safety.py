"""Only disable child sessions on explicit request. Never log off an existing session."""
import ctypes


def check_state(api):
    enabled = ctypes.c_int()
    if not api.WTSIsChildSessionsEnabled(ctypes.byref(enabled)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not enabled.value:
        return False
    session = ctypes.c_uint32()
    if api.WTSGetChildSessionId(ctypes.byref(session)):
        raise RuntimeError("仍有分身会话，请先保存工作并在分身内注销。仅关闭窗口会保留会话。本次未更改设置。")
    error = ctypes.get_last_error()
    if error != 1168:  # ERROR_NOT_FOUND
        raise ctypes.WinError(error)
    return True


def disable(api):
    if not check_state(api):
        return
    if not api.WTSEnableChildSessions(False):
        raise ctypes.WinError(ctypes.get_last_error())
    if check_state(api):
        raise RuntimeError("未能确认 Windows 子会话已关闭。")
