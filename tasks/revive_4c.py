"""Read the in-battle revival dialog with the same client coordinates used for clicks."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


TEMPLATES = Path(__file__).resolve().parent.parent / "templates" / "4c"


@dataclass(frozen=True)
class ReviveDialog:
    cards: tuple[tuple[int, int], ...]
    selected: tuple[int, int] | None
    confirm: tuple[int, int] | None
    selection_tolerance: int


@lru_cache(maxsize=3)
def _template(name):
    with Image.open(TEMPLATES / f"revive_{name}.png") as image:
        return np.asarray(image.convert("L"))


def _find(gray, name, region, threshold):
    x1, y1, x2, y2 = region
    template = _template(name)
    results = cv2.matchTemplate(gray[y1:y2, x1:x2], template, cv2.TM_CCOEFF_NORMED)
    _, score, _, point = cv2.minMaxLoc(results)
    if score >= threshold:
        return x1 + point[0] + template.shape[1] // 2, y1 + point[1] + template.shape[0] // 2
    return None


def read_revive_dialog(path: Path) -> ReviveDialog | None:
    with Image.open(path) as source:
        width, height = source.size
        expected_height = round(width * 9 / 16)
        extra = height - expected_height
        top = extra if 0 < extra <= expected_height * .055 else 0
        game_height = height - top
        x_scale, y_scale = width / 1920, game_height / 1080
        # A white title area rules out ordinary combat frames before normalization.
        header = source.crop((round(342*x_scale), top + round(184*y_scale),
                              round(580*x_scale), top + round(233*y_scale))).convert("L")
        if (np.asarray(header) > 225).mean() < .60:
            return None
        gray = np.asarray(source.crop((0, top, width, height)).convert("L").resize(
            (1920, 1080), Image.Resampling.BILINEAR))
    if _find(gray, "title", (332, 166, 606, 246), .86) is None:
        return None

    # The item row is centered as the number of medicines changes. Locate the
    # card interiors independently of rarity, inventory count and row length.
    left, upper = 365, 344
    row = gray[upper:540, left:1555]
    mask = cv2.morphologyEx((row < 125).astype("uint8"), cv2.MORPH_CLOSE,
                            np.ones((5, 5), dtype=np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    cards = sorted(((left + x + w//2, upper + y + h//2) for x,y,w,h,area in stats
                    if 108 <= w <= 160 and 108 <= h <= 164 and area >= .60*w*h),
                   reverse=True)
    selected = next((point for point in cards
                     if _find(gray, "selected", (point[0]-29, 351, point[0]+29, 393), .78)), None)
    confirm = _find(gray, "confirm", (1190, 744, 1470, 829), .86)
    # A disabled button may keep the same characters but has a pale/gray fill.
    if confirm is not None and (gray[773:795, 1215:1260] < 58).mean() < .85:
        confirm = None

    def original(point):
        return round(point[0]*x_scale), top + round(point[1]*y_scale)

    return ReviveDialog(tuple(map(original, cards)), original(selected) if selected else None,
                        original(confirm) if confirm else None, max(5, round(15*x_scale)))
