"""
The Settings and Customise screens' rows show the current choice after a
change.

MicroPythonOS rebuilds a settings screen's rows each time the screen comes
back to the front, and a row that opens its own picker (or toggles in place)
shows its setting's "placeholder". These tests open the real screens, change
a choice the way a tap does, come back, and read the row the user sees.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_settings_rows_graphical.py
"""

import sys
import unittest

for _m in ("displaywallet",):
    sys.modules.pop(_m, None)
from displaywallet import (
    CustomiseSettingsActivity,
    DenominationSettingsActivity,
    DisplayWallet,
    MainSettingsActivity,
    WalletSettingsActivity,
    PaymentSoundSettingsActivity,
    PAYMENT_SOUND_OPTIONS,
    _apply_displaywallet_theme,
    _customise_row_label,
)
from mpos import Intent, SharedPreferences
from mpos.activity_navigator import ActivityNavigator
from mpos.ui import back_screen, view
from mpos.ui.testing import get_setting_value_text, wait_for_render

import lvgl as lv

PREFS_NAME = "com.lightningpiggy.displaywallet.test_settings_rows"

LOCK_ON = "On - tapping disabled"
LOCK_OFF = "Off - tapping changes display"

COMBINED_ON = "On - Lightning + On-chain in both wallets"
COMBINED_OFF = "Off - each wallet shows its own balance"


def _render():
    # A screen slides in or out over 500 ms; each render iteration advances
    # LVGL's clock by 16 ms.
    wait_for_render(iterations=50)


def _sound_index(value):
    return [v for _, v in PAYMENT_SOUND_OPTIONS].index(value)


class TestCustomiseRows(unittest.TestCase):

    def setUp(self):
        self.prefs = SharedPreferences(PREFS_NAME)
        self._depth = len(view.screen_stack)

    def tearDown(self):
        while len(view.screen_stack) > self._depth:
            back_screen()
            _render()
        editor = self.prefs.edit()
        editor.remove_all()
        editor.commit()
        # The Theme row switches the app's theme; go back to the OS theme.
        _apply_displaywallet_theme(self.prefs)

    def _put(self, **values):
        editor = self.prefs.edit()
        for key, value in values.items():
            editor.put_string(key, value)
        editor.commit()

    def _open_customise(self):
        intent = Intent(activity_class=CustomiseSettingsActivity)
        intent.putExtra("prefs", self.prefs)
        intent.putExtra("setting", {"_callbacks": {}})
        ActivityNavigator.startActivity(intent)
        _render()
        self.customise = self._top()
        self.assertTrue(isinstance(self.customise, CustomiseSettingsActivity))

    def _top(self):
        return view.screen_stack[-1][0]

    def _setting(self, key):
        for setting in self.customise.settings:
            if setting.get("key") == key:
                return setting
        raise AssertionError("no setting " + key)

    def _open_picker(self, key, activity_class):
        self.customise.startSettingActivity(self._setting(key))
        _render()
        picker = self._top()
        self.assertTrue(isinstance(picker, activity_class))
        return picker

    def _row(self, title):
        return get_setting_value_text(lv.screen_active(), title)

    def _pick_sound(self, value):
        picker = self._open_picker("payment_sound", PaymentSoundSettingsActivity)
        picker._choose(_sound_index(value))
        picker.finish()
        _render()

    def test_rows_show_the_saved_choices(self):
        self._put(payment_sound="squeal", balance_denomination="btc", theme_override="dark")
        self._open_customise()
        self.assertEqual(self._row("Payment Sound"), "Pig Squeal")
        self.assertEqual(self._row("Balance Denomination"), "btc")
        self.assertEqual(self._row("Appearance"), "Dark")

    def test_payment_sound_row_after_a_pick(self):
        self._open_customise()
        self.assertEqual(self._row("Payment Sound"), "Off")
        self._pick_sound("hungry")
        self.assertTrue(self._top() is self.customise)
        self.assertEqual(self._row("Payment Sound"), "Hungry Pig")
        self._pick_sound("random")
        self.assertEqual(self._row("Payment Sound"), "Random")

    def test_denomination_row_after_a_save(self):
        self._open_customise()
        self.assertEqual(self._row("Balance Denomination"), "sats")
        picker = self._open_picker("balance_denomination", DenominationSettingsActivity)
        picker._radio_clicked([v for _, v in picker.DENOMINATIONS].index("bits"))
        picker._save()
        _render()
        self.assertEqual(self._row("Balance Denomination"), "bits")

    def test_second_wallet_denomination_row_after_a_save(self):
        self._put(active_wallet_slot="2", balance_denomination="btc")
        self._open_customise()
        self.assertEqual(self._row("Balance Denomination"), "sats")
        picker = self._open_picker("balance_denomination_2", DenominationSettingsActivity)
        picker._radio_clicked([v for _, v in picker.DENOMINATIONS].index("mbtc"))
        picker._save()
        _render()
        self.assertEqual(self._row("Balance Denomination"), "mbtc")
        self.assertEqual(self.prefs.get_string("balance_denomination"), "btc")

    def test_denomination_cancel_keeps_the_row(self):
        self._put(balance_denomination="bits")
        self._open_customise()
        picker = self._open_picker("balance_denomination", DenominationSettingsActivity)
        picker._radio_clicked([v for _, v in picker.DENOMINATIONS].index("btc"))
        picker.finish()
        _render()
        self.assertEqual(self._row("Balance Denomination"), "bits")

    def test_theme_row_after_another_picker(self):
        # The Theme row flips in place. Coming back from another picker
        # rebuilds every row, and Theme must keep the new value.
        self._put(theme_override="dark")
        self._open_customise()
        self.customise.startSettingActivity(self._setting("theme_override"))
        _render()
        self.assertEqual(self._row("Appearance"), "Light")
        self._pick_sound("oink")
        self.assertEqual(self._row("Appearance"), "Light")
        self.assertEqual(self._row("Payment Sound"), "Pig Oink")

    def test_theme_row_follows_the_os_without_an_override(self):
        # No app override: the row keeps the OS theme it was opened with.
        self._open_customise()
        shown = self._row("Appearance")
        self._pick_sound("oink")
        self.assertEqual(self._row("Appearance"), shown)


