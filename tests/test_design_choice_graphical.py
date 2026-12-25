"""Change only the active wallet through the real settings pages."""
import unittest
import lvgl as lv
from displaywallet import DisplayWallet
from mpos import SharedPreferences, DisplayMetrics
from mpos.ui import view, back_screen
from mpos.ui.testing import simulate_click, simulate_drag, wait_for_render


class TestDesignChoice(unittest.TestCase):
    def test_change_second_wallet(self):
        lv.display_get_default().set_resolution(320, 240)
        DisplayMetrics.set_resolution(320, 240)
        app = DisplayWallet()
        app.prefs = SharedPreferences("com.lightningpiggy.test.design")
        edit = app.prefs.edit()
        edit.remove_all()
        for suffix, name, design in (("", "Pocket Money", "classic"), ("_2", "Holiday Fund", "clock")):
            edit.put_string("hero_name" + suffix, name)
            edit.put_string("wallet_type" + suffix, "nwc")
            edit.put_string("nwc_url" + suffix, "demo")
            edit.put_string("wallet_style" + suffix, design)
        edit.put_string("active_wallet_slot", "2")
        edit.commit()
        app.settings_button_tap(None)
        wait_for_render(iterations=45)
        for key in ("wallet_type", "wallet_style_2"):
            page = view.screen_stack[-1][0]
            page.startSettingActivity(next(row for row in page.settings if row.get("key") == key))
            wait_for_render(iterations=45)
        picker = view.screen_stack[-1][0]
        self.assertEqual(picker.selected, "clock")
        self.assertTrue(len(picker.tiles) <= 6)
        # Cross tile boundaries and wrap around without selecting or saving.
        for start, end, expected in ((240, 80, 1), (80, 240, 0), (80, 240, picker.pages - 1), (240, 80, 0)):
            simulate_drag(start, 80, end, 84)
            wait_for_render(iterations=10)
            self.assertEqual(picker.page, expected)
            self.assertEqual(picker.selected, "clock")
        # Starting in the gutter is also valid. A swipe and an arrow can mix.
        simulate_drag(160, 80, 80, 80)
        wait_for_render(iterations=10)
        self.assertEqual(picker.page, 1)
        picker.previous.send_event(lv.EVENT.CLICKED, None)
        wait_for_render(iterations=10)
        self.assertEqual(picker.page, 0)
        # A vertical drag or an incomplete swipe must not select Meadow Ride.
        simulate_drag(80, 80, 82, 155)
        simulate_drag(80, 80, 100, 80)
        self.assertEqual(picker.page, 0)
        self.assertEqual(picker.selected, "clock")
        simulate_click(80, 80)
        self.assertEqual(picker.selected, "classic")
        self.assertEqual(app.prefs.get_string("wallet_style_2"), "clock")
        for _ in range(picker.pages):
            for key, tile, label, name in picker.tiles:
                if key == "tennis":
                    tile.send_event(lv.EVENT.CLICKED, None)
                    break
            if picker.selected == "tennis":
                break
            picker.next_page.send_event(lv.EVENT.CLICKED, None)
            wait_for_render(iterations=10)
        self.assertEqual(picker.selected, "tennis")
        wait_for_render(iterations=45)
        self.assertEqual(app.prefs.get_string("wallet_style_2"), "clock")
        picker.save.send_event(lv.EVENT.CLICKED, None)
        wait_for_render(iterations=45)
        self.assertEqual(app.prefs.get_string("wallet_style_2"), "tennis")
        self.assertEqual(app.prefs.get_string("wallet_style"), "classic")
        page = view.screen_stack[-1][0]
        row = next(r for r in page.settings if r.get("key") == "wallet_style_2")
        self.assertEqual(row["value_label"].get_text(), "Tennis")
        page.startSettingActivity(row)
        wait_for_render(iterations=45)
        picker = view.screen_stack[-1][0]
        self.assertEqual(picker.selected, "tennis")
        picker.previous.send_event(lv.EVENT.CLICKED, None)
        picker.tiles[0][1].send_event(lv.EVENT.CLICKED, None)
        back_screen()
        wait_for_render(iterations=45)
        self.assertEqual(app.prefs.get_string("wallet_style_2"), "tennis")
        for _ in range(2):
            back_screen()
            wait_for_render(iterations=45)
