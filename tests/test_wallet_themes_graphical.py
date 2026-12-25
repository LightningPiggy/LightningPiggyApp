"""Render real LVGL wallet widgets against local sample data only."""

import unittest
import lvgl as lv
from displaywallet import DisplayWallet, _activity_text
from mpos import DisplayMetrics
from payment import Payment
from unique_sorted_list import UniqueSortedList
from wallet_themes import options, target_sats, _wallet_names, _wallet_swipe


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

    def test_sizes_and_default_design(self):
        app = self.wallet
        app.show_wallet_screen()
        self.assertEqual(app.dashboard.design, "classic")
        qr = app.receive_qr
        app.receive_qr_data = "DEMO"
        payments = UniqueSortedList()
        for i in range(8):
            payments.add(Payment(i, i + 1, "Two words " * 8))
        _activity_text(app, str(payments), payments)
        for size in ((320, 240), (240, 320), (800, 480), (1024, 600)):
            self.display.set_resolution(*size)
            DisplayMetrics.set_resolution(*size)
            for name in ("classic", "clock", "mobile", "piggy-icon", "spaceship", "skateboard", "electric-car"):
                app.prefs.values["wallet_style"] = name
                app.show_wallet_screen()
                app.display_balance(24880)
                app.main_screen.update_layout()
                view = app.dashboard
                self.assertEqual(view.percent.get_text(), "83%")
                self.assertEqual(view.history.get_height(), 3 * view.row_h)
                self.assertEqual(view.history.get_style_border_width(0), 0)
                # Exactly a description and amount per row, with no divider widgets.
                self.assertEqual(view.history.get_child_count(), 2 * int(view.count.get_text()))
                self.assertTrue(view.history.get_scroll_bottom() > 0)
                view.history.scroll_to_y(view.row_h, False)
                self.assertTrue(view.history.get_scroll_y() > 0)
                self.assertTrue(app.receive_qr is qr)
                self.assertTrue(qr.get_index() > view.root.get_index())
                self.assertTrue(qr.get_index() < app.welcome_container.get_index())
                self.assertTrue(qr.get_x() + qr.get_width() <= size[0])
                self.assertTrue(view.history.get_y() + view.history.get_height() <= size[1])
                self.assertEqual(view.number.get_text(), app.balance_label.get_text())
        for retired in ("original", "unknown", "xapo"):
            app.prefs.values["wallet_style"] = retired
            app.show_wallet_screen()
            self.assertEqual(app.dashboard.design, "classic")
        self.assertTrue(app.receive_qr is qr)

    def test_target_uses_only_this_wallet(self):
        app = self.wallet
        app.prefs.values["wallet_style"] = "classic"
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
        designs = [key for label, key in options()]
        self.assertEqual(designs[:4], ["classic", "clock", "mobile", "skateboard"])
        self.assertEqual(len(designs), len(set(designs)))
        for provider in ("xapo", "lnbits", "coinos", "revolut", "primal", "alby"):
            self.assertFalse(provider in designs)
        for key in designs:
            for suffix in ("", "-compact"):
                with open("apps/com.lightningpiggy.displaywallet/res/themes/" + key + suffix + ".png", "rb") as f:
                    self.assertEqual(f.read(4), b"\x89PNG")
        for raw in (None, "", "0", "bad", "-12", "1.5", "9" * 20):
            self.assertEqual(target_sats(raw), 0)
        self.assertEqual(target_sats(" 30000 "), 30000)

    def test_wallet_gestures(self):
        self.assertEqual(_wallet_swipe((100, 84), (40, 88), 320, 24), 1)
        self.assertEqual(_wallet_swipe((40, 84), (100, 88), 320, 24), -1)
        for start in ((20, 84), (90, 12), (315, 90), (145, 90), (90, 150)):
            self.assertEqual(_wallet_swipe(start, (150, 90), 320, 24), 0)

    def test_picker_swipe_and_lock(self):
        self.display.set_resolution(320, 240)
        DisplayMetrics.set_resolution(320, 240)
        app = self.wallet
        app.prefs.values.update(
            wallet_style="classic",
            nwc_url="demo",
            hero_name="Savings",
            wallet_type_2="onchain",
            hero_name_2="Savings",
        )
        app.show_wallet_screen()
        self.assertIsNone(app.dashboard.picker)
        app.prefs.values["onchain_xpub_2"] = "demo"
        app.show_wallet_screen()
        self.assertEqual(_wallet_names(app.prefs), ["1 · Savings", "2 · Savings"])
        view = app.dashboard
        called = []
        app._select_wallet = lambda slot: called.append(slot)
        app.balance_label_clicked_cb = lambda e: called.append("tap")
        view.picker.set_selected(1)
        view.picker.send_event(lv.EVENT.VALUE_CHANGED, None)
        self.assertEqual(called, [2])
        for end in ((70, 81), (120, 80)):
            view._point = lambda: (120, 80)
            view._press(None)
            view._point = lambda: end
            view._release(None)
            view._tap(None)
        self.assertEqual(called, [2, 2, "tap"])
        app.prefs.values["screen_lock"] = "on"
        view._choose(1)
        self.assertEqual(len(called), 3)
        app.show_wallet_screen()
        self.assertIsNone(app.dashboard.picker)

    def test_dashboard_after_launcher_restores_import_path(self):
        # The launcher removes both the entrypoint module and its temporary
        # assets path before the splash timer opens the dashboard.
        import sys
        path = sys.path[:]
        entry = sys.modules.pop("displaywallet", None)
        try:
            sys.path[:] = [p for p in path if not p.rstrip("/").endswith("/assets")]
            self.wallet.show_wallet_screen()
            self.assertEqual(self.wallet.dashboard.design, "classic")
            self.assertFalse("displaywallet" in sys.modules)
        finally:
            sys.path[:] = path
            if entry is not None:
                sys.modules["displaywallet"] = entry

    def test_multiple_lightning_wallets(self):
        app = self.wallet
        app.prefs.data = app.prefs.values
        app.prefs.values.update(wallet_style="classic", nwc_url="demo",
            wallet_type_2="nwc", nwc_url_2="second", wallet_type_3="lnbits",
            wallet_type_4="nwc", nwc_url_4="fourth", hero_name_4="Pocket money")
        app.show_wallet_screen()
        view = app.dashboard
        self.assertEqual(view.slots, [1, 2, 4])
        called = []
        app._select_wallet = lambda slot: called.append(slot)
        view.picker.set_selected(2)
        view.picker.send_event(lv.EVENT.VALUE_CHANGED, None)
        self.assertEqual(called, [4])
        self.assertEqual(_wallet_names(app.prefs, view.slots)[2], "Pocket money")

    def test_scrolled_details_and_lock(self):
        import transaction_details as details
        app = self.wallet
        payments = UniqueSortedList()
        for i in range(8):
            payments.add(Payment(1700000000-i, -21 if i else 1, "Pocket money\n" + "Long memo " * 18))
        self.assertEqual(details.timestamp(1700000000), "2023-11-14  22:13:20 UTC")
        self.assertEqual(details.timestamp(None), "Time unavailable")
        _activity_text(app, str(payments), payments)
        for size in ((320, 240), (240, 320), (800, 480), (1024, 600)):
            self.display.set_resolution(*size)
            DisplayMetrics.set_resolution(*size)
            for style in ("original", "mobile", "classic", "clock"):
                app.prefs.values["wallet_style"] = style
                app.show_wallet_screen()
                app.main_screen.update_layout()
                rect = lv.area_t()
                history = app.dashboard.history
                history.scroll_to_y(app.dashboard.row_h, False)
                app.main_screen.update_layout()
                history.get_coords(rect)
                item = details.payment_at(app, rect.y1+5)
                self.assertEqual(item, payments.get(1))
                details.show(app, item)
                app.main_screen.update_layout()
                self.assertTrue(app._details is not None)
                app._details.get_child(0).get_child(0).send_event(lv.EVENT.CLICKED, None)
                self.assertIsNone(app._details)
        app.prefs.values["screen_lock"] = "on"
        details.show(app, payments.get(0))
        self.assertIsNone(app._details)

    def test_different_designs_in_each_wallet(self):
        app = self.wallet
        app.prefs.values.update(wallet_style="classic", nwc_url="demo",
            wallet_type_2="nwc", nwc_url_2="second", wallet_style_2="tennis")
        for slot, design in (("1", "classic"), ("2", "tennis"), ("1", "classic")):
            app.prefs.values["active_wallet_slot"] = slot
            app.show_wallet_screen()
            self.assertEqual(design, app.dashboard.design)