class TestMainSettingsRows(unittest.TestCase):

    def setUp(self):
        self.prefs = SharedPreferences(PREFS_NAME)
        self._depth = len(view.screen_stack)

    def tearDown(self):
        while len(view.screen_stack) > self._depth:
            back_screen()
            _render()
        editor = self.prefs.edit()
        editor.remove_all()
        editor.commit()

    def _open_settings(self):
        # The gear button's own code builds the rows.
        wallet = DisplayWallet()
        wallet.prefs = self.prefs
        wallet.settings_button_tap(None)
        _render()
        self.main = view.screen_stack[-1][0]
        self.assertTrue(isinstance(self.main, MainSettingsActivity))

    def _setting(self, key):
        for setting in self.main.settings:
            if setting.get("key") == key:
                return setting
        raise AssertionError("no setting " + key)

    def _row(self, title):
        return get_setting_value_text(lv.screen_active(), title)

    def _visit_customise(self):
        self.main.startSettingActivity(self._setting("customise"))
        _render()
        self.assertTrue(isinstance(view.screen_stack[-1][0], CustomiseSettingsActivity))
        view.screen_stack[-1][0].finish()
        _render()
        self.assertTrue(view.screen_stack[-1][0] is self.main)

    def test_screen_lock_row_after_another_screen(self):
        self._open_settings()
        self.assertEqual(self._row("Screen Lock"), LOCK_OFF)
        self.main.startSettingActivity(self._setting("screen_lock"))
        self.assertEqual(self._row("Screen Lock"), LOCK_ON)
        self._visit_customise()
        self.assertEqual(self._row("Screen Lock"), LOCK_ON)
        self.main.startSettingActivity(self._setting("screen_lock"))
        self._visit_customise()
        self.assertEqual(self._row("Screen Lock"), LOCK_OFF)

    def _visit_wallet(self, title, change=None):
        # Changes are written to the prefs while the wallet screen is open,
        # as its own setting screens do on Save.
        row = [s for s in self.main.settings if s.get("title") == title][0]
        self.main.startSettingActivity(row)
        _render()
        self.assertTrue(isinstance(view.screen_stack[-1][0], WalletSettingsActivity))
        if change:
            editor = self.prefs.edit()
            for key, value in change.items():
                editor.put_string(key, value)
            editor.commit()
        view.screen_stack[-1][0].finish()
        _render()
        self.assertTrue(view.screen_stack[-1][0] is self.main)

    def test_wallet_row_after_setting_up_the_wallet(self):
        self._open_settings()
        self.assertEqual(self._row("Wallet"), "not configured")
        self._visit_wallet("Wallet", {"wallet_type": "nwc", "nwc_url": "nostr+walletconnect://test"})
        self.assertEqual(self._row("Wallet"), "Lightning")

    def test_design_and_goal_are_wallet_specific(self):
        self._put_wallets()
        editor = self.prefs.edit()
        editor.put_string("wallet_style_2", "classic")
        editor.put_string("savings_target_2", "30000")
        editor.commit()
        self._open_settings()
        self.main.startSettingActivity(self._setting("wallet_type"))
        _render()
        page = view.screen_stack[-1][0]
        rows = {r["title"]: r for r in page.settings}
        self.assertEqual(rows["Design"]["key"], "wallet_style_2")
        self.assertEqual(rows["Savings target (sats)"]["key"], "savings_target_2")
        self.assertEqual(rows["Wallet name"]["key"], "hero_name_2")
        self.assertIsNone(self.prefs.get_string("wallet_style"))

    def test_wallet_row_for_the_second_wallet(self):
        self._put_wallets()
        self._open_settings()
        self.assertEqual(self._row("Wallet"), "On-chain")
        self._visit_customise()
        self.assertEqual(self._row("Wallet"), "On-chain")

    def test_add_wallet_row_keeps_its_text(self):
        editor = self.prefs.edit()
        editor.put_string("wallet_type", "nwc")
        editor.put_string("nwc_url", "nostr+walletconnect://test")
        editor.commit()
        self._open_settings()
        hint = self._row("Add wallet")
        self._visit_wallet("Add wallet")
        self.assertIsNone(self.prefs.get_string("wallet_type_2"))
        self.assertEqual(self._row("Add wallet"), hint)
        self.assertEqual(self._row("Wallet"), "Lightning")

    def _put_wallets(self):
        editor = self.prefs.edit()
        editor.put_string("wallet_type", "nwc")
        editor.put_string("nwc_url", "nostr+walletconnect://test")
        editor.put_string("wallet_type_2", "onchain")
        editor.put_string("onchain_xpub_2", "bc1qtest")
        editor.put_string("active_wallet_slot", "2")
        editor.commit()

    def test_combined_balance_row(self):
        self._put_wallets()
        self._open_settings()
        self.assertEqual(self._row("Combined Balance"), COMBINED_OFF)
        self.main.startSettingActivity(self._setting("combined_balance"))
        self.assertEqual(self.prefs.get_string("combined_balance"), "on")
        self.assertEqual(self._row("Combined Balance"), COMBINED_ON)
        self._visit_customise()
        self.assertEqual(self._row("Combined Balance"), COMBINED_ON)
        self.main.startSettingActivity(self._setting("combined_balance"))
        self.assertEqual(self.prefs.get_string("combined_balance"), "off")
        self.assertEqual(self._row("Combined Balance"), COMBINED_OFF)

    def _titles(self):
        return [s["title"] for s in self.main.settings]

    def test_order_with_two_wallets(self):
        self._put_wallets()
        self._open_settings()
        self.assertEqual(self._titles(), [
            "Wallet", "Customise", "Combined Balance", "Switch to Lightning", "Screen Lock", "Add wallet"])

    def test_order_before_first_wallet(self):
        self._open_settings()
        self.assertEqual(self._titles(), [
            "Wallet", "Customise", "Screen Lock"])

    def test_add_two_more_lightning_wallets(self):
        self._open_settings()
        self._visit_wallet("Wallet", {"wallet_type": "nwc", "nwc_url": "first"})
        self._visit_wallet("Add wallet", {"wallet_type_2": "nwc", "nwc_url_2": "second"})
        self._visit_wallet("Add wallet", {"wallet_type_3": "nwc", "nwc_url_3": "third"})
        self.assertEqual(self.prefs.get_string("nwc_url"), "first")
        self.assertEqual(self.prefs.get_string("nwc_url_2"), "second")
        self.assertEqual(self.prefs.get_string("nwc_url_3"), "third")
        self.assertEqual(self._setting("wallet_type_4")["_slot"], 4)
        self.assertFalse("Combined Balance" in self._titles())

    def test_combined_balance_row_needs_two_wallets(self):
        editor = self.prefs.edit()
        editor.put_string("wallet_type", "nwc")
        editor.put_string("nwc_url", "nostr+walletconnect://test")
        # Seeded when the on-chain wallet's screen is opened, without an xpub.
        editor.put_string("wallet_type_2", "onchain")
        editor.commit()
        self._open_settings()
        self.assertFalse("combined_balance" in [s.get("key") for s in self.main.settings])

    def test_screen_lock_row_shows_the_saved_value(self):
        editor = self.prefs.edit()
        editor.put_string("screen_lock", "on")
        editor.commit()
        self._open_settings()
        self.assertEqual(self._row("Screen Lock"), LOCK_ON)


class TestRowLabel(unittest.TestCase):

    def setUp(self):
        self.prefs = SharedPreferences(PREFS_NAME)

    def tearDown(self):
        editor = self.prefs.edit()
        editor.remove_all()
        editor.commit()

    def test_unknown_sound_reads_off(self):
        editor = self.prefs.edit()
        editor.put_string("payment_sound", "moo")
        editor.commit()
        self.assertEqual(_customise_row_label(self.prefs, {"key": "payment_sound"}), "Off")

    def test_theme_without_an_override_keeps_the_placeholder(self):
        self.assertIsNone(_customise_row_label(self.prefs, {"key": "theme_override"}))

    def test_other_rows_keep_their_placeholder(self):
        for key in ("hero_image", "hero_name", "payments_to_show", "payment_animation", None):
            self.assertIsNone(_customise_row_label(self.prefs, {"key": key}))


if __name__ == "__main__":
    unittest.main()
