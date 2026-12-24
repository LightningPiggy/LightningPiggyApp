"""
Tests for Combined Balance: with it on, both wallets show the Lightning and
on-chain balances added together.

DisplayWallet's own code runs, with real balance labels, recording wallets
instead of LNBitsWallet, NWCWallet and OnchainWallet, and an in-memory cache.
The balance-only requests of the real wallet classes are tested at the end,
with a fake DownloadManager.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_combined_balance_graphical.py
"""

import asyncio
import json
import sys
import time
import unittest

for _m in ("displaywallet", "nostr_service", "nwc_wallet", "wallet", "payment",
           "unique_sorted_list", "onchain_wallet", "lnbits_wallet", "wallet_cache"):
    sys.modules.pop(_m, None)
import displaywallet
import lnbits_wallet
import nwc_wallet
import onchain_wallet
from displaywallet import DisplayWallet, MainSettingsActivity
from mpos import NumberFormat

import lvgl as lv

LIGHTNING = 1234
ONCHAIN = 500000
UNKNOWN = " + " + lv.SYMBOL.REFRESH

# Every start and stop of a recording wallet, oldest first.
LOG = []
# slot_key -> (balance, last_updated)
CACHE = {}


def _n(sats):
    return NumberFormat.format_number(sats)


class _RecordingWallet:
    balance_only = False
    last_known_balance = None
    static_receive_code = None
    payment_list = None
    running = False
    fail = False
    refreshes = 0

    def request_refresh(self):
        self.refreshes += 1

    def __init__(self, *args, **kwargs):
        if self.fail:
            raise ValueError("bad credentials")

    def start(self, balance_cb, payments_cb, static_cb=None, error_cb=None):
        self.balance_cb = balance_cb
        self.error_cb = error_cb
        self.running = True
        LOG.append(("start", self.name, self.balance_only))

    def stop(self):
        self.running = False
        LOG.append(("stop", self.name, self.balance_only))

    def is_running(self):
        return self.running

    def report(self, balance):
        """What Wallet.handle_new_balance does with a fetched balance."""
        first = self.last_known_balance is None
        added = 0 if first else balance - self.last_known_balance
        changed = first or added != 0
        self.last_known_balance = balance
        CACHE[self.slot_key] = (balance, int(time.time()))
        if changed:
            self.balance_cb(added)
        self.poll_success_cb()


class _LNBits(_RecordingWallet):
    name = "lnbits"


class _NWC(_RecordingWallet):
    name = "nwc"


class _Onchain(_RecordingWallet):
    name = "onchain"


def _load_slot(slot_key, creds_fp, qr_fp):
    balance, last_updated = CACHE.get(slot_key, (None, None))
    return {"balance": balance, "payments": None,
            "static_receive_code": None, "last_updated": last_updated}


class _Editor:
    def __init__(self, data):
        self._data = data

    def put_string(self, key, value):
        self._data[key] = value

    def commit(self):
        pass


class _Prefs:
    def __init__(self, data):
        self.data = data

    def get_string(self, key, default=None):
        return self.data.get(key, default)

    def edit(self):
        return _Editor(self.data)


class _QRWidget:
    def add_flag(self, flag):
        pass

    def remove_flag(self, flag):
        pass


class _FullscreenQR:
    def has_foreground(self):
        return False


class _Label:
    def __init__(self):
        self.text = ""

    def set_text(self, text):
        self.text = text


