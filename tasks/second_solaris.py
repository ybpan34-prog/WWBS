"""Drive the academy through its visible controls and reward lists."""

from collections import deque
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time

import cv2
import numpy as np
from PIL import Image

from tasks.combat_4c_entrance import EntranceFrame, TextBox, normalized
from tasks.models import TaskNeedsReview
from windows_client import ClickTargetChanged
from windows_ocr import WindowsOcr


NAME = '第二索拉：未名之梦'
REWARD_TYPES = ('限时奖励', '常驻奖励')
PERMANENT_REWARDS = (
    ('完成2个特别委托', r'完成[2二两]个特别委托'),
    ('通过天马集团的最终考察', r'天马集团.*最终考察'),
    ('自由的旅途', r'自由的旅途|卡提希[娅婭].*相伴结局'),
    ('焰火的温度', r'焰火的温度|长离.*相伴结局'),
    ('真实的世界', r'真实的世界|达成专属结局'),
    ('与3位伙伴熟识', r'好感.*熟识'),
    ('任一属性达B级', r'属性.*b级'),
    ('获得3个珍藏道具', r'获得[3三]个珍.{0,2}道具'),
    ('与任一伙伴成为挚友', r'好感.*挚友'),
    ('累计获得20000学院徽记', r'20000.*徽记'),
    ('考试或比赛取得A级', r'(考试|比赛).*a级'),
    ('累计达成2个不同故事结局', r'达成[2二两]个不同.*结局'),
    ('任一属性达S级', r'属性.*s级'),
    ('参加检定考试或全国大赛', r'参加检定考试|参加.*全国大赛'),
    ('达成任意一个故事结局', r'达成任意.*故事结局'),
)
PERMANENT_TITLES = {title for title, _ in PERMANENT_REWARDS}
REWARD_TOTALS = {'限时奖励': 14, '常驻奖励': len(PERMANENT_REWARDS)}
REWARD_BADGE_REGIONS = {
    '活动页': ((.305, .675, .336, .731), (.305, .811, .336, .871)),
    '学院首页': ((.094, .432, .144, .495), (.094, .627, .144, .690)),
    '学院手册': ((.093, .546, .128, .611), (.093, .732, .128, .802)),
}
SCREENSHOT = Path(__file__).resolve().parents[1] / '_runtime_screenshot.png'
POLL_INTERVAL = .15
ACTION_INTERVAL = .22
REPEAT_INTERVAL = .6
SCROLL_INTERVAL = .42
GUIDE_RETRY_INTERVAL = 1.25
GUIDE_MAX_CLICKS = 3
STORY_CHOICES = ('积极进取的求学氛围', '学业与逻辑', '综合素质', '加入学生理事会',
                 '回家吧', '乐意奉陪',
                 '和学院周年庆相关', '来送餐', '热红茶', '会长先来吧')
REPLAY_CHOICES = ('之前在列车上', '昨天在列车上', '手写的钢琴曲谱', '手写钢琴谱', '同时加入',
                  '回到原本的世界', '回到原来的世界', '休息一下再回去')
STORY_CHOICE_REGION = (.725, .31, .97, .80)
ENDING_CARD_REGION = (.54, .36, .94, .80)
REQUIRED_OUTINGS = ('学院百年校庆', '期末综合测验', '全国大赛预选赛', '成人礼庆典',
                    '最终检定考试', '全国大赛总决赛', '全国大赛决赛', '与同伴们道别')
ORGANIZATION_ACTIVITIES = {
    '学生理事会': ('学院宣传', '文书处理'),
    '社团联合': ('活动统筹', '协助训练'),
}
COMPANION_ROUTES = {
    '卡提希娅': ('自由的旅途', '社团联合', '健康的身体与美学的造诣'),
    '长离': ('焰火的温度', '学生理事会', '学业的追求与逻辑的锻炼'),
}
COMPANION_COURSES = {
    '卡提希娅': ('协助训练', '进阶文科课程', '文科课程', '日常锻炼'),
    '长离': ('进阶理科课程', '理科课程', '课堂助教'),
}


def companion_choices(companion):
    if not companion:
        return ()
    ending, organization, focus = COMPANION_ROUTES[companion]
    return (f'与{companion}相伴', f'选择{companion}', ending, '同时加入', f'加入{organization}', focus)


@dataclass(frozen=True)
class Action:
    label: str
    point: tuple[int, int]
    wheel: int = 0
    key: str = ''
    drag_to: tuple[int, int] | None = None


