"""
Unit tests for amounts staying exact to the sat.

The ESP32's decimal numbers have about 7 digits. Dividing a balance by
100000000 for BTC, or a balance in millisats by 1000, therefore showed
large amounts a few sats off. These calculations are now done in integers.

The desktop build has decimal numbers with about 16 digits, so these tests
use amounts too long for those as well: dividing them fails here too.

Usage (from the LightningPiggyApp repo root):
    Desktop: bash tests/unittest.sh tests/test_exact_amounts.py
    Device:  bash tests/unittest.sh tests/test_exact_amounts.py --ondevice
"""

import asyncio
import json
import sys
import unittest

# The MPOS nostr app's boot service can pre-load its own (older)
# nostr_service into sys.modules, shadowing Lightning Piggy's copy:
# purge so the imports below resolve to the app's own modules.
for _m in ("nostr_service", "nwc_wallet", "lnbits_wallet", "wallet", "payment", "unique_sorted_list"):
    if _m in sys.modules:
        del sys.modules[_m]

from mpos import NumberFormat

import lnbits_wallet
from lnbits_wallet import LNBitsWallet
from nostr_service import NostrManager
from nwc_wallet import NWCWallet
from payment import format_sats_as, msat_to_sats

LONG_SATS = 1234567890123456789
LONG_MSAT = LONG_SATS * 1000

NWC_URL = (
    "nostr+walletconnect://" + ("ab" * 32)
    + "?relay=wss://relay.example.com&secret=" + ("cd" * 32)
)


class TestMsatToSats(unittest.TestCase):

    def test_whole_sats(self):
        for sats in (0, 1, 21, 16777217, 82023741, 2100000000000000, LONG_SATS):
            self.assertEqual(msat_to_sats(sats * 1000), sats)
            self.assertEqual(msat_to_sats(-sats * 1000), -sats)

    def test_rounds_like_round(self):
        for msat in range(-3500, 3501, 50):
            self.assertEqual(msat_to_sats(msat), round(msat / 1000))

    def test_long_amount_with_a_rest(self):
        self.assertEqual(msat_to_sats(LONG_MSAT + 499), LONG_SATS)
        self.assertEqual(msat_to_sats(LONG_MSAT + 501), LONG_SATS + 1)

    def test_decimal_number_from_json(self):
        self.assertEqual(msat_to_sats(21000.0), 21)


class TestFormatSatsAs(unittest.TestCase):

    def setUp(self):
        self._pref = NumberFormat.number_format_preference
        NumberFormat.number_format_preference = "comma_dot"

    def tearDown(self):
        NumberFormat.number_format_preference = self._pref

    def test_btc(self):
        for sats, text in ((0, "0"), (1, "0.00000001"), (82023741, "0.82023741"),
                           (100000000, "1"), (150000000, "1.5"),
                           (894946073, "8.94946073"), (2100000000000000, "21,000,000"),
                           (LONG_SATS, "12,345,678,901.23456789")):
            self.assertEqual(format_sats_as(sats, 8), text)

    def test_milli_btc(self):
        for sats, text in ((1, "0.00001"), (74628898, "746.28898"), (615820314, "6,158.20314"),
                           (LONG_SATS, "12,345,678,901,234.56789")):
            self.assertEqual(format_sats_as(sats, 5), text)

    def test_bits(self):
        for sats, text in ((1, "0.01"), (100, "1"), (110, "1.1"), (95149012, "951,490.12"),
                           (LONG_SATS, "12,345,678,901,234,567.89")):
            self.assertEqual(format_sats_as(sats, 2), text)

    def test_negative(self):
        self.assertEqual(format_sats_as(-150000001, 8), "-1.50000001")
        self.assertEqual(format_sats_as(-1, 8), "-0.00000001")

    def test_follows_the_number_format(self):
        NumberFormat.number_format_preference = "dot_comma"
        self.assertEqual(format_sats_as(615820314, 5), "6.158,20314")
        NumberFormat.number_format_preference = "none_comma"
        self.assertEqual(format_sats_as(615820314, 5), "6158,20314")

    def test_same_text_as_number_format_for_small_amounts(self):
        for sats in (0, 1, 9, 10, 99, 100, 101, 12345, 100000, 999990, 999999):
            for decimals in (2, 5, 8):
                self.assertEqual(
                    format_sats_as(sats, decimals),
                    NumberFormat.format_number(round(sats / 10 ** decimals, decimals), decimals))


