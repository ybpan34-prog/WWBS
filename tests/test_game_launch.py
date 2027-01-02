import unittest
from unittest.mock import Mock,patch
from pathlib import Path
import shutil
import game_launch as g


def rows(*items):
    return [(s,(i+10,50)) for i,s in enumerate(items)]


class LaunchTests(unittest.TestCase):
    def test_sidebar_without_ocr(self):
        screen = g.Image.new('L',(1600,900),10)
        with g.Image.open(Path(g.__file__).parent/'templates/wegame_wuwa.png') as row:
            screen.paste(row,(20,282))
        self.assertEqual(g.sidebar_game(screen),(77,298))
        screen.paste(10,(60,282,94,314))
        self.assertIsNone(g.sidebar_game(screen))

    def test_store_promotion(self):
        with g.tempfile.TemporaryDirectory() as folder:
            frame = Path(folder)/'store.png'
            screen = g.Image.new('L',(1600,900),10)
            with g.Image.open(Path(g.__file__).parent/'templates/wegame_wuwa.png') as row:
                screen.paste(row,(20,282))
            screen.save(frame)
            with patch.object(g,'lines',return_value=rows('商店','开始游戏')):
                self.assertEqual(g.inspect_frame(frame,Mock(),Mock(),'WeGame',False,True),('选择鸣潮',(77,298)))
            with patch.object(g,'lines',return_value=rows('安全验证')):
                self.assertEqual(g.inspect_frame(frame,Mock(),Mock(),'WeGame',False,False),('验证',None))

    def test_version_popup(self):
        screen = g.Image.new('RGB',(1600,900),'black')
        screen.paste('#ffaa33',(1260,824,1500,870))
        def add(name, pos):
            with g.Image.open(Path(g.__file__).parent/'templates'/('wegame_'+name+'.png')) as ref:
                screen.paste(ref,pos)
        add('start',(1342,831))
        def check():
            return g.wegame_detail(screen,(77,298))
        self.assertIsNone(check())
        screen.paste('#ffda84',(2,286,5,310))
        self.assertEqual(check(),('启动游戏',(1382,848)))
        add('event',(462,204))
        self.assertEqual(check(),('启动游戏',(1382,848)))
        # When the launch button is dimmed/blocked by a popup, close the popup first.
        screen.paste('#885511',(1260,824,1500,870))
        add('start',(1342,831))
        self.assertIsNone(check()[1])
        add('close',(1325,181))
        self.assertEqual(check(),('关闭版本活动',(1347,197)))

    def test_login_before_daily(self):
        with g.tempfile.TemporaryDirectory() as folder:
            frame = Path(folder)/'screen.png'
            screen = g.Image.new('L',(1920,1080),230)
            def add(name, pos):
                with g.Image.open(Path(g.__file__).parent/'templates'/('login_'+name+'.png')) as ref:
                    screen.paste(ref,pos)
                screen.save(frame)
            add('logo',(40,30))
            self.assertTrue(g.Daily154Navigation._overworld_hud_ready(frame))
            with patch.object(g,'lines',return_value=[]):
                self.assertEqual(g.inspect_frame(frame,Mock(),Mock(),None,False,False),('等待登录界面加载',None))
                add('connect',(898,992))
                self.assertEqual(g.inspect_frame(frame,Mock(),Mock(),None,False,False),('点击连接',(960,1010)))
            with patch.object(g,'lines',return_value=rows('安全验证')):
                self.assertEqual(g.inspect_frame(frame,Mock(),Mock(),None,False,False),('验证',None))

    def test_existing_launcher(self):
        with patch.object(g,'window',side_effect=lambda name: 42 if name=='WeGame' else None), patch.object(g,'discover') as discover:
            self.assertEqual(g.choose({}),('WeGame',None))
            discover.assert_not_called()

    def test_stale_launcher_path(self):
        with g.tempfile.TemporaryDirectory() as folder, patch.object(g,'window',return_value=None):
            exe = Path(folder)/'launcher.exe'
            exe.touch()
            with patch.object(g,'discover',return_value={'官服':str(exe)}):
                self.assertEqual(g.choose({'官服':'old'}),('官服',exe))

    def test_month(self):
        self.assertEqual(g.decide(rows("月相观测卡","点击领取")),("领取月卡",(11,50)))
        self.assertEqual(g.decide(rows("获得","点击空白处继续"),reward=True)[1],(11,50))
        self.assertIsNone(g.decide(rows("获得","点击空白处继续"))[1])

    def test_daily_card_full_caption_and_live_ocr(self):
        for word in ('月', '角'):
            caption = f'点击领取今日{word}相观测卡奖励'
            self.assertEqual(g.decide(rows('剩余13天', caption)), ('领取月卡', (11, 50)))
            for blocker in ('购买', '续费', '支付', '安全验证'):
                self.assertIsNone(g.decide(rows('剩余13天', caption, blocker))[1])
        self.assertIsNone(g.decide(rows('点击领取今日角相观测卡奖励'))[1])

    def test_no_payment(self):
        for s in ["购买","续费","充值","支付","到期"]:
            self.assertIsNone(g.decide(rows("月相观测卡",s,"领取"))[1])
        self.assertEqual(g.decide(rows("月相观测卡","立即续费","取消"))[1],(12,50))

    def test_verify(self):
        self.assertIsNone(g.decide(rows("验证码","进入游戏"))[1])
        self.assertIsNone(g.decide(rows("领取"))[1])
        self.assertIsNone(g.decide(rows("进入游戏","进入游戏"))[1])

    def test_launcher(self):
        self.assertEqual(g.decide(rows("启动游戏"),"官服")[1],(10,50))
        self.assertIsNone(g.decide(rows("更新中","启动游戏"),"官服")[1])
        self.assertIsNone(g.decide(rows("开始游戏"),"WeGame")[1])
        self.assertEqual(g.decide(rows("鸣潮","开始游戏"),"WeGame")[1],(10,50))
        self.assertEqual(g.decide(rows("鸣潮","开始游戏"),"WeGame",selected=True)[1],(11,50))
        self.assertEqual(g.decide(rows("鸣潮","启动"),"WeGame",selected=True),("启动游戏",(11,50)))
        self.assertEqual(g.decide(rows("鸣潮","启动"),"WeGame",selected=False),("选择鸣潮",(10,50)))

    def test_wegame_4_0_scaled_start_button(self):
        # Verify scaled WeGame 4.0 launch button at 1768x995 (~1.38x) matches cleanly.
        import cv2
        import numpy as np
        screen = g.Image.new('RGB', (1768, 995), 'black')
        screen.paste('#ffda84', (2, 390, 5, 420))
        screen.paste('#ebad58', (1287, 881, 1647, 950))
        with g.Image.open(Path(g.__file__).parent / 'templates' / 'wegame_start.png') as ref:
            scaled = ref.resize((round(ref.width * 1.38), round(ref.height * 1.38)))
            screen.paste(scaled, (1413, 891))
        result = g.wegame_detail(screen, (101, 402))
        self.assertIsNotNone(result)
        self.assertEqual(result[0], '启动游戏')
        self.assertIsNotNone(result[1])
        self.assertAlmostEqual(result[1][0], 1468, delta=12)
        self.assertAlmostEqual(result[1][1], 915, delta=12)

    def test_official_cyan_start_pill_and_negative_safety(self):
        with g.tempfile.TemporaryDirectory() as folder:
            frame = Path(folder) / 'official.png'
            image = g.Image.new('RGB', (1600, 900), (20, 20, 20))
            image.paste((8, 156, 196), (1260, 710, 1560, 780))
            # Add dark horizontal strokes simulating button text so dark_ratio check passes.
            image.paste((12, 24, 28), (1340, 730, 1480, 758))
            image.save(frame)
            with patch.object(g, 'lines', return_value=rows('进入游戏')):
                self.assertEqual(g.official_start_button(frame, Mock(), Mock()), (1410, 745))
            for bad_text in ('立即更新', '下载中', '暂停下载', '安全验证', '账号登录'):
                with patch.object(g, 'lines', return_value=rows(bad_text)):
                    self.assertIsNone(g.official_start_button(frame, Mock(), Mock()))
            with patch.object(g, 'lines', return_value=rows('进入戲')):
                self.assertEqual(g.official_start_button(frame, Mock(), Mock()), (1410, 745))

    def test_official_shimmer_animation_still_clicks_start(self):
        import threading
        stop = threading.Event()
        client = Mock(hwnd=42)
        client.is_foreground.return_value = True
        client.tap.side_effect = lambda *a, **kw: stop.set() or {}
        with g.tempfile.TemporaryDirectory() as folder:
            base = Path(folder) / 'base.png'
            shimmer = Path(folder) / 'shimmer.png'
            im1 = g.Image.new('RGB', (1600, 900), (20, 20, 20))
            im1.paste((61, 200, 193), (1260, 710, 1560, 780))
            im1.paste((12, 24, 28), (1340, 730, 1480, 758))
            im1.save(base)
            im2 = g.Image.new('RGB', (1600, 900), (20, 20, 20))
            # Simulate bright white sheen sweeping over the cyan button (diff ~55 > old limit 9!)
            im2.paste((141, 245, 240), (1260, 710, 1560, 780))
            im2.paste((40, 60, 65), (1340, 730, 1480, 758))
            im2.save(shimmer)
            frames = [base, shimmer]
            def cap(path, **kw):
                shutil.copyfile(frames.pop(0) if frames else shimmer, path)
            client.screencap.side_effect = cap
            with patch.object(g, 'window', side_effect=lambda ch=None: 42 if ch else None), \
                 patch.object(g, 'user32') as api, \
                 patch.object(g, 'WindowsOcr'), \
                 patch.object(g, 'inspect_frame', return_value=('启动游戏', (1410, 745))), \
                 patch.object(g, 'choose', return_value=('官服', None)), \
                 patch.object(g, 'ClientWindowController', return_value=client), \
                 patch.object(stop, 'wait'):
                api.IsIconic.return_value = False
                g.prepare(Mock(), {'channel': '官服'}, stop, Mock(), True)
            client.tap.assert_called_once_with(1410, 745, precise=True, verify_bounds=True, foreground_only=True)

    def test_pre_cancel(self):
        with patch.object(g,'window') as window:
            g.prepare(None,{},Mock(is_set=lambda:True),print,True)
            window.assert_not_called()

    def test_auto_off(self):
        with patch.object(g,'window',return_value=None),self.assertRaises(g.TaskNeedsReview):
            g.prepare(None,{'auto':False},Mock(is_set=lambda:False),print,False)

    def test_late_month(self):
        client=Mock(hwnd=42)
        client.screencap.side_effect=lambda p,**kw:shutil.copyfile('assets/run-notice/daily-start.jpg',p)
        client.tap.return_value={}
        def line(t):
            return {'words':[dict(text=t,x=140,y=70,width=40,height=16)]}
        month=[line("月相观测卡"),line("领取")]
        with patch.object(g,'window',return_value=42),patch.object(g,'user32') as api,patch.object(g,'WindowsOcr') as reader:
            api.IsIconic.return_value=False
            reader.return_value.recognize.side_effect=[[],month,month,[],[],[],[]]
            g.prepare(client,{},Mock(is_set=lambda:False),Mock(),False)
            client.tap.assert_called_once()
            reader.return_value.close.assert_called_once()

    def test_profile_dialog_only_accepts_wegame_nickname_and_avatar(self):
        import tempfile
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            frame = Path(d)/'frame.png'
            im = Image.new('RGB', (450, 324), 'white')
            im.paste((0, 192, 108), (30, 247, 220, 284))
            im.save(frame)
            reader = Mock()
            def line(text):
                return {'words':[dict(text=text, x=1, y=1, width=1, height=1)]}
            for permission, expected in [('你的昵称、头像', (125, 265)), ('你的手机号', None)]:
                reader.recognize.side_effect = [[line('WeGame客户端申请使用'), line(permission)], [line('允许')]]
                self.assertEqual(g.profile_permission(frame, reader, Mock()), expected)

    def test_embedded_consent_uses_card_coordinates(self):
        import tempfile
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            frame = Path(folder)/'screen.png'
            image = Image.new('RGB', (1200, 675), 'black')
            image.paste('white', (375, 172, 825, 496))
            image.paste((0, 192, 108), (405, 419, 595, 456))
            image.paste((0, 192, 108), (474, 519, 727, 564))
            image.save(frame)
            reader = Mock()
            with patch.object(g, 'lines', side_effect=[rows('WeGame客户端申请使用','你的昵称、头像'), rows('允许')]):
                self.assertEqual(g.profile_permission(frame, reader, Mock()), (500,437))
            for caption in ('使用微信扫一扫登录', '便用微信扫一一扫登录'):
                self.assertEqual(g.decide(rows(caption), 'WeGame'), ('验证', None))

    def test_focus_change_before_click_discards_stale_coordinates(self):
        import threading
        stop = threading.Event()
        client = Mock(hwnd=42)
        client.tap.side_effect = lambda *a, **kw: stop.set() or {}
        def capture(path, **kw):
            if client.screencap.call_count == 2:
                raise g.ClickTargetChanged('焦点变化')
            shutil.copyfile('assets/run-notice/daily-start.jpg',path)
        client.screencap.side_effect = capture
        actions = [('微信快捷登录', point) for point in [(410,320),(510,420),(510,420)]]
        with patch.object(g, 'window', side_effect=lambda ch=None:42 if ch else None), patch.object(g, 'user32') as api, patch.object(g,'WindowsOcr'), patch.object(g, 'inspect_frame', side_effect=actions), patch.object(g,'choose',return_value=('WeGame',None)), patch.object(g,'ClientWindowController',return_value=client), patch.object(stop,'wait'):
            api.IsIconic.return_value = False
            g.prepare(Mock(), {}, stop, Mock(), True)
        client.tap.assert_called_once_with(510,420,precise=True,verify_bounds=True,foreground_only=True)

    def test_login_verification_never_clicks(self):
        for text in ("扫码登录", "安全验证", "验证码"):
            self.assertEqual(g.decide(rows(text, "微信快捷登录"), "WeGame"), ("验证", None))
        for text in ("手机号登录", "密码登录", "请输入手机号"):
            self.assertEqual(g.decide(rows(text, "点击连接")), ("验证", None))

    def test_official_ocr_connect_and_enter_game(self):
        self.assertEqual(g.decide(rows("点击连接")), ("点击连接", (10, 50)))
        self.assertEqual(g.decide(rows("开始连接")), ("点击连接", (10, 50)))
        self.assertEqual(g.decide(rows("点击进入游戏。")), ("进入游戏", (10, 50)))

    def test_login_click_once_then_wait(self):
        import threading
        stop = threading.Event()
        client = Mock(hwnd=42)
        client.screencap.side_effect=lambda p,**kw:shutil.copyfile('assets/run-notice/daily-start.jpg',p)
        client.tap.return_value={}
        calls=[]
        def inspect(*args):
            calls.append(True)
            if len(calls)==4:
                stop.set()
            return "微信快捷登录", (601,541)
        with patch.object(g,'window',side_effect=lambda ch=None:42 if ch else None),patch.object(g,'user32') as api,patch.object(g,'WindowsOcr'),patch.object(g,'inspect_frame',side_effect=inspect),patch.object(g,'choose',return_value=('WeGame',Path('wegame.exe'))),patch.object(g,'ClientWindowController',return_value=client),patch.object(stop,'wait'):
            api.IsIconic.return_value=False
            g.prepare(Mock(),{},stop,Mock(),True)
        client.tap.assert_called_once()
