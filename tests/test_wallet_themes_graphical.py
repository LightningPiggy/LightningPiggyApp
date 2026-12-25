"""Render real LVGL wallet widgets against local sample data only."""

import unittest
import lvgl as lv
from displaywallet import DisplayWallet, _activity_text
from mpos import DisplayMetrics
from payment import Payment
from unique_sorted_list import UniqueSortedList
from wallet_themes import options, target_sats


class _Prefs:
    def __init__(self):
        self.values = {"wallet_type": "nwc", "savings_target": "30000"}

    def get_string(self, key, default=None):
        return self.values.get(key, default)


class _Wallet(DisplayWallet):
    def setContentView(self, screen):
        lv.screen_load(screen)


class TestWalletThemes(unittest.TestCase):
    def setUp(self):
        self.display = lv.display_get_default()
        self.old = (self.display.get_horizontal_resolution(), self.display.get_vertical_resolution())
        self.original = lv.screen_active()
        self.wallet = _Wallet()
        self.wallet.onCreate()
        self.wallet.prefs = _Prefs()

    def tearDown(self):
        self.display.set_resolution(*self.old)
        DisplayMetrics.set_resolution(*self.old)
        lv.screen_load(self.original)
        self.wallet.main_screen.delete()

    def test_sizes_and_return_to_original(self):
        app = self.wallet
        app.show_wallet_screen()
        self.assertIsNone(app.dashboard)
        qr = app.receive_qr
        app.receive_qr_data = "DEMO"
        payments = UniqueSortedList()
        for i in range(8):
            payments.add(Payment(i, i + 1, "Two words " * 8))
        _activity_text(app, str(payments), payments)
        for size in ((320, 240), (240, 320), (800, 480), (1024, 600)):
            self.display.set_resolution(*size)
            DisplayMetrics.set_resolution(*size)
            for name in ("classic", "clock", "mobile"):
                app.prefs.values["wallet_style"] = name
                app.show_wallet_screen()
                app.display_balance(24880)
                app.main_screen.update_layout()
                view = app.dashboard
                self.assertEqual(view.percent.get_text(), "83%")
                self.assertEqual(view.history.get_height(), 3 * view.row_h)
                self.assertTrue(view.history.get_scroll_bottom() > 0)
                view.history.scroll_to_y(view.row_h, False)
                self.assertTrue(view.history.get_scroll_y() > 0)
                self.assertTrue(app.receive_qr is qr)
                self.assertTrue(qr.get_index() > view.root.get_index())
                self.assertTrue(qr.get_index() < app.welcome_container.get_index())
                self.assertTrue(qr.get_x() + qr.get_width() <= size[0])
                self.assertTrue(view.history.get_y() + view.history.get_height() <= size[1])
                self.assertEqual(view.number.get_text(), app.balance_label.get_text())
        app.prefs.values["wallet_style"] = "original"
        app.show_wallet_screen()
        self.assertIsNone(app.dashboard)
        self.assertTrue(app.receive_qr is qr)

    def test_target_uses_only_this_wallet(self):
        app = self.wallet
        app.prefs.values["wallet_style"] = "clock"
        app.show_wallet_screen()
        app._other_wallet_key = "other"
        app._other_balance = 30000
        for amount, pct in ((0, "0%"), (15000, "50%"), (29999, "99%"), (31000, "100%")):
            app.display_balance(amount)
            self.assertEqual(app.dashboard.percent.get_text(), pct)
        app.show_welcome_screen()
        self.assertTrue(app.dashboard.root.has_flag(lv.obj.FLAG.HIDDEN))
        app.prefs.values["savings_target"] = ""
        app.show_wallet_screen()
        self.assertEqual(app.dashboard.target, 0)
        self.assertTrue(app.receive_qr.has_flag(lv.obj.FLAG.HIDDEN))

    def test_picker_and_invalid_targets(self):
        self.assertEqual([key for label, key in options()], ["original", "classic", "clock", "mobile"])
        for raw in (None, "", "0", "bad", "-12", "1.5", "9" * 20):
            self.assertEqual(target_sats(raw), 0)
        self.assertEqual(target_sats(" 30000 "), 30000)
