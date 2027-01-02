from pathlib import Path
import tempfile
import unittest
from threading import Event
from unittest.mock import Mock, patch

from PIL import Image, ImageFilter, ImageOps

from tasks.combat_4c_entrance import EntranceFrame
from tasks.guide_challenges import (FORGERY_ZONES, FORGERY_ZONE_TEMPLATES, ForgeryChallenge, SCREENSHOT,
                                    _skip_target, forgery_category, run_story_skip)
from tasks.models import Step
from tasks.runner import TaskRunner


def frame(*words):
    return EntranceFrame(Image.new('RGB', (1920, 1080)), [
        {'words': [{'text': label, 'x': x, 'y': y, 'width': 70, 'height': 22}]}
        for label, x, y in words
    ])


class StoryTests(unittest.TestCase):
    def test_summary_requires_context_and_selects_right_button(self):
        skip = ('跳过剧情', 1240, 750)
        for pending in (False, True):
            for clue in [('剧情梗概', 890, 290), ('继续观看', 550, 750)]:
                self.assertEqual(_skip_target(frame(clue, skip), pending), ('confirm', (1275, 761)))
            self.assertEqual(_skip_target(frame(skip), pending), (None, None))
            self.assertEqual(_skip_target(frame(('剧情梗概', 890, 290), ('继续观看', 550, 750)), pending),
                             (None, None))

    def test_summary_without_ocr_needs_both_labels_aligned(self):
        scene = frame()
        for name, x in [('skip', 1300), ('continue', 615)]:
            with Image.open(Path(__file__).parents[1]/f'templates/daily/story_summary_{name}.png') as im:
                scene.image.paste(im, (x-68, 742))
            if name == 'skip':
                self.assertEqual(_skip_target(scene, True), (None, None))
        self.assertEqual(_skip_target(scene, False), ('confirm', (1300, 762)))
        self.assertEqual(_skip_target(EntranceFrame(scene.image.resize((960, 540)), []), True),
                         ('confirm', (650, 381)))

    def test_only_clicks_top_left_skip_or_confirmed_story_popup(self):
        self.assertEqual(_skip_target(frame(('跳过', 75, 66)), False), ('skip', (110, 77)))
        self.assertEqual(_skip_target(frame(('跳过', 1000, 650)), False), (None, None))
        popup = frame(('是否跳过', 810, 460), ('确认', 1200, 680))
        self.assertEqual(_skip_target(popup, True), ('confirm', (1235, 691)))
        self.assertEqual(_skip_target(popup, False), ('confirm', (1235, 691)))
        self.assertEqual(_skip_target(frame(('确认', 1200, 680)), True), (None, None))

    def test_skip_and_confirmation_allow_small_ocr_jitter_on_fresh_frames(self):
        runner = Mock(dry_run=False, stop_event=Event())
        controller = runner.controller
        controller.is_foreground.return_value = True
        controller.tap.return_value = {"cancelled": False}
        worker = Mock()
        worker.recognize.side_effect = [
            frame(('跳过', 75, 66)).lines,
            frame(('跳过', 78, 70)).lines,
            frame(('是否跳过', 810, 460), ('确定', 1200, 680)).lines,
            frame(('是否跳过', 810, 460), ('确定', 1204, 684)).lines,
        ]
        sleeps = iter((False, False, False, True))

        def wait(_latency):
            if next(sleeps):
                runner.stop_event.set()

        runner._sleep_interruptible.side_effect = wait
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"screen.png"
            frame().image.save(path)
            with patch("tasks.guide_challenges.SCREENSHOT", path), \
                 patch("tasks.guide_challenges.WindowsOcr", return_value=worker), \
                 patch("tasks.guide_challenges.time.monotonic", side_effect=[1, 2, 3, 4]):
                run_story_skip(runner)
        self.assertEqual(controller.screencap.call_count, 4)
        self.assertEqual([call.args for call in controller.tap.call_args_list], [(113, 81), (1239, 695)])
        self.assertTrue(all(call.kwargs["foreground_only"] for call in controller.tap.call_args_list))
        worker.close.assert_called_once()

    def test_unchanged_button_retries_and_summary_has_separate_cooldown(self):
        runner = Mock(dry_run=False, stop_event=Event())
        controller = runner.controller
        controller.is_foreground.return_value = True
        controller.tap.side_effect = [{'cancelled': True}, {}, {}, {}]
        worker = Mock()
        skip = frame(('跳过', 75, 66)).lines
        summary = frame(('剧情梗概', 890, 290), ('跳过剧情', 1240, 750)).lines
        worker.recognize.side_effect = [skip]*7 + [summary]*2
        times = [1, 1.1, 1.2, 1.3, 1.5, 1.7, 2, 2.2, 2.3]

        def wait(_latency):
            if controller.screencap.call_count == len(times):
                runner.stop_event.set()

        runner._sleep_interruptible.side_effect = wait
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'screen.png'
            frame().image.save(path)
            with patch('tasks.guide_challenges.SCREENSHOT', path), \
                 patch('tasks.guide_challenges.WindowsOcr', return_value=worker), \
                 patch('tasks.guide_challenges.time.monotonic', side_effect=times):
                run_story_skip(runner)
        self.assertEqual([call.args for call in controller.tap.call_args_list],
                         [(110, 77)]*3 + [(1275, 761)])
        self.assertTrue(any('重试' in call.args[0] for call in runner.log.call_args_list))

    def test_soft_skip_requires_the_vertical_stroke(self):
        scene = EntranceFrame(Image.new('RGB', (1920, 1080), (161, 177, 207)), [])
        with Image.open(Path(__file__).parents[1]/'templates/daily/story_skip_icon_light.png') as icon:
            scene.image.paste(icon.filter(ImageFilter.GaussianBlur(1.3)), (54, 160))
            self.assertEqual(_skip_target(scene, False)[0], 'skip')
            play = icon.copy()
            for y in range(15, 34):
                if not 22 <= y <= 26:
                    play.paste(play.getpixel((32, y)), (27, y, 32, y+1))
            scene.image.paste(play.filter(ImageFilter.GaussianBlur(.8)), (54, 160))
            self.assertEqual(_skip_target(scene, False), (None, None))

    def test_light_skip_icon_at_fractional_scales(self):
        scene = Image.new('RGB', (1920, 1080), (161, 177, 207))
        with Image.open(Path(__file__).parents[1]/'templates/daily/story_skip_icon_light.png') as icon:
            scene.paste(icon, (54, 160))
        for width in (1280, 1536):
            scaled = scene.resize((width, width*9//16))
            action, point = _skip_target(EntranceFrame(scaled, []), False)
            self.assertEqual(action, 'skip')
            self.assertAlmostEqual(point[0], 78*width/1920, delta=2)
            self.assertAlmostEqual(point[1], 184*width/1920, delta=2)

    def test_icon_only_skip_is_found_below_letterbox_and_ignores_right_side(self):
        template_path = Path(__file__).parents[1]/'templates/daily/story_skip_icon.png'
        with Image.open(template_path) as source:
            icon = source.convert('RGB')
        scene = Image.new('RGB', (1920, 1080))
        scene.paste(icon, (1733, 160))
        self.assertEqual(_skip_target(EntranceFrame(scene, []), False), (None, None))
        scene.paste(icon, (54, 160))
        for width in (1280, 1920, 2560):
            with self.subTest(width=width):
                scaled = scene.resize((width, width*9//16), Image.Resampling.BILINEAR)
                action, point = _skip_target(EntranceFrame(scaled, []), False)
                self.assertEqual(action, 'skip')
                self.assertAlmostEqual(point[0], 78*width/1920, delta=2)
                self.assertAlmostEqual(point[1], 184*width/1920, delta=2)


class ForgeryTests(unittest.TestCase):
    def test_five_selectable_domains_open_their_own_rows(self):
        screenshot = Path(__file__).parent/'fixtures/forgery-five-zones.png'
        runner = TaskRunner(Mock(), Mock(), dry_run=False)
        for target, expected_y in zip(FORGERY_ZONE_TEMPLATES, (266, 419, 572, 725, 878)):
            with self.subTest(target=target):
                ocr = Mock()
                challenge = ForgeryChallenge(runner, ocr, target)
                runner.controller.tap.reset_mock()
                self.assertTrue(challenge.select_row(screenshot))
                runner.controller.tap.assert_called_once_with(1741, expected_y)
                ocr.recognize.assert_not_called()

    def test_all_25_domains_ordered_by_region_and_weapon(self):
        self.assertEqual(len(FORGERY_ZONES), 25)
        self.assertEqual(len(set(FORGERY_ZONES)), 25)
        self.assertEqual(FORGERY_ZONES[:5], ("午夜的追忆", "午夜的暴雨", "午夜的污羽", "午夜的轰燃", "午夜的低鸣"))
        self.assertEqual(FORGERY_ZONES[5:10], ("陨翼云渊", "静灭云渊", "裂斩云渊", "碎蚀云渊", "沉熄云渊"))
        self.assertEqual(FORGERY_ZONES[10:15], ("荒萋旧殿", "残照终课", "灾逆旧殿", "虚诞终课", "余烬终课"))
        self.assertEqual(FORGERY_ZONES[15:20], ("赦罪庭园", "浸礼海渊", "赞颂庭园", "祝祭海渊", "告解海渊"))
        self.assertEqual(FORGERY_ZONES[20:25], ("熔毁废都", "旋雾之森", "侵蚀废都", "流月之森", "欲燃之森"))

    def test_resume_from_any_stage_inside_domain(self):
        step = Step(action='forgery_challenge', text='午夜的追忆')
        for stage, expect_enter, expect_start, expect_battle, expect_collect, expect_claim, expect_restarts in (
            ('prompt', 0, 2, 2, 2, 0, 1),
            ('domain_orb', 0, 2, 2, 2, 0, 1),
            ('battle', 0, 1, 2, 2, 0, 1),
            ('reward', 0, 1, 1, 2, 0, 1),
            ('claim', 0, 1, 1, 1, 1, 1),
            ('settlement', 0, 2, 2, 2, 0, 2),
        ):
            with self.subTest(stage=stage):
                runner = Mock(max_cycles=2, stop_event=Event())
                challenge = ForgeryChallenge(runner, Mock(), '午夜的追忆')
                challenge._detect_initial_stage = Mock(return_value=(stage, None))
                challenge.enter = Mock(return_value=True)
                challenge.start_combat = Mock(return_value=True)
                challenge.claim = Mock()
                challenge.run(step)
                self.assertEqual(challenge.enter.call_count, expect_enter)
                self.assertEqual(challenge.start_combat.call_count, expect_start)
                self.assertEqual(runner._run_tower_battle.call_count, expect_battle)
                self.assertEqual(runner._collect_daily_reward.call_count, expect_collect)
                self.assertEqual(challenge.claim.call_count, expect_claim)
                self.assertEqual(runner._click_daily_settlement_action.call_count, expect_restarts)

    def test_resume_from_team_detail_and_refill(self):
        from tasks.models import TaskNeedsReview
        step = Step(action='forgery_challenge', text='午夜的追忆')
        runner = Mock(max_cycles=1, stop_event=Event())
        challenge = ForgeryChallenge(runner, Mock(), '午夜的追忆')
        challenge._detect_initial_stage = Mock(return_value=('team', (1680, 980)))
        challenge._start_team_into_domain = Mock(return_value=True)
        challenge.enter = Mock(return_value=True)
        challenge.start_combat = Mock(return_value=True)
        challenge.run(step)
        challenge.enter.assert_not_called()
        challenge._start_team_into_domain.assert_called_once()
        challenge.start_combat.assert_called_once()

        detail_btn = Mock(center=(1680, 980))
        challenge2 = ForgeryChallenge(runner, Mock(), '午夜的追忆')
        challenge2._detect_initial_stage = Mock(return_value=('detail', ('荒萋旧殿', detail_btn)))
        challenge2.enter = Mock(return_value=True)
        challenge2.start_combat = Mock(return_value=True)
        challenge2.run(step)
        challenge2.enter.assert_called_once_with(start_detail=('荒萋旧殿', detail_btn))

        challenge3 = ForgeryChallenge(runner, Mock(), '午夜的追忆')
        challenge3._detect_initial_stage = Mock(return_value=('refill', None))
        with self.assertRaises(TaskNeedsReview):
            challenge3.run(step)

    def test_select_row_scrolls_in_requested_direction_for_new_domains(self):
        runner = Mock(stop_event=Event())
        challenge = ForgeryChallenge(runner, Mock(), '午夜的追忆')
        challenge.read = Mock(return_value=frame())
        runner.controller.screenshot_to_client.side_effect = lambda x, y: (x, y)
        self.assertTrue(challenge.select_row(SCREENSHOT, scroll_direction=-1))
        runner.controller.wheel_at.assert_called_once_with(1728, 670, -480)
        runner.controller.wheel_at.reset_mock()
        self.assertTrue(challenge.select_row(SCREENSHOT, scroll_direction=1))
        runner.controller.wheel_at.assert_called_once_with(1728, 670, 480)

    def test_approaches_start_orb_and_interacts_before_accepting_combat(self):
        runner = Mock(stop_event=Event())
        challenge = ForgeryChallenge(runner, Mock(), '目标领域')
        challenge.read = Mock(return_value=frame())
        challenge.loaded = Mock(return_value=True)
        runner._daily_reward_orb_location.return_value = (1280, 350, .9)
        # Enemy bars by themselves cannot bypass an unactivated orb.
        challenge.battle = lambda _path: True
        challenge.challenge_prompt = lambda _path: (
            runner._step_toward_challenge_orb.called and not runner.controller.press_key.called)
        time_now = [0.]
        runner._sleep_interruptible.side_effect = lambda seconds: time_now.__setitem__(0, time_now[0]+seconds)
        with patch('tasks.daily_checks.time.monotonic', side_effect=lambda: time_now[0]):
            self.assertTrue(challenge.start_combat(approach=True))
        runner._step_toward_challenge_orb.assert_called_once_with(SCREENSHOT, 1280)
        runner.controller.press_key.assert_called_once_with('F', 100)

    def test_reported_sidebar_opens_even_when_ocr_cannot_read_the_category(self):
        fixture = Path(__file__).parent/'fixtures/forgery-guide-sidebar-reported.png'
        with Image.open(fixture) as source:
            inactive = source.convert('RGB')
        active = inactive.copy()
        card = (94, 188, 334, 236)
        active.paste(ImageOps.invert(active.crop(card)), card[:2])
        with tempfile.TemporaryDirectory() as folder:
            screen = Path(folder)/'screen.png'
            runner = TaskRunner(Mock(), Mock(), dry_run=False)
            runner._capture_for_matching = Mock(side_effect=lambda path: (
                active if runner.controller.tap.called else inactive).save(path))
            runner._sleep_interruptible = Mock()
            runner._click_daily_template = Mock()
            ocr = Mock()
            with patch('tasks.guide_challenges.SCREENSHOT', screen):
                challenge = ForgeryChallenge(runner, ocr, '目标领域')
                challenge.battle = Mock(return_value=True)
                self.assertTrue(challenge.enter())
                self.assertEqual(forgery_category(screen), ((119, 212), True))
            runner.controller.tap.assert_called_once_with(119, 212)
            runner._click_daily_template.assert_not_called()
            ocr.recognize.assert_not_called()

    def test_opening_a_row_uses_its_own_button_and_not_adjacent_row(self):
        runner = Mock(stop_event=Event())
        challenge = ForgeryChallenge(runner, Mock(), '目标领域')
        challenge.read = Mock(return_value=frame(
            ('目标领域', 710, 420), ('前往', 1650, 300), ('直接挑战', 1650, 483)))
        self.assertTrue(challenge.select_row(SCREENSHOT))
        runner.controller.tap.assert_called_once_with(1685, 494)

    def test_repeat_runs_existing_battle_engine_with_forgery_preset(self):
        runner = Mock(max_cycles=2, stop_event=Event())
        challenge = ForgeryChallenge(runner, Mock(), '目标领域')
        challenge.enter = Mock(return_value=True)
        challenge.start_combat = Mock(return_value=True)
        step = Step(action='forgery_challenge')
        challenge.run(step)
        challenge.enter.assert_called_once()
        runner._click_daily_settlement_action.assert_called_once_with('restart')
        self.assertEqual(runner._run_tower_battle.call_count, 2)
        for run in runner._run_tower_battle.call_args_list:
            self.assertEqual(run.args, (step, SCREENSHOT))
            self.assertEqual(run.kwargs['mode'], 'forgery')


class EchoOverworldTests(unittest.TestCase):
    def test_overworld_waits_for_respawn_and_keeps_existing_4c_engine(self):
        runner = TaskRunner(Mock(), Mock(), dry_run=False, max_cycles=2)
        runner._run_4c_battle = Mock()
        runner._collect_4c_reward = Mock()
        runner._wait_4c_overworld_boss = Mock()
        runner._restart_4c_challenge = Mock()
        runner._run_4c_combat(Step(action='combat_4c', text='overworld'))
        self.assertEqual(runner._run_4c_battle.call_count, 2)
        runner._wait_4c_overworld_boss.assert_called_once()
        runner._restart_4c_challenge.assert_not_called()
        for collect in runner._collect_4c_reward.call_args_list:
            self.assertEqual(collect.kwargs, {})
