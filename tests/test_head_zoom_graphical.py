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
import piggy_head_zoom
from piggy_head_zoom import HeadZoom, zoom_frame, zoom_progress, zoom_scales

from mpos.ui.testing import wait_for_render

ZOOM = _PAYMENT_SOUND_ZOOM["bitcoin"]
SCREENS = ((320, 240), (480, 320), (800, 480), (240, 320))


def _image_path():
    for p in sys.path:
        if p.endswith("com.lightningpiggy.displaywallet/assets"):
            return "M:" + p[:-len("assets")] + "res/drawable-mdpi/" + ZOOM["image"]
    return "M:apps/com.lightningpiggy.displaywallet/res/drawable-mdpi/" + ZOOM["image"]


class TestZoomPicture(unittest.TestCase):
    def test_indexed_png_of_the_expected_size(self):
        import struct
        with open(_image_path()[2:], "rb") as f:
            head = f.read(26)
        self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", head[16:24]), ZOOM["size"])
        self.assertEqual(head[25], 3)  # indexed-palette, see docs/assets.md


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


class _Player:
    def __init__(self):
        self.playing = True

    def is_playing(self):
        return self.playing


class TestHeadZoom(unittest.TestCase):
    def setUp(self):
        self.before = lv.layer_top().get_child_count()
        self.zoom = HeadZoom(_image_path(), ZOOM["size"], ZOOM["centre"], ZOOM["mouth"],
                             ZOOM["opening"], ZOOM["closeup"], 400, hold=50)

    def tearDown(self):
        self.zoom.stop()

    def test_shows_the_picture_then_cleans_up(self):
        self.assertTrue(self.zoom.start())
        self.assertEqual((self.zoom._img.get_src_width(), self.zoom._img.get_src_height()), ZOOM["size"])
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

    def _run(self, ms):
        end = time.ticks_add(time.ticks_ms(), ms)
        while time.ticks_diff(end, time.ticks_ms()) > 0:
            wait_for_render(iterations=1)
            time.sleep_ms(10)

    def test_waits_for_a_late_sound(self):
        player = _Player()
        self.zoom.start()
        self.zoom.follow(player)
        self._run(700)
        self.assertTrue(self.zoom.is_running)
        player.playing = False
        self._run(200)
        self.assertFalse(self.zoom.is_running)

    def test_does_not_wait_forever(self):
        self.zoom.MAX_WAIT_MS = 200
        self.zoom.start()
        self.zoom.follow(_Player())
        self._run(900)
        self.assertFalse(self.zoom.is_running)

    def test_silent_zoom_ends_on_time(self):
        self.zoom.start()
        self.zoom.follow(None)
        self._run(600)
        self.assertFalse(self.zoom.is_running)

    def test_second_start_starts_again_from_the_dot(self):
        player = _Player()
        self.assertTrue(self.zoom.start())
        self.zoom.follow(player)
        self.zoom._show(1.0)
        self.assertTrue(self.zoom._in_closeup)
        self.assertTrue(self.zoom.start())
        self.assertEqual(lv.layer_top().get_child_count(), self.before + 1)
        self.assertFalse(self.zoom._in_closeup)
        self.assertIsNone(self.zoom._cover)
        # The new payment's sound is followed, not the old one.
        self.assertIsNone(self.zoom._player)

    def _screen(self):
        """A screen of our own with padding, like many apps have."""
        old = lv.screen_active()
        screen = lv.obj()
        screen.set_style_pad_all(7, lv.PART.MAIN)
        lv.screen_load(screen)

        def back():
            self.zoom.stop()
            lv.screen_load(old)
            screen.delete()
        return screen, back

    def test_screen_below_is_not_drawn_under_the_close_up(self):
        screen, back = self._screen()
        try:
            label = lv.label(screen)
            label.set_text("balance")
            drawn = []
            label.add_event_cb(lambda e: drawn.append(1), lv.EVENT.DRAW_MAIN, None)

            def draws():
                del drawn[:]
                screen.invalidate()
                lv.refr_now(None)
                return len(drawn)

            self.assertTrue(draws() > 0)
            self.zoom.start()
            self.zoom._show(0.5)
            self.assertTrue(draws() > 0)
            self.zoom._show(1.0)
            self.assertEqual(draws(), 0)
            self.zoom.stop()
            self.assertTrue(draws() > 0)
            self.assertEqual(screen.get_child_count(), 1)
        finally:
            back()

    def test_what_the_app_hides_under_the_close_up_stays_hidden(self):
        # Switching wallet with the BOOT button swaps the two symbols and
        # hides the receive QR while the zoom goes on.
        screen, back = self._screen()
        try:
            bolt = lv.label(screen)
            chain = lv.label(screen)
            chain.add_flag(lv.obj.FLAG.HIDDEN)
            self.zoom.start()
            self.zoom._show(1.0)
            bolt.add_flag(lv.obj.FLAG.HIDDEN)
            chain.remove_flag(lv.obj.FLAG.HIDDEN)
            self.zoom.stop()
            self.assertTrue(bolt.has_flag(lv.obj.FLAG.HIDDEN))
            self.assertFalse(chain.has_flag(lv.obj.FLAG.HIDDEN))
        finally:
            back()

    def test_the_focus_stays_where_it_was(self):
        screen, back = self._screen()
        group = lv.group_create()
        try:
            buttons = [lv.button(screen) for _ in range(3)]
            for button in buttons:
                group.add_obj(button)
            lv.group_focus_obj(buttons[0])
            self.zoom.start()
            self.zoom._show(1.0)
            self.zoom.stop()
            self.assertEqual([b.has_state(lv.STATE.FOCUSED) for b in buttons], [True, False, False])
        finally:
            back()
            group.delete()

    def test_the_screen_below_can_go_away(self):
        screen, _ = self._screen()
        self.zoom.start()
        self.zoom._show(1.0)
        other = lv.obj()
        lv.screen_load(other)
        screen.delete()
        self.zoom.stop()
        self.assertFalse(self.zoom.is_running)
        self.assertEqual(lv.layer_top().get_child_count(), self.before)

    def test_a_start_that_fails_leaves_nothing_behind(self):
        class _LvWithoutTimers:
            def __getattr__(self, name):
                if name == "timer_create":
                    raise MemoryError("no memory")
                return getattr(lv, name)

        piggy_head_zoom.lv = _LvWithoutTimers()
        try:
            self.assertFalse(self.zoom.start())
        finally:
            piggy_head_zoom.lv = lv
        self.assertFalse(self.zoom.is_running)
        self.assertEqual(lv.layer_top().get_child_count(), self.before)
        # The next payment gets a zoom that moves and ends.
        self.assertTrue(self.zoom.start())
        self._run(600)
        self.assertFalse(self.zoom.is_running)

    def test_a_tap_ends_it(self):
        self.zoom.start()
        self.zoom._box.send_event(lv.EVENT.CLICKED, None)
        self.assertFalse(self.zoom.is_running)
        self.assertEqual(lv.layer_top().get_child_count(), self.before)

    def test_does_not_start_without_enough_memory(self):
        import gc
        gc.collect()
        self.zoom.SPARE_BYTES = gc.mem_free() + 1
        self.assertFalse(self.zoom.start())
        self.assertFalse(self.zoom.is_running)
        self.assertEqual(lv.layer_top().get_child_count(), self.before)

    def test_does_not_start_when_free_memory_is_in_small_pieces(self):
        # Every piece is too small for the unpacked picture, but the total is
        # plenty.
        import gc
        picture = ZOOM["size"][0] * ZOOM["size"][1] * 4
        chunk = 300 * 1024
        self.assertTrue(chunk < picture)

        def fill(size):
            taken = []
            try:
                while True:
                    taken.append(bytearray(size))
            except MemoryError:
                return taken

        gc.collect()
        pieces = fill(chunk)
        for i in range(0, len(pieces), 2):
            pieces[i] = None
        gc.collect()
        # Two free pieces next to each other could still hold the picture.
        pieces += fill(picture)
        gc.collect()
        self.assertTrue(gc.mem_free() > self.zoom.memory_needed() + self.zoom.SPARE_BYTES)
        try:
            started = self.zoom.start()
        finally:
            pieces = None
            gc.collect()
        self.assertFalse(started)
        self.assertFalse(self.zoom.is_running)
        self.assertEqual(lv.layer_top().get_child_count(), self.before)
        self.assertTrue(self.zoom.start())

    def test_does_not_start_when_the_picture_cannot_be_unpacked(self):
        self.zoom.image_src = "M:no_such_picture.png"
        self.assertFalse(self.zoom.start())
        self.assertFalse(self.zoom.is_running)
        self.assertIsNone(self.zoom._closeup_buf)
        self.assertEqual(lv.layer_top().get_child_count(), self.before)

    def test_one_slow_frame_keeps_smoothing(self):
        self.zoom.start()
        self.zoom._last = time.ticks_add(time.ticks_ms(), -500)
        self.zoom._update(None)
        self.assertTrue(self.zoom._img.get_antialias())
        self.zoom._last = time.ticks_add(time.ticks_ms(), -500)
        self.zoom._update(None)
        self.assertFalse(self.zoom._img.get_antialias())

    def test_stop_then_start_again(self):
        self.zoom.start()
        self.zoom.stop()
        self.zoom.stop()
        self.assertEqual(lv.layer_top().get_child_count(), self.before)
        self.zoom.start()
        self.assertTrue(self.zoom.is_running)


if __name__ == "__main__":
    unittest.main()