class _Display(DisplayWallet):
    """A DisplayWallet with only the parts of the main screen that the
    balance needs."""

    def __init__(self, screen, **prefs):
        super().__init__()
        data = {
            "wallet_type": "nwc", "nwc_url": "nostr+walletconnect://test",
            "wallet_type_2": "onchain", "onchain_xpub_2": "zpubtest",
        }
        data.update(prefs)
        self.prefs = _Prefs(data)
        self.balance_label = lv.label(screen)
        self.balance_unit_label = lv.label(screen)
        self.payments_label = _Label()
        self.receive_qr = _QRWidget()
        self.fullscreenqr = _FullscreenQR()
        self.celebrations = 0
        self.online = True

    def show_wallet_screen(self):
        pass

    def redraw_static_receive_code_cb(self):
        pass

    def _update_hero_image(self):
        pass

    def _update_hero_name(self):
        pass

    def _celebrate_payment(self):
        self.celebrations += 1

    def _set_stale_indicator(self, level):
        self.stale_level = level

    def network_changed(self, online):
        super().network_changed(self.online)

    def shown(self):
        return self.balance_label.get_text() + self.balance_unit_label.get_text()


class _Case(unittest.TestCase):

    def setUp(self):
        self._originals = (displaywallet.LNBitsWallet, displaywallet.NWCWallet,
                           displaywallet.OnchainWallet, displaywallet.wallet_cache.load_slot)
        displaywallet.LNBitsWallet = _LNBits
        displaywallet.NWCWallet = _NWC
        displaywallet.OnchainWallet = _Onchain
        displaywallet.wallet_cache.load_slot = _load_slot
        LOG.clear()
        CACHE.clear()
        self.screen = lv.obj()

    def tearDown(self):
        (displaywallet.LNBitsWallet, displaywallet.NWCWallet,
         displaywallet.OnchainWallet, displaywallet.wallet_cache.load_slot) = self._originals
        _NWC.fail = _Onchain.fail = False
        lv.anim_delete_all()
        self.screen.delete()

    def _display(self, combined="on", **prefs):
        d = _Display(self.screen, combined_balance=combined, **prefs)
        d.went_online()
        return d


class TestTheSum(_Case):

    def test_off_by_default(self):
        d = _Display(self.screen)
        d.went_online()
        d.wallet.report(LIGHTNING)
        self.assertEqual(d.shown(), _n(LIGHTNING) + " sats")
        self.assertIsNone(d._other_wallet)
        self.assertEqual(LOG, [("start", "nwc", False)])

    def test_lightning_wallet_shows_the_sum(self):
        d = self._display()
        self.assertEqual(LOG, [("start", "nwc", False), ("start", "onchain", True)])
        d.wallet.report(LIGHTNING)
        d._other_wallet.report(ONCHAIN)
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")

    def test_onchain_wallet_shows_the_sum(self):
        d = self._display(active_wallet_slot="2")
        self.assertEqual(LOG, [("start", "onchain", False), ("start", "nwc", True)])
        d._other_wallet.report(LIGHTNING)
        d.wallet.report(ONCHAIN)
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")

    def test_lnbits_as_the_other_wallet(self):
        d = self._display(active_wallet_slot="2", wallet_type="lnbits",
                          lnbits_url="https://x", lnbits_readkey="k")
        self.assertEqual(LOG[-1], ("start", "lnbits", True))
        self.assertEqual(d._other_wallet.slot_key, "lnbits_1")

    def test_an_unknown_other_balance_is_marked(self):
        d = self._display()
        d.wallet.report(LIGHTNING)
        self.assertEqual(d.shown(), _n(LIGHTNING) + " sats" + UNKNOWN)
        # An empty wallet is known: nothing is missing from the sum.
        d._other_wallet.report(0)
        self.assertEqual(d.shown(), _n(LIGHTNING) + " sats")

    def test_the_other_balance_alone_is_not_shown(self):
        d = self._display()
        d._other_wallet.report(ONCHAIN)
        self.assertFalse(hasattr(d, "_last_balance"))
        self.assertFalse(_n(ONCHAIN) in d.shown())

    def test_the_sum_follows_the_denomination(self):
        d = self._display(balance_denomination="\u20bf symbol")
        d.wallet.report(LIGHTNING)
        self.assertEqual(d.shown(), "\u20bf" + _n(LIGHTNING) + UNKNOWN)
        d._other_wallet.report(ONCHAIN)
        self.assertEqual(d.shown(), "\u20bf" + _n(LIGHTNING + ONCHAIN))

    def test_cached_balances_show_the_sum_at_once(self):
        CACHE["nwc_1"] = (LIGHTNING, int(time.time()))
        CACHE["onchain_2"] = (ONCHAIN, int(time.time()))
        d = self._display()
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")

    def test_one_wallet_only(self):
        d = self._display(onchain_xpub_2="")
        d.wallet.report(LIGHTNING)
        self.assertEqual(d.shown(), _n(LIGHTNING) + " sats")
        self.assertIsNone(d._other_wallet)

    def test_other_wallet_with_bad_credentials(self):
        _Onchain.fail = True
        d = self._display()
        d.wallet.report(LIGHTNING)
        self.assertEqual(d.shown(), _n(LIGHTNING) + " sats" + UNKNOWN)


