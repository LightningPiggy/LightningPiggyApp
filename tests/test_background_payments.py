"""Payment callbacks outlive the screen only when explicitly requested."""
import asyncio
import unittest
import mpos
import displaywallet
import piggy_i18n
import piggy_notifications as alerts
from wallet import Wallet


class _Drawer:
    def __init__(self):
        self.items = {}

    def notify(self, item):
        self.items[item.notification_id] = item

    def cancel(self, key):
        self.items.pop(key, None)


class TestBackgroundPayments(unittest.TestCase):
    def setUp(self):
        self.manager = alerts.NotificationManager
        alerts.NotificationManager = self.drawer = _Drawer()
        self.wallet = Wallet()
        self.sounds = 0

    def tearDown(self):
        alerts.stop()
        alerts.NotificationManager = self.manager

    def oink(self):
        self.sounds += 1

    def test_only_positive_deltas_and_no_details_in_drawer(self):
        w = self.wallet
        def unexpected(*args):
            raise AssertionError("Called an old screen")
        w.payments_updated_cb = w.static_receive_code_updated_cb = unexpected
        w.error_cb = w.poll_success_cb = unexpected
        alerts.leave(w, "oink", self.oink)
        w.handle_new_balance(250, False)
        w.handle_new_balance(250, False)
        w.handle_new_balance(200, False)
        self.assertEqual(len(self.drawer.items), 0)
        self.assertEqual(self.sounds, 0)
        w.handle_new_balance(221, False)
        w.handle_new_balance(222, False)
        self.assertEqual(self.sounds, 2)
        self.assertEqual(len(self.drawer.items), 1)
        n = self.drawer.items[alerts.RECEIPT]
        self.assertEqual(n.app_fullname, "com.lightningpiggy.displaywallet")
        self.assertTrue(n.auto_cancel)
        self.assertEqual(n.text, "Payment received")
        self.assertIsNone(w.payments_updated_cb)
        self.assertIsNone(w.static_receive_code_updated_cb)
        self.assertIsNone(w.error_cb)
        self.assertIsNone(w.poll_success_cb)
        alerts.clear()
        self.assertEqual(len(self.drawer.items), 0)

    def test_drawer_text_follows_the_language(self):
        messages = piggy_i18n._messages
        piggy_i18n._messages = {"Payment received": "Paiement re\xe7u"}
        try:
            self.wallet.handle_new_balance(1, False)
            alerts.leave(self.wallet, "notify", self.oink)
            self.wallet.handle_new_balance(22, False)
            self.assertEqual(self.drawer.items[alerts.RECEIPT].text, "Paiement re\xe7u")
        finally:
            piggy_i18n._messages = messages

    def test_off_and_unsupported_os_stop_the_session(self):
        for value in ("off", "unknown"):
            w = Wallet()
            alerts.leave(w, value, self.oink)
            self.assertFalse(w.is_running())
        alerts.NotificationManager = None
        alerts.leave(self.wallet, "oink", self.oink)
        self.assertFalse(self.wallet.is_running())

    def test_take_only_once_and_no_background_sound_for_notify(self):
        w = self.wallet
        w.handle_new_balance(1, False)
        alerts.leave(w, "notify", self.oink)
        w.handle_new_balance(22, False)
        self.assertEqual(len(self.drawer.items), 1)
        self.assertEqual(self.sounds, 0)
        self.assertIs(alerts.take(None, (None, None)), w)
        self.assertTrue(w.is_running())
        self.assertIsNone(w.balance_updated_cb)
        self.assertIsNone(alerts.take(None, (None, None)))

    def test_reject_changed_credentials_or_slot(self):
        for slot, ids in (("lnbits_2", ("user", "qr")), ("lnbits_1", ("other", "qr"))):
            w = Wallet()
            w.slot_key = "lnbits_1"
            w.creds_fingerprint, w.qr_fingerprint = "user", "qr"
            alerts.leave(w, "notify", self.oink)
            self.assertIsNone(alerts.take(slot, ids))
            self.assertFalse(w.is_running())

    def test_update_revokes_old_session_and_stale_callbacks(self):
        import sys
        alerts.leave(self.wallet, "oink", self.oink)
        received = self.wallet.balance_updated_cb
        old_module = sys.modules.pop("piggy_notifications")
        try:
            import piggy_notifications as replacement
            replacement.stop()
            self.assertFalse(self.wallet.is_running())
            received(21)
            self.assertEqual(self.sounds, 0)
            self.assertEqual(len(self.drawer.items), 0)
        finally:
            sys.modules["piggy_notifications"] = old_module

    def test_uninstall_revokes_even_without_relaunch(self):
        import sys
        alerts.leave(self.wallet, "oink", self.oink)
        old_module = sys.modules.pop("piggy_notifications")
        try:
            self.wallet.balance_updated_cb(21)
            self.assertFalse(self.wallet.is_running())
            self.assertEqual(self.sounds, 0)
        finally:
            sys.modules["piggy_notifications"] = old_module

    def test_off_stops_monitor_immediately(self):
        alerts.leave(self.wallet, "oink", self.oink)
        alerts.change("off", None)
        self.assertFalse(self.wallet.is_running())
        self.assertIsNone(alerts.take(None, (None, None)))

    def test_sound_failure_does_not_drop_the_alert(self):
        def broken():
            raise OSError()
        alerts.leave(self.wallet, "oink", broken)
        self.wallet.balance_updated_cb(21)
        self.assertIn(alerts.RECEIPT, self.drawer.items)

    def test_oink_uses_notification_stream_and_three_repeats(self):
        calls = []
        class Output:
            kind = "i2s"
        class Audio:
            STREAM_NOTIFICATION = 42
            def get_default_output(self):
                return Output()
            def player(self, file_path, output, stream_type):
                calls.append((file_path.split("/")[-1], output.kind, stream_type))
                return self
            def set_repeat(self, n):
                calls.append(n)
            def start(self):
                calls.append("start")
        original = mpos.AudioManager
        try:
            mpos.AudioManager = Audio()
            mpos.AudioManager.get_active_player = lambda: True
            asyncio.run(displaywallet._oink_when_quiet())
            self.assertEqual(calls, [])
            mpos.AudioManager.get_active_player = lambda: None
            Output.kind = "buzzer"
            Output.buzzer_gain = 1
            asyncio.run(displaywallet._oink_when_quiet())
            self.assertEqual(calls, [])
            Output.kind = "i2s"
            # The OS's own tune: the oinks come after it.
            tune = [True, True, None]
            mpos.AudioManager.get_active_player = lambda: tune.pop(0)
            asyncio.run(displaywallet._oink_when_quiet())
        finally:
            mpos.AudioManager = original
        self.assertEqual(tune, [])
        self.assertEqual(calls, [("pig_oink.mp3", "i2s", 42), 3, "start"])
