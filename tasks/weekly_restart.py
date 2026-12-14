"""Recognize the actual restart button and the next round's entry page."""
from pathlib import Path

import numpy as np
from PIL import Image

from image_matcher import TemplateMatcher
from tasks.weekly_board import board_ready
from tasks.weekly_clicks import weekly_template_crop, WeeklyTarget, weekly_target_clickable


def _button(path, name, region, threshold=.93):
    matcher = TemplateMatcher(Path(__file__).resolve().parents[1]/'templates/weekly150')
    matcher.accelerate_matching = True
    with Image.open(path) as image:
        width, height = image.size
    box = tuple(round(value*(width if i % 2 == 0 else height)) for i, value in enumerate(region))
    match = matcher.find_fast(path, name, threshold, scale=width/1920, region=box)
    # Match the caption independently; pale button borders alone are ambiguous.
    crops = {'menu99.png': (.27, .32, .73, .74), 'menu4.png': (.43, .25, .66, .75),
             'menu2.png': (.31, .20, .69, .81)}
    with Image.open(matcher.templates_dir/name) as image:
        crop = tuple(round(value*(image.width if i % 2 == 0 else image.height))
                     for i, value in enumerate(crops[name]))
    matcher.find_fast(path, name, .9, scale=width/1920,
                      region=(match.x, match.y, match.x+match.width, match.y+match.height), template_crop=crop)
    return match


def restart_match(path):
    match = _button(path, 'menu99.png', (.20, .78, .47, .97))
    with Image.open(path) as image:
        width, height = image.size
    home = TemplateMatcher(Path(__file__).resolve().parents[1]/'templates/weekly')
    home.find_fast(path, 'return_home.png', .88, scale=width/1920,
                   region=(round(width*.56), round(height*.80), round(width*.79), round(height*.97)))
    return match


def next_day_match(path, threshold=.82):
    """Check the orange caption independently of the changing board behind it."""
    matcher = TemplateMatcher(Path(__file__).resolve().parents[1]/'templates/weekly150')
    matcher.accelerate_matching = True
    name = 'menu3.png'
    crop = weekly_template_crop(name, matcher.templates_dir)
    with Image.open(path) as image:
        width, height = image.size
    match = matcher.find_fast(path, name, threshold, scale=width/1920,
                              region=(round(width*.71), round(height*.69), width, height),
                              template_crop=crop)
    target = WeeklyTarget.read(path, name, match, matcher.templates_dir, crop)
    if not weekly_target_clickable(target, match.score) or not board_ready(path):
        raise RuntimeError('进入下一天按钮被遮挡或棋盘尚未就绪。')
    return match


def round_entry(path):
    try:
        next_day_match(path)
    except RuntimeError:
        pass
    else:
        return 'menu3.png'
    for name, region in (('menu2.png', (.25, .30, .75, .78)),
                         ('menu4.png', (.25, .30, .92, .95))):
        try:
            _button(path, name, region)
            return name
        except RuntimeError:
            pass
    return None


def skip_match(path):
    return _button(path, 'menu4.png', (0., 0., 1., 1.), threshold=.88)


def thumbnail(path):
    with Image.open(path) as image:
        return np.asarray(image.convert('RGB').resize((120, 68)), dtype=np.int16)