class TestPayments(_Case):

    def test_a_payment_counts_up_the_sum(self):
        d = self._display()
        d.wallet.report(LIGHTNING)
        d._other_wallet.report(ONCHAIN)
        d.wallet.report(LIGHTNING + 21)
        self.assertEqual(d.celebrations, 1)
        # The count-up runs on the wallet's own balance: its start, a step
        # and its end each show the sum.
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")
        for added in (7, 21):
            d.display_balance(LIGHTNING + added)
            self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN + added) + " sats")

    def test_a_payment_to_the_other_wallet_raises_the_sum_quietly(self):
        d = self._display()
        d.wallet.report(LIGHTNING)
        d._other_wallet.report(ONCHAIN)
        d.payments_label.text = "the list"
        d._other_wallet.report(ONCHAIN + 1000)
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN + 1000) + " sats")
        self.assertEqual(d.celebrations, 0)
        self.assertEqual(d.payments_label.text, "the list")

    def test_an_error_of_the_other_wallet_stays_off_the_screen(self):
        d = self._display()
        d.payments_label.text = "the list"
        d._other_wallet.error_cb("Blockbook is down")
        self.assertEqual(d.payments_label.text, "the list")


class TestSwitching(_Case):

    def test_the_sum_stays_when_switching_wallets(self):
        d = self._display()
        d.wallet.report(LIGHTNING)
        d._other_wallet.report(ONCHAIN)
        total = _n(LIGHTNING + ONCHAIN) + " sats"
        for active, other in (("onchain", "nwc"), ("nwc", "onchain")):
            LOG.clear()
            d.prefs.data["active_wallet_slot"] = "2" if active == "onchain" else "1"
            d._restart_active_wallet()
            self.assertEqual(d.shown(), total)
            # Both old wallets stop before a new one starts: two running
            # NWCWallets would share NostrManager's callbacks.
            self.assertEqual(LOG, [
                ("stop", other, False), ("stop", active, True),
                ("start", active, False), ("start", other, True)])

    def test_switched_on_and_off_in_settings(self):
        d = self._display(combined="off")
        d.wallet.report(LIGHTNING)
        d.prefs.data["combined_balance"] = "on"
        d._sync_other_wallet()
        d._other_wallet.report(ONCHAIN)
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")
        d.prefs.data["combined_balance"] = "off"
        d._sync_other_wallet()
        d.display_balance(d._last_balance)
        self.assertEqual(d.shown(), _n(LIGHTNING) + " sats")
        self.assertEqual(LOG[-1], ("stop", "onchain", True))
        self.assertIsNone(d._other_wallet)

    def test_a_running_other_wallet_is_left_alone(self):
        d = self._display()
        other = d._other_wallet
        d._sync_other_wallet()
        d.went_online()
        self.assertTrue(d._other_wallet is other)

    def test_new_credentials_restart_the_other_wallet(self):
        d = self._display()
        d.wallet.report(LIGHTNING)
        d._other_wallet.report(ONCHAIN)
        CACHE.clear()
        d.prefs.data["onchain_xpub_2"] = "zpubother"
        d._sync_other_wallet()
        d.display_balance(d._last_balance)
        self.assertEqual(d.shown(), _n(LIGHTNING) + " sats" + UNKNOWN)
        self.assertEqual(LOG[-2:], [("stop", "onchain", True), ("start", "onchain", True)])

    def test_offline_and_back(self):
        d = self._display()
        d.wallet.report(LIGHTNING)
        d._other_wallet.report(ONCHAIN)
        d.went_offline()
        self.assertIsNone(d._other_wallet)
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")
        d.went_online()
        self.assertTrue(d._other_wallet.running)
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")

    def test_switched_on_while_offline(self):
        CACHE["onchain_2"] = (ONCHAIN, int(time.time()))
        d = self._display(combined="off")
        d.wallet.report(LIGHTNING)
        d.went_offline()
        d.prefs.data["combined_balance"] = "on"
        d.went_offline()
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")
        self.assertIsNone(d._other_wallet)

    def test_started_offline(self):
        CACHE["nwc_1"] = (LIGHTNING, int(time.time()))
        CACHE["onchain_2"] = (ONCHAIN, int(time.time()))
        d = _Display(self.screen, combined_balance="on")
        d.went_offline()
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")
        self.assertEqual(LOG, [])

    def test_reopening_uses_one_session_without_a_second_celebration(self):
        alerts = displaywallet.piggy_notifications
        try:
            d = self._display(combined="off", background_payments="notify")
            active = d.wallet
            active.report(1000)
            d._leave_wallet()
            self.assertIsNone(d.wallet)
            self.assertTrue(active.is_running())
            active.last_known_balance = 1021
            reopened = self._display(combined="off", background_payments="notify")
            self.assertIs(reopened.wallet, active)
            self.assertEqual(reopened.shown(), _n(1021) + " sats")
            self.assertEqual(reopened.celebrations, 0)
            self.assertEqual(LOG, [("start", "nwc", False)])
        finally:
            alerts.stop()

    def test_reopening_preserves_stale_time_and_requests_refresh(self):
        d = self._display(combined="off", background_payments="notify")
        d.wallet.report(1000)
        old = int(time.time()) - 3 * 3600
        CACHE[d.wallet.slot_key] = (1000, old)
        d._leave_wallet()
        reopened = self._display(combined="off", background_payments="notify")
        self.assertEqual(reopened._last_success_ts, old)
        self.assertEqual(reopened.stale_level, "error")
        self.assertEqual(reopened.wallet.refreshes, 1)
        self.assertEqual(reopened.celebrations, 0)

    def test_reopening_before_first_balance_shows_connecting(self):
        d = self._display(combined="off", background_payments="notify")
        d._leave_wallet()
        reopened = self._display(combined="off", background_payments="notify")
        self.assertIn("Connecting to nwc", reopened.payments_label.text)
        self.assertEqual(reopened.wallet.refreshes, 1)

    def test_monitoring_survives_settings_qr_and_wifi_drop(self):
        for destination in (MainSettingsActivity, displaywallet.FullscreenQR, None):
            d = self._display(combined="off", background_payments="notify")
            active = d.wallet
            try:
                if destination:
                    d.destination = destination
                    d.onPause(None)
                else:
                    d.went_offline()
                self.assertIsNone(d.wallet)
                self.assertTrue(active.is_running())
                d.went_online()
                self.assertIs(d.wallet, active)
                self.assertEqual(active.refreshes, 1)
            finally:
                displaywallet.piggy_notifications.stop()

    def test_combined_preserves_the_other_cached_amount_before_first_poll(self):
        d = self._display()
        d.wallet.report(1000)
        d._other_balance = 500
        d._other_balance_updated_cb(21)
        self.assertEqual(d._other_balance, 500)
        self.assertEqual(d.celebrations, 0)

    def test_leaving_the_app_stops_both(self):
        for destination, stopped in ((None, True), (MainSettingsActivity, False)):
            d = self._display()
            other = d._other_wallet
            d.destination = destination
            original = displaywallet.AppearanceManager.init
            displaywallet.AppearanceManager.init = lambda prefs: None
            try:
                d.onPause(None)
            finally:
                displaywallet.AppearanceManager.init = original
            self.assertEqual(d.wallet.running, not stopped)
            self.assertEqual(other.running, not stopped)


