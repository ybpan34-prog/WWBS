"""Unit tests for 「方块对决·命运博弈」 solver, vision, and progress-adaptive routing."""
import unittest
from pathlib import Path
from PIL import Image

from tasks.combat_4c_entrance import EntranceFrame
from tasks.dice_duel import _plan_ocr_action
from tasks.dice_duel_solver import choose_move, exact_score
from tasks.dice_duel_vision import TEMPLATES_DIR, diamond_xs, scale_point


def _mock_frame(items: list[tuple[str, int, int, int, int]]) -> EntranceFrame:
    image = Image.new("RGB", (1920, 1080), (0, 0, 0))
    lines = [
        {"words": [{"text": text, "x": x, "y": y, "width": w, "height": h}]}
        for text, x, y, w, h in items
    ]
    return EntranceFrame(image, lines)


class DiceDuelSolverTests(unittest.TestCase):
    def test_exact_scores(self):
        self.assertEqual(exact_score((1, 0, 0, 0, 0, 0)), 100)
        self.assertEqual(exact_score((0, 0, 0, 0, 1, 0)), 50)
        self.assertEqual(exact_score((1, 1, 1, 1, 1, 0)), 500)
        self.assertEqual(exact_score((0, 1, 1, 1, 1, 1)), 750)
        self.assertEqual(exact_score((1, 1, 1, 1, 1, 1)), 1500)
        self.assertEqual(exact_score((0, 2, 2, 2, 0, 0)), 1000)
        self.assertEqual(exact_score((3, 0, 0, 0, 0, 0)), 1000)
        self.assertEqual(exact_score((0, 0, 0, 0, 0, 3)), 600)
        self.assertEqual(exact_score((0, 0, 0, 0, 0, 4)), 1200)
        self.assertEqual(exact_score((4, 0, 0, 0, 0, 0)), 2000)
        # Dead die included -> invalid selection
        self.assertEqual(exact_score((1, 1, 0, 0, 0, 0)), 0)

    def test_bust_returns_none(self):
        self.assertIsNone(choose_move([2, 3, 4, 6]))
        self.assertIsNone(choose_move([2, 2, 3, 4, 6]))

    def test_lethal_banks_immediately(self):
        mv = choose_move([1, 2, 3, 4, 6, 6], turn_score=100, opponent_hp=200)
        self.assertIsNotNone(mv)
        self.assertEqual(mv.action, "bank")
        self.assertEqual(mv.keep_values, (1,))
        self.assertEqual(mv.gain, 100)

    def test_hot_dice_rerolls(self):
        mv = choose_move([2, 2, 3, 3, 4, 4], turn_score=0, opponent_hp=2000)
        self.assertIsNotNone(mv)
        self.assertEqual(mv.gain, 1000)
        self.assertEqual(mv.remaining_dice, 0)
        self.assertEqual(mv.action, "reroll")

    def test_single_1_from_6_dice_rerolls(self):
        mv = choose_move([1, 2, 2, 4, 5, 6], turn_score=0, opponent_hp=2000)
        self.assertIsNotNone(mv)
        self.assertEqual(mv.action, "reroll")
        self.assertEqual(mv.keep_values, (1,))

    def test_extra_dice_from_special_effect(self):
        # 7 dice from 丰饶·V (e.g. 1-2-3-4-5-6 + extra 1 = 1600, Hot Dice!)
        mv = choose_move([1, 1, 2, 3, 4, 5, 6], turn_score=0, opponent_hp=3000)
        self.assertIsNotNone(mv)
        self.assertEqual(mv.gain, 1600)
        self.assertEqual(mv.remaining_dice, 0)
        # 8 dice with only one 1 -> remaining_dice=7 must not crash
        mv2 = choose_move([1, 2, 2, 3, 3, 4, 4, 6], turn_score=0, opponent_hp=3000)
        self.assertIsNotNone(mv2)
        self.assertGreater(mv2.gain, 0)

    def test_excluded_subsets_and_combo_chaining(self):
        # Excluded full selection falls back cleanly to next-best valid subset
        mv = choose_move([1, 3, 3, 3, 5], excluded_subsets={(0, 1, 2, 3, 4)})
        self.assertIsNotNone(mv)
        self.assertNotEqual(mv.keep_indices, (0, 1, 2, 3, 4))
        # Prefer keeping non-deferred die when duplicate faces exist
        mv_defer = choose_move([1, 1, 2, 3, 4, 6], opponent_hp=3000, prefer_reroll_indices={0})
        self.assertIsNotNone(mv_defer)
        self.assertEqual(mv_defer.keep_indices, (1,))
        # High-HP opponent with Hot-Dice (连击) keeps chaining instead of early bank
        mv_hot = choose_move([1, 2, 3, 4, 5, 6], turn_score=1000, opponent_hp=4500)
        self.assertIsNotNone(mv_hot)
        self.assertEqual(mv_hot.action, "reroll")
        self.assertEqual(mv_hot.remaining_dice, 0)


