"""
Unit tests for NostrManager retrying its relays when none connects at start.

During a relay outage (relay.primal.net, 9 Dec 2026) a manager that started
or restarted while the relay was down gave up after its 30 s connect wait
and only tried again when WiFi went offline and came back. With WiFi up the
whole time, the wallet never refreshed again after the relay recovered.
NostrManager now waits and tries again, 30 s at first and doubling up to
5 minutes, until a relay connects or the manager is stopped.

RelayManager, TaskManager and TimeZone are swapped for fakes: the relays
connect from a chosen attempt on, and sleeping advances a virtual clock
instead of waiting.

Usage (from the LightningPiggyApp repo root):
    Desktop: bash tests/unittest.sh tests/test_nostr_relay_retry.py
"""

import sys
import unittest

# The MPOS nostr app's boot service can pre-load its own (older)
# nostr_service into sys.modules, shadowing Lightning Piggy's copy:
# purge so the import below resolves to the app's own module.
if "nostr_service" in sys.modules:
    del sys.modules["nostr_service"]

import asyncio
import nostr_service
from nostr_service import NostrManager

RELAY = "wss://relay.example.com"
OTHER_RELAY = "wss://other.example.com"


def _nwc_url(relay):
    return "nostr+walletconnect://" + "2" * 64 + "?relay=" + relay + "&secret=" + "1" * 64


class _FakeRelay:
    def __init__(self, url):
        self.url = url
        self.connected = False
        self.task = None


class _FakeRelayManager:
    """Relays connect from attempt `connect_on` on (counted over all
    managers); `connect_on` None means never."""

    connect_on = None
    attempts = 0
    instances = []

    def __init__(self):
        self.relays = {}
        self.closed = False
        _FakeRelayManager.instances.append(self)

    def add_relay(self, url):
        self.relays[url] = _FakeRelay(url)

    async def open_connections(self, ssl_options=None, proxy=None):
        _FakeRelayManager.attempts += 1
        n = _FakeRelayManager.connect_on
        up = n is not None and _FakeRelayManager.attempts >= n
        for relay in self.relays.values():
            relay.connected = up

    async def close_connections(self):
        self.closed = True

    def add_subscription(self, sub_id, filters):
        pass

    def publish_message(self, message):
        pass

    def connected_relays(self):
        return sum(1 for relay in self.relays.values() if relay.connected)

    def connection_summary(self):
        return [u for u, r in self.relays.items() if r.connected], []


class _FakeTaskManager:
    """Sleeping advances `now` (seconds). Once the manager is connected, or
    the virtual clock passes `stop_at`, it stops the manager. At `act_at` it
    calls `action` once, as if the user did something in the app."""

    def __init__(self, mgr, stop_at=None, act_at=None, action=None):
        self.mgr = mgr
        self.stop_at = stop_at
        self.act_at = act_at
        self.action = action
        self.now = 0.0
        # Virtual time of each open_connections attempt.
        self.attempt_times = []

    async def sleep(self, s):
        self.now += s
        if self.act_at is not None and self.now >= self.act_at:
            self.act_at = None
            self.action()
        if self.mgr.connected:
            self.mgr.keep_running = False
        if self.stop_at is not None and self.now >= self.stop_at:
            self.mgr.keep_running = False

    async def sleep_ms(self, ms):
        await self.sleep(ms / 1000)


class _FakeTimeZone:
    @staticmethod
    def time_is_set():
        return True


