import copy
import itertools
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import app
from combat_rotation import RotationClock, default_store, load_store, new_module, save_store, validate_store


class RoleOrderTests(unittest.TestCase):
    def test_all_six_orders_repeat_and_keep_slot_times(self):
        modules = [new_module("attack_count", n) for n in (1, 2, 3)]
        times = {"1": 2, "2": 3, "3": 4}
        for order in itertools.permutations((1, 2, 3)):
            with self.subTest(order=order):
                clock = RotationClock(modules, 0, slot_times=times, slot_order=list(order))
                for expected in (*order, order[0]):
                    now = 0 if clock.needs_select else clock.visit_deadline
                    action = clock.next_action(now)
                    self.assertEqual(action["module"]["slot"], expected)
                    self.assertEqual(clock.visit_deadline-now, times[str(expected)])

    def test_empty_slots_skip_and_departure_keeps_cooldown(self):
        skill = new_module("skill", 3)
        clock = RotationClock([new_module("wait", 1), skill], 0,
                              slot_times={"1": 1, "2": 1, "3": 1}, slot_order=[3, 2, 1])
        self.assertEqual(clock.slots, [3, 1])
        self.assertEqual(clock.next_action(0)["module"]["slot"], 3)
        clock.next_action(.1)
        clock.next_action(1)
        self.assertEqual(clock.next_action(2)["module"]["slot"], 3)
        self.assertIsNone(clock.next_action(2.1))
        self.assertEqual(clock.last_run[skill["id"]], .1)

    def test_saved_order_roundtrip_and_legacy_default_order(self):
        store = default_store()
        preset = store["presets"][0]
        del preset["slot_order"]
        self.assertEqual(validate_store(store)["presets"][0]["slot_order"], [1, 2, 3])
        preset["slot_order"] = [3, 1, 2]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "combat.json"
            save_store(path, store)
            saved = load_store(path)["presets"][0]
        self.assertEqual(saved["slot_order"], [3, 1, 2])
        self.assertEqual(saved["slot_times"], preset["slot_times"])
        self.assertEqual(saved["modules"], preset["modules"])
        for invalid in ([1, 1, 3], [True, 2, 3], [1, 2], [3, 2, "1"]):
            preset["slot_order"] = invalid
            with self.assertRaisesRegex(ValueError, "角色顺序"):
                validate_store(store)

    def test_both_battles_force_the_first_role_before_casting(self):
        for mode in ("combat_4c", "daily"):
            with self.subTest(mode=mode):
                controller = Mock()
                events = []
                controller.press_key.side_effect = lambda key, ms: events.append(key)
                runner = app.TaskRunner(controller, Mock(), dry_run=False,
                                       rotation_presets={mode: [new_module("skill", 1), new_module("skill", 3)]},
                                       rotation_orders={mode: [3, 2, 1]})
                runner._sleep_interruptible = Mock()
                runner._inspect_4c_battle_state = Mock(return_value=True)
                runner._capture_for_matching = Mock()
                runner._daily_reward_stage_present = Mock(return_value=False)
                runner._daily_combat_visible = Mock(return_value=True)
                controller.press_binding.side_effect = lambda *_: (events.append("cast"), runner.stop_event.set())
                if mode == "daily":
                    runner._run_daily_battle(Mock(timeout=180), "E", "R", 1)
                else:
                    runner._run_4c_battle(Mock(timeout=30), "E", "R", 1)
                self.assertEqual(events[:2], ["3", "cast"])


class RoleCardUiTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.geometry("1080x850+40+40")
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "combat.json"
        self.config_patch = patch.object(app, "COMBAT_PRESETS_CONFIG", self.path)
        self.config_patch.start()
        self.ui = app.App.__new__(app.App)
        self.ui.root = self.root
        self.ui.rotation_store = default_store()
        self.ui.rotation_choice = tk.StringVar()
        shell = tk.Frame(self.root)
        shell.pack(fill=tk.BOTH, expand=True)
        self.ui.rotation_tab, self.ui.rotation_scroll_canvas = self.ui._create_scrollable_tab(shell, stretch=True)
        self.ui._build_rotation_tab()
        self.root.update()

    def tearDown(self):
        self.root.destroy()
        self.config_patch.stop()
        self.tmp.cleanup()

    def test_module_edit_saves_only_the_opened_preset_when_module_ids_match(self):
        original = self.ui._rotation_current_preset()
        variant = copy.deepcopy(original)
        variant.update(id="variant", name="变体")
        self.ui.rotation_store["presets"].append(variant)
        self.ui.rotation_store["modes"]["tower"] = variant["id"]
        module_id = original["modules"][0]["id"]
        old_value = original["modules"][0]["value"]
        # The currently visible preset can differ from the preset opened by the editor.
        self.ui._rotation_save_module_edit(variant["id"], module_id, interval=6)
        actual = load_store(self.path)
        presets = {p["id"]: p for p in actual["presets"]}
        self.assertEqual(presets[variant["id"]]["modules"][0]["interval"], 6)
        self.assertEqual(presets[original["id"]]["modules"][0], original["modules"][0])
        self.assertEqual(presets[original["id"]]["modules"][0]["value"], old_value)
        self.assertEqual(actual["modes"]["tower"], variant["id"])

    def test_binding_status_follows_current_preset_and_task_assignment(self):
        original = self.ui._rotation_current_preset()
        variant = copy.deepcopy(original)
        variant.update(id="variant", name="变体")
        self.ui.rotation_store["presets"].append(variant)
        self.ui._rotation_editing_id = variant["id"]
        self.ui._rotation_rebuild_cards()
        self.assertIn("尚未分配", self.ui._rotation_binding_status.get())
        self.ui.rotation_mode_choices["tower"].set(variant["name"])
        self.ui._rotation_assign_mode("tower")
        self.assertIn("自动战斗", self.ui._rotation_binding_status.get())
        saved = load_store(self.path)
        self.assertEqual(saved["modes"]["tower"], variant["id"])
        self.assertEqual(saved["modes"]["daily"], original["id"])

    def test_full_flow_view_zooms_and_edits_the_same_preset_then_returns(self):
        preset = self.ui._rotation_current_preset()
        preset["slot_order"] = [3, 2, 1]
        preset["modules"] = [new_module("attack_count", slot) for slot in (1, 2, 3) for _ in range(18)]
        first = preset["modules"][0]["id"]
        self.ui._rotation_rebuild_cards()
        self.root.update()
        original = self.ui._rotation_cards[first]
        normal_height = original.winfo_height()
        self.ui._rotation_overview_button.invoke()
        self.root.update()
        self.assertEqual(self.root.state(), "zoomed")
        self.assertTrue(self.ui._rotation_overview_controls.winfo_ismapped())
        self.assertLess(original.winfo_height(), normal_height)
        self.assertEqual([self.ui._rotation_columns[slot]["shell"].grid_info()["column"]
                          for slot in (3, 2, 1)], [0, 1, 2])
        compact_height = original.winfo_height()
        self.ui._rotation_zoom_overview(1)
        self.root.update()
        self.assertGreater(original.winfo_height(), compact_height)
        with patch.object(self.ui, "_rotation_edit") as edit:
            original.event_generate("<ButtonPress-1>", x=65, y=15)
            original.event_generate("<ButtonRelease-1>", x=65, y=15)
            edit.assert_called_once_with(first)
        self.ui._rotation_drop(first, 2, 0)
        self.assertEqual(load_store(self.path)["presets"][0]["modules"][17]["id"], first)
        self.ui._rotation_overview_button.invoke()
        self.root.update()
        self.assertEqual(self.root.state(), "normal")
        self.assertFalse(self.ui._rotation_overview_controls.winfo_ismapped())
        self.assertEqual(self.ui._rotation_cards[first].winfo_height(), normal_height)

    def test_whole_role_drag_follows_pointer_and_keeps_contents_and_times(self):
        before = validate_store(self.ui.rotation_store)
        heading = self.ui._rotation_columns[3]["header"]
        heading.event_generate("<Motion>", x=12, y=15)
        self.assertEqual(heading.cget("cursor"), "hand2")
        x, y = heading.winfo_rootx(), heading.winfo_rooty()
        shell = self.ui._rotation_columns[3]["shell"]
        ox, oy = x+12-shell.winfo_rootx(), y+15-shell.winfo_rooty()
        target = self.ui._rotation_columns[1]["shell"]
        drop_x = target.winfo_rootx()+target.winfo_width()//2
        heading.event_generate("<ButtonPress-1>", x=12, y=15)
        heading.event_generate("<B1-Motion>", x=15, y=15, rootx=drop_x, rooty=y+30)
        self.root.update()
        ghost = heading._drag_ghost
        placeholder = heading._placeholder
        self.assertEqual((ghost.winfo_rootx(), ghost.winfo_rooty()), (drop_x-ox, y+30-oy))
        self.assertEqual((ghost.winfo_width(), ghost.winfo_height()), (shell.winfo_width(), shell.winfo_height()))
        self.assertEqual((placeholder.winfo_width(), placeholder.winfo_height()),
                         (shell.winfo_width(), shell.winfo_height()))
        self.assertIn("松开即可放到此处", [placeholder.itemcget(item, "text")
                                        for item in placeholder.find_all() if placeholder.type(item) == "text"])
        preview, = ghost.winfo_children()
        self.assertTrue(any(child.winfo_children() for child in preview.winfo_children()))
        self.assertIsNone(self.root.grab_current())
        self.root.event_generate("<ButtonRelease-1>")
        self.root.update()
        self.assertFalse(ghost.winfo_exists())
        self.assertFalse(placeholder.winfo_exists())
        saved = load_store(self.path)["presets"][0]
        expected = before["presets"][0]["slot_order"].copy()
        destination = expected.index(1)
        expected.remove(3)
        expected.insert(destination, 3)
        self.assertEqual(saved["slot_order"], expected)
        self.assertEqual(saved["modules"], before["presets"][0]["modules"])
        self.assertEqual(saved["slot_times"], before["presets"][0]["slot_times"])
        positions = [self.ui._rotation_columns[n]["shell"].winfo_x() for n in expected]
        self.assertEqual(positions, sorted(positions))

    def test_named_preset_portraits_follow_slot_numbers_in_reversed_columns(self):
        preset = self.ui._rotation_current_preset()
        preset["name"], preset["slot_order"] = "绯守维", [3, 2, 1]
        self.ui._rotation_rebuild_cards()
        self.root.update()
        for slot, name in enumerate(("绯雪", "守岸人", "维里奈"), 1):
            widget = self.ui._rotation_columns[slot]["header"]
            pictures = [item for item in widget.find_all() if widget.type(item) == "image"]
            self.assertEqual(len(pictures), 1)
            self.assertEqual(widget.itemcget(pictures[0], "image"),
                             str(self.ui._rotation_portrait_images[name, 30]))

    def test_escape_and_clicking_title_do_not_reorder_or_leave_ghost(self):
        before = self.ui._rotation_current_preset()["slot_order"].copy()
        header = self.ui._rotation_columns[3]["header"]
        header.event_generate("<ButtonPress-1>", x=40, y=15)
        header.event_generate("<B1-Motion>", x=70, y=20)
        self.assertIsNone(header._drag_ghost)
        header.event_generate("<ButtonPress-1>", x=12, y=15)
        header.event_generate("<B1-Motion>", x=70, y=20)
        self.root.update()
        ghost = header._drag_ghost
        placeholder = header._placeholder
        self.root.focus_force()
        self.root.event_generate("<Escape>")
        self.root.update()
        self.assertFalse(ghost.winfo_exists())
        self.assertFalse(placeholder.winfo_exists())
        self.assertEqual(self.ui._rotation_current_preset()["slot_order"], before)

    def test_cross_deletes_only_target_and_orphan_release_is_ignored(self):
        before = self.ui._rotation_current_preset()["modules"]
        module_id = before[1]["id"]
        card = self.ui._rotation_cards[module_id]
        x = card.winfo_width()-46
        card.event_generate("<ButtonRelease-1>", x=x, y=31)
        self.assertIn(module_id, self.ui._rotation_cards)
        with patch.object(self.ui, "_rotation_edit") as edit:
            card.event_generate("<ButtonPress-1>", x=x, y=31)
            card.event_generate("<ButtonRelease-1>", x=x, y=31)
            self.root.update()
        edit.assert_not_called()
        saved = load_store(self.path)["presets"][0]["modules"]
        self.assertEqual(saved, [m for m in before if m["id"] != module_id])

    def test_short_list_never_scrolls_below_its_origin_and_long_list_scrolls(self):
        # Hosted Windows desktops can clamp a requested 1400px window to their
        # screen height. Make the list short by content, not by assumed geometry.
        preset = self.ui._rotation_current_preset()
        first_id = next(m['id'] for m in preset['modules'] if m['slot'] == 1)
        preset['modules'] = [m for m in preset['modules'] if m['slot'] != 1 or m['id'] == first_id]
        self.ui._rotation_rebuild_cards()
        self.root.update()
        first = self.ui._rotation_columns[1]
        self.assertLessEqual(first['list'].winfo_reqheight(), first['canvas'].winfo_height())
        card = self.ui._rotation_cards[first_id]
        for delta in (-120, 120, -120, -120, 120):
            card.event_generate("<MouseWheel>", delta=delta)
            self.root.update()
            self.assertEqual(first["list"].winfo_rooty(), first["canvas"].winfo_rooty())
        self.root.geometry("1080x680")
        self.root.update()
        third = self.ui._rotation_columns[3]
        third["list"].event_generate("<MouseWheel>", delta=-120)
        self.root.update()
        self.assertGreater(third["canvas"].yview()[0], 0)
        third["canvas"].yview_moveto(1)
        self.root.update()
        self.assertLessEqual(third["list"].winfo_rooty(), third["canvas"].winfo_rooty())


if __name__ == "__main__":
    unittest.main()
