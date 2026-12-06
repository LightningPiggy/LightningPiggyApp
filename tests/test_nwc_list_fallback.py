"""
Unit tests for NWCWallet's fallback to a shorter transactions list.

Some NWC wallet services never answer list_transactions for a long list
(LNbits' NWC provider sent neither a reply nor an error when asked for 30
or more) while they keep answering get_balance. NWCWallet counts balance
replies that arrive without a list reply in between, and at the third one
asks NostrManager for NWC_LIST_FALLBACK (21) transactions instead, then
fetches that shorter list straight away.

TaskManager is swapped for a recorder that closes coroutines unrun, and
the wallet gets slot_key=None so wallet_cache writes are no-ops.

Usage (from the LightningPiggyApp repo root):
    Desktop: bash tests/unittest.sh tests/test_nwc_list_fallback.py
"""

import sys
import unittest

# The MPOS nostr app's boot service can pre-load its own (older)
# nostr_service into sys.modules, shadowing Lightning Piggy's copy:
# purge so the imports below resolve to the app's own modules.
for _m in ("nostr_service", "nwc_wallet", "wallet", "payment", "unique_sorted_list"):
    if _m in sys.modules:
        del sys.modules[_m]

import wallet
import nwc_wallet
from nwc_wallet import NWCWallet
from nostr_service import NostrManager

NWC_URL = (
    "nostr+walletconnect://" + ("ab" * 32)
    + "?relay=wss://relay.example.com&secret=" + ("cd" * 32)
)

TX = {"amount": 21000, "created_at": 100, "type": "incoming", "description": "tip"}


class _FakeTask:
    def done(self):
        return False


class _RecordingTaskManager:
    """Counts create_task calls and closes the coroutine unrun."""

    def __init__(self):
        self.created = 0

    def create_task(self, coro):
        self.created += 1
        try:
            coro.close()
        except Exception:
            pass
        return _FakeTask()


class _ManagerWithoutListLimit:
    """Stands in for an older NostrManager copy without set_nwc_list_limit."""

    _instance = None

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance


class TestNWCListFallback(unittest.TestCase):

    def setUp(self):
        self._orig_tm = wallet.TaskManager
        self.tm = _RecordingTaskManager()
        wallet.TaskManager = self.tm
        self.mgr = NostrManager.get_instance()
        self._orig_limit = self.mgr._nwc_list_limit

    def tearDown(self):
        wallet.TaskManager = self._orig_tm
        nwc_wallet.NostrManager = NostrManager
        self.mgr._nwc_list_limit = self._orig_limit

    def _wallet(self, limit):
        w = NWCWallet(NWC_URL)
        w.slot_key = None
        w.PAYMENTS_TO_SHOW = limit
        return w

    def test_two_balance_replies_without_a_list_keep_the_long_list(self):
        w = self._wallet(42)
        w._mgr_balance_cb(1000)
        w._mgr_balance_cb(1000)
        self.assertEqual(self.mgr._nwc_list_limit, 42)
        self.assertFalse(w._list_fallback_active)

    def test_third_balance_reply_without_a_list_falls_back_and_refetches(self):
        w = self._wallet(42)
        w._mgr_balance_cb(1000)  # first balance: fetches the list
        w._mgr_balance_cb(1000)
        self.assertEqual(self.tm.created, 1)
        w._mgr_balance_cb(1000)
        self.assertEqual(self.mgr._nwc_list_limit, 21)
        self.assertTrue(w._list_fallback_active)
        # The shorter list is fetched now, not at the next poll.
        self.assertEqual(self.tm.created, 2)
        self.assertFalse(w.payments_refetch_wanted)
        # The user's setting itself is unchanged.
        self.assertEqual(w.PAYMENTS_TO_SHOW, 42)

    def test_a_list_reply_resets_the_count(self):
        w = self._wallet(42)
        w._mgr_balance_cb(1000)
        w._mgr_balance_cb(1000)
        w._mgr_payments_cb([TX])
        w._mgr_balance_cb(1000)
        w._mgr_balance_cb(1000)
        self.assertEqual(self.mgr._nwc_list_limit, 42)
        self.assertFalse(w._list_fallback_active)

    def test_an_empty_list_reply_counts_as_an_answer(self):
        w = self._wallet(42)
        w._mgr_balance_cb(1000)
        w._mgr_balance_cb(1000)
        w._mgr_payments_cb([])
        w._mgr_balance_cb(1000)
        self.assertEqual(self.mgr._nwc_list_limit, 42)

    def test_default_length_or_less_never_falls_back(self):
        for limit in (21, 10):
            w = self._wallet(limit)
            for _ in range(6):
                w._mgr_balance_cb(1000)
            self.assertEqual(self.mgr._nwc_list_limit, limit)
            self.assertFalse(w._list_fallback_active)

    def test_falls_back_only_once(self):
        w = self._wallet(42)
        for _ in range(3):
            w._mgr_balance_cb(1000)
        created = self.tm.created
        for _ in range(6):
            w._mgr_balance_cb(1000)
        self.assertEqual(self.mgr._nwc_list_limit, 21)
        self.assertEqual(self.tm.created, created)

    def test_saving_the_setting_again_gives_the_long_list_a_fresh_try(self):
        w = self._wallet(42)
        for _ in range(3):
            w._mgr_balance_cb(1000)
        self.assertEqual(self.mgr._nwc_list_limit, 21)
        w.PAYMENTS_TO_SHOW = 42
        self.assertEqual(self.mgr._nwc_list_limit, 42)
        self.assertFalse(w._list_fallback_active)
        self.assertEqual(w._balance_replies_without_list, 0)

    def test_older_manager_without_list_limit_does_not_crash(self):
        nwc_wallet.NostrManager = _ManagerWithoutListLimit
        w = self._wallet(42)
        for _ in range(4):
            w._mgr_balance_cb(1000)
        self.assertTrue(w._list_fallback_active)
        # Nothing to refetch: that manager's limit never left its default.
        self.assertFalse(w.payments_refetch_wanted)


if __name__ == "__main__":
    unittest.main()
