"""Use the real LVGL object and timer bindings without a wallet or network."""
import gc
import unittest
import lvgl as lv
from mpos import DisplayMetrics
from payment_effects import PaymentEffects
from mpos.ui.testing import wait_for_render


class TestEffects(unittest.TestCase):
    def test_restart_and_cleanup(self):
        top = lv.layer_top()
        count = top.get_child_count()
        effect = PaymentEffects()
        display = lv.display_get_default()
        old = display.get_horizontal_resolution(), display.get_vertical_resolution()
        try:
            for w, h in ((320, 240), (240, 320), (800, 480), (1024, 600)):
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

    def test_timer_finishes_on_its_own(self):
        effect = PaymentEffects()
        effect.start("bubbles")
        wait_for_render(iterations=160)
        self.assertIsNone(effect.timer)
        self.assertEqual(len(effect.items), 0)