class _Label:
    text = ""

    def set_text(self, text):
        self.text = text

    def align(self, *args):
        pass

    align_to = align


class _Prefs:
    def __init__(self, denom):
        self.denom = denom

    def get_string(self, key, default=None):
        return self.denom


class _Display:
    """The parts of DisplayWallet that display_balance uses."""
    _big_balance_fonts = []
    _other_wallet_key = None

    def __init__(self, denom):
        self.prefs = _Prefs(denom)
        self.balance_label = _Label()
        self.balance_unit_label = _Label()

    def _active_slot_and_suffix(self):
        return "1", ""


class TestBalanceOnScreen(unittest.TestCase):

    def setUp(self):
        self._pref = NumberFormat.number_format_preference
        NumberFormat.number_format_preference = "comma_dot"

    def tearDown(self):
        NumberFormat.number_format_preference = self._pref

    def _shown(self, denom, balance):
        from displaywallet import DisplayWallet
        d = _Display(denom)
        DisplayWallet.display_balance(d, balance)
        return d.balance_label.text + d.balance_unit_label.text

    def test_every_denomination(self):
        for denom, text in (("sats", "1,234,567,890,123,456,789 sats"),
                            ("\u20bf symbol", "\u20bf1,234,567,890,123,456,789"),
                            ("bits", "12,345,678,901,234,567.89 bits"),
                            ("ubtc", "12,345,678,901,234,567.89 micro-BTC"),
                            ("mbtc", "12,345,678,901,234.56789 milli-BTC"),
                            ("btc", "12,345,678,901.23456789 BTC")):
            self.assertEqual(self._shown(denom, LONG_SATS), text)

    def test_one_bit(self):
        self.assertEqual(self._shown("bits", 100), "1 bit")
        self.assertEqual(self._shown("bits", 101), "1.01 bits")


class _Event:
    kind = None


class _Downloads:
    """Answers every LNbits request with one balance."""

    @staticmethod
    async def download_url(url, **kwargs):
        return json.dumps({"name": "test", "balance": LONG_MSAT}).encode()


class TestWallets(unittest.TestCase):

    def test_nwc_balance(self):
        mgr = NostrManager()
        got = []
        mgr._nwc_balance_cb = got.append
        for msat in (LONG_MSAT, 1500, 2500, 2501, 0):
            mgr._nwc_decrypt = lambda event, m=msat: json.dumps({"result": {"balance": m}})
            mgr._process_nwc_event(_Event())
        self.assertEqual(got, [LONG_SATS, 2, 2, 3, 0])

    def test_nwc_payments(self):
        w = NWCWallet(NWC_URL)
        lists = []
        w.handle_new_payments = lists.append
        w._mgr_payments_cb([
            {"amount": LONG_MSAT, "created_at": 100, "type": "incoming", "description": "in"},
            {"amount": LONG_MSAT, "created_at": 200, "type": "outgoing", "description": "out"},
        ])
        self.assertEqual(sorted(p.amount_sats for p in lists[0]), [-LONG_SATS, LONG_SATS])

    def test_lnbits_balance(self):
        w = LNBitsWallet("https://lnbits.example.com", "key")
        w.keep_running = True
        got = []
        w.handle_new_balance = lambda balance, fetchPaymentsIfChanged=True: got.append(balance)
        real = lnbits_wallet.DownloadManager
        lnbits_wallet.DownloadManager = _Downloads
        try:
            asyncio.run(w.fetch_balance())
        finally:
            lnbits_wallet.DownloadManager = real
        self.assertEqual(got, [LONG_SATS])

    def test_lnbits_payment(self):
        w = LNBitsWallet("https://lnbits.example.com", "key")
        for sats in (LONG_SATS, -LONG_SATS):
            p = w.parseLNBitsPayment({"amount": sats * 1000, "memo": "", "time": 100})
            self.assertEqual(p.amount_sats, sats)


if __name__ == "__main__":
    unittest.main()
