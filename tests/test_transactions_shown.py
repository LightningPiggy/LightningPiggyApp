"""
Unit tests for the Transactions Shown limit (1..42, default 21).

DisplayWallet._payments_to_show reads the active slot's `payments_to_show`
pref and clamps it; _on_payments_to_show_changed clamps a newly saved
value, writes the clamped form back and hands it to the running wallet,
asking it to fetch the longer list when the limit went up.
Both are called unbound against a stub with a fake SharedPreferences.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_transactions_shown.py
"""

import sys
import unittest

for _m in ("displaywallet", "unique_sorted_list"):
    sys.modules.pop(_m, None)
from displaywallet import DisplayWallet
from unique_sorted_list import UniqueSortedList


class _Editor:
    def __init__(self, data):
        self._data = data

    def put_string(self, key, value):
        self._data[key] = value
        return self

    def commit(self):
        pass


class _Prefs:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get_string(self, key, default=None):
        return self.data.get(key, default)

    def edit(self):
        return _Editor(self.data)


class _Wallet:
    PAYMENTS_TO_SHOW = 21
    payment_list = None
    payments_refetch_wanted = False


class _Stub:
    PAYMENTS_TO_SHOW_MIN = DisplayWallet.PAYMENTS_TO_SHOW_MIN
    PAYMENTS_TO_SHOW_MAX = DisplayWallet.PAYMENTS_TO_SHOW_MAX
    PAYMENTS_TO_SHOW_DEFAULT = DisplayWallet.PAYMENTS_TO_SHOW_DEFAULT

    def __init__(self, stored=None, slot="1"):
        data = {"active_wallet_slot": slot}
        if stored is not None:
            data["payments_to_show" + ("" if slot == "1" else "_" + slot)] = stored
        self.prefs = _Prefs(data)
        self.wallet = _Wallet()
        self._slot = slot

    def _active_slot_and_suffix(self):
        return self._slot, "" if self._slot == "1" else "_" + self._slot


def _shown(stored, slot="1"):
    return DisplayWallet._payments_to_show(_Stub(stored, slot))


class TestLimits(unittest.TestCase):
    def test_range_and_default(self):
        self.assertEqual(DisplayWallet.PAYMENTS_TO_SHOW_MIN, 1)
        self.assertEqual(DisplayWallet.PAYMENTS_TO_SHOW_MAX, 42)
        self.assertEqual(DisplayWallet.PAYMENTS_TO_SHOW_DEFAULT, 21)

    def test_max_fits_in_the_retained_list(self):
        # The in-memory list keeps MAX_ITEMS; 42 must fit inside it.
        self.assertTrue(DisplayWallet.PAYMENTS_TO_SHOW_MAX < UniqueSortedList.MAX_ITEMS)


class TestPaymentsToShow(unittest.TestCase):
    def test_values_up_to_42_are_kept(self):
        for n in (1, 21, 22, 41, 42):
            self.assertEqual(_shown(str(n)), n)

    def test_above_42_clamps_to_42(self):
        self.assertEqual(_shown("43"), 42)
        self.assertEqual(_shown("100"), 42)

    def test_below_1_clamps_to_1(self):
        self.assertEqual(_shown("0"), 1)
        self.assertEqual(_shown("-5"), 1)

    def test_unset_or_garbage_uses_the_default(self):
        self.assertEqual(_shown(None), 21)
        self.assertEqual(_shown(""), 21)
        self.assertEqual(_shown("lots"), 21)

    def test_slot_2_has_its_own_value(self):
        self.assertEqual(_shown("42", slot="2"), 42)


class TestOnPaymentsToShowChanged(unittest.TestCase):
    def test_42_reaches_the_wallet(self):
        stub = _Stub("42")
        DisplayWallet._on_payments_to_show_changed(stub, "42")
        self.assertEqual(stub.wallet.PAYMENTS_TO_SHOW, 42)
        self.assertEqual(stub.prefs.data["payments_to_show"], "42")

    def test_too_big_is_stored_clamped(self):
        stub = _Stub("100")
        DisplayWallet._on_payments_to_show_changed(stub, "100")
        self.assertEqual(stub.wallet.PAYMENTS_TO_SHOW, 42)
        self.assertEqual(stub.prefs.data["payments_to_show"], "42")

    def test_raising_asks_the_wallet_for_a_longer_list(self):
        stub = _Stub("42")
        stub.wallet.PAYMENTS_TO_SHOW = 21
        DisplayWallet._on_payments_to_show_changed(stub, "42")
        self.assertTrue(stub.wallet.payments_refetch_wanted)

    def test_lowering_or_keeping_needs_no_refetch(self):
        for stored in ("10", "21"):
            stub = _Stub(stored)
            stub.wallet.PAYMENTS_TO_SHOW = 21
            DisplayWallet._on_payments_to_show_changed(stub, stored)
            self.assertFalse(stub.wallet.payments_refetch_wanted)


if __name__ == "__main__":
    unittest.main()
