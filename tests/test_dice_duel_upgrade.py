"""Unit tests for upgraded WWBS 「方块对决·命运博弈」 strategy, Bellman R-DP solver, marker & exosuit vision."""
from __future__ import annotations

import math
import unittest

import cv2
import numpy as np
from PIL import Image

from tasks.combat_4c_entrance import EntranceFrame
from tasks.dice_duel import DiceDuelSession, _find_dialogue_skip_hex, _plan_ocr_action
from tasks.dice_duel_solver import _ev_continue, choose_move, exact_score
from tasks.dice_duel_strategy import (
    MATCH_STRATEGIES,
    ROSTER,
    choose_synergy_curios,
    choose_synergy_dice,
    detect_core_archetype,
    detect_match_mode,
    lookup_match_strategy,
    match_opponent_name,
    weather_modifiers_for,
)
from tasks.dice_duel_vision import (
    TEMPLATES_DIR,
    EquipSlot,
    choose_best_preset_card,
    exosuit_hud_mode,
    locate_dice_marker,
    parse_owned_ratio,
    parse_world_coords,
    plan_best_dice_swaps,
)


def _mock_ocr(items: list[tuple[str, int, int, int, int]]) -> EntranceFrame:
    image = Image.new("RGB", (1920, 1080), (0, 0, 0))
    lines = [
        {"words": [{"text": text, "x": x, "y": y, "width": w, "height": h}]}
        for text, x, y, w, h in items
    ]
    return EntranceFrame(image, lines)


class DiceDuelStrategyTests(unittest.TestCase):
    def test_roster_and_strategies_complete(self):
        self.assertEqual(len(ROSTER), 43)
        self.assertEqual(len(MATCH_STRATEGIES), 64)
        for (name, mode), strat in MATCH_STRATEGIES.items():
            self.assertIn(name, ROSTER)
            self.assertIn(mode, ("简单", "困难", "挑战赛"))
            self.assertGreaterEqual(len(strat.phase_hps), 1)
            w = weather_modifiers_for(strat.weather_code, phase_hp_cap=strat.phase_hps[0])
            self.assertEqual(w.code, strat.weather_code)

    def test_aliases_and_lookup(self):
        self.assertEqual(match_opponent_name("巧手"), "塞维尼")
        self.assertEqual(match_opponent_name("“绝境反击”布里吉特"), "布里吉特")
        self.assertEqual(match_opponent_name("乌鸦"), "乌鸫")
        self.assertEqual(match_opponent_name("齿轮"), "耶格尔")
        self.assertEqual(match_opponent_name("米米 和 塞维尼"), "")
        strat = lookup_match_strategy("华宴待者", "挑战赛")
        self.assertIsNotNone(strat)
        self.assertEqual(strat.name, "华宴侍者")
        self.assertEqual(strat.weather_code, 40410)
        self.assertEqual(detect_core_archetype("当前装备：聚响徽记"), "resonance")
        self.assertEqual(detect_match_mode("挑战赛 困难", "米米"), "困难")

    def test_synergy_loadout_caps(self):
        picked = choose_synergy_dice([
            "暗金方块", "桂冠方块", "星痕方块",
            "黑曜方块", "黑曜方块", "暗绿方块", "暗绿方块", "翠蓝方块", "翡翠方块·一", "翡翠方块·一",
        ])
        self.assertEqual(len(picked), 6)
        self.assertEqual(sum(1 for d in picked if d in {"暗金方块", "桂冠方块", "星痕方块"}), 1)
        self.assertEqual(picked.count("黑曜方块"), 2)
        self.assertEqual(picked.count("暗绿方块"), 2)

        # Lone obsidian pair die is deferred when better non-pair options fill the deck.
        picked_lone = choose_synergy_dice([
            "暗金方块", "黑曜方块", "暗绿方块", "暗绿方块", "翠蓝方块", "翠蓝方块", "深黄方块",
        ])
        self.assertNotIn("黑曜方块", picked_lone)

        curios = choose_synergy_curios(["机兵模型", "旧闹钟", "气泡陷阱", "机兵模型", "仿制长剑"], max_slots=3)
        self.assertEqual(curios, ["机兵模型", "旧闹钟", "气泡陷阱"])


