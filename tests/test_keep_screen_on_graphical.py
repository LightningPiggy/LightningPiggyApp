"""
Tests that the screen stays on while the wallet or its full-screen QR shows.

MicroPythonOS versions with a PowerManager switch the screen off when nobody
touches it, unless the activity on screen has keep_screen_on set. Older
versions ignore it.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_keep_screen_on_graphical.py
"""

import sys
import unittest

for _m in ("displaywallet", "fullscreen_qr"):
    sys.modules.pop(_m, None)
import displaywallet
from displaywallet import DisplayWallet, MainSettingsActivity
from fullscreen_qr import FullscreenQR

import lvgl as lv
import mpos
from mpos import Activity, Intent, SharedPreferences
from mpos.ui import view
from mpos.ui.testing import wait_for_render

APP = "com.lightningpiggy.displaywallet"
PREFS_NAME = APP + ".test_keep_screen_on"


def _test_prefs(appname, *args, **kwargs):
    """Settings of this test's own: the app's real ones may hold a wallet."""
    return SharedPreferences(PREFS_NAME if appname == APP else appname, *args, **kwargs)


class _OtherApp(Activity):
    def onCreate(self):
        self.setContentView(lv.obj())


class TestKeepScreenOn(unittest.TestCase):

    def setUp(self):
        self._orig_prefs = displaywallet.SharedPreferences
        displaywallet.SharedPreferences = _test_prefs
        self.depth = len(view.screen_stack)

    def tearDown(self):
        while len(view.screen_stack) > self.depth:
            view.remove_and_stop_current_activity()
        lv.screen_load(lv.obj())
        wait_for_render(iterations=20)
        displaywallet.SharedPreferences = self._orig_prefs
        editor = SharedPreferences(PREFS_NAME).edit()
        editor.remove_all()
        editor.commit()

    def _open(self, activity, extras=None):
        activity.appFullName = APP
        activity.intent = Intent(activity_class=type(activity), extras=extras)
        activity.onCreate()
        wait_for_render(iterations=20)
        self.assertTrue(view.screen_stack[-1][0] is activity)

    def _assert_screen_kept_on(self, expected):
        shown = view.screen_stack[-1][0]
        self.assertEqual(bool(getattr(shown, "keep_screen_on", False)), expected)
        if hasattr(mpos, "PowerManager"):
            self.assertEqual(mpos.PowerManager.has_wake_lock(), expected)

    def test_wallet_and_full_screen_qr(self):
        wallet = DisplayWallet()
        wallet.splash_shown = True
        self._open(wallet)
        self._assert_screen_kept_on(True)
        self._open(FullscreenQR(), {"receive_qr_data": "oink@example.com"})
        self._assert_screen_kept_on(True)
        view.finish_current_activity()
        wait_for_render(iterations=20)
        self._assert_screen_kept_on(True)

    def test_another_app_over_the_wallet(self):
        wallet = DisplayWallet()
        wallet.splash_shown = True
        self._open(wallet)
        self._open(_OtherApp())
        self._assert_screen_kept_on(False)

    def test_settings_screens_can_time_out(self):
        self.assertFalse(getattr(MainSettingsActivity, "keep_screen_on", False))


if __name__ == "__main__":
    unittest.main()
