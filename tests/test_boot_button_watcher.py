"""
Unit tests for the ESP32 BOOT-button watcher lifecycle in displaywallet.py.

Targets the onResume re-attach fix: `_start_boot_button_watcher` must be
idempotent (calling it while a watcher is alive is a no-op) but must
restart the watcher when the previous task died — detected via the task
handle's done() and the `_boot_button_alive_ms` heartbeat the watcher
loop refreshes every iteration.

The method is exercised unbound against a stub object, with
displaywallet's TaskManager swapped for a recorder and a fake `machine`
module injected so the desktop build takes the real code path. The
desktop-without-machine no-op path is covered too.

Usage (from the LightningPiggyApp repo root):
    Desktop: bash tests/unittest.sh tests/test_boot_button_watcher.py
"""

import sys
import time
import unittest

try:
    import displaywallet
    _HAVE_WATCHER = hasattr(displaywallet.DisplayWallet, "_start_boot_button_watcher")
except Exception:
    _HAVE_WATCHER = False


class _FakePin:
    IN = 1
    PULL_UP = 2

    def __init__(self, gpio, *args, **kwargs):
        self.gpio = gpio

    def value(self):
        return 1  # released


class _FakeMachine:
    """Stand-in for the `machine` module — `from machine import Pin`
    resolves attributes off whatever object sits in sys.modules."""
    Pin = _FakePin


class _FakeSys:
    def __init__(self, machine):
        self.implementation = self
        self._machine = machine


class _FakeTask:
    def __init__(self):
        self._done = False

    def done(self):
        return self._done


class _RecordingTaskManager:
    """Counts create_task calls and closes the coroutine immediately so
    the watcher loop never actually runs in the test process."""

    def __init__(self):
        self.created = 0

    def create_task(self, coro):
        self.created += 1
        try:
            coro.close()
        except Exception:
            pass
        return _FakeTask()


class _StubWallet:
    """Bare object for unbound method calls — the watcher methods set all
    the attributes they need on first use. Only the coroutine factory the
    starter passes to TaskManager.create_task has to exist up front."""

    async def _boot_button_watcher_task(self):
        pass  # never runs — the recording TaskManager closes the coroutine


@unittest.skipUnless(_HAVE_WATCHER, "BOOT-button watcher not installed")
class TestBootButtonWatcherLifecycle(unittest.TestCase):

    def setUp(self):
        self._orig_tm = displaywallet.TaskManager
        self._orig_sys = displaywallet.sys
        self._had_machine = "machine" in sys.modules
        self._orig_machine = sys.modules.get("machine")
        self.tm = _RecordingTaskManager()
        displaywallet.TaskManager = self.tm
        sys.modules["machine"] = _FakeMachine

    def tearDown(self):
        displaywallet.TaskManager = self._orig_tm
        displaywallet.sys = self._orig_sys
        if self._had_machine:
            sys.modules["machine"] = self._orig_machine
        else:
            del sys.modules["machine"]

    def _start(self, w):
        displaywallet.DisplayWallet._start_boot_button_watcher(w)

    def test_first_call_starts_the_watcher(self):
        w = _StubWallet()
        self._start(w)
        self.assertEqual(self.tm.created, 1)
        self.assertTrue(w._boot_button_keep_running)

    def test_watches_the_boot_pin_of_the_chip(self):
        for machine, gpio in (
            ("Generic ESP32P4 module with WIFI module of external ESP32C6 with ESP32P4", 35),
            ("Generic ESP32S3 module with Octal-SPIRAM with ESP32S3", 0),
            ("Generic ESP32 module with SPIRAM with ESP32", 0),
        ):
            displaywallet.sys = _FakeSys(machine)
            w = _StubWallet()
            self._start(w)
            self.assertEqual(w._boot_button_pin.gpio, gpio)

    def test_idempotent_while_watcher_alive(self):
        # The fix calls _start_boot_button_watcher from onResume on every
        # foreground return — when the watcher is alive (task not done,
        # heartbeat fresh) that must be a no-op, otherwise two racing
        # watchers would each flip the wallet slot per press.
        w = _StubWallet()
        self._start(w)
        self._start(w)
        self._start(w)
        self.assertEqual(self.tm.created, 1)

    def test_restarts_when_task_done(self):
        w = _StubWallet()
        self._start(w)
        w._boot_button_task._done = True  # watcher task exited
        self._start(w)
        self.assertEqual(self.tm.created, 2)

    def test_restarts_when_heartbeat_stale(self):
        # task.done() can miss a wedged task — the heartbeat (refreshed by
        # the watcher loop every ~50 ms) is the canonical liveness signal.
        # 500 ms without a beat means the watcher silently died.
        w = _StubWallet()
        self._start(w)
        w._boot_button_alive_ms = time.ticks_add(time.ticks_ms(), -5000)
        self._start(w)
        self.assertEqual(self.tm.created, 2)
        # And the stale path must flag the old loop to exit before
        # starting the new one... which the restart then re-enables.
        self.assertTrue(w._boot_button_keep_running)

    def test_desktop_without_machine_is_noop(self):
        del sys.modules["machine"]  # simulate desktop build (no GPIO)
        try:
            w = _StubWallet()
            self._start(w)
            self.assertEqual(self.tm.created, 0)
            self.assertFalse(w._boot_button_keep_running)
        finally:
            sys.modules["machine"] = _FakeMachine  # restore for tearDown


