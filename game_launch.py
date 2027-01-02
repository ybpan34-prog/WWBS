"""PC launch and monthly login flow. OCR coordinates are relative to the captured client."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import re
import subprocess
import tempfile
import time
import winreg

from PIL import Image, ImageChops, ImageStat
from windows_client import ClientWindowController, user32, BlankGameCapture, ClickTargetChanged
from windows_ocr import WindowsOcr
from tasks.daily_154 import Daily154Navigation
from tasks.models import TaskNeedsReview

CHANNELS = ("自动识别", "官服", "WeGame")


def discover():
    paths = {}
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for folder in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                       r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
            try:
                with winreg.OpenKey(root, folder) as parent:
                    for i in range(winreg.QueryInfoKey(parent)[0]):
                        try:
                            with winreg.OpenKey(parent, winreg.EnumKey(parent, i)) as item:
                                name = winreg.QueryValueEx(item, 'DisplayName')[0]
                                if name not in ('鸣潮', 'WeGame'):
                                    continue
                                for key in ('InstallLocation', 'DisplayIcon', 'UninstallString'):
                                    try:
                                        value = winreg.QueryValueEx(item, key)[0]
                                    except OSError:
                                        continue
                                    base = Path(value.split(',')[0].strip('"'))
                                    if not base.is_absolute():
                                        continue
                                    directory = base if base.is_dir() else base.parent
                                    if name == '鸣潮' and 'wegame' not in str(directory).lower():
                                        paths.setdefault('官服', []).append(directory/'launcher.exe')
                                    elif name == 'WeGame':
                                        paths.setdefault(name, []).append(directory/'wegame.exe')
                        except OSError:
                            continue
            except OSError:
                continue
    for drive in 'CDEFGHIJKLMNOPQRSTUVWXYZ':
        if ctypes.windll.kernel32.GetDriveTypeW(drive + ':\\') == 3:
            paths.setdefault('官服', []).extend((
                Path(drive + ':/Wuthering Waves/launcher.exe'),
                Path(drive + ':/Wuthering Waves Game/launcher.exe'),
                Path(drive + ':/KuroGame/Wuthering Waves/launcher.exe'),
            ))
            paths.setdefault('WeGame', []).append(Path(drive + ':/WeGame/wegame.exe'))
    return {k: next((str(p) for p in values if p.is_file()), '') for k, values in paths.items()}


def choose(config):
    channel = config.get('channel', CHANNELS[0])
    candidates = (channel,) if channel in CHANNELS[1:] else CHANNELS[1:]
    for name in candidates:
        if window(name):
            return name, None
    paths = discover()
    for name in candidates:
        expected = 'wegame.exe' if name == 'WeGame' else 'launcher.exe'
        for value in (paths.get(name), config.get(name)):
            if isinstance(value, str):
                path = Path(value)
                if path.is_absolute() and path.name.lower() == expected and path.is_file():
                    return name, path
    raise TaskNeedsReview("未检测到可用启动器，请打开鸣潮启动器或 WeGame 后重试。")


def window(channel=None):
    matches = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, unused):
        if not user32.IsWindowVisible(hwnd):
            return True
        title = ClientWindowController._window_title(hwnd).strip().lower()
        kind = ClientWindowController._window_class_name_for(hwnd)
        if channel is None:
            if kind == 'UnrealWindow' and title in ('鸣潮', '鳴潮', 'wuthering waves'):
                matches.append(hwnd)
        elif kind != 'UnrealWindow' and (
            (channel == 'WeGame' and title in ('wegame', '腾讯wegame', 'wegame游戏商店'))
            or (channel == '官服' and title in ('鸣潮', '鸣潮启动器', 'wuthering waves', '鸣潮启动器端',
                                               'wuthering waves launcher', '鸣潮 launcher', 'kuro launcher'))):
            matches.append(hwnd)
        return True

    user32.EnumWindows(visit, 0)
    if len(matches) > 1:
        raise TaskNeedsReview("发现多个候选窗口，请只保留一个目标窗口再运行。")
    return matches[0] if matches else None


def lines(result):
    for row in result:
        words = row.get('words') or []
        if not words:
            continue
        text = re.sub(r'\s+', '', ''.join(w['text'] for w in words))
        x = min(w['x'] for w in words)
        y = min(w['y'] for w in words)
        yield text, (round((x+max(w['x']+w['width'] for w in words))/2),
                     round((y+max(w['y']+w['height'] for w in words))/2))


def decide(rows, channel=None, reward=False, selected=False):
    text = '|'.join(t for t, _ in rows)
    def find(pattern):
        hits = [pt for t, pt in rows if re.fullmatch(pattern, t)]
        return hits[0] if len(hits) == 1 else None
    if channel == 'WeGame' and re.search(r'微信扫.{0,3}扫登录', text):
        return '验证', None
    if re.search('扫码登录|扫描二维码|验证码|安全验证|账号密码登录|手机号登录|密码登录|邮箱登录|请输入手机号|请输入密码|同意并继续|实名认证', text):
        return '验证', None
    if channel:
        if re.search('下载中|正在更新|更新中|正在安装|修复中|正在校验|解压中', text):
            return '更新中', None
        if channel == 'WeGame' and not selected:
            return '选择鸣潮', find('鸣潮')
        if channel == 'WeGame' and '鸣潮' not in text:
            return '等待鸣潮详情页', None
        launch = find('启动游戏|开始游戏|进入游戏|立即启动|立即进入')
        if not launch and channel == 'WeGame' and selected:
            launch = find('启动')
        return '启动游戏', launch
    monthly = bool(re.search('月相观测卡|月相观测凭证|月相观测补给', text))
    if re.search('续费|购买|充值|支付|到期|商城|订购|立即续', text):
        return '关闭提示', find('取消|稍后再说|暂不续费|关闭') if monthly else None
    # Windows OCR sometimes reads 月 as 角 or drops characters on the animated daily card.
    daily_card = find('点击领取今日[月角]相观测卡奖励[《、。]?')
    has_days_left = bool(re.search(r'剩余\s*[0-9]{1,3}\s*天', text))
    if daily_card and (monthly or has_days_left):
        return '领取月卡', daily_card
    if has_days_left and (monthly or re.search(r'点击领取|观测卡|今日.{0,6}奖励|点击任意|点击屏幕', text)):
        return '领取月卡', daily_card or find('点击领取|领取奖励|点击任意.*|点击屏幕.*')
    if monthly:
        return '领取月卡', find('点击领取|领取|领取奖励|点击任意(区域|位置|处)领取|点击空白处继续|点击任意位置继续|点击任意处继续')
    if reward and ('获得' in text or '星声' in text):
        return '关闭奖励', find('点击空白处继续|点击任意位置继续|点击任意处继续')
    if '公告' in text or '活动详情' in text or '登录活动' in text:
        return '关闭公告', find('关闭公告|关闭')
    connect = find(r'(?:点击连接|开始连接|点击开始连接|点击登录|登录游戏)[。！!]?')
    if connect:
        return '点击连接', connect
    return '进入游戏', find(r'(?:点击进入游戏|点击进入|进入游戏|点击任意位置进入游戏|点击屏幕进入游戏)[。！!]?')


def sidebar_game(image):
    import cv2
    import numpy as np
    path = Path(__file__).parent/'templates'/'wegame_wuwa.png'
    with Image.open(path) as ref:
        template = np.array(ref)
    w, h = image.size
    strip = np.array(image.crop((0, 0, min(w//4, 440), h)).convert('L'))
    best = .80
    point = None
    for size in (32, 40, 48, 24, 26, 28, 36, 44, 56, 64):
        tw = round(size*74/32)
        if tw > strip.shape[1] or size > h:
            continue
        target = cv2.resize(template, (tw, size))
        score = cv2.matchTemplate(strip, target, cv2.TM_CCOEFF_NORMED)
        _, value, _, (x, y) = cv2.minMaxLoc(score)
        if value <= best or x > size*2:
            continue
        # Verify the label separately so the icon alone cannot trigger a click.
        start = round(size*1.25)
        label = strip[y:y+size, x+start:x+tw]
        if cv2.matchTemplate(label, target[:, start:], cv2.TM_CCOEFF_NORMED)[0,0] > .68:
            best = value
            point = x+round(size*1.78), y+size//2
    return point


def wegame_detail(image, point):
    """Only act on the selected game (gold bar at the left of its row)."""
    import cv2
    import numpy as np
    x, y = point
    w, h = image.size
    stripe = np.array(image.crop((0,y-x//10,max(2,x//8),y+x//10)).convert('RGB'))
    r,g,b = stripe.astype(int).transpose(2,0,1)
    if not ((r>210)&(g>155)&(r-b>65)).all(axis=0).any():
        return None
    gray = np.array(image.convert('L'))
    def locate(name, bounds):
        left,top,right,bottom = bounds
        area = gray[top:bottom,left:right]
        with Image.open(Path(__file__).parent/'templates'/('wegame_'+name+'.png')) as ref:
            template = np.array(ref)
        scales = dict.fromkeys((
            round(w / 1280, 3), round(x / 77, 3), round(w / 1600, 3),
            0.8, 1, 1.15, 1.2, 1.25, 1.3, 1.35, 1.4, 1.45, 1.5, 1.75, 2,
        ))
        for scale in scales:
            target = cv2.resize(template,None,fx=scale,fy=scale)
            th,tw = target.shape
            if th > area.shape[0] or tw > area.shape[1]:
                continue
            _,score,_,(u,v) = cv2.minMaxLoc(cv2.matchTemplate(area,target,cv2.TM_CCOEFF_NORMED))
            if score >= .84:
                return left+u+tw//2, top+v+th//2
    start = locate('start',(w*2//3,h*3//4,w,h))
    if start and 0 <= start[0]-x < w and 0 <= start[1] < h:
        r,g,b = image.convert('RGB').getpixel((start[0]-x,start[1]))
        if r>205 and g>125 and r-b>60:
            return '启动游戏', start
    badge = locate('event',(w//10,h//20,w//2,h//2))
    close = locate('close',(w//2,h//20,w-10,h//2))
    if badge or close:
        if badge and close and 0 < badge[1]-close[1] < h*.08:
            return '关闭版本活动', close
        return '等待确认活动弹窗', None
    return '等待鸣潮详情页', None


def login_screen(frame):
    """Veto the brightness-based HUD check even between connection prompts."""
    import numpy as np
    import cv2
    with Image.open(frame) as image:
        w, h = image.size
        gray = cv2.resize(np.asarray(image.convert('L')), (1920,1080))
    def match(name, left, top, right, bottom):
        with Image.open(Path(__file__).parent/'templates'/('login_'+name+'.png')) as ref:
            target = np.array(ref)
        area = gray[top:bottom,left:right]
        _, score, _, (x,y) = cv2.minMaxLoc(cv2.matchTemplate(area,target,cv2.TM_CCOEFF_NORMED))
        if score >= .81:
            return (round((left+x+target.shape[1]/2)*w/1920),
                    round((top+y+target.shape[0]/2)*h/1080))
    connect = match('connect',650,900,1270,1080)
    marker = (match('logo',0,0,300,200) or match('age',1650,860,1920,1080)
              or match('tools',1660,280,1920,590))
    if connect and marker:
        return '点击连接', connect
    if marker or connect:
        return '等待登录界面加载', None
    return None


def official_start_button(frame, ocr, stop):
    """Locate the official launcher's cyan '进入游戏' pill when full-frame OCR misses it."""
    import cv2
    import numpy as np
    from PIL import ImageOps

    with Image.open(frame) as source:
        image = source.convert('RGB')
    w, h = image.size
    x0, y0 = int(w * 0.68), int(h * 0.68)
    roi = np.asarray(image.crop((x0, y0, w, h))).astype(int)
    r, g, b = roi.transpose(2, 0, 1)
    cyan = ((g > 110) & (b > 105) & (g - r > 32) & (b - r > 28)).astype(np.uint8) * 255
    num, _, stats, _ = cv2.connectedComponentsWithStats(cyan)
    candidates = []
    for i in range(1, num):
        x, y, cw, ch, area = stats[i]
        if not (0.10 * w <= cw <= 0.30 * w and 0.04 * h <= ch <= 0.16 * h):
            continue
        if area / max(1, cw * ch) < 0.65:
            continue
        aspect = cw / max(1, ch)
        if not (2.8 <= aspect <= 6.2):
            continue
        pill_rgb = image.crop((x0 + x, y0 + y, x0 + x + cw, y0 + y + ch))
        gray = np.asarray(pill_rgb.convert('L'))
        dark_ratio = float((gray < 95).mean())
        if not (0.04 <= dark_ratio <= 0.42):
            continue
        candidates.append((x0 + x, y0 + y, cw, ch, pill_rgb))
    if len(candidates) != 1:
        return None
    px, py, cw, ch, pill_rgb = candidates[0]
    # Dark text on bright cyan gives maximum contrast in the G channel once padded & upscaled.
    enhanced = ImageOps.expand(
        pill_rgb.getchannel('G').resize((cw * 2, ch * 2), Image.Resampling.BILINEAR),
        border=24,
        fill=255,
    )
    crop_path = frame.with_name('official-button.png')
    enhanced.save(crop_path)
    text = ''.join(t for t, _ in lines(ocr.recognize(crop_path, cancelled=stop.is_set)))
    if not text or re.search(r'更新|下载|安装|修复|暂停|取消|校验|重试|登录|验证|继续', text):
        return None
    if re.search(r'启动游戏|开始游戏|进入游戏|立即启动|立即进入|进入|进人|开始|启动', text):
        return int(px + cw // 2), int(py + ch // 2)
    return None


def inspect_frame(frame, ocr, stop, channel, reward, selected):
    rows = list(lines(ocr.recognize(frame, cancelled=stop.is_set)))
    result = decide(rows, channel, reward, selected)
    if not channel and result[0] == '领取月卡':
        with Image.open(frame) as image:
            w, h = image.size
        if not result[1]:
            return '领取月卡', (round(w * .5), round(h * .889))
        x, y = result[1]
        if abs(x-w*.5) < w*.035 and abs(y-h*.889) < h*.018:
            # The animated light can move the OCR bounding box several pixels.
            return '领取月卡', (round(w*.5), round(h*.889))
    if not channel and result[0] in ('进入游戏', '关闭公告') and not result[1]:
        return login_screen(frame) or result
    if channel == '官服':
        if result[0] == '启动游戏' and not result[1]:
            btn = official_start_button(frame, ocr, stop)
            if btn:
                return '启动游戏', btn
        return result
    if channel != 'WeGame' or result[0] in ('验证', '更新中'):
        return result
    with Image.open(frame) as image:
        width, height = image.size
        point = sidebar_game(image)
        if point:
            detail = wegame_detail(image, point)
            if detail:
                if detail[0] != '等待鸣潮详情页' or not result[1] or not selected:
                    return detail
                rx, ry = result[1]
                if rx > width * 0.60 and ry > height * 0.75:
                    pr, pg, pb = image.convert('RGB').getpixel((max(0, rx - 30), ry))
                    if pr > 205 and pg > 125 and pr - pb > 60:
                        return result
                return detail
    if selected:
        # A store promotion can also say "开始游戏". Require a detail title
        # or a highlighted game row before using the launch control.
        title = any('鸣潮' in t and x > width*.17 for t,(x,y) in rows)
        if point:
            x, y = point
            with Image.open(frame) as image:
                gray = image.convert('L')
                active = gray.getpixel((x//7,y)) > gray.getpixel((x//7,max(0,y-x//2)))+12
            if active and not title:
                return decide(rows+[('鸣潮',point)], channel, reward, True)
        if not title and point and any('商店' in t for t,_ in rows):
            return '选择鸣潮', point
        return result if title else ('等待鸣潮详情页', None)
    if point:
        return '选择鸣潮', point
    if result[1] and result[1][0] < width*.17:
        return result
    result = '选择鸣潮', None
    # Windows OCR can miss white letters against the green quick-login button.
    with Image.open(frame) as image:
        width, height = image.size
        area = image.crop(tuple(round(n) for n in (
            width*.375, height*505/675, width*.625, height*575/675)))
        rgb = area.convert('RGB').resize((300, 70))
    green = sum(g > 110 and g-r > 65 and g-b > 35 for r,g,b in rgb.getdata())
    if green < 4200:
        return result
    button = frame.with_name('login-button.png')
    rgb.getchannel('R').point(lambda v: 255 if v < 160 else 0).save(button)
    hits = list(lines(ocr.recognize(button, cancelled=stop.is_set)))
    if len(hits) == 1 and hits[0][0] == '微信快捷登录':
        x, y = hits[0][1]
        if abs(x-150) < 35 and abs(y-35) < 18:
            return '微信快捷登录', (round(width*(450+x)/1200), round(height*(505+y)/675))
    return result


def wechat_dialog():
    """Only inspect the foreground WeChat client during WeGame quick login."""
    hwnd = user32.GetForegroundWindow()
    rect = wintypes.RECT()
    if not hwnd or not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    if not (280 <= rect.right <= 1350 and abs(rect.bottom / rect.right - .72) < .05):
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    kernel = ctypes.WinDLL('kernel32')
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, buf, ctypes.byref(size)):
            if Path(buf.value).name.lower() in ('weixin.exe', 'wechat.exe', 'wechatappex.exe', 'weixinappex.exe', 'wegame.exe', 'wegameweb.exe'):
                return hwnd
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))
    return None


