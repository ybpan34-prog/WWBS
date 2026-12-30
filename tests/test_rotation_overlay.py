import unittest
from unittest.mock import Mock, patch

from character_portraits import rotation_characters
from combat_rotation import new_module
from rotation_capture import close_window, exclude_rotation_overlay, register_window
from rotation_overlay import RotationFrame, RotationOverlay, _draw_card, rotation_strip


class RotationOverlayTests(unittest.TestCase):
    def test_team_names_preserve_slot_order_with_shorthand_and_suffixes(self):
        examples = {
            "露丽守（hiyuki": ("露西", "丽贝卡", "守岸人"),
            "绯洛千": ("绯雪", "洛瑟菈", "千咲"),
            "西仇莉（不一定稳": ("西格莉卡", "仇远", "莉莉"),
            "露帕洛可守": ("露帕", "洛可可", "守岸人"),
            "绯守维": ("绯雪", "守岸人", "维里奈"),
            "心维守1.2充能20": ("心", "维里奈", "守岸人"),
            "卡夏千（12.4）": ("卡提希娅", "夏空", "千咲"),
            "景月守": ("景燃", "尤诺", "守岸人"),
            "穗電心": ("穗穗", "漂泊者·导电", "心"),
            "绯雪、守岸人、维里奈": ("绯雪", "守岸人", "维里奈"),
            "绯雪高链11.14": ("绯雪",),
            "6清3莫刷4C": ("清宵", "莫宁"),
            "21弗维4c": ("弗洛洛", "维里奈"),
            "4/6链绯雪刷4C": ("绯雪",),
            "6链绯雪高练度专用": ("绯雪",),
            "清达莫草稿": ("清宵", "达妮娅", "莫宁"),
            "默认战斗轴": (),
        }
        for title, expected in examples.items():
            with self.subTest(title=title):
                self.assertEqual(rotation_characters(title), expected)

    def test_five_card_window_follows_play_order_but_portraits_keep_numbered_slots(self):
        modules = [new_module(kind, slot) for slot in (1, 2, 3) for kind in ("wait", "dodge")]
        strips = rotation_strip({"name": "绯守维", "slot_order": [3, 2, 1], "modules": modules})
        frame = strips[modules[2]["id"]]
        self.assertEqual((len(frame.cards[frame.start:frame.start+5]), frame.index-frame.start), (5, 2))
        self.assertEqual(frame.cards[0][1:], (3, "维里奈"))
        self.assertEqual(frame.cards[frame.index][1:], (2, "守岸人"))
        frame = strips[modules[1]["id"]]
        self.assertEqual((len(frame.cards[frame.start:frame.start+5]), frame.index-frame.start), (5, 4))
        self.assertEqual(frame.cards[frame.index][1:], (1, "绯雪"))

    def test_idle_attacks_stay_out_of_the_scroll_and_the_next_role_follows_immediately(self):
        modules = [new_module(kind, slot) for slot in (1, 2, 3) for kind in ("wait", "dodge", "idle_attack")]
        strips = rotation_strip({"name": "绯守维", "slot_order": [1, 2, 3], "modules": modules})
        last_snow = strips[modules[1]["id"]]
        idle = strips[modules[2]["id"]].following(last_snow)
        self.assertEqual(idle.index, last_snow.index)
        self.assertFalse(idle.active)
        self.assertEqual(idle.idle[1:], (1, "绯雪"))
        self.assertEqual(idle.cards[idle.index+1][1:], (2, "守岸人"))
        self.assertFalse(any("空闲" in card[0] for card in idle.cards))

    def test_scroll_eases_between_real_positions_without_retargeting_for_idle_attacks(self):
        cards = tuple(("等待", 1, "绯雪") for _ in range(9))
        overlay = RotationOverlay(Mock())
        start = RotationFrame(cards, 2)
        target = RotationFrame(cards, 3)
        overlay._follow(start, 10., False)
        self.assertEqual(overlay._follow(target, 10., False), 0)
        middle = overlay._follow(target, 10.08, False)
        self.assertAlmostEqual(middle, .5)
        idle = RotationFrame(cards, 0, False, ("空闲时持续普攻", 1, "绯雪")).following(target)
        self.assertAlmostEqual(overlay._follow(idle, 10.08, False), middle)
        self.assertEqual(overlay._follow(idle, 10.17, False), 1)
        self.assertEqual(overlay.idle_badge, idle.idle)

    def test_foreground_overlay_moves_at_thirty_percent_and_keeps_switch_when_off(self):
        strip = RotationFrame((("施放技能", 1, "绯雪"),), 0)
        overlay = RotationOverlay(Mock())
        with patch("rotation_overlay.LayeredRainSurface", side_effect=lambda rectangle, **_:
                   Mock(rectangle=rectangle, capture_excluded=True, visible=True)), patch(
                   "rotation_overlay.foreground_client", side_effect=[
                       (100, 80, 1920, 1080), (100, 80, 1920, 1080), (120, 100, 1920, 1080), None]):
            overlay.update(100, strip)
            surface, button = overlay.surface, overlay.button
            self.assertEqual(surface.present.call_args.kwargs["position"][1], 404)
            overlay.update(100, strip)
            surface.present.assert_called_once()
            overlay.update(100, strip, enabled=False)
            surface.hide.assert_called_once()
            self.assertEqual(button.present.call_args.kwargs["position"][1], 424)
            overlay.update(100, strip)
            button.hide.assert_called_once()
        overlay.close()
        button.close.assert_called_once()

    def test_faded_card_has_transparent_corners_and_lower_opacity(self):
        active = _draw_card((209, 68), "施放技能", 1, "绯雪", active=True).getchannel("A")
        faded = _draw_card((209, 68), "施放技能", 1, "绯雪", active=False).getchannel("A")
        self.assertEqual(active.getpixel((0, 0)), 0)
        self.assertLess(faded.getextrema()[1], active.getextrema()[1])

    def test_overlay_does_not_appear_when_capture_exclusion_fails(self):
        surface = Mock()
        surface.set_capture_excluded.return_value = False
        with (patch("rotation_overlay.foreground_client", return_value=(0, 0, 1920, 1080)),
              patch("rotation_overlay.LayeredRainSurface", return_value=surface)):
            with self.assertRaisesRegex(OSError, "截图"):
                RotationOverlay(Mock()).update(100, RotationFrame((("技能", 1, None),), 0))
        surface.close.assert_called_once()
        surface.present.assert_not_called()

    def test_capture_restores_both_overlay_windows_even_when_grab_fails(self):
        class Surface:
            visible = True
            capture_excluded = False

            def set_capture_excluded(self, exclude):
                self.capture_excluded = exclude
                return True

            def close(self):
                self.visible = False

        surfaces = (Surface(), Surface())
        for surface in surfaces:
            self.addCleanup(close_window, surface)
            self.assertTrue(register_window(surface))
            self.assertFalse(surface.capture_excluded)

        with patch("rotation_capture.ctypes.windll.dwmapi.DwmFlush") as flush:
            with self.assertRaisesRegex(OSError, "failed grab"):
                with exclude_rotation_overlay():
                    flush.assert_called_once()
                    self.assertTrue(all(surface.capture_excluded for surface in surfaces))
                    raise OSError("failed grab")

        self.assertFalse(any(surface.capture_excluded for surface in surfaces))
