"""Exercise balance taps without a wallet, Internet or credentials."""
import unittest
import lvgl as lv
from mpos import SharedPreferences
from displaywallet import DisplayWallet
import currency


class Demo(DisplayWallet):
    def setContentView(self, screen):
        lv.screen_load(screen)


class TestEstimate(unittest.TestCase):
    def test_wallet_and_lock(self):
        screen = lv.screen_active()
        app = Demo()
        app.onCreate()
        app.prefs = SharedPreferences("com.lightningpiggy.test.currency")
        e = app.prefs.edit()
        e.remove_all()
        for suffix, code in (("", "EUR"), ("_2", "GBP")):
            e.put_string("wallet_type" + suffix, "nwc")
            e.put_string("nwc_url" + suffix, "demo")
            e.put_string("preferred_currency" + suffix, code)
        e.put_string("active_wallet_slot", "2")
        e.put_string("screen_lock", "on")
        e.commit()
        app.show_wallet_screen()
        app.display_balance(25000)
        app.balance_label_clicked_cb(None)
        self.assertIsNone(app._estimate)
        e = app.prefs.edit()
        e.put_string("screen_lock", "off")
        e.commit()
        currency._cache["GBP"] = (currency.now(), 4800000)
        app.balance_label_clicked_cb(None)
        self.assertEqual(app._estimate.amount.get_text(), "GBP 12.00")
        app._other_wallet_key = "demo"
        app._other_balance = None
        app.display_balance(25000)
        self.assertEqual(app._estimate.amount.get_text(), "Waiting for balance")
        app._other_balance = 25000
        app.display_balance(25000)
        self.assertEqual(app._estimate.amount.get_text(), "GBP 24.00")
        app._estimate.shade.send_event(lv.EVENT.CLICKED, None)
        self.assertIsNone(app._estimate)
        self.assertEqual(app._last_balance, 25000)
        currency._cache.clear()
        lv.screen_load(screen)
        app.main_screen.delete()