class TestStaleIndicator(_Case):

    def _level(self, d, own_age, other_age):
        now = time.time()
        d._last_success_ts = now - own_age
        d._other_success_ts = now - other_age
        d._refresh_stale_indicator()
        return d.stale_level

    def test_the_older_half_counts(self):
        d = self._display()
        self.assertIsNone(self._level(d, 10, 10))
        self.assertEqual(self._level(d, 10, d.STALE_WARN_THRESHOLD_S + 5), "warn")
        self.assertEqual(self._level(d, 10, d.STALE_ERROR_THRESHOLD_S + 5), "error")
        self.assertEqual(self._level(d, d.STALE_WARN_THRESHOLD_S + 5, 10), "warn")

    def test_the_other_wallet_does_not_count_when_off(self):
        d = self._display(combined="off")
        self.assertIsNone(self._level(d, 10, d.STALE_ERROR_THRESHOLD_S + 5))

    def test_an_old_cached_balance_shows_as_old_offline(self):
        CACHE["nwc_1"] = (LIGHTNING, int(time.time()))
        CACHE["onchain_2"] = (ONCHAIN, int(time.time()) - 86400)
        d = _Display(self.screen, combined_balance="on")
        d.went_offline()
        d._refresh_stale_indicator()
        self.assertEqual(d.stale_level, "error")
        # Online, the other wallet gets the same fresh start as the active one.
        d.went_online()
        d._refresh_stale_indicator()
        self.assertIsNone(d.stale_level)

    def test_a_poll_of_the_other_wallet_makes_it_fresh(self):
        d = self._display()
        self._level(d, 10, d.STALE_WARN_THRESHOLD_S + 5)
        d._other_wallet.report(ONCHAIN)
        self.assertIsNone(d.stale_level)


