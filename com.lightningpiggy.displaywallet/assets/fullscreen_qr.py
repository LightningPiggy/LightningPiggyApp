import lvgl as lv

from mpos import Activity, DisplayMetrics, AppearanceManager


class FullscreenQR(Activity):
    def onCreate(self):
        data = self.getIntent().extras["receive_qr_data"]
        screen = lv.obj()
        screen.remove_style_all()
        screen.add_flag(lv.obj.FLAG.CLICKABLE)
        screen.remove_flag(lv.obj.FLAG.SCROLLABLE)
        background = lv.color_white() if AppearanceManager.is_light_mode() else lv.color_black()
        screen.set_style_bg_color(background, 0)
        screen.set_style_bg_opa(lv.OPA.COVER, 0)
        screen.add_event_cb(lambda e: self.finish(), lv.EVENT.CLICKED, None)

        # Let the entire screen, including the code, act as one dismiss target.
        qr = lv.qrcode(screen)
        qr.remove_flag(lv.obj.FLAG.CLICKABLE | lv.obj.FLAG.SCROLLABLE)
        side = DisplayMetrics.min_dimension()
        margin = side // 10
        qr.set_size(side - 2 * margin)
        qr.set_dark_color(lv.color_black())
        qr.set_light_color(lv.color_white())
        qr.set_style_border_color(lv.color_white(), 0)
        qr.set_style_border_width(margin, 0)
        qr.center()
        qr.update(data, len(data))
        self.setContentView(screen)
