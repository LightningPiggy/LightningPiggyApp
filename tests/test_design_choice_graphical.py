"""Change only the active wallet through the real settings pages."""
import unittest
import lvgl as lv
from displaywallet import DisplayWallet
from mpos import SharedPreferences, DisplayMetrics
from mpos.ui import view, back_screen
from mpos.ui.testing import wait_for_render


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
        choices = picker.setting["ui_options"]
        self.assertEqual(choices[picker.active_radio_index][1], "clock")
        index = choices.index(("Tennis", "tennis"))
        tennis = picker.radio_container.get_child(index)
        tennis.add_state(lv.STATE.CHECKED)
        tennis.send_event(lv.EVENT.VALUE_CHANGED, None)
        lv.screen_active().scroll_to_y(4000, False)
        wait_for_render(iterations=45)
        self.assertEqual(app.prefs.get_string("wallet_style_2"), "clock")
        picker.save_input()
        wait_for_render(iterations=45)
        self.assertEqual(app.prefs.get_string("wallet_style_2"), "tennis")
        self.assertEqual(app.prefs.get_string("wallet_style"), "classic")
        for _ in range(2):
            back_screen()
            wait_for_render(iterations=45)