class TestTheRealWallets(unittest.TestCase):
    """The other wallet, built from the real wallet classes."""

    def setUp(self):
        import wallet as wallet_module
        self.wallet_module = wallet_module
        self._originals = (wallet_module.TaskManager, displaywallet.wallet_cache.load_slot,
                           displaywallet.wallet_cache.save_slot, nwc_wallet.NostrManager)
        self.saved = []
        case = self

        class _Tasks:
            @staticmethod
            def create_task(coro):
                coro.close()

        class _Manager:
            urls = []

            @staticmethod
            def get_instance():
                return _Manager

            is_running = staticmethod(lambda: True)
            configure_nwc = staticmethod(lambda url: _Manager.urls.append(url))
            set_error_callback = staticmethod(lambda cb: None)
            set_nwc_list_limit = staticmethod(lambda n: None)

            @staticmethod
            def set_nwc_callbacks(balance_cb=None, payments_cb=None, notification_cb=None):
                _Manager.callbacks = (balance_cb, payments_cb, notification_cb)

        self.manager = _Manager
        wallet_module.TaskManager = _Tasks
        nwc_wallet.NostrManager = _Manager
        displaywallet.wallet_cache.load_slot = _load_slot
        displaywallet.wallet_cache.save_slot = lambda key, **fields: case.saved.append((key, fields))
        CACHE.clear()
        self.screen = lv.obj()

    def tearDown(self):
        (self.wallet_module.TaskManager, displaywallet.wallet_cache.load_slot,
         displaywallet.wallet_cache.save_slot, nwc_wallet.NostrManager) = self._originals
        lv.anim_delete_all()
        self.screen.delete()

    def _other(self, **prefs):
        d = _Display(self.screen, combined_balance="on", **prefs)
        d._last_balance = LIGHTNING
        d._sync_other_wallet()
        self.assertTrue(d._other_wallet.balance_only)
        self.assertTrue(d._other_wallet.is_running())
        return d

    def test_onchain(self):
        d = self._other(onchain_xpub_2="1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa", onchain_blockbook_url_2="https://blockbook")
        self.assertEqual(str(d._other_wallet), "OnchainWallet")
        self.assertEqual(d._other_wallet.blockbook_url, "https://blockbook")
        d._other_wallet.handle_new_balance(ONCHAIN, fetchPaymentsIfChanged=False)
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")
        self.assertEqual(self.saved[0][0], "onchain_2")
        self.assertEqual(self.saved[0][1]["balance"], ONCHAIN)
        self.assertFalse("payments" in self.saved[0][1])

    def test_lnbits(self):
        d = self._other(active_wallet_slot="2", wallet_type="lnbits",
                        lnbits_url="https://lnbits", lnbits_readkey="key")
        self.assertEqual(str(d._other_wallet), "LNBitsWallet")
        d._other_wallet.handle_new_balance(ONCHAIN, fetchPaymentsIfChanged=False)
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")

    def test_nwc(self):
        url = "nostr+walletconnect://" + "ab" * 32 + "?relay=wss://relay&secret=" + "cd" * 32
        d = self._other(active_wallet_slot="2", nwc_url=url)
        self.assertEqual(self.manager.urls, [url])
        balance_cb, payments_cb, notification_cb = self.manager.callbacks
        balance_cb(ONCHAIN)
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN) + " sats")
        # A payment, a list and a receive code have nowhere to be shown.
        notification_cb({"type": "incoming", "amount": 21000, "created_at": 1, "description": "x"})
        payments_cb([{"type": "incoming", "amount": 21000, "created_at": 1, "description": "x"}])
        notification_cb({"static_receive_code": "piggy@example.com"})
        self.assertEqual(d.shown(), _n(LIGHTNING + ONCHAIN + 21) + " sats")
        self.assertEqual(d.celebrations, 0)
        self.assertEqual(d.payments_label.text, "")
        d._stop_other_wallet()
        self.assertEqual(self.manager.callbacks, (None, None, None))


