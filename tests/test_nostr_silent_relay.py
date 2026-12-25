"""
A relay that accepts the connection but never answers must not use up the
device's network connections.

That is how relay.primal.net failed on 9 Dec 2026. The firmware's websocket
code starts its connecting task without keeping it and has no time limit for
it, so closing such a connection did nothing: every attempt of NostrManager
to reach the relay left a socket open for good, and an ESP32 has only a few.

The websocket, the relay classes and the server are real here; only
NostrManager's own waits are shortened.

Usage (from the LightningPiggyApp repo root):
    Desktop: bash tests/unittest.sh tests/test_nostr_silent_relay.py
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

PORT = 18779


class _SilentServer:
    """Accepts connections, reads what comes in and never answers."""

    def __init__(self):
        self.made = 0
        self.open = 0
        self.most = 0

    async def _serve(self, reader, writer):
        self.made += 1
        self.open += 1
        self.most = max(self.most, self.open)
        try:
            while await reader.read(256):
                pass
        except OSError:
            pass
        self.open -= 1
        writer.close()
        await writer.wait_closed()

    async def start(self):
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", PORT)


class _FastTaskManager:
    """Sleeps 100 times shorter. Starts tasks itself: on the desktop the test
    runner switches the real TaskManager off."""

    def create_task(self, coro):
        return asyncio.create_task(coro)

    async def sleep(self, s):
        await asyncio.sleep_ms(max(1, int(s * 10)))

    async def sleep_ms(self, ms):
        await self.sleep(ms / 1000)


class TestSilentRelay(unittest.TestCase):
    def setUp(self):
        self._real = nostr_service.TaskManager
        nostr_service.TaskManager = _FastTaskManager()
        self.server = _SilentServer()
        self.mgr = NostrManager()
        self.mgr._default_relays = []
        self.mgr._nwc_relays = ["ws://127.0.0.1:{}".format(PORT)]
        self.mgr._nwc_configured = False
        self.mgr.keep_running = True

    def tearDown(self):
        nostr_service.TaskManager = self._real

    async def _until(self, condition, ms=10000):
        while not condition() and ms > 0:
            await asyncio.sleep_ms(20)
            ms -= 20
        return condition()

    def _play(self, scenario):
        async def play():
            await self.server.start()
            try:
                await scenario()
            finally:
                self.mgr.keep_running = False
                self.server.server.close()
                await self.server.server.wait_closed()
        asyncio.run(play())

    def test_retries_leave_no_connection_open(self):
        async def scenario():
            self.mgr.RELAY_CONNECT_RETRY_MAX_S = 30
            self.mgr._main_task = asyncio.create_task(self.mgr._run())
            self.assertTrue(await self._until(lambda: self.server.made >= 5))
            self.assertEqual(self.server.most, 1)
        self._play(scenario)

    def test_stopping_while_connecting_closes_the_connection(self):
        async def scenario():
            self.mgr._main_task = asyncio.create_task(self.mgr._run())
            self.assertTrue(await self._until(lambda: self.server.open == 1))
            self.mgr.stop()
            self.assertTrue(await self._until(lambda: self.server.open == 0))
            self.assertTrue(await self._until(lambda: self.mgr._cleanup_done))
        self._play(scenario)

    def test_the_watchdog_leaves_no_connection_open(self):
        async def scenario():
            self.mgr.relay_manager = nostr_service.RelayManager()
            self.mgr.relay_manager.add_relay(self.mgr._nwc_relays[0])
            for _ in range(4):
                await self.mgr._reconnect_relay()
            self.assertEqual(self.server.made, 4)
            self.assertEqual(self.server.most, 1)
        self._play(scenario)


if __name__ == "__main__":
    unittest.main()
