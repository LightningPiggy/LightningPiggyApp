"""Both the code and the surround dismiss the expanded receive QR."""

import unittest
import lvgl as lv
from mpos import DisplayMetrics, Intent
from mpos.activity_navigator import ActivityNavigator
from mpos.ui import view, back_screen
from mpos.ui.testing import simulate_click, wait_for_render
from fullscreen_qr import FullscreenQR


class TestFullscreenQR(unittest.TestCase):
    def test_return_to_wallet(self):
        display = lv.display_get_default()
        saved = DisplayMetrics.width(), DisplayMetrics.height()
        previous = view.screen_stack[-1][0]
        try:
            for w, h in ((320, 240), (240, 320), (800, 480)):
                display.set_resolution(w, h)
                DisplayMetrics.set_resolution(w, h)
                for target in ("code", "outside", "back"):
                    intent = Intent(activity_class=FullscreenQR)
                    intent.putExtra("receive_qr_data", "LIGHTNING PIGGY DEMO")
                    ActivityNavigator.startActivity(intent)
                    wait_for_render(iterations=45)
                    self.assertTrue(isinstance(view.screen_stack[-1][0], FullscreenQR))
                    if target == "back":
                        back_screen()
                    else:
                        simulate_click(w // 2, h // 2 if target == "code" else h - 8)
                    wait_for_render(iterations=45)
                    self.assertTrue(view.screen_stack[-1][0] is previous)
        finally:
            display.set_resolution(*saved)
            DisplayMetrics.set_resolution(*saved)
