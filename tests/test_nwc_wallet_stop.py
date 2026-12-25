"""
A stopped NWCWallet must not report errors any more.

NostrManager is shared and keeps trying its relays after the wallet that
configured it is stopped. Its errors then ended up in the transactions list
of the wallet the user had switched to.

Usage (from the LightningPiggyApp repo root):
    Desktop: bash tests/unittest.sh tests/test_nwc_wallet_stop.py
"""

import sys
import unittest

# The MPOS nostr app's boot service can pre-load its own (older)
# nostr_service into sys.modules, shadowing Lightning Piggy's copy:
# purge so the imports below resolve to the app's own modules.
for _m in ("nostr_service", "nwc_wallet", "wallet"):
    if _m in sys.modules:
        del sys.modules[_m]

import nwc_wallet
from nostr_service import NostrManager
from nwc_wallet import NWCWallet

NWC_URL = (
    "nostr+walletconnect://" + ("ab" * 32)
    + "?relay=wss://relay.example.com&secret=" + ("cd" * 32)
)


class _OfflineManager(NostrManager):
    """The real callbacks, without a connection."""

    _instance = None

    def start(self):
        self.keep_running = True

    def configure_nwc(self, nwc_url):
        pass


class TestStoppedWallet(unittest.TestCase):
    def setUp(self):
        self.mgr = _OfflineManager()

        class _Manager:
            @staticmethod
            def get_instance():
                return self.mgr

        nwc_wallet.NostrManager = _Manager
        self.errors = []

    def tearDown(self):
        nwc_wallet.NostrManager = NostrManager

    def _relay_fails(self):
        if self.mgr._error_cb:
            self.mgr._error_cb("Could not connect to any Nostr relay.")

    def test_errors_reach_a_running_wallet_only(self):
        wallet = NWCWallet(NWC_URL)
        wallet.start(None, None, None, self.errors.append)
        self._relay_fails()
        self.assertEqual(len(self.errors), 1)
        wallet.stop()
        self._relay_fails()
        self.assertEqual(len(self.errors), 1)


if __name__ == "__main__":
    unittest.main()
