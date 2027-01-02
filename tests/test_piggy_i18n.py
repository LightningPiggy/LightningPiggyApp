"""Desktop MicroPython tests for wallet language selection and display data."""
import time
import unittest

import piggy_i18n as i18n
from onchain_wallet import OnchainWallet
from payment import Payment
from piggy_scan_checks import check_lnbits_readkey, describe


class Prefs:
    def __init__(self, value):
        self.value = value

    def get_string(self, key, default=None):
        return self.value if key == i18n.PREFERENCE else default


class TestWalletLanguage(unittest.TestCase):
    def setUp(self):
        self.languages = i18n.LANGUAGES
        self.system = i18n._system_language
        self.read = i18n._read_catalogue
        self.path = i18n._CATALOGUE_DIR
        self.symbol = Payment.use_symbol
        Payment.use_symbol = False
        i18n.LANGUAGES = self.languages + (("Test", "test"),)
        i18n._system_language = lambda: "test"
        i18n._read_catalogue = lambda code: {
            "Wallet": "Mon portefeuille",
            "{} received!": "Received {}",
            "confirmed": "confirmed (test)",
            "an LNbits read key": "read key",
            "This doesn't look like %s. %s": "Check %s. %s",
            "No answer within {} seconds": "Timeout {}",
            "empty": "",
            "wrong type": 1,
        } if code == "test" else {}

    def tearDown(self):
        i18n.LANGUAGES = self.languages
        i18n._system_language = self.system
        i18n._read_catalogue = self.read
        i18n._CATALOGUE_DIR = self.path
        i18n.configure(Prefs("en"))
        Payment.use_symbol = self.symbol

    def test_follow_system_override_and_reset(self):
        self.assertEqual(i18n.configure(Prefs("system")), "test")
        self.assertEqual(i18n.tr("Wallet"), "Mon portefeuille")
        self.assertEqual(i18n.configure(Prefs("en")), "en")
        self.assertEqual(i18n.tr("Wallet"), "Wallet")
        self.assertEqual(i18n.configure(Prefs("system")), "test")
        i18n._system_language = lambda: "unsupported"
        self.assertEqual(i18n.configure(Prefs("system")), "en")
        self.assertEqual(i18n.configure(Prefs("../unknown")), "en")

    def test_missing_catalogue_or_message_uses_english(self):
        i18n.configure(Prefs("test"))
        for key in ("missing", "empty", "wrong type"):
            self.assertEqual(i18n.tr(key), key)
        i18n.configure(Prefs("en"))
        i18n._read_catalogue = self.read
        i18n._CATALOGUE_DIR = "nonexistent/"
        self.assertEqual(i18n.configure(Prefs("test")), "en")
        self.assertEqual(i18n.tr("Wallet"), "Wallet")

    def test_translates_generated_captions_only(self):
        i18n.configure(Prefs("test"))
        self.assertEqual(str(Payment(1, 21, "")), "Received 21 sats")
        self.assertEqual(str(Payment(1, 21, "Wallet")), "21 sats: Wallet")
        self.assertEqual(str(Payment(1, 21, "Feb 1 confirmed")), "21 sats: Feb 1 confirmed")
        generated = Payment(1, 21, "Feb 1 confirmed", generated=True)
        self.assertEqual(str(generated), "21 sats: Feb 1 confirmed (test)")
        self.assertEqual(generated.comment, "Feb 1 confirmed")
        Payment.use_symbol = True
        self.assertEqual(str(Payment(1, 21, "")), "Received ₿21")

    def test_generated_dates_use_the_month_names_of_the_language(self):
        i18n._read_catalogue = self.read
        captions = (
            ("en", "Dec 31 confirmed", "Aug 1 self-transfer", "pending"),
            ("fr", "31 déc. confirmé", "1 août transfert interne", "en attente"),
            ("es", "31 dic confirmada", "1 ago transferencia interna", "pendiente"),
        )
        for code, dated, transfer, undated in captions:
            self.assertEqual(i18n.configure(Prefs(code)), code)
            for comment, shown in (
                ("Dec 31 confirmed", dated),
                ("Aug 1 self-transfer", transfer),
                ("pending", undated),
            ):
                payment = Payment(1, 21, comment, generated=True)
                self.assertEqual(str(payment), "21 sats: " + shown)
                self.assertEqual(payment.comment, comment)

    def test_every_month_is_translated(self):
        i18n._read_catalogue = self.read
        wallet = OnchainWallet("zpub1234example")
        for _, code in self.languages:
            if code == "en":
                continue
            self.assertEqual(i18n.configure(Prefs(code)), code)
            shown = set()
            for month in range(1, 13):
                date = wallet._format_date(time.mktime((2026, month, 15, 12, 0, 0, 0, 0)))
                text = str(Payment(1, 21, date + " confirmed", generated=True))
                self.assertFalse(date in text)
                self.assertIn("15", text)
                shown.add(text)
            self.assertEqual(len(shown), 12)

    def test_scan_checks_and_error_diagnostics_keep_stable_values(self):
        i18n.configure(Prefs("test"))
        self.assertIs(check_lnbits_readkey("a" * 32), True)
        self.assertIn("Check read key.", check_lnbits_readkey("wrong"))
        self.assertEqual(describe("a" * 32), "an LNbits key")
        error = i18n.WalletError("No answer within {} seconds", 15)
        self.assertEqual(str(error), "No answer within 15 seconds")
        self.assertEqual(error.display_text(), "Timeout 15")

    def test_all_shipped_catalogues_readable_by_micropython(self):
        for label, code in self.languages:
            if code != "en":
                catalogue = self.read(code)
                self.assertTrue(catalogue.get("Language"))
                self.assertTrue(catalogue.get("Wallet"))
                self.assertTrue(catalogue.get("System default"))
