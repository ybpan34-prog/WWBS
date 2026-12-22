"""Match the park exit only in its own corner, away from currency controls."""
from pathlib import Path

import numpy as np
from PIL import Image

from image_matcher import TemplateMatcher
from tasks.weekly_board import board_ready


def weekly_exit_match(path):
    if not board_ready(path):
        raise RuntimeError('未确认无遮挡的棋盘，取消退出点击。')
    with Image.open(path) as image:
        width, height = image.size
    matcher = TemplateMatcher(Path(__file__).resolve().parents[1]/'templates/weekly150')
    match = matcher.find_fast(path, 'menu96.png', .89, scale=width/1920,
                             region=(round(width*.925), 0, round(width*.985), round(height*.14)))
    with Image.open(path) as image:
        pixels = np.asarray(image.convert('RGB').crop((match.x, match.y,
                            match.x+match.width, match.y+match.height)), dtype=np.int16)
    gold = (pixels[:, :, 0] > 195) & (pixels[:, :, 1] > 110) & (pixels[:, :, 2] < 175)
    # Resampling thins the orange rim. Require the white star and a saturated
    # orange outline together when the original gold coverage is borderline.
    r, g, b = np.moveaxis(pixels, 2, 0)
    orange = (r > 185) & (g > 95) & (r - b > 65) & (r > g)
    white = pixels.min(axis=2) > 190
    if gold.mean() < .30 and not (match.score >= .93 and orange.mean() >= .24 and white.mean() >= .045):
        raise RuntimeError(f'退出按钮颜色未确认，取消点击（金色 {gold.mean():.1%}，相似度 {match.score:.3f}）。')
    return match