class TestRelayRetry(unittest.TestCase):
    def setUp(self):
        self._orig = (nostr_service.RelayManager, nostr_service.TaskManager, nostr_service.TimeZone)
        _FakeRelayManager.connect_on = None
        _FakeRelayManager.attempts = 0
        _FakeRelayManager.instances = []
        nostr_service.RelayManager = _FakeRelayManager
        nostr_service.TimeZone = _FakeTimeZone
        self.mgr = NostrManager()
        self.mgr._default_relays = []
        self.mgr._nwc_relays = [RELAY]
        self.mgr._nwc_configured = False
        self.mgr.keep_running = True
        self.errors = []
        self.mgr.set_error_callback(self.errors.append)

    def tearDown(self):
        nostr_service.RelayManager, nostr_service.TaskManager, nostr_service.TimeZone = self._orig

    def _run(self, stop_at=None, act_at=None, action=None):
        tm = _FakeTaskManager(self.mgr, stop_at, act_at, action)
        nostr_service.TaskManager = tm
        orig_open = _FakeRelayManager.open_connections

        async def _open(rm, ssl_options=None, proxy=None):
            tm.attempt_times.append(tm.now)
            await orig_open(rm, ssl_options, proxy)

        _FakeRelayManager.open_connections = _open
        try:
            asyncio.run(self.mgr._run())
        finally:
            _FakeRelayManager.open_connections = orig_open
        return tm

    def test_connects_after_the_relay_comes_back(self):
        _FakeRelayManager.connect_on = 3
        self._run()
        self.assertTrue(self.mgr.connected)
        self.assertEqual(_FakeRelayManager.attempts, 3)
        # Each failed attempt said so, once.
        self.assertEqual(self.errors, ["Could not connect to any Nostr relay."] * 2)

    def test_each_retry_uses_a_fresh_relay_manager_and_closes_the_old(self):
        _FakeRelayManager.connect_on = 3
        self._run()
        managers = _FakeRelayManager.instances
        self.assertEqual(len(managers), 3)
        self.assertTrue(managers[0].closed)
        self.assertTrue(managers[1].closed)
        self.assertIs(self.mgr.relay_manager, managers[2])
        self.assertEqual(list(managers[2].relays), [RELAY])

    def test_waits_double_up_to_five_minutes(self):
        _FakeRelayManager.connect_on = 7
        tm = self._run()
        self.assertEqual(len(tm.attempt_times), 7)
        # Between attempts: the 30 s connect wait, then the retry wait.
        gaps = [round(b - a) for a, b in zip(tm.attempt_times, tm.attempt_times[1:])]
        self.assertEqual(gaps, [30 + 30, 30 + 60, 30 + 120, 30 + 240, 30 + 300, 30 + 300])

    def test_stopping_during_the_retry_wait_ends_the_loop(self):
        # Never connects; stopped 45 s in, during the first retry wait.
        tm = self._run(stop_at=45)
        self.assertFalse(self.mgr.connected)
        self.assertFalse(self.mgr.keep_running)
        self.assertEqual(_FakeRelayManager.attempts, 1)
        # It noticed within a second.
        self.assertTrue(tm.now < 47)

    def _run_with_connection(self, act_at, action, connect_on):
        # The running manager has its main task, so configuring it again
        # must not start a second one (the fake TaskManager has no
        # create_task, so trying to would fail).
        self.mgr._main_task = True
        self.mgr.configure_nwc(_nwc_url(RELAY))
        _FakeRelayManager.connect_on = connect_on
        return self._run(act_at=act_at, action=action)

    def test_new_connection_during_the_wait_is_tried_right_away(self):
        # Attempts at 0, 60, 150 and 300 s fail; 10 s into the 240 s wait
        # after the fourth, the user saves a connection on another relay.
        tm = self._run_with_connection(
            340, lambda: self.mgr.configure_nwc(_nwc_url(OTHER_RELAY)), 5)
        self.assertTrue(self.mgr.connected)
        self.assertEqual([round(t) for t in tm.attempt_times[:4]], [0, 60, 150, 300])
        self.assertEqual(len(tm.attempt_times), 5)
        self.assertTrue(tm.attempt_times[4] - 340 <= 2, tm.attempt_times)
        self.assertEqual(list(self.mgr.relay_manager.relays), [OTHER_RELAY])

    def test_same_connection_during_the_wait_is_tried_right_away(self):
        # What opening the app again does: the same connection once more.
        tm = self._run_with_connection(
            340, lambda: self.mgr.configure_nwc(_nwc_url(RELAY)), 5)
        self.assertTrue(self.mgr.connected)
        self.assertTrue(tm.attempt_times[4] - 340 <= 2, tm.attempt_times)

    def test_new_connection_during_an_attempt_skips_the_wait(self):
        # Saved 10 s into the first attempt's 30 s connect wait, which still
        # runs to its end with the old relay.
        tm = self._run_with_connection(
            10, lambda: self.mgr.configure_nwc(_nwc_url(OTHER_RELAY)), 2)
        self.assertTrue(self.mgr.connected)
        self.assertEqual([round(t) for t in tm.attempt_times], [0, 30])
        self.assertEqual(list(self.mgr.relay_manager.relays), [OTHER_RELAY])

    def test_waits_start_at_30_s_again_after_a_new_connection(self):
        tm = self._run_with_connection(
            340, lambda: self.mgr.configure_nwc(_nwc_url(OTHER_RELAY)), 7)
        gaps = [round(b - a) for a, b in zip(tm.attempt_times[4:], tm.attempt_times[5:])]
        self.assertEqual(gaps, [30 + 30, 30 + 60])

    def test_no_retry_once_connected(self):
        _FakeRelayManager.connect_on = 1
        self._run()
        self.assertTrue(self.mgr.connected)
        self.assertEqual(_FakeRelayManager.attempts, 1)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
