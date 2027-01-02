"""Visual recognition for Wuthering Waves 「方块对决·命运博弈」 (Farkle dice duel)."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np


TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "dice_duel"

# Canonical 1920x1080 UI coordinates
ROLL_BTN = (1560, 895)
REROLL_BTN = (1355, 895)
BANK_BTN = (1560, 895)
NEXT_BTN = (1455, 808)
CONFIRM_BTN = (960, 985)
SPEED_BTN = (1565, 62)

DIE_CLICK_Y = 500
DIAMOND_Y = 586
DIAMOND_CENTER_X = 959.5
DIAMOND_STEP_X = 101.8


@dataclass(frozen=True)
class DieReading:
    index: int
    value: int
    confidence: float
    click_x: int
    click_y: int
    selected: bool = False
    blocked: bool = False


@dataclass(frozen=True)
class BoardObservation:
    state: str  # "tutorial_spotlight", "select_dice", "roll_ready", "victory_next", "confirm_popup", "waiting"
    dice: tuple[DieReading, ...] = ()
    scores: dict[str, float] | None = None
    width: int = 1920
    height: int = 1080
    spotlight_point: tuple[int, int] | None = None


def _imread_unicode(path: str | Path, flags: int = cv2.IMREAD_COLOR) -> np.ndarray | None:
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, flags)


@lru_cache(maxsize=1)
def _load_templates() -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for d in range(1, 7):
        p = TEMPLATES_DIR / f"digit_{d}.png"
        if p.exists():
            im = _imread_unicode(p, cv2.IMREAD_GRAYSCALE)
            if im is not None:
                out[f"digit_{d}"] = im.astype(np.float32)
    for name in (
        "header_select",
        "btn_roll",
        "btn_reroll",
        "btn_bank",
        "btn_next",
        "btn_confirm",
        "waypoint_dice",
        "waypoint_layer_badge",
        "exosuit_ctrl",
        "exosuit_dismount_t",
        "minimap_dice",
    ):
        p = TEMPLATES_DIR / f"{name}.png"
        if p.exists():
            im = _imread_unicode(p, cv2.IMREAD_COLOR)
            if im is not None:
                out[name] = im
    for name in (
        "overhead_level_hex",
        "overhead_level_hex_silver",
    ):
        p = TEMPLATES_DIR / f"{name}.png"
        if p.exists():
            im = _imread_unicode(p, cv2.IMREAD_GRAYSCALE)
            if im is not None:
                out[name] = im
    return out


def _normalize_frame(frame_or_path: np.ndarray | str | Path) -> tuple[np.ndarray, int, int]:
    if isinstance(frame_or_path, (str, Path)):
        img = _imread_unicode(frame_or_path, cv2.IMREAD_COLOR)
        if img is None:
            raise FileNotFoundError(f"Cannot read screenshot: {frame_or_path}")
    else:
        img = frame_or_path
    h, w = img.shape[:2]
    if (w, h) != (1920, 1080):
        img = cv2.resize(img, (1920, 1080), interpolation=cv2.INTER_AREA)
    return img, w, h


def find_tutorial_spotlight(img: np.ndarray) -> tuple[int, int] | None:
    """Detect a guided tutorial white tooltip + gold highlight frame; return center (x, y) to click."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    # Tutorial spotlights always dim the rest of the screen; skip bright non-dimmed UI screens
    if float(hsv[:120, 600:1320, 2].mean()) > 95.0:
        return None
    white = ((hsv[:, :, 1] < 22) & (hsv[:, :, 2] > 235)).astype(np.uint8) * 255
    num, _, stats, _ = cv2.connectedComponentsWithStats(white)
    has_tooltip = False
    for i in range(1, num):
        x, y, w, h, area = stats[i]
        # Ignore top-left equipment tabs (x < 360, y < 190) and bottom buttons (y >= 920)
        if x < 360 and y < 190:
            continue
        if w >= 200 and 32 <= h <= 130 and area / (w * h + 1) > 0.65 and y < 920:
            has_tooltip = True
            break
    if not has_tooltip:
        return None
    gold = (
        (hsv[:, :, 0] >= 16)
        & (hsv[:, :, 0] <= 32)
        & (hsv[:, :, 1] > 110)
        & (hsv[:, :, 2] > 190)
    ).astype(np.uint8) * 255
    contours, _ = cv2.findContours(gold, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best: tuple[int, int] | None = None
    best_area = 0
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        if w >= 80 and h >= 80 and w * h > best_area:
            # Verify the top horizontal edge of the bounding rect actually has gold pixels (axis-aligned frame)
            top_edge = float((gold[y : y + 8, x : x + w] > 0).mean())
            if top_edge < 0.25:
                continue
            best_area = w * h
            best = (x + w // 2, y + h // 2)
    return best


def _match_roi(img: np.ndarray, tmpl: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> float:
    roi = img[y1:y2, x1:x2]
    if roi.shape[0] < tmpl.shape[0] or roi.shape[1] < tmpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(roi, tmpl, cv2.TM_CCOEFF_NORMED)
    return float(res.max())


def diamond_xs(n: int) -> list[int]:
    return [int(round(DIAMOND_CENTER_X + (i - (n - 1) / 2.0) * DIAMOND_STEP_X)) for i in range(n)]


def _is_diamond_present(hsv: np.ndarray, cx: int) -> bool:
    """Check whether a dark-interior diamond with bright digit/outline exists near (cx, DIAMOND_Y)."""
    patch = hsv[DIAMOND_Y - 18 : DIAMOND_Y + 32, cx - 18 : cx + 18]
    if patch.size == 0:
        return False
    # True dice diamonds always have a very dark center (V <= 62, even with red/gold glow borders)
    min_center_v = min(
        float(hsv[yy - 8 : yy + 8, cx - 8 : cx + 8, 2].mean())
        for yy in range(DIAMOND_Y - 8, DIAMOND_Y + 28, 3)
    )
    bright_ratio = float((patch[:, :, 2] > 140).mean())
    return min_center_v <= 62.0 and bright_ratio >= 0.04


def _is_die_selected(hsv: np.ndarray, cx: int) -> bool:
    """Selected valid dice show a mint-green border on their diamond (y=582..618).

    Sampling strictly around the diamond avoids false positives from green/emerald die bodies
    (whose lower edge extends down to y~548).
    """
    patch = hsv[582:618, cx - 22 : cx + 22]
    if patch.size == 0:
        return False
    green = (patch[:, :, 0] >= 55) & (patch[:, :, 0] <= 95) & (patch[:, :, 1] > 70) & (patch[:, :, 2] > 80)
    return float(green.mean()) >= 0.05


def _is_die_blocked(hsv: np.ndarray, cx: int) -> bool:
    """Invalid-selection dice show a bright crimson diamond border at y=582..618 (ignores purple special-die auras above)."""
    patch = hsv[582:618, cx - 22 : cx + 22]
    if patch.size == 0:
        return False
    red = ((patch[:, :, 0] <= 8) | (patch[:, :, 0] >= 172)) & (patch[:, :, 1] > 120) & (patch[:, :, 2] > 150)
    return float(red.mean()) >= 0.08


def _classify_digit(gray: np.ndarray, cx: int, templates: dict[str, np.ndarray]) -> tuple[int, float]:
    # Wide vertical window accommodates both dark-table (y=586) and wooden-table (y=600) boards
    roi = gray[DIAMOND_Y - 22 : DIAMOND_Y + 34, cx - 18 : cx + 18].astype(np.float32)
    best_d = 0
    best_s = -1.0
    for d in range(1, 7):
        tmpl = templates.get(f"digit_{d}")
        if tmpl is None:
            continue
        res = cv2.matchTemplate(roi, tmpl, cv2.TM_CCOEFF_NORMED)
        s = float(res.max())
        if s > best_s:
            best_s = s
            best_d = d
    return best_d, best_s


def read_dice(img: np.ndarray) -> tuple[DieReading, ...]:
    """Detect count (1..6) and values of currently displayed dice on the 1920x1080 board."""
    templates = _load_templates()
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

    best_n = 0
    best_readings: list[DieReading] = []
    best_quality = -1.0

    for n in range(8, 0, -1):
        xs = diamond_xs(n)
        present = [_is_diamond_present(hsv, cx) for cx in xs]
        if not all(present):
            continue
        # Ensure flanking slots (if n <= 6) do NOT also have real dice diamonds (avoids subset match e.g. n=5 inside n=7
        # while ignoring decorative gold trim on black-gold boss boards that may trigger _is_diamond_present without a digit)
        flank_left = int(round(xs[0] - DIAMOND_STEP_X))
        flank_right = int(round(xs[-1] + DIAMOND_STEP_X))
        if n <= 6 and (
            (_is_diamond_present(hsv, flank_left) and _classify_digit(gray, flank_left, templates)[1] >= 0.72)
            or (_is_diamond_present(hsv, flank_right) and _classify_digit(gray, flank_right, templates)[1] >= 0.72)
        ):
            continue

        readings: list[DieReading] = []
        min_conf = 1.0
        sum_conf = 0.0
        for idx, cx in enumerate(xs):
            val, conf = _classify_digit(gray, cx, templates)
            min_conf = min(min_conf, conf)
            sum_conf += conf
            readings.append(
                DieReading(
                    index=idx,
                    value=val,
                    confidence=round(conf, 4),
                    click_x=cx,
                    click_y=DIE_CLICK_Y,
                    selected=_is_die_selected(hsv, cx),
                    blocked=_is_die_blocked(hsv, cx),
                )
            )
        avg_conf = sum_conf / n
        # Dice are always sorted ascending left-to-right!
        is_sorted = all(readings[i].value <= readings[i + 1].value for i in range(n - 1))
        quality = avg_conf + (0.05 if is_sorted else -0.20)
        if min_conf >= 0.72 and quality > best_quality:
            best_quality = quality
            best_n = n
            best_readings = readings

    return tuple(best_readings) if best_n > 0 else ()


def observe_board(frame_or_path: np.ndarray | str | Path) -> BoardObservation:
    """Classify current screen state and read dice if on the selection phase."""
    img, orig_w, orig_h = _normalize_frame(frame_or_path)
    templates = _load_templates()

    scores: dict[str, float] = {}
    if "btn_confirm" in templates:
        scores["confirm"] = round(_match_roi(img, templates["btn_confirm"], 780, 930, 1140, 1040), 4)
    if "btn_next" in templates:
        scores["next"] = round(_match_roi(img, templates["btn_next"], 1250, 750, 1650, 865), 4)
    if "btn_roll" in templates:
        scores["roll"] = round(_match_roi(img, templates["btn_roll"], 1460, 800, 1660, 995), 4)
    if "btn_reroll" in templates:
        scores["reroll"] = round(_match_roi(img, templates["btn_reroll"], 1260, 800, 1455, 995), 4)
    if "btn_bank" in templates:
        scores["bank"] = round(_match_roi(img, templates["btn_bank"], 1460, 800, 1660, 995), 4)
    if "header_select" in templates:
        scores["header_select"] = round(_match_roi(img, templates["header_select"], 760, 195, 1160, 295), 4)

    if scores.get("confirm", 0.0) >= 0.80:
        return BoardObservation("confirm_popup", (), scores, orig_w, orig_h)
    spotlight = find_tutorial_spotlight(img)
    if spotlight is not None:
        return BoardObservation("tutorial_spotlight", (), scores, orig_w, orig_h, spotlight_point=spotlight)
    if scores.get("next", 0.0) >= 0.80:
        return BoardObservation("victory_next", (), scores, orig_w, orig_h)

    # Selection phase: header_select or reroll+bank visible (wooden boards change header background)
    if scores.get("header_select", 0.0) >= 0.72 or (
        scores.get("reroll", 0.0) >= 0.68 and scores.get("bank", 0.0) >= 0.68
    ):
        dice = read_dice(img)
        if dice:
            return BoardObservation("select_dice", dice, scores, orig_w, orig_h)

    if scores.get("roll", 0.0) >= 0.68 and scores.get("roll", 0.0) > scores.get("bank", 0.0) + 0.15:
        return BoardObservation("roll_ready", (), scores, orig_w, orig_h)

    return BoardObservation("waiting", (), scores, orig_w, orig_h)


def scale_point(pt: tuple[int, int], width: int, height: int) -> tuple[int, int]:
    if (width, height) == (1920, 1080):
        return pt
    return (int(round(pt[0] * width / 1920.0)), int(round(pt[1] * height / 1080.0)))


@dataclass(frozen=True)
class EquipSlot:
    row: int
    col: int
    equipped: bool
    rarity: int  # 5=gold, 4=purple, 3=blue, 2=green, 1=common/grey
    center: tuple[int, int]
    minus_point: tuple[int, int]


def scan_equip_grid(frame_or_path: np.ndarray | str | Path) -> list[EquipSlot]:
    """Scan the 4x4 inventory grid in 「装备调整 -> 编辑」 (dice or collectibles, 1920x1080 coords)."""
    img, _, _ = _normalize_frame(frame_or_path)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    slots: list[EquipSlot] = []
    for r in range(4):
        for c in range(4):
            cx = 158 + c * 130
            cy = 301 + r * 164
            if cy + 94 >= 1080:
                continue
            v_mean = float(hsv[cy - 40 : cy + 25, cx - 40 : cx + 40, 2].mean())
            if v_mean < 40.0:
                continue
            # Strictly inspect THIS card's top-right [-] button (never bleed into row r+1's top border!)
            mx, my = cx + 46, cy - 65
            minus_roi = hsv[my - 12 : my + 12, mx - 12 : mx + 12]
            minus_white = float(((minus_roi[:, :, 1] < 38) & (minus_roi[:, :, 2] > 205)).mean())
            # Secondary check strictly inside THIS card's left vertical gold border (never touches row r+1)
            left_edge = hsv[cy - 45 : cy + 45, cx - 64 : cx - 54]
            gold_edge = float(
                ((left_edge[:, :, 0] >= 15) & (left_edge[:, :, 0] <= 36) & (left_edge[:, :, 1] > 55) & (left_edge[:, :, 2] > 140)).mean()
            )
            equipped = (minus_white >= 0.06) or (gold_edge >= 0.12)

            # Skip disabled/locked slots carrying the top-left red prohibition badge (⊘, e.g. 1-legendary cap)
            if not equipped:
                tl_roi = hsv[cy - 78 : cy - 50, cx - 62 : cx - 34]
                tl_red = float(
                    (((tl_roi[:, :, 0] <= 12) | (tl_roi[:, :, 0] >= 165)) & (tl_roi[:, :, 1] > 70) & (tl_roi[:, :, 2] > 120)).mean()
                )
                if tl_red >= 0.04:
                    continue

            # Tight 9px slice strictly on the rarity glow bar above the name label (never touches die body)
            bar = hsv[cy + 34 : cy + 43, cx - 46 : cx + 46]
            # 5-star gold/crimson (e.g. 暗金方块), 4-star purple (深空/黑曜方块), 3-star blue, 2-star green, 1-star common
            red_gold = float((((bar[:, :, 0] <= 24) | (bar[:, :, 0] >= 165)) & (bar[:, :, 1] > 85) & (bar[:, :, 2] > 95)).mean())
            purple = float(((bar[:, :, 0] >= 125) & (bar[:, :, 0] <= 164) & (bar[:, :, 1] > 55) & (bar[:, :, 2] > 80)).mean())
            blue = float(((bar[:, :, 0] >= 90) & (bar[:, :, 0] <= 124) & (bar[:, :, 1] > 60) & (bar[:, :, 2] > 70)).mean())
            green = float(((bar[:, :, 0] >= 40) & (bar[:, :, 0] <= 89) & (bar[:, :, 1] > 55) & (bar[:, :, 2] > 70)).mean())
            if red_gold >= 0.20:
                rarity = 5
            elif purple >= 0.20:
                rarity = 4
            elif blue >= 0.18:
                rarity = 3
            elif green >= 0.18:
                rarity = 2
            else:
                rarity = 1

            slots.append(
                EquipSlot(
                    row=r,
                    col=c,
                    equipped=equipped,
                    rarity=rarity,
                    center=(cx, cy),
                    minus_point=(mx, my),
                )
            )
    return slots


def plan_best_dice_swaps(
    slots: list[EquipSlot],
    target_count: int = 6,
    *,
    max_legendary: int | None = 1,
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Return (unequip_minus_points, equip_center_points) to equip the highest-rarity items.

    When `max_legendary` is set (default 1 for dice), refuses to select more than that many
    rarity-5 items so the planner respects the game's 1-legendary-die limit.
    Pass `max_legendary=None` for collectibles where multiple high-rarity curios are allowed.
    """
    if not slots:
        return [], []
    effective_target = min(target_count, len(slots))
    # Prefer higher rarity; keep already-equipped items on ties to minimize clicks.
    ranked = sorted(slots, key=lambda s: (s.rarity, 1 if s.equipped else 0, -s.row, -s.col), reverse=True)
    desired: set[tuple[int, int]] = set()
    legendary_chosen = 0
    for s in ranked:
        if len(desired) >= effective_target:
            break
        if max_legendary is not None and s.rarity >= 5 and legendary_chosen >= max_legendary:
            continue
        desired.add((s.row, s.col))
        if s.rarity >= 5:
            legendary_chosen += 1
    unequip_pts = [s.minus_point for s in slots if s.equipped and (s.row, s.col) not in desired]
    equip_pts = [s.center for s in ranked if (s.row, s.col) in desired and not s.equipped]
    return unequip_pts, equip_pts


@dataclass(frozen=True)
class MarkerDetection:
    x: int
    y: int
    score: float
    edge: bool = False
    diff_layer: bool = False


@lru_cache(maxsize=1)
def _build_chevron_kernel() -> np.ndarray:
    """Procedurally generate a 15x15 rightward-pointing outward chevron template."""
    size = 15
    img = np.zeros((size, size), dtype=np.float32)
    pts = np.array([[4, 2], [11, 7], [4, 12]], dtype=np.int32)
    cv2.polylines(img, [pts], isClosed=False, color=255.0, thickness=2, lineType=cv2.LINE_AA)
    return cv2.GaussianBlur(img, (3, 3), 0.7)


def _edge_chevron_score(gray: np.ndarray, wx: int, wy: int) -> float:
    """Score an outward-pointing HUD-edge arrow radially beyond `(wx, wy)` in 1920x1080 coords."""
    dx = wx - 960.0
    dy = wy - 540.0
    if dx == 0.0 and dy == 0.0:
        return 0.0
    # Wuthering Waves clamps off-screen tracked markers along a smooth ellipse around the reticle
    # (slightly elevated above screen center during ground movement and wider near side HUDs).
    e_center = abs((dx / 555.0) ** 2 + (dy / 306.0) ** 2 - 1.0)
    e_high = abs((dx / 584.0) ** 2 + ((wy - 492.0) / 354.0) ** 2 - 1.0)
    e_wide = abs((dx / 668.0) ** 2 + ((wy - 492.0) / 354.0) ** 2 - 1.0)
    if e_wide >= 0.085 and min(e_center, e_high) > 0.145:
        return 0.0
    theta = float(np.arctan2(dy, dx))
    cx = wx + 34.5 * float(np.cos(theta))
    cy = wy + 34.5 * float(np.sin(theta))
    mat = cv2.getRotationMatrix2D((cx, cy), float(np.degrees(theta)), 1.0)
    mat[:, 2] += (10.0 - cx, 10.0 - cy)
    tile = cv2.warpAffine(gray, mat, (21, 21), flags=cv2.INTER_LINEAR, borderValue=0)
    if tile.size == 0 or float(tile.max()) < 165.0 or float(tile.std()) < 10.0:
        return 0.0
    res = cv2.matchTemplate(tile.astype(np.float32), _build_chevron_kernel(), cv2.TM_CCOEFF_NORMED)
    return max(0.0, float(res.max()))


def _distance_suffix_score(gray: np.ndarray, wx: int, wy: int) -> float:
    """Detect whether bright crisp distance text ('XX米') renders beneath the marker icon."""
    x1, x2 = max(0, wx - 26), min(1920, wx + 44)
    y1, y2 = max(0, wy + 16), min(1080, wy + 48)
    patch = gray[y1:y2, x1:x2]
    if patch.size == 0 or patch.shape[0] < 14 or patch.shape[1] < 24:
        return 0.0
    bright = (patch >= 185).astype(np.float32)
    bright_ratio = float(bright.mean())
    if bright_ratio < 0.03 or bright_ratio > 0.65:
        return 0.0
    # Crisp text exhibits high horizontal edge contrast compared to smooth sky or stone.
    grad_x = np.abs(np.diff(patch.astype(np.float32), axis=1))
    stroke_score = float(np.clip(grad_x.mean() / 42.0, 0.0, 1.0))
    return round(0.55 * stroke_score + 0.45 * min(1.0, bright_ratio / 0.14), 4)


def locate_dice_marker(
    frame_or_path: np.ndarray | str | Path,
    *,
    threshold: float = 0.62,
    require_cue: bool = True,
) -> MarkerDetection | None:
    """Detect the tracked dice marker with dimmed-frame gating and HUD-edge arrow classification.

    Uses grayscale template matching on WWBS's own `waypoint_dice.png`, rejects dimmed UI/dialog
    frames, and distinguishes in-view markers (distance label below) from clamped edge arrows
    (radially outward chevron along the HUD clamp ellipse).
    """
    img, _, _ = _normalize_frame(frame_or_path)
    tmpl = _load_templates().get("waypoint_dice")
    if tmpl is None:
        return None
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    tmpl_gray = cv2.cvtColor(tmpl, cv2.COLOR_BGR2GRAY)
    # Exclude minimap, right party bar, and bottom action bar.
    x1, y1, x2, y2 = 160, 84, 1760, 948
    roi = gray[y1:y2, x1:x2]
    if roi.shape[0] < tmpl_gray.shape[0] or roi.shape[1] < tmpl_gray.shape[1]:
        return None
    res = cv2.matchTemplate(roi, tmpl_gray, cv2.TM_CCOEFF_NORMED)
    _, glyph, _, loc = cv2.minMaxLoc(res)
    glyph_f = float(glyph)
    if glyph_f < threshold:
        return None
    wx = x1 + loc[0] + tmpl_gray.shape[1] // 2
    wy = y1 + loc[1] + tmpl_gray.shape[0] // 2
    # Reject dimmed tutorial/loading/modal frames or flat washed-out glare.
    face = gray[max(0, wy - 12) : min(1080, wy + 13), max(0, wx - 12) : min(1920, wx + 13)]
    if face.size == 0 or float(face.std()) < 26.0 or not (95.0 <= float(face.mean()) <= 225.0):
        return None
    metre_cue = _distance_suffix_score(gray, wx, wy)
    arrow_cue = _edge_chevron_score(gray, wx, wy)
    is_edge = arrow_cue >= 0.56 and arrow_cue > metre_cue
    if require_cue and not is_edge and metre_cue < 0.45 and glyph_f < 0.78:
        return None
    diff_layer = is_waypoint_different_layer(img, (wx, wy))
    combined = min(1.0, 0.72 * glyph_f + 0.28 * max(metre_cue, arrow_cue))
    return MarkerDetection(x=wx, y=wy, score=round(combined, 4), edge=is_edge, diff_layer=diff_layer)


def parse_world_coords(text: str) -> tuple[int, int, int] | None:
    """Parse bottom-left world coordinates '(x, y, z)' from HUD OCR text."""
    import re as _re

    if not text:
        return None
    m = _re.search(r"(-?\d{3,6})\s*[,，]\s*(-?\d{3,6})\s*[,，]\s*(-?\d{1,4})", text)
    if not m:
        return None
    try:
        return int(m.group(1)), int(m.group(2)), int(m.group(3))
    except ValueError:
        return None


def _white_silhouette_score(patch_bgr: np.ndarray, tmpl_bgr: np.ndarray, threshold: int) -> float:
    """Compare white icon silhouettes invariant to translucent background color (sand/sky/rock)."""
    if patch_bgr.size == 0 or tmpl_bgr.size == 0:
        return 0.0
    p_mask = (patch_bgr.min(axis=2) >= threshold).astype(np.float32)
    t_mask = (tmpl_bgr.min(axis=2) >= 200).astype(np.float32)
    if float(t_mask.mean()) < 0.03:
        return 0.0
    res = cv2.matchTemplate(p_mask, t_mask, cv2.TM_CCOEFF_NORMED)
    val = float(res.max())
    return 0.0 if np.isnan(val) else val


def exosuit_hud_mode(frame_or_path: np.ndarray | str | Path) -> str:
    """Classify the 隧铠 (Exosuit) HUD state: 'pilot', 'ready', or ''.

    Combines template matching with multi-threshold white-silhouette correlation so bright
    sandstone/sky behind the translucent bottom-right toolbar does not hide the dismount icon.
    """
    img, _, _ = _normalize_frame(frame_or_path)
    templates = _load_templates()
    tmpl_t = templates.get("exosuit_dismount_t")
    if tmpl_t is not None:
        search_t = img[915:1015, 1475:1575]
        res_t = cv2.matchTemplate(search_t, tmpl_t, cv2.TM_CCOEFF_NORMED)
        if float(res_t.max()) >= 0.72:
            return "pilot"
        for thr in (185, 205, 222):
            if _white_silhouette_score(search_t, tmpl_t, thr) >= 0.64:
                return "pilot"
    tmpl_ctrl = templates.get("exosuit_ctrl")
    if tmpl_ctrl is not None:
        search_c = img[620:710, 560:670]
        res_c = cv2.matchTemplate(search_c, tmpl_ctrl, cv2.TM_CCOEFF_NORMED)
        if float(res_c.max()) >= 0.76:
            return "pilot"
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    left_arc = hsv[420:640, 575:645]
    right_arc = hsv[420:640, 1275:1345]

    def _red_ratio(patch: np.ndarray) -> float:
        red = ((patch[:, :, 0] <= 10) | (patch[:, :, 0] >= 170)) & (patch[:, :, 1] > 120) & (patch[:, :, 2] > 150)
        return float(red.mean())

    if _red_ratio(left_arc) >= 0.015 and _red_ratio(right_arc) >= 0.015:
        return "pilot"
    # Check whether the bottom-right T gadget slot displays a visible white icon on foot.
    slot_t = img[935:1005, 1492:1562]
    if slot_t.size > 0:
        white_ratio = float((slot_t.min(axis=2) >= 200).mean())
        if 0.04 <= white_ratio <= 0.45:
            return "ready"
    return ""


def find_dice_waypoint(
    frame_or_path: np.ndarray | str | Path, *, threshold: float = 0.72
) -> tuple[tuple[int, int], float] | None:
    """Locate the floating dice-duel opponent waypoint icon in 1920x1080 coords.

    Returns ((cx, cy), score) or None if not visible.
    """
    img, _, _ = _normalize_frame(frame_or_path)
    tmpl = _load_templates().get("waypoint_dice")
    if tmpl is None:
        return None
    # Search playable viewport excluding top-left minimap and top-right HUD bar
    x1, y1, x2, y2 = 120, 100, 1800, 960
    roi = img[y1:y2, x1:x2]
    res = cv2.matchTemplate(roi, tmpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    if float(score) < threshold:
        return None
    cx = x1 + loc[0] + tmpl.shape[1] // 2
    cy = y1 + loc[1] + tmpl.shape[0] // 2
    return (cx, cy), round(float(score), 4)


def is_waypoint_different_layer(
    frame_or_path: np.ndarray | str | Path,
    wp_center: tuple[int, int],
    *,
    threshold: float = 0.72,
) -> bool:
    """Return True if the waypoint has the WHITE/GRAY bottom-right stacked-layer badge (NPC on another floor).

    A LIME-GREEN stacked-layer badge means the player is ALREADY on the same underground layer as the NPC
    (e.g. after unlocking and teleporting to an underground Resonance Beacon), so return False for green badges.
    """
    tmpl = _load_templates().get("waypoint_layer_badge")
    if tmpl is None:
        return False
    img, _, _ = _normalize_frame(frame_or_path)
    wx, wy = wp_center
    y1, y2 = max(0, wy - 6), min(1080, wy + 28)
    x1, x2 = max(0, wx - 2), min(1920, wx + 32)
    roi = img[y1:y2, x1:x2]
    if roi.shape[0] < tmpl.shape[0] or roi.shape[1] < tmpl.shape[1]:
        return False
    res = cv2.matchTemplate(roi, tmpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    if float(score) < threshold:
        return False
    th, tw = tmpl.shape[:2]
    badge = roi[loc[1] : loc[1] + th, loc[0] : loc[0] + tw]
    hsv = cv2.cvtColor(badge, cv2.COLOR_BGR2HSV)
    lime = (hsv[:, :, 0] >= 30) & (hsv[:, :, 0] <= 75) & (hsv[:, :, 1] > 95) & (hsv[:, :, 2] > 125)
    if float(lime.mean()) >= 0.10:
        return False
    return True


def find_minimap_dice(
    frame_or_path: np.ndarray | str | Path, *, threshold: float = 0.62
) -> tuple[tuple[int, int], float, float] | None:
    """Locate the dice-duel opponent icon inside the top-left minimap (1920x1080 coords).

    Returns ((mx, my), dist_from_center_px, score) or None.
    """
    img, _, _ = _normalize_frame(frame_or_path)
    tmpl = _load_templates().get("minimap_dice")
    if tmpl is None:
        return None
    x1, y1, x2, y2 = 25, 20, 230, 225
    roi = img[y1:y2, x1:x2]
    res = cv2.matchTemplate(roi, tmpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    if float(score) < threshold:
        return None
    mx = x1 + loc[0] + tmpl.shape[1] // 2
    my = y1 + loc[1] + tmpl.shape[0] // 2
    dist_px = float(((mx - 129) ** 2 + (my - 121) ** 2) ** 0.5)
    return (mx, my), round(dist_px, 1), round(float(score), 4)


def is_exosuit_active(frame_or_path: np.ndarray | str | Path) -> bool:
    """Detect whether the 隧铠 (Exosuit) flight HUD is visible (works at any altitude)."""
    return exosuit_hud_mode(frame_or_path) == "pilot"


def find_unbeaten_chapter_boss(frame_or_path: np.ndarray | str | Path) -> tuple[int, int] | None:
    """Locate an unbeaten, unselected chapter Rank-Up Boss card (dark crimson banner) in the left opponent list.

    Checks discrete opponent card slots (rows 0..7) and requires BOTH true dark-crimson banner pixels
    AND crisp white NPC name text in the upper half of the card so reddish desert map terrain below
    the list is never mistaken for a Boss card.
    """
    img, _, _ = _normalize_frame(frame_or_path)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    best_pt: tuple[int, int] | None = None
    for row_idx in range(8):
        y1 = 278 + row_idx * 89
        y2 = min(1080, y1 + 74)
        if y2 - y1 < 50:
            continue
        card = hsv[y1 + 6 : y2 - 6, 280:505]
        # True Rank-Up Boss banner is deep crimson/burgundy (H<=7 or H>=168), NOT orange-brown desert terrain
        crimson = float(
            (((card[:, :, 0] <= 7) | (card[:, :, 0] >= 168)) & (card[:, :, 1] > 75) & (card[:, :, 2] > 38) & (card[:, :, 2] < 145)).mean()
        )
        if crimson < 0.38:
            continue
        # Must contain bright white NPC name text in the upper half of the card
        name_roi = hsv[y1 + 6 : y1 + 40, 280:490]
        white_txt = float(((name_roi[:, :, 1] < 45) & (name_roi[:, :, 2] > 180)).mean())
        if white_txt < 0.025:
            continue
        # Check if already beaten (green checkmark inside the left circle area x=270..360)
        chk = hsv[y1 + 24 : y2, 270:360]
        green_chk = float(
            ((chk[:, :, 0] >= 40) & (chk[:, :, 0] <= 92) & (chk[:, :, 1] > 70) & (chk[:, :, 2] > 90)).mean()
        )
        if green_chk >= 0.025:
            continue
        best_pt = (380, (y1 + y2) // 2)
    return best_pt


def find_first_unbeaten_opponent(
    frame_or_path: np.ndarray | str | Path,
    *,
    skip_count: int = 0,
) -> tuple[int, int] | None:
    """Return (cx, cy) of the next unbeaten opponent card in the left list (boss-first, then top-down)."""
    if skip_count == 0:
        boss = find_unbeaten_chapter_boss(frame_or_path)
        if boss is not None:
            return boss
    img, _, _ = _normalize_frame(frame_or_path)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    # Standard opponent cards occupy ~86px vertical slots starting around y=278
    unbeaten: list[tuple[int, int]] = []
    for row_idx in range(7):
        y1 = 278 + row_idx * 89
        y2 = min(1080, y1 + 74)
        card = hsv[y1:y2, 260:510]
        if card.size == 0 or float(card[:, :, 2].mean()) < 28.0:
            continue
        name_roi = hsv[y1 + 6 : y1 + 40, 280:490]
        if float(((name_roi[:, :, 1] < 45) & (name_roi[:, :, 2] > 180)).mean()) < 0.025:
            continue
        chk = hsv[y1 + 24 : min(1080, y2), 270:360]
        green_chk = float(
            ((chk[:, :, 0] >= 40) & (chk[:, :, 0] <= 92) & (chk[:, :, 1] > 70) & (chk[:, :, 2] > 90)).mean()
        )
        if green_chk < 0.025:
            unbeaten.append((380, (y1 + y2) // 2))
    if skip_count < len(unbeaten):
        return unbeaten[skip_count]
    return None


@lru_cache(maxsize=4)
def _overhead_hex_ring_mask(w: int, h: int) -> np.ndarray:
    """Hexagonal ring mask excluding outer sky corners AND center digit (so any level 1..7 matches)."""
    mask = np.zeros((h, w), dtype=np.uint8)
    pts = np.array(
        [
            [w // 2, 1],
            [w - 2, int(h * 0.26)],
            [w - 2, int(h * 0.74)],
            [w // 2, h - 2],
            [1, int(h * 0.74)],
            [1, int(h * 0.26)],
        ],
        dtype=np.int32,
    )
    cv2.fillPoly(mask, [pts], 255)
    # Mask out center digit so level numbers 1..7 all match cleanly
    mask[int(h * 0.28) : int(h * 0.72), int(w * 0.30) : int(w * 0.70)] = 0
    return mask


def find_overhead_level_badge(
    frame_or_path: np.ndarray | str | Path,
    *,
    threshold: float = 0.65,
) -> tuple[tuple[int, int], float] | None:
    """Detect a close-range NPC overhead hexagonal Fate-Level badge (works against bright white sky).

    Returns ((cx, cy), score) in 1920x1080 coordinates, or None if not found.
    """
    tmpls = _load_templates()
    candidates = [tmpls[k] for k in ("overhead_level_hex", "overhead_level_hex_silver") if k in tmpls]
    if not candidates:
        return None
    img, _, _ = _normalize_frame(frame_or_path)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # Overworld NPC overhead badges appear in the upper-middle playfield (exclude minimap & right party HUD)
    x0, y0, x1, y1 = 260, 70, 1560, 680
    roi_full = gray[y0:y1, x0:x1]
    # 0.5x downscale makes masked TM_CCOEFF_NORMED ~15x faster (<80ms) with identical hit rate
    roi = cv2.resize(roi_full, (roi_full.shape[1] // 2, roi_full.shape[0] // 2), interpolation=cv2.INTER_AREA)
    rh, rw = roi.shape[:2]

    best_score = -1.0
    best_pt: tuple[int, int] | None = None
    for tmpl in candidates:
        th0, tw0 = tmpl.shape[:2]
        for scale in (0.72, 0.85, 1.0, 1.18, 1.38):
            tw = max(10, int(round(tw0 * scale * 0.5)))
            th = max(12, int(round(th0 * scale * 0.5)))
            if tw >= rw or th >= rh:
                continue
            resized = cv2.resize(tmpl, (tw, th), interpolation=cv2.INTER_AREA)
            mask = _overhead_hex_ring_mask(tw, th)
            res = cv2.matchTemplate(roi, resized, cv2.TM_CCOEFF_NORMED, mask=mask)
            res = np.nan_to_num(res, nan=-1.0, posinf=-1.0, neginf=-1.0)
            flat = res.ravel()
            if flat.size == 0:
                continue
            # Inspect top-20 peaks to reject flat-sky / solid-wall artifacts
            k = min(20, flat.size)
            top_idx = np.argpartition(flat, -k)[-k:]
            top_idx = top_idx[np.argsort(flat[top_idx])[::-1]]
            res_w = res.shape[1]
            for idx in top_idx:
                sc = float(flat[idx])
                if sc < threshold or sc <= best_score:
                    break
                py = int(idx // res_w)
                px = int(idx % res_w)
                patch = roi[py : py + th, px : px + tw]
                # Badge has a dark inner hexagon + bright white level digit in the center
                dark_ratio = float((patch < 90).mean())
                if dark_ratio < 0.25:
                    continue
                center = patch[int(th * 0.24) : int(th * 0.76), int(tw * 0.24) : int(tw * 0.76)]
                if center.size == 0 or float((center > 160).mean()) < 0.08:
                    continue
                best_score = sc
                best_pt = (x0 + (px + tw // 2) * 2, y0 + (py + th // 2) * 2)
                break
    if best_pt is None:
        return None
    return best_pt, best_score


def read_hp_ratios(frame_or_path: np.ndarray | str | Path) -> tuple[float, float]:
    """Read (my_hp_ratio, opp_hp_ratio) in [0.0, 1.0] directly from the 1920x1080 HP bar fill pixels."""
    img, _, _ = _normalize_frame(frame_or_path)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

    def _bar_ratio(y1: int, y2: int, x1: int, x2: int) -> float:
        strip = hsv[y1:y2, x1:x2]
        if strip.size == 0:
            return 1.0
        white = (strip[:, :, 1] < 48) & (strip[:, :, 2] > 165)
        # Measure horizontal fill by taking the peak row across the bar band
        col_fill = white.max(axis=0)
        return round(float(col_fill.mean()), 3)

    my_ratio = _bar_ratio(974, 983, 272, 611)
    opp_ratio = _bar_ratio(327, 336, 1308, 1647)
    return my_ratio, opp_ratio


def preset_card_slot_center(row: int, col: int) -> tuple[int, int]:
    """Canonical 1920x1080 click center for a card in the 2x3 preset modal grid."""
    return (500 if col == 0 else 1300, 330 + row * 218)


def preset_card_badge_box(row: int, col: int) -> tuple[int, int, int, int]:
    """Canonical 1920x1080 crop box (x1, y1, x2, y2) for the top-right 'X/10' badge."""
    x1 = 832 if col == 0 else 1630
    y1 = 234 + row * 218
    return (x1, y1, x1 + 108, y1 + 40)


def parse_owned_ratio(text: str) -> tuple[int, int] | None:
    """Parse 'X/Y' (e.g. '8/10', '8／10', '《8/10') owned-count ratio from OCR text."""
    import re as _re

    if not text:
        return None
    normalized = text.replace("／", "/").replace("｜", "/").replace("|", "/")
    m = _re.search(r"(\d{1,2})\s*/\s*(\d{1,2})", normalized)
    if not m:
        return None
    owned, total = int(m.group(1)), int(m.group(2))
    if total < 6 or total > 12 or owned < 0 or owned > total:
        return None
    return owned, total


def choose_best_preset_card(
    cards: list[tuple[int, int, int, int]],
) -> tuple[int, int, int, int] | None:
    """Choose the preset card with max `owned`; ties prefer lower (`page`, `row`) then right (`col`).

    Each entry is `(page, row, col, owned)`.
    """
    if not cards:
        return None
    return max(cards, key=lambda c: (c[3], c[0], c[1], c[2]))


def preset_modal_has_scrollbar(frame_or_path: np.ndarray | str | Path) -> bool:
    """Return True if the cyan vertical scrollbar is visible on the right edge of the preset modal."""
    img, _, _ = _normalize_frame(frame_or_path)
    bar = img[235:825, 1745:1788]
    if bar.size == 0:
        return False
    b, g, r = bar[:, :, 0].astype(int), bar[:, :, 1].astype(int), bar[:, :, 2].astype(int)
    cyan = (g > 135) & (b > 135) & (g - r > 40)
    return int(cyan.sum()) >= 350
