"""
Graphical tests for the confetti burst: its pictures and its timers.

The pictures are LVGL images made once up front, so these tests check what
LVGL decoded for each piece: the icon and the confetti are 64x64. A PNG LVGL
cannot decode would be 0x0. All bursts share one frame timer, and stopping
a burst by hand does not cut the next one short.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_confetti_graphical.py
"""

import sys
import unittest

import lvgl as lv

for _m in ("confetti",):
    sys.modules.pop(_m, None)
from confetti import Confetti

from mpos.ui.testing import wait_for_render


def _app_dir():
    """The app under test: next to the assets folder that the test runner
    puts on sys.path (absolute on desktop, relative on device)."""
    for p in sys.path:
        if p.endswith("com.lightningpiggy.displaywallet/assets"):
            return p[:-len("assets")]
    return "apps/com.lightningpiggy.displaywallet/"


ICON_PATH = "M:" + _app_dir()
ASSET_PATH = ICON_PATH + "res/drawable-mdpi/"
USUAL_SIZE = (64, 64)


def _sizes(confetti):
    return [(img.get_src_width(), img.get_src_height()) for img in confetti.confetti_images]


class TestConfettiPictures(unittest.TestCase):

    def setUp(self):
        self.confetti = Confetti(lv.screen_active(), ICON_PATH, ASSET_PATH + "confetti/", 400)

    def tearDown(self):
        c = self.confetti
        c.stop()
        if c.update_timer:
            c.update_timer.delete()
            c.update_timer = None
        for img in c.confetti_images:
            img.delete()
        wait_for_render(iterations=5)

    def test_failed_construction_removes_only_its_own_images(self):
        import confetti

        class LimitedImages:
            def __getattr__(self, name):
                return getattr(lv, name)

            def image(self, parent):
                if parent.get_child_count() >= before + 4:
                    raise MemoryError()
                return lv.image(parent)

        top = lv.layer_top()
        before = top.get_child_count()
        confetti.lv = LimitedImages()
        try:
            for _ in range(2):
                with self.assertRaises(MemoryError):
                    Confetti(lv.screen_active(), ICON_PATH, ASSET_PATH + "confetti/")
                self.assertEqual(top.get_child_count(), before)
        finally:
            confetti.lv = lv
            while top.get_child_count() > before:
                top.get_child(-1).delete()

    def _end_burst(self):
        # What the end of a burst leaves: no longer spawning, every piece
        # gone, and the frame timer deleted by its own last frame.
        self.confetti.stop()
        self.confetti._clear_confetti()
        wait_for_render(iterations=5)
        self.assertIsNone(self.confetti.update_timer)

    def test_usual_mix(self):
        self.confetti.start()
        self.assertEqual(_sizes(self.confetti), [USUAL_SIZE] * self.confetti.max_confetti)
        wait_for_render(iterations=20)
        shown = [img for img in self.confetti.confetti_images if not img.has_flag(lv.obj.FLAG.HIDDEN)]
        self.assertTrue(len(shown) >= 1)

    def _count_frames(self):
        # Every frame timer the bursts start calls this; returns the calls.
        calls = []
        update = self.confetti._update_frame

        def counting(timer):
            calls.append(1)
            update(timer)

        self.confetti._update_frame = counting
        return calls

    def _run_for(self, ms):
        # Run LVGL until `ms` of LVGL time has passed.
        start = lv.tick_get()
        while lv.tick_get() - start < ms:
            wait_for_render(iterations=1)

    def test_burst_while_pieces_still_fall_reuses_the_frame_timer(self):
        # A payment that arrives after a burst stopped spawning, but before
        # its last pieces are gone, starts the next burst on the same timer.
        calls = self._count_frames()
        self.confetti.start()
        wait_for_render(iterations=5)
        self.confetti.stop()
        self.assertTrue(self.confetti.confetti_pieces)
        timer = self.confetti.update_timer
        self.confetti.start()
        self.assertIs(self.confetti.update_timer, timer)
        # Once that burst ends, no frame timer is left running.
        self._end_burst()
        del calls[:]
        wait_for_render(iterations=10)
        self.assertEqual(calls, [])

    def test_stopping_by_hand_does_not_cut_the_next_burst_short(self):
        self.confetti.duration = 1000
        self.confetti.start()
        started = lv.tick_get()
        self._end_burst()
        self._run_for(600 - (lv.tick_get() - started))
        self.confetti.start()
        # Past the first burst's 1000 ms, well before the second one's.
        self._run_for(1200 - (lv.tick_get() - started))
        self.assertTrue(self.confetti.is_running)
        self._run_for(1000)
        self.assertFalse(self.confetti.is_running)
        self.assertIsNone(self.confetti.stop_timer)


if __name__ == "__main__":
    unittest.main()
