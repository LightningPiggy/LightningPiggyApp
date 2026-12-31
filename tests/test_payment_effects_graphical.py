"""
Graphical tests for the payment effects (piggy_payment_effects.py), with real
LVGL objects and timers but without a wallet or network.

Usage:
    MPOS_HOME=/path/to/MicroPythonOS bash tests/unittest.sh tests/test_payment_effects_graphical.py
"""
import gc
import time
import unittest

import lvgl as lv
from mpos import DisplayMetrics
from mpos.ui.testing import wait_for_render

from piggy_payment_effects import PaymentEffects


class TestEffects(unittest.TestCase):
    def test_restart_and_cleanup(self):
        top = lv.layer_top()
        count = top.get_child_count()
        effect = PaymentEffects()
        display = lv.display_get_default()
        old = display.get_horizontal_resolution(), display.get_vertical_resolution()
        try:
            for w, h in ((320, 240), (240, 320), (480, 320), (800, 480), (1024, 600)):
                display.set_resolution(w, h)
                DisplayMetrics.set_resolution(w, h)
                for mode in ("lightning", "bubbles", "graffiti", "lightning"):
                    effect.start(mode)
                    self.assertTrue(effect.timer is not None)
                    self.assertTrue(0 < len(effect.items) <= 14)
                    self.assertEqual(top.get_child_count(), count + len(effect.items))
                    for item in effect.items:
                        self.assertFalse(item[0].has_flag(lv.obj.FLAG.CLICKABLE))
                    gc.collect()
                    for ms in (50, 520, 1050, 2050):
                        effect.draw(ms)
                    top.update_layout()
                effect.draw(effect.duration)
                self.assertIsNone(effect.timer)
                self.assertEqual(len(effect.buffers), 0)
                self.assertEqual(top.get_child_count(), count)
        finally:
            effect.stop()
            display.set_resolution(*old)
            DisplayMetrics.set_resolution(*old)

    def test_lines_have_a_size(self):
        """Points in the wrong number format give lines of size 0 that draw
        nothing and raise nothing (the ESP32 firmware uses floats, the
        desktop build ints)."""
        effect = PaymentEffects()
        try:
            effect.start("lightning")
            bolt = effect.items[0][0]
            bolt.update_layout()
            self.assertTrue(abs(bolt.get_height() - DisplayMetrics.height()) <= 1, bolt.get_height())
            self.assertTrue(bolt.get_width() > 10, bolt.get_width())
            effect.start("graffiti")
            for item in effect.items:
                item[0].update_layout()
                self.assertTrue(item[0].get_width() > 10, item[0].get_width())
                self.assertTrue(item[0].get_height() > 10, item[0].get_height())
        finally:
            effect.stop()

    def test_visible_at_four_seconds(self):
        effect = PaymentEffects()
        try:
            for mode in ("lightning", "bubbles", "graffiti"):
                effect.start(mode)
                effect.draw(4000)
                lv.layer_top().update_layout()
                visible = [obj for obj, *_ in effect.items if not obj.has_flag(lv.obj.FLAG.HIDDEN)]
                if mode == "bubbles":
                    self.assertTrue(any(0 <= obj.get_y() < effect.h for obj in visible))
                else:
                    self.assertTrue(any(obj.get_style_line_opa(0) > 0 for obj in visible))
                effect.draw(5000)
                self.assertIsNone(effect.timer)
        finally:
            effect.stop()

    def test_expired_strikes_are_hidden(self):
        effect = PaymentEffects()
        try:
            effect.start("lightning")
            effect.draw(500)
            self.assertFalse(effect.items[0][0].has_flag(lv.obj.FLAG.HIDDEN))
            self.assertTrue(effect.items[-1][0].has_flag(lv.obj.FLAG.HIDDEN))
            effect.draw(4000)
            self.assertTrue(effect.items[0][0].has_flag(lv.obj.FLAG.HIDDEN))
            self.assertFalse(effect.items[-1][0].has_flag(lv.obj.FLAG.HIDDEN))
            effect.draw(4900)
            for obj, *_ in effect.items:
                self.assertTrue(obj.has_flag(lv.obj.FLAG.HIDDEN))
        finally:
            effect.stop()

    def test_timer_finishes_on_its_own(self):
        effect = PaymentEffects()
        effect.start("bubbles")
        effect.started = time.ticks_add(effect.started, 100 - effect.duration)
        wait_for_render(iterations=50)
        self.assertIsNone(effect.timer)
        self.assertEqual(len(effect.items), 0)


if __name__ == "__main__":
    unittest.main()
