"""
Graphical tests for the Payment Sound picker's firmware check.

Every payment sound is an MP3, and MP3 needs MicroPythonOS 0.22.0 or later.
On older firmware a tap on a sound (or on Random) must keep the current
choice, play no preview and open an "Update MicroPythonOS" popup; Off still
works. On 0.22.0 or later a sound is chosen and previewed as before. The running release is faked by replacing displaywallet._os_release.
Taps go through LVGL's input handling (simulate_click), like a finger.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_payment_sound_picker_graphical.py
"""

import sys
import unittest

import lvgl as lv

for _m in ("displaywallet",):
    sys.modules.pop(_m, None)
import displaywallet
from displaywallet import PaymentSoundSettingsActivity, PAYMENT_SOUND_OPTIONS

from mpos import Intent, SharedPreferences
from mpos.ui.testing import (
    find_label_with_text,
    get_widget_coords,
    simulate_click,
    verify_text_on_any_layer,
    wait_for_render,
)

PREFS_NAME = "com.lightningpiggy.displaywallet.test_sound_picker"
POPUP_TITLE = "Update MicroPythonOS"


def _index(value):
    for i, (_, v) in enumerate(PAYMENT_SOUND_OPTIONS):
        if v == value:
            return i
    raise ValueError(value)


def _tap(widget):
    widget.scroll_to_view(False)  # no animation
    wait_for_render(iterations=5)
    c = get_widget_coords(widget)
    simulate_click(c["center_x"], c["center_y"])
    wait_for_render(iterations=10)


class TestPaymentSoundPickerFirmwareCheck(unittest.TestCase):

    def setUp(self):
        self._orig_release = displaywallet._os_release
        self.prefs = SharedPreferences(PREFS_NAME)
        self.previews = []
        self.activity = None

    def tearDown(self):
        displaywallet._os_release = self._orig_release
        if self.activity:
            self.activity._close_popup()
        try:
            from mpos.ui import back_screen
            back_screen()
            wait_for_render(iterations=50)
        except Exception:
            pass
        editor = self.prefs.edit()
        editor.remove_all()
        editor.commit()

    def _open(self, release, stored):
        displaywallet._os_release = lambda: release
        editor = self.prefs.edit()
        editor.put_string("payment_sound", stored)
        editor.commit()
        intent = Intent(activity_class=PaymentSoundSettingsActivity)
        intent.putExtra("prefs", self.prefs)
        intent.putExtra("setting", {"changed_callback": self.previews.append})
        self.activity = PaymentSoundSettingsActivity()
        self.activity.intent = intent
        self.activity.onCreate()
        # setContentView slides the screen in over 500 ms; each render
        # iteration advances LVGL's clock by 16 ms.
        wait_for_render(iterations=50)
        return self.activity

    def _checked(self, value):
        cb = self.activity.checkboxes[_index(value)]
        return bool(cb.get_state() & lv.STATE.CHECKED)

    def test_old_firmware_keeps_choice_and_asks_for_update(self):
        act = self._open("0.21.0", "oink")
        _tap(act.checkboxes[_index("bitcoin")])
        self.assertEqual(self.prefs.get_string("payment_sound", ""), "oink")
        self.assertTrue(self._checked("oink"))
        self.assertFalse(self._checked("bitcoin"))
        self.assertEqual(self.previews, [])
        self.assertIsNotNone(act.popup_modal)
        self.assertTrue(verify_text_on_any_layer(POPUP_TITLE))
        self.assertTrue(verify_text_on_any_layer("needs MicroPythonOS 0.22.0 or later"))
        self.assertTrue(verify_text_on_any_layer("this device runs 0.21.0"))
        self.assertTrue(verify_text_on_any_layer("OSUpdate"))

    def test_ok_closes_the_popup(self):
        act = self._open("0.21.0", "oink")
        _tap(act.checkboxes[_index("bitcoin")])
        # The popup is modal on the top layer. Tap where its OK label is:
        # the touch lands on the footer button around it, like a finger.
        ok = find_label_with_text(lv.layer_top(), "OK")
        self.assertIsNotNone(ok)
        _tap(ok)
        self.assertIsNone(act.popup_modal)
        self.assertFalse(verify_text_on_any_layer(POPUP_TITLE))
        self.assertEqual(self.prefs.get_string("payment_sound", ""), "oink")

    def test_leaving_the_screen_closes_the_popup(self):
        act = self._open("0.21.0", "oink")
        _tap(act.checkboxes[_index("bitcoin")])
        self.assertTrue(verify_text_on_any_layer(POPUP_TITLE))
        act.onPause(None)
        wait_for_render(iterations=5)
        self.assertIsNone(act.popup_modal)
        self.assertFalse(verify_text_on_any_layer(POPUP_TITLE))

    def test_pig_sounds_and_random_ask_for_update_on_old_firmware(self):
        act = self._open("0.21.0", "off")
        for value in ("oink", "squeal", "hungry", "random"):
            _tap(act.checkboxes[_index(value)])
            self.assertEqual(self.prefs.get_string("payment_sound", ""), "off", value)
            self.assertFalse(self._checked(value), value)
            self.assertTrue(self._checked("off"), value)
            self.assertIsNotNone(act.popup_modal, value)
            act._close_popup()
            wait_for_render(iterations=5)
        self.assertEqual(self.previews, [])

    def test_off_still_works_on_old_firmware(self):
        act = self._open("0.21.0", "oink")
        _tap(act.checkboxes[_index("off")])
        self.assertEqual(self.prefs.get_string("payment_sound", ""), "off")
        self.assertEqual(self.previews, ["off"])
        self.assertIsNone(act.popup_modal)

    def test_stored_mp3_choice_stays_checked_when_tapped_on_old_firmware(self):
        # e.g. chosen on 0.22.0, then the board went back to older firmware.
        act = self._open("0.21.0", "bitcoin")
        _tap(act.checkboxes[_index("bitcoin")])
        self.assertTrue(self._checked("bitcoin"))
        self.assertEqual(self.prefs.get_string("payment_sound", ""), "bitcoin")
        self.assertEqual(self.previews, [])
        self.assertIsNotNone(act.popup_modal)

    def test_new_firmware_selects_and_previews_the_mp3_sound(self):
        act = self._open("0.22.0", "oink")
        _tap(act.checkboxes[_index("bitcoin")])
        self.assertEqual(self.prefs.get_string("payment_sound", ""), "bitcoin")
        self.assertTrue(self._checked("bitcoin"))
        self.assertFalse(self._checked("oink"))
        self.assertEqual(self.previews, ["bitcoin"])
        self.assertIsNone(act.popup_modal)
        self.assertFalse(verify_text_on_any_layer(POPUP_TITLE))


if __name__ == "__main__":
    unittest.main()
