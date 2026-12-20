"""
Tests for the head zoom that goes with the Biiiit... cooooin! sound.

The head grows from a dot in the middle of the screen until only the inside
of its mouth shows, for as long as the sound, then disappears.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_head_zoom_graphical.py
"""

import sys
import time
import unittest

import lvgl as lv

for _m in ("piggy_head_zoom", "displaywallet"):
    sys.modules.pop(_m, None)
from displaywallet import _PAYMENT_SOUND_ZOOM
from piggy_head_zoom import HeadZoom, zoom_frame, zoom_progress, zoom_scales

from mpos.ui.testing import wait_for_render

ZOOM = _PAYMENT_SOUND_ZOOM["bitcoin"]
SCREENS = ((320, 240), (480, 320), (800, 480), (240, 320))


def _image_path():
    for p in sys.path:
        if p.endswith("com.lightningpiggy.displaywallet/assets"):
            return "M:" + p[:-len("assets")] + "res/drawable-mdpi/" + ZOOM["image"]
    return "M:apps/com.lightningpiggy.displaywallet/res/drawable-mdpi/" + ZOOM["image"]


class TestZoomMaths(unittest.TestCase):
    def test_progress_runs_from_0_to_1_and_holds(self):
        self.assertEqual(zoom_progress(0, 1000, 100), 0.0)
        self.assertEqual(zoom_progress(900, 1000, 100), 1.0)
        self.assertEqual(zoom_progress(5000, 1000, 100), 1.0)

    def test_only_ever_grows(self):
        for screen in SCREENS:
            scales = zoom_scales(screen[0], screen[1], ZOOM["opening"])
            last = 0
            for t in range(0, ZOOM["duration"], 50):
                scale = zoom_frame(zoom_progress(t, ZOOM["duration"], 350), scales,
                                   ZOOM["centre"], ZOOM["mouth"])[0]
                self.assertTrue(scale >= last)
                last = scale

    def test_starts_as_a_dot_on_the_head_and_ends_in_the_mouth(self):
        for screen in SCREENS:
            scales = zoom_scales(screen[0], screen[1], ZOOM["opening"])
            scale, x, y = zoom_frame(0.0, scales, ZOOM["centre"], ZOOM["mouth"])
            self.assertTrue(0 < 358 * scale / 256 < 8)
            self.assertEqual((x, y), ZOOM["centre"])
            scale, x, y = zoom_frame(1.0, scales, ZOOM["centre"], ZOOM["mouth"])
            self.assertEqual((x, y), ZOOM["mouth"])
            # The opening covers the whole screen, give or take rounding.
            self.assertTrue(ZOOM["opening"][0] * (scale + 2) / 256 >= screen[0])
            self.assertTrue(ZOOM["opening"][1] * (scale + 2) / 256 >= screen[1])


class TestHeadZoom(unittest.TestCase):
    def setUp(self):
        self.before = lv.layer_top().get_child_count()
        self.zoom = HeadZoom(_image_path(), ZOOM["centre"], ZOOM["mouth"],
                             ZOOM["opening"], ZOOM["closeup"], 400, hold=50)

    def tearDown(self):
        self.zoom.stop()

    def test_shows_the_picture_then_cleans_up(self):
        self.zoom.start()
        self.assertEqual((self.zoom._img.get_src_width(), self.zoom._img.get_src_height()), (222, 358))
        self.assertEqual(lv.layer_top().get_child_count(), self.before + 1)
        for _ in range(60):
            wait_for_render(iterations=1)
            time.sleep_ms(15)
        self.assertFalse(self.zoom.is_running)
        self.assertEqual(lv.layer_top().get_child_count(), self.before)

    def test_ends_on_the_close_up_and_frees_it(self):
        self.zoom.start()
        self.zoom._show(0.5)
        self.assertFalse(self.zoom._in_closeup)
        self.zoom._show(1.0)
        self.assertTrue(self.zoom._in_closeup)
        self.assertEqual(self.zoom._img.get_src_width(), ZOOM["closeup"][0] * HeadZoom.CLOSEUP_ZOOM)
        self.zoom.stop()
        self.assertIsNone(self.zoom._closeup_buf)

    def test_second_start_while_running_is_ignored(self):
        self.zoom.start()
        self.zoom.start()
        self.assertEqual(lv.layer_top().get_child_count(), self.before + 1)

    def test_stop_then_start_again(self):
        self.zoom.start()
        self.zoom.stop()
        self.zoom.stop()
        self.assertEqual(lv.layer_top().get_child_count(), self.before)
        self.zoom.start()
        self.assertTrue(self.zoom.is_running)


if __name__ == "__main__":
    unittest.main()