class AcademyFrame(EntranceFrame):
    def point(self, x, y):
        return round(x*self.image.width), round(y*self.image.height)

    def timed_commission_guide(self):
        region = (.25, .27, .85, .57)
        text = ''.join(normalized(row.text) for row in self.rows(region))
        if '特别委托' not in text or not any(
                cue in text for cue in ('伙伴有时', '对应地点', '即可接取')):
            return False
        # The tutorial has a white banner above the highlighted map location.
        banner = self.patch(.52, .34, .44, .24).min(axis=-1)
        return (banner > 220).mean(axis=1).max() > .55

    def tutorial_instruction(self):
        if self.timed_commission_guide():
            return '特别委托引导'
        for row in self.rows((.03, .04, .98, .97)):
            text = normalized(row.text)
            if any(cue in text for cue in (
                    '点击发光', '点击高亮', '点击亮起', '点击闪烁', '点击框内',
                    '点击框选', '可快速前往学院商店', '可快速规划接下来一周')):
                return text
        return ''

    def tutorial_highlight(self):
        # Find a luminous outline with a darker interior, rather than a filled prompt.
        pixels = np.asarray(self.image.resize((640, 360), Image.Resampling.BILINEAR))
        red, green, blue = np.moveaxis(pixels, -1, 0)
        bright = (pixels.min(axis=-1) >= 192) | (
            (red >= 224) & (green >= 175) & (red > blue))
        mask = cv2.morphologyEx(bright.astype(np.uint8), cv2.MORPH_CLOSE,
                                np.ones((3, 3), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if not (3 <= x and x+w <= 637 and 3 <= y and y+h <= 357
                    and 18 <= w <= 488 and 13 <= h <= 256):
                continue
            rim = bright[y:y+h, x:x+w]
            coverage = min(rim[:4].any(axis=0).mean(), rim[-4:].any(axis=0).mean(),
                           rim[:, :4].any(axis=1).mean(), rim[:, -4:].any(axis=1).mean())
            inside = rim[4:-4, 4:-4].mean()
            surround = (bright[y-3:y, x:x+w].mean() + bright[y+h:y+h+3, x:x+w].mean()
                        + bright[y:y+h, x-3:x].mean() + bright[y:y+h, x+w:x+w+3].mean()) / 4
            if coverage >= .70 and inside <= .55 and surround <= .38:
                candidates.append((coverage - inside*.35 - surround*.4, x+w/2, y+h/2))
        candidates.sort(reverse=True)
        if not candidates or (len(candidates) > 1 and candidates[0][0]-candidates[1][0] < .07):
            return None
        _, x, y = candidates[0]
        return self.point(x/640, y/360)

    def rows(self, region):
        for line in self.lines:
            words = [
                word for word in line.get('words', [])
                if region[0]*self.image.width <= word['x']+word['width']/2 <= region[2]*self.image.width
                and region[1]*self.image.height <= word['y']+word['height']/2 <= region[3]*self.image.height
            ]
            if not words:
                continue
            left = min(w['x'] for w in words)
            right = max(w['x']+w['width'] for w in words)
            top = min(w['y'] for w in words)
            bottom = max(w['y']+w['height'] for w in words)
            yield TextBox(''.join(w['text'] for w in words), left, top, right-left, bottom-top)

    def exact(self, *labels, region=(0, 0, 1, 1)):
        names = {normalized(label) for label in labels}
        return next((row for row in self.rows(region) if normalized(row.text) in names), None)

    def date(self):
        for row in self.rows((.035, .035, .29, .14)):
            date = re.search(r'(?<![1-9])(0?[1-9]|1[0-2])[/／]([12]\d|3[01]|0?[1-9])(?!\d)', row.text)
            if date:
                month, day = map(int, date.groups())
                return month, day
        return None

    def fatigue(self):
        # The bar's filled segment provides a second estimate when OCR drops
        # the first digit. Its relative position differs inside a location.
        for start in (.686, .632):
            strip = self.patch(start+.03, .0813, .061, .004)
            red, green, blue = np.moveaxis(strip, -1, 0)
            saturated = ((red > 175) & (red-blue > 42)) | ((green > 160) & (green-blue > 45))
            columns = saturated.mean(axis=0) > .5
            if columns.size and columns[:5].all():
                dark = np.flatnonzero(~columns)
                return round(100*(dark[0] if dark.size else len(columns))/len(columns))
        for row in self.rows((.58, .035, .84, .093)):
            value = re.search(r'(\d{1,3})\s*[%％]', row.text)
            if value and int(value[1]) <= 100:
                return int(value[1])
        return None

    def attributes(self):
        values = {}
        for name in ('人气', '知识', '思维', '艺术', '体魄', '情感'):
            label = self.find(name, region=(.04, .60, .12, .94))
            if not label:
                continue
            y = label.center[1]/self.image.height
            for row in self.rows((.125, y-.016, .171, y+.016)):
                if value := re.search(r'\d+', row.text):
                    values[name] = int(value[0])
                    break
        return values

    def commission_blocked(self):
        for row in self.rows((.395, .505, .794, .553)):
            numbers = re.fullmatch(r'\s*(\d+)\s*[/／]\s*(\d+)\s*', row.text)
            if numbers and int(numbers[1]) < int(numbers[2]):
                return True
        # Incomplete requirements also show a pink cross below each icon.
        for x in (.452, .545, .638, .731, .824):
            red, green, blue = np.moveaxis(self.patch(x, .451, .015, .027), -1, 0)
            if ((red > 210) & (blue > 150) & (red-green > 35) & (blue-green > 17)).mean() > .12:
                return True
        return False

    def shop_balance(self):
        for row in self.rows((.835, .041, .918, .096)):
            if amount := re.search(r'(\d{2,8})$', row.text.replace(',', '')):
                return int(amount[1])
        return None

    def patch(self, x, y, width, height):
        left, top = self.point(x-width/2, y-height/2)
        right, bottom = self.point(x+width/2, y+height/2)
        return np.asarray(self.image.crop((left, top, right, bottom)), dtype=np.int16)

    def weekend(self):
        region = (.045, .096, .122, .135)
        if self.find('周六', '周日', region=region):
            return True
        if self.find('周一', '周二', '周三', '周四', '周五', region=region):
            return False
        day = self.patch(.071, .115, .029, .025)
        red, green, blue = np.moveaxis(day, -1, 0)
        return ((red > 170) & (green > 132) & (green-blue > 50)).mean() > .12

    def red_badge(self, region):
        left, top, right, bottom = region
        patch = self.patch((left+right)/2, (top+bottom)/2, right-left, bottom-top)
        red, green, blue = np.moveaxis(patch, -1, 0)
        mask = (red > 175) & (red-green > 80) & (red-blue > 50)
        _, _, components, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
        return any(.006 < width/self.image.width < .014
                   and .010 < height/self.image.height < .024
                   and .43 < area/(width*height) < .82
                   for _, _, width, height, area in components[1:])

    def claimed_rewards(self):
        left, top = self.point(.849, .159)
        right, bottom = self.point(.919, .95)
        red, green, blue = np.moveaxis(
            np.asarray(self.image.crop((left, top, right, bottom)), dtype=np.int16), -1, 0)
        lime = (green > 150) & (green-red > 20) & (green-blue > 24)
        _, _, components, _ = cv2.connectedComponentsWithStats(lime.astype(np.uint8))
        return [TextBox('已领取', left+x, top+y, width, height)
                for x, y, width, height, area in components[1:]
                if .022 < width/self.image.width < .052
                and .035 < height/self.image.height < .065
                and area/(width*height) > .16]

    def required_outing(self):
        today = self.find('就是今天', region=(.748, .281, .947, .345))
        for name in REQUIRED_OUTINGS:
            label = self.find(name, region=(.855, .895, .982, .96))
            if label or (today and self.find(name[:-1], region=(.723, .19, .971, .27))):
                return Action(f'外出参加{name}', label.center if label else self.point(.92, .922))
        return None

    def story_choice(self, companion=None):
        # The game only offers the replay route once its prerequisites are met.
        for label in companion_choices(companion) + REPLAY_CHOICES + STORY_CHOICES:
            if box := self.find(label, region=STORY_CHOICE_REGION):
                return control(box)
        skip_visible = self.story_skip_visible()
        if not (self.date() or self.story_caption() or skip_visible
                or self.exact('Tab', region=(.79, .067, .832, .102))):
            return None
        dialogue = list(self.rows((.26, .853, .72, .95)))
        if not dialogue and not skip_visible:
            return None
        choices = [row for row in self.rows(STORY_CHOICE_REGION)
                   if len(normalized(row.text)) > 1 or normalized(row.text) in ('好', '嗯')]
        if (any(re.search('结束|重开|重来|退出|存档|毕业|原本的世界|不加入|购买|放弃', row.text)
                for row in choices)
                or any(re.search('结束旅程|结束学年|开始新学期|退出游戏|原本的世界|覆盖存档', row.text)
                       for row in dialogue)):
            return None
        for row in choices:
            y = row.center[1]/self.image.height
            # The selection arrow is a triangle: its left column spans most
            # of the icon, while the column toward its tip is much shorter.
            left = self.patch(.6885, y, .002, .068).min(axis=-1) > 225
            right = self.patch(.6966, y, .002, .068).min(axis=-1) > 225
            if .33 < left.mean() < .72 and .085 < right.mean() < left.mean()*.65:
                return control(row)
        # Long or single-character replies sometimes disappear from OCR.
        # Require both the selected row's F key and its speech bubble.
        if skip_visible:
            strip = self.patch(.673, .558, .021, .43)
            mask = (strip.min(axis=-1) > 215).astype(np.uint8)
            _, _, sizes, centers = cv2.connectedComponentsWithStats(mask)
            for (_, _, width, height, area), (_, center_y) in zip(sizes[1:], centers[1:]):
                if (.011 < width/self.image.width < .017 and .020 < height/self.image.height < .032
                        and area/(width*height) > .65):
                    y = .343+center_y/self.image.height
                    bubble = self.patch(.723, y, .025, .026)
                    if (bubble.max(axis=-1) < 115).mean() > .55 and (bubble.min(axis=-1) > 218).mean() > .09:
                        return Action('选择当前对话选项', self.point(.78, y))
        return None

    def story_caption(self):
        banner = self.patch(.34, .81, .02, .016)
        return ((banner[:, :, 2]-banner[:, :, 0] > 44).mean() > .45
                and any(self.rows((.25, .86, .75, .945))))

    def story_surface(self):
        paper = self.patch(.49, .932, .34, .021)
        arrow = self.patch(.773, .964, .016, .015)
        return (self.story_skip_visible() and (paper.min(axis=-1) > 180).mean() > .88
                and .14 < (arrow.max(axis=-1) < 100).mean() < .68)

    def story_advance(self, label):
        # Click inside the dialogue paper, above its narrow bottom edge.
        return Action(label, self.point(.68, .90))

    def map_toolbar_visible(self):
        for x in (.427, .566):
            pill = self.patch(x, .069, .102, .039).min(axis=-1)
            if not (.10 < (pill > 215).mean() < .42 and 108 < np.median(pill) < 210):
                return False
        return True

    def story_skip_visible(self, *, gap_threshold=160):
        # The skip icon has a vertical bar to the right of a triangle.
        # The schedule's close icon has only two diagonal strokes.
        bar = self.patch(.960, .067, .0016, .027)[:, :, :2].min(axis=-1)
        triangle = self.patch(.952, .068, .004, .006)[:, :, :2].min(axis=-1)
        gap = self.patch(.956, .057, .002, .006)[:, :, :2].min(axis=-1)
        return (bar > 170).mean() > .8 and (triangle > 170).mean() > .5 and (gap < gap_threshold).mean() > .55

    def ending_summary(self):
        if not self.story_skip_visible(gap_threshold=190):
            return False
        paper = self.patch(.86, .58, .20, .54)
        return (paper.min(axis=-1) > 211).mean() > .69 and bool(self.find(
            '学生理事会等级', '社团联合等级', '学院徽记', '暂未加入', region=(.49, .32, .95, .98)))

    def letter_finish_visible(self):
        red, green, blue = np.moveaxis(self.patch(.895, .873, .04, .05), -1, 0)
        return ((green > 210) & (green-red > 35) & (green-blue > 40)).mean() > .06

    def final_preparation(self):
        goals = []
        for organization in ORGANIZATION_ACTIVITIES:
            goal = self.find(f'提升{organization}等级', region=(.73, .19, .96, .38))
            if not goal:
                continue
            y = goal.center[1]/self.image.height
            for row in self.rows((.73, y+.035, .91, y+.09)):
                if count := re.search(r'(\d{1,3})\s*[/／]\s*100', row.text):
                    goals.append((int(count[1]), organization))
                    break
        return None if not goals else tuple(organization for progress, organization in sorted(goals)
                                            if progress < 100)


def control(box):
    return Action(box.text, box.center) if box else None


def festival_map(frame):
    ribbon = frame.patch(.202, .189, .026, .024)
    red, green, blue = np.moveaxis(ribbon, -1, 0)
    orange = ((red > 225) & (green > 105) & (red-green > 36) & (green-blue > 65)).mean() > .45
    if orange:
        red, green, blue = np.moveaxis(frame.patch(.160, .20, .095, .050), -1, 0)
        ribbon_body = ((red > 225) & (green > 105) & (red-green > 36) & (green-blue > 65)).mean() > .47
        if ribbon_body or frame.date() in ((5, 23), (10, 12)):
            return True
    return (frame.find('百年校庆', '成人礼庆典', region=(.05, .13, .28, .30))
            or frame.find('参加学院百年校庆', '参加成人礼庆典', region=(.72, .17, .98, .35)))


def farewell_map(frame):
    return frame.find('与伙伴们道', '与同伴们道', '离开小镇还', region=(.71, .17, .98, .36))


def opening_map(frame):
    region = (.71, .17, .98, .36)
    return (frame.find('开学前逛逛', '距离开学报到', region=region)
            or (frame.find('熟悉学院生活', region=region)
                and frame.find('就是今天', region=(.73, .27, .96, .38))))


class FestivalRoute:
    def __init__(self):
        self.visited = set()
        self.pan_attempts = 0
        self.ceremony_sweeps = 0
        self.ceremony = False

    @staticmethod
    def edge_prompt(frame, region):
        red, green, blue = np.moveaxis(frame.patch(*region), -1, 0)
        mask = (red > 205) & (red-green > 95) & (red-blue > 55)
        _, _, components, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
        scale = frame.image.height / 1080
        return any(.017 < width/frame.image.width < .026 and .028 < height/frame.image.height < .048
                   and area > 350*scale**2 for _, _, width, height, area in components[1:])

    def next(self, frame):
        # A building with a pending visit has a red exclamation mark attached
        # to its orange festival ribbon. This survives missing building names.
        exploration = '道别' if farewell_map(frame) else '开学前探索' if opening_map(frame) else ''
        home = frame.find('回家', region=(.87, .89, .98, .97))
        if exploration == '道别':
            # Peripheral buildings remain clickable by their label even when
            # the stage-goal card or the edge of the map covers their roof.
            for name in ('学生理事会', '社团联合', '礼堂', '街道', '操场', '外事联络中心',
                         '文科教室', '理科教室', '学院商店', '中央广场'):
                if venue := frame.exact(name, region=(.18, .31, .95, .952)):
                    x = venue.center[0]/frame.image.width
                    y = venue.center[1]/frame.image.height
                    if x > .714 and y < .352:
                        continue
                    red, green, blue = np.moveaxis(frame.patch(x+.039, y-.023, .060, .060), -1, 0)
                    if ((red > 174) & (red-green > 38) & (red-blue > 26)).mean() > .073:
                        return Action(f'前往{name}道别', venue.center)
            # The map fades the labels on partially covered venues. Require
            # both the red event marker and the pink label pin in their usual
            # relative positions before using the visible label's area.
            pixels = np.asarray(frame.image, dtype=np.int16)
            red, green, blue = np.moveaxis(pixels, -1, 0)
            mask = (red > 174) & (red-green > 38) & (red-blue > 26)
            _, _, components, centers = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
            for (_, _, width, height, area), (cx, cy) in zip(components[1:], centers[1:]):
                x, y = cx/frame.image.width, cy/frame.image.height
                if not (.27 < x < .96 and .365 < y < .908
                        and .014 < width/frame.image.width < .024
                        and .024 < height/frame.image.height < .043 and area/(width*height) > .35):
                    continue
                red, green, blue = np.moveaxis(frame.patch(x-.080, y+.024, .027, .039), -1, 0)
                if ((red > 155) & (red-green > 44) & (blue-green > 12)).mean() > .16:
                    return Action('前往灰显标签的道别地点', frame.point(x-.043, y+.023))
        if exploration == '开学前探索' and home and (frame.fatigue() or 0) >= 52:
            return Action('回家休息', home.center, key='G')
        left, top = frame.point(.155 if exploration else .145, .13)
        right, bottom = frame.point(.95 if exploration else .924, .94)
        venue_area = np.asarray(frame.image.crop((left, top, right, bottom)), dtype=np.int16)
        red, green, blue = np.moveaxis(venue_area, -1, 0)
        mask = (red > 205) & (red-green > 95) & (red-blue > 55)
        _, _, stats, centers = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
        for (_, _, width, height, area), (cx, cy) in zip(stats[1:], centers[1:]):
            if not (.012 < width/frame.image.width < .026 and .021 < height/frame.image.height < .047
                    and area/(width*height) > .47):
                continue
            x = (left+cx)/frame.image.width
            y = (top+cy)/frame.image.height
            target_x, target_y = x-.061, max(.097, y-.127)
            if target_x > .716 and .118 < target_y < .352:
                continue
            if exploration and (x > .928 or x < .225 and y > .60):
                continue
            if exploration and y > .87:
                if self.pan_attempts < 4:
                    self.pan_attempts += 1
                    return Action(f'查看下方的{exploration}地点', frame.point(.58, .72),
                                  drag_to=frame.point(.55, .43))
                continue
            ribbon = frame.patch(x-.059, y-.025, .052, .025)
            red, green, blue = np.moveaxis(ribbon, -1, 0)
            if exploration or ((red > 215) & (green > 105) & (red-green > 30) & (green-blue > 40)).mean() > .15:
                label = f'前往有提示的{exploration or "校庆"}地点'
                return Action(label, frame.point(target_x, target_y))

        if home and exploration:
            return Action(f'结束{exploration}并回家', home.center, key='G')

        # Match the red edge prompt in the area where it points down and left.
        edge_prompt = self.edge_prompt(frame, (.205, .85, .29, .25))
        right_edge = self.edge_prompt(frame, (.947, .49, .065, .72))
        if edge_prompt and self.pan_attempts < 4:
            self.pan_attempts += 1
            return Action(f'查看左下方的{exploration or "校庆"}地点', frame.point(.47, .56),
                          drag_to=frame.point(.70, .33))
        if right_edge and self.pan_attempts < 4:
            self.pan_attempts += 1
            return Action(f'查看右侧的{exploration or "校庆"}地点', frame.point(.63, .39),
                          drag_to=frame.point(.38, .71))

        # The orange event ribbon travels with the name of its building. The
        # ribbon lettering can drop out of full-frame OCR, so use its color.
        locations = () if exploration else (
            '学生理事会', '文科教室', '学院商店', '中央广场', '社团联合', '外事联络中心', '礼堂')
        for location in locations:
            if location in self.visited:
                continue
            if (edge_prompt or right_edge) and location == '中央广场':
                continue
            labels = (location, '学生理') if location == '学生理事会' else (location,)
            name = frame.find(*labels, region=(.085, .16, .91, .96))
            if not name:
                continue
            x = name.center[0]/frame.image.width
            y = name.center[1]/frame.image.height
            ribbon = frame.patch(x, y-.048, .112, .046)
            red, green, blue = np.moveaxis(ribbon, -1, 0)
            orange = (red > 220) & (green > 105) & (red-green > 35) & (green-blue > 45)
            if orange.mean() > .105:
                self.visited.add(location)
                return Action(f'前往{location}参加校庆', frame.point(x, max(.097, y-.145)))
        if home:
            return Action('结束活动并回家', home.center, key='G')
        if exploration or self.ceremony or frame.find('成人礼庆典', region=(.05, .13, .97, .34)):
            sweeps = (
                ((.63, .385), (.38, .713)) if exploration else ((.57, .565), (.33, .675)),
                ((.42, .58), (.67, .75)),
                ((.42, .53), (.68, .40)),
                ((.59, .65), (.31, .51)),
                ((.57, .55), (.34, .44)),
            )
            if self.ceremony_sweeps < len(sweeps):
                start, end = sweeps[self.ceremony_sweeps]
                self.ceremony_sweeps += 1
                label = f'寻找剩余的{exploration}地点' if exploration else '寻找地图上剩余的成人礼地点'
                return Action(label, frame.point(*start), drag_to=frame.point(*end))
        return None


def crop_ocr(ocr, frame, path, cancelled, region):
    left, top = frame.point(*region[:2])
    right, bottom = frame.point(*region[2:])
    image = frame.image.crop((left, top, right, bottom))
    image.save(path)
    lines = ocr.recognize(path, cancelled=cancelled)
    for line in lines:
        for word in line['words']:
            word['x'] += left
            word['y'] += top
    return lines


def recognize_academy_home(frame, ocr, path, cancelled):
    """Re-read the home controls separately from the slanted decorative logo."""
    if not (frame.find('继续旅程', '开始新学期', region=(.57, .51, .99, .99))
            or frame.find('学院画廊', region=(.08, .69, .32, .95))):
        return frame
    controls = crop_ocr(ocr, frame, path, cancelled, (.75, .49, .99, .93))
    rewards = crop_ocr(ocr, frame, path, cancelled, (.05, .52, .15, .82))
    return AcademyFrame(frame.image, controls + rewards + frame.lines)


def academy_page(frame):
    if frame.ending_summary():
        return '学年总结'
    if frame.exact('课题攻略', region=(.17, .17, .29, .23)):
        return '课题攻略'
    if frame.find('是否开启新一轮学院生活', region=(.36, .40, .65, .50)):
        return '新学期提示'
    if frame.find('前往黑海岸', region=(.32, .40, .68, .51)) and frame.find(
            '找守岸人聊聊', region=(.32, .40, .68, .51)):
        return '守岸人后日谈提示'
    if frame.find('即将进入结局阶段', region=(.33, .40, .67, .50)) and frame.find(
            '保存当前游戏进度', region=(.33, .40, .67, .50)):
        return '结局存档提醒'
    if frame.find('档案管理', region=(.04, .03, .20, .11)):
        for tab in ('档案存储', '档案读取'):
            if frame.find(tab, region=(.09, .14, .26, .21)):
                return tab
    if frame.find('是否确认覆盖此存档位', region=(.37, .40, .64, .50)):
        return '确认写入存档'
    if frame.find('是否确认读取', '是否读取此存档', '是否读取该存档', '是否确认读档',
                  region=(.26, .39, .74, .51)):
        return '确认读取存档'
    if frame.find('学院徽记', region=(.29, .39, .71, .51)) and frame.find(
            '确认购买', region=(.29, .39, .74, .51)):
        return '学院商店购买确认'
    if frame.exact('学院商店', region=(.04, .025, .22, .11)) and (
            frame.find('商店刷新', region=(.87, .14, .99, .23))
            or frame.find('已拥有', region=(.76, .79, .96, .865))):
        return '学院商店'
    if frame.find('仅限首周目可选择', region=(.57, .52, .84, .60)) and frame.find(
            '回家吧', '休息一下再回去', region=(.53, .42, .94, .72)):
        return '结局分流'
    if frame.find('守岸人话里的含义', region=(.42, .28, .94, .42)) and frame.find(
            '什么时候离开小镇', region=(.53, .43, .94, .55)):
        return '守岸人结局选项'
    if frame.find('进行刮奖', region=(.35, .40, .64, .50)) and frame.find(
            '消耗', region=(.35, .40, .64, .50)):
        return '成人礼付费刮奖确认'
    if frame.find('向左滑动刮开', region=(.40, .76, .60, .85)):
        return '成人礼刮奖卡'
    if frame.exact('再来一张', region=(.80, .82, .94, .91)):
        return '成人礼刮奖结果'
    if (frame.find('吱吱抽赏', region=(.02, .025, .23, .10))
            and frame.find('奖励进度', region=(.04, .085, .22, .16))):
        return '成人礼抽赏'
    if frame.find('角色档案', region=(.33, .02, .53, .14)) and frame.find(
            '个人背包', region=(.46, .02, .72, .155)):
        return '学院地图'
    if (farewell_map(frame) or opening_map(frame)) and frame.find('背包', region=(.45, .02, .68, .155)):
        return '学院地图'
    if frame.find('课题清单', region=(.04, .025, .20, .11)) and frame.find(
            '实践积分', region=(.45, .82, .79, .93)):
        return '课题清单'
    if (frame.find('该历程已', '截止日期', region=(.02, .57, .79, .72))
            and frame.find('来到学院的是', '开学第一课', '考试', '总决赛', '人生难得是欢聚', '唯有别离多',
                           region=(.02, .51, .79, .67))):
        return '学院历程'
    if festival_map(frame) and frame.find('个人背包', '背包', '角色档案', region=(.37, .035, .66, .13)):
        return '学院地图'
    schedule_button = frame.find('执行日程', '保存日程', '執行日程', region=(.79, .86, .99, .99))
    schedule_headings = (frame.find('日间', '日間', region=(.10, .19, .18, .27))
                         and frame.find('傍晚', region=(.23, .19, .31, .27)))
    fatigue_preview = frame.find('疲劳度预览', '疲勞度預覽', region=(.49, 0, .72, .115))
    last_week = frame.find('沿用上周', '沿用上週', region=(.65, .86, .82, .99))
    if (schedule_headings and (fatigue_preview or schedule_button)
            or fatigue_preview and (schedule_button or last_week)):
        return '日程安排'
    if (frame.find('选择属于你的', region=(.025, .16, .47, .27))
            and frame.find('故事结局', region=(.14, .16, .47, .27))):
        return '选择故事结局'
    if frame.find('有顾客来啦', region=(.40, .12, .61, .22)) and frame.find(
            '顾客', '推荐', region=(.26, .22, .73, .31)):
        return '学院兼职点单'
    if frame.exact('获得', region=(.42, .20, .58, .31)) and (
            frame.find('点击空白处继续', region=(.36, .84, .64, .95))
            or frame.patch(.50, .18, .20, .04).max(axis=-1).mean() < 75):
        return '奖励结算'
    for category in REWARD_TYPES:
        if frame.find(category, region=(.025, .025, .22, .115)):
            if frame.find('进行中', '已领取', '领取', region=(.80, .16, .96, .95)) or frame.claimed_rewards():
                return category
    if (frame.find('故事结局', '结局达成', '达成结局', region=(.14, .06, .87, .72))
            and frame.exact('返回主界面', '返回首页', '返回标题画面', region=(.20, .70, .96, .99))):
        return '学年结局'
    if frame.find(NAME, region=(.69, .11, .99, .22)):
        return '活动页'
    if frame.find('档案读取', region=(.81, .48, .98, .61)) and frame.find(
            '常驻奖励', region=(.04, .70, .15, .86)):
        return '学院首页'
    if frame.find('学院手册', region=(.45, .19, .56, .24)) and frame.find(
            '档案存储', region=(.34, .84, .45, .92)):
        return '学院手册'
    if frame.find('快速跳过剧情至下一个选项', region=(.34, .37, .67, .49)):
        return '跳过剧情确认'
    if frame.find('本周尚未进行日程安排', region=(.34, .39, .67, .47)) and frame.find(
            '直接外出', region=(.34, .39, .67, .47)):
        return '尚未安排日程'
    outing_region = (.33, .39, .67, .47)
    if (frame.find(*(f'外出参加{name}' for name in REQUIRED_OUTINGS), region=outing_region)
            or (frame.find('是否外出', region=outing_region)
                and frame.find('本日剧情结束时返回主界面', region=(.30, .44, .70, .52)))):
        return '学院出行确认'
    if frame.find('结束今日的地图探索', region=(.32, .40, .68, .50)):
        return '校庆探索结束确认'
    if (frame.find('成人礼庆典', region=(.045, .175, .26, .321))
            and frame.find('中央广场', region=(.04, .145, .27, .257))
            and not frame.find('阶段目标', region=(.70, .12, .93, .19))):
        return '成人礼广场'
    if frame.find('选择该方向后', region=(.22, .36, .79, .46)) and frame.find(
            '最终目标', '检定考试', '学院徽记', region=(.20, .37, .80, .50)):
        return '学生组织确认'
    if (frame.find('特别刮奖', region=(.76, .11, .99, .20))
            and frame.find('奖励预览', region=(.84, .65, .99, .75))):
        return '校庆刮奖'
    finish = frame.patch(.512, .855, .16, .034)
    red, green, blue = np.moveaxis(finish, -1, 0)
    stamp = frame.patch(.657, .169, .078, .130)
    if ((blue > 55) & (blue-red > 20) & (blue-green > 10)).mean() > .70 and (
            frame.patch(.397, .66, .02, .05).min(axis=-1) > 215).mean() > .70 and (
            stamp.min(axis=-1) > 205).mean() > .30:
        return '校庆解谜结算'
    if frame.find('我的属性', region=(.82, .13, .97, .28)) and (
            frame.find('思维', region=(.86, .49, .95, .59))
            and any(frame.rows((.17, .60, .42, .70)))):
        return '校庆解谜'
    if frame.find('地点解锁', '功能解锁', '日程解锁', region=(.07, .31, .38, .43)) or (
            frame.find('可以前往', region=(.08, .43, .34, .53))
            and frame.find('确定', region=(.43, .70, .60, .80))):
        return '学院解锁提示'
    if frame.find('可以进行', '可以前往', '可以使用日程安排', '属性提升', '获得道具', '日程等级提升',
                  '历程节点', '已解锁', 'Lv.1', 'Lv.2', 'Lv.3', 'Lv.4',
                  region=(.23, .29, .77, .56)) and frame.find(
            '确认', '确定', region=(.47, .79, .59, .88)):
        return '学院通知'
    if (frame.find('新增物品', region=(.085, .23, .30, .31)) or frame.find(
            '好感度提升', region=(.30, .24, .52, .33))) and frame.find(
                '确定', region=(.47, .79, .59, .88)):
        return '学院通知'
    if frame.find('可快速前往学院商店', region=(.04, .065, .37, .115)):
        return '学院商店引导'
    if frame.find('可快速规划接下来一周', region=(.60, .66, .96, .73)):
        return '学院排课引导'
    if frame.find('本月总结', region=(.20, .06, .39, .13)) and frame.find(
            '进入下个月', region=(.80, .86, .95, .94)):
        return '学院月度总结'
    if frame.find('SOLAR-X.net', region=(.13, .04, .35, .085)):
        close = frame.patch(.835, .102, .018, .024)
        red, green, _ = np.moveaxis(close, -1, 0)
        if ((red > 135) & (red-green > 55)).mean() > .50:
            return '学院论坛'
    seal = frame.patch(.50, .586, .058, .095)
    red, green, blue = np.moveaxis(seal, -1, 0)
    if ((blue > 115) & (blue-red > 55) & (green-red > 35)).mean() > .74 and (
            frame.patch(.51, .47, .18, .026).min(axis=-1) > 207).mean() > .89 and (
            frame.patch(.405, .607, .045, .027).min(axis=-1) > 200).mean() > .86:
        return '未拆学院书信'
    if frame.find('课堂小动作', region=(.39, .15, .64, .22)):
        return '课堂小动作'
    if frame.find('特别慰问', region=(.40, .14, .61, .22)) and frame.find(
            '洛可可', region=(.24, .25, .74, .50)):
        return '特别慰问'
    if frame.find('委托目标', region=(.39, .56, .58, .65)) and frame.find(
            '委托奖励', region=(.64, .56, .77, .65)):
        return '特别委托'
    if frame.find('疲劳', '日程安排', '特别委托', '伙伴好感', '学院徽记', '学院商店',
                  region=(.066, .29, .38, .35)):
        close = frame.patch(.963, .225, .022, .036)
        if (close.min(axis=-1) > 213).mean() > .08:
            return '学院玩法说明'
    if (frame.patch(.52, .10, .08, .025).mean() > 199
            and frame.patch(.164, .16, .014, .025).mean() < 120
            and any(frame.rows((.23, .21, .75, .84)))):
        check = frame.patch(.895, .873, .04, .05)
        if frame.letter_finish_visible() or .15 < (check.min(axis=-1) > 182).mean() < .75:
            return '学院书信'
    if frame.find('倍速播放', region=(.86, .88, .99, .96)) and frame.find(
            '正在', '居家休息中', '暑期休憩中', region=(.35, .87, .70, .96)):
        return '行动结算'
    star = frame.patch(.50, .973, .023, .042)
    if (frame.patch(.48, .29, .45, .16).mean() < 25
            and .05 < (star.min(axis=-1) > 190).mean() < .55
            and any(len(normalized(row.text)) >= 5 for row in frame.rows((.20, .43, .81, .58)))):
        return '学院旁白'
    if frame.find('加速', region=(.86, .895, .98, .982)) or (
            frame.exact('Ctrl', region=(.90, .877, .95, .920))
            and frame.exact('Tab', region=(.79, .067, .832, .102))) or frame.story_choice():
        return '学院剧情'
    if (frame.exact('Tab', region=(.79, .067, .832, .102))
            and frame.patch(.34, .81, .02, .016).mean() > 150
            and any(frame.rows((.25, .86, .75, .945)))):
        return '学院剧情'
    # Some map tutorials use the same dialogue box without the story toolbar.
    advance = frame.patch(.773, .964, .017, .015)
    if (.20 < (advance.max(axis=-1) < 85).mean() < .62
            and frame.patch(.752, .964, .019, .012).mean() > 193
            and any(frame.rows((.26, .84, .756, .946)))):
        return '学院说明'
    if frame.find('确认执行', region=(.40, .68, .68, .93)) and frame.find(
            '占用', '属性成长', region=(.40, .25, .68, .55)):
        return '行动确认'
    if frame.find('疲劳值过高', region=(.40, .70, .66, .82)):
        return '疲劳过高'
    if frame.find('阶段目标', '段目标', region=(.70, .12, .93, .19)) or (
            frame.date() and frame.find('角色档案', region=(.19, .70, .29, .81))
            and frame.find('个人背包', region=(.19, .86, .29, .95))):
        if frame.find('个人背包', region=(.48, .04, .66, .11)) and (
                festival_map(frame)
                or frame.find('全国大赛预选', '全国大赛总决赛', '全国大赛决赛', region=(.72, .18, .98, .29))
                or frame.find('回家', '中央广场', '理科教室', '学院商店', '教学楼',
                              region=(.21, .21, .99, .97))):
            return '学院地图'
        if frame.find('角色档案', '个人背包', region=(.19, .67, .29, .96)):
            return '学院宿舍'
    if frame.find('赠送礼物', '邀约出行', region=(.18, .29, .44, .66)) or (
            frame.find('教室', '操场', '中央广场', '学生理事会', '社团联合', region=(.035, .13, .26, .25))
            and frame.find('占用', '校园清洁', region=(.75, .37, .99, .66))):
        return '学院地点'
    return None


class RewardReview:
    """Scan both lists from top to bottom, tracking observed task states."""

    def __init__(self):
        self.checked = set()
        self.pending = {}
        self.rows = {}
        self.category = None
        self.previous = None
        self.unchanged = 0
        self.seek_top = True
        self.claim_clicked = False
        self.complete = set()
        self.expired = set()
        self.counts = {}
        self.handbook_badge_seen = False
        self.handbook_first_check = False
        self.start_next_year = False
        self.shop_remaining = None
        self.previous_year_goals = None
        self.commission_progress = 0
        self.scroll_recovery_used = False
        self.scroll_steps = 0
        self.permanent_rescans = 0

    def finished(self):
        return ('常驻奖励' in self.complete
                and ('限时奖励' in self.complete or '限时奖励' in self.expired))

    def reward_progress(self, category):
        observed = self.rows.get(category, {})
        keys = PERMANENT_TITLES if category == '常驻奖励' else observed
        observed_claims = sum(observed.get(title) == '已领取' for title in keys)
        count = observed_claims if category == '常驻奖励' else self.counts.get(category, observed_claims)
        return f'{count}/{REWARD_TOTALS[category]}'

    def outstanding_goals(self):
        return frozenset(self.pending.get('常驻奖励', ())), self.commission_progress

    def companion_goal(self):
        pending = self.pending.get('常驻奖励', ())
        return next((name for name, (ending, _, _) in COMPANION_ROUTES.items()
                     if any(ending in item for item in pending)), None)

    def prepare_next_year(self):
        if self.start_next_year:
            return
        self.checked.clear()
        self.category = None
        self.start_next_year = True

    def handbook_action(self, frame, *, inspect_permanent=False):
        has_badge = frame.red_badge((.949, .025, .977, .076))
        if (inspect_permanent and not self.handbook_first_check
                and '常驻奖励' not in self.checked and '常驻奖励' not in self.complete):
            self.handbook_badge_seen = has_badge
            return Action('打开学院手册核对常驻奖励', frame.point(.954, .068))
        if not has_badge:
            self.handbook_badge_seen = False
        elif not self.handbook_badge_seen:
            self.handbook_badge_seen = True
            self.checked.clear()
            self.category = None
            return Action('打开学院手册领取奖励', frame.point(.954, .068))
        return None

    def read_counters(self, frame, page):
        start, end = (.265, .34) if page == '活动页' else (.045, .16)
        for row in frame.rows((start, .42, end, .98)):
            if match := re.search(r'(?<!\d)(\d{1,2})\s*[/／]\s*(1[45])(?!\d)', row.text):
                value, total = map(int, match.groups())
                if value <= total:
                    self.counts[REWARD_TYPES[total-14]] = value

    def _permanent_titles(self, frame):
        titles = {}
        for row in frame.rows((.40, .154, .654, .941)):
            source = normalized(row.text)
            if not re.search(r'[\u4e00-\u9fff]{4}', source):
                continue
            if title := next((label for label, pattern in PERMANENT_REWARDS
                              if re.search(pattern, source)), None):
                titles[title] = row.center[1] / frame.image.height
        return tuple((y, title) for title, y in titles.items())

    def _permanent_scroll(self, frame, tasks, states):
        top, bottom, x = .150, .940, .957
        strip = frame.patch(x, (top+bottom)/2, .0026, bottom-top)
        red, green, blue = np.median(strip, axis=1).T
        highlights = (red > 165) & (green > 197) & (blue > 192) & (green-red > 10)
        spans = np.flatnonzero(np.diff(np.r_[False, highlights, False])).reshape(-1, 2)
        start, stop = max(spans, key=lambda span: span[1]-span[0], default=(0, 0))
        thumb = (top+start/frame.image.height, top+stop/frame.image.height)
        identified = thumb[1]-thumb[0] > .075
        signature = tuple(round(pos, 3) for pos in thumb) if identified else (tasks, tuple(states))
        self.unchanged = self.unchanged+1 if signature == self.previous else 0
        self.previous = signature
        if identified:
            if self.seek_top and thumb[0] > top+.025:
                if self.unchanged >= 2:
                    y = sum(thumb)/2
                    return Action('将常驻奖励滚动条拖回顶部', frame.point(x, y),
                                  drag_to=frame.point(x, y-(thumb[0]-top)))
                return Action('返回常驻奖励顶部', frame.point(x, top+.009))
            self.seek_top = False
            if thumb[1] >= bottom-.018:
                return None
            if self.unchanged >= 2:
                # If a track click is ignored, drag the measured thumb by a
                # shorter increment to keep adjacent screens overlapping.
                y = sum(thumb)/2
                return Action('拖动常驻奖励滚动条', frame.point(x, y),
                              drag_to=frame.point(x, y+min(.15, bottom-thumb[1])))
            return Action('查看下一页常驻奖励', frame.point(x, min(bottom-.009, thumb[1]+.080)))
        self.seek_top = False
        if self.unchanged >= 2:
            if PERMANENT_TITLES <= self.rows['常驻奖励'].keys():
                return None
            raise TaskNeedsReview('常驻奖励滚动条未识别，已保留列表，方便核对漏项。')
        return Action('向下核对常驻奖励', frame.point(.865, .55), -360)

    def next(self, frame, page, statuses=None):
        if page not in REWARD_TYPES:
            return None
        if self.category != page:
            self.category = page
            self.previous = None
            self.unchanged = 0
            self.seek_top = True
            self.scroll_recovery_used = False
            self.scroll_steps = 0
            self.permanent_rescans = 0
            self.rows[page] = {}
        if statuses is None:
            statuses = list(frame.rows((.80, .17, .95, .938)))
        statuses = [*statuses, *frame.claimed_rewards()]
        for status in statuses:
            if normalized(status.text) in ('领取', '领取奖励', '可领取'):
                self.claim_clicked = True
                self.unchanged = 0
                self.scroll_steps = 0
                return control(status)
        self.claim_clicked = False
        if page == '限时奖励':
            for row in frame.rows((.72, .82, .80, .92)):
                match = re.search(r'(?<!\d)(\d{1,2})\s*[/／]\s*14(?!\d)', row.text)
                if match and int(match[1]) <= 14:
                    self.counts[page] = int(match[1])
            shop = frame.find('购买商品3次', region=(.39, .16, .66, .72))
            if shop:
                y = shop.center[1]/frame.image.height
                for row in frame.rows((.39, y+.024, .52, y+.064)):
                    if match := re.search(r'([0-3])\s*[/／]\s*3', row.text):
                        self.shop_remaining = 3-int(match[1])
                        break
            if self.counts.get(page) == 14 and any(
                    normalized(row.text) == '已领取'
                    for row in statuses if row.center[1] >= frame.image.height*.78
            ):
                self.complete.add(page)
                return Action('关闭限时奖励', frame.point(.954, .068))

        # The left edge of each card contains its condition and progress. The
        # fixed graduation-stamp card sits below the limited scrollable list.
        bottom = .744 if page == '限时奖励' else .93
        tasks = self._permanent_titles(frame) if page == '常驻奖励' else tuple(
            (round(box.center[1]/frame.image.height, 2), normalized(box.text))
            for box in frame.rows((.40, .17, .645, bottom))
            if len(normalized(box.text)) >= 4 and re.search(r'[\u4e00-\u9fff]', box.text))
        if not tasks and page != '常驻奖励':
            return None
        complete = []
        for status in statuses:
            state = normalized(status.text)
            if not tasks or state not in ('进行中', '未完成', '已领取', '已完成'):
                continue
            y = status.center[1]/frame.image.height
            nearest = min(tasks, key=lambda task: abs(task[0] - (y-.012)))
            if abs(nearest[0]-y) < .043:
                self.rows[page][nearest[1]] = state
            complete.append(state)
        if page == '常驻奖励':
            for y, title in tasks:
                if title != '完成2个特别委托':
                    continue
                for row in frame.rows((.40, y+.026, .512, y+.064)):
                    if match := re.fullmatch(r'([0-2])\s*[/／]\s*2', row.text.strip()):
                        self.commission_progress = max(self.commission_progress, int(match[1]))
            self.scroll_steps += 1
            if self.scroll_steps > 20:
                raise TaskNeedsReview('常驻奖励列表滚动后未能到达底部，请查看当前画面。')
            if action := self._permanent_scroll(frame, tasks, complete):
                return action
            observed = self.rows[page]
            missing = [title for title, _ in PERMANENT_REWARDS if title not in observed]
            if missing:
                if self.permanent_rescans:
                    raise TaskNeedsReview('常驻奖励未核对到：' + '、'.join(missing) + '。')
                self.permanent_rescans += 1
                self.seek_top = True
                self.unchanged = 0
                self.previous = None
                return Action('重新从顶部核对常驻奖励', frame.point(.957, .159))
            self.checked.add(page)
            self.pending[page] = tuple(title for title, state in observed.items()
                                       if state in ('进行中', '未完成', '已完成'))
            if all(observed.get(title) == '已领取' for title in PERMANENT_TITLES):
                self.complete.add(page)
                self.counts[page] = REWARD_TOTALS[page]
            return Action('关闭常驻奖励', frame.point(.954, .068))
        rail_bottom = .734 if page == '限时奖励' else .937
        rail = frame.patch(.957, (.148+rail_bottom)/2, .0026, rail_bottom-.148)
        red, green, blue = np.median(rail, axis=1).T
        thumb = np.nonzero((red > 158) & (green > 188) & (blue > 185) & (abs(green-blue) < 30))[0]
        position = int(thumb[0]) if thumb.size > frame.image.height*.05 else None
        if self.seek_top and position is not None and position > frame.image.height*.023:
            if position != self.previous:
                self.previous = position
                return Action(f'返回{page}列表顶部', frame.point(.865, .55), 1200)
        self.seek_top = False
        signature = ('滚动条', position) if position is not None else (tasks, tuple(complete))
        self.unchanged = self.unchanged+1 if signature == self.previous else 0
        self.previous = signature
        if self.unchanged >= 2:
            thumb_bottom = .148 + (thumb[-1] + 1) / frame.image.height if position is not None else None
            if thumb_bottom is not None and thumb_bottom < rail_bottom-.035 and not self.scroll_recovery_used:
                self.scroll_recovery_used = True
                self.unchanged = 0
                x = .957
                y = .148 + (thumb[0] + thumb[-1]) / (2 * frame.image.height)
                return Action(f'拖动{page}滚动条', frame.point(x, y), drag_to=frame.point(x, y+.13))
            self.checked.add(page)
            self.pending[page] = tuple(title for title, state in self.rows.get(page, {}).items()
                                       if state in ('进行中', '未完成'))
            observed = self.rows.get(page, {})
            all_claimed = (len(observed) >= REWARD_TOTALS[page]
                           and all(state == '已领取' for state in observed.values()))
            if all_claimed:
                if page != '限时奖励' or any(
                    normalized(row.text) == '已领取'
                    for row in statuses if row.center[1] >= frame.image.height*.78
                ):
                    self.complete.add(page)
                    self.counts[page] = REWARD_TOTALS[page]
            return Action(f'关闭{page}', frame.point(.954, .068))
        self.scroll_steps += 1
        if self.scroll_steps >= 25:
            raise TaskNeedsReview(f'{page}列表反复滚动仍未到达底部，请查看当前画面。')
        return Action(f'向下核对{page}', frame.point(.865, .55), -360)


class EndingCheckpoint:
    """Keep the final-day archive in a confirmed empty manual slot."""

    def __init__(self):
        self.slot = None
        self.saved = False
        self.save_requested = False
        self.confirm_sent = False
        self.replay_requested = False
        self.load_selected = False
        self.alternate = False

    def request_alternate(self):
        if self.saved and not self.alternate:
            self.replay_requested = True
        return self.replay_requested

    def slot_date(self, frame):
        x, y = self.slot
        return frame.exact('12/02', '12／02', region=(x-.19, y-.052, x-.098, y+.052))

    def next(self, frame, page):
        if self.replay_requested and page == '学院首页':
            return control(frame.find('档案读取', region=(.78, .45, .99, .65)))
        if self.replay_requested and page == '学院宿舍':
            return Action('打开学院手册读取结局存档', frame.point(.954, .068))
        if self.replay_requested and page == '学院手册':
            return control(frame.find('档案读取', region=(.46, .84, .55, .92)))
        if self.replay_requested and page == '档案读取' and self.slot_date(frame):
            self.load_selected = True
            return Action('读取 12 月 2 日结局存档', frame.point(*self.slot))
        if page == '确认读取存档' and self.load_selected:
            confirm = frame.exact('确认', '确定', region=(.60, .77, .81, .89))
            if confirm:
                return Action('确认读取结局存档', confirm.center)
        if page == '结局存档提醒':
            return control(frame.exact('确认', region=(.47, .79, .60, .88)))
        if page == '结局分流' and not self.saved:
            self.save_requested = True
            label = '打开学院手册核对结局存档' if self.confirm_sent else '打开学院手册保存结局存档'
            return Action(label, frame.point(.954, .068))
        if self.save_requested and not self.saved and page == '学院手册':
            return control(frame.find('档案存储', region=(.34, .84, .45, .92)))
        if page == '确认写入存档' and self.slot is not None and not self.saved:
            if confirm := frame.exact('确认', region=(.63, .77, .80, .89)):
                self.confirm_sent = True
                return control(confirm)
        if page != '档案存储':
            return None
        if self.slot is not None:
            if self.saved or self.slot_date(frame):
                self.saved = True
                return Action('已核对 12 月 2 日存档', frame.point(.954, .068))
            return None
        if not (frame.exact('自动存档', region=(.40, .20, .50, .27))
                and frame.exact('12/02', '12／02', region=(.11, .27, .20, .325))):
            return None
        empty = sorted((row for row in frame.rows((.23, .23, .77, .86))
                        if normalized(row.text) == '暂无存档'), key=lambda row: (row.center[1], row.center[0]))
        for row in empty:
            x, y = row.center[0]/frame.image.width, row.center[1]/frame.image.height
            if x < .45 and y < .38:
                continue
            self.slot = x, y
            return Action('将 12 月 2 日写入空白存档位', row.center)
        raise TaskNeedsReview('没有空白存档位，已停在结局前的档案存储界面。')

    def mark_load_confirmed(self):
        self.alternate = True
        self.replay_requested = False
        self.load_selected = False


def _overview_action(frame, page, rewards):
    if page == '学院手册':
        rewards.handbook_first_check = True
    rewards.read_counters(frame, page)
    if frame.find('限时奖励已结束', '限时奖励已过期', region=(0, .15, .99, .94)):
        rewards.expired.add('限时奖励')
        rewards.shop_remaining = None
    overview_region = (.045, .40, .37, .95)
    for category, region in zip(REWARD_TYPES, REWARD_BADGE_REGIONS[page]):
        if category in rewards.complete or category in rewards.expired:
            continue
        if category not in rewards.checked and (
                category == '常驻奖励' or '常驻奖励' in rewards.complete
                or frame.red_badge(region) or rewards.counts.get(category) in (13, 14)):
            if box := frame.find(category, region=overview_region):
                return Action(category, box.center)
    if page == '活动页':
        return control(frame.find('前往第二索拉学院', region=(.77, .86, .98, .97)))
    if page == '学院手册':
        return Action('返回学院日程', frame.point(.954, .068))
    resume = frame.find('继续旅程', region=(.73, .80, .96, .93))
    new_year = frame.find('开始新学期', region=(.77, .62, .98, .76))
    if rewards.start_next_year and new_year:
        goals = rewards.outstanding_goals()
        if goals[0] and rewards.previous_year_goals == goals:
            outstanding = rewards.pending['常驻奖励']
            raise TaskNeedsReview('上一学年未推进剩余常驻奖励：' + '、'.join(outstanding) + '。')
        return control(new_year)
    if not resume and frame.red_badge((.876, .805, .909, .849)):
        return Action('继续旅程', frame.point(.81, .86))
    return control(resume or new_year)


def shop_action(frame, balance):
    if balance is None:
        return None
    candidates = []
    for x in (.303, .424, .544, .664):
        for y in (.487, .776):
            price_area = frame.patch(x+.008, y, .075, .025)
            if (price_area.min(axis=-1) > 220).mean() < .55:
                continue
            for row in frame.rows((x-.008, y-.028, x+.055, y+.028)):
                price = re.search(r'(?<![0-9])([1-9][0-9]{2,5})$', row.text)
                if price and int(price[1]) <= balance:
                    candidates.append((int(price[1]), y, x))
    if not candidates:
        return Action('关闭暂无可购商品的学院商店', frame.point(.954, .068))
    _, y, x = min(candidates)
    red, green, blue = np.moveaxis(frame.patch(x-.057, y-.080, .012, .11), -1, 0)
    selected = ((red > 218) & (green > 190) & (blue < 162)).mean() > .12
    buy = frame.exact('购买', region=(.78, .86, .93, .93))
    if selected and buy:
        return control(buy)
    return Action('选择价格最低的可购商品', frame.point(x, y-.1))


def _plus_button(frame, row):
    """Locate the plus on the same card, using its bright cross on blue or green."""
    y = row.center[1]/frame.image.height
    x0, y0 = frame.point(.864, y-.019)
    x1, y1 = frame.point(.946, y+.045)
    patch = np.asarray(frame.image.crop((x0, y0, x1, y1)), dtype=np.int16)
    bright = (patch[:, :, :2].min(axis=-1) > 180) & (patch[:, :, 2] > 95)
    arm = max(3, round(frame.image.width*.005))
    h, w = bright.shape
    center = bright[arm:h-arm, arm:w-arm]
    cross = center.copy()
    for offset in (-arm, -arm//2, arm//2, arm):
        cross &= bright[arm+offset:h-arm+offset, arm:w-arm]
        cross &= bright[arm:h-arm, arm+offset:w-arm+offset]
    cross &= ~(bright[:h-2*arm, :w-2*arm] | bright[:h-2*arm, 2*arm:]
               | bright[2*arm:, :w-2*arm] | bright[2*arm:, 2*arm:])
    ys, xs = np.nonzero(cross)
    if xs.size:
        return x0+arm+round(float(np.median(xs))), y0+arm+round(float(np.median(ys)))
    return None


def schedule_action(frame, pending, organizations=(), *, companion=None):
    schedule = frame.find('执行日程', '保存日程', '執行日程', region=(.79, .89, .99, .99))
    empty = tuple(row for row in frame.rows((.08, .28, .34, .77))
                  if '暂无安排' in row.text or '暫無安排' in row.text)
    if not empty:
        return control(schedule)
    fatigue = frame.fatigue()
    if fatigue is None:
        return None
    day_open = any(row.center[0] < frame.image.width*.22 for row in empty)
    red, green, blue = np.moveaxis(frame.patch(.653, .154, .034, .037), -1, 0)
    hourglass = (red > 168) & (green > 120) & (red-green > 13) & (green-blue > 23)
    has_commissions = hourglass.mean() > .16
    commission_selected = has_commissions and frame.patch(.633, .153, .012, .012).mean() > 190
    labels = (('居家休息',) if fatigue >= 52 else
              ('前台收银', '前臺收銀', '点单服务', '點單服務') if day_open else
              ('课堂助教', '进阶理科课程', '理科课程', '理組課程', '协助训练', '文科课程', '文組課程'))
    if fatigue < 52 and not day_open and organizations:
        labels = tuple(label for organization in organizations for label in ORGANIZATION_ACTIVITIES[organization]) + labels
    task_open = not pending or any('委托' in task for task in pending)
    if fatigue < 52 and task_open:
        commission_detail = any('待执行次数' in normalized(row.text) or '待執行次數' in normalized(row.text)
                                for row in frame.rows((.40, .30, .64, .68)))
        if commission_selected or commission_detail:
            existing = tuple(normalized(row.text) for row in frame.rows((.095, .25, .244, .77)))
            for row in frame.rows((.675, .212, .85, .83)):
                title = normalized(row.text)
                if len(title) < 4 or any(SequenceMatcher(None, title, entry).ratio() >= .78
                                         for entry in existing):
                    continue
                if point := _plus_button(frame, row):
                    return Action(f'安排{row.text}', point)
        elif has_commissions and any('特别委托' in task for task in pending):
            return Action('打开特别委托日程', frame.point(.653, .153))
    course_tab = .653 + (.060 if has_commissions else 0)
    if fatigue < 52 and not day_open and companion and not organizations:
        preferred = COMPANION_COURSES[companion]
        if (frame.patch(course_tab, .135, .026, .004).mean() < 180
                and not any(frame.find(label, region=(.66, .212, .87, .83)) for label in preferred)):
            return Action('切换到培养相伴结局的课程', frame.point(course_tab, .153))
        labels = preferred + labels
    for label in labels:
        row = frame.find(label, region=(.66, .212, .87, .83))
        if row and (point := _plus_button(frame, row)):
            return Action(f'安排{row.text}', point)
    if fatigue < 52 and day_open and task_open and has_commissions and not commission_selected:
        return Action('打开特别委托日程', frame.point(.653, .153))
    tab = (.773 if fatigue >= 52 else .713 if day_open else .653) + (.060 if has_commissions else 0)
    selector = frame.patch(tab, .135, .026, .004)
    # A selected tab has a light tab body, so re-clicking it cannot reveal more.
    if selector.size and selector.mean() < 180:
        return Action('切换日程分类', frame.point(tab, .153))
    return control(schedule) if frame.find('沿用上周', '沿用上週', region=(.64, .89, .83, .994)) else None


def academy_card_enabled(frame, row):
    y = row.center[1]/frame.image.height
    body = frame.patch(.56, y, .038, .021)
    arrow = frame.patch(.469, y, .031, .041)
    red, green, blue = np.moveaxis(arrow, -1, 0)
    return (body.min(axis=-1) > 175).mean() > .8 and (
        (green > 125) & (green-red > 13) & (green-blue > 26)).mean() > .13


def academy_card_choice(frame):
    """Find the first ordinary dialogue card by its pale body and green arrow."""
    question = list(frame.rows((.42, .12, .97, .42)))
    rows = list(frame.rows((.52, .34, .94, .83)))
    prompt = ''.join(normalized(row.text) for row in question)
    answer_region = (.52, .34, .94, .93)
    # Resolve the final exam before the generic first-enabled-card fallback.
    if '反射角' in prompt and ('反射' in prompt or '介质' in prompt):
        return control(frame.exact('入射角', region=answer_region))
    if '资料' in prompt and ('分类' in prompt or '分为' in prompt or '文献' in prompt):
        for row in frame.rows(answer_region):
            answer = normalized(row.text)
            if re.fullmatch(r'(一手资料二手资料|一次资料二次资料)', answer):
                return control(row)
    if '声音' in prompt or '音色' in prompt:
        for row in frame.rows(answer_region):
            if normalized(row.text) in ('音的高低音的大小', '声音的高低声音的大小', '音高音量'):
                return control(row)
    if '乐器' in prompt and any(cue in prompt for cue in ('分类', '属于', '类别')):
        if answer := frame.exact('打击乐器', region=answer_region):
            return control(answer)
    if '正方形' in prompt and '面积' in prompt and (answer := frame.exact('4倍', '四倍', region=answer_region)):
        return control(answer)
    if '观察规律' in prompt and all(number in prompt for number in ('16', '36')):
        return control(frame.exact('25', region=answer_region))
    if '12分钟' in prompt and ('8楼' in prompt or '8层' in prompt):
        return control(frame.exact('28分钟', '28', region=answer_region))
    for label in ('人的判断、感受或立场', '斜边的平方', '两者相同', '舞台呈现更加生动',
                  '传达情感与思想', '传递情感与思想', '表达情感和思想'):
        if question and (answer := frame.find(label, region=answer_region)):
            return control(answer)
    card_region = (.53, .36, .93, .83)
    train = frame.find('之前在列车上', '昨天在列车上', '昨天在火车上', region=card_region)
    if train and academy_card_enabled(frame, train):
        return control(train)
    ambition = frame.find('显赫的名望与雄厚的财力', region=card_region)
    if ambition:
        if academy_card_enabled(frame, ambition):
            return control(ambition)
        studies = frame.find('学业的追求与逻辑的锻炼', region=(.53, .30, .93, .45))
        if studies and academy_card_enabled(frame, studies):
            return control(studies)
    council = frame.find('加入学生理事会', region=card_region)
    both = frame.find('同时加入', region=card_region)
    if question and council and both:
        return control(both if academy_card_enabled(frame, both) else council)
    if not question or any(re.search('结局|毕业|加入|组织|存档|重开|原本的世界|花费',
                                     row.text) for row in question + rows):
        return None
    cards = []
    for row in rows:
        if len(normalized(row.text)) < 2 or re.fullmatch(
                '(知识|思维|艺术|体魄|情感|人气)[A-D]', normalized(row.text), re.IGNORECASE):
            continue
        if academy_card_enabled(frame, row):
            cards.append(row)
    if cards and len(rows) >= 2:
        return control(min(cards, key=lambda row: row.center[1]))
    return None


def secret_event_choice(frame):
    if not frame.find('黑暗沉重的秘密', region=(.39, .09, .65, .19)):
        return None
    options = []
    for label, top, bottom in (
        ('接过试卷', .58, .65),
        ('求老师放过自己', .71, .79),
        ('鏖战巨大沙虫', .84, .92),
    ):
        if row := frame.find(label, region=(.27, top, .70, bottom)):
            y = row.center[1] / frame.image.height
            border = frame.patch(.272, y, .012, .057)
            red, green, blue = np.moveaxis(border, -1, 0)
            highlighted = ((red > 210) & (green > 192) & (blue < 150)).mean() > .12
            if highlighted:
                return Action('确认当前事件选项', row.center, key='F')
            options.append(row)
    return control(options[0]) if options else None


def playable_action(frame, page, festival=None, *, skip_commission=False, ceremony_draw_done=False,
                    alternate_ending=False, companion=None, aim_commissions=False):
    """Choose the next action from the current academy screen."""
    if companion and page in (None, '学院说明', '学院剧情'):
        for label in companion_choices(companion):
            card = frame.exact(label, region=(.53, .31, .96, .87))
            if card and academy_card_enabled(frame, card):
                return control(card)
    if event_choice := secret_event_choice(frame):
        return event_choice
    if page == '学年总结' and frame.story_skip_visible(gap_threshold=190):
        return Action('跳过学年总结', frame.point(.954, .068))
    if page == '新学期提示':
        return control(frame.exact('确认', region=(.47, .79, .60, .88)))
    if page == '守岸人后日谈提示':
        return control(frame.exact('确认', '确定', region=(.45, .79, .60, .88)))
    if page is None and frame.find('周年校庆', region=(.40, .17, .95, .30)):
        return control(frame.find('百年校史与教学理念', region=(.57, .33, .91, .45)))
    if page is None and frame.find('收到成片', region=(.40, .28, .98, .39)):
        for label in ('尽快准备备案', '选择相信小克'):
            card = frame.find(label, region=(.53, .45, .95, .80))
            if card and academy_card_enabled(frame, card):
                return control(card)
        return academy_card_choice(frame)
    if page is None and frame.find('时间和人手', region=(.40, .22, .98, .33)):
        return control(frame.find('再想想办法', region=(.55, .70, .95, .81)))
    if page is None and frame.find('有什么评价', region=(.40, .22, .98, .34)):
        return control(frame.find('很有意思', region=(.55, .70, .95, .81)))
    if page is None and frame.find('添加什么配料', region=(.40, .12, .99, .26)):
        return control(frame.find('新鲜香柠草', region=(.55, .79, .95, .88)))
    if page is None and frame.find('第二款配料', region=(.40, .22, .98, .35)):
        return control(frame.find('木莲', region=(.55, .70, .95, .81)))
    if page is None and frame.find('力度', region=(.40, .19, .98, .29)):
        return control(frame.find('温柔的摇晃', region=(.55, .33, .95, .41)))
    if page is None and frame.find('理事会魔法', region=(.40, .30, .98, .43)):
        return control(frame.find('菲比魔法', region=(.55, .48, .95, .58)))
    if page is None and frame.find('杀手锏', region=(.40, .23, .98, .33)):
        return control(frame.find('分内之事', region=(.55, .39, .95, .48)))
    if page is None and (card := academy_card_choice(frame)):
        return card
    if page is None and frame.find('中央广场', region=(.04, .14, .27, .25)) and frame.find(
            '特别刮奖', region=(.70, .43, .98, .57)):
        return Action('离开校庆广场', frame.point(.954, .068))
    if page == '学院兼职点单':
        prompt = ''.join(normalized(row.text) for row in frame.rows((.25, .22, .76, .32)))
        labels = ()
        if any(cue in prompt for cue in ('口味刺激', '重口味', '香辣')):
            labels = ('冒菜',)
        elif any(cue in prompt for cue in ('清淡', '蔬菜', '爽口')):
            labels = ('沙拉',)
        elif any(cue in prompt for cue in ('冰凉', '甜品', '解暑')):
            labels = ('冰激凌', '冰淇淋')
        if labels and (answer := frame.find(*labels, region=(.28, .55, .72, .85))):
            y = answer.center[1]/frame.image.height
            red, green, blue = np.moveaxis(frame.patch(.280, y, .012, .074), -1, 0)
            selected = ((red > 210) & (green > 190) & (blue < 155)).mean() > .12
            return Action(answer.text, answer.center, key='F' if selected else '')
        return Action('确认当前点单选项', frame.point(.72, .58), key='F')
    if page == '奖励结算':
        return Action('点击空白处继续', frame.point(.28, .91))
    if page in ('跳过剧情确认', '学院出行确认', '校庆探索结束确认', '学生组织确认'):
        confirm = frame.exact('确认', region=(.63, .77, .80, .89))
        if confirm:
            return control(confirm)
        button = frame.patch(.69, .835, .17, .032)
        if (button.min(axis=-1) > 209).mean() > .75:
            return Action('确认', frame.point(.69, .835))
        return None
    if page == '尚未安排日程':
        cancel = frame.exact('取消', region=(.19, .79, .43, .87))
        return Action('返回安排本周日程', cancel.center) if cancel else None
    if page == '校庆解谜':
        selected = frame.patch(.153, .682, .009, .055)
        if (selected[:, :, 0] > 215).mean() > .60:
            return Action('确认校庆解谜', frame.point(.27, .66))
        return Action('选中校庆解谜', frame.point(.39, .66))
    if page == '校庆解谜结算':
        return Action('完成校庆解谜', frame.point(.512, .856))
    if page == '结局分流':
        region = (.54, .41, .94, .71)
        for label in ('休息一下再回去', '回家吧'):
            card = frame.find(label, region=region)
            if card and academy_card_enabled(frame, card):
                return control(card)
        return None
    if page == '守岸人结局选项':
        if not alternate_ending:
            for row in frame.rows((.57, .57, .93, .67)):
                if academy_card_enabled(frame, row):
                    return Action('回到原本的世界', row.center)
        departure = frame.find('什么时候离开小镇', region=(.53, .43, .94, .55))
        return control(departure)
    if page == '校庆刮奖':
        return Action('关闭特别刮奖', frame.point(.942, .068))
    if page == '成人礼广场':
        if not ceremony_draw_done:
            draw = frame.find('幸运抽赏', region=(.74, .41, .96, .60))
            if draw:
                return Action('打开幸运抽赏', frame.point(.829, .515))
            # The right-hand card is sometimes omitted by full-frame OCR.
            card = frame.patch(.83, .515, .22, .06)
            if (card.min(axis=-1) > 190).mean() > .55:
                return Action('打开幸运抽赏', frame.point(.829, .515))
        return Action('返回成人礼地图', frame.point(.954, .068))
    if page == '成人礼抽赏':
        draw = frame.exact('试试手气', region=(.78, .80, .94, .885))
        if not ceremony_draw_done and draw and frame.red_badge((.938, .79, .964, .83)):
            return control(draw)
        return Action('关闭成人礼抽赏', frame.point(.942, .068))
    if page == '成人礼付费刮奖确认':
        cancel = frame.exact('取消', region=(.19, .79, .43, .87))
        return Action('跳过消耗徽记的刮奖', cancel.center) if cancel else None
    if page == '成人礼刮奖卡':
        return Action('跳过刮奖动画', frame.point(.934, .060))
    if page == '成人礼刮奖结果':
        return Action('关闭刮奖结果', frame.point(.942, .060))
    if page == '学院解锁提示':
        return control(frame.find('确定', region=(.43, .70, .60, .80)))
    if page == '学院通知':
        return control(frame.find('确认', '确定', region=(.47, .79, .59, .88)))
    if page == '学院商店引导':
        return control(frame.find('学院商店新品上架', region=(.04, .15, .22, .21)))
    if page == '学院排课引导':
        return Action('打开日程安排', frame.point(.80, .92))
    if page == '学院月度总结':
        return control(frame.find('进入下个月', region=(.80, .86, .95, .94)))
    if page == '学院论坛':
        like = frame.patch(.77, .875, .028, .025)
        red, _, blue = np.moveaxis(like, -1, 0)
        if ((blue > 120) & (blue-red > 32)).mean() > .60:
            return Action('点赞学院动态', frame.point(.81, .875))
        return Action('关闭学院论坛', frame.point(.856, .096))
    if page == '课堂小动作':
        return control(frame.find('如实坦白', region=(.29, .53, .70, .65)))
    if page == '特别慰问':
        return control(frame.find('实话实说', region=(.25, .77, .70, .85)))
    if page == '特别委托':
        region = (.47, .87, .92, .97)
        if submit := frame.exact('提交委托', region=region):
            return control(submit)
        if frame.commission_blocked():
            return Action('委托条件未达标，返回地点', frame.point(.954, .068))
        return control(frame.exact('接取委托', region=region))
    if page == '学院书信':
        if frame.letter_finish_visible():
            return Action('结束阅读书信', frame.point(.895, .873), key='SPACE')
        for counter in frame.rows((.46, .87, .54, .93)):
            match = re.fullmatch(r'(\d+)[/／](\d+)', counter.text)
            if match and match[1] == match[2]:
                return Action('结束阅读书信', frame.point(.895, .873), key='SPACE')
        return Action('继续阅读书信', frame.point(.895, .873))
    if page == '未拆学院书信':
        return Action('拆开学院书信', frame.point(.486, .619))
    if page == '学院玩法说明':
        return Action('关闭学院玩法说明', frame.point(.963, .225))
    if page == '课题攻略':
        return Action('关闭课题攻略', frame.point(.804, .194))
    if page in ('课题清单', '学院历程'):
        return Action(f'关闭{page}', frame.point(.954, .068))
    if page == '学院说明':
        return frame.story_advance('继续学院说明')
    if page == '学院旁白':
        return Action('继续学院旁白', frame.point(.50, .973))
    if page == '行动结算':
        speed = frame.patch(.923, .865, .054, .026)
        if (speed[:, :, 1] > speed[:, :, 2]+45).mean() < .12:
            return Action('开启倍速播放', frame.point(.923, .865))
        return None
    if page == '学院剧情':
        if card := academy_card_choice(frame):
            return card
        if choice := frame.story_choice(companion):
            return choice
        if any(row.text for row in frame.rows((.74, .39, .975, .73))
               if re.search(r'[\u4e00-\u9fff]{2}', row.text)):
            return None
        if frame.story_skip_visible():
            return Action('跳过至下一个选项', frame.point(.954, .068))
        if any(frame.rows((.23, .80, .79, .95))):
            return frame.story_advance('推进学院剧情')
        return None
    if page == '行动确认':
        return control(frame.find('确认执行', region=(.40, .68, .68, .93)))
    if page == '疲劳过高':
        return Action('返回地图休息', frame.point(.954, .068))
    if page == '学院宿舍':
        if outing := frame.required_outing():
            return outing
        region = (.60, .78, .99, .96)
        schedule = frame.find('日程安排', region=region)
        rest = frame.find('居家休息', region=(.72, .61, .96, .73))
        if rest and (frame.fatigue() or 0) >= 52:
            return control(rest)
        if schedule and not frame.weekend():
            return Action('日程安排', schedule.center, key='E')
        outside = frame.find('外出', region=(.88, .90, .97, .96))
        chip = frame.patch(.925, .924, .055, .022)
        red, _, blue = np.moveaxis(chip, -1, 0)
        if outside or ((blue > 90) & (blue-red > 26)).mean() > .25:
            return Action('外出', frame.point(.92, .922))
    if page == '学院地图':
        if (festival is not None and festival.ceremony
                or festival_map(frame) or farewell_map(frame) or opening_map(frame)):
            return (festival if festival is not None else FestivalRoute()).next(frame)
        if (frame.find('期末综合测', '最终检定考', region=(.72, .18, .98, .29))
                and (building := frame.find('教学楼', region=(.19, .25, .86, .91)))):
            x, y = building.center
            return Action('前往教学楼参加测验', (x, y-round(.12*frame.image.height)))
        if frame.find('全国大赛总决赛', '全国大赛决赛', region=(.72, .18, .98, .36)):
            if auditorium := frame.find('礼堂', region=(.19, .25, .90, .91)):
                x, y = auditorium.center
                return Action('前往礼堂参加全国大赛决赛', (x, y-round(.12*frame.image.height)))
        if goal := frame.find('全国大赛预选', '突击考验', region=(.72, .18, .98, .29)):
            marker = frame.patch(.901, .403, .027, .051)
            red, green, blue = np.moveaxis(marker, -1, 0)
            if ((red > 185) & (red-green > 50) & (red-blue > 40)).mean() > .11:
                label = '突击考验' if '突击考验' in goal.text else '全国大赛预选赛'
                return Action(f'前往礼堂参加{label}', frame.point(.847, .373))
            return None
        stats = frame.attributes()
        if (frame.fatigue() or 0) >= 52:
            return control(frame.find('回家', region=(.87, .90, .98, .97)))
        labels = ('操场', '理科教室', '文科教室') if stats.get('体魄', 35) < 35 else (
            ('文科教室', '理科教室', '操场') if stats.get('艺术', 0) < 70 < stats.get('知识', 0)
            else ('理科教室', '文科教室', '操场'))
        if frame.weekend():
            if aim_commissions and not skip_commission:
                for region in ((.20, .26, .715, .91), (.715, .36, .93, .91)):
                    if venue := frame.find('特别委托', region=region):
                        return Action('前往特别委托地点', venue.center)
            if companion:
                labels = (COMPANION_ROUTES[companion][1],) + labels
            elif frame.find('学生理事会', region=(.72, .16, .97, .33)):
                labels = ('中央广场', '理科教室', '文科教室', '操场')
            else:
                labels = ('理科教室', '文科教室', '中央广场', '操场')
        for location in labels:
            if box := frame.find(location, region=(.20, .26, .88, .94)):
                return Action(location, (box.center[0], box.center[1]-round(.078*frame.image.height)))
        # The map transition shows the home control before it reveals the
        # building labels. Wait for the destination instead of reversing course.
        return None
    if page == '学院地点':
        fatigue = frame.fatigue()
        if fatigue is not None and fatigue >= 52:
            return Action('返回地图休息', frame.point(.954, .068))
        region = (.18, .30, .45, .75)
        if not skip_commission:
            if commission := frame.find('特别委托', region=region):
                return control(commission)
        if frame.weekend():
            invitation = frame.find('邀约出行', region=region)
            if invitation and not frame.find('挚友', region=(.70, .13, .95, .23)):
                return control(invitation)
        return control(frame.find('居家休息', '课堂助教', '理科课程', '文科课程', '日常锻炼', '校园清洁',
                                  '学院宣传', '文书处理', '前台收银', '点单服务', '协助训练', '活动筹备',
                                  region=(.70, .36, .97, .74)))
    return None


def run_second_solaris(runner):
    ocr = WindowsOcr()
    crops = TemporaryDirectory(prefix='wwbs-academy-')
    status_path = Path(crops.name)/'reward_status.png'
    review = RewardReview()
    checkpoint = EndingCheckpoint()
    action_history = deque(maxlen=16)
    festival = FestivalRoute()
    missing_since = time.monotonic()
    unknown_since = None
    previous_unknown = None
    return_confirmations = 0
    current_date = None
    organizations = ()
    skip_commission = False
    last_press = 0.0
    interrupted_clicks = 0
    ceremony_draw_done = False
    skip_reminder_handled = False
    guide_started = None
    clicked_guide = None
    try:
        while not runner.stop_event.is_set():
            if runner._capture_for_matching(SCREENSHOT, loading=True) is False:
                if time.monotonic()-missing_since >= 30:
                    raise TaskNeedsReview('第二索拉加载时间过长，请检查游戏当前画面。')
                runner.stop_event.wait(POLL_INTERVAL)
                continue
            with Image.open(SCREENSHOT) as source:
                image = source.convert('RGB')
            lines = ocr.recognize(SCREENSHOT, cancelled=runner.stop_event.is_set)
            frame = AcademyFrame(image, lines)
            instruction = frame.tutorial_instruction()
            if instruction and not runner.dry_run:
                now = time.monotonic()
                if guide_started is None:
                    guide_started = now
                    missing_since = now
                if now-guide_started >= 15:
                    raise TaskNeedsReview('第二索拉教程仍未推进，请查看当前发光框。')
                point = frame.tutorial_highlight()
                if point is not None:
                    same_target = (clicked_guide and instruction == clicked_guide[0]
                                   and abs(point[0]-clicked_guide[1][0]) <= image.width*.015
                                   and abs(point[1]-clicked_guide[1][1]) <= image.height*.015)
                    attempts = clicked_guide[2] if same_target else 0
                    ready = (not same_target or (attempts < GUIDE_MAX_CLICKS
                                                 and now-clicked_guide[3] >= GUIDE_RETRY_INTERVAL))
                else:
                    ready = False
                if ready:
                    if runner.stop_event.is_set():
                        return
                    try:
                        runner.controller.tap(*point, precise=True, verify_bounds=True)
                    except ClickTargetChanged:
                        pass
                    else:
                        clicked_guide = instruction, point, attempts + 1, now
                        missing_since = now
                        unknown_since = None
                        previous_unknown = None
                        action_history.clear()
                        runner.log(f'    第二索拉：点击教程发光框（第{attempts+1}次）。')
                        continue
                runner.stop_event.wait(POLL_INTERVAL)
                continue
            if guide_started is not None:
                missing_since = time.monotonic()
                guide_started = None
                clicked_guide = None
            page = academy_page(frame)
            if page is None:
                frame = recognize_academy_home(frame, ocr, status_path, runner.stop_event.is_set)
                page = academy_page(frame)
            if page == '日程安排':
                if not frame.find('执行日程', '保存日程', '執行日程', region=(.79, .86, .99, .99)):
                    controls = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, (.79, .86, .99, .99))
                    frame = AcademyFrame(image, controls + frame.lines)
                if frame.fatigue() is None:
                    fatigue = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, (.58, .035, .84, .115))
                    frame = AcademyFrame(image, fatigue + frame.lines)
            if page == '学院宿舍' and (frame.fatigue() or 0) >= 52 and not frame.required_outing():
                rest_region = (.72, .61, .96, .73)
                if not frame.find('居家休息', region=rest_region):
                    rest = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, rest_region)
                    frame = AcademyFrame(image, rest + frame.lines)
            if page is None and (frame.map_toolbar_visible()
                                 or frame.find('阶段目标', region=(.68, .10, .96, .24))):
                toolbar = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, (.35, .033, .64, .106))
                frame = AcademyFrame(image, toolbar + frame.lines)
                page = academy_page(frame)
                if page == '学院地图':
                    goal = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, (.714, .127, .971, .361))
                    frame = AcademyFrame(image, goal + frame.lines)
            if (page is None and frame.find('背包', region=(.45, .02, .68, .155))
                    or page == '学院地图' and frame.date() == (12, 1) and not farewell_map(frame)):
                goal = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, (.714, .127, .971, .361))
                frame = AcademyFrame(image, goal + frame.lines)
                page = academy_page(frame)
            if (page == '学院地图' and (farewell_map(frame) or (
                    not (festival.ceremony or festival_map(frame) or opening_map(frame))
                    and not playable_action(frame, page)))):
                landmarks = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, (.18, .22, .86, .94))
                home = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, (.87, .885, .985, .964))
                frame = AcademyFrame(image, landmarks + home + frame.lines)
            if page is None and frame.story_surface():
                caption = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, (.23, .82, .78, .97))
                frame = AcademyFrame(image, caption + lines)
                page = '学院剧情'
            if page in (None, '学院说明', '学院剧情') and (frame.story_caption() or frame.story_skip_visible()):
                candidate = playable_action(frame, page)
                if return_confirmations or candidate is None or candidate.label == '选择当前对话选项':
                    choice_lines = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, STORY_CHOICE_REGION)
                    frame = AcademyFrame(image, choice_lines + frame.lines)
                    if frame.story_caption() or frame.story_choice():
                        page = '学院剧情'
            return_choice = None
            if return_confirmations:
                return_now = frame.exact('想回去', '我想回去', '我想回到原本的世界', region=ENDING_CARD_REGION)
                yes = frame.exact('是', '是的', region=ENDING_CARD_REGION)
                no = frame.exact('否', '不是', '再想想', region=ENDING_CARD_REGION)
                if return_now or (yes and (no or frame.find('原本的世界', region=(.24, .81, .78, .96)))):
                    return_choice = Action('确认回到原本的世界', (return_now or yes).center)
            if runner.dry_run:
                runner.log(f'预演：{page or "未识别到第二索拉活动画面"}。')
                return
            if page in ('学院宿舍', '学院地图', '学院地点', '特别委托'):
                detected_date = frame.date()
                if detected_date is not None and detected_date != current_date:
                    action_history.clear()
                    skip_commission = False
                    if current_date is not None and (not festival.ceremony or page == '学院宿舍'):
                        festival = FestivalRoute()
                    current_date = detected_date
            if page == '成人礼广场' or page == '学院地图' and current_date == (10, 12) and festival_map(frame):
                festival.ceremony = True
            elif festival.ceremony and (page == '学院宿舍' or page == '学院地图' and frame.find(
                    '周末可邀请伙伴', '学院商店」新品上架', region=(.03, .13, .28, .28))):
                festival = FestivalRoute()
            if page in ('学院宿舍', '学院地图'):
                preparation = frame.final_preparation()
                if preparation is not None:
                    organizations = preparation
                elif current_date is not None and not (9 <= current_date[0] <= 10
                                                      or current_date[0] == 11 and current_date[1] <= 2):
                    organizations = ()
            statuses = None
            if page is None:
                reward_page = frame.find(*REWARD_TYPES, region=(.025, .025, .22, .115))
                if reward_page:
                    region = (.80, .166, .95, .945)
                    status_lines = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, region)
                    frame = AcademyFrame(image, status_lines + frame.lines)
                    page = academy_page(frame)
            if page in REWARD_TYPES:
                region = (.80, .166, .95, .945)
                status_lines = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, region)
                statuses = list(AcademyFrame(image, status_lines + frame.lines).rows(region))
                if page == '常驻奖励':
                    titles = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, (.40, .154, .654, .941))
                    frame = AcademyFrame(image, titles + frame.lines)
            action = checkpoint.next(frame, page) or review.next(frame, page, statuses)
            if review.finished():
                limited = ('限时奖励已结束' if '限时奖励' in review.expired else '限时奖励 14/14，毕业季印章已领取')
                runner.log(f'    第二索拉：常驻奖励 15/15，{limited}。')
                return
            if page == '学院商店购买确认' and action_history and action_history[-1][0] == page:
                action = None
            elif review.shop_remaining:
                if page == '学院商店购买确认':
                    action = control(frame.exact('确认', region=(.64, .79, .79, .89)))
                    if action:
                        action = Action('确认购买学院商品', action.point)
                elif page == '学院商店':
                    balance = frame.shop_balance()
                    if balance is None:
                        region = (.835, .041, .918, .096)
                        money = crop_ocr(ocr, frame, status_path, runner.stop_event.is_set, region)
                        balance = AcademyFrame(image, money).shop_balance()
                    action = shop_action(frame, balance)
                elif page == '尚未安排日程':
                    action = control(frame.exact('确认', region=(.64, .79, .79, .89)))
                elif page == '学院地图' and not (festival_map(frame) or farewell_map(frame) or opening_map(frame)):
                    shop = frame.find('学院商店', region=(.03, .14, .26, .21))
                    if shop:
                        action = Action('前往学院商店', shop.center)
                elif page == '学院宿舍' and not frame.required_outing() and not farewell_map(frame):
                    action = review.handbook_action(frame) or control(frame.find('外出', region=(.88,.89,.98,.96)))
            elif page == '学院商店' and review.shop_remaining == 0:
                action = Action('关闭学院商店', frame.point(.954,.068))
            if page in ('活动页', '学院首页', '学院手册'):
                overview = _overview_action(frame, page, review)
                action = overview if overview and overview.label in REWARD_TYPES else action or overview
                if review.finished():
                    runner.log('    第二索拉：常驻奖励 15/15，限时奖励已结束。')
                    return
            elif page == '学年结局':
                button = frame.exact('返回主界面', '返回首页', '返回标题画面', region=(.20, .70, .96, .99))
                action = control(button)
                if action:
                    review.checked.difference_update(REWARD_TYPES)
                    true_ending = frame.find('真实的世界', region=(.28, .10, .77, .77))
                    if not (true_ending and checkpoint.request_alternate()):
                        review.prepare_next_year()
            elif page == '选择故事结局':
                action = control(frame.exact('确认', '确定', region=(.43, .89, .57, .96)))
                if action and frame.find('我与阿布', region=(.48, .50, .80, .76)):
                    review.prepare_next_year()
                if action and frame.find('真实的世界', region=(.48, .50, .80, .76)):
                    checkpoint.request_alternate()
            elif page == '新学期提示':
                action = playable_action(frame, page)
                if action:
                    review.prepare_next_year()
            elif review.start_next_year and frame.find('开始新学期', region=(.23, .34, .78, .53)):
                action = control(frame.exact('确认', '确定', region=(.63, .76, .80, .90)))
            elif page == '日程安排':
                review.start_next_year = False
                action = schedule_action(frame, review.pending.get('常驻奖励', ()), organizations,
                                         companion=review.companion_goal())
            elif page == '学院宿舍':
                review.start_next_year = False
                action = (action or frame.required_outing()
                          or review.handbook_action(
                              frame, inspect_permanent=current_date is None or current_date >= (4, 1))
                          or playable_action(frame, page, festival))
            elif action is None:
                action = return_choice or playable_action(
                    frame, page, festival, skip_commission=skip_commission,
                    ceremony_draw_done=ceremony_draw_done, alternate_ending=checkpoint.alternate,
                    companion=review.companion_goal(),
                    aim_commissions='完成2个特别委托' in review.pending.get('常驻奖励', ()))
                if page == '跳过剧情确认' and not skip_reminder_handled and frame.find(
                        '本次登录不再提醒', region=(.43, .466, .61, .53)):
                    checkbox = frame.patch(.448, .496, .008, .015)
                    if (checkbox.min(axis=-1) > 227).mean() > .82:
                        action = Action('本次登录不再确认剧情跳过', frame.point(.448, .496))
                if action and action.label in ('离开校庆广场', '返回成人礼地图'):
                    festival.visited.add('中央广场')
                if action is None and review.claim_clicked and frame.find(
                        '获得', '奖励获得', region=(.36, .12, .64, .38)):
                    action = control(frame.exact('确定', '确认', region=(.36, .72, .65, .97)))
                    if action is None:
                        prompt = frame.find('点击空白处继续', '点击空白处关闭', region=(.34, .74, .66, .97))
                        if prompt:
                            action = Action('关闭奖励弹窗', (round(image.width * .27), prompt.center[1]))
            if action is None:
                now = time.monotonic()
                if page is None:
                    sample = np.asarray(image.convert('L').resize((96, 54)), dtype=np.int16)
                    if unknown_since is None:
                        unknown_since = now
                    if (previous_unknown is not None and now-unknown_since < 140
                            and np.abs(sample-previous_unknown).mean() > 12):
                        missing_since = now
                    previous_unknown = sample
                timeout = 50 if page in ('行动结算', '学院剧情') else 15
                if now-missing_since >= timeout:
                    if page == '学院地图' and festival_map(frame):
                        raise TaskNeedsReview('校庆地图未找到其他可识别的入口，已保留当前画面。')
                    pending = '、'.join(review.pending.get('常驻奖励', ()))
                    detail = f'，仍待完成：{pending}' if pending else ''
                    raise TaskNeedsReview(f'{NAME}停在{page or "未识别的活动界面"}，'
                                          f'常驻奖励 {review.reward_progress("常驻奖励")}{detail}。')
                runner.stop_event.wait(POLL_INTERVAL)
                continue
            missing_since = time.monotonic()
            unknown_since = None
            previous_unknown = None
            schedule_state = tuple(row.text for row in frame.rows((.06, .27, .35, .78))) if page == '日程安排' else ()
            if not action.wheel:
                calendar = frame.patch(.071, .079, .053, .04)
                date_key = (calendar[::4, ::4].min(axis=-1) > 170).tobytes()
                dialogue = (tuple(row.text for row in frame.rows((.15, .35, .68, .54)))
                            if page in ('校庆解谜', '校庆解谜结算') else
                            tuple(normalized(row.text) for row in frame.rows((.23, .80, .79, .95)))
                            if page in ('学院说明', '学院剧情') else
                            tuple(row.text for row in frame.rows((.20, .43, .81, .58)))
                            if page == '学院旁白' else
                            tuple(row.text for row in frame.rows((.23, .20, .76, .93)))
                            if page == '学院书信' else
                            tuple(row.text for row in frame.rows((.04, .29, .39, .48)))
                            if page == '学院玩法说明' else ())
                map_target = (tuple(round(value/32) for value in action.point)
                              if page in (*REWARD_TYPES, '学院地图') else ())
                key = page, date_key, action.label, schedule_state, dialogue, map_target
                if action_history and action_history[-1] == key:
                    repeat_interval = 1.1 if page in ('校庆解谜', '未拆学院书信') else REPEAT_INTERVAL
                    delay = repeat_interval - (time.monotonic() - last_press)
                    if delay > 0:
                        runner.stop_event.wait(min(delay, POLL_INTERVAL))
                        continue
                if action.label == '跳过至下一个选项' and action_history.count(key) >= 2:
                    action = frame.story_advance('单句推进学院剧情')
                    key = page, date_key, action.label, schedule_state, dialogue, map_target
                if page == '学院地图' and action.label == '回家' and action_history.count(key) == 2:
                    action = Action(action.label, action.point, key='G')
                if (page == '学院地图' and action.label.startswith('前往')
                        and action.label.endswith(('道别', '道别地点'))
                        and farewell_map(frame) and action_history.count(key) in (1, 2)):
                    x, y = action.point
                    # Some venues accept clicks on their building only. Keep
                    # clear of the stage-goal panel if the roof sits under it.
                    roof = y-round(.113*image.height)
                    if x > image.width*.716 and image.height*.118 < roof < image.height*.352:
                        roof = y-round(.039*image.height)
                    action = Action(action.label, (x, roof))
                if action.label == '确认当前事件选项' and action_history.count(key):
                    action = Action(action.label, action.point)
                if (page in ('跳过剧情确认', '学院通知', '未拆学院书信', '学院书信',
                             '成人礼抽赏', '成人礼刮奖卡', '成人礼刮奖结果')
                        and action_history and action_history[-1] != key):
                    action_history = deque((entry for entry in action_history if entry != key),
                                           maxlen=action_history.maxlen)
                action_history.append(key)
            max_attempts = 12 if page == '校庆解谜' else 5
            if not action.wheel and action_history.count(key) >= max_attempts:
                raise TaskNeedsReview(f'{NAME}的「{action.label}」没有推进，已保留当前游戏画面。')
            if runner.stop_event.is_set():
                return
            if action.wheel:
                runner.controller.wheel_at(*action.point, action.wheel)
            else:
                if action.drag_to:
                    runner.controller.swipe(*action.point, *action.drag_to, 600)
                elif action.key:
                    runner.controller.press_key(action.key)
                else:
                    try:
                        runner.controller.tap(*action.point, precise=True, verify_bounds=True)
                    except ClickTargetChanged as error:
                        interrupted_clicks += 1
                        action_history.pop()
                        if interrupted_clicks >= 4:
                            raise TaskNeedsReview(f'{NAME}无法稳定点击游戏窗口。{error}') from error
                        runner.stop_event.wait(REPEAT_INTERVAL)
                        continue
                interrupted_clicks = 0
                last_press = time.monotonic()
                if action.label == '确认购买学院商品':
                    review.shop_remaining -= 1
                if action.label == '确认读取结局存档':
                    checkpoint.mark_load_confirmed()
                if page == '守岸人后日谈提示':
                    checkpoint.request_alternate()
                if action.label == '委托条件未达标，返回地点':
                    skip_commission = True
                elif page in ('日程安排', '行动确认', '学院月度总结', '学院首页'):
                    skip_commission = False
                if action.label in ('关闭成人礼抽赏', '跳过消耗徽记的刮奖'):
                    ceremony_draw_done = True
                if action.label == '本次登录不再确认剧情跳过':
                    skip_reminder_handled = True
                if page == '学院首页' and action.label == '开始新学期':
                    review.previous_year_goals = review.outstanding_goals()
                    ceremony_draw_done = False
                    checkpoint = EndingCheckpoint()
                if action == return_choice:
                    return_confirmations -= 1
                elif '回到原本的世界' in action.label or '回到原来的世界' in action.label:
                    return_confirmations = 2
                elif page not in ('学院剧情', '学院说明', '跳过剧情确认'):
                    return_confirmations = 0
                runner.log(f'    第二索拉：{action.label}')
                if page in review.checked and page in REWARD_TYPES:
                    runner.log(f'    第二索拉：{page} {review.reward_progress(page)}。')
                if review.claim_clicked and page not in REWARD_TYPES:
                    review.claim_clicked = False
            runner.stop_event.wait(SCROLL_INTERVAL if action.wheel or (
                page in REWARD_TYPES and action.label not in ('领取', '领取奖励', '可领取')) else ACTION_INTERVAL)
    except InterruptedError:
        if not runner.stop_event.is_set():
            raise
    finally:
        ocr.close()
        crops.cleanup()


def diagnose_activity(path):
    ocr = WindowsOcr()
    try:
        with Image.open(path) as source:
            frame = AcademyFrame(source.convert('RGB'), ocr.recognize(path))
        page = academy_page(frame)
        if page:
            return 'ok', f'已识别第二索拉的「{page}」。'
        return 'info', '请在推荐活动中打开「第二索拉：未名之梦」，或返回学院首页。'
    except RuntimeError as exc:
        return 'warning', str(exc)
    finally:
        ocr.close()