class DiceDuelUpgradedSolverTests(unittest.TestCase):
    def test_r_dp_banks_high_score_on_single_die(self):
        # Verify the fixed Bellman R(k, s) table never forces reckless rerolls on 1 die left at high bank!
        for pol in ("conservative", "balanced", "combo_hold", "aggressive", "sprint_combo"):
            mv = choose_move([1, 2], turn_score=1500, opponent_hp=4000, policy=pol)
            self.assertIsNotNone(mv)
            self.assertEqual(mv.action, "bank", f"Policy {pol} should bank 1600 with 1 die left")
        self.assertLess(_ev_continue(1500, 1, False), 1500.0)

    def test_weather_40106_min_select_two(self):
        w = weather_modifiers_for(40106)
        mv = choose_move([1, 5, 2, 3, 4, 6], weather=w)
        self.assertIsNotNone(mv)
        self.assertGreaterEqual(len(mv.keep_indices), 2)

    def test_weather_40108_max_select_four(self):
        w = weather_modifiers_for(40108)
        mv = choose_move([1, 2, 3, 4, 5, 6], weather=w)
        self.assertIsNotNone(mv)
        self.assertLessEqual(len(mv.keep_indices), 4)

    def test_weather_40101_single_die_bonus(self):
        self.assertEqual(exact_score((1, 0, 0, 0, 0, 0), prefer_single_die=True), 200)
        self.assertEqual(exact_score((0, 0, 0, 0, 1, 0), prefer_single_die=True), 100)
        self.assertEqual(exact_score((0, 0, 0, 0, 0, 3), prefer_single_die=True), 300)

    def test_weather_40112_require_hot_dice_to_kill(self):
        w = weather_modifiers_for(40112)
        mv_locked = choose_move([1, 2, 3, 4, 6, 6], turn_score=400, opponent_hp=450, weather=w, hot_dice_triggered=False)
        self.assertIsNotNone(mv_locked)
        self.assertEqual(mv_locked.action, "reroll")
        mv_open = choose_move([1, 2, 3, 4, 6, 6], turn_score=400, opponent_hp=450, weather=w, hot_dice_triggered=True)
        self.assertIsNotNone(mv_open)
        self.assertEqual(mv_open.action, "bank")

    def test_weather_40114_damage_cap(self):
        w = weather_modifiers_for(40114, phase_hp_cap=3400)  # cap = 850
        mv = choose_move([1, 5, 2, 3, 4, 6], turn_score=800, opponent_hp=3000, weather=w, phase_hp_cap=3400)
        self.assertIsNotNone(mv)
        self.assertEqual(mv.action, "bank")
        self.assertIn("封顶", mv.reason)

    def test_weather_40206_min_settle_score(self):
        w = weather_modifiers_for(40206)
        mv = choose_move([1, 2], turn_score=200, opponent_hp=2000, weather=w)
        self.assertIsNotNone(mv)
        self.assertEqual(mv.action, "reroll")

    def test_weather_40203_last_round_all_in(self):
        w = weather_modifiers_for(40203)
        mv = choose_move([1, 2], turn_score=1500, opponent_hp=2500, weather=w, turn_number=4)
        self.assertIsNotNone(mv)
        self.assertEqual(mv.action, "reroll")

    def test_weather_40109_anti_revive_round3(self):
        w = weather_modifiers_for(40109)
        mv = choose_move([1, 1, 2, 3, 4, 6], turn_score=1600, opponent_hp=2000, weather=w, turn_number=3, phase_hp_cap=3400)
        self.assertIsNotNone(mv)
        self.assertEqual(mv.action, "bank")
        self.assertEqual(mv.keep_values, (1, 1))
        self.assertIn("防复活", mv.reason)

    def test_weather_40304_free_last_two_or_six(self):
        w = weather_modifiers_for(40304)
        mv = choose_move([2], turn_score=600, opponent_hp=3000, weather=w)
        self.assertIsNotNone(mv)
        self.assertEqual(mv.gain, 0)
        self.assertEqual(mv.action, "reroll")
        self.assertEqual(mv.remaining_dice, 0)

    def test_weather_40210_avoid_even_select(self):
        w = weather_modifiers_for(40210)
        mv = choose_move([1, 5, 2, 2, 4, 6], turn_score=0, opponent_hp=3000, weather=w)
        self.assertIsNotNone(mv)
        self.assertEqual(len(mv.keep_indices) % 2, 1)

    def test_weather_40404_penalized_1_5(self):
        self.assertEqual(exact_score((1, 0, 0, 0, 0, 0), penalized_pips=(1, 5), penalized_mult=0.8), 80)
        self.assertEqual(exact_score((0, 0, 0, 0, 1, 0), penalized_pips=(1, 5), penalized_mult=0.8), 40)