def profile_permission(frame, ocr, stop):
    import cv2
    import numpy as np
    with Image.open(frame) as source:
        image = source.convert('RGB')
    w, h = image.size
    left = top = 0
    if abs(h/w-.72) > .05:
        # An embedded consent card shares the login window with a second green button.
        mask = cv2.inRange(np.asarray(image), (232, 232, 232), (255, 255, 255))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cards = [(x,y,cw,ch) for x,y,cw,ch in map(cv2.boundingRect, contours)
                 if .22*w <= cw <= .65*w and abs(ch/cw-.72) < .035
                 and abs(x+cw/2-w/2) < .1*w and abs(y+ch/2-h/2) < .1*h]
        if len(cards) != 1:
            return None
        left, top, w, h = cards[0]
        image = image.crop((left, top, left+w, top+h))
    image = image.resize((450, 324))
    button = image.crop((30, 247, 220, 284))
    green = sum(g > 120 and g-r > 70 and g-b > 35 for r,g,b in button.getdata())
    if green < 4900 or abs(h/w-.72) > .05:
        return None
    crop = frame.with_name('profile-permission.png')
    image.crop((0, 0, 450, 146)).save(crop)
    header = [t for t, _ in lines(ocr.recognize(crop, cancelled=stop.is_set))]
    if len(header) != 2 or 'wegame客户端' not in header[0].lower() or header[1] != '你的昵称、头像':
        return None
    button.resize((380, 74)).getchannel('R').point(lambda v: 255 if v < 160 else 0).save(crop)
    if [t for t, _ in lines(ocr.recognize(crop, cancelled=stop.is_set))] != ['允许']:
        return None
    return left+round(w*125/450), top+round(h*265/324)


