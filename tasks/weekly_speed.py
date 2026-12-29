"""Auto-switch the weekly speed control to MAX when a visible toolbar is below MAX."""
import re
import unicodedata

import numpy as np
from PIL import Image

from image_matcher import MatchResult
from windows_ocr import WindowsOcr


def _speed_words(lines, region):
    left, top, right, bottom = region
    return [word for line in lines for word in line.get('words', [])
            if left <= word['x']+word['width']/2 < right
            and top <= word['y']+word['height']/2 < bottom]


def speed_text(lines, region):
    words = _speed_words(lines, region)
    text = ''.join(str(word.get('text', '')) for word in sorted(words, key=lambda word: word['x']))
    text = unicodedata.normalize('NFKC', text).upper().replace('×', 'X')
    text = re.sub(r'[^A-Z0-9.]', '', text)
    if text == 'MAX':
        return 'MAX'
    match = re.fullmatch(r'X(\d{1,2}(?:\.\d{1,2})?)|(\d{1,2}(?:\.\d{1,2})?)X|(\d{1,2}\.\d{1,2})', text)
    if match:
        number = float(next(group for group in match.groups() if group is not None))
        if 0 < number <= 99:
            return f'×{number:g}'
    return None


def _speed_button_center(lines, region, anchor, scale):
    words = _speed_words(lines, region)
    if words:
        xs = [float(w['x']) for w in words]
        ys = [float(w['y']) for w in words]
        ws = [float(w['width']) for w in words]
        hs = [float(w['height']) for w in words]
        cx = round((min(xs) + max(x + w for x, w in zip(xs, ws))) / 2)
        cy = round((min(ys) + max(y + h for y, h in zip(ys, hs))) / 2)
        return cx, cy
    return round(anchor.x + 435 * scale), round(anchor.y + 13 * scale)


class WeeklySpeedReminder:
    MAX_SWITCH_CLICKS = 5

    def __init__(self, *, ocr_factory=WindowsOcr):
        self.ocr_factory = ocr_factory
        self.finished = False
        self.previous = None

    @staticmethod
    def _is_max_template(screenshot, vision, scale, region) -> bool:
        try:
            vision.matcher.find_fast(screenshot, 'weekly/speed_max.png', .9, scale,
                                     region=region, max_width=600)
            return True
        except (OSError, RuntimeError):
            pass
        try:
            with Image.open(screenshot) as im:
                s1080 = im.width / 1920
            vision.matcher.find_fast(screenshot, 'weekly/speed_max_1080.png', .82, s1080,
                                     region=region, max_width=1920)
            return True
        except (OSError, RuntimeError):
            return False

    def observe(self, screenshot, vision, runner):
        if self.finished or runner.stop_event.is_set():
            return
        anchor = getattr(vision, '_day_anchor', None)
        if not isinstance(anchor, MatchResult):
            return  # Hidden toolbar / loading is not proof of a wrong speed.
        scale = anchor.width/52
        with Image.open(screenshot) as image:
            region = (max(0, round(anchor.x+375*scale)), max(0, round(anchor.y-15*scale)),
                      min(image.width, round(anchor.x+535*scale)), min(image.height, round(anchor.y+45*scale)))
            if region[2]-region[0] < 30*scale or region[3] <= region[1]:
                return
            pixels = np.asarray(image.crop(region).convert('L').resize((96, 32)), dtype=np.int16)
        if self._is_max_template(screenshot, vision, scale, region):
            self.finished = True
            return
        previous = self.previous
        self.previous = (region, pixels)
        if previous is None or previous[0] != region or float(np.abs(pixels-previous[1]).mean()) > 8:
            return
        # Use optional local OCR only once, after two fresh stable toolbar views.
        # No new OCR dependency is imposed on the rest of the weekly task.
        worker = None
        lines = []
        try:
            worker = self.ocr_factory()
            lines = worker.recognize(screenshot, cancelled=runner.stop_event.is_set, timeout=2.5)
            speed = speed_text(lines, region)
            if runner.stop_event.is_set() or speed == 'MAX':
                self.finished = True
                return True
            if speed and not getattr(runner, 'dry_run', False):
                cx, cy = _speed_button_center(lines, region, anchor, scale)
                runner.log(f'    检测到周常当前倍速为 {speed}（非 MAX），自动点击 ({cx}, {cy}) 切换至 MAX。')
                latest_speed = speed
                for click_index in range(1, self.MAX_SWITCH_CLICKS + 1):
                    if runner.stop_event.is_set():
                        return True
                    runner.controller.tap(cx, cy)
                    if callable(getattr(runner, '_sleep_interruptible', None)):
                        runner._sleep_interruptible(0.35)
                    else:
                        runner.stop_event.wait(0.35)
                    if runner.stop_event.is_set():
                        return True
                    if callable(getattr(runner, '_capture_for_matching', None)):
                        runner._capture_for_matching(screenshot)
                    if self._is_max_template(screenshot, vision, scale, region):
                        runner.log(f'    已自动将周常倍速切换为 MAX（共点击 {click_index} 次）。')
                        self.finished = True
                        return True
                    try:
                        next_lines = worker.recognize(screenshot, cancelled=runner.stop_event.is_set, timeout=2.5)
                        latest_speed = speed_text(next_lines, region) or latest_speed
                    except InterruptedError:
                        return True
                    except (OSError, RuntimeError, ValueError):
                        pass
                    if latest_speed == 'MAX':
                        runner.log(f'    已自动将周常倍速切换为 MAX（共点击 {click_index} 次）。')
                        self.finished = True
                        return True
                self.finished = True
                message = f'已尝试自动点击切换周常倍速（当前仍为 {latest_speed}），尚未确认达到 MAX，请手动检查右上角倍速。'
                runner.log('    倍速提醒：'+message)
                runner.warning(message)
                return True
        except InterruptedError:
            return
        except (OSError, RuntimeError, ValueError):
            speed = None
        finally:
            if worker is not None:
                worker.close()
        self.finished = True
        if runner.stop_event.is_set() or speed == 'MAX':
            return True
        if speed:
            message = f'周常当前倍速为{speed}，尚未设为MAX（预演模式未自动点击）。'
        else:
            message = '暂时无法确认周常倍速，请手动检查右上角是否为MAX。'
        runner.log('    倍速提醒：'+message)
        runner.warning(message)
        return True  # OCR may have outlasted a transition: refresh before input.