class TestBalanceOnlyRequests(unittest.TestCase):
    """The real LNBitsWallet and OnchainWallet, with balance_only set."""

    def setUp(self):
        self.urls = []
        self.reply = {}
        self.balances = []
        self.polls = 0
        case = self

        class _Downloads:
            @staticmethod
            async def download_url(url, **kwargs):
                case.urls.append(url)
                return json.dumps(case.reply).encode()

        self._originals = (lnbits_wallet.DownloadManager, onchain_wallet.DownloadManager,
                           lnbits_wallet.WebSocketApp, lnbits_wallet.TaskManager)
        lnbits_wallet.DownloadManager = onchain_wallet.DownloadManager = _Downloads

    def tearDown(self):
        (lnbits_wallet.DownloadManager, onchain_wallet.DownloadManager,
         lnbits_wallet.WebSocketApp, lnbits_wallet.TaskManager) = self._originals

    def _prepare(self, wallet):
        wallet.slot_key = None  # no cache writes
        wallet.balance_only = True
        wallet.balance_updated_cb = lambda added: self.balances.append(wallet.last_known_balance)
        wallet.poll_success_cb = self._polled
        return wallet

    def _polled(self):
        self.polls += 1

    def _fetch_onchain(self, credential, reply):
        self.reply = reply
        wallet = self._prepare(onchain_wallet.OnchainWallet(credential, "https://blockbook"))
        asyncio.run(wallet.fetch_balance_and_payments())
        return wallet

    def test_onchain_xpub(self):
        wallet = self._fetch_onchain("zpubtest", {"balance": "500", "unconfirmedTxs": 0})
        self.assertEqual(self.urls, ["https://blockbook/api/v2/xpub/zpubtest?details=basic"])
        self.assertEqual(self.balances, [500])
        self.assertEqual(self.polls, 1)
        self.assertFalse(wallet._any_unconfirmed)
        self.assertIsNone(wallet.static_receive_code)

    def test_onchain_address_with_a_pending_payment(self):
        address = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"
        wallet = self._fetch_onchain(
            address, {"balance": "500", "unconfirmedBalance": "-200", "unconfirmedTxs": 1})
        self.assertEqual(self.urls, ["https://blockbook/api/v2/address/" + address + "?details=basic"])
        self.assertEqual(self.balances, [300])
        self.assertTrue(wallet._any_unconfirmed)

    def test_lnbits_asks_for_the_balance_and_nothing_else(self):
        sockets = []
        lnbits_wallet.WebSocketApp = lambda *args, **kwargs: sockets.append(args)
        wallet = self._prepare(lnbits_wallet.LNBitsWallet("https://lnbits", "key"))

        class _Tasks:
            created = 0

            @staticmethod
            def create_task(coro):
                _Tasks.created += 1

            @staticmethod
            async def sleep(seconds):
                wallet.keep_running = False

        lnbits_wallet.TaskManager = _Tasks
        import wallet as wallet_module
        original = wallet_module.TaskManager
        wallet_module.TaskManager = _Tasks
        try:
            self.reply = {"balance": 1234000}
            asyncio.run(wallet.async_wallet_manager_task())
        finally:
            wallet_module.TaskManager = original
        self.assertEqual(self.urls, ["https://lnbits/api/v1/wallet"])
        self.assertEqual(self.balances, [1234])
        self.assertEqual(sockets, [])
        self.assertEqual(_Tasks.created, 0)

    def _poll_twice(self, wallet, module):
        """Run the wallet's poll loop: the first request is never answered,
        the second one is. Returns the errors it reported."""
        errors = []
        case = self

        class _Downloads:
            @staticmethod
            async def download_url(url, **kwargs):
                case.urls.append(url)
                if len(case.urls) == 1:
                    await asyncio.sleep(60)
                return json.dumps(case.reply).encode()

        class _Tasks:
            create_task = staticmethod(lambda coro: coro.close())

            @staticmethod
            async def sleep(seconds):
                if len(case.urls) > 1:
                    wallet.keep_running = False

        wallet.FETCH_TIMEOUT_SECONDS = 0.05
        wallet.error_cb = lambda e: errors.append(str(e))
        original = module.TaskManager
        module.DownloadManager = _Downloads
        module.TaskManager = _Tasks
        try:
            asyncio.run(asyncio.wait_for(wallet.async_wallet_manager_task(), 5))
        finally:
            module.TaskManager = original
        return errors

    def test_onchain_polls_again_after_a_request_without_an_answer(self):
        self.reply = {"balance": "500", "unconfirmedTxs": 0}
        wallet = self._prepare(onchain_wallet.OnchainWallet("zpubtest", "https://blockbook"))
        self.assertEqual(self._poll_twice(wallet, onchain_wallet), ["No answer within 0.05 seconds"])
        self.assertEqual(self.balances, [500])

    def test_lnbits_polls_again_after_a_request_without_an_answer(self):
        self.reply = {"balance": 1234000}
        wallet = self._prepare(lnbits_wallet.LNBitsWallet("https://lnbits", "key"))
        self.assertEqual(self._poll_twice(wallet, lnbits_wallet), ["No answer within 0.05 seconds"])
        self.assertEqual(self.balances, [1234])


if __name__ == "__main__":
    unittest.main()