class DiceDuelUpgradedVisionTests(unittest.TestCase):
    def test_locate_dice_marker_in_view_vs_dimmed_vs_edge(self):
        wp = cv2.imdecode(np.fromfile(str(TEMPLATES_DIR / "waypoint_dice.png"), np.uint8), cv2.IMREAD_COLOR)
        th, tw = wp.shape[:2]

        # Dimmed flat frame -> None
        dim = np.full((1080, 1920, 3), 40, dtype=np.uint8)
        self.assertIsNone(locate_dice_marker(dim))

        # In-view marker with crisp bright text below icon -> edge=False
        canvas = np.full((1080, 1920, 3), 120, dtype=np.uint8)
        px, py = 960 - tw // 2, 420 - th // 2
        canvas[py : py + th, px : px + tw] = wp
        cv2.putText(canvas, "45m", (938, 456), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (250, 250, 250), 2, cv2.LINE_AA)
        det = locate_dice_marker(canvas)
        self.assertIsNotNone(det)
        self.assertFalse(det.edge)
        self.assertAlmostEqual(det.x, 960, delta=4)
        self.assertAlmostEqual(det.y, 420, delta=4)

        # Edge-clamped marker sitting on right side of HUD ellipse with outward chevron -> edge=True
        edge_canvas = np.full((1080, 1920, 3), 110, dtype=np.uint8)
        ex, ey = 1515, 540
        edge_canvas[ey - th // 2 : ey - th // 2 + th, ex - tw // 2 : ex - tw // 2 + tw] = wp
        cx = int(round(ex + 34.5))
        pts = np.array([[cx - 3, ey - 5], [cx + 4, ey], [cx - 3, ey + 5]], dtype=np.int32)
        cv2.polylines(edge_canvas, [pts], False, (250, 250, 250), 2, cv2.LINE_AA)
        det_edge = locate_dice_marker(edge_canvas)
        self.assertIsNotNone(det_edge)
        self.assertTrue(det_edge.edge)

    def test_exosuit_hud_mode_sandstone_and_ready(self):
        tmpl_t = cv2.imdecode(np.fromfile(str(TEMPLATES_DIR / "exosuit_dismount_t.png"), np.uint8), cv2.IMREAD_COLOR)
        th, tw = tmpl_t.shape[:2]
        # Bright sandstone background behind translucent toolbar
        canvas = np.full((1080, 1920, 3), (145, 182, 205), dtype=np.uint8)
        # Paste white silhouette mask of exosuit dismount icon
        white_mask = tmpl_t.min(axis=2) >= 200
        patch = canvas[935 : 935 + th, 1495 : 1495 + tw]
        patch[white_mask] = (242, 245, 248)
        self.assertEqual(exosuit_hud_mode(canvas), "pilot")

        # Empty frame -> ''
        self.assertEqual(exosuit_hud_mode(np.zeros((1080, 1920, 3), dtype=np.uint8)), "")

        # On-foot tool icon (small bright glyph, not matching dismount silhouette) -> 'ready'
        foot = np.full((1080, 1920, 3), 50, dtype=np.uint8)
        cv2.circle(foot, (1526, 968), 11, (240, 240, 240), 2)
        self.assertEqual(exosuit_hud_mode(foot), "ready")

    def test_legendary_cap_in_plan_best_dice_swaps(self):
        slots = [
            EquipSlot(0, 0, True, 5, (158, 301), (204, 236)),
            EquipSlot(0, 1, False, 5, (288, 301), (334, 236)),
            EquipSlot(0, 2, False, 4, (418, 301), (464, 236)),
            EquipSlot(0, 3, False, 3, (548, 301), (594, 236)),
        ]
        # Dice tab (default max_legendary=1): keeps only 1 legendary, equips rarity 4 and 3
        un_d, eq_d = plan_best_dice_swaps(slots, target_count=3)
        self.assertEqual(un_d, [])
        self.assertEqual(eq_d, [(418, 301), (548, 301)])
        # Collectibles tab (max_legendary=None): allows both rarity-5 curios
        un_c, eq_c = plan_best_dice_swaps(slots, target_count=3, max_legendary=None)
        self.assertEqual(un_c, [])
        self.assertEqual(eq_c, [(288, 301), (418, 301)])

    def test_parse_world_coords_and_session_helpers(self):
        self.assertEqual(parse_world_coords("11463, -2916, 42"), (11463, -2916, 42))
        self.assertEqual(parse_world_coords("11463，-2916，-572 HD"), (11463, -2916, -572))
        self.assertIsNone(parse_world_coords("45米"))

        ef_match = _mock_ocr([
            ("挑战详情", 120, 60, 120, 40),
            ("曼弗雷德", 300, 180, 160, 40),
            ("聚响徽记", 300, 650, 140, 35),
            ("11463,-2916,42", 40, 1020, 180, 30),
        ])
        strat, core = DiceDuelSession._extract_match_context(ef_match)
        self.assertIsNotNone(strat)
        self.assertEqual(strat.name, "曼弗雷德")
        self.assertEqual(strat.weather_code, 40412)
        self.assertEqual(core, "resonance")
        self.assertEqual(DiceDuelSession._extract_world_coords(ef_match), (11463, -2916, 42))

        ef_alias = _mock_ocr([("十分钟快修", 800, 220, 180, 40)])
        hit = DiceDuelSession._find_nearby_npc_overhead(ef_alias)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[1], "十分钟快修")

    def test_preset_loadout_helpers_and_routing(self):
        self.assertEqual(parse_owned_ratio("8/10"), (8, 10))
        self.assertEqual(parse_owned_ratio("《8／10"), (8, 10))
        self.assertEqual(parse_owned_ratio("多7/10"), (7, 10))
        self.assertIsNone(parse_owned_ratio("15/10"))
        self.assertIsNone(parse_owned_ratio("Lv.80"))

        # Max owned wins; ties prefer lower (page, row), then right (col).
        cards = [(0, 0, 0, 8), (0, 0, 1, 8), (0, 1, 0, 8), (0, 1, 1, 7)]
        self.assertEqual(choose_best_preset_card(cards), (0, 1, 0, 8))
        cards_tie_row = [(0, 1, 0, 8), (0, 1, 1, 8)]
        self.assertEqual(choose_best_preset_card(cards_tie_row), (0, 1, 1, 8))
        cards_page = [(0, 2, 1, 8), (1, 0, 0, 8)]
        self.assertEqual(choose_best_preset_card(cards_page), (1, 0, 0, 8))
        cards_higher_top = [(0, 0, 0, 9), (1, 2, 1, 8)]
        self.assertEqual(choose_best_preset_card(cards_higher_top), (0, 0, 0, 9))

        self.assertEqual(_plan_ocr_action(_mock_ocr([("装备调整", 100, 60, 140, 40), ("空白方案", 420, 900, 140, 40)]))[1], "open_preset_loadout")
        self.assertEqual(_plan_ocr_action(_mock_ocr([("请选择残象徽记", 200, 140, 220, 40), ("预设方案", 1360, 940, 120, 40)]))[0], "点击预设方案")
        self.assertEqual(_plan_ocr_action(_mock_ocr([("请选择预设方案", 200, 140, 220, 40)]))[1], "pick_best_preset")
        self.assertEqual(_plan_ocr_action(_mock_ocr([("未拥有全部装备", 450, 360, 240, 40), ("确定", 1240, 680, 100, 40)]))[0], "确认使用备选装备方案")
        self.assertEqual(_plan_ocr_action(_mock_ocr([("装备调整", 100, 60, 140, 40), ("品质顺序", 280, 930, 140, 40)]))[1], "auto_equip_dice")
        self.assertEqual(_plan_ocr_action(_mock_ocr([("装备调整", 100, 60, 140, 40)]), equip_checked=True)[0], "退出装备调整返回挑战详情")

    def test_dialogue_skip_hex_detector(self):
        # Synthetic bright-sky NPC dialogue frame (1 TL hex + 3 aligned TR hexes + dark subtitle bar).
        canvas = np.full((1080, 1920, 3), (185, 195, 208), dtype=np.uint8)
        canvas[840:1080, :] = (28, 30, 34)
        for cx, cy in ((88, 66), (1572, 65), (1668, 65), (1763, 65)):
            cv2.rectangle(canvas, (cx - 22, cy - 25), (cx + 22, cy + 25), (242, 245, 248), -1)
        pt = _find_dialogue_skip_hex(Image.fromarray(canvas))
        self.assertIsNotNone(pt)
        self.assertAlmostEqual(pt[0], 88, delta=4)
        self.assertAlmostEqual(pt[1], 66, delta=4)

        # Bright menu without dark subtitle bar -> None
        bright_menu = canvas.copy()
        bright_menu[840:1080, :] = (220, 220, 220)
        self.assertIsNone(_find_dialogue_skip_hex(Image.fromarray(bright_menu)))

    def test_solo_rematch_prompt_below_midline_presses_f(self):
        # Solo 「再次挑战」 at y=0.559 with no upper option row must press F directly (never wheel_f).
        ef = _mock_ocr([("再次挑战", 1250, 586, 130, 36)])
        self.assertEqual(_plan_ocr_action(ef, skip_npc_challenge=False), ("选择「再次挑战」(F)", "key:f"))
        # Two-row prompt with another row above 「挑战」 still scrolls wheel_f.
        ef_two = _mock_ocr([("菲亚赫拉", 1320, 540, 120, 35), ("挑战", 1320, 610, 80, 35)])
        self.assertEqual(_plan_ocr_action(ef_two, skip_npc_challenge=False), ("滚轮切至「挑战」并交互", "wheel_f"))

    def test_edit_page_tilted_preset_fallback_hits_button_center(self):
        # On the equipment edit page, OCR misses the tilted 「预设方案」 pill; fallback must click (1176, 868).
        import tempfile
        from pathlib import Path
        import threading
        from unittest import mock
        from tasks.dice_duel_vision import preset_card_badge_box

        # Verify badge box covers the full top edge of 'X/10' badges (y=216..254, trimmed left dice overlap).
        self.assertLessEqual(preset_card_badge_box(0, 0)[1], 220)
        self.assertGreaterEqual(preset_card_badge_box(0, 0)[3], 252)

        taps: list[tuple[int, int]] = []
        stop = threading.Event()

        class FakeRunner:
            dry_run = False
            stop_event = stop
            def __init__(self):
                self.logs = []
                self.controller = mock.Mock()
                self.controller.tap.side_effect = lambda x, y, **kw: (taps.append((x, y)), stop.set())
            def log(self, msg):
                self.logs.append(msg)
            def _capture_for_matching(self, path, loading=True):
                Image.new("RGB", (1920, 1080), (20, 20, 20)).save(path)
                return True

        runner = FakeRunner()
        session = DiceDuelSession(runner, max_matches=1)
        ef_edit = _mock_ocr([("装备调整", 100, 60, 140, 40), ("品质顺序", 280, 930, 140, 40)])
        with mock.patch.object(session, "_ocr_frame", return_value=ef_edit), \
             mock.patch("tasks.dice_duel.observe_board") as obs_mock:
            obs_mock.return_value = mock.Mock(state="waiting", dice=(), width=1920, height=1080, spotlight_point=None)
            session.run()
        self.assertEqual(taps, [(1176, 868)])


if __name__ == "__main__":
    unittest.main()