def prepare(controller, config, stop, log, standalone):
    if stop.is_set():
        return
    game = window()
    if not game and not standalone and not config.get('auto', True):
        raise TaskNeedsReview('鸣潮未启动，已关闭自动启动。')
    channel = None
    if not game:
        channel, path = choose(config)
        log(f'正在使用{channel}启动鸣潮。')
        if not window(channel) and not stop.is_set():
            if path is None:
                raise TaskNeedsReview("启动器窗口已关闭，请重新运行。")
            try:
                subprocess.Popen([str(path)], cwd=path.parent)
            except OSError as exc:
                raise TaskNeedsReview(f"启动器打开失败：{exc}") from exc
    launcher = ClientWindowController()
    launcher.set_cancel_event(stop)
    selected = reward = login_clicked = authorized = False
    connections = 0
    reconnect_at = 0
    selections = 0
    retry_at = 0
    last = None
    game_seen = bool(game)
    ready = 0
    status = ''
    deadline = time.monotonic() + (900 if channel else 120)
    ocr = None
    try:
        with tempfile.TemporaryDirectory(prefix='wwbs-launch-') as folder:
            frame = Path(folder)/'screen.png'
            while not stop.is_set() and time.monotonic() < deadline:
                try:
                    game = window()
                    if game:
                        game_seen = True
                    if not game_seen and channel == 'WeGame' and login_clicked and not authorized:
                        popup = wechat_dialog()
                        if popup:
                            launcher.hwnd = popup
                            try:
                                launcher.screencap(frame, foreground_only=True)
                                point = profile_permission(frame, ocr, stop)
                                if point and not stop.is_set() and wechat_dialog() == popup:
                                    launcher.screencap(frame, foreground_only=True)
                                    if (profile_permission(frame, ocr, stop) == point
                                            and not stop.is_set() and wechat_dialog() == popup):
                                        outcome = launcher.tap(*point, precise=True, verify_bounds=True, foreground_only=True)
                                        authorized = not outcome.get('cancelled')
                                        if authorized:
                                            log('已允许 WeGame 使用微信昵称和头像。')
                            except BlankGameCapture:
                                pass
                            stop.wait(.45)
                            continue
                    hwnd = game or (window(channel) if channel and not game_seen else None)
                    if not hwnd:
                        ready = 0
                        stop.wait(.7)
                        continue
                    client = controller if game else launcher
                    if client.hwnd != hwnd or user32.IsIconic(hwnd):
                        ready = 0
                        client.hwnd = hwnd
                        client._focus_window()
                        stop.wait(.6)
                        continue
                    if not client.is_foreground():
                        ready = 0
                        stop.wait(.5)
                        continue
                    if not game and last == '启动游戏':
                        stop.wait(.6)
                        continue
                    client.screencap(frame, foreground_only=True)
                    hud = game and Daily154Navigation._overworld_hud_ready(frame)
                    fresh_start = bool(channel or last)
                    has_slot = (hud and callable(getattr(type(controller), 'active_character_slot', None))
                                and controller.active_character_slot(frame) is not None)
                    if game and not fresh_start and hud and has_slot:
                        log('已确认大世界，启动流程结束。')
                        return
                    if not ocr:
                        ocr = WindowsOcr()
                    source = None if game else channel
                    def identify():
                        if source == 'WeGame' and login_clicked and not authorized:
                            permission = profile_permission(frame, ocr, stop)
                            if permission:
                                return '允许 WeGame 使用微信昵称和头像', permission
                        return inspect_frame(frame, ocr, stop, source, reward, selected)

                    action, point = identify()
                    if login_clicked and action == '微信快捷登录':
                        action, point = '验证', None
                    if hud and action == '进入游戏' and not point:
                        ready += 1
                        has_slot = (callable(getattr(type(controller), 'active_character_slot', None))
                                    and controller.active_character_slot(frame) is not None)
                        # After a fresh launcher start (e.g. WeGame), wait 4 checks (~3.0s) in overworld so
                        # delayed daily monthly-card popups appear and get claimed before daily tasks begin.
                        fresh_start = bool(channel or last)
                        need_ready = 4 if fresh_start else (2 if has_slot else 4)
                        if ready >= need_ready:
                            log('已确认大世界，启动流程结束。')
                            return
                        stop.wait(.75 if fresh_start else (.18 if has_slot else .65))
                        continue
                    ready = 0
                    if status != action and not (action == '选择鸣潮' and selections >= 3):
                        status = action
                        log('启动流程：'+('请手动完成登录或验证，完成后会继续。' if action=='验证' else '等待或识别'+action))
                    if action == '选择鸣潮' and selected:
                        if selections >= 3:
                            if status != '需手动选择':
                                log('未确认鸣潮详情页，请手动选择鸣潮并启动，检测到游戏后将继续。')
                                status = '需手动选择'
                            stop.wait(1)
                            continue
                        if time.monotonic() < retry_at:
                            stop.wait(.5)
                            continue
                        last = None
                    if action in ('点击连接', '进入游戏') and last == action and connections < 4 and time.monotonic() >= reconnect_at:
                        last = None
                    if action in ('领取月卡', '关闭奖励') and last == action and time.monotonic() >= reconnect_at:
                        last = None
                    if point and action != last and not stop.is_set() and client.is_foreground():
                        with Image.open(frame) as im:
                            x, y = point
                            region = (x-45,y-12,x+45,y+12)
                            before = im.crop(region).convert('L')
                            size = im.size
                        client.screencap(frame, foreground_only=True)
                        with Image.open(frame) as im:
                            if im.size != size:
                                continue
                            diff = ImageChops.difference(before, im.crop(region).convert('L'))
                            diff_mean = ImageStat.Stat(diff).mean[0]
                            max_diff = 85 if action in ('启动游戏', '点击连接', '进入游戏') else 9
                            if action != '领取月卡' and diff_mean > max_diff:
                                now_m = time.monotonic()
                                if now_m - getattr(client, '_wwbs_skip_log_at', 0) >= 8:
                                    client._wwbs_skip_log_at = now_m
                                    log(f'启动流程：{action} 按钮动画波动较大（diff={diff_mean:.1f}>{max_diff}），稍后重试确认。')
                                continue
                        checked, updated = identify()
                        max_shift = 16 if action == '启动游戏' else (8 if action in ('点击连接', '进入游戏', '领取月卡') else 4)
                        if checked != action or not updated or max(abs(x-updated[0]), abs(y-updated[1])) > max_shift:
                            now_m = time.monotonic()
                            if now_m - getattr(client, '_wwbs_skip_log_at', 0) >= 8:
                                client._wwbs_skip_log_at = now_m
                                log(f'启动流程：{action} 复核未稳定（checked={checked}, updated={updated}），稍后重试。')
                            continue
                        if stop.is_set():
                            return
                        if not user32.IsWindow(hwnd) or client.hwnd != hwnd or window(None if game else channel) != hwnd:
                            continue
                        outcome = client.tap(x, y, precise=True, verify_bounds=True, foreground_only=True)
                        if not outcome.get('cancelled'):
                            last = action
                            if action in ('点击连接', '进入游戏'):
                                connections += 1
                                reconnect_at = time.monotonic()+8
                            elif action in ('领取月卡', '关闭奖励'):
                                reconnect_at = time.monotonic()+2.8
                            authorized |= action == '允许 WeGame 使用微信昵称和头像'
                            login_clicked |= action == "微信快捷登录"
                            if action == '选择鸣潮':
                                selections += 1
                                retry_at = time.monotonic()+6
                                selected = True
                            reward = action == '领取月卡'
                            log('已点击：'+action)
                    stop.wait(.85)
                except (BlankGameCapture, ClickTargetChanged) as exc:
                    ready = 0
                    if status != '重新定位':
                        status = '重新定位'
                        log(f'启动流程：画面切换，丢弃本次截图并重新定位窗口。{exc}')
                    stop.wait(.45)
    except (RuntimeError, OSError) as error:
        if not stop.is_set():
            raise TaskNeedsReview(f"启动鸣潮中止：{error}") from error
    finally:
        if ocr:
            ocr.close()
    if not stop.is_set():
        raise TaskNeedsReview('未确认进入大世界，请检查启动器、登录验证或活动弹窗，处理后重新运行。')
