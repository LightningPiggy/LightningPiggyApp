"""
Tests for a payment that arrives while the full-screen QR code is open.

The app's own main screen and QR screen are opened with MicroPythonOS's screen
stack. Only the wallet class, the connection state, the notification drawer
and the celebration are stand-ins.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_qr_payment_graphical.py
"""

import sys
import unittest

for _m in ("displaywallet", "piggy_notifications", "nostr_service", "nwc_wallet", "wallet",
           "payment", "unique_sorted_list", "onchain_wallet", "lnbits_wallet", "wallet_cache"):
    sys.modules.pop(_m, None)
import displaywallet
import piggy_notifications as alerts
import wallet_cache
from displaywallet import DisplayWallet
from wallet import Wallet

import lvgl as lv
from mpos import Activity, Intent, SharedPreferences
from mpos.ui import view
from mpos.ui.testing import wait_for_render

APP = "com.lightningpiggy.displaywallet"
PREFS_NAME = APP + ".test_qr_payment"


def _test_prefs(appname, *args, **kwargs):
    """Settings of this test's own: the app's real ones may hold a wallet."""
    return SharedPreferences(PREFS_NAME if appname == APP else appname, *args, **kwargs)


class _Wallet(Wallet):
    """The real Wallet without a connection."""

    def __init__(self, *args):
        super().__init__()
        _Wallet.made.append(self)

    def start(self, balance_cb, payments_cb, static_cb=None, error_cb=None):
        self.keep_running = True
        self.balance_updated_cb = balance_cb
        self.payments_updated_cb = payments_cb
        self.static_receive_code_updated_cb = static_cb
        self.error_cb = error_cb

    def is_stopped(self):
        return not self.keep_running


class _Drawer:
    cards = 0

    def notify(self, item):
        self.cards += 1

    def cancel(self, key):
        pass


class _Connectivity:
    @classmethod
    def get(cls):
        return cls

    @staticmethod
    def is_online():
        return True

    @staticmethod
    def register_callback(cb):
        pass

    @staticmethod
    def unregister_callback(cb):
        pass


class _OtherApp(Activity):
    def onCreate(self):
        self.setContentView(lv.obj())


class TestPaymentWithTheQrOpen(unittest.TestCase):

    def setUp(self):
        self.originals = (displaywallet.NWCWallet, displaywallet.ConnectivityManager,
                          alerts.NotificationManager, DisplayWallet._celebrate_payment,
                          displaywallet.SharedPreferences, wallet_cache._cache)
        displaywallet.SharedPreferences = _test_prefs
        wallet_cache._cache = SharedPreferences(PREFS_NAME, filename="cache.json")
        displaywallet.NWCWallet = _Wallet
        displaywallet.ConnectivityManager = _Connectivity
        alerts.NotificationManager = self.drawer = _Drawer()
        self.celebrations = []
        DisplayWallet._celebrate_payment = lambda act: self.celebrations.append(1)
        _Wallet.made = []
        self.depth = len(view.screen_stack)

    def tearDown(self):
        while len(view.screen_stack) > self.depth:
            view.remove_and_stop_current_activity()
        alerts.stop()
        (displaywallet.NWCWallet, displaywallet.ConnectivityManager,
         alerts.NotificationManager, DisplayWallet._celebrate_payment,
         displaywallet.SharedPreferences, wallet_cache._cache) = self.originals
        lv.screen_load(lv.obj())
        wait_for_render(iterations=20)
        for filename in ("config.json", "cache.json"):
            editor = SharedPreferences(PREFS_NAME, filename=filename).edit()
            editor.remove_all()
            editor.commit()

    def _open(self, setting):
        editor = SharedPreferences(PREFS_NAME).edit()
        for key, value in (("wallet_type", "nwc"), ("nwc_url", "nostr+walletconnect://test"),
                           ("nwc_static_receive_code", "oink@example.com"),
                           ("background_payments", setting)):
            editor.put_string(key, value)
        editor.commit()
        act = DisplayWallet()
        act.appFullName = APP
        act.intent = Intent(activity_class=DisplayWallet)
        act.splash_shown = True
        act.onCreate()
        wait_for_render(iterations=20)
        self.assertEqual(len(_Wallet.made), 1)
        act.wallet.handle_new_balance(1000, False)
        act.qr_clicked_cb(None)
        wait_for_render(iterations=20)
        self.assertTrue(act.fullscreenqr.has_foreground())
        return act, _Wallet.made[0]

    def _pay_with_the_qr_open(self, setting):
        act, wallet = self._open(setting)
        wallet.handle_new_balance(1021, False)
        wait_for_render(iterations=20)
        self.assertTrue(view.screen_stack[-1][0] is act)
        self.assertEqual(len(self.celebrations), 1)
        self.assertEqual(self.drawer.cards, 0)
        self.assertIs(act.wallet, wallet)
        self.assertTrue(wallet.is_running())

    def test_a_payment_closes_the_qr_and_is_celebrated(self):
        self._pay_with_the_qr_open("notify")

    def test_the_same_without_alerts(self):
        self._pay_with_the_qr_open("off")

    def test_another_app_over_the_qr_gets_the_card(self):
        act, wallet = self._open("notify")
        other = _OtherApp()
        other.onCreate()
        wait_for_render(iterations=20)
        wallet.handle_new_balance(1021, False)
        wallet.handle_new_balance(1042, False)
        self.assertEqual(self.drawer.cards, 2)
        self.assertEqual(self.celebrations, [])
        self.assertTrue(view.screen_stack[-1][0] is other)
        self.assertTrue(wallet.is_running())
        # Back to the QR, then to the main screen: the same wallet again.
        view.finish_current_activity()
        view.finish_current_activity()
        wait_for_render(iterations=20)
        self.assertIs(act.wallet, wallet)
        self.assertEqual(act._last_balance, 1042)
        self.assertEqual(self.celebrations, [])
        self.assertEqual(len(_Wallet.made), 1)

    def test_leaving_from_the_qr_keeps_the_alerts(self):
        act, wallet = self._open("notify")
        while len(view.screen_stack) > self.depth:
            view.remove_and_stop_current_activity()
        self.assertTrue(wallet.is_running())
        wallet.handle_new_balance(1021, False)
        self.assertEqual(self.drawer.cards, 1)
        self.assertEqual(self.celebrations, [])


if __name__ == "__main__":
    unittest.main()