class DiceDuelVisionAndRoutingTests(unittest.TestCase):
    def test_templates_present(self):
        expected = [f"digit_{i}.png" for i in range(1, 7)] + [
            "header_select.png",
            "btn_roll.png",
            "btn_reroll.png",
            "btn_bank.png",
            "btn_next.png",
            "btn_confirm.png",
            "waypoint_dice.png",
        ]
        for name in expected:
            self.assertTrue((TEMPLATES_DIR / name).exists(), f"Missing template {name}")

    def test_geometry_helpers(self):
        self.assertEqual(diamond_xs(6), [705, 807, 909, 1010, 1112, 1214])
        self.assertEqual(diamond_xs(3), [858, 960, 1061])
        self.assertEqual(scale_point((960, 540), 2560, 1440), (1280, 720))

    def test_adaptive_ocr_routing(self):
        # Fast-travel popup
        f1 = _mock_frame([("是否快速旅行至附近信标", 700, 480, 400, 40), ("确认", 1200, 660, 120, 40)])
        self.assertEqual(_plan_ocr_action(f1)[0], "确认快速旅行")

        # Event lobby
        f2 = _mock_frame([("方块对决·命运博弈", 100, 50, 220, 40), ("寻找对手", 1500, 880, 160, 50)])
        self.assertEqual(_plan_ocr_action(f2)[0], "寻找对手")

        # Overworld NPC prompt
        f3 = _mock_frame([("学习进阶规则", 1300, 540, 180, 40)])
        self.assertEqual(_plan_ocr_action(f3), ("与活动NPC交互(F)", "key:f"))

        # Formal victory reward -> prefers 下一个对手
        f4 = _mock_frame([("获胜奖励", 880, 680, 160, 40), ("确定", 1320, 935, 120, 40), ("下一个对手", 1580, 935, 160, 40)])
        self.assertEqual(_plan_ocr_action(f4)[0], "领取奖励并切换下一个对手")

        # Pre-match preparation screen -> 开始挑战
        f5 = _mock_frame([("挑战详情", 100, 50, 120, 40), ("开始挑战", 900, 965, 140, 40)])
        self.assertEqual(_plan_ocr_action(f5)[0], "开始挑战")

        # Activity menu with 方块对决 already selected on right -> click 前往 directly
        f6 = _mock_frame([("推荐活动", 110, 55, 120, 40), ("方块对决·命运博弈", 1480, 150, 320, 45), ("前往", 1600, 970, 120, 40)])
        self.assertEqual(_plan_ocr_action(f6)[0], "前往方块对决活动")

        # Formal NPC 2nd-row 挑战 -> wheel_f (suppressed right after winning so we switch opponents)
        f7 = _mock_frame([("菲亚赫拉", 1320, 540, 120, 35), ("挑战", 1320, 610, 80, 35)])
        self.assertEqual(_plan_ocr_action(f7), ("滚轮切至「挑战」并交互", "wheel_f"))
        self.assertIsNone(_plan_ocr_action(f7, skip_npc_challenge=True))

        # Quest journal screen when intro quest is not yet done -> quest_not_unlocked popup
        f8 = _mock_frame([
            ("任务", 90, 55, 60, 35),
            ("方块对决·命运博弈", 980, 120, 260, 40),
            ("取消追踪", 1260, 920, 120, 40),
        ])
        self.assertEqual(_plan_ocr_action(f8), ("前置引导任务未完成", "quest_not_unlocked"))

        # Unselected opponent map screen -> pick_map_opponent (never fall through to overworld 挑战)
        f9 = _mock_frame([
            ("方块对决·命运博弈", 110, 55, 220, 40),
            ("命运等级6", 260, 150, 160, 40),
            ("挑战赛", 1350, 640, 100, 35),
        ])
        self.assertEqual(_plan_ocr_action(f9), ("选择章节对手", "pick_map_opponent"))

        # Close-range overhead NPC name detection
        from tasks.dice_duel import DiceDuelSession
        f10 = _mock_frame([("“绝境反击”布里吉特", 780, 220, 280, 40)])
        hit = DiceDuelSession._find_nearby_npc_overhead(f10)
        self.assertIsNotNone(hit)
        self.assertIn("布里吉特", hit[1])

        # Special effect banner ("特殊效果" / "点击任意空白处继续")
        f8 = _mock_frame([("特殊效果", 880, 75, 160, 45), ("点击任意空白处继续", 860, 995, 200, 35)])
        self.assertEqual(_plan_ocr_action(f8)[0], "关闭提示弹窗")

        f9 = _mock_frame([("特殊效果", 880, 75, 160, 45)])
        self.assertEqual(_plan_ocr_action(f9)[0], "关闭特殊效果提示")

        # Story skip confirm dialog (ESC -> 确认)
        f10 = _mock_frame([("完整观看剧情更有助于了解故事发展，是否确认跳过？", 620, 480, 680, 40), ("确认", 1200, 660, 120, 40)])
        self.assertEqual(_plan_ocr_action(f10)[0], "确认跳过剧情")

        # Unlocked new equipment on 挑战详情 -> open 装备调整 before 开始挑战
        f11 = _mock_frame([
            ("挑战详情", 100, 50, 120, 40),
            ("装备调整", 120, 660, 120, 40),
            ("已解锁新装备", 380, 660, 160, 40),
            ("开始挑战", 900, 965, 140, 40),
        ])
        self.assertEqual(_plan_ocr_action(f11, equip_checked=False)[0], "发现新装备，前往装备调整")
        self.assertEqual(_plan_ocr_action(f11, equip_checked=True)[0], "开始挑战")

        # Rank-up 挑战赛 triggers equip check once even without 已解锁新装备
        f12 = _mock_frame([
            ("挑战详情", 100, 50, 120, 40),
            ("装备调整", 120, 660, 120, 40),
            ("挑战赛", 900, 580, 120, 40),
            ("开始挑战", 900, 965, 140, 40),
        ])
        self.assertEqual(_plan_ocr_action(f12, equip_checked=False)[0], "晋级挑战赛，先检查并优化装备")
        self.assertEqual(_plan_ocr_action(f12, equip_checked=True)[0], "开始挑战")

        # Post-loss recheck triggers equip check once even on normal match
        f13 = _mock_frame([
            ("挑战详情", 100, 50, 120, 40),
            ("装备调整", 120, 660, 120, 40),
            ("开始挑战", 900, 965, 140, 40),
        ])
        self.assertEqual(_plan_ocr_action(f13, should_check_equip=True, equip_checked=False)[0], "检查并优化装备配置")
        self.assertEqual(_plan_ocr_action(f13, should_check_equip=False, equip_checked=False)[0], "开始挑战")

        # Distance extraction strictly requires '米'/'m' unit (ignores stray digits)
        from tasks.dice_duel import _extract_distance_meters
        f14 = _mock_frame([("54米", 760, 560, 60, 30)])
        self.assertEqual(_extract_distance_meters(f14, (0.35, 0.48, 0.46, 0.60)), 54)
        f15 = _mock_frame([("8", 760, 560, 30, 30)])
        self.assertIsNone(_extract_distance_meters(f15, (0.35, 0.48, 0.46, 0.60)))

    def test_plan_best_dice_swaps(self):
        from tasks.dice_duel_vision import EquipSlot, plan_best_dice_swaps
        slots = [
            EquipSlot(0, 0, True, 3, (152, 290), (202, 232)),
            EquipSlot(0, 1, True, 1, (284, 290), (334, 232)),
            EquipSlot(0, 2, True, 1, (416, 290), (466, 232)),
            EquipSlot(0, 3, True, 1, (548, 290), (598, 232)),
            EquipSlot(1, 0, True, 1, (152, 455), (202, 397)),
            EquipSlot(1, 1, True, 1, (284, 455), (334, 397)),
            EquipSlot(1, 2, False, 3, (416, 455), (466, 397)),
            EquipSlot(1, 3, False, 3, (548, 455), (598, 397)),
            EquipSlot(2, 0, False, 3, (152, 620), (202, 562)),
            EquipSlot(2, 1, False, 3, (284, 620), (334, 562)),
        ]
        unequip, equip = plan_best_dice_swaps(slots, target_count=6)
        self.assertEqual(len(unequip), 4)
        self.assertEqual(len(equip), 4)

    def test_start_action_order_and_wuwu_disabled(self):
        from app import App
        defaults = App._normalize_start_action_order(None)
        self.assertEqual(defaults[:2], ["launch_game", "dice_duel"])
        self.assertNotIn("wuwu_post", defaults)
        # Legacy saved order without dice_duel promotes launch_game + dice_duel to top and drops wuwu_post
        upgraded = App._normalize_start_action_order(["weekly_rewards", "daily", "wuwu_post", "launch_game"])
        self.assertEqual(upgraded[:2], ["launch_game", "dice_duel"])
        self.assertNotIn("wuwu_post", upgraded)


if __name__ == "__main__":
    unittest.main()