def ensure_board_speed_max(screenshot, runner, *, max_clicks: int = 5) -> bool:
    """Detect non-MAX orange speed pill on the weekly park board and click until MAX."""
    from pathlib import Path
    import tempfile
    from image_matcher import TemplateMatcher

    path = Path(screenshot)
    if not path.is_file() or runner.stop_event.is_set():
        return False
    templates_root = Path(__file__).resolve().parent.parent / 'templates'
    matcher = TemplateMatcher(templates_root)
    ocr_worker = [None]

    def _pill_ocr_is_max(img_path: Path, region: tuple[int, int, int, int]) -> bool:
        try:
            with Image.open(img_path) as im:
                crop = im.crop(region)
                up = crop.resize((crop.width * 2, crop.height * 2), Image.Resampling.LANCZOS)
            with tempfile.TemporaryDirectory(prefix='wwbs-speed-') as tmp:
                out = Path(tmp) / 'pill.png'
                up.save(out)
                if ocr_worker[0] is None:
                    ocr_worker[0] = WindowsOcr()
                lines = ocr_worker[0].recognize(out, cancelled=runner.stop_event.is_set, timeout=2.0)
            txt = ''.join(str(wd.get('text', '')) for line in lines for wd in line.get('words', []))
            return 'MAX' in unicodedata.normalize('NFKC', txt).upper()
        except Exception:
            return False

    def inspect_pill(img_path: Path):
        with Image.open(img_path) as im:
            w, h = im.size
            titlebar = max(0, h - round(w * 9 / 16))
            ch = max(1, h - titlebar)
            region = (round(w * 0.62), titlebar + round(ch * 0.03),
                      round(w * 0.72), titlebar + round(ch * 0.11))
            crop = np.asarray(im.crop(region).convert('RGB'), dtype=np.int16)
        orange = (crop[:, :, 0] > 205) & (crop[:, :, 1] > 120) & (crop[:, :, 1] < 200) & (crop[:, :, 2] < 105)
        ratio = float(orange.mean())
        if ratio < 0.12:
            return False, False, None, 0.0
        ys, xs = np.where(orange)
        center = (region[0] + int(xs.mean()), region[1] + int(ys.mean()))
        scale = w / 1920.0
        best_score = 0.0
        for sc in (scale, scale * 0.96, scale * 1.04):
            for tcrop in (None, (10, 6, 106, 30)):
                try:
                    m = matcher.find_fast(img_path, 'weekly/speed_max_1080.png', 0.72, sc,
                                          region=region, template_crop=tcrop, max_width=1920)
                    return True, True, center, m.score
                except (OSError, RuntimeError) as exc:
                    msg = str(exc)
                    if '最高相似度' in msg:
                        try:
                            val = float(msg.split('最高相似度', 1)[1].split('，', 1)[0].strip())
                            if val > best_score:
                                best_score = val
                        except ValueError:
                            pass
                    continue
        if _pill_ocr_is_max(img_path, region):
            return True, True, center, max(best_score, 0.99)
        return True, False, center, best_score

    try:
        visible, is_max, center, score = inspect_pill(path)
        if not visible:
            return False
        if is_max:
            return True
        runner.log(f'    检测到周常倍速不为 MAX（相似度 {score:.2f}），自动点击 ({center[0]}, {center[1]}) 切换至 MAX。')
        for click_index in range(1, max_clicks + 1):
            if runner.stop_event.is_set():
                return False
            tap_x, tap_y = center
            if callable(getattr(runner.controller, 'screenshot_to_client', None)):
                tap_x, tap_y = runner.controller.screenshot_to_client(tap_x, tap_y)
            runner.controller.tap(tap_x, tap_y)
            if hasattr(runner.controller, 'move_mouse_relative'):
                try:
                    runner.controller.move_mouse_relative(0, 140)
                except Exception:
                    pass
            if callable(getattr(runner, '_sleep_interruptible', None)):
                runner._sleep_interruptible(0.50)
            else:
                runner.stop_event.wait(0.50)
            if runner.stop_event.is_set():
                return False
            capture = getattr(runner, '_capture_for_matching', None)
            if callable(capture):
                capture(path)
            elif hasattr(runner, 'controller') and callable(getattr(runner.controller, 'screencap', None)):
                runner.controller.screencap(path)
            visible, is_max, next_center, score = inspect_pill(path)
            if is_max:
                runner.log(f'    已自动将周常倍速切换为 MAX（共点击 {click_index} 次，相似度 {score:.2f}）。')
                return True
            if next_center is not None:
                center = next_center
        runner.log(f'    已尝试点击周常倍速按钮 {max_clicks} 次（最终相似度 {score:.2f}），将继续执行周常。')
        return True
    finally:
        if ocr_worker[0] is not None and hasattr(ocr_worker[0], 'close'):
            ocr_worker[0].close()
