import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from app import App
from tasks.models import Step, TaskNeedsReview, WeeklyTask
from tasks.runner import TaskRunner
from tasks.second_solaris import (
    AcademyFrame, EndingCheckpoint, FestivalRoute, RewardReview, _overview_action, academy_page,
    playable_action, run_second_solaris, schedule_action,
)


def frame(*rows, image=None):
    return AcademyFrame(image or Image.new('RGB', (1920, 1080)), [
        {'words': [{'text': text, 'x': x, 'y': y, 'width': len(text)*24, 'height': 26}]}
        for text, x, y in rows
    ])


class SecondSolarisTests(unittest.TestCase):
    def test_story_advances_inside_dialogue_paper(self):
        screen = frame(('卡提希娅没戴棒球帽', 530, 925))
        action = playable_action(screen, '学院剧情')
        self.assertEqual(action.label, '推进学院剧情')
        self.assertEqual(action.point, (1306, 972))
        self.assertEqual(screen.story_advance('单句推进学院剧情').point, action.point)

    def test_secret_event_confirms_highlighted_option(self):
        image = Image.new('RGB', (1920, 1080))
        ImageDraw.Draw(image).rectangle((517, 770, 526, 847), fill='#f9e46b')
        rows = (('黑暗沉重的秘密', 835, 126),
                ('接过试卷，装作什么都没看见', 563, 653),
                ('大为震惊，求老师放过自己', 563, 796))
        selected = playable_action(frame(*rows, image=image), None)
        self.assertEqual(selected.key, 'F')
        self.assertGreater(selected.point[1], 790)
        fallback = playable_action(frame(*rows), None)
        self.assertEqual(fallback.key, '')
        self.assertLess(fallback.point[1], 690)

    def test_commission_tutorial_requires_the_banner_and_instruction(self):
        image = Image.new('RGB', (1920, 1080))
        draw = ImageDraw.Draw(image)
        draw.rectangle((596, 291, 1469, 377), fill='white')
        instruction = ('学院的伙伴有时会发布特别委托', 650, 313)
        self.assertTrue(frame(instruction, image=image).timed_commission_guide())
        self.assertFalse(frame(instruction).timed_commission_guide())
        self.assertFalse(frame(('特别委托', 650, 313), image=image).timed_commission_guide())

    def test_runner_retries_once_before_reporting_review(self):
        warning = Mock()
        runner = TaskRunner(Mock(), Mock(), dry_run=False, warning=warning)
        task = WeeklyTask(name='第二索拉', steps=[Step(action='second_solaris')])
        with patch.object(runner, '_run_task_once', side_effect=[
                TaskNeedsReview('停在学院地图'), TaskNeedsReview('仍停在学院地图')]) as run:
            with self.assertRaisesRegex(TaskNeedsReview, '仍停在学院地图'):
                runner.run_task(task)
        self.assertEqual(run.call_count, 2)
        self.assertTrue(all(args == (task,) for args, _ in run.call_args_list))
        warning.assert_called_once_with('「第二索拉」正在从当前画面重试。')

    def test_runner_returns_on_successful_retry(self):
        runner = TaskRunner(Mock(), Mock(), dry_run=False)
        task = WeeklyTask(name='第二索拉', steps=[Step(action='second_solaris')])
        with patch.object(runner, '_run_task_once', side_effect=[OSError('截图被占用'), None]) as run:
            runner.run_task(task)
        self.assertEqual(run.call_count, 2)

    def test_tutorial_clicks_only_the_glowing_outline_and_immediately_reads_next_frame(self):
        image = Image.new('RGB', (1920, 1080), '#191e30')
        draw = ImageDraw.Draw(image)
        draw.rectangle((650, 310, 1400, 391), fill='white')
        draw.rectangle((1060, 588, 1299, 719), outline='#ffe6a0', width=9)
        instruction = ('请点击高亮区域继续', 780, 335)
        expected = (1180, 654)
        self.assertEqual(frame(instruction, image=image).tutorial_highlight(), expected)
        self.assertFalse(frame(('学院地图', 780, 335), image=image).tutorial_instruction())
        runner = Mock(dry_run=False, stop_event=Event())

        with TemporaryDirectory() as folder:
            screenshot = Path(folder)/'academy.png'
            image.save(screenshot)

            def capture(*_args, **_kwargs):
                if runner._capture_for_matching.call_count == 3:
                    runner.stop_event.set()
                    return False
                return True

            runner._capture_for_matching.side_effect = capture
            with (patch('tasks.second_solaris.SCREENSHOT', screenshot),
                  patch('tasks.second_solaris.WindowsOcr') as ocr,
                  patch.object(runner.stop_event, 'wait', wraps=runner.stop_event.wait) as wait):
                ocr.return_value.recognize.return_value = frame(instruction).lines
                runner.controller.tap.side_effect = lambda *_args, **_kwargs: wait.assert_not_called()
                run_second_solaris(runner)
                self.assertEqual(wait.call_count, 2)
        runner.controller.tap.assert_called_once_with(*expected, precise=True, verify_bounds=True)
        self.assertEqual(runner._capture_for_matching.call_count, 3)

    def test_calendar_handles_date_joined_to_the_weekday(self):
        self.assertEqual(frame(('010/28周一', 72, 60)).date(), (10, 28))

    def test_festival_outing_takes_priority_over_locked_schedule(self):
        screen = frame(('阶段目标', 1450, 153), ('角色档案', 423, 802), ('日程安排', 1494, 983),
                       ('学院百年校庆', 1692, 981))
        self.assertEqual(academy_page(screen), '学院宿舍')
        self.assertEqual(playable_action(screen, '学院宿舍').label, '外出参加学院百年校庆')

    def test_festival_exit_prompt_can_advance_the_day(self):
        screen = frame(('前往该地点后，将结束今日的地图探索', 714, 467), ('确认', 1340, 888))
        self.assertEqual(academy_page(screen), '校庆探索结束确认')
        self.assertEqual(playable_action(screen, '校庆探索结束确认').label, '确认')

    def test_preparing_for_the_festival_still_uses_the_regular_campus_map(self):
        screen = frame(('04/18', 90, 70), ('角色档案', 770, 62), ('个人背包', 1006, 62),
                       ('协助学生理事会筹备学院百年校庆', 1449, 229), ('操场', 1111, 735))
        self.assertEqual(academy_page(screen), '学院地图')
        self.assertEqual(playable_action(screen, '学院地图').label, '操场')

    def test_festival_right_edge_marker_pans_towards_hidden_venue(self):
        image = Image.new('RGB', (1920, 1080), '#bccaab')
        draw = ImageDraw.Draw(image)
        draw.ellipse((1789, 278, 1826, 316), fill='#f53446')
        draw.rectangle((667, 650, 861, 704), fill='#ffad54')
        screen = frame(('角色档案', 770, 62), ('个人背包', 1006, 62), ('学院百年校庆', 260, 193),
                       ('学院商店', 720, 728), image=image)
        action = playable_action(screen, academy_page(screen), FestivalRoute())
        self.assertEqual(action.label, '查看右侧的校庆地点')
        self.assertLess(action.drag_to[0], action.point[0])

    def test_ceremony_map_recognizes_left_venue_when_date_and_title_are_missed(self):
        image = Image.new('RGB', (1920, 1080), '#bccaab')
        draw = ImageDraw.Draw(image)
        draw.rectangle((205, 181, 438, 242), fill='#ffad54')
        draw.rectangle((147, 385, 315, 432), fill='#ffad54')
        draw.ellipse((311, 421, 345, 454), fill='#ef3648')
        screen = frame(('角色档案', 770, 62), ('个人背包', 1006, 62), ('中央广场', 563, 649), image=image)
        action = playable_action(screen, academy_page(screen), FestivalRoute())
        self.assertEqual(action.label, '前往有提示的校庆地点')
        self.assertLess(action.point[0], 250)

    def test_exam_outing_reuses_event_confirmation(self):
        screen = frame(('是否外出参加期末综合测验', 790, 449), ('确认', 1340, 887))
        self.assertEqual(academy_page(screen), '学院出行确认')
        self.assertEqual(playable_action(screen, '学院出行确认').label, '确认')

    def test_final_exam_uses_the_same_map_entrance_as_the_regular_exam(self):
        prompt = frame(('是否外出参加最终检定考试', 770, 449), ('确认', 1340, 887))
        self.assertEqual(academy_page(prompt), '学院出行确认')
        screen = frame(('最终检定考', 1650, 223), ('教学楼', 923, 429))
        self.assertEqual(playable_action(screen, '学院地图').label, '前往教学楼参加测验')

    def test_surprise_exam_follows_the_hall_marker(self):
        image = Image.new('RGB', (1920, 1080), '#bccaab')
        ImageDraw.Draw(image).ellipse((1712, 414, 1748, 456), fill='#ed776f')
        screen = frame(('突击考验，堂堂袭来！', 1470, 241), ('教学楼', 923, 429), image=image)
        self.assertEqual(playable_action(screen, '学院地图').label, '前往礼堂参加突击考验')

    def test_waits_for_buildings_to_render_instead_of_returning_home(self):
        labels = (('角色档案', 770, 62), ('个人背包', 1006, 62), ('15%', 1315, 58), ('回家', 1750, 997))
        screen = frame(*labels)
        self.assertEqual(academy_page(screen), '学院地图')
        self.assertIsNone(playable_action(screen, '学院地图'))
        location = frame(*labels, ('理科教室', 600, 356))
        self.assertEqual(playable_action(location, '学院地图').label, '理科教室')

    def test_farewell_outing_is_recognized_without_the_participate_word(self):
        prompt = frame(('是否外出，与同伴们道别', 788, 449),
                       ('外出后，将于本日剧情结束时返回主界面', 683, 490), ('确认', 1340, 887))
        self.assertEqual(academy_page(prompt), '学院出行确认')
        self.assertEqual(playable_action(prompt, '学院出行确认').label, '确认')

    def test_story_skip_modal_uses_visible_confirm_when_button_text_is_missing(self):
        image = Image.new('RGB', (1920, 1080), '#254354')
        ImageDraw.Draw(image).rounded_rectangle((1097, 872, 1549, 928), radius=28, fill='white')
        screen = frame(('是否快速跳过剧情至下一个选项', 739, 451), image=image)
        self.assertEqual(academy_page(screen), '跳过剧情确认')
        self.assertEqual(playable_action(screen, '跳过剧情确认').point, (1325, 902))

    def test_ending_summary_uses_the_gray_skip_button_on_the_white_summary_page(self):
        image = Image.new('RGB', (1920, 1080), '#efebe6')
        draw = ImageDraw.Draw(image)
        draw.ellipse((1801, 42, 1864, 106), fill='#a8a8a8')
        draw.polygon(((1821, 56), (1839, 73), (1821, 90)), fill='white')
        draw.rectangle((1841, 56, 1846, 89), fill='white')
        self.assertIsNone(academy_page(frame(image=image)))
        summary = frame(('学生理事会等级2', 1100, 782), image=image)
        self.assertEqual(academy_page(summary), '学年总结')
        self.assertEqual(playable_action(summary, academy_page(summary)).label, '跳过学年总结')
        self.assertEqual(playable_action(summary, academy_page(summary)).point, (1832, 73))

    def test_shorekeeper_epilogue_prompt_has_its_own_confirmation(self):
        screen = frame(('前往黑海岸，找守岸人聊聊……', 751, 470), ('确认', 977, 887))
        self.assertEqual(academy_page(screen), '守岸人后日谈提示')
        self.assertEqual(playable_action(screen, academy_page(screen)).point, (1001, 900))

    def test_closes_finished_letter_even_if_ocr_misses_the_page_number(self):
        image = Image.new('RGB', (1920, 1080), '#34535d')
        draw = ImageDraw.Draw(image)
        draw.rectangle((355, 68, 1570, 1013), fill='#f2f0e2')
        draw.line(((1694, 942), (1708, 955), (1742, 921)), fill='#c7ff9e', width=12)
        screen = frame(('本次全国大赛预选赛成绩为', 448, 233), image=image)
        self.assertEqual(academy_page(screen), '学院书信')
        self.assertEqual(playable_action(screen, '学院书信').key, 'SPACE')

    def test_waits_for_dialogue_during_scene_transition(self):
        blank = frame(('长按加速', 1720, 989))
        self.assertEqual(academy_page(blank), '学院剧情')
        self.assertIsNone(playable_action(blank, '学院剧情'))
        dialogue = frame(('晚霞从走廊两侧的窗户斜洒进来', 648, 925), ('长按加速', 1720, 989))
        self.assertEqual(playable_action(dialogue, '学院剧情').label, '推进学院剧情')

    def test_farewell_map_follows_visible_event_marker_without_a_festival_ribbon(self):
        image = Image.new('RGB', (1920, 1080), '#bccaab')
        ImageDraw.Draw(image).ellipse((313, 421, 346, 452), fill='#f53446')
        screen = frame(('个背包', 1168, 109), ('距离离开小镇还有1天', 1451, 334), image=image)
        self.assertEqual(academy_page(screen), '学院地图')
        self.assertEqual(playable_action(screen, '学院地图').label, '前往有提示的道别地点')

    def test_farewell_map_ignores_red_attribute_grade_inside_the_status_panel(self):
        image = Image.new('RGB', (1920, 1080), '#bccaab')
        draw = ImageDraw.Draw(image)
        draw.ellipse((321, 729, 353, 764), fill='#f53446')
        draw.ellipse((787, 944, 819, 976), fill='#f53446')
        screen = frame(('个背包', 1168, 109), ('距离离开小镇还有1天', 1451, 334), image=image)
        self.assertGreater(playable_action(screen, academy_page(screen)).point[0], 600)

    def test_exam_result_dismisses_even_when_ocr_misses_the_complete_button(self):
        image = Image.new('RGB', (1920, 1080), '#254354')
        draw = ImageDraw.Draw(image)
        draw.rectangle((678, 127, 1295, 1006), fill='#f0f5ef')
        draw.ellipse((1180, 100, 1344, 264), fill='#edf0f7')
        draw.rounded_rectangle((805, 896, 1160, 953), radius=28, fill='#30476d')
        screen = frame(image=image)
        self.assertEqual(academy_page(screen), '校庆解谜结算')
        self.assertEqual(playable_action(screen, academy_page(screen)).point, (983, 924))

    def test_coming_of_age_ceremony_takes_priority_and_can_be_confirmed(self):
        home = frame(('阶段目标', 1450, 153), ('角色档案', 423, 802), ('日程安排', 1494, 983),
                     ('成人礼庆典', 1692, 981))
        self.assertEqual(playable_action(home, '学院宿舍').label, '外出参加成人礼庆典')
        prompt = frame(('是否外出参加成人礼庆典', 785, 449), ('确认', 1340, 887))
        self.assertEqual(academy_page(prompt), '学院出行确认')
        self.assertEqual(playable_action(prompt, '学院出行确认').label, '确认')

    def test_unscheduled_week_cancels_outing_and_uses_schedule_shortcut(self):
        prompt = frame(('本周尚未进行日程安排，是否要直接外出', 690, 452), ('取消', 571, 887))
        self.assertEqual(academy_page(prompt), '尚未安排日程')
        self.assertEqual(playable_action(prompt, academy_page(prompt)).label, '返回安排本周日程')
        home = frame(('周一', 112, 111), ('日程安排', 1500, 983), ('外出', 1732, 983))
        self.assertEqual(playable_action(home, '学院宿舍').key, 'E')

    def test_ending_checkpoint_writes_only_an_empty_slot_and_verifies_the_saved_date(self):
        checkpoint = EndingCheckpoint()
        confirm = frame(('是否确认覆盖此存档位', 799, 469), ('确认', 1340, 887))
        self.assertIsNone(checkpoint.next(confirm, academy_page(confirm)))
        labels = (('档案管理', 125, 56), ('档案存储', 220, 171), ('自动存档', 820, 239),
                  ('12/02', 232, 303))
        storage = frame(*labels, ('暂无存档', 510, 681), ('暂无存档', 1275, 681))
        self.assertEqual(academy_page(storage), '档案存储')
        self.assertLess(checkpoint.next(storage, '档案存储').point[0], 900)
        self.assertEqual(checkpoint.next(confirm, academy_page(confirm)).label, '确认')
        self.assertEqual(checkpoint.next(frame(), '结局分流').label, '打开学院手册核对结局存档')
        verified = frame(*labels, ('12/02', 231, 675))
        self.assertEqual(checkpoint.next(verified, '档案存储').label, '已核对 12 月 2 日存档')
        self.assertTrue(checkpoint.saved)
        checkpoint.request_alternate()
        wrong = frame(('档案管理', 126, 55), ('档案读取', 220, 171), ('10/28', 231, 675))
        self.assertIsNone(checkpoint.next(wrong, academy_page(wrong)))
        archive = frame(('档案管理', 126, 55), ('档案读取', 220, 171), ('12/02', 231, 675))
        self.assertEqual(checkpoint.next(archive, academy_page(archive)).label, '读取 12 月 2 日结局存档')
        load = frame(('是否确认读取此存档', 799, 469), ('确认', 1340, 887))
        self.assertEqual(checkpoint.next(load, academy_page(load)).label, '确认读取结局存档')
        self.assertFalse(checkpoint.alternate)
        checkpoint.mark_load_confirmed()
        self.assertTrue(checkpoint.alternate)
        checkpoint.request_alternate()
        self.assertIsNone(checkpoint.next(archive, '档案读取'))

    def test_shorekeeper_ending_switches_only_when_its_branch_is_unlocked(self):
        text = (('你品味了一下守岸人话里的含义', 1090, 373),
                ('是说我什么时候离开小镇', 1200, 524), ('是说回到原本的世界吗', 1200, 664))
        image = Image.new('RGB', (1920, 1080), '#537999')
        locked = frame(*text, image=image)
        self.assertEqual(academy_page(locked), '守岸人结局选项')
        self.assertIn('什么时候离开小镇', playable_action(locked, academy_page(locked)).label)
        draw = ImageDraw.Draw(image)
        draw.rectangle((850, 633, 1750, 722), fill='#fffde9')
        draw.polygon(((875, 668), (893, 668), (893, 648), (928, 677),
                      (893, 706), (893, 687), (875, 687)), fill='#86ad69')
        available = frame(*text, image=image)
        self.assertEqual(playable_action(available, academy_page(available)).label, '回到原本的世界')
        self.assertIn('什么时候离开小镇', playable_action(
            available, academy_page(available), alternate_ending=True).label)

    def test_ceremony_requires_opening_the_draw_then_uses_only_available_tickets(self):
        plaza = frame(('中央广场', 110, 168), ('成人礼庆典', 248, 251), ('幸运抽赏', 1534, 541))
        self.assertEqual(academy_page(plaza), '成人礼广场')
        self.assertEqual(playable_action(plaza, '成人礼广场').label, '打开幸运抽赏')
        self.assertEqual(playable_action(plaza, '成人礼广场', ceremony_draw_done=True).label,
                         '返回成人礼地图')
        labels = (('吱吱抽赏', 265, 53), ('奖励进度', 96, 118), ('试试手气', 1580, 895))
        screen = frame(*labels)
        self.assertEqual(academy_page(screen), '成人礼抽赏')
        self.assertEqual(playable_action(screen, '成人礼抽赏').label, '关闭成人礼抽赏')
        image = Image.new('RGB', (1920, 1080))
        ImageDraw.Draw(image).polygon(((1826, 862), (1837, 873), (1826, 884), (1815, 873)), fill='#ef3648')
        self.assertEqual(playable_action(frame(*labels, image=image), '成人礼抽赏').label, '试试手气')
        ticket = frame(('向左滑动刮开', 872, 854))
        self.assertEqual(playable_action(ticket, academy_page(ticket)).label, '跳过刮奖动画')
        result = frame(('再来一张', 1607, 920))
        self.assertEqual(playable_action(result, academy_page(result)).label, '关闭刮奖结果')
        payment = frame(('消耗9000进行刮奖', 815, 470), ('取消', 572, 887), ('确认', 1340, 887))
        self.assertEqual(playable_action(payment, academy_page(payment)).label, '跳过消耗徽记的刮奖')

    def test_ceremony_map_follows_pending_location_near_top_before_revisiting_plaza(self):
        image = Image.new('RGB', (1920, 1080))
        draw = ImageDraw.Draw(image)
        draw.rectangle((607, 149, 716, 175), fill='#ffad54')
        draw.ellipse((760, 172, 789, 202), fill='#ed3345')
        screen = frame(('角色档案', 770, 62), ('个人背包', 1006, 62),
                       ('成人礼庆典', 265, 193), ('中央广场', 1040, 402), image=image)
        action = playable_action(screen, academy_page(screen), FestivalRoute())
        self.assertEqual(action.label, '前往有提示的校庆地点')
        self.assertLess(action.point[1], 125)

    def test_ceremony_map_pans_for_offscreen_locations_with_bounded_attempts(self):
        screen = frame(('角色档案', 770, 62), ('个人背包', 1006, 62), ('成人礼庆典', 265, 193))
        route = FestivalRoute()
        actions = [playable_action(screen, academy_page(screen), route) for _ in range(5)]
        self.assertTrue(all(action.label == '寻找地图上剩余的成人礼地点' for action in actions))
        self.assertLess(actions[0].drag_to[0], actions[0].point[0])
        self.assertIsNone(playable_action(screen, academy_page(screen), route))

    def test_exam_answers_match_text_instead_of_card_order(self):
        screen = frame(('直角三角形中的勾股定理', 1060, 169),
                       ('斜边的两倍', 1257, 621), ('斜边的平方', 1257, 914))
        self.assertEqual(playable_action(screen, '学院剧情').label, '斜边的平方')

    def test_ineligible_commission_returns_to_location_without_reopening_it(self):
        screen = frame(('委托目标', 777, 645), ('委托奖励', 1280, 645), ('接取委托', 1207, 972),
                       ('204/239', 775, 557), ('125/46', 1130, 557))
        self.assertEqual(academy_page(screen), '特别委托')
        self.assertEqual(playable_action(screen, '特别委托').label, '委托条件未达标，返回地点')
        location = frame(('周六', 119, 110), ('特别委托', 485, 520), ('校园清洁', 1510, 570))
        self.assertEqual(playable_action(location, '学院地点').label, '特别委托')
        self.assertEqual(playable_action(location, '学院地点', skip_commission=True).label, '校园清洁')

    def test_eligible_commission_can_still_be_accepted_and_submitted(self):
        eligible = frame(('接取委托', 1207, 972), ('239/239', 775, 557))
        self.assertEqual(playable_action(eligible, '特别委托').label, '接取委托')
        completed = frame(('提交委托', 1207, 972), ('204/239', 775, 557))
        self.assertEqual(playable_action(completed, '特别委托').label, '提交委托')

    def test_ordinary_story_cards_use_visible_arrow_but_leave_ending_choices_to_route(self):
        image = Image.new('RGB', (1920, 1080), '#34576b')
        draw = ImageDraw.Draw(image)
        for y in (468, 608):
            draw.rectangle((844, y-48, 1760, y+48), fill='#fffbe9')
            draw.polygon(((875, y-8), (893, y-8), (893, y-23), (928, y),
                          (893, y+23), (893, y+8), (875, y+8)), fill='#86ad69')
        options = (('是我', 1326, 455), ('怎么了', 1316, 595))
        screen = frame(('请问是你吗', 1030, 303), *options, image=image)
        self.assertEqual(playable_action(screen, None).label, '是我')
        screen = frame(('你选择哪个结局', 1030, 303), *options, image=image)
        self.assertIsNone(playable_action(screen, None))

    def test_handbook_opens_once_when_its_red_badge_appears(self):
        review = RewardReview()
        image = Image.new('RGB', (1920, 1080))
        draw = ImageDraw.Draw(image)
        draw.polygon(((507, 700), (518, 712), (507, 724), (496, 712)), fill='#ef3648')
        self.assertIsNone(review.handbook_action(frame(image=image)))
        draw.polygon(((1848, 40), (1859, 52), (1848, 64), (1837, 52)), fill='#ef3648')
        screen = frame(image=image)
        self.assertEqual(review.handbook_action(screen).label, '打开学院手册领取奖励')
        self.assertIsNone(review.handbook_action(screen))
        self.assertIsNone(review.handbook_action(frame()))
        self.assertIsNotNone(review.handbook_action(screen))

    def test_home_scans_permanent_rewards_even_without_badge(self):
        labels = (('限时奖励', 124, 581), ('常驻奖励', 124, 812), ('继续旅程', 1504, 918))
        review = RewardReview()
        self.assertEqual(_overview_action(frame(*labels), '学院首页', review).label, '常驻奖励')
        image = Image.new('RGB', (1920, 1080))
        ImageDraw.Draw(image).polygon(((218, 688), (229, 700), (218, 712), (207, 700)), fill='#ef3648')
        screen = frame(*labels, image=image)
        self.assertEqual(_overview_action(screen, '学院首页', review).label, '常驻奖励')
        review.checked.add('常驻奖励')
        self.assertEqual(_overview_action(screen, '学院首页', review).label, '继续旅程')

    def test_resuming_in_dorm_rechecks_handbook_entry_until_it_is_observed(self):
        review = RewardReview()
        screen = frame()
        self.assertEqual(review.handbook_action(screen, inspect_permanent=True).label,
                         '打开学院手册核对常驻奖励')
        self.assertEqual(review.handbook_action(screen, inspect_permanent=True).label,
                         '打开学院手册核对常驻奖励')
        self.assertEqual(_overview_action(screen, '学院手册', review).label, '返回学院日程')
        self.assertIsNone(review.handbook_action(screen, inspect_permanent=True))

    def test_limited_rewards_completed_or_expired_do_not_finish_permanent_rewards(self):
        review = RewardReview()
        review.complete.add('限时奖励')
        self.assertFalse(review.finished())
        review.complete.clear()
        screen = frame(('限时奖励已结束', 1400, 610), ('常驻奖励', 124, 812))
        self.assertEqual(_overview_action(screen, '学院首页', review).label, '常驻奖励')
        self.assertFalse(review.finished())
        review.complete.add('常驻奖励')
        self.assertTrue(review.finished())

    def test_permanent_rewards_route_uses_remaining_companion_ending(self):
        review = RewardReview()
        review.pending['常驻奖励'] = ('通过天马集团的最终考察', '达成长离相伴结局焰火的温度')
        self.assertEqual(review.companion_goal(), '长离')
        screen = frame(('加入社团联合', 1450, 540), ('加入学生理事会', 1450, 600))
        self.assertEqual(screen.story_choice(review.companion_goal()).label, '加入学生理事会')
        screen = frame(('健康的身体与美学的造诣', 1450, 410),
                       ('学业的追求与逻辑的锻炼', 1450, 510), ('显赫的名望与雄厚的财力', 1450, 610))
        self.assertEqual(screen.story_choice('长离').label, '学业的追求与逻辑的锻炼')
        self.assertEqual(screen.story_choice('卡提希娅').label, '健康的身体与美学的造诣')

    def test_reward_list_drags_thumb_when_click_does_not_move_the_list(self):
        image = Image.new('RGB', (1920, 1080))
        ImageDraw.Draw(image).rectangle((1834, 167, 1840, 460), fill='#cee8e3')
        screen = frame(('常驻奖励', 126, 52), ('完成特别委托', 790, 230), ('进行中', 1660, 240),
                       image=image)
        review = RewardReview()
        for _ in range(2):
            click = review.next(screen, '常驻奖励')
            self.assertEqual(click.label, '查看下一页常驻奖励')
            self.assertEqual(click.point[0], 1837)
            self.assertGreater(click.point[1], 460)
        drag = review.next(screen, '常驻奖励')
        self.assertEqual(drag.label, '拖动常驻奖励滚动条')
        self.assertGreater(drag.drag_to[1], drag.point[1])

    def test_academy_home_starts_new_year_only_after_verified_ending_is_recorded(self):
        screen = frame(('继续旅程', 1504, 918), ('开始新学期', 1600, 723))
        review = RewardReview()
        self.assertEqual(_overview_action(screen, '学院首页', review).label, '继续旅程')
        review.start_next_year = True
        self.assertEqual(_overview_action(screen, '学院首页', review).label, '开始新学期')

    def test_cashier_event_uses_the_requested_flavor(self):
        screen = frame(('有顾客来啦！', 860, 184),
                       ('顾客说想来一份口味刺激的食物，该向他推荐哪份商品呢', 548, 256),
                       ('超大份冰激凌', 580, 620), ('青枝月桂沙拉', 580, 740), ('今州冒菜', 580, 852))
        self.assertEqual(academy_page(screen), '学院兼职点单')
        self.assertEqual(playable_action(screen, '学院兼职点单').label, '冒菜')

    def test_final_exam_prefers_the_matching_answer_over_first_visible_card(self):
        screen = frame(('同一均匀介质中，光发生反射时，反射角等于什么', 1000, 260),
                       ('入射光线与镜面的夹角', 1190, 505), ('入射角', 1190, 590))
        self.assertEqual(playable_action(screen, '学院剧情').label, '入射角')
        screen = frame(('文献资料可以分为哪两类', 1000, 260),
                       ('一手资料；三手资料', 1190, 505), ('一手资料；二手资料', 1190, 590))
        self.assertEqual(playable_action(screen, '学院剧情').label, '一手资料；二手资料')

    def test_farewell_can_click_a_marked_venue_at_the_map_edge(self):
        image = Image.new('RGB', (1920, 1080), '#e0e5d3')
        ImageDraw.Draw(image).ellipse((1773, 678, 1807, 712), fill='#e59a88')
        screen = frame(('与伙伴们道别', 1450, 220), ('街道', 1685, 703), image=image)
        action = FestivalRoute().next(screen)
        self.assertEqual(action.label, '前往街道道别')
        self.assertEqual(action.point, (1709, 716))

    def test_farewell_marker_and_pin_recover_a_faded_venue_label(self):
        image = Image.new('RGB', (1920, 1080), '#e0e5d3')
        draw = ImageDraw.Draw(image)
        draw.ellipse((1774, 678, 1804, 708), fill='#e59a88')
        screen = frame(('与伙伴们道别', 1450, 220), image=image)
        self.assertNotEqual(FestivalRoute().next(screen).label, '前往灰显标签的道别地点')
        draw.rectangle((1615, 701, 1665, 735), fill='#d88bb0')
        action = FestivalRoute().next(screen)
        self.assertEqual(action.label, '前往灰显标签的道别地点')
        self.assertEqual(action.point, (1706, 718))

    def test_early_academy_journey_closes_and_commission_avoids_goal_panel(self):
        screen = frame(('该历程已一', 135, 685), ('开学第一课！', 120, 641),
                       ('来到学院的是', 540, 576))
        self.assertEqual(academy_page(screen), '学院历程')
        self.assertEqual(playable_action(screen, '学院历程').label, '关闭学院历程')
        screen = frame(('周六', 135, 112), ('特别委托', 1510, 301), ('理科教室', 770, 607))
        self.assertNotEqual(playable_action(screen, '学院地图', aim_commissions=True).label,
                            '前往特别委托地点')

    def test_schedule_checks_accepted_commission_when_only_evening_looks_empty(self):
        image = Image.new('RGB', (1920, 1080), '#537999')
        draw = ImageDraw.Draw(image)
        draw.rectangle((1680, 310, 1780, 366), fill='#254b68')
        draw.line((1715, 338, 1745, 338), fill='#faf8ea', width=8)
        draw.line((1730, 323, 1730, 353), fill='#faf8ea', width=8)
        screen = frame(('疲劳度预览', 1080, 55), ('30%', 1340, 55),
                       ('待执行次数', 878, 485), ('协助准备教学资料', 1320, 314),
                       ('暂无安排', 484, 381), ('执行日程', 1720, 1012), image=image)
        result = schedule_action(screen, ('完成2个特别委托',), companion='卡提希娅')
        self.assertEqual(result.label, '安排协助准备教学资料')
        self.assertLessEqual(abs(result.point[0]-1730), 2)

    def test_schedule_changes_tab_when_the_commission_is_already_planned(self):
        image = Image.new('RGB', (1920, 1080), '#537999')
        draw = ImageDraw.Draw(image)
        draw.rectangle((1680, 310, 1780, 366), fill='#254b68')
        draw.line((1715, 338, 1745, 338), fill='#faf8ea', width=8)
        draw.line((1730, 323, 1730, 353), fill='#faf8ea', width=8)
        draw.rectangle((1204, 137, 1307, 198), fill='#f1e6ca')
        draw.rectangle((1234, 146, 1274, 186), fill='#e9ba62')
        screen = frame(('疲劳度预览', 1080, 55), ('30%', 1340, 55),
                       ('所言所得，行棋定式', 1320, 314),
                       ('所言所得，行棋走式', 231, 315), ('暂无安排', 484, 381),
                       ('执行日程', 1720, 1012), image=image)
        result = schedule_action(screen, ('完成2个特别委托',), companion='卡提希娅')
        self.assertEqual(result.label, '切换到培养相伴结局的课程')

    def test_rest_settlement_still_exposes_the_speed_up_control(self):
        screen = frame(('居家休息中', 870, 968), ('倍速播放', 1700, 982))
        self.assertEqual(academy_page(screen), '行动结算')
        self.assertEqual(playable_action(screen, '行动结算').label, '开启倍速播放')

    def test_black_narration_requires_continue_symbol(self):
        image = Image.new('RGB', (1920, 1080))
        words = (('靠意志力很难让大家坚持下去', 728, 500),)
        self.assertIsNone(academy_page(frame(*words, image=image)))
        ImageDraw.Draw(image).polygon(((960, 1038), (973, 1051), (960, 1064), (947, 1051)), fill='white')
        screen = frame(*words, image=image)
        self.assertEqual(academy_page(screen), '学院旁白')
        self.assertEqual(playable_action(screen, '学院旁白').point, (960, 1051))
    def test_festival_follows_direction_prompt_and_visits_each_tagged_venue_once(self):
        labels = (('阶段目标', 1430, 153), ('个人背包', 1020, 56), ('学院百年校庆', 250, 190))
        image = Image.new('RGB', (1920, 1080))
        draw = ImageDraw.Draw(image)
        draw.ellipse((365, 950, 402, 987), fill='#ed3345')
        draw.rectangle((665, 596, 720, 625), fill='#ffae56')
        screen = frame(*labels, ('中央广场', 590, 597+50), image=image)
        route = FestivalRoute()
        action = playable_action(screen, academy_page(screen), route)
        self.assertGreater(action.drag_to[0], action.point[0])
        self.assertLess(action.drag_to[1], action.point[1])

        draw.rectangle((365, 950, 402, 987), fill='black')
        draw.rectangle((475, 456, 530, 485), fill='#ffae56')
        screen = frame(*labels, ('学生理事会', 375, 507), image=image)
        self.assertEqual(playable_action(screen, academy_page(screen), route).label, '前往学生理事会参加校庆')
        self.assertIsNone(playable_action(screen, academy_page(screen), route))

    def test_shortcut_uses_own_action_and_existing_worker(self):
        app = Mock()
        app.target_mode.get.return_value = 'client'
        App._start_second_solaris(app)
        task, = app._start_worker.call_args.args[0]
        self.assertEqual(task.steps[0].action, 'second_solaris')
        self.assertIn('second_solaris', App._normalize_start_action_order(['lahai_blocks']))

    def test_reward_scan_reports_unfinished_conditions_without_counting_a_15_15_counter(self):
        pages = (
            ('完成2个特别委托', '通过天马集团的最终考察', '自由的旅途', '焰火的温度', '真实的世界'),
            ('与3位伙伴的好感度达到熟识', '将任一属性提升至B级', '获得3个珍蒓道具',
             '与任一伙伴的好感度达到挚友', '累计获得20000学院徽记'),
            ('在考试或比赛中取得一次A级成绩', '累计达成2个不同故事结局', '将任一属性提升至S级',
             '参加检定考试或全国大赛', '达成任意一个故事结局'),
        )
        for pending in (True, False):
            review = RewardReview()
            review.counts['常驻奖励'] = 15
            for index, page in enumerate(pages):
                image = Image.new('RGB', (1920, 1080))
                top = (167, 445, 710)[index]
                ImageDraw.Draw(image).rectangle((1834, top, 1840, top+292), fill='#cbdddb')
                rows = [('常驻奖励', 126, 52)]
                for card, title in enumerate(page):
                    y = 218+162*card
                    rows.append((title, 790, y))
                    rows.append(('进行中' if pending and index == card == 0 else '已领取', 1660, y+12))
                result = review.next(frame(*rows, image=image), '常驻奖励')
                self.assertEqual(result.label, '关闭常驻奖励' if index == 2 else '查看下一页常驻奖励')
            self.assertEqual(review.pending['常驻奖励'], ('完成2个特别委托',) if pending else ())
            self.assertEqual('常驻奖励' in review.complete, not pending)
            self.assertEqual(review.reward_progress('常驻奖励'), '14/15' if pending else '15/15')

    def test_reward_scan_recognizes_claimed_rows_without_any_status_text(self):
        image = Image.new('RGB', (1920, 1080), '#acaaa0')
        draw = ImageDraw.Draw(image)
        draw.line(((1654, 265), (1678, 288), (1720, 243)), fill='#a1e473', width=11)
        screen = frame(('常驻奖励', 120, 56), ('获得3个珍藏道具', 781, 244), image=image)
        self.assertEqual(academy_page(screen), '常驻奖励')
        review = RewardReview()
        review.next(screen, '常驻奖励')
        self.assertEqual(tuple(review.rows['常驻奖励'].values()), ('已领取',))

    def test_permanent_rewards_with_story_ending_rows_are_still_a_reward_page(self):
        screen = frame(('常驻奖励', 126, 52), ('达成任意一个故事结局', 791, 384),
                       ('达成专属结局：「真实」的世界', 791, 547), ('领取奖励', 1610, 400),
                       ('进行中', 1656, 561))
        self.assertEqual(academy_page(screen), '常驻奖励')
        self.assertEqual(RewardReview().next(screen, '常驻奖励').label, '领取奖励')

    def test_limited_reward_counter_and_claimed_stamp_complete_the_limited_list(self):
        screen = frame(('限时奖励', 126, 52), ('14 ／ 14', 1420, 915), ('已领取', 1660, 907))
        review = RewardReview()
        self.assertEqual(review.next(screen, '限时奖励').label, '关闭限时奖励')
        self.assertEqual(review.reward_progress('限时奖励'), '14/14')
        self.assertFalse(review.finished())

    def test_claim_click_requires_separate_active_control(self):
        screen = frame(('限时奖励', 126, 52), ('累计完成14个限时任务', 995, 875), ('领取', 1660, 902))
        result = RewardReview().next(screen, academy_page(screen))
        self.assertEqual(result.point, (1684, 915))
        self.assertEqual(result.label, '领取')

    def test_fatigue_warning_returns_to_map(self):
        screen = frame(('疲劳值过高', 940, 799), ('文科课程', 1470, 546))
        self.assertEqual(academy_page(screen), '疲劳过高')
        self.assertEqual(playable_action(screen, '疲劳过高').label, '返回地图休息')

    def test_second_playthrough_prefers_available_joint_membership(self):
        screen = frame(('加入学生理事会', 1430, 510), ('同时加入', 1430, 691))
        self.assertEqual(playable_action(screen, academy_page(screen)).label, '同时加入')
        screen = frame(('加入学生理事会', 1430, 510))
        self.assertEqual(playable_action(screen, academy_page(screen)).label, '加入学生理事会')

    def test_second_playthrough_picks_the_train_memory_card_for_the_piano_score(self):
        image = Image.new('RGB', (1920, 1080), '#537999')
        draw = ImageDraw.Draw(image)
        for y in (468, 607, 746):
            draw.rectangle((850, y-40, 1750, y+40), fill='#fffde9')
            draw.polygon(((875, y-7), (893, y-7), (893, y-20), (928, y),
                          (893, y+20), (893, y+7), (875, y+7)), fill='#86ad69')
        screen = frame(('在列车上把你叫醒的是她', 1010, 303), ('以前见过吗', 1290, 455),
                       ('谢谢你', 1270, 595), ('之前在列车上', 1249, 734), image=image)
        self.assertEqual(playable_action(screen, academy_page(screen)).label, '之前在列车上')

    def test_second_playthrough_selects_wealth_aspiration_when_unlocked(self):
        image = Image.new('RGB', (1920, 1080), '#537999')
        draw = ImageDraw.Draw(image)
        labels = (('学业的追求与逻辑的锻炼', 1225, 361), ('显赫的名望与雄厚的财力', 1225, 641))
        for index, y in enumerate((374, 654)):
            draw.rectangle((850, y-42, 1750, y+42), fill='#fffde9')
            draw.polygon(((875, y-7), (893, y-7), (893, y-20), (928, y),
                          (893, y+20), (893, y+7), (875, y+7)), fill='#86ad69')
            screen = frame(*labels, image=image)
            self.assertEqual(playable_action(screen, academy_page(screen)).label, labels[index][0])

    def test_newly_claimed_reward_dismisses_its_result_screen(self):
        screen = frame(('获得', 936, 264), ('点击空白处继续', 876, 941))
        self.assertEqual(academy_page(screen), '奖励结算')
        self.assertEqual(playable_action(screen, '奖励结算').label, '点击空白处继续')
        image = Image.new('RGB', (1920, 1080), '#141b24')
        fading = frame(('获得', 936, 264), image=image)
        self.assertEqual(academy_page(fading), '奖励结算')
        self.assertEqual(playable_action(fading, '奖励结算').point, (538, 983))

    def test_weekly_plan_with_missing_fatigue_title_is_still_recognized(self):
        screen = frame(('日间', 238, 239), ('傍晚', 474, 233), ('保存日程', 1688, 965))
        self.assertEqual(academy_page(screen), '日程安排')
        self.assertEqual(schedule_action(screen, ()).label, '保存日程')
        screen = frame(('疲劳度预览', 1080, 63), ('沿用上周', 1310, 964))
        self.assertEqual(academy_page(screen), '日程安排')

    def test_story_skip_does_not_match_schedule_close_icon(self):
        image = Image.new('RGB', (1920, 1080), '#496681')
        draw = ImageDraw.Draw(image)
        draw.line((1818, 59, 1846, 87), fill='white', width=5)
        draw.line((1846, 59, 1818, 87), fill='white', width=5)
        self.assertFalse(frame(image=image).story_skip_visible())

        draw.rectangle((1815, 55, 1850, 90), fill='#333d4e')
        draw.polygon(((1821, 56), (1840, 73), (1821, 90)), fill='white')
        draw.rectangle((1841, 56, 1845, 89), fill='white')
        self.assertTrue(frame(image=image).story_skip_visible())

    def test_schedule_adds_rest_before_executing_high_fatigue_plan(self):
        image = Image.new('RGB', (1920, 1080), '#537999')
        draw = ImageDraw.Draw(image)
        draw.rectangle((1680, 310, 1780, 366), fill='#254b68')
        draw.line((1715, 338, 1745, 338), fill='#faf8ea', width=8)
        draw.line((1730, 323, 1730, 353), fill='#faf8ea', width=8)
        screen = frame(('疲劳度预览', 1080, 55), ('70%', 1340, 55), ('居家休息', 1360, 314),
                       ('暂无安排', 484, 381), ('执行日程', 1720, 1012), image=image)
        action = schedule_action(screen, ())
        self.assertEqual(action.label, '安排居家休息')
        self.assertLessEqual(abs(action.point[0]-1730), 2)
        self.assertLessEqual(abs(action.point[1]-338), 2)

    def test_final_preparation_prefers_work_for_the_organization_with_less_progress(self):
        goal = frame(('提升「学生理事会」等级', 1455, 219), ('25/100', 1468, 285),
                     ('提升「社团联合」等级', 1455, 345), ('50/100', 1468, 412))
        self.assertEqual(goal.final_preparation(), ('学生理事会', '社团联合'))
        image = Image.new('RGB', (1920, 1080), '#537999')
        draw = ImageDraw.Draw(image)
        draw.rectangle((1680, 310, 1780, 366), fill='#254b68')
        draw.line((1715, 338, 1745, 338), fill='#faf8ea', width=8)
        draw.line((1730, 323, 1730, 353), fill='#faf8ea', width=8)
        schedule = frame(('15%', 1320, 57), ('学院宣传', 1350, 316), ('暂无安排', 490, 391), image=image)
        self.assertEqual(schedule_action(schedule, (), goal.final_preparation()).label, '安排学院宣传')
