"""Bounded fresh-frame confirmation shared by daily navigation steps."""
from pathlib import Path
import time


class DailyStepChecks:
    def __init__(self, runner, screenshot=None):
        self.runner = runner
        self.screenshot = screenshot or Path(__file__).resolve().parent.parent/'_runtime_screenshot.png'

    def transition(self, label, destination, action=None, *, timeout=15, require_action=False, recovery=None,
                   capture=None, max_actions=3, max_recoveries=3, recovery_delay=1.8, action_delay=1.8):
        capture = capture or self.runner._capture_for_matching
        started = time.monotonic()
        deadline = started + timeout
        frames = attempts = ready = recoveries = 0
        next_click = 0.
        capture_time = recognition_time = action_time = 0.

        def timing():
            return (f'总用时 {time.monotonic()-started:.1f} 秒，截图 {capture_time:.1f} 秒，'
                    f'识别 {recognition_time:.1f} 秒，操作 {action_time:.1f} 秒')

        while time.monotonic() < deadline and not self.runner.stop_event.is_set():
            phase = time.monotonic()
            captured = capture(self.screenshot)
            capture_time += time.monotonic() - phase
            if captured is False:
                ready = 0
                self.runner._sleep_interruptible(.2)
                continue
            if self.runner.stop_event.is_set():
                return False
            frames += 1
            phase = time.monotonic()
            satisfied = (not require_action or attempts > 0) and bool(destination(self.screenshot))
            recognition_time += time.monotonic() - phase
            ready = ready+1 if satisfied else 0
            if ready >= 2:
                self.runner.log(f'    已复核「{label}」（{frames}张截图，操作{attempts}次，{timing()}），继续。')
                return True
            if not satisfied and time.monotonic() >= next_click:
                phase = time.monotonic()
                if action is not None and attempts < max_actions and action(self.screenshot):
                    attempts += 1
                    next_click = time.monotonic() + (action_delay() if callable(action_delay) else action_delay)
                    self.runner.log(f'    「{label}」已操作，等待目标状态复核（第{attempts}次）。')
                elif recovery is not None and recoveries < max_recoveries and recovery(self.screenshot):
                    recoveries += 1
                    next_click = time.monotonic()+recovery_delay
                action_time += time.monotonic() - phase
            self.runner._sleep_interruptible(.2)
        if self.runner.stop_event.is_set():
            return False
        raise RuntimeError(f'「{label}」已复核{frames}张截图、操作{attempts}次，仍未确认目标状态（{timing()}）；未继续后续步骤。')