class _ScriptedPin:
    """Plays back one press: `levels` are the values the watcher reads. When
    they run out the button is up and the watcher is told to stop."""

    def __init__(self, wallet, levels, on_read=None):
        self.wallet = wallet
        self.levels = list(levels)
        self.on_read = on_read

    def value(self):
        if self.on_read:
            self.on_read(len(self.levels))
        if self.levels:
            return self.levels.pop(0)
        self.wallet._boot_button_keep_running = False
        return 1


class _NoWaitTaskManager:
    async def sleep(self, seconds):
        pass


class _PressedWallet:
    _BOOT_DEBOUNCE_MS = 30
    _BOOT_PRESS_COOLDOWN_MS = 400
    appFullName = "com.lightningpiggy.displaywallet"

    def __init__(self, long_press_ms):
        self._BOOT_LONG_PRESS_MS = long_press_ms
        self._boot_button_keep_running = True
        self.presses = []

    def _on_boot_button_short_press(self):
        self.presses.append("short")

    def _on_boot_button_long_press(self):
        self.presses.append("long")


@unittest.skipUnless(_HAVE_WATCHER, "BOOT-button watcher not installed")
class TestBootButtonOnlyInFront(unittest.TestCase):
    """A press belongs to the app the user is looking at."""

    PRESS = (0, 0, 0, 0, 1, 1)
    LP = "com.lightningpiggy.displaywallet"
    OTHER = "com.micropythonos.settings.wifi"

    def setUp(self):
        self._orig_tm = displaywallet.TaskManager
        self._orig_front = displaywallet.get_foreground_app
        displaywallet.TaskManager = _NoWaitTaskManager()
        displaywallet.get_foreground_app = lambda: self.front

    def tearDown(self):
        displaywallet.TaskManager = self._orig_tm
        displaywallet.get_foreground_app = self._orig_front

    def _press(self, front, long_press=False, on_read=None):
        self.front = front
        w = _PressedWallet(0 if long_press else 60000)
        w._boot_button_pin = _ScriptedPin(w, self.PRESS, on_read)
        coro = displaywallet.DisplayWallet._boot_button_watcher_task(w)
        try:
            coro.send(None)
        except StopIteration:
            pass
        return w.presses

    def test_press_in_the_app_counts(self):
        self.assertEqual(self._press(self.LP), ["short"])
        self.assertEqual(self._press(self.LP, long_press=True), ["long"])

    def test_press_in_another_app_is_ignored(self):
        self.assertEqual(self._press(self.OTHER), [])
        self.assertEqual(self._press(self.OTHER, long_press=True), [])

    def test_press_that_closes_the_other_app_is_ignored(self):
        def close_other_app(levels_left):
            if levels_left == 3:
                self.front = self.LP
        self.assertEqual(self._press(self.OTHER, on_read=close_other_app), [])


if __name__ == "__main__":
    unittest.main()
